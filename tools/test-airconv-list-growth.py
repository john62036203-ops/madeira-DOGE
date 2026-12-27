#!/usr/bin/env python3
"""Exercise the real patched PackedVariantList, instrumenting only its malloc/copy."""
from pathlib import Path
import os, subprocess, tempfile, sys

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dxmt")
header = (root / "src/airconv/packed_variant_list.hpp").read_text()
assert header.count("MADEIRA_DXMT_LIST_GROWTH") == 1
assert header.count("std::malloc(new_capacity)") == 1
assert header.count("std::memcpy(new_data, data, size);") == 1
header = header.replace("std::malloc(new_capacity)", "counted_alloc(new_capacity)")
header = header.replace("std::memcpy(new_data, data, size);", "counted_copy(new_data, data, size);")
code = r"""
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <cassert>
#include <utility>
#include <iostream>
#include <type_traits>
static size_t allocations, copied, capacity;
static void *counted_alloc(size_t n) {
    ++allocations; capacity = n; return std::malloc(n);
}
static void counted_copy(void *to, const void *from, size_t n) {
    copied += n; std::memcpy(to, from, n);
}
#include "test-list.hpp"
struct A { uint32_t value; };
struct B { uint32_t value, other; };
int main(int argc, char **argv) {
    assert(argc == 2);
    const bool fast = argv[1][0] == '1';
    dxmt::PackedVariantList<A, B> list;
    list.for_each([](const auto &) { assert(false); });
    constexpr uint32_t N = 100000;
    for (uint32_t i=0; i<N; ++i) {
        if (i % 2) list.push_back(B{i, i+10});
        else list.push_back(A{i});
    }
    uint32_t i=0;
    list.for_each([&](const auto &v) {
        assert(v.value == i);
        if constexpr (std::is_same_v<std::decay_t<decltype(v)>,B>) {
            assert(i%2 && v.other == i+10);
        } else assert(i%2==0);
        ++i;
    });
    assert(i==N);
    assert(list.any([](const auto &v){ return v.value == 99999; }));
    assert(!list.any([](const auto &v){ return v.value == 100000; }));
    if (fast) { assert(allocations < 25 && copied < 4000000 && capacity < 1500000); }
    else { assert(allocations > 900 && copied > 400000000 && capacity < 1001024); }
    std::cout << "allocations=" << allocations << " copied=" << copied << " capacity=" << capacity << "\n";
}
"""
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d/"test-list.hpp").write_text(header)
    (d/"test.cpp").write_text(code)
    compiler = os.environ.get("CXX", "c++")
    subprocess.run([compiler, "-std=c++20", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                    str(d/"test.cpp"), "-o", str(d/"test")], check=True)
    for value in (None, "0", "1", "invalid"):
        env = os.environ.copy()
        env.pop("MADEIRA_DXMT_LIST_GROWTH", None)
        if value is not None:
            env["MADEIRA_DXMT_LIST_GROWTH"] = value
        print("mode", value, flush=True)
        subprocess.run([str(d/"test"), "1" if value == "1" else "0"], env=env, check=True)
print("PASS: real shader list contents, copy/allocate reduction, default-off parity")
