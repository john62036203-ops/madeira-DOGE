// SPDX-License-Identifier: MIT
#include "fex-aot-fxcc-validate.h"
#include <cassert>
#include <fstream>
#include <iostream>
#include <iterator>
#include <random>
using namespace MadeiraAOT;
static void put(std::vector<uint8_t>& b, size_t p,uint64_t v,size_t n) {
  for(size_t i=0;i<n;++i)b.at(p+i)=uint8_t(v>>(8*i));
}
static std::vector<uint8_t> fixture() {
  std::vector<uint8_t> b(8192+24);
  b[0]='F';b[1]='X';b[2]='C';b[3]='C';put(b,4,2,4);
  std::copy(Pin.begin(),Pin.end(),b.begin()+8);
  put(b,28,1,4);put(b,32,1,4);put(b,36,4096,4);put(b,40,1,4);
  put(b,48,0x140000000,8);
  // Entry: RVA 0x1000, host offset 0, one page.
  put(b,56,0x1000,8);put(b,72,1,8);put(b,80,0x1000,8);
  // One guest RIP literal, relocation offset 8.
  put(b,88,8,8);put(b,96,2,4);put(b,104,0x1020,8);
  b[4096]=0x1f;
  put(b,8192,0x1000,8);put(b,8200,1,8);put(b,8208,0x1000,8);
  return b;
}
int main(int argc,char** argv) {
  Layout l{};
  auto b=fixture();
  auto check=[&](const std::vector<uint8_t>& d, Error expected) {
    l={99,99,99,99};
    auto e=Validate(d,0x140000000,0x8000,l);
    assert(e==expected);
    if(e!=Error::OK)assert(l.CodeSize==0&&l.CodeOffset==0&&l.Blocks==0&&l.Relocations==0);
  };
  check(b,Error::OK);assert(l.CodeOffset==4096&&l.CodeSize==4096);
  for(size_t n=0;n<b.size();++n) {
    Layout x{};
    assert(Validate({b.data(),n},0x140000000,0x8000,x)!=Error::OK);
  }
  auto corrupt=[&](size_t at,uint64_t value,size_t len,Error e) {
    auto c=b;put(c,at,value,len);check(c,e);
  };
  corrupt(4,1,4,Error::Header); corrupt(8,0,1,Error::Header);
  corrupt(28,0xffffffff,4,Error::Header);corrupt(36,0xffffffff,4,Error::Header);
  corrupt(56,0x8000,8,Error::Mapping);corrupt(64,4096,8,Error::Mapping);
  corrupt(72,UINT64_MAX,8,Error::Mapping);corrupt(80,0x2000,8,Error::Mapping);
  corrupt(88,4092,8,Error::Relocation);corrupt(96,1,4,Error::Relocation);
  corrupt(104,0x8000,8,Error::Relocation);corrupt(8208,0x1001,8,Error::Backref);
  corrupt(8200,UINT64_MAX,8,Error::Backref);
  b.push_back(0);check(b,Error::Trailing);b.pop_back();
  assert(Validate(b,UINT64_MAX-4095,0x8000,l)==Error::Image);
  // Deterministic randomized mutations of a structurally valid file.
  std::mt19937 rng(2612);
  for (unsigned i=0;i<4000;++i) {
    auto mutated=b;
    for(unsigned j=0;j<1+rng()%8;++j) mutated[rng()%mutated.size()]=uint8_t(rng());
    const auto e=Validate(mutated,0x140000000,0x8000,l);
    if(e!=Error::OK) assert(!l.CodeSize && !l.CodeOffset);
  }
  if(argc>1) {
    std::ifstream f(argv[1],std::ios::binary);
    std::vector<uint8_t> actual((std::istreambuf_iterator<char>(f)),{});
    assert(Validate(actual,0x140000000,0x100000,l)==Error::OK);
    std::cout<<"Actual FXCC passed: "<<l.Blocks<<" blocks, "<<l.Relocations<<" relocations\n";
  }
  std::cout<<"FXCC preflight: positive, negative, all truncations PASS\n";
}
