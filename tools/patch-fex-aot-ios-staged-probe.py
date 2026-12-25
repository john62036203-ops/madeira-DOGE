#!/usr/bin/env python3
"""Build-only disposable integration. No AOT import/execute, no app DLL output."""
from pathlib import Path
import sys, subprocess
root=Path(sys.argv[1])
tools=Path(__file__).parent
subprocess.run([sys.executable,str(tools/"patch-fex-aot-staged-smoke.py"),str(root)],check=True)
core=root/"FEXCore/Source/Interface/Core/CodeCache.cpp"
s=core.read_text()
def replace(text,old,new):
    assert text.count(old)==1, f"anchor count {text.count(old)}: {old}"
    return text.replace(old,new,1)
s=replace(s,"#include <fstream>","#include <fstream>\n#include \"fex-aot-ios-copy.h\"")
s=replace(s,"#if defined(_WIN32) && defined(_M_ARM64EC) && !defined(FEX_IOS_HOST)\n  // The caller",
          "#if defined(_WIN32) && defined(_M_ARM64EC)\n  // The caller")
s=replace(s,"  memcpy(Code.CodeBuffer.data(), Staging.data(), Staging.size());\n  ARMEmitter::Emitter::ClearICache(Code.CodeBuffer.data(), Staging.size());",
'''#ifdef FEX_IOS_HOST
  if (!MadeiraAOT::CopyToOwnedRX(Code.CodeBuffer.data(), Staging)) {
    // Nothing can dispatch to this allocation yet. The caller removes it
    // via the existing MappedCodeCacheFile ownership/destructor path.
    return false;
  }
#else
  memcpy(Code.CodeBuffer.data(), Staging.data(), Staging.size());
  ARMEmitter::Emitter::ClearICache(Code.CodeBuffer.data(), Staging.size());
#endif''')
s=replace(s,"#if !defined(_WIN32) || !defined(_M_ARM64EC) || defined(FEX_IOS_HOST)\n    auto Range",
          "#if !defined(_WIN32) || !defined(_M_ARM64EC)\n    auto Range")
core.write_text(s)
for h in ("fex-aot-ios-alias.h","fex-aot-ios-copy.h"):
    (core.parent/h).write_bytes((tools/h).read_bytes())
# Explicitly disable mapped file imports in this disposable iOS build:
# the exact producer identity and live image-code checks do not exist yet.
image=root/"Source/Windows/Common/ImageTracker.cpp"
s=image.read_text()
s=replace(s,"void ImageTracker::LoadAOTImages(MappedImageInfo& ImageInfo) {",
'''void ImageTracker::LoadAOTImages(MappedImageInfo& ImageInfo) {
#ifdef FEX_IOS_HOST
  // Build-only gate. NEVER accept a host-produced FXCC on iOS.
  (void)ImageInfo;
  return;
#endif''')
image.write_text(s)
print("iOS staged copy compile probe applied; file import disabled")
