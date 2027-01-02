#include "../../../build/ntdll-unix/doge_memmove_diag.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void) {
  unsigned count=0;
  for(uint64_t total=32; total<=1048576; total*=2)for(unsigned tail=0;tail<32;tail++){
    uint64_t blockwords=total/8, words=blockwords+tail/8;
    const uint64_t remaining[]={blockwords,4};
    for(unsigned i=0;i<2;i++) {
      uint64_t n=remaining[i]; struct doge_copy_sample s;
      for(unsigned pc=0;pc<6;pc++){
        uint64_t raw=pc>=2?n-4:n, expected=pc>=4?n-4:n;
        assert(doge_copy_decode(DOGE_COPY_LOOP_RVA+pc*4,doge_copy_loop_code,words,blockwords,raw,tail,&s));
        assert(s.bytes==total+tail&&s.left==expected*8+tail&&s.tail==tail);
        count++;
      }
    }
  }
  struct doge_copy_sample s; uint32_t bad[6]; memcpy(bad,doge_copy_loop_code,sizeof(bad));
  bad[3]^=1;
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA,bad,8,8,8,0,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA+24,doge_copy_loop_code,8,8,8,0,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA+1,doge_copy_loop_code,8,8,8,0,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA+12,doge_copy_loop_code,8,8,8,0,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA,doge_copy_loop_code,8,8,0,0,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA,doge_copy_loop_code,8,8,8,8,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA,doge_copy_loop_code,UINT64_MAX,UINT64_MAX,4,0,&s));
  assert(!doge_copy_decode(DOGE_COPY_LOOP_RVA,doge_copy_loop_code,8,0,0,0,&s));
  printf("PASS %u register/PC phase samples + 8 rejecting malformed cases\n",count);
}
