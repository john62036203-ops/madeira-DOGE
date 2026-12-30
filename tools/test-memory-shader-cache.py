#!/usr/bin/env python3
"""Exercise actual shader RAM cache code with colliding keys and threads."""
import os, subprocess, tempfile, sys
from pathlib import Path
s=Path(sys.argv[1] if len(sys.argv)>1 else "madeira-d3d12/src/pe/madeira_d3d12.c").read_text()
body=s[s.index("struct mad_sc_ram {"):s.index("/* madeira-doge: SHADER PACK")]
assert 'shader-ram-evict' in body
header=r'''
#define _XOPEN_SOURCE 700
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <pthread.h>
typedef uint64_t UINT64; typedef uint32_t UINT32; typedef size_t SIZE_T;
typedef int32_t LONG; typedef int64_t LONG64; typedef pthread_rwlock_t SRWLOCK;
#define SRWLOCK_INIT PTHREAD_RWLOCK_INITIALIZER
#define AcquireSRWLockExclusive(l) pthread_rwlock_wrlock(l)
#define AcquireSRWLockShared(l) pthread_rwlock_rdlock(l)
#define ReleaseSRWLockExclusive(l) pthread_rwlock_unlock(l)
#define ReleaseSRWLockShared(l) pthread_rwlock_unlock(l)
static LONG InterlockedIncrement(LONG*p){return __atomic_add_fetch(p,1,__ATOMIC_SEQ_CST);}
static LONG InterlockedExchange(LONG*p,LONG x){return __atomic_exchange_n(p,x,__ATOMIC_SEQ_CST);}
static LONG64 InterlockedExchange64(LONG64*p,LONG64 x){return __atomic_exchange_n(p,x,__ATOMIC_SEQ_CST);}
static LONG64 InterlockedCompareExchange64(LONG64*p,LONG64 x,LONG64 expected){__atomic_compare_exchange_n(p,&expected,x,0,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST);return expected;}
static int mode, mb=1;
static UINT64 tick, room=1000ull<<20, foot=4000ull<<20;
static int known=1;
struct madeira_ctl_args { uint32_t op,ret; UINT64 ptr,len; char name[160]; };
static UINT64 GetTickCount64(void){return __atomic_load_n(&tick,__ATOMIC_RELAXED);}
static void MadeiraCtl(struct madeira_ctl_args*a){assert(a->op==7);a->ret=known;a->ptr=foot;a->len=room;}
static long long mad_cfg_int_pe(const char*k,long long d){if(!strcmp(k,"shader-ram-evict"))return mode==1;if(!strcmp(k,"shader-ram-mb"))return mb;if(!strcmp(k,"shader-ram-pressure-mb"))return mode==3?512:0;return d;}
#define d3d12_log(...) ((void)0)
'''
tests=r'''
enum { N=128*1024 };
static void put(UINT64 k){
    unsigned char *b=malloc(N);assert(b);
    memset(b,(unsigned char)k,N);UINT64 key[2]={k,16382};mad_sc_ram_put(key,b,N);free(b);
}
static int get(UINT64 k){
    unsigned char*b=NULL;SIZE_T n=0;UINT64 key[2]={k,16382};
    int r=mad_sc_ram_get(key,&b,&n);
    if(r){assert(n==N);for(size_t i=0;i<n;i+=4093)assert(b[i]==(unsigned char)k);free(b);}
    return r;
}
static void *worker(void *arg){
    uintptr_t id=(uintptr_t)arg;
    for(unsigned j=0;j<200;j++){UINT64 k=100+id*200+j;put(k);get(k);get(7);}
    return NULL;
}
int main(int argc,char**argv){
    assert(argc==2);mode=atoi(argv[1]);if(mode==2)mb=0;
    for(UINT64 k=0;k<8;k++)put(k);
    if(mode==2){assert(!get(0));assert(!g_sc_ram_bytes);return 0;}
    for(UINT64 k=0;k<8;k++)assert(get(k));
    if(mode==3){
        tick=1000;room=400ull<<20;get(7);
        assert(g_sc_ram_soft_limit==256*1024 && g_sc_ram_bytes<=g_sc_ram_soft_limit);
        tick=2000;room=600ull<<20;get(7);assert(g_sc_ram_soft_limit==256*1024);
        tick=3000;known=0;room=1000ull<<20;get(7);assert(g_sc_ram_soft_limit==256*1024);
        tick=4000;known=1;get(7);assert(g_sc_ram_soft_limit==1024*1024);
        for(size_t i=0;i<MAD_SC_RAM_SLOTS;i++)free(g_sc_ram[i].blob);
        free(g_sc_ram);puts("shader RAM pressure budget/hysteresis PASS");return 0;
    }
    unsigned char*old=NULL;SIZE_T size=0;UINT64 key[2]={0,16382};assert(mad_sc_ram_get(key,&old,&size));
    put(8);
    assert(old[0]==0 && size==N);free(old);
    if(mode==1){unsigned hits=0;assert(get(8));for(UINT64 k=0;k<8;k++)hits+=get(k);assert(hits==7);}
    else{assert(!get(8));for(UINT64 k=0;k<8;k++)assert(get(k));}
    pthread_t t[4];for(uintptr_t i=0;i<4;i++)assert(!pthread_create(&t[i],NULL,worker,(void*)i));
    for(unsigned i=0;i<4;i++)assert(!pthread_join(t[i],NULL));
    assert(g_sc_ram_bytes<=g_sc_ram_limit && g_sc_ram_n<=8);
    LONG count=0;
    for(size_t i=0;i<MAD_SC_RAM_SLOTS;i++){
        struct mad_sc_ram* e=&g_sc_ram[i];if(e->blob){count++;assert(mad_sc_ram_slot(e->k0,e->k1)==e);assert(e->blob[0]==(unsigned char)e->k0);free(e->blob);}
    }
    assert(count==g_sc_ram_n && (LONG64)count*N==g_sc_ram_bytes);
    if(mode==1)assert(g_sc_ram_evictions>0);else assert(!g_sc_ram_evictions);
    free(g_sc_ram);
    puts("shader RAM cap/collision/concurrency PASS");
}
'''
with tempfile.TemporaryDirectory() as d:
    d=Path(d);(d/"test.c").write_text(header+body+tests)
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-O1","-g","-pthread",
                    "-fsanitize=address,undefined","-fno-omit-frame-pointer",str(d/"test.c"),"-o",str(d/"test")],check=True)
    for mode in range(4):
        subprocess.run([str(d/"test"),str(mode)],check=True)
print("PASS: default no eviction, optional clock, zero-cache, wraparound collisions, concurrent budget, real-signal policy")
