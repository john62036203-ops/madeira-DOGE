#!/usr/bin/env python3
"""Host test the actual patched CallRetStack.h lifecycle with fake OS calls."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("overlay", HERE / "patch-fex2607-callret-nostack.py")
overlay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlay)

PRELUDE = r'''
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <cstdarg>
static unsigned Reserves, Commits, Frees, Scrubs, Names, LastReserve;
static uintptr_t LastBase;
constexpr unsigned MEM_RESERVE=1, MEM_COMMIT=2, MEM_TOP_DOWN=4, MEM_RELEASE=8, PAGE_NOACCESS=16, PAGE_READWRITE=32;
constexpr unsigned MemExtendedParameterAddressRequirements=1;
struct MEM_ADDRESS_REQUIREMENTS { void* LowestStartingAddress; void* HighestEndingAddress; };
struct MEM_EXTENDED_PARAMETER { unsigned Type; void* Pointer; };
void* VirtualAlloc2(void*,void*,size_t size,unsigned type,unsigned prot,MEM_EXTENDED_PARAMETER*,unsigned) {
  assert(type==MEM_RESERVE && prot==PAGE_NOACCESS);
  ++Reserves; LastReserve=size; LastBase=0x7c10000000ull+Reserves*0x2000000ull;
  return reinterpret_cast<void*>(LastBase);
}
void* VirtualAlloc(void* base,size_t size,unsigned type,unsigned prot) {
  if (type & MEM_RESERVE) {
    assert(prot==PAGE_NOACCESS); ++Reserves; LastReserve=size;
    LastBase=0x7c10000000ull+Reserves*0x2000000ull;
    return reinterpret_cast<void*>(LastBase);
  }
  assert(type==MEM_COMMIT && prot==PAGE_READWRITE && size==0x1000000);
  assert(reinterpret_cast<uintptr_t>(base)==LastBase+0x1000);
  ++Commits; return base;
}
bool VirtualFree(void* addr,size_t size,unsigned type) {
  assert(addr && type==MEM_RELEASE && size==0); ++Frees; return true;
}
extern "C" {
  uintptr_t ios_fex_band_base=0x7c00000000ull, ios_fex_band_end=0x7f00000000ull;
  uint32_t IosCallRetStackElided=0;
}
namespace LogMan::Msg {
template<class... T> void EFmt(const char*,T...) {}
template<class... T> void DFmt(const char*,T...) {}
}
namespace FEXCore {
namespace Utils { inline constexpr size_t FEX_PAGE_SIZE=0x1000; }
namespace X86State { inline constexpr size_t REG_RSP=4; }
namespace Core {
struct CPUState { uint64_t rip,gregs[16],callret_sp,callret_sp_base,flags; };
struct CpuStateFrame { CPUState State; };
struct InternalThreadState {
  static constexpr size_t CALLRET_STACK_SIZE=0x1000000;
  void* CallRetStackBase{};
  CpuStateFrame* CurrentFrame{};
};
}
namespace Allocator {
enum class THPControl { Disable };
void VirtualName(const char*,const void*,size_t) { ++Names; }
void VirtualTHPControl(const void*,size_t,THPControl) {}
size_t ZeroScrub(void* addr,size_t size) { assert(addr && size==0x1000000); ++Scrubs; return 0; }
}
}
'''

POSTLUDE = r'''
int main(int argc,char** argv) {
  assert(argc==4);
  IosCallRetStackElided=atoi(argv[1]);
  const bool nostack=atoi(argv[2]), inject=atoi(argv[3]);
  using namespace FEX::Windows::CallRetStack;
  using namespace FEXCore::Core;
  // Repeated thread lifecycles; first deliberately inject failure when requested.
  for(unsigned i=0;i<4;++i) {
    CpuStateFrame frame{}; frame.State.callret_sp=0x1234; frame.State.callret_sp_base=0x5678;
    InternalThreadState thread{}; thread.CurrentFrame=&frame;
    unsigned r=Reserves,c=Commits,f=Frees,s=Scrubs,n=Names;
    bool ok=InitializeThread(&thread);
    if (inject && i==0) {
      assert(!ok && !thread.CallRetStackBase);
      assert(Commits==c);
      assert(Frees-f==Reserves-r);
      continue;
    }
    assert(ok);
    if (nostack) {
      assert(!thread.CallRetStackBase && frame.State.callret_sp==0 && frame.State.callret_sp_base==0);
      assert(Reserves==r && Commits==c && Frees==f && Scrubs==s && Names==n);
      uint64_t sp=0x1122334455667788ull;
      assert(!HandleAccessViolation(&thread,0x1000,sp));
      assert(!HandleAccessViolation(&thread,0x7c10000000ull,sp));
      assert(sp==0x1122334455667788ull);
      DestroyThread(&thread);
      assert(Frees==f);
    } else {
      assert(Reserves==r+1 && Commits==c+1 && Names==n+1);
      assert(LastReserve==0x1002000);
#ifdef FEX_IOS_HOST
      assert(Scrubs==s+1);
#else
      assert(Scrubs==s);
#endif
      assert(thread.CallRetStackBase && frame.State.callret_sp_base==reinterpret_cast<uintptr_t>(thread.CallRetStackBase));
      assert(frame.State.callret_sp==frame.State.callret_sp_base+0x400000);
      uint64_t sp=0;
      assert(HandleAccessViolation(&thread,frame.State.callret_sp_base,sp));
      assert(sp==frame.State.callret_sp);
      DestroyThread(&thread); assert(Frees==f+1);
    }
  }
}
'''


def main(root):
    root = Path(root)
    raw = (root / overlay.HEADER).read_text()
    patched = overlay.patch(raw)
    assert patched == overlay.patch(patched)
    try:
        overlay.patch(raw.replace("  // Allocate the call-ret stack with guard pages on both sides", "  // moved"))
    except ValueError:
        pass
    else:
        raise AssertionError("moved anchor accepted")
    # Preserve all production code except the external includes; fake captured
    # Win32 APIs and data types above. No mock shadow-stack selector.
    body = "\n".join(line for line in patched.splitlines() if not line.startswith(("#include", "#pragma once")))
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        source = d / "probe.cpp"
        source.write_text(PRELUDE + body + POSTLUDE)
        for name, flags in (
            ("arm64ec-ios", ["-DFEX_IOS_HOST", "-DARCHITECTURE_arm64ec"]),
            ("wow64-ios", ["-DFEX_IOS_HOST"]),
            ("non-ios", ["-DARCHITECTURE_arm64ec"]),
        ):
            exe = d / name
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra",
                            "-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            *flags, str(source), "-o", str(exe)], check=True)
            for elide, value, injection in ((0, None, None), (0, "1", None),
                    (1, None, None), (1, "0", None), (1, "yes", None), (1, "10", None),
                    (1, "1", None), (1, "1", "reserve:1"), (1, "1", "commit:1")):
                if injection and name == "non-ios":
                    continue
                env = dict(os.environ)
                env.pop("MADEIRA_FEX_CALLRET_NOSTACK", None)
                env.pop("MADEIRA_FEX_FAIL_CALLRET", None)
                if value is not None:
                    env["MADEIRA_FEX_CALLRET_NOSTACK"] = value
                if injection:
                    env["MADEIRA_FEX_FAIL_CALLRET"] = injection
                expect = name == "arm64ec-ios" and elide == 1 and value == "1" and not injection
                subprocess.run([str(exe), str(elide), str(int(expect)), str(int(bool(injection)))], env=env, check=True)
        print("DOGE callret no-stack PASS: real InitializeThread/DestroyThread/AV paths; exact opt-ins, reserve/commit injections, baseline and WOW64 parity, zero alloc/free/scrub in skipped lifecycle")


if __name__ == "__main__":
    main(sys.argv[1])
