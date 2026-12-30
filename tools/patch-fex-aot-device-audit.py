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
    if s.count(MARKER) != 1 or not h.exists() or h.read_text()!=header:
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
