#include "fex-aot-profile.h"
#include <cassert>
#include <iostream>
#include <limits>
using namespace DogeAotProfile;
struct Range {uint64_t Base,Size; bool Writable;};
int main(){
  std::array<uint8_t,128> code{};
  for(size_t i=0;i<code.size();++i)code[i]=uint8_t(i);
  auto a=Make(12,0x1200,code),b=Make(12,0x2300,code),c=Make(13,0x1200,code);
  assert(Valid(a)&&Matches(a,code)); assert(!Valid(Make(0,0,code)));
  assert(!Valid(Make(1,0xffffffffULL,code)));
  auto bad=a; bad[29]=1; assert(!Valid(bad));
  auto changed=code; changed[77]^=1; assert(!Matches(a,changed));
  assert(!Matches(a,{code.data(),code.size()-1}));
  assert(Resolve(a,12,0x100000,0x101000,0x110000)==0x101200);
  assert(Resolve(a,12,0x500000,0x501000,0x510000)==0x501200);
  assert(!Resolve(a,13,0x100000,0x101000,0x110000));
  assert(!Resolve(a,12,0x100000,0x101201,0x110000));
  assert(!Resolve(a,12,0x100000,0x101000,0x10127f));
  assert(!Resolve(a,12,UINT64_MAX-16,0,UINT64_MAX));
  assert(Covered(Range{0x1000,0x1000,false},0x1100,128));
  assert(!Covered(Range{0x1000,0x1000,true},0x1100,128));
  assert(!Covered(Range{UINT64_MAX-10,100,false},UINT64_MAX-5,1));
  assert(!Covered(Range{0x1000,0x1000,false},0x1fff,2));
  assert(IsMain("C:\\games\\SEKIRO.EXE","sekiro.exe")); assert(!IsMain("mysekiro.exe","sekiro.exe"));
  assert(!IsMain("D3D12.dll","D3D12.dll")); assert(!IsMain("",""));
  assert(ExtentsFit(std::array<uint32_t,4>{0,16,32,64},128));
  assert(!ExtentsFit(std::array<uint32_t,2>{0,129},128));
  assert(!ExtentsFit(std::array<uint32_t,2>{UINT32_MAX,1},128));
  assert(!ExtentsFit(std::array<uint32_t,2>{0,0},128));
  assert(!ExtentsFit(std::array<uint32_t,3>{0,16,32},128));
  assert(!ExtentsFit(std::array<uint32_t,0>{},128));
  std::array<uint8_t,64> host{}; host[0]=48;
  assert(EntryFits(host,4)&&EntryFits(host,44));
  assert(!EntryFits(host,0)&&!EntryFits(host,46)&&!EntryFits(host,48));
  host[0]=65; assert(!EntryFits(host,4)); host[0]=3; assert(!EntryFits(host,4));
  Table t; assert(t.Add(a)); assert(!t.Add(a)); assert(t.Add(b)); assert(t.Add(c)); assert(!t.Add(bad));
  std::array<uint8_t,4*RecordBytes> raw{};
  for(size_t j=0;j<RecordBytes;++j){raw[j]=a[j];raw[RecordBytes+j]=bad[j];raw[2*RecordBytes+j]=b[j];raw[3*RecordBytes+j]=c[j];}
  for(size_t prefix=0;prefix<raw.size();++prefix){
    t.Parse({raw.data(),prefix});
    assert(t.count==size_t(prefix>=RecordBytes)+size_t(prefix>=3*RecordBytes));
  }
  t.Parse(raw); assert(t.count==3);
  std::array<uint8_t,MaxRecords*RecordBytes+1> large{};t.Parse(large);assert(t.count==0);
  for(size_t i=0;i<MaxRecords;++i) assert(t.Add(Make(42,i*256,code)));
  assert(!t.Add(Make(42,0xffff0,code)));
  assert(t.count==MaxRecords);
  Budget budget; assert(!budget.Consume(1)); assert(!budget.Consume(MaxWarmHostBytes+16));
  assert(budget.Consume(MaxWarmHostBytes-16));assert(budget.Consume(16));assert(!budget.Consume(16));
  budget={};for(unsigned i=0;i<MaxWarmBlocks;++i)assert(budget.Consume(16));assert(!budget.Fits(16));
  std::cout<<"PASS: bounded AOT profile records, ASLR, module isolation, immutable range, SHA, torn tails, extent and entry bounds, and memory budget\n";
}
