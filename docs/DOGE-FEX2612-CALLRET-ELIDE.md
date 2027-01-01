# DOGE: FEX-2612 ARM64EC CALL/RET elision (opt-in)

This change ports the optional shadow-stack elision to the exact FEX-2612 pin
`76adaa0f69d5534cd4d6978983d3a165ae39242c`. It is disabled by default and does
not turn on return prediction. It removes unused host CALL/RET shadow-stack
maintenance, not the guest architectural stack or all x86 translation overhead.
No memory savings or game FPS gain is claimed. Fault recovery for this unused
stack is disabled only while elision is enabled; the default path is preserved.

## Verification

- Developer ARM64EC cross-build: [53115211907](https://github.com/john62036203-ops/madeira-DOGE/actions/runs/53115211907)
  at `bc321375e6b5d21f3392a08fce89149e15cbc256`. Actual exact source recording
  tests compare legacy OFF behavior, ON marker geometry, trust suppression and
  access-violation recovery. 35 production overlays and the existing AOT/FOZ
  checks passed. Compilation is not iOS execution proof.
- Native x64 Windows oracle: [53114426854](https://github.com/john62036203-ops/madeira-DOGE/actions/runs/53114426854)
  at `fa90f1d29563a06b88b943c61115cbdf93b50f8b`. Nine default guest tests
  passed, digest `18cdd8f04f3ccd9c`. Optional self-modifying-code fixture
  passed on Windows, digest `2ebdcb5f59c96d27`. Native success is a reference,
  not evidence of correct FEX execution on iPhone.
- [Original verified Windows oracle ZIP](https://github.com/john62036203-ops/madeira-DOGE/actions/runs/53114426854/artifacts/18391586244)
  contains the two fixtures. SHA256 of default executable:
  `8e01b2fdaa5e7d3e8742b156ce94ca533f09f967651154057b614fc0fee162d4`.
  Source is in `tools/probes/doge-callret-probe.cpp` and the .rc file.

## On-device test, not a game benchmark

Use the same device, fixture and configuration in two independent launches.
Start with these per-game entries:

```
env.MADEIRA_FEX_2612 = 1
env.MADEIRA_FEX_DISKCACHE = 0
env.MADEIRA_CALLRET_TRUST = 0
env.MADEIRA_FEX_EC_CALLRET_POP = 0
env.MADEIRA_FEX_CALLRET_ELIDE = 0
```

Run `doge-callret-probe.exe`. Preserve its report and full Madeira log. Close
the guest process completely, then change only `MADEIRA_FEX_CALLRET_ELIDE`
to `1` and rerun. Both should report PASS with the same native digest above;
expect the FEX marker `callret-elide-2612-v1 madeira-doge enabled=false/true`.
If either fails, disable elision; retain full logs and do not promote the
experimental setting to games. Only after both default tests pass should the
optional SMC fixture be considered. FPS requires separate fixed-scene
same-game A/B measurements. Keep the existing AOT diagnostic test separate.
