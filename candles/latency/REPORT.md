# Candle latency, freshness and correctness, 2026-10-20

**Status:** INVESTIGATION ONLY. Nothing built, nothing changed in code or production. Every fix needs Anand's go.
**Builds on:** `architect/candles/REPORT.md` (10-19, correctness and read cost). This report adds the millisecond view and re-checks correctness.
**Code read:** backend `97913ebbf` (prod runs `ff3b8dc23`; the 58 commits between touch no candle, indexer or ws code, checked with `gh api compare`). Frontend `eb0431013` (Vercel prod).
**Evidence:** `candles/latency/evidence/`:
- `L1-live.md`: live hot path.
- `L2-fresh.md`: freshness and history API.
- `L3-frontend.md`: browser.
- `L4-dist.md`: distributions and tails.
- `L5-correct.md`: correctness re-check.
- `L6-ch.md`: ClickHouse latency and contention.
Each has a raw `.txt` of queries and outputs.

**Labels:**
- **MEASURED:** prod data, with the query in the evidence.
- **CODE:** read at the commits above.
- **INFERRED:** follows from facts, not checked directly.
- **ESTIMATE:** arithmetic on measured values.
- **UNKNOWN:** not settled; the settling read is named.

**Process notes:**
- One L5 read was estimated at 26.8 M rows. That is over the 20 M limit: a two-day estimate for a one-day scan. It ran read-only and finished normally.
- The orchestrator read `cpu.stat` on clickhouse-0 by a read-only exec.

---

## 1. Executive summary

**Four different clocks matter, and only one of them is slow.**

| Clock | What it means for a trader | Now (MEASURED) | Achievable (ESTIMATE from evidence) |
|---|---|---|---|
| **Live bar to screen** | A trade moves the live candle | ~0.4-0.9 s after the slot at p50. Chain + provider ~0.33 s, cluster 5-10 ms, internet ~20-50 ms one way. Cluster p99 50-80 ms. | Cluster p99 ~20-30 ms. The rest is chain, provider and the user's network. |
| **Finality (`complete_to`)** | When a bar stops being provisional, seeds stop re-reading, caches may keep it | p50 41 s, p99 395 s (24 h) | ~3.5-5.5 s p50 (pre-10-08 was 2-6 s) |
| **Chart open** | Click to a usable chart | ~0.9-1.8 s typical, up to ~5.8 s without errors (CODE timeline, R = browser round trip) | ~1 round trip after the widget is warm |
| **History API** | One candle request | p50 30 ms, p99 236 ms (24 h); spikes to 48 s only on the 10-16 ClickHouse OOM day | p99 under 200 ms, no minute over 2 s |

**The five problems that matter most:**
1. **Repairs delete before they re-insert.** That caused the permanent 10-10 hole: 1,429 mints, 28 % of the day, still missing today (MEASURED). It also blanks every repaired mint's day for 40-95 s every ~15 min (N1, MEASURED).
2. **Finality waits on unrelated tables (since 10-08).** The candle watermark waits for holder-state buffers that hold rows ~30-40 s old, so `complete_to` lags 41 s instead of ~5 s (MEASURED gap, CODE mechanism).
3. **Finality freezes for exactly 10 minutes.** It happens after every mid-run stream resubscribe (16 in 7 d) and after every deploy. The hold is released only by a timer, never by a heal (CODE + MEASURED on 10-19 11:07Z).
4. **Chart open is bound by serial browser waits, not the backend.**
   - The USD re-ask on a cache hit (up to 1.5 s).
   - A serial count top-up.
   - A supply re-swap (~2 round trips).
   - USD reads in SOL mode.
   - A catch-up read before the live edge moves.
   The backend answers in ~30 ms (CODE + MEASURED).
5. **Some trades never reach candles at all.** 76,595 exotic-quote trades on 10-19 (2,928 mints, 1,306 with no candles that day). Plus the open holes from 10-16 (no fold) and 10-18 (no USD rate), and a few platform users' own fills missing from `pulse.trades` (MEASURED).

**What is healthy:**
- Every recompute of 10-19 and 10-20 from raw trades matches stored candles exactly. That covers SOL and USD, 1m, and 5m to 12H from the API SQL (MEASURED).
- In-cluster delivery has 0 drops and no CPU throttling.
- Latency does not degrade in the busiest minutes at today's 2.3x load range (MEASURED).

---

## 2. Architecture map with clocks

The full component map is in `candles/REPORT.md` §2. The timing view:

```
Solana slot (400 ms)
  │  chain + provider ~0.33 s p50 (ESTIMATE; block_time has 1 s resolution)
Helius LaserStream frame ── wire 0.38 ms p50 / 37 ms p99
  │  router → 4 ingest lanes: queue 0.33 / 41 ms (lane 0: 0.65 / 48 ms)
Lane handler + room feed ── 0.8 ms mean (synchronous; waits for no gate, BlockMeta or clock)
  │                                           │
  │ LIVE (fast)                               │ STORED (slow)
  ▼                                           ▼
Room actor fold, flush on every input        Writer channel 0.4 / 39 ms
  │  ~1 ms (not measured)                     Confirmation 301 / 456 ms, gate hold 77 ms / 1.65 s
Single bridge task, EVALSHA PUBLISH           Trade batch: prod 5 s or 5,000 rows (code default 1 s)
  │  2.5 / 5 ms                               INSERT + 6 MVs 528-582 / 900-960 ms (MVs ~300 ms of it)
Redis pub/sub room:events                     Fold proof 8 / 47 ms
  │  ws_received 2.6 / 11 ms (pre-skew)       committed_through C ── clamped by every table's unflushed
st-ws-server (1 CPU, 1 worker INFERRED)          floor (holder_state ~30-40 s old) ── +~36 s
  │  fan-out, keep-latest bars slot           complete_to = time(C) - 1 s ── 41 s p50
  │  socket write 2.6 / 15 ms (pre-skew)        │
Cloudflare + internet: RTT 41 ms p50 / 473 ms p99   Ring settle max(90 s, now - complete_to)
  │                                           Room seeds poll [split,hi) until complete_to >= hi
Browser: decode + apply 2.5 / 5 ms            HTTP /candles: handler ≈ CH round trip, 30 / 236 ms
  │  render (parent rAF) 14 / 229 ms          FE settle lane: every 20 s until bar is 95 s old
TradingView onTick paint (not measured)
```

**Key structural facts:**
- The live path never touches ClickHouse (CODE). ClickHouse, `complete_to` and the 5 s batch decide only finality and history, not how fast a live bar moves.
- Global stalls come only from shared single points: the one ingest stream (deploys, resubscribes) and the one `complete_to` watermark (MEASURED, L4).
- No room-to-room blocking was seen (in-cluster p99 never above 66 ms in 10,081 minutes, MEASURED).

---

## 3. Latency breakdown

### 3.1 Live bar to screen (L1, L4)
| Stage | p50 | p90 | p99 | p99.9 | Dominated by | Avoidable? |
|---|---|---|---|---|---|---|
| Slot to Helius receive | ~0.33 s (ESTIMATE) | | ~1.5-2.5 s (1 s resolution) | | chain, provider | No (provider-bound) |
| Helius wire | 0.38 ms | 2.7 ms | 37 ms | 310 ms | provider network | No |
| Ingest lane queue | 0.33 ms | 4.8 ms | 41 ms (lane 0: 48) | 173-190 ms | head-of-line behind ~100 ms periodic stalls | **Yes** (§3.4 T1) |
| Lane handler + room feed | 0.8 ms mean | | 0.02 % ≥ 50 ms | | processing | Small |
| Room actor + egress | ~1 ms (not measured) | | ≤ 10 ms (INFERRED) | | scheduling | Measure first |
| Redis PUBLISH | 2.5 ms | 4.5 ms | 5.0 ms | 21 ms | Redis round trip | No |
| Redis to ws-server (pre-skew) | 2.6 ms | 4.7 ms | 11.4 ms | 24 ms | ws scheduling | Partly (T2) |
| ws-server to socket write (pre-skew) | 2.6 ms | 4.7 ms | 14.7 ms | 32 ms | ws tier | Partly (T2) |
| Internet + Cloudflare (RTT) | 41 ms | 145 ms | 473 ms | 3.9 s | user network | No |
| Browser decode + apply | 2.5 ms | 4.5 ms | < 5 ms | 20 ms | main thread | No |
| Browser render (parent rAF) | 14 ms | 50 ms | 229 ms | 491 ms | long tasks, React waves | **Yes** (T6, T7) |

**Medians:**
- In cluster, Helius receive to socket write: ~5-10 ms p50, ~50-80 ms p99 (ESTIMATE, summed hops).
- End to end, Helius receive to applied, trade rows: 39 ms p50 (7 d, MEASURED).

**Correction to 10-19:** the "7 ms p50 / 23 ms p99" ws hop was inflated by cross-pod clock skew. All ws pods jumped together on 10-16 04-07Z and 10-19 20-22Z with no deploy; monotonic same-pod metrics stayed flat. The true baseline is 2.6 / 11 ms (MEASURED; skew INFERRED).

### 3.2 Finality (L2)
| Stage | Code | p50 / p99 | Avoidable? |
|---|---|---|---|
| block_time whole seconds | chain | ~0.5 / 1 s | No |
| BlockMeta lane mark | upstream | 0.91 / 1.52 s | No |
| Slot confirmed verdict | slot-status | 301 / 456 ms | No (the correctness rule) |
| Gate hold | confirmed_gate.rs:191-194 | 77 ms / 1.65 s | Small |
| Awaiting finality | confirmed_gate_early.rs:77 | 0 rows for 7 d | Not active |
| Flush grace | confirmed_gate_grace.rs:52 | 96 / 678 ms | Partly |
| **Trade batch** | prod `CH_WRITER_MAX_BATCH_AGE_MS=5000`; code default 1,000 (ch.rs:885) | uniform 0-5 s, mean 2.5 s | **Yes**, with a write-load trade-off (§6 I5) |
| INSERT + MV fold | — | 528-582 / 900-960 ms | Partly (`candles_q_1s_mv` costs 136 ms p50, 2.5x the SOL view, cause UNKNOWN) |
| **Unflushed floors of non-trade tables** | ch.rs:21384-21420, 22986-23001 (`aa8b3df36`) | **~36-40 s** | **Yes: the 10-08 regression** |
| Skew + recompute | complete_to.rs:99, :116 | 1 s | No |
| **Boot hold / pending** | complete_to.rs:106-109 (600 / 300 s) | ~10 min per deploy | **Yes** (prove with a heal, not a timer) |
| **Stream-loss hold** | complete_to.rs:236 (600 s, time-released); called on every resubscribe with from_slot replay off (st-indexerd.rs:29507) | 10 min per resubscribe; 16 in 7 d | **Yes** |

**Proof the lag sits inside committed_through (MEASURED):**
- The applied-minus-committed gap is p50 182 slots, which is 40 s at 4.57 slots/s.
- It was 4-16 slots through 10-08 09Z and 152-175 slots after 10:30Z.
- The gate is not the cause: held p50 77 ms, awaiting-finality rows 0.
- Trades are not the cause: commit p99 under 10 s.

**Dominant floor: holder_state (strongly supported, not proven).**
- Its rows are 148-190 slots behind the newest trade, which is 32-42 s at today's slot rate (MEASURED, lanes A and L2).
- It flushes durably every 30 s and is inserted in almost every 5 s window (CODE + MEASURED).
- One misfit is UNKNOWN: a low-lag period on 10-17 22:00-23:20Z.
- To settle: a per-table floor gauge, or ft-1 with `HOLDER_DURABLE_FLUSH_SECS=5` or `HOLDER_DURABLE_WRITE=0`.

**Achievable `complete_to` (ESTIMATE from the pieces above, checked against the pre-10-08 2-6 s):**
- With the 5 s batch: ~5.5 s p50.
- With a 1 s batch: ~3.5 s p50.

**Fixed constants that still add delay after the floor fix (CODE):**
- Backend:
  - Ring and edge-cache settle floor of 90 s.
  - Seed start at creation + 5 s, rounded up to the resolution.
  - Seed polling every 1 s, then 10 s.
  - Heartbeat every 1 s.
  - Raw-arm permit wait 2.5 s; ClickHouse deadline 5 s; ws resync timeout 3 s.
- Frontend:
  - `CANDLE_SETTLE_SEC` 90 s.
  - Settle reads every 20 s until a bar is 95 s old.

These do not shrink with `complete_to` and must be re-derived from it, not from 90 s.

### 3.3 Chart open and interaction (L3, code constants; R = one browser round trip)
| Step | file:line | Time | Serial? | Avoidable? |
|---|---|---|---|---|
| `/open` fires in the chart's commit effect | tvc:651-663 | R | starts network | Partly (fire at click) |
| Preview paints from cache | ip:386-420 | 1-2 frames | serial | No |
| `resolveSymbol` / `getBars` meta waits | df:5998-6034, 6144-6167 | 0 normally, cap 1.5 s each | serial | Rare guard |
| Pending `/open` seed wait | pc:2890-2898 | cap 700 ms | serial | No (dedupe) |
| **Covered hit waits for USD re-ask (H6)** | pc:740, 3085, 832-852 | R, cap 1.5 s | serial | **Yes** |
| **Miss: SOL waits for USD, even in SOL mode** | pc:2146-2167 | cap 1.5 s | serial | **Yes** |
| Floor probe res=60 SOL+USD | hf:387 | R | parallel | USD half wasted |
| **Count top-up at 1S-30S, after the window** | df:4648, cp:646 | R + USD wait | **serial** | **Yes** (parallel or inside `/open`) |
| **Supply re-swap when supply arrives late** | surf:220-260, tvc:1755 | ~2R | serial | **Yes** (rescale on the client) |
| **Catch-up read with USD before live; room bars buffered, not drawn** | df:8189-8239, pc:3201 | R + cap 1.5 s, every 1 s for 15 s | serial for "live" | **Yes** |
| Cover retire | surf:271-575 | 250 ms poll, ≤ 400 ms layout, 6 s ceiling | serial | Mostly event-driven |

**Open time (ESTIMATE, R = 450-600 ms):**

| Case | Time |
|---|---|
| Re-open the same mint | instant |
| Warm hovered 1S | ~2R = 0.9-1.2 s to the real chart; live edge 1.4-1.8 s |
| Cold 1S | ~3R = 1.35-1.8 s; with a late supply 2.3-3.0 s |
| Worst, no errors | 4.5-5.8 s (the 6 s cover ceiling hides the rest) |
| With errors | > 30 s (retries 1.2/3/8 s plus 20 s timeouts) |

R itself is mostly network, since the backend p50 is ~30 ms (INFERRED). No off-box measurement of open time exists (gap O5).

**Interactions (ESTIMATE):**

| Interaction | Time |
|---|---|
| Token switch | warm ≈ 2R, cold ≈ 3R |
| Interval or unit change at 1S | ≈ 2R |
| Interval or unit change at ≥ 1m | ~1 frame |
| Correction rebuild | ~2.4-2.8 s |
| Reconnect | backoff 1.05-1.95 s, then first frame within 5 s |
| **Half-open socket** | **live edge frozen 45-55 s** (stale watchdog 45 s, checked every 10 s, ws.ts:1410) |

### 3.4 Tail latency and jitter: sources found
| ID | Source | Evidence | Affects | Size |
|---|---|---|---|---|
| T1 | **Periodic ~100 ms stalls on every ingest lane** at second :10.4 each minute and :15.4/:45.4 every 30 s | 324 slow-handler lines in 110 min, p50 96 ms, max 189 (MEASURED logs); ~450/h counter | every token at once (single stream) | ingest queue p99 20-48 ms, p99.9 120-190 ms; ~5 / ~20 ms after a fix (ESTIMATE) |
| T2 | **st-ws-server does wasted work per frame**: 1 CPU limit, `#[tokio::main]`, probably 1 worker (INFERRED); 96 % of room frames have no subscriber on the pod but are still msgpack-probed and deflated before the subscriber check (manager.rs:5999) | 234.9 M no_subscriber vs 8.76 M delivered in 24 h (MEASURED) | all live frames | ~10 ms p99, ~15 ms p99.9 (ESTIMATE) |
| T3 | Lane 0 imbalance | 254 vs ~120 updates/s; queue tail 2.5x (MEASURED) | mints hashed to lane 0 | ~4 ms p90, ~30 ms p99 |
| T4 | **ClickHouse CPU queueing during chart bursts** on a 4-vCPU host | slow seconds carry 67 chart reads/s vs 12, ~10 running queries vs 2.4, 8.3 cores of CPU wait; not CFS throttling (`cpu.stat` 0.03 % throttled lifetime, 0 in 60 s); per-minute correlation with ATH −0.01 (MEASURED) | HTTP history p99 | S1/S2 p99 86-97 ms vs p50 14-19 ms |
| T5 | **Cold page cache**: a mint idle > 10 min reads 2-3x slower because ~3.3 TB/day of background reads cycle a ~23 GB page cache | S2 cold p99 234 vs warm 92 ms (MEASURED) | first open of a token | +100-400 ms p99 |
| T6 | **Browser long tasks**: 574 tasks > 1 s in 7 d (`app:event` 170, `shared-chunk` 145, `app:timer` 143, `render` 84); hours with them hold 97.7 % of client samples > 10 s | MEASURED | render and apply | p99 render 229 ms |
| T7 | **React wave per price change**: 14 `useTokenView` listeners; up to 60 waves/s re-render ~16-20 un-memoized chart components | CODE | main thread | UNKNOWN (needs a Profiler run) |
| T8 | Deploys | ingest p99 > 2.5 s minutes: 44 % inside deploy windows (5 % of time); ws queue p99 576 ms after the 10-15 roll; restart bursts 2,115 seeds/min and 9x chart reads (MEASURED) | everything for ~10 min | finality frozen ~10 min |
| T9 | ClickHouse OOM (10-16) | HTTP p99 to 48.6 s at its restarts (MEASURED) | history | availability, not speed |
| T10 | Lane-less heavy ClickHouse jobs (`trades_marks` INSERT SELECT, `terminal_holder_flows`) | 10-19 13:34:49Z, 32 s, 4.7 GiB: chart p99 401 ms (MEASURED) | history | worst minute |

**What did not correlate (MEASURED):** CPU throttling (≤ 0.3 % in any minute for indexer, ws, ClickHouse), trade rate, room count, Helius resubscribes, merges. Busy minutes are not slower than quiet ones; the in-cluster median is lower when busy (an idle wake-up cost, INFERRED).

**The browser p99 above 30 s is UNVERIFIED as real latency.**
- *Against it being real:* the client clock-offset estimate itself runs p90 1.0 s and p99 22 s (L1).
- *For it being real but concentrated:* it is concentrated in a few tabs and hours. The worst 12 of 168 hours hold 87 % of samples over 10 s; one 4-minute episode from 1-2 tabs (10-19 21:06Z) with flat server metrics; 97 % from visible tabs, so not hidden tabs or mobile (L4).
- *Read now:* normal users see p50 28-37 ms and p99 2.9-4.7 s outside those hours. The rest is part frozen-tab drain and part clock error, until O2 fixes the measurement.

---

## 4. Issue register

Severity order follows the requested priority. **Conf** = Confirmed / Strongly suspected / Unverified. Items from 10-19 keep their IDs (K, F, P) and are re-checked; new items are N (correctness), L (latency) and T (tail, §3.4).

### 4.1 Data loss and correctness
| ID | Problem | Root cause | Evidence | User impact | Sev | Conf |
|---|---|---|---|---|---|---|
| K1 | 10-10: no candles for 1,429 mints, still today | repair DELETE then separate re-insert; re-insert OOM'd 5x; `failed` is terminal | L5: 1,429 failed, 1,429 empty; no new failures 10-08..10-19 | empty chart that day, all resolutions and units | Critical | Confirmed |
| N1 | **Every repair blanks its mints' day for 40-95 s** | same DELETE-then-insert, batches of 256 mints about every 15 min; edge cache may hold the empty answer up to 60 s more | L5 query_log: delete done 07:55:29, 1s re-insert 07:56:09; USD 1m empty ~95 s | a multi-day chart shows a hole for that day (raw fallback does not fire when other days have data, INFERRED) | High | Confirmed |
| N2 | **Exotic-quote trades never reach candles** | rows go to `trades_unpriced` (reason `exotic_quote`); only a hand-run `unpriced_reprice --apply` recovers them | 10-19: 76,595 trades on 2,928 mints; 1,306 mints with no candles that day; others lose 6.4 % of trades; top quote 3NZ9JMVB…qmJh on 317 mints | missing or thin charts for those tokens | High | Confirmed |
| K2 | 10-16: 10,626 trades in `trades`, not in candles | view push failed during the ClickHouse OOM; the fold proof did not repair (cause UNKNOWN) | unchanged today | short bars | High | Confirmed (cause Strongly suspected) |
| K3 | 10-18: 4,961 USD buckets unpriced | catch-up rows with `sol_usd = 0`; USD view needs rate > 0 | unchanged; 0 new on 10-19/10-20 | holes in the default USD chart | High | Confirmed |
| K4 | FE draws legless bars as SOL x one pinned rate | no USD on room bars; no USD history before 10-04 | CODE | wrong USD history and live edge | High | Confirmed |
| N3 | **Market cap uses current supply for every bar**; DBC tokens keep 1e9 until supply resolves; FE `supplyFromCard` returns 1e9 for AMM-native tokens the backend refuses | supply refresh every 6 h for cold tokens; queue drops silently when full (CODE, terminal-token.ts:274-291) | a burn or mint rescales all history; market cap can differ from the header | Medium | Confirmed (code); size UNKNOWN |
| N4 | **Some platform users' own fills are missing from `pulse.trades`** | UNKNOWN | J5 check: 1 of 5 (10-18), 1 of 17 (10-20), not in `trades_unpriced` | a user's own trade missing from the chart and tape | Medium | Confirmed (data); cause Unverified |
| N5 | Heal rows land up to 20 h late | a restart re-queued an old range; 22 rows landed 10-20 06:09 for 10-19 10:19 | stored candles become correct; any cached bar for that range was wrong for 20 h | Low | Confirmed |
| K6/K7 | Re-inserted trades double count; views never un-fold | ReplacingMergeTree trades vs additive views | 0 new in 10-19/10-20 parity | inflated volume on rare events | Medium | Confirmed |
| N6 | History/live boundary edge cases | (a) a trade stamped after `fold_from` but delivered before the room existed gives a short final room bar; (b) the same trade delivered twice to a room double counts the live bar (upstream dedup unverified); (c) a room bar with trade count ≥ the ClickHouse bar can replace a correct non-final bar with arrival-order open/close; (d) the F-199 bridge rewrites opens on real bars but not on the first bar of a response | CODE | brief wrong live bars; bars differ between paged responses | Medium | Strongly suspected |
| K5, K8-K11 | As in `candles/REPORT.md` §3.1 | | | | Medium-Low | Confirmed |

### 4.2 Freshness and finality
| ID | Problem | Root cause | Evidence | User impact | Sev | Conf |
|---|---|---|---|---|---|---|
| F1 | `complete_to` 41 s instead of ~5 s | candle frontier clamped by non-trade unflushed floors (`aa8b3df36`); holder_state the dominant floor | §3.2 | bars provisional ~40 s; seeds re-read ~26-40x; FE re-settles; ring cannot cache | High | Confirmed (regression) / Strongly suspected (holder_state) |
| L1 | **Finality frozen exactly 600 s after every mid-run resubscribe** | from_slot replay off in prod, so each resubscribe calls `note_stream_loss()`; the hold is released by time only | 10-19 11:07-11:20Z: C kept moving, 2 resubscribes `outcome=disabled`, release at 11:20 (MEASURED + CODE); 16 resubscribes in 7 d | terminal-wide provisional bars and 10 s seed polling for 10 min | High | Confirmed |
| L2 | Finality frozen ~10 min after every deploy | boot hold 600 s / pending 300 s; 7 d outcomes: expired 9, healed 1, zero_width 4 | MEASURED | same, plus a cold ring (hit rate 0.10 at 18 min) | High | Confirmed |
| L3 | Trade batch is 5 s in prod (code default 1 s) | `CH_WRITER_MAX_BATCH_AGE_MS=5000` | inserts are time-driven (13/min) | +2.5 s mean to finality | Medium | Confirmed |
| L4 | Fixed 90 s settle floors (ring, edge cache, FE) | constants, not derived from `complete_to` | CODE | after F1, caches still treat 90 s as unsettled | Medium | Confirmed |

### 4.3 Tail latency and unpredictable delays
T1-T10 in §3.4. Severity: T1, T4, T8 Medium; T2, T5, T6 Medium; T3, T7, T9, T10 Low to Medium. All Confirmed except T2's worker count (INFERRED) and T7's cost (UNKNOWN).

### 4.4 Chart responsiveness
| ID | Problem | Evidence | Sev | Conf |
|---|---|---|---|---|
| P1 | Covered 1S hit waits for a USD re-ask (H6) | pc:740, 3085 | High (every warm open, toggle, switch-back) | Confirmed |
| L5 | Count top-up runs after the window, not in parallel | df:4648, cp:646 | Medium | Confirmed |
| L6 | Supply re-swap re-runs the whole fetch (~2R) | surf:220-260 | Medium | Confirmed |
| P2 | USD waits in SOL mode | pc:2146-2167 | Medium | Confirmed |
| L7 | Live edge waits for a catch-up read with USD; buffered room bars not drawn | df:8189-8239 | Medium | Confirmed |
| L8 | Half-open socket freezes the live edge 45-55 s | ws.ts:1410 | Medium | Confirmed |
| L9 | Unit toggle goes back to the network at 1S | CODE | Low | Confirmed |
| L10 | `/open` waits for the chart's commit instead of firing at click | tvc:651-663 | Low | Confirmed |
| F11 | Scroll-back windows not clamped to 2,000 buckets; code 396 | df:4258, pc:350; E1 | Low | Confirmed |
| F5, F6 | Provisional bars not re-settled after hide; a late reply can overwrite a newer patch | `candles/REPORT.md` | Medium | Confirmed / Strongly suspected |

### 4.5 Throughput and concurrency
- **ClickHouse host is 4 vCPUs** for everything: inserts 16.8 K CPU s/day, ATH 19 K, cohort 5.8 K, chart_1s 2.8 K (MEASURED). Chart bursts after restarts reach 2,160 S reads/min.
- **One ClickHouse user and the `default` profile for everything.** The 56-concurrent cap was hit twice by chart bursts (10-19 19:30:59Z, 10-20 06:16:19Z). Profiles `st_interactive` and `st_background` exist but are unused; lanes are set per query (MEASURED, CODE).
- **st-ws-server** takes every room frame on every pod (T2).
- **2,101 rooms, 15 viewed;** unviewed warm rooms still publish ~1,021 frames/s (MEASURED).

### 4.6 Cost
As in `candles/REPORT.md` §3.3 and §4.5: chart reads ~0.9 TB/day on 10-18; ATH 10.95 TB (issue 7).
- 1H reads touch 136-141 parts for ~40 rows (25,000x rows read per row returned, MEASURED).
- The uncompressed cache is configured at 8 GiB but unused (MEASURED).

---

## 5. Performance baseline and targets

Conditions: 24 h to 2026-10-20 ~08Z unless marked; 7 d where noted; ~1.8 open terminal tabs on average, so one tab moves browser p99 (MEASURED).

| Metric | Now p50 / p99 | Stage | Floor | Target p50 / p99 | How validated | Limitation |
|---|---|---|---|---|---|---|
| Slot to Helius receive | ~0.33 s / ~2.5 s (edge) | chain, provider | ~0.4 s (1 slot) | measure first, then 0.4 / 1.5 s | new slot-time stamp (O1) | 1 s block_time resolution |
| Ingest queue | 0.33 / 41 ms | indexer lanes | ~0 | 0.3 / 5 ms; p99.9 20 ms | `ingest_queue_wait_ms` | — |
| Ingest to room publish | ~2 ms / UNKNOWN | room actor, bridge | ~1 ms | 2 / 20 ms | new `pub_ms − ingest_ms` histogram (O1) | not measured |
| Publish to socket write | 2.6 / 15 ms | Redis, ws | 2.5 ms | 3 / 10 ms | `rt_hop_latency{ws_sent}` on monotonic clocks | cross-pod skew |
| Browser apply + render | 17 / 229 ms | main thread | ~8 / 17 ms | 12 / 100 ms | RtReport render, longtasks | parent rAF, not TV paint |
| Live, Helius to applied (clean hours) | 31 ms / 2.65 s | all | | 40 ms / 2 s | `rt_client_ingest_to_applied` | clock offset error |
| Browser receive (all hours) | 37 ms / > 30 s | network, tab state | | 40 ms / 5 s; < 0.5 % over 10 s | same, with drain classification | UNVERIFIED tail |
| **`complete_to` lag** | **41 s / 395 s** | writer frontier | ~3 s | **5 / 15 s; no freeze > 60 s outside deploys** | `st_indexer_candle_complete_to_lag_seconds` | — |
| block_time to ClickHouse commit | 3.9 / 9.85 s (edge) | batch + insert | ~1.2 s | 2 / 5 s (with a 1 s batch, after a load test) | `ch_ingest_freshness_seconds{live}` | bucket edge |
| HTTP candles | 30 / 236 ms | ClickHouse round trip | ~15 ms | 30 / 200 ms; no minute > 2 s | `st_indexer_candles_request_duration_seconds` | excludes network |
| S1/S2 ClickHouse read | 14-19 / 86-97 ms | CPU queue | ~10 ms | 15 / 50 ms | query_log | — |
| `/open` | 42 ms / 2.08 s | no ring | | 40 / 300 ms | same | n=85/day |
| Chart open, warm 1S | ~0.9-1.2 s (CODE est.) | FE waits | ~1R | 1R (~0.5 s) | new FE metric (O5) | not measured |
| Chart open, cold 1S | ~1.35-3.0 s (CODE est.) | FE waits | ~1R + TV | ≤ 2R | O5 | not measured |
| Live edge after a stall | 45-55 s (half-open) | FE watchdog | | ≤ 10 s | O5 | — |
| Subscribe to first bar (client) | 248 ms / 1.87 s | room spawn, seed | | 250 ms / 1 s | `rt_client_room_first_frame_seconds` | — |
| Seed reads per window | median 26, p90 51, max 232 | `complete_to` | 1-2 | ≤ 3 | new seed histogram (O4) | — |
| Parity: trades vs candles | 0 mismatches on new days | write path | 0 | 0 every day | daily parity job (O6) | — |

The targets come from the measured floors and the pre-10-08 baseline. They are not arbitrary; each row names its basis.

---

## 6. Prioritized roadmap

Order: correctness, then freshness, tails, responsiveness, throughput, cost, observability. One fix = one PR to dev; production data repairs need a separate go.

### Priority 1: correctness and loss
| Step | Fixes | What must be true after | Validation |
|---|---|---|---|
| C1 | K1, N1, K8 | **A repair never removes candles before their replacement exists.** Build-then-swap per mint-day, or versioned rows read with `argMax`. The F3 fence stays armed around the swap. `failed` alerts. | Fault-injection test: a failed re-insert leaves the old rows. A chart read during a repair batch is never empty. |
| C2 | K1, K2, K3 data | 10-10 (1,429 mints), 10-16 (4 minutes), 10-18 (re-price `sol_usd = 0`) restored | Regression SQL in `candles/evidence/D-correctness.md` = 0 |
| C3 | N2 | Exotic-quote trades are priced automatically (quote's own SOL candle at trade time) or shown as a known gap, never silently absent | `trades_unpriced{exotic_quote}` per day → 0 or marked |
| C4 | K3 | No priceable row is written with `sol_usd = 0` | stall drill on ft-1 |
| C5 | K4, N3 | USD and market cap use trade-time inputs: USD legs on room bars and patches; supply as of the bar, or the chart says it uses current supply | unit tests; sample checks |
| C6 | N4, K2 | Causes found (own-fill path; fold-proof miss) | logs for the named windows |

### Priority 2: freshness and finality
| Step | Fixes | What must be true after | Validation |
|---|---|---|---|
| R1 | F1 | Candle `complete_to` follows the trades frontier plus the trade gate floor only; never passes a buffered or held trade | lag p50 ≤ 7 s; seeds per window ≤ 5; fold parity stays clean; ft-1 first |
| R2 | L1, L2 | A stream-loss or boot hold ends when the gap is proven healed, not after a fixed 600 s | resubscribe and deploy drills: freeze ≤ heal time |
| R3 | L4 | Ring, edge-cache and FE settle rules derive from `complete_to`, not a fixed 90 s | ring hit rate; FE settle reads per bar |
| R4 | L3 | Trade batch shortened (1-2 s) only after a load test: today's inserts take ~580 ms with ~300 ms of MV time, write 12-14 parts each, and slow with total ClickHouse CPU (correlation 0.91). A 5x insert rate on a 4-vCPU host is a real risk. | ft-1 load test: insert p99, part counts, chart read p99 |

### Priority 3: tail latency
| Step | Fixes | Outcome | Validation |
|---|---|---|---|
| TL1 | T1 | Find and fix the 60 s / 30 s periodic stall; line up the slow-handler log with each periodic task's start | ingest queue p99 ≤ 5 ms |
| TL2 | T4, T8 | Fewer simultaneous chart reads: USD coalescer, drop same-second duplicates (23 % of S1), seeds tail-only after R1, staggered reseed after restart | slow-second count; code 202 = 0 |
| TL3 | T4 | `max_threads` 1-2 for small 1s reads, 4 for 1H/1D (staging test first) | S1/S2 p99 |
| TL4 | T10, T5 | Lane-less heavy jobs moved to the background lane; less page-cache churn (issue 7 owns ATH) | worst-minute chart p99; cold/warm ratio |
| TL5 | T2, T3 | ws-server drops frames with no subscriber before decoding and deflating; more than one worker; lane balancing | ws hop p99.9 |
| TL6 | T6, T7 | Fix the `app:event`, `app:timer` and `shared-chunk` long tasks; price via ref or store; memo the chart | longtasks per hour; render p99 |

### Priority 4: chart responsiveness
| Step | Fixes | Outcome |
|---|---|---|
| UX1 | P1, P2, L7 | No wait for USD when legs exist or in SOL mode; draw buffered room bars immediately; no USD on catch-up |
| UX2 | L5 | Count top-up in parallel with the window, or included in `/open` |
| UX3 | L6 | Supply change rescales cached bars on the client |
| UX4 | L8 | Half-open socket detected by a ping deadline in ≤ 10 s |
| UX5 | L9, L10, F11 | Unit toggle from cache; `/open` at click; scroll-back paged ≤ 2,000 buckets |
| UX6 | F5, F6 | One settle read on visible; newer patch always wins |

**Target:** warm open ≈ 1R, cold ≤ 2R. Measured by O5 before and after.

### Priority 5-6: throughput and cost
- Separate ClickHouse users on the existing profiles.
- A `candles_1h` rollup or monthly partitions for 1H/1D.
- Clamp `from` to the first bar.
- USD in the ring (issue 8 phase 1).
- Stop unviewed rooms publishing.
- Find why `candles_q_1s_mv` costs 136 ms per insert.

### Longer term
- Correctable candles without DELETE (removes K1, N1, K6-K8 at the root).
- USD history before 10-04.
- Room resume from `bar_seq`.
- Indexer state that survives deploys (removes L2 and the restart bursts).
- Upstream failover for Helius stalls.

---

## 7. Validation strategy

**For every fix, record before and after:** p50/p90/p99/p99.9 of the stage it targets, plus the end-to-end number it should move, over at least 24 h with the same traffic class (busy vs quiet split, deploy windows excluded and reported separately).

| Area | How to prove it |
|---|---|
| Correctness | Daily parity SQL (trades vs `candles_1m` per minute; USD vs SOL per bucket; failed repairs vs empty days; `sol_usd = 0`; exotic-quote count) = 0. Fault-injection tests on ft-1 for repair failure, view-push failure, rate outage and restart heal. |
| Finality | `complete_to` lag p50/p99; resubscribe and deploy drills on ft-1 measure the freeze length; seed reads per window. |
| Live latency | Monotonic same-pod histograms for each hop (O1), plus a canary that stamps chain slot time and browser render time. |
| Tail | Per-minute p99 series for 7 d: count of minutes over threshold, attributed to deploys, bursts or long tasks. |
| ClickHouse | query_log per shape: p99, CPU wait, slow-second count, code 202/396 counts; ft-1 load test with N viewers on a busy mint. |
| Chart open | O5 metrics from real sessions (click to preview, to `onDataLoaded`, to live edge, by open class); scripted browser runs on staging for token, interval and unit switch storms, scroll-back, hide/return and reconnect. |
| Regression after deploys | The alerts in §8 on every deploy; a post-deploy check of `complete_to` release time, ring hit rate and seed burst size. |

The deterministic test list from `candles/REPORT.md` §7 still applies, adding: periodic-stall reproduction (TL1), half-open socket (UX4), supply change mid-open (UX3), and repair-during-read (C1).

---

## 8. Observability requirements

| ID | Metric or alert | Why |
|---|---|---|
| O1 | **Chain-to-screen clock:** stamp the slot time from `slot_status` frames on each trade; server histogram `pub_ms − ingest_ms` per room frame; FE sends render time against the same stamp | No chain-to-screen or ingest-to-publish metric exists; block_time has 1 s resolution |
| O2 | **Fix the browser clock offset:** RTT-based offset with a sanity bound; tag frames drained after a freeze longer than 2 s | Browser p99 is untrustworthy today |
| O3 | Per-table unflushed-floor gauge; `complete_to` lag alert (p50 > 15 s for 15 min, or > 120 s for 5 min); hold-reason label (boot, stream_loss, floor) | F1 went unnoticed 12 days; L1 freezes unlabelled |
| O4 | Seed histogram (spawn to first seed, spawn to exact, reads per window); raw-arm permit wait; room actor turn time and mailbox wait | Unmeasured hops |
| O5 | **FE chart timing off-box:** click to preview, click to `onDataLoaded`, to live edge, per-stage waits, open class, cover-ceiling hits, INP for switches and toggles, half-open detections | No FE timing since September |
| O6 | Daily parity job as metrics plus alerts: failed repairs, empty mint-days, `sol_usd = 0`, exotic-quote count, own-fill check (J5) | K1, K2, K3, N2, N4 found by hand |
| O7 | Live-vs-stored bar sampler for a few busy mints | N6 and F-199 are unmeasured |
| O8 | Tail alerts: ingest queue p99 > 20 ms for 10 min; ws hop p99 > 30 ms (monotonic); HTTP candles p99 > 1 s for 5 min; ClickHouse slow-second count; code 202/396 per hour | Regressions after deploys |
| O9 | st-ws-server tokio runtime metrics; cross-pod skew gauge | G6, G7 |
| O10 | Fix the always-firing alerts (5 rules at 99-100 % of minutes) | Noise hides real pages |

---

## 9. Open unknowns

| Unknown | Settled by |
|---|---|
| holder_state as the dominant floor | per-table floor gauge, or ft-1 with `HOLDER_DURABLE_FLUSH_SECS=5` |
| What causes the :10.4 / :15.4 / :45.4 ingest stalls | slow-handler log lined up with periodic task starts |
| Whether the browser > 30 s tail is real | O2 |
| st-ws-server worker count in prod | runtime metrics or startup log |
| Prod FE flags (`VITE_PERSISTENT_CHART`, `VITE_WS_CANDLES_LANE`, `VITE_WS_VISIBILITY`) | Vercel production env (read-only) |
| Why `candles_q_1s_mv` costs 2.5x the SOL view | `system.query_views_log` per view |
| Why the fold proof missed 10-16; why own fills are missing (N4) | writer logs for the named windows; J5 cases |
| TradingView paint cost per `onTick`, React wave cost | Profiler on a busy 1S token |
| Safe trade batch length on 4 vCPUs | ft-1 load test |
