#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <stddef.h>
#include <sys/mman.h>
#include <unistd.h>
extern void *doge_memmove(void*,const void*,size_t);
extern void *baseline(void*,const void*,size_t);
static uint32_t rng=123456789;
static uint32_t next(void){rng^=rng<<13;rng^=rng>>17;rng^=rng<<5;return rng;}
static double seconds(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static unsigned char a[8192],b[8192];
static int check(size_t d,size_t s,size_t n) {
  for(size_t k=0;k<sizeof(a);k++)a[k]=b[k]=(unsigned char)(k*31+next());
  memmove(a+d,a+s,n);
  if(doge_memmove(b+d,b+s,n)!=b+d||memcmp(a,b,sizeof(a))) {
    fprintf(stderr,"FAIL d=%zu s=%zu n=%zu\n",d,s,n);return 1;
  } return 0;
}
static int guarded(void) {
  long p=sysconf(_SC_PAGESIZE); size_t z=(size_t)p;
  unsigned char *s=mmap(0,3*z,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
  unsigned char *d=mmap(0,3*z,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
  if(s==MAP_FAILED||d==MAP_FAILED)return 1;
  if(mprotect(s+z,z,PROT_READ|PROT_WRITE)||mprotect(d+z,z,PROT_READ|PROT_WRITE))return 1;
  memset(s+z,0x53,z);
  for(size_t n=0;n<=z;n++) {
    if(doge_memmove(d+2*z-n,s+2*z-n,n)!=d+2*z-n)return 1;
    if(memcmp(d+2*z-n,s+2*z-n,n))return 1;
    if(doge_memmove(d+z,s+z,n)!=d+z||memcmp(d+z,s+z,n))return 1;
  }
  munmap(s,z*3);munmap(d,z*3);return 0;
}
typedef void *(*copyfn)(void*,const void*,size_t);
static double bench(copyfn f, unsigned char *d,unsigned char *s,size_t n,size_t it) {
  double t=seconds();
  for(size_t k=0;k<it;k++) f(d,s,n);
  double elapsed=seconds()-t;
  volatile unsigned char verify=d[n/2]; (void)verify;
  return n*(double)it/elapsed/1e9;
}
int main(void){
  unsigned long tests=0;
  for(size_t n=0;n<=260;n++)for(size_t k=0;k<64;k++){
    size_t s=256+k,d=256+(next()%128);
    if(check(d,s,n)||check(s,d,n)||check(1024+k,256+k,n))return 1;
    tests+=3;
  }
  for(int i=0;i<3200;i++){
    size_t n=next()%4097,s=next()%(8193-n),d=next()%(8193-n);
    if(check(d,s,n))return 1;tests++;
  }
  if(guarded())return 1;
  printf("PASS %lu overlap/align/length cases and guard page edges\n",tests);
  size_t cap=32u<<20;
  unsigned char *s=aligned_alloc(64,cap+64),*d=aligned_alloc(64,cap+64);
  if(!s||!d)return 1;
  memset(s,0xa7,cap+64);memset(d,0,cap+64);
  for(size_t n=65536;n<=cap;n*=8)for(int off=0;off<2;off++){
    size_t it=(256u<<20)/n;
    double br[5],cr[5];
    for(int k=0;k<5;k++){
      if(k&1){cr[k]=bench(doge_memmove,d,s+off,n,it);br[k]=bench(baseline,d,s+off,n,it);}
      else {br[k]=bench(baseline,d,s+off,n,it);cr[k]=bench(doge_memmove,d,s+off,n,it);}
    }
    for(int i=0;i<5;i++)for(int j=i+1;j<5;j++){if(br[j]<br[i]){double t=br[i];br[i]=br[j];br[j]=t;}if(cr[j]<cr[i]){double t=cr[i];cr[i]=cr[j];cr[j]=t;}}
    printf("size=%zu src-offset=%d baseline=%.2f GB/s candidate=%.2f GB/s ratio=%.3f\n",n,off,br[2],cr[2],cr[2]/br[2]);
  }
  free(s);free(d);return 0;
}
