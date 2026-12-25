// SPDX-License-Identifier: MIT
#pragma once
#include "fex-aot-ios-alias.h"
#include <FEXCore/Utils/DualMap.h>
#include <cstdlib>
#include <cstring>
#include <span>
#include <cstddef>

extern "C" long NtFlushInstructionCache(void* Handle,const void* Addr,unsigned long long Size);

namespace MadeiraAOT {
// Caller owns the newly allocated RX buffer, which has never been published.
// Staging is ordinary data outside both pool aliases. False means do not
// publish; caller must release the allocation using its normal allocator.
inline bool CopyToOwnedRX(void* ownedRX,std::span<const std::byte> staging) {
  static_assert(sizeof(uintptr_t)==8);
  uint64_t rxBase,rwBase,poolSize,rw;
  const auto len=staging.size();
  if (!ownedRX||!staging.data()||!len||len>8*1024*1024||
      !ParseHex(std::getenv("WINE_IOS_JIT_RX"),rxBase)||
      !ParseHex(std::getenv("WINE_IOS_JIT_RW"),rwBase)||
      !ParseHex(std::getenv("WINE_IOS_JIT_SIZE"),poolSize)||
      !ResolveAlias(rxBase,rwBase,poolSize,FEXCore::DualMap::WriteOffset,
                    reinterpret_cast<uint64_t>(ownedRX),len,rw)) return false;
  const auto src=reinterpret_cast<uint64_t>(staging.data());
  if (src>UINT64_MAX-len ||
      (src<rxBase+poolSize && rxBase<src+len) ||
      (src<rwBase+poolSize && rwBase<src+len)) return false;
  std::memcpy(reinterpret_cast<void*>(rw),staging.data(),len);
  // Use actual FEX/Wine iOS coordinated kernel flush, as FOZ LoadCachedCode.
  return NtFlushInstructionCache(reinterpret_cast<void*>(~0ull),ownedRX,len)==0;
}
} // namespace MadeiraAOT
