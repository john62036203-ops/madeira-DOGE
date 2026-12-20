#!/usr/bin/env python3
"""env.MADEIRA_RESSET_LOCK = 1 (default off): one lock around MTLResidencySet changes.

MTLResidencySet's addAllocation:, removeAllocation:, commit and
requestResidency are not safe to call from several threads at once, and
madeira-d3d12 does: mad_resident() from resource-creation and worker threads,
mad_unresident() from Release and heap reclaim, MTLResidencySet_commit() from
a queue flush. BCD 0.1.1023 (its build 1022) serialises them after a fault
inside _MTLResidencySet_commit in Ghost of Tsushima; there it is always on.

Here it is a switch, written independently for this fork's winemetal_unix.c:
  - unset or 0 (the default): the four calls run exactly as before, no lock;
  - 1: a leaf os_unfair_lock is held across each call (never nested with
    g_wmt_freed_lock: wmt_stale_check stays outside it). A long commit then
    makes the other threads' add/remove wait for it.
Read once per process with getenv. Native only (winemetal unix side), not in
the i386 farm key. Idempotent; fails by name if an anchor moved. Run from the
repository root.
"""
import pathlib
import sys

PATH = pathlib.Path("dxmt/src/winemetal/unix/winemetal_unix.c")
MARKER = "madeira-doge: residency-set lock"

OLD_ADD = """  if (@available(iOS 18.0, macOS 15.0, *))
    wmt_stale_check(params->arg, "residency add");   /* ml1156 */
    [(id<MTLResidencySet>)params->handle addAllocation:(id<MTLAllocation>)params->arg];
  return STATUS_SUCCESS;
}
"""
NEW_ADD = """  if (@available(iOS 18.0, macOS 15.0, *))
    wmt_stale_check(params->arg, "residency add");   /* ml1156 */
  {
    int lk = wmt_resset_lock_on();
    if (lk) os_unfair_lock_lock(&g_wmt_resset_lock);
    [(id<MTLResidencySet>)params->handle addAllocation:(id<MTLAllocation>)params->arg];
    if (lk) os_unfair_lock_unlock(&g_wmt_resset_lock);
  }
  return STATUS_SUCCESS;
}
"""

OLD_HEAD = """static NTSTATUS
_MTLResidencySet_addAllocation(void *obj) {
"""
NEW_HEAD = """/* """ + MARKER + """ (tools/patch-winemetal-residency-lock.py, after BCD 0.1.1023):
 * env.MADEIRA_RESSET_LOCK = 1 serialises addAllocation / removeAllocation / commit +
 * requestResidency / addResidencySet, which Metal does not allow concurrently on one set.
 * Unset or 0: no lock is taken and the calls run as before. */
static os_unfair_lock g_wmt_resset_lock = OS_UNFAIR_LOCK_INIT;
static int wmt_resset_lock_on(void) {
  static int on = -1;
  if (on < 0) {
    const char *e = getenv("MADEIRA_RESSET_LOCK");
    int v = (e && e[0] && !(e[0] == '0' && !e[1])) ? 1 : 0;
    if (v) fprintf(stderr, "[winemetal] madeira-doge: MADEIRA_RESSET_LOCK=1: MTLResidencySet calls are serialised\\n");
    on = v;
  }
  return on;
}

static NTSTATUS
_MTLResidencySet_addAllocation(void *obj) {
"""

OLD_REM = """  if (@available(iOS 18.0, macOS 15.0, *))
    [(id<MTLResidencySet>)params->handle removeAllocation:(id<MTLAllocation>)params->arg];
  return STATUS_SUCCESS;
}
"""
NEW_REM = """  if (@available(iOS 18.0, macOS 15.0, *)) {
    int lk = wmt_resset_lock_on();
    if (lk) os_unfair_lock_lock(&g_wmt_resset_lock);
    [(id<MTLResidencySet>)params->handle removeAllocation:(id<MTLAllocation>)params->arg];
    if (lk) os_unfair_lock_unlock(&g_wmt_resset_lock);
  }
  return STATUS_SUCCESS;
}
"""

OLD_COMMIT = """  if (@available(iOS 18.0, macOS 15.0, *)) {
    [(id<MTLResidencySet>)params->handle commit];
    [(id<MTLResidencySet>)params->handle requestResidency];
  }
  return STATUS_SUCCESS;
}
"""
NEW_COMMIT = """  if (@available(iOS 18.0, macOS 15.0, *)) {
    int lk = wmt_resset_lock_on();
    if (lk) os_unfair_lock_lock(&g_wmt_resset_lock);
    [(id<MTLResidencySet>)params->handle commit];
    [(id<MTLResidencySet>)params->handle requestResidency];
    if (lk) os_unfair_lock_unlock(&g_wmt_resset_lock);
  }
  return STATUS_SUCCESS;
}
"""

OLD_QUEUE = """  if (@available(iOS 18.0, macOS 15.0, *))
    [(id<MTLCommandQueue>)params->handle addResidencySet:(id<MTLResidencySet>)params->arg];
  return STATUS_SUCCESS;
}
"""
NEW_QUEUE = """  if (@available(iOS 18.0, macOS 15.0, *)) {
    int lk = wmt_resset_lock_on();
    if (lk) os_unfair_lock_lock(&g_wmt_resset_lock);
    [(id<MTLCommandQueue>)params->handle addResidencySet:(id<MTLResidencySet>)params->arg];
    if (lk) os_unfair_lock_unlock(&g_wmt_resset_lock);
  }
  return STATUS_SUCCESS;
}
"""

EDITS = (("addAllocation head", OLD_HEAD, NEW_HEAD), ("addAllocation", OLD_ADD, NEW_ADD),
         ("removeAllocation", OLD_REM, NEW_REM), ("commit", OLD_COMMIT, NEW_COMMIT),
         ("addResidencySet", OLD_QUEUE, NEW_QUEUE))


def main():
    if not PATH.exists():
        sys.exit(f"patch-winemetal-residency-lock: {PATH} not found (run from the repository root)")
    s = PATH.read_text()
    if MARKER in s:
        print("winemetal_unix.c: residency-set lock already patched")
        return 0
    if "os_unfair_lock" not in s:
        sys.exit("patch-winemetal-residency-lock: winemetal_unix.c does not use os_unfair_lock (header missing)")
    for name, old, _ in EDITS:
        if s.count(old) != 1:
            sys.exit(f"patch-winemetal-residency-lock: the {name} anchor was found {s.count(old)} times (want 1) in {PATH}")
    for _, old, new in EDITS:
        s = s.replace(old, new, 1)
    PATH.write_text(s)
    print("winemetal_unix.c: MTLResidencySet calls take g_wmt_resset_lock when MADEIRA_RESSET_LOCK=1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
