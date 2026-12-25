#!/usr/bin/env python3
"""Developer-only host FXCC staging experiment; do NOT apply to production iOS."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
validator = Path(__file__).with_name("fex-aot-fxcc-validate.h")
files = {}
def edit(relative, old, new):
    p = root / relative
    text = files.get(p, p.read_text())
    if text.count(old) != 1:
        raise SystemExit(f"{relative}: expected one anchor, found {text.count(old)}")
    files[p] = text.replace(old, new, 1)

image = "Source/Windows/Common/ImageTracker.cpp"
edit(image, '// SPDX-License-Identifier: MIT\n',
     '// SPDX-License-Identifier: MIT\n#include "fex-aot-fxcc-validate.h"\n')
edit(image, '''    ScopedHandle SectionHandle;
    if (NT_SUCCESS(NtCreateSection(&*SectionHandle, SECTION_MAP_EXECUTE | SECTION_MAP_READ, nullptr, nullptr, PAGE_EXECUTE_READ, SEC_COMMIT,
                                   *FileHandle))) {''',
'''    // This experiment consumes data, never executable file mappings.
    LARGE_INTEGER ExactSize {};
    if (!GetFileSizeEx(*FileHandle, &ExactSize) || ExactSize.QuadPart < 56 ||
        uint64_t(ExactSize.QuadPart) > MadeiraAOT::FileLimit) {
      LogMan::Msg::IFmt("AOT staged preflight rejected file size");
      return;
    }
    ScopedHandle SectionHandle;
    if (NT_SUCCESS(NtCreateSection(&*SectionHandle, SECTION_MAP_READ, nullptr, nullptr, PAGE_READONLY, SEC_COMMIT,
                                   *FileHandle))) {''')
edit(image, '''                                        MEM_RESERVE | MEM_TOP_DOWN, PAGE_EXECUTE_READ))) {

        auto CacheSpan = std::span {static_cast<std::byte*>(LoadAddress), MappedSize};
        auto MappedCache = CTX.GetCodeCache().LoadCache(CacheSpan, ImageInfo.Info, ImageInfo.SectionInfo.FileStartVA);''',
'''                                        MEM_RESERVE | MEM_TOP_DOWN, PAGE_READONLY))) {
        // MappedSize is rounded to a page. Parse only true file length.
        const auto Length = size_t(ExactSize.QuadPart);
        MadeiraAOT::Layout Layout {};
        const auto Base = ImageInfo.SectionInfo.FileStartVA;
        const auto End = ImageInfo.SectionInfo.EndVA;
        if (Length > MappedSize || End <= Base ||
            MadeiraAOT::Validate({static_cast<const uint8_t*>(LoadAddress), Length}, Base, End - Base, Layout) != MadeiraAOT::Error::OK) {
          NtUnmapViewOfSection(NtCurrentProcess(), LoadAddress);
          LogMan::Msg::IFmt("AOT staged preflight rejected malformed FXCC");
          return;
        }
        LogMan::Msg::IFmt("AOT staged preflight accepted exact bytes={} blocks={}", Length, Layout.Blocks);
        auto CacheSpan = std::span {static_cast<std::byte*>(LoadAddress), Length};
        auto MappedCache = CTX.GetCodeCache().LoadCache(CacheSpan, ImageInfo.Info, ImageInfo.SectionInfo.FileStartVA);''')
edit(image, '''      CTX.GetCodeCache().EnableLoadedSection(nullptr, *AOTImage->second.CacheFile, ImageInfo->SectionInfo);''',
'''      if (!CTX.GetCodeCache().EnableLoadedSection(nullptr, *AOTImage->second.CacheFile, ImageInfo->SectionInfo)) {
        LogMan::Msg::IFmt("AOT staged finalization failed; ordinary JIT remains available");
        AOTImages.erase(AOTImage);
      }''')

core = "FEXCore/Source/Interface/Core/CodeCache.cpp"
edit(core, '''  FEXCORE_PROFILE_SCOPED("EnableLoadedSection");

  // Read block list from cache file''',
'''  FEXCORE_PROFILE_SCOPED("EnableLoadedSection");

#if defined(_WIN32) && defined(_M_ARM64EC) && !defined(FEX_IOS_HOST)
  // The caller has validated this exact immutable, read-only file span
  // and bounded CodeBuffer size. All relocation writes target ordinary
  // data memory; no lookup mapping is published yet. Only host test.
  if (Code.CodeBuffer.empty() || Code.CodeBuffer.size_bytes() != Code.CodeBufferInFile.size_bytes() ||
      Code.CodeBuffer.size_bytes() > 8 * 1024 * 1024 ||
      Code.LoadedPages.size() != Code.PageRelocationRanges.size() ||
      std::any_of(Code.LoadedPages.begin(), Code.LoadedPages.end(), [](bool Loaded) { return Loaded; })) {
    return false;
  }
  fextl::vector<std::byte> Staging(Code.CodeBufferInFile.begin(), Code.CodeBufferInFile.end());
  for (auto [Offset, Count] : Code.PageRelocationRanges) {
    if (Offset > Code.MappedFile.size_bytes() ||
        Count > (Code.MappedFile.size_bytes() - Offset) / sizeof(CPU::Relocation)) {
      return false;
    }
    auto Relocations = std::span {reinterpret_cast<const CPU::Relocation*>(Code.MappedFile.data() + Offset), Count};
    if (!ApplyCodeRelocations(Code.GuestBase, std::span<std::byte>{Staging}, Relocations, false)) {
      return false;
    }
  }
  // ARM64EC host allocation is writable/executable as upstream expects.
  // This memcpy is NOT valid for Madeira iOS; its production path must
  // obtain the actual RW alias and use the coordinated kernel flush.
  memcpy(Code.CodeBuffer.data(), Staging.data(), Staging.size());
  ARMEmitter::Emitter::ClearICache(Code.CodeBuffer.data(), Staging.size());
  std::fill(Code.LoadedPages.begin(), Code.LoadedPages.end(), true);
  LogMan::Msg::IFmt("AOT staged finalization complete before publication: bytes={}", Staging.size());
#endif

  // Read block list from cache file''')
edit(core, '''    FinalizeCodePages(Code, Range);
  }

  if (EnableCodeCacheValidation)''',
'''#if !defined(_WIN32) || !defined(_M_ARM64EC) || defined(FEX_IOS_HOST)
    FinalizeCodePages(Code, Range);
#else
    (void)Range; // host probe finalized eagerly before publishing
#endif
  }

  if (EnableCodeCacheValidation)''')
# Move selection of ranges out of the host probe entirely: all pages already
# finalized and SelectCodeRangeToFinalize expects unloaded pages.
edit(core, '''    auto Range = SelectCodeRangeToFinalize(Code, 0, Code.CodeBuffer.size_bytes() / Utils::FEX_PAGE_SIZE);
#if !defined(_WIN32) || !defined(_M_ARM64EC) || defined(FEX_IOS_HOST)
    FinalizeCodePages(Code, Range);
#else
    (void)Range; // host probe finalized eagerly before publishing
#endif''',
'''#if !defined(_WIN32) || !defined(_M_ARM64EC) || defined(FEX_IOS_HOST)
    auto Range = SelectCodeRangeToFinalize(Code, 0, Code.CodeBuffer.size_bytes() / Utils::FEX_PAGE_SIZE);
    FinalizeCodePages(Code, Range);
#endif''')
for p,s in files.items():
    p.write_text(s)
(root / "Source/Windows/Common/fex-aot-fxcc-validate.h").write_bytes(validator.read_bytes())
print("host staged AOT smoke patches applied (not iOS runtime)")
