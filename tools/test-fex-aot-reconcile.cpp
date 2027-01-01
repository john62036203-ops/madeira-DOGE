#include "fex-aot-reconcile.h"
#include <array>
#include <cassert>
#include <iostream>
using namespace DogeAotReconcile;
int main() {
  uint64_t out = 0;
  for (const uint8_t width : {1,2,4,8}) {
    const uint64_t raw = uint64_t(1) << (width*8-1);
    const uint64_t mask = width == 8 ? ~uint64_t(0) : (uint64_t(1) << (width*8))-1;
    assert(ReadLiteral(&raw, EncodeWidth(width, false), out) && out == raw);
    assert(ReadLiteral(&raw, EncodeWidth(width, true), out) && out == (raw | ~mask));
    const uint64_t all = mask;
    assert(ReadLiteral(&all, EncodeWidth(width, false), out) && out == mask);
    assert(ReadLiteral(&all, EncodeWidth(width, true), out) && out == ~uint64_t(0));
    const uint64_t small = 0x23;
    assert(ReadLiteral(&small, EncodeWidth(width, false), out) && out == small);
    assert(ReadLiteral(&small, EncodeWidth(width, true), out) && out == small);
  }
  const uint32_t mov = 0xffffffff, cmp = 0xf6f20020;
  assert(ReadLiteral(&mov, EncodeWidth(4,false), out) && out == mov);
  assert(ReadLiteral(&cmp, EncodeWidth(4,false), out) && out == cmp);
  assert(ReadLiteral(&cmp, EncodeWidth(4,true), out) && out == 0xfffffffff6f20020ULL);
  for (int i=0; i<256; ++i) {
    uint8_t e = i;
    bool valid = e==1 || e==2 || e==4 || e==8 || e==129 || e==130 || e==132;
    uint64_t raw=0;
    assert(ReadLiteral(valid ? &raw : nullptr, e, out)==valid);
  }
  constexpr uint64_t rip=0x140001fb0, moved=0x190001fb0;
  std::array<uint64_t,2> pages{rip & ~PageMask, (rip & ~PageMask)+PageSize};
  std::array<int64_t,2> encoded{};
  for(size_t i=0;i<pages.size();++i) assert(EncodePage(rip,pages[i],encoded[i]));
  auto bytes = std::span<const uint8_t>{reinterpret_cast<const uint8_t*>(encoded.data()),sizeof(encoded)};
  std::array<uint64_t,2> decoded{};
  assert(ReadPages(rip,rip&PageMask,bytes,decoded) && decoded==pages);
  assert(ReadPages(moved,rip&PageMask,bytes,decoded) && decoded[1]==(moved&~PageMask)+PageSize);
  assert(CoversExtent(moved,0,0x4d,decoded)); // actual RET at 1ffc; lookahead at 2000
  assert(CoversExtent(moved,0,0x51,decoded)); // cross-page bytes
  assert(!CoversExtent(moved,0,0x51,std::span(decoded).first(1)));
  assert(!ReadPages(moved+1,rip&PageMask,bytes,decoded));
  assert(!ReadPages(moved,rip&PageMask,bytes.first(7),decoded));
  encoded[1]=0;
  assert(!ReadPages(moved,rip&PageMask,bytes,decoded));
  encoded={1,2};
  assert(!ReadPages(moved,rip&PageMask,bytes,decoded));
  encoded={0,INT64_MAX};
  assert(!ReadPages(moved,rip&PageMask,bytes,decoded));
  encoded={INT64_MIN,0};
  assert(!ReadPages(moved,rip&PageMask,bytes,decoded));
  int64_t delta;
  assert(!EncodePage(rip,rip,delta));
  assert(EncodePage(rip,(rip&~PageMask)-PageSize,delta)&&delta==-1);
  assert(!CoversExtent(UINT64_MAX-1,1,2,decoded));
  std::cout << "PASS: patchable literal extension, exact decoder pages, ASLR and corrupt metadata rejection\n";
}
