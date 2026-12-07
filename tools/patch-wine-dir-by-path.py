#!/usr/bin/env python3
"""Read directories by path, not through the process-wide cwd (willfaust/wine 9a64361).

Wine lists a directory with fchdir() to it and then stat()s each entry by
its bare name. On iOS every Windows process is a thread of one host process,
so they share one cwd: a second thread's fchdir() between the listing and
the stat()s makes those land in another directory, and an entry whose stat
fails is skipped as "no longer exists" without a word. Upstream: Terraria's
Content listing came back without one file.

God of War Ragnarok (2026-12-07 syscall trace): the PlayStation PC SDK stub
lists ...\\PSPC_SDK\\S22\\* while the game's loader thread reads files;
NtQueryDirectoryFile returned "." and ".." and then STATUS_NO_MORE_FILES,
the one real entry (4.00.00.15) was gone, and the game stopped with
"PlayStation(R) PC SDK Runtime is missing" / 0x8a80010d.

The upstream commit's file.c diff is kept as tools/patch-wine-dir-by-path.diff
and applied with patch(1) right after the directory cache diff. Upstream
turns it on by default; this fork keeps it off unless
env.MADEIRA_DIR_BY_PATH = 1 (a game config line). With
env.MADEIRA_FILE_TRACE = 1, [dir-read] logs each listing: the path, the
entries read and the ones skipped.

Usage: patch-wine-dir-by-path.py [path/to/wine/dlls/ntdll/unix/file.c]
Idempotent; exits non-zero when the diff does not apply.
"""
import os
import subprocess
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "wine/dlls/ntdll/unix/file.c"
diff = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patch-wine-dir-by-path.diff")
src = open(path).read()
if "ios_dir_read_by_path" in src:
    print("patch-wine-dir-by-path: already patched")
    sys.exit(0)
r = subprocess.run(["patch", "-p4", "--no-backup-if-mismatch", "-F0", path],
                   stdin=open(diff), capture_output=True, text=True)
sys.stdout.write(r.stdout)
sys.stderr.write(r.stderr)
if r.returncode:
    print("patch-wine-dir-by-path: FAILED to apply tools/patch-wine-dir-by-path.diff", file=sys.stderr)
    sys.exit(1)
src = open(path).read()
a = "        enabled = !(e && e[0] == '0');\n"
if src.count(a) != 1:
    print("patch-wine-dir-by-path: anchor moved: default", file=sys.stderr)
    sys.exit(1)
src = src.replace(a, "        enabled = e && e[0] == '1';  /* madeira-doge: off unless asked for */\n")
# madeira-doge: name the entry whose stat failed, and why (MADEIRA_FILE_TRACE=1).
a = """#ifdef WINE_IOS
        ios_dir_gone++;
#endif
"""
if src.count(a) != 1:
    print("patch-wine-dir-by-path: anchor moved: gone", file=sys.stderr)
    sys.exit(1)
src = src.replace(a, """#ifdef WINE_IOS
        {
            int gone_errno = errno;
            const char *t = getenv( "MADEIRA_FILE_TRACE" );
            if (t && t[0] == '1' && ios_dir_gone < 50)
                dprintf( 2, "[dir-gone] errno=%d (%s) path=%s\\n", gone_errno, strerror( gone_errno ), path );
        }
        ios_dir_gone++;
#endif
""")
open(path, "w").write(src)
print("patch-wine-dir-by-path: applied (env.MADEIRA_DIR_BY_PATH = 1 turns it on)")
