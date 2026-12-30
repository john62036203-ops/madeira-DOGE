// SPDX-License-Identifier: MIT
// Diagnostic only: compare a relocated native FOZ hit with a fresh JIT result.
// No native cache publishing, loading, copying or relocation is performed here.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>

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
} // namespace DogeAotAudit
