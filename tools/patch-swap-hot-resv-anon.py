#!/usr/bin/env python3
"""Bounded anonymous placement of newly-created, repeatedly decommitted FF7 heap-sized reservations."""
import argparse
from pathlib import Path

MARKER = "static int doge_hot_resv_claim("
HELPER = r'''
/* DOGE FF7 #977: a 0xfd0000-byte reserve-only guest allocation at
 * 0x7205800000 contains the repeatedly decommitted 0x72061b0000 range
 * sampled in the log. Replacing a live file mapping risks invalidating
 * aliases. Instead, optionally leave at most TWO matching fresh reserves
 * anonymous from the start, with an irreversible 32 MiB cumulative cap.
 * No existing mappings moved, no more F_PUNCHHOLE for these reserves;
 * usual decommit-as-zero path still runs. The address is NOT hardcoded.
 * Pressure/room admission is checked before claim. Once admitted, keep
 * the exact view anonymous to avoid reintroducing file mapping or a
 * partial alias on recommits under pressure; no refill on release.
 * All callers are under virtual_mutex. Other allocations and the wire
 * gate are unchanged. */
#define DOGE_HOT_RESV_SIZE ((size_t)0xfd0000)
#define DOGE_HOT_RESV_CAP (32ull << 20)
#define DOGE_HOT_RESV_SLOTS 2
static struct { struct file_view *view; void *base; size_t size; } doge_hot_resv_views[DOGE_HOT_RESV_SLOTS];
static uint64_t doge_hot_resv_spent;

static void doge_hot_resv_forget( struct file_view *view )
{
    unsigned i;
    if (!doge_hot_resv_spent) return;
    for (i = 0; i < DOGE_HOT_RESV_SLOTS; ++i)
        if (doge_hot_resv_views[i].view == view) doge_hot_resv_views[i].view = NULL;
}

static int doge_hot_resv_claim( struct file_view *view, unsigned int vprot )
{
    static int on = -1;
    unsigned i;
    uintptr_t b = (uintptr_t)view->base;
    if (on < 0)
    {
        const char *e = getenv( "MADEIRA_SWAP_HOT_RESV_ANON" );
        on = e && !strcmp( e, "1" );
    }
    if (!on || !(vprot & VPROT_WRITE) || (vprot & VPROT_COMMITTED) ||
        view->size != DOGE_HOT_RESV_SIZE ||
        doge_hot_resv_spent > DOGE_HOT_RESV_CAP - view->size ||
        b < 0x7000000000ull || b > 0x7400000000ull - view->size ||
        !ios_swap_proc_is_game() || ios_swap_is_fexjit( b, view->size ) ||
        !doge_bulk_room_now( DOGE_HOT_RESV_CAP - doge_hot_resv_spent ))
        return 0;
    for (i = 0; i < DOGE_HOT_RESV_SLOTS; ++i)
        if (!doge_hot_resv_views[i].view) break;
    if (i == DOGE_HOT_RESV_SLOTS) return 0;
    doge_hot_resv_views[i].view = view;
    doge_hot_resv_views[i].base = view->base;
    doge_hot_resv_views[i].size = view->size;
    doge_hot_resv_spent += view->size;
    dprintf( 2, "[swap] DOGE hot reserve anonymous %p+0x%zx (%llu KiB cumulative of 32768 KiB)\n",
             view->base, view->size, (unsigned long long)(doge_hot_resv_spent >> 10) );
    return 1;
}

static int doge_hot_resv_keep( struct file_view *view, void *base, size_t size, unsigned int vprot )
{
    unsigned i;
    if (!doge_hot_resv_spent) return 0;
    for (i = 0; i < DOGE_HOT_RESV_SLOTS; ++i)
    {
        uintptr_t b, v;
        if (doge_hot_resv_views[i].view != view) continue;
        if (doge_hot_resv_views[i].base != view->base || doge_hot_resv_views[i].size != view->size)
        { doge_hot_resv_views[i].view = NULL; return 0; }
        b = (uintptr_t)base; v = (uintptr_t)view->base;
        if (!(vprot & VPROT_WRITE) || !size || b < v || b - v >= view->size || size > view->size - (b - v))
            return 0;
        return 1;
    }
    return 0;
}
'''

def once(s, a, b):
    if s.count(a) != 1:
        raise ValueError("unexpected anchor: " + a[:100])
    return s.replace(a, b, 1)

def patch(s):
    if MARKER in s:
        if s.count(MARKER) != 1 or s.count("doge_hot_resv_forget( view );") != 2 or s.count("if (doge_hot_resv_claim( view, vprot )) return 1;") != 1:
            raise ValueError("inconsistent hot-reserve patch")
        return s
    s = once(s, "static void doge_bulk_forget( struct file_view *view );",
                "static void doge_bulk_forget( struct file_view *view );\nstatic void doge_hot_resv_forget( struct file_view *view );")
    s = once(s, "    doge_bulk_forget( view );\n    ios_swap_release_range",
                "    doge_hot_resv_forget( view );\n    doge_bulk_forget( view );\n    ios_swap_release_range")
    s = once(s, "/* A fresh commit (MEM_COMMIT, with or without MEM_RESERVE) of [base, base+size).",
                HELPER + "/* A fresh commit (MEM_COMMIT, with or without MEM_RESERVE) of [base, base+size).")
    s = once(s, "    if (why == IOS_SW_BACKED && doge_bulk_keep( view, base, size, vprot )) return;",
                "    if (why == IOS_SW_BACKED && doge_hot_resv_keep( view, base, size, vprot )) return;\n"
                "    if (why == IOS_SW_BACKED && doge_bulk_keep( view, base, size, vprot )) return;")
    s = once(s, "    doge_bulk_forget( view );   /* new or parked/reused reservation */",
                "    doge_hot_resv_forget( view );   /* new or parked/reused reservation */\n"
                "    doge_bulk_forget( view );   /* new or parked/reused reservation */")
    s = once(s, "    if (doge_bulk_claim( view, vprot )) return 1;",
                "    if (doge_hot_resv_claim( view, vprot )) return 1;\n    if (doge_bulk_claim( view, vprot )) return 1;")
    return s

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", nargs="?", type=Path, default=Path("build/ntdll-unix/virtual_ios.c"))
    p = ap.parse_args().source
    s = p.read_text()
    n = patch(s)
    assert patch(n) == n
    if n != s: p.write_text(n)
    print("DOGE hot reserve anonymous: " + ("patched" if n != s else "already patched"))
