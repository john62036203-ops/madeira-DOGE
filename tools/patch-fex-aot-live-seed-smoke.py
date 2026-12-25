#!/usr/bin/env python3
"""Developer-only host same-context seed compilation for a self-built PE."""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"FEXCore/Source/Interface/Core/Core.cpp"
s=p.read_text()
s=s.replace("// SPDX-License-Identifier: MIT\n","// SPDX-License-Identifier: MIT\n#include <cstdlib>\n#include <atomic>\n#include <cstdint>\n",1)
old='  // Invalidate might take a unique lock on this, to guarantee that during invalidation no code gets compiled'
# Also appears in CompileSingleStep; only touch the first CompileBlock site.
assert s.count(old)==2, s.count(old)
at=s.index(old,s.index("uintptr_t ContextImpl::CompileBlock("))
s=s[:at]+'''#if defined(_WIN32) && defined(_M_ARM64EC) && !defined(FEX_IOS_HOST)
  // Disposable host experiment only. Seed comes from the CI-owned PE's
  // export table. Do not enable for any app/device/external seed list.
  // Outer compilation has not acquired its invalidation lock or touched
  // its working decoder yet. Nested CompileBlock uses the real existing
  // thread/context and the normal lock/allocator/publication lifecycle.
  static std::atomic<bool> Attempted {false};
  static std::atomic<uint64_t> LiveSeedTarget {0};
  if (!Attempted.load(std::memory_order_relaxed)) {
    const char* SeedText = getenv("FEX_MADEIRA_TEST_PREWARM_RVA");
    if (SeedText && *SeedText) {
      auto Image = SyscallHandler->LookupExecutableFileSection(Thread, GuestRIP);
      if (Image && Image->FileInfo.Filename.ends_with("sample.exe")) {
        char* End = nullptr;
        const uint64_t RVA = strtoull(SeedText, &End, 16);
        const auto Base = Image->FileStartVA;
        if (End && *End == 0 && RVA && Base <= UINT64_MAX - RVA &&
            Base + RVA >= Image->BeginVA && Base + RVA < Image->EndVA &&
            Base + RVA != GuestRIP && !Attempted.exchange(true)) {
          const uint64_t Seed = Base + RVA;
          bool Eligible = false;
          {
            auto SeedLock = GuardSignalDeferringSection<std::shared_lock>(CodeInvalidationMutex, Thread);
            const auto Range = SyscallHandler->QueryGuestExecutableRange(Thread, Seed);
            Eligible = !Range.Writable && Range.Size && Seed >= Range.Base &&
                       Seed - Range.Base < Range.Size &&
                       !Thread->LookupCache->FindBlock(Thread, Seed) &&
                       CheckIfBlockIsCacheable(*Thread, Seed, MaxInst);
          }
          if (Eligible) {
            LiveSeedTarget.store(Seed, std::memory_order_relaxed);
            const auto Host = CompileBlock(Frame, Seed, MaxInst);
            if (Host) {
              LogMan::Msg::IFmt("AOT live seed compiled on existing context: rva={:#x} guest={:#x} host={:#x}", RVA, Seed, Host);
            }
          } else {
            LogMan::Msg::IFmt("AOT live seed declined: rva={:#x}", RVA);
          }
        }
      }
    }
  }
#endif

'''+s[at:]
# Exact seed identity is tagged before nested CompileBlock, so these
# distinguish actual FOZ lookup success from fresh translation.
old = "        FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedDiskCacheHitCount, 1);"
assert s.count(old)==1
s=s.replace(old, old+"""
#if defined(_WIN32) && defined(_M_ARM64EC) && !defined(FEX_IOS_HOST)
        if (GuestRIP == LiveSeedTarget.load(std::memory_order_relaxed)) {
          LogMan::Msg::IFmt("AOT live seed FOZ hit: guest={:#x}", GuestRIP);
        }
#endif""", 1)
old = "  auto [CompiledCode, DebugData, StartAddr, Length, NeedsAddGuestCodeRanges] = CompileCode(Thread, GuestRIP, MaxInst);"
assert s.count(old)==1
s=s.replace(old, """
#if defined(_WIN32) && defined(_M_ARM64EC) && !defined(FEX_IOS_HOST)
  if (GuestRIP == LiveSeedTarget.load(std::memory_order_relaxed)) {
    LogMan::Msg::IFmt("AOT live seed fresh compile: guest={:#x}", GuestRIP);
  }
#endif
"""+old,1)
p.write_text(s)
print("live seed smoke hook applied to pinned host Core.cpp")
