#!/usr/bin/env python3
"""Host-run exact backport helpers and verify narrow call-site wiring.
No Metal/Wine/iOS runtime is exercised."""
import os, pathlib, subprocess, tempfile, sys
p = pathlib.Path(sys.argv[1]) if len(sys.argv)>1 else pathlib.Path(__file__).resolve().parents[2]/"madeira-d3d12/src/pe/madeira_d3d12.c"
s = p.read_text()
def fn(n):
    i=s.index("static int "+n+"(")
    return s[i:s.index("\n}",i)+2]
c = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
typedef uint32_t UINT,DWORD;
typedef uint64_t UINT64;
enum { D3D12_RESOURCE_DIMENSION_UNKNOWN, D3D12_RESOURCE_DIMENSION_BUFFER,
 D3D12_RESOURCE_DIMENSION_TEXTURE1D, D3D12_RESOURCE_DIMENSION_TEXTURE2D, D3D12_RESOURCE_DIMENSION_TEXTURE3D };
typedef struct {UINT Dimension; UINT64 Width; UINT Height,DepthOrArraySize,MipLevels;} D3D12_RESOURCE_DESC;
enum { MADEIRA_IR_AIR_F_BUFFER=4 };
struct mad_descriptor { UINT64 gpu_va, texture_view_id, metadata; };
struct mad_resource { UINT64 size; int buffer; D3D12_RESOURCE_DESC desc; };
struct mad_device { int ok; };
static struct mad_resource r;
static UINT64 pos;
static struct mad_resource *mad_resolve_address(struct mad_device *d, UINT64 addr, UINT64 *off) { *off=pos; return d->ok && addr? &r:NULL; }
static DWORD GetEnvironmentVariableA(const char *k,char *b,DWORD n) {
 const char *v=getenv(k); if(!v)return 0; size_t len=strlen(v); if(len>=n)return len+1;
 memcpy(b,v,len+1);return len;
}
''' + '\n'.join(fn(x) for x in ('mad_root_buf_len_on','mad_root_buffer_desc','mad_tex_above_limits')) + r'''
int main(int argc,char **argv) {
 int root=atoi(argv[1]),guard=atoi(argv[2]);
 assert(mad_root_buf_len_on()==root);
 struct mad_device d={1};struct mad_descriptor desc={0};
 r=(struct mad_resource){64,1,{D3D12_RESOURCE_DIMENSION_BUFFER,64,1,1,1}};
 pos=4; assert(mad_root_buffer_desc(&d,0x1000,4,&desc));assert(desc.gpu_va==0x1000&&desc.texture_view_id==0&&desc.metadata==60);
 pos=63; assert(mad_root_buffer_desc(&d,0x1000,4,&desc)&&desc.metadata==1);
 pos=64; assert(!mad_root_buffer_desc(&d,0x1000,4,&desc));
 pos=0;assert(!mad_root_buffer_desc(&d,0x1000,0,&desc));assert(!mad_root_buffer_desc(&d,0,4,&desc));
 r.buffer=0;assert(!mad_root_buffer_desc(&d,0x1000,4,&desc));r.buffer=1;
 r.desc.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE2D;assert(!mad_root_buffer_desc(&d,0x1000,4,&desc));
 r.desc.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;r.size=0x100000000ull+512;
 assert(mad_root_buffer_desc(&d,0x1000,4,&desc)&&desc.metadata==0xfffffffcull);
 d.ok=0;assert(!mad_root_buffer_desc(&d,0x1000,4,&desc));
 D3D12_RESOURCE_DESC t={D3D12_RESOURCE_DIMENSION_TEXTURE2D,16384,16384,2048,15};
 assert(!mad_tex_above_limits(&t));t.Width=16385;assert(mad_tex_above_limits(&t)==guard);
 t.Width=16384;t.Height=0x80000000u;assert(mad_tex_above_limits(&t)==guard);
 t.Height=16384;t.DepthOrArraySize=2049;assert(mad_tex_above_limits(&t)==guard);
 t.DepthOrArraySize=1;t.MipLevels=16;assert(mad_tex_above_limits(&t)==guard);
 t.MipLevels=0;assert(!mad_tex_above_limits(&t));
 t.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE3D;t.Width=t.Height=t.DepthOrArraySize=2048;t.MipLevels=12;
 assert(!mad_tex_above_limits(&t));t.DepthOrArraySize=2049;assert(mad_tex_above_limits(&t)==guard);
 t.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;t.Width=~0ull;assert(!mad_tex_above_limits(&t));
 t.Dimension=D3D12_RESOURCE_DIMENSION_TEXTURE1D;t.Width=1;t.Height=0x80000000;t.DepthOrArraySize=1;t.MipLevels=1;
 assert(!mad_tex_above_limits(&t));t.MipLevels=2;assert(mad_tex_above_limits(&t)==guard);
 puts("PASS root-buffer bounds, texture limits & switches");
}
'''
assert '#define MAD_AIR_VB_TABLE_INDEX 16u' in s
assert 'mad_root_buffer_desc(e->q->device, root[i], rg->flags, desc)' in s
alloc=s[s.index('static D3D12_RESOURCE_ALLOCATION_INFO * STDMETHODCALLTYPE device_GetResourceAllocationInfo('):]
assert alloc.index('mad_tex_above_limits(d)') < alloc.index('device_GetCopyableFootprints(This, d,')
assert s.index('if (mad_tex_above_limits(desc)) { mad_refuse_log') < s.index('return mad_create_nv12(d, heap_type, desc, riid, out, ph, poff);')
with tempfile.TemporaryDirectory() as t:
    f=pathlib.Path(t)/'test.c';exe=pathlib.Path(t)/'test';f.write_text(c)
    subprocess.run(['cc','-std=c11','-O1','-fsanitize=address,undefined','-fno-sanitize-recover=all',str(f),'-o',str(exe)],check=True)
    for env,root,guard in [({},0,1),({'MADEIRA_D3D12_ROOT_BUF_LEN':'1'},1,1),({'MADEIRA_D3D12_TEX_LIMITS':'0'},0,0),({'MADEIRA_D3D12_ROOT_BUF_LEN':'0','MADEIRA_D3D12_TEX_LIMITS':'01'},0,1)]:
        e={k:v for k,v in os.environ.items() if k not in ('MADEIRA_D3D12_TEX_LIMITS','MADEIRA_D3D12_ROOT_BUF_LEN')}
        e.update(env,ASAN_OPTIONS='detect_leaks=0')
        subprocess.run([str(exe),str(root),str(guard)],check=True,env=e)
print('PASS: 4 switch runs; older compiler slots unchanged')
