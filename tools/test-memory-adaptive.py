#!/usr/bin/env python3
"""Compile the exact patched floor selection; inject only OS/config inputs."""
import os, subprocess, tempfile, sys
from pathlib import Path

src = Path(sys.argv[1] if len(sys.argv) > 1 else "build/ntdll-unix/virtual_ios.c").read_text()
start = src.index("static size_t ios_swap_min_eff( void )")
end = src.index("/* ml1291: the swap file", start)
body = src[start:end]
assert 'swap-low-room-normal-kb' in body
prefix = r'''
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#define __APPLE__ 1
typedef unsigned mach_msg_type_number_t;
typedef struct { uint64_t limit_bytes_remaining, phys_footprint; } task_vm_info_data_t;
typedef void *task_info_t;
#define TASK_VM_INFO_COUNT 2u
#define TASK_VM_INFO_REV4_COUNT 2u
#define TASK_VM_INFO 1
#define KERN_SUCCESS 0
static int ios_pool_pressure, ok = 1, mode;
static size_t ios_swap_min = 256*1024;
static uint64_t now, left, fp = 4000ull<<20;
static int mach_task_self(void){return 1;}
static int task_info(int t,int n,task_info_t ptr,mach_msg_type_number_t *cnt){
    (void)t; (void)n;
    if (!ok) return 1;
    task_vm_info_data_t *p=ptr;
    p->limit_bytes_remaining=left; p->phys_footprint=fp; *cnt=2;return 0;
}
static uint64_t ios_swap_now_ns(void){return now;}
static long long madeira_cfg_int(const char *key, long long d){
    if(!strcmp(key,"swap-low-room-mb")) return 512;
    if(!strcmp(key,"swap-low-room-min-kb")) return 256;
    if(!strcmp(key,"swap-low-room-burst-mb")) return 0;
    if(!strcmp(key,"swap-low-room-normal-kb")) return mode==1 ? 512 : mode==3 ? 999999 : 0;
    return d;
}
#define dprintf(...) ((void)0)
'''
main = r'''
static size_t sample(uint64_t mb){now+=200000000;left=mb<<20;return ios_swap_min_eff()>>10;}
int main(int argc,char**argv){
    assert(argc==2);mode=atoi(argv[1]);
    if(mode==2) ios_swap_min=1024*1024;
    size_t high=mode==1?512:mode==2?1024:256;
    assert(ios_swap_min_eff()>>10 == ios_swap_min>>10);
    assert(sample(1000)==high);
    assert(sample(500)==256);
    assert(sample(600)==256);
    assert(sample(700)==high);
    if(mode==1){
        assert(sample(0)==256);
        assert(sample(1000)==512);
        ok=0;assert(sample(1000)==256);
        ok=1;assert(sample(1000)==512);
        fp=0;assert(sample(1000)==256);
    }
    puts("adaptive swap selection PASS");
}
'''
with tempfile.TemporaryDirectory() as d:
    d=Path(d);(d/"test.c").write_text(prefix+body+main)
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-O2","-Wall","-Wextra","-Wno-unused-variable",
                    "-Wno-unused-but-set-variable",str(d/"test.c"),"-o",str(d/"test")],check=True)
    for mode in range(4):
        subprocess.run([str(d/"test"),str(mode)],check=True)
print("PASS: default parity, 256/512KB adaptive, old 256/1024KB, zero/failed samples and invalid config")
