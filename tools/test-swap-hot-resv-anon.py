#!/usr/bin/env python3
"""Compile the actual patched reservation/commit selection and exercise bounded policy."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(sys.argv[1] if len(sys.argv) > 1 else 'build/ntdll-unix/virtual_ios.c').read_text()
a = src.index('#define DOGE_HOT_RESV_SIZE')
b = src.index('/* A fresh commit (MEM_COMMIT', a)
helper = src[a:b]
def body(signature):
    a = src.index(signature + '\n{')
    b = src.index('\n}', a) + 2
    return src[a:b]
reserve = body('static int ios_swap_whole_resv( struct file_view *view, unsigned int vprot )')
commit = body('static void ios_swap_commit( void *base, size_t size, unsigned int vprot, struct file_view *view )')
delete = body('static void delete_view( struct file_view *view ) /* [in] View */')
assert delete.index('doge_hot_resv_forget( view );') < delete.index('ios_swap_release_range(')
assert reserve.index('doge_hot_resv_forget( view );') < reserve.index('if (ios_swap_fd < 0')
assert reserve.index('ios_swap_overlaps(') < reserve.index('doge_hot_resv_claim(') < reserve.index('ios_swap_map(')
assert commit.index('ios_swap_overlaps(') < commit.index('doge_hot_resv_keep(') < commit.index('ios_swap_map(')
assert src.count('doge_hot_resv_forget( view );') == 2
header = r'''
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#define VPROT_WRITE 1u
#define VPROT_COMMITTED 2u
#define VPROT_EXEC 4u
#define VPROT_WRITECOPY 8u
#define VPROT_GUARD 16u
#define VPROT_WRITEWATCH 32u
#define VPROT_PLACEHOLDER 64u
#define VPROT_FREE_PLACEHOLDER 128u
#define VPROT_SYSTEM 256u
#define VPROT_ARM64EC 512u
#define SEC_FILE 1024u
#define SEC_IMAGE 2048u
#define SEC_RESERVE 4096u
#define MB (1ull<<20)
struct file_view { void *base; size_t size; unsigned protect; };
static int game=1, fex, pressure, overlap, churn, valid=1, room_calls, maps, bulk_calls;
static uint64_t app=4096*MB, spare=2048*MB;
static int doge_bulk_room_now(uint64_t bytes) { room_calls++; return !pressure && app >= 1024*MB+bytes && spare >= 768*MB+bytes; }
static int ios_swap_proc_is_game(void) { return game; }
static int ios_swap_is_fexjit(uintptr_t b,size_t n) { (void)b;(void)n;return fex; }
static int ios_swap_fd=1, ios_swap_broad=1, ios_swap_v2=1, ios_swap_wide, ios_swap_n=1;
static uintptr_t ios_jit_rx_base_global, ios_jit_rw_base_global;
static size_t ios_jit_pool_size_global, ios_swap_resv_max=512*MB;
enum {IOS_SWK_PROT,IOS_SWK_VIEW,IOS_SWK_SMALL,IOS_SWK_BIG,IOS_SWK_FEXJIT,IOS_SWK_OVERLAP,IOS_SWK_CHURN};
static uint64_t ios_swap_skip_bytes[7],ios_swap_churn_skips,ios_swap_resv_n,ios_swap_resv_bytes,ios_swap_steer_taken;
enum {IOS_SW_BACKED=1,IOS_SW_SMALL,IOS_SW_PRESENT};
static struct { int resv; } ios_swap_ext[4];
static const char *ios_swap_map_tag;
static int is_view_valloc(struct file_view *v) { (void)v;return valid; }
static size_t ios_swap_min_eff(void) { return 256*1024; }
static int ios_swap_steered_now(void) { return 0; }
static int ios_swap_overlaps(void *b,size_t n) { (void)b;(void)n;return overlap; }
static int ios_swap_churny(size_t n) { (void)n;return churn; }
static int get_unix_prot(unsigned p) { return (int)p; }
static int ios_swap_map(void *b,size_t n,int p) { (void)b;(void)n;(void)p;maps++; return IOS_SW_BACKED; }
static void ios_swap_note(int why,size_t n) { (void)why;(void)n; }
static void ios_swap_tick(int force) { (void)force; }
static void doge_bulk_forget(struct file_view *view) { (void)view; }
static int doge_bulk_claim(struct file_view *view,unsigned p) { (void)view;(void)p;bulk_calls++;return 0; }
static int doge_bulk_keep(struct file_view *view,void *base,size_t size,unsigned p) { (void)view;(void)base;(void)size;(void)p;return 0; }
static int ios_swap_eligible(void *b,size_t n,unsigned p,struct file_view *v) { (void)b;(void)n;(void)p;(void)v;return 1; }
static void ios_swap_back(void *b,size_t n,unsigned p) { (void)b;(void)n;(void)p;maps++; }
static int ios_swap_smallmap_on(void) { return 0; }
static int ios_swap_why(void *b,size_t n,unsigned p,struct file_view *v) { (void)b;(void)n;(void)v;return (p&VPROT_WRITE) ? IOS_SW_BACKED : IOS_SW_SMALL; }
'''
test = r'''
int main(int argc,char **argv)
{
    (void)argc;
    struct file_view a={(void*)0x7204830000ull,DOGE_HOT_RESV_SIZE,0},
                     b={(void*)0x7205800000ull,DOGE_HOT_RESV_SIZE,0},
                     c={(void*)0x7280000000ull,DOGE_HOT_RESV_SIZE,0},
                     other={(void*)0x7300000000ull,DOGE_HOT_RESV_SIZE+65536,0};
    if (!strcmp(argv[1],"off"))
    {
        assert(ios_swap_whole_resv(&a,VPROT_WRITE) && maps==1 && bulk_calls==1);
        assert(!room_calls && !doge_hot_resv_spent);
        ios_swap_commit(a.base,65536,VPROT_WRITE,&a);
        assert(maps==2);
        return 0;
    }
    valid=0; assert(!ios_swap_whole_resv(&a,VPROT_WRITE)); valid=1;
    overlap=1; assert(!ios_swap_whole_resv(&a,VPROT_WRITE)); overlap=0;
    churn=1; assert(!ios_swap_whole_resv(&a,VPROT_WRITE)); churn=0;
    ios_swap_broad=0; assert(!ios_swap_whole_resv(&a,VPROT_WRITE)); ios_swap_broad=1;
    a.protect=SEC_FILE; assert(!ios_swap_whole_resv(&a,VPROT_WRITE)); a.protect=0;
    assert(!ios_swap_whole_resv(&a,VPROT_WRITE|VPROT_EXEC));
    assert(!doge_hot_resv_claim(&a,VPROT_WRITE|VPROT_COMMITTED));
    assert(!doge_hot_resv_claim(&other,VPROT_WRITE));
    game=0; assert(!doge_hot_resv_claim(&a,VPROT_WRITE)); game=1;
    fex=1; assert(!doge_hot_resv_claim(&a,VPROT_WRITE)); fex=0;
    pressure=1; assert(!doge_hot_resv_claim(&a,VPROT_WRITE)); pressure=0;
    app=0; assert(!doge_hot_resv_claim(&a,VPROT_WRITE)); app=4096*MB;
    spare=0; assert(!doge_hot_resv_claim(&a,VPROT_WRITE)); spare=2048*MB;
    a.base=(void*)0x6fffffffffull;assert(!doge_hot_resv_claim(&a,VPROT_WRITE));
    a.base=(void*)0x73fff00000ull;assert(!doge_hot_resv_claim(&a,VPROT_WRITE));
    a.base=(void*)0x7204830000ull;
    assert(ios_swap_whole_resv(&a,VPROT_WRITE) && !maps && doge_hot_resv_spent==DOGE_HOT_RESV_SIZE);
    assert(doge_hot_resv_keep(&a,a.base,a.size,VPROT_WRITE));
    assert(!doge_hot_resv_keep(&a,(void*)((uintptr_t)a.base-1),1,VPROT_WRITE));
    assert(!doge_hot_resv_keep(&a,(void*)((uintptr_t)a.base+a.size),1,VPROT_WRITE));
    assert(!doge_hot_resv_keep(&a,a.base,a.size+1,VPROT_WRITE));
    assert(!doge_hot_resv_keep(&a,a.base,0,VPROT_WRITE));
    assert(!doge_hot_resv_keep(&a,a.base,1,0));
    pressure=2;
    ios_swap_commit(a.base,65536,VPROT_WRITE,&a);
    assert(!maps && doge_hot_resv_spent==DOGE_HOT_RESV_SIZE);
    pressure=0;
    if (!strcmp(argv[1],"split")) {
        a.size-=65536;
        assert(!doge_hot_resv_keep(&a,a.base,65536,VPROT_WRITE));
        a.size+=65536;
        assert(!doge_hot_resv_keep(&a,a.base,65536,VPROT_WRITE));
    }
    doge_hot_resv_forget(&a);
    assert(!doge_hot_resv_keep(&a,a.base,65536,VPROT_WRITE));
    assert(ios_swap_whole_resv(&b,VPROT_WRITE) && !maps && doge_hot_resv_spent==2*DOGE_HOT_RESV_SIZE);
    for (unsigned i=0;i<10000;i++) ios_swap_commit((void*)0x72061b0000ull,262144,VPROT_WRITE,&b);
    assert(!maps);
    assert(ios_swap_whole_resv(&c,VPROT_WRITE) && maps==1);
    doge_hot_resv_forget(&b);
    assert(ios_swap_whole_resv(&b,VPROT_WRITE) && maps==2);
    assert(doge_hot_resv_spent==2*DOGE_HOT_RESV_SIZE && doge_hot_resv_spent<=DOGE_HOT_RESV_CAP);
    return 0;
}
'''
with tempfile.TemporaryDirectory() as td:
    p=Path(td)
    (p/'test.c').write_text(header+helper+reserve+'\n'+commit+'\n'+test)
    exe=p/'test'
    subprocess.run([os.environ.get('CC','clang'),'-std=c11','-Wall','-Wextra','-Werror','-g','-fsanitize=address,undefined',str(p/'test.c'),'-o',str(exe)],check=True)
    for mode,val in [('off','0'),('off','10'),('off',''),('on','1'),('split','1')]:
        subprocess.run([str(exe),mode],env={**os.environ,'MADEIRA_SWAP_HOT_RESV_ANON':val,'ASAN_OPTIONS':'detect_leaks=0'},check=True)
print('DOGE hot reserve anonymous PASS: real commit/reserve selectors, default-off, pressure admission, exact 2 reserves, no refill, 10k recommits with no swap mapping, lifecycle and bounds')
