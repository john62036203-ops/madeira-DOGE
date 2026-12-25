#!/usr/bin/env python3
"""Read-only structural smoke-test for synthetic FEX-2612 FXCC v2 outputs.
Not a loader and not permission to execute cache contents. Layout from the pinned
FEXCore/Source/Interface/Core/CodeCache.cpp and JIT/Relocations.h (MIT).
"""
import argparse, hashlib, json, struct
from pathlib import Path

PIN = bytes.fromhex("76adaa0f69d5534cd4d6978983d3a165ae39242c")
PAGE = 4096
LIMIT = 64 * 1024 * 1024
HDR = struct.Struct("<4sI20sIIIIIQ")

def inspect(data):
    if len(data) < HDR.size or len(data) > LIMIT:
        raise ValueError("invalid cache size")
    magic, ver, commit, blocks, pages, code_size, relocs, _, base = HDR.unpack_from(data)
    if magic != b"FXCC" or ver != 2 or commit != PIN:
        raise ValueError("wrong format or FEX build")
    if not (0 < blocks <= 65536 and 0 < pages <= 65536 and 0 < code_size <= LIMIT and code_size % PAGE == 0 and relocs <= 262144):
        raise ValueError("invalid header counts")
    pos = HDR.size
    def take(fmt):
        nonlocal pos
        s = struct.Struct(fmt)
        if pos + s.size > len(data):
            raise ValueError("truncated cache")
        result = s.unpack_from(data, pos)
        pos += s.size
        return result
    entries = {}
    prev = -1
    for _ in range(blocks):
        guest, host, count = take("<QQQ")
        if guest <= prev or host >= code_size or host % 4 or not (1 <= count <= 4096):
            raise ValueError("invalid block mapping")
        prev = guest
        block_pages = [take("<Q")[0] for _ in range(count)]
        if any(p % PAGE for p in block_pages) or block_pages != sorted(set(block_pages)):
            raise ValueError("invalid block page list")
        entries[guest] = set(block_pages)
    if pos + relocs * 48 > len(data):
        raise ValueError("truncated relocation table")
    last = -1
    last_end = 0
    for index in range(relocs):
        off, kind = struct.unpack_from("<QI", data, pos)
        # Mapped FXCC supports only these four types; FOZ supports more.
        if kind > 3:
            raise ValueError(f"relocation {index}/{relocs} at file {pos:#x}: invalid type {kind:#x}, offset {off:#x}")
        width = 8 if kind in (0, 2) else 16
        if off >= code_size or off + width > code_size or off % 4:
            raise ValueError(f"relocation {index}/{relocs} at file {pos:#x}: offset {off:#x} outside code {code_size:#x}, type {kind}")
        if off < last:
            raise ValueError(f"relocation {index}/{relocs} at file {pos:#x}: unsorted offset {off:#x} after {last:#x}, type {kind}")
        if off < last_end:
            raise ValueError(f"relocation {index}/{relocs}: overlapping offset {off:#x}, previous end {last_end:#x}")
        if kind == 0 and struct.unpack_from("<I", data, pos + 12)[0] != 0:
            raise ValueError(f"relocation {index}/{relocs}: unknown named symbol")
        reg = struct.unpack_from("<I", data, pos + 12)[0] if kind == 1 else data[pos + 12]
        if kind in (1, 3) and reg > 30:
            raise ValueError(f"relocation {index}/{relocs}: invalid register")
        last = off
        last_end = off + width
        pos += 48
    pos = (pos + PAGE - 1) & -PAGE
    if pos + code_size > len(data):
        raise ValueError("truncated host code")
    code = memoryview(data)[pos:pos+code_size]
    if not any(code):
        raise ValueError("empty host code")
    pos += code_size
    last = -1
    for _ in range(pages):
        page, count = take("<QQ")
        if page <= last or page % PAGE or not (1 <= count <= blocks):
            raise ValueError("invalid page index")
        last = page
        for _ in range(count):
            guest, = take("<Q")
            if guest not in entries or page not in entries[guest]:
                raise ValueError("inconsistent page back-reference")
    if pos != len(data):
        raise ValueError("unexpected trailing data")
    return {"format": "FXCC-v2", "fex_commit": commit.hex(), "blocks": blocks,
            "guest_pages": pages, "host_code_bytes": code_size,
            "relocations": relocs, "serialized_base": hex(base),
            "sha256": hashlib.sha256(data).hexdigest()}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache", type=Path)
    p.add_argument("--file-id", required=True, help="16 hex digits from the seed map")
    a = p.parse_args()
    try:
        if len(a.file_id) != 16 or not 0 < int(a.file_id, 16) < 2**64-1:
            raise ValueError("invalid expected image ID")
        if not a.cache.name.endswith(f"-{a.file_id.lower()}-0000000000000000"):
            raise ValueError("cache filename lacks expected file/config ID")
        if a.cache.stat().st_size > LIMIT:
            raise ValueError("cache exceeds synthetic-test limit")
        print(json.dumps(inspect(a.cache.read_bytes())))
    except (OSError, ValueError, struct.error) as exc:
        p.exit(1, f"cache inspection failed: {exc}\n")

if __name__ == "__main__":
    main()

