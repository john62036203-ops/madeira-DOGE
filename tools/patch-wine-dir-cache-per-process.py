#!/usr/bin/env python3
"""A directory cache per Windows process (willfaust/wine 3e1dcdf).

The client half of Wine's directory cache is one array in this address
space, shared by every pseudo-process, while the server hands out its slots
per process. A handle can get the slot another process's handle used and
read that listing instead of its own directory.

God of War Ragnarok (build 778 log, 2026-12-07): the listing of
...\\PSPC_SDK\\S22 returned the names of a crash-report folder listed just
before ([dir-gone] ... S22/crash-report.txt), so the SDK version folder was
never seen and the game stopped with "PlayStation(R) PC SDK Runtime is
missing".

The upstream diff is kept as tools/patch-wine-dir-cache-per-process.diff and
applied after the read-by-path diff. Upstream turns it on always; this fork
keeps it off unless env.MADEIRA_DIR_CACHE_PER_PROCESS = 1.

Usage: patch-wine-dir-cache-per-process.py [path/to/wine/dlls/ntdll/unix/file.c]
Idempotent; exits non-zero when the diff does not apply.
"""
import os
import subprocess
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "wine/dlls/ntdll/unix/file.c"
diff = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patch-wine-dir-cache-per-process.diff")
src = open(path).read()
if "ios_dir_cache_select" in src:
    print("patch-wine-dir-cache-per-process: already patched")
    sys.exit(0)
r = subprocess.run(["patch", "-p4", "--no-backup-if-mismatch", path],
                   stdin=open(diff), capture_output=True, text=True)
sys.stdout.write(r.stdout)
sys.stderr.write(r.stderr)
if r.returncode:
    print("patch-wine-dir-cache-per-process: FAILED to apply the diff", file=sys.stderr)
    sys.exit(1)
src = open(path).read()
old = """    unsigned int pid = ios_dir_cache_pid();
    struct ios_dir_cache *c;

    if (ios_dir_cache_cur && ios_dir_cache_cur->pid == pid) return TRUE;
"""
new = """    unsigned int pid = ios_dir_cache_pid();
    struct ios_dir_cache *c;
    static int enabled = -1;

    if (enabled < 0)
    {
        const char *e = getenv( "MADEIRA_DIR_CACHE_PER_PROCESS" );
        enabled = e && e[0] == '1';
        if (enabled) dprintf( 2, "[dir-cache] madeira-doge: one directory cache per process\\n" );
    }
    if (!enabled) return TRUE;
    if (ios_dir_cache_cur && ios_dir_cache_cur->pid == pid) return TRUE;
"""
if src.count(old) != 1:
    print("patch-wine-dir-cache-per-process: toggle anchor not found", file=sys.stderr)
    sys.exit(1)
open(path, "w").write(src.replace(old, new))
print("patch-wine-dir-cache-per-process: applied (env.MADEIRA_DIR_CACHE_PER_PROCESS = 1 turns it on)")
