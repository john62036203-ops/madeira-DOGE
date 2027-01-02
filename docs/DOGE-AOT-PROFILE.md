# Phase 3: bounded main-executable profile-guided cache warming (candidate)
Build 971 on iPhone 16 Pro Max independently proved that the exact owned CPU probe's
RVA 0x1790 is translated before demand, then loaded and published from persistent
FOZ on the next process; both checksums match. This is not a game FPS result.

The next opt-in `MADEIRA_DOGE_AOT_PROFILE=1` is a deliberately conservative
generalization. Requires the FEX2612 local persistent disk cache, conflicts with
the owned seed and audit experiments, and is off by default. No arbitrary RVA
environment input, executable file import, permission changes or offline native
code is used. The normal first session records only real main-executable blocks
already produced by ordinary JIT and *successfully* stored by the low-priority
existing local cache writer. Metadata records are file-relative ID/RVA, length
and SHA-256 of immutable mapped local code (no stored guest bytes or addresses).
They are fixed 64 bytes, 128 entries maximum (8 KiB), scoped inside the existing
local exact-build/config/CPU cache directory and to the genuine process exe.
Corrupt or torn hints are discarded/ignored, with strict bounds, no repair or
unbounded writes. Recording stops after a useful set of hints.
 
At the first true main-executable compilation miss on subsequent launches,
the ordinary invalidation shared lock protects lookup. The bounded warm pass
only accepts an existing FOZ hit validated against the same immutable code,
actual module mapping, SHA and D035 extents, guest pages and entrypoints. It
never performs new speculative compilation. Warm lookups reject anonymous, writable, or out-of-bounds guest extents before hashing, and reject entrypoints at or beyond the native block tail before loading. They do not insert a second copy of the cache blob into the RAM LRU. Normal cache loading, executable
allocator and lookup publication are used without touching the outer decoder.
The pass is once per process, no more than 32 lookup attempts, 16 blocks or
256 KiB host bytes, and a soft 12 ms check between attempts (I/O itself may
exceed the time; no hard real-time guarantee). On miss/failure/changed image,
continue ordinary demand translation. No JIT pool enlargement, modified memory
permission, untrusted native import or external prebuilt database.

Host checks cover records, multi-file isolation, ASLR, changed bytes and ranges,
overflow, torn tail prefixes and strict bounds. The production-source cross build
must also pass the existing D035/FOZ/owned-seed gates and marker checks before
promotion. Runtime effect, actual latency and game FPS remain to be measured
on the phone; anticipate fewer demand-time misses/stutters rather than claiming
a steady-state FPS gain. Do not use this as a whole-game AOT or JIT-less feature.
