#!/usr/bin/env python3
"""Trim only idle D3D12 argument-ring chunks with a proven completed serial."""
from pathlib import Path
import argparse

HELPER=r'''/* DOGE ring pressure trim: opt-in, only the device's free pool. Never
 * release parked/in-flight/list-owned chunks, unknown/zero serials, or a
 * device without a completion event. Two additional completed batches give
 * Metal teardown the same grace used by the existing texture heap reclaim. */
#define DOGE_RING_KEEP 32u
#define DOGE_RING_TRIM_MAX 128u
static LONG g_ring_trim_mb = -1, g_ring_trim_pressure, g_ring_trim_faulted;
static LONG64 g_ring_trim_last_probe, g_ring_trim_released;
static int mad_ring_pressure(void) {
    LONG p=InterlockedCompareExchange(&g_ring_trim_mb,-1,-1);
    LONG64 now, previous;
    struct madeira_ctl_args a;
    if (p < 0) {
        long long v=mad_cfg_int_pe("ring-pressure-trim-mb",0);
        long long common=mad_cfg_int_pe("memory-shared-room-mb",0);
        p=v>=128 && v<=2048 ? (LONG)v : 0;
        if (p && common>=128 && common<=2048 && common>p) p=(LONG)common;
        InterlockedCompareExchange(&g_ring_trim_mb,p,-1);
        p=InterlockedCompareExchange(&g_ring_trim_mb,-1,-1);
    }
    if (!p) return 0;
    now=(LONG64)GetTickCount64();
    previous=InterlockedCompareExchange64(&g_ring_trim_last_probe,-1,-1);
    if (!previous || now-previous>=250) {
        if (InterlockedCompareExchange64(&g_ring_trim_last_probe,now,previous)==previous) {
            memset(&a,0,sizeof a); a.op=7; MadeiraCtl(&a);
            if (InterlockedCompareExchange64(&g_ring_trim_last_probe,-1,-1)==now) {
                LONG next=InterlockedCompareExchange(&g_ring_trim_pressure,0,0);
                if (!a.ret || !a.ptr) next=0; /* unknown: no destructive action */
                else if (a.len<((UINT64)p<<20)) next=1;
                else if (a.len>((UINT64)(p+128)<<20)) next=0;
                InterlockedExchange(&g_ring_trim_pressure,next);
            }
        }
    }
    return InterlockedCompareExchange(&g_ring_trim_pressure,0,0);
}
/* Caller holds ring_lock. Only pool-owned handles can be detached. Their
 * serial is kept when a completed retired chunk enters the free pool; direct
 * returns (serial=0) are not eligible. Release outside the lock. */
static unsigned mad_ring_trim_completed_locked(struct mad_device *d, UINT64 done, obj_handle_t *release) {
    unsigned i=0, n=0;
    if (!d->gpu_event || done==~(UINT64)0 ||
        InterlockedCompareExchange(&g_ring_trim_faulted,0,0) ||
        InterlockedCompareExchange(&g_cb_errors,0,0) ||
        InterlockedCompareExchange(&d->queue_poisoned,0,0) ||
        InterlockedCompareExchange(&d->queues_recreated,0,0) ||
        InterlockedCompareExchange64(&d->gpu_serial_failed,0,0)) return 0;
    while (i<d->nring_pool && d->nring_pool>DOGE_RING_KEEP && n<DOGE_RING_TRIM_MAX) {
        const struct mad_ringchunk *c=&d->ring_pool[i];
        if (c->buf && c->serial && done>=c->serial && done-c->serial>=2) {
            release[n++]=c->buf;
            d->ring_pool[i]=d->ring_pool[--d->nring_pool];
        } else ++i;
    }
    return n;
}
'''

def once(s,old,new):
    if s.count(old)!=1: raise ValueError("unexpected ring anchor "+old[:120])
    return s.replace(old,new,1)

def patch(s):
    if "/* DOGE ring pressure trim:" in s:
        assert s.count("mad_ring_trim_completed_locked(")==2
        return s
    start=s.index("static int mad_ring_chunk_get(")
    end=s.index("static void mad_ring_retire(",start)
    b=s[start:end]
    b=once(b,"    int got = 0;\n    EnterCriticalSection(&d->ring_lock);",
r'''    int got = 0;
    unsigned release_n = 0, release_i;
    obj_handle_t release[DOGE_RING_TRIM_MAX];
    int trim = mad_ring_pressure();
    EnterCriticalSection(&d->ring_lock);''')
    b=once(b,"    if (d->nring_pool) { *out = d->ring_pool[--d->nring_pool]; got = 1; }",
r'''    if (trim && d->nring_pool > DOGE_RING_KEEP && d->gpu_event)
        release_n=mad_ring_trim_completed_locked(d,mad_gpu_completed(d),release);
    if (d->nring_pool) { *out = d->ring_pool[--d->nring_pool]; got = 1; }''')
    b=once(b,"    LeaveCriticalSection(&d->ring_lock);\n    if (got) return 1;",
r'''    LeaveCriticalSection(&d->ring_lock);
    for (release_i=0;release_i<release_n;++release_i) NSObject_release(release[release_i]);
    if (release_n) {
        LONG64 total=InterlockedExchangeAdd64(&g_ring_trim_released,release_n)+release_n;
        if (total<=DOGE_RING_TRIM_MAX || (total/1024)!=(total-release_n)/1024)
            d3d12_log("[madeira-d3d12] DOGE ring trim: %u idle chunks, %lld KB cumulative\n",
                      release_n,(long long)(total*(MAD_ARG_RING_BYTES>>10)));
    }
    if (got) return 1;''')
    s=s[:start]+HELPER+b+s[end:]
    return once(s, '    if (!InterlockedExchange(&d->queue_poisoned, 0)) return;\n    nq = MTLDevice_newCommandQueue(d->mtl_device, 64);',
                '    if (!InterlockedExchange(&d->queue_poisoned, 0)) return;\n    InterlockedExchange(&g_ring_trim_faulted,1); /* never trim after queue replacement */\n    nq = MTLDevice_newCommandQueue(d->mtl_device, 64);')

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    a=p.parse_args();s=a.source.read_text();n=patch(s);assert patch(n)==n
    if n!=s:a.source.write_text(n)
    print("DOGE idle ring pressure trim: "+("patched" if n!=s else "already patched"))
