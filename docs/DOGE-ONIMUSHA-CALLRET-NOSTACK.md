# Onimusha: optional shadow-stack memory reduction (regular FEX)

The Onimusha Way of the Sword demo's build 977 device log ended with the
app's memory guard at a 6,017 MiB peak and 6,143 MiB limit. It reported 72
named FEX CallRetStacks reservations of 16 MiB each; these are cumulative
reservations, not simultaneous resident memory. Three named allocations
matched the final FEX census's approximately 15 MiB dirty/mostly compressed
regions, and one earlier full-stack reset returned 15,872 KiB. The existing
ELIDE option removes host shadow-stack operations but still allocates and
scrubs that stack for each thread. This narrowly targets that redundant
allocation, rather than weakening the memory guard or moving live mappings.

Use only the isolated regular ARM64EC module, with both exact options:

```
env.MADEIRA_FEX_2612=0
env.MADEIRA_FEX_DISKCACHE=0
env.MADEIRA_FEX_CALLRET_ELIDE=1
env.MADEIRA_FEX_CALLRET_NOSTACK=1
```

NOSTACK alone does nothing; the code-generation switch must have been
selected before the dispatcher was emitted. The allocated stack has no
architectural x86 state and is not used by the already-elided CALL/RET,
callback and dispatcher paths. The default stack path, size, clearing,
guest stack, caches, FEX-2612 and WOW64 remain unchanged. Explicit failure
injection retains the allocation path. The existing reset function
already ignores a null stack; destruction and stack fault recognition
also ignore it when using the isolated backend. Diagnostic shadow-stack
traces are unavailable in NOSTACK mode.

Host tests execute the actual patched stack lifecycle with simulated OS
allocation APIs for exact opt-ins, default/invalid flags, both architectures,
repeated thread init/exit, null access violation and original reserve/commit
failure injections. Existing emitter and AV-guard tests remain mandatory.
Build and package markers ensure only the isolated regular module contains
the new feature. Neither host tests nor cross-builds establish phone
performance, live memory saved, or game compatibility.

Device validation should first compare ELIDE=1/NOSTACK=0 against
ELIDE=1/NOSTACK=1, with other settings fixed, ideally using the existing
CALL/RET correctness fixture before running the game. Require
`[DOGE callret no-stack]` log markers, no named stack reservation for those
threads, correct gameplay/fixture output, and compare physical footprint,
FPS, compression, memory guard and allocation failure evidence. Return to
both flags off if the game regresses. Do not claim the cumulative reservation
size as physical savings.
