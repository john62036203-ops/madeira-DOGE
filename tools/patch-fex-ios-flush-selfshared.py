#!/usr/bin/env python3
"""FEX ARM64EC: flush/dirty callbacks do not wait on this thread's own CodeInvalidationMutex hold (opt-in: MADEIRA_FEX_FLUSH_SELFSHARED=1).

Adapted from BCD 0.1.1014 (tools/patch-fex-ios-flush-selfshared.py, thebcd69/bcd-games#112, Football Manager 27), where the
guard is always on. Here it is off unless the variable is exactly "1" when the program starts; unset, the three functions
run as before.

BCD's finding: Arm64JITCore::CompileCode calls NtFlushInstructionCache on FEX's own JIT buffer while CompileBlock holds
CodeInvalidationMutex SHARED. Normally CPUArea->InSyscallCallback is 1 there and ntdll skips the emulator's callback. After a
nested guest fault/SEH dispatch cleared that byte, the flush re-enters BTCpu64FlushInstructionCache, which takes the same
mutex EXCLUSIVELY on the same thread and waits on itself forever (the lock has no read-to-write upgrade): the program
freezes with that thread in WaitOnAddress.

With the switch, FlushInstructionCacheHeavy, BTCpu64FlushInstructionCache and BTCpu64NotifyMemoryDirty return at once when
this thread already holds CodeInvalidationMutex shared (TEB+0x16f0 depth != 0 and TEB+0x16f8 == the mutex's stamp) or is
inside an unpublished nested compile (TEB+0x16d0 != 0), the same test tools/patch-fex-ios-mapview-selfshared.py uses for map
notifications. The first 16 skips are logged as [flush-selfshared]. A guest's own FlushInstructionCache has both slots 0 and
is not touched.

Applied by tools/build-xtajit64.sh to the build copy (Module.cpp is restored after the build); idempotent, all-or-nothing:
a moved anchor refuses the patch and writes nothing.
Usage: patch-fex-ios-flush-selfshared.py FEX-ROOT
"""
from pathlib import Path
import sys

MARKER = "madeira-doge: flush-selfshared v1"

HELPER_ANCHOR = "void FlushInstructionCacheHeavy(const void* Address, SIZE_T Size) {\n"
HELPER = (
    "// " + MARKER + " (tools/patch-fex-ios-flush-selfshared.py, from BCD 0.1.1014 / thebcd69/bcd-games#112):\n"
    "// MADEIRA_FEX_FLUSH_SELFSHARED=1 (read in ProcessInit). CompileCode flushes FEX's own JIT buffer while CompileBlock\n"
    "// holds CodeInvalidationMutex SHARED; when a nested guest fault cleared CPUArea->InSyscallCallback, ntdll calls back\n"
    "// into the flush hooks below, which take the same mutex EXCLUSIVELY on the same thread and wait forever.\n"
    "// false = the hooks run as before.\n"
    "static bool IosFlushSelfHoldsCodeLock() {\n"
    "  if (!MadeiraFexFlushSelfShared || !CTX) {\n"
    "    return false;\n"
    "  }\n"
    "  uint64_t Teb = 0;\n"
    "  __asm__ volatile(\"mov %0, x18\" : \"=r\"(Teb));\n"
    "  const uint64_t Stamp = CTX->GetCodeInvalidationMutex().IosStampAddress();\n"
    "  auto SelfHeld = [Stamp](uint64_t T) {\n"
    "    if (!T) {\n"
    "      return false;\n"
    "    }\n"
    "    const bool SharedSelf = *reinterpret_cast<const uint32_t*>(T + 0x16f0) != 0 &&\n"
    "                            *reinterpret_cast<const uint64_t*>(T + 0x16f8) == Stamp;\n"
    "    const bool UnpubSelf = *reinterpret_cast<const uint64_t*>(T + 0x16d0) != 0;\n"
    "    return SharedSelf || UnpubSelf;\n"
    "  };\n"
    "#ifdef FEX_IOS_HOST\n"
    "  const uint64_t TebTsd = reinterpret_cast<uint64_t>(IOSLoadTEB());\n"
    "#else\n"
    "  const uint64_t TebTsd = 0;\n"
    "#endif\n"
    "  return SelfHeld(Teb) || (TebTsd != Teb && SelfHeld(TebTsd));\n"
    "}\n\n"
)

HOOKS = [
    "void FlushInstructionCacheHeavy(const void* Address, SIZE_T Size) {\n",
    "void BTCpu64FlushInstructionCache(const void* Address, SIZE_T Size) {\n",
    "void BTCpu64NotifyMemoryDirty(void* Address, SIZE_T Size) {\n",
]

LOCK_LINE = (
    "  std::scoped_lock Lock(ThreadCreationMutex);\n"
    "  InvalidationTracker->InvalidateAlignedInterval(reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size), false);\n"
)

GUARD = (
    "  if (IosFlushSelfHoldsCodeLock()) {   // " + MARKER + "\n"
    "    static std::atomic<uint32_t> Skips {0};\n"
    "    const auto N = ++Skips;\n"
    "    if (N <= 16) {\n"
    "      LogMan::Msg::EFmt(\"[flush-selfshared] madeira-doge #{} addr={} size={:#x}: this thread already holds CodeInvalidationMutex shared; the flush is skipped (it would wait on itself)\",\n"
    "                        N, Address, static_cast<uint64_t>(Size));\n"
    "    }\n"
    "    return;\n"
    "  }\n\n"
)

# The switch, at file scope before ProcessInit (which reads it) and the hooks.
DECL_ANCHOR = "static inline _TEB* IOSLoadTEB() {\n"
DECL = (
    "// " + MARKER + ": MADEIRA_FEX_FLUSH_SELFSHARED=1 (read in ProcessInit); false = the flush hooks run as before.\n"
    "static bool MadeiraFexFlushSelfShared = false;\n"
)

INIT_ANCHOR = "  FEX::Windows::Logging::Init();\n"
INIT = (
    "  {   // " + MARKER + "\n"
    "    const char* FlushEnv = getenv(\"MADEIRA_FEX_FLUSH_SELFSHARED\");\n"
    "    MadeiraFexFlushSelfShared = FlushEnv && FlushEnv[0] == '1' && !FlushEnv[1];\n"
    "    if (MadeiraFexFlushSelfShared) {\n"
    "      LogMan::Msg::IFmt(\"[flush-selfshared] madeira-doge MADEIRA_FEX_FLUSH_SELFSHARED=1: flush and dirty callbacks skip a re-entry that would wait on this thread's own code lock\");\n"
    "    }\n"
    "  }\n"
)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[-1])
    path = Path(sys.argv[1]) / "Source/Windows/ARM64EC/Module.cpp"
    src = path.read_text()
    if MARKER in src:
        print("ARM64EC/Module.cpp: flush self-shared guard is already in; nothing to do")
        return
    if "IosFlushSelfHoldsCodeLock" in src:
        sys.exit("patch-fex-ios-flush-selfshared: another flush self-shared guard is already in Module.cpp")
    if src.count(HELPER_ANCHOR) != 1:
        sys.exit("patch-fex-ios-flush-selfshared: FlushInstructionCacheHeavy signature not found once (FEX changed)")
    if src.count(INIT_ANCHOR) != 1:
        sys.exit("patch-fex-ios-flush-selfshared: Logging::Init() in ProcessInit not found once (FEX changed)")
    if src.count(DECL_ANCHOR) != 1 or "IosStampAddress()" not in src:
        sys.exit("patch-fex-ios-flush-selfshared: IOSLoadTEB() or the self-shared stamp helper is missing (FEX changed)")
    if not (src.index(DECL_ANCHOR) < src.index(INIT_ANCHOR) and src.index(DECL_ANCHOR) < src.index(HELPER_ANCHOR)):
        sys.exit("patch-fex-ios-flush-selfshared: IOSLoadTEB() no longer comes before ProcessInit and the flush hooks (FEX changed)")
    out = src.replace(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1)
    for head in HOOKS:
        if out.count(head) != 1:
            sys.exit(f"patch-fex-ios-flush-selfshared: {head.split('(')[0]} not found once (FEX changed)")
        start = out.index(head)
        end = out.find("\n}\n", start)
        if end < 0:
            sys.exit(f"patch-fex-ios-flush-selfshared: end of {head.split('(')[0]} not found (FEX changed)")
        body = out[start:end + 1]
        if body.count(LOCK_LINE) != 1:
            sys.exit(f"patch-fex-ios-flush-selfshared: lock/invalidate anchor not found once in {head.split('(')[0]} (FEX changed)")
        out = out[:start] + body.replace(LOCK_LINE, GUARD + LOCK_LINE, 1) + out[end + 1:]
    out = out.replace(INIT_ANCHOR, INIT_ANCHOR + INIT, 1)
    out = out.replace(DECL_ANCHOR, DECL + DECL_ANCHOR, 1)
    path.write_text(out)
    print("FEX ARM64EC: flush/dirty callbacks skip a re-entry behind this thread's own code lock with MADEIRA_FEX_FLUSH_SELFSHARED=1 (opt-in)")


if __name__ == "__main__":
    main()
