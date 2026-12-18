#!/usr/bin/env python3
"""MADEIRA_D3D11_GETDATA_PARK: a tight run of unfinished D3D11 GetData polls waits briefly instead of spinning.

From willfaust/Madeira PR #680 (Muhammad Mugni Hadi, build/dxmt-patches/0003-d3d11-getdata-bounded-park.patch; there it
is on unless set to 0). A game that waits for the GPU with `while (GetData(query) == S_FALSE) {}` burns a whole core,
and every such poll without D3D11_ASYNC_GETDATA_DONOTFLUSH flushes whatever the context has recorded since, splitting
the frame into more Metal command buffers. With the switch on, event, timestamp and occlusion queries remember the
chunk their End() went into. After 16 unfinished polls less than 250 us apart, GetData flushes only when that chunk is
not submitted yet and then waits up to 250 us (CommandQueue::WaitCPUFenceBounded, which yields the core) before it
answers; the later flush at the end of GetData is likewise skipped when the query's chunk is already submitted.

env.MADEIRA_D3D11_GETDATA_PARK = 1 (any non-empty value other than 0, read once): on. Unset or 0: GetData polls and
flushes exactly as before; the queries only store one extra chunk number. Logged once as [d3d11-getdata-park].

Applied by tools/build-d3d11-dll.sh to its copy of the sources (argument: that d3d11 directory). Source-built d3d11
only (env.MADEIRA_D3D11_SRC = 1). All or nothing; idempotent; fails by name if a hunk's old text is not found exactly
once.
"""
import pathlib
import sys

DIR = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "dxmt/src/d3d11")
MARKER = "madeira-doge: getdata park"

# Unified diff against dxmt db546ee's src/d3d11 (file names only). A hunk's old side (context and '-' lines) must
# occur exactly once in the file as it stands when the hunk is reached.
DIFF = r"""+++ d3d11_context_imm.cpp
@@ -8,1 +8,4 @@
 #include "dxmt_staging.hpp"
+#include "util_env.hpp"
+#include <chrono>
+#include <string>
@@ -14,6 +17,28 @@
   bool has_dirty_op_since_last_event = false;
 };
 
+/* madeira-doge: getdata park (tools/patch-dxmt-getdata-park.py; willfaust/Madeira PR #680, there on by default) */
+static bool
+d3d11GetDataParkEnabled() {
+  static const bool enabled = [] {
+    const std::string v = env::getEnvVar("MADEIRA_D3D11_GETDATA_PARK");
+    const bool on = !v.empty() && v != "0";
+    if (on)
+      ERR("[d3d11-getdata-park] MADEIRA_D3D11_GETDATA_PARK=", v,
+          " (a tight run of unfinished GetData polls waits up to 250 us for the GPU instead of spinning)");
+    return on;
+  }();
+  return enabled;
+}
+
+static uint64_t
+d3d11SteadyNowNs() {
+  return static_cast<uint64_t>(
+      std::chrono::duration_cast<std::chrono::nanoseconds>(
+          std::chrono::steady_clock::now().time_since_epoch())
+          .count());
+}
+
 
 template<typename Object> Rc<Object> forward_rc(Rc<Object>& obj) {
   return std::move(obj);
@@ -388,7 +413,9 @@
     case D3D11_QUERY_EVENT: {
       if (ctx_state.has_dirty_op_since_last_event) {
         auto event_id = cmd_queue.GetNextEventSeqId();
-        static_cast<MTLD3D11EventQuery *>(pAsync)->Issue(event_id);
+        auto chunk_seq = cmd_queue.CurrentSeqId();
+        last_event_chunk_seq_ = chunk_seq;
+        static_cast<MTLD3D11EventQuery *>(pAsync)->Issue(event_id, chunk_seq);
         InvalidateCurrentPass(true);
         EmitOP([event_id](ArgumentEncodingContext &enc) mutable {
           enc.signalEvent(event_id);
@@ -396,14 +423,15 @@
         promote_flush = true;
         ctx_state.has_dirty_op_since_last_event = false;
       } else {
-        static_cast<MTLD3D11EventQuery *>(pAsync)->Issue(cmd_queue.GetCurrentEventSeqId());
+        static_cast<MTLD3D11EventQuery *>(pAsync)->Issue(
+            cmd_queue.GetCurrentEventSeqId(), last_event_chunk_seq_);
       }
       break;
     }
     case D3D11_QUERY_OCCLUSION:
     case D3D11_QUERY_OCCLUSION_PREDICATE: {
       auto query = static_cast<IMTLD3DOcclusionQuery *>(pAsync);
-      if (query->End())
+      if (query->End(cmd_queue.CurrentSeqId()))
         EmitST([qeury_ = query->__query()](ArgumentEncodingContext &enc) mutable {
           enc.endVisibilityResultQuery(std::move(qeury_));
         });
@@ -431,6 +459,8 @@
       return E_INVALIDARG;
 
     HRESULT hr = S_FALSE;
+    MTLD3D11EventQuery *event_query = nullptr;
+    uint64_t query_target_seq = 0;
 
     D3D11_QUERY_DESC desc;
     ((ID3D11Query *)pAsync)->GetDesc(&desc);
@@ -438,7 +468,9 @@
     case D3D11_QUERY_EVENT:
     case D3D11_QUERY_TIMESTAMP:
     case D3D11_QUERY_TIMESTAMP_DISJOINT: {
-      switch (static_cast<MTLD3D11EventQuery *>(pAsync)->CheckEventState(cmd_queue.SignaledEventSeqId())) {
+      event_query = static_cast<MTLD3D11EventQuery *>(pAsync);
+      query_target_seq = event_query->TargetChunkSeqId();
+      switch (event_query->CheckEventState(cmd_queue.SignaledEventSeqId())) {
       case EventState::Pending:
         break;
       case EventState::Stall:
@@ -455,6 +487,32 @@
     default:
       break;
     }
+
+    if (hr == S_FALSE && event_query && d3d11GetDataParkEnabled()) {
+      uint32_t burst = event_query->RecordPendingPoll(d3d11SteadyNowNs());
+      uint64_t target_seq = query_target_seq;
+      if (burst > kEventPollsBeforePark && target_seq != 0) {
+        // After a tight burst of consecutive S_FALSE polls, flush if needed
+        // (preserving DONOTFLUSH on early polls and spaced async checks) and
+        // cooperatively park without holding the immediate context lock.
+        if (target_seq >= cmd_queue.CurrentSeqId()) {
+          cmd_queue.CurrentFrameStatistics().event_stall++;
+          Flush();
+        }
+        GetDataFlags |= D3D11_ASYNC_GETDATA_DONOTFLUSH;
+        bool parked_and_signaled = false;
+        if (cmd_queue.WaitCPUFenceBounded(target_seq, kEventPollParkNanos)) {
+          if (event_query->CheckEventState(cmd_queue.SignaledEventSeqId()) == EventState::Signaled) {
+            hr = S_OK;
+            parked_and_signaled = true;
+          }
+        }
+        if (!parked_and_signaled) {
+          event_query->NoteParkReturn(d3d11SteadyNowNs());
+        }
+      }
+    }
+
     switch (desc.Query) {
     case D3D11_QUERY_EVENT: {
       if (pData)
@@ -464,13 +522,53 @@
     case D3D11_QUERY_OCCLUSION: {
       uint64_t null_data;
       uint64_t *data_ptr = pData ? (uint64_t *)pData : &null_data;
-      hr = ((IMTLD3DOcclusionQuery *)pAsync)->GetData(data_ptr);
+      auto occlusion_query = static_cast<IMTLD3DOcclusionQuery *>(pAsync);
+      hr = occlusion_query->GetData(data_ptr);
+      if (hr == S_FALSE) {
+        query_target_seq = occlusion_query->TargetChunkSeqId();
+        if (d3d11GetDataParkEnabled()) {
+          uint32_t burst = occlusion_query->RecordPendingPoll(d3d11SteadyNowNs());
+          if (burst > kEventPollsBeforePark && query_target_seq != 0) {
+            if (query_target_seq >= cmd_queue.CurrentSeqId()) {
+              cmd_queue.CurrentFrameStatistics().event_stall++;
+              Flush();
+            }
+            GetDataFlags |= D3D11_ASYNC_GETDATA_DONOTFLUSH;
+            if (cmd_queue.WaitCPUFenceBounded(query_target_seq, kEventPollParkNanos)) {
+              hr = occlusion_query->GetData(data_ptr);
+            }
+            if (hr == S_FALSE) {
+              occlusion_query->NoteParkReturn(d3d11SteadyNowNs());
+            }
+          }
+        }
+      }
       break;
     }
     case D3D11_QUERY_OCCLUSION_PREDICATE: {
       BOOL null_data;
       BOOL *data_ptr = pData ? (BOOL *)pData : &null_data;
-      hr = ((IMTLD3DOcclusionQuery *)pAsync)->GetData(data_ptr);
+      auto occlusion_query = static_cast<IMTLD3DOcclusionQuery *>(pAsync);
+      hr = occlusion_query->GetData(data_ptr);
+      if (hr == S_FALSE) {
+        query_target_seq = occlusion_query->TargetChunkSeqId();
+        if (d3d11GetDataParkEnabled()) {
+          uint32_t burst = occlusion_query->RecordPendingPoll(d3d11SteadyNowNs());
+          if (burst > kEventPollsBeforePark && query_target_seq != 0) {
+            if (query_target_seq >= cmd_queue.CurrentSeqId()) {
+              cmd_queue.CurrentFrameStatistics().event_stall++;
+              Flush();
+            }
+            GetDataFlags |= D3D11_ASYNC_GETDATA_DONOTFLUSH;
+            if (cmd_queue.WaitCPUFenceBounded(query_target_seq, kEventPollParkNanos)) {
+              hr = occlusion_query->GetData(data_ptr);
+            }
+            if (hr == S_FALSE) {
+              occlusion_query->NoteParkReturn(d3d11SteadyNowNs());
+            }
+          }
+        }
+      }
       break;
     }
     case D3D11_QUERY_TIMESTAMP: {
@@ -500,7 +598,9 @@
            ? g_perf.polls_event
            : g_perf.polls_other)
           .fetch_add(1, std::memory_order_relaxed);
-    if (hr == S_FALSE && (GetDataFlags & D3D11_ASYNC_GETDATA_DONOTFLUSH) == 0) {
+    if (hr == S_FALSE && (GetDataFlags & D3D11_ASYNC_GETDATA_DONOTFLUSH) == 0 &&
+        (!d3d11GetDataParkEnabled() || query_target_seq == 0 ||
+         query_target_seq >= cmd_queue.CurrentSeqId())) {
       cmd_queue.CurrentFrameStatistics().event_stall++;
       Flush();
     }
@@ -539,7 +639,7 @@
     auto query_list = AllocateCommandData<Rc<VisibilityResultQuery>>(cmdlist->visibility_query_count);
     for (const auto &[query, index] : cmdlist->issued_visibility_query) {
       query_list[index] = new VisibilityResultQuery();
-      query->DoDeferredQuery(query_list[index]);
+      query->DoDeferredQuery(query_list[index], seq_id);
     }
 
     for (const auto &query : cmdlist->issued_event_query) {
@@ -605,6 +705,7 @@
   Commit() override {
     promote_flush = false;
     D3D11_ASSERT(cmdbuf_state == CommandBufferState::Idle);
+    last_event_chunk_seq_ = ctx_state.cmd_queue.CurrentSeqId();
     ctx_state.cmd_queue.CommitCurrentChunk();
     ctx_state.has_dirty_op_since_last_event = false;
   };
@@ -647,6 +748,7 @@
   bool ignore_map_flag_no_wait_;
   uint64_t staging_rename_budget_;
   uint64_t staging_rename_refusals_ = 0;
+  uint64_t last_event_chunk_seq_ = 0;
 };
 
 std::unique_ptr<MTLD3D11DeviceContextBase>
+++ d3d11_query.cpp
@@ -10,6 +10,9 @@
 
   Rc<VisibilityResultQuery> query = new VisibilityResultQuery();
   uint64_t accumulated_value = 0;
+  uint64_t target_chunk_seq_id = 0;
+  uint32_t poll_burst = 0;
+  uint64_t last_pending_poll_ns = 0;
 
   virtual UINT STDMETHODCALLTYPE
   GetDataSize() override {
@@ -29,6 +32,9 @@
       }
       query = new VisibilityResultQuery();
       state = QueryState::Signaled;
+      target_chunk_seq_id = 0;
+      poll_burst = 0;
+      last_pending_poll_ns = 0;
       return S_OK;
     }
     return S_FALSE;
@@ -38,12 +44,18 @@
   Begin() override {
     if (state == QueryState::Signaled) {
       state = QueryState::Building;
+      target_chunk_seq_id = 0;
+      poll_burst = 0;
+      last_pending_poll_ns = 0;
       return true;
     }
     if (state == QueryState::Issued) {
       // discard previous issued query
       state = QueryState::Building;
       query = new VisibilityResultQuery();
+      target_chunk_seq_id = 0;
+      poll_burst = 0;
+      last_pending_poll_ns = 0;
       return true;
     }
     // FIXME: it's effectively ignoring  Begin() after Begin()
@@ -51,7 +63,7 @@
   };
 
   virtual bool
-  End() override {
+  End(uint64_t chunk_seq_id = 0) override {
     if (state == QueryState::Signaled) {
       // ignore  a single End()
       accumulated_value = 0;
@@ -62,15 +74,38 @@
       return false;
     }
     state = QueryState::Issued;
+    target_chunk_seq_id = chunk_seq_id;
+    poll_burst = 0;
+    last_pending_poll_ns = 0;
     return true;
   };
 
-  virtual void DoDeferredQuery(dxmt::Rc<dxmt::VisibilityResultQuery> &deferred_query) override{
+  virtual void DoDeferredQuery(dxmt::Rc<dxmt::VisibilityResultQuery> &deferred_query, uint64_t chunk_seq_id = 0) override{
     accumulated_value = 0;
     state = QueryState::Issued;
     query = deferred_query;
+    target_chunk_seq_id = chunk_seq_id;
+    poll_burst = 0;
+    last_pending_poll_ns = 0;
   };
 
+  virtual uint64_t TargetChunkSeqId() const override {
+    return target_chunk_seq_id;
+  }
+
+  virtual uint32_t RecordPendingPoll(uint64_t now_ns) override {
+    poll_burst = last_pending_poll_ns && now_ns >= last_pending_poll_ns &&
+                         now_ns - last_pending_poll_ns <= kEventPollBurstGapNanos
+                     ? std::min(poll_burst + 1, kEventPollsBeforePark + 1)
+                     : 1;
+    last_pending_poll_ns = now_ns;
+    return poll_burst;
+  }
+
+  virtual void NoteParkReturn(uint64_t now_ns) override {
+    last_pending_poll_ns = now_ns;
+  }
+
   virtual Rc<VisibilityResultQuery> __query() override {
     return query;
   }
+++ d3d11_query.hpp
@@ -4,14 +4,19 @@
 #include "dxmt_occlusion_query.hpp"
 #include "log/log.hpp"
 #include "../d3d10/d3d10_query.hpp"
+#include <algorithm>
+#include <cstdint>
 
 DEFINE_COM_INTERFACE("a301e56d-d87e-4b69-8440-bd003e285904",
                      IMTLD3DOcclusionQuery)
     : public ID3D11Query {
   virtual HRESULT GetData(void *data) = 0;
   virtual bool Begin() = 0;
-  virtual bool End() = 0;
-  virtual void DoDeferredQuery(dxmt::Rc<dxmt::VisibilityResultQuery> &deferred_query) = 0;
+  virtual bool End(uint64_t chunk_seq_id = 0) = 0;
+  virtual void DoDeferredQuery(dxmt::Rc<dxmt::VisibilityResultQuery> &deferred_query, uint64_t chunk_seq_id = 0) = 0;
+  virtual uint64_t TargetChunkSeqId() const = 0;
+  virtual uint32_t RecordPendingPoll(uint64_t now_ns) = 0;
+  virtual void NoteParkReturn(uint64_t now_ns) = 0;
 
   virtual dxmt::Rc<dxmt::VisibilityResultQuery> __query() = 0;
 };
@@ -120,10 +125,16 @@
 };
 
 constexpr size_t kEventStallThreshold = 64;
+constexpr uint32_t kEventPollsBeforePark = 16;
+constexpr uint64_t kEventPollParkNanos = 250 * 1000;
+constexpr uint64_t kEventPollBurstGapNanos = 250 * 1000;
 
 struct MTLD3D11EventQuery : public ID3D11Query {
-  virtual void Issue(uint64_t current_seq_id) = 0;
+  virtual void Issue(uint64_t current_seq_id, uint64_t chunk_seq_id = 0) = 0;
   virtual EventState CheckEventState(uint64_t coherent_seq_id) = 0;
+  virtual uint64_t TargetChunkSeqId() const = 0;
+  virtual uint32_t RecordPendingPoll(uint64_t now_ns) = 0;
+  virtual void NoteParkReturn(uint64_t now_ns) = 0;
 };
 
 template <typename DataType>
@@ -134,10 +145,13 @@
 
   UINT STDMETHODCALLTYPE GetDataSize() override { return sizeof(DataType); };
 
-  void Issue(uint64_t current_seq_id) override {
+  void Issue(uint64_t current_seq_id, uint64_t chunk_seq_id = 0) override {
     state = QueryState::Issued;
     should_be_signaled_at = current_seq_id;
+    target_chunk_seq_id = chunk_seq_id;
     stall_counter = 0;
+    poll_burst = 0;
+    last_pending_poll_ns = 0;
   }
 
   EventState CheckEventState(uint64_t coherent_seq_id) override {
@@ -146,6 +160,8 @@
     if (should_be_signaled_at <= coherent_seq_id) {
       state = QueryState::Signaled;
       stall_counter = 0;
+      poll_burst = 0;
+      last_pending_poll_ns = 0;
       return EventState::Signaled;
     }
     if (stall_counter != ~0u) {
@@ -158,10 +174,26 @@
     return EventState::Stall;
   };
 
+  uint64_t TargetChunkSeqId() const override { return target_chunk_seq_id; }
+
+  uint32_t RecordPendingPoll(uint64_t now_ns) override {
+    poll_burst = last_pending_poll_ns && now_ns >= last_pending_poll_ns &&
+                         now_ns - last_pending_poll_ns <= kEventPollBurstGapNanos
+                     ? std::min(poll_burst + 1, kEventPollsBeforePark + 1)
+                     : 1;
+    last_pending_poll_ns = now_ns;
+    return poll_burst;
+  }
+
+  void NoteParkReturn(uint64_t now_ns) override { last_pending_poll_ns = now_ns; }
+
 private:
   QueryState state = QueryState::Undefined;
   uint32_t stall_counter = 0;
   uint64_t should_be_signaled_at = 0;
+  uint64_t target_chunk_seq_id = 0;
+  uint32_t poll_burst = 0;
+  uint64_t last_pending_poll_ns = 0;
 };
 
 HRESULT CreateOcculusionQuery(MTLD3D11Device *pDevice,
"""


def hunks(diff):
    name, old, new = None, [], []
    for line in diff.splitlines():
        if line.startswith("+++ ") or line.startswith("@@"):
            if name and (old or new):
                yield name, "\n".join(old) + "\n", "\n".join(new) + "\n"
            old, new = [], []
            if line.startswith("+++ "):
                name = line[4:].strip()
            continue
        if line.startswith("+"):
            new.append(line[1:])
        elif line.startswith("-"):
            old.append(line[1:])
        else:
            old.append(line[1:])
            new.append(line[1:])
    if name and (old or new):
        yield name, "\n".join(old) + "\n", "\n".join(new) + "\n"


def main():
    texts = {}
    for name in ("d3d11_context_imm.cpp", "d3d11_query.cpp", "d3d11_query.hpp"):
        texts[name] = (DIR / name).read_text()
    if MARKER in texts["d3d11_context_imm.cpp"]:
        print(f"{DIR}: already patched")
        return 0
    for i, (name, old, new) in enumerate(hunks(DIFF), 1):
        n = texts[name].count(old)
        if n != 1:
            print(f"{DIR / name}: hunk {i} old text found {n} times (want 1); not patched", file=sys.stderr)
            return 1
        texts[name] = texts[name].replace(old, new, 1)
    if MARKER not in texts["d3d11_context_imm.cpp"]:
        print(f"{DIR}: marker missing after the hunks; not patched", file=sys.stderr)
        return 1
    for name, text in texts.items():
        (DIR / name).write_text(text)
    print(f"{DIR}: MADEIRA_D3D11_GETDATA_PARK (opt-in) added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
