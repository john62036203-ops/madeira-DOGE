#ifndef MADEIRA_FEX_SELECT_H
#define MADEIRA_FEX_SELECT_H
#include <stdbool.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <sys/stat.h>
#include <unistd.h>

/* Match the established 2612 and AVX flag semantics; new candidate is exact opt-in. */
static inline bool madeira_fex_exact_one(const char *s) { return s && !strcmp(s, "1"); }
static inline bool madeira_fex_wants_new(const char *fex, const char *cache)
{
    return (fex && fex[0] == '1') || madeira_fex_exact_one(cache);
}
static inline const char *madeira_fex_variant(const char *fex, const char *cache,
    const char *elide, const char *avx, bool ec, bool have_new, bool have_elide, bool have_avx)
{
    if (madeira_fex_wants_new(fex, cache)) {
        if (have_new) return "xtajit64-fex2612.dll";
        /* A missing new backend is never a reason to opt into another experiment. */
    } else if (madeira_fex_exact_one(elide) && have_elide) {
        return "xtajit64-callret.dll";
    }
    if (ec && avx && avx[0] == '1' && have_avx) return "xtajit64-avx.dll";
    return "xtajit64.dll";
}

/* Private prefix, before the guest starts. Never replace a non-symlink.
 * The temporary link lives on the same filesystem; rename is atomic. */
static inline bool madeira_fex_link_matches(const char *dst, const char *src)
{
    char *value = malloc(strlen(src) + 2);
    if (!value) return false;
    size_t n = strlen(src);
    ssize_t len = readlink(dst, value, n + 1);
    bool ok = len >= 0 && (size_t)len == n && !memcmp(value, src, n);
    free(value);
    return ok;
}
static inline bool madeira_fex_managed_link(const char *dst, const char *src)
{
    struct stat st;
    if (stat(src, &st) || !S_ISREG(st.st_mode)) return false;
    if (lstat(dst, &st) == 0) {
        if (!S_ISLNK(st.st_mode)) return false;
        if (madeira_fex_link_matches(dst, src)) return true;
    } else if (errno != ENOENT) {
        return false;
    }
    const char *slash = strrchr(dst, '/');
    if (!slash) return false;
    size_t dirlen = (size_t)(slash - dst);
    if (dirlen > 4096) return false;
    char tmpdir[4128], linkpath[4140];
    int n = snprintf(tmpdir, sizeof(tmpdir), "%.*s/.fex-link-XXXXXX", (int)dirlen, dst);
    if (n < 0 || (size_t)n >= sizeof(tmpdir) || !mkdtemp(tmpdir)) return false;
    n = snprintf(linkpath, sizeof(linkpath), "%s/link", tmpdir);
    bool ok = false;
    if (n >= 0 && (size_t)n < sizeof(linkpath) && symlink(src, linkpath) == 0) {
        /* Recheck the destination immediately before replacement. */
        int exists = lstat(dst, &st);
        if ((exists == 0 && S_ISLNK(st.st_mode)) || (exists != 0 && errno == ENOENT))
            ok = rename(linkpath, dst) == 0 && madeira_fex_link_matches(dst, src);
        unlink(linkpath);
    }
    rmdir(tmpdir);
    return ok;
}
#endif
