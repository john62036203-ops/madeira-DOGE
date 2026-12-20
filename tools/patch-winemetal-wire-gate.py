#!/usr/bin/env python3
"""A residency-set commit and a swap-file hole punch take turns (swap wire gate).

With default-swap-kb / upload-swap, GPU buffers live on the swap file as
no-copy Metal buffers. _MTLResidencySet_commit (commit + requestResidency)
makes the kernel wire their pages, which pages them in from that file, while
build/ntdll-unix/virtual_ios.c punches holes in the same file for ranges the
guest gave back. FF7 Remake stopped for good twice (build 926, logs 2026-12-20
18:59 and 23:33) with the punch inside fcntl(F_PUNCHHOLE), the submitting
thread inside this commit's IOKit trap and every thread that touched an absent
swap page waiting, with no page-in for over a minute.

This wraps the two Metal calls in madeira_swap_wire_gate(1) / (0), the mutex
virtual_ios.c also holds around each F_PUNCHHOLE (the notes are there).
env.MADEIRA_SWAP_WIRE_GATE = 0 turns the gate off on both sides.

Native only (winemetal unix side). Runs after patch-winemetal-residency-lock.py
(same two lines; with MADEIRA_RESSET_LOCK=1 the gate is taken inside that
lock). Idempotent; fails by name if the anchor moves. Run from the repository root.
"""
import pathlib
import sys

PATH = pathlib.Path("dxmt/src/winemetal/unix/winemetal_unix.c")
MARKER = "madeira-doge: swap wire gate"

OLD = """    [(id<MTLResidencySet>)params->handle commit];
    [(id<MTLResidencySet>)params->handle requestResidency];
"""
NEW = """    {
      /* madeira-doge: swap wire gate (tools/patch-winemetal-wire-gate.py): never
       * while build/ntdll-unix/virtual_ios.c punches a hole in the swap file. */
      extern void madeira_swap_wire_gate(int enter);
      madeira_swap_wire_gate(1);
      [(id<MTLResidencySet>)params->handle commit];
      [(id<MTLResidencySet>)params->handle requestResidency];
      madeira_swap_wire_gate(0);
    }
"""


def main():
    s = PATH.read_text()
    if MARKER in s:
        print("winemetal_unix.c: swap wire gate already patched")
        return 0
    if s.count(OLD) != 1:
        sys.exit(f"patch-winemetal-wire-gate: anchor found {s.count(OLD)} times (want 1) in {PATH}:\n{OLD}")
    PATH.write_text(s.replace(OLD, NEW))
    print("winemetal_unix.c: swap wire gate patched (residency-set commits take turns with hole punches)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
