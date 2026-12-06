#!/usr/bin/env python3
"""Let Wine's WinVerifyTrust read the signing time of an RFC 3161 timestamp.

An Authenticode signature made since about 2016 carries its timestamp as an
RFC 3161 token (unauthenticated attribute 1.3.6.1.4.1.311.3.3.1), not as the
older PKCS #9 countersignature (1.2.840.113549.1.9.6). Wine's softpub.c only
reads the older one; without it the signer is verified as of the FILE'S
CREATION TIME (SoftpubOpenFile), so a file whose signing certificate has
since expired, copied to the device today, ends as CERT_E_EXPIRED. Windows
verifies it as of the timestamp.

God of War Ragnarok: the PlayStation PC SDK stub in GoWR.exe calls
WinVerifyTrust, WTHelperGetProvSignerFromChain and CertVerifyTimeValidity on
PsPcSdk.dll before loading it. That file's Sony certificate was valid from
2024-06-03 to 2025-06-02 and its only timestamp is an RFC 3161 token of
2025-03-08; the game stops with "scePsPcInitialize failed
SCE_PSPC_ERROR_UNKOWN 0x8a800111" (2026-12-06 23:34 log). Whether this is
what stops it is what the log lines below are for.

With MADEIRA_WINTRUST_RFC3161=1 in the program's environment (a game config's
`env.MADEIRA_WINTRUST_RFC3161 = 1`): the token's genTime is the time the
signer is verified as of, and two lines are logged per verification:
`[wintrust] madeira-doge: verify as of ... (source); file creation time ...` and
`[wintrust] madeira-doge: WinVerifyTrust ... returned ...`.
Unset or anything else: nothing changes and nothing is logged. The token's
own signature is not checked, as Wine does not check the older
countersignature's either.

Usage: patch-wine-wintrust-rfc3161.py wine/dlls/wintrust
Idempotent; fails by name if an anchor moved.
"""
import sys

base = sys.argv[1].rstrip("/")


def fail(what):
    print("patch-wine-wintrust-rfc3161: anchor moved: " + what)
    sys.exit(1)


enabled = r'''/* madeira-doge: see tools/patch-wine-wintrust-rfc3161.py. */
static BOOL madeira_rfc3161_enabled(void)
{
    static LONG state; /* 0 not read yet, 1 on, 2 off */
    char value[8];

    if (!state)
    {
        DWORD len = GetEnvironmentVariableA("MADEIRA_WINTRUST_RFC3161", value, sizeof(value));
        state = (len == 1 && value[0] == '1') ? 1 : 2;
    }
    return state == 1;
}

'''

helpers = enabled + r'''static BOOL madeira_der_read(const BYTE **p, const BYTE *end, BYTE *tag,
 const BYTE **val, DWORD *len)
{
    const BYTE *q = *p;
    DWORD l, n;

    if (end - q < 2) return FALSE;
    *tag = *q++;
    l = *q++;
    if (l & 0x80)
    {
        n = l & 0x7f;
        if (!n || n > 4 || (DWORD)(end - q) < n) return FALSE;
        for (l = 0; n; n--) l = (l << 8) | *q++;
    }
    if ((DWORD)(end - q) < l) return FALSE;
    *val = q;
    *len = l;
    *p = q + l;
    return TRUE;
}

/* The signing time of an RFC 3161 timestamp token (the unauthenticated
 * attribute 1.3.6.1.4.1.311.3.3.1): ContentInfo -> SignedData ->
 * encapContentInfo (id-smime-ct-TSTInfo) -> TSTInfo.genTime. The token's own
 * signature is not verified, as for the older countersignature. */
static BOOL madeira_rfc3161_time(const BYTE *data, DWORD size, FILETIME *time)
{
    static const BYTE tstinfo_oid[] = {0x2a,0x86,0x48,0x86,0xf7,0x0d,0x01,0x09,0x10,0x01,0x04};
    static const BYTE path[] = {0x30, 0x06, 0xa0, 0x30, 0x02, 0x31, 0x30, 0x06, 0xa0, 0x04, 0x30,
                                0x02, 0x06, 0x30, 0x02, 0x18};
    /* enter the value of these steps; the others are skipped */
    static const BYTE enter[] = {1, 0, 1, 1, 0, 0, 1, 0, 1, 1, 1, 0, 0, 0, 0, 0};
    const BYTE *p = data, *end = data + size, *val = NULL;
    SYSTEMTIME st;
    DWORD len = 0, i;
    BYTE tag;

    for (i = 0; i < sizeof(path); i++)
    {
        if (!madeira_der_read(&p, end, &tag, &val, &len) || tag != path[i]) return FALSE;
        if (i == 7 && (len != sizeof(tstinfo_oid) || memcmp(val, tstinfo_oid, len))) return FALSE;
        if (enter[i]) { p = val; end = val + len; }
    }
    if (len < 15) return FALSE;
    for (i = 0; i < 14; i++) if (val[i] < '0' || val[i] > '9') return FALSE;
    memset(&st, 0, sizeof(st));
    st.wYear = (val[0] - '0') * 1000 + (val[1] - '0') * 100 + (val[2] - '0') * 10 + (val[3] - '0');
    st.wMonth = (val[4] - '0') * 10 + (val[5] - '0');
    st.wDay = (val[6] - '0') * 10 + (val[7] - '0');
    st.wHour = (val[8] - '0') * 10 + (val[9] - '0');
    st.wMinute = (val[10] - '0') * 10 + (val[11] - '0');
    st.wSecond = (val[12] - '0') * 10 + (val[13] - '0');
    return SystemTimeToFileTime(&st, time);
}

'''

# ---- softpub.c
path = base + "/softpub.c"
src = open(path).read()
if "madeira_rfc3161_time" in src:
    print("softpub.c: already patched")
else:
    a = "static FILETIME WINTRUST_GetTimeFromSigner(const CRYPT_PROVIDER_DATA *data,\n"
    if src.count(a) != 1:
        fail("softpub.c WINTRUST_GetTimeFromSigner")
    src = src.replace(a, helpers + a)
    at = src.index(a, src.index("madeira_rfc3161_time"))
    d = "    BOOL foundTimeStamp = FALSE;\n"
    at = src.find(d, at)
    if at < 0:
        fail("softpub.c WINTRUST_GetTimeFromSigner locals")
    src = src[:at + len(d)] + "    const char *madeira_source;\n" + src[at + len(d):]

    a = '''    if (!foundTimeStamp)
    {
        TRACE("returning system time %s\\n",
         filetime_to_str(&data->sftSystemTime));
        time = data->sftSystemTime;
    }
    else
        TRACE("returning time from message %s\\n", filetime_to_str(&time));
    return time;
'''
    b = '''    madeira_source = foundTimeStamp ? "countersignature" : "file creation time";
    if (!foundTimeStamp && madeira_rfc3161_enabled())
    {
        for (i = 0; !foundTimeStamp && i < signerInfo->UnauthAttrs.cAttr; i++)
        {
            const CRYPT_ATTRIBUTE *attr = &signerInfo->UnauthAttrs.rgAttr[i];
            DWORD j;

            if (strcmp(attr->pszObjId, "1.3.6.1.4.1.311.3.3.1")) continue;
            for (j = 0; !foundTimeStamp && j < attr->cValue; j++)
                foundTimeStamp = madeira_rfc3161_time(attr->rgValue[j].pbData,
                 attr->rgValue[j].cbData, &time);
        }
        if (foundTimeStamp) madeira_source = "RFC 3161 timestamp";
    }
''' + a.replace("    return time;\n", '''    if (madeira_rfc3161_enabled())
    {
        SYSTEMTIME st;
        SYSTEMTIME created;

        memset(&st, 0, sizeof(st));
        memset(&created, 0, sizeof(created));
        FileTimeToSystemTime(&time, &st);
        FileTimeToSystemTime(&data->sftSystemTime, &created);
        MESSAGE("[wintrust] madeira-doge: verify as of %04u-%02u-%02u %02u:%02u UTC (%s); file creation time %04u-%02u-%02u\\n",
                st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, madeira_source,
                created.wYear, created.wMonth, created.wDay);
    }
    return time;
''')
    if src.count(a) != 1:
        fail("softpub.c system time fallback")
    src = src.replace(a, b)
    open(path, "w").write(src)
    print("softpub.c: patched")

# ---- wintrust_main.c
path = base + "/wintrust_main.c"
src = open(path).read()
if "madeira_rfc3161_enabled" in src:
    print("wintrust_main.c: already patched")
else:
    a = "LONG WINAPI WinVerifyTrust( HWND hwnd, GUID *ActionID, LPVOID ActionData )\n"
    if src.count(a) != 1:
        fail("wintrust_main.c WinVerifyTrust")
    cut = src.rfind("/***", 0, src.index(a))
    if cut < 0:
        fail("wintrust_main.c WinVerifyTrust comment")
    src = src[:cut] + enabled + src[cut:]

    a = '''    if (err) SetLastError(err);
    TRACE("returning %08lx\\n", err);
    return err;
}
'''
    b = '''    if (err) SetLastError(err);
    if (madeira_rfc3161_enabled())
        MESSAGE("[wintrust] madeira-doge: WinVerifyTrust state=%lu file=%s returned %08lx\\n",
                actionData ? actionData->dwStateAction : 0,
                actionData && actionData->dwUnionChoice == WTD_CHOICE_FILE && actionData->pFile
                    ? debugstr_w(actionData->pFile->pcwszFilePath) : "-", err);
    TRACE("returning %08lx\\n", err);
    return err;
}
'''
    if src.count(a) != 1:
        fail("wintrust_main.c WinVerifyTrust return")
    src = src.replace(a, b)
    open(path, "w").write(src)
    print("wintrust_main.c: patched")
