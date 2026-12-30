# DOGE shared headroom and completed ring resource pressure (2026-12-30)

Two per-game options, default 0. No production release replacement.

* `memory-shared-room-mb=512`: opt-in common effective room. Both native
  Wine swap and native DXMT MadeiraCtl op7 use the **same** formula and OS
  measurement: min(os_proc_available_memory, physical RAM minus
  ram-reserve-mb minus measured process footprint). Default reserve remains
  the existing DXMT 1536 MB; 0 means OS limit only. Real zero distinguished
  from never-observed room (the zero after a valid positive observation is
  treated conservatively). The two independently built modules sample the
  same underlying metric, not a single atomic allocator/reservation manager.
  Swap and shader cache take the greater of this threshold and their
  own valid configured threshold. Existing hysteresis, swap burst/critical
  rules, and memory guards preserved. Failed footprints do not invent room.
  DXMT automatic mip clamp, if explicitly enabled, receives the same measure;
  its own texture eligibility and threshold are unchanged. No Windows RAM,
  VRAM reporting, jetsam limit, or entitlements changed.

* `ring-pressure-trim-mb=512` (independently opt-in): use real op7 at most
  every 250 ms; a stronger shared threshold wins; 128MB recovery hysteresis.
  During pressure detach only already completed, serial-tagged, free-pool
  D3D12 argument-ring chunks. Retain at least 32 idle entries before
  the requesting allocation, at most 128 detached (8 MB) per allocation;
  no live list, parked chunk, retired-but-unpromoted entry, unknown timeline,
  zero/future serial or in-flight object release. Require two additional
  completed serials (existing texture reclaim grace), no known GPU error,
  failed serial, poisoned/recreated queue, or attempted queue revival. All
  D3D12 queues normally submit to the device's one Metal queue; the
  queue-replacement path permanently disables this optimization. Detach
  under ring_lock, release outside it. Unknown headroom stops trimming.
  Does not dynamically alter texture-mip geometry: the existing fixed
  tex-mip-cap was specifically introduced to prevent copy-chain mismatches,
  so changing it mid-session would be unsafe.

Actual source fragments tested with injected native API inputs under ASan /
UBSan. Includes exact cap-room zero, unknown and remote, explicit off/invalid,
stronger pre-existing thresholds, reserve disabled, shader cache shrink and
restore, idle ring release eligibility, retained minimum, bounded trim, and
fault/queue guards. These are host unit tests, not performance results or
iPhone/GPU execution proof. Actual IPA build and same-scene controlled tests
are required. Full FEX executable cache reclamation is intentionally not
included; previous compact disk-index work saves metadata, not machine code.
