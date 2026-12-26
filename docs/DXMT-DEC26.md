# DXMT small upstream repair batch (2026-12-26)

Pinned DXMT: db546ee466ad50ec6463edb5fa183de11db43761 (willfaust/dxmt).
No submodule bump, no game assets, no changes to saves or AOT.

- Shader call return lifetime: original [DXMT 9839e55](https://github.com/3Shain/dxmt/commit/9839e55f98d4aca103957ee4132d6395a325a9ed), Feifan He (CodeWeavers). Save the return point before replacing the variant, avoiding the stale pointer. Built into source airconv.
- Clear mip dimensions: original [DXMT f9beaea](https://github.com/3Shain/dxmt/commit/f9beaea30b95c14e9ad76546e4a9bd9b726205c3), Feifan He. Use the actual texture view's mip width/height for both color and depth clears. The pinned Texture already implements these methods. The arm64ec source D3D11 DLL remains optional (env.MADEIRA_D3D11_SRC = 1); the unchanged prebuilt default DLL does not acquire this DXMT context change. The source-built i386 path also receives the repair. Credit and existing component licenses retained.
- Optional headroom-zero = 1 (default 0), inspired by Madeira 0.3.6 [0092](https://github.com/willfaust/Madeira/blob/f19336c12d44a7b64ec0af8f75cab0bdab47aa26/build/dxmt-patches/0092-dxmt-headroom-zero.patch), credited there to the BCD fork by thebcd69. A zero metric after a positive local sample and a valid footprint is reported as pressure, not unavailable; remote mode is unchanged. This is important because the real DXMT mip policy treats the unavailable sentinel as permanent and never requeries; zero is pressure. Only affects the existing automatic mip clamp if enabled. May reduce texture quality during severe pressure, not a universal FF7/D3D12 optimization. Off preserves old behavior.
- These are correctness/compatibility candidates, not measured FPS gains. Reentrant ResizeTarget, vertex slot counts, and FEX allocator changes are separate candidates needing actual lifetime/ABI review.

Local tests run against exact pinned files: atomic preflight of all anchors and idempotency, extracted actual patched C/C++ logic plus actual DXMT mip policy under ASan/UBSan. Full macOS/iOS build and device game testing are separate gates.
