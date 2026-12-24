#!/usr/bin/env python3
"""FEX ARM64EC: MADEIRA_FEX_READFILE_FAST=1 (default off): file reads into plain data skip the code locks.

BTCpu64NotifyReadFile runs before every NtReadFile of a 64-bit program. It takes
ThreadCreationMutex and CodeInvalidationMutex exclusively, asks the tracker
whether the buffer overlaps writable code (RWXIntervals), and for nearly every
read the answer is no and both locks are dropped again before the read starts.
The exclusive CodeInvalidationMutex waits for every thread that is compiling
and holds up every thread that wants to compile, once per read.

With the switch on, a summary that never forgets answers first: one bit per
64 KB of address space, set (before the list changes) each time a range enters
RWXIntervals, never cleared. A buffer whose 64 KB pages have no bit was never
writable code, which is what the locked query would have answered, so the hook
returns without the locks. Any set bit, a null/empty/huge/wrapping range, or a
tracker whose summary overflowed takes the locked path as before. Bits alias
every 64 GB and stay set after an unmap; both only cost a locked query.

Unset or 0: the hook is unchanged. The summary is still recorded (one atomic OR
per RWX insert, 128 KB of zero-filled storage in the tracker) so it is complete
whenever the switch is on. Read in ProcessInit after the CRT is up; a
[fex-readfile-fast] line says when it is on.

The idea is BCD 0.1.1023's build-only ReadFile experiment (BCD_FEX_READFILE_RWX,
off in its release builds); this is the no-history half only, written for this
fork's FEX, as a run-time switch.

madeira-doge fork-local build patch (tools/build-xtajit64.sh); not a contribution to FEX.
Usage: patch-fex-ios-readfile-fast.py FEX
Idempotent; fails by name when an anchor moved (nothing is written then).
"""
import sys
from pathlib import Path

MARK = "madeira-doge readfile-fast"
HEADER = "Source/Windows/Common/InvalidationTracker.h"
MODULE = "Source/Windows/ARM64EC/Module.cpp"

OLD_LIST = "  FEXCore::IntervalList<uint64_t> RWXIntervals;\n"
NEW_LIST = """  // %(m)s (tools/patch-fex-ios-readfile-fast.py): RWXIntervals plus a summary of every range
  // that was ever inserted. One bit per 64 KB (a multiple of the 4 KB and 16 KB SMC granules), set
  // before the list changes and never cleared. Private base: a use of the list that would get
  // around Insert does not compile.
  class MadeiraRWXList final : private FEXCore::IntervalList<uint64_t> {
    using List = FEXCore::IntervalList<uint64_t>;
    static constexpr uint64_t Words = 1ULL << 14;   // 2^20 bits: addresses 64 GB apart share a bit
    std::atomic<uint64_t> Bits[Words] {};
    std::atomic<bool> Overflowed {false};

    // Pages First..Last (64 KB units), the bits of them that fall in word number Word.
    static uint64_t WordMask(uint64_t First, uint64_t Last, uint64_t Word) {
      const uint64_t Lo = (First >> 6) == Word ? (First & 63) : 0;
      const uint64_t Hi = (Last >> 6) == Word ? (Last & 63) : 63;
      return (~0ULL << Lo) & (~0ULL >> (63 - Hi));
    }

  public:
    using List::Clear;
    using List::Empty;
    using List::Query;
    using List::Remove;
    using List::begin;
    using List::end;

    void Insert(List::Interval Range) {
      if (Range.Offset != Range.End) {
        const uint64_t First = Range.Offset >> 16;
        const uint64_t Last = (Range.End - 1) >> 16;
        if (Range.End < Range.Offset || Last - First >= Words * 64) {
          Overflowed.store(true);
        } else {
          for (uint64_t Word = First >> 6; Word <= (Last >> 6); ++Word) {
            Bits[Word %% Words].fetch_or(WordMask(First, Last, Word));
          }
        }
      }
      List::Insert(Range);
    }

    // false: no byte of [Address, Address + Size) was ever in the list. true: look under the lock.
    bool MayHoldCode(uint64_t Address, uint64_t Size) const {
      if (!Address || !Size || Size > (16ULL << 20) || Size > ~0ULL - Address || Overflowed.load()) {
        return true;
      }
      const uint64_t First = Address >> 16;
      const uint64_t Last = (Address + Size - 1) >> 16;
      for (uint64_t Word = First >> 6; Word <= (Last >> 6); ++Word) {
        if (Bits[Word %% Words].load() & WordMask(First, Last, Word)) {
          return true;
        }
      }
      return false;
    }
  } RWXIntervals;

public:
  // %(m)s: lock-free; see MadeiraRWXList::MayHoldCode.
  bool MadeiraMayHoldCode(uint64_t Address, uint64_t Size) const {
    return RWXIntervals.MayHoldCode(Address, Size);
  }

private:
""" % {"m": MARK}

OLD_HOOK = """  if (!InvalidationTracker || !ThreadState) {
    return;
  }

  ThreadCreationMutex.lock();
"""
NEW_HOOK = """  if (!InvalidationTracker || !ThreadState) {
    return;
  }

  // %s: a buffer that was never writable code needs neither lock (what the locked query would answer).
  if (MadeiraFexReadFileFast &&
      !InvalidationTracker->MadeiraMayHoldCode(reinterpret_cast<uint64_t>(Address), static_cast<uint64_t>(Size))) {
    return;
  }

  ThreadCreationMutex.lock();
""" % MARK

HOOK_HEAD = "void BTCpu64NotifyReadFile(HANDLE Handle, void* Address, SIZE_T Size, BOOL After, NTSTATUS Status) {\n"
INIT_HEAD = "NTSTATUS ProcessInit() {\n"
NEW_INIT_HEAD = ("// %s: MADEIRA_FEX_READFILE_FAST=1 (read in ProcessInit); false = the hook as before.\n"
                 "static bool MadeiraFexReadFileFast = false;\n\n" % MARK) + INIT_HEAD

OLD_INIT = "  FEX::Windows::Logging::Init();\n"
NEW_INIT = """  FEX::Windows::Logging::Init();
  {   // %s
    const char* ReadFastEnv = getenv("MADEIRA_FEX_READFILE_FAST");
    MadeiraFexReadFileFast = ReadFastEnv && ReadFastEnv[0] == '1';
    if (MadeiraFexReadFileFast) {
      LogMan::Msg::IFmt("[fex-readfile-fast] MADEIRA_FEX_READFILE_FAST=1: file reads into memory that was never writable code skip the code locks");
    }
  }
""" % MARK


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip().splitlines()[-2])
    root = Path(sys.argv[1])
    hp, mp = root / HEADER, root / MODULE
    h, m = hp.read_text(), mp.read_text()
    if MARK in h and MARK in m:
        print("FEX: readfile-fast already patched")
        return 0
    if MARK in h or MARK in m:
        sys.exit("patch-fex-ios-readfile-fast: half applied (one of the two files carries the mark)")
    for what, text, old in (("RWXIntervals member", h, OLD_LIST), ("the read hook's early return", m, OLD_HOOK),
                            ("BTCpu64NotifyReadFile", m, HOOK_HEAD), ("ProcessInit", m, INIT_HEAD),
                            ("ProcessInit's Logging::Init", m, OLD_INIT)):
        if text.count(old) != 1:
            sys.exit("patch-fex-ios-readfile-fast: %s not found once (%d times; FEX changed)" % (what, text.count(old)))
    if "#include <atomic>" not in h:
        sys.exit("patch-fex-ios-readfile-fast: InvalidationTracker.h does not include <atomic>")
    # the private base must cover every use of the list: only these members may be called on it
    import re
    used = set()
    for f in ("Source/Windows/Common/InvalidationTracker.cpp", HEADER, MODULE):
        used |= set(re.findall(r"\bRWXIntervals\s*\.\s*(\w+)", (root / f).read_text()))
    extra = used - {"Insert", "Remove", "Query", "Clear", "Empty", "begin", "end"}
    if extra:
        sys.exit("patch-fex-ios-readfile-fast: RWXIntervals is used through %s, which the summary does not cover" % ", ".join(sorted(extra)))
    if re.search(r"[(,&]\s*RWXIntervals\s*[,)]", (root / "Source/Windows/Common/InvalidationTracker.cpp").read_text()):
        sys.exit("patch-fex-ios-readfile-fast: RWXIntervals is passed whole to a function")
    h = h.replace(OLD_LIST, NEW_LIST)
    m = m.replace(OLD_HOOK, NEW_HOOK).replace(INIT_HEAD, NEW_INIT_HEAD).replace(OLD_INIT, NEW_INIT)
    hp.write_text(h)
    mp.write_text(m)
    print("FEX ARM64EC: file reads into never-RWX memory skip the code locks, opt-in with MADEIRA_FEX_READFILE_FAST=1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
