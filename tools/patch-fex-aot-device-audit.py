#!/usr/bin/env python3
"""Actual iOS runtime opt-in, diagnostic for the owned CPU probe only."""
from pathlib import Path
import sys

MARKER = '[doge-aot-audit] relocated parity'
TOOLS = Path(__file__).resolve().parent
root = Path(sys.argv[1])
p = root / "FEXCore/Source/Interface/Core/Core.cpp"
h = p.with_name("doge-aot-device-audit.h")
s = p.read_text()
header = (TOOLS / "fex-aot-device-audit.h").read_text()
def once(old, new):
    global s
    if s.count(old) != 1:
        raise ValueError("unexpected anchor: "+old)
    s = s.replace(old, new, 1)
if MARKER in s:
    if (s.count(MARKER) != 1 or s.count("[doge-aot-audit] detail ticket=") != 1 or
        s.count("[doge-aot-audit] page-detail ticket=") != 1 or not h.exists() or h.read_text()!=header):
        raise ValueError("inconsistent audit patch")
    print("AOT device audit already applied")
    sys.exit(0)
if 'if (!IosUnpublished && Region && Region->FileStartVA)' not in s:
    raise ValueError("required Madeira disk-cache guard missing")
once('#include <new>\n', '''#include <new>
#ifdef FEX_IOS_HOST
#include "doge-aot-device-audit.h"
#include <cstdlib>
#endif
''')
once('  std::optional<uint64_t> DiskCacheGuestCodeKey;\n', '''  std::optional<uint64_t> DiskCacheGuestCodeKey;
  unsigned DogeAuditTicket = 0;
''')
once('    if (Hit && !DiskCache.IsValidating()) {', '''#ifdef FEX_IOS_HOST
    // Audit ONLY an actual relocated FOZ hit for the self-owned CPU fixture.
    // The ordinary code path compiles the live block instead of loading it.
    // No extra nested compilation, native input, publication or cache namespace.
    if (!IosUnpublished && Hit && Region && Region->FileStartVA && MaxInst != 1 &&
        !CodeCache.IsGeneratingCache && Region->FileInfo.Filename.ends_with("doge-cpu-probe.exe")) {
      const char* Opt = getenv("MADEIRA_DOGE_AOT_AUDIT");
      if (Opt && Opt[0] == '1' && Opt[1] == 0) {
        const auto Range = SyscallHandler->QueryGuestExecutableRange(Thread, GuestRIP);
        if (!Range.Writable && Range.Size && GuestRIP >= Range.Base && GuestRIP - Range.Base < Range.Size) {
          static std::atomic<unsigned> Claimed {0};
          auto n = Claimed.load(std::memory_order_relaxed);
          while (n < 128 && !Claimed.compare_exchange_weak(n, n + 1, std::memory_order_relaxed)) {}
          if (n < 128) DogeAuditTicket = n + 1;
        }
      }
    }
#endif
    if (Hit && !DiskCache.IsValidating() && !DogeAuditTicket) {''')
once('  // Disk Cache\n  if (!CodeCache.IsGeneratingCache) {', '''#ifdef FEX_IOS_HOST
  if (DogeAuditTicket && Hit && Region && !IosUnpublished) {
    // CodePages has just been built from this real decoded block in the
    // ordinary compile path; the invalidation lock is still held.
    const auto Result = DogeAotAudit::Compare(*Hit, CompiledCode, CodePages);
    const auto FeatureHash = HostFeatures.HashForCaching();
    // Encode only the four defined process codegen fields from pinned HostFeatures.h.
    // The reserved bitfield and C++ object representation are not identity data.
    const auto ProcessFeatures = FeatureHash.ProcessFeaturesHash;
    const uint32_t ProcessFeatureBits =
      static_cast<uint32_t>(ProcessFeatures.HostType) |
      (static_cast<uint32_t>(ProcessFeatures.Is64BitMode) << 2) |
      (static_cast<uint32_t>(ProcessFeatures.SupportsSVE128) << 3) |
      (static_cast<uint32_t>(ProcessFeatures.SupportsSVE256) << 4);
    LogMan::Msg::IFmt("[doge-aot-audit] relocated parity ticket={} result={} file={:016x} rva={:#x} hostfeatures={:016x} processfeatures={:016x} cached={} live={} entries={} pages={}",
                      DogeAuditTicket, DogeAotAudit::Name(Result), Region->FileInfo.FileId,
                      GuestRIP - Region->FileStartVA, FeatureHash.HostFeaturesHash,
                      ProcessFeatureBits, Hit->HostCode.size(), CompiledCode.Size,
                      Hit->EntryPointRIPs.size(), Hit->GuestPages.size());
    // Explain byte/page mismatches without changing the original comparison
    // or recording executable bytes. Only the self-owned probe can get here.
    if (Result == DogeAotAudit::Result::Bytes || Result == DogeAotAudit::Result::Pages) {
      using namespace DogeAotAudit;
      std::array<RelocRange, 256> Ranges {};
      size_t Count = 0;
      bool Complete = DebugData && DebugData->Relocations;
      if (Complete) {
        for (const auto& R : *DebugData->Relocations) {
          if (Count == Ranges.size()) { Complete = false; break; }
          size_t Width = 0;
          RelocKind Kind = RelocKind::Literal;
          switch (R.Header.Type) {
            case FEXCore::CPU::RelocationTypes::RELOC_NAMED_SYMBOL_LITERAL:
            case FEXCore::CPU::RelocationTypes::RELOC_GUEST_RIP_LITERAL:
            case FEXCore::CPU::RelocationTypes::RELOC_GUEST_PATCHABLE_RIP_LITERAL:
              Width = 8; break;
            case FEXCore::CPU::RelocationTypes::RELOC_NAMED_THUNK_MOVE:
            case FEXCore::CPU::RelocationTypes::RELOC_GUEST_RIP_MOVE:
            case FEXCore::CPU::RelocationTypes::RELOC_GUEST_PATCHABLE_DATA_MOVE:
            case FEXCore::CPU::RelocationTypes::RELOC_GUEST_PATCHABLE_RIP_MOVE:
            case FEXCore::CPU::RelocationTypes::RELOC_GUEST_PATCHABLE_CRC_MOVE:
              Width = 16; Kind = RelocKind::MoveWindow; break;
            default: Complete = false; break;
          }
          if (!Complete) break;
          Ranges[Count++] = {static_cast<size_t>(R.Header.Offset), Width, Kind};
        }
      }
      uint32_t Tail = 0;
      if (CompiledCode.BlockBegin && CompiledCode.Size >= sizeof(Tail))
        std::memcpy(&Tail, CompiledCode.BlockBegin, sizeof(Tail));
      const auto D = Explain(*Hit, CompiledCode, CodePages,
                             std::span<const RelocRange>(Ranges.data(), Count), Tail,
                             sizeof(FEXCore::CPU::CPUBackend::JITCodeTail), Complete);
      if (D.Valid) {
        LogMan::Msg::IFmt("[doge-aot-audit] detail ticket={} changed={} literal={} move-window={} tail-or-metadata={} other={} reloc-valid={} tail-valid={} tail-offset={:#x} first-count={} offsets={:#x},{:#x},{:#x},{:#x},{:#x},{:#x},{:#x},{:#x}",
                          DogeAuditTicket, D.ByteCount, D.LiteralCount, D.MoveWindowCount, D.TailCount, D.OtherCount,
                          D.RelocsValid, D.TailValid, Tail, D.FirstCount, D.FirstOffsets[0], D.FirstOffsets[1],
                          D.FirstOffsets[2], D.FirstOffsets[3], D.FirstOffsets[4], D.FirstOffsets[5], D.FirstOffsets[6], D.FirstOffsets[7]);
        // Output only relative guest page coordinates, not ASLR addresses.
        const uint64_t PageBase = GuestRIP & ~uint64_t(4095);
        LogMan::Msg::IFmt("[doge-aot-audit] page-detail ticket={} cached={} live={} cached-only={} live-only={} first-cached-only-delta={:#x} first-live-only-delta={:#x}",
                          DogeAuditTicket, D.CachedPageCount, D.LivePageCount, D.CachedOnly, D.LiveOnly,
                          D.CachedOnly ? D.FirstCachedOnly - PageBase : uint64_t(0),
                          D.LiveOnly ? D.FirstLiveOnly - PageBase : uint64_t(0));
      }
    }
    // Do not replace the sampled disk entry. Preserve it for comparison in
    // a later run; the real freshly compiled block is used by the guest.
    DiskCacheGuestCodeKey.reset();
  }
#endif
  // Disk Cache
  if (!CodeCache.IsGeneratingCache) {''')
# No imported executable code may be enabled by this diagnostic.
h.write_text(header)
p.write_text(s)
print("AOT device audit applied")
