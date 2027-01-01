#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <limits>
#include <span>

namespace DogeAotReconcile {
// Only RELOC_GUEST_PATCHABLE_DATA_MOVE uses this bit. RIP and CRC sizes
// keep the upstream representation.
constexpr uint8_t ZeroExtend = 0x80;
constexpr bool ValidWidth(uint8_t n) { return n == 1 || n == 2 || n == 4 || n == 8; }
constexpr uint8_t EncodeWidth(uint8_t width, bool signExtend) {
  return width | ((!signExtend && width < 8) ? ZeroExtend : 0);
}
inline bool ReadLiteral(const void* address, uint8_t encoded, uint64_t& value) {
  const auto width = uint8_t(encoded & ~ZeroExtend);
  if (!ValidWidth(width) || (width == 8 && (encoded & ZeroExtend))) return false;
  value = 0;
  std::memcpy(&value, address, width);
  if (!(encoded & ZeroExtend) && width < 8) {
    const auto sign = uint64_t{1} << (width * 8 - 1);
    value = (value ^ sign) - sign;
  }
  return true;
}
constexpr uint64_t PageSize = 4096;
constexpr uint64_t PageMask = PageSize - 1;
constexpr uint32_t MaxPages = 4096;
constexpr int64_t MaxPageNumber = std::numeric_limits<uint64_t>::max() / PageSize;
inline bool EncodePage(uint64_t rip, uint64_t page, int64_t& delta) {
  if (page & PageMask) return false;
  delta = int64_t(page / PageSize) - int64_t(rip / PageSize);
  return true;
}
inline bool DecodePage(uint64_t rip, int64_t delta, uint64_t& page) {
  const auto base = int64_t(rip / PageSize);
  if (delta < -base || delta > MaxPageNumber - base) return false;
  page = uint64_t(base + delta) * PageSize;
  return true;
}
// Exact page list from decoder; retain conservative lookahead pages.
inline bool ReadPages(uint64_t rip, uint32_t storedOffset, std::span<const uint8_t> raw,
                      std::span<uint64_t> pages) {
  if (storedOffset != (rip & PageMask) || pages.empty() || pages.size() > MaxPages ||
      raw.size() != pages.size() * sizeof(int64_t)) return false;
  bool hasEntry = false;
  for (size_t i = 0; i < pages.size(); ++i) {
    int64_t delta;
    std::memcpy(&delta, raw.data() + i * sizeof(delta), sizeof(delta));
    if (!DecodePage(rip, delta, pages[i]) || (i && pages[i] <= pages[i-1])) return false;
    hasEntry |= pages[i] == (rip & ~PageMask);
  }
  return hasEntry;
}
inline bool CoversExtent(uint64_t rip, uint32_t offset, uint32_t length,
                         std::span<const uint64_t> pages) {
  if (!length) return true;
  if (offset > std::numeric_limits<uint64_t>::max() - rip) return false;
  const auto start = rip + offset;
  if (length - 1 > std::numeric_limits<uint64_t>::max() - start) return false;
  const auto first = start / PageSize;
  const auto last = (start + length - 1) / PageSize;
  if (last - first >= MaxPages) return false;
  for (auto p = first; p <= last; ++p)
    if (!std::binary_search(pages.begin(), pages.end(), p * PageSize)) return false;
  return true;
}
}
