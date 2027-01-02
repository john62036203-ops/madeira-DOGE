# Regular FEX compatibility isolation

Build 972 FF7 Remake on the user's iPhone with FEX2612, DISKCACHE and
CALLRET_ELIDE all off still timed out waiting for RenderThread. The working
build 966 had the same other settings. Build 972 shipped the CALLRET-capable
binary as the regular backend even with its runtime flag off. This is a
possible confound, not proof that CALLRET caused the failure.

The clean regular fallback now ships as xtajit64.dll and the byte-identical
AVX alias; xtajit64-callret.dll is a physically separate default-off module.
Its exports must match the fallback. The FEX2612/cache choice takes precedence;
otherwise exact CALLRET_ELIDE=1 selects the separately built module. Missing
optional modules fall back conservatively. Both private prefix links are
verified before guest execution, including an aarch64 Steam parent and later
x64 child. Existing valid links to an earlier selection or dangling links
are replaced atomically. A non-symlink is never replaced by this selector.
If validation fails, the launch stops rather than mixing modules. Canonical
FEX links use the bundled, build-matched modules instead of update-pack
overrides; other pack files are unaffected.

Host tests exercise all flags, availability combinations, stale and missing
links and non-symlink protection. Build gates require separate binaries,
matching exports and the right markers. On-device FF7 compatibility and FPS
are not established by this change; keep the working prior release available.

The obsolete direct build-job publication path has been removed because it
could delete older releases. The existing dedicated verified promotion workflow
is the only public release path; the previous input remains accepted with a
notice and does not publish on its own. No release is deleted.
