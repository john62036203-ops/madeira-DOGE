#!/usr/bin/env python3
"""Extract the unmodified x64 VC++ DLLs from Microsoft's Burn installer.

7-Zip cannot find the attached payload by opening the EXE itself. Carve the
embedded cabinets first, then peel nested CAB/MSI containers. No downloaded
executable, other than the separately checksum-verified 7zz, is run here.
"""
import argparse
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

NAMES = ("concrt140.dll msvcp140.dll msvcp140_1.dll msvcp140_2.dll "
         "msvcp140_atomic_wait.dll msvcp140_codecvt_ids.dll vcamp140.dll "
         "vccorlib140.dll vcomp140.dll vcruntime140.dll vcruntime140_1.dll "
         "vcruntime140_threads.dll").split()


def valid(path):
    """Check x64 PE32+ and intact certificate-table bounds (not trust validation)."""
    try:
        d = path.read_bytes()
        if d[:2] != b"MZ":
            return False
        pe, = struct.unpack_from("<I", d, 0x3c)
        if d[pe:pe + 4] != b"PE\0\0":
            return False
        machine, = struct.unpack_from("<H", d, pe + 4)
        magic, = struct.unpack_from("<H", d, pe + 24)
        off, size = struct.unpack_from("<II", d, pe + 24 + 112 + 4 * 8)
        return machine == 0x8664 and magic == 0x20b and off > 0 and size >= 8 and off + size <= len(d)
    except (OSError, struct.error, OverflowError):
        return False


def verify(dest):
    missing = [name for name in NAMES if not valid(dest / name)]
    if missing:
        raise ValueError("missing/invalid x64 runtime DLLs: " + ", ".join(missing))
    print("VC++ runtime: 12/12 x64 PE files with intact certificate tables", flush=True)


def carve(installer, root):
    d = installer.read_bytes()
    paths = []
    pos = 0
    while True:
        i = d.find(b"MSCF", pos)
        if i < 0:
            return paths
        size = struct.unpack_from("<I", d, i + 8)[0] if i + 36 <= len(d) else 0
        if 1000 < size <= len(d) - i:
            p = root / ("cab%d.cab" % len(paths))
            p.write_bytes(d[i:i + size])
            paths.append(p)
            pos = i + size
        else:
            pos = i + 4


def extract(zz, installer, dest):
    with tempfile.TemporaryDirectory(prefix="madeira-vcruntime-") as tmp:
        root = Path(tmp)
        pending = carve(installer, root)
        if not pending:
            raise ValueError("no attached cabinets found")
        print("Carved %d cabinets" % len(pending), flush=True)
        scanned = set()
        found = {}
        for iteration in range(4):
            for p in sorted(pending):
                if p in scanned or p.stat().st_size < 20 * 1024:
                    continue
                scanned.add(p)
                # Only try containers, never run any of the extracted payloads.
                if p.name.lower().endswith((".dll", ".exe", "_amd64", "_arm64", "_x86")):
                    continue
                out = p.with_name(p.name + ".d")
                out.mkdir(exist_ok=True)
                subprocess.run([str(zz), "x", "-y", "-o" + str(out), str(p)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=60, check=False)
            pending = [p for p in root.rglob("*") if p.is_file() and not p.is_symlink()]
            for name in NAMES:
                base = name[:-4]
                candidates = (p for p in sorted(pending) if
                              p.name.lower().startswith((name, "f_central_" + base + "_")))
                for candidate in candidates:
                    if valid(candidate):
                        found[name] = candidate
                        break
            print("pass %d: %d/12 x64 DLLs" % (iteration + 1, len(found)), flush=True)
            if len(found) == len(NAMES):
                # Do not populate the destination until the entire set passes.
                dest.mkdir(parents=True, exist_ok=True)
                for name, src in found.items():
                    shutil.copyfile(src, dest / name)
                verify(dest)
                return
        raise ValueError("7-Zip extraction did not recover all 12 verified x64 DLLs")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dest", required=True, type=Path)
    p.add_argument("--verify-only", action="store_true")
    p.add_argument("--installer", type=Path)
    p.add_argument("--7zz", dest="zz", type=Path)
    args = p.parse_args()
    if args.verify_only:
        verify(args.dest)
    else:
        if not args.installer or not args.zz:
            p.error("--installer and --7zz are required for extraction")
        extract(args.zz.resolve(), args.installer.resolve(), args.dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
