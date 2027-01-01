#!/usr/bin/env python3
from pathlib import Path
import importlib.util
import subprocess
import tempfile
p=Path(__file__).with_name("patch-fex2607-callret-av-guard.py")
spec=importlib.util.spec_from_file_location("guard",p)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
# Compile the actual replacement in a recording AV handler, both iOS and non-iOS.
body='extern "C" uint32_t IosCallRetStackElided;\n'+m.anchor+' return true; }\n return false;'
g=m.patch(body)
assert m.patch(g)==g
for scope in ('ios','other'):
    text='''
#include <cstdint>
#include <cassert>
uint32_t IosCallRetStackElided=0;
unsigned Calls=0;
struct Native { int X17=99; };
namespace FEX::Windows::CallRetStack { bool HandleAccessViolation(int, uint64_t, int &x){ ++Calls; x=42; return true; } }
bool Handle(Native *NativeContext) { int Thread=0; uint64_t FaultAddress=0;\n'''+g.split('\n',1)[1]+'\n}\nint main(){ Native a; assert(Handle(&a) && a.X17==42 && Calls==1); IosCallRetStackElided=1; Native b;\n'
    text+=('assert(!Handle(&b) && b.X17==99 && Calls==1);' if scope=='ios' else 'assert(Handle(&b) && b.X17==42 && Calls==2);')+'}\n'
    with tempfile.TemporaryDirectory() as td:
        src=Path(td)/"test.cpp"; src.write_text(text)
        out=Path(td)/"test"
        flags=['-DFEX_IOS_HOST','-DARCHITECTURE_arm64ec'] if scope=='ios' else []
        subprocess.run(['c++','-std=c++20','-Wall','-Wextra','-Werror',*flags,str(src),'-o',str(out)],check=True)
        subprocess.run([str(out)],check=True)
print("PASS: regular FEX x17 exception recovery OFF parity, ON never consumes, non-iOS unchanged")
