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

## Actual upstream compiler build and host smoke test

The exact pinned upstream source (including pinned build dependencies) has
now been built on Linux x86_64 using llvm-mingw 20260421 (Clang 22.1.4),
CMake 4.5.1 and Ninja 1.13.2. Build target `FEXOfflineCompiler` completed
204 steps; the produced `FEXOfflineCompiler64.exe` is COFF-ARM64EC
(machine 0xA641, 4,018,176 bytes), not an iOS executable. The host CPU
probe must be disabled during cross compilation (`-DTUNE_CPU=none`).
The upstream Windows target adds a Wine builtin marker and has Windows
NTDLL imports. Whether it runs on native Windows Arm is a smoke test,
not an assumption.

The separate developer-only CI workflow builds from the same pin and
uses a free Windows Arm runner to attempt generation from our synthetic
PE and CodeMap. It never publishes or modifies the Madeira IPA. The
`fex-aot-inspect.py` tool checks bounded FXCC v2 structure, pinned FEX hash,
block/code/page and relocation ranges, and the expected output filename.
Its six byte-fixture tests passed; passing inspection does not prove
executability, correct relocation semantics or iOS compatibility.


Native Windows Arm smoke test (run 51726147344) built the compiler and
seed map successfully, then exited with access violation 0xC0000005 before
producing an FXCC file. This does not establish that x86 translation or the
seed format is wrong. The next controlled test uses Ubuntu Arm and official
Wine 10, verifies native ARM64 and ARM64EC probes first, then attempts
actual cache generation with the same fixture. Wine package ARM64EC support
must be demonstrated, not inferred from the version. No cache is loaded by
Madeira and no IPA is published by this workflow.


The Ubuntu 26.04 distribution Wine test (run 51730613277) established that
the native ARM64 fixture runs, but the tiny ARM64EC probe fails before FEX
starts (illegal instruction, experimental ARM64EC loader, NTDLL
STATUS_NOT_SUPPORTED). The distribution package only lists native ARM64
NTDLL/kernel32. Therefore the next test uses the pinned official Hangover
12.0-rc3 Ubuntu 26.04 release (FEX 2612.1 bundled in its runtime). Its
published archive SHA-256 is checked and the actual four ARM64 package
files were inspected; the hybrid NTDLL has nonzero CHPE metadata. This is
only the smoke-test execution environment, not a Madeira dependency or
claim of iOS compatibility. The compiler being tested is still built from
Madeira's exact FEX pin, not the Hangover engine.

Hangover 12.0-rc3 run 51738324847 passed both independent native ARM64
and ARM64EC runtime probes. The actual FEX compiler then faulted at
RVA 0x43f58 reading address 0x18, before emitting a cache. The exact
downloaded CI executable's ARM64 word at that RVA is 0xf9400c09
(ldr x9, [x0, #0x18]); this matches a null-object dereference. Source
inspection found an upstream initialization order bug: Windows main
calls Logging::Init (reads SILENTLOG via FEX config) before the config
Meta pointer is initialized; Config::GetConv dereferences Meta directly.
This is a strong candidate, not yet confirmed by a successful run.
The next smoke build only initializes the normal config before Logging::Init,
adds flushed boot markers and verifies the tool can print usage before
attempting the synthetic PE. It does not patch the Madeira iOS runtime,
loosen cache validation or modify the IPA. The smoke tool now has a
local diagnostic source patch on top of the pinned upstream revision.

Run 51746138924 confirmed the config initialization fix: both ARM probes,
the offline compiler startup markers, and its usage command passed. The
actual synthetic x64 fixture produced a cache file after visiting 25 seed
entries. The compiler's log reports success, including recovery of an
overcommit access violation via its vectored handler. Independent FXCC
inspection rejected the relocation table. Therefore this is real generated
output, not yet validated code. The prior workflow retained logs only, so
the next run retains the bounded synthetic cache even on inspection failure
and distinguishes invalid relocation kinds, offsets and ordering. It
continues to reject all previously invalid inputs. The pinned upstream
SaveData writes raw 48-byte Relocation records, and LoadCache groups them
by host page with upper_bound; we must not remove ordering/bounds checks
merely to accept this output. No game data, IPA or runtime changes.


### Mapped-cache relocation offset regression (developer smoke only)

Run 51753876203 retained the actual 50,176-byte synthetic FXCC-v2 output (SHA-256
`71f8f593fedccbfcdc7a4271af0054503ec91aa2a55aae25b9ea69c4a148af08`). It contains
118 guest block mappings, 24,576 bytes of host code and 351 relocations. All relocation
kinds are mapped-cache types 0/2/3, but offsets repeat and range only from 0x1c to
0x12b8; 23 same-page inversions and one cross-page inversion. The failure is not a
different struct size or an overly strict decoder. In the pinned JIT.cpp,
EmitJITCode writes into a zero-based temporary buffer and migrates to the shared
CodeBuffer without adjusting the newly emitted relocation offsets; SaveData then
uses these offsets against the entire shared buffer. The developer-only smoke
compiler now rebases just the new unit's relocations at migration by HostCodeOffset,
then sorts them before mapped FXCC serialization. Its inspector rejects overlapping
writes, misaligned/out-of-bounds full relocation widths and unsupported mapped
relocation kinds. This does not patch or enable Madeira's live runtime, FOZ or
existing release. Regenerate from the original fixture; never execute or salvage
the previous invalid cache. Actual structural and execution parity remain gates.

### Verified raw mapped-cache contents; host execution gate

Run 51761736613 passed both compiler and generation jobs. The archived synthetic
FXCC output is 50,176 bytes, SHA-256
`f82644db5bd1f192680cd21cfe98b80aff2412bfd6f28f3fc48cb6059dd71d0b`.
All 351 relocations now pass strict order, full-width, and nonoverlap checks.
Independent decoding of the actual serialized bytes confirms all 25 named
symbol literals are zero, all 102 guest RIP literals equal serialized base plus
relative RIP, and all 224 MOV-wide sequences reconstruct the same expected
64-bit values in their specified registers. All guest-page back-references
match the forward mappings (103 and 21 entries across two pages).
The synthetic-value verifier is deliberately restricted to the known fixture,
not a generic cache loader. Fourteen unit tests pass; the same verifier passed
on this actual retained cache.

The next CI gate builds arm64ecfex at the exact same source pin, restoring the
offline-only JIT relocation patch before runtime compilation. It adds a
developer-only runtime marker and a mapped-cache dispatch marker. The fixture
checks a computed return value, prints a distinctive success marker and exits.
The same runner, binary, cache-generation codegen options and pinned runtime
run it first with an empty mapped-cache directory, then with only the newly
generated, identity-checked synthetic FXCC file. FOZ is disabled in both
cases. The gate requires the pinned runtime marker, correct guest result, a
cache load for this fixture and evidence of a mapped dispatch. The isolated
CI runner's installed DLL is temporarily replaced and restored; no user Wine
prefix or Madeira release is changed. CodeGen configuration/CPU/ABI identity
still needs robust production namespacing; config ID 0 is only safe for this
closed synthetic experiment. Host runtime success alone cannot establish
iOS executable mapping support or game performance.

### Matching host runtime execution proven; Madeira codegen compatibility gate

Run 51769454499 succeeded in both jobs with the pinned instrumented host
runtime and compiler. The newly generated, fully checked FXCC contained
119 guest block mappings, 24,576 host-code bytes, and 354 relocations, SHA-256
`4b5c50a0daf30b3e142730cf935f24bcbb3f9b209ad4d6be77b4b2d8f5470f5a`.
The control process used the pinned runtime, no mapped cache, and returned
the correct result. The mapped process logged the matching
`Loaded cache: sample.exe-779816be9964030a`, three dispatches into the actual
mapped ARM64 code buffer, and the same successful guest output/exit.
This establishes actual ahead-of-time host execution of the synthetic PE,
not just cache serialization. It does not establish iOS ABI parity.

The existing Madeira FEX-2612 build uses the same upstream commit but adds a
large iOS-specific source patch, custom rpmalloc, ARM64EC codegen and
environment-driven Apple CPU-feature decisions. The observed host cache must
not be used as an iOS cache. In particular:

* `tools/build-xtajit64-fex2612.sh` compiles with FEX_IOS_HOST, Madeira's
  allocator fork and iOS-specific overlays. The host smoke compiler does not.
* `CPUFeatures.cpp` in the iOS patch synthesizes the Apple host feature set
  (including FEX_MADEIRA_HOSTPROBE and FEX_HOSTFEATURES); these decisions
  change generated instructions. A matching upstream git hash alone is not
  a codegen identity.
* The iOS bridge aliases executable PE addresses into the JIT pool:
  IosJitReverseTranslate / IosJitTranslate in Module.cpp alter image lookup.
  Mapped cache guest addresses must use the actual runtime address space.
* The existing CodeCache.cpp iOS patch explicitly notes the mapped persistent
  cache path is not used. Windows FinalizeCodePages writes directly to
  CodeBuffer and ImageTracker maps the file executable; this cannot just be
  turned on with a config flag. On iOS use an existing confirmed RW mirror,
  checked non-executable file reads, coordinated instruction-cache flushing,
  bounded allocations, and publish lookup entries only after successful
  finalization. Failure must leave normal JIT and FOZ unchanged.
* Producer identity must include the exact patched codegen build, effective
  Apple CPU capabilities, ABI and relevant settings, and exact guest binary
  SHA-256. The experimental zero config ID is not suitable for real devices.
  Only trusted locally produced caches, not imported arbitrary machine code.

The developer-only `fex-aot-ios-probe.yml` now builds the actual Madeira
ARM64EC runtime using its existing build script on a standard free x64
runner, stores the pinned source and DLL identity, and attempts the same
patched tree's FEXOfflineCompiler target. The goal is to establish actual
compile/link compatibility and expose concrete missing iOS runtime
dependencies before changing codegen or the mapped loader. The probe runs
no cache on the phone, uploads diagnostics only, and does not touch Release.

### Real iOS runtime builds; standalone compiler requires runtime services

Run 51776724184 cross-built the exact production iOS FEX-2612 DLL with all
35 overlays and disk-cache checks passing. Source diff SHA-256:
`87af67a43f920d1a352c623d59756bb0163dd27aacad1dc2a6ae17587956496a`;
DLL SHA-256:
`9d266055451a71b2dc566b3a4741b4d86f6ac42ebfdd7e8da54dd00aee47534a`.
The offline compiler compiled but failed to link: 15 unresolved symbols
include real subfloor mapping queries (IosSubfloorEnum, IosSubfloorToReal,
IosSubfloorWindowForCode), IosJitReverseTranslate, the Mono bridge,
DualMap::WriteOffset, and trace diagnostics. These are not optional dummy
functions: the iOS frontend actually uses subfloor mappings during decoding
and IR generation. In particular, its IosXl.Low, Size, and Delta become
immediate IR constants, so merely matching the CPU flags and PE SHA cannot
establish cross-process AOT validity for these blocks.

Next link-only gate compiles the upstream offline CLI into the actual
runtime DLL using its own real symbol implementations, with a temporary
export to preserve the full link path. This is a disposable CI experiment:
the CLI resets global configuration, creates a separate context and
installs exception handlers and is **never called** inside the module.
There is no production change or cache execution. It determines whether
a compiler path can share the production codegen without fabricated
alias state. A real integration must use the live initialized context
and verified mapped ranges, omit subfloor-dependent blocks or explicitly
validate all their address dependencies, and preserve the established
iOS JIT allocator and invalidation rules. A successful link does not imply
the CLI is safe to invoke; its lifecycle must be redesigned before that.

### Embedded offline compiler link passed; bounded native preflight

Run 51783776392 completed successfully. Build log shows the real ARM64EC
module links with all offline-compiler code retained through
`FEXOfflineCompilerLinkProbe` (temporary module SHA-256
`ae4608ae685d1a6d31d0918bb0c3985cf7c11b4e714776a1e64f0e5998681204`).
This resolves the known 15 standalone linkage errors without stubs. Neither
the CLI nor any iOS AOT code was executed. Production Release #950 is unchanged.

The upstream pinned CodeCache::LoadCache initially memcpy's the header and
walks attacker-/corruption-controlled counts without span bounds checks.
EnableLoadedSection publishes mappings before finalization, and the Windows
ImageTracker currently maps the source file executable. None of that is a
safe direct integration for iOS.

Added `tools/fex-aot-fxcc-validate.h`, a native C++20 read-only preflight
for the deliberately narrow initial FXCC v2 subset. It checks exact pinned
format and image-relative bounds, overflow, host code and relocation offsets,
only synthetic-proven relocation kinds 0/2/3 (no named thunks or patchable
data), bounded aggregate page references, exact bidirectional page membership,
truncations and trailing bytes. Restricts initial file/code sizes to 16/8 MiB;
the caller supplies exact byte length and validated image size/base. No code
allocation, relocation, publication, or execution is performed. Structure
does not prove trusted producer, codegen equivalence, or byte identity.

Native tests cover valid synthetic layout, malformed records, all 8,216
truncations, 4,000 deterministic random mutations and a true retained
compiler-generated 118-entry/351-relocation FXCC fixture (local test only,
no executable bytes committed). Normal -Wall/-Wextra/-Werror and ASan/UBSan
passed (LeakSanitizer disabled in sandbox). CI runs both native tests and
cross-compiles this real validator in the temporary exact iOS runtime module
with a second link-only marker `FEXAOTValidateProbe`. No production code is
loaded or published. Next: use a bounded non-executable read path with exact
file length, producer manifest and live image identity; validate before
allocating/copying/publishing. Continue the same-context compiler integration
separately, using bounded prewarming if portable fully persisted code cannot
be made safe. No fake AOT toggle.

### Actual iOS validator link passed; staged host relocation execution gate

Run 51791207316 passed native structural tests and sanitizers and the exact
iOS runtime cross-build; the temporary DLL exported both link-only markers
(`FEXAOTValidateProbe`, `FEXOfflineCompilerLinkProbe`), SHA-256
`0874e91e4dab6adc8ae56e94350231d869d05fd8e8cae8b5bec15c5fefd42d61`.
Still no device execution.

The next developer host parity run builds a disposable matching upstream
runtime with `tools/patch-fex-aot-staged-smoke.py`. It rejects invalid file
sizes before mapping; maps only read-only data; uses exact file length rather
than page-rounded mapping size; preflights with real mapped PE image base
and size before entering LoadCache. It relocates the actual FXCC bytes in
bounded non-executable staging memory with upstream relocation routines,
then copies into the host ARM64EC code allocation and flushes instruction
cache before publishing LookupCache mappings. It tests two negative controls:
no file, and a truncated file with the valid cache filename (must reject
before allocation and still execute correctly with ordinary JIT). The
positive test requires actual preflight/finalization logs, mapped dispatch
and correct guest result. The exact pinned source anchors and workflow syntax
passed local tests; CI real build/execution pending. No external cache/game
files, no production module or IPA changed.

This replaces the unsafe order for the disposable host test but deliberately
does not use the host writable/executable allocation on iOS. Next after
positive and negative execution: port the staging-to-executable copy and
flush to the actual existing iOS allocator with validated alias ownership,
without publishing any invalid cache mapping; ensure codegen identity and
live PE content are exact, and devise the isolated compiler lifecycle without
resetting running Wine global state. Full device AOT remains unverified.

### Real staged host execution and corrupt-cache fallback proven

Run 51798437953 (compile 160135775990, generate 160136842226) passed.
Actual FXCC v2: 119 guest blocks, two guest pages, 24,576 host bytes, 354
relocations, SHA-256
`e1dc09b48ef71129a6f2be46ca17a5bae61d970af6d92ff3a5f7566d27fb52bc`.
All three separately executed matching-pin synthetic processes passed:
empty-cache ordinary JIT; truncated cache rejected by native preflight and
ordinary JIT returned the same correct result; valid 50,184-byte file
accepted, staged finalization completed before publication, three actual
mapped ARM64 dispatches and correct output/exit. This is real host
execution, including failure fallback, not iPhone execution.

Added checked iOS pool alias resolver and copy/flush path. Pure tests cover
strict hex parsing, positive/negative offsets, full 16 KiB native-page
alignment, disjoint pool intervals, overflow, exact range containment and
missing/invalid inputs. Normal compilation and ASan/UBSan passed. The temporary
iOS compile probe now also applies the staged loader code to the actual
patched source, using `CopyToOwnedRX` only on already-owned FEX executable
allocations: verified pool bounds/offset from existing WINE_IOS_JIT_* values,
ordinary source staging outside both aliases, copy through the matching RW
alias, checked existing NtFlushInstructionCache on RX. Failure precedes any
lookup publication. The temporary module contains an additional link-only
marker FEXAOTCopyProbe that owns its own allocation; never called in CI.
Crucially the iOS ImageTracker cache-import entry is explicitly disabled
in this diagnostic build: the producer and live image identity gate is not
finished, so no host FXCC can be loaded on iOS even accidentally. Neither
diagnostic DLL nor cache file is shipped. Actual iOS allocator/flush behavior
still needs real device verification and mapped cache lifetime/invalidation
must be resolved before enabling. Phase1/#950 unchanged.

### iOS staged copy linked; same-context seed producer experiment

Run 51805941090 passed normal/sanitized alias bounds tests and the actual
iOS patched runtime build plus all three temporary exports, including
FEXAOTCopyProbe (diagnostic DLL SHA
`f18b6d76c8794da683967fe53e2b6bad6132ba8ef70b91691c07707845110222`).
The staged copy-to-owned-RX path was compiled, but not executed; iOS import
is still disabled until exact producer/content identity and lifetime are
established. No IPA changes.

Next developer host smoke run tests the producer lifecycle without
recreating a FEX context or resetting process-global configuration. The
self-built sample PE exports its sample function; the runner obtains its
true RVA from llvm-readobj, verifies the original PE SHA as before, and
supplies only that seed to a disposable host runtime. At the first
eligible sample-module compilation, before ordinary outer compilation
takes its invalidation lock, a one-shot hook verifies the seed lies within
that actual image, verifies an immutable executable range, confirms no
current translation, and checks cacheability under the existing translation
lock. Outside the lock, it invokes ordinary CompileBlock on the actual
existing thread/context. Test requires a real nonzero compile pointer and
correct result from the subsequent guest program, with neither disk nor
mapped cache enabled for this distinct run. This is a narrowly scoped
same-context precompilation experiment (hybrid), not persistent external
AOT or proof of device FPS. The synthetic single-process hook is not safe
to generalize to arbitrary images: need actual mapping-generation lifetime
protection, concurrency, strict identity, memory/time limits, appropriate
safe scheduling point and persistence before game integration. It is only
in the disposable host CI path; no iOS code generated/shipped from it.

### Same-context precompilation genuinely executed; test persistent FOZ reuse

Run 51813254961 (compile 160182935380, generate 160183563796) passed.
The self-built PE's exported seed RVA 0x1420 was compiled using the actual
already initialized thread/context, guest 0x7ff6ada71420, nonzero host
0x7ffed7fa0004, followed by AOT parity sample OK. No mapped or FOZ cache
was enabled for this seed run. The no-file, malformed FXCC fallback and
valid staged FXCC mapped-dispatch controls also passed again. This is
evidence the live seed producer works on the pinned host without resetting
configuration, not a claim that it already runs in the user's iPhone.

Next experiment tests persistent seed reuse using actual upstream FOZ
rather than serializing a running context's entire mixed-image JIT buffer.
Two distinct independent guest processes run the exact same owned binary
and codegen settings, FXCC mapping explicitly disabled, a dedicated bounded
file-backed FOZ directory, anonymous cache and memory LRU off. Cold run
requires a genuine fresh compile marker for the designated seed and a
non-empty FOZ database. Warm run requires the actual successful disk-cache
hit branch for that same seed (not just a loaded DB), no fresh compile for
it, and correct guest output. All previous baseline/malformed/mapped
controls are retained. This tests a distinct profile-assisted hybrid
producer and persistence path, which could be suitable on iOS through
the existing Phase 1 cache implementation; it does not turn FOZ into full
offline AOT or show a speedup. For external persistent FXCC with iOS codegen,
producer/real live image/alias identity and safe cache lifetime remain
unresolved. Do not enable imported host cache on the phone.
