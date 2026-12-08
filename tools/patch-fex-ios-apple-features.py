#!/usr/bin/env python3
"""FEX (ARM64EC module): use CSSC, FRINTTS and RPRES when the app's probe confirms them (opt-in: MADEIRA_FEX_APPLE_FEATURES=1).

Adapted from BCD pull request #95 (Ascension1634, commit 3d20e30), where it is on unless MADEIRA_FEX_APPLE_FEATURES=0. Here it is
off unless the variable is exactly "1"; unset, nothing changes.

The app publishes FEX_MADEIRA_HOSTPROBE from sysctl (app/Madeira/WineProcessBridge.m, now with CSSC, FRINTTS and RPRES). The iOS
host-feature list in Source/Windows/Common/CPUFeatures.cpp never sets these three:

  * CSSC    - scalar CNT, CTZ, ABS, SMIN/SMAX/UMIN/UMAX: x86 POPCNT, TZCNT/BSF and min/max as single instructions.
  * FRINTTS - FRINT32/64{X,Z}: x86 float-to-integer conversions and rounding in fewer instructions.
  * RPRES   - 12-bit reciprocal (square root) estimates: RCPPS/RSQRTPS/RCPSS without a full-precision divide.

Each is taken only from an explicit "=1" in the probe (a wrong `true` is SIGILL), per feature, at run time, and only in the 64-bit
module. On a core without one the probe says "=0" or "?" and FEX emits its ordinary sequences. Unlike the pull request, RPRES
is taken only together with AFP: the estimates are 12-bit only while FPCR.AH is 1, and FEX sets AH only with AFP (off by default
in this module); without it the plain 8-bit estimate would stand in for x86's 12-bit RCPPS/RSQRTPS.

Applied by tools/build-xtajit64.sh to the build copy (restored after the build); idempotent; a moved anchor refuses the patch.
Usage: patch-fex-ios-apple-features.py FEX-ROOT
"""
from pathlib import Path
import sys

MARKER = "madeira-doge: apple-features v1"
CPUF = "Source/Windows/Common/CPUFeatures.cpp"

ANCHOR = """    HostFeatures.SupportsAFP = (Override & FEXCore::Config::HostFeatures::ENABLEAFP) && !Has("AFP", '0');
"""
ADDITION = """    // """ + MARKER + """ (tools/patch-fex-ios-apple-features.py, from BCD pull request #95): MADEIRA_FEX_APPLE_FEATURES=1.
    {
      const char* AppleOpt = getenv("MADEIRA_FEX_APPLE_FEATURES");
      if (AppleOpt && AppleOpt[0] == '1' && !AppleOpt[1]) {
        HostFeatures.SupportsCSSC = Has("CSSC", '1');
        HostFeatures.SupportsFRINTTS = Has("FRINTTS", '1');
        // The 12-bit estimates need FPCR.AH = 1, which FEX sets only with AFP (off by default here: FEX_HOSTFEATURES=enableafp).
        HostFeatures.SupportsRPRES = HostFeatures.SupportsAFP && Has("RPRES", '1');
        LogMan::Msg::EFmt("[apple-features] MADEIRA_FEX_APPLE_FEATURES=1: CSSC={} FRINTTS={} RPRES={}", HostFeatures.SupportsCSSC,
                          HostFeatures.SupportsFRINTTS, HostFeatures.SupportsRPRES);
      }
    }
"""


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: patch-fex-ios-apple-features.py <FEX tree>")
    path = Path(sys.argv[1]) / CPUF
    text = path.read_text()
    if MARKER in text:
        print("FEX: apple-features already applied")
        return
    n = text.count(ANCHOR)
    if n != 1:
        sys.exit(f"patch-fex-ios-apple-features: anchor found {n} times (expected 1); not applied")
    path.write_text(text.replace(ANCHOR, ANCHOR + ADDITION))
    print("FEX: CSSC, FRINTTS and RPRES from the app's probe (MADEIRA_FEX_APPLE_FEATURES=1)")


if __name__ == "__main__":
    main()
