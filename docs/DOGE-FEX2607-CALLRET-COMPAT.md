# Regular FEX compatibility: guarded CALLRET opt-in
Build 966 FF7 used the regular backend; build 969 forced 2612 with elision
OFF and ON, both timed out waiting on RenderThread. Config was identical
apart from the two FEX flags. The 966–969 repository changes were limited
to the alternative 2612 module, tests and packaging. The regular build
also goes through an existing linker-failure fallback on both groups of
optional overlays. Its PAUSE flag is present in the game configuration
but the actual regular fallback has no PAUSE override marker; both 2612
runs did activate yield-os (swtch_pri). This is a backend behavior
difference, not proof of the cause of the timeout.

An isolated candidate reproduces exactly the regular fallback source-
restore sequence before building. It then applies ONLY the existing
regular-FEX default-off CALLRET elision, with the real fault-handler
guard: do not interpret x17 as a shadow-stack pointer when elided.
The known working fallback's miscellaneous opt-ins remain removed,
including PAUSE. Test the actual baseline and candidate builds, require
the candidate-elision marker, reject unrelated PAUSE activation and
compare exports. No silent fallback for the candidate. Developer CI
53175902290 passed actual baseline and candidate cross-build, identical
exports and absence of the PAUSE marker; recording emitter tests on the
exact regular source plus trust overlay also passed. The production build
reproduces this checked fallback and keeps the CALLRET optimization OFF
unless explicitly requested. No user game input files in the repository.
These tests are necessary, not sufficient for phone execution or FPS.

The regular backend is selected with FEX2612=0 (and DISKCACHE=0).
CALLRET_ELIDE=0 preserves normal behavior; CALLRET_ELIDE=1 requests only
the CPU bookkeeping optimization. The x17 recovery path is guarded and
EnterEC predictor is compiled out for iOS. A successful build makes
the opt-in candidate available on the otherwise working regular backend;
it does not prove the 2612 timeout is fixed or a speed gain.
