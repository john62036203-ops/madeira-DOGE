# FF7: narrowly scoped bulk-copy placement experiment

Two #960 sessions (128 and 256 KB) timed out while loading; both contained
long samples in the same ARM64EC UCRT memmove loop, not x86 JIT. Exact repo
binary app/Madeira/arm64ec-windows/ucrtbase.dll, Git blob
f79aa9b298cdb17746ebdf2d0d046635e7403796, SHA256
f43f7110434978853c83ba4d66a6d8d718b8ecd544eae2b4063767675eb83e59,
CHPE redirection memmove export RVA 0xa9020 -> ARM64 body 0x627fc.
Hot store at RVA 0x62b68 is stp q0,q1,[x8,#-16], paired 32-byte copy loop
0x62b5c..0x62b70. 256 KB log line33015 x8=0x730d3d0010 lies inside
earlier logged file-backed reservation 0x7307730000+0x7090000 (line27317).
A later adjacent 0x7080000 reservation is also logged. The earlier run has
the same native load/store hotspot. This shows a real copying bottleneck
during the stalls; it does not prove one specific copy caused the timeout
or prove the remaining count, frequency, or source mapping.

Experimental game cfg: env.MADEIRA_SWAP_BULK_ANON_MB=128 (or 256 later,
default off; other values ignored). Only a regular writable game view that
was otherwise eligible for broad swap, of size 112–114 MiB, below FEX's
arena, may remain anonymous. At claim, require pressure normal, real app
room at least 1024 MiB plus budget remaining and system spare at least
768 MiB plus budget remaining. Cumulative reserve budget never replenishes,
even after free. At subsequent fresh eligible commits in exact surviving
view, require current room for commit + margins or stop the exception and
continue ordinary swap behavior. Forget on delete/new reuse or size/base
change; no moving pages, no copying data, no changes to exec permissions,
existing mappings, overlap checks, limit or disk cap. Default path retains
existing behavior. In iOS low memory, guard may deny the exception; that is
intended. One 128 MiB-budget claim would cover the observed 112.56 MiB
reservation; extra resident RAM is not assured or predicted.

Host tests cover exact observed sizes, cumulative caps, default/invalid,
pressure and unknown, split/delete and fallback. The iOS loading duration,
peak footprint, and stability require actual controlled test. Verify log
DOGE bulk kept anonymous / room lost; no marker means no granted exception.
