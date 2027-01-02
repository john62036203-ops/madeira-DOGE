#include <stddef.h>
#include <stdint.h>
/* Research candidate only: exact-range overlap-safe copy, no calls to CRT. */
typedef unsigned char doge_vec16 __attribute__((vector_size(16), aligned(1), may_alias));
static inline void doge_copy128(unsigned char *d,const unsigned char *s) {
    const doge_vec16 *v=(const doge_vec16 *)s;
    doge_vec16 a=v[0],b=v[1],c=v[2],e=v[3],f=v[4],g=v[5],h=v[6],i=v[7];
    doge_vec16 *o=(doge_vec16 *)d;
    o[0]=a; o[1]=b; o[2]=c; o[3]=e; o[4]=f; o[5]=g; o[6]=h; o[7]=i;
}
__attribute__((noinline)) void *doge_memmove(void *dst,const void *src,size_t n) {
    unsigned char *d=dst;
    const unsigned char *s=src;
    if (!n || d==s) return dst;
    if ((uintptr_t)d-(uintptr_t)s>=n) {
        while(n>=128) { doge_copy128(d,s); d+=128;s+=128;n-=128; }
        while(n>=16) { doge_vec16 x=*(const doge_vec16*)s; *(doge_vec16*)d=x;d+=16;s+=16;n-=16; }
        while(n--) *d++=*s++;
    } else {
        d+=n;s+=n;
        while(n>=128) { d-=128;s-=128;doge_copy128(d,s);n-=128; }
        while(n>=16) { d-=16;s-=16;doge_vec16 x=*(const doge_vec16*)s;*(doge_vec16*)d=x;n-=16; }
        while(n--) *--d=*--s;
    }
    return dst;
}
