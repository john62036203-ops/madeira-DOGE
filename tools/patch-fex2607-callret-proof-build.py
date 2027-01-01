#!/usr/bin/env python3
"""Disposable developer build: exact working regular-FEX fallback, then only
the default-off CALLRET elision, with exception recovery guard. Preserve
the known working PAUSE and other backend behavior. No IPA/release."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"tools/build-xtajit64.sh"
s=p.read_text()
start=s.index("# A build error from these opt-ins must not cost")
end=s.index("\nbuild\ngit -C FEX checkout --",start)
old=s[start:end]
assert old.count("xlate_restore")==1
start_restore=old.index("        git -C")
end_restore=old.index('        cmake --build',start_restore)
# This is exactly the second fallback restore sequence from production #969.
restore=old[start_restore:end_restore]
s=s[:start]+'''# Developer experiment: reproduce the actual second fallback used by
# #969, rather than silently turning the old PAUSE/miscellaneous opt-ins on.
# Keep broad xlate overlays out; build ONLY a guarded CALLRET candidate.
build() {
    xlate_restore
'''+restore+'''
    cmake --build "$B" --target arm64ecfex -j"$JOBS" > "$B.regular-baseline.log" 2>&1 || {
        tail -80 "$B.regular-baseline.log"; exit 1;
    }
    cp "$B/Bin/libarm64ecfex.dll" "$B.regular-baseline.dll"
    sha256sum "$B.regular-baseline.dll" || shasum -a 256 "$B.regular-baseline.dll"
    if LC_ALL=C grep -aFq 'callret-elide-v1 madeira-bcd enabled=' "$B.regular-baseline.dll" ||
       LC_ALL=C grep -aFq '[fex-pause] PAUSE is YIELD and every' "$B.regular-baseline.dll"; then
        echo "::error::baseline does not match stable fallback contract"; exit 1
    fi
    echo "Regular FEX fallback contract built (no old PAUSE/ELIDE markers)"
    python3 "$R/tools/patch-fex-ios-callret-elide.py" "$R/FEX"
    python3 "$R/tools/patch-fex2607-callret-av-guard.py" "$R/FEX"
    cmake --build "$B" --target arm64ecfex -j"$JOBS" > "$B.regular-elide.log" 2>&1 || {
        tail -120 "$B.regular-elide.log"; exit 1;
    }
    if ! LC_ALL=C grep -aFq 'callret-elide-v1 madeira-bcd enabled=' "$B/Bin/libarm64ecfex.dll" ||
       LC_ALL=C grep -aFq '[fex-pause] PAUSE is YIELD and every' "$B/Bin/libarm64ecfex.dll"; then
        echo "::error::candidate missing elision or enabled unrelated PAUSE overlay"; exit 1
    fi
    sha256sum "$B/Bin/libarm64ecfex.dll" || shasum -a 256 "$B/Bin/libarm64ecfex.dll"
    echo "Regular FEX CALLRET-only module cross-build PASS"
}
'''+s[end:]
# This changes the CI disposable copy only, never the tracked production script.
out=root/"tools/build-xtajit64-regular-proof.local.sh"
out.write_text(s)
print(out)
