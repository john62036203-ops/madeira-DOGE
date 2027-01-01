# AOT stage 2: relocation and invalidation parity
Pinned FEX 2612: 76adaa0f69d5534cd4d6978983d3a165ae39242c. The
self-owned probe in build 968 on iPhone17,2 returned 124/128 exact audit
matches, with three discrepancies confined to patchable ARM64 move windows
and one page-set-only mismatch. The original PE has MOV ecx,0xffffffff at
RVA 0x1275, MOV eax,0xffffffff at 0x42bb, CMP ebx,0xf6f20020 at 0x1489.
The fresh decoder zero-extends these; the old packed relocation reader
always sign-extended them. Persist the decoder's extension mode in the
DATA_MOVE width byte (not RIP/CRC). Cache format D035 rejects old blobs.
The page-only block begins at 0x1fb0 and ends with RET at 0x1ffc. The
decoder conservatively records the next page because MAX_INST_SIZE
crosses the boundary. Cached byte extents omit this page. Persist the
exact sorted decoder pages as page-number deltas, check entry alignment,
require coverage of hashed extents, and restore them before registering
guest ranges. No weakening of the original audit or cache trust gates.
Also correct copying the header-inclusive blob to the LRU: the old copy
started after the header, reading beyond the allocated hit buffer.
Host tests cover width/sign changes (including changing masked values),
invalid widths, page boundaries, ASLR and invalid metadata. Cross-build
and two-pass physical device parity remain separate gates. No FPS or
game compatibility claim; cache reuse remains experimental and opt-in.
