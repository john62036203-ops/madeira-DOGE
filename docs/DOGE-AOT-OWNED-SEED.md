# Scoped iOS ahead-of-use proof (default off)
Device build 969 verified 128 of 128 relocated FOZ vs ordinary live JIT
blocks, including all four previous mismatches, with the original CPU
fixture checksums. That validates the comparison, not arbitrary FXCC input.

This next experiment, disabled by default, requests actual compilation of
one known function (block_0, RVA 0x1790) before its first guest call. It
uses the live initialized FEX context, normal CompileBlock, ordinary
executable allocator, invalidation registration and existing D035 FOZ
reader/writer. No new executable mapping, imported native cache, anonymous
cache, permissions or trust relaxation. It is an incremental same-device
preparation proof, not full offline AOT or general game acceleration.

The exact original self-owned PE has SHA-256
9e6261392d6934372ddb5d8258509ebcf2f453b77ad488e54787dacf77ef689c.
Its mapped executable .text is 0x4736 bytes at RVA 0x1000 with no base
relocations; checked SHA-256
0581d46138cfaac535fc87e234e99b7cf22e942c558b4b984a06ac34b0550fac.
File ID (based on filename/time/size, not content) and exact image bounds
are additional checks. Every text range must be executable and nonwritable.
A checked read into ordinary stack data must succeed and match SHA-256.
At most one attempt per process, no environment-selected RVA. Recheck
under ordinary nested invalidation lock before decoding; skip if already
cached, single-step, asynchronous emission reentry, or cache-generating
mode. Nonzero pointer alone is insufficient: verify actual lookup mapping
and original guest RIP before continuing.

Developer CI validates the SHA/range logic, original runtime audit,
reconciliation and the actual production-source FEX2612 cross-build.
Developer run 53176144735 cross-built and linked the actual production
module with both proof markers and all existing FOZ and audit gates.
The exact Wine pin 257f271c handles a self-process NtReadVirtualMemory
via a checked output-buffer probe and guarded memmove, without the
remote-process server request. Actual device execution, reentrancy,
persistence, safe fallback and benefit remain unverified until a controlled
test. Production packaging must contain the proof markers; default off.
Once validated, use a fresh build/cache namespace on the dedicated probe:

* FEX2612=1, DISKCACHE=1, CALLRET_ELIDE=0, no AUDIT; set
  MADEIRA_DOGE_AOT_PREPARE=1. Require fresh translation of the seed with
  speculative=true, prepared published=true, no later demand recompilation,
  probe checksums and exit correct.
* Remove PREPARE; add MADEIRA_DOGE_AOT_WITNESS=1; rerun same probe with same
  backend settings. Require a real ordinary FOZ hit of the matching seed,
  published before dispatcher return, and correct fixture checksums.
  Other games must never take this path. These evidence markers are not
  assertions that all game code is precompiled.
* Failure/decline leaves normal JIT intact. Do not broadly enable FXCC,
  ignore relocation differences, or claim FPS improvement.
