#!/usr/bin/env python3
"""Exercise actual patched Wine slice and gate-held fcntl functions on host."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

src = Path(sys.argv[1] if len(sys.argv) > 1 else "build/ntdll-unix/virtual_ios.c").read_text()
start = src.index("static int ios_swap_punch_timed(")
end = src.index("static void *ios_swap_punch_thread(", start)
assert src.count("rc = doge_swap_punch_deferred_range( off, len, chunk );") == 1
worker = src[end:src.index("static int ios_swap_punch_defer(", end)]
body = worker[worker.index("rc = doge_swap"):worker.index("pthread_mutex_unlock( &virtual_mutex );")+len("pthread_mutex_unlock( &virtual_mutex );")]
assert "if (rc) ios_swap_punch_leaks++" in body and "else ios_swap_free_add( off, len );" in body
header = r'''
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <errno.h>
#include <time.h>
#include <pthread.h>
#include <sys/types.h>
#define F_PUNCHHOLE 1
#define MB (1024ull*1024)
struct fpunchhole { off_t fp_offset, fp_length; };
static pthread_mutex_t ios_swap_wire_gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t virtual_mutex = PTHREAD_MUTEX_INITIALIZER;
static uint64_t host_page_mask = 16383;
static int ios_swap_fd = 7, gate_on = 1, call, fail_at, pauses, frees;
static uint64_t expected_off, remaining, max_part, free_off, free_len;
static unsigned long long ios_swap_punch_slow, ios_swap_punch_max_ms;
static unsigned long long ios_swap_punch_leaks, ios_swap_pq_done;
static int ios_swap_wire_gate_on(void) { return gate_on; }
static void ios_swap_wire_gate_take(const char *who) { (void)who; assert(!pthread_mutex_lock(&ios_swap_wire_gate)); }
static uint64_t ios_swap_now_ns(void) { return 0; }
static int mock_fcntl(int fd, int op, struct fpunchhole *ph) {
    assert(fd == 7 && op == F_PUNCHHOLE);
    if (gate_on) assert(pthread_mutex_trylock(&ios_swap_wire_gate) == EBUSY);
    assert(!pthread_mutex_trylock(&virtual_mutex)); pthread_mutex_unlock(&virtual_mutex);
    assert((uint64_t)ph->fp_offset == expected_off);
    assert(ph->fp_length > 0 && (uint64_t)ph->fp_length <= max_part && (uint64_t)ph->fp_length <= remaining);
    assert(!frees);
    call++;
    if (call == fail_at) { errno = EIO; return -1; }
    expected_off += ph->fp_length; remaining -= ph->fp_length; return 0;
}
static int mock_nanosleep(const struct timespec *t, struct timespec *r) {
    (void)r; assert(t->tv_sec == 0 && t->tv_nsec == 1000000);
    assert(!pthread_mutex_trylock(&ios_swap_wire_gate)); pthread_mutex_unlock(&ios_swap_wire_gate);
    assert(!pthread_mutex_trylock(&virtual_mutex)); pthread_mutex_unlock(&virtual_mutex);
    assert(!frees); pauses++; return 0;
}
static void ios_swap_free_add(uint64_t off, uint64_t len) {
    assert(!remaining && !frees);
    assert(pthread_mutex_trylock(&virtual_mutex)==EBUSY);
    frees++; free_off=off; free_len=len;
}
#define fcntl mock_fcntl
#define nanosleep mock_nanosleep
'''
tail = r'''
static void exercise(uint64_t off, uint64_t len, uint64_t chunk) {
    int rc;
''' + body + r'''
}
static void reset(uint64_t off, uint64_t len, uint64_t part) {
    expected_off=off; remaining=len; max_part=part; call=pauses=frees=fail_at=0; ios_swap_punch_leaks=ios_swap_pq_done=0;
}
int main(void) {
    assert(!doge_swap_punch_chunk_bytes(NULL,16384));
    for(const char **p=(const char*[]){"","0","-1","63","65","4096x","16385","9999999999999999999999",NULL}; *p; p++) assert(!doge_swap_punch_chunk_bytes(*p,16384));
    assert(doge_swap_punch_chunk_bytes("64",16384)==65536);
    assert(doge_swap_punch_chunk_bytes("4096",16384)==4*MB);
    assert(doge_swap_punch_chunk_bytes("16384",16384)==16*MB);
    uint64_t off=3208101888ull, size=67174400ull;
    reset(off,size,size); exercise(off,size,0);
    assert(call==1 && pauses==0 && frees==1 && free_off==off && free_len==size && ios_swap_pq_done==1);
    reset(off,size,4*MB); exercise(off,size,4*MB);
    assert(call==17 && pauses==16 && frees==1 && free_off==off && free_len==size && ios_swap_punch_leaks==0);
    reset(off,size,4*MB); fail_at=3; exercise(off,size,4*MB);
    assert(call==3 && pauses==2 && frees==0 && ios_swap_punch_leaks==1 && ios_swap_pq_done==1);
    reset(off,4*MB,4*MB); exercise(off,4*MB,4*MB);
    assert(call==1 && !pauses && frees==1);
    reset(off+1,size,size); exercise(off+1,size,4*MB);
    assert(call==1 && !pauses && frees==1);
    gate_on=0; reset(off,size,4*MB); exercise(off,size,4*MB);
    assert(call==17 && pauses==16 && frees==1);
    puts("deferred swap punch slice PASS: 64 MiB+64 KiB -> 17 slices, gate released between slices, no partial reuse, invalid/default unchanged");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)
    (p/"test.c").write_text(header+src[start:end]+tail)
    exe=p/"test"
    subprocess.run([os.environ.get("CC","clang"),"-std=c11","-Wall","-Wextra","-Wno-format","-fsanitize=address,undefined","-g","-pthread",str(p/"test.c"),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True,env={**os.environ,"ASAN_OPTIONS":"detect_leaks=0"})
