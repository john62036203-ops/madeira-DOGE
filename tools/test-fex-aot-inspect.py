#!/usr/bin/env python3
"""Synthetic byte-layout tests; actual cache output tested separately."""
import importlib.util, pathlib, struct, unittest
p = pathlib.Path(__file__).with_name("fex-aot-inspect.py")
s = importlib.util.spec_from_file_location("inspector", p)
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)

def fixture():
    header = m.HDR.pack(b"FXCC", 2, m.PIN, 1, 1, 4096, 1, 0, 0x140000000)
    block = struct.pack("<QQQQ", 0x1000, 16, 1, 0x1000)
    relocation = struct.pack("<QI", 16, 2) + bytes(36)
    prefix = header + block + relocation
    code = bytes.fromhex("1f2003d5") * 1024
    page = struct.pack("<QQQ", 0x1000, 1, 0x1000)
    return prefix + bytes((-len(prefix)) % 4096) + code + page

class Tests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(m.inspect(fixture())["blocks"], 1)
    def test_synthetic_move(self):
        words = (0xd2860406, 0xf2ab22c6, 0xf2cffec6, 0xd503201f)
        data = struct.pack("<IIII", *words)
        self.assertEqual(m.synthetic_move_value(data, 0, 6), 0x7ff659163020)
        with self.assertRaisesRegex(ValueError, "wrong register"):
            m.synthetic_move_value(data, 0, 7)
    def test_synthetic_literal(self):
        b = bytearray(fixture())
        struct.pack_into("<Q", b, 4096 + 16, 0x140000000)
        self.assertEqual(m.inspect(b, True)["relocations"], 1)
        b[4096+16] = 1
        with self.assertRaisesRegex(ValueError, "wrong serialized relocation"):
            m.inspect(b, True)
    def test_bad_version(self):
        b = bytearray(fixture()); b[4] = 3
        with self.assertRaises(ValueError): m.inspect(b)
    def test_truncated(self):
        with self.assertRaises(ValueError): m.inspect(fixture()[:-1])
    def test_bad_reloc(self):
        b = bytearray(fixture()); struct.pack_into("<Q", b, m.HDR.size+32, 4096)
        with self.assertRaises(ValueError): m.inspect(b)
    def test_bad_reloc_kind(self):
        b = bytearray(fixture()); struct.pack_into("<I", b, m.HDR.size+32+8, 99)
        with self.assertRaisesRegex(ValueError, "invalid type 0x63"): m.inspect(b)
    def test_bad_reloc_order(self):
        b = bytearray(fixture())
        struct.pack_into("<I", b, 40, 2)
        struct.pack_into("<QI", b, m.HDR.size+32, 64, 2)
        struct.pack_into("<QI", b, m.HDR.size+32+48, 16, 2)
        with self.assertRaisesRegex(ValueError, "unsorted offset 0x10 after 0x40"): m.inspect(b)
    def test_reloc_overlap(self):
        b = bytearray(fixture())
        struct.pack_into("<I", b, 40, 2)
        struct.pack_into("<QI", b, m.HDR.size+32, 64, 3)
        struct.pack_into("<QI", b, m.HDR.size+32+48, 76, 2)
        with self.assertRaisesRegex(ValueError, "overlapping offset"):
            m.inspect(b)
    def test_reloc_width(self):
        b = bytearray(fixture())
        struct.pack_into("<QI", b, m.HDR.size+32, 4092, 2)
        with self.assertRaisesRegex(ValueError, "outside code"):
            m.inspect(b)
    def test_foz_only_kind_rejected(self):
        b = bytearray(fixture())
        struct.pack_into("<I", b, m.HDR.size+32+8, 7)
        with self.assertRaisesRegex(ValueError, "invalid type 0x7"):
            m.inspect(b)
    def test_named_symbol_rejected(self):
        b = bytearray(fixture())
        struct.pack_into("<QII", b, m.HDR.size+32, 16, 0, 1)
        with self.assertRaisesRegex(ValueError, "unknown named symbol"):
            m.inspect(b)
    def test_bad_back_reference(self):
        b = bytearray(fixture()); struct.pack_into("<Q", b, len(b)-8, 0x2000)
        with self.assertRaises(ValueError): m.inspect(b)
    def test_host_bound(self):
        b = bytearray(fixture()); struct.pack_into("<Q", b, m.HDR.size+8, 4096)
        with self.assertRaises(ValueError): m.inspect(b)

if __name__ == "__main__":
    unittest.main()

