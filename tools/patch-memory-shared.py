#!/usr/bin/env python3
"""One opt-in effective headroom signal for Wine swap and DXMT / D3D12 consumers."""
from pathlib import Path
import argparse

# Inlined in the two independently built native translation units; one
# implementation, not two subtly different formulas. No guest memory API
# reporting changes and no shared mutable quota across threads/processes.
HELPER = r'''/* DOGE shared headroom (memory-shared-room-mb): same measured local
 * process room and physical RAM reserve in both native consumers. */
static uint64_t doge_shared_physical_cap(void) {
    static uint64_t cached = 1; /* sentinel: 0 means no physical cap */
    uint64_t cap = __atomic_load_n(&cached, __ATOMIC_ACQUIRE);
    if (cap == 1) {
        uint64_t mem = 0; size_t len = sizeof mem;
        long long reserve = madeira_cfg_int("ram-reserve-mb", 1536);
        cap = 0;
        if (reserve > 0 && (uint64_t)reserve <= (UINT64_MAX >> 20) &&
            !sysctlbyname("hw.memsize", &mem, &len, NULL, 0) &&
            len == sizeof mem && mem > ((uint64_t)reserve << 20))
            cap = mem - ((uint64_t)reserve << 20);
        /* Avoid the sentinel even under an unexpected byte-sized cap. */
        if (cap == 1) cap = 0;
        __atomic_store_n(&cached, cap, __ATOMIC_RELEASE);
    }
    return cap;
}
static int doge_shared_measure(uint64_t raw, uint64_t footprint, uint64_t cap,
                               int *seen, uint64_t *room) {
    uint64_t physical;
    if (!footprint) return 0;
    if (raw) __atomic_store_n(seen, 1, __ATOMIC_RELAXED);
    else if (!__atomic_load_n(seen, __ATOMIC_RELAXED)) return 0;
    physical = cap ? (cap > footprint ? cap - footprint : 0) : UINT64_MAX;
    *room = raw < physical ? raw : physical; /* no overflow, real zero */
    return 1;
}
'''
def once(s, old, new):
    if s.count(old) != 1: raise ValueError("unexpected anchor: " + old[:100])
    return s.replace(old, new, 1)

def swap(s):
    marker="/* DOGE shared headroom (memory-shared-room-mb)"
    if marker in s:
        assert s.count(marker)==1 and "DOGE shared swap threshold" in s
        return s
    start=s.index("static size_t ios_swap_min_eff( void )")
    end=s.index("/* ml1291: the swap file",start)
    b=s[start:end]
    b=once(b,"static int sample_valid;", "static int sample_valid, shared_seen;")
    b=once(b,"static uint64_t low_room, burst, last_ns, hold_until, ring[10];",
      "static uint64_t low_room, burst, last_ns, hold_until, ring[10];\n    static int shared_room;")
    b=once(b,'        if (kb < 64) kb = 64;',r'''        long long common = madeira_cfg_int( "memory-shared-room-mb", 0 );
        if (common >= 128 && common <= 2048) {
            shared_room = 1;
            if (mb < common) mb = common; /* never relax a stronger existing threshold */
            dprintf( 2, "[swap] DOGE shared swap threshold %lld MB\n", mb );
        }
        if (kb < 64) kb = 64;''')
    b=once(b,"                sample_valid = fp != 0;",r'''                sample_valid = fp != 0;
                if (shared_room) {
                    extern size_t os_proc_available_memory( void );
                    sample_valid = doge_shared_measure((uint64_t)os_proc_available_memory(),
                                                         fp, doge_shared_physical_cap(), &shared_seen, &left);
                }''')
    # Preserve burst/critical protection when sample unavailable, but do not
    # interpret an uninitialised room value or allow it to raise normal floor.
    b=once(b,"                if ((left && left < low_room) ||\n                    (normal_min != ios_swap_min && sample_valid && !left)) why = 1;\n                else if (left && left > low_room + (128ull << 20) && now >= hold_until) low = 0;",
r'''                if ((!shared_room || sample_valid) &&
                    ((left && left < low_room) ||
                     ((shared_room || normal_min != ios_swap_min) && sample_valid && !left))) why = 1;
                else if ((!shared_room || sample_valid) && left && left > low_room + (128ull << 20) && now >= hold_until) low = 0;''')
    b=once(b,"    if (normal_min != ios_swap_min && !sample_valid) return ios_swap_min;",
           "    if (shared_room && !sample_valid) return low ? low_min : ios_swap_min;\n    if (normal_min != ios_swap_min && !sample_valid) return ios_swap_min;")
    # Log the effective metric, not the old raw one. Only on actual transitions.
    b=once(b,"            int was = low, why = 0;", "            int was = low, why = 0;\n            uint64_t logged_room = 0;")
    b=once(b,"                ring[ri % 10] = fp; ri++;","                logged_room = sample_valid ? left : 0;\n                ring[ri % 10] = fp; ri++;")
    b=once(b,"(unsigned long long)(vmi.limit_bytes_remaining >> 20),","(unsigned long long)((shared_room ? logged_room : vmi.limit_bytes_remaining) >> 20),")
    return s[:start]+"#ifdef __APPLE__\n"+HELPER+"#endif\n"+b+s[end:]

def shader(s):
    old='            g_sc_ram_pressure_mb = p >= 128 && p <= 2048 ? (unsigned)p : 0;'
    new=r'''            long long common = mad_cfg_int_pe("memory-shared-room-mb", 0);
            g_sc_ram_pressure_mb = p >= 128 && p <= 2048 ? (unsigned)p : 0;
            if (common >= 128 && common <= 2048 && (unsigned)common > g_sc_ram_pressure_mb)
                g_sc_ram_pressure_mb = (unsigned)common; /* DOGE shared shader threshold */'''
    if new in s: return s
    return once(s,old,new)

def winemetal(s):
    if "/* DOGE shared headroom (memory-shared-room-mb)" in s:
        assert "DOGE shared op7" in s
        return s
    mark="static NTSTATUS _madeira_ctl(void *args) {"
    s=once(s,mark,HELPER+"\n"+mark)
    old='    avail = madeira_avail_memory(foot);\n    if (!doge_headroom_valid(avail, foot, madeira_cfg_int("headroom-zero", 0) > 0)) break;\n    a->len = avail;'
    new=r'''    { /* DOGE shared op7: real zero, not a 1 MB placeholder. */
      long long common = madeira_cfg_int("memory-shared-room-mb", 0);
      if (common >= 128 && common <= 2048) {
        static int seen;
        if (!doge_shared_measure((uint64_t)os_proc_available_memory(), foot,
                                 doge_shared_physical_cap(), &seen, &avail)) break;
      } else {
        avail = madeira_avail_memory(foot);
        if (!doge_headroom_valid(avail, foot, madeira_cfg_int("headroom-zero", 0) > 0)) break;
      }
    }
    a->len = avail;'''
    return once(s,old,new)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("part",choices=["swap","shader","winemetal"])
    p.add_argument("source",type=Path)
    args=p.parse_args()
    fn=globals()[args.part]
    s=args.source.read_text(); n=fn(s); assert fn(n)==n
    if n!=s: args.source.write_text(n)
    print("DOGE shared "+args.part+": "+("patched" if n!=s else "already patched"))
if __name__=="__main__": main()
