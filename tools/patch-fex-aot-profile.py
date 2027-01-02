#!/usr/bin/env python3
"""Bounded profile-guided warm hits from the existing trusted local FOZ cache.
Never compile an arbitrary hinted address or transfer executable cache data.
"""
from pathlib import Path
import sys, shutil
root=Path(sys.argv[1])
core=root/"FEXCore/Source/Interface/Core/Core.cpp"
disk=core.with_name("DiskCache.cpp")
dh=core.with_name("DiskCache.h")
module=root/"Source/Windows/ARM64EC/Module.cpp"
H=core.with_name("doge-aot-profile.h")
source=Path(__file__).with_name("fex-aot-profile.h")
data={p:p.read_text() for p in (core,disk,dh,module)}
marker="[doge-aot-profile] warm"
if marker in data[core]:
    assert H.read_bytes()==source.read_bytes()
    assert "DogeAotProfileRead" in data[module] and "ProfileAppend" in data[disk] and "DogeProfileTable" in data[dh]
    print("DOGE AOT profile already applied");sys.exit(0)
def edit(p,old,new):
    assert data[p].count(old)==1, f"{p.name}: moved anchor {old[:100]!r}"
    data[p]=data[p].replace(old,new,1)

# Module provides the actual executable's base name, not an environment-supplied
# arbitrary image name; plus the bounded checked self-process read API used by seed.
edit(module,"static fextl::string AppConfigName {};",
'''static fextl::string AppConfigName {};
#ifdef FEX_IOS_HOST
extern "C" const char* DogeAotProfileMainName() { return AppConfigName.c_str(); }
#endif''')
edit(module,'''  return NtReadVirtualMemory(NtCurrentProcess(), reinterpret_cast<const void*>(Address),
                             Out, Length, &Copied)==0 && Copied==Length;
}
#endif''',
'''  return NtReadVirtualMemory(NtCurrentProcess(), reinterpret_cast<const void*>(Address),
                             Out, Length, &Copied)==0 && Copied==Length;
}
extern "C" bool DogeAotProfileRead(uintptr_t Address, void* Out, size_t Length) {
  if (!Address || !Out || !Length || Length>4096 || Address>UINTPTR_MAX-Length) return false;
  SIZE_T Copied=0;
  return NtReadVirtualMemory(NtCurrentProcess(), reinterpret_cast<const void*>(Address),
                             Out, Length, &Copied)==0 && Copied==Length;
}
#endif''')
edit(dh,'#include "Interface/Core/JIT/Relocations.h"\n', '''#include "Interface/Core/JIT/Relocations.h"
#ifdef FEX_IOS_HOST
#include "doge-aot-profile.h"
#endif
''')
edit(dh,'''                                      std::optional<uint64_t>& GuestCodeKey);''',
'''                                      std::optional<uint64_t>& GuestCodeKey, uint64_t WarmGuestLimit=0);''')
edit(dh,'''    bool IsWritingDiskCache() const {''',
'''#ifdef FEX_IOS_HOST
    bool ProfileMain(std::string_view name) const;
    bool ProfileWantsWarm() const {
      return DogeProfileEnabled && DogeProfileTable.count &&
             !DogeProfileWarmClaimed.load(std::memory_order_relaxed);
    }
    bool ProfileClaimWarm() {
      return ProfileWantsWarm() &&
             !DogeProfileWarmClaimed.exchange(true,std::memory_order_acq_rel);
    }
    std::span<const DogeAotProfile::Record> ProfileHints() const {
      return {DogeProfileTable.records.data(),DogeProfileTable.count};
    }
#endif
    bool IsWritingDiskCache() const {''')
edit(dh,'''    std::atomic<uint64_t> MadeiraPendingBytes {};''',
'''    std::atomic<uint64_t> MadeiraPendingBytes {};
    bool DogeProfileEnabled=false;
    fextl::string DogeProfilePath;
    DogeAotProfile::Table DogeProfileTable;
    std::atomic<bool> DogeProfileWarmClaimed {false};
    std::atomic<unsigned> DogeProfileCaptureCount {0};
    void ProfileAppend(const DogeAotProfile::Record& Record);''')
edit(disk,'''#include "doge-aot-reconcile.h"''',
'''#include "doge-aot-reconcile.h"
#ifdef FEX_IOS_HOST
#include "doge-aot-profile.h"
extern "C" const char* DogeAotProfileMainName();
extern "C" bool DogeAotProfileRead(uintptr_t Address, void* Out, size_t Length);
#endif''')
edit(disk,'''    const auto RWDBBasePath = fextl::fmt::format("{}RWCacheDB_{:016x}", BasePath, ProcessBucketHash);
    OpenCacheDB(RWDBBasePath, false);''',
'''    const auto RWDBBasePath = fextl::fmt::format("{}RWCacheDB_{:016x}", BasePath, ProcessBucketHash);
    OpenCacheDB(RWDBBasePath, false);
#ifdef FEX_IOS_HOST
    auto IsOne = [](const char* s) { return s && s[0]=='1' && !s[1]; };
    const char* MainName=DogeAotProfileMainName();
    if (RWCacheDB && MainName && *MainName && IsOne(getenv("MADEIRA_DOGE_AOT_PROFILE")) &&
        !IsOne(getenv("MADEIRA_DOGE_AOT_PREPARE")) && !IsOne(getenv("MADEIRA_DOGE_AOT_WITNESS")) &&
        !IsOne(getenv("MADEIRA_DOGE_AOT_AUDIT")) && !Validation) {
      DogeProfileEnabled=true;
      // Inside the already verified local DB namespace, separated by executable.
      const auto NameHash=XXH3_64bits(MainName,strlen(MainName));
      DogeProfilePath=fextl::fmt::format("{}_profile_v1_{:016x}.data",RWDBBasePath,NameHash);
      File::File Profile(DogeProfilePath.c_str(),File::FileModes::READ|File::FileModes::WRITE);
      if (Profile.IsValid() && Profile.Lock(0)) {
        const auto n=Profile.Size();
        std::array<uint8_t,DogeAotProfile::MaxRecords*DogeAotProfile::RecordBytes> Bytes{};
        if(n>0 && uint64_t(n)<=Bytes.size() && Profile.Read(Bytes.data(),size_t(n))==n)
          DogeProfileTable.Parse({Bytes.data(),size_t(n)});
      }
      LogMan::Msg::IFmt("[doge-aot-profile] hints={} main-only=1",DogeProfileTable.count);
    }
#endif''')
edit(disk,'''uint64_t GuestRIP, std::optional<uint64_t>& GuestCodeKey) {''',
'''uint64_t GuestRIP, std::optional<uint64_t>& GuestCodeKey, uint64_t WarmGuestLimit) {''')
edit(disk,'''    uint64_t Available = RangeInfo.Base + RangeInfo.Size - GuestRIP;''',
'''    uint64_t Available = RangeInfo.Base + RangeInfo.Size - GuestRIP;
    // For optional warm lookups, never hash outside the independently checked
    // contiguous guest bytes. Normal lookup (zero) retains original behavior.
    if(WarmGuestLimit) Available=std::min(Available,WarmGuestLimit);''')
# Guard the only warm entry path before it can invoke the anonymous decoder.
edit(disk,'''    if (Region && Region->FileStartVA) {
      struct __attribute__((packed)) {
        uint64_t GuestOffset;''',
'''#ifdef FEX_IOS_HOST
    if (WarmGuestLimit && (!Region || !Region->FileStartVA || Validation ||
        WarmGuestLimit>DogeAotProfile::MaxGuestBytes)) return std::nullopt;
#endif
    if (Region && Region->FileStartVA) {
      struct __attribute__((packed)) {
        uint64_t GuestOffset;''')
edit(disk,'''    if(WarmGuestLimit) Available=std::min(Available,WarmGuestLimit);''',
'''#ifdef FEX_IOS_HOST
    if(WarmGuestLimit && !DogeAotProfile::Covered(RangeInfo,GuestRIP,WarmGuestLimit))
      return std::nullopt;
#endif
    if(WarmGuestLimit) Available=std::min(Available,WarmGuestLimit);''')
edit(disk,'''      if (Available < EntryUnderReview->GuestSize) {
        continue;
      }''',
'''      if (Available < EntryUnderReview->GuestSize) {
        continue;
      }
#ifdef FEX_IOS_HOST
      if(WarmGuestLimit && !DogeAotProfile::ExtentsFit(EntryUnderReview->GuestExtents,
                                                    EntryUnderReview->GuestSize)) continue;
#endif''')
# A one-shot warm read does not add a second copy of the blob to the RAM LRU.
edit(disk,'''    bool StoreInMemory = !FoundInLRU;''',
'''    bool StoreInMemory = !FoundInLRU && !WarmGuestLimit;''')
# Reject unusually large cached blobs before allocating a warm hit, not after.
edit(disk,'''    uint32_t EntrySizeWithoutGuestCode = Entry.Size - Entry.GuestSize;''',
'''    if(WarmGuestLimit && (Entry.GuestSize>WarmGuestLimit || Entry.Size>384*1024)) return std::nullopt;
    uint32_t EntrySizeWithoutGuestCode = Entry.Size - Entry.GuestSize;''')
# Capture only an ordinary Store with exact still-mapped immutable bytes; record
# goes with the existing writer item, after a successful local disk cache write.
edit(disk,'''  struct DiskCache::CacheStoreWorkItem final : WorkQueueThread::WorkItem {''',
'''#ifdef FEX_IOS_HOST
  bool DiskCache::ProfileMain(std::string_view name) const {
    const char* Main=DogeAotProfileMainName();
    return DogeProfileEnabled && Main && DogeAotProfile::IsMain(name,Main);
  }
  void DiskCache::ProfileAppend(const DogeAotProfile::Record& Record) {
    using namespace DogeAotProfile;
    if(!DogeProfileEnabled || !Valid(Record)) return;
    // Existing low-priority cache writer only. Never wait for competing file locks.
    File::File Profile(DogeProfilePath.c_str(),File::FileModes::READ|File::FileModes::WRITE|File::FileModes::CREATE);
    if(!Profile.IsValid() || !Profile.Lock(0)) return;
    const auto n=Profile.Size();
    std::array<uint8_t,MaxRecords*RecordBytes> Data{};
    if(n<0 || uint64_t(n)>Data.size()-RecordBytes || n%RecordBytes) return;
    if(n && Profile.Read(Data.data(),size_t(n))!=n) return;
    Table Current; Current.Parse({Data.data(),size_t(n)});
    if(!Current.Add(Record)) return;
    if(Profile.Seek(n,File::SeekOp::BEGIN)!=n) return;
    if(Profile.Write(Record.data(),Record.size())==static_cast<ssize_t>(Record.size()) && Current.count%32==1)
      LogMan::Msg::IFmt("[doge-aot-profile] saved hints={}",Current.count);
  }
#endif
  struct DiskCache::CacheStoreWorkItem final : WorkQueueThread::WorkItem {''')
edit(disk,'''    bool StoreDisk;
    CacheStoreWorkItem''',
'''    bool StoreDisk;
#ifdef FEX_IOS_HOST
    DogeAotProfile::Record ProfileRecord{};
#endif
    CacheStoreWorkItem''')
edit(disk,'''      bool DiskSuccess = !StoreDisk || DB->StoreCacheBlob(UniqueKey, LookupKey, Blob, IndexHeader, IndexBlob);

      bool KeepEntryInMemory''',
'''      bool DiskSuccess = !StoreDisk || DB->StoreCacheBlob(UniqueKey, LookupKey, Blob, IndexHeader, IndexBlob);
#ifdef FEX_IOS_HOST
      if(StoreDisk && DiskSuccess) Self->ProfileAppend(ProfileRecord);
#endif
      bool KeepEntryInMemory''')
edit(disk,'''    // WorkItem now owns the reservation, including destruction on shutdown.
    Pending.Bytes = 0;''',
'''    // Watermark protects the actual hot compile path from unbounded SHA work.
    if(ProfileMain(Region->FileInfo.Filename) && DogeProfileTable.count<MaxRecords && GuestRIP>=Region->FileStartVA &&
        reinterpret_cast<uintptr_t>(GuestCode.data())==GuestRIP &&
        !GuestCode.empty() && GuestCode.size()<=DogeAotProfile::MaxGuestBytes &&
        GuestRIP>=Region->BeginVA && GuestRIP<Region->EndVA &&
        GuestCode.size()<=Region->EndVA-GuestRIP &&
        DogeAotProfile::Covered(CTX->SyscallHandler->QueryGuestExecutableRange(Thread,GuestRIP),GuestRIP,GuestCode.size())) {
      auto Claimed=DogeProfileCaptureCount.load(std::memory_order_relaxed);
      while(Claimed<DogeAotProfile::MaxRecords && !DogeProfileCaptureCount.compare_exchange_weak(Claimed,Claimed+1,std::memory_order_relaxed)){}
      if(Claimed<DogeAotProfile::MaxRecords) {
        std::array<uint8_t,DogeAotProfile::MaxGuestBytes> Bytes;
        if(DogeAotProfileRead(GuestRIP,Bytes.data(),GuestCode.size()) &&
            std::equal(GuestCode.begin(),GuestCode.end(),Bytes.begin()))
          Work->ProfileRecord=DogeAotProfile::Make(Region->FileInfo.FileId,GuestRIP-Region->FileStartVA,
                                                 {Bytes.data(),GuestCode.size()});
      }
    }
    // WorkItem now owns the reservation, including destruction on shutdown.
    Pending.Bytes = 0;'''.replace('DogeProfileTable.count<MaxRecords','DogeProfileTable.count<DogeAotProfile::MaxRecords'))
# Actual warm path: on first main-executable compile miss under ordinary
# invalidation lock. No recursive CompileBlock, no decoder or fresh translation.
# It consumes ONLY ordinary successful FOZ lookup hits with all ranges checked.
edit(core,'''#include "doge-aot-owned-seed.h"''',
'''#include "doge-aot-owned-seed.h"
#include "doge-aot-profile.h"
#include <chrono>
extern "C" bool DogeAotProfileRead(uintptr_t Address, void* Out, size_t Length);''')
anchor='''    if (auto HostCode = Thread->LookupCache->FindBlock(Thread, GuestRIP)) {
      return HostCode;
    }
  }
#else'''
edit(core,anchor,'''    if (auto HostCode = Thread->LookupCache->FindBlock(Thread, GuestRIP)) {
      return HostCode;
    }
    // One bounded warm batch, only in the main executable, before decoder use.
    // The existing load path checks cache identity and actual guest extents.
    // A missing hit never enters CompileCode or changes the guest RIP.
    if (MaxInst!=1 && !CodeCache.IsGeneratingCache && GetGuestBase()==0 &&
        !Thread->CurrentFrame->State.flags[X86State::RFLAG_TF_RAW_LOC] && !AreMonoHacksActive() &&
        !DiskCache.IsValidating() && DiskCache.ProfileWantsWarm()) {
      auto Main=SyscallHandler->LookupExecutableFileSection(Thread,GuestRIP);
      if(Main && DiskCache.ProfileMain(Main->FileInfo.Filename) && DiskCache.ProfileClaimWarm()) {
        using namespace DogeAotProfile;
        Budget Limit;
        unsigned Tried=0;
        const auto Started=std::chrono::steady_clock::now();
        for(const auto& Hint: DiskCache.ProfileHints()) {
          if(Tried>=MaxWarmBlocks*2 || Limit.blocks>=MaxWarmBlocks ||
              std::chrono::steady_clock::now()-Started>=std::chrono::milliseconds(MaxWarmMillis)) break;
          const auto Target=Resolve(Hint,Main->FileInfo.FileId,Main->FileStartVA,Main->BeginVA,Main->EndVA);
          if(!Target || Target==GuestRIP || IosJitReverseTranslate(Target)!=Target ||
              Thread->LookupCache->FindBlock(Thread,Target)) continue;
          ++Tried;
          auto Section=SyscallHandler->LookupExecutableFileSection(Thread,Target);
          if(!Section || Section->FileInfo.FileId!=Main->FileInfo.FileId ||
             Section->FileStartVA!=Main->FileStartVA || !DiskCache.ProfileMain(Section->FileInfo.Filename) ||
             Resolve(Hint,Section->FileInfo.FileId,Section->FileStartVA,Section->BeginVA,Section->EndVA)!=Target ||
             !Covered(SyscallHandler->QueryGuestExecutableRange(Thread,Target),Target,Bytes(Hint))) continue;
          std::array<uint8_t,MaxGuestBytes> Live;
          if(!DogeAotProfileRead(Target,Live.data(),Bytes(Hint)) || !Matches(Hint,{Live.data(),Bytes(Hint)})) continue;
          std::optional<uint64_t> Key;
          auto Warm=DiskCache.Lookup(Thread,Section,Target,Key,Bytes(Hint));
          if(!Warm || !Limit.Fits(Warm->HostCode.size()) || Warm->GuestPages.empty() ||
              Warm->GuestPages.size()>16 || Warm->EntryPointRIPs.size()!=Warm->EntryPointHostOffsets.size() ||
              Warm->EntryPointRIPs.empty() || Warm->EntryPointRIPs.size()>128) continue;
          bool Valid=true, Found=false;
          for(const auto Page:Warm->GuestPages) {
            if(Page<Main->BeginVA || Page>=Main->EndVA || Main->EndVA-Page<FEXCore::Utils::FEX_PAGE_SIZE ||
               !Covered(SyscallHandler->QueryGuestExecutableRange(Thread,Page),Page,FEXCore::Utils::FEX_PAGE_SIZE))
              {Valid=false;break;}
          }
          for(size_t i=0;Valid && i<Warm->EntryPointRIPs.size();++i) {
            const auto RIP=Warm->EntryPointRIPs[i];
            auto Mapping=SyscallHandler->LookupExecutableFileSection(Thread,RIP);
            if(RIP<Main->BeginVA || RIP>=Main->EndVA || IosJitReverseTranslate(RIP)!=RIP ||
                !Mapping || Mapping->FileStartVA!=Main->FileStartVA || Mapping->FileInfo.FileId!=Main->FileInfo.FileId ||
                !Covered(SyscallHandler->QueryGuestExecutableRange(Thread,RIP),RIP,1) ||
                !EntryFits({reinterpret_cast<const uint8_t*>(Warm->HostCode.data()),Warm->HostCode.size()},
                           Warm->EntryPointHostOffsets[i]) || Thread->LookupCache->FindBlock(Thread,RIP)) Valid=false;
            if(RIP==Target) Found=true;
          }
          if(!Valid || !Found) continue;
          // Count even a failed allocation toward the memory/block budget.
          if(!Limit.Consume(Warm->HostCode.size())) break;
          auto Loaded=Thread->CPUBackend->LoadCachedCode(Warm->HostCode);
          if(!Loaded.BlockBegin) break;
          for(const auto Page:Warm->GuestPages)
            if(Thread->LookupCache->AddBlockExecutableRange(Thread,Warm->EntryPointRIPs,Page,FEXCore::Utils::FEX_PAGE_SIZE))
              SyscallHandler->MarkGuestExecutableRange(Thread,Page,FEXCore::Utils::FEX_PAGE_SIZE);
          uintptr_t Host=0;
          for(size_t i=0;i<Warm->EntryPointRIPs.size();++i) {
            auto* Addr=Loaded.BlockBegin+Warm->EntryPointHostOffsets[i];
            Thread->LookupCache->AddBlockMapping(Thread,Warm->EntryPointRIPs[i],Warm->GuestPages,Addr);
            if(Warm->EntryPointRIPs[i]==Target) Host=reinterpret_cast<uintptr_t>(Addr);
          }
          if(Host && Thread->LookupCache->FindBlock(Thread,Target)==Host)
            LogMan::Msg::IFmt("[doge-aot-profile] warm hit rva={:#x} published=1",RVA(Hint));
        }
        LogMan::Msg::IFmt("[doge-aot-profile] warm attempted={} reserved-blocks={} bytes={} elapsed-ms={}",
                         Tried,Limit.blocks,Limit.bytes,
                         std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-Started).count());
      }
    }
  }
#else''')
for p,t in data.items():p.write_text(t)
shutil.copyfile(source,H)
print("DOGE AOT profile applied")
