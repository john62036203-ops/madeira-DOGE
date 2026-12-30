#!/usr/bin/env python3
"""Actual patched helpers tested with synthetic Apple room/pressure samples."""
import os, subprocess, tempfile, sys
from pathlib import Path
s=Path(sys.argv[1] if len(sys.argv)>1 else "build/ntdll-unix/virtual_ios.c").read_text()
helper=s[s.index("#define DOGE_BULK_MB"):s.index("/* A fresh commit (MEM_COMMIT")]
assert s.count("doge_bulk_forget( view );")==2
assert s.count("doge_bulk_claim( view, vprot )")==1
assert s.index("doge_bulk_claim( view, vprot )")>s.index("if (ios_swap_n && ios_swap_overlaps( view->base, view->size ))")
assert "why == IOS_SW_BACKED && doge_bulk_keep( view, base, size, vprot )" in s
header=r'''
#define _POSIX_C_SOURCE 200809L
#define __APPLE__ 1
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
#define VPROT_WRITE 2
#define VPROT_COMMITTED 4
struct file_view { void *base; size_t size; };
static uint64_t app,spare;
static int ios_pool_pressure, game=1, fex;
static unsigned room_calls;
static size_t os_proc_available_memory(void) { room_calls++; return app; }
static uint64_t ios_pool_system_spare(void) { return spare; }
static int ios_swap_proc_is_game(void) { return game; }
static int ios_swap_is_fexjit(uintptr_t b,size_t n) {(void)b;(void)n;return fex;}
'''
tail=r'''
#define MB DOGE_BULK_MB
int main(int argc, char **argv) {
    (void)argc;
    const size_t first=0x7090000, second=0x7080000;
    struct file_view v={(void*)0x7307730000ull,first}, w={(void*)0x730e7c0000ull,second};
    assert(doge_bulk_budget(NULL)==0 && doge_bulk_budget("129")==0 && doge_bulk_budget("128x")==0);
    assert(doge_bulk_budget("128")==128*MB && doge_bulk_budget("256")==256*MB);
    app=1200*MB; spare=1100*MB;
    assert(!doge_bulk_rooms(128*MB,0,spare,0));
    assert(!doge_bulk_rooms(128*MB,app,0,0));
    assert(!doge_bulk_rooms(128*MB,app,spare,1));
    assert(doge_bulk_rooms(128*MB,app,spare,0));
    if (!strcmp(argv[1],"off")) {
        assert(!doge_bulk_claim(&v,VPROT_WRITE)); assert(!room_calls); assert(!doge_bulk_keep(&v,v.base,v.size,VPROT_WRITE)); return 0;
    }
    if (!strcmp(argv[1],"two")) {
        app=2048*MB;spare=2048*MB;
        assert(doge_bulk_claim(&v,VPROT_WRITE)); assert(doge_bulk_claim(&w,VPROT_WRITE));
        assert(doge_bulk_spent==first+second);
        doge_bulk_forget(&v); assert(!doge_bulk_claim(&v,VPROT_WRITE)); return 0;
    }
    struct file_view small={(void*)0x7300000000ull,64*MB};
    assert(!doge_bulk_claim(&small,VPROT_WRITE)); assert(!doge_bulk_claim(&v,0));
    game=0; assert(!doge_bulk_claim(&v,VPROT_WRITE)); game=1;
    ios_pool_pressure=2; assert(!doge_bulk_claim(&v,VPROT_WRITE)); ios_pool_pressure=0;
    fex=1; assert(!doge_bulk_claim(&v,VPROT_WRITE)); fex=0;
    assert(doge_bulk_claim(&v,VPROT_WRITE)); assert(doge_bulk_spent==first);
    assert(!doge_bulk_claim(&w,VPROT_WRITE)); /* cumulative cap 128 MiB */
    assert(doge_bulk_keep(&v,(void*)((uintptr_t)v.base+65536),65536,VPROT_WRITE));
    assert(!doge_bulk_keep(&v,v.base,first+1,VPROT_WRITE));
    assert(!doge_bulk_keep(&w,w.base,first,VPROT_WRITE));
    if (!strcmp(argv[1],"split")) {
        v.size-=65536; assert(!doge_bulk_keep(&v,v.base,65536,VPROT_WRITE)); v.size=first;
    } else {
        ios_pool_pressure=1;
        assert(!doge_bulk_keep(&v,v.base,65536,VPROT_WRITE));
        ios_pool_pressure=0;
    }
    assert(!doge_bulk_keep(&v,v.base,65536,VPROT_WRITE)); /* no re-entry */
    doge_bulk_forget(&v); assert(!doge_bulk_claim(&v,VPROT_WRITE)); /* no budget refill */
    return 0;
}
'''
with tempfile.TemporaryDirectory() as td:
    p=Path(td); (p/"test.c").write_text(header+helper+tail); exe=p/"test"
    subprocess.run([os.environ.get("CC","clang"),"-std=c11","-Wall","-Wextra","-Werror","-fsanitize=address,undefined","-g",str(p/"test.c"),"-o",str(exe)],check=True)
    for mode,e in [("off","0"),("pressure","128"),("split","128"),("two","256")]:
        subprocess.run([str(exe),mode],check=True,env={**os.environ,"MADEIRA_SWAP_BULK_ANON_MB":e,"ASAN_OPTIONS":"detect_leaks=0"})
    print("DOGE bulk anonymous PASS: default off, pressure/unknown, exact size, cumulative 128/256 MiB, split/release and fresh commit fallback")
