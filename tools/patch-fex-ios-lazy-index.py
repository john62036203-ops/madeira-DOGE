#!/usr/bin/env python3
"""Opt-in compact FOZ index based on DroidDeck 0064 (Kurt Himebauch).

Keep FEX's eager reader intact by default; use bounded pread only in the
experimental path. Never reclaim live executable JIT pages.
"""
from pathlib import Path
import subprocess
import sys

def once(s, old, new):
    if s.count(old) != 1:
        raise ValueError("unexpected anchor: " + old[:100])
    return s.replace(old, new, 1)

ROOT=Path(sys.argv[1]).resolve()
CPP=ROOT/"FEXCore/Source/Interface/Core/DiskCache.cpp"
HEADER=CPP.with_suffix(".h")
original=CPP.read_text()
oh=HEADER.read_text()
marker="MadeiraLazyIndexEnabled"
if marker in original:
    if original.count("MADEIRA_FEX_LAZY_INDEX")!=1 or "void IndexedDB::PopulateIndex" not in original:
        raise ValueError("inconsistent lazy-index installation")
    print("FOZ lazy index already patched")
    sys.exit(0)

upstream=Path(__file__).with_name("fex-droiddeck-0064.patch")
subprocess.run(["git","apply","--check",str(upstream)],cwd=ROOT,check=True)
subprocess.run(["git","apply",str(upstream)],cwd=ROOT,check=True)
s=CPP.read_text()
h=HEADER.read_text()
# Preserve the exact original read and populate routine for default-off parity.
readall=original[original.index("  bool FOZFile::ReadAll"):original.index("  bool FOZFile::ReadBlob")]
populate=original[original.index("  void IndexedDB::PopulateIndex"):original.index("  bool IndexedDB::ReadCacheBlob")]
s=once(s,"  bool FOZFile::ReadBlob",readall+"  bool FOZFile::ReadBlob")
s=once(s,"  bool IndexedDB::ReadIndex",populate+"  bool IndexedDB::ReadIndex")
h=once(h,"    bool ReadBlob(uint64_t", "    bool ReadAll(fextl::vector<uint8_t>& Out);\n    bool ReadBlob(uint64_t")
h=once(h,"    void ListEntries(bool& FoundMetadata);", "    void PopulateIndex(Index& CacheIndex, bool& FoundMetadata);\n    void ListEntries(bool& FoundMetadata);")
s=once(s,"#include <cstddef>", "#include <cstddef>\n#include <cstdlib>")
s=once(s,"  // An entry of the index file up to its guest extents.",
"""  // Explicit opt-in; callers without it retain the old disk reader.
  static bool MadeiraLazyIndexEnabled() {
    static const bool Enabled = [] {
      const char* Flag = std::getenv("MADEIRA_FEX_LAZY_INDEX");
      return Flag && Flag[0] == '1' && Flag[1] == '\\0';
    }();
    return Enabled;
  }

  // An entry of the index file up to its guest extents.""")
s=once(s,"      return Header.format == MesaFOZ::FOSSILIZE_COMPRESSION_NONE && Header.crc == 0 && Header.uncompressed_size == Header.payload_size &&\n             Header.payload_size == sizeof(Common) + sizeof(Extra) + ExtentsSize();",
"""      if (Header.format != MesaFOZ::FOSSILIZE_COMPRESSION_NONE || Header.crc != 0 ||
          Header.uncompressed_size != Header.payload_size ||
          Header.payload_size != sizeof(Common) + sizeof(Extra) + ExtentsSize() ||
          Extra.GuestExtentsCount > 4096) return false;
      if (Key.bytes[39] == 0xFF) {
        for (auto C : Key.bytes) if (C != 0xFF) return false;
        return Common.hash == ~0ULL && Extra.GuestExtentsCount == 0;
      }
      for (unsigned I = 0; I < 32; ++I) {
        const auto C = Key.bytes[I];
        if (!((C >= '0' && C <= '9') || (C >= 'a' && C <= 'f'))) return false;
      }
      for (unsigned I = 32; I < sizeof(Key.bytes); ++I) if (Key.bytes[I] != 0) return false;
      return Extra.GuestSize > 0 && Extra.GuestExtentsCount >= 2 && Extra.GuestExtentsCount % 2 == 0;""")
# No index file mappings even when host mapping is enabled. Bounded pread
# prevents a concurrent file truncation from faulting a mapped pointer.
s=once(s,"""    IndexFileSize = std::max<ssize_t>(IndexFOZ.Size(), 0);
    if (FileMapper && IndexFOZ.GetHandle() != (File::File::FileHandleType)-1 && IndexFileSize > FOZ_REF_MAGIC_SIZE) {
      IndexFileMapping = reinterpret_cast<uint8_t*>(FileMapper(IndexFOZ.GetHandle(), IndexFileSize));
    }""",
"""    if (MadeiraLazyIndexEnabled()) {
      constexpr uint64_t MaxIndexSize = 256ULL * 1024 * 1024;
      IndexFileSize = std::min<uint64_t>(std::max<ssize_t>(IndexFOZ.Size(), 0), MaxIndexSize);
    }""")
s=once(s,"""    if (IndexFileMapping) {
      memcpy(Out.data(), IndexFileMapping + Offset, Out.size());
      return true;
    }
""","")
h=once(h,"    uint8_t* IndexFileMapping = nullptr;\n","")
# Validate the complete record before moving past it, including the exact
# footprint hash of the extents. A torn record must not swallow the next one.
s=once(s,"""    // Every entry has at least one pair of extents.
    Listed.reserve(IndexFileSize / (sizeof(IndexRecord) + 2 * sizeof(uint32_t)));""",
"""    constexpr size_t MaxListed = 2 * 1024 * 1024;
    Listed.reserve(std::min<uint64_t>(IndexFileSize / (sizeof(IndexRecord) + 2 * sizeof(uint32_t)), MaxListed));
    fextl::vector<uint32_t> Extents;""")
s=once(s,"while (Offset + sizeof(IndexRecord) <= IndexFileSize) {",
       "while (Offset + sizeof(IndexRecord) <= IndexFileSize && Listed.size() < MaxListed) {")
s=once(s,"      const auto* Record = reinterpret_cast<const IndexRecord*>(Window.data() + (Offset - WindowStart));",
"""      IndexRecord LocalRecord;
      memcpy(&LocalRecord, Window.data() + (Offset - WindowStart), sizeof(LocalRecord));
      const auto* Record = &LocalRecord;""")
s=once(s,"""      Offset += sizeof(IndexRecord) + Record->ExtentsSize();
      if (Record->Key.bytes[39] == 0xFF) {
        FoundMetadata = true;
        continue;
      }
      // skip corrupt (carefully) so we don't have to figure that out in the hot path later
      if (Record->Common.cache_db_file_offset > (uint64_t)CacheFOZSize ||
          Record->Common.size > (uint64_t)CacheFOZSize - Record->Common.cache_db_file_offset ||
          Record->Extra.GuestSize + sizeof(BlobFixedHeader) > Record->Common.size) {
        continue;
      }
      Listed.push_back({Record->Common.hash, EntryOffset});""",
"""      const auto ExtentsOffset = EntryOffset + sizeof(IndexRecord);
      const auto NextOffset = ExtentsOffset + Record->ExtentsSize();
      if (Record->Common.cache_db_file_offset > (uint64_t)CacheFOZSize ||
          !Record->Common.size || Record->Common.size > (uint64_t)CacheFOZSize - Record->Common.cache_db_file_offset) {
        ++Offset;
        continue;
      }
      if (Record->Key.bytes[39] == 0xFF) {
        FoundMetadata = true;
        Offset = NextOffset;
        continue;
      }
      if (uint64_t(Record->Extra.GuestSize) + sizeof(BlobFixedHeader) > Record->Common.size) {
        ++Offset;
        continue;
      }
      Extents.resize(Record->Extra.GuestExtentsCount);
      auto Bytes = std::span<uint8_t>{reinterpret_cast<uint8_t*>(Extents.data()), Record->ExtentsSize()};
      if (NextOffset <= WindowStart + WindowSize) {
        memcpy(Bytes.data(), Window.data() + (ExtentsOffset - WindowStart), Bytes.size());
      } else if (!ReadIndex(ExtentsOffset, Bytes)) {
        ++Offset;
        continue;
      }
      bool ExtentsValid = XXH3_64bits(Bytes.data(), Bytes.size()) == Record->Extra.GuestFootprint;
      for (size_t I = 0; ExtentsValid && I < Extents.size(); I += 2)
        ExtentsValid = uint64_t(Extents[I]) + Extents[I + 1] <= Record->Extra.GuestSize;
      if (!ExtentsValid) {
        ++Offset;
        continue;
      }
      Listed.push_back({Record->Common.hash, EntryOffset});
      Offset = NextOffset;""")
s=once(s,"    std::sort(Listed.begin(), Listed.end());",
"""    std::sort(Listed.begin(), Listed.end());
    LogMan::Msg::IFmt("[fex-lazy-index] {} compact entries, {} KiB offset vector", Listed.size(), (Listed.capacity() * sizeof(ListedEntry)) >> 10);""")
s=once(s,"""      IndexEntry NewEntry {this, Record.Common.cache_db_file_offset, Record.Common.size, Record.Extra.GuestSize, Record.Extra.GuestHash};""",
"""      const auto CacheSize = CacheFOZ.Size();
      if (Record.Key.bytes[39] == 0xFF || CacheSize < 0 ||
          Record.Common.cache_db_file_offset > uint64_t(CacheSize) ||
          !Record.Common.size || Record.Common.size > uint64_t(CacheSize) - Record.Common.cache_db_file_offset ||
          uint64_t(Record.Extra.GuestSize) + sizeof(BlobFixedHeader) > Record.Common.size) continue;
      IndexEntry NewEntry {this, Record.Common.cache_db_file_offset, Record.Common.size, Record.Extra.GuestSize, Record.Extra.GuestHash};""")
s=once(s,"      bool ExtentsValid = NewEntry.GuestExtents.size() % 2 == 0;",
"""      bool ExtentsValid = NewEntry.GuestExtents.size() % 2 == 0 &&
        XXH3_64bits(NewEntry.GuestExtents.data(), Record.ExtentsSize()) == Record.Extra.GuestFootprint;""")
s=once(s,"        Head->second.MoreEntries->insert({Record.Extra.GuestFootprint, std::move(NewEntry)});",
"""        if (Head->second.MoreEntries->size() < LOOKUP_KEY_MAX_BUCKET_DEPTH)
          Head->second.MoreEntries->insert({uint64_t(Record.Extra.GuestFootprint), std::move(NewEntry)});""")
s=once(s,"    CurDB->ListEntries(FoundMetadata);",
"""    if (MadeiraLazyIndexEnabled()) CurDB->ListEntries(FoundMetadata);
    else CurDB->PopulateIndex(Index, FoundMetadata);""")
s=once(s,"""    if (It == Index.end()) {
      if (RWCacheDB) {
        RWCacheDB->LoadEntries""",
"""    if (It == Index.end() && MadeiraLazyIndexEnabled()) {
      if (RWCacheDB) {
        RWCacheDB->LoadEntries""")
CPP.write_text(s)
HEADER.write_text(h)
print("FOZ 0064 opt-in bounded lazy index patched, eager reader retained")
