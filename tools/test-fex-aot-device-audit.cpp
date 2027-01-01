#include "fex-aot-device-audit.h"
#include <array>
#include <map>
#include <vector>
#include <cassert>
#include <cstdio>
using DogeAotAudit::Result;
struct Hit {
  std::vector<uint8_t> HostCode;
  std::vector<uint64_t> EntryPointRIPs;
  std::vector<uint32_t> EntryPointHostOffsets;
  std::vector<uint64_t> GuestPages;
};
struct Live {
  uint8_t* BlockBegin;
  size_t Size;
  std::map<uint64_t, uint8_t*> EntryPoints;
};
int main() {
  std::array<uint8_t, 32> code {};
  code[5]=0x34;
  Live live {code.data(),code.size(),{{0x101000,code.data()+4},{0x101010,code.data()+16}}};
  std::vector<uint64_t> pages {0x101000,0x102000};
  const Hit orig {{code.begin(),code.end()},{0x101010,0x101000},{16,4},{0x102000,0x101000}};
  auto check=[&](const Hit& h, Result r){assert(DogeAotAudit::Compare(h,live,pages)==r);};
  check(orig,Result::Equal);
  auto h=orig; h.HostCode[5]^=1; check(h,Result::Bytes);
  h=orig; h.HostCode.pop_back(); check(h,Result::Size);
  h=orig; h.EntryPointRIPs[1]=h.EntryPointRIPs[0]; check(h,Result::Entries);
  h=orig; h.EntryPointHostOffsets[0]++; check(h,Result::Entries);
  h=orig; h.EntryPointHostOffsets[0]=32; check(h,Result::Entries);
  h=orig; h.EntryPointHostOffsets.clear(); check(h,Result::Entries);
  h=orig; h.GuestPages[0]=h.GuestPages[1]; check(h,Result::Pages);
  h=orig; h.GuestPages[0]=0x103000; check(h,Result::Pages);
  h=orig; h.GuestPages[0]++; check(h,Result::Pages);
  h=orig; h.HostCode.resize(1024*1024+1); check(h,Result::Bounds);
  h=orig; h.GuestPages.clear(); check(h,Result::Bounds);
  live.BlockBegin=nullptr; check(orig,Result::Bounds);

  using namespace DogeAotAudit;
  // Same normal comparison; diagnose independent byte and page differences.
  live.BlockBegin=code.data();
  h=orig; h.HostCode[5]^=1; h.HostCode[14]^=1; h.HostCode[20]^=1; h.HostCode[31]^=1;
  const std::array<RelocRange,2> rs {{{0,8,RelocKind::Literal},{8,16,RelocKind::MoveWindow}}};
  auto d=Explain(h,live,pages,rs,24,4);
  assert(d.Valid && d.RelocsValid && d.TailValid && d.ByteCount==4 &&
         d.LiteralCount==1 && d.MoveWindowCount==2 && d.TailCount==1 && d.OtherCount==0);
  assert(d.FirstCount==4 && d.FirstOffsets[0]==5 && d.FirstOffsets[3]==31);
  auto morePages=pages; morePages.push_back(0x103000);
  d=Explain(h,live,morePages,rs,24,4);
  assert(d.LiveOnly==1 && d.CachedOnly==0 && d.FirstLiveOnly==0x103000 && d.LivePageCount==3);
  h.GuestPages[0]=0x104000; d=Explain(h,live,morePages,rs,24,4);
  assert(d.LiveOnly==2 && d.CachedOnly==1 && d.FirstCachedOnly==0x104000);
  auto bad=rs; bad[0].Offset=SIZE_MAX;
  d=Explain(h,live,pages,bad,31,4);
  assert(d.Valid && !d.RelocsValid && !d.TailValid && d.OtherCount==4);
  d=Explain(h,live,pages,rs,24,4,false);
  assert(d.Valid && !d.RelocsValid && d.OtherCount==3 && d.TailCount==1);
  h=orig; h.HostCode.pop_back(); assert(!Explain(h,live,pages,rs,24,4).Valid);
  h=orig; for (auto& byte:h.HostCode) byte^=1;
  d=Explain(h,live,pages,rs,24,4);
  assert(d.ByteCount==32 && d.FirstCount==8 && d.FirstOffsets[7]==7);
  // Outside relocation and metadata must remain visible.
  d=Explain(h,live,pages,std::span<const RelocRange>{},24,4);
  assert(d.OtherCount==24 && d.TailCount==8);
  std::puts("AOT detail PASS: relocation windows, byte offsets, page sets, bounds, overflow");
  std::puts("AOT device audit compare PASS: relocated bytes, entry mappings, guest pages, malformed and bounded cases");
}
