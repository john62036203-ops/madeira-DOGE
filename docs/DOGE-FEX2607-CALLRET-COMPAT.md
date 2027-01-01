# Regular FEX compatibility proof (developer-only)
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
compare exports. No silent fallback for the experiment. Preserve both
actual compiler logs. No change to exvs2, app package, or release, and no
user game input files in the repository. Native recording guard test is
necessary, not sufficient for phone execution or FPS.

If the actual isolated build passes, review remaining x17 consumers,
validate default OFF emission and elision ON with the same owned oracle
before device gameplay inference. If it fails, correct the exact
compile/link issue, not the user's game settings. A successful build
would make the CPU optimization usable with the otherwise working
regular backend; it does not prove the 2612 compatibility issue is
fixed or a speed gain.
