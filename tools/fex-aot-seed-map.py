#!/usr/bin/env python3
"""Prepare a bounded, non-executable FEX offline-compiler seed map from an owned x64 PE.

This emits FEX CodeMap records, not ARM instructions or a runtime cache.
Based on FEX-2612's MIT-licensed CodeMap definitions and Windows ImageTracker
(76adaa0f69d5534cd4d6978983d3a165ae39242c). Only the PE entry point and
file-backed executable .pdata function starts are seeds; no guessed code,
game execution, DLL loading, external download, or iOS executable mapping.
The offline compiler and iOS loader must separately verify compatibility.
"""
import argparse
import ctypes
import ctypes.util
import hashlib
import json
import ntpath
from pathlib import Path
import struct
import sys

MAX_SEEDS = 65536
MAX_PE_SIZE = 512 * 1024 * 1024
MAX_EXCEPTION_TABLE = 16 * 1024 * 1024
EXECUTE = 0x20000000
SENTINEL = (1 << 64) - 1

def unpack(fmt, data, off):
    if off < 0 or off + struct.calcsize(fmt) > len(data):
        raise ValueError("truncated PE field")
    return struct.unpack_from(fmt, data, off)

def hash_id(name, timestamp, image_size):
    # ImageTracker.cpp uses XXH3 of lowercase basename, XOR SizeOfImage/TimeDateStamp.
    normalized = name.encode("ascii").lower()
    try:
        import xxhash
        h = xxhash.xxh3_64_intdigest(normalized)
    except ImportError:
        lib = ctypes.util.find_library("xxhash")
        if not lib:
            raise ValueError("install Python xxhash (or native libxxhash) for XXH3")
        func = ctypes.CDLL(lib).XXH3_64bits
        func.argtypes = (ctypes.c_char_p, ctypes.c_size_t)
        func.restype = ctypes.c_uint64
        h = func(normalized, len(normalized))
    value = h ^ (image_size << 32 | timestamp)
    if value in (0, SENTINEL):
        raise ValueError("reserved CodeMap file identifier")
    return value

def pe_seeds(data, max_seeds):
    if not 1 <= max_seeds <= MAX_SEEDS or not 64 <= len(data) <= MAX_PE_SIZE:
        raise ValueError("invalid size or seed bound")
    if data[:2] != b"MZ":
        raise ValueError("not a PE file")
    (pe,) = unpack("<I", data, 0x3C)
    if pe < 64 or data[pe:pe+4] != b"PE\0\0":
        raise ValueError("missing PE signature")
    machine, nsec, timestamp, _, _, optlen, characteristics = unpack("<HHIIIHH", data, pe+4)
    opt = pe + 24
    if machine != 0x8664 or not characteristics & 2 or not 1 <= nsec <= 96 or optlen < 144:
        raise ValueError("requires an AMD64 executable image with PE32+ header")
    if unpack("<H", data, opt)[0] != 0x20B:
        raise ValueError("not PE32+")
    entry = unpack("<I", data, opt+16)[0]
    image_size, headers_size = unpack("<II", data, opt+56)
    directories = unpack("<I", data, opt+108)[0]
    if not 0 < headers_size <= len(data) or not 0 < image_size:
        raise ValueError("invalid image size")
    if opt+optlen+nsec*40 > headers_size:
        raise ValueError("section table outside headers")
    sections = []
    for i in range(nsec):
        p = opt + optlen + 40*i
        vsize, va, rawsize, rawoff = unpack("<IIII", data, p+8)
        flags = unpack("<I", data, p+36)[0]
        span = max(vsize, rawsize)
        if va < headers_size or va + span > image_size or (rawsize and (rawoff < headers_size or rawoff+rawsize > len(data))):
            raise ValueError("section outside image/file")
        if span:
            sections.append((va, va+span, rawoff, rawsize, flags, vsize))
    sections.sort()
    if any(a[1] > b[0] for a,b in zip(sections, sections[1:])):
        raise ValueError("overlapping virtual sections")
    def file_range(rva, length, executable=False):
        if length <= 0:
            return None
        for va, end, rawoff, rawsize, flags, vsize in sections:
            # Zero-filled tails are not file-backed. Only actual virtual size
            # (or raw size when VirtualSize is zero) is valid.
            used = min(rawsize, vsize or rawsize)
            if va <= rva and rva+length <= va+used and (not executable or flags & EXECUTE):
                return rawoff + rva-va
        return None
    if entry and file_range(entry, 1, True) is None:
        raise ValueError("entry point is not file-backed executable code")
    seeds = [entry] if entry else []
    seen = set(seeds)
    if directories >= 4 and len(seeds) < max_seeds:
        if optlen < 112+4*8:
            raise ValueError("truncated exception directory")
        rva, size = unpack("<II", data, opt+112+3*8)
        if rva or size:
            if not rva or not size or size > MAX_EXCEPTION_TABLE or size % 12:
                raise ValueError("invalid x64 runtime-function table")
            off = file_range(rva, size)
            if off is None:
                raise ValueError("exception table is not file-backed")
            for begin, end, unwind in struct.iter_unpack("<III", memoryview(data)[off:off+size]):
                if not begin or end <= begin or file_range(begin, end-begin, True) is None:
                    continue
                if begin not in seen:
                    seen.add(begin)
                    seeds.append(begin)
                    if len(seeds) == max_seeds:
                        break
    if not seeds:
        raise ValueError("no verifiable code seeds")
    return timestamp, image_size, seeds[:max_seeds]

def make_map(file_id, windows_path, seeds):
    # FEX CodeMap::SetExecutableFileId::Marker64, then LoadExternalLibrary,
    # then packed {uint64 FileId, uint32 BlockOffset} records.
    path = windows_path.encode("utf-8") + b"\0"
    if not ntpath.isabs(windows_path) or not ntpath.splitdrive(windows_path)[0] or windows_path.startswith("\\\\") or "\0" in windows_path or len(path)>4096:
        raise ValueError("supply an absolute local Windows drive path")
    pad = b"\0" * ((-len(path)) % 4)
    return b"".join([struct.pack("<QIQ", SENTINEL, 0xffffffef, file_id),
                     struct.pack("<QIQ", SENTINEL, 0xffffffff, file_id), path, pad,
                     *(struct.pack("<QI", file_id, rva) for rva in seeds)])

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pe", type=Path, help="local owned executable or DLL")
    p.add_argument("--windows-path", required=True, help="absolute filename as visible inside the target Windows/Wine environment")
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--max-seeds", type=int, default=4096)
    a = p.parse_args()
    try:
        if a.pe.stat().st_size > MAX_PE_SIZE:
            raise ValueError("PE exceeds 512 MiB prototype limit")
        data = a.pe.read_bytes()
        if a.pe.name.lower() != ntpath.basename(a.windows_path).lower():
            raise ValueError("input basename differs from Windows image basename")
        timestamp, size, seeds = pe_seeds(data, a.max_seeds)
        fid = hash_id(a.pe.name, timestamp, size)
        result = make_map(fid, a.windows_path, seeds)
        # Do not overwrite an existing profile or executable.
        with a.output.open("xb") as f:
            f.write(result)
        print(json.dumps({"file_id": f"{fid:016x}", "sha256": hashlib.sha256(data).hexdigest(),
                          "seed_count": len(seeds), "output_bytes": len(result),
                          "kind": "codemap-seeds-not-compiled-cache"}))
        return 0
    except (OSError, UnicodeError, ValueError, struct.error) as exc:
        print(f"seed map rejected: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
