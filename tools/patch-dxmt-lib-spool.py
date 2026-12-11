#!/usr/bin/env python3
"""winemetal: shader library bytes can live in a file instead of the native heap (env.MADEIRA_LIB_SPOOL = 1, default off).

madeira-doge (2026-12-11). _DispatchData_alloc_init made its dispatch data with the default destructor, which copies the
caller's bytes into malloc memory, and Metal keeps that data for as long as the MTLLibrary lives. God of War Ragnarok had
4,958 libraries = 191 MB of metallib after ten minutes; the malloc census of build 822 shows the same amount in 16-128 KB
blocks of the default zone (473 MB in all), and all of it counts in the footprint, compressed or not. With the switch on,
data of 16 KB or more is written to one unlinked spool file in the temporary directory and mapped read-only from there:
clean file pages are not in the footprint and the system can drop and re-read them. The mapping is unmapped, and its part
of the file given back, when Metal releases the data. Anything that fails falls back to the copy. Smaller data and
everything with the switch off is unchanged.

Reaches the native winemetal library CI compiles from DXMT's source. Idempotent; fails by name if the anchor moved. Run
from the repository root.
"""
import pathlib
import sys

PATH = pathlib.Path("dxmt/src/winemetal/unix/winemetal_unix.c")
MARKER = "madeira-doge: lib spool"

OLD = ("static NTSTATUS\n"
       "_DispatchData_alloc_init(void *obj) {\n"
       "  struct unixcall_generic_obj_uint64_obj_ret *params = obj;\n"
       "  params->ret = (obj_handle_t)dispatch_data_create((void *)params->handle, params->arg, NULL, NULL);\n"
       "  return STATUS_SUCCESS;\n"
       "}\n")

NEW = r'''/* madeira-doge: lib spool (env.MADEIRA_LIB_SPOOL = 1, default off). See tools/patch-dxmt-lib-spool.py. */
static int mad_spool_fd = -2;                 /* -2 not tried, -1 off or failed */
static _Atomic unsigned long long mad_spool_end, mad_spool_bytes;
static _Atomic unsigned mad_spool_n;
static pthread_mutex_t mad_spool_lock = PTHREAD_MUTEX_INITIALIZER;

static int
mad_spool_open(void) {
  pthread_mutex_lock(&mad_spool_lock);
  if (mad_spool_fd == -2) {
    const char *e = getenv("MADEIRA_LIB_SPOOL");
    mad_spool_fd = -1;
    if (e && e[0] == '1') {
      char path[1024];
      const char *tmp = getenv("TMPDIR");
      snprintf(path, sizeof path, "%s/madeira-lib-spool.XXXXXX", tmp && tmp[0] ? tmp : "/tmp");
      int fd = mkstemp(path);
      if (fd >= 0) {
        unlink(path);   /* the space goes back when the process ends, however it ends */
        mad_spool_fd = fd;
        dprintf(2, "[winemetal] madeira-doge: lib spool on (MADEIRA_LIB_SPOOL = 1): library data of 16 KB or more is mapped from a file\n");
      } else {
        dprintf(2, "[winemetal] madeira-doge: lib spool off, no temporary file (errno %d)\n", errno);
      }
    }
  }
  pthread_mutex_unlock(&mad_spool_lock);
  return mad_spool_fd;
}

static dispatch_data_t
mad_spool_data(const void *bytes, size_t len) {
  int fd = mad_spool_fd == -2 ? mad_spool_open() : mad_spool_fd;
  if (fd < 0 || len < 16384) return NULL;
  size_t maplen = (len + 16383) & ~(size_t)16383;
  unsigned long long off = atomic_fetch_add(&mad_spool_end, maplen);
  size_t done = 0;
  while (done < len) {
    ssize_t w = pwrite(fd, (const char *)bytes + done, len - done, (off_t)(off + done));
    if (w <= 0) {
      if (w < 0 && errno == EINTR) continue;
      return NULL;   /* disk full or the like: the caller copies as before */
    }
    done += (size_t)w;
  }
  /* pwrite has extended the file over the data; the mapping's last page holds the end of the file, which reads as zeros */
  void *p = mmap(NULL, maplen, PROT_READ, MAP_FILE | MAP_PRIVATE, fd, (off_t)off);
  if (p == MAP_FAILED) return NULL;
  if (memcmp(p, bytes, len < 4096 ? len : 4096) != 0) { munmap(p, maplen); return NULL; }
  dispatch_data_t d = dispatch_data_create(p, len, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
    munmap(p, maplen);
    struct fpunchhole h = { 0, 0, (off_t)off, (off_t)maplen };
    fcntl(fd, F_PUNCHHOLE, &h);
    atomic_fetch_sub(&mad_spool_bytes, maplen);
  });
  if (!d) { munmap(p, maplen); return NULL; }
  unsigned long long total = atomic_fetch_add(&mad_spool_bytes, maplen) + maplen;
  unsigned n = atomic_fetch_add(&mad_spool_n, 1) + 1;
  if (n == 1 || (n % 500) == 0)
    dprintf(2, "[winemetal] madeira-doge: lib spool: %u pieces mapped from the file so far, %llu MB mapped now\n", n, total >> 20);
  return d;
}

static NTSTATUS
_DispatchData_alloc_init(void *obj) {
  struct unixcall_generic_obj_uint64_obj_ret *params = obj;
  dispatch_data_t spooled = mad_spool_data((const void *)params->handle, (size_t)params->arg);
  if (spooled) { params->ret = (obj_handle_t)spooled; return STATUS_SUCCESS; }
  params->ret = (obj_handle_t)dispatch_data_create((void *)params->handle, params->arg, NULL, NULL);
  return STATUS_SUCCESS;
}
'''


def main():
    s = PATH.read_text()
    if MARKER in s:
        print(f"{PATH}: already patched")
        return
    if s.count(OLD) != 1:
        sys.exit(f"patch-dxmt-lib-spool: _DispatchData_alloc_init not found once in {PATH}")
    s = s.replace(OLD, NEW, 1)
    for inc in ("#include <pthread.h>\n", "#include <unistd.h>\n", "#include <stdio.h>\n"):
        if inc not in s:
            s = s.replace("#include <sys/mman.h>\n", "#include <sys/mman.h>\n" + inc, 1)
    PATH.write_text(s)
    print(f"{PATH}: patched ({MARKER})")


if __name__ == "__main__":
    main()
