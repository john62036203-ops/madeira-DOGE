#!/usr/bin/env python3
"""Test actual native shared-pressure code and shader threshold using OS fakes."""
import os, subprocess, tempfile, sys
from pathlib import Path
import ast
import importlib.util

here=Path(__file__).parent
spec=importlib.util.spec_from_file_location("shared", here/"patch-memory-shared.py")
shared=importlib.util.module_from_spec(spec);spec.loader.exec_module(shared)

def literal(file, name):
    for n in ast.parse(file.read_text()).body:
        if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in n.targets):
            return ast.literal_eval(n.value)
    raise ValueError(name)

if len(sys.argv)==2:
    w=Path(sys.argv[1]).read_text()
    assert shared.HELPER in w
    start=w.index("  case 7: {   /* ml2000: memory headroom")
    end=w.index("  case 2: {",start)
    case=w[start:end]
    pre=r'''
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdatomic.h>
typedef unsigned mach_msg_type_number_t;
typedef void*task_info_t;
typedef struct {uint64_t phys_footprint;} task_vm_info_data_t;
#define TASK_VM_INFO_COUNT 1
#define TASK_VM_INFO 1
#define KERN_SUCCESS 0
static long long common=0,reserve=1536;
static uint64_t foot=5000ull<<20,raw=1024ull<<20,legacy=333ull<<20;
static int remote,ok=1;
static long long madeira_cfg_int(const char*k,long long d){
    if(!strcmp(k,"memory-shared-room-mb"))return common;
    if(!strcmp(k,"ram-reserve-mb"))return reserve;
    return d;
}
static size_t os_proc_available_memory(void){return raw;}
static int sysctlbyname(const char*n,void*mem,size_t*len,void*x,size_t y){
    (void)n;(void)x;(void)y;assert(*len==8);*(uint64_t*)mem=7621ull<<20;return 0;
}
static int mach_task_self(void){return 1;}
static int task_info(int t,int f,void*v,unsigned*n){
    (void)t;(void)f;(void)n;
    if(!ok)return 1;((task_vm_info_data_t*)v)->phys_footprint=foot;return 0;
}
static int wmtr_enabled(void){return remote;}
static uint64_t madeira_avail_memory(uint64_t f){(void)f;return legacy;}
typedef struct {unsigned op,ret;uint64_t len,ptr;} Args;
'''
    from importlib import import_module
    helper=import_module("patch-dxmt-dec26-fixes").HEADROOM_HELPER
    main=r'''
static Args ask(void){Args a={.op=7};test(&a);return a;}
int main(void){
    assert(ask().ret==1&&ask().len==legacy); common=4096;assert(ask().len==legacy);
    common=512;raw=0;assert(!ask().ret);raw=2048ull<<20;
    assert(ask().ret==1&&ask().len==(1085ull<<20));
    foot=6085ull<<20;assert(ask().ret==1&&ask().len==0);
    foot=5000ull<<20;raw=0;assert(ask().ret==1&&ask().len==0);
    raw=200ull<<20;assert(ask().len==raw);
    ok=0;assert(!ask().ret);ok=1;remote=1;assert(!ask().ret);
    puts("shared actual MadeiraCtl op7 default/invalid/remote/unknown/zero/cap PASS");
}
'''
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"op7.c";p.write_text(pre+helper+shared.HELPER+
                "static void test(Args *a){a->ret=0;switch(a->op){\n"+case+"default:break;}}\n"+main)
        out=Path(d)/"op7";subprocess.run([os.environ.get("CC","cc"),"-std=c11","-O1","-g","-fsanitize=address,undefined",str(p),"-o",str(out)],check=True)
        subprocess.run([str(out)],check=True)
    sys.exit(0)

swap_path=Path(sys.argv[1]); shader_path=Path(sys.argv[2])
w=swap_path.read_text()
start=w.index("static size_t ios_swap_min_eff( void )")
end=w.index("/* ml1291: the swap file",start)
assert shared.HELPER in w
prefix=literal(here/"test-memory-adaptive.py","prefix")
prefix=prefix.replace("static uint64_t now, left, fp = 4000ull<<20;",
    "static uint64_t now, left, fp = 4000ull<<20, raw, ram=7621ull<<20;\n"
    "static int reserve=1536, query_ok=1;\n"
    "static size_t os_proc_available_memory(void){return raw;}\n"
    "static int sysctlbyname(const char*n,void*mem,size_t*len,void*x,size_t y){"
    "(void)n;(void)x;(void)y;if(!query_ok)return -1;assert(*len==8);*(uint64_t*)mem=ram;return 0;}")
prefix=prefix.replace('if(!strcmp(key,"swap-low-room-mb")) return 512;',
    'if(!strcmp(key,"memory-shared-room-mb")) return mode==4?0:mode==3?2049:512;\n'
    '    if(!strcmp(key,"ram-reserve-mb")) return reserve;\n'
    '    if(!strcmp(key,"swap-low-room-mb")) return mode==2?768:0;')
prefix=prefix.replace('return mode==1 ? 512 : mode==3 ? 999999 : 0;', 'return 512;')
main=r'''
static size_t sample(uint64_t fp_mb,uint64_t avail_mb){
    now+=200000000;fp=fp_mb<<20;raw=avail_mb<<20;left=2048ull<<20;
    return ios_swap_min_eff()>>10;
}
int main(int argc,char**argv){
    assert(argc==2);mode=atoi(argv[1]); if(mode==1)reserve=0;
    assert(sample(4000,0)==256); /* unknown, never raise normal floor */
    if(mode==3 || mode==4){assert(sample(4000,2048)==256);return 0;}
    assert(sample(4000,2048)==512);
    if(mode==1){assert(sample(6000,2048)==512);assert(sample(6000,0)==256);return 0;}
    /* 7621 - 1536 = 6085, so 5600 footprint leaves 485 MB despite raw 2048. */
    assert(sample(mode==2?5400:5600,2048)==256);
    assert(sample(6000,2048)==256);
    assert(sample(6085,2048)==256); /* exact zero at policy cap */
    assert(sample(5000,2048)==512);
    assert(sample(5000,0)==256); /* real exhausted OS signal after positive sample */
    assert(sample(5000,2048)==512);
    ok=0;assert(sample(5000,2048)==256);ok=1;
    assert(sample(5000,2048)==512);
    uint64_t room=99;int seen=0;
    assert(!doge_shared_measure(0,100,0,&seen,&room)&&room==99);
    assert(!doge_shared_measure(200,0,0,&seen,&room));
    assert(doge_shared_measure(UINT64_MAX,UINT64_MAX,UINT64_MAX,&seen,&room)&&room==0);
    assert(doge_shared_measure(20,10,100,&seen,&room)&&room==20);
    assert(doge_shared_measure(0,10,100,&seen,&room)&&room==0);
    puts("shared swap pressure PASS");
}
'''
s=shader_path.read_text()
b=s[s.index("struct mad_sc_ram {"):s.index("/* madeira-doge: SHADER PACK")]
header=literal(here/"test-memory-shader-cache.py","header")
header=header.replace('if(!strcmp(k,"shader-ram-pressure-mb"))return mode==3?512:0;',
    'if(!strcmp(k,"memory-shared-room-mb")) return mode==4?512:mode==5?4096:mode==6?512:0;'
    'if(!strcmp(k,"shader-ram-pressure-mb"))return mode==6?768:0;')
tests=literal(here/"test-memory-shader-cache.py","tests")
tests=tests[:tests.index("int main(")]+r'''
int main(int argc,char **argv) {
    assert(argc==2);mode=atoi(argv[1]);
    for(UINT64 k=0;k<8;k++)put(k);
    assert(g_sc_ram_pressure_mb==(mode==4?512u:mode==6?768u:0u));
    tick=1000;room=mode==6?700ull<<20:400ull<<20;get(7);
    if(mode==5){assert(g_sc_ram_soft_limit==1024*1024);}
    else {
        assert(g_sc_ram_soft_limit==256*1024&&g_sc_ram_bytes<=g_sc_ram_soft_limit);
        tick=2000;room=0;known=1;get(7);assert(g_sc_ram_soft_limit==256*1024);
        tick=3000;known=0;room=2000ull<<20;get(7);assert(g_sc_ram_soft_limit==256*1024);
        tick=4000;known=1;get(7);assert(g_sc_ram_soft_limit==1024*1024);
    }
    for(size_t i=0;i<MAD_SC_RAM_SLOTS;i++)free(g_sc_ram[i].blob);
    free(g_sc_ram);puts("shared shader pressure PASS");
}
'''
with tempfile.TemporaryDirectory() as d:
    d=Path(d)
    for name,source,modes,flags in [("swap",prefix+shared.HELPER+w[start:end]+main,range(5),[]),
                                    ("shader",header+b+tests,range(4,7),["-pthread"])]:
        p=d/(name+".c");p.write_text(source)
        out=d/name
        subprocess.run([os.environ.get("CC","cc"),"-std=c11","-O1","-g","-fsanitize=address,undefined",
                        "-fno-omit-frame-pointer",*flags,str(p),"-o",str(out)],check=True)
        for mode in modes:subprocess.run([str(out),str(mode)],check=True)
print("PASS: shared physical cap, OS zero vs unknown, reserve off, conservative stronger thresholds, swap/shader parity")
