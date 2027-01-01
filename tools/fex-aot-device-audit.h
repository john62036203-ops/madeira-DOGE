// SPDX-License-Identifier: MIT
// Diagnostic only: compare a relocated native FOZ hit with a fresh JIT result.
// No native cache publishing, loading, copying or relocation is performed here.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>
#include <array>

namespace DogeAotAudit {
enum class Result { Equal, Bounds, Size, Bytes, Entries, Pages };
inline const char* Name(Result r) {
  switch (r) {
    case Result::Equal: return "equal";
    case Result::Bounds: return "bounds";
    case Result::Size: return "size";
    case Result::Bytes: return "bytes";
    case Result::Entries: return "entries";
    case Result::Pages: return "pages";
  }
  return "invalid";
}

template<typename CodeHit, typename Compiled, typename Pages>
Result Compare(const CodeHit& hit, const Compiled& live, const Pages& pages) {
  constexpr size_t MaxBytes = 1024 * 1024, MaxEntries = 256, MaxPages = 256;
  if (!live.BlockBegin || !live.Size || live.Size > MaxBytes ||
      hit.HostCode.empty() || hit.HostCode.size() > MaxBytes ||
      hit.EntryPointRIPs.empty() || hit.EntryPointRIPs.size() > MaxEntries ||
      live.EntryPoints.size() > MaxEntries ||
      hit.GuestPages.empty() || hit.GuestPages.size() > MaxPages ||
      pages.empty() || pages.size() > MaxPages)
    return Result::Bounds;
  if (hit.HostCode.size() != live.Size) return Result::Size;
  if (hit.EntryPointRIPs.size() != hit.EntryPointHostOffsets.size() ||
      hit.EntryPointRIPs.size() != live.EntryPoints.size()) return Result::Entries;
  const auto base = reinterpret_cast<uintptr_t>(live.BlockBegin);
  if (base > UINTPTR_MAX - live.Size) return Result::Bounds;
  for (size_t i = 0; i < hit.EntryPointRIPs.size(); ++i) {
    const auto entry = hit.EntryPointRIPs[i];
    for (size_t j = 0; j < i; ++j) if (hit.EntryPointRIPs[j] == entry) return Result::Entries;
    const auto found = live.EntryPoints.find(entry);
    if (found == live.EntryPoints.end() || !found->second) return Result::Entries;
    const auto addr = reinterpret_cast<uintptr_t>(found->second);
    if (addr < base || addr - base >= live.Size ||
        hit.EntryPointHostOffsets[i] != addr - base) return Result::Entries;
  }
  if (hit.GuestPages.size() != pages.size()) return Result::Pages;
  for (size_t i = 0; i < hit.GuestPages.size(); ++i) {
    const auto page = hit.GuestPages[i];
    if (page & 4095) return Result::Pages;
    for (size_t j = 0; j < i; ++j) if (hit.GuestPages[j] == page) return Result::Pages;
    bool present = false;
    for (const auto livePage : pages) if (livePage == page) { present = true; break; }
    if (!present) return Result::Pages;
  }
  return std::memcmp(hit.HostCode.data(), live.BlockBegin, live.Size)
         ? Result::Bytes : Result::Equal;
}

enum class RelocKind { Literal, MoveWindow };
struct RelocRange { size_t Offset, Width; RelocKind Kind; };
struct Detail {
  bool Valid = false, RelocsValid = true, TailValid = false;
  size_t ByteCount = 0, LiteralCount = 0, MoveWindowCount = 0, TailCount = 0, OtherCount = 0;
  std::array<size_t, 8> FirstOffsets {};
  size_t FirstCount = 0;
  size_t LiveOnly = 0, CachedOnly = 0, LivePageCount = 0, CachedPageCount = 0;
  uint64_t FirstLiveOnly = 0, FirstCachedOnly = 0;
};

// Diagnostic classification ONLY: no differences are accepted or masked.
// MoveWindow is a possible four-instruction relocation, not semantic parity.
template<typename CodeHit, typename Compiled, typename Pages>
Detail Explain(const CodeHit& hit, const Compiled& live, const Pages& pages,
               std::span<const RelocRange> ranges, size_t tail, size_t tailSize,
               bool completeRanges = true) {
  Detail d;
  constexpr size_t MaxBytes = 1024 * 1024, MaxPages = 256, MaxRanges = 256;
  if (!live.BlockBegin || !live.Size || live.Size > MaxBytes ||
      hit.HostCode.size() != live.Size || hit.GuestPages.empty() ||
      pages.empty() || hit.GuestPages.size() > MaxPages || pages.size() > MaxPages)
    return d;
  d.Valid = true;
  d.RelocsValid = completeRanges && ranges.size() <= MaxRanges;
  if (d.RelocsValid) for (const auto& r : ranges) {
    if (r.Offset > live.Size || r.Width > live.Size - r.Offset ||
        (r.Kind == RelocKind::Literal ? r.Width != 8 : r.Width != 16)) {
      d.RelocsValid = false; break;
    }
  }
  d.TailValid = tail >= sizeof(uint32_t) && tail <= live.Size &&
                tailSize && tailSize <= live.Size - tail;
  for (size_t i = 0; i < live.Size; ++i) {
    if (hit.HostCode[i] == live.BlockBegin[i]) continue;
    if (d.FirstCount < d.FirstOffsets.size()) d.FirstOffsets[d.FirstCount++] = i;
    ++d.ByteCount;
    bool literal = false, move = false;
    if (d.RelocsValid) for (const auto& r : ranges) {
      if (i >= r.Offset && i - r.Offset < r.Width) {
        if (r.Kind == RelocKind::Literal) literal = true; else move = true;
      }
    }
    if (literal) ++d.LiteralCount;
    else if (move) ++d.MoveWindowCount;
    else if (d.TailValid && i >= tail) ++d.TailCount;
    else ++d.OtherCount;
  }
  d.LivePageCount = pages.size();
  d.CachedPageCount = hit.GuestPages.size();
  for (const auto p : pages) {
    bool found = false;
    for (const auto q : hit.GuestPages) if (p == q) { found = true; break; }
    if (!found) { if (!d.LiveOnly) d.FirstLiveOnly = p; ++d.LiveOnly; }
  }
  for (const auto p : hit.GuestPages) {
    bool found = false;
    for (const auto q : pages) if (p == q) { found = true; break; }
    if (!found) { if (!d.CachedOnly) d.FirstCachedOnly = p; ++d.CachedOnly; }
  }
  return d;
}

} // namespace DogeAotAudit
