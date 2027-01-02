# Madeira 0.3.35 compatibility backport (scoped candidate)

Source: official 0.3.35 source archive (SHA-256 b15d4428412543d6f356cb6626258f4e82b0ede52482295739ef65a83e2960b9), [release](https://github.com/willfaust/Madeira/releases/tag/v0.3.35). Compared against 0.3.31 archive (SHA-256 595ce7431fe72b91d85f720c8de7fba079d3d3a2a0b2d42586d7aeff63156483).

The build tag points at the old documentation commit, not the actual build tree; SOURCE-INFO identifies 335 as 4ea527b1e72c552fb6277557c91ab24cd3cd0755 plus local patches. DOGE baseline 17ae8d53e17e7cfac95dba8d78b81d3cec80f7e6 (#976), rebased without changing the diagnostic.

Two narrow adaptations of upstream d3d12-dxbc-draw and metal-tex-guard:
- Root SRV/UAV buffer length derived from a live buffer's remaining bytes, clamped at 0xfffffffc, rejecting non-buffer or out-of-range descriptors. Opt-in `env.MADEIRA_D3D12_ROOT_BUF_LEN = 1` initially; no default behavior change.
- Texture dimension/mip bounds guard on by default before footprint arithmetic and Metal resource creation (including NV12 splitting). `env.MADEIRA_D3D12_TEX_LIMITS = 0` reverts this guard. Valid descriptors retain the existing behavior.

Do NOT port the 0..7 shader binding indices blindly. DOGE's pinned DXMT db546ee466ad50ec6463edb5fa183de11db43761 declares CB/argument buffers at 29/30, tessellation 27/28; upstream 335 DXMT 0446d1a481125e983aeb7e2cc3a46a48fe7570ba uses 0..7. DOGE already has its own shader-type-aware cube/1D view fixes. No change to compiler, shader cache, FEX, UI, custom allocation policy, or runtime pins. The companion RG32 atomic guard for A16 and older requires separate review; not included. No claim these changes resolve FF7's RenderThread timeout, which has a separate UCRT copy diagnosis.

Validation: host extraction C ASan/UBSan with 4 switch combinations, live-buffer bounds and invalid texture boundaries. Re-run `python3 tests/host/check-doge-upstream-0335.py` from source. Actual cross-build and packaged marker checks are mandatory for release. Real game behavior is not yet verified.

Upstream credit retained: Madeira contributors for d3d12-dxbc-draw and metal-tex-guard; source has the repository license and exception. Preserve #976 for the separate FF7 timeout diagnostic.
