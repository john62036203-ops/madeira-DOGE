# D3D12 depth lossless compression (experimental)

Opt-in per-game config: `depth-lossless-compress = 1` (default 0; relaunch).
For single-sample, single-layer, single-mip typed D16/D32 depth-only targets, do not request PixelFormatView, enabling Metal to choose lossless texture compression where the GPU/driver supports it. Keep all other usages and formats unchanged, including typeless, stencil, UAV, shared/simultaneous access, color, and multisample resources. The existing shared descriptor builder ensures heap-size queries and resource creation use consistent flags. The setting is immutable after the first eligible target in the process. No changes to resolution or texture content.

Log: `depth-lossless-compress = 1` and `depth-lossless eligible #...` confirm an eligible texture was created, not a measured compression ratio. Apple's docs note bandwidth may decrease, allocation size may slightly increase due to metadata: https://developer.apple.com/documentation/metal/optimizing-texture-data

Host test compiles the real descriptor builder with mocked platform dependencies: 19 checks per config (0, 1, 2, -1), exact off-mode parity, eligibility and immutable setting. Runs with UBSan; build repeats it to confirm idempotence. On-device visual correctness, memory bandwidth and FPS still require A/B validation at the same scene and settings; revert by removing the line and relaunching. No claim of FPS improvement.
