#!/usr/bin/env python3
"""DXMT_CMDLIST_KEEP_BLOCK: a recycled D3D11 command list keeps one 2 MB CPU block instead of freeing it.

From willfaust/dxmt a4d8ab22 (meshoklv, taken by BCD 0.1.665 as an opt-in). MTLD3D11CommandList::Reset frees every
block of the list's CPU command ring, so the next recording on the recycled list mallocs a new 2 MB block. Wine's heap
serves blocks that large straight from NtAllocateVirtualMemory and frees them with NtFreeVirtualMemory, and on ARM64EC
every such free makes FEX invalidate the range on all guest threads under its code invalidation lock. Dark Souls III
records deferred contexts on its worker threads and did this ~960 times a second.

Upstream adds RingBumpState::free_blocks_keep_first() to dxmt_ring_bump_allocator.hpp. That header is shared with the
pristine libdxmt.a this build links, so here the header stays as it is: the command list's CPU ring gets its own block
allocator type (defined in d3d11_context_impl.cpp) whose blocks, when freed, park one normal-size (2 MB) block in a
per-list slot instead of free(); the next allocate() of that size takes it back. Reset() is unchanged. The effect is
upstream's: at most one 2 MB block survives a recycle, and it is reused by the next recording.

env.DXMT_CMDLIST_KEEP_BLOCK = 1 (any non-empty value other than 0, read once, as upstream): on. Unset or 0: every block
is freed at once, as before. Logged once as [cmdlist-keep].

Applied by tools/build-d3d11-dll.sh to its copy of the sources (argument: that d3d11 directory). Source-built d3d11
only (env.MADEIRA_D3D11_SRC = 1). All or nothing; idempotent; fails by name if an anchor moved.
"""
import pathlib
import sys

PATH = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "dxmt/src/d3d11") / "d3d11_context_impl.cpp"
MARKER = "madeira-doge: cmdlist keep block"

CLASS_ANCHOR = "class MTLD3D11CommandList : public ManagedDeviceChild<ID3D11CommandList> {\n"
HELPER = """/* madeira-doge: cmdlist keep block (tools/patch-dxmt-cmdlist-keep-block.py; willfaust/dxmt a4d8ab22) */
inline bool
madCmdlistKeepBlock() {
  static const bool on = [] {
    const std::string v = env::getEnvVar("DXMT_CMDLIST_KEEP_BLOCK");
    const bool r = !v.empty() && v != "0";
    if (r)
      ERR("[cmdlist-keep] DXMT_CMDLIST_KEEP_BLOCK=", v, " (command lists keep one 2 MB CPU block across recycles)");
    return r;
  }();
  return on;
}

/* HostBufferBlockAllocator with a one-block parking slot per command list. A freed block of the ring's normal size
 * is parked (when the switch is on and the slot is empty) instead of free()d; allocate() of that size takes it back.
 * The slot is shared by the allocator and its blocks, so it outlives whichever goes first. */
class MadKeepHostBufferBlockAllocator {
public:
  struct Slot {
    std::atomic<void *> ptr{nullptr};
    ~Slot() {
      if (void *p = ptr.exchange(nullptr))
        free(p);
    }
  };

  class Block {
  public:
    void *ptr = nullptr;
    size_t size = 0;
    std::shared_ptr<Slot> slot;

    Block() = default;
    Block(const Block &) = delete;
    Block(Block &&move) : ptr(move.ptr), size(move.size), slot(std::move(move.slot)) {
      move.ptr = nullptr;
      move.size = 0;
    };

    ~Block() {
      if (!ptr)
        return;
      if (slot && size == kStagingBlockSizeForDeferredContext && madCmdlistKeepBlock()) {
        void *expected = nullptr;
        if (slot->ptr.compare_exchange_strong(expected, ptr)) {
          ptr = nullptr;
          return;
        }
      }
      free(ptr);
      ptr = nullptr;
    };
  };

  Block
  allocate(size_t block_size) {
    Block block{};
    if (block_size == kStagingBlockSizeForDeferredContext && slot_)
      block.ptr = slot_->ptr.exchange(nullptr);
    if (!block.ptr)
      block.ptr = malloc(block_size);
    block.size = block_size;
    block.slot = slot_;
    return block;
  };

private:
  std::shared_ptr<Slot> slot_ = std::make_shared<Slot>();
};

"""

MEMBER_OLD = "  RingBumpState<HostBufferBlockAllocator, kStagingBlockSizeForDeferredContext, dxmt::null_mutex> cpu_command_allocator;"
MEMBER_NEW = ("  /* madeira-doge: cmdlist keep block */\n"
              "  RingBumpState<MadKeepHostBufferBlockAllocator, kStagingBlockSizeForDeferredContext, dxmt::null_mutex> cpu_command_allocator;")

INCLUDE_OLD = '#include "d3d11_context.hpp"\n'
INCLUDE_NEW = '#include <atomic>   /* madeira-doge: cmdlist keep block */\n#include <memory>\n#include <string>\n' + INCLUDE_OLD


def main():
    src = PATH.read_text()
    if MARKER in src:
        print(f"{PATH}: already patched")
        return 0
    for what, needle in (("command list class", CLASS_ANCHOR), ("cpu_command_allocator member", MEMBER_OLD),
                         ("d3d11_context.hpp include", INCLUDE_OLD)):
        n = src.count(needle)
        if n != 1:
            print(f"{PATH}: anchor '{what}' found {n} times (want 1); not patched", file=sys.stderr)
            return 1
    out = src.replace(INCLUDE_OLD, INCLUDE_NEW, 1)
    out = out.replace(CLASS_ANCHOR, HELPER + CLASS_ANCHOR, 1)
    out = out.replace(MEMBER_OLD, MEMBER_NEW, 1)
    PATH.write_text(out)
    print(f"{PATH}: DXMT_CMDLIST_KEEP_BLOCK (opt-in) added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
