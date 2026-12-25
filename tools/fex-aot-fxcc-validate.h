// SPDX-License-Identifier: MIT
#pragma once
// Conservative FXCC v2 structural preflight for Madeira's pinned FEX-2612.
// No executable allocation, relocation, or publication. NOT an authenticity
// check. Caller must separately verify producer/build/config and binary SHA,
// actual current mapped image, code bytes, and executable ranges.
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <utility>
#include <vector>

namespace MadeiraAOT {
constexpr uint64_t Page = 4096; // FEX guest/serialized page, not iOS host page.
constexpr uint64_t FileLimit = 16 * 1024 * 1024;
constexpr uint64_t CodeLimit = 8 * 1024 * 1024;
constexpr uint64_t ReferenceLimit = 65536;
constexpr std::array<uint8_t,20> Pin {0x76,0xad,0xaa,0x0f,0x69,0xd5,0x53,0x4c,0xd4,0xd6,
                                     0x97,0x89,0x83,0xd3,0xa1,0x65,0xae,0x39,0x24,0x2c};
enum class Error { OK, Size, Header, Image, Mapping, Relocation, Code, Backref, Trailing };
struct Layout { uint64_t CodeOffset{}, CodeSize{}, Blocks{}, Relocations{}; };
struct Cursor {
  std::span<const uint8_t> Bytes;
  size_t Pos{};
  bool Read(uint64_t& value, size_t width) {
    if (width > Bytes.size() - Pos) return false;
    value = 0;
    for (size_t i = 0; i < width; ++i) value |= uint64_t(Bytes[Pos+i]) << (8*i);
    Pos += width;
    return true;
  }
  bool Skip(uint64_t count) {
    if (count > Bytes.size() - Pos) return false;
    Pos += size_t(count);
    return true;
  }
};
inline Error Validate(std::span<const uint8_t> data, uint64_t imageBase,
                      uint64_t imageSize, Layout& out) {
  out = {}; // Never expose even a partial layout on failure.
  if (data.size() < 56 || data.size() > FileLimit) return Error::Size;
  if (!imageBase || imageBase % Page || !imageSize || imageSize % Page ||
      imageSize > (1ull << 32) || imageBase > UINT64_MAX - imageSize) return Error::Image;
  if (data[0]!='F' || data[1]!='X' || data[2]!='C' || data[3]!='C' ||
      !std::equal(Pin.begin(),Pin.end(),data.begin()+8)) return Error::Header;
  Cursor c{data,4};
  uint64_t version, blocks, pages, code, relocs, pad, serialized;
  if (!c.Read(version,4) || !c.Skip(20) || !c.Read(blocks,4) ||
      !c.Read(pages,4) || !c.Read(code,4) || !c.Read(relocs,4) ||
      !c.Read(pad,4) || !c.Read(serialized,8) || version!=2 || pad ||
      !blocks || blocks>ReferenceLimit || !pages || pages>ReferenceLimit ||
      !code || code>CodeLimit || code%Page || relocs>ReferenceLimit ||
      !serialized || serialized%Page || serialized>UINT64_MAX-imageSize)
    return Error::Header;
  using Ref = std::pair<uint64_t,uint64_t>; // guest page, entry RVA
  std::vector<Ref> refs;
  uint64_t previous = 0;
  for (uint64_t i=0;i<blocks;++i) {
    uint64_t guest,host,count;
    if (!c.Read(guest,8)||!c.Read(host,8)||!c.Read(count,8)||
        (i && guest<=previous)||guest>=imageSize||host>=code||host%4||
        !count||count>ReferenceLimit-refs.size()) return Error::Mapping;
    previous=guest;
    uint64_t last=0;
    bool containsEntry=false;
    for (uint64_t j=0;j<count;++j) {
      uint64_t p;
      if (!c.Read(p,8)||p%Page||p>=imageSize||(j&&p<=last)) return Error::Mapping;
      containsEntry |= (p == (guest & ~(Page-1)));
      refs.emplace_back(p,guest);
      last=p;
    }
    if (!containsEntry) return Error::Mapping;
  }
  uint64_t lastEnd=0;
  for (uint64_t i=0;i<relocs;++i) {
    uint64_t off,kind,arg,rip;
    if (!c.Read(off,8)||!c.Read(kind,4)||!c.Read(arg,4)||
        !c.Read(rip,8)||!c.Skip(24)) return Error::Relocation;
    // Initially support only the exact synthetic-proven symbol literal
    // and same-image guest RIP relocations. No thunk/patchable-data types.
    if (kind!=0 && kind!=2 && kind!=3) return Error::Relocation;
    const uint64_t width=kind==3?16:8;
    if (off%4||off<lastEnd||off>code||width>code-off||
        (kind==0&&arg!=0)||((kind==2||kind==3)&&rip>=imageSize)||
        (kind==3&&(arg&0xff)>30)) return Error::Relocation;
    lastEnd=off+width;
  }
  const uint64_t padding=(Page-c.Pos%Page)%Page;
  if (!c.Skip(padding)) return Error::Code;
  const uint64_t codeOffset=c.Pos;
  if (!c.Skip(code)) return Error::Code;
  // The reverse index must exactly equal the forward index. Sorted per
  // page, without duplicates, with an aggregate bound on all entries.
  std::sort(refs.begin(),refs.end());
  size_t at=0; uint64_t lastPage=0;
  for (uint64_t i=0;i<pages;++i) {
    uint64_t p,count;
    if (!c.Read(p,8)||!c.Read(count,8)||p%Page||p>=imageSize||
        (i&&p<=lastPage)||!count||count>refs.size()-at) return Error::Backref;
    lastPage=p;
    // Writer's entrypoint ordering is not guaranteed, so sort each bounded
    // reverse list and compare against the exact forward references.
    std::vector<uint64_t> guests;
    guests.reserve(size_t(count));
    for (uint64_t j=0;j<count;++j) {
      uint64_t g;
      if (!c.Read(g,8)) return Error::Backref;
      guests.push_back(g);
    }
    std::sort(guests.begin(),guests.end());
    for (auto g:guests) {
      if (refs[at++] != Ref{p,g}) return Error::Backref;
    }
  }
  if (at!=refs.size()) return Error::Backref;
  if (c.Pos!=data.size()) return Error::Trailing;
  out={codeOffset,code,blocks,relocs};
  return Error::OK;
}
} // namespace MadeiraAOT
