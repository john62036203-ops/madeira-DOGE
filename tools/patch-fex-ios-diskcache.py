#!/usr/bin/env python3
"""FEX-2612 only: opt-in Madeira disk-cache bridge.

The existing upstream FOZ cache is reused. On iOS cached code needs the same
RX/RW alias and coordinated instruction-cache flush as freshly emitted code.
Do not enter the disk cache during nested/unpublished compilation. Keep the
cache private to this executable build and conservative (file-backed code,
no mapped files or memory LRU, no stale-dir deletion).
"""
from pathlib import Path
import sys

MARK = "madeira-doge: FEX disk cache v1"
root = Path(sys.argv[1])
files = {}

def edit(relative, old, new):
    p = root / relative
    text = files.get(p, p.read_text())
    if text.count(old) != 1:
        raise SystemExit(f"{relative}: expected one anchor, found {text.count(old)}")
    files[p] = text.replace(old, new, 1)

module = "Source/Windows/ARM64EC/Module.cpp"
if MARK in (root / module).read_text():
    if all(MARK in (root / p).read_text() for p in [
        "FEXCore/Source/Interface/Core/Core.cpp", "FEXCore/Source/Interface/Core/JIT/JIT.cpp"]) and \
       "MadeiraPendingBytes" in (root / "FEXCore/Source/Interface/Core/DiskCache.h").read_text() and \
       "PendingLimit" in (root / "FEXCore/Source/Interface/Core/DiskCache.cpp").read_text():
        print("already applied")
        sys.exit(0)
    raise SystemExit("partial disk-cache overlay; use clean source")

edit(module, "  FEX::Windows::Logging::Init();\n",
'''  FEX::Windows::Logging::Init();
#ifdef FEX_IOS_HOST
  // madeira-doge: FEX disk cache v1. Only this exact opt-in activates
  // the experimental FOZ cache; normal FEX-2612 behaviour is unchanged.
  {
    const char* Enable = getenv("MADEIRA_FEX_DISKCACHE");
    const char* AppData = getenv("LOCALAPPDATA");
    const bool Requested = Enable && Enable[0] == '1' && !Enable[1];
    const bool Enabled = Requested && AppData && *AppData;
    FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHE, Enabled ? "1" : "0");
    if (Enabled) {
      // Include this exact build plus Madeira/FEX environment settings in
      // the cache namespace. Some iOS-only codegen flags do not participate
      // in upstream's serialized config. Never reuse a prior build's code.
      uint64_t Namespace = 14695981039346656037ull;
      auto Hash = [&Namespace](const char* Str) {
        for (; *Str; ++Str) {
          Namespace ^= static_cast<unsigned char>(*Str);
          Namespace *= 1099511628211ull;
        }
        Namespace ^= 0xff;
        Namespace *= 1099511628211ull;
      };
      Hash(__DATE__ " " __TIME__);
      for (const char* const* Env = _environ; Env && *Env; ++Env) {
        const std::string_view Value {*Env};
        if (Value.starts_with("MADEIRA_FEX_") || Value.starts_with("MADEIRA_CALLRET_") ||
            Value.starts_with("FEX_") || Value.starts_with("MADEIRA_ARM64EC_") ||
            Value.starts_with("MADEIRA_IR") || Value.starts_with("MADEIRA_NO_DFE=") ||
            Value.starts_with("MADEIRA_LAUNCHER_FULL_SMC=") || Value.starts_with("MADEIRA_WINEMONO_BRIDGE=") ||
            Value.starts_with("MADEIRA_MONO_BP_UNLOCKED_MISS=") || Value.starts_with("MADEIRA_WOW_RWX_PLAIN=") ||
            Value.starts_with("MADEIRA_X64_QPC_FASTPATH=")) {
          Hash(*Env);
        }
      }
      // LocalAppData is inside the Wine prefix. Don't allow arbitrary DB
      // paths or external prebuilt databases for this initial prototype.
      const auto CachePath = fextl::fmt::format("{}/MadeiraDOGE-FEXDiskCache-v1-{:016x}/", AppData, Namespace);
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHEPATH, std::string_view {CachePath});
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHERODBNAMES, "");
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHEFILEMAPPING, "0");
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHEANONCACHING, "0");
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHERELOCATIONFILTER, "1");
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHEMEMORYSIZE, "0");
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHEMAXFILESIZE, "268435456");
      FEXCore::Config::Set(FEXCore::Config::CONFIG_DISKCACHEPRUNESTALEENTRIES, "0");
      LogMan::Msg::IFmt("[fex-diskcache] requested, file-backed only, 256 MiB per DB, namespace={:016x}", Namespace);
    } else if (Requested) {
      LogMan::Msg::IFmt("[fex-diskcache] LOCALAPPDATA unavailable; disabled, normal JIT");
    }
  }
#endif
''')

core = "FEXCore/Source/Interface/Core/Core.cpp"
edit(core,
'''    Hit = DiskCache.Lookup(Thread, Region, GuestRIP, DiskCacheGuestCodeKey);
    if (Hit && !DiskCache.IsValidating()) {''',
'''#ifdef FEX_IOS_HOST
    // madeira-doge: FEX disk cache v1. Fault-delivery nested compilation
    // must not take cache/lookup locks or publish blocks. No anonymous code.
    if (!IosUnpublished && Region && Region->FileStartVA) {
      Hit = DiskCache.Lookup(Thread, Region, GuestRIP, DiskCacheGuestCodeKey);
    }
#else
    Hit = DiskCache.Lookup(Thread, Region, GuestRIP, DiskCacheGuestCodeKey);
#endif
    if (Hit && !DiskCache.IsValidating()) {''')
edit(core,
'''        FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedDiskCacheHitCount, 1);
        Thread->FrontendDecoder->DelayedDisownBuffer();''',
'''        FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedDiskCacheHitCount, 1);
#ifdef FEX_IOS_HOST
        static std::atomic<uint64_t> DiskHits {0};
        const auto Count = DiskHits.fetch_add(1, std::memory_order_relaxed) + 1;
        if (Count == 1 || Count % 1000 == 0) {
          LogMan::Msg::IFmt("[fex-diskcache] reused {} translated blocks", Count);
        }
#endif
        Thread->FrontendDecoder->DelayedDisownBuffer();''')
# Keep the existing telemetry accurate: a disk hit is not a real compile.
edit(core,
'''  // iOS-Madeira: cache miss reached — count as true compile.
  __sync_add_and_fetch(&g_cb_real_compiles, 1);

  Thread->FrontendDecoder->SetupDecodeInstructionsAtEntry''',
'''  Thread->FrontendDecoder->SetupDecodeInstructionsAtEntry''')
edit(core,
'''  // Accumulate a JIT count now, as even if another thread raced us, it should count as a compile.
  FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedJITCount, 1);''',
'''  // iOS-Madeira: both lookup layers missed — count as true compile.
  __sync_add_and_fetch(&g_cb_real_compiles, 1);
  // Accumulate a JIT count now, as even if another thread raced us, it should count as a compile.
  FEXCORE_PROFILE_INSTANT_INCREMENT(Thread, AccumulatedJITCount, 1);''')

jit = "FEXCore/Source/Interface/Core/JIT/JIT.cpp"
edit(jit,
     """CPUBackend::CompiledCode Arm64JITCore::LoadCachedCode(std::span<const uint8_t> HostBytes) {
  // we stored it aligned, better still be?""",
     """CPUBackend::CompiledCode Arm64JITCore::LoadCachedCode(std::span<const uint8_t> HostBytes) {
#ifdef FEX_IOS_HOST
  // Bound malformed/oversized records before reserving JIT pool space.
  if (HostBytes.empty() || HostBytes.size() > 1024 * 1024 || HostBytes.size() % 16 != 0) {
    return {};
  }
#endif
  // we stored it aligned, better still be?""")
edit(jit,
'''  uint8_t* Dest = AllocatedInfo.BufferAllocationOffset;
  memcpy(Dest, HostBytes.data(), HostBytes.size());
  ClearICache(Dest, HostBytes.size());''',
'''  uint8_t* Dest = AllocatedInfo.BufferAllocationOffset;
#ifdef FEX_IOS_HOST
  // madeira-doge: FEX disk cache v1. Use the established JIT pool's
  // writable alias, never write to the executable view; flush like EmitJITCode.
  if (!Dest || FEXCore::DualMap::WriteOffset == 0) {
    return {};
  }
  memcpy(Dest + FEXCore::DualMap::WriteOffset, HostBytes.data(), HostBytes.size());
  if (NtFlushInstructionCache(reinterpret_cast<void*>(~0ull), Dest, HostBytes.size()) != 0) {
    return {};
  }
#else
  memcpy(Dest, HostBytes.data(), HostBytes.size());
  ClearICache(Dest, HostBytes.size());
#endif''')

# A full cache or slow writer must not retain unbounded translated blocks in
# the phone's memory. Drop cache writes rather than stalling the game.
disk_h = "FEXCore/Source/Interface/Core/DiskCache.h"
edit(disk_h,
'''    // the Writer holds references to all this stuff above and needs to be last''',
'''#ifdef FEX_IOS_HOST
    // Bound the memory owned by queued cache writes independently of the LRU.
    std::atomic<uint64_t> MadeiraPendingBytes {};
#endif
    // the Writer holds references to all this stuff above and needs to be last''')

disk = "FEXCore/Source/Interface/Core/DiskCache.cpp"
edit(disk,
'''    WritingDiskCache = (bool)RWCacheDB;
    ReadingDiskCache = !ROCacheDBs.empty() || RWCacheDB != nullptr;

    if (IsWritingDiskCache()) {''',
'''    WritingDiskCache = (bool)RWCacheDB;
    ReadingDiskCache = !ROCacheDBs.empty() || RWCacheDB != nullptr;
#ifdef FEX_IOS_HOST
    LogMan::Msg::IFmt("[fex-diskcache] database read={} write={}", ReadingDiskCache, WritingDiskCache);
#endif

    if (IsWritingDiskCache()) {''')
edit(disk,
'''      , StoreDisk(StoreDisk) {}
    void Run() override {''',
'''      , StoreDisk(StoreDisk) {}
#ifdef FEX_IOS_HOST
    ~CacheStoreWorkItem() override {
      Self->MadeiraPendingBytes.fetch_sub(Blob.size(), std::memory_order_relaxed);
    }
#endif
    void Run() override {''')
edit(disk,
'''    if (!DecodedBlockInfo) {
      return false;
    }
    // check for any reloc targets''',
'''    if (!DecodedBlockInfo) {
      return false;
    }
#ifdef FEX_IOS_HOST
    if (RWCacheDB->Full() || !Region || !Region->FileStartVA ||
        CTX->SyscallHandler->QueryGuestExecutableRange(Thread, GuestRIP).Writable) {
      return false;
    }
#endif
    // check for any reloc targets''')
edit(disk,
'''    const size_t TotalSize = GuestCodeOffset + GuestCode.size();

    // we'll copy everything into here''',
'''    const size_t TotalSize = GuestCodeOffset + GuestCode.size();
#ifdef FEX_IOS_HOST
    constexpr uint64_t PendingLimit = 8 * 1024 * 1024;
    if (TotalSize > 1024 * 1024 ||
        MadeiraPendingBytes.fetch_add(TotalSize, std::memory_order_relaxed) > PendingLimit - TotalSize) {
      if (TotalSize <= 1024 * 1024) {
        MadeiraPendingBytes.fetch_sub(TotalSize, std::memory_order_relaxed);
      }
      return false;
    }
    struct PendingGuard {
      std::atomic<uint64_t>& Counter;
      size_t Bytes;
      ~PendingGuard() { Counter.fetch_sub(Bytes, std::memory_order_relaxed); }
    } Pending {MadeiraPendingBytes, TotalSize};
#endif

    // we'll copy everything into here''')
edit(disk,
'''    Writer->QueueWork(fextl::make_unique<CacheStoreWorkItem>(this, RWCacheDB.get(), Key, LookupKey, std::span(BlobData, TotalSize),
                                                             std::move(IndexBlob), StoreDisk));''',
'''    auto Work = fextl::make_unique<CacheStoreWorkItem>(this, RWCacheDB.get(), Key, LookupKey, std::span(BlobData, TotalSize),
                                                     std::move(IndexBlob), StoreDisk);
#ifdef FEX_IOS_HOST
    // WorkItem now owns the reservation, including destruction on shutdown.
    Pending.Bytes = 0;
#endif
    Writer->QueueWork(std::move(Work));''')

for p, text in files.items():
    p.write_text(text)
print("applied FEX-2612 iOS disk-cache overlay")
