#!/usr/bin/env python3
"""Generate app/Madeira/ConfigCatalog.generated.swift: every option Madeira reads.

Two kinds of option live in Documents/madeira.cfg:
  - plain keys ("vram-mb = 4352"), read through build/madeira_cfg.h
    (madeira_cfg_get/int/bool), the D3D12 runtime (mad_cfg_int_pe/str_pe) or
    the app (MadeiraConfig.get/bool/flag);
  - environment switches ("env.NAME = value"), which the app exports before
    Wine starts; any MADEIRA_*/DXMT_*/MYTHIC_* name the code reads with getenv,
    GetEnvironmentVariable, env::getEnvVar, madeiraSwitch or a flag helper.

The scan covers the tracked sources of this repository and of the wine, DXMT
and FEX submodules. Each option gets its type and default from the reading
call, a subsystem from the file it is read in, and the comment next to the
first read. OVERLAY adds titles and fixed choices for the options that have a
dedicated place in Settings.

    build/tools/gen-config-catalog.py           rewrite the Swift catalog
    build/tools/gen-config-catalog.py --check   exit 1 if it is out of date
"""
import collections, json, os, re, subprocess, sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
OUT = os.path.join(ROOT, "app", "Madeira", "ConfigCatalog.generated.swift")
REPOS = {
    ".": ["build", "app", "madeira-d3d12/src", "madeira-dock/src"],
    "dxmt": ["src"],
    "wine": ["dlls", "server"],
    "FEX": ["Source", "FEXCore/Source"],
}
EXT = (".c", ".h", ".m", ".mm", ".cpp", ".hpp", ".cc", ".swift")
SKIP = ("/host-tests/", "/ffmpeg/", "ConfigCatalog.generated.swift")

CFG = re.compile(r'\b(madeira_cfg_(?:get|int|bool)|mad_cfg_(?:int|str)_pe|'
                 r'MadeiraConfig\.(?:get|bool|flag))\(\s*"([A-Za-z0-9._-]+)"\s*(?:,\s*([^,)]+))?')
ENV = re.compile(r'\b(getenv|GetEnvironmentVariable[AW]?|env::getEnvVar|madeiraSwitch|'
                 r'madeira_switch_for_caller|mad_env_is_zero|flag|envFlag)\(\s*L?"((?:MADEIRA|DXMT|MYTHIC)_[A-Z0-9_]+)"'
                 r'\s*(?:,\s*(?:fallback:|default:)?\s*([^,)]+))?')
BOOL_READERS = {"madeira_cfg_bool", "MadeiraConfig.bool", "MadeiraConfig.flag", "flag", "envFlag",
                "madeiraSwitch", "madeira_switch_for_caller", "mad_env_is_zero"}
INT_READERS = {"madeira_cfg_int", "mad_cfg_int_pe"}

# Titles, kinds and fixed choices for options with a dedicated Settings row.
# "choices" are (value, label); the empty value means "remove the key".
OVERLAY = {
    "static-cbv": {"category": "Direct3D 12", "title": "Constant buffers as the draw was recorded",
                "kind": "int", "default": "0",
                "note": "Default off: the GPU reads every descriptor of a table when it runs. 1: a descriptor table's "
                        "single constant-buffer ranges are read when each draw or dispatch is recorded, as NVIDIA's "
                        "driver and vkd3d-proton do; a game that rewrites one after recording the draw no longer makes "
                        "that draw use another object's constants. Ranges marked VOLATILE stay as before. 2: VOLATILE "
                        "ones too (vkd3d-proton's force_static_cbv). 3: only count the rewrites ([static-cbv] lines). "
                        "Read once per game start."},
    # madeira-doge: the Red Dead Redemption 2 switches ported from Madeira/BCD (2026-12-12); all off by default.
    "env.MADEIRA_RDR2_VA_HOLD": {"category": "Memory & JIT pool", "title": "Hold address space for Red Dead Redemption 2's 8960 MB reserve",
                "kind": "bool", "default": "0",
                "note": "Default off. With the Social Club layout (env.MADEIRA_SC_PA_POOLS = 2) the layout's slots are made "
                        "smaller and [0x75d0000000, 0x7800000000) is held for the one 8960 MB reservation RDR2.exe makes at "
                        "start, which otherwise finds no room. Nothing smaller gets the hold.",
                "sources": ["build/ntdll-unix/virtual_ios.c"]},
    "env.MADEIRA_BAND_CENSUS": {"category": "Debugging / logs", "title": "Log what fills the top of the address space",
                "kind": "bool", "default": "0",
                "note": "Default off. Logging only: [band-census] lines with the periodic slot probe and when a large "
                        "reservation fails.",
                "sources": ["build/ntdll-unix/virtual_ios.c"]},
    "env.MADEIRA_THREAD_STACK_SPILL": {"category": "Memory & JIT pool", "title": "Thread stacks outside a full low band",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: a thread's kernel, emulator and WoW64 stacks, which only ask to be above 4 GB, are "
                        "placed by the kernel when the low band is full instead of failing (Red Dead Redemption 2 froze "
                        "at CreateThread a few minutes into play).",
                "sources": ["build/ntdll-unix/virtual_ios.c"]},
    "env.MADEIRA_SMALL_STACK_EXES": {"category": "Memory & JIT pool", "title": "Programs whose threads keep 2 MB stacks",
                "kind": "text", "default": "",
                "note": "Default empty. Program names separated by ; or , (for example RDR2.exe). Their threads keep a "
                        "2 MB minimum stack reservation instead of the 8 MB every other program gets.",
                "sources": ["build/ntdll-unix/virtual_ios.c"]},
    "fullscreen-window": {"category": "Direct3D 12", "title": "Move the window over the whole screen at full screen",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: when a Direct3D 12 game enters full screen its window is moved over the whole "
                        "monitor; without it full screen is only recorded.",
                "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"]},
    "env.MADEIRA_PRELOAD_DLLS": {"category": "Memory & JIT pool", "title": "DLLs loaded with the Direct3D 12 device",
                "kind": "text", "default": "",
                "note": "Default empty. DLL names separated by ; (for example xinput1_4.dll). They are loaded and pinned "
                        "at the first D3D12CreateDevice call, while the JIT pool still has room; Red Dead Redemption 2 "
                        "loads its controller DLL minutes later, when it no longer fits.",
                "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"]},
    "pso-warm": {"category": "Direct3D 12", "title": "Compile pipelines in the background when the game creates them",
                "kind": "int", "default": "0",
                "note": "Default 0 (off). 1-4: that many background queues compile every lazy render pipeline once when "
                        "the game creates it, so its first draw finds it in Metal's cache. Uses CPU in the background.",
                "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c", "tools/patch-winemetal-pso-warm.py"]},
    "indirect-fast": {"category": "Direct3D 12", "title": "ExecuteIndirect records without per-record setup",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: after the first record of an ExecuteIndirect call the others are encoded "
                        "without repeating the state setup. Not used for count buffers, tessellation or mesh records.",
                "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"]},
    "d3d12-shader-pack": {"category": "Direct3D 12", "title": "Shader cache in two packed files",
                "kind": "bool", "default": "0",
                "note": "Off by default. 1: converted Direct3D 12 shaders are kept in two append-only files instead of one "
                        "file per shader. The loose cache is not imported, so the first start with it on converts again.",
                "sources": ["madeira-d3d12/src/unix/madeira_ir_unix.mm", "madeira-d3d12/src/unix/madeira_sc_pack.c"]},
    "env.MADEIRA_DXGI_BUDGET_EVENTS": {"category": "Direct3D 12", "title": "Video-memory budget change events",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: with env.MADEIRA_DXGI_SRC = 1, a game that registered for video-memory budget "
                        "notifications is told when the budget moves by 32 MB or more, so it asks again and lowers its "
                        "use (Red Dead Redemption 2).",
                "sources": ["tools/patch-dxgi-budget-events.py"]},
    "ring-share": {"category": "Direct3D 12", "title": "Share argument buffers between command lists",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: a command list gives the argument-buffer chunks its replay wrote back as "
                        "soon as the GPU is done with them, instead of keeping them until it is recorded again; "
                        "all lists then share one pool. Red Dead Redemption 2 kept 1.5 GB of them (half of its "
                        "Metal memory) with the switch off."},
    "env.MADEIRA_PIN_GRAPHICS_DLLS": {"category": "Memory & JIT pool", "title": "Keep graphics DLLs loaded",
                "kind": "bool", "default": "0",
                "note": "Default off. On a D3D12 device/probe call, pins already loaded D3D12, DXGI and Wine Metal "
                        "DLLs until normal process shutdown, preventing repeated unload/reload copies. Keeps DLL "
                        "data live; does not recycle executable ranges or change GPU capabilities. Restart the "
                        "session after changing it.",
                "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"]},
    "env.MADEIRA_POOL_RECYCLE_IMAGES": {"category": "Memory & JIT pool", "title": "Images in retired code-buffer space",
                "kind": "bool", "default": "0",
                "note": "Default off. If other image allocations fail, retired region-C code buffers up to 64 MB "
                        "may enter the image freelist after a 3-second grace, executable-page and thread-PC checks. "
                        "Requires pool-low; 64-bit processes only. Live buffers and the pool-low-margin stay unchanged."},
    "mempool-no-window": {"category": "Memory & JIT pool", "title": "Memory pool without standing windows",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: the memory pool's 512 MB regions are not kept mapped as windows (they "
                        "land in the guest band and can leave a game with large reservations no addresses); a "
                        "freed range is mapped only while it is zeroed. Read when the pool starts."},
    "clear-rect-skip": {"category": "Direct3D 12", "title": "Skip partial render-target clears",
                "kind": "bool", "default": "0",
                "note": "Default off (a clear with rectangles clears the whole target). 1: a clear whose "
                        "rectangles leave part of the target out is skipped. Xenia/ReXGlue presenters "
                        "(Ninja's Dawn) clear only the letterbox bars after drawing the picture."},
    "env.MADEIRA_XENIA_GUEST_BASE": {"category": "Memory & JIT pool", "title": "Xenia/ReXGlue guest memory placement",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: a fixed view past the device's 512 GB address map fails instead of "
                        "being reported as mapped, and each refused 2^n guest-memory candidate of a "
                        "Xenia-derived program (e.g. Ninja's Dawn) is logged with what occupies it."},
    "typed-view-shadow": {"category": "Direct3D 12", "title": "Aligned copies of offset typed views",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.653, opt-in there too; BCD recommends it for DRAGON BALL: Sparking! ZERO). 1: a typed "
                        "shader-resource view of UPLOAD memory whose first element is not on a 16-byte boundary reads a 16-byte-aligned "
                        "copy of its bytes, made when the view is made and refreshed at every ExecuteCommandLists (the GPU rounds a texture "
                        "buffer's start down to 16 bytes and the shader converter ignores the element offset). Read once per game start."},
    "typed-view-align": {"category": "Direct3D 12", "title": "Typed buffer view alignment",
                "kind": "choice", "default": "", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c", "madeira-d3d12/src/pe/mad_kernels.metal"],
                "choices": [("", "64 bytes (default)"), ("4", "Exact start (probed)"), ("16", "16 bytes"), ("256", "256 bytes")],
                "note": "madeira-doge (BCD 0.1.653; BCD recommends 4 for DRAGON BALL: Sparking! ZERO). Unset: a typed buffer view's texture "
                        "starts at a 64-byte boundary, as before. 16 or 256: at that boundary. 4: at its first element where a GPU probe at the "
                        "first view shows Metal reads such textures right (logged as [typed-view] probe), else at 16. A view Metal refuses there "
                        "is made at 16, then 64. Read once per game start."},
    "rp-lean": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Render passes fill only the colour attachments they use",
                "kind": "bool", "default": "0", "sources": ["tools/patch-winemetal-rp-lean.py"],
                "note": "madeira-doge (BCD, on by default there). 1: _MTLCommandBuffer_renderCommandEncoder sets up only the "
                        "colour attachments with a texture or a resolve texture, one descriptor lookup each. 0: all eight slots, "
                        "as before. Direct3D 9, 10, 11 and 12. Read once per game start."},
    "env.MADEIRA_DXMT_LIST_GROWTH": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Faster large shader instruction lists (experimental)",
                "kind": "bool", "default": "0", "sources": ["tools/patch-airconv-list-growth.py"],
                "note": "DOGE, default off. 1: grow the shader instruction list geometrically instead of 1 KB at a time, reducing reallocations and copies. May retain more unused capacity. Only affects shader conversion, not in-game FPS directly."},
    "memory-shared-room-mb": {"category":"Memory & JIT pool","title":"Coordinate real memory pressure threshold (MB)","kind":"int","default":"0","sources":["tools/patch-memory-shared.py"],"note":"DOGE: 128-2048 MB enables shared local process headroom (OS room capped by physical RAM minus ram-reserve-mb). Swap and shader use at least this threshold, never relax a stronger existing setting. DXMT op 7 uses the same metric, including real zero. 0 retains prior policy. Not an allocation reservation manager."},
    "ring-pressure-trim-mb": {"category":"Direct3D 12","title":"Trim completed idle argument buffers (MB headroom)","kind":"int","default":"0","sources":["tools/patch-memory-ring.py"],"note":"DOGE: 128-2048 MB enables pressure trimming of unused D3D12 ring-pool chunks only. Keep 32 chunks; release at most 128 at a time after two completed batches and never trim after known GPU errors or queue replacement. A larger shared threshold takes precedence. 0 disables. No live textures or buffers reclaimed."},
    "shader-ram-evict": {"category":"Direct3D 12","title":"Evict cold shader RAM cache entries","kind":"bool","default":"0","sources":["tools/patch-memory-shader-cache.py"],"note":"DOGE: 1 enables bounded second-chance eviction when the RAM cache reaches its byte or slot cap. 0 retains the no-eviction policy. Persistent disk entries are untouched. Read at session start."},
    "shader-ram-pressure-mb": {"category":"Direct3D 12","title":"Shrink shader RAM cache at low headroom (MB)","kind":"int","default":"0","sources":["tools/patch-memory-shader-cache.py"],"note":"DOGE: 128-2048 MB. Read real local process headroom from MadeiraCtl op 7 at most once per second during cache use. Below the threshold keep one quarter of shader-ram-mb; restore over threshold + 128 MB. Unknown or remote samples keep the current budget. 0 disables this policy."},
    "swap-low-room-normal-kb": {"category":"Memory & JIT pool","title":"Swap floor in normal memory conditions (KB)","kind":"int","default":"0","sources":["tools/patch-memory-adaptive.py"],"note":"DOGE: 0 retains existing behavior. With swap-low-room-mb set and its low floor no higher than swap-min-kb, a larger normal floor up to 8192 KB applies only to eligible allocations with valid headroom; under pressure return to low floor. Example: normal 512, baseline/low 256. No changes to JIT pool or protections."},
    "headroom-zero": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Keep automatic mip clamp active at zero memory headroom (experimental)",
                "kind": "bool", "default": "0", "sources": ["tools/patch-dxmt-dec26-fixes.py"],
                "note": "DOGE, default off. 1: after a valid positive local memory reading, a later zero with a valid footprint means memory pressure instead of an unavailable query. Only affects existing automatic mip clamping when enabled; can reduce texture quality. 0: old behavior."},
    "heap-untracked": {"category": "Direct3D 12", "title": "Untracked Metal placement heaps",
                "kind": "bool", "default": "0", "sources": ["tools/patch-winemetal-heap-untracked.py"],
                "note": "madeira-doge (BCD). 1: Direct3D 12 placement heaps are made with MTLHazardTrackingModeUntracked; the "
                        "runtime's encoder fences (fence-chain = 1) order the work. 0: tracked, as before. Logged as "
                        "[heap-untracked]. Read once per game start."},
    "queue-wait-order": {"category": "Direct3D 12", "title": "Signal after a cross-queue Wait keeps GPU order",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.1023, where it is always on). 1: after Queue::Wait(F, v) returns before F has "
                        "completed on the GPU, the queue's next async Signal waits for the committed Metal batch the Wait depended "
                        "on, not for the queue's own older batch. 0: as before. Logged as queue-wait-order (first 4 times). Read "
                        "once per game start."},
    "env.MADEIRA_RESSET_LOCK": {"category": "Direct3D 12", "title": "Serialise MTLResidencySet calls",
                "kind": "bool", "default": "0", "sources": ["tools/patch-winemetal-residency-lock.py"],
                "note": "madeira-doge (BCD 0.1.1023, where it is always on). Non-empty and not 0: addAllocation, removeAllocation, "
                        "commit + requestResidency and addResidencySet run under one lock, since Metal does not allow them "
                        "concurrently on one set. Unset or 0: no lock, as before. A long commit then holds up the other threads. "
                        "Read once; logged as MADEIRA_RESSET_LOCK=1."},
    "sampler-max-aniso": {"category": "Direct3D 12", "title": "Cap anisotropic filtering",
                "kind": "int", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, ee3fb0b). N (1..16) caps maxAnisotropy of every anisotropic Metal "
                        "sampler at N; 1 is plain trilinear. Less GPU texture work at the cost of blurrier textures at grazing "
                        "angles. The root signature the shader cache sees is unchanged, so no shader is converted again. 0: as the game asks."},
    "reset-wait-event": {"category": "Direct3D 12", "title": "Command-list Reset sleeps instead of spinning",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, b3419e8). 1: a command list Reset that waits for the submission "
                        "worker sleeps on a condition variable and is woken when the list is idle (re-checks every 2 ms). 0: pauses, "
                        "Sleep(0) yields, then Sleep(1), as before."},
    "root-cbv-fast": {"category": "Direct3D 12", "title": "Root descriptors reuse the previous buffer lookup",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, 9d8c017). 1: a root CBV/SRV/UAV address inside the committed buffer "
                        "the list's previous root descriptor resolved to skips the address search (same answer, only while the address "
                        "index is unchanged). Logged as [perf] root-cbv-fast per frame. 0: every one is searched."},
    "buf-bind-fast": {"category": "Direct3D 12", "title": "Index/vertex buffers reuse the list's recent buffer lookups",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, 92520a5). 1: an index or vertex buffer address inside one of the last "
                        "eight committed buffers the list resolved skips the address search (same answer, only while the address index "
                        "is unchanged). Logged as [perf] buf-bind-fast per frame. 0: every view is searched."},
    "replay-prefetch": {"category": "Direct3D 12", "title": "Replay prefetches recorded commands",
                "kind": "int", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, 92520a5). N (1-64): the list replay and the pipeline pre-build pass "
                        "prefetch the recorded command N ahead (PR #632 uses 12 for Path of Exile 2). 0: off."},
    "fence-chain-frag": {"category": "Direct3D 12", "title": "Fence chain 3 waits at the fragment stage",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, 766bcb5). Only with fence-chain = 3. 1: a render pass waits at its "
                        "fragment stage unless a compute or blit encoder ended since the last vertex-stage wait, so vertex work can "
                        "overlap the previous pass. Not covered: a vertex shader reading what the previous render pass wrote. 0: vertex stage."},
    "pso-async-threads": {"category": "Direct3D 12", "title": "Background pipeline builder threads",
                "kind": "int", "default": "2", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (willfaust/Madeira PR #632, 26275eb). Number of pso-async builder threads (1..8). More threads "
                        "finish a burst of new pipelines sooner (fewer invisible objects / hitches) but use more CPU and heat. 2: as before."},
    "upload-swap-min-kb": {"category": "Direct3D 12", "title": "Smallest upload buffer on file-backed memory",
                "kind": "int", "default": "8192", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (Porthole 1.4.0). With upload-swap on, CPU-visible buffers of N KB or more get file-backed storage "
                        "that iOS does not charge to the app. A smaller N moves more buffers off the memory footprint (each takes whole "
                        "64 KB steps; may cost speed). 8192: the 8 MB of before."},
    "tex-defer": {"category": "Direct3D 12", "title": "Release textures after the GPU is done",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.682 / build 666, on by default there). 1: a released resource's texture, its typed and "
                        "extra views and its resolve stand-in go on the ml1148 heap list and are released once two more command buffers "
                        "have completed (Metal's completion queue still touched them: skate. crashed while loading); the reclaim then "
                        "takes every ready entry, textures first. 0: released at once and the reclaim takes at most 64 entries, as "
                        "before. Logged as [madeira-d3d12] tex-defer. Read once per game start."},
    "src1-neutralise": {"category": "Direct3D 12", "title": "Neutralise SRC1 blends Metal asserts on",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.721, always on there; Cyberpunk 2077). 1: SRC1_* / INV_SRC1_* blend factors are kept only "
                        "on render target 0 with blending on when it is the only valid target; on any other target (or with blending off) "
                        "the target is written as no blending, and on target 0 beside a second valid target they become ZERO / ONE, "
                        "because Metal's pipeline validation asserts (the process ends) for them. Logged as [madeira-d3d12] "
                        "src1-neutralise (8 lines). 0: pipelines are built as before. Read once per game start."},
    "view-format-compat": {"category": "Direct3D 12", "title": "Texture views of another size class use the texture's format",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.1005, always on there; Kingdom Come: Deliverance II). 1: a texture view whose pixel "
                        "format is in another size class than its texture (R32Uint over RG8Unorm), for which Metal ends the process, "
                        "is made with the texture's own format. 0: the view is created as asked, as before. Logged as [madeira-d3d12] "
                        "view-format-incompatible (8 lines). Read once per game start."},
    "dual-source-drop": {"category": "Direct3D 12", "title": "Rebuild pipelines refused for a missing dual-source output",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.665, always on there). 1: a render pipeline Metal refuses because its blend factors read "
                        "the pixel shader's second output (SRC1_* / INV_SRC1_*) that the converted shader does not write is built once "
                        "more with those factors dropped (SRC1 -> ZERO, INV_SRC1 -> ONE), so its draws are no longer skipped. Any other "
                        "refusal is untouched. 0: the refusal stands, as before. Logged as [madeira-d3d12] dual-source blend dropped. "
                        "Read once per game start."},
    "env.DXMT_DYN_KEEP": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Retired names kept per dynamic buffer",
                "kind": "int", "default": "0", "sources": ["tools/bcd665/patch-dxmt-bcd665-optin.py"],
                "note": "madeira-doge (BCD 0.1.665, from willfaust/dxmt 2c3bd5f). N (up to 65536): a dynamic buffer keeps up to "
                        "max(64, min(N, env.DXMT_DYN_KEEP_KB * 1024 / its size)) retired Metal buffers for reuse, so a game that renames a "
                        "constant buffer on every draw stops creating and releasing thousands a frame. Unset or 0: at most 64, as before. "
                        "Only in d3d11-src.dll (env.MADEIRA_D3D11_SRC = 1). Logged as [dyn-keep]. Read once."},
    "env.DXMT_DYN_KEEP_KB": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Memory bound of the kept retired names (KB per buffer)",
                "kind": "int", "default": "4096", "sources": ["tools/bcd665/patch-dxmt-bcd665-optin.py"],
                "note": "madeira-doge (BCD 0.1.665). Only with env.DXMT_DYN_KEEP: a dynamic buffer keeps retired names only up to this "
                        "many kilobytes in total, so large buffers still keep 64. Read once."},
    "env.MADEIRA_DXMT_UPSTREAM_FIXES": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Upstream DXMT sampler anisotropy and compute UAV restore fixes",
                "kind": "bool", "default": "0", "sources": ["tools/bcd665/patch-dxmt-bcd665-optin.py"],
                "note": "madeira-doge (BCD 0.1.665, from DXMT 7327fce and 1047544). 1: a sampler's MaxAnisotropy is clamped to 1..16, "
                        "and restoring a context's state rebinds the compute stage's own UAVs instead of the output merger's. Unset or 0: "
                        "as before. Only in d3d11-src.dll (env.MADEIRA_D3D11_SRC = 1). Read once."},
    "env.MADEIRA_D3D11_GETDATA_PARK": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Direct3D 11: wait briefly in tight GetData loops",
                "kind": "bool", "default": "0", "sources": ["tools/patch-dxmt-getdata-park.py"],
                "note": "madeira-doge (willfaust/Madeira PR #680, where it is on by default). Non-empty and not 0: after 16 "
                        "unfinished GetData polls less than 250 us apart on an event, timestamp or occlusion query, GetData "
                        "flushes only if the query's chunk is not submitted yet and waits up to 250 us for the GPU before it "
                        "answers, instead of spinning and flushing on every poll. Unset or 0: as before. Only in "
                        "d3d11-src.dll (env.MADEIRA_D3D11_SRC = 1). Read once; logged as [d3d11-getdata-park]."},
    "env.MADEIRA_D3D11_OCCLUSION_NO_FLUSH": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Direct3D 11: no flush when an occlusion query ends",
                "kind": "bool", "default": "0", "sources": ["tools/patch-dxmt-occlusion-no-flush.py"],
                "note": "madeira-doge (willfaust/Madeira PR #684, where it is on by default). Non-empty and not 0: End() of an "
                        "occlusion or occlusion-predicate query no longer asks for a flush, so the frame is not cut into extra "
                        "Metal command buffers; Present, Flush and a flushing GetData still submit. Unset or 0: as before. Only "
                        "in d3d11-src.dll (env.MADEIRA_D3D11_SRC = 1). Read once; logged as [d3d11-occ-no-flush]."},
    "env.DXMT_CMDLIST_KEEP_BLOCK": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Recycled command lists keep one CPU block",
                "kind": "bool", "default": "0", "sources": ["tools/patch-dxmt-cmdlist-keep-block.py"],
                "note": "madeira-doge (willfaust/dxmt a4d8ab22, BCD 0.1.665). Non-empty and not 0: a recycled D3D11 command list "
                        "keeps one 2 MB CPU command block for its next recording instead of freeing it (no NtFreeVirtualMemory "
                        "and FEX range invalidation per recycle). Unset or 0: every block is freed as before. Only in "
                        "d3d11-src.dll (env.MADEIRA_D3D11_SRC = 1). Read once; logged as [cmdlist-keep]."},
    "typed-view-unlocked": {"category": "Direct3D 12", "title": "Make typed buffer views outside the view lock",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.659, opt-in there too). 1: a plain typed buffer view (64-byte alignment, not "
                        "tview-whole, no typed-view-shadow copy, no ShaderAtomic) has its Metal texture made with the device's view "
                        "lock released; the view is looked up again and one another thread made meanwhile wins. 0: under the lock, as "
                        "before. Logged as [typed-view] typed-view-unlocked. Read once per game start."},
    "uav-typed-buf-clear": {"category": "Direct3D 12", "title": "Clear typed buffer UAVs per element",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.659, always on there). 1: ClearUnorderedAccessViewUint/Float through a typed buffer "
                        "view writes every element in the view's format (four channels), as Direct3D 12 does, when that differs from "
                        "Values[0] in every 32 bits (The Last of Us Part I: indirect dispatch records cleared to 0,1,1,0). 0: Values[0] "
                        "everywhere, as before. Logged as [madeira-d3d12] uav-typed-buf-clear. Read once per game start."},
    "tick-ms": {"category": "Direct3D 12", "title": "Layer timing from the CPU counter",
                "kind": "bool", "default": "0", "sources": ["madeira-d3d12/src/pe/madeira_d3d12.c"],
                "note": "madeira-doge (BCD 0.1.659). 1: pipeline creation times, the pso-archive age check, present-min-ms and "
                        "swap-offscreen-min-ms read the CPU counter instead of GetTickCount (an exception per call on iOS: the shared "
                        "user page cannot be mapped). 0: GetTickCount, as before. Read once per game start."},
    "env.MADEIRA_FEX_CALLRET_LEAN": {"category": "x86 emulation (FEX)", "title": "No suspend check at call return points",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-callret-lean.py"],
                "note": "madeira-doge (BCD 0.1.659, from Porthole 0143; an A/B experiment). 1 exactly: the JIT entry point right "
                        "after a guest CALL has no suspend doorbell test (the callee's entry point or ExitFunctionEC tested it): two "
                        "instructions fewer per call return. Unset: every entry point as before. 64-bit (ARM64EC) module only."},
    "env.MADEIRA_D3D11_MAX_LATENCY": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Frames the game may queue ahead of the GPU",
                "kind": "choice", "default": "", "sources": ["tools/patch-dxmt-max-latency.py"],
                "choices": [("", "Default (3, or what the game sets)"), ("2", "2"), ("1", "1")],
                "note": "madeira-doge. 1 or 2: DXMT's command queue waits for frame N-1 (or N-2) after presenting frame N, "
                        "instead of N-3, at every Present: less delay between the game (and its sound) and the picture when "
                        "the GPU is the limit. Source-built d3d11 only (env.MADEIRA_D3D11_SRC = 1). Logged as [max-latency]."},
    "env.MADEIRA_FEX_LAZY_INDEX": {"category":"x86 emulation (FEX)","title":"Compact FEX disk-cache index (experimental)","kind":"bool","default":"0","sources":["tools/patch-fex-ios-lazy-index.py"],"note":"DOGE, based on DroidDeck 0064 (Kurt Himebauch). With FEX disk cache enabled, 1 retains compact key/offsets for existing entries and reads full entries only on lookup. Bounded pread and torn-record validation; default 0 uses the existing eager reader. Does not reclaim executable JIT buffers or change codegen."},
    "env.MADEIRA_FEX_DISKCACHE": {"category": "x86 emulation (FEX)", "title": "Experimental FEX disk code cache",
                "kind": "bool", "default": "0", "sources": ["app/Madeira/WineProcessBridge.m", "tools/patch-fex-ios-diskcache.py"],
                "note": "madeira-doge: 1 exactly selects the FEX-2612 backend and enables experimental persistent ARM64 "
                        "translation caching for file-backed guest code (256 MiB per database). No anonymous-code cache, "
                        "memory LRU or stale-directory deletion. May reduce repeat-run JIT stalls; does not remove JIT "
                        "or guarantee higher FPS. Off by default; restart the game after toggling. Check [fex-diskcache] "
                        "lines to verify cache hits. Requires xtajit64-fex2612.dll."},
    "env.MADEIRA_FEX_ALIAS_GRANULES": {"category": "x86 emulation (FEX)", "title": "x64 to ARM64EC call targets by one table probe",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-alias-granules.py"],
                "note": "madeira-doge (Playport fex 0071, the alias item of MADEIRA_FEX_BATCH2). 1 exactly: ExitFunctionEC and "
                        "ExitFunctionECJit translate the target through a table of every listed image's 64 KB granules before the "
                        "hint and walk; a target that is in no image (already a pool address) ends at an empty slot instead of "
                        "walking the whole alias table. Logged as FEX: alias-granules. Unset: hint and walk as before. 64-bit "
                        "(ARM64EC) module only."},
    "env.MADEIRA_FEX_CALLRET_ELIDE": {"category": "x86 emulation (FEX)", "title": "Do not maintain the call-ret shadow stack",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-callret-elide.py"],
                "note": "madeira-doge (BCD 0.1.573, on by default there). 1 exactly: guest CALL and RET no longer push, pop, "
                        "reload or bounds-check the call-ret shadow stack (about nine instructions each), and a linked CALL is "
                        "backpatched as bl. env.MADEIRA_CALLRET_TRUST and env.MADEIRA_FEX_EC_CALLRET_POP then have nothing to read. "
                        "Logged as FEX: callret-elide-v1. Unset: the stack is kept, byte for byte. 64-bit (ARM64EC) module only."},
    "env.MADEIRA_FEX_EC_CALLRET_POP": {"category": "x86 emulation (FEX)", "title": "EnterEC pops an indirect CALL's call-ret entry",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-ec-callret-pop.py"],
                "note": "madeira-doge (Playport fex 0060). 1 exactly: when ARM64EC code returns to the address on top of the "
                        "call-ret stack, EnterEC pops the entry and returns to its host label (upstream FEX's behaviour) instead of "
                        "leaving it behind. Useful with env.MADEIRA_CALLRET_TRUST = 1. Logged as FEX: ec-callret-pop. Unset: as "
                        "before. 64-bit (ARM64EC) module only."},
    "env.MADEIRA_NOFOOTPRINT_PROBE": {"category": "Debugging / logs", "title": "Probe: memory outside the jetsam footprint",
                "kind": "bool", "default": "0", "sources": ["app/Madeira/JITAllocator.c", "app/Madeira/StikJITHelper.swift"],
                "note": "madeira-doge (diagnostic, after ammaarreshi/WindowsiOS's hv_alloc_no_footprint). 1: at the JIT pool request, "
                        "with the debugger attached, 256 MB is allocated four ways (plain; named entry + MAP_MEM_LEDGER_TAGGED with "
                        "ledger tag 1 and NO_FOOTPRINT; tag 0 as this tree's JIT code uses; tag 1 without LEDGER_TAGGED), written, "
                        "checked and freed, with phys_footprint before and after in [nofp-probe] lines. Keeps nothing."},
    "env.MADEIRA_FEX_BCD_FIXES": {"category": "x86 emulation (FEX)", "title": "BCD 0.1.653 emulator crash fixes",
                "kind": "bool", "default": "0",
                "sources": ["tools/patch-fex-ios-bcd653-optin.py", "tools/patch-fex-ios-notify-nocpuarea.py",
                            "tools/patch-fex-ios-process-term.py", "tools/patch-fex-ios-threadterm-clear-area.py"],
                "note": "madeira-doge (BCD 0.1.653, on there; opt-in here). 1: in 64-bit sessions FEX's memory hooks skip a native ARM64 "
                        "thread with no CPU area (services.exe, cmd.exe ... died at their first memory call), stop using the emulator's "
                        "tracker once NtTerminateProcess(0) starts the process's end (about 3 % of exits faulted), and ThreadTerm clears the "
                        "CPU area's thread-state slots after destroying the state. Read when each program starts; [fex-bcd-fixes] says it is on."},
    "env.MADEIRA_DXMT_BCD_FIXES": {"category": "Direct3D 9/10/11 (DXMT)", "title": "BCD 0.1.653 Direct3D 11 crash fixes",
                "kind": "bool", "default": "0", "sources": ["tools/bcd653/patch-dxmt-bcd653-optin.py", "tools/build-d3d11-dll.sh"],
                "note": "madeira-doge (BCD 0.1.653). 1, with env.MADEIRA_D3D11_SRC = 1 (the Game details toggle sets both): d3d11-src.dll "
                        "refuses textures over Direct3D 11's limits with E_INVALIDARG instead of letting Metal abort, drops "
                        "UpdateSubresource on a STAGING buffer instead of crashing the encode thread, and answers IDXGISwapChain1::"
                        "SetRotation/GetRotation with the identity rotation instead of ending the process. Unset: as before."},
    "env.MADEIRA_COMBASE_MTA": {"category": "Wine core (ntdll)", "title": "Implicit MTA for threads without COM (combase-optin.dll)",
                "kind": "bool", "default": "0", "sources": ["tools/bcd653/patch-wine-combase-implicit-mta.py", "tools/build-wine-extra-dlls.sh",
                                                            "app/Madeira/WineProcessBridge.m"],
                "note": "madeira-doge (BCD 0.1.653). 1 in a game's file: combase.dll is linked to combase-optin.dll for that session, in "
                        "which a thread that never called CoInitialize joins a process MTA made on first need, as on Windows, instead of "
                        "getting CO_E_NOTINITIALIZED (Unreal Engine 5's loading thread then called through NULL). Read at session start."},
    "env.MADEIRA_DEP_CALLER": {"category": "Memory & JIT pool", "title": "Only 32-bit programs change DEP",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/process_ios.c"],
                "note": "madeira-doge (upstream Madeira PR #615, 6cfcc82; opt-in here). 1: NtSetInformationProcess(ProcessExecuteFlags) "
                        "is refused for a 64-bit caller even while a 32-bit process runs in the session (the calling thread's own TEB "
                        "decides, as on Windows). Before, a 64-bit game loading a module without NX_COMPAT beside a 32-bit launcher "
                        "turned DEP off session-wide and every 32-bit image was copied into the JIT pool (about 50 MB for Ubisoft "
                        "Connect). [dep-caller] logs the first refusal. Read once per session."},
    "env.MADEIRA_SAFE_MODULE_NAME": {"category": "Wine core (ntdll)", "title": "Read DLL names without faulting",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/virtual_ios.c"],
                "note": "madeira-doge (BCD 0.1.724; opt-in here). 1: when Madeira names a loaded DLL for its own bookkeeping and "
                        "log lines (pool copies, protection changes), the export directory is read through the kernel, so an "
                        "image that was just unmapped or is mid-protection-change gives \"?\" instead of a fault that ends the "
                        "game (BCD: Tomb Raider GOTY). Unset: plain reads, as before. Read once per session."},
    "env.MADEIRA_EMU_BOUNCE_FASTPATH": {"category": "Wine core (ntdll)", "title": "Fastpath return for KiUserEmulationDispatcher bounces",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/signal_arm64_ios.c"],
                "note": "madeira-doge (upstream Madeira PR #658; opt-in here). 1: a context restore that resumes x86 guest code "
                        "(NtContinue / SetThreadContext bounced through KiUserEmulationDispatcher) fixes the syscall frame up "
                        "so the dispatcher returns through the userspace ret-x16 path instead of raise(SIGUSR2). Logs "
                        "[emu-bounce] once. Unset: the signal path, as before. Read once per session."},
    "env.MADEIRA_KEEP_PROGNAME": {"category": "Wine core (ntdll)", "title": "Guest programs do not rename the host process",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/env_ios.c"],
                "note": "madeira-doge (BCD 0.1.1000; opt-in here). 1: set_process_name skips setprogname, so the iOS process "
                        "keeps its own name. Darwin keeps the pointer it is given, and a guest's argv that goes away leaves "
                        "native readers of getprogname() with a dangling pointer. Unset: setprogname, as before. Read when "
                        "each program starts."},
    "env.MADEIRA_SRV_SIGPORT_CACHE": {"category": "Wine server", "title": "Wine server keeps thread send rights between wakes",
                "kind": "bool", "default": "0", "sources": ["build/wineserver/mach_ios.c"],
                "note": "madeira-doge (idea from upstream Madeira PR #656; opt-in here). 1: send_thread_signal keeps each client "
                        "thread's Mach send right in a 256-slot table instead of mach_port_extract_right + mach_port_deallocate "
                        "on every APC/wake. A right that answers ESRCH is dropped and looked up again once before the thread is "
                        "treated as dead. Logs [srv-sigport] once. Unset: extract and deallocate per wake, as before. Read once "
                        "per session."},
    "env.MADEIRA_PROC_SLOT_REUSE": {"category": "Wine core (ntdll)", "title": "Reuse exited children's master-socket slots",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/server_ios.c"],
                "note": "madeira-doge (upstream Madeira PR #609; opt-in here). 1: a child process takes the first master-socket "
                        "slot freed by an exited child instead of a new one, so a session that has started more than 64 child "
                        "processes in all (launchers, crash handlers, helpers) can still start more. Unset: a new slot per child, "
                        "as before ([Wine child] proc-socket table FULL after the 64th). Read once per session."},
    "env.MADEIRA_FEX_SPLIT_LOCK": {"category": "x86 emulation (FEX)", "title": "Atomics across a 16-byte boundary done inline",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-split-lock.py"],
                "note": "madeira-doge (BCD PR #46, opt-in here; BCD: on by default). 1 in a game's file (Game details toggle) or "
                        "madeira.cfg: an x86 atomic (xchg with memory, lock xadd/add/sub/and/or/xor) whose operand crosses a 16-byte "
                        "boundary faults on Apple's processors and was done by the exception thread ([mach_exc] UNALIGNED-LSE, "
                        "25-30 microseconds each); with this the 64-bit emulator tests the operand first and does such an operation "
                        "inline under a lock, with the same result. Unset or 0: the trap, as before. Read when each program starts."},
    # madeira-doge: these two were added to the generated file by hand (ddb4dc8, 8bfb842); kept here so a regeneration keeps them.
    "env.MADEIRA_HITCH_TRACE": {"category": "Debugging / logs", "title": "Log what the game waits on during short hitches",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/server_ios.c"],
                "note": "madeira-doge: off by default. When a game that is presenting frames shows none for 200 ms, the log gets one pass over the threads with the native callers of each waiting Wine thread ([hitch] lines), at most one every 2 s and 600 in a session. A value of 100 or more is the threshold in ms. Diagnostic only: it changes nothing about how the game runs."},
    "env.MADEIRA_SWAP_HOLE_DEFER": {"category": "Memory & JIT pool", "title": "Punch decommitted swap ranges off the memory lock (experimental)",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/virtual_ios.c"],
                "note": "madeira-doge: off by default. A decommit inside a swap-backed reservation punches its file range under the virtual memory lock, which held every allocating thread for up to 14 s in God of War Ragnarok. With this on the range is made inaccessible, a host thread punches it, and a commit, release or access of the range waits for that hole only. Untested: turn it off if a game crashes or shows corrupt data."},
    "env.MADEIRA_FEX_FLUSH_SELFSHARED": {"category": "x86 emulation (FEX)", "title": "Skip a code-cache flush that would wait on its own lock",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-flush-selfshared.py"],
                "note": "madeira-doge (BCD 0.1.1014, thebcd69/bcd-games#112; always on there). 1 (exactly): the 64-bit emulator's "
                        "flush and dirty callbacks return when the calling thread already holds CodeInvalidationMutex shared or is in "
                        "a nested compile; a flush of FEX's own JIT buffer after a nested guest fault otherwise waits on itself "
                        "forever (a permanent freeze). Logged as [flush-selfshared]. Anything else: as before. Read when each program starts."},
    "env.MADEIRA_FEX_READFILE_FAST": {"category": "x86 emulation (FEX)", "title": "File reads into plain data skip the code locks",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-readfile-fast.py"],
                "note": "madeira-doge (the no-history half of BCD 0.1.1023's build-only ReadFile experiment). 1 (exactly): the 64-bit "
                        "emulator's hook before NtReadFile returns without ThreadCreationMutex and CodeInvalidationMutex when no part of "
                        "the buffer was ever in the writable-code list (a never-cleared summary, one bit per 64 KB). Other buffers, and "
                        "reads over 16 MB, take the locked check as before. Logged as [fex-readfile-fast]. Anything else: as before. "
                        "Read when each program starts."},
    "env.MADEIRA_SRV_BELL_L1": {"category": "Wine server", "title": "Request doorbell: read a one-word summary first",
                "kind": "bool", "default": "0", "sources": ["build/wineserver/fd_ios.c", "app/Madeira/WineProcessBridge.m"],
                "note": "madeira-doge (willfaust/Madeira pull request #673; always on there). 1: a pass of the server loop reads one "
                        "summary word and only the groups of doorbell words it names, instead of all 256 words. Needs the request "
                        "doorbell (on unless MADEIRA_SRV_DOORBELL=0). Unset or 0: every word is walked, as before. Set per launch."},
    "env.MADEIRA_NSI_CACHE_SLOTS": {"category": "Wine core (ntdll)", "title": "Network table results kept for MADEIRA_NSI_CACHE_MS",
                "kind": "int", "default": "8", "sources": ["build/ntdll-unix/nsi_network_ios.c"],
                "note": "madeira-doge (willfaust/Madeira pull request #676; 32 there). 8 to 32, default 8. One GetAdaptersAddresses "
                        "poll asks for five tables twice each (count, then rows): ten results, which evict each other from eight. "
                        "32 keeps them all for the window. Read when each program starts."},
    "env.MADEIRA_DEPOT_CHECK_SKIP_HOLES": {"category": "Steam & Dock", "title": "Resuming a download: skip space that was never written",
                "kind": "bool", "default": "0", "sources": ["app/Madeira/SwiftSteam/Content/DepotDownloader.swift"],
                "note": "madeira-doge: off by default. A paused install's files are already at full size, so each resume reads every "
                        "chunk that is not in the journal again (74 GB in 5.7 minutes in one log). With this on, a chunk that touches "
                        "space no data was written to is counted as missing without reading it. Set in madeira.cfg. Untested on a device."},
    "env.MADEIRA_BG_DOWNLOAD_AUDIO": {"category": "Steam & Dock", "title": "Keep downloading while the phone is locked (silent audio)",
                "kind": "bool", "default": "0", "sources": ["app/Madeira/SteamDownloadBackground.swift"],
                "note": "madeira-doge: off by default. iOS ended a locked download after about 23 minutes and it waited until Madeira "
                        "was opened again. With this on, Madeira plays a silent sound while a Steam or Epic download is active, so iOS "
                        "keeps it running when locked, and the download is not paused when its background time ends. Uses more battery; "
                        "iOS can still stop Madeira when memory is short. Set in madeira.cfg. Untested on a device."},
    "env.MADEIRA_BG_DOWNLOAD_RESUBMIT": {"category": "Steam & Dock", "title": "Background downloads: ask iOS again when a request never started",
                "kind": "bool", "default": "0", "sources": ["app/Madeira/SteamDownloadBackground.swift"],
                "note": "madeira-doge: off by default. After iOS ended a background download early, the next request was accepted but "
                        "never ran, and no further request was made until Madeira restarted, so a locked phone paused the download after "
                        "about 30 s. With this on, a request that has not started is withdrawn and submitted again when the next "
                        "download starts. Set in madeira.cfg. Untested on a device."},
    "env.MADEIRA_WINPROC_PROBE_CACHE": {"category": "Debugging / logs", "title": "Look MADEIRA_DESKTOP up once per program for the winproc probe",
                "kind": "bool", "default": "0", "sources": ["build/win32u-unix/message_ios.c"],
                "note": "madeira-doge (willfaust/Madeira pull request #675; always on there). 1 (exactly): the [winproc-dbg] probe "
                        "reads MADEIRA_DESKTOP once per process instead of searching the environment on every window message, and "
                        "its counter stops at 30. Anything else: the lookup on every message, as before."},
    "env.MADEIRA_FEX_APPLE_FEATURES": {"category": "x86 emulation (FEX)", "title": "Use CSSC, FRINTTS and RPRES when the device has them",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-apple-features.py", "app/Madeira/WineProcessBridge.m"],
                "note": "madeira-doge (BCD pull request #95, 3d20e30; on by default there). 1 (exactly): the 64-bit emulator takes "
                        "CSSC and FRINTTS from an explicit =1 in the app's sysctl probe (FEX_MADEIRA_HOSTPROBE), and RPRES only when "
                        "AFP is also on (FEX_HOSTFEATURES=enableafp). Logged as [apple-features]. Anything else: FEX's ordinary "
                        "instruction sequences, as before. 64-bit programs only. Read once per program."},
    "env.MADEIRA_IMG_EXEC_SAFE_READ": {"category": "Memory & JIT pool", "title": "Copy PE headers through the kernel when checking code pages",
                "kind": "bool", "default": "0", "sources": ["build/ntdll-unix/virtual_ios.c"],
                "note": "madeira-doge (BCD 0.1.1005, always on there; MiSide). 1 (exactly): ios_img_off_is_exec reads an image's DOS, "
                        "NT and section headers (at most 64 sections) with mach_vm_read_overwrite, so a view that was already unmapped "
                        "gives 'not code' instead of a fault. Anything else: the direct read, as before. Read once per session."},
    "env.MADEIRA_FEX_SECTION_SKIP": {"category": "x86 emulation (FEX)", "title": "Skip invalidation for unmapped data views",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-section-skip.py"],
                "note": "madeira-doge (BCD 0.1.721, willfaust/FEX PR #40; opt-in here and in BCD). 1 (exactly): when a section view "
                        "is unmapped and its range never intersected the 64-bit emulator's executable intervals (nor a sub-floor "
                        "image's window), the code invalidation and its lock are skipped and the [iOS-xrem] line is sampled "
                        "(via=section-data, first 8 then every 1024th). Anything else: every unmap invalidates, as before. 64-bit "
                        "programs only. Read once per program."},
    "env.MADEIRA_FEX_EXEC_RECHECK": {"category": "x86 emulation (FEX)", "title": "Recheck executable mapped memory before failing",
                "kind": "bool", "default": "0", "sources": ["tools/patch-fex-ios-exec-recheck.py"],
                "note": "madeira-doge (BCD PR #73, Turing Complete; opt-in here and in BCD). 1 in a game's file (Game details "
                        "toggle) or madeira.cfg: when the 64-bit emulator finds no executable record for an address it is asked to "
                        "run, it asks VirtualQuery first; a committed, executable, unguarded MEM_MAPPED view gets that one 4 KB page "
                        "added ([tc-exec-recheck] restored ..., up to 32 lines). Private memory and data pages are never promoted. "
                        "Unset or anything but 1: the miss faults as before. Read once per program."},
    "env.MADEIRA_FEX_HEAP_INVAL_DEFER": {"category": "x86 emulation (FEX)", "title": "Heap owner defers code invalidation",
                "kind": "bool", "default": "1",
                "note": "madeira-doge: on unless 0. A thread that owns the process heap's lock and is told that memory changed does "
                        "not park on the emulator's code-invalidation lock: after about 20 ms the range is queued for the next "
                        "holder (FINAL FANTASY VII REMAKE froze at start with the two locks held crosswise). 0: the old wait."},
    "async-snap": {"category": "Direct3D 12", "title": "Detached command-list snapshots, Present waits on its own thread",
                "kind": "bool", "default": "0",
                "note": "madeira-doge (BCD 0.1.1009, upstream Madeira #659). Default off. 1: an asynchronous ExecuteCommandLists hands "
                        "the submission worker a detached copy of the list's recorded commands, so Reset of that list does not wait "
                        "for the replay, and the frame-latency wait for the GPU moves from the worker to the thread calling Present. "
                        "A list executed twice without a Reset replays nothing the second time. Read once per game start."},
    "env.MADEIRA_AIRCONV_SOFT_OP": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Unknown shader instruction fails the shader, not the game",
                "kind": "bool", "default": "0", "sources": ["tools/patch-airconv-unhandled-op.py"],
                "note": "madeira-doge (BCD 0.1.1009). Default off. 1: a DXBC instruction the converter does not know makes that one "
                        "shader's creation fail (E_FAIL, an [airconv] unhandled dxbc instruction line) instead of aborting the "
                        "process (Devil May Cry 5: opcode 202, float to double). Unset: the old abort."},
    "env.MADEIRA_FEX_PAUSE": {"category": "x86 emulation (FEX)", "title": "What x86 PAUSE compiles to",
                "kind": "choice", "default": "", "sources": ["tools/patch-fex-ios-pause.py"],
                "choices": [("", "YIELD (default)"), ("wfe", "WFE"), ("isb", "ISB"), ("yield-os", "YIELD, every 128th gives the core away"),
                            ("wait-os", "YIELD, every 128th blocks the thread")],
                "note": "madeira-doge (Playport fex 0083). Unset: PAUSE is YIELD, which Apple's cores treat as a NOP, so a game's "
                        "spin-wait loop runs flat out. wfe: the core waits for the next event (Playport: The Witcher 3 22.4 -> 24.4 fps, "
                        "the other cores got the power back). isb: a short pipeline flush. 64-bit programs; read when each program "
                        "starts; a [fex-pause] line says it is on."},
    "env.MADEIRA_X64_CS_FASTPATH": {"category": "Wine core (ntdll)", "title": "x64 critical sections without leaving the emulator",
                "kind": "bool", "default": "0", "sources": ["tools/patch-wine-ntdll-x64fast.py", "build/ntdll-unix/loader_ios.c"],
                "note": "madeira-doge (Playport wine-pe 0050). 1: ntdll-x64fast.dll is mapped (unless MADEIRA_NTDLL_PROTON = 1) and "
                        "an x64 module's EnterCriticalSection/LeaveCriticalSection imports go to x64 stubs the emulator runs inline: a "
                        "free section is taken and a section held once with no waiter is released without an x64->ARM64EC transition; "
                        "every other case goes on to ntdll as before (Playport, RDR2: about 145,000 calls a second; fps +2-6 %, "
                        "CPU power -5 to -11 % with its other changes). [x64-cs] lines list the imports bound."},
    "env.MADEIRA_X64_QPC_FASTPATH": {"category": "Wine core (ntdll)", "title": "x64 QueryPerformanceCounter without leaving the emulator",
                "kind": "bool", "default": "0",
                "sources": ["tools/patch-wine-ntdll-x64fast.py", "tools/patch-fex-ios-rdtsc-selfsync.py", "build/ntdll-unix/loader_ios.c"],
                "note": "madeira-doge (Playport wine-pe 0052 and fex 0061). 1: ntdll-x64fast.dll is mapped (unless "
                        "MADEIRA_NTDLL_PROTON = 1) and an x64 module's QueryPerformanceCounter import goes to an x64 stub that counts "
                        "with RDTSC and gives what ntdll would for the same count (it falls back to ntdll before the first resync, "
                        "when one is due, or when the emulator's TSC scale is unknown); RDTSC is made self-synchronizing so a "
                        "thread's counts never go back. [x64-qpc] lines say what was bound."},
    "env.MADEIRA_JIT_POOL_AUTO": {"category": "Memory & JIT pool", "title": "Bigger JIT pool for a game that ran out",
                "kind": "bool", "default": "0",
                "note": "madeira-doge (upstream SirDank 3cf97ae, opt-in here): 1 in a game's file (Game details toggle) or "
                        "madeira.cfg: when the session logs [jit-pool] EXHAUSTED, pool-split = 1 and "
                        "env.MADEIRA_X64_IMAGE_NOCOPY = 1 are added to the game's own config (a key it already sets stays), "
                        "and the alert after the session asks for Madeira to be reopened. Unset or 0: nothing is added."},
    "env.MADEIRA_SWAP_CHURN": {"category": "Memory & JIT pool", "title": "Swap tier: churn filter",
                "kind": "bool", "default": "1",
                "note": "madeira-doge: broad coverage only. On (default): a block size whose file-backed blocks keep being freed young "
                        "stays in memory from then on. 0: every eligible block stays file-backed (less memory in use, more disk "
                        "work; FINAL FANTASY VII REMAKE kept 2 MB and 16 MB blocks in memory until it reached its limit)."},
    "env.MADEIRA_POOL_RSRC_CUT": {"category": "Memory & JIT pool", "title": "DLL pool copies without their resources", "kind": "bool", "default": "0",
                "note": "madeira-doge, opt-in. 1: a DLL's JIT-pool copy stops at its .rsrc section when only .reloc and discardable sections follow it; resources and the relocation table are read from the PE view. shell32.dll 9.5 MB -> 1.1 MB per copy. [rsrc-cut] lines. Unset: whole copies."},
    "env.MADEIRA_X64_IMAGE_NOCOPY_BUILTINS": {"category": "Memory & JIT pool", "title": "Wine's pure-x64 builtins without a copy too", "kind": "bool", "default": "0",
                "note": "madeira-doge, opt-in. 1, with env.MADEIRA_X64_IMAGE_NOCOPY = 1 or env.MADEIRA_X64_IMAGE_NOCOPY_FIT = 1: Wine's own pure-x64 builtins (the sysx64 mixed-arch fallback) are treated like other pure-x64 images and run from the PE VA without a JIT-pool copy. RDR2's RockstarService.exe died (c0000135) when sysx64\\SHELL32.dll found no room. Unset: builtins keep their copy."},
    "env.MADEIRA_X64_IMAGE_NOCOPY_FIT": {"category": "Memory & JIT pool", "title": "Pure-x64 images without a copy when the JIT pool is full",
                "kind": "bool", "default": "0",
                "note": "madeira-doge (BCD 0.1.712, opt-in here): 1 in a game's file (Game details toggle): an x64-only image "
                        "whose JIT-pool copy cannot fit (larger than the whole pool, or than any free place of the pool now) "
                        "runs from its loaded image, as MADEIRA_X64_IMAGE_NOCOPY runs it, instead of failing the load "
                        "([jit-pool] EXHAUSTED). Images that may fit keep their copy. Unset or 0: nothing changes."},
    "env.MADEIRA_X64_IMAGE_NOCOPY": {"category": "Memory & JIT pool", "title": "Pure-x64 images without a JIT-pool copy",
                "kind": "bool", "default": "0",
                "note": "Default off. 1: an x64-only image (not ARM64EC hybrid, not a Wine builtin) in a 64-bit "
                        "process is not copied into the JIT pool; the emulator runs its code from the loaded "
                        "image, as 32-bit programs already do, and its executable protections are applied without "
                        "EXEC. Frees the pool for hybrid DLL copies and code buffers. Hybrid images keep their "
                        "copy. Set it in the game's own file; restart the session after changing it."},
    "env.MADEIRA_EC_HOOK_TRACE": {"category": "Debugging / logs", "title": "Log code patches the emulated copy misses",
                "kind": "bool", "default": "1",
                "note": "Default on, logging only. Compare executable PE sections and their pool copies before "
                        "sync, including x64 entry thunks. Separate budgets preserve later graphics-jump records "
                        "after native startup rewrites. A difference alone does not prove an inline hook. 0 disables it."},
    "env.MADEIRA_X64_GRAPHICS_ENTRY": {"category": "Direct3D 12 (Madeira)", "title": "Patchable x64 graphics method entries",
                "kind": "bool", "default": "0",
                "note": "Default off. 1 exposes typed x64 ARM64EC entries for swapchain Present/Present1, "
                        "ResizeBuffers/ResizeBuffers1 and queue ExecuteCommandLists/GetTimestampFrequency/GetClockCalibration/GetDesc/Signal/Wait. "
                        "With MADEIRA_DXGI_SRC=1, "
                        "also selects the factory's patchable MakeWindowAssociation and swapchain-creation entries. "
                        "The x64 entries use the loader's PE addresses so code patches and nearby allocations agree. "
                        "Existing native implementations remain behind the entries. Restart the game session."},
    "env.MADEIRA_POOL_TRIM": {"category": "Memory & JIT pool", "title": "Skip empty pages of DLL copies in the JIT pool",
                "kind": "int", "default": "0",
                "note": "madeira-doge (willfaust/Madeira PR #632, 2d587dd). 1: a DLL copied to a never-used JIT pool range leaves its "
                        "all-zero gap pages untouched (no memory, not warmed); 2: also skips a read-only .rsrc section. Logged as "
                        "[pool-trim] and the warmer's trimmed= field. Risk at 2: code reading resources through the pool copy sees zeros. 0: full copy."},
    "env.MADEIRA_POOL_LOW_IMAGES": {"category": "Memory & JIT pool", "title": "Small images in spare code-buffer space",
                "kind": "bool", "default": "0",
                "note": "Default off. If the normal JIT image allocation fails, copies up to 16 MB may use "
                        "unallocated region C, preserving 4 MB for code buffers. Requires pool-low; 64-bit "
                        "processes only. Does not shrink live buffers or the pool-low-margin."},
    "env.MADEIRA_IMAGE_PATCH_TRACE": {"category": "Debugging / logs", "title": "DLL code patch trace", "kind": "bool", "default": "0",
                "note": "1 logs up to 64 successful 1–16 byte executable-image protection requests and their PE/pool bytes. Read-only, owner-aware diagnostics; does not alter hooks or code."},
    "env.MADEIRA_DLL_LOCAL": {"category": "Wine core (ntdll)", "title": "App-local DLL reads", "kind": "text", "default": "",
                "note": "Optional semicolon-separated DLL filenames, including .dll. A source.dll=proxy.dll entry "
                        "redirects requests outside the executable's directory to that local proxy, preserving initial "
                        "loads from the executable's own directory. Bare filenames prefer the same local DLL. "
                        "Only read-only opens and attribute queries are redirected. Missing local files, "
                        "writes, create/delete operations, relative paths and non-file devices keep the normal path. "
                        "Off by default; set only in the game's own file."},
    "swap-mb": { "note": "Moves game data to a file on this device's storage when memory runs short, up to this size. Off by default; read at launch.", "category": "Memory & JIT pool","title": "Swap tier size", "kind": "choice",
                "choices": [("", "Off"), ("1024", "1 GB"), ("2048", "2 GB"), ("3072", "3 GB"), ("4096", "4 GB")]},
    "env.MADEIRA_SWAP_COVERAGE": {"category": "Memory & JIT pool", "note": "Which allocations the swap tier backs with its file (only when the tier is on). Large allocations (classic, the default): single 8 MB+ commits in the guest band. All allocations of 1 MB+ (blocks). 1 MB+ and overflow (wide): blocks plus allocations outside the band and fresh reservations. Whole reservations 4 MB+ (broad, ml1257): every new reservation of at least swap-min-mb (4 MB) below FEX's band backed whole when made, holes punched on decommit, swap-mb caps the disk it uses (a soft cap, checked when a block is backed). Unset: broad if swap-mode = 2, else classic.", "title": "Swap tier coverage", "kind": "choice",
                "choices": [("", "Large allocations (8 MB+)"), ("blocks", "All allocations of 1 MB+"), ("wide", "1 MB+ and overflow"), ("broad", "Whole reservations 4 MB+ (broad)")]},
    "swap-mode": {"category": "Memory & JIT pool", "title": "Swap tier mode (2 = broad)",
                "note": "2 selects broad swap coverage (ml1257) when env.MADEIRA_SWAP_COVERAGE is unset; any other value, classic. The coverage key wins when set."},
    "swap-min-mb": {"category": "Memory & JIT pool", "title": "Swap tier floor (MB)",
                "note": "The smallest allocation the swap tier backs (ml1257): 8 MB in classic, 1 MB in blocks and wide, 4 MB in broad unless set. MADEIRA_SWAP_MIN_KB overrides it for blocks, wide and broad."},
    "inproc-sync": { "category": "Synchronisation","title": "Madsync (in-process sync)", "default": "0",
                "note": "1 selects madsync (Settings > Sync engine > Madsync). Unset: fastsync, the default engine; 0 without env.MADEIRA_FASTSYNC: Wine standard sync."},
    # madeira-doge 2026-12-14: MHW hung with madsync (every game thread asleep in do_wait, no wakes).
    "madsync-wake-recheck": {"category": "Synchronisation", "title": "Madsync: re-check sleeping waits (fixes hangs)",
                "kind": "bool", "default": "0",
                "note": "Default off. Only with Madsync (inproc-sync = 1). A sleeping wait wakes every 4 ms and re-checks its "
                        "objects, so a wake that never arrived costs a few ms instead of a hang ([madsync] wake-recheck lines "
                        "count the rescues; a wait of 3 s+ logs what it waits on). A wait started inside another one on the "
                        "same thread gets its own waiter. Read once per game start.",
                "sources": ["build/madsync/madsync.c"]},
    "env.MADEIRA_FASTSYNC": {"category": "Synchronisation", "title": "Fastsync (in-process sync, default)", "kind": "choice",
                "note": "Fastsync is the default engine: with neither this nor inproc-sync set, the app exports auto. Settings > Sync engine > Fastsync removes both keys. Never runs while madsync is on. auto arms the fast wake path on heavy event traffic, 1 from the start, cells only answers polls, 0 is off.",
                "choices": [("", "Default (auto)"), ("auto", "Auto"), ("1", "On"), ("cells", "Poll answers only"), ("0", "Off")]},
    # Read by winemetal (the DXGI budget) and, for the opt-in D3DKMT adapter, by
    # build/win32u-unix/d3dkmt_ios.c; keep the DXMT category and note.
    "vram-mb": {"title": "Video memory budget (MB)", "category": "Direct3D 9/10/11 (DXMT)",
                "note": "ml1095: madeira.cfg vram-mb = N"},
    "pool": { "category": "Memory & JIT pool","title": "JIT pool size (MB)"},
    "barrier-render-uav": {"title": "Split render passes at UAV barriers",
                "note": "1 (default): a UAV barrier inside a render pass that has already drawn closes the pass, so a buffer a pixel shader wrote is complete before a later vertex shader of the same pass reads it (RE Engine's visibility G-buffer tile masks; Apple GPUs run a pass's vertex stage first). 0: ignore, as before."},
    "totalphys": { "category": "Memory & JIT pool","title": "Reported physical memory (MB)"},
    "eco": { "note": 'Runs guest threads at a lower iOS QoS class so the system favours efficiency and saves power; can cost speed. Class chosen by eco-qos.',"title": "Eco scheduling"},
    "eco-qos": {"title": "Eco QoS class", "kind": "choice", "note": "The QoS class guest threads run at while eco is on.",
                "choices": [("", "Utility (default)"), ("background", "Background"), ("initiated", "User initiated")]},
    "env.MADEIRA_WG_VIDEO": {"title": "Media: MP4 video (32-bit programs)",
                "note": "0 limits the media parser to MP3/WAV; by default MP4 with H.264/HEVC video decodes through VideoToolbox."},
    "env.MADEIRA_WOW_RWX_PLAIN": {"category": "Memory & JIT pool", "note": "Unset: a 32-bit window's anonymous RWX memory is plain read/write to the host once Wine Mono's libmono-2.0-x86.dll is mapped there (ml1279/ml1282). 1: in every 32-bit window. 0: never (stores go through the JIT pool's alias, and FEX's Mono bridge stays off)."},
    "env.MADEIRA_WINEMONO_BRIDGE": {"note": "FEX's Mono backpatcher bridge (ml712). On by itself for Wine Mono, 32- and 64-bit (ml1282/ml1286); for the 32-bit runtime in a guest window it also turns SMC detection off once the backpatcher is found (ml1280). 0 keeps it off."},
    "env.MADEIRA_MONO_DEFAULTS": {"category": "Wine libraries", "note": "Wine Mono, 32- and 64-bit: mscoree sets MONO_THREADS_SUSPEND=coop and adds keep-delegates to MONO_DEBUG before Mono loads, and puts the previous values back once Mono has read them (ml1282); values already set win. 0 sets nothing."},
    "cpu-count": {"title": "Reported CPU count (0 = device)"},
    "desktop-size": {"title": "Virtual desktop size (WxH)",
                     "note": "The developer interface's Wine desktop size (ml1127); its Resolution menu writes it (ml1157). Madeira Dock sessions without a game's Resolution use it too. Unset: this screen's shape at 1280x720's pixel count (ml1172: 1408x648 on a 19.5:9 iPhone, 1152x800 on an 11-inch iPad). Applies at the next app start."},
    "env.MADEIRA_DOCK_FRIENDSUI": {"category": "Steam & Dock", "title": "Dock host: Valve client friends UI switch", "kind": "bool",
             "default": "0",
             "sources": ["app/Madeira/MadeiraDock.swift"],
             "note": "madeira-doge: 0 (default) starts the Dock host with -nofriendsui, so Valve's client applies the persona "
                     "state itself (the Dock host clears the client's sign-in lock first). 1 passes -friendsui as builds "
                     "430-434 did (the client then only posts the state to a UI layer the Dock does not run)."},
    "env.MADEIRA_DOCK_LANGUAGE": {"category": "Steam & Dock", "title": "Dock host: Valve client language", "kind": "text",
             "default": "english",
             "note": "madeira-doge: passed to the Dock host as -language <value>, so the client's own dialogs are in a "
                     "language the prefix can draw (it has no CJK font). Empty: the account's own language."},
    "env.MADEIRA_DOCK_PRESENCE": {"category": "Steam & Dock", "title": "Friends see you as (Madeira Dock)", "kind": "choice",
             "default": "1",
             "note": "madeira-doge: once Valve's client in a Dock session is signed in, it is asked to set this persona "
                     "state (IClientFriends::SetPersonaState), so friends see the game being played. Unset or 1 online, "
                     "3 away, 7 invisible, 0 leaves the client's state alone (offline to friends, as before). January "
                     "2026 client only; any other client skips it. Settings > Steam has the same picker.",
             "choices": [("", "Online, playing the game"), ("3", "Away"), ("7", "Invisible"), ("0", "Offline (as before)")]},
    "d3d9": {"title": "Direct3D 9 frontend (32-bit)", "kind": "choice",
             "choices": [("", "Default (emulated)"), ("native", "Native ARM64 frontend")]},
    "fence-chain": {"title": "D3D12 fence chain mode"},
    "async-submit": {"title": "D3D12 asynchronous submission"},
    "upload-swap": {"title": "D3D12 upload buffers on file-backed memory"},
    "d3d12-typed-uav-load": {"title": "D3D12 typed UAV loads (report support)"},
    # Read by DXMT's DXGI and by win32u's display adapter (sysparams_ios.c); a
    # library entry's "Report an NVIDIA GPU" sets it.
    "env.DXMT_ENABLE_NVEXT": {"category": "Direct3D 9/10/11 (DXMT)", "title": "Report an NVIDIA GPU (all games)",
                "note": "1: DXGI names NVIDIA as the vendor, DXMT's NVAPI answers and win32u registers the display "
                        "adapter as a GeForce RTX 3060 (driver 581.57). Per game: Game details > Report an NVIDIA GPU, "
                        "which also sets the matching DXGI device id."},
    "ags-rewrite": {"title": "D3D12 AMD AGS 64-bit atomics rewrite"},
    "env.MADEIRA_EXE": {"title": "Program to start at launch (Windows path or name)"},
    "env.MADEIRA_ONBOARDING": {"title": "First-run Steam setup"},
    "env.MADEIRA_XINPUT": {"title": "Physical controllers (XInput)"},
    "env.MADEIRA_TOUCH_XINPUT": {"title": "Touch controller as XInput player 1"},
    "env.MADEIRA_DINPUT_PAD": {"title": "DirectInput joystick from the host gamepad"},
    # ml2100: the HID controller (build/wineserver/hidpad_ios.c, docs/CONTROLLERS.md).
    "env.MADEIRA_PAD_MODE": {"category": "Controllers", "title": "Controller API (player 1)", "kind": "choice",
                "note": "XInput (default): every controller is an Xbox pad. hid: player 1 becomes a HID game controller, "
                        "a DualSense (054C:0CE6) when it is a PlayStation pad, else a generic HID gamepad, and leaves "
                        "XInput. dualsense/generic force the identity. Read at session start; the game's own file wins.",
                "choices": [("", "XInput (default)"), ("hid", "DirectInput / HID"), ("dualsense", "HID, always a DualSense"),
                            ("generic", "HID, always a generic gamepad")],
                "sources": ["app/Madeira/GamepadInput.swift"]},
    "env.MADEIRA_HIDPAD": {"category": "Controllers",
                "note": "Set by the app at session start from env.MADEIRA_PAD_MODE (dualsense or generic) for the "
                        "wineserver and ntdll; not meant to be set by hand."},
    "env.MADEIRA_HIDPAD_NAME": {"category": "Controllers",
                "note": "Set by the app: the product string a generic HID gamepad reports (the physical pad's name)."},
    "env.MADEIRA_HIDPAD_XINPUT": {"category": "Controllers", "title": "HID mode: keep player 1 on XInput too", "kind": "bool",
                "default": "0",
                "note": "1: with the HID controller on, player 1 also stays an XInput pad. Off by default, so a game "
                        "that reads both APIs does not see the same pad twice.",
                "sources": ["app/Madeira/GamepadInput.swift"]},
    # ml2106: game output to the physical pad (app/Madeira/PadOutput.m).
    "env.MADEIRA_PAD_OUTPUT": {"category": "Controllers", "title": "Rumble, adaptive triggers and lightbar to the pad",
                "kind": "choice",
                "note": "On (default): XInput rumble plays on the controller (CoreHaptics), and in DualSense HID mode the "
                        "game's output reports drive rumble, adaptive triggers (closest GameController mode), lightbar "
                        "and player LEDs. hid: only the DualSense's; xinput: only XInput rumble; 0: none. Read at "
                        "session start; the game's own file wins.",
                "choices": [("", "On (default)"), ("hid", "DualSense output only"), ("xinput", "XInput rumble only"),
                            ("0", "Off")],
                "sources": ["app/Madeira/GamepadInput.swift", "app/Madeira/PadOutput.m"]},
    "env.MADEIRA_PROMOTE": {"title": "Hold the display at its maximum rate"},
    # madeira-bcd: GTA V Enhanced's Social Club (StikJITHelper.swift, process_ios.c, virtual_ios.c).
    "env.MADEIRA_POOL_IMAGES": {"category": "Memory & JIT pool", "title": "Wine's ARM64EC DLLs live in the JIT pool",
                "kind": "bool", "default": "0",
                "note": "Default off: every ARM64EC builtin DLL is mapped at a normal address (never executable on "
                        "iOS) and copied into the JIT pool, and a call that reaches the original address costs a "
                        "Mach exception. 1: such a DLL is mapped directly in the pool -- one copy, executable where it "
                        "is, no redirect; its data pages are protected on the pool pages. ntdll and non-builtin images "
                        "keep the copy. Needs 16 KB section alignment (Wine's builtins have it). Restart the session "
                        "after changing it.",
                "sources": ["build/ntdll-unix/virtual_ios.c"]},
    "pool-split": {"category": "Memory & JIT pool", "title": "Split JIT pool around the main thread's stack",
                "kind": "bool", "default": "0",
                "note": "1: when the pool would shrink below its size (pool, 896 MB by default) because the main "
                        "thread's stack splits the only executable band, the free run above the stack becomes a "
                        "second debugger region and both form one pool (about 880 MB instead of 560-630 MB). Costs "
                        "the second region's size in memory. Off by default; read at launch, the game's own file "
                        "wins."},
    "pool-page-fit": {"category": "Memory & JIT pool", "title": "Fit split pool regions to memory pages",
                "kind": "bool", "default": "0",
                "note": "With pool-split on: fit regions A/B to 16 KB pages instead of 16 MB steps, retaining small "
                        "remainders in free runs without increasing the requested pool budget. With pool-low on, "
                        "also fit region C to pages while preserving pool-low-margin. Costs the additional pages in memory. Off by default; read at "
                        "launch, the game's own file wins. Restart Madeira and enable JIT again after changing it."},
    "pool-pair": {"category": "Memory & JIT pool", "title": "Split JIT pool: prefer two runs above the window",
                "kind": "bool", "default": "1",
                "note": "With pool-split on: the pool takes two runs above the 0x140000000 executable window when "
                        "together they are larger than the single run it would get -- whether that run lies below the "
                        "window, where the pool cannot split (GTA V: 368 + 320 MB instead of 464 MB), or is the higher "
                        "of two runs above it (The Adventures of Elliot: 240 + 288 MB instead of 288 MB). Falls back to "
                        "the single run if the placement misses. On by default; 0 turns it off. Read at launch, the "
                        "game's own file wins."},
    "pool-low": {"category": "Memory & JIT pool", "title": "JIT code buffers below the executable window",
                "kind": "bool", "default": "0",
                "note": "1: the largest free run below the 0x140000000 executable window (less pool-low-margin) "
                        "becomes a third debugger region for the emulator's code buffers, so the whole JIT pool is "
                        "left to DLL copies (GTA V: about 300 MB more). Needs the pool above the window; costs the "
                        "region's size in memory. Off by default; read at launch, the game's own file wins."},
    "pool-low-margin": {"category": "Memory & JIT pool", "title": "Code-buffer region: MB left free below the window",
                "kind": "int", "default": "128",
                "note": "With pool-low on: how much of the free run below the executable window stays free for "
                        "programs that load there (child processes' main executables). 128 by default."},
    "env.MADEIRA_SC_CEF": {"category": "Wine core (ntdll)", "title": "Social Club's Chromium in one process",
                "kind": "bool", "default": "1",
                "note": "On by default; 0 turns it off. SocialClubHelper.exe runs --single-process with "
                        "PartitionAllocBackupRefPtr disabled and V8 --jitless (MADEIRA_JITLESS = 0 keeps V8's JIT), its "
                        "--type= children are refused, and a process with socialclub.dll mapped that is not the "
                        "helper (the game) gets no JIT-pool copy of libcef.dll: its load fails, as it did when the "
                        "pool was full. No effect on programs without Social Club."},
    "env.MADEIRA_SC_CEF_FLAGS": {"category": "Wine core (ntdll)", "title": "Extra SocialClubHelper.exe switches",
                "note": "Appended verbatim to SocialClubHelper.exe's command line while env.MADEIRA_SC_CEF is on, "
                        "e.g. --disable-gpu or --enable-logging=file --v=1."},
    "env.MADEIRA_SC_PA_POOLS": {"category": "Memory & JIT pool", "title": "Room for Social Club's PartitionAlloc pools",
                "kind": "choice", "default": "",
                "choices": [("", "Off"), ("1", "Layout 1 (chrome_elf.dll only)"), ("2", "Layout 2 (chrome_elf, libcef, Oilpan)")],
                "note": "1: Wine boots with the emulator's arena at 0x7d00000000 (12 GB instead of 16 GB) and keeps "
                        "0x7c00000000 +4 GB free, so SocialClubHelper.exe's 32 GB PartitionAlloc reservation, which "
                        "must start on a 32 GB boundary, gets 0x7800000000 (20 GB of it really reserved). 2: also "
                        "libcef.dll's (0x7000000000) and Oilpan's; the JIT pool's RW alias moves to 0x7900000000. "
                        "Off by default; set it in the game's own file; read at session start."},
    # madeira-bcd: the opt-in source build of DXMT's 64-bit dxgi.dll (tools/build-dxgi-dll.sh).
    "env.MADEIRA_DXGI_SRC": {"category": "Direct3D 9/10/11 (DXMT)", "title": "DXGI built from DXMT source (IDXGIFactory7)",
                "kind": "bool", "default": "0",
                "note": "1: the game runs the 64-bit dxgi.dll the CI builds from the dxmt submodule (dxgi-src.dll): "
                        "upstream's DXMT dxgi plus IDXGIFactory7 and EnumAdapterByLuid (GTA V Enhanced stops with "
                        "ERR_GFX_D3D_NOD3D12 without Factory7). Off (default): upstream's committed dxgi.dll. Set it in "
                        "the game's own file, not for every game; read at session start."},
    # madeira-bcd: the opt-in source build of DXMT's 64-bit d3d11.dll (tools/build-d3d11-dll.sh).
    "env.MADEIRA_D3D11_SRC": {"category": "Direct3D 9/10/11 (DXMT)", "title": "D3D11 built from DXMT source (context state swap)",
                "kind": "bool", "default": "0",
                "note": "1: the game runs the 64-bit d3d11.dll the CI builds from the dxmt submodule (d3d11-src.dll): "
                        "upstream's DXMT d3d11 plus SwapDeviceContextState, which Wine's Direct2D (d2d1) calls and "
                        "upstream's aborts in (Rockstar Games Launcher exited with code 3). Off (default): upstream's "
                        "committed d3d11.dll. Set it in the game's own file, not for every game; read at session start."},
    # madeira-bcd: the D3D12/DXGI GPU as a D3DKMT adapter (build/win32u-unix/d3dkmt_ios.c).
    "env.MADEIRA_KMT_ADAPTER": {"category": "Windows, display & input", "title": "D3DKMT adapter for the GPU (WDDM 3.1)",
                "kind": "bool", "default": "0",
                "note": "1: D3DKMTEnumAdapters2 lists the GPU DXGI and D3D12 report (same LUID) and "
                        "D3DKMTQueryAdapterInfo answers like a WDDM 3.1 driver (driver version, caps, device ids, "
                        "memory, performance data); with env.MADEIRA_DXGI_SRC = 1 DXGI's CheckInterfaceSupport gives "
                        "the same driver version. Off (default): no adapter is listed, as before. Set it in the game's "
                        "own file; read at session start."},
    # madeira-bcd: the wineserver request-path switches (willfaust/Madeira #294).
    "env.MADEIRA_SRV_DIRECT": {"category": "Wine server", "title": "Run simple server requests on the calling thread",
                "kind": "text", "default": "0",
                "choices": [("", "Off (default)"), ("1", "Files, handles, registry, events, semaphores"),
                            ("2", "Also waits, timers and the cursor")],
                "sources": ["build/wineserver/request_ios.c", "build/wineserver/fd_ios.c", "build/ntdll-unix/server_ios.c"],
                "note": "Default off. 1: the Wine server's simplest requests (opening files and their descriptors, "
                        "closing handles, mappings looked up, registry keys and values, events, semaphores, mutexes, "
                        "completion ports) run on the thread that asks, under the server's lock, instead of a round "
                        "trip through a pipe to the server thread: no thread switches, and the work runs on the asking "
                        "thread's core. 2: waits (select), timers and set_cursor too. Every other request goes through "
                        "the pipe as before. Horizon Zero Dawn's menu sends ~7000 requests a second. Read at each launch."},
    "env.MADEIRA_SRV_ECO_FOLLOW": {"category": "Wine server", "title": "Server thread follows ECO",
                "kind": "bool", "default": "0",
                "sources": ["build/wineserver/fd_ios.c", "app/Madeira/WineProcessBridge.m"],
                "note": "Default off. 1: while ECO is on, the Wine server thread runs at utility QoS (ECO's default "
                        "class) instead of user-interactive, so it moves to the efficiency cores with the game's "
                        "threads, and back when ECO goes off. In Horizon Zero Dawn's menu with "
                        "eco = 1 the server was the only thread left on a performance core (0.54 cores at ~3.9 GHz). "
                        "Server requests may take longer. Read at each launch."},
    "env.MADEIRA_SRV_IDLE_US": {"category": "Wine server", "title": "Server loop's longest sleep (us)",
                "kind": "int", "default": "1000",
                "sources": ["build/wineserver/fd_ios.c", "app/Madeira/WineProcessBridge.m"],
                "note": "Default 1000 (1 ms, as before); 100 to 50000. Requests and timers wake the Wine server at "
                        "once; only its socket polls and fd scans wait for this tick, so a longer one means fewer "
                        "server wake-ups while idle (1000 a second at the default) and slower readiness of network "
                        "sockets and pipes. Mostly useful with env.MADEIRA_SRV_DIRECT. Read at each launch."},
    "env.MADEIRA_SRV_FD_SOCKET": {"category": "Wine server", "title": "File descriptors through the process socket",
                "kind": "bool", "default": "0",
                "sources": ["build/ntdll-unix/server_ios.c", "build/wineserver/fd_ios.c"],
                "note": "Kill switch, default 0: a file's descriptor comes back in the server's get_handle_fd reply "
                        "(a copy the server makes; it shares this process's descriptor table), the same descriptor "
                        "without a sendmsg, a recvmsg, an fcntl and two server log lines per file. 1: through the "
                        "process socket, as before. Read once per app run."},
    "env.MADEIRA_DIRCACHE": {"category": "Wine core (ntdll)", "title": "Remember directory listings for file lookups",
                "kind": "bool", "default": "1",
                "sources": ["tools/patch-wine-dircache.py"],
                "note": "Kill switch, default 1: a file name that does not match in its exact case is looked up in "
                        "an in-memory copy of its directory instead of a volume query and a directory read each "
                        "time (twice when the name is absent). Source-engine games such as Team Fortress 2 probe "
                        "thousands of absent paths while loading and during play. 0: as before. Read once per app run. "
                        "(upstream PR #427 / willfaust/wine #57, applied as a build-time patch.)"},
    "env.MADEIRA_DIRCACHE_TTL_MS": {"category": "Wine core (ntdll)", "title": "Directory listing trust window (ms)",
                "kind": "int", "default": "1000",
                "sources": ["tools/patch-wine-dircache.py"],
                "note": "How long a remembered listing is used without checking the directory, while no file was "
                        "created, renamed, linked or deleted through Wine. After that one stat of the directory "
                        "decides whether it is read again. 0 checks it on every lookup. Read once per app run."},
    "env.MADEIRA_SRV_LOG_ALL": {"category": "Wine server", "title": "Every per-descriptor server log line",
                "kind": "bool", "default": "0",
                "sources": ["build/wineserver/fd_ios.c", "build/wineserver/request_ios.c"],
                "note": "Kill switch, default 0: the Wine server's add_poll_user and send_client_fd log lines (one per "
                        "opened file or descriptor sent, each a formatted write to the log file on the server thread) "
                        "are written for their first 64 and then every 1000th; a failed send is always written. 1: "
                        "every line, as before. Read at each launch."},
    # madeira-bcd: the frame-cap power governor (build/ntdll-unix/server_ios.c ios_fps_gov_step,
    # madeira-d3d12 Present, tools/patch-winemetal-fps-cap.py).
    "env.MADEIRA_FPS_CAP": {"category": "Windows, display & input", "title": "Fixed frame cap (fps)",
                "kind": "int", "default": "",
                "sources": ["build/ntdll-unix/server_ios.c", "madeira-d3d12/src/pe/madeira_d3d12.c",
                            "tools/patch-winemetal-fps-cap.py"],
                "note": "Unset (default): no cap beyond the FPS limit. 10-120: frames start at most N times a second for "
                        "the whole session: a Direct3D 12 game's thread waits after each Present, a DXMT game's encode "
                        "thread before each present (a timed kernel wait, not a spin). Any value, e.g. 20 or 24, unlike "
                        "the FPS limit's 30/40/60; the lower of the two applies. While it is set, env.MADEIRA_FPS_GOV_MW "
                        "is ignored. Needs the [xp] sampler (MADEIRA_PROBES not 0). Read at session start."},
    "env.MADEIRA_FPS_GOV_MW": {"category": "Windows, display & input", "title": "Hold CPU power with a frame cap (mW)",
                "kind": "int", "default": "",
                "sources": ["build/ntdll-unix/server_ios.c", "madeira-d3d12/src/pe/madeira_d3d12.c",
                            "tools/patch-winemetal-fps-cap.py"],
                "note": "Unset (default): off. N: while the game presents, the process's CPU power ([xp]'s energy) is "
                        "held at N mW on average by moving a frame cap between 60, 40, 30, 24 and 20 fps (at most one "
                        "step per 3 s; held while nothing presents); it moves no thread to the efficiency cores. "
                        "Menus and loading at 3-4 W fill the budget after which iOS clamps the "
                        "CPU; e.g. 1500 keeps a 60 fps menu near 30-40 fps. [fps-gov] lines every 10 s. "
                        "env.MADEIRA_FPS_GOV_MIN / _MAX (20 / 60) bound the cap, _BAND_MJ (1500) is the energy the "
                        "average may drift before it moves. Needs the [xp] sampler. Read at session start."},
    "env.MADEIRA_FPS_THERMAL_CAP": {"category": "Windows, display & input", "title": "Frame cap while the device is hot (fps)",
                "kind": "int", "default": "",
                "sources": ["build/ntdll-unix/server_ios.c", "app/Madeira/WineProcessBridge.m"],
                "note": "Unset (default): off. 10-120: while iOS reports the device serious or critical "
                        "(env.MADEIRA_FPS_THERMAL_AT = fair / serious / critical), frames start at most N times a second, "
                        "with the same low-latency wait as env.MADEIRA_FPS_CAP; the cap is lifted again at nominal. "
                        "With MADEIRA_FPS_CAP the lower of the two applies while hot; with the governor, its step capped "
                        "at N. [fps-gov] logs each change. Read at session start."},
    "env.MADEIRA_FPS_THERMAL_AT": {"category": "Windows, display & input", "title": "Thermal frame cap: hot from",
                "kind": "text", "default": "serious", "sources": ["build/ntdll-unix/server_ios.c"],
                "note": "Only with env.MADEIRA_FPS_THERMAL_CAP set: the thermal state from which the cap applies: fair, "
                        "serious (default) or critical. Read at session start."},
    "env.MADEIRA_FPS_GOV_MAX": {"category": "Windows, display & input", "title": "Frame-cap governor: highest cap (fps)",
                "kind": "int", "default": "60", "sources": ["build/ntdll-unix/server_ios.c"],
                "note": "Only with env.MADEIRA_FPS_GOV_MW set: the highest frame cap the governor uses, the largest of "
                        "60, 40, 30, 24 and 20 at or below this value (20 when lower). Unset: 60. Read at session start."},
    "env.MADEIRA_FPS_GOV_MIN": {"category": "Windows, display & input", "title": "Frame-cap governor: lowest cap (fps)",
                "kind": "int", "default": "20", "sources": ["build/ntdll-unix/server_ios.c"],
                "note": "Only with env.MADEIRA_FPS_GOV_MW set: the lowest frame cap the governor goes down to, the "
                        "smallest of 60, 40, 30, 24 and 20 at or above this value, never above the highest cap. "
                        "Unset: 20. Read at session start."},
    "env.MADEIRA_FPS_GOV_BAND_MJ": {"category": "Windows, display & input", "title": "Frame-cap governor: energy band (mJ)",
                "kind": "int", "default": "1500", "sources": ["build/ntdll-unix/server_ios.c"],
                "note": "Only with env.MADEIRA_FPS_GOV_MW set: how much energy the running balance may drift above or "
                        "below the target before the cap moves one step (100-100000; unset or out of range: 1500). "
                        "Smaller moves the cap sooner and more often. Read at session start."},
    "dxmt": {"title": "DXMT options (a=b;c=d)",
             "note": "Exported as DXMT_CONFIG with the options joined by ';', a library game's own dxmt options after these: "
                     "e.g. d3d11.mipClampBC=1;d3d11.preferredMaxFrameRate=30. DXMT reads at most 259 characters of it, "
                     "and nothing at all from a longer value (ml1255)."},
    "metalfx-upscale": {"title": "MetalFX upscaling factor", "kind": "choice",
             "note": "Scales the presented picture with Apple's MetalFX spatial scaler (Direct3D 11 and 12). Usually set per game in Game details > Display.",
             "choices": [("", "Off"), ("1.5", "1.5x"), ("2", "2x")]},
}


def category(path):
    p = path.replace("\\", "/")
    rules = [
        ("madeira-d3d12", "Direct3D 12"), ("dxmt", "Direct3D 9/10/11 (DXMT)"),
        ("madeira-dock", "Steam & Dock"), ("FEX/", "x86 emulation (FEX)"),
        ("winegstreamer", "Media"), ("audio", "Audio"), ("madsync", "Synchronisation"),
        ("/sync", "Synchronisation"), ("virtual_ios", "Memory & JIT pool"), ("JITAllocator", "Memory & JIT pool"),
        ("StikJIT", "Memory & JIT pool"), ("signal_", "Exceptions & threads"), ("thread", "Exceptions & threads"),
        ("wine/server", "Wine server"), ("wineserver", "Wine server"), ("win32u", "Windows, display & input"),
        ("Winios", "Windows, display & input"), ("Input", "Windows, display & input"), ("Gamepad", "Controllers"),
        ("Touch", "Controllers"), ("dinput", "Controllers"), ("xinput", "Controllers"),
        ("Steam", "Steam & Dock"), ("Dock", "Steam & Dock"), ("Onboarding", "Steam & Dock"),
        ("Library", "App & front end"), ("FPSOverlay", "App & front end"), ("app/Madeira", "App & front end"),
        ("ntdll", "Wine core (ntdll)"), ("wine/dlls", "Wine libraries"), ("build/", "Wine core (ntdll)"),
    ]
    for needle, name in rules:
        if needle in p:
            return name
    return "Other"


def comment_near(lines, i):
    """The comment on line i, else the nearest comment block within 8 lines above."""
    def trailing(line):
        for m in re.finditer(r'//+|/\*+', line):
            if line[:m.start()].count('"') % 2 == 0:   # not inside a string literal
                return line[m.end():]
        return None
    parts = []
    t = trailing(lines[i])
    if t and t.strip(" */"):
        parts.append(t)
    else:
        j = i - 1
        while j >= 0 and j >= i - 8 and not lines[j].strip().startswith(("//", "/*", "*")) \
                and not lines[j].rstrip().endswith("*/"):
            j -= 1
        block = []
        while j >= 0 and j >= i - 14:
            t = lines[j].strip()
            if t.startswith(("//", "/*", "*")) or t.endswith("*/"):
                if not t.startswith(("//", "/*", "*")):
                    t = trailing(t) or t
                block.insert(0, t)
                j -= 1
            else:
                break
        parts += block
    text = " ".join(parts)
    text = re.sub(r'/\*+|\*+/|//+', ' ', text)
    text = re.sub(r'(^|\s)\*(\s|$)', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip(" *-")
    return (text[:237] + "...") if len(text) > 240 else text


def scan():
    opts = {}
    for repo, dirs in REPOS.items():
        base = os.path.join(ROOT, repo)
        if not os.path.isdir(base):
            continue
        out = subprocess.run(["git", "-C", base, "ls-files", "--"] + dirs,
                             capture_output=True, text=True).stdout.split()
        for rel in out:
            path = os.path.normpath(os.path.join(repo, rel))
            if not path.endswith(EXT) or any(s in path for s in SKIP):
                continue
            try:
                txt = open(os.path.join(ROOT, path), errors="ignore").read()
            except OSError:
                continue
            lines = txt.split("\n")
            for pat, is_env in ((CFG, False), (ENV, True)):
                for m in pat.finditer(txt):
                    reader, name, arg = m.group(1), m.group(2), (m.group(3) or "").strip()
                    if is_env or reader == "MadeiraConfig.flag":
                        key = "env." + name
                    else:
                        key = name
                    ln = txt.count("\n", 0, m.start())
                    kind = "bool" if reader in BOOL_READERS else "int" if reader in INT_READERS else "text"
                    dflt = ""
                    if reader in ("madeira_cfg_int", "madeira_cfg_bool", "mad_cfg_int_pe"):
                        dflt = arg if re.fullmatch(r'-?\d+|0x[0-9a-fA-F]+', arg or "") else ""
                    elif reader in ("MadeiraConfig.flag", "flag", "envFlag"):
                        dflt = "0" if arg.endswith("false") else "1" if (not arg or arg.endswith("true")) else ""
                    elif reader in ("madeiraSwitch", "madeira_switch_for_caller"):
                        dflt = "32-bit only"
                    elif reader == "MadeiraConfig.bool":
                        dflt = "1" if arg.endswith("true") else "0"
                    o = opts.setdefault(key, {"key": key, "kind": kind, "default": dflt, "sites": []})
                    if o["kind"] == "text" and kind != "text":
                        o["kind"] = kind
                    if not o["default"] and dflt:
                        o["default"] = dflt
                    o["sites"].append((path, ln + 1, comment_near(lines, ln)))
    # The engine code that acts on an option describes it better than the
    # Settings UI that merely reads it back: prefer sites outside app/.
    for o in opts.values():
        sites = sorted(o.pop("sites"), key=lambda s: (s[0].startswith("app/"), s[0], s[1]))
        o["category"] = category(sites[0][0])
        o["note"] = next((n for _, _, n in sites if n), "")
        files = []
        for p, _, _ in sites:                 # file names only: line numbers would make
            if p not in files:                # the catalog stale on every unrelated edit
                files.append(p)
        o["sources"] = files[:3]
    for key, extra in OVERLAY.items():
        o = opts.setdefault(key, {"key": key, "kind": "text", "default": "", "category": "App & front end",
                                  "note": "", "sources": []})
        o.update({k: v for k, v in extra.items()})
    return [opts[k] for k in sorted(opts, key=lambda k: (opts[k]["category"], k.lower()))]


def swift_str(s):
    return json.dumps(s, ensure_ascii=False)


def render(opts):
    out = ["// Generated by build/tools/gen-config-catalog.py from the sources that read each option.",
           "// Do not edit by hand: run the script (tests/host/check-config-catalog.py fails when stale).",
           "", "extension ConfigCatalog {", "    static let generated: [ConfigOption] = ["]
    for o in opts:
        choices = ", ".join(f"({swift_str(v)}, {swift_str(l)})" for v, l in o.get("choices", []))
        sources = ", ".join(swift_str(s) for s in o["sources"])
        out.append(f'        ConfigOption(key: {swift_str(o["key"])}, title: {swift_str(o.get("title", ""))}, '
                   f'kind: .{o["kind"]}, defaultValue: {swift_str(o["default"])}, '
                   f'category: {swift_str(o["category"])}, note: {swift_str(o["note"])}, '
                   f'choices: [{choices}], sources: [{sources}]),')
    out += ["    ]", "}", ""]
    return "\n".join(out)


def main():
    text = render(scan())
    if "--check" in sys.argv:
        cur = open(OUT).read() if os.path.exists(OUT) else ""
        if cur != text:
            print("ConfigCatalog.generated.swift is out of date: run build/tools/gen-config-catalog.py")
            return 1
        print("ConfigCatalog.generated.swift is current")
        return 0
    open(OUT, "w").write(text)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
