#!/bin/bash
# madeira-doge: build the ARM64EC FEX module from upstream FEX-2612 with Madeira's iOS changes
# carried over (tools/fex2612/madeira-ios-on-fex2612.patch), and ship it as
# app/Madeira/arm64ec-windows/xtajit64-fex2612.dll. It is only used when a game sets
# env.MADEIRA_FEX_2612 = 1 (WineProcessBridge.m links xtajit64.dll to it); otherwise the
# regular xtajit64.dll (FEX-2607 based, tools/build-xtajit64.sh) runs, unchanged.
#
# The patch is the merge of willfaust/FEX 3bec2ac (Madeira's FEX on FEX-2607) with FEX-2612:
#  - FEX-2612 replaced CodeBuffer management (SharedCodeBufferManager, lock-free
#    allocation); the iOS pool machinery (ml364 degraded carves, ml460/ml1106 generation
#    sweep, ml1035 owner-aware migrate lock, ml1052 straight-to-max growth) is rebuilt on it,
#    and MADEIRA_FEX_CODE_MAX_MB is built in (was patch-fex-ios-code-max.py).
#  - JIT copies go to the dual-mapped RW mirror; delivery-mode (ml455) compiles never swap
#    or clear the shared buffer.
#  - The WOW64 module is NOT ported (FEX-2612's as is); only the ARM64EC target is built.
# Then the same patch-fex-ios-*.py overlays as tools/build-xtajit64.sh are applied; any that
# no longer match FEX-2612 are skipped with a warning (the AVX opt-in is already in the patch).
# Run from the repository root. Never fails the IPA build on its own (the workflow step is
# continue-on-error) and never touches xtajit64.dll.
set -eu
R="$(pwd)"
MINGW="${MINGW:-$R/toolchains/llvm-mingw-20260421-ucrt-macos-universal/bin}"
export PATH="$MINGW:$PATH"
S="${FEX2612_SRC:-$R/build/fex2612/src}"
B="${FEX2612_BUILD:-$R/build/fex2612/build}"
OUT="$R/app/Madeira/arm64ec-windows/xtajit64-fex2612.dll"
JOBS="$(sysctl -n hw.ncpu 2>/dev/null || nproc)"
FEX_TAG=FEX-2612
FEX_TAG_COMMIT=76adaa0f69d5534cd4d6978983d3a165ae39242c
RPMALLOC_COMMIT=812c2b9cf4310ffacf14e6b64066e78ab0c394b5   # willfaust/rpmalloc ios-madeira (as Madeira's FEX pins)

rm -f "$OUT"

echo "=== FEX-2612 source ==="
if [ ! -d "$S/.git" ] || [ "$(git -C "$S" rev-parse HEAD 2>/dev/null)" != "$FEX_TAG_COMMIT" ]; then
    rm -rf "$S"
    mkdir -p "$(dirname "$S")"
    git init -q "$S"
    git -C "$S" remote add origin https://github.com/FEX-Emu/FEX.git
    git -C "$S" fetch -q --depth=1 origin "refs/tags/$FEX_TAG:refs/tags/$FEX_TAG"
    git -C "$S" -c advice.detachedHead=false checkout -q "$FEX_TAG"
fi
[ "$(git -C "$S" rev-parse HEAD)" = "$FEX_TAG_COMMIT" ] || { echo "::error::$FEX_TAG is not $FEX_TAG_COMMIT"; exit 1; }
git -C "$S" checkout -q -- . 2>/dev/null || true
git -C "$S" clean -qfd -e External -e Source/Common/cpp-optparse
git -C "$S" apply "$R/tools/fex2612/madeira-ios-on-fex2612.patch"
echo "  $FEX_TAG + madeira-ios-on-fex2612.patch"

echo "=== submodules ==="
for sm in External/vixl External/fmt External/range-v3 External/xxhash External/unordered_dense \
          External/zydis External/tracy External/jemalloc_glibc Source/Common/cpp-optparse; do
    git -C "$S" submodule update --init --depth 1 "$sm" > /dev/null 2>&1 \
        || git -C "$S" submodule update --init "$sm" > /dev/null
done
# rpmalloc: Madeira's iOS fork, not FEX-2612's pin.
if [ "$(git -C "$S/External/rpmalloc" rev-parse HEAD 2>/dev/null)" != "$RPMALLOC_COMMIT" ]; then
    rm -rf "$S/External/rpmalloc"
    git init -q "$S/External/rpmalloc"
    git -C "$S/External/rpmalloc" remote add origin https://github.com/willfaust/rpmalloc.git
    git -C "$S/External/rpmalloc" fetch -q --depth=1 origin "$RPMALLOC_COMMIT"
    git -C "$S/External/rpmalloc" -c advice.detachedHead=false checkout -q FETCH_HEAD
fi
git -C "$S/External/rpmalloc" checkout -q -- .

echo "=== Madeira FEX overlays (as tools/build-xtajit64.sh) ==="
CPUF="Source/Windows/Common/CPUFeatures.cpp"
applied=0; skipped=""
overlay() {   # overlay <name> <args...>: apply one patch-fex-ios script, skip it if FEX-2612 moved its anchors
    local n="$1"; shift
    if python3 "$R/tools/patch-fex-ios-$n.py" "$@" > /dev/null 2>&1; then
        applied=$((applied + 1))
    else
        skipped="$skipped $n"
    fi
}
overlay mapview-selfshared "$S/Source/Windows/ARM64EC/Module.cpp"
overlay intervals-reentry "$S/Source/Windows/Common"
overlay ircap-tls "$S/FEXCore/Source/Interface/IR/PassManager.cpp"
overlay teb-tsd "$S/Source/Windows/Common/Priv.h"
overlay cpuid-index "$S/FEXCore/Source/Interface/Core/CPUID.cpp"
overlay cpu-brand "$S/FEXCore/Source/Interface/Core/CPUID.cpp"
overlay cpuid-mask "$S/FEXCore/Source/Interface/Core/CPUID.h"
overlay alias-full-quiet "$S/Source/Windows/ARM64EC/IosJitAlias.cpp"
overlay pool-null "$S/FEXCore/include/FEXCore/Utils/ThreadPoolAllocator.h"
overlay invalid-bytes "$S/FEXCore/Source/Interface/Core/Frontend.cpp"
overlay inline-smc-split "$S/FEXCore/Source/Interface/Core/Frontend.cpp"
overlay rwx-section-smc "$S"
overlay codelock-reentry "$S/Source/Windows/Common/InvalidationTracker.cpp"
overlay codelock-why "$S"
overlay heap-holder-inval "$S/Source/Windows/Common/InvalidationTracker.cpp"
overlay callret-trust "$S/FEXCore/Source/Interface/Core/JIT/BranchOps.cpp"
overlay ssa-bytes "$S/FEXCore/Source/Interface/Core/JIT/JIT.cpp"
overlay smc-read "$S/Source/Windows/ARM64EC/Module.cpp"
overlay alias-retire-jit "$S/Source/Windows/ARM64EC/IosJitAlias.cpp"
overlay rpmalloc-span8 "$S/External/rpmalloc/rpmalloc/rpmalloc.c" --span-mb 4
overlay branch-history "$S"
overlay reg-trace "$S"
overlay launcher-smc "$S/Source/Windows/ARM64EC/Module.cpp"
overlay native-thread "$S/Source/Windows/ARM64EC/Module.cpp"
overlay early-images "$S/Source/Windows/ARM64EC/Module.cpp"
overlay exitlink-null "$S"
overlay xp-callers "$S"
overlay mono-bp-unlocked-miss "$S/FEXCore/Source/Interface/Core/Core.cpp"
overlay smc-16k "$S/Source/Windows/Common/InvalidationTracker.cpp"
overlay split-lock "$S"
overlay pause "$S"
overlay rdtsc-selfsync "$S"
overlay exec-recheck "$S/Source/Windows/Common/InvalidationTracker.cpp"
overlay section-skip "$S"
overlay apple-features "$S"
echo "  $applied applied; skipped (anchors moved in FEX-2612):${skipped:- none}"
echo "  not applied by design: avx (in the patch), code-max (in the patch), trace-tail (diagnostic),"
echo "  ec-* / callret-lean / ec-callret-pop / alias-granules / bcd653 (anchors gone in FEX-2612)"

# Exact-pin ARM64EC emitter test switch. Fail closed if any source anchor changed.
PYTHONDONTWRITEBYTECODE=1 python3 "$R/tools/test-fex2612-callret-elide.py" "$S"
python3 "$R/tools/patch-fex2612-ios-callret-elide.py" "$S"
python3 "$R/tools/patch-fex2612-ios-callret-elide.py" "$S" # idempotency gate

# This overlay is required for safe iOS disk-cache reads/writes. A moved
# anchor must fail this optional DLL build rather than ship an unsafe cache.
python3 "$R/tools/patch-fex-ios-lazy-index.py" "$S"
python3 "$R/tools/patch-fex-ios-diskcache.py" "$S"
python3 "$R/tools/patch-fex-aot-device-audit.py" "$S"
python3 "$R/tools/patch-fex-aot-reconcile.py" "$S"
python3 "$R/tools/patch-fex-aot-reconcile.py" "$S" # idempotency gate
python3 "$R/tools/patch-fex-aot-owned-seed.py" "$S"
python3 "$R/tools/patch-fex-aot-owned-seed.py" "$S" # idempotency gate
python3 "$R/tools/patch-fex-aot-profile.py" "$S"
python3 "$R/tools/patch-fex-aot-profile.py" "$S" # idempotency gate
c++ -std=c++20 -Wall -Wextra -Werror -O2 "$R/tools/test-fex-aot-profile.cpp" -o "$B.profile-test"
"$B.profile-test"
c++ -std=c++20 -Wall -Wextra -Werror -O2 "$R/tools/test-fex-aot-owned-seed.cpp" -o "$B.owned-seed-test"
"$B.owned-seed-test"
c++ -std=c++20 -Wall -Wextra -Werror -O2 "$R/tools/test-fex-aot-reconcile.cpp" -o "$B.reconcile-test"
"$B.reconcile-test"
ASAN_OPTIONS=detect_leaks=0 CXX=c++ python3 "$R/tools/test-fex-lazy-index.py" "$S"
python3 "$R/tests/host/check-fex-diskcache.py" --fex-source "$S"

echo "=== configure + build (arm64ecfex only) ==="
cmake -S "$S" -B "$B" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_TOOLCHAIN_FILE="$S/Data/CMake/toolchain_mingw.cmake" \
    -DMINGW_TRIPLE=arm64ec-w64-mingw32 -DTUNE_CPU=cortex-a78 \
    -DFEX_IOS_HOST_BUILD=ON \
    -DCMAKE_C_FLAGS=-DFEX_IOS_HOST=1 -DCMAKE_CXX_FLAGS=-DFEX_IOS_HOST=1 \
    -DCMAKE_ASM_FLAGS=-DFEX_IOS_HOST=1 \
    -DENABLE_LTO=OFF -DENABLE_FEX_ALLOCATOR=ON -DENABLE_JEMALLOC_GLIBC_ALLOC=ON \
    -DBUILD_FEXCONFIG=OFF -DENABLE_CCACHE=OFF -DBUILD_TESTING=OFF -DBUILD_THUNKS=OFF \
    -DENABLE_ASSERTIONS=OFF > "$B.cfg.log" 2>&1 \
    || { tail -30 "$B.cfg.log"; exit 1; }
if ! cmake --build "$B" --target arm64ecfex -j"$JOBS" > "$B.build.log" 2>&1; then
    grep -m 20 "error" "$B.build.log"
    exit 1
fi

# Same export list as the regular module: the Wine side resolves these by name.
REG="$R/app/Madeira/arm64ec-windows/xtajit64.dll"
if [ -f "$REG" ]; then
    exp() { "$MINGW/llvm-readobj" --coff-exports "$1" | awk '$1 == "Name:" { print $2 }' | sort -u; }
    MISSING=$(comm -23 <(exp "$REG") <(exp "$B/Bin/libarm64ecfex.dll"))
    if [ -n "$MISSING" ]; then
        echo "::error::xtajit64-fex2612.dll lacks exports xtajit64.dll has: $(echo $MISSING)"
        exit 1
    fi
fi
LC_ALL=C grep -aFq '[fex-diskcache] requested' "$B/Bin/libarm64ecfex.dll" || {
    echo "::error::FEX-2612 DLL lacks the disk-cache overlay marker"
    exit 1
}
LC_ALL=C grep -aFq 'callret-elide-2612-v1 madeira-doge' "$B/Bin/libarm64ecfex.dll" || {
    echo "::error::FEX-2612 DLL lacks callret-elide marker"
    exit 1
}
for marker in '[doge-aot-profile] hints=' '[doge-aot-profile] warm hit rva=' '[doge-aot-profile] saved hints='; do
    LC_ALL=C grep -aFq "$marker" "$B/Bin/libarm64ecfex.dll" || {
        echo "::error::FEX-2612 DLL lacks profile marker: $marker"
        exit 1
    }
done
cp "$B/Bin/libarm64ecfex.dll" "$OUT"
echo "::notice::xtajit64-fex2612.dll built from $FEX_TAG + Madeira iOS changes ($applied overlays${skipped:+, skipped:$skipped}); used only with env.MADEIRA_FEX_2612 = 1"
