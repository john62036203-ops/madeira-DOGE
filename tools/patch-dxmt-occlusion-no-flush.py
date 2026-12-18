#!/usr/bin/env python3
"""MADEIRA_D3D11_OCCLUSION_NO_FLUSH: ending an occlusion query no longer asks for a flush.

From willfaust/Madeira PR #684 (Muhammad Mugni Hadi, build/dxmt-patches/0003-dxmt-occlusion-no-flush-and-bc-stream-
quiet.patch; there it is on unless set to 0). DXMT sets promote_flush on every End() of a D3D11_QUERY_OCCLUSION or
D3D11_QUERY_OCCLUSION_PREDICATE query, on the immediate context and on deferred contexts (the flag travels with the
command list). The next pass boundary then commits the chunk, so a frame with occlusion queries is cut into more
Metal command buffers and render passes than its draws need. With the switch on those two End() paths leave
promote_flush alone; the chunk is still committed by Present, by Flush and by a GetData that is not
D3D11_ASYNC_GETDATA_DONOTFLUSH, so a query result can arrive later than before but is not lost.

env.MADEIRA_D3D11_OCCLUSION_NO_FLUSH = 1 (any non-empty value other than 0, read once): on. Unset or 0: as before.
Logged once as [d3d11-occ-no-flush]. Upstream's bc-stream log change in the same patch is not taken.

Applied by tools/build-d3d11-dll.sh to its copy of the sources (argument: that d3d11 directory). Source-built d3d11
only (env.MADEIRA_D3D11_SRC = 1). All or nothing; idempotent; fails by name if an anchor moved.
"""
import pathlib
import sys

DIR = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "dxmt/src/d3d11")
MARKER = "madeira-doge: occlusion no flush"

CLASS_ANCHOR = "class MTLD3D11CommandList : public ManagedDeviceChild<ID3D11CommandList> {\n"
HELPER = """/* madeira-doge: occlusion no flush (tools/patch-dxmt-occlusion-no-flush.py; willfaust/Madeira PR #684) */
inline bool
madOcclusionNoFlush() {
  static const bool on = [] {
    const std::string v = env::getEnvVar("MADEIRA_D3D11_OCCLUSION_NO_FLUSH");
    const bool r = !v.empty() && v != "0";
    if (r)
      ERR("[d3d11-occ-no-flush] MADEIRA_D3D11_OCCLUSION_NO_FLUSH=", v, " (End of an occlusion query does not ask for a flush)");
    return r;
  }();
  return on;
}

"""

INCLUDE_OLD = '#include "d3d11_context.hpp"\n'
INCLUDE_NEW = INCLUDE_OLD + '#include "util_env.hpp"   /* madeira-doge: occlusion no flush */\n#include <string>\n'

DEF_OLD = """        return;
      }
      promote_flush = true;
      EmitST([query_id = building_query->second.second](ArgumentEncodingContext &enc) mutable {
"""
DEF_NEW = """        return;
      }
      if (!madOcclusionNoFlush())   /* madeira-doge: occlusion no flush */
        promote_flush = true;
      EmitST([query_id = building_query->second.second](ArgumentEncodingContext &enc) mutable {
"""

IMM_OLD = """          enc.endVisibilityResultQuery(std::move(qeury_));
        });
      promote_flush = true;
      break;
"""
IMM_NEW = """          enc.endVisibilityResultQuery(std::move(qeury_));
        });
      if (!madOcclusionNoFlush())   /* madeira-doge: occlusion no flush */
        promote_flush = true;
      break;
"""


def main():
    impl, deff, imm = (DIR / n for n in ("d3d11_context_impl.cpp", "d3d11_context_def.cpp", "d3d11_context_imm.cpp"))
    texts = {p: p.read_text() for p in (impl, deff, imm)}
    if MARKER in texts[impl]:
        print(f"{DIR}: already patched")
        return 0
    edits = ((impl, "d3d11_context.hpp include", INCLUDE_OLD, INCLUDE_NEW),
             (impl, "command list class", CLASS_ANCHOR, HELPER + CLASS_ANCHOR),
             (deff, "deferred End(OCCLUSION)", DEF_OLD, DEF_NEW),
             (imm, "immediate End(OCCLUSION)", IMM_OLD, IMM_NEW))
    for path, what, old, _ in edits:
        n = texts[path].count(old)
        if n != 1:
            print(f"{path}: anchor '{what}' found {n} times (want 1); not patched", file=sys.stderr)
            return 1
    for path, _, old, new in edits:
        texts[path] = texts[path].replace(old, new, 1)
    for path, text in texts.items():
        path.write_text(text)
    print(f"{DIR}: MADEIRA_D3D11_OCCLUSION_NO_FLUSH (opt-in) added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
