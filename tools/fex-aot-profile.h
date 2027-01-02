// SPDX-License-Identifier: MIT
#pragma once
#if __has_include("doge-aot-owned-seed.h")
#include "doge-aot-owned-seed.h"
#else
#include "fex-aot-owned-seed.h"
#endif
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <string_view>

namespace DogeAotProfile {
// Metadata-only hints: no native code, addresses, paths or guest bytes on disk.
inline constexpr size_t RecordBytes=64, MaxRecords=128, MaxGuestBytes=4096;
inline constexpr size_t MaxWarmBlocks=16, MaxWarmHostBytes=256*1024;
inline constexpr unsigned MaxWarmMillis=12;
using Record=std::array<uint8_t,RecordBytes>;
using Digest=std::array<uint8_t,32>;
inline constexpr uint64_t Magic=0x31464f5250474f44ULL; // DGOPROF1 little endian
inline uint64_t Field(const Record& r,size_t off,size_t n) {
  uint64_t x=0;
  for(size_t i=0;i<n;++i) x|=uint64_t(r[off+i])<<(i*8);
  return x;
}
inline void Put(Record& r,size_t off,size_t n,uint64_t x) {
  for(size_t i=0;i<n;++i) r[off+i]=uint8_t(x>>(i*8));
}
inline uint64_t FileId(const Record& r) {return Field(r,8,8);}
inline uint64_t RVA(const Record& r) {return Field(r,16,8);}
inline size_t Bytes(const Record& r) {return static_cast<size_t>(Field(r,24,4));}
inline bool Valid(const Record& r) {
  return Field(r,0,8)==Magic && FileId(r) && RVA(r)<=0xffffffffULL &&
    Bytes(r)>0 && Bytes(r)<=MaxGuestBytes && Field(r,28,4)==0 &&
    RVA(r)<=0x100000000ULL-Bytes(r);
}
inline Record Make(uint64_t id,uint64_t rva,std::span<const uint8_t> bytes) {
  Record r{};
  if(!id || bytes.empty() || bytes.size()>MaxGuestBytes || rva>0xffffffffULL ||
     rva>0x100000000ULL-bytes.size()) return r;
  Put(r,0,8,Magic); Put(r,8,8,id); Put(r,16,8,rva); Put(r,24,4,bytes.size());
  const auto h=DogeAotSeed::Hash(bytes);
  for(size_t i=0;i<h.size();++i) r[32+i]=h[i];
  return r;
}
inline bool Matches(const Record& r,std::span<const uint8_t> bytes) {
  if(!Valid(r)||Bytes(r)!=bytes.size()) return false;
  const auto h=DogeAotSeed::Hash(bytes);
  for(size_t i=0;i<h.size();++i) if(r[32+i]!=h[i]) return false;
  return true;
}
inline std::string_view Base(std::string_view p) {
  const auto i=p.find_last_of("/\\");
  return i==p.npos?p:p.substr(i+1);
}
inline char Lower(char c){return c>='A'&&c<='Z'?char(c+('a'-'A')):c;}
inline bool IsMain(std::string_view name,std::string_view exe) {
  name=Base(name); exe=Base(exe);
  if(name.size()!=exe.size()||name.size()<5||name.size()>255) return false;
  const auto n=name.size();
  if(name[n-4]!='.'||Lower(name[n-3])!='e'||Lower(name[n-2])!='x'||Lower(name[n-1])!='e') return false;
  for(size_t i=0;i<n;++i) if(Lower(name[i])!=Lower(exe[i])) return false;
  return true;
}
// Checked against the image and immutable executable range BEFORE reading any byte.
inline uint64_t Resolve(const Record& r,uint64_t id,uint64_t base,uint64_t begin,uint64_t end) {
  if(!Valid(r)||id!=FileId(r)||!base||begin>end||
    base>std::numeric_limits<uint64_t>::max()-RVA(r)) return 0;
  const auto addr=base+RVA(r);
  if(addr<begin||addr>=end||Bytes(r)>end-addr) return 0;
  return addr;
}
template<typename Range> bool Covered(const Range& r,uint64_t start,size_t len) {
  if(!len||r.Writable||!r.Size||r.Base>start||
     r.Base>std::numeric_limits<uint64_t>::max()-r.Size) return false;
  const auto delta=start-r.Base;
  return delta<r.Size && len<=r.Size-delta;
}
// Exact bounds for the warm lookup; ordinary demand lookups are unchanged.
template<typename Extents> bool ExtentsFit(const Extents& extents,uint64_t guestSize) {
  if(!guestSize || guestSize>MaxGuestBytes || extents.empty() || extents.size()%2) return false;
  for(size_t i=0;i<extents.size();i+=2) {
    uint64_t off=extents[i],len=extents[i+1];
    if(!len || off>=guestSize || len>guestSize-off) return false;
  }
  return true;
}
// FEX block header's first little-endian word is the offset to the block tail.
inline bool EntryFits(std::span<const uint8_t> host,uint64_t off) {
  if(host.size()<8 || off<4 || off%4) return false;
  uint64_t tail=0;
  for(unsigned i=0;i<4;++i) tail|=uint64_t(host[i])<<(8*i);
  return tail<=host.size() && off<tail && tail-off>=4;
}
struct Table {
  std::array<Record,MaxRecords> records{};
  size_t count=0;
  bool Add(const Record& r) {
    if(!Valid(r)||count>=MaxRecords) return false;
    for(size_t i=0;i<count;++i) if(records[i]==r) return false;
    records[count++]=r; return true;
  }
  // A torn final record is ignored. No variable-size allocation or unchecked read.
  void Parse(std::span<const uint8_t> data) {
    count=0;
    if(data.size()>MaxRecords*RecordBytes) return;
    for(size_t i=0;i+RecordBytes<=data.size();i+=RecordBytes) {
      Record r{};
      for(size_t b=0;b<RecordBytes;++b) r[b]=data[i+b];
      Add(r);
    }
  }
};
struct Budget {
  unsigned blocks=0;
  size_t bytes=0;
  bool Fits(size_t n)const {
    return blocks<MaxWarmBlocks && n>0 && n<=MaxWarmHostBytes-bytes && n%16==0;
  }
  bool Consume(size_t n) {
    if(!Fits(n))return false;
    ++blocks;bytes+=n;return true;
  }
};
} // namespace DogeAotProfile
