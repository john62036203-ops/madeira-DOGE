# DOGE dynamic memory, first stage (2026-12-30)

Opt-in settings, no change to #950 release.

* swap-low-room-normal-kb: 0 by default. Example 512 when swap-min-kb and swap-low-room-min-kb are both 256, swap-low-room-mb=512. Uses the existing eligibility and hysteresis. If the sample is unknown, stay at the prior baseline. This does not migrate active pages. It does not lower to 64/128 KB on FF7, which previously timed out.
* shader-ram-evict: 0 by default. The existing RAM cache stores copies; the new bounded clock policy evicts cold entries safely under the existing lock. Backshift deletion preserves hash collision lookup. Cap checked under the write lock even when eviction is off.
* shader-ram-pressure-mb: 0 by default, 128-2048 optional. Uses existing local MadeiraCtl op 7 headroom, not spoofed Windows memory totals. Quarter budget at low headroom, restore with 128 MB hysteresis, unknown sample retains prior budget. Disk files are untouched. At most one probe per second during cache activity; not a global reservation manager.

Synthetic tests run the actual patched C fragments, injecting only system/config/synchronization APIs; swap default/opt-in transitions and unknown sample; shader collision wraparound, concurrent writers, off mode, pressure budget and hysteresis, ASan/UBSan. This is not iPhone performance evidence. Full builds needed. JIT cache reclamation, comprehensive shared budget coordination, pressure-driven texture/resource changes remain separate; do not reclaim executable pages or live Metal resources without lifetime proof.
