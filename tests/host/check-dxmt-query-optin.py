#!/usr/bin/env python3
"""The two opt-in D3D11 query changes for the source-built d3d11.dll; no Wine runs.

tools/patch-dxmt-getdata-park.py (env.MADEIRA_D3D11_GETDATA_PARK) and tools/patch-dxmt-occlusion-no-flush.py
(env.MADEIRA_D3D11_OCCLUSION_NO_FLUSH), both from unmerged willfaust/Madeira pull requests and both off unless set.

Checks: each script applies to a copy of dxmt/src/d3d11 (or $DXMT_SRC/src/d3d11) alone and after the other, a second
run changes nothing and the submodule stays untouched; the switches are off when unset; tools/build-d3d11-dll.sh
applies both without failing the build; the catalog lists both, default 0; Game details has both toggles.

Then ImmediateContext::GetData itself, taken out of the unpatched and of the patched d3d11_context_imm.cpp and built
around a mock command queue with ASan and UBSan: with the switch unset the patched function makes exactly the calls
the unpatched one does (polls, flushes, result) in every scenario; with it set, a tight loop of unfinished polls
flushes once (the query's chunk was not submitted), waits on the queue instead of spinning, and still returns the result; polls spaced 1 ms apart never
wait.

SKIP for the source parts when the dxmt submodule is not checked out; the wiring is checked regardless.
"""
from pathlib import Path
import os, re, shutil, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[2]
dxmt = Path(os.environ.get("DXMT_SRC", root / "dxmt"))
d3d11 = dxmt / "src/d3d11"
PARK = root / "tools/patch-dxmt-getdata-park.py"
OCC = root / "tools/patch-dxmt-occlusion-no-flush.py"
ok = True


def check(what, cond):
    global ok
    print(("ok   " if cond else "FAIL ") + what)
    ok &= bool(cond)


def run(script, d):
    return subprocess.run([sys.executable, str(script), str(d)], capture_output=True, text=True)


MOCK = r"""
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
typedef long HRESULT; typedef unsigned UINT; typedef int BOOL; typedef uint64_t UINT64;
#define S_OK 0L
#define S_FALSE 1L
#define E_INVALIDARG 0x80070057L
#define E_FAIL 0x80004005L
#define DXGI_ERROR_INVALID_CALL 0x887A0001L
#define FALSE 0
#define STDMETHODCALLTYPE
#define override
enum { D3D11_QUERY_EVENT, D3D11_QUERY_OCCLUSION, D3D11_QUERY_TIMESTAMP, D3D11_QUERY_TIMESTAMP_DISJOINT,
       D3D11_QUERY_PIPELINE_STATISTICS, D3D11_QUERY_OCCLUSION_PREDICATE };
enum { D3D11_ASYNC_GETDATA_DONOTFLUSH = 1 };
struct D3D11_QUERY_DESC { int Query; };
struct D3D11_QUERY_DATA_TIMESTAMP_DISJOINT { uint64_t Frequency; BOOL Disjoint; };
struct D3D11_QUERY_DATA_PIPELINE_STATISTICS { uint64_t v[11]; };
enum class EventState { Pending, Signaled, Stall, Invalid };
constexpr size_t kEventStallThreshold = 64;
constexpr uint32_t kEventPollsBeforePark = 16;
constexpr uint64_t kEventPollParkNanos = 250 * 1000;
constexpr uint64_t kEventPollBurstGapNanos = 250 * 1000;
template <typename... A> void ERR(A &&...) {}
namespace env { inline std::string getEnvVar(const char *n) { const char *v = getenv(n); return v ? v : ""; } }
static uint64_t g_now, g_done_at;   /* mock clock; the GPU finishes at g_done_at */
static uint64_t d3d11SteadyNowNs() { return g_now; }
struct ID3D11Asynchronous { int kind; virtual ~ID3D11Asynchronous() {} virtual UINT GetDataSize() { return 0; } };
struct ID3D11Query : ID3D11Asynchronous { void GetDesc(D3D11_QUERY_DESC *d) { d->Query = kind; } };
struct Burst {
  uint64_t target_chunk_seq_id = 0; uint32_t poll_burst = 0; uint64_t last_pending_poll_ns = 0;
  uint64_t TargetChunkSeqId() const { return target_chunk_seq_id; }
  uint32_t RecordPendingPoll(uint64_t now_ns) @RECORD_BODY@
  void NoteParkReturn(uint64_t now_ns) { last_pending_poll_ns = now_ns; }
};
struct MTLD3D11EventQuery : ID3D11Query, Burst {
  uint32_t stall_counter = 0;
  EventState CheckEventState(uint64_t) {
    if (g_now >= g_done_at) return EventState::Signaled;
    if (stall_counter != ~0u) { if (stall_counter < kEventStallThreshold) { stall_counter++; return EventState::Pending; } stall_counter = ~0u; }
    return EventState::Stall;
  }
};
struct IMTLD3DOcclusionQuery : ID3D11Query, Burst {
  HRESULT GetData(void *p) { if (g_now < g_done_at) return S_FALSE; if (kind == D3D11_QUERY_OCCLUSION) *(uint64_t *)p = 7; else *(BOOL *)p = 1; return S_OK; }
};
struct Perf { std::atomic<uint64_t> polls_event{0}, polls_other{0}; } g_perf;
struct Stats { uint64_t event_stall = 0; };
struct Queue {
  uint64_t cur = 5; unsigned waits = 0; Stats stats;
  uint64_t SignaledEventSeqId() { return 0; }
  uint64_t CurrentSeqId() { return cur; }
  Stats &CurrentFrameStatistics() { return stats; }
  bool WaitCPUFenceBounded(uint64_t, uint64_t ns) { waits++; g_now += ns; return g_now >= g_done_at; }
};
@PARK_ENABLED@
struct Ctx {
  Queue cmd_queue; unsigned flushes = 0;
  void Flush() { flushes++; cmd_queue.cur = 6; }
@GETDATA_BODY@
};
static void scenario(const char *name, int kind, UINT flags, uint64_t gap_ns) {
  Ctx c; g_now = 1000; g_done_at = 3000000; g_perf.polls_event = 0; g_perf.polls_other = 0;
  MTLD3D11EventQuery ev; IMTLD3DOcclusionQuery oc; ev.kind = oc.kind = kind;
  ev.target_chunk_seq_id = oc.target_chunk_seq_id = 5;
  ID3D11Asynchronous *q = (kind == D3D11_QUERY_OCCLUSION || kind == D3D11_QUERY_OCCLUSION_PREDICATE)
                              ? (ID3D11Asynchronous *)&oc : (ID3D11Asynchronous *)&ev;
  uint64_t data[2] = {0, 0}; unsigned long polls = 0; HRESULT hr;
  do { hr = c.GetData(q, data, 0, flags); polls++; g_now += gap_ns; } while (hr == S_FALSE && polls < 10000000);
  printf("%s polls=%lu flushes=%u waits=%u stall=%llu hr=%ld data=%llu\n", name, polls, c.flushes, c.cmd_queue.waits,
         (unsigned long long)c.cmd_queue.stats.event_stall, hr, (unsigned long long)data[0]);
}
int main() {
  scenario("event-tight", D3D11_QUERY_EVENT, 0, 1000);
  scenario("event-tight-noflush", D3D11_QUERY_EVENT, D3D11_ASYNC_GETDATA_DONOTFLUSH, 1000);
  scenario("timestamp-tight", D3D11_QUERY_TIMESTAMP, 0, 1000);
  scenario("occlusion-tight", D3D11_QUERY_OCCLUSION, 0, 1000);
  scenario("occlusion-tight-noflush", D3D11_QUERY_OCCLUSION, D3D11_ASYNC_GETDATA_DONOTFLUSH, 1000);
  scenario("predicate-tight", D3D11_QUERY_OCCLUSION_PREDICATE, 0, 1000);
  scenario("event-spaced", D3D11_QUERY_EVENT, 0, 1000000);
  scenario("occlusion-spaced", D3D11_QUERY_OCCLUSION, 0, 1000000);
  return 0;
}
"""


def getdata(text):
    a = text.index("  HRESULT\n  STDMETHODCALLTYPE\n  GetData(ID3D11Asynchronous *pAsync")
    b = text.index("  void\n  STDMETHODCALLTYPE\n  Flush() override {", a)
    return text[a:b]


def parse(out):
    res = {}
    for line in out.splitlines():
        name, *kv = line.split()
        res[name] = {k: int(v) for k, v in (x.split("=") for x in kv)}
    return res


if not (d3d11 / "d3d11_context_imm.cpp").exists():
    print("note: %s not checked out (set DXMT_SRC); source checks skipped" % d3d11)
else:
    before = {n: (d3d11 / n).read_bytes() for n in ("d3d11_context_imm.cpp", "d3d11_context_def.cpp",
                                                    "d3d11_context_impl.cpp", "d3d11_query.cpp", "d3d11_query.hpp")}
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        for order in ((PARK, OCC), (OCC, PARK)):
            copy = t / ("d3d11-" + order[0].stem[-4:])
            shutil.copytree(d3d11, copy)
            first = [run(s, copy) for s in order]
            check("%s then %s apply" % (order[0].name, order[1].name),
                  all(r.returncode == 0 and "(opt-in) added" in r.stdout for r in first))
            snap = {p.name: p.read_bytes() for p in copy.iterdir() if p.is_file()}
            second = [run(s, copy) for s in order]
            check("  a second run changes nothing",
                  all(r.returncode == 0 and "already patched" in r.stdout for r in second)
                  and snap == {p.name: p.read_bytes() for p in copy.iterdir() if p.is_file()})
        check("the submodule's own files are untouched", all((d3d11 / n).read_bytes() == b for n, b in before.items()))

        copy = t / "d3d11-park"
        imm, impl = (copy / "d3d11_context_imm.cpp").read_text(), (copy / "d3d11_context_impl.cpp").read_text()
        deff, hpp = (copy / "d3d11_context_def.cpp").read_text(), (copy / "d3d11_query.hpp").read_text()
        check("both switches are off when unset (non-empty and not 0 turns them on)",
              'env::getEnvVar("MADEIRA_D3D11_GETDATA_PARK");\n    const bool on = !v.empty() && v != "0";' in imm
              and 'env::getEnvVar("MADEIRA_D3D11_OCCLUSION_NO_FLUSH");\n    const bool r = !v.empty() && v != "0";' in impl)
        check("both End(OCCLUSION) paths keep promote_flush unless the switch is on",
              imm.count("if (!madOcclusionNoFlush())   /* madeira-doge: occlusion no flush */\n        promote_flush = true;") == 1
              and deff.count("if (!madOcclusionNoFlush())   /* madeira-doge: occlusion no flush */\n        promote_flush = true;") == 1)
        check("no other promote_flush assignment changed",
              all((copy / n).read_text().count("promote_flush = true;")
                  == before[n].decode().count("promote_flush = true;") for n in ("d3d11_context_imm.cpp", "d3d11_context_def.cpp")))

        m = re.search(r"uint32_t RecordPendingPoll\(uint64_t now_ns\) override (\{.*?\n  \})", hpp, re.S)
        m2 = re.search(r"(static bool\nd3d11GetDataParkEnabled\(\) \{.*?\n\}\n)", imm, re.S)
        cxx = shutil.which("g++") or shutil.which("clang++")
        if not (m and m2):
            check("RecordPendingPoll and d3d11GetDataParkEnabled found in the patched sources", False)
        elif not cxx:
            print("note: no host C++ compiler; GetData behaviour not run")
        else:
            outs = {}
            for tag, text, en in (("plain", before["d3d11_context_imm.cpp"].decode(), "static bool d3d11GetDataParkEnabled() { return false; }"),
                                  ("patched", imm, m2.group(1))):
                src = MOCK.replace("@RECORD_BODY@", m.group(1)).replace("@PARK_ENABLED@", en).replace("@GETDATA_BODY@", getdata(text))
                (t / (tag + ".cpp")).write_text(src)
                r = subprocess.run([cxx, "-std=c++20", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                    "-Wno-unused", str(t / (tag + ".cpp")), "-o", str(t / tag)], capture_output=True, text=True)
                if r.returncode:
                    check("GetData from the %s source builds around the mock queue" % tag, False)
                    print(r.stderr[-3000:])
                    outs = None
                    break
                for mode, envv in (("unset", None), ("0", "0"), ("1", "1")):
                    e = dict(os.environ)
                    e.pop("MADEIRA_D3D11_GETDATA_PARK", None)
                    if envv is not None:
                        e["MADEIRA_D3D11_GETDATA_PARK"] = envv
                    r = subprocess.run([str(t / tag)], capture_output=True, text=True, env=e)
                    if r.returncode:
                        print(r.stdout[-500:], r.stderr[-2000:])
                    outs[(tag, mode)] = (r.returncode, r.stdout)
            if outs:
                check("every run is clean under ASan/UBSan", all(rc == 0 for rc, _ in outs.values()))
                ref = outs[("plain", "unset")][1]
                check("switch unset or 0: the patched GetData makes exactly the unpatched calls in all 8 scenarios",
                      ref.count("\n") == 8 and outs[("patched", "unset")][1] == ref and outs[("patched", "0")][1] == ref
                      and outs[("plain", "1")][1] == ref)
                a, b = parse(ref), parse(outs[("patched", "1")][1])
                tight = [n for n in a if "tight" in n]
                # The one flush also happens under DONOTFLUSH, as the unpatched code's stall path does after 64 polls.
                check("switch on, tight loops: exactly one flush, waits instead of polls, result still returned",
                      len(tight) == 6 and all(b[n]["hr"] == 0 and b[n]["flushes"] == 1 and b[n]["waits"] >= 10
                                              and b[n]["polls"] * 20 < a[n]["polls"] and b[n]["data"] == a[n]["data"]
                                              for n in tight))
                check("switch on, polls 1 ms apart: never waits, same number of polls",
                      all(b[n]["waits"] == 0 and b[n]["polls"] == a[n]["polls"] and b[n]["hr"] == 0
                          for n in a if "spaced" in n))
                print("     unpatched:  " + "; ".join("%s %d polls %d flushes" % (n, a[n]["polls"], a[n]["flushes"]) for n in tight[:2]))
                print("     switch on:  " + "; ".join("%s %d polls %d flushes %d waits" % (n, b[n]["polls"], b[n]["flushes"], b[n]["waits"]) for n in tight[:2]))

sh = (root / "tools/build-d3d11-dll.sh").read_text()
for s, key in ((PARK, "MADEIRA_D3D11_GETDATA_PARK"), (OCC, "MADEIRA_D3D11_OCCLUSION_NO_FLUSH")):
    check("build-d3d11-dll.sh applies %s to its copy, a miss is a warning" % s.name,
          re.search(r'python3 "\$R/tools/%s" "\$OUT/tree/src/d3d11" \\\n    \|\| echo "::warning::' % re.escape(s.name), sh) is not None)
    gen = (root / "build/tools/gen-config-catalog.py").read_text()
    check("catalog overlay lists env.%s, default 0" % key,
          re.search(r'"env\.%s": \{[^}]*"kind": "bool", "default": "0"' % key, gen) is not None
          and ('key: "env.%s"' % key) in (root / "app/Madeira/ConfigCatalog.generated.swift").read_text())
    lib = (root / "app/Madeira/Library.swift").read_text()
    check("Game details has a toggle for env.%s that also turns on env.MADEIRA_D3D11_SRC" % key,
          re.search(r'Toggle\("[^"]+", isOn: Binding\(get: \{ let v = bcd\.value\("env\.%s"\); return !v\.isEmpty && v != "0" \}, '
                    r'set: \{ setBCDKey\("env\.%s", \$0 \? "1" : ""\); if \$0 \{ setBCDKey\("env\.MADEIRA_D3D11_SRC", "1"\) \} \}\)\)' % (key, key), lib) is not None)
print("PASS" if ok else "FAILED")
sys.exit(0 if ok else 1)
