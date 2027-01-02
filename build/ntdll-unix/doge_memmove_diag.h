#ifndef DOGE_MEMMOVE_DIAG_H
#define DOGE_MEMMOVE_DIAG_H
#include <stdint.h>
/* Recognize only the exact pinned ARM64EC Wine UCRT forward vector loop.
 * No guest pointer dereference is needed by the decoder. Register units:
 * x11 = number of complete eight-byte words; x12 = vector word count
 * rounded down to a multiple of four; x16 = remaining vector words.
 * x2 = scalar bytes after vector loop; store at +12 is not yet executed.
 */
#define DOGE_COPY_LOOP_RVA UINT64_C(0x62b5c)
static const uint32_t doge_copy_loop_code[6] = {
    0xad7f85e0u,0xf1001210u,0x910081efu,0xad3f8500u,0x91008108u,0x54ffff61u
};
struct doge_copy_sample { uint64_t bytes, left, tail; };
static inline int doge_copy_decode(uint64_t rva,const uint32_t words[6],
    uint64_t x11,uint64_t x12,uint64_t x16,uint64_t x2,struct doge_copy_sample *out)
{
    if (!out || !words || rva < DOGE_COPY_LOOP_RVA || rva > DOGE_COPY_LOOP_RVA+20 ||
        ((rva-DOGE_COPY_LOOP_RVA)&3)) return 0;
    for(unsigned i=0;i<6;i++) if(words[i]!=doge_copy_loop_code[i]) return 0;
    if(!x12 || (x12&3) || x12>UINT64_MAX/8 || x11<x12 || x11-x12>3 ||
       (x16&3) || x16>x12 || x2>=32 || x2/8 != x11-x12) return 0;
    /* subs already ran at +8 and +12, but the current vector store is pending. */
    uint64_t pending=x16;
    if(rva==DOGE_COPY_LOOP_RVA+8 || rva==DOGE_COPY_LOOP_RVA+12) {
        if(x16>x12-4) return 0;
        pending+=4;
    }
    if((rva==DOGE_COPY_LOOP_RVA || rva==DOGE_COPY_LOOP_RVA+4) && !pending) return 0;
    uint64_t total=x12*8;
    if(total>UINT64_MAX-x2) return 0;
    out->bytes=total+x2; out->left=pending*8+x2; out->tail=x2;
    return 1;
}
#endif
