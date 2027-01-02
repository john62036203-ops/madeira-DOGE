#!/usr/bin/env python3
"""Avoid the unused 16 MiB/thread shadow stack in the isolated regular FEX backend.

Only applied after the ARM64EC elision and AV guard overlays. Requires BOTH
the existing immutable elision selection and a separate exact opt-in.
Do not change the guest architectural stack, emitter, or default path.
"""
import sys
from pathlib import Path

HEADER = "Source/Windows/Common/CallRetStack.h"
MARKER = "[DOGE callret no-stack]"

EDITS = (
    (
        "namespace FEX::Windows::CallRetStack {\n",
        """#if defined(FEX_IOS_HOST) && defined(ARCHITECTURE_arm64ec)
// Defined by the regular isolated elision overlay before dispatcher emission.
extern "C" uint32_t IosCallRetStackElided;
#endif

namespace FEX::Windows::CallRetStack {
""",
    ),
    (
        "  // Allocate the call-ret stack with guard pages on both sides\n",
        """#if defined(FEX_IOS_HOST) && defined(ARCHITECTURE_arm64ec)
  /* DOGE: all generated host shadow-stack accesses must already be elided
   * for this process. Never elide on a per-thread basis. Leave the entire
   * guest architectural stack and default shadow-stack path untouched.
   * Null is already the sentinel honored by ResetCallRetStack; the AV
   * recovery overlay does not interpret x17 in an elided module.
   * Keep failure injection on the original allocation path. */
  const char* NoStack = getenv("MADEIRA_FEX_CALLRET_NOSTACK");
  if (IosCallRetStackElided != 0 && NoStack && !strcmp(NoStack, "1") &&
      InjectMode == CallRetInject::None && !Thread->CallRetStackBase) {
    Thread->CurrentFrame->State.callret_sp = 0;
    Thread->CurrentFrame->State.callret_sp_base = 0;
    LogMan::Msg::EFmt("[DOGE callret no-stack] thread init #{} skipped {} bytes of shadow-stack reservation",
                       ThisCall, FEXCore::Core::InternalThreadState::CALLRET_STACK_SIZE);
    return true;
  }
#endif

  // Allocate the call-ret stack with guard pages on both sides
""",
    ),
    (
        "void DestroyThread(FEXCore::Core::InternalThreadState* Thread) {\n",
        """void DestroyThread(FEXCore::Core::InternalThreadState* Thread) {
#if defined(FEX_IOS_HOST) && defined(ARCHITECTURE_arm64ec)
  if (!Thread->CallRetStackBase) return; // DOGE: no shadow allocation to free
#endif
""",
    ),
    (
        "bool HandleAccessViolation(FEXCore::Core::InternalThreadState* Thread, uint64_t Address, uint64_t& CallRetSPReg) {\n",
        """bool HandleAccessViolation(FEXCore::Core::InternalThreadState* Thread, uint64_t Address, uint64_t& CallRetSPReg) {
#if defined(FEX_IOS_HOST) && defined(ARCHITECTURE_arm64ec)
  if (!Thread->CallRetStackBase) return false; // DOGE: no recoverable shadow address
#endif
""",
    ),
)


def patch(s):
    done = [s.count(new) == 1 for _, new in EDITS]
    if all(done):
        return s
    if any(done) or MARKER in s:
        raise ValueError("partial no-stack overlay")
    for old, new in EDITS:
        if s.count(old) != 1:
            raise ValueError("moved no-stack anchor: " + old[:90])
        s = s.replace(old, new, 1)
    return s


def main(root):
    root = Path(root)
    # Do not permit accidental use on the baseline or unguarded backend.
    module = (root / "Source/Windows/ARM64EC/Module.cpp").read_text()
    emitter = (root / "FEXCore/Source/Interface/Core/ArchHelpers/Arm64Emitter.h").read_text()
    core = (root / "FEXCore/Source/Interface/Core/Core.cpp").read_text()
    assert "IosCallRetStackElided == 0 &&" in module
    assert "callret-elide-v1 madeira-bcd enabled=" in module
    assert "return IosCallRetStackElided == 0;" in emitter
    assert "if (!Thread || !Thread->CallRetStackBase)" in core
    assert "if (!CRBase || CRSp < CRBase || CRSp >= CREnd)" in core
    assert "if (crbase != 0 && (crsp < crbase || crsp >= crend))" in core
    path = root / HEADER
    s = path.read_text()
    n = patch(s)
    assert patch(n) == n
    if n != s:
        path.write_text(n)
    print("DOGE regular FEX callret no-stack: " + ("patched" if n != s else "already patched"))


if __name__ == "__main__":
    main(sys.argv[1])
