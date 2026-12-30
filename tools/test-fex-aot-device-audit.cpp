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
  std::puts("AOT device audit compare PASS: relocated bytes, entry mappings, guest pages, malformed and bounded cases");
}
