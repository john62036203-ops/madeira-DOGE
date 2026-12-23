# Experimental FEX disk code cache (DOGE)

Default off. In a game's settings, select **Experimental FEX disk code cache**
under x86 emulation (FEX), or set `env.MADEIRA_FEX_DISKCACHE = 1` in its CFG.
Restart the session. Remove the line or set 0 to turn it off. This switch selects
the existing optional FEX-2612 ARM64EC backend for the session; when disabled,
the pre-existing FEX-2612/AVX preferences still determine which backend runs.

The cache uses FEX-2612's local FOZ disk cache, not offline static recompilation.
A cold run still uses JIT. Later runs can reuse translated, verified file-backed
blocks. Cached instructions execute in the existing JIT pool. This does not remove
the JIT requirement, replace Steam, modify game executables, or change Cloud
save synchronization.

The experiment disables anonymous-code caching, mapped cache files, memory LRU,
external read-only databases, and automatic stale-directory deletion. The database
is limited to 256 MiB per cache DB (not including the index); outstanding writes
are bounded to 8 MiB of payloads. Cache files remain local to Wine's LocalAppData
under `MadeiraDOGE-FEXDiskCache-v1-*`. Rebuilds and relevant environment settings
use separate namespaces. Old namespaces can accumulate; with the game closed,
the owner may delete these cache-only directories (do not delete the whole Wine
profile). Writable/anonymous blocks are not seeded by the experiment.

## Validation before promoting

- Build FEX-2612 via `tools/build-xtajit64-fex2612.sh`; the overlay must apply and
  the resulting DLL must contain its marker. The release job verifies the DLL
  is in the IPA, so a failed optional build cannot replace the previous release.
- Host-only source checks: `python3 tests/host/check-fex-diskcache.py`.
- Device: first start with the switch off and confirm Steam launch, save sync,
  and FF7 all still work. Then enable it **only for a test game**. Confirm
  `[fex-diskcache] requested` and `database read=true write=true` in the log.
- Compare consecutive cold/warm launches at the same settings, with the same
  saved scene, and look for `[fex-diskcache] reused ... translated blocks`.
  Record load time, actual JIT compilation counts, frame-time distribution,
  peak footprint, crashes, and save sync. A missing module or unavailable
  LocalAppData leaves normal JIT in use; absence of a hit is not a speedup.
- Any crash/incorrect behaviour: turn the switch off and relaunch. Do not
  advertise performance improvements without a reproducible device test.

This is experimental. The host checks are not iPhone runtime tests.
