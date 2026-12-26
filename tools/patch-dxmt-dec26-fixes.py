#!/usr/bin/env python3
"""Apply two upstream DXMT correctness repairs and an opt-in headroom fix.

DXMT pin db546ee466ad50ec6463edb5fa183de11db43761. The two DXMT fixes
are by Feifan He (CodeWeavers), upstream 9839e55 / f9beaea, GPL-3.0
components as licensed in DXMT. See docs/DXMT-DEC26.md.
"""
from pathlib import Path
import argparse

def replace_exact(s, old, new, label, count=1):
    if s.count(new) == count and s.count(old) == 0:
        return s
    if s.count(old) != count or s.count(new):
        raise ValueError(f"{label}: unexpected source (expected {count} old anchors)")
    return s.replace(old, new)

def patch_cfg(s):
    s = replace_exact(
        s,
        "      bb->target = BasicBlockUnconditionalBranch{clone(func_entries.at(call->func_id))};",
        "      // DXMT upstream 9839e55 (Feifan He): save the return point before invalidating call.\n"
        "      auto call_return_point = call->return_point;\n"
        "      bb->target = BasicBlockUnconditionalBranch{clone(func_entries.at(call->func_id))};",
        "shader call return save",
    ) if "auto call_return_point = call->return_point;" not in s else s
    if s.count("      auto call_return_point = call->return_point;\n"
               "      bb->target = BasicBlockUnconditionalBranch{clone(func_entries.at(call->func_id))};") != 1:
        raise ValueError("shader call return save: unexpected placement")
    return replace_exact(
        s,
        "                [&](BasicBlockReturn ret) -> BasicBlockTarget {\n"
        "                  return BasicBlockUnconditionalBranch{call->return_point};",
        "                [=](BasicBlockReturn ret) -> BasicBlockTarget {\n"
        "                  return BasicBlockUnconditionalBranch{call_return_point};",
        "shader call return redirect",
    )

def patch_mip(s):
    return replace_exact(
        s,
        "  encoder_info->width = texture->width();\n"
        "  encoder_info->height = texture->height();",
        "  // DXMT upstream f9beaea (Feifan He): use the actual viewed mip extent.\n"
        "  encoder_info->width = texture->width(viewId);\n"
        "  encoder_info->height = texture->height(viewId);",
        "color and depth mip clears", 2,
    )

HEADROOM_HELPER = """/* DOGE headroom-zero: distinguish an unavailable metric from a real zero
 * after the process has previously reported positive room. Inspired by
 * Madeira 0.3.6 patch 0092, credited there to BCD/thebcd69.
 * The existing behavior is unchanged without the per-game switch. */
static int doge_headroom_valid(uint64_t available, uint64_t footprint, int accept_zero) {
  static atomic_int had_sample;
  if (available > 0) {
    atomic_store_explicit(&had_sample, 1, memory_order_relaxed);
    return 1;
  }
  return accept_zero && footprint > 0 &&
         atomic_load_explicit(&had_sample, memory_order_relaxed);
}
"""
def patch_headroom(s):
    marker = "static NTSTATUS _madeira_ctl(void *args) {"
    if HEADROOM_HELPER not in s:
        if s.count(marker) != 1 or "doge_headroom_valid(" in s:
            raise ValueError("headroom helper: unexpected source")
        s = s.replace(marker, HEADROOM_HELPER + "\n" + marker)
    return replace_exact(
        s,
        "    avail = madeira_avail_memory(foot);\n    if (!avail) break;\n    a->len = avail;",
        "    avail = madeira_avail_memory(foot);\n"
        "    if (!doge_headroom_valid(avail, foot, madeira_cfg_int(\"headroom-zero\", 0) > 0)) break;\n"
        "    a->len = avail;",
        "headroom op 7"
    )

def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path, nargs="?", default=Path("dxmt"))
    args = p.parse_args()
    edits = {}
    for rel, transform in [
        ("src/airconv/dxbc_converter_cfg.cpp", patch_cfg),
        ("src/dxmt/dxmt_context.cpp", patch_mip),
        ("src/winemetal/unix/winemetal_unix.c", patch_headroom),
    ]:
        dest = args.root / rel
        source = dest.read_text()
        result = transform(source)
        if transform(result) != result:
            raise ValueError(f"{rel}: not idempotent")
        edits[dest] = (source, result)
    # All anchors validated before any edits.
    for dest, (source, result) in edits.items():
        if result != source:
            dest.write_text(result)
        print(f"DXMT Dec26: {dest.name} {'applied' if result != source else 'already applied'}")

if __name__ == "__main__":
    main()
