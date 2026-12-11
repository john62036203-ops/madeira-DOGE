#!/usr/bin/env python3
"""airconv: a DXBC instruction it does not know fails that one shader instead of ending the game.

madeira-doge, OFF by default (MADEIRA_AIRCONV_SOFT_OP=1 turns it on). From BCD
0.1.1009 (tools/patch-dxmt-airconv-unhandled-op.py): Devil May Cry 5 has a
shader with DXBC opcode 202 (FTOD, float to double); readInstruction's
`default:` case is assert(0), which aborts the whole process. With the switch
on the instruction is remembered, the control-flow reader stops, and
SM50Initialize returns an error, which DXMT's pipeline cache already turns
into E_FAIL from Create*Shader. With the switch unset the old code runs
unchanged.

Idempotent; fails by name when an anchor moved. Run from the repository root
(or pass the dxmt/src directory).
"""
import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path("dxmt/src")
MARKER = "madeira-doge: airconv-unhandled-op"

EDITS = [
    ("airconv/dxbc_converter.hpp",
     "  uint32_t pull_mode_reg_mask = 0;\n};\n",
     "  uint32_t pull_mode_reg_mask = 0;\n"
     "  uint32_t madeira_unsupported_opcode = 0; /* " + MARKER + " */\n"
     "};\n"),
    ("airconv/dxbc_instructions.cpp",
     """  default: {
    llvm::outs() << "unhandled dxbc instruction " << Inst.OpCode() << "\\n";
    assert(0 && "unhandled dxbc instruction");
  }
""",
     """  default: {
    { /* """ + MARKER + """ (BCD 0.1.1009; Devil May Cry 5, opcode 202 FTOD) */
      static int mad_soft_op = -1;
      if (mad_soft_op < 0) {
        const char *e = getenv("MADEIRA_AIRCONV_SOFT_OP");
        mad_soft_op = (e && e[0] == '1') ? 1 : 0;
      }
      if (mad_soft_op) {
        fprintf(stderr, "[airconv] unhandled dxbc instruction %u: this shader fails, the game goes on (MADEIRA_AIRCONV_SOFT_OP)\\n",
                (unsigned)Inst.OpCode());
        shader_info.madeira_unsupported_opcode = (uint32_t)Inst.OpCode();
        return InstNop{};
      }
    }
    llvm::outs() << "unhandled dxbc instruction " << Inst.OpCode() << "\\n";
    assert(0 && "unhandled dxbc instruction");
  }
"""),
    ("airconv/dxbc_converter_cfg.cpp",
     """    default:
      bb_current->instructions.push_back(readInstruction(Inst, shader_info, phase));
      break;
""",
     """    default:
      bb_current->instructions.push_back(readInstruction(Inst, shader_info, phase));
      if (shader_info.madeira_unsupported_opcode) /* """ + MARKER + """ */
        return {};
      break;
"""),
    ("airconv/dxbc_converter.cpp",
     """  sm50_shader->bbs = read_control_flow(CodeParser, sm50_shader, inputParser, outputParser);
""",
     """  sm50_shader->bbs = read_control_flow(CodeParser, sm50_shader, inputParser, outputParser);
  if (shader_info->madeira_unsupported_opcode) { /* """ + MARKER + """ */
    errorOut << "unhandled dxbc instruction " << shader_info->madeira_unsupported_opcode << "\\0";
    delete sm50_shader;
    if (ppError)
      *ppError = (sm50_error_t)errorObj;
    else
      delete errorObj;
    return 1;
  }
"""),
]


def patch_one(rel, old, new):
    path = ROOT / rel
    if not path.exists():
        sys.exit(f"patch-airconv-unhandled-op: {path} not found")
    s = path.read_text()
    if MARKER in s:
        if new not in s:
            sys.exit(f"patch-airconv-unhandled-op: partial patch in {rel}")
        print(f"{rel}: already patched")
        return
    if s.count(old) != 1:
        sys.exit(f"patch-airconv-unhandled-op: anchor not found once in {rel} (DXMT changed)")
    s = s.replace(old, new, 1)
    if rel.endswith("dxbc_instructions.cpp"):
        first = s.index("#include")
        s = s[:first] + "#include <cstdio>\n#include <cstdlib>\n" + s[first:]
    path.write_text(s)
    print(f"{rel}: patched")


for rel, old, new in EDITS:
    patch_one(rel, old, new)
