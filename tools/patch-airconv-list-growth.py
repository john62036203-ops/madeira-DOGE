#!/usr/bin/env python3
"""Opt-in amortized shader instruction-list growth on pinned DXMT.
The algorithm is attributed to AsherJN/Recall (dxmt-shader-list-growth.patch),
and Madeira 0.3.19 build/dxmt-patches/0112-list-growth.patch.
DOGE implementation keeps the option off and guards capacity arithmetic.
"""
from pathlib import Path
import argparse

OLD = """    size_t new_capacity = capacity ? capacity : 1024;
    while (new_capacity < required) {
      new_capacity = new_capacity + 1024;
    }
"""
NEW = """    // DOGE: geometric growth, inspired by AsherJN/Recall and Madeira 0112.
    // Only enabled explicitly; larger spare capacity trades RAM for fewer copies.
    const char *growth = std::getenv("MADEIRA_DXMT_LIST_GROWTH");
    const bool fast_growth = growth && std::strcmp(growth, "1") == 0;
    size_t new_capacity = capacity ? capacity : 1024;
    while (new_capacity < required) {
      const size_t step = fast_growth && new_capacity / 2 > 1024
                          ? new_capacity / 2 : 1024;
      if (step > std::numeric_limits<size_t>::max() - new_capacity) {
        new_capacity = required;
        break;
      }
      new_capacity += step;
    }
"""
def patch(src):
    if NEW in src:
        if src.count(NEW) != 1 or OLD in src or "#include <cstdlib>" not in src:
            raise ValueError("inconsistent patched shader list")
        return src
    if src.count(OLD) != 1 or "MADEIRA_DXMT_LIST_GROWTH" in src:
        raise ValueError("unexpected pinned shader list")
    if "#include <cstdlib>" not in src:
        if src.count("#include <cstddef>\n") != 1:
            raise ValueError("unexpected include anchor")
        src = src.replace("#include <cstddef>\n", "#include <cstddef>\n#include <cstdlib>\n")
    return src.replace(OLD, NEW)

def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("root", type=Path, nargs="?", default=Path("dxmt"))
    path = cli.parse_args().root / "src/airconv/packed_variant_list.hpp"
    old = path.read_text()
    new = patch(old)
    assert patch(new) == new
    if new != old:
        path.write_text(new)
    print("airconv shader list growth: " + ("patched" if new != old else "already patched"))

if __name__ == "__main__":
    main()
