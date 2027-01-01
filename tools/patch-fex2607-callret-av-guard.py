#!/usr/bin/env python3
"""Guard ARM64EC shadow-stack fault recovery when elided.
The actual FEX2612 patch used the same narrow invariant."""
from pathlib import Path
import sys
anchor = '    if (FEX::Windows::CallRetStack::HandleAccessViolation(Thread, FaultAddress, NativeContext->X17)) {'
replacement = '''    // The non-elided paths keep exact recovery. An elided ARM64EC x17 is
    // ABI scratch, never a shadow-stack pointer: do not consume its faults.
    if (
#if defined(FEX_IOS_HOST) && defined(ARCHITECTURE_arm64ec)
        IosCallRetStackElided == 0 &&
#endif
        FEX::Windows::CallRetStack::HandleAccessViolation(Thread, FaultAddress, NativeContext->X17)) {'''
def patch(t):
    if replacement in t:
        assert t.count(replacement)==1
        return t
    assert 'extern "C" uint32_t IosCallRetStackElided;' in t, "elision overlay not applied"
    assert t.count(anchor)==1, "moved regular FEX AV handler"
    return t.replace(anchor,replacement,1)
if __name__=='__main__':
    p=Path(sys.argv[1])/"Source/Windows/ARM64EC/Module.cpp"
    p.write_text(patch(p.read_text()))
    print("regular FEX CALLRET AV guard applied")
