#!/usr/bin/env python3
"""Host-only guardrails for the experimental FEX disk-cache switch.
With --fex-source, also check the fully overlaid FEX-2612 source copy.
This does not claim a device-run or executable build test.
"""
import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--fex-source", type=Path)
args = parser.parse_args()
def require(ok, name):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        raise SystemExit(1)

bridge = (ROOT / "app/Madeira/WineProcessBridge.m").read_text()
catalog = (ROOT / "app/Madeira/ConfigCatalog.generated.swift").read_text()
overlay = (ROOT / "tools/patch-fex-ios-diskcache.py").read_text()
build = (ROOT / "tools/build-xtajit64-fex2612.sh").read_text()
workflow = (ROOT / ".github/workflows/build-ipa.yml").read_text()

require(bool(re.search(r'key: "env.MADEIRA_FEX_DISKCACHE".*kind: \.bool, defaultValue: "0"', catalog)),
        "user sees a default-off boolean switch")
selector = (ROOT / "build/madeira_fex_select.h").read_text()
require("madeira_fex_variant(fexNew, fexCache, elide, avxEnv, use_arm64ec" in bridge and
        "madeira_fex_exact_one(cache)" in selector and
        "if (madeira_fex_wants_new(fex, cache))" in selector and
        'if (have_new) return "xtajit64-fex2612.dll"' in selector,
        "exact opt-in selects 2612; off retains regular backend choice")
require('CONFIG_DISKCACHE, Enabled ? "1" : "0"' in overlay and
        'CONFIG_DISKCACHEANONCACHING, "0"' in overlay and
        'CONFIG_DISKCACHEFILEMAPPING, "0"' in overlay and
        'CONFIG_DISKCACHEMEMORYSIZE, "0"' in overlay and
        'CONFIG_DISKCACHEMAXFILESIZE, "268435456"' in overlay and
        "PendingLimit = 8 * 1024 * 1024" in overlay,
        "cache policy is file-backed and bounded")
require('if (!IosUnpublished && Region && Region->FileStartVA)' in overlay and
        "if (NtFlushInstructionCache" in overlay and
        "memcpy(Dest + FEXCore::DualMap::WriteOffset" in overlay,
        "nested compilation bypasses cache; cached code uses existing JIT allocator")
require(build.index('patch-fex-ios-diskcache.py') < build.index('cmake -S "$S"') and
        "FEX-2612 DLL lacks the disk-cache overlay marker" in build and
        "FEX-2612 disk-cache module missing from packaged app" in workflow,
        "build requires overlay and release requires packaged module")
if args.fex_source:
    for path, markers in {
        "Source/Windows/ARM64EC/Module.cpp": ["MADEIRA_FEX_DISKCACHE", "CONFIG_DISKCACHEPATH"],
        "FEXCore/Source/Interface/Core/Core.cpp": ["!IosUnpublished && Region && Region->FileStartVA", "reused {} translated blocks"],
        "FEXCore/Source/Interface/Core/JIT/JIT.cpp": ["HostBytes.size() > 1024 * 1024", "memcpy(Dest + FEXCore::DualMap::WriteOffset"],
        "FEXCore/Source/Interface/Core/DiskCache.cpp": ["PendingLimit = 8 * 1024 * 1024", "database read={} write={}"],
    }.items():
        text = (args.fex_source / path).read_text()
        require(all(m in text for m in markers), f"patched source: {path}")
print("PASS (host checks only)")
