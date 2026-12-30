# Deferred swap punch slicing (experimental)

FF7 Remake #960, iPhone A18 Pro, 2026-12-30 22:18:57:
the existing `F_PUNCHHOLE (deferred)` at offset 3208101888, length 67174400
took 16053 ms; the Metal residency-set commit waited 16036 ms for the
existing wire gate. This proves contention at that hitch, not the cause
of the later 30-second RenderThread timeout.

Set `env.MADEIRA_SWAP_PUNCH_CHUNK_KB=4096` to try 4 MiB slices on the
deferred release worker only. Default/off/invalid values preserve the old
single operation. Valid range 64–16384 KB, host-page aligned. The existing
wire gate covers each system call; between slices the worker pauses 1 ms
outside the gate and virtual mutex. No allocation gets any part of the
range until all slices succeed; any slice failure quarantines the whole
range, just like a failed original punch. In-place decommit and synchronous
fallback are unchanged. The OS or storage can still stall a single slice;
the pause is an opportunity for the submitter, not a scheduling guarantee.

Host test extracts actual production functions and verifies a measured
64 MiB + 64 KiB input becomes 17 slices at 4 MiB, that the gate and
virtual mutex are unlocked during pauses, and no partial reuse on error.
Real APFS latency and FF7 stability need an iOS A/B run. Do not disable
the wire gate: it prevents a previously observed kernel-path deadlock.
