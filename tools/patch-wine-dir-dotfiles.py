#!/usr/bin/env python3
"""Directory listings: optionally leave the host's dot files out.

Wine lists a directory's dot files to Windows programs (marked hidden) and
sorts the listing, so a host file such as ".DS_Store" comes right after "."
and "..", ahead of every ordinary name. A program that takes the first entry
after those two then gets a file no Windows directory would hold.

God of War Ragnarok: the PlayStation PC SDK stub in GoWR.exe lists
...\\PSPC_SDK\\S22\\* and takes the first entry after "." and ".." as the
runtime's version folder (4.00.00.15). Wine does not apply
FindExSearchLimitToDirectories, so with a dot file in that folder the stub
stops with "PlayStation(R) PC SDK Runtime is missing" / 0x8a80010d
(2026-12-07 logs: FindFirstFileExA, FindNextFileA twice, FindClose).

env.MADEIRA_DIR_HIDE_DOTFILES = 1: names that start with a dot are left out of
directory listings (opening one by its path still works). Off by default.
Each name left out is logged once per listing, 200 lines at most:
  [dir-dot] hidden "<name>" in <directory>
With env.MADEIRA_FILE_TRACE = 1 and the option off, the same names are logged
as `[dir-dot] listed "<name>" in <directory>`.

Usage: patch-wine-dir-dotfiles.py [path/to/wine/dlls/ntdll/unix/file.c]
Idempotent; fails by name if the anchor moved.
"""
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "wine/dlls/ntdll/unix/file.c"
src = open(path).read()
if "madeira_dir_dotfile" in src:
    print("patch-wine-dir-dotfiles: already patched")
    sys.exit(0)

helper = r'''/* madeira-doge: see tools/patch-wine-dir-dotfiles.py. Returns 1 when the name is
 * to be left out of the listing. */
static int madeira_dir_dotfile( const char *name, DIR *dir )
{
    static int hide = -1, trace;
    static volatile int lines;

    if (name[0] != '.') return 0;
    if (hide < 0)
    {
        const char *h = getenv( "MADEIRA_DIR_HIDE_DOTFILES" ), *t = getenv( "MADEIRA_FILE_TRACE" );
        trace = t && t[0] == '1';
        hide = h && h[0] == '1';
    }
    if ((hide || trace) && lines < 200)
    {
        char where[1024];

        lines++;
        where[0] = '?'; where[1] = 0;
#ifdef F_GETPATH
        if (dir && fcntl( dirfd( dir ), F_GETPATH, where ) == -1) { where[0] = '?'; where[1] = 0; }
#endif
        dprintf( 2, "[dir-dot] %s \"%s\" in %s\n", hide ? "hidden" : "listed", name, where );
    }
    return hide;
}

'''

a = "static NTSTATUS read_directory_data_readdir( struct dir_data *data, const UNICODE_STRING *mask )\n"
if src.count(a) != 1:
    print("patch-wine-dir-dotfiles: anchor moved: read_directory_data_readdir")
    sys.exit(1)
src = src.replace(a, helper + a)

a = '''        if (!strcmp( de->d_name, "." ) || !strcmp( de->d_name, ".." )) continue;
        if (!append_entry( data, de->d_name, NULL, mask )) goto done;
'''
b = '''        if (!strcmp( de->d_name, "." ) || !strcmp( de->d_name, ".." )) continue;
        if (madeira_dir_dotfile( de->d_name, dir )) continue;
        if (!append_entry( data, de->d_name, NULL, mask )) goto done;
'''
if src.count(a) != 1:
    print("patch-wine-dir-dotfiles: anchor moved: readdir loop")
    sys.exit(1)
src = src.replace(a, b)
open(path, "w").write(src)
print("patch-wine-dir-dotfiles: patched")
