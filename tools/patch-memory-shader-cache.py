#!/usr/bin/env python3
"""Bound the shader RAM cache and optionally evict cold entries (clock policy)."""
from pathlib import Path
import argparse

NEW = r'''struct mad_sc_ram { UINT64 k0, k1; unsigned char *blob; UINT32 size; LONG recent; };
enum { MAD_SC_RAM_SLOTS = 16384 };
static struct mad_sc_ram *g_sc_ram; static SRWLOCK g_sc_ram_lock = SRWLOCK_INIT;
static LONG64 g_sc_ram_bytes, g_sc_ram_limit = -1; static LONG g_sc_ram_n, g_sc_ram_hits;
static int g_sc_ram_evict;
static SIZE_T g_sc_ram_hand;
static LONG64 g_sc_ram_evictions;
static LONG64 g_sc_ram_soft_limit, g_sc_ram_last_probe;
static unsigned g_sc_ram_pressure_mb;
static struct mad_sc_ram *mad_sc_ram_slot(UINT64 k0, UINT64 k1) {
    SIZE_T i, n;
    for (i = (SIZE_T)(k1 & (MAD_SC_RAM_SLOTS - 1)), n = 0; n < MAD_SC_RAM_SLOTS; i = (i + 1) & (MAD_SC_RAM_SLOTS - 1), n++)
        if (!g_sc_ram[i].blob || (g_sc_ram[i].k0 == k0 && g_sc_ram[i].k1 == k1)) return &g_sc_ram[i];
    return NULL;
}
/* Only called under the exclusive lock. Backshift a linear-probe cluster
 * rather than leave a hole or an ever-growing tombstone chain. */
static void mad_sc_ram_remove(SIZE_T hole) {
    const SIZE_T mask = MAD_SC_RAM_SLOTS - 1;
    SIZE_T i = (hole + 1) & mask;
    g_sc_ram_bytes -= g_sc_ram[hole].size;
    g_sc_ram_n--;
    free(g_sc_ram[hole].blob);
    while (g_sc_ram[i].blob) {
        SIZE_T home = (SIZE_T)g_sc_ram[i].k1 & mask;
        if (((i - home) & mask) > ((hole - home) & mask)) {
            g_sc_ram[hole] = g_sc_ram[i];
            hole = i;
        }
        i = (i + 1) & mask;
    }
    memset(&g_sc_ram[hole], 0, sizeof g_sc_ram[hole]);
}
/* Second chance: hits set recent under a shared lock; the write lock
 * prevents a hit from racing an eviction. Never returns a cache-owned
 * pointer to its caller, so freeing an entry cannot invalidate a shader. */
static int mad_sc_ram_evict_one(void) {
    SIZE_T n;
    for (n = 0; n < 2u * MAD_SC_RAM_SLOTS; n++) {
        SIZE_T i = g_sc_ram_hand;
        struct mad_sc_ram *e = &g_sc_ram[i];
        g_sc_ram_hand = (i + 1) & (MAD_SC_RAM_SLOTS - 1);
        if (!e->blob) continue;
        if (e->recent) { e->recent = 0; continue; }
        mad_sc_ram_remove(i);
        ++g_sc_ram_evictions;
        return 1;
    }
    return 0;
}
static int mad_sc_ram_init(void) {
    int enabled;
    LONG64 limit = InterlockedCompareExchange64(&g_sc_ram_limit, -1, -1);
    if (limit >= 0) return limit > 0;
    AcquireSRWLockExclusive(&g_sc_ram_lock);
    if (g_sc_ram_limit < 0) {
        int mb = (int)mad_cfg_int_pe("shader-ram-mb", 48);
        if (mb < 0) mb = 0; if (mb > 256) mb = 256;
        if (mb && !(g_sc_ram = calloc(MAD_SC_RAM_SLOTS, sizeof *g_sc_ram))) mb = 0;
        g_sc_ram_evict = mad_cfg_int_pe("shader-ram-evict", 0) == 1;
        {
            long long p = mad_cfg_int_pe("shader-ram-pressure-mb", 0);
            g_sc_ram_pressure_mb = p >= 128 && p <= 2048 ? (unsigned)p : 0;
        }
        g_sc_ram_soft_limit = (LONG64)mb << 20;
        InterlockedExchange64(&g_sc_ram_limit, (LONG64)mb << 20);
        d3d12_log("[madeira-d3d12] shader cache entries kept in memory: up to %d MB (madeira.cfg shader-ram-mb)\n", mb);
        if (g_sc_ram_evict) d3d12_log("[madeira-d3d12] DOGE shader RAM clock eviction ON\n");
    }
    enabled = g_sc_ram_limit > 0;
    ReleaseSRWLockExclusive(&g_sc_ram_lock);
    return enabled;
}
/* Reuse the real process-headroom signal already available to DXMT (op 7).
 * No host memory report changes. No lock held across the bridge call. */
static void mad_sc_ram_pressure_poll(void) {
    struct madeira_ctl_args a;
    LONG64 previous, now, target;
    if (!g_sc_ram_pressure_mb) return;
    now = (LONG64)GetTickCount64();
    previous = InterlockedCompareExchange64(&g_sc_ram_last_probe, -1, -1);
    if (now - previous < 1000 || InterlockedCompareExchange64(&g_sc_ram_last_probe, now, previous) != previous) return;
    memset(&a, 0, sizeof a); a.op = 7; MadeiraCtl(&a);
    if (!a.ret || !a.ptr) return; /* unknown/remote mode: retain current budget */
    AcquireSRWLockExclusive(&g_sc_ram_lock);
    if (InterlockedCompareExchange64(&g_sc_ram_last_probe, -1, -1) != now) {
        ReleaseSRWLockExclusive(&g_sc_ram_lock);
        return;
    }
    target = g_sc_ram_soft_limit;
    if (a.len < ((UINT64)g_sc_ram_pressure_mb << 20)) target = g_sc_ram_limit / 4;
    else if (a.len > ((UINT64)(g_sc_ram_pressure_mb + 128) << 20)) target = g_sc_ram_limit;
    if (target != g_sc_ram_soft_limit) {
        g_sc_ram_soft_limit = target;
        while (g_sc_ram_bytes > target)
            if (!mad_sc_ram_evict_one()) break;
        d3d12_log("[madeira-d3d12] DOGE shader RAM pressure: room %llu MB, budget %lld KB, cached %lld KB\n",
                  (unsigned long long)(a.len >> 20), (long long)(target >> 10), (long long)(g_sc_ram_bytes >> 10));
    }
    ReleaseSRWLockExclusive(&g_sc_ram_lock);
}
static int mad_sc_ram_get(const UINT64 key[2], unsigned char **blob_out, SIZE_T *size_out) {
    struct mad_sc_ram *e; unsigned char *copy = NULL; SIZE_T size = 0;
    LONG64 bytes = 0, evictions = 0; LONG entries = 0;
    if (!mad_sc_ram_init()) return 0;
    mad_sc_ram_pressure_poll();
    AcquireSRWLockShared(&g_sc_ram_lock);
    e = mad_sc_ram_slot(key[0], key[1]);
    if (e && e->blob && (copy = malloc(e->size))) {
        memcpy(copy, e->blob, e->size); size = e->size;
        if (g_sc_ram_evict) InterlockedExchange(&e->recent, 1);
    }
    entries = g_sc_ram_n; bytes = g_sc_ram_bytes; evictions = g_sc_ram_evictions;
    ReleaseSRWLockShared(&g_sc_ram_lock);
    if (!copy) return 0;
    *blob_out = copy; *size_out = size;
    {
        LONG n = InterlockedIncrement(&g_sc_ram_hits);
        if (n == 1 || !(n % 4000))
            d3d12_log("[madeira-d3d12] shader cache in memory: %ld reads served, %ld entries, %lld KB, %lld evictions\n", (long)n, (long)entries, (long long)(bytes >> 10), (long long)evictions);
    }
    return 1;
}
static void mad_sc_ram_put(const UINT64 key[2], const unsigned char *blob, SIZE_T size) {
    struct mad_sc_ram *e; unsigned char *copy;
    if (!size || size > (128u << 10) || !mad_sc_ram_init()) return;
    mad_sc_ram_pressure_poll();
    AcquireSRWLockExclusive(&g_sc_ram_lock);
    if ((LONG64)size > g_sc_ram_soft_limit) { ReleaseSRWLockExclusive(&g_sc_ram_lock); return; }
    e = mad_sc_ram_slot(key[0], key[1]);
    if (!e || e->blob) { ReleaseSRWLockExclusive(&g_sc_ram_lock); return; }
    /* Check the budget under the same lock as insertion, including default
     * mode: formerly concurrent writers could pass a stale cap precheck. */
    while (g_sc_ram_bytes > g_sc_ram_soft_limit - (LONG64)size || g_sc_ram_n >= MAD_SC_RAM_SLOTS * 3 / 4) {
        if (!g_sc_ram_evict || !mad_sc_ram_evict_one()) { ReleaseSRWLockExclusive(&g_sc_ram_lock); return; }
    }
    e = mad_sc_ram_slot(key[0], key[1]);
    if (e && !e->blob && (copy = malloc(size))) {
        memcpy(copy, blob, size);
        e->k0 = key[0]; e->k1 = key[1]; e->blob = copy; e->size = (UINT32)size; e->recent = 1;
        g_sc_ram_bytes += (LONG64)size; g_sc_ram_n++;
    }
    ReleaseSRWLockExclusive(&g_sc_ram_lock);
}
'''

def patch(s):
    start = s.index("struct mad_sc_ram {")
    end = s.index("/* madeira-doge: SHADER PACK", start)
    b = s[start:end]
    if b == NEW:
        return s
    if ("g_sc_ram_evictions" in b or "g_sc_ram_bytes + (LONG64)size > g_sc_ram_limit" not in b
            or b.count("struct mad_sc_ram {") != 1):
        raise ValueError("unexpected shader RAM cache source")
    return s[:start] + NEW + s[end:]
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path, nargs="?", default=Path("madeira-d3d12/src/pe/madeira_d3d12.c"))
    args = ap.parse_args()
    old = args.source.read_text()
    new = patch(old)
    assert patch(new) == new
    if old != new:
        args.source.write_text(new)
    print("shader RAM clock cache: " + ("patched" if old != new else "already patched"))
if __name__ == "__main__":
    main()
