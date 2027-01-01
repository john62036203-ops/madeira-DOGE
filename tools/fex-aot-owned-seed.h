// SPDX-License-Identifier: MIT
#pragma once
#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>
#include <string_view>
namespace DogeAotSeed {
// Exact self-owned executable: SHA256
// 9e6261392d6934372ddb5d8258509ebcf2f453b77ad488e54787dacf77ef689c.
// CodeMapFileId alone hashes name/time/image size, not the code.
inline constexpr uint64_t FileId = 0x3dea92d8179a6981ULL;
inline constexpr uint64_t TextRVA = 0x1000, TextSize = 0x4736, SeedRVA = 0x1790;
inline constexpr std::array<uint8_t, 32> TextDigest = {
  0x05,0x81,0xd4,0x61,0x38,0xcf,0xaa,0xc5,0x35,0xfc,0x87,0xe2,0x34,0xe9,0x9b,0x7c,
  0xf2,0x2e,0x94,0x2c,0x55,0x8b,0x4b,0x98,0x4a,0x06,0xac,0x34,0xb0,0x55,0x0f,0xac
};
inline constexpr std::array<uint32_t,64> K = {
  0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
  0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
  0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
  0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
  0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
  0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
  0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
  0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
};
inline std::array<uint8_t,32> Hash(std::span<const uint8_t> data) {
  // Deliberately bounded: this helper is only for checking the fixture's .text.
  if (data.size() > TextSize) return {};
  std::array<uint32_t,8> h{0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                           0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
  const uint64_t bits = uint64_t(data.size())*8;
  const size_t padded = ((data.size()+9+63)/64)*64;
  auto byte = [&](size_t i)->uint8_t {
    if (i < data.size()) return data[i];
    if (i == data.size()) return 0x80;
    if (i >= padded-8) return uint8_t(bits >> ((padded-1-i)*8));
    return 0;
  };
  for (size_t off=0; off<padded; off+=64) {
    std::array<uint32_t,64> w{};
    for (size_t i=0;i<16;i++)
      for (size_t b=0;b<4;b++) w[i]=(w[i]<<8)|byte(off+4*i+b);
    for(size_t i=16;i<64;i++) {
      auto s0=std::rotr(w[i-15],7)^std::rotr(w[i-15],18)^(w[i-15]>>3);
      auto s1=std::rotr(w[i-2],17)^std::rotr(w[i-2],19)^(w[i-2]>>10);
      w[i]=w[i-16]+s0+w[i-7]+s1;
    }
    auto a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],j=h[7];
    for(size_t i=0;i<64;i++) {
      auto t1=j+(std::rotr(e,6)^std::rotr(e,11)^std::rotr(e,25))+((e&f)^(~e&g))+K[i]+w[i];
      auto t2=(std::rotr(a,2)^std::rotr(a,13)^std::rotr(a,22))+((a&b)^(a&c)^(b&c));
      j=g;g=f;f=e;e=d+t1;d=c;c=b;b=a;a=t1+t2;
    }
    h[0]+=a;h[1]+=b;h[2]+=c;h[3]+=d;h[4]+=e;h[5]+=f;h[6]+=g;h[7]+=j;
  }
  std::array<uint8_t,32> out{};
  for(size_t i=0;i<8;i++) for(size_t j=0;j<4;j++) out[i*4+j]=uint8_t(h[i]>>(24-8*j));
  return out;
}
inline bool ExactText(std::span<const uint8_t> data) {
  return data.size()==TextSize && Hash(data)==TextDigest;
}
inline bool ImageBounds(uint64_t id, std::string_view name, uint64_t base, uint64_t begin, uint64_t end) {
  if (id!=FileId || !name.ends_with("doge-cpu-probe.exe") || base==0 || begin>base ||
      base>std::numeric_limits<uint64_t>::max()-TextRVA-TextSize) return false;
  return end>=base+TextRVA+TextSize;
}
template<typename Query> bool ImmutableText(uint64_t base, Query query) {
  if(base>std::numeric_limits<uint64_t>::max()-TextRVA-TextSize) return false;
  const auto end=base+TextRVA+TextSize;
  auto cursor=base+TextRVA;
  // Query under the ordinary invalidation lock; no raw reads until every range is verified.
  for(unsigned n=0; cursor<end && n<32; ++n) {
    auto r=query(cursor);
    if(r.Writable||!r.Size||r.Base>cursor||r.Base>std::numeric_limits<uint64_t>::max()-r.Size ||
       cursor-r.Base>=r.Size) return false;
    cursor=r.Base+r.Size;
  }
  return cursor>=end;
}
}
