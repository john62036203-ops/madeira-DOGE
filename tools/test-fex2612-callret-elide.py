#!/usr/bin/env python3
"""Host structural emission test for the exact FEX-2612 callret elision overlay.

Compile the actual before/after CALL/RET branch snippets using a recording
emitter. Checks which AArch64 emissions are requested, not guest execution,
encodings, performance, or native ABI correctness. The cross build and later
device semantic tests remain separate gates.
"""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
path = Path(__file__).with_name("patch-fex2612-ios-callret-elide.py")
spec = importlib.util.spec_from_file_location("elide", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
sources = {f: (root / f).read_text() for f in module.EDITS}
updated = module.patch(sources)
assert updated == module.patch(updated), "overlay not idempotent"
bad = dict(sources)
first = next(iter(module.EDITS))
anchor = module.EDITS[first][0][0]
bad[first] = bad[first].replace(anchor, "/* deliberate anchor mismatch */", 1)
try:
    module.patch(bad)
except ValueError:
    pass
else:
    raise AssertionError("moved anchor did not fail closed")
branch = "FEXCore/Source/Interface/Core/JIT/BranchOps.cpp"
jit = "FEXCore/Source/Interface/Core/JIT/JIT.cpp"
module_cpp = "Source/Windows/ARM64EC/Module.cpp"

def extract(src, start, end, offset=0):
    i = src.index(start, offset)
    j = src.index(end, i)
    return src[i:j]

def snippets(src, codegen, name):
    direct = extract(src, "      if (Op->Hint == IR::BranchHint::Call) {",
                     "      } else if (Op->Hint == IR::BranchHint::CheckTF)")
    ret = extract(src, "#ifndef FEX_CALLRET_STACK_UNUSED\n    if (Op->Hint == IR::BranchHint::Return",
                  "    // L1 Cache")
    indirect = extract(src, "    if (Op->Hint == IR::BranchHint::Call) {",
                       "    } else if (Op->Hint == IR::BranchHint::Return)",
                       src.index("// L1 Cache"))
    marker = extract(codegen,
                     "  // The known-call marker is the `adr TMP1, <l_CallReturn>`",
                     "  uint32_t ExpectedKnownCallMarkerInst")
    return f"""
void direct_{name}(bool known) {{
  clear(known, IR::BranchHint::Call);
  ARMEmitter::ForwardLabel l_CallReturn;
{direct}
      }}
}}
void ret_{name}() {{
  clear(false, IR::BranchHint::Return);
  ARMEmitter::ForwardLabel SkipFullLookup;
{ret}
}}
void indirect_{name}(bool known) {{
  clear(known, IR::BranchHint::Call);
{indirect}
    }}
}}
std::pair<unsigned, unsigned> marker_{name}() {{
{marker}
  return {{KnownCallMarkerImm, KnownCallMarkerDisp}};
}}
"""

cpp = r'''
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <map>
#include <string>
#include <utility>
#define ARCHITECTURE_arm64ec
#define FEX_IOS_HOST
uint64_t IosCallRetStackElided = 0;
bool CallRetStackUsed() { return IosCallRetStackElided == 0; }
namespace ARMEmitter {
struct ForwardLabel {};
enum class Size {i64Bit};
enum class IndexType {PRE, POST};
enum class XReg {zr};
}
namespace IR { enum class BranchHint {Call, Return}; }
namespace FEXCore::Core {
struct CpuStateFrame { struct { unsigned callret_sp, callret_sp_base; } State; };
}
namespace LogMan { struct Msg { template<class... T> static void EFmt(T...) {} }; }
struct Block { bool known; bool IsInvalid() const {return !known;} int ID() const {return 1;} };
struct Reg { int X() {return 0;} };
struct OpT { IR::BranchHint Hint; Block CallReturnBlock; int CallReturnAddress; } op;
OpT *Op = &op;
Reg GetReg(int) {return {};}
Reg RipReg {};
int REG_CALLRET_SP, STATE, TMP1, TMP2;
std::map<int, int> CallReturnTargets;
int *PendingCallReturnTargetLabel;
std::string seq;
void clear(bool known, IR::BranchHint hint) {
  seq.clear(); Op->Hint = hint; Op->CallReturnBlock.known = known;
  PendingCallReturnTargetLabel = nullptr;
}
#define OP(name) template<class... T> void name(T...) {seq += #name " ";}
OP(ldr) OP(str) OP(add) OP(sub) OP(lsr) OP(cbz) OP(adr) OP(blr)
template<ARMEmitter::IndexType I, class... T> void stp(T...) {seq += "stp ";}
template<ARMEmitter::IndexType I, class... T> void ldp(T...) {seq += "ldp ";}
void Bind(ARMEmitter::ForwardLabel*) {}
'''
cpp += snippets(sources[branch], sources[jit], "old")
cpp += snippets(updated[branch], updated[jit], "new")
cpp += r'''
namespace FEX::Windows::CallRetStack {
unsigned FaultCalls = 0;
bool HandleAccessViolation(void*, uint64_t address, uint64_t& x17) {
  ++FaultCalls;
  if (address != 1) return false;
  x17 = 1234;
  return true;
}
}
unsigned FaultLogs = 0;
'''
def fault_case(src, name, start):
    snippet = extract(src, start, "    if (FEX::Windows::JITGuardPage::HandleJITGuardPage")
    return f"""
bool fault_{name}(uint64_t FaultAddress, uint64_t& x17) {{
  struct Context {{ uint64_t& X17; }} ctx{{x17}};
  auto* NativeContext = &ctx;
  void* Thread = nullptr;
  constexpr bool IosDeferAvLog = true;
  auto IosLogAv = [] {{ ++FaultLogs; }};
{snippet}
  return false;
}}
"""
cpp += fault_case(sources[module_cpp], "old",
                  "    if (FEX::Windows::CallRetStack::HandleAccessViolation")
cpp += fault_case(updated[module_cpp], "ios", "#ifdef FEX_IOS_HOST\n    // When elided, x17")
cpp += "#undef FEX_IOS_HOST\n"
cpp += fault_case(updated[module_cpp], "nonios", "#ifdef FEX_IOS_HOST\n    // When elided, x17")
cpp += "#define FEX_IOS_HOST\n"
cpp += r'''
int main(int argc, char**) {
  // Each binary execution gets a fresh static return-trust decision.
  if (argc == 1) {
    IosCallRetStackElided = 0;
    for (bool known : {false, true}) {
      direct_old(known); auto expected = seq;
      auto pending = PendingCallReturnTargetLabel != nullptr;
      direct_new(known); assert(seq == expected);
      assert((PendingCallReturnTargetLabel != nullptr) == pending);
      indirect_old(known); expected = seq;
      pending = PendingCallReturnTargetLabel != nullptr;
      indirect_new(known); assert(seq == expected);
      assert((PendingCallReturnTargetLabel != nullptr) == pending);
    }
    ret_old(); auto expected = seq;
    ret_new(); assert(seq == expected);
    assert(marker_old() == marker_new());
    assert((marker_new() == std::pair<unsigned,unsigned>{12,8}));
    for (uint64_t address : {0,1}) {
      using FEX::Windows::CallRetStack::FaultCalls;
      uint64_t x17 = 99; FaultCalls = FaultLogs = 0;
      bool handled = fault_old(address,x17);
      auto old_x17=x17; auto old_calls=FaultCalls; auto old_logs=FaultLogs;
      x17=99; FaultCalls=FaultLogs=0;
      assert(fault_ios(address,x17) == handled && x17 == old_x17 && FaultCalls == old_calls && FaultLogs == old_logs);
    }
    std::cout << "OFF recording agrees with exact baseline (direct, indirect, RET, marker)\n";
  }
  IosCallRetStackElided = 1;
  direct_new(true); assert(seq == "adr " && PendingCallReturnTargetLabel);
  direct_new(false); assert(seq.empty() && !PendingCallReturnTargetLabel);
  indirect_new(true); assert(seq == "blr " && PendingCallReturnTargetLabel);
  indirect_new(false); assert(seq == "blr " && !PendingCallReturnTargetLabel);
  ret_new(); assert(seq.empty());
  assert((marker_new() == std::pair<unsigned,unsigned>{8,4}));
  for (uint64_t address : {0,1}) {
    using FEX::Windows::CallRetStack::FaultCalls;
    uint64_t x17 = 99; FaultCalls=FaultLogs=0;
    assert(!fault_ios(address,x17) && x17==99 && FaultCalls==0 && FaultLogs==0);
    assert(fault_nonios(address,x17) == (address==1));
    assert(x17 == (address==1 ? 1234 : 99) && FaultCalls==1);
  }
  std::cout << "PASS: exact AV handler recovery OFF parity; ON never consumes fault or rewrites x17; non-iOS unchanged\n";
  std::cout << "ON: direct marker retained at ADR+8/caller-4; no stack push/pop/guard or trust shortcut\n";
}
'''
with tempfile.TemporaryDirectory() as tmp:
    cpp_path = Path(tmp) / "probe.cpp"
    binary = Path(tmp) / "probe"
    cpp_path.write_text(cpp)
    subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-O2", str(cpp_path), "-o", str(binary)], check=True)
    env = dict(os.environ)
    env.pop("MADEIRA_CALLRET_TRUST", None)
    subprocess.run([str(binary)], env=env, check=True)
    env["MADEIRA_CALLRET_TRUST"] = "1"
    subprocess.run([str(binary), "trust-conflict"], env=env, check=True)
print("PASS: exact 2612 CALL/RET recording emitter, OFF parity, ON marker and trust suppression; anchor failure + idempotency")
