#!/usr/bin/env python3
"""Compile and run the production selector and actual private-prefix symlink helper."""
from pathlib import Path
import os, subprocess, tempfile, textwrap
root = Path(__file__).resolve().parents[2]
header = root / 'build/madeira_fex_select.h'
bridge = (root / 'app/Madeira/WineProcessBridge.m').read_text()
build = (root / 'tools/build-xtajit64.sh').read_text()
workflow = (root / '.github/workflows/build-ipa.yml').read_text()
assert '#include "../../build/madeira_fex_select.h"' in bridge
assert 'madeira_fex_variant(fexNew, fexCache, elide, avxEnv, use_arm64ec' in bridge
assert 'NSArray *fexDirs = @[ sys32Dir, [prefix stringByAppendingPathComponent:@"drive_c/windows/sysx64"] ];' in bridge
assert 'madeira_fex_managed_link(dst.fileSystemRepresentation, selected.fileSystemRepresentation)' in bridge
assert 'launch stopped rather than run mismatched modules' in bridge
assert 'cp "$B.regular-baseline.dll" "$SHIP"' in build
assert 'cp "$B.regular-baseline.dll" "$AVX"' in build
assert 'cp "$B/Bin/libarm64ecfex.dll" "$CALLRET"' in build
assert 'diff -u "$B.regular-baseline.dll.exports" "$B/Bin/libarm64ecfex.dll.exports"' in build
assert 'clean regular FEX contains experimental CALLRET code' in workflow
assert 'packaged clean regular FEX and isolated CALLRET module verified' in workflow

c = r"""
#include "madeira_fex_select.h"
#include <assert.h>
#define SAME(a,b) assert(!strcmp(a,b))
static void path(char *out, size_t size, const char *base, const char *name) {
    int n=snprintf(out,size,"%s/%s",base,name); assert(n>0 && (size_t)n<size);
}
static void touch(const char *p) { FILE *f=fopen(p,"w"); assert(f); assert(fputs("file",f)>=0); assert(!fclose(f)); }
int main(int argc, char **argv) {
    assert(argc==2);
    /* Full flag/availability matrix, including aarch64 Steam parents. */
    const char* flags[] = {NULL,"0","1","10","true",""};
    for (size_t a=0;a<6;a++) for (size_t b=0;b<6;b++)
    for (size_t c=0;c<6;c++) for (size_t d=0;d<6;d++) for (int mask=0;mask<16;mask++) {
        bool wantnew=(a==2||a==3||b==2);
        const char *expected = (wantnew && (mask&2)) ? "xtajit64-fex2612.dll" :
            (!wantnew && c==2 && (mask&4)) ? "xtajit64-callret.dll" :
            ((mask&1) && (mask&8) && (d==2||d==3)) ? "xtajit64-avx.dll" : "xtajit64.dll";
        SAME(madeira_fex_variant(flags[a],flags[b],flags[c],flags[d],mask&1,mask&2,mask&4,mask&8),expected);
    }
    char base[1024], cand[1024], newer[1024], sys32[1024], sysx64[1024], dest1[1024], dest2[1024], missing[1024];
    path(base,sizeof(base),argv[1],"baseline.dll"); touch(base);
    path(cand,sizeof(cand),argv[1],"candidate.dll"); touch(cand);
    path(newer,sizeof(newer),argv[1],"new.dll"); touch(newer);
    path(missing,sizeof(missing),argv[1],"missing.dll");
    path(sys32,sizeof(sys32),argv[1],"system32"); assert(mkdir(sys32,0700)==0);
    path(sysx64,sizeof(sysx64),argv[1],"sysx64"); assert(mkdir(sysx64,0700)==0);
    path(dest1,sizeof(dest1),sys32,"xtajit64.dll");
    path(dest2,sizeof(dest2),sysx64,"xtajit64.dll");
    assert(symlink(missing,dest1)==0); /* dangling previous bundle */
    assert(symlink(cand,dest2)==0); /* valid, stale, opt-in link */
    const char *sequence[]={base,cand,newer,base,base};
    for(size_t i=0;i<sizeof(sequence)/sizeof(sequence[0]);i++){
        assert(madeira_fex_managed_link(dest1,sequence[i]));
        assert(madeira_fex_managed_link(dest2,sequence[i]));
        assert(madeira_fex_link_matches(dest1,sequence[i]));
        assert(madeira_fex_link_matches(dest2,sequence[i]));
    }
    assert(!madeira_fex_managed_link(dest1,missing)); assert(madeira_fex_link_matches(dest1,base));
    assert(unlink(dest2)==0); touch(dest2);
    assert(!madeira_fex_managed_link(dest2,cand));
    struct stat st; assert(!lstat(dest2,&st)&&S_ISREG(st.st_mode));
    assert(unlink(dest2)==0); assert(mkdir(dest2,0700)==0);
    assert(!madeira_fex_managed_link(dest2,cand)); assert(!lstat(dest2,&st)&&S_ISDIR(st.st_mode));
    puts("PASS: 20736 mode cases; both prefix farms; stale/missing targets; regular file and directory preserved");
}
"""
with tempfile.TemporaryDirectory(prefix="doge-fex-variant-") as td:
    p=Path(td)
    source=p/"probe.c"; source.write_text(c)
    for flags in (["-O2"],["-O1","-g","-fsanitize=address,undefined","-fno-sanitize-recover=all"]):
        out=p/"probe"; fixture=p/("fixture"+str(len(flags))); fixture.mkdir()
        subprocess.run([os.environ.get("CC","cc"),"-std=gnu11","-Wall","-Wextra","-Werror",*flags,"-I",str(header.parent),str(source),"-o",str(out)],check=True)
        subprocess.run([str(out),str(fixture)],check=True,env=dict(os.environ,ASAN_OPTIONS=os.environ.get("ASAN_OPTIONS","detect_leaks=0" if os.uname().sysname=="Darwin" else "detect_leaks=1")))
