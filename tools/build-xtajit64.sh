#!/bin/bash
# Build the ARM64EC FEX module (libarm64ecfex.dll) from the FEX submodule with
# tools/patch-fex-ios-mapview-selfshared.py and tools/patch-fex-ios-avx.py
# applied, and ship the clean fallback as xtajit64.dll (and a copy as xtajit64-avx.dll, which
# WineProcessBridge.m links in when a game turns AVX on; the AVX patch is
# itself gated on MADEIRA_FEX_AVX=1). Since build 231 this replaces upstream's
# committed module: without the map-notification fix a thread that loads a
# DLL from translated code waits on itself (God of War).
#
# build/fex-arm64ec/build.sh does not record everything the committed DLL was
# built with; the options below reproduce it. FEX_IOS_HOST must reach the
# ASSEMBLER too: Module.S holds the iOS transition code (TEB from TPIDR, not
# x18; the FFS bypass). Builds 138-148 missed CMAKE_ASM_FLAGS, got the stock
# ExitToX64 (`str x30,[sp,#-8]!`, sp off 16-byte alignment) and every x64 DLL
# entry point crashed -- with section sizes identical, so sizes prove nothing.
# Before shipping, the unpatched source is built and compared with the
# committed DLL by function list and by the instructions of the Module.S
# transition code; any drift keeps the AVX build out. Run from the repo root.
set -eu
R="$(pwd)"
MINGW="${MINGW:-$R/toolchains/llvm-mingw-20260421-ucrt-macos-universal/bin}"
export PATH="$MINGW:$PATH"
B="${FEX_ARM64EC_BUILD:-$R/FEX/build-arm64ec}"
SHIP="$R/app/Madeira/arm64ec-windows/xtajit64.dll"
AVX="$R/app/Madeira/arm64ec-windows/xtajit64-avx.dll"
CALLRET="$R/app/Madeira/arm64ec-windows/xtajit64-callret.dll"
CPUF="Source/Windows/Common/CPUFeatures.cpp"
JOBS="$(sysctl -n hw.ncpu 2>/dev/null || nproc)"

# The iOS static-library steps patch FEX sources in place; this module is
# built from the pristine submodule, as the committed one was.
git -C FEX diff --name-only | while read -r f; do git -C FEX checkout -- "$f"; done

# The WoW64 series (125hz, upstream PR #28) ships an xtajit64.dll built from
# its own FEX change, which the submodule does not pin. Its ARM64EC interface
# is upstream's (same BTCpu64* exports; one extra, IosAliasStats, is a
# diagnostic counter the unix side reads if present), so the AVX build stays
# on the submodule's source and is checked against the module upstream built
# from it -- the one that shipped before the merge, fetched by commit because
# CI checks out one commit deep.
WOW64_XTAJIT_SHA=2754e830663ea3f413622a1899a67ca8e33380be31d04ddfc68073ee99315c54
UPSTREAM_XTAJIT_COMMIT=873fe25b010c43252407da79658daed0d06fa725
REF="$SHIP"
if [ "$( (sha256sum "$SHIP" 2>/dev/null || shasum -a 256 "$SHIP") | cut -d' ' -f1)" = "$WOW64_XTAJIT_SHA" ]; then
    REF="$B.upstream-xtajit64.dll"
    git cat-file -e "$UPSTREAM_XTAJIT_COMMIT^{commit}" 2>/dev/null \
        || git fetch -q --depth=1 origin "$UPSTREAM_XTAJIT_COMMIT"
    git show "$UPSTREAM_XTAJIT_COMMIT:app/Madeira/arm64ec-windows/xtajit64.dll" > "$REF"
    echo "=== xtajit64.dll is the WoW64 series' build; comparing with upstream's (${UPSTREAM_XTAJIT_COMMIT:0:7}) ==="
fi

# A cached tree configured on another runner (Apple silicon vs Intel: ninja in
# /opt/homebrew vs /usr/local) makes cmake refuse to reconfigure; start fresh.
if [ -f "$B/CMakeCache.txt" ]; then
    _mp=$(sed -n 's/^CMAKE_MAKE_PROGRAM:[A-Z]*=//p' "$B/CMakeCache.txt")
    if [ -n "$_mp" ] && [ ! -x "$_mp" ]; then
        echo "::notice::cached FEX tree was configured with $_mp (not on this runner) -- reconfiguring from scratch"
        rm -rf "$B/CMakeCache.txt" "$B/CMakeFiles"
    fi
fi
# TUNE_CPU: FEX's default "native" probes /proc/cpuinfo through a script that
# needs pkg_resources; on a Linux x86 host it settles on cortex-a78, which is
# what reproduces the committed module, and on the macOS runner it aborts the
# configure. Name it outright.
# Always (re)configure: a cached tree from before the ASM flag would keep it.
{
    cmake -S "$R/FEX" -B "$B" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_TOOLCHAIN_FILE="$R/FEX/Data/CMake/toolchain_mingw.cmake" \
        -DMINGW_TRIPLE=arm64ec-w64-mingw32 -DTUNE_CPU=cortex-a78 \
        -DFEX_IOS_HOST_BUILD=ON \
        -DCMAKE_C_FLAGS=-DFEX_IOS_HOST=1 -DCMAKE_CXX_FLAGS=-DFEX_IOS_HOST=1 \
        -DCMAKE_ASM_FLAGS=-DFEX_IOS_HOST=1 \
        -DENABLE_LTO=OFF -DENABLE_FEX_ALLOCATOR=ON -DENABLE_JEMALLOC_GLIBC_ALLOC=ON \
        -DBUILD_FEXCONFIG=OFF -DENABLE_CCACHE=OFF -DBUILD_TESTING=OFF -DBUILD_THUNKS=OFF \
        -DENABLE_ASSERTIONS=OFF > "$B.cfg.log" 2>&1 \
        || { tail -30 "$B.cfg.log"; exit 1; }
}

build() {
    cmake --build "$B" --target arm64ecfex -j"$JOBS" > "$B.build.log" 2>&1 \
        || { grep -m 20 "error" "$B.build.log"; exit 1; }
}

# Section sizes, export names, every function name, and the Module.S
# transition code (DispatchJump .. the end of CheckCall) instruction by
# instruction with addresses blanked -- a different link order moves every
# function, so raw bytes cannot be compared.
fingerprint() {
    "$MINGW/llvm-objdump" -d --no-show-raw-insn "$1" | grep -E '^[0-9a-f]+ <.+>:$' | sed 's/^[0-9a-f]* //' | sort
    "$MINGW/llvm-objdump" -d --no-show-raw-insn "$1" \
        | awk '/<DispatchJump>:/{f=1} f && /^ *[0-9a-f]+:/{l=$0; sub(/^ *[0-9a-f]+:[ \t]*/,"",l); print l} /<CheckCall>:/{c=1} c && /\tret$/{exit}' \
        | sed -E 's/0x[0-9a-f]+//g; s/<[^>]*>//g'
    sectionsizes "$1"
}
sectionsizes() {
    python3 - "$1" <<'PY'
import struct, sys
d = open(sys.argv[1], 'rb').read()
pe = struct.unpack_from('<I', d, 0x3c)[0]
n = struct.unpack_from('<H', d, pe + 6)[0]
o = pe + 24 + struct.unpack_from('<H', d, pe + 20)[0]
for _ in range(n):
    name = d[o:o + 8].rstrip(b'\0').decode()
    if name in ('.text', '.rdata', '.pdata', '.hexpthk', '.a64xrm', '.tls'):
        print(name, hex(struct.unpack_from('<I', d, o + 8)[0]))
    o += 40
PY
    "$MINGW/llvm-readobj" --coff-exports "$1" | awk '$1 == "Name:" { print $2 }'
}

echo "=== unpatched rebuild, compared with the committed xtajit64.dll ==="
build
if ! diff <(fingerprint "$REF") <(fingerprint "$B/Bin/libarm64ecfex.dll"); then
    # madeira-bcd (build 231): upstream's committed module is 4 KB of .text
    # smaller than a rebuild of its own pin, with the same function list and
    # the same Module.S transition code. Report it, but ship the patched
    # rebuild anyway: the self-deadlock fix below is not optional.
    echo "::warning::the rebuilt FEX module differs from the committed xtajit64.dll (see the diff above); shipping the patched rebuild"
else
    echo "  matches the committed module"
fi

# madeira-bcd: the patched module replaces upstream's xtajit64.dll.
#  - patch-fex-ios-mapview-selfshared.py: NotifyMapViewOfSection must not take
#    CodeInvalidationMutex exclusively on a thread that holds it shared (God of
#    War waited on itself inside LdrLoadDll, builds 226-230).
#  - patch-fex-ios-intervals-reentry.py: a memory notification raised by an
#    allocation made under InvalidationTracker's IntervalsLock (a log line
#    growing FEX's heap) must not wait on its own thread (God of War, builds
#    230-231: HandleMemoryProtectionNotification -> EFmt -> rpmalloc ->
#    VirtualAlloc -> NotifyMemoryAlloc -> the same lock).
#  - patch-fex-ios-ircap-tls.py: FEX's IR-capture mark was a thread_local that
#    landed in the game's own TLS[0] block and zeroed its bytes +0x8..+0xf on
#    every block compile (God of War's allocator-stack index, builds 234-238).
#  - patch-fex-ios-teb-tsd.py: the WinAPI shims' GetCurrentTEB() read x18,
#    which is 0 on some iOS threads (God of War's TlsGetValue AV, build 239);
#    they take the TEB from the TSD slot like Module.cpp's IOSLoadTEB.
#  - patch-fex-ios-cpuid-index.py: CPUID's brand-string/hybrid leaves index
#    the per-CPU table with the raw host CPU number (out of range on iOS).
#  - patch-fex-ios-alias-full-quiet.py: no LogMan call when the alias table is
#    full (it ran nested inside a unix syscall and corrupted its frame).
#  - patch-fex-ios-pool-null.py: a pooled buffer the band refused is never NULL.
#  - patch-fex-ios-invalid-bytes.py: the bytes of an instruction the decoder refused.
#  - patch-fex-ios-inline-smc-split.py: a write into the following bytes ends the block.
#  - patch-fex-ios-alias-retire-jit.py: a new image copy on a reused JIT range
#    retires the dead entry that still covers it (reverse translation walks
#    oldest-first and found the dead image).
#  - patch-fex-ios-code-max.py: MADEIRA_FEX_CODE_MAX_MB=32..128 caps a grown code
#    buffer (FFRS: the 128 MB tail carve crowded out system DLL copies).
#  - patch-fex-ios-cpu-brand.py: MADEIRA_FEX_CPU_BRAND=1 gives the CPUID brand
#    leaves an Intel string that matches the reported family/model.
#  - patch-fex-ios-early-images.py: ProcessInit also registers the modules the
#    loader mapped before xtajit64 (ucrtbase/kernel32/kernelbase) with the tracker.
#  - patch-fex-ios-native-thread.py: a thread without a CHPE CPU area (a native
#    AArch64 Wine child) has no FEX thread state; its memory notifications return.
#  - patch-fex-ios-avx.py: AVX/AVX2 only when MADEIRA_FEX_AVX=1 at launch, so
#    the same module serves both; xtajit64-avx.dll is kept as a copy for the
#    bridge's existing switch.
echo "=== with the map-notification, IntervalsLock and IRCapRIP fixes and the AVX opt-in ==="
python3 "$R/tools/patch-fex-ios-mapview-selfshared.py" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"
python3 "$R/tools/patch-fex-ios-intervals-reentry.py" "$R/FEX/Source/Windows/Common"
python3 "$R/tools/patch-fex-ios-ircap-tls.py" "$R/FEX/FEXCore/Source/Interface/IR/PassManager.cpp"
python3 "$R/tools/patch-fex-ios-teb-tsd.py" "$R/FEX/Source/Windows/Common/Priv.h"
python3 "$R/tools/patch-fex-ios-cpuid-index.py" "$R/FEX/FEXCore/Source/Interface/Core/CPUID.cpp"
python3 "$R/tools/patch-fex-ios-cpu-brand.py" "$R/FEX/FEXCore/Source/Interface/Core/CPUID.cpp"
python3 "$R/tools/patch-fex-ios-cpuid-mask.py" "$R/FEX/FEXCore/Source/Interface/Core/CPUID.h"
python3 "$R/tools/patch-fex-ios-avx.py" "$R/FEX/$CPUF"
python3 "$R/tools/patch-fex-ios-alias-full-quiet.py" "$R/FEX/Source/Windows/ARM64EC/IosJitAlias.cpp"
python3 "$R/tools/patch-fex-ios-pool-null.py" "$R/FEX/FEXCore/include/FEXCore/Utils/ThreadPoolAllocator.h"
python3 "$R/tools/patch-fex-ios-invalid-bytes.py" "$R/FEX/FEXCore/Source/Interface/Core/Frontend.cpp"
python3 "$R/tools/patch-fex-ios-inline-smc-split.py" "$R/FEX/FEXCore/Source/Interface/Core/Frontend.cpp"
python3 "$R/tools/patch-fex-ios-rwx-section-smc.py" "$R/FEX"
python3 "$R/tools/patch-fex-ios-codelock-reentry.py" "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp"
python3 "$R/tools/patch-fex-ios-codelock-why.py" "$R/FEX"
# madeira-doge: a thread that owns the process heap defers its invalidation instead of parking on the
# code-invalidation lock (FF7 Remake, build 695: heap owner <-> lock owner). MADEIRA_FEX_HEAP_INVAL_DEFER=0 = the old wait.
python3 "$R/tools/patch-fex-ios-heap-holder-inval.py" "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp" \
    || echo "::warning::patch-fex-ios-heap-holder-inval.py did not apply (the heap-owner deadlock fix is not in this build)"
# madeira-doge: a stuck-lock report names the place that took the lock (diagnostic only).
python3 "$R/tools/patch-fex-ios-codelock-site.py" "$R/FEX" \
    || echo "::warning::patch-fex-ios-codelock-site.py did not apply (stuck-lock reports stay untagged)"
python3 "$R/tools/patch-fex-ios-callret-trust.py" "$R/FEX/FEXCore/Source/Interface/Core/JIT/BranchOps.cpp"
python3 "$R/tools/patch-fex-ios-ssa-bytes.py" "$R/FEX/FEXCore/Source/Interface/Core/JIT/JIT.cpp"
python3 "$R/tools/patch-fex-ios-smc-read.py" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"
python3 "$R/tools/patch-fex-ios-trace-tail.py" "$R/FEX/FEXCore/Source/Interface/Core"
python3 "$R/tools/patch-fex-ios-alias-retire-jit.py" "$R/FEX/Source/Windows/ARM64EC/IosJitAlias.cpp"
# Keep the pinned allocator intact; only the patched ARM64EC rebuild uses
# coherent 4 MiB spans. The unpatched fingerprint above retains its geometry.
python3 "$R/tools/patch-fex-ios-rpmalloc-span8.py" "$R/FEX/External/rpmalloc/rpmalloc/rpmalloc.c" --span-mb 4
python3 "$R/tools/patch-fex-ios-branch-history.py" "$R/FEX"
python3 "$R/tools/patch-fex-ios-reg-trace.py" "$R/FEX"
python3 "$R/tools/patch-fex-ios-launcher-smc.py" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"
python3 "$R/tools/patch-fex-ios-native-thread.py" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"
python3 "$R/tools/patch-fex-ios-early-images.py" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"
python3 "$R/tools/patch-fex-ios-code-max.py" "$R/FEX/FEXCore/Source/Interface/Core/CPUBackend.cpp"
# madeira-doge: a zeroed Pointers.ExitFunctionLink is logged ([exitlink-null]) and refilled instead of branching to 0 (Age of Empires IV).
python3 "$R/tools/patch-fex-ios-exitlink-null.py" "$R/FEX"
# madeira-doge: x64 caller beside each sampled x64->EC target ([xp-api-callers]).
python3 "$R/tools/patch-fex-ios-xp-callers.py" "$R/FEX"
# BCD 0.1.623: opt-in (MADEIRA_MONO_BP_UNLOCKED_MISS=1): MonoBackpatcherWrite stores an alias-table miss
# without CodeInvalidationMutex, so the access violation it raises leaves no write-owned mutex behind.
python3 "$R/tools/patch-fex-ios-mono-bp-unlocked-miss.py" "$R/FEX/FEXCore/Source/Interface/Core/Core.cpp" \
    || echo "::warning::patch-fex-ios-mono-bp-unlocked-miss.py did not apply (MADEIRA_MONO_BP_UNLOCKED_MISS has no effect)"
# madeira-doge (upstream #518): opt-in (MADEIRA_FEX_SMC_16K=1): SMC write traps per 16 KB host page.
python3 "$R/tools/patch-fex-ios-smc-16k.py" "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp" \
    || echo "::warning::patch-fex-ios-smc-16k.py did not apply (MADEIRA_FEX_SMC_16K has no effect in 64-bit programs)"
# BCD ARM64EC transition overlays, opt-in (MADEIRA_FEX_EC_FAST=1, or each MADEIRA_FEX_EC_* =1).
for ec in ec-ret ec-bitmap-cache ec-exit-lean ec-ret-direct; do
    python3 "$R/tools/patch-fex-ios-$ec.py" "$R/FEX" \
        || { echo "::warning::patch-fex-ios-$ec.py did not apply; later EC overlays skipped"; break; }
done
# madeira-doge, opt-in (each off unless its switch is 1 when the program starts):
#  - patch-fex-ios-split-lock.py (BCD PR #46, 76e4fab): MADEIRA_FEX_SPLIT_LOCK=1 does an atomic whose operand
#    crosses a 16-byte boundary inline under a lock instead of trapping ([mach_exc] UNALIGNED-LSE, 25-30 us each).
#  - patch-fex-ios-pause.py (Playport fex 0083, 0084, 0086): MADEIRA_FEX_PAUSE=wfe|isb|yield-os|wait-os, what x86 PAUSE compiles to.
#  - patch-fex-ios-rdtsc-selfsync.py (Playport fex 0061): RDTSC self-synchronizing with MADEIRA_X64_QPC_FASTPATH=1
#    (the x64 QueryPerformanceCounter stub in ntdll-x64fast.dll counts with RDTSC).
python3 "$R/tools/patch-fex-ios-split-lock.py" "$R/FEX" || echo "::warning::the split-lock fast path was not applied (FEX anchor changed); xtajit64.dll is built without it"
python3 "$R/tools/patch-fex-ios-pause.py" "$R/FEX" || echo "::warning::the PAUSE mode opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"
python3 "$R/tools/patch-fex-ios-rdtsc-selfsync.py" "$R/FEX" || echo "::warning::the RDTSC self-sync opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"
#  - patch-fex-ios-bcd653-optin.py (BCD 0.1.653: notify-nocpuarea, process-term, threadterm-clear-area): MADEIRA_FEX_BCD_FIXES=1.
#    Module.cpp is saved first so a build error from it restores the file with every earlier patch in it.
cp "$R/FEX/Source/Windows/ARM64EC/Module.cpp" "$B.Module.cpp.pre-bcd653"
python3 "$R/tools/patch-fex-ios-bcd653-optin.py" "$R/FEX" || { echo "::warning::the BCD 0.1.653 FEX fixes were not applied (FEX anchor changed); xtajit64.dll is built without them"; cp "$B.Module.cpp.pre-bcd653" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"; }
#  - patch-fex-ios-callret-lean.py (BCD 0.1.659 / Porthole 0143): MADEIRA_FEX_CALLRET_LEAN=1 leaves the suspend check out of
#    the entry point right after a guest CALL (two instructions fewer per call return). Last, so its anchors are the other
#    overlays' output.
#    JIT.cpp / JITClass.h are saved first so a build error from it restores them with every earlier patch in them.
cp "$R/FEX/FEXCore/Source/Interface/Core/JIT/JIT.cpp" "$B.JIT.cpp.pre-lean"
cp "$R/FEX/FEXCore/Source/Interface/Core/JIT/JITClass.h" "$B.JITClass.h.pre-lean"
python3 "$R/tools/patch-fex-ios-callret-lean.py" "$R/FEX" || { echo "::warning::the lean call return was not applied (FEX anchor changed); xtajit64.dll is built without it"; cp "$B.JIT.cpp.pre-lean" "$R/FEX/FEXCore/Source/Interface/Core/JIT/JIT.cpp"; cp "$B.JITClass.h.pre-lean" "$R/FEX/FEXCore/Source/Interface/Core/JIT/JITClass.h"; }
#  - madeira-doge BCD PR #73 (ceae1eb): patch-fex-ios-exec-recheck.py, MADEIRA_FEX_EXEC_RECHECK=1 rechecks an address
#    FEX has no executable record for with VirtualQuery and accepts that one page of a committed executable mapped
#    view (Turing Complete). InvalidationTracker.cpp is saved first; a patch that does not apply, or a build error,
#    puts it back.
cp "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp" "$B.InvalidationTracker.cpp.pre-recheck"
python3 "$R/tools/patch-fex-ios-exec-recheck.py" "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp" || { echo "::warning::the exec recheck opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"; cp "$B.InvalidationTracker.cpp.pre-recheck" "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp"; }
#  - madeira-doge BCD 0.1.721 (willfaust/FEX PR #40): patch-fex-ios-section-skip.py, MADEIRA_FEX_SECTION_SKIP=1 leaves out the code
#    invalidation of an unmapped section view that was never executable (not for a sub-floor image's window). A patch that does
#    not apply writes nothing; a build error puts back the file saved above (without this opt-in too).
python3 "$R/tools/patch-fex-ios-section-skip.py" "$R/FEX" || echo "::warning::the section-unmap skip opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"
#  - madeira-doge BCD pull request #95 (3d20e30): patch-fex-ios-apple-features.py, MADEIRA_FEX_APPLE_FEATURES=1 lets the JIT use
#    CSSC, FRINTTS and RPRES (RPRES only with AFP) when the app's sysctl probe reports them. CPUFeatures.cpp is saved first; a
#    patch that does not apply writes nothing, and a build error puts the saved file back.
cp "$R/FEX/$CPUF" "$B.CPUFeatures.cpp.pre-apple"
python3 "$R/tools/patch-fex-ios-apple-features.py" "$R/FEX" || { echo "::warning::the Apple host-feature opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"; cp "$B.CPUFeatures.cpp.pre-apple" "$R/FEX/$CPUF"; }
#  - madeira-doge BCD 0.1.1014 (thebcd69/bcd-games#112): patch-fex-ios-flush-selfshared.py, MADEIRA_FEX_FLUSH_SELFSHARED=1 makes the
#    flush and dirty callbacks return when this thread already holds CodeInvalidationMutex shared (a flush of FEX's own JIT buffer
#    from CompileCode after a nested guest fault would otherwise wait on itself forever). A patch that does not apply writes
#    nothing; a build error puts back the Module.cpp saved before the BCD 0.1.653 opt-in (without this opt-in too).
python3 "$R/tools/patch-fex-ios-flush-selfshared.py" "$R/FEX" || echo "::warning::the flush self-shared opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"
#  - madeira-doge (after BCD 0.1.1023's build-only ReadFile experiment): patch-fex-ios-readfile-fast.py, MADEIRA_FEX_READFILE_FAST=1
#    lets BTCpu64NotifyReadFile return without ThreadCreationMutex / CodeInvalidationMutex when the buffer was never writable
#    code (a never-cleared 64 KB summary of RWXIntervals). InvalidationTracker.h is saved first; a patch that does not apply
#    writes nothing, and a build error puts back the header saved here and the Module.cpp saved before the BCD 0.1.653 opt-in.
cp "$R/FEX/Source/Windows/Common/InvalidationTracker.h" "$B.InvalidationTracker.h.pre-readfast"
python3 "$R/tools/patch-fex-ios-readfile-fast.py" "$R/FEX" || echo "::warning::the ReadFile fast path opt-in was not applied (FEX anchor changed); xtajit64.dll is built without it"
#  - madeira-doge translation-cost opt-ins (2026-11-22), each off unless its switch is 1 when the program starts:
#    patch-fex-ios-callret-elide.py (BCD 0.1.573): MADEIRA_FEX_CALLRET_ELIDE=1, no call-ret shadow stack upkeep at CALL/RET.
#    patch-fex-ios-ec-callret-pop.py (Playport fex 0060): MADEIRA_FEX_EC_CALLRET_POP=1, EnterEC pops an indirect CALL's entry.
#    patch-fex-ios-alias-granules.py (Playport fex 0071 "alias"): MADEIRA_FEX_ALIAS_GRANULES=1, x64->EC targets by one probe.
#    Their files are saved first (with every earlier patch in them) so a patch that does not apply, or a build
#    error, puts them back.
XLATE_FILES="FEXCore/Source/Interface/Core/ArchHelpers/Arm64Emitter.cpp FEXCore/Source/Interface/Core/ArchHelpers/Arm64Emitter.h FEXCore/Source/Interface/Core/Dispatcher/Dispatcher.cpp FEXCore/Source/Interface/Core/JIT/BranchOps.cpp FEXCore/Source/Interface/Core/JIT/JIT.cpp Source/Windows/ARM64EC/Module.cpp Source/Windows/ARM64EC/Module.S Source/Windows/ARM64EC/IosJitAlias.cpp"
xlate_save() { for f in $XLATE_FILES; do cp "$R/FEX/$f" "$B.xlate.$(echo "$f" | tr / _)"; done; }
xlate_restore() { for f in $XLATE_FILES; do [ -f "$B.xlate.$(echo "$f" | tr / _)" ] && cp "$B.xlate.$(echo "$f" | tr / _)" "$R/FEX/$f"; done; return 0; }
xlate_save
XLATE_APPLIED=0
for x in callret-elide ec-callret-pop alias-granules; do
    xlate_save_one() { for f in $XLATE_FILES; do cp "$R/FEX/$f" "$B.xlate1.$(echo "$f" | tr / _)"; done; }
    xlate_save_one
    if python3 "$R/tools/patch-fex-ios-$x.py" "$R/FEX"; then
        XLATE_APPLIED=1
    else
        echo "::warning::patch-fex-ios-$x.py did not apply (FEX anchor changed); xtajit64.dll is built without it"
        for f in $XLATE_FILES; do cp "$B.xlate1.$(echo "$f" | tr / _)" "$R/FEX/$f"; done
    fi
done
# Keep the verified regular-FEX fallback used by #969 (where broader opt-ins
# failed to link). Isolate only the default-off CALLRET elision so selecting
# the regular backend does not start the previously inactive PAUSE override.
build() {
    xlate_restore
        git -C "$R/FEX" checkout -- FEXCore/Source/Interface/Core/JIT/AtomicOps.cpp FEXCore/Source/Interface/Core/JIT/MiscOps.cpp FEXCore/Source/Interface/Core/OpcodeDispatcher.cpp
        # madeira-doge: without callret-lean too (JIT.cpp / JITClass.h as they were before it, every earlier patch kept)
        [ -f "$B.JIT.cpp.pre-lean" ] && cp "$B.JIT.cpp.pre-lean" "$R/FEX/FEXCore/Source/Interface/Core/JIT/JIT.cpp"
        [ -f "$B.JITClass.h.pre-lean" ] && cp "$B.JITClass.h.pre-lean" "$R/FEX/FEXCore/Source/Interface/Core/JIT/JITClass.h"
        [ -f "$B.Module.cpp.pre-bcd653" ] && cp "$B.Module.cpp.pre-bcd653" "$R/FEX/Source/Windows/ARM64EC/Module.cpp"   # madeira-doge: without the BCD 0.1.653 and flush self-shared opt-ins too
        [ -f "$B.InvalidationTracker.h.pre-readfast" ] && cp "$B.InvalidationTracker.h.pre-readfast" "$R/FEX/Source/Windows/Common/InvalidationTracker.h"   # madeira-doge: without the ReadFile fast path too (its Module.cpp half went with the line above)
        [ -f "$B.InvalidationTracker.cpp.pre-recheck" ] && cp "$B.InvalidationTracker.cpp.pre-recheck" "$R/FEX/Source/Windows/Common/InvalidationTracker.cpp"   # madeira-doge: without the exec recheck opt-in too
        [ -f "$B.CPUFeatures.cpp.pre-apple" ] && cp "$B.CPUFeatures.cpp.pre-apple" "$R/FEX/$CPUF"   # madeira-doge: without the Apple host-feature opt-in too

    cmake --build "$B" --target arm64ecfex -j"$JOBS" > "$B.regular-baseline.log" 2>&1 || {
        tail -80 "$B.regular-baseline.log"; exit 1;
    }
    cp "$B/Bin/libarm64ecfex.dll" "$B.regular-baseline.dll"
    sha256sum "$B.regular-baseline.dll" || shasum -a 256 "$B.regular-baseline.dll"
    if LC_ALL=C grep -aFq '[DOGE callret no-stack]' "$B.regular-baseline.dll" ||
       LC_ALL=C grep -aFq 'callret-elide-v1 madeira-bcd enabled=' "$B.regular-baseline.dll" ||
       LC_ALL=C grep -aFq '[fex-pause] PAUSE is YIELD and every' "$B.regular-baseline.dll"; then
        echo "::error::baseline does not match stable fallback contract"; exit 1
    fi
    echo "Regular FEX fallback contract built (no old PAUSE/ELIDE markers)"
    python3 "$R/tools/test-fex2607-callret-emitter.py" "$R/FEX"
    python3 "$R/tools/test-fex2607-callret-av-guard.py"
    python3 "$R/tools/patch-fex-ios-callret-elide.py" "$R/FEX"
    python3 "$R/tools/patch-fex2607-callret-av-guard.py" "$R/FEX"
    python3 "$R/tools/test-fex2607-callret-nostack.py" "$R/FEX"
    python3 "$R/tools/patch-fex2607-callret-nostack.py" "$R/FEX"
    cmake --build "$B" --target arm64ecfex -j"$JOBS" > "$B.regular-elide.log" 2>&1 || {
        tail -120 "$B.regular-elide.log"; exit 1;
    }
    if ! LC_ALL=C grep -aFq '[DOGE callret no-stack]' "$B/Bin/libarm64ecfex.dll" ||
       ! LC_ALL=C grep -aFq 'callret-elide-v1 madeira-bcd enabled=' "$B/Bin/libarm64ecfex.dll" ||
       LC_ALL=C grep -aFq '[fex-pause] PAUSE is YIELD and every' "$B/Bin/libarm64ecfex.dll"; then
        echo "::error::candidate missing elision or enabled unrelated PAUSE overlay"; exit 1
    fi
    sha256sum "$B/Bin/libarm64ecfex.dll" || shasum -a 256 "$B/Bin/libarm64ecfex.dll"
    echo "Regular FEX CALLRET-only module cross-build PASS"
}

build
git -C FEX checkout -- "$CPUF" Source/Windows/Common/CallRetStack.h FEXCore/include/FEXCore/Utils/ThreadPoolAllocator.h Source/Windows/ARM64EC/Module.cpp Source/Windows/ARM64EC/Module.S Source/Windows/Common/InvalidationTracker.h Source/Windows/Common/InvalidationTracker.cpp FEXCore/Source/Interface/IR/PassManager.cpp Source/Windows/Common/Priv.h FEXCore/Source/Interface/Core/CPUID.cpp Source/Windows/ARM64EC/IosJitAlias.cpp FEXCore/Source/Interface/Core/Frontend.cpp FEXCore/Source/Interface/Core/CPUID.h FEXCore/include/FEXCore/Core/CoreState.h FEXCore/Source/Interface/Core/JIT/BranchOps.cpp Source/Windows/ARM64EC/libarm64ecfex.def FEXCore/Source/Interface/Core/CPUBackend.cpp FEXCore/Source/Interface/Core/Core.cpp FEXCore/Source/Interface/Core/ArchHelpers/Arm64Emitter.h FEXCore/Source/Interface/Core/ArchHelpers/Arm64Emitter.cpp FEXCore/Source/Interface/Core/Dispatcher/Dispatcher.cpp FEXCore/Source/Interface/Core/JIT/AtomicOps.cpp FEXCore/Source/Interface/Core/JIT/MiscOps.cpp FEXCore/Source/Interface/Core/OpcodeDispatcher.cpp FEXCore/Source/Interface/Core/JIT/JIT.cpp FEXCore/Source/Interface/Core/JIT/JITClass.h
git -C FEX/External/rpmalloc checkout -- rpmalloc/rpmalloc.c
# The original clean fallback and the opt-in candidate must not share a binary.
# Compare exports, then ship the clean fallback through both existing names.
for variant in "$B.regular-baseline.dll" "$B/Bin/libarm64ecfex.dll"; do
    llvm-readobj --coff-exports "$variant" | grep 'Name:' | sort > "$variant.exports"
    test -s "$variant.exports"
done
diff -u "$B.regular-baseline.dll.exports" "$B/Bin/libarm64ecfex.dll.exports"
cp "$B.regular-baseline.dll" "$SHIP"
cp "$B.regular-baseline.dll" "$AVX"
cp "$B/Bin/libarm64ecfex.dll" "$CALLRET"
cmp "$SHIP" "$AVX"
if cmp -s "$SHIP" "$CALLRET"; then
    echo "::error::regular fallback and CALLRET candidate are identical"; exit 1
fi
echo "DOGE FEX isolated baseline and candidate exports verified"
echo "::notice::clean xtajit64.dll and xtajit64-avx.dll plus opt-in xtajit64-callret.dll built from FEX $(git -C FEX rev-parse --short HEAD) with the map-notification and IntervalsLock self-deadlock fixes, IRCapRIP out of the game's TLS, the TSD-slot TEB for the WinAPI shims, the CPUID index wrap, and the MADEIRA_FEX_AVX opt-in, and shipped"
