#!/usr/bin/env python3
"""madeira-doge: env.MADEIRA_XINPUT_EXE_PATCH, byte patches for the program's
own exe, applied when it first loads XInput.

Why (BLEACH Rebirth of Souls, build 918, 2026-12-18): the game polls XInput
60 times a second and Madeira answers with the touch pad's buttons, but its
menus and its fights never look at that. They read the pad through Steam
Input (ISteamInput, action set "MenuControls", actions _PAD_A_ ...), and the
headless Steam client has no controller to offer, so every pad value is 0
while the keyboard works. The game does keep the XInput state in its own pad
manager, in the same bit layout; two small changes to the functions that copy
Steam Input's values make player 1 use the pad manager's instead.

Nothing here knows about that game. The value is a list of

    <rva hex>:<bytes expected there, hex>><bytes to write, hex>

separated by commas (spaces are ignored), relative to the exe's load address.
All or nothing: unless every entry finds either its expected bytes or its new
bytes (already written), nothing is changed and the log says which entry did
not match, so a game update turns the option into a no-op instead of a crash.
The writes go through VirtualProtect and FlushInstructionCache, which is how
the x86 emulator learns that translated code is stale. Log lines:
"[exe-patch]" (err:xinput).

Wine's xinput (dlls/xinput1_3/main.c) is one source for xinput1_1-1_4, and
xinput9_1_0 forwards to xinput1_4, so whichever the program loads applies it,
once per process. A program that never loads XInput is not patched.

Usage: patch-wine-xinput-exe-patch.py wine/dlls/xinput1_3/main.c
(idempotent; tools/build-wine-extra-dlls.sh applies it around its xinput
build and restores the file afterwards.)
"""
import sys

path = sys.argv[1]
src = open(path).read()
if "madeira_exe_patch" in src:
    print("already patched"); sys.exit(0)

helper = r'''
/* madeira-doge: env.MADEIRA_XINPUT_EXE_PATCH; see tools/patch-wine-xinput-exe-patch.py. */
/* exe-patch-test:begin (tests/host/check-xinput-exe-patch.py) */
#define MADEIRA_EXE_PATCH_MAX 32
#define MADEIRA_EXE_PATCH_BYTES 256

struct madeira_exe_patch
{
    DWORD rva, len;
    const char *old_hex, *new_hex;
};

static int madeira_exe_patch_nibble(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static BYTE madeira_exe_patch_byte(const char *hex, DWORD i)
{
    return (BYTE)(madeira_exe_patch_nibble(hex[2 * i]) << 4 | madeira_exe_patch_nibble(hex[2 * i + 1]));
}

/* Returns the number of entries, or -1 for a value that is not a list of
 * "<rva>:<old>><new>" with as many old bytes as new ones. */
static int madeira_exe_patch_parse(const char *spec, struct madeira_exe_patch *list)
{
    const char *p = spec;
    int count = 0;

    for (;;)
    {
        struct madeira_exe_patch *e;
        DWORD digits = 0, old_len = 0, new_len = 0;
        unsigned __int64 rva = 0;

        while (*p == ' ' || *p == '\t' || *p == ',') p++;
        if (!*p) return count ? count : -1;
        if (count == MADEIRA_EXE_PATCH_MAX) return -1;
        e = &list[count];
        while (madeira_exe_patch_nibble(*p) >= 0)
        {
            rva = rva << 4 | madeira_exe_patch_nibble(*p++);
            if (++digits > 8) return -1;
        }
        if (!digits || *p++ != ':') return -1;
        e->old_hex = p;
        while (madeira_exe_patch_nibble(*p) >= 0) { p++; old_len++; }
        if (*p++ != '>') return -1;
        e->new_hex = p;
        while (madeira_exe_patch_nibble(*p) >= 0) { p++; new_len++; }
        if (*p && *p != ' ' && *p != '\t' && *p != ',') return -1;
        if (!old_len || (old_len & 1) || old_len != new_len || old_len / 2 > MADEIRA_EXE_PATCH_BYTES) return -1;
        e->rva = (DWORD)rva;
        e->len = old_len / 2;
        count++;
    }
}

/* What is at an entry now: 0 the expected bytes, 1 the new bytes, -1 neither
 * (or the entry lies outside the image). */
static int madeira_exe_patch_state(const BYTE *base, DWORD size, const struct madeira_exe_patch *e)
{
    BOOL is_old = TRUE, is_new = TRUE;
    DWORD i;

    if (e->rva >= size || e->len > size - e->rva) return -1;
    for (i = 0; i < e->len; i++)
    {
        if (base[e->rva + i] != madeira_exe_patch_byte(e->old_hex, i)) is_old = FALSE;
        if (base[e->rva + i] != madeira_exe_patch_byte(e->new_hex, i)) is_new = FALSE;
    }
    return is_new ? 1 : is_old ? 0 : -1;
}

/* Returns the entries still to write (0: all written already), or -1 - index
 * of the first entry that matches neither its old nor its new bytes. */
static int madeira_exe_patch_plan(const BYTE *base, DWORD size, const struct madeira_exe_patch *list, int count)
{
    int i, todo = 0;

    for (i = 0; i < count; i++)
    {
        int state = madeira_exe_patch_state(base, size, &list[i]);

        if (state < 0) return -1 - i;
        if (!state) todo++;
    }
    return todo;
}
/* exe-patch-test:end */

static void madeira_exe_patch(void)
{
    struct madeira_exe_patch list[MADEIRA_EXE_PATCH_MAX];
    char spec[8192];
    BYTE *base = (BYTE *)GetModuleHandleW(NULL);
    const IMAGE_NT_HEADERS *nt;
    DWORD n, size, i, j, written = 0;
    int count, todo;

    n = GetEnvironmentVariableA("MADEIRA_XINPUT_EXE_PATCH", spec, sizeof(spec));
    if (!n || !base) return;
    if (n >= sizeof(spec))
    {
        ERR("[exe-patch] env.MADEIRA_XINPUT_EXE_PATCH is longer than %u characters; nothing written\n", (unsigned int)sizeof(spec) - 1);
        return;
    }
    nt = (const IMAGE_NT_HEADERS *)(base + ((const IMAGE_DOS_HEADER *)base)->e_lfanew);
    size = nt->OptionalHeader.SizeOfImage;
    if ((count = madeira_exe_patch_parse(spec, list)) < 0)
    {
        ERR("[exe-patch] env.MADEIRA_XINPUT_EXE_PATCH is not a list of <rva>:<old hex>><new hex>; nothing written\n");
        return;
    }
    if ((todo = madeira_exe_patch_plan(base, size, list, count)) < 0)
    {
        const struct madeira_exe_patch *e = &list[-1 - todo];

        ERR("[exe-patch] entry %d (rva %#lx, %lu bytes) finds neither its expected nor its new bytes in the exe at %p "
            "(image size %#lx, timestamp %#lx): another version of the program? nothing written\n",
            -todo, e->rva, e->len, base, size, nt->FileHeader.TimeDateStamp);
        return;
    }
    if (!todo)
    {
        ERR("[exe-patch] all %d entries are already in the exe at %p\n", count, base);
        return;
    }
    for (i = 0; i < (DWORD)count; i++)
    {
        const struct madeira_exe_patch *e = &list[i];
        DWORD old_prot, ignore;

        if (madeira_exe_patch_state(base, size, e)) continue;
        if (!VirtualProtect(base + e->rva, e->len, PAGE_EXECUTE_READWRITE, &old_prot))
        {
            ERR("[exe-patch] entry %lu (rva %#lx): VirtualProtect failed, error %lu; %lu of %d written\n",
                i + 1, e->rva, GetLastError(), written, todo);
            return;
        }
        for (j = 0; j < e->len; j++) base[e->rva + j] = madeira_exe_patch_byte(e->new_hex, j);
        VirtualProtect(base + e->rva, e->len, old_prot, &ignore);
        FlushInstructionCache(GetCurrentProcess(), base + e->rva, e->len);
        written++;
    }
    ERR("[exe-patch] wrote %lu of %d entries into the exe at %p (image size %#lx, timestamp %#lx)\n",
        written, count, base, size, nt->FileHeader.TimeDateStamp);
}
'''

anchor = "BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID reserved)\n"
if src.count(anchor) != 1:
    sys.exit("patch-wine-xinput-exe-patch: DllMain anchor not found")
src = src.replace(anchor, helper.lstrip("\n") + "\n" + anchor)

old = "        DisableThreadLibraryCalls(inst);\n"
if src.count(old) != 1:
    sys.exit("patch-wine-xinput-exe-patch: DLL_PROCESS_ATTACH anchor not found")
src = src.replace(old, old + "        madeira_exe_patch();\n")
open(path, "w").write(src)
print("patched " + path)
