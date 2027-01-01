#!/usr/bin/env python3
"""Scoped ahead-of-use compilation of one owned synthetic PE function.
No external native-cache import; use the existing Context, JIT and FOZ path.
"""
from pathlib import Path
import shutil
import sys
root = Path(sys.argv[1])
core = root / "FEXCore/Source/Interface/Core/Core.cpp"
header = core.with_name("doge-aot-owned-seed.h")
module = root / "Source/Windows/ARM64EC/Module.cpp"
source_header = Path(__file__).with_name("fex-aot-owned-seed.h")
text = core.read_text()
marker = '[doge-aot-seed] prepared'
if marker in text:
    assert header.read_bytes() == source_header.read_bytes(), "stale owned seed header"
    assert "DogeAotReadOwnText" in module.read_text(), "missing owned-seed checked read"
    print("DOGE AOT owned seed already applied")
    sys.exit(0)

def replace_once(old,new):
    global text
    assert text.count(old)==1, f"owned seed: moved anchor {old[:80]!r}"
    text=text.replace(old,new,1)

replace_once('#include "doge-aot-device-audit.h"\n',
'''#include "doge-aot-device-audit.h"
#include "doge-aot-owned-seed.h"
#include <atomic>
#include <limits>
extern "C" bool DogeAotReadOwnText(uintptr_t Address, void* Out, size_t Length);
''')
# The hook runs BEFORE the original frame has taken emission/invalidation locks or
# touched its decoder, which is the same safe lifecycle already tested on host.
start=text.index("uintptr_t ContextImpl::CompileBlock(")
at=text.index("  auto Thread = Frame->Thread;\n",start)+len("  auto Thread = Frame->Thread;\n")
hook = r'''
#ifdef FEX_IOS_HOST
  // All atomics are constant-initialized, no dynamic TLS or loader work.
  // Mode 1=disabled, 2=owned preparation, 3=owned normal-cache witness.
  static std::atomic<unsigned> DogeSeedMode {0};
  static std::atomic<bool> DogeSeedAttempted {false};
  static std::atomic<bool> DogeSeedWitnessed {false};
  static std::atomic<uintptr_t> DogeSeedFrame {0};
  static std::atomic<uint64_t> DogeSeedRIP {0};
  auto DogeMode = DogeSeedMode.load(std::memory_order_acquire);
  if (!DogeMode) {
    auto IsOne = [](const char* s) { return s && s[0]=='1' && !s[1]; };
    const bool Prepare=IsOne(getenv("MADEIRA_DOGE_AOT_PREPARE"));
    const bool Witness=IsOne(getenv("MADEIRA_DOGE_AOT_WITNESS"));
    const bool Enabled=IsOne(getenv("MADEIRA_FEX_DISKCACHE")) &&
                      !IsOne(getenv("MADEIRA_DOGE_AOT_AUDIT")) &&
                      Prepare != Witness;
    unsigned Requested=Enabled ? (Prepare ? 2u : 3u) : 1u;
    unsigned Expected=0;
    DogeSeedMode.compare_exchange_strong(Expected, Requested, std::memory_order_acq_rel);
    DogeMode=DogeSeedMode.load(std::memory_order_acquire);
  }
  // Call only while holding the normal shared code-invalidation lock.
  // File ID includes name/time/size: also verify the live immutable text SHA.
  auto DogeCheckedSeed = [&](uint64_t RIP)->uint64_t {
    auto Image = SyscallHandler->LookupExecutableFileSection(Thread, RIP);
    if (!Image || !DogeAotSeed::ImageBounds(Image->FileInfo.FileId, Image->FileInfo.Filename,
                                           Image->FileStartVA, Image->BeginVA, Image->EndVA)) return 0;
    const auto Base=Image->FileStartVA;
    const auto Seed=Base+DogeAotSeed::SeedRVA;
    if (IosJitReverseTranslate(Seed)!=Seed ||
        !DogeAotSeed::ImmutableText(Base,[&](uint64_t p) {
          return SyscallHandler->QueryGuestExecutableRange(Thread,p);
        })) return 0;
    const auto TextGuest=Base+DogeAotSeed::TextRVA;
    const auto GuestBase=GetGuestBase();
    if (GuestBase>std::numeric_limits<uint64_t>::max()-TextGuest-DogeAotSeed::TextSize) return 0;
    std::array<uint8_t,DogeAotSeed::TextSize> Bytes;
    if (!DogeAotReadOwnText(GuestBase+TextGuest,Bytes.data(),Bytes.size()) ||
        !DogeAotSeed::ExactText(Bytes)) return 0;
    return Seed;
  };
  if (DogeMode==2 && MaxInst!=1 && !CodeCache.IsGeneratingCache &&
      !DogeSeedAttempted.load(std::memory_order_relaxed) &&
      !FEXCore::Utils::WritePriorityMutex::IosEmissionLocksHeldBySelf()) {
    // Cheap check first: never run SHA or take a second lock on unrelated images.
    uint64_t Seed=0;
    {
      std::shared_lock SeedLock {CodeInvalidationMutex};
      auto Image = SyscallHandler->LookupExecutableFileSection(Thread,GuestRIP);
      if (Image && Image->FileInfo.FileId==DogeAotSeed::FileId &&
          Image->FileInfo.Filename.ends_with("doge-cpu-probe.exe") &&
          !DogeSeedAttempted.exchange(true,std::memory_order_acq_rel)) {
        Seed=DogeCheckedSeed(GuestRIP);
        if (Seed==GuestRIP || (Seed && Thread->LookupCache->FindBlock(Thread,Seed))) Seed=0;
        if (!Seed) LogMan::Msg::IFmt("[doge-aot-seed] declined: identity, range or existing translation");
      }
    }
    if (Seed) {
      DogeSeedRIP.store(Seed,std::memory_order_relaxed);
      DogeSeedFrame.store(reinterpret_cast<uintptr_t>(Frame),std::memory_order_release);
      const auto OriginalRIP=Frame->State.rip;
      // Same live initialized context, ordinary JIT/FOZ, no executable input.
      // The nested path rechecks identity under its own normal lock before decoding.
      const auto Prepared=CompileBlock(Frame,Seed,MaxInst);
      DogeSeedFrame.store(0,std::memory_order_release);
      DogeSeedRIP.store(0,std::memory_order_relaxed);
      bool Published=false;
      if (Frame->State.rip==OriginalRIP && Prepared) {
        std::shared_lock SeedLock {CodeInvalidationMutex};
        if (DogeCheckedSeed(Seed)==Seed)
          Published=Thread->LookupCache->FindBlock(Thread,Seed)==Prepared;
      }
      // A PE alias redirection is never expected for this exact x64 fixture.
      // The speculative call must not redirect the real guest dispatch.
      if (Frame->State.rip!=OriginalRIP) Frame->State.rip=OriginalRIP;
      LogMan::Msg::IFmt("[doge-aot-seed] prepared rva={:#x} published={} ordinary-context=1",
                       DogeAotSeed::SeedRVA,Published);
    }
  }
#endif
'''
text=text[:at]+hook+text[at:]
# The seed was verified before dropping the outer lock. Verify it again under
# the ordinary nested lock, before the decoder sees any bytes. Do not alter
# the normal unpublished asynchronous delivery path.
anchor='''    // Is the code in the cache?
    // The backends only check L1 and L2, not L3
    if (auto HostCode = Thread->LookupCache->FindBlock(Thread, GuestRIP)) {'''
assert text.count(anchor)==1
replace_once(anchor,'''    if (DogeMode==2 && DogeSeedFrame.load(std::memory_order_acquire)==reinterpret_cast<uintptr_t>(Frame) &&
        DogeSeedRIP.load(std::memory_order_relaxed)==GuestRIP && DogeCheckedSeed(GuestRIP)!=GuestRIP) {
      LogMan::Msg::IFmt("[doge-aot-seed] declined: mapping changed before compile");
      return 0;
    }
'''+ anchor)
# Witness only a normal successfully relocated and published existing FOZ hit.
replace_once('''        FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedDiskCacheHitCount, 1);''',
'''#ifdef FEX_IOS_HOST
        if (DogeMode==3 && !IosUnpublished && MaxInst!=1 && Region &&
            GuestRIP>=Region->FileStartVA &&
            GuestRIP-Region->FileStartVA==DogeAotSeed::SeedRVA &&
            !DogeSeedWitnessed.load(std::memory_order_relaxed) &&
            DogeCheckedSeed(GuestRIP)==GuestRIP &&
            !DogeSeedWitnessed.exchange(true,std::memory_order_acq_rel)) {
          LogMan::Msg::IFmt("[doge-aot-seed] persistent cache hit rva={:#x} published=1",
                           DogeAotSeed::SeedRVA);
        }
#endif
        FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedDiskCacheHitCount, 1);''')
# Log a real fresh translation of that seed only after the ordinary publication
# code, identifying whether it was the speculative pass or the guest's demand.
anchor = '''  // Clear any relocations that might have been generated
  if (!CodeCache.IsGeneratingCache) {'''
replace_once(anchor,'''#ifdef FEX_IOS_HOST
  if (DogeMode==2 && Region && GuestRIP>=Region->FileStartVA &&
      GuestRIP-Region->FileStartVA==DogeAotSeed::SeedRVA &&
      Region->FileInfo.FileId==DogeAotSeed::FileId) {
    LogMan::Msg::IFmt("[doge-aot-seed] fresh translation rva={:#x} speculative={}",
      DogeAotSeed::SeedRVA,
      DogeSeedFrame.load(std::memory_order_acquire)==reinterpret_cast<uintptr_t>(Frame) &&
      DogeSeedRIP.load(std::memory_order_relaxed)==GuestRIP);
  }
#endif
'''+anchor)
# The native module already owns Windows APIs. Read our own mapped image into
# ordinary data with a bounded, checked copy; an inaccessible page declines.
ms=module.read_text()
ma="namespace Exception {\nclass ECSyscallHandler;\n}"
assert ms.count(ma)==1, "owned seed: moved module anchor"
ms=ms.replace(ma,ma+"""
#ifdef FEX_IOS_HOST
// Wine winternl API; this llvm-mingw SDK omits the declaration.
extern "C" NTSYSAPI NTSTATUS WINAPI NtReadVirtualMemory(HANDLE,const void*,void*,SIZE_T,SIZE_T*);
extern "C" bool DogeAotReadOwnText(uintptr_t Address, void* Out, size_t Length) {
  if (!Address || !Out || Length!=0x4736) return false;
  SIZE_T Copied=0;
  return NtReadVirtualMemory(NtCurrentProcess(), reinterpret_cast<const void*>(Address),
                             Out, Length, &Copied)==0 && Copied==Length;
}
#endif
""",1)
shutil.copyfile(source_header,header)
module.write_text(ms)
core.write_text(text)
print("DOGE AOT owned seed applied")
