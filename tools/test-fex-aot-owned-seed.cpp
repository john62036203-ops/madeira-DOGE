// SPDX-License-Identifier: MIT
#include "fex-aot-owned-seed.h"
#include <cassert>
#include <fstream>
#include <iostream>
#include <iterator>
#include <vector>
int main(int argc,char** argv) {
  using namespace DogeAotSeed;
  constexpr std::array<uint8_t,32> empty={0xe3,0xb0,0xc4,0x42,0x98,0xfc,0x1c,0x14,0x9a,0xfb,0xf4,0xc8,0x99,0x6f,0xb9,0x24,0x27,0xae,0x41,0xe4,0x64,0x9b,0x93,0x4c,0xa4,0x95,0x99,0x1b,0x78,0x52,0xb8,0x55};
  constexpr std::array<uint8_t,32> abc={0xba,0x78,0x16,0xbf,0x8f,0x01,0xcf,0xea,0x41,0x41,0x40,0xde,0x5d,0xae,0x22,0x23,0xb0,0x03,0x61,0xa3,0x96,0x17,0x7a,0x9c,0xb4,0x10,0xff,0x61,0xf2,0x00,0x15,0xad};
  assert(Hash({})==empty);
  const std::array<uint8_t,3> bytes{'a','b','c'};
  assert(Hash(bytes)==abc && !ExactText(bytes));
  constexpr uint64_t base=0x140000000;
  assert(ImageBounds(FileId,"doge-cpu-probe.exe",base,base,base+0xc000));
  assert(!ImageBounds(FileId+1,"doge-cpu-probe.exe",base,base,base+0xc000));
  assert(!ImageBounds(FileId,"game.exe",base,base,base+0xc000));
  assert(!ImageBounds(FileId,"doge-cpu-probe.exe",base,base,base+0x5000));
  assert(!ImageBounds(FileId,"doge-cpu-probe.exe",UINT64_MAX-3,0,UINT64_MAX));
  struct R{uint64_t Base,Size;bool Writable;};
  auto pages=[](uint64_t p){return R{p&~uint64_t(4095),4096,false};};
  assert(ImmutableText(base,pages));
  assert(!ImmutableText(base,[](uint64_t p){return R{p,4096,true};}));
  assert(!ImmutableText(base,[](uint64_t p){return R{p+1,4096,false};}));
  assert(!ImmutableText(base,[](uint64_t p){return R{p,0,false};}));
  assert(!ImmutableText(base,[](uint64_t p){return R{p,1,false};}));
  assert(!ImmutableText(base,[](uint64_t p){return R{p,UINT64_MAX,false};}));
  assert(!ImmutableText(UINT64_MAX-3,pages));
  // Optional real self-owned PE, never execute it.
  if(argc==2) {
    std::ifstream in(argv[1],std::ios::binary);
    std::vector<uint8_t> v((std::istreambuf_iterator<char>(in)),{});
    assert(v.size()>=0x400+TextSize);
    std::span<const uint8_t> text(v.data()+0x400,TextSize);
    assert(ExactText(text));
    v[0x400+SeedRVA-TextRVA]^=1;
    assert(!ExactText(text));
  }
  std::cout<<"PASS: owned AOT seed SHA256 and immutable range validation\n";
}
