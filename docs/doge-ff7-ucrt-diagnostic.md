# FF7 UCRT copy diagnostic (default off)

Based on the independently tested decoder on research/ucrt-memmove-arm64 revision a38dade06a6c8311aaa1bc495027a09c98999246; staged on the exact UI-only baseline 1ea5179318959f0a6e29ce556f49ded05d0dde2d. No CRT replacement, FEX change, ARM64EC ABI change or global timeout suppression.

For one targeted FF7 reproduction only, add `env.MADEIRA_DIAG_UCRT_COPY = 1` to its existing madeira.cfg. Preserve other settings and saves. The existing thread-stack sampler emits at most 64 records gated to the exact UCRT exported module and six known instruction words at RVA 0x62b5c. The log reports aligned vector-loop bytes, remaining bytes and scalar tail, with a non-unique endpoint correlation tag. It does not read guest data, record raw addresses or add thread suspensions. A missing marker in a device sample means the exact recognition path wasn't hit, not that no copying occurred. Remove the flag after the test.

The current #973 log repeatedly samples UCRT memmove but identical UCRT code is in #966, so this is not proof of the root cause or a fix for the render timeout. Actual build and device reproduction are required. The host decoder passed 6144 phase/size combinations and eight malformed inputs on native aarch64 and x86; package gate requires the diagnostic marker in the app binary.
