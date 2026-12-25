// SPDX-License-Identifier: MIT
#pragma once
#include <cstdint>
#include <limits>

namespace MadeiraAOT {
// Resolve an already-owned executable allocation in the established iOS JIT
// pool. Does not allocate, alter mappings, or establish ownership; caller must
// obtain RX through the existing FEX allocator. Guest image aliases are NOT
// sufficient to prove an allocation is owned by the code cache.
constexpr uint64_t NativePage=16384;
inline bool ParseHex(const char* text, uint64_t& out) {
  out=0;
  if (!text || !*text) return false;
  if (text[0]=='0' && (text[1]=='x'||text[1]=='X')) text+=2;
  if (!*text) return false;
  uint64_t value=0;
  for (; *text; ++text) {
    unsigned digit;
    if (*text>='0'&&*text<='9') digit=unsigned(*text-'0');
    else if (*text>='a'&&*text<='f') digit=unsigned(*text-'a'+10);
    else if (*text>='A'&&*text<='F') digit=unsigned(*text-'A'+10);
    else return false;
    if (value>(UINT64_MAX-digit)/16) return false;
    value=value*16+digit;
  }
  out=value;
  return true;
}
inline bool ResolveAlias(uint64_t rxBase,uint64_t rwBase,uint64_t poolSize,
                         int64_t writeOffset,uint64_t rx,uint64_t bytes,uint64_t& rw) {
  rw=0;
  if (!rxBase||!rwBase||!poolSize||!rx||!bytes||
      rxBase%NativePage||rwBase%NativePage||poolSize%NativePage||rx%NativePage||
      poolSize>UINT64_MAX-rxBase||poolSize>UINT64_MAX-rwBase)
    return false;
  // Independent full ranges, no overlap; offset can be positive or negative.
  if (rxBase<rwBase+poolSize && rwBase<rxBase+poolSize) return false;
  if (!writeOffset) return false;
  if (rwBase>rxBase) {
    const auto diff=rwBase-rxBase;
    if (diff>uint64_t(INT64_MAX)||writeOffset!=int64_t(diff)) return false;
  } else {
    const auto diff=rxBase-rwBase;
    if (diff>uint64_t(INT64_MAX)||writeOffset!=-int64_t(diff)) return false;
  }
  if (rx<rxBase||rx-rxBase>=poolSize||bytes>poolSize-(rx-rxBase))
    return false;
  rw=rwBase+(rx-rxBase); // bounded by validated pool intervals.
  return true;
}
} // namespace MadeiraAOT
