/* Self-owned, deterministic CPU-only FEX validation fixture.
 * No game files, native-code cache export/import, or special permissions. */
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#endif
#if defined(_MSC_VER)
#define NOINLINE __declspec(noinline)
#else
#define NOINLINE __attribute__((noinline))
#endif
#define COUNT 128u
#define REPS 256u
#define SEED UINT32_C(0x19dfc711)
#define F(N) static NOINLINE uint32_t block_##N(uint32_t x) { \
    for (unsigned k = 0; k < 16u; ++k) { \
        x += UINT32_C(0x9e3779b9) ^ (uint32_t)(N); \
        x = (x << 7) | (x >> 25); \
        if (x & 1u) x ^= (uint32_t)(N) * 131u + k; \
        else x += (uint32_t)(N) * 17u + k; \
    } return x; }
F(0)
F(1)
F(2)
F(3)
F(4)
F(5)
F(6)
F(7)
F(8)
F(9)
F(10)
F(11)
F(12)
F(13)
F(14)
F(15)
F(16)
F(17)
F(18)
F(19)
F(20)
F(21)
F(22)
F(23)
F(24)
F(25)
F(26)
F(27)
F(28)
F(29)
F(30)
F(31)
F(32)
F(33)
F(34)
F(35)
F(36)
F(37)
F(38)
F(39)
F(40)
F(41)
F(42)
F(43)
F(44)
F(45)
F(46)
F(47)
F(48)
F(49)
F(50)
F(51)
F(52)
F(53)
F(54)
F(55)
F(56)
F(57)
F(58)
F(59)
F(60)
F(61)
F(62)
F(63)
F(64)
F(65)
F(66)
F(67)
F(68)
F(69)
F(70)
F(71)
F(72)
F(73)
F(74)
F(75)
F(76)
F(77)
F(78)
F(79)
F(80)
F(81)
F(82)
F(83)
F(84)
F(85)
F(86)
F(87)
F(88)
F(89)
F(90)
F(91)
F(92)
F(93)
F(94)
F(95)
F(96)
F(97)
F(98)
F(99)
F(100)
F(101)
F(102)
F(103)
F(104)
F(105)
F(106)
F(107)
F(108)
F(109)
F(110)
F(111)
F(112)
F(113)
F(114)
F(115)
F(116)
F(117)
F(118)
F(119)
F(120)
F(121)
F(122)
F(123)
F(124)
F(125)
F(126)
F(127)
#undef F
typedef uint32_t (*Block)(uint32_t);
static Block volatile blocks[COUNT] = {
block_0,
block_1,
block_2,
block_3,
block_4,
block_5,
block_6,
block_7,
block_8,
block_9,
block_10,
block_11,
block_12,
block_13,
block_14,
block_15,
block_16,
block_17,
block_18,
block_19,
block_20,
block_21,
block_22,
block_23,
block_24,
block_25,
block_26,
block_27,
block_28,
block_29,
block_30,
block_31,
block_32,
block_33,
block_34,
block_35,
block_36,
block_37,
block_38,
block_39,
block_40,
block_41,
block_42,
block_43,
block_44,
block_45,
block_46,
block_47,
block_48,
block_49,
block_50,
block_51,
block_52,
block_53,
block_54,
block_55,
block_56,
block_57,
block_58,
block_59,
block_60,
block_61,
block_62,
block_63,
block_64,
block_65,
block_66,
block_67,
block_68,
block_69,
block_70,
block_71,
block_72,
block_73,
block_74,
block_75,
block_76,
block_77,
block_78,
block_79,
block_80,
block_81,
block_82,
block_83,
block_84,
block_85,
block_86,
block_87,
block_88,
block_89,
block_90,
block_91,
block_92,
block_93,
block_94,
block_95,
block_96,
block_97,
block_98,
block_99,
block_100,
block_101,
block_102,
block_103,
block_104,
block_105,
block_106,
block_107,
block_108,
block_109,
block_110,
block_111,
block_112,
block_113,
block_114,
block_115,
block_116,
block_117,
block_118,
block_119,
block_120,
block_121,
block_122,
block_123,
block_124,
block_125,
block_126,
block_127
};
static uint32_t run(unsigned n) {
    uint32_t x=SEED;
    for (unsigned r=0;r<n;++r)
        for (unsigned i=0;i<COUNT;++i) x=blocks[i](x);
    return x;
}
static double seconds(void) {
#ifdef _WIN32
    LARGE_INTEGER t, freq;
    if (!QueryPerformanceFrequency(&freq) || !QueryPerformanceCounter(&t) || freq.QuadPart<=0) exit(2);
    return (double)t.QuadPart / (double)freq.QuadPart;
#else
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC,&ts)) exit(2);
    return (double)ts.tv_sec + (double)ts.tv_nsec*1e-9;
#endif
}
static uint32_t timed(unsigned rounds, double *ms) {
    const double start=seconds();
    const uint32_t ret=run(rounds);
    *ms=(seconds()-start)*1000.0;
    return ret;
}
int main(int argc, char **argv) {
#ifndef _WIN32
    (void)argc; (void)argv;
#endif
    double cold_ms, hot1_ms, hot2_ms;
    const uint32_t cold=timed(1u,&cold_ms);
    const uint32_t hot1=timed(REPS,&hot1_ms);
    const uint32_t hot2=timed(REPS,&hot2_ms);
    const int ok=cold==EXPECTED_COLD && hot1==EXPECTED_HOT && hot2==EXPECTED_HOT
        && cold_ms>=0.0 && hot1_ms>=0.0 && hot2_ms>=0.0;
    char result[512];
    const int n=snprintf(result,sizeof(result),
        "DOGE CPU probe v1: %s\n"
        "first_128_ms=%.3f checksum=%08" PRIx32 "\n"
        "warm_32768_ms=%.3f checksum=%08" PRIx32 "\n"
        "warm_32768_repeat_ms=%.3f checksum=%08" PRIx32 "\n",
        ok?"PASS":"FAIL",cold_ms,cold,hot1_ms,hot1,hot2_ms,hot2);
    if (n<0 || (size_t)n>=sizeof(result)) return 3;
    fputs(result,stdout);
#ifdef _WIN32
    char path[MAX_PATH];
    DWORD len=GetModuleFileNameA(NULL,path,MAX_PATH);
    if (len>0 && len<MAX_PATH) {
        while (len>0 && path[len-1]!='\\' && path[len-1]!='/') --len;
        const char name[]="doge-cpu-probe-result.txt";
        if (len+sizeof(name)<=MAX_PATH) {
            for (size_t i=0;i<sizeof(name);++i) path[len+i]=name[i];
            FILE *out=fopen(path,"wb");
            if(out) { fputs(result,out); fclose(out); }
        }
    }
    if (!(argc==2 && strcmp(argv[1],"--no-dialog")==0))
        MessageBoxA(NULL,result,"Doge CPU probe",ok?MB_OK:MB_OK|MB_ICONERROR);
#endif
    return ok?0:1;
}
