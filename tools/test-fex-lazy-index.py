#!/usr/bin/env python3
"""Compile exact patched reader methods against a bounded in-memory PRead."""
from pathlib import Path
import os, subprocess, tempfile, sys

root=Path(sys.argv[1])
core=root/"FEXCore/Source/Interface/Core/DiskCache.cpp"
c=core.read_text()
h=core.with_suffix(".h").read_text()
record=c[c.index("  namespace MesaFOZ {"):c.index("  static FileMapperFunc")]
types=h[h.index("  namespace MesaFOZ {"):h.index("  // packed struct for types 0")]
reader=c[c.index("  void IndexedDB::PopulateIndex("):c.index("  bool IndexedDB::ReadCacheBlob(")]
prefix=r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <cstdio>
#include <map>
#include <list>
#include <memory>
#include <optional>
#include <span>
#include <unordered_map>
#include <vector>
#include <sys/types.h>
#define XXH_INLINE_ALL
#include "xxhash.h"
namespace fextl {
  using std::vector; using std::unique_ptr; using std::shared_ptr;
  using std::multimap; using std::list; using std::make_unique;
}
namespace LogMan::Msg {template<class... T> void IFmt(const char*, T...) {}}
'''
wrapper=r'''
using Index=std::unordered_map<uint64_t, IndexCacheHead>;
static constexpr uint32_t LOOKUP_KEY_MAX_BUCKET_DEPTH=500;
struct File {
  std::vector<uint8_t> Data;
  ssize_t Size() const {return Data.size();}
  bool ReadBlob(uint64_t off,std::span<uint8_t> out){
    if(off>Data.size()||out.size()>Data.size()-off)return false;
    if(out.size())memcpy(out.data(),Data.data()+off,out.size());return true;
  }
  bool ReadAll(std::vector<uint8_t>& out) {
    if(Data.size()<FOZ_REF_MAGIC_SIZE)return false;
    out.assign(Data.begin()+FOZ_REF_MAGIC_SIZE,Data.end());return true;
  }
};
struct IndexedDB{
  struct ListedEntry {uint64_t LookupKey,Offset;auto operator<=>(const ListedEntry&)const=default;};
  bool ReadIndex(uint64_t Offset,std::span<uint8_t> Out);
  void PopulateIndex(Index& CacheIndex,bool& FoundMetadata);
  void ListEntries(bool& FoundMetadata);
  void LoadEntries(Index& CacheIndex,uint64_t LookupKey);
  File CacheFOZ,IndexFOZ;
  uint64_t IndexFileSize=0;
  std::vector<ListedEntry> Listed;
};
'''
main=r'''
static std::vector<uint8_t> make_record(uint64_t k,bool metadata=false) {
  IndexRecord r{};
  uint32_t ext[]={0,8,16,8,32,8,48,8};
  if(metadata){memset(r.Key.bytes,0xff,40);r.Common.hash=~0ULL;}
  else{
    char key[33];snprintf(key,sizeof key,"%016llx%016llx",(unsigned long long)k,(unsigned long long)(k+1));
    memcpy(r.Key.bytes,key,32);r.Common.hash=k;
    r.Extra.GuestSize=128;r.Extra.GuestHash.low64=k;r.Extra.GuestHash.high64=k+1;
    r.Extra.GuestExtentsCount=sizeof ext/4;r.Extra.GuestFootprint=XXH3_64bits(ext,sizeof ext);
  }
  r.Common.cache_db_file_offset=128;r.Common.size=512;
  r.Header.format=MesaFOZ::FOSSILIZE_COMPRESSION_NONE;
  r.Header.payload_size=sizeof(r.Common)+sizeof(r.Extra)+r.ExtentsSize();
  r.Header.uncompressed_size=r.Header.payload_size;
  std::vector<uint8_t> b(sizeof(r)+r.ExtentsSize());
  memcpy(b.data(),&r,sizeof r);if(!metadata)memcpy(b.data()+sizeof r, ext,sizeof ext);
  return b;
}
static void append(IndexedDB&db,const std::vector<uint8_t>&b,size_t n){
  assert(n<=b.size());db.IndexFOZ.Data.insert(db.IndexFOZ.Data.end(),b.begin(),b.begin()+n);
}
static IndexedDB fresh(){
  IndexedDB db;db.CacheFOZ.Data.resize(2048);
  db.IndexFOZ.Data.assign(FOZ_REF_MAGIC_SIZE,0);
  auto meta=make_record(0,true);append(db,meta,meta.size());return db;
}
int main(int argc,char**argv){
  assert(argc==2);assert(MadeiraLazyIndexEnabled()==(argv[1][0]=='1'));
  const auto a=make_record(1),b=make_record(2),bad=make_record(999);
  unsigned cases=0;
  for(size_t n=0;n<bad.size();n++){
    auto db=fresh();append(db,a,a.size());append(db,bad,n);append(db,b,b.size());
    bool meta=false;db.IndexFileSize=db.IndexFOZ.Size();db.ListEntries(meta);
    assert(meta && db.Listed.size()==2);
    Index ix;db.LoadEntries(ix,1);db.LoadEntries(ix,2);db.LoadEntries(ix,999);
    assert(ix.size()==2 && ix.at(1).MainEntry.GuestHash.low64==1 && ix.at(2).MainEntry.GuestHash.low64==2);
    cases++;
  }
  auto db=fresh();
  constexpr unsigned count=100000;
  for(unsigned k=1;k<=count;k++){auto rec=make_record(k);append(db,rec,rec.size());}
  db.IndexFileSize=db.IndexFOZ.Size();bool meta=false;db.ListEntries(meta);
  assert(meta && db.Listed.size()==count);
  Index eager;bool meta2=false;db.PopulateIndex(eager,meta2);
  assert(meta2 && eager.size()==count);
  Index lazy;for(uint64_t k: {1ULL,1783ULL,20000ULL,100000ULL})db.LoadEntries(lazy,k);
  assert(lazy.size()==4);
  for(auto &kv:lazy)assert(kv.second.MainEntry.GuestExtents==eager.at(kv.first).MainEntry.GuestExtents);
  auto oldSize=db.IndexFOZ.Data.size();db.IndexFOZ.Data.resize(oldSize-1);
  Index truncated;db.LoadEntries(truncated,count);assert(truncated.empty());
  printf("FOZ lazy index: %u torn prefixes PASS; %u entries, %zu bytes compact vector; eager heads %zu bytes minimum (excluding map nodes and extent allocation); 4 lazy loaded\n",cases,count,db.Listed.capacity()*sizeof(IndexedDB::ListedEntry),eager.size()*sizeof(IndexCacheHead));
}
'''
source=prefix+types+record+wrapper+reader+main
with tempfile.TemporaryDirectory() as d:
    p=Path(d);(p/"reader.cpp").write_text(source)
    subprocess.run([os.environ.get("CXX","c++"),"-std=c++20","-O1","-g","-fsanitize=address,undefined",
                    "-fno-omit-frame-pointer","-I"+str((root/"External/xxhash").resolve()),str(p/"reader.cpp"),"-o",str(p/"reader")],check=True)
    for val in ("0","1","invalid"):
        env=dict(os.environ,MADEIRA_FEX_LAZY_INDEX=val)
        subprocess.run([str(p/"reader"),"1" if val=="1" else "0"],env=env,check=True)
print("PASS: actual patched reader, valid/eager parity, truncation recovery, safe lazy load and default-off selection")
