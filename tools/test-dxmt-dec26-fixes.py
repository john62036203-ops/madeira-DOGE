#!/usr/bin/env python3
"""Compile real patched snippets plus actual mip policy; no device performance claim."""
from pathlib import Path
import argparse, subprocess, tempfile

def run():
    p=argparse.ArgumentParser()
    p.add_argument("root", type=Path, nargs="?", default=Path("dxmt"))
    root=p.parse_args().root.resolve()
    cfg=(root/"src/airconv/dxbc_converter_cfg.cpp").read_text()
    ctx=(root/"src/dxmt/dxmt_context.cpp").read_text()
    native=(root/"src/winemetal/unix/winemetal_unix.c").read_text()
    texture=(root/"src/dxmt/dxmt_texture.hpp").read_text()
    assert cfg.count("auto call_return_point = call->return_point;")==1
    start=cfg.index("      auto call_return_point")
    end=cfg.index("\n", cfg.index("bb->target = BasicBlockUnconditionalBranch",start))
    save=cfg[start:end]
    start=cfg.index("                [=](BasicBlockReturn ret)")
    end=cfg.index("},",start)+1
    redirect=cfg[start:end]
    assert "call->return_point" not in redirect
    # The exact two assignments from each actual clear implementation.
    assignments=[]
    for function in ("ArgumentEncodingContext::clearColor(", "ArgumentEncodingContext::clearDepthStencil("):
        i=ctx.index(function)
        j=ctx.index("  encoder_info->width = ",i)
        k=ctx.index("\n", ctx.index("  encoder_info->height = ",j))
        assignments.append(ctx[j:k])
        assert "texture->width(viewId)" in assignments[-1] and "texture->height(viewId)" in assignments[-1]
    # Extract the actual view extent calculations, including the >=1 floor.
    width=texture[texture.index("  width(TextureViewKey view)"):].split("\n  }",1)[0]+"\n  }"
    height=texture[texture.index("  height(TextureViewKey view)"):].split("\n  }",1)[0]+"\n  }"
    h0=native.index("static int doge_headroom_valid(")
    h1=native.index("\n}",h0)+2
    headroom=native[h0:h1]
    assert 'doge_headroom_valid(avail, foot, madeira_cfg_int("headroom-zero", 0) > 0)' in native
    cpp=r"""
#include <cassert>
#include <memory>
#include <variant>
#include <unordered_map>
#include <algorithm>
#include <shared_mutex>
#include "d3d11_mip_clamp_policy.hpp"
struct BasicBlockCall { int func_id; int return_point; };
struct BasicBlockReturn {};
struct BasicBlockUnconditionalBranch { int target; };
using BasicBlockTarget=std::variant<BasicBlockCall,BasicBlockUnconditionalBranch>;
struct BasicBlock { BasicBlockTarget target; };
void check_call() {
    BasicBlock b{BasicBlockCall{1,42}};
    auto *bb=&b;
    auto *call=std::get_if<BasicBlockCall>(&bb->target);
    std::unordered_map<int,int> func_entries{{1,99}};
    auto clone=[](int x){return x;};
""" + save + "\n    auto visit_return="+redirect+r""";
    assert(std::get<BasicBlockUnconditionalBranch>(bb->target).target==99);
    assert(std::get<BasicBlockUnconditionalBranch>(visit_return({})).target==42);
}
namespace dxmt {using shared_mutex=std::shared_mutex;}
using TextureViewKey=unsigned;
struct Texture {
    struct{unsigned width,height;} info_{1024,512};
    struct View{unsigned firstMiplevel;} viewDescriptors_[3]{{0},{3},{10}};
    dxmt::shared_mutex mutex_;
    unsigned
""" + width + "\n    unsigned\n"+height+r"""
};
struct Encoder {unsigned width,height;};
void check_mips() {
    Texture t;
    Texture *texture=&t;
    Encoder e;
    auto *encoder_info=&e;
    unsigned viewId=1;
""" + assignments[0] + r"""
    assert(e.width==128 && e.height==64);
    viewId=2;
""" + assignments[1] + r"""
    assert(e.width==1 && e.height==1);
    viewId=0;
""" + assignments[1] + r"""
    assert(e.width==1024 && e.height==512);
}
int main(){
    check_call(); check_mips();
    using namespace dxmt::mip_clamp;
    assert(!UnderPressure(kHeadroomUnavailable,512));
    assert(UnderPressure(0,512));
    assert(UnderPressure(511,512));
    assert(!UnderPressure(512,512));
    assert(!UnderPressure(0,0));
}
"""
    c=r"""
#include <stdint.h>
#include <stdatomic.h>
#include <assert.h>
""" + headroom + r"""
int main(void){
    assert(!doge_headroom_valid(0,1024,1));  // first unknown
    assert(doge_headroom_valid(512,1024,0)); // original valid metric
    assert(!doge_headroom_valid(0,1024,0));  // opt-out unchanged
    assert(!doge_headroom_valid(0,0,1));     // footprint query failed
    assert(doge_headroom_valid(0,1024,1));  // measured pressure
    assert(doge_headroom_valid(256,1024,1));// recovery
    assert(!doge_headroom_valid(0,1024,0)); // later session may turn off
}
"""
    with tempfile.TemporaryDirectory() as d:
        d=Path(d)
        (d/"check.cpp").write_text(cpp)
        (d/"check.c").write_text(c)
        for compiler,src,flags in [
            ("c++","check.cpp",["-std=c++20","-pthread","-I",str(root/"src/d3d11")]),
            ("cc","check.c",["-std=c11"])
        ]:
            subprocess.run([compiler,*flags,"-Wall","-Wextra","-Werror","-Wno-unused-parameter",
                            "-fsanitize=address,undefined","-fno-omit-frame-pointer",
                            str(d/src),"-o",str(d/"check")],check=True)
            subprocess.run([str(d/"check")],check=True)
    print("DXMT Dec26: call return lifetime, mip view sizes, headroom opt-in and pressure policy PASS")

if __name__=="__main__": run()
