// SPDX-License-Identifier: MIT
#include "fex-aot-ios-alias.h"
#include <cassert>
#include <iostream>
using namespace MadeiraAOT;
int main() {
  uint64_t v=0;
  assert(ParseHex("0x120000000",v)&&v==0x120000000);
  assert(ParseHex("ABCDEF",v)&&v==0xabcdef);
  for (auto bad: {"","0x","-1","+1"," 1","1 ","1g","10000000000000000"}) {
    v=99; assert(!ParseHex(bad,v)&&!v);
  }
  assert(!ParseHex(nullptr,v));
  const uint64_t rx=0x120000000,rw=0x160000000,size=0x20000000;
  auto ok=[&](uint64_t a,uint64_t bytes,uint64_t expected) {
    assert(ResolveAlias(rx,rw,size,int64_t(rw-rx),a,bytes,v)&&v==expected);
  };
  ok(rx,24576,rw);ok(rx+size-16384,16384,rw+size-16384);
  assert(ResolveAlias(rw,rx,size,-int64_t(rw-rx),rw+16384,24576,v)&&v==rx+16384);
  auto no=[&](uint64_t r,uint64_t w,uint64_t s,int64_t off,uint64_t a,uint64_t n) {
    v=99;assert(!ResolveAlias(r,w,s,off,a,n,v)&&v==0);
  };
  no(rx,rw,size,0,rx,16384);
  no(rx,rw,size,1,rx,16384);
  no(rx,rw,size,int64_t(rw-rx),rx-16384,16384);
  no(rx,rw,size,int64_t(rw-rx),rx+size,16384);
  no(rx,rw,size,int64_t(rw-rx),rx+size-16384,16385);
  no(rx,rw,size,int64_t(rw-rx),rx+1,16384);
  no(rx,rw,size,int64_t(rw-rx),rx,0);
  no(rx,rw,size,int64_t(rw-rx),rx,UINT64_MAX);
  no(rx,rx+16384,size,16384,rx,16384);
  no(UINT64_MAX-16383,rw,size,1,UINT64_MAX-16383,16384);
  no(rx,rw,size-1,int64_t(rw-rx),rx,16384);
  no(rx,rw+1,size,int64_t(rw-rx)+1,rx,16384);
  std::cout<<"iOS pool alias bounds: positive and negative tests PASS\n";
}
