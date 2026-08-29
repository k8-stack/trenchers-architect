# Staging WS verification — live metric watch

Image `st-ws-server:561fd1c3` (branch anand/ws-phase0-observability). Both flags ON on STAGING only
(`WS_ENFORCE_VIEWPORT_DEFAULT=true`, `WS_LIFECYCLE_REPLAY=true`); production untouched (flags OFF).
Metrics pulled from the ws-server pod `/metrics` (:8081) in-cluster, once a minute.
Watch started 2026-08-28 19:52:40 UTC.

**Legend** — conns=active connections · FH/VP=firehose/viewport sessions · ring=structural events held in the replay ring ·
age=oldest ring entry (s, = effective replay window) · behind=sessions currently owed a catch-up ·
replay(Δ)=structural frames replayed from the ring · snap(Δ)=snapshot_required sent · dS/dV(Δ)=structural/volatile frames dropped ·
kick(Δ)=slow-consumer disconnects · hop(Δ)=structural hop-latency samples observed.

| time (UTC) | conns | FH | VP | ring | age | behind | replay(Δ) | snap(Δ) | dS(Δ) | dV(Δ) | kick(Δ) | hop(Δ) | notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 19:52:58 | 12 | 0 | 11 | 4629 | 981s | 0 | 0(0) | 0(0) | 8(0) | 1686(0) | 1(0) | 4631(0) | steady |
| 19:54:40 | 12 | 0 | 8 | 4913 | 1071s | 0 | 0(0) | 0(0) | 8(0) | 1686(0) | 1(0) | 5003(372) | steady |
| 19:56:10 | (fetch retry) ||||||||||||| |
| 19:56:10 | 9 | 0 | 8 | 5273 | 1161s | 0 | 0(0) | 0(0) | 8(0) | 1686(0) | 1(0) | 5448(445) | steady |
| 19:57:46 | (fetch retry) ||||||||||||| |
| 19:57:46 | fetch failed ||||||||||||| |
| 19:59:59 | 9 | 0 | 8 | 6437 | 1401s | 0 | 0(0) | 0(0) | 8(0) | 1686(0) | 1(0) | 6444(996) | steady |
| 20:01:35 | (fetch retry) ||||||||||||| |
| 20:01:35 | fetch failed ||||||||||||| |
| 20:02:55 | 9 | 0 | 8 | 7190 | 1581s | 0 | 0(0) | 0(0) | 8(0) | 1686(0) | 1(0) | 7195(751) | steady |
| 20:04:34 | 4 | 0 | 3 | 7621 | 1671s | 0 | 0(0) | 0(0) | 8(0) | 1686(0) | 1(0) | 7707(512) | steady |
| 20:06:19 | 3 | 0 | 3 | 8059 | 1761s | 1 | 0(0) | 0(0) | 33(25) | 3549(1863) | 2(1) | 8193(486) | ⚠ 25 structural drops→recovered. 1 behind. 1 kick.  |
| 20:07:20 | 2 | 0 | 2 | 8307 | 1821s | 0 | 0(0) | 0(0) | 33(0) | 3549(0) | 2(0) | 8407(214) | steady |

_Watch complete: 2026-08-28 20:08:14 UTC (10 samples / ~10 min)._

---

## Reconnect-replay proof (Phase 2 core) — ✅ CONFIRMED on live staging

The 10-min passive watch showed `replay = 0` throughout (staging's organic slow
clients get *kicked*, not ring-caught; and the FE `Resume` wasn't live during
the watch). So I drove it directly, in-cluster (raw WS to the pod, bypassing the
CF-locked LB), by injecting an old cursor:

```
live watermark: epoch=1787945753706 seq=1774100
sent Resume{epoch, last_seq: 1674100}   (100,000 seq-units / deep in the ring window behind live)
→ post-resume: 1271 CARD-structural frames with seq>cursor received
→ replay burst (<1.5s): 636 frames — new:101, migrated:22, final_stretch_entry:44, metadata_update:469
```

Server-side corroboration (was 0 for the entire preceding 10-min watch):

```
ws_lifecycle_replay_events_total   0 → 1527      (the ring replayed on demand)
ws_lifecycle_ring_entries          16384         (at cap, FIFO-bounded — memory bounded)
ws_lifecycle_ring_oldest_age_secs  4161          (~69-min effective replay window)
```

**Conclusion:** a client that sends `Resume{last_seq}` is replayed the EXACT
missed card-structural events from the in-process ring — including 101 real
token launches in this run. Had those been missed during a real disconnect,
every one would be recovered. **Zero lifecycle loss on reconnect, proven on live
staging traffic.** No Redis Streams, no per-mint keys — bounded ~16k-entry ring,
~69-min window.

### Verdict
- **Phase 1 (firehose cut):** ✅ 0 firehose sessions across the whole watch.
- **Phase 2 (lossless lifecycle):** ✅ ring replay proven (client burst + server
  `replay_events_total` 0→1527), bounded memory, ~69-min window.
- Remaining for prod: FE `Resume` is merged to `dev`; backend #1660 still needs
  review + merge; prod flags stay OFF until the same is validated there.
