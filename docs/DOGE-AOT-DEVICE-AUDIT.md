# Device-side AOT identity checkpoint (not mapped AOT)

#950's self-built CPU probe returned independent Windows parity and an actual
FOZ hit on the second cache-enabled iPhone run. RX stayed the same while RW
alias offset and dispatcher addresses changed. A valid cache hit alone does
not establish that the separate mapped FXCC producer is independent of those
addresses. The next experiment verifies real relocated native bytes against
the same runtime's fresh compilation on the device.

Only for the owned doge-cpu-probe.exe, set
`env.MADEIRA_FEX_2612=1`, `env.MADEIRA_FEX_DISKCACHE=1` and run normally once
on the new test build (new namespace). Exit the app. Then add the diagnostic
`env.MADEIRA_DOGE_AOT_AUDIT=1` and run the same binary, same settings, again.
The audit switch is intentionally outside the production disk-cache namespace
prefixes and does not change FEX codegen settings. Verify both instances'
actual namespace and feature hashes in their logs before comparing.

For at most 128 actual hits in the fixture's non-writable executable region,
the existing relocated hit is NOT executed. The runtime performs the ordinary
live JIT path and compares its actual code bytes, entrypoint offsets and guest
page membership against that hit while the normal invalidation lock is held.
No extra nested compilation. The sampled cached entry is not replaced.
Normal fresh compiled guest code executes even when the comparison is unequal;
other hits, the default/off path and other applications behave normally.
No executable data is exported or imported by this diagnostic. The log marker
includes file ID, RVA, effective host feature hash and explicit process feature
bits (HostType in bits 0–1, Is64BitMode in bit 2, SVE128/SVE256 in bits 3–4;
reserved bits excluded), and result
(equal/bytes/size/entries/pages/bounds); no code bytes are logged. A missing
marker is inconclusive, and unequal results are not automatically corruption.
Normal checksum still must match f6f20020/728db13a. Record full logs.
This is intentionally a correctness experiment, not a benchmark; latency for
audited hits includes fresh JIT. Even all equal does not prove FXCC producer
identity, mapped-code allocation ownership or full native AOT.
