#!/usr/bin/env python3
"""wineserver's periodic registry save: timed, and its period settable.

wine/server/registry.c saves every dirty registry branch (system.reg, user.reg,
userdef.reg) every 30 s, synchronously on the server thread: while it writes,
no wine thread gets a server reply. God of War Ragnarok (2026-12-12, logs
d7d0dca9, f4a558c0, 880cf7e5, 751915) stops presenting for 0.8-3 s every 30.0 s
in steady play with the whole process close to idle, which is what a blocked
server looks like; whether it is this save is what [reg-save] answers.

Patched:
  * every periodic save logs [reg-save] madeira-doge periodic save: N ms,
    B of C branches written (the first 12, then any of 100 ms or more, at most
    200 lines);
  * MADEIRA_REG_SAVE_SEC = N (wineserver's environment) sets the period in
    seconds (5..3600). Unset or 0 keeps Wine's 30 s. The registry is still
    saved on RegFlushKey (ml1310) and at a clean server exit; a longer period
    only means more unsaved changes if iOS kills the app.

Patches wine/server/registry.c in place. Idempotent; fails by name.
Usage: patch-wine-reg-save.py wine/server/registry.c
"""
import sys

MARKER = "madeira-doge reg-save"
path = sys.argv[1]
src = open(path).read()
if MARKER in src:
    print("patch-wine-reg-save: already patched"); sys.exit(0)

edits = [
    ("save_period",
     "static const timeout_t save_period = 30 * -TICKS_PER_SEC;  /* delay between periodic saves */\n",
     "static timeout_t save_period = 30 * -TICKS_PER_SEC;  /* delay between periodic saves (" + MARKER + ": MADEIRA_REG_SAVE_SEC) */\n"),
    ("periodic_save",
     """static void periodic_save( void *arg )
{
    int i;

    if (fchdir( config_dir_fd ) == -1) return;
    save_timeout_user = NULL;
    for (i = 0; i < save_branch_count; i++)
        save_branch( save_branch_info[i].key, save_branch_info[i].filename );
""",
     """static void periodic_save( void *arg )
{
    int i, written = 0;
    struct timespec t0, t1;   /* """ + MARKER + """ */
    static unsigned int saves, said;

    if (fchdir( config_dir_fd ) == -1) return;
    save_timeout_user = NULL;
    clock_gettime( CLOCK_MONOTONIC, &t0 );
    for (i = 0; i < save_branch_count; i++)
    {
        if (save_branch_info[i].key->flags & KEY_DIRTY) written++;
        save_branch( save_branch_info[i].key, save_branch_info[i].filename );
    }
    clock_gettime( CLOCK_MONOTONIC, &t1 );
    {
        long long ms = (long long)(t1.tv_sec - t0.tv_sec) * 1000 + (t1.tv_nsec - t0.tv_nsec) / 1000000;
        saves++;
        if (said < 200 && (saves <= 12 || ms >= 100))
        {
            said++;
            fprintf( stderr, "[reg-save] madeira-doge periodic save #%u: %lld ms, %d of %d branches written (period %lld s)\\n",
                     saves, ms, written, save_branch_count, (long long)(-save_period / TICKS_PER_SEC) );
        }
    }
"""),
    ("set_periodic_save_timer",
     """static void set_periodic_save_timer(void)
{
    if (save_timeout_user) remove_timeout_user( save_timeout_user );
""",
     """static void set_periodic_save_timer(void)
{
    static int period_read;   /* """ + MARKER + """: MADEIRA_REG_SAVE_SEC, read once */
    if (!period_read)
    {
        const char *e = getenv( "MADEIRA_REG_SAVE_SEC" );
        long sec = e ? strtol( e, NULL, 10 ) : 0;
        period_read = 1;
        if (sec > 0)
        {
            if (sec < 5) sec = 5;
            if (sec > 3600) sec = 3600;
            save_period = (timeout_t)sec * -TICKS_PER_SEC;
            fprintf( stderr, "[reg-save] madeira-doge MADEIRA_REG_SAVE_SEC: the registry is saved every %ld s\\n", sec );
        }
    }
    if (save_timeout_user) remove_timeout_user( save_timeout_user );
"""),
]
for name, old, new in edits:
    n = src.count(old)
    if n != 1:
        print(f"patch-wine-reg-save: anchor '{name}' found {n} times", file=sys.stderr); sys.exit(1)
    src = src.replace(old, new)
if "#include <time.h>" not in src:
    src = src.replace("#include <unistd.h>\n", "#include <unistd.h>\n#include <time.h>\n", 1)
open(path, "w").write(src)
print("patch-wine-reg-save: patched", path)
