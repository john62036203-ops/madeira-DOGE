#!/usr/bin/env python3
"""Bounded, opt-in anonymous placement for FF7-size bulk-copy reservations."""
from pathlib import Path
import argparse

HELPER = r'''
/* DOGE FF7 bulk-copy: #960 twice sampled UCRT memmove's native 32-byte loop.
 * One sampled store destination was inside a 112.56 MiB file-backed reserve.
 * Experimental only, default off. Keep at most the configured 128/256 MiB
 * cumulative reservation bytes anonymous; never replenish this budget.
 * All calls under virtual_mutex. No copying, page touches or changes to
 * existing mappings; on pressure fall back to ordinary fresh-commit rules. */
#define DOGE_BULK_MB (1ull << 20)
#define DOGE_BULK_SLOTS 4
static struct { struct file_view *view; void *base; size_t size; } doge_bulk_views[DOGE_BULK_SLOTS];
static uint64_t doge_bulk_spent;

static uint64_t doge_bulk_budget( const char *e )
{
    if (!e) return 0;
    if (!strcmp( e, "128" )) return 128 * DOGE_BULK_MB;
    if (!strcmp( e, "256" )) return 256 * DOGE_BULK_MB;
    return 0;
}
static int doge_bulk_rooms( uint64_t bytes, uint64_t app, uint64_t spare, int pressure )
{
    if (!bytes || bytes > 256 * DOGE_BULK_MB || pressure) return 0;
    return app >= 1024 * DOGE_BULK_MB + bytes && spare >= 768 * DOGE_BULK_MB + bytes;
}
static int doge_bulk_room_now( uint64_t bytes )
{
#ifdef __APPLE__
    extern size_t os_proc_available_memory( void );
    return doge_bulk_rooms( bytes, os_proc_available_memory(), ios_pool_system_spare(),
                            __atomic_load_n( &ios_pool_pressure, __ATOMIC_RELAXED ) );
#else
    return 0;
#endif
}

static void doge_bulk_forget( struct file_view *view )
{
    unsigned i;
    if (!doge_bulk_spent) return;
    for (i = 0; i < DOGE_BULK_SLOTS; ++i)
        if (doge_bulk_views[i].view == view) doge_bulk_views[i].view = NULL;
}

/* New, previously eligible broad reserve only. Restrict to the two nearby
 * observed FF7 allocations (0x7080000/0x7090000), not generic small objects. */
static int doge_bulk_claim( struct file_view *view, unsigned int vprot )
{
    static int initialized;
    static uint64_t budget;
    unsigned i;
    if (!initialized) { budget = doge_bulk_budget( getenv( "MADEIRA_SWAP_BULK_ANON_MB" ) ); initialized = 1; }
    if (!budget || !(vprot & VPROT_WRITE) || view->size < 112 * DOGE_BULK_MB || view->size > 114 * DOGE_BULK_MB ||
        doge_bulk_spent > budget || view->size > budget - doge_bulk_spent ||
        !ios_swap_proc_is_game() || !doge_bulk_room_now( budget - doge_bulk_spent ))
        return 0;
    /* Skip high/FEX arena even when its distinct steering switch allows it. */
    if ((uintptr_t)view->base >= 0x7c00000000ull || ios_swap_is_fexjit( (uintptr_t)view->base, view->size )) return 0;
    for (i = 0; i < DOGE_BULK_SLOTS; ++i) if (!doge_bulk_views[i].view) break;
    if (i == DOGE_BULK_SLOTS) return 0;
    doge_bulk_views[i].view = view;
    doge_bulk_views[i].base = view->base;
    doge_bulk_views[i].size = view->size;
    doge_bulk_spent += view->size;
    dprintf( 2, "[swap] DOGE bulk kept anonymous %p+0x%zx (committed=%u, %llu of %llu MiB cumulative)\n",
             view->base, view->size, !!(vprot & VPROT_COMMITTED),
             (unsigned long long)(doge_bulk_spent >> 20), (unsigned long long)(budget >> 20) );
    return 1;
}

/* Fresh eligible commits in the exact same surviving view. No override of
 * executable/guard/overlap checks. Never silently treat a split/reused view
 * as the original. If room is lost, forget it and use normal swap backing. */
static int doge_bulk_keep( struct file_view *view, void *base, size_t size, unsigned int vprot )
{
    unsigned i;
    if (!doge_bulk_spent) return 0;
    for (i = 0; i < DOGE_BULK_SLOTS; ++i)
    {
        uintptr_t b, v;
        if (doge_bulk_views[i].view != view) continue;
        if (doge_bulk_views[i].base != view->base || doge_bulk_views[i].size != view->size)
        { doge_bulk_views[i].view = NULL; return 0; }
        b = (uintptr_t)base; v = (uintptr_t)view->base;
        if (!(vprot & VPROT_WRITE) || b < v || b-v > view->size || size > view->size-(b-v)) return 0;
        if (!doge_bulk_room_now( size ))
        {
            doge_bulk_views[i].view = NULL;
            dprintf( 2, "[swap] DOGE bulk room lost %p+0x%zx, fresh commits return to swap\n", base, size );
            return 0;
        }
        return 1;
    }
    return 0;
}

'''
def once(s,a,b):
    if s.count(a)!=1: raise ValueError("unexpected anchor: "+a[:100])
    return s.replace(a,b,1)
def patch(s):
    if "static uint64_t doge_bulk_budget(" in s:
        if s.count("doge_bulk_claim( view, vprot )")!=1 or s.count("doge_bulk_forget( view );")!=2:
            raise ValueError("inconsistent bulk patch")
        return s
    a="static void ios_swap_release_range( void *base, size_t size, int copy_back );   /* ml1077 fwd-decls */"
    s=once(s,a,a+"\nstatic void doge_bulk_forget( struct file_view *view );")
    a="    ios_swap_release_range( view->base, view->size, 0 );   /* ml1077 */"
    s=once(s,a,"    doge_bulk_forget( view );\n"+a)
    a="/* A fresh commit (MEM_COMMIT, with or without MEM_RESERVE) of [base, base+size)."
    s=once(s,a,HELPER+a)
    a="    if (why == IOS_SW_BACKED) why = ios_swap_map( base, size, get_unix_prot( vprot | VPROT_COMMITTED ) );   /* ml1082 */"
    s=once(s,a,"    if (why == IOS_SW_BACKED && doge_bulk_keep( view, base, size, vprot )) return;\n"+a)
    a="    if (ios_swap_fd < 0 || !ios_swap_broad) return 0;\n    b = (uintptr_t)view->base;"
    s=once(s,a,"    doge_bulk_forget( view );   /* new or parked/reused reservation */\n"+a)
    a='    ios_swap_map_tag = " (whole reservation, ml1257)";'
    s=once(s,a,"    if (doge_bulk_claim( view, vprot )) return 1;\n"+a)
    return s
if __name__=="__main__":
    ap=argparse.ArgumentParser(); ap.add_argument("source",nargs="?",type=Path,default=Path("build/ntdll-unix/virtual_ios.c"))
    p=ap.parse_args().source; s=p.read_text(); n=patch(s); assert patch(n)==n
    if n!=s:p.write_text(n)
    print("DOGE bulk anonymous policy: "+("patched" if n!=s else "already patched"))
