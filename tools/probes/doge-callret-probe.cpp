// Self-owned synthetic x64 Windows correctness fixture, no game assets.
// Run --ci without a modal result; --smc adds an optional generated-code test.
// Default run writes a report beside the executable and shows PASS/FAIL.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <csetjmp>
#include <array>

#if !defined(_M_X64)
#error Build the x64 guest executable, not ARM64 or ARM64EC.
#endif
#define NOINLINE __declspec(noinline)
using u64 = std::uint64_t;
static FILE* report;
static unsigned failures;
static u64 digest = 14695981039346656037ULL;
static volatile u64 anti_fold = 7;

static void line(const char* stage, u64 actual, u64 expected) {
  const bool ok = actual == expected;
  const char* verdict = ok ? "PASS" : "FAIL";
  std::printf("%s %s actual=%llu expected=%llu\n", verdict, stage,
              static_cast<unsigned long long>(actual), static_cast<unsigned long long>(expected));
  if (report) {
    std::fprintf(report, "%s %s actual=%llu expected=%llu\n", verdict, stage,
                 static_cast<unsigned long long>(actual), static_cast<unsigned long long>(expected));
    std::fflush(report);
  }
  if (!ok) ++failures;
  for (const unsigned char* p = reinterpret_cast<const unsigned char*>(stage); *p; ++p) {
    digest = (digest ^ *p) * 1099511628211ULL;
  }
  for (unsigned i = 0; i < 8; ++i) digest = (digest ^ ((actual >> (i * 8)) & 255)) * 1099511628211ULL;
}

NOINLINE static u64 finish_step(u64 value, unsigned depth) {
  return value * 3 + depth;
}
NOINLINE static u64 direct(unsigned depth, u64 initial) {
  if (!depth) return initial;
  return finish_step(direct(depth - 1, initial), depth);
}
static u64 direct_ref(unsigned depth, u64 initial) {
  for (unsigned n = 1; n <= depth; ++n) initial = initial * 3 + n;
  return initial;
}
using Rec = u64 (*)(unsigned, u64);
NOINLINE static u64 recur_a(unsigned, u64);
NOINLINE static u64 recur_b(unsigned, u64);
static Rec volatile dispatch[2] = {recur_a, recur_b};
NOINLINE static u64 recur_a(unsigned depth, u64 x) {
  if (!depth) return x + 5;
  const Rec next = dispatch[depth & 1U];
  return next(depth - 1, x + 1) * 3 + depth;
}
NOINLINE static u64 recur_b(unsigned depth, u64 x) {
  if (!depth) return x + 11;
  const Rec next = dispatch[(depth + 1U) & 1U];
  return next(depth - 1, x + 2) * 5 + depth;
}
static u64 indirect_ref(unsigned which, unsigned depth, u64 x) {
  // Independent iterative reference: unwind manually instead of recursive guest calls.
  std::array<unsigned, 128> path{};
  if (depth >= path.size()) std::abort();
  for (unsigned n = depth; n; --n) {
    path[n] = which;
    x += which + 1;
    which = (n + which) & 1U;
  }
  x += which ? 11 : 5;
  for (unsigned n = 1; n <= depth; ++n) x = x * (path[n] ? 5 : 3) + n;
  return x;
}
NOINLINE static u64 tail_dispatch(unsigned which, unsigned depth, u64 x) {
  return dispatch[which & 1U](depth, x);
}

// Mixed integer/floating register and stack arguments; dyadic fractions are exact.
NOINLINE static u64 abi_mix(u64 a, double b, u64 c, double d, u64 e,
                            double f, u64 g, double h) {
  return a + 3*c + 5*e + 7*g +
         static_cast<u64>(8*b + 16*d + 32*f + 64*h);
}
using Mixed = u64 (*)(u64,double,u64,double,u64,double,u64,double);
static Mixed volatile mixed = abi_mix;
NOINLINE static u64 abi_caller(u64 seed) {
  const u64 a = seed + 1, c = seed + 3, e = seed + 5, g = seed + 7;
  const double b = 1.25, d = 2.5, f = 3.75, h = 0.5;
  const u64 nested = direct(7, seed);
  const u64 res = mixed(a,b,c,d,e,f,g,h);
  // Values kept live across nested calls; native compiler chooses register allocation.
  return res + nested + a + c + e + g + static_cast<u64>(8*(b+d+f+h));
}
static u64 abi_ref(u64 seed) {
  return (seed+1)+3*(seed+3)+5*(seed+5)+7*(seed+7)+10+40+120+32+
      direct_ref(7,seed)+4*seed+16+64;
}

static constexpr DWORD doge_seh_code = 0xE0422612UL;
static unsigned seh_frames;
NOINLINE static void seh_raise(unsigned depth) {
  __try {
    if (depth) seh_raise(depth - 1);
    else RaiseException(doge_seh_code, 0, 0, nullptr);
  } __finally {
    ++seh_frames;
  }
}
// Keep C++ unwinding and SEH in separate functions (MSVC C2712).
NOINLINE static u64 seh_probe() {
  seh_frames = 0;
  __try { seh_raise(8); }
  __except(GetExceptionCode() == doge_seh_code ? EXCEPTION_EXECUTE_HANDLER : EXCEPTION_CONTINUE_SEARCH) {
    return seh_frames == 9 ? direct(5, 9) : 0;
  }
  return 0;
}
struct UnwindGuard { unsigned* count; ~UnwindGuard() { ++*count; } };
NOINLINE static void cpp_raise(unsigned depth, u64 value, unsigned* count) {
  UnwindGuard guard{count};
  if (depth) { cpp_raise(depth - 1, value + depth, count); return; }
  throw value;
}
NOINLINE static u64 cpp_probe() {
  unsigned frames = 0;
  try { cpp_raise(9, 42, &frames); }
  catch (u64 value) { return frames == 10 ? value + direct(6, 3) : 0; }
  return 0;
}
static std::jmp_buf jump_state;
NOINLINE static void jump_nested(unsigned depth) {
  if (depth) { jump_nested(depth - 1); (void)anti_fold; return; }
  std::longjmp(jump_state, 23);
}
// Only trivial locals exist on this path; no C++ objects are crossed by longjmp.
#pragma warning(push)
#pragma warning(disable: 4611)
NOINLINE static u64 jump_probe() {
  if (setjmp(jump_state) == 0) { jump_nested(12); return 0; }
  return direct(4, 8) + 23;
}
#pragma warning(pop)

// Self-contained Win32->guest callbacks via enumeration of the fixture's own
// RCDATA resources. No locale or desktop/window list dependency.
struct ResourceResult { unsigned count; u64 ids; u64 nested; };
NOINLINE static BOOL CALLBACK resource_cb(HMODULE, LPCWSTR, LPWSTR name, LONG_PTR data) {
  auto* result = reinterpret_cast<ResourceResult*>(data);
  if (!IS_INTRESOURCE(name)) return FALSE;
  const u64 id = reinterpret_cast<ULONG_PTR>(name);
  ++result->count;
  result->ids += id;
  result->nested += abi_caller(id);
  return TRUE;
}
NOINLINE static u64 callback_probe() {
  ResourceResult result{};
  if (!EnumResourceNamesW(GetModuleHandleW(nullptr), MAKEINTRESOURCEW(10),
                         resource_cb, reinterpret_cast<LONG_PTR>(&result))) {
    std::printf("EnumResourceNamesW error=%lu\n", GetLastError());
    return 0;
  }
  return result.count == 2 && result.ids == 203 ? result.nested : 0;
}

struct ThreadData { unsigned id; u64 result; };
NOINLINE static DWORD WINAPI thread_entry(void* raw) {
  auto* data = static_cast<ThreadData*>(raw);
  u64 sum{};
  for (unsigned i = 0; i < 200; ++i) {
    sum += direct(8, data->id + i) + tail_dispatch(data->id & 1U, 9, i) + abi_caller(i);
  }
  data->result = sum;
  return 0;
}
NOINLINE static u64 thread_probe() {
  // Static data remains valid on failure/timeout until process exit.
  static ThreadData args[4]{};
  HANDLE handles[4]{};
  unsigned created = 0;
  for (unsigned i = 0; i < 4; ++i) {
    args[i].id = i + 1;
    handles[i] = CreateThread(nullptr, 0, thread_entry, &args[i], 0, nullptr);
    if (!handles[i]) break;
    ++created;
  }
  const DWORD status = created == 4 ? WaitForMultipleObjects(4, handles, TRUE, 20000) : WAIT_FAILED;
  u64 sum{};
  if (status == WAIT_OBJECT_0) for (const auto& arg : args) sum += arg.result;
  for (unsigned i = 0; i < created; ++i) CloseHandle(handles[i]);
  return sum;
}
static u64 threads_ref() {
  u64 sum{};
  for (unsigned id=1; id<=4; ++id)
    for (unsigned i=0; i<200; ++i)
      sum += direct_ref(8, id+i) + indirect_ref(id&1U,9,i) + abi_ref(i);
  return sum;
}

// Optional isolated SMC. Guest code is only MOV EAX, imm32; RET, no syscalls,
// copied from our own six-byte literal. Use RW->RX, then RW->RX and flush.
// If platform refuses executable guest mappings, the optional gate fails
// explicitly; a native success does not establish iOS compatibility.
using Generated = unsigned (*)();
NOINLINE static unsigned invoke_generated(Generated func) {
  return func();
}
NOINLINE static u64 smc_probe() {
  unsigned char first[] = {0xB8, 0x34, 0x12, 0, 0, 0xC3};
  unsigned char second[] = {0xB8, 0x78, 0x56, 0, 0, 0xC3};
  void* memory = VirtualAlloc(nullptr, 4096, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
  if (!memory) return 0;
  DWORD old{};
  std::memcpy(memory, first, sizeof(first));
  if (!VirtualProtect(memory, 4096, PAGE_EXECUTE_READ, &old) ||
      !FlushInstructionCache(GetCurrentProcess(), memory, sizeof(first))) {
    VirtualFree(memory, 0, MEM_RELEASE); return 0;
  }
  auto func = reinterpret_cast<Generated>(memory);
  unsigned a = invoke_generated(func);
  if (!VirtualProtect(memory, 4096, PAGE_READWRITE, &old)) {
    VirtualFree(memory, 0, MEM_RELEASE); return 0;
  }
  std::memcpy(memory, second, sizeof(second));
  if (!VirtualProtect(memory, 4096, PAGE_EXECUTE_READ, &old) ||
      !FlushInstructionCache(GetCurrentProcess(), memory, sizeof(second))) {
    VirtualFree(memory, 0, MEM_RELEASE); return 0;
  }
  unsigned b = invoke_generated(func);
  VirtualFree(memory, 0, MEM_RELEASE);
  return (static_cast<u64>(a) << 32) | b;
}
NOINLINE static u64 smc_guarded() {
  __try { return smc_probe(); }
  __except(EXCEPTION_EXECUTE_HANDLER) { return 0; }
}

int wmain(int argc, wchar_t** argv) {
  bool ci = false, smc = false;
#ifdef DOGE_SMC_DEFAULT
  smc = true;
#endif
  for (int i=1; i<argc; ++i) {
    if (std::wcscmp(argv[i],L"--ci") == 0) ci = true;
    if (std::wcscmp(argv[i],L"--smc") == 0) smc = true;
  }
  wchar_t path[MAX_PATH]{};
  DWORD n = GetModuleFileNameW(nullptr, path, MAX_PATH);
  if (n && n < MAX_PATH) {
    wchar_t* slash = std::wcsrchr(path, L'\\');
    if (slash) {
      const size_t remaining = MAX_PATH - static_cast<size_t>(slash + 1 - path);
      const wchar_t* name = smc ? L"doge-callret-smc-report.txt" : L"doge-callret-report.txt";
      if (wcsncpy_s(slash+1, remaining, name, _TRUNCATE) == 0)
        (void)_wfopen_s(&report, path, L"w");
    }
  }
  const u64 seed = anti_fold;
  line("direct_recursion", direct(21, seed), direct_ref(21, 7));
  line("indirect_recursion", tail_dispatch(0, 19, seed), indirect_ref(0, 19, 7));
  u64 warm{};
  for (unsigned i=0; i<4000; ++i)
    warm += tail_dispatch(i&1U, 7+i%5, i) + direct(6,i);
  u64 warm_ref{};
  for (unsigned i=0; i<4000; ++i)
    warm_ref += indirect_ref(i&1U,7+i%5,i) + direct_ref(6,i);
  line("warm_link_tail_call", warm, warm_ref);
  line("mixed_gpr_fp_stack_abi", abi_caller(seed), abi_ref(7));
  line("seh_unwind", seh_probe(), direct_ref(5,9));
  line("cpp_exception_unwind", cpp_probe(), 42+45+direct_ref(6,3));
  line("setjmp_longjmp", jump_probe(), 23+direct_ref(4,8));
  // WinAPI callbacks must return across the native boundary, then call guest code again.
  line("win32_resource_callbacks", callback_probe(), abi_ref(101)+abi_ref(102));
  line("multithread_win32_callbacks", thread_probe(), threads_ref());
  if (smc) line("optional_smc_rw_rx",smc_guarded(),(0x1234ULL<<32)|0x5678ULL);
  const char* final = failures ? "FAIL" : "PASS";
  std::printf("DOGE_CALLRET_PROBE_V1 %s failures=%u digest=%016llx\n",
      final, failures, static_cast<unsigned long long>(digest));
  if (report) {
    std::fprintf(report,"DOGE_CALLRET_PROBE_V1 %s failures=%u digest=%016llx\n",
      final, failures, static_cast<unsigned long long>(digest));
    std::fclose(report);
  }
  if (!ci) {
    char text[180]{};
    std::snprintf(text,sizeof(text),"DOGE CALLRET PROBE V1: %s\nFailures: %u\nDigest: %016llx\nReport written next to the EXE if permitted.\nKeep FEX logs for the switch state.",final,failures,static_cast<unsigned long long>(digest));
    MessageBoxA(nullptr,text,"Doge CallRet correctness probe",MB_OK|(failures?MB_ICONERROR:MB_ICONINFORMATION));
  }
  return failures ? 1 : 0;
}
