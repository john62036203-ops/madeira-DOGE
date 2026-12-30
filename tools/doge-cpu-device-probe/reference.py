#!/usr/bin/env python3
# Exact independent unsigned integer reference for the two workloads.
mask = 2**32 - 1
def reference(rounds):
    x = 0x19dfc711
    for _ in range(rounds):
        for i in range(128):
            for k in range(16):
                x = (x + (0x9e3779b9 ^ i)) & mask
                x = ((x << 7) | (x >> 25)) & mask
                x = (x ^ (i * 131 + k)) if x & 1 else (x + i * 17 + k) & mask
    return x
if __name__ == "__main__":
    print(f"-DEXPECTED_COLD=0x{reference(1):08x}u -DEXPECTED_HOT=0x{reference(256):08x}u")
