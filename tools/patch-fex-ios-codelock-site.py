#!/usr/bin/env python3
"""A stuck code-invalidation lock report names the place that took the lock.

FINAL FANTASY VII REMAKE, build 924, 2026-12-19 18:05 and 23:01: the game stopped
before its first frame. "[fexlock] STUCK read-wait ... write-owned=true ... owner
tid=00f8", "owner path tag=0" (scoped), and the owner itself parked in a guest
wait (NtWaitForSingleObject) -- a scoped exclusive hold that was never left. The
report did not say which one.

Every scoped exclusive hold of CodeInvalidationMutex in the Windows front end and
in Core.cpp now tags itself through IosNoteWhy (tools/patch-fex-ios-codelock-why.py):
tag = 100 * file + ordinal in that file, a = the ordinal. Diagnostic only: two
owner-only stores per hold, no behaviour change.

  1xx Source/Windows/Common/ImageTracker.cpp
  2xx Source/Windows/Common/InvalidationTracker.cpp
  250 InvalidationTracker.cpp, InvalidateIntervalInternal (memory notifications)
  251 the same, on the thread that owns the process heap
  3xx FEXCore/Source/Interface/Core/Core.cpp
  4xx Source/Windows/ARM64EC/Module.cpp

The ordinals of this build are printed below (the files carry other build
patches, so they are counted at build time).

Fork-local build patch (tools/build-xtajit64.sh), after
patch-fex-ios-codelock-why.py and patch-fex-ios-heap-holder-inval.py; not a
contribution to FEX.
Usage: patch-fex-ios-codelock-site.py <FEX root>
Idempotent; a file with no such hold is skipped.
"""
import re
import sys

root = sys.argv[1]
hdr = open(root + "/FEXCore/include/FEXCore/Utils/WritePriorityMutex.h").read()
if "IosNoteWhy(" not in hdr:
    sys.exit("patch-fex-ios-codelock-site: IosNoteWhy is not in WritePriorityMutex.h (patch-fex-ios-codelock-why.py first)")

FILES = [
    (1, "Source/Windows/Common/ImageTracker.cpp"),
    (2, "Source/Windows/Common/InvalidationTracker.cpp"),
    (3, "FEXCore/Source/Interface/Core/Core.cpp"),
    (4, "Source/Windows/ARM64EC/Module.cpp"),
]
PAT = re.compile(r"std::scoped_lock\s+\w+\s*[({]\s*(CTX(?:\.|->)GetCodeInvalidationMutex\(\))\s*[)}]\s*;")
MARK = "/* madeira-doge: codelock site */"

total = 0
seen = 0
for idx, rel in FILES:
    path = root + "/" + rel
    try:
        s = open(path).read()
    except OSError:
        print("skipped (not there): " + rel)
        continue
    if MARK in s:
        print("already patched: " + rel)
        seen += 1
        continue
    n = [0]

    def tag(m):
        n[0] += 1
        t = idx * 100 + n[0]
        line = s.count("\n", 0, m.start()) + 1
        print("  tag %d = %s:%d" % (t, rel, line))
        return "%s %s %s.IosNoteWhy(%d, %d, 0);" % (m.group(0), MARK, m.group(1), t, n[0])

    out = PAT.sub(tag, s)
    # The memory-notification path takes the lock through the owner-aware entry
    # (tools/patch-fex-ios-codelock-reentry.py) or, on the process heap's owner,
    # through try_lock (tools/patch-fex-ios-heap-holder-inval.py): tags 250, 251.
    if idx == 2:
        for t, indent, what in ((250, "  ", "owner-aware entry"), (251, "      ", "process heap's owner")):
            pat = re.compile("^" + indent + r"for \(auto& Slot : MadPending\) \{\n", re.M)
            if len(pat.findall(out)) == 1:
                out = pat.sub(lambda m: indent + MARK + " CodeMutex.IosNoteWhy(%d, 0, 0);\n" % t + m.group(0), out)
                n[0] += 1
                print("  tag %d = %s: InvalidateIntervalInternal (%s)" % (t, rel, what))
    if n[0]:
        open(path, "w").write(out)
        total += n[0]
    print("%s: %d hold(s) tagged" % (rel, n[0]))
if not total and not seen:
    sys.exit("patch-fex-ios-codelock-site: no scoped hold of CodeInvalidationMutex found")
