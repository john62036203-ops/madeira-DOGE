# Device CPU parity probe (not AOT)
This small self-owned AMD64 Windows executable exercises 128 different non-inline
integer functions, no GPU, game assets, network, native caches, or permissions.
The exact checksums are independently calculated in reference.py. A correct run
shows PASS, f6f20020 for the first 128 calls and 728db13a for each 32768-call warm
pass. It writes doge-cpu-probe-result.txt next to the executable if writable
and shows a dialog. Close the dialog to exit; --no-dialog is for native CI.

Once verified by Windows CI, extract the **verified** artifact, add the executable
to Madeira as a separate game, launch the same binary on the same iPhone, same
runtime and settings. Keep each result and the full Madeira log. Run twice with
FEX disk cache OFF, then twice ON using the same per-game path (cold and warm).
No deletion of user game cache, no change to FF7. If the app cannot launch this
small executable or show the result, capture the log instead of assuming PASS.

This isolates cold first-use vs steady execution and correctness. It does not
measure game FPS, GPU memory, app startup, or overall x86 instructions translated.
Compare like phases; never compare the raw milliseconds of 128 calls against
32768 calls. Log FEX compilation/cache hit counts and process footprint
separately. Run with comparable thermal conditions. It is a baseline for a
future on-device producer/consumer AOT test, NOT a replacement or proof of AOT.
No AOT import is enabled; existing runtime is untouched.
