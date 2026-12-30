#!/usr/bin/env python3
"""Opt-in bounded deferred swap hole punches; never release partially zeroed ranges."""
import argparse
from pathlib import Path

MARKER = "static int doge_swap_punch_deferred_range("
HELPER = r'''
/* The release worker owns an already-given-back range. FF7 #960 measured
 * a 64 MiB punch holding the residency gate for 16 s. Slice only this path,
 * not in-place decommit or synchronous fallback under virtual_mutex.
 * Do not publish any bytes to the free list until every slice succeeds.
 * A pause outside both locks gives a pending residency commit a chance
 * to acquire the existing gate. APFS latency is not bounded by slice size. */
static uint64_t doge_swap_punch_chunk_bytes( const char *e, uint64_t page )
{
    uint64_t kb = 0;
    if (!e || !*e || !page) return 0;
    for (; *e; ++e)
    {
        if (*e < '0' || *e > '9') return 0;
        kb = kb * 10 + (unsigned)(*e - '0');
        if (kb > 16384) return 0;
    }
    if (kb < 64 || ((kb << 10) % page)) return 0;
    return kb << 10;
}

static int doge_swap_punch_deferred_range( uint64_t off, uint64_t len, uint64_t chunk )
{
    if (!chunk || len <= chunk || (off & host_page_mask) ||
        (len & host_page_mask) || (chunk & host_page_mask) || off > UINT64_MAX - len)
        return ios_swap_punch_timed( off, len, "deferred" );
    while (len)
    {
        uint64_t part = len < chunk ? len : chunk;
        int rc = ios_swap_punch_timed( off, part, "deferred slice" );
        if (rc) return rc;
        off += part;
        len -= part;
        if (len)
        {
            struct timespec pause = { 0, 1000000 };
            nanosleep( &pause, NULL ); /* no virtual lock or wire gate held */
        }
    }
    return 0;
}

'''
def once(s, a, b):
    if s.count(a) != 1:
        raise ValueError("unexpected anchor: " + a)
    return s.replace(a, b, 1)

def patch(s):
    if MARKER in s:
        if s.count(MARKER) != 1 or s.count("rc = doge_swap_punch_deferred_range( off, len, chunk );") != 1:
            raise ValueError("inconsistent slice patch")
        return s
    a = "static void *ios_swap_punch_thread( void *arg )\n{\n    sigset_t all;"
    s = once(s, a, HELPER + a + '\n    const uint64_t chunk = doge_swap_punch_chunk_bytes( getenv( "MADEIRA_SWAP_PUNCH_CHUNK_KB" ), host_page_mask + 1 );\n'
             '    if (chunk) dprintf( 2, "[swap] DOGE deferred punch slice: %llu KB (whole-range reuse only)\\n", (unsigned long long)(chunk >> 10) );')
    s = once(s, 'rc = ios_swap_punch_timed( off, len, "deferred" );',
             'rc = doge_swap_punch_deferred_range( off, len, chunk );')
    return s

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", nargs="?", type=Path, default=Path("build/ntdll-unix/virtual_ios.c"))
    path = ap.parse_args().source
    old = path.read_text()
    new = patch(old)
    assert patch(new) == new
    if old != new: path.write_text(new)
    print("deferred punch slice: " + ("patched" if old != new else "already patched"))
