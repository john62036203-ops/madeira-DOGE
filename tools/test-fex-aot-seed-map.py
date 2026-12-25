#!/usr/bin/env python3
"""Host tests: generated PE, independent packed CodeMap decoder, invalid inputs."""
import unittest, importlib.util, pathlib, struct, subprocess, tempfile, shutil, os, sys
HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("seed", HERE/"fex-aot-seed-map.py")
seed = importlib.util.module_from_spec(spec); spec.loader.exec_module(seed)

def decode(blob):
    pos=0; main=None; images={}; entries=[]
    while pos<len(blob):
        fid,rva=struct.unpack_from("<QI",blob,pos); pos+=12
        if fid==seed.SENTINEL:
            (image,)=struct.unpack_from("<Q",blob,pos); pos+=8
            if rva==0xffffffef: main=image
            elif rva==0xffffffff:
                end=blob.index(0,pos)
                images[image]=blob[pos:end].decode()
                pos=end+1+(-(end-pos+1)%4)
            else: raise AssertionError("unknown marker")
        else:
            assert fid in images
            entries.append((fid,rva))
    assert pos==len(blob)
    return main,images,entries

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc=os.environ.get("AOT_TEST_CC") or shutil.which("x86_64-w64-mingw32-clang") or shutil.which("x86_64-w64-mingw32-gcc")
        if not cc:
            raise unittest.SkipTest("x64 MinGW compiler is required for the real PE fixture")
        cls.temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        source=pathlib.Path(cls.temp.name)/"sample.c"
        source.write_text("__attribute__((noinline)) int sample(int x) { volatile int v=x+1; return v*3; }\nint main(void) { return sample(3)==12 ? 0 : 1; }\n")
        cls.pe=source.with_suffix(".exe")
        subprocess.run([cc,"-O1","-o",str(cls.pe),str(source)],check=True)
        cls.raw=cls.pe.read_bytes()
    def test_real_pe(self):
        stamp,size,entries=seed.pe_seeds(self.raw,4096)
        fid=seed.hash_id("sample.exe",stamp,size)
        self.assertEqual(fid,seed.hash_id("SAMPLE.EXE",stamp,size))
        out=seed.make_map(fid,r"C:\test\sample.exe",entries)
        main,images,mapped=decode(out)
        self.assertEqual(main,fid)
        self.assertEqual(images[fid],r"C:\test\sample.exe")
        self.assertEqual([rva for _,rva in mapped],entries)
        self.assertGreater(len(entries),1)
        self.assertEqual(len(set(entries)),len(entries))
    def test_limits(self):
        for limit in (1,2,5):
            self.assertEqual(len(seed.pe_seeds(self.raw,limit)[2]),limit)
        for limit in (0,seed.MAX_SEEDS+1):
            with self.assertRaises(ValueError): seed.pe_seeds(self.raw,limit)
    def test_bad_input(self):
        for malformed in (b"",b"MZ"+b"\0"*100,self.raw[:100],self.raw[:-10000]):
            with self.assertRaises(ValueError): seed.pe_seeds(malformed,4096)
        pe=struct.unpack_from("<I",self.raw,0x3c)[0]
        bad=bytearray(self.raw)
        struct.pack_into("<H",bad,pe+4,0xaa64)
        with self.assertRaises(ValueError): seed.pe_seeds(bad,4096)
        bad=bytearray(self.raw)
        struct.pack_into("<I",bad,pe+24+16,0xffffffff)
        with self.assertRaises(ValueError): seed.pe_seeds(bad,4096)
    def test_cli_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/"out"
            argv=[sys.executable,str(HERE/"fex-aot-seed-map.py"),str(self.pe),
                  "--windows-path",r"C:\test\sample.exe","--output",str(path)]
            self.assertEqual(subprocess.run(argv,capture_output=True).returncode,0)
            original=path.read_bytes()
            self.assertEqual(subprocess.run(argv,capture_output=True).returncode,1)
            self.assertEqual(path.read_bytes(),original)
    def test_bad_path(self):
        for x in ("sample.exe","/tmp/sample.exe","C:sample.exe","\\\\remote\\share\\sample.exe"):
            with self.assertRaises(ValueError): seed.make_map(42,x,[0x1000])

if __name__=="__main__": unittest.main()
