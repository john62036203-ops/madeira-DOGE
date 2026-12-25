# Phase 2: profile-guided offline translation (experimental, development only)

Build 950 validated the opt-in FEX-2612 FOZ per-block disk cache on an iPhone:
the second FF7 Remake run reported 93,000 reused translated blocks and 28,609
actual compiles, versus 103,139 compiles with the cache off in a different
run. These are observations, not a controlled FPS benchmark. Memory pressure
and background GPU errors remain separate issues.

The intended phase-2 switch will be per-game, default off, independent from
the existing disk-cache switch. Do **not** expose a nonfunctional switch or
enable FEX's experimental mapped-cache loader merely by setting its WIP
option. Do not publish an IPA for this developer-tool-only change.

## Seed-map experiment

Based on the pinned [FEX-2612 offline compiler](https://github.com/FEX-Emu/FEX/blob/76adaa0f69d5534cd4d6978983d3a165ae39242c/Source/Tools/FEXOfflineCompiler/Main.cpp)
and [Windows image tracker](https://github.com/FEX-Emu/FEX/blob/76adaa0f69d5534cd4d6978983d3a165ae39242c/Source/Windows/Common/ImageTracker.cpp)
(MIT), the first developer tool builds a bounded CodeMap from the entry point
and x64 exception directory of an authorized, local PE image. A CodeMap
contains file identity and guest RVAs only; it is **not** ARM64 code, a FOZ
database, a signed executable, or a ready-to-load AOT cache.

Example (using a self-built test executable, not a game download):
```
python tools/fex-aot-seed-map.py sample.exe --windows-path 'C:\\test\\sample.exe' --output sample.codemap
```
Requires the Python xxhash package or a system library with XXH3. The output
is created exclusively, refuses malformed images, and defaults to 4096
seeds (hard cap 65536). It does not execute or modify the PE. The same-file
SHA-256 is printed for later identity verification. The upstream compiler
generates one image from a sanitized CodeMap with the Windows path visible
in that environment. Its output must never be imported into Madeira until
the format, actual code generation, and execution compatibility are proven.

Host test (set AOT_TEST_CC to an x64 MinGW compiler or let the test discover
one on PATH):
```
AOT_TEST_CC=/path/to/x86_64-w64-mingw32-clang python tools/test-fex-aot-seed-map.py
```

## Remaining gates before a user-facing AOT switch

1. Confirm the pinned compiler builds for the intended ARM64EC host and
   compiles a synthetic PE through its actual generate entry point. Confirm
   resulting cache's header, image identity, relocations, codegen features
   and build/ABI namespace with a decoder. The current FEX code-map compiler
   has a placeholder cache config ID; this must not permit cross-build reuse.
2. Develop a bounded, profile-guided path for Madeira: learn actual hot
   blocks, verify guest file/section identity and bytes, prioritize hot
   entries, stop under critical memory pressure, and do not retain large
   decoded IR or eagerly copy whole caches. No arbitrary cache imports.
3. Integrate verified pretranslated blocks into the existing iOS FEX JIT
   pool only via its established alias/relocation/flush path. Preserve JIT
   fallback for misses and invalidation; do not bypass iOS executable-memory
   or signing protections. The upstream WIP mapped-cache path uses a
   different format and has eager-copy/execute mapping assumptions.
4. Add the explicit per-game, default-off switch only when it performs
   actual generation or consumption. Keep existing FEX disk cache behavior
   unchanged with the switch off, no influence on Steam Cloud/save files.
   Validate generated/loaded/missed counters and full Mac CI; compare a
   synthetic program's correctness across old FEX/JIT, FOZ, and AOT. Then
   package a test build for iPhone validation, not a claimed FPS improvement.
