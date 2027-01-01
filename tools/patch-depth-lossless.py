#!/usr/bin/env python3
"""Opt-in Metal lossless-compression eligibility for simple typed depth targets."""
from pathlib import Path
import argparse
import os
import subprocess
import tempfile

SIGNATURE = "static int mad_texinfo_from_desc(const D3D12_RESOURCE_DESC *desc, struct WMTTextureInfo *ti, enum WMTPixelFormat *pf, int *is_depth) {"
OLD = """    /* Views may reinterpret typeless and sRGB/linear pairs. */
    ti->usage = (enum WMTTextureUsage)(ti->usage | WMTTextureUsagePixelFormatView);"""
NEW = """    /* DOGE depth-lossless-compress: do not advertise format reinterpretation
     * for a simple typed depth-only target. Metal may compress losslessly. */
    if (!mad_depth_lossless_candidate(desc, *pf, *is_depth) || !mad_depth_lossless_on())
        ti->usage = (enum WMTTextureUsage)(ti->usage | WMTTextureUsagePixelFormatView);"""
HELPER = """/* Only the fixed-format, one-layer/one-mip/one-sample depth targets.
 * Keep stencil, typeless, UAV, simultaneous-access and other formats unchanged.
 * The same builder serves allocation-size queries and actual creation. Freeze
 * the opt-in for the process lifetime so those two paths cannot diverge. */
static int mad_depth_lossless_candidate(const D3D12_RESOURCE_DESC *desc,
                                       enum WMTPixelFormat pf, int is_depth) {
    const unsigned allowed = D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL |
                             D3D12_RESOURCE_FLAG_DENY_SHADER_RESOURCE;
    return is_depth && (desc->Flags & D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL) &&
           !(desc->Flags & ~allowed) &&
           ((desc->Format == DXGI_FORMAT_D16_UNORM && pf == WMTPixelFormatDepth16Unorm) ||
            (desc->Format == DXGI_FORMAT_D32_FLOAT && pf == WMTPixelFormatDepth32Float)) &&
           desc->Dimension == D3D12_RESOURCE_DIMENSION_TEXTURE2D &&
           desc->Layout == D3D12_TEXTURE_LAYOUT_UNKNOWN &&
           desc->DepthOrArraySize == 1 && desc->MipLevels == 1 &&
           desc->SampleDesc.Count == 1;
}
static int mad_depth_lossless_on(void) {
    static LONG enabled = -1;
    LONG old = InterlockedCompareExchange(&enabled, -1, -1);
    if (old >= 0) return old;
    {
        LONG want = mad_cfg_int_pe("depth-lossless-compress", 0) == 1;
        old = InterlockedCompareExchange(&enabled, want, -1);
        if (old >= 0) return old;
        if (want)
            d3d12_log("[madeira-d3d12] depth-lossless-compress = 1: typed depth targets eligible for Metal lossless compression\\n");
        return want;
    }
}
"""
LOG_ANCHOR = '        if (!r->texture) { free(r); return mad_creation_failure(d, "newTexture"); }'
LOG = LOG_ANCHOR + """
        if (is_depth && !(ti.usage & WMTTextureUsagePixelFormatView)) {
            static LONG eligible;
            LONG n = InterlockedIncrement(&eligible);
            if (n <= 8 || !(n % 64))
                d3d12_log("[madeira-d3d12] depth-lossless eligible #%ld: %ux%u format %u (not a measured compression ratio)\\n",
                          (long)n, (unsigned)ti.width, (unsigned)ti.height, (unsigned)pf);
        }"""

def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("unexpected anchor: " + old[:100])
    return text.replace(old, new, 1)

def patch(text):
    if "static int mad_depth_lossless_candidate(" in text:
        if not all(text.count(s) == 1 for s in (HELPER, NEW, LOG)):
            raise ValueError("partial or inconsistent patch")
        return text
    text = once(text, SIGNATURE, HELPER + SIGNATURE)
    text = once(text, OLD, NEW)
    return once(text, LOG_ANCHOR, LOG)

def test(original, updated):
    assert patch(updated) == updated
    assert updated.count(HELPER) == updated.count(NEW) == updated.count(LOG) == 1
    # Compile the actual descriptor builder twice; the mock isolates only the
    # format mapper, config read, and unrelated platform calls, not the policy.
    def builder(source):
        i = source.index(SIGNATURE)
        j = source.index("\nstatic HRESULT mad_create_resource_at", i)
        return source[i:j]
    baseline = builder(original).replace("mad_texinfo_from_desc(", "baseline(", 1)
    actual = HELPER + builder(updated)
    stub = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
typedef unsigned UINT;
typedef long LONG;
enum { D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET=1, D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL=2,
 D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS=4, D3D12_RESOURCE_FLAG_DENY_SHADER_RESOURCE=8 };
enum { D3D12_RESOURCE_DIMENSION_TEXTURE1D=1, D3D12_RESOURCE_DIMENSION_TEXTURE2D=2,
 D3D12_RESOURCE_DIMENSION_TEXTURE3D=3, D3D12_TEXTURE_LAYOUT_UNKNOWN=0 };
enum { DXGI_FORMAT_D16_UNORM=1, DXGI_FORMAT_D32_FLOAT=2, DXGI_FORMAT_D32_FLOAT_S8X24_UINT=3,
 DXGI_FORMAT_R32_TYPELESS=4, DXGI_FORMAT_R16_TYPELESS=5, DXGI_FORMAT_R8G8B8A8_UNORM=6 };
enum WMTPixelFormat { WMTPixelFormatDepth16Unorm=1, WMTPixelFormatDepth32Float,
 WMTPixelFormatDepth32Float_Stencil8, WMTPixelFormatRGBA8Unorm, WMTPixelFormatR32Uint,
 WMTPixelFormatR32Sint, WMTPixelFormatRG32Uint };
enum WMTTextureUsage { WMTTextureUsageShaderRead=1, WMTTextureUsageRenderTarget=2,
 WMTTextureUsageShaderWrite=4, WMTTextureUsageShaderAtomic=8, WMTTextureUsagePixelFormatView=16 };
enum { WMTTextureType2DArray, WMTTextureType1DArray, WMTTextureType3D, WMTTextureType2DMultisampleArray,
 WMTResourceStorageModePrivate };
typedef struct { UINT Dimension, Format, Flags, Layout, Height, DepthOrArraySize, MipLevels;
 uint64_t Width; struct { UINT Count; } SampleDesc; } D3D12_RESOURCE_DESC;
struct WMTTextureInfo { enum WMTPixelFormat pixel_format; enum WMTTextureUsage usage;
 UINT width,height,depth,array_length,mipmap_level_count,sample_count,type,options; };
static long long enabled;
static int cfg_reads;
static long long mad_cfg_int_pe(const char *key, long long def) {
 if (!strcmp(key,"depth-lossless-compress")) { ++cfg_reads; return enabled; }
 return def;
}
static LONG InterlockedCompareExchange(LONG *p,LONG v,LONG expect) { LONG x=*p; if(x==expect)*p=v; return x; }
#define d3d12_log(...) ((void)0)
static int mad_rts_for(const D3D12_RESOURCE_DESC *d, UINT *w, UINT *h) { (void)d;(void)w;(void)h;return 0; }
static UINT mad_clamp_sample_count(UINT n) {return n;}
static int mad_map_texture_format(UINT f,UINT flags,enum WMTPixelFormat *pf,int *depth) {
 *depth=1;
 switch(f) {
 case DXGI_FORMAT_D16_UNORM: case DXGI_FORMAT_R16_TYPELESS:*pf=WMTPixelFormatDepth16Unorm;return 1;
 case DXGI_FORMAT_D32_FLOAT: case DXGI_FORMAT_R32_TYPELESS:*pf=WMTPixelFormatDepth32Float;return 1;
 case DXGI_FORMAT_D32_FLOAT_S8X24_UINT:*pf=WMTPixelFormatDepth32Float_Stencil8;return 1;
 case DXGI_FORMAT_R8G8B8A8_UNORM:*depth=0;*pf=WMTPixelFormatRGBA8Unorm;return 1;
 default: (void)flags;return 0;
 }
}
'''
    cases = r'''
static int expect_on;
static int count;
static void check(D3D12_RESOURCE_DESC d,int eligible) {
 struct WMTTextureInfo a,b; enum WMTPixelFormat x,y;int ad,bd;
 assert(baseline(&d,&a,&x,&ad)==1);
 assert(mad_texinfo_from_desc(&d,&b,&y,&bd)==1);
 assert(x==y && ad==bd);
 if (eligible && expect_on) a.usage=(enum WMTTextureUsage)(a.usage & ~WMTTextureUsagePixelFormatView);
 assert(!memcmp(&a,&b,sizeof a));
 ++count;
}
int main(int argc,char **argv) {
 assert(argc==2); enabled=strtol(argv[1],0,10); expect_on=(enabled==1);
 D3D12_RESOURCE_DESC d={D3D12_RESOURCE_DIMENSION_TEXTURE2D, DXGI_FORMAT_D32_FLOAT,
 D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL, D3D12_TEXTURE_LAYOUT_UNKNOWN,1080,1,1,1920,{1}};
 check(d,1);
 d.Format=DXGI_FORMAT_D16_UNORM;check(d,1);
 d.Flags|=D3D12_RESOURCE_FLAG_DENY_SHADER_RESOURCE;check(d,1);
 d.Flags|=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;check(d,0);
 d.Flags=D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL|D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET;check(d,0);
 d.Flags=D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL|16;check(d,0);
 d.Flags=0;check(d,0);
 d.Flags=D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL;
 d.Format=DXGI_FORMAT_D32_FLOAT_S8X24_UINT;check(d,0);
 d.Format=DXGI_FORMAT_R32_TYPELESS;check(d,0);
 d.Format=DXGI_FORMAT_R16_TYPELESS;check(d,0);
 d.Format=DXGI_FORMAT_R8G8B8A8_UNORM;check(d,0);
 d.Format=DXGI_FORMAT_D32_FLOAT;
 d.SampleDesc.Count=4;check(d,0);d.SampleDesc.Count=1;
 d.DepthOrArraySize=2;check(d,0);d.DepthOrArraySize=1;
 d.MipLevels=2;check(d,0);d.MipLevels=0;check(d,0);d.MipLevels=1;
 d.Layout=1;check(d,0);d.Layout=0;
 d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE3D;check(d,0);
 d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE1D;check(d,0);
 d.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;
 enabled=expect_on?0:1;check(d,1);assert(cfg_reads==1);
 printf("depth lossless config %s: %d descriptor cases passed; immutable setting\n",argv[1],count);
 return 0;
}
'''
    with tempfile.TemporaryDirectory() as temp:
        c=Path(temp)/"test.c"; exe=Path(temp)/"test"
        c.write_text(stub+baseline+actual+cases)
        subprocess.run([os.environ.get("CC","cc"),"-std=c11","-Wall","-Wextra","-Werror",
                        "-fsanitize=undefined","-o",str(exe),str(c)],check=True)
        for cfg in ("0","1","2","-1"):
            subprocess.run([str(exe),cfg],check=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path,nargs="?",default=Path("madeira-d3d12/src/pe/madeira_d3d12.c"))
    args=parser.parse_args()
    src=args.source.read_text()
    # Reconstruct the baseline solely for the verification on a second run.
    out=patch(src)
    baseline=out.replace(LOG,LOG_ANCHOR,1).replace(NEW,OLD,1).replace(HELPER,"",1)
    assert patch(baseline)==out
    test(baseline,out)
    if src!=out:args.source.write_text(out)
    print("depth-lossless patch verified and applied" if src!=out else "depth-lossless already applied and verified")
if __name__=="__main__":
    main()
