#!/usr/bin/env python3
"""env.MADEIRA_XINPUT_EXE_PATCH (tools/patch-wine-xinput-exe-patch.py), checked
on a POSIX host.

Compiles the list parser and the all-or-nothing planner out of the patch and
feeds them good and bad values against a fake image: expected bytes present,
new bytes present (already written), a mix of both, a mismatch, entries at and
past the end of the image, malformed lists. Then checks the wiring that cannot
be compiled here: the build script applies the patch to wine's xinput and
restores the source, and the patch applies once to the wine submodule's
dlls/xinput1_3/main.c (WINE_SRC overrides; skipped without it).

The Win32 half (GetEnvironmentVariableA, VirtualProtect,
FlushInstructionCache) and the effect on a running program need the device.
Run with python3; CC picks the compiler.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
script = root / 'tools/patch-wine-xinput-exe-patch.py'
text = script.read_text()
core = text.split('/* exe-patch-test:begin', 1)[1].split('/* exe-patch-test:end */', 1)[0]
core = core[core.index('*/') + 2:]

# BLEACH Rebirth of Souls (Steam 1689620, exe of 2026-12-18): player 1's pad
# values come from the game's XInput pad manager instead of Steam Input.
bleach = ('ef13b:8bce488b0574a3c0014885c0741383ff03770e4869d7a80000008b8c02e4000000894b088bce488b0550a3c0014885c074'
          '>85ff0f84880000000f57c0488b056ba3c0014885c0741483ff03770f4869d7a80000000f108402e40000000f114308eb5f,'
          'ef2c2:0f57c9488b05eca1c0014885c0741583ff0377104869d7a8000000f30f108c02b8000000f30f114b080f57c9488b'
          '>85ff0f8499000000488b05e7a1c0014885c0741483ff03770f4869d7a80000000f108402b80000000f114308eb73')

harness = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
typedef unsigned int DWORD;
typedef unsigned char BYTE;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define __int64 long long
''' + core + r'''
static BYTE image[64];
static struct madeira_exe_patch list[MADEIRA_EXE_PATCH_MAX];

static void apply(int count)
{
    for (int i = 0; i < count; i++)
        if (!madeira_exe_patch_state(image, sizeof(image), &list[i]))
            for (DWORD j = 0; j < list[i].len; j++) image[list[i].rva + j] = madeira_exe_patch_byte(list[i].new_hex, j);
}

static int run(const char *spec)
{
    static const char *bad[] = {
        "", " , ", "10", "10:", "10:aa", "10:aa>", "10:aa>b", "10:a>b", "10:aabb>cc", "10:aa>bbcc",
        ":aa>bb", "x0:aa>bb", "10:aa>bb;11:cc>dd", "10:aa>bb x", "123456789:aa>bb", "10:aa>bbg", "10:>",
    };
    char many[MADEIRA_EXE_PATCH_MAX * 12 + 16] = "", big[2 * (2 * MADEIRA_EXE_PATCH_BYTES + 2) + 8];
    int count, i;

    for (i = 0; i < (int)(sizeof(bad) / sizeof(bad[0])); i++)
        if (madeira_exe_patch_parse(bad[i], list) != -1) { printf("accepted \"%s\"\n", bad[i]); return 1; }

    /* 32 entries fit, 33 do not. */
    for (i = 0; i < MADEIRA_EXE_PATCH_MAX; i++) sprintf(many + strlen(many), "%x:00>01,", i);
    assert(madeira_exe_patch_parse(many, list) == MADEIRA_EXE_PATCH_MAX);
    strcat(many, "3f:00>01");
    assert(madeira_exe_patch_parse(many, list) == -1);

    /* 256 bytes an entry fit, 257 do not. */
    memset(big, 'a', sizeof(big));
    memcpy(big, "0:", 2); big[2 + 2 * MADEIRA_EXE_PATCH_BYTES] = '>'; big[2 + 4 * MADEIRA_EXE_PATCH_BYTES + 1] = 0;
    assert(madeira_exe_patch_parse(big, list) == 1 && list[0].len == MADEIRA_EXE_PATCH_BYTES);
    memset(big, 'a', sizeof(big));
    memcpy(big, "0:", 2); big[2 + 2 * MADEIRA_EXE_PATCH_BYTES + 2] = '>'; big[2 + 4 * MADEIRA_EXE_PATCH_BYTES + 5] = 0;
    assert(madeira_exe_patch_parse(big, list) == -1);

    for (i = 0; i < 64; i++) image[i] = (BYTE)i;
    count = madeira_exe_patch_parse(" 4:0405>AaBb , 10:101112>c0C1c2,\t3f:3f>7E ", list);
    assert(count == 3);
    assert(list[0].rva == 4 && list[0].len == 2 && list[1].rva == 0x10 && list[1].len == 3 && list[2].rva == 0x3f && list[2].len == 1);
    assert(madeira_exe_patch_byte(list[0].new_hex, 0) == 0xaa && madeira_exe_patch_byte(list[0].new_hex, 1) == 0xbb);

    assert(madeira_exe_patch_plan(image, sizeof(image), list, count) == 3);      /* all expected */
    image[0x11] ^= 1;
    assert(madeira_exe_patch_plan(image, sizeof(image), list, count) == -2);     /* entry 2 mismatches */
    assert(image[4] == 4 && image[0x3f] == 0x3f);                                /* and nothing was touched */
    image[0x11] ^= 1;
    image[4] = 0xaa; image[5] = 0xbb;
    assert(madeira_exe_patch_plan(image, sizeof(image), list, count) == 2);      /* one written already */
    image[5] = 0x05;
    assert(madeira_exe_patch_plan(image, sizeof(image), list, count) == -1);     /* half of an entry is neither */
    image[4] = 4;
    apply(count);
    assert(image[4] == 0xaa && image[5] == 0xbb && image[0x10] == 0xc0 && image[0x12] == 0xc2 && image[0x3f] == 0x7e);
    assert(image[3] == 3 && image[6] == 6 && image[0xf] == 0xf && image[0x13] == 0x13 && image[0x3e] == 0x3e);
    assert(madeira_exe_patch_plan(image, sizeof(image), list, count) == 0);      /* all written */

    /* Outside the image: the last byte is in, one past it is not, and a
     * length that would wrap is not either. */
    assert(madeira_exe_patch_parse("3f:7e>7e", list) == 1 && madeira_exe_patch_state(image, 64, &list[0]) == 1);
    assert(madeira_exe_patch_parse("40:00>01", list) == 1 && madeira_exe_patch_state(image, 64, &list[0]) == -1);
    assert(madeira_exe_patch_parse("3f:7e00>7e01", list) == 1 && madeira_exe_patch_state(image, 64, &list[0]) == -1);
    assert(madeira_exe_patch_parse("ffffffff:7e00>7e01", list) == 1 && madeira_exe_patch_state(image, 64, &list[0]) == -1);

    count = madeira_exe_patch_parse(spec, list);
    assert(count == 2 && list[0].rva == 0xef13b && list[0].len == 49 && list[1].rva == 0xef2c2 && list[1].len == 46);
    puts("ok");
    return 0;
}

int main(int argc, char **argv)
{
    (void)argc;
    return run(argv[1]);
}
'''

cc = os.environ.get('CC', 'cc')
with tempfile.TemporaryDirectory(prefix='madeira-exe-patch-') as tmp:
    src = Path(tmp) / 'test.c'
    src.write_text(harness)
    exe = Path(tmp) / 'test'
    subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-o', str(exe), str(src)], check=True)
    out = subprocess.run([str(exe), bleach], check=True, capture_output=True, text=True).stdout
    assert out.strip() == 'ok', out


def need(ok, what):
    if not ok:
        sys.exit('check-xinput-exe-patch: ' + what)


extra = (root / 'tools/build-wine-extra-dlls.sh').read_text()
need('patch-wine-xinput-exe-patch.py' in extra, 'build-wine-extra-dlls.sh must apply the exe patch to wine\'s xinput')
need(extra.index('patch-wine-xinput-exe-patch.py" "$R/wine/dlls/xinput1_3/main.c"') <
     extra.index('git -C "$R/wine" checkout -- dlls/msvcrt/main.c dlls/xinput1_3/main.c'),
     'the wine source must be restored after the xinput build')
need('madeira_exe_patch();' in text and 'FlushInstructionCache(GetCurrentProcess()' in text and
     'PAGE_EXECUTE_READWRITE' in text, 'the patch must write through VirtualProtect and flush the instruction cache')

wine = Path(os.environ.get('WINE_SRC', root / 'wine'))
xi = wine / 'dlls/xinput1_3/main.c'
note = 'wine source: skipped (no wine tree; set WINE_SRC)'
if xi.exists():
    with tempfile.TemporaryDirectory(prefix='madeira-exe-patch-') as tmp:
        copy = Path(tmp) / 'main.c'
        copy.write_text(xi.read_text())
        subprocess.run([sys.executable, str(script), str(copy)], check=True, capture_output=True)
        again = subprocess.run([sys.executable, str(script), str(copy)], check=True, capture_output=True, text=True)
        need('already patched' in again.stdout, 'the patch must be idempotent')
        patched = copy.read_text()
        need(patched.count('madeira_exe_patch();') == 1, 'DllMain must call the patcher once')
        attach = patched.index('case DLL_PROCESS_ATTACH:')
        need(attach < patched.index('madeira_exe_patch();') < patched.index('break;', attach),
             'the patcher must run at DLL_PROCESS_ATTACH')
    note = 'wine source: patch applies once at DLL_PROCESS_ATTACH'
print('check-xinput-exe-patch: parser, planner and wiring ok; ' + note)
