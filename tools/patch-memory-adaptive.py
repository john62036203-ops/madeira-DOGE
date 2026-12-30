#!/usr/bin/env python3
"""Opt-in adaptive swap coverage on Madeira's checked-in ntdll implementation."""
from pathlib import Path
import argparse

def once(s, old, new):
    if s.count(old) != 1:
        raise ValueError("unexpected anchor: " + old[:100])
    return s.replace(old, new, 1)

def patch(s):
    marker = 'madeira_cfg_int( "swap-low-room-normal-kb", 0 )'
    if marker in s:
        if s.count(marker) != 1 or 'return low ? low_min : normal_min;' not in s:
            raise ValueError("inconsistent adaptive swap patch")
        return s
    start = s.index("static size_t ios_swap_min_eff( void )")
    end = s.index("/* ml1291: the swap file", start)
    b = s[start:end]
    b = once(b, "static size_t low_min;", "static size_t low_min, normal_min;\n#ifdef __APPLE__\n    static int sample_valid;\n#endif")
    b = once(b, 'long long bmb = madeira_cfg_int( "swap-low-room-burst-mb", 256 );',
             'long long bmb = madeira_cfg_int( "swap-low-room-burst-mb", 256 );\n'
             '        long long normal_kb = madeira_cfg_int( "swap-low-room-normal-kb", 0 );')
    b = once(b, "        cfg = 1;",
             "        /* Default off. Raise only the normal-room threshold, never lower\n"
             "         * the user's established swap floor. A valid headroom sample\n"
             "         * is required before using the higher threshold. */\n"
             "        normal_min = ios_swap_min;\n"
             "        if (low_room && low_min <= ios_swap_min && normal_kb > 0 && normal_kb <= 8192 &&\n"
             "            ((size_t)normal_kb << 10) > ios_swap_min) normal_min = (size_t)normal_kb << 10;\n"
             "        if (normal_min != ios_swap_min)\n"
             '            dprintf( 2, "[swap] DOGE adaptive floor: normal %zu KB, low %zu KB, baseline %zu KB\\n",\n'
             "                     normal_min >> 10, low_min >> 10, ios_swap_min >> 10 );\n"
             "        cfg = 1;")
    b = once(b, "(unsigned long long)(burst >> 20), low_min >> 10, ios_swap_min >> 10 );",
             "(unsigned long long)(burst >> 20), low_min >> 10, normal_min >> 10 );")
    b = once(b, "if (!low_room || low_min >= ios_swap_min) return ios_swap_min;", "if (!low_room || low_min >= normal_min) return ios_swap_min;")
    b = once(b, "            last_ns = now;", "            last_ns = now;\n            sample_valid = 0;")
    b = once(b, "                ring[ri % 10] = fp; ri++;", "                sample_valid = fp != 0;\n                ring[ri % 10] = fp; ri++;")
    b = once(b, "                if (left && left < low_room) why = 1;",
             "                if ((left && left < low_room) ||\n"
             "                    (normal_min != ios_swap_min && sample_valid && !left)) why = 1;")
    b = once(b, "#endif\n    return low ? low_min : ios_swap_min;",
             "    if (normal_min != ios_swap_min && !sample_valid) return ios_swap_min;\n"
             "#else\n    return ios_swap_min;\n"
             "#endif\n    return low ? low_min : normal_min;")
    return s[:start] + b + s[end:]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path, nargs="?", default=Path("build/ntdll-unix/virtual_ios.c"))
    args = ap.parse_args()
    old = args.source.read_text()
    new = patch(old)
    assert patch(new) == new
    if old != new:
        args.source.write_text(new)
    print("adaptive swap floor: " + ("patched" if old != new else "already patched"))
if __name__ == "__main__":
    main()
