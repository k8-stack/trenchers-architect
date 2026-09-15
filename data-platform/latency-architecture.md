# Latency architecture: from blockchain to screen

*2026-09-15. Added after users reported visible latency compared with competitors that feel instant. Evidence (all under `research/latency/`):*

| Ref | File | Content |
|---|---|---|
| L1 | `L1-live-latency-measurements.md` | Live prod, hop by hop, plus outside-in measurements from India through Cloudflare |
| L2 | `L2-backend-hotpath-trace.md` | Every server-side wait, batch and timer, with `file:line`, at `origin/main` @ `3af266207` |
| L3 | `L3-frontend-latency-trace.md` | Every browser-side poll, throttle, waterfall and render cost, at `trenchers_fe` `origin/main` @ `857c3c9a` |
| L4 | `L4-external-low-latency-research.md` | Solana timing physics, feed and submission options, how competitors deliver |

*Labels: **MEASURED** (L1), **CODE** (L2/L3 constants), **PUBLISHED** (L4, mostly vendor-reported), **TARGET** (our proposal).*

---

## 1. The short answer

- **The problem is not physics.** A Frankfurt server can see a Solana trade from a Frankfurt leader about 10–25 ms after it executes (L4 §1). Frankfurt holds ~35 % of leader slots and Europe ~73 %.
- **The problem is not Redis either.** Everything our servers do between receiving a trade and writing it to a browser socket adds **under 5 ms** in the median (L1: handler ~0.4 ms, Redis → ws-server p50 0.9 ms, socket write p99 3 ms).
- **The time goes to five things**, in this order:
  1. **The chain → our handler leg, which we cannot yet measure properly.** It reads ~1.3 s mean, but the metric starts from Solana's whole-second `blockTime` and assumes 400 ms slots (mainnet is ~300 ms). Somewhere between ~0.3 s and ~1.1 s is real; the rest is measurement artifact (L1 §metric definitions).
  2. **Deliberate batching timers**: board 100 ms, terminal rooms 250 ms (server); plus 20 / 100 / 150 / 200 / 250 ms flush timers in the browser (L2 #2, L3 #9).
  3. **Distance**: India → Frankfurt adds ~140 ms per frame and 170–250 ms per HTTP request, even on a warm connection (L1).
  4. **Things done one after another that could run in parallel or ahead of time**:
     - Quick-buy from the board does a live `prepare` (~388 ms, up to 1.8 s).
     - Privy remote signing takes 229–1,009 ms when no session key exists.
     - The token page waits 700 ms before fetching its snapshot.
     - Direct pump trades wait for an unused Jupiter quote.
     - Bots are blind during their own swap (L2 #3–#5, L3 #1–#3).
  5. **Outages that feel like latency**:
     - Every indexer deploy blanks market data for 60–90 s, 30 s of it waiting for a leader lock that is never released.
     - Dead sockets take 55–60 s to be noticed.
     - Pause-on-hover freezes the board by default (L2 #1, L3 #5, #7).

**Prod caveat:** prod runs image `774cec918`, 96 commits behind `main`. The per-hop `rt_*` metrics exist only on staging (L1).

---

## 2. Where the time goes today (Pulse board, one trade, user in India)

```
Solana leader produces the trade
   │  ~?? ms   Helius LaserStream delivers (processed)        ┐ reads as ~1.3 s mean, but mostly a
   │  <1 ms    lanes + decode + registry fold                   ┘ whole-second timestamp artifact (L1)
   │  ~85 ms   board tick window (100 ms) + compute            ← deliberate timer
   │  ~5 ms    publish to Redis (p99 327–452 ms tail)
   │  ~1 ms    Redis → ws-server
   │  ~3 ms    ws-server → socket
   │  ~140 ms  Frankfurt → India network                        ← distance
   │  20+100+200 ms  browser worker / structure / cell flush    ← deliberate timers
   │  5–30 ms  whole-row re-render per tick                     ← render cost
   ▼
User sees the change      Outside-in measured: frames arrive p50 ~1.29 s after the trade's
                          timestamp second (L1), consistent with the chain above
```

| View / action | What the user waits for today | Main causes |
|---|---|---|
| **Pulse board** | ~1–1.5 s after the trade | unresolved chain→handler leg, 100 ms board tick, 140 ms network, 300+ ms of browser flush timers, pause-on-hover |
| **Token page trades / price** | +250 ms server room tick + 150 ms tape flush on top | fixed room batch (`rooms.rs:1177`), header polled every 4 s, forming candle polled every 2 s |
| **Open a token page** | header ≥ 1.2 s, chart ~2 s (cold) | `/open` 450–600 ms p50 from Frankfurt, a 700 ms delay before `/snapshot`, 2.5 MB chart bundle, 1.5 s history check, one indexer read thread |
| **Buy from the board** | 0.4–1.8 s before the transaction is even sent | live `prepare`, Privy remote sign without a session key |
| **Buy on the token page** | 5–20 ms to send (pre-built) | already good |
| **See my trade confirmed** | manual p50 1.4 s, p95 7.0 s; my fill on the chart up to 15 s | confirmation polling, fills polled every 15 s |
| **Bot reacts to a signal** | decision → confirmed p50 3.1 s (n = 5); blind while swapping | swap inside the bot loop, unused Jupiter quote, no warm Privy/blockhash |
| **During an indexer deploy** | 60–90 s of nothing | Recreate + unreleased leader lock + hydrate |

---

## 3. The latency floor (what is physically possible)

| Stage | Best achievable | How | Source |
|---|---|---|---|
| Leader shred → pre-execution transaction | p50 ~6 ms, p90 ~20 ms | Helius `preprocessedSubscribe` or Triton Deshred | PUBLISHED (L4) |
| Pre-execution → `processed` | ~8 ms | LaserStream processed | PUBLISHED |
| Frankfurt ingest → Frankfurt leader proximity | ~1–10 ms | stay in Frankfurt (35 % of leader slots) | PUBLISHED (L4 §1) |
| Our server pipeline, receive → socket write | **1–10 ms** | no batching timers on focused data; no broker on the display path | TARGET |
| Frankfurt → user | EU ~10–30 ms; US-East ~90 ms; India ~140 ms; SE Asia ~165 ms | regional WebSocket edges reduce this for far users | MEASURED/PUBLISHED |
| Browser render | ≤ 16 ms | one requestAnimationFrame batch, only changed cells re-render | TARGET |
| Transaction landing | ~1 slot (p50 ~135 ms, Nozomi, small sample) | stake-weighted senders in parallel, skip preflight, blockhash prefetch | PUBLISHED (L4 §4) |
| Confirmation | today 0.5 s – a few seconds; **Alpenglow (2026-09-28) targets ~100–150 ms finality** | — | PUBLISHED |

**TARGET budgets** (p50, steady state, proposed; measured end to end once §6 step 1 exists):

| View | EU user | India user |
|---|---|---|
| Trade on chain → visible on token page | ≤ 150 ms | ≤ 300 ms |
| Trade on chain → visible on Pulse board | ≤ 250 ms | ≤ 400 ms |
| Click Buy → transaction sent | ≤ 50 ms | ≤ 50 ms (signed in the browser) |
| Click Buy → my trade shown on screen (optimistic) | instant (< 50 ms), confirmed ≤ 1 s | same |
| Open token page → header + price | ≤ 400 ms | ≤ 600 ms |
| Deploy of any backend component | no visible gap | no visible gap |

---

## 4. The architectural decision: two lanes

The first target design put the durable event log (a managed broker) between ingest and the state builder, bots and read models. That was acceptable while lag looked like 1.5 s. The measurements show our server hops can total single-digit milliseconds, so a broker hop (producer linger plus consumer fetch, typically 5–20+ ms and variable) would become one of the largest delays on the display path. **The display and trading paths must not go through the broker** (ADR-017).

```mermaid
flowchart LR
  subgraph HOME["Home region (Frankfurt)"]
    PROV["Providers<br/>processed + preprocessed"] --> ING["st-ingest (per chain)"]
    ING -- "HOT LANE<br/>in-cluster sequenced stream<br/>same event_id and cursor" --> ST["st-state"]
    ING -- "HOT LANE" --> BOT["bots"]
    ING -- "DURABLE LANE<br/>async, batched" --> LOG[["event log"]]
    ING --> RAW[("raw spool")]
    LOG --> SINK["st-sink → ClickHouse"]
    LOG -. "gap fill / restart replay" .-> ST
    LOG -. "gap fill / restart replay" .-> BOT
    ST -- "focused token: immediate<br/>board: 100 ms cadence" --> RTB[("redis-rt")]
    RTB --> WS["ws servers"]
    ST --> MK["st-market read models"]
  end
  ST -- "HOT relay, sequenced, resumable" --> EWS["edge ws servers<br/>(US, APAC when triggered)"]
  WS --> U1(["EU users"])
  EWS --> U2(["far users"])
```

**Hot lane** (display, bots, own-trade status):
- `st-ingest` serves an **in-cluster, sequenced, resumable stream** (gRPC) of the same `ChainEvent`s it writes to the log: same `event_id`, same cursor.
- `st-state` and bots consume it directly, so the latency is the network within one region (~1 ms).
- On a sequence gap or a restart, a consumer fills from the log by cursor (and from the raw spool beyond log retention). **Correctness still comes from the log; speed comes from the hot lane.**
- This is today's tee idea, done properly: sequenced, authenticated, resumable, and backed by the log.

**Durable lane** (history, replay, other environments):
- The log is written asynchronously and batched. Its lag of 5–50 ms does not matter for ClickHouse, tenants or recovery.
- Edges bootstrap from checkpoints and recover from the log, but receive **live** frames over a sequenced relay, not through the broker.

**Delivery cadence by what the user is looking at** (the pattern Binance and Coinbase use: real-time trades, batched depth):

| Stream | Cadence | Why |
|---|---|---|
| Focused token room (trades, price, own orders) | **immediate** when idle; micro-batch only under bursts (≤ 20 ms) | the user is watching this token |
| Pulse / Discover boards | 100 ms ticks, sequenced binary deltas | hundreds of rows; the human eye cannot follow faster |
| Own trade status | immediate: sent → seen by network (preprocessed/processed via our own ingest) → landed → confirmed, keyed by signature | the most latency-sensitive moment in the product |
| Holders, top traders, PnL, candles | pushed as deltas on change (the `bar` frames already exist), not polled | removes 2–20 s polls |

---

## 5. Latency fixes by layer

### 5.1 Feed (chain → our servers)
1. **Measure first.**
   - Record Helius's own send timestamp (`SubscribeUpdate.created_at`, never read today) and the local receive time.
   - Record slot first-seen time.
   - Fix the 400 ms slot constant and the whole-second `blockTime` base.
   - Add sub-5 ms histogram buckets.
   - Ship the `rt_*` per-hop metrics to prod.
   - Filter dashboards by namespace (L1).
2. **Stay on the Frankfurt LaserStream endpoint at `processed`** (already true).
3. **Add Helius `preprocessedSubscribe`** (public beta, 0.1 credit/tx, WebSocket) for two uses:
   - (a) seeing our own submitted transactions early;
   - (b) the new-token / first-trade signal, marked provisional.
   It is only ~6–8 ms ahead of processed, so it is not a board-wide win (L4).
4. **Raw shreds (DoubleZero Edge, ~$1,500/month) last**, once our pipeline is at single-digit ms. They are worth ~2–25 ms.

### 5.2 Servers (our pipeline)
1. **Room frames**: replace the fixed 250 ms tick with immediate send when idle and a micro-batch under bursts (`rooms.rs:1177`).
2. **Deploys without gaps**:
   - Release the indexer leader lock on shutdown (saves ~30 s now).
   - Move reads to `st-market` (Stage 1.7).
   - Later, hand over from a warm standby.
3. **Price publisher**: accept `trade` frames (`price_publisher.rs:163`), so quiet tokens get price updates and limit orders stop falling back to a 10 s poll.
4. **Terminal HTTP**:
   - a second indexer read thread;
   - `/open` candles from the in-memory ring;
   - a per-part deadline of 1.5 s;
   - a cached holders enrichment instead of per-request Helius RPC.
5. **ws-server**:
   - move fan-out off the Redis reader task;
   - byte-bounded Redis buffers;
   - write coalescing per session;
   - cap send queues;
   - binary sequenced deltas for boards.
6. **Hot lane** (§4) instead of the broker on display and bot paths.

### 5.3 Trading path
1. **Pre-build trades wherever a Buy button is visible** (board hover, Discover, navbar), not only on the token page.
2. **Create the signing session key when the app loads**, so trades are signed in the browser (~5–20 ms) instead of by Privy remotely (229–1,009 ms).
3. **Skip the Jupiter quote for direct venues**, and fetch mint accounts once, in parallel (L2 #4).
4. **Send each transaction to ≥ 2 stake-weighted senders in parallel**:
   - e.g. Helius Sender + Nozomi, with Jito for bundles;
   - skip preflight;
   - prefetch blockhashes at `confirmed` (blockhashes now expire in ~60 s at 300 ms slots);
   - keep sender connections warm.
5. **Optimistic UI**: predict the fill from the bonding curve in the browser and show it on click. Then move the status badge through sent → seen → landed → confirmed, keyed by signature, using our own ingest's preprocessed/processed view as the fastest "seen" source.
6. **Bots**:
   - run each swap as a child task, so the bot keeps watching signals and its own take-profit/stop-loss;
   - reuse st-api's warm paths (Redis blockhash, warm Privy connection, wallet-stream wake-up);
   - send "trade opened" before the cost lookup.

### 5.4 Network and regions
1. **Keep ingest and submission in Frankfurt** (leader geography).
2. **Cut India/US/APAC round trips** in this order:
   - send less (deltas, fewer requests per page);
   - make first paint cacheable at the Cloudflare edge (settled candles, token metadata, images);
   - then regional WebSocket edges fed by the hot relay (the region kit, `multi-region-architecture.md`).
3. **Clients resume by sequence after any reconnect**, including Cloudflare deploy disconnects. A snapshot is needed only on a real gap.
4. **Allow region choice by measured round-trip time later**, only if geo steering proves insufficient.

### 5.5 Browser
1. **Pause-on-hover off by default.**
2. **Dead-socket detection in 3–5 s** (the server already sends 1 s keepalives); first reconnect retries immediately.
3. **Fetch `/snapshot` in parallel with `/open`**, not after 700 ms; remove the duplicate `/pulse/token` fetch and the seed-then-refetch of holders.
4. **One requestAnimationFrame render batch** instead of chained 20 / 100 / 150 / 200 / 250 ms flush timers.
5. **Row equality treats live fields as volatile**, so only the changed cells re-render.
6. **Use pushed `bar`, holders and fills frames** instead of 2 s / 4 s / 15 s / 20 s polls.
7. **Preload the chart bundle** after the app shell loads; add static `preconnect` hints in `index.html`.
8. **Show new tokens immediately** with a placeholder name, instead of hiding them until metadata arrives.

---

## 6. Order of work (mapped to the migration plan)

| Step | What | Stage | Expected effect (TARGET, to be verified by step 1) |
|---|---|---|---|
| 1 | **Measure correctly**: provider timestamps, slot first-seen, per-hop metrics in prod, browser timing beacons, sub-5 ms buckets, namespace-filtered dashboards | 0.12 | Makes every other step verifiable; resolves the 0.3–1.1 s unknown |
| 2 | **Browser quick wins**: pause-on-hover off, 3–5 s watchdogs, parallel snapshot, rAF batching, volatile row fields, pushed bars/fills | 0.13 | Board and token page feel 300–800 ms faster; no frozen board |
| 3 | **Server quick wins**: immediate room frames, lock release on shutdown, price-publisher fix, second read thread, `/open` deadlines | 0.13 | −125 ms average on the token page; deploy blackout −30 s |
| 4 | **Trading quick wins**: pre-built trades on the board, session key at load, skip unused Jupiter quote, bot swaps as child tasks, multi-sender, skip preflight | 0.13 | Buy from the board 0.4–1.8 s → ~50 ms to send |
| 5 | **Optimistic own-trade display + signature status badge** from our own ingest | 1 | Own trade appears instantly |
| 6 | **`st-market` out of the indexer** | 1.7 | No market-data gap on deploys |
| 7 | **Hot lane contract** (sequenced in-cluster stream with log fallback) | 1–2 | Durability added without adding latency |
| 8 | **Preprocessed feed** for own transactions and new-token signals | 2 | ~6–8 ms earlier "seen", early launch signals |
| 9 | **Regional WebSocket edges** fed by the hot relay | 6 (trigger: non-EU p75 time-to-first-board > 300 ms after steps 1–6) | India −100 ms+, US −60 ms+ per frame |
| 10 | **Raw shreds** | high scale | ~2–25 ms |

---

## 7. What we will not do for latency

- **Run our own validator or RPC node for data** (cost and operations; LaserStream is within ~3 ms p50 of the fastest feed in a published Frankfurt benchmark).
- **Duplicate blockchain ingestion in every region** (worse data and doubled provider cost; the leaders are in Europe).
- **Put the broker on the display or trading path.**
- **Buy raw shred feeds before our own pipeline is at single-digit ms.**
- **Show only confirmed data.** Trading UIs show processed data with a visible provisional state and corrections; confirmed data is for storage and PnL.
