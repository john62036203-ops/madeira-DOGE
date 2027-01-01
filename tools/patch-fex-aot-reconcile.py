#!/usr/bin/env python3
"""Exact-pin overlay: preserve literal extension and live decoder page sets."""
from pathlib import Path
import sys
root = Path(sys.argv[1]) / 'FEXCore/Source/Interface/Core'
header = Path(__file__).with_name('fex-aot-reconcile.h').read_text()
files = {name: (root/name).read_text() for name in
         ['OpcodeDispatcher.cpp','CodeCache.cpp','DiskCache.cpp','DiskCache.h']}
marker = 'doge-aot-reconcile.h'
if all(marker in files[n] for n in ['OpcodeDispatcher.cpp','CodeCache.cpp','DiskCache.cpp']):
    assert (root/marker).read_text() == header
    assert 'FormatVersion = 0xD035' in files['DiskCache.h']
    print('DOGE AOT reconciliation already applied')
    sys.exit(0)
def rep(n, old, new):
    assert files[n].count(old) == 1, f'{n}: anchor count {files[n].count(old)}: {old[:100]}'
    files[n] = files[n].replace(old,new,1)
for n in ['OpcodeDispatcher.cpp','CodeCache.cpp','DiskCache.cpp']:
    # first include in file; no reliance on different upstream include ordering
    i = files[n].index('#include')
    files[n] = files[n][:i] + '#include "doge-aot-reconcile.h"\n' + files[n][i:]
rep('OpcodeDispatcher.cpp', '''    A.Base = _PatchableGuestData(OpSize::i64Bit, Operand.Data.LiteralPatchable.Value, Op->PC + Operand.Data.LiteralPatchable.FieldOffset,
                                 static_cast<uint64_t>(Operand.Data.LiteralPatchable.Width));''', '''    // Match the decoder's immediate-extension rule, not the current value's sign.
    // A later cache hit may have different masked literal bytes.
    const bool SignExtend = (Op->TableInfo->Flags & X86Tables::InstFlags::FLAGS_SRC_SEXT) ||
      (X86Tables::DecodeFlags::GetSizeDstFlags(Op->Flags) == X86Tables::DecodeFlags::SIZE_64BIT &&
       (Op->TableInfo->Flags & X86Tables::InstFlags::FLAGS_SRC_SEXT64BIT));
    A.Base = _PatchableGuestData(OpSize::i64Bit, Operand.Data.LiteralPatchable.Value, Op->PC + Operand.Data.LiteralPatchable.FieldOffset,
                                 static_cast<uint64_t>(DogeAotReconcile::EncodeWidth(Operand.Data.LiteralPatchable.Width, SignExtend)));''')
rep('CodeCache.cpp', '''static inline void ApplyPatchableDataRelocation(uint64_t SiteAddress, uint8_t ValueSize, uint8_t RegisterIndex, CPU::Arm64Emitter& Emitter) {
  Emitter.LoadConstant(ARMEmitter::Size::i64Bit, ARMEmitter::Register(RegisterIndex), ReadLiveGuestData(SiteAddress, ValueSize),
                       CPU::Arm64Emitter::PadType::DOPAD);
}''', '''static inline bool ApplyPatchableDataRelocation(uint64_t SiteAddress, uint8_t ValueSize, uint8_t RegisterIndex, CPU::Arm64Emitter& Emitter) {
  uint64_t Value;
  if (RegisterIndex >= 31 || !DogeAotReconcile::ReadLiteral(reinterpret_cast<const void*>(SiteAddress), ValueSize, Value))
    return false;
  Emitter.LoadConstant(ARMEmitter::Size::i64Bit, ARMEmitter::Register(RegisterIndex), Value, CPU::Arm64Emitter::PadType::DOPAD);
  return true;
}''')
rep('CodeCache.cpp', '''      ApplyPatchableDataRelocation(GuestEntry + Reloc.PatchableData.SiteOffset, Reloc.PatchableData.ValueSize,
                                   Reloc.PatchableData.RegisterIndex, Emitter);''', '''      if (Code.size_bytes() - Reloc.Offset < 16 ||
          !ApplyPatchableDataRelocation(GuestEntry + Reloc.PatchableData.SiteOffset, Reloc.PatchableData.ValueSize,
                                        Reloc.PatchableData.RegisterIndex, Emitter)) return false;''')
rep('DiskCache.h', '''    uint32_t ThunkRelocCount;
    XXH128_hash_t GuestHash;''', '''    uint32_t ThunkRelocCount;
    uint32_t GuestPageCount;
    uint32_t GuestPageOffset;
    XXH128_hash_t GuestHash;''')
rep('DiskCache.h', 'static constexpr uint16_t FormatVersion = 52;', 'static constexpr uint16_t FormatVersion = 0xD035; // DOGE extension + exact decoder pages')
rep('DiskCache.h', '''    std::span<const uint64_t> GuestPages;''', '''    fextl::vector<uint64_t> GuestPages; // owned, aligned, exact decoder page set''')
rep('DiskCache.cpp', """    fextl::vector<uint64_t> GuestPages;
    for (uint32_t i = 0; i < Entry.GuestExtents.size(); i += 2) {
      uint64_t FirstPage = (Entry.GuestExtents[i] + GuestRIP) & Utils::FEX_PAGE_MASK;
      uint64_t LastPage = (Entry.GuestExtents[i] + GuestRIP + Entry.GuestExtents[i + 1] - 1) & Utils::FEX_PAGE_MASK;
      for (uint64_t Page = FirstPage; Page <= LastPage; Page += Utils::FEX_PAGE_SIZE) {
        if (GuestPages.size() == 0 || Page != GuestPages.back()) {
          GuestPages.push_back(Page);
        }
      }
    }
""", """    // Restore the exact set from the cached header instead of reconstructing
    // it from byte extents, which omit masked bytes and decode lookahead.
""")
rep('DiskCache.cpp', '''    HitData.Blob.resize(GuestPages.size() * sizeof(uint64_t) + EntrySizeWithoutGuestCode);
    memcpy(HitData.Blob.data(), GuestPages.data(), GuestPages.size() * sizeof(uint64_t));
    uint32_t BlobOffset = GuestPages.size() * sizeof(uint64_t);''', '''    if (Entry.Size < Entry.GuestSize || EntrySizeWithoutGuestCode < sizeof(BlobFixedHeader)) return std::nullopt;
    HitData.Blob.resize(EntrySizeWithoutGuestCode);
    uint32_t BlobOffset = 0;''')
rep('DiskCache.cpp', '''    uint32_t SizeNeeded = sizeof(Header) + Header.HostSize + Header.EntryPointCount * (sizeof(uint64_t) + sizeof(uint32_t));
    SizeNeeded += Header.SmallRelocCount * sizeof(BlobSmallRelocation) + Header.ThunkRelocCount * sizeof(BlobThunkRelocation);''', '''    if (!Header.GuestPageCount || Header.GuestPageCount > DogeAotReconcile::MaxPages) return std::nullopt;
    const uint64_t PageBytes = uint64_t(Header.GuestPageCount) * sizeof(int64_t);
    uint64_t SizeNeeded = sizeof(Header) + uint64_t(Header.HostSize) +
      uint64_t(Header.EntryPointCount) * (sizeof(uint64_t) + sizeof(uint32_t));
    SizeNeeded += uint64_t(Header.SmallRelocCount) * sizeof(BlobSmallRelocation) +
      uint64_t(Header.ThunkRelocCount) * sizeof(BlobThunkRelocation) + PageBytes;''')
rep('DiskCache.cpp', '''      memcpy(NewBlobRef->data(), HitData.Blob.data() + BlobOffset, EntrySizeWithoutGuestCode);''', '''      memcpy(NewBlobRef->data(), HitData.Blob.data(), EntrySizeWithoutGuestCode);''')
# Validate pages before LRU insertion and relocation. The byte extents are a
# required subset of the persisted live page coverage, never a replacement.
rep('DiskCache.cpp', '''    bool StoreInMemory = !FoundInLRU;''', '''    HitData.GuestPages.resize(Header.GuestPageCount);
    if (!DogeAotReconcile::ReadPages(GuestRIP, Header.GuestPageOffset,
          {HitData.Blob.data() + EntrySizeWithoutGuestCode - PageBytes, static_cast<size_t>(PageBytes)},
          {HitData.GuestPages.data(), HitData.GuestPages.size()})) return std::nullopt;
    if (Entry.GuestExtents.size() % 2) return std::nullopt;
    for (size_t i = 0; i < Entry.GuestExtents.size(); i += 2) {
      if (!DogeAotReconcile::CoversExtent(GuestRIP, Entry.GuestExtents[i], Entry.GuestExtents[i + 1],
            {HitData.GuestPages.data(), HitData.GuestPages.size()})) return std::nullopt;
    }

    bool StoreInMemory = !FoundInLRU;''')
rep('DiskCache.cpp', '''    HitData.GuestPages = {reinterpret_cast<uint64_t*>(HitData.Blob.data()), GuestPages.size()};''', '''    // GuestPages was validated and restored before placing the blob in the LRU.''')
rep('DiskCache.cpp', '''    const uint32_t EntryPointCount = (uint32_t)CompiledCode.EntryPoints.size();''', '''    const uint32_t EntryPointCount = (uint32_t)CompiledCode.EntryPoints.size();
    static_assert(Utils::FEX_PAGE_SIZE == DogeAotReconcile::PageSize);
    if (DecodedBlockInfo->CodePages.empty() || DecodedBlockInfo->CodePages.size() > DogeAotReconcile::MaxPages ||
        !DecodedBlockInfo->CodePages.contains(GuestRIP & Utils::FEX_PAGE_MASK)) return false;
    const uint32_t GuestPageCount = static_cast<uint32_t>(DecodedBlockInfo->CodePages.size());''')
rep('DiskCache.cpp', '''    const size_t GuestCodeOffset = ThunkRelocsOffset + ThunkRelocCount * sizeof(BlobThunkRelocation);''', '''    const size_t GuestPagesOffset = ThunkRelocsOffset + ThunkRelocCount * sizeof(BlobThunkRelocation);
    const size_t GuestCodeOffset = GuestPagesOffset + GuestPageCount * sizeof(int64_t);''')
rep('DiskCache.cpp', '''      .ThunkRelocCount = ThunkRelocCount,
    };''', '''      .ThunkRelocCount = ThunkRelocCount,
      .GuestPageCount = GuestPageCount,
      .GuestPageOffset = static_cast<uint32_t>(GuestRIP & DogeAotReconcile::PageMask),
    };
    size_t PageOffset = GuestPagesOffset;
    for (const auto Page : DecodedBlockInfo->CodePages) {
      int64_t Delta;
      if (!DogeAotReconcile::EncodePage(GuestRIP, Page, Delta)) return false;
      memcpy(BlobData + PageOffset, &Delta, sizeof(Delta));
      PageOffset += sizeof(Delta);
    }''')
rep('DiskCache.cpp', """    if (!CTX->CodeCache.ApplyPackedCodeRelocations(GuestRIP, std::as_writable_bytes(HitData.HostCode), SmallRelocs, ThunkRelocs)) {""", """    for (const auto& Reloc : SmallRelocs) {
      if (Reloc.Type != uint8_t(CPU::RelocationTypes::RELOC_GUEST_PATCHABLE_DATA_MOVE)) continue;
      const auto Width = uint8_t(Reloc.PatchableData.ValueSize & ~DogeAotReconcile::ZeroExtend);
      if (!DogeAotReconcile::ValidWidth(Width) ||
          Reloc.PatchableData.SiteOffset > Header.GuestSize ||
          Width > Header.GuestSize - Reloc.PatchableData.SiteOffset ||
          Reloc.Offset > Header.HostSize || Header.HostSize - Reloc.Offset < 16) return std::nullopt;
    }
    if (!CTX->CodeCache.ApplyPackedCodeRelocations(GuestRIP, std::as_writable_bytes(HitData.HostCode), SmallRelocs, ThunkRelocs)) {""")
rep('DiskCache.cpp', """    LogMan::Msg::IFmt("[fex-diskcache] database read={} write={}", ReadingDiskCache, WritingDiskCache);""", """    LogMan::Msg::IFmt("[fex-diskcache] database read={} write={}", ReadingDiskCache, WritingDiskCache);
    LogMan::Msg::IFmt("[doge-aot-reconcile] format=D035 literal-extension=1 decoder-pages=1");""")
# Ensure cache rebuild, not stale format reuse. No validation bypasses.
for n, value in files.items():
    (root/n).write_text(value)
(root/marker).write_text(header)
print('DOGE AOT reconciliation applied: literal extension + exact page set (format D035)')
