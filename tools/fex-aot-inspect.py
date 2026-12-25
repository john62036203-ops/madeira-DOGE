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

def synthetic_move_value(code, off, reg):
    """Decode the MOV-wide/NOP sequence emitted for this synthetic fixture."""
    value = None
    for word in struct.unpack_from("<IIII", code, off):
        if word == 0xd503201f:
            continue
        opcode = word & 0xff800000
        shift = ((word >> 21) & 3) * 16
        imm = ((word >> 5) & 0xffff) << shift
        if word & 31 != reg:
            raise ValueError("serialized move targets wrong register")
        if opcode == 0xd2800000 and value is None:  # MOVZ
            value = imm
        elif opcode == 0x92800000 and value is None:  # MOVN
            value = (~imm) & ((1 << 64) - 1)
        elif opcode == 0xf2800000 and value is not None:  # MOVK
            value = (value & ~(0xffff << shift)) | imm
        else:
            raise ValueError("unsupported synthetic serialized move")
    if value is None:
        raise ValueError("empty synthetic serialized move")
    return value

def inspect(data, verify_synthetic_values=False):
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
    relocation_values = []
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
        relocation_values.append((off, kind, reg, struct.unpack_from("<Q", data, pos + 16)[0]))
        last = off
        last_end = off + width
        pos += 48
    pos = (pos + PAGE - 1) & -PAGE
    if pos + code_size > len(data):
        raise ValueError("truncated host code")
    code = memoryview(data)[pos:pos+code_size]
    if not any(code):
        raise ValueError("empty host code")
    if verify_synthetic_values:
        for off, kind, reg, rip in relocation_values:
            if kind in (0, 2):
                value, = struct.unpack_from("<Q", code, off)
                expected = 0 if kind == 0 else (base + rip) & ((1 << 64) - 1)
            elif kind == 3:
                value = synthetic_move_value(code, off, reg)
                expected = (base + rip) & ((1 << 64) - 1)
            else:
                raise ValueError("unexpected named thunk in synthetic fixture")
            if value != expected:
                raise ValueError(f"wrong serialized relocation value at {off:#x}")
    pos += code_size
    backrefs = set()
    last = -1
    for _ in range(pages):
        page, count = take("<QQ")
        if page <= last or page % PAGE or not (1 <= count <= blocks):
            raise ValueError("invalid page index")
        last = page
        for _ in range(count):
            guest, = take("<Q")
            if (guest, page) in backrefs or guest not in entries or page not in entries[guest]:
                raise ValueError("inconsistent page back-reference")
            backrefs.add((guest, page))
    if backrefs != {(guest, page) for guest, pages in entries.items() for page in pages}:
        raise ValueError("missing page back-reference")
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
    p.add_argument("--verify-synthetic-values", action="store_true")
    a = p.parse_args()
    try:
        if len(a.file_id) != 16 or not 0 < int(a.file_id, 16) < 2**64-1:
            raise ValueError("invalid expected image ID")
        if not a.cache.name.endswith(f"-{a.file_id.lower()}-0000000000000000"):
            raise ValueError("cache filename lacks expected file/config ID")
        if a.cache.stat().st_size > LIMIT:
            raise ValueError("cache exceeds synthetic-test limit")
        print(json.dumps(inspect(a.cache.read_bytes(), a.verify_synthetic_values)))
    except (OSError, ValueError, struct.error) as exc:
        p.exit(1, f"cache inspection failed: {exc}\n")

if __name__ == "__main__":
    main()

