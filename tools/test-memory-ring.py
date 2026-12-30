#!/usr/bin/env python3
"""Test the actual patched ring pool detach and allocation path, with OS/Metal fakes."""
from pathlib import Path
import os, subprocess, tempfile, sys
s=Path(sys.argv[1]).read_text()
b=s[s.index("/* DOGE ring pressure trim:"):s.index("static void mad_ring_retire(")]
assert "g_ring_trim_faulted" in b
head=r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t UINT64;
typedef int64_t LONG64;
typedef int32_t LONG;
typedef unsigned obj_handle_t;
struct mad_ringchunk { obj_handle_t buf; void *cpu; UINT64 gpu,serial; };
struct mad_device {
  obj_handle_t gpu_event,mtl_device;
  LONG queue_poisoned,queues_recreated;
  LONG64 gpu_serial_failed;
  int ring_lock;
  struct mad_ringchunk *ring_pool,*ring_retired;
  unsigned nring_pool,ring_pool_cap,nring_retired,ring_retired_cap;
};
#define MAD_ARG_RING_BYTES (64u*1024u)
#define WMTResourceStorageModeShared 0
static LONG g_cb_errors;
struct WMTBufferInfo { size_t length; int options; struct {void *ptr;} memory; UINT64 gpu_address; };
struct madeira_ctl_args { unsigned op,ret; UINT64 ptr,len; char name[160]; };
static unsigned mode,releases, allocated, released[2048];
static UINT64 tick,room=1000ull<<20,completed=200;
static int known=1,lock_depth=0;
static LONG64 InterlockedCompareExchange64(LONG64 *p,LONG64 x,LONG64 expect) {LONG64 old=*p;if(old==expect)*p=x;return old;}
static LONG InterlockedCompareExchange(LONG *p,LONG x,LONG expect){LONG old=*p;if(old==expect)*p=x;return old;}
static LONG InterlockedExchange(LONG*p,LONG x){LONG old=*p;*p=x;return old;}
static LONG64 InterlockedExchangeAdd64(LONG64*p,LONG64 x){LONG64 old=*p;*p+=x;return old;}
static void EnterCriticalSection(int *l){assert(!*l);*l=1;lock_depth++;}
static void LeaveCriticalSection(int*l){assert(*l);*l=0;lock_depth--;}
static UINT64 GetTickCount64(void){return tick;}
static void MadeiraCtl(struct madeira_ctl_args *a){assert(a->op==7&&!lock_depth);a->ret=known;a->ptr=1;a->len=room;}
static long long mad_cfg_int_pe(const char*k,long long d){
    if(!strcmp(k,"ring-pressure-trim-mb"))return mode==0?0:400;
    if(!strcmp(k,"memory-shared-room-mb"))return 512;
    return d;
}
static UINT64 mad_gpu_completed(struct mad_device*d){return d->gpu_event?completed:~(UINT64)0;}
static int mad_grow(void**p,unsigned *cap,unsigned wanted,size_t es){
    if(wanted<=*cap)return 1;*cap=wanted*2;*p=realloc(*p,(size_t)*cap*es);assert(*p);return 1;
}
static obj_handle_t MTLDevice_newBuffer(obj_handle_t dev,struct WMTBufferInfo*bi){
    (void)dev;assert(!lock_depth);static int m;bi->memory.ptr=&m;bi->gpu_address=0x1000;return 1500+ ++allocated;
}
static void NSObject_release(obj_handle_t x){assert(!lock_depth&&x<2048&&!released[x]);released[x]=1;releases++;}
#define d3d12_log(...) ((void)0)
'''
main=r'''
static struct mad_device setup(unsigned n) {
    struct mad_device d={.gpu_event=1,.mtl_device=1,.ring_pool_cap=n,.nring_pool=n};
    d.ring_pool=calloc(n?n:1,sizeof*d.ring_pool);assert(d.ring_pool);
    for(unsigned i=0;i<n;i++){d.ring_pool[i].buf=i+1;d.ring_pool[i].serial=1;}
    return d;
}
int main(int argc,char**argv){
    assert(argc==2);mode=(unsigned)atoi(argv[1]);tick=500;
    struct mad_device d=setup(200);struct mad_ringchunk out;
    /* zero serial, future serial, insufficient teardown age survive. */
    d.ring_pool[0].serial=0;d.ring_pool[1].serial=201;d.ring_pool[2].serial=199;
    room=480ull<<20;
    assert(mad_ring_chunk_get(&d,&out));
    if(mode==0){assert(!releases&&d.nring_pool==199);free(d.ring_pool);return 0;}
    assert(releases==128&&d.nring_pool==71&&g_ring_trim_mb==512);
    assert(!released[1]&&!released[2]&&!released[3]&&!released[out.buf]);
    tick=1000;room=600ull<<20;assert(mad_ring_chunk_get(&d,&out));
    assert(d.nring_pool==31&&releases==167);
    assert(!released[1]&&!released[2]&&!released[3]&&!released[out.buf]);
    tick=1500;room=800ull<<20;assert(!mad_ring_pressure());
    tick=2000;room=0;known=1;assert(mad_ring_pressure());
    tick=2500;known=0;assert(!mad_ring_pressure());
    free(d.ring_pool);d=setup(64);
    unsigned before=releases;
    tick=3000;known=1;room=100ull<<20;
    d.gpu_event=0;assert(mad_ring_chunk_get(&d,&out));assert(releases==before);
    d.gpu_event=1;d.gpu_serial_failed=3;assert(mad_ring_chunk_get(&d,&out));assert(releases==before);
    d.gpu_serial_failed=0;d.queue_poisoned=1;assert(mad_ring_chunk_get(&d,&out));assert(releases==before);
    d.queue_poisoned=0;d.queues_recreated=1;assert(mad_ring_chunk_get(&d,&out));assert(releases==before);
    d.queues_recreated=0;g_cb_errors=1;assert(mad_ring_chunk_get(&d,&out));assert(releases==before);
    g_cb_errors=0;g_ring_trim_faulted=1;assert(mad_ring_chunk_get(&d,&out));assert(releases==before);
    g_ring_trim_faulted=0;
    /* Test only detach: the caller retains all retired records. */
    d.nring_retired=1;d.ring_retired=calloc(1,sizeof*d.ring_retired);d.ring_retired[0].buf=999;
    obj_handle_t handles[DOGE_RING_TRIM_MAX]; unsigned n=mad_ring_trim_completed_locked(&d,completed,handles);
    assert(n==d.ring_pool_cap-6-32&&d.nring_pool==32);
    assert(d.nring_retired==1&&d.ring_retired[0].buf==999);
    free(d.ring_retired);free(d.ring_pool);puts("idle ring trim: pressure, 2-batch grace, fault guard, pool-only PASS");
}
'''
with tempfile.TemporaryDirectory() as d:
    d=Path(d);p=d/"ring.c";p.write_text(head+b+main);out=d/"ring"
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-O1","-g","-fsanitize=address,undefined","-fno-omit-frame-pointer",str(p),"-o",str(out)],check=True)
    for mode in range(2):subprocess.run([str(out),str(mode)],check=True)
