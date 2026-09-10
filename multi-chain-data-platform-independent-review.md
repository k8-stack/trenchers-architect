# Multi-Chain Data Platform — Independent Architecture Red-Team Review

**Date:** 2026-09-10 · **Reviewer role:** independent principal architect / distributed-systems reviewer, engaged before the multi-chain investment is committed.
**Subject under review:** `architect/multi-chain-data-platform-architecture.md` (rev 1, 1,079 lines, "the first proposal").
**Code read:** `solana-terminal` @ branch `fix/ws-anonymous-firehose-hardening` (contains `main` @ `7c567a451`) and the `robinhood` worktree (`main` + the EVM lane, 1,000 commits ahead). Kubernetes manifests under `k8s/frankfurt`, `k8s/staging`, `k8s/testing`.
**Production measured:** `franktrench-production`, 2026-09-10 17:50–18:00 UTC, via Prometheus and a direct ClickHouse session on `clickhouse-0`. Every production number in this document was re-measured for this review; none is copied from the first proposal.
**Method:** five parallel code audits (indexer, WebSocket plane, bot engine, API/ClickHouse/Redis, EVM lane + Kubernetes), five parallel research tracks (event transports, blockchain indexing platforms, competitor terminals, exchange/market-data infrastructure, cost and providers), each with file:line or URL evidence, then an adversarial pass over the first proposal.

**Evidence tags.** `CODE` = read in source at the cited line. `PROD` = measured on production for this review. `DOC` = stated in a repository document. `CONFIRMED` = stated by an official external source at the cited URL. `INFERRED` = follows from confirmed facts. `SPECULATION` = plausible, unverified. `UNKNOWN` = looked for, not found. Every external claim keeps its URL in §33.

---

## 1. Executive Summary

**Verdict on the first proposal: the shape is right, the foundation is wrong, and three of its load-bearing factual claims are false.**

The first proposal's central decision — two transports, a durable per-chain normalized-event log for facts and a lossy, conflating, in-region broadcast for current state, with chains homed in one region and edges receiving derived frames — is correct. It matches how Goldsky (Redpanda + Flink + ClickHouse), StreamingFast Firehose (NEW/UNDO/IRREVERSIBLE steps with consumer-owned cursors) and every exchange market-data feed (snapshot + sequenced deltas, server-side conflation) are built. The review does not overturn that shape. What it overturns is the belief that the log can be bolted onto the existing services as they are.

**The three false premises, with evidence:**

1. **"The Solana registry is a sound state builder; keep it whole and emit `ChainEvent` at the post-registry `SignalsEvent` site."** CODE: the registry has no deduplication of provider re-deliveries (`registry/mod.rs:4150`, and the daemon says so at `st-indexerd.rs:6462`), while the Helius SDK rewinds 31 slots on every internal reconnect (`helius-laserstream-0.4.1/src/client.rs:133-140`); ingest backpressure is implemented by blocking the provider socket (`laser.rs:964-979`), which causes exactly those reconnects. It runs at `processed` commitment (`laser.rs:290`) with **no reorg un-apply anywhere** — forked-slot trades persist in counters, holder balances, the Redis snapshot and ClickHouse forever. Every trade clones the whole 71-field card outside any lock and commits with a 12-field max-merge, so price and reserves are last-writer-wins across four ingest lanes and five reconciler writers (`registry/mod.rs:4213-4249, 5362-5402`). A log emitted *after* this registry inherits duplicates, lost updates and forked events. It would be a durable record of a corrupted fold, not of chain facts.

2. **"The EVM lane already has a watermark, `eth_getLogs` heal walks and reorg detection via `newHeads`; it lands as-is."** CODE: there is no EVM daemon. `evm-probe` is a bounded one-shot pass re-run by a shell loop (`scripts/evm-probe-loop.sh:14`); there is no `newHeads` subscription, no reconnect, no reorg handling (`RawLog.removed` is parsed and never read; `build_tombstone` is called only from its own tests; `ST_EVM_SAFE_DEPTH` is parsed and unused), and heal ranges are *recorded* into the watermark but nothing ever reads or walks them — one run logged 24,274 unscanned blocks. The lane is a 7,000-line probe with a good schema, not a pipeline.

3. **"Bot execution is exactly-once via Postgres claims and `swap:idem`; a replayed `buy_signal` cannot double-buy."** CODE: `swap:idem` does not exist in st-sniper or st-engine (it is st-api's manual-swap key); buys have **no** durable claim (only sells do, `bot_sell_claims`); buy guards are in-RAM (`open_positions`, `rebuy_guard`, an in-memory contention map). A process death between submit and confirm leaves a landed buy with no row, and a restart can re-buy the same mint. Giving this engine a *replayable* input without first adding a durable buy intent turns replay into double spending.

**What else the review found that changes the plan:**

- The scaling axis is mis-identified for one important case. PROD: a single mint peaks at ~92 trades/s (5,530/min) and the busiest mint is 0.68 % of daily trades. "Hot token" on Solana is a **subscriber-skew** problem (one room, many viewers), not an event-skew problem; the first proposal's hot-token section treats it correctly for the relay tier but the indexer's per-mint structures are where a 100× hotter token actually breaks today (one lane per mint, an uncapped 24-hour window ring per mint).
- The bot engine's internal broadcast is losing ~22 % of emitted events before classification (PROD: 1.9 k/s lagged, 238 M lifetime; 32.4 M `queue_full` drops), including money-truth events, and 404 of 446 bot tasks are **paper** bots that share every hot path with the 42 live ones. Isolating paper from live is a bigger, cheaper win than any transport change.
- The first proposal's NATS rejection is based on a claim that is no longer true (async-nats bounds core subscriptions at 65,536 messages and drops on overflow; JetStream pull consumers bound by count and optionally bytes), and its "one Redpanda broker now" plan is documented dev-only with write-caching that acks before fsync. The Kafka-protocol choice can still stand — on ecosystem grounds — but not for the stated reasons and not as a single broker.
- The reorg model in the proposal ("`Retract` when the slot ledger judges a slot dropped") references a ledger that does not exist and ignores that LaserStream carries true fork semantics for only ~20 minutes (CONFIRMED). Alpenglow activation begins 2026-09-28 and collapses Solana finality to ~150 ms, so the reversible-tail depth must be a per-chain runtime parameter.
- The proposal's `Retract`-as-tombstone on `pulse.trades` does not propagate to the eight additive `AggregatingMergeTree` materialized views; candles and rollups would still count forked trades. `ReplacingMergeTree` tombstones fix the fact table, not the folds.

**Maturity (0–5) of the platform today:** ingestion 2, event transport 1, storage 2, state management 1, WebSockets 2, bots 1, APIs 2, multi-chain 0, multi-region 0, reliability 1, observability 3, disaster recovery 1, data correctness 1, cost efficiency 2 (§3.4 explains each).

**Recommended architecture in one paragraph (§28 has the full design).** Per-chain **adapters** emit a canonical `ChainEvent` at the *decode* boundary — before any state — with a chain-agnostic envelope `(chain, height, hash, parent, commitment ∈ {provisional, confirmed, final}, step ∈ {NEW, UNDO, IRREVERSIBLE}, event_id, cursor, producer_epoch)`, dedupe by `event_id` over a recent-height ring, and track finality from the provider's slot/head signals. Events go to a **3-broker Redpanda Community cluster (RF=3, arm64, local NVMe)** — or Azure Event Hubs Premium if the team prefers zero broker operations — one topic per chain keyed by token, plus one control topic per chain, with UNDO markers written to every partition of the affected height. A **state builder per chain** (Solana: the existing registry's decoders and card math, wrapped as a log consumer with an idempotent, fork-aware apply path) folds events into cards, boards, rooms and windows, checkpoints to local disk, and publishes **versioned diffs** to the in-region Redis Pub/Sub leaf that stateless WebSocket relays fan out. A **ClickHouse sink** per chain writes a `(chain, token, block_time, height, tx, idx)`-keyed `ReplacingMergeTree(ver, is_deleted)` fact table with per-batch dedup tokens, and repairs affected candle buckets on UNDO. **Bots** are a separate consumer group with an interest index, a two-lane actor per bot (positions and manual commands ahead of discovery), a durable buy-intent row before every submit, and paper bots in their own deployment. **Edges** receive a compressed mirror of derived frames only. **Postgres** stays the single global money ledger. Nothing in this architecture requires a rewrite; it requires fixing the apply path before making it durable.

**Build order (§30):** P0 is not the broker. P0 is (a) dedupe + fork-aware apply in the Solana adapter, (b) a durable buy intent in the bot engine, (c) paper/live bot isolation, (d) the three already-merged fan-out flags. The log comes second, so that what it records is true. The EVM lane must be rebuilt as a daemon on the same adapter contract before it is called "landed". Multi-region and per-chain ClickHouse sharding are trigger-gated and should not be built in 2026.

**Answer to the primary question (§31, in full):** if starting today with the ambition to match the leading multi-chain terminals at 100× traffic, the decisions to make *now* are the boundaries, not the boxes: (1) a chain-agnostic event envelope with finality steps, (2) events and state on different transports with per-consumer cursors, (3) `(chain, address)` identity in every key from the first multi-chain commit, (4) effectively-once by `event_id` everywhere and exactly-once only at the Postgres order intent, (5) reduction once at the state builder and byte-copy fan-out after it, (6) a chain has one home region, (7) paper and live money paths never share a process. Everything else — the specific broker, the number of ClickHouse shards, the number of regions — is a capacity decision that can be made later without a rewrite *if* those seven hold.

---

## 2. Product Requirements

The platform competes with GMGN, Axiom, BullX, Photon and Trojan. §7 documents what those products demonstrably do; this section states what that implies for the data platform, so every later section can be checked against it.

### 2.1 Functional surface (must exist per chain)

| Capability | Freshness the product needs | Correctness the product needs | Evidence that competitors deliver it |
|---|---|---|---|
| Token discovery (new / near-completion / completed lifecycle) | < 500 ms from chain to screen | provisional is fine; must self-correct | GMGN three-stage trenches on ~10 chains (CONFIRMED, gmgn-skills); Axiom Pulse rooms `new_pairs` (CONFIRMED, reverse-engineered SDK) |
| Price / market cap / liquidity / holders per token | ≤ 1 s tick, conflated | eventually correct within seconds | Axiom `/price-feed/{mint}`, per-token WS room; Birdeye 1 s candles |
| Trades tape per token | per trade, bounded window | bounded loss acceptable, gaps visible | room `<mint>` (Axiom) |
| Candles 1 s … 1 d with arbitrary `from` | seconds | must be rebuildable from facts | GMGN 30 s klines with arbitrary `from` (CONFIRMED) ⇒ full retention since creation |
| Wallet intelligence (smart money, KOL, bundler, insider, dev history, first-N buyers) | near-line (minutes) joined onto the hot path | high | GMGN label set (CONFIRMED) |
| Wallet tracking / copy-trade | < 1 s | per-signature dedupe, no double mirror | GMGN "zero-latency" alerts; Axiom `v:<wallet>` rooms |
| Bot signals and execution (sniper, TP/SL, trailing, migration snipe, dev-sell) | tens of ms in, ~1 s out | **money: effectively-once decisions, exactly-once orders** | all five products |
| Historical analytics (PnL, holder history, leaderboards) | minutes | correct after finality | all five |
| Multi-chain in one account and one UI | — | chain-qualified identity everywhere | GMGN, Bloom (both list Robinhood Chain and Arc) |
| Chain expansion cadence | weeks after a chain launches | — | GMGN/Bloom onboarded Robinhood Chain within weeks of its 2026-07-01 mainnet (CONFIRMED) |

### 2.2 Non-functional envelope (measured today, targets at 10×/100×/1000×)

PROD, Solana only, 2026-09-10:

| Quantity | Today (7-day, 1-minute resolution) | 10× | 100× | 1000× |
|---|---|---|---|---|
| Handler updates (parsed events) | p50 526/s, peak 1,279/s | 5–13 k/s | 50–130 k/s | 0.5–1.3 M/s |
| Trade rows | ~231/s avg (20.0 M/24 h), peak minute 577/s | 2.3 k/s avg, 5.8 k/s peak | 23 k/s avg | 230 k/s |
| Distinct mints traded / 24 h | 68,804 | 690 k | 6.9 M | 69 M |
| Peak trades on one mint | 92/s (5,530/min) | 920/s | 9.2 k/s | 92 k/s |
| Share of daily trades on the busiest mint | 0.68 % | same skew | same skew | same skew |
| Registry cards in RAM | ~341 k (12.9 GB pod working set) | 3.4 M | 34 M | 340 M |
| WS bus ingest per pod | ~1.0 k msg/s (pulse 343, price 266, bots 176, rooms 170, wallet 33) | 10 k/s | 100 k/s | 1 M/s |
| Bot fleet | 446 tasks (42 live, ~404 paper), 41 open positions | 4.5 k | 45 k | 450 k |
| Bot events published | 7.7 k/s | 77 k/s | 770 k/s | 7.7 M/s |
| ClickHouse `pulse.trades` | 1.38 B rows, 219 GiB, ~2.85 GiB/day | 28 GiB/day | 285 GiB/day | 2.85 TiB/day |
| Helius LaserStream | 13.0 TB/mo uncompressed, 142.8 M credits (67 % of a 200 M plan, plan at 106 %) | — | — | — |

Two facts about the envelope govern the design and both are absent from the first proposal's framing:

- **1000× cannot come from Solana.** 1.3 M parsed events/s is several times Solana's total non-vote transaction rate. The first proposal says this correctly. The consequence it does not draw: the ingestion tier is bounded per chain by the chain, so the only per-chain scaling question is *isolation with linear cost*; the tiers that must scale super-linearly are **fan-out** (sessions × subscriptions) and **bots** (bots × interested events), and those scale with users, not with chains.
- **Event skew on Solana is mild; subscriber skew is not.** The busiest mint is under 1 % of trades and peaks under 100 trades/s. A viral token is a room with 100 k viewers receiving the same ~2 KB frame, not a partition receiving 10 k events/s. The system must be designed for "one key, many readers" before "one key, many writes". (Robinhood Chain and Base at launch may invert this for a single launchpad; the design has to tolerate both, but Solana data says which to optimise first.)

### 2.3 Consistency classes the product needs

| Consumer | Class | Rationale |
|---|---|---|
| Board / discovery / price on screen | latest-wins, provisional, self-correcting within seconds | users accept a flicker; they do not accept a 30 s stale board |
| Trade tape | bounded window, gaps visible | a missed tape row is cosmetic |
| Candles and history | correct after finality; provisional bars may be revised | charts are re-read |
| Bot **decisions** | effectively-once per `event_id`, ordered per token, at-least-once delivery | a duplicate decision is harmless only if execution is guarded |
| Bot / user **orders** | exactly-once per intent, durable before submit | money |
| Wallet tracking alerts | at-least-once, idempotent by `(wallet, signature)` | duplicate alert is annoying; missed alert is a product failure |
| Notifications, gamification, analytics | at-least-once, idempotent sink | |
| Positions and ledgers (Postgres) | strongly consistent, single writer | money |

These classes appear again in §12 (state), §16 (bots), §20 (delivery semantics) and §23 (correctness vs freshness). The first proposal's §5 table is compatible with them; its implementation sections are not, for the reasons in §4.

---

## 3. Existing Architecture Assessment

### 3.1 What the system actually is (traced, not diagrammed)

The brief's diagram (`LaserStream → st-indexer → ClickHouse → Redis → st-ws/st-botd`) is wrong in three ways that matter. ClickHouse is not upstream of Redis; they are parallel sinks of one in-process broadcast. The indexer is not only an indexer; it is also the public read API that the browser calls directly. And Redis is not one thing; it is five.

```
Helius LaserStream (ONE gRPC subscription, commitment = processed, 15 venue programs + up to 50k tracked wallets in account_include)
  │  helius-laserstream SDK: replay:true, rewinds tracked_slot−31 on every internal reconnect   (SDK client.rs:133-140)
  ▼
st-indexerd (one pod, 6–7 cores, 12.9 GB working set, leader lock in Redis, loser exit(70))
  ├─ laser.rs router → 4 parse lanes, bounded mpsc(4096) each; FULL LANE ⇒ send().await ⇒ the gRPC socket stops being read   (M:laser.rs:1532-1557)
  ├─ 13+ per-venue re-walks of every transaction on the lane thread
  ├─ TokenRegistry: DashMap<String, Arc<TokenState>> ~341k cards; per trade: clone whole 71-field card, fold, 12-field max-merge commit; NO dedupe; NO un-apply
  │     ├─ WindowTracker per mint: 24 h VecDeque of trade points, no count cap
  │     ├─ HolderLedger: per-mint wallet maps, 3 full scans per trade for pro/smart/KOL counts
  │     ├─ 1 Hz Discover ranker + 1 s snapshot dirty-walk + 30 s sweeps + 600 s recompute_all_cards: full by_mint walks
  │     └─ tokio::broadcast(16_384) of PulseEvent{ Arc<TokenState> }  ← lag = silent loss, pins ~160 MB of cards
  ├─ ClickHouse writer: mpsc(100k) try_send → batches 5000 rows / 1 s, 3 retries with insert_deduplication_token, then "lost to the gap healer"
  ├─ Redis snapshot: gzip-JSON per card into HASH registry:snapshot, 1 s incremental, hourly full rewrite, Lua-fenced on indexer:leader
  ├─ Redis Pub/Sub: pulse:events (every trade, keyframed to price delta), signals:trades (every trade, ~100-field JSON), room:events (250 ms coalesced msgpack per watched mint), board:pulse (100 ms ticks + 10 s snapshot), grpc:wallet:* (1 RTT per event), chain:blockhash
  ├─ HTTP read plane on a 1-thread runtime: /pulse/*, /discover/*, /search, /terminal/{mint}/* ← the BROWSER calls this directly (st-api makes zero calls to it)
  ├─ ~20 reconcilers/backfills (RPC, DAS, ClickHouse) on the ingest runtime, writing cards concurrently with the lanes
  └─ tee: raw SubscribeUpdate re-broadcast on :50052, no auth, no TLS, no replay
                                                                                                    
Redis (one pod, AOF off, RDB every 900 s, noeviction, 2 GB cap, no auth, no replica; 1.42 GB used, 91 clients, 31 channels)
  = bus (pub/sub) + state (registry:snapshot ≈ 350–480 MB) + locks (6 leader keys, Lua fences) + queue (botcmd stream, PEL) + idempotency (swap:idem) + rate limits + money headroom (walletfree Lua ledger)

st-ws-server ×2–3 (stateless): every pod subscribes to every channel through redis-rs get_async_pubsub() = UNBOUNDED queues; /pulse = board relay, refcounted bytes, O(F)+O(S); /ws = per-event walk of ALL sessions on the pod, O(F×S), no subscription index
st-botd ×1 (hard-locked): signals:trades → JSON parse → broadcast(4096) → per-bot forwarder deep-clones EVERY frame for EVERY bot → per-bot mailbox(256) shared by discovery, exits and manual sells → in-RAM buy guards, PG sell claim → bots:events (7.7k/s; internal broadcast(1024) lags 1.9k/s)
st-api ×2: Postgres money/identity; reads registry:snapshot for prices; runs price_publisher (pulse:events → price:updates, 1 awaited PUBLISH per trade), an embedded /ws, copy-trade engine that only paper-logs, ~12 leader-gated writers on an unfenced SET NX
ClickHouse ×1 (24.8, 24 GiB, P20 + Blob cold): pulse.trades ORDER BY (slot, signature, event_index) 1.38 B rows / 219 GiB; 8 additive AggregatingMergeTree MVs; no Keeper, no replication, backup sidecar drifted from the running pod
Postgres (Supabase): money, identity, one row per tracked-wallet trade; no chain column anywhere
```

(CODE refs: indexer `laser.rs`, `registry/mod.rs`, `persistence/{clickhouse,snapshot}.rs`, `fanout/*.rs`, `tee/`, `http_server.rs`; WS `redis_bridge.rs`, `manager.rs`, `pulse_relay.rs`; bots `bot_engine.rs`, `events.rs`, `control.rs`; api `price_publisher.rs`, `leader.rs`, `swap_idempotency.rs`; manifests `k8s/frankfurt/**`. Line numbers in the per-crate audit files are from the 2026-09-01 tree; the findings this document leans on were re-verified against `origin/main @ 35c5c31f0` and are marked `M:` where the line differs.)

### 3.2 Where each brief question lands

| Brief question | Answer (CODE/PROD) |
|---|---|
| Where data enters | One LaserStream gRPC subscription at `processed` (`M:laser.rs:717`); a second LaserStream connection for holder accounts (`holder_stream.rs`); Alchemy WSS one-shot probes for Robinhood Chain (testing only). |
| How it is parsed | Per-venue instruction/log parsers, 13+ passes per tx; canonical in-memory `TradeEvent` with identity `(slot, signature, event_index)` where `event_index` is a per-venue base + position (bases collide for CPMM and DAMM-v1: both 14000). No instruction/inner index. |
| How events are represented | Three shapes: `TradeEvent` (parser), `TradeRecord` (ClickHouse row, 6 Strings), `PulseEvent::Trade{ Arc<TokenState> }` (fan-out carries the *whole card*, ~3.4 kB JSON). No chain id in any of them. |
| What is written to ClickHouse | ~20 tables; trades/transfers/creates/graduations + holder/cohort/coverage ledgers; MVs fold candles and rollups from raw inserts. |
| What is written to Redis | The registry itself (gzip-JSON per card), leader keys, six pub/sub firehoses, address books, the bot control stream, caches, idempotency, rate limits, money headroom. |
| Redis role | All five: cache, state store, event bus, queue, coordination. "Accidental message broker" and "database as event bus" both apply. |
| How st-ws consumes | Every pod, every channel, unbounded redis-rs queues; refcounted frames; `/ws` walks all sessions per event. |
| How st-botd consumes | `signals:trades` pub/sub (no replay, no event id), full JSON parse, deep clone per bot, O(frames × bots). |
| How st-api queries | Postgres for money; Redis `registry:snapshot` HMGET for prices; ClickHouse only for `wt.*` and identity lookups plus service-token-gated AI scans; it never calls the indexer over HTTP — the browser does. |
| Serialization | JSON (pulse, signals, bots, board), msgpack (rooms), gzip-JSON (snapshot), raw protobuf (tee). Protobuf nowhere on the app path. |
| Batching | ClickHouse 5000/1 s; pulse pipeline ≤128; room pipeline ≤256; `grpc:wallet:*` and `trenches:row_update:*` 1 RTT per event; `price:updates` 1 awaited PUBLISH per trade. |
| Retry | ClickHouse 3 retries with dedup token then drop-to-healer; Redis publishes warn-and-drop; bot control XACKs on error (no retry). |
| Concurrency | 4 ingest lanes + ≥5 reconciler writers on one map with a documented lost-update race; std RwLock sorted indexes shared with the read runtime; `/ws` fan-out on one task per channel. |
| Hot keys | `registry:snapshot` (one hash, 350–480 MB, rewritten every second); `indexer:leader`; `gate_tally` DashMap hit 16× per frame by 446 bot tasks; the paper executor's single `StdMutex` for ~404 paper bots. |
| Fan-out | Four "every trade" fan-outs (`pulse:events`, `signals:trades`, `room:events` for watched mints, st-api `price:updates`) plus per-user bot channels; `/ws` O(F×S). |
| Failure handling | Broadcast lag = silent loss with a throttled `resync`; ClickHouse failure = drop to healer; Redis loss = leader suicide + cold boot; bot broadcast lag = 22 % of events lost class-blind. |

### 3.3 Architectural smells found (brief §27), each with evidence

| Smell | Present? | Evidence |
|---|---|---|
| Distributed monolith | **Yes** | One process ingests, folds state, serves HTTP, publishes six buses, runs 20 reconcilers; every other service depends on its in-RAM shapes (`WindowVolsWire` is a "hand-maintained field-for-field mirror", `signals.rs:107-116`). |
| Redis as accidental message broker | **Yes** | Five firehoses with no replay, unbounded client queues (two OOM incidents on record), dead channels still subscribed. |
| Database as event bus | **Yes (indexer ↔ st-api)** | st-api's only view of prices is the indexer's Redis snapshot hash; the bot engine's positions are re-priced from the registry via `signals:trades` ("a forbidden dependency", `bot_engine.rs:5228-5234`). |
| Kafka as dumping ground | N/A yet | The first proposal risks it (`notify`, `analytics`, `posthog`, `rt.*`, `control`, `wallet` topics from day one; §9). |
| Synchronous coupling | **Yes** | Browser → indexer HTTP read plane on a 1-thread runtime; bots hold a Postgres round trip on every sell; `/terminal/{mint}/holders` constructs a new ClickHouse client per request. |
| Excessive fan-out | **Yes** | Every trade → 4 channels → every WS pod; every frame → every bot; same tape delivered twice (`terminal_trade` pulse frames + room `Trades` frames). |
| Shared bottlenecks | **Yes** | One indexer lane per mint; one `room:events` subscriber task per pod holding DashMap guards during O(S) walks; one ClickHouse admission queue for ~8 background callers. |
| Global locks | **Yes** | `std::sync::RwLock` sorted indexes shared by ingest and read runtimes (writer-preferring); relay `fan_out` under the write lock; paper AMM `StdMutex`. |
| Hot partitions / hot keys | **Yes** | `registry:snapshot`; hot mint = one lane + one uncapped window ring. |
| Cross-region chatter | Not yet | Nothing is multi-region; the tee is plaintext, unauthenticated, no replay. |
| Replay impossibility | **Yes** | No consumer can ask for "events since X"; LaserStream 24 h (fork-true for ~20 min); EVM lane none. |
| Unclear ownership | **Yes** | `price:SOL_USD` written by both st-api and the indexer; board membership had no single owner (rev 5 review P0-1); `chain:blockhash` key literal duplicated. |
| Duplicated state | **Yes** | Registry RAM ↔ Redis hash ↔ ClickHouse counters (raise-only, `gap_heal.rs:51-55`) ↔ bot `pool_states`. |
| Unclear source of truth | **Yes for market state** (registry, but it is neither deduped nor fork-aware); clear for money (Postgres). |
| Circular dependencies | Partial | indexer → Redis → st-api → `wallets:control` → indexer filter; st-api → botcmd → botd → bots:events → st-api. |
| Hidden backpressure | **Yes** | Lane full ⇒ provider socket blocked ⇒ provider disconnect ⇒ SDK rewind ⇒ duplicates into a registry with no dedupe. This is a positive feedback loop: slow parsing inflates counters. |
| Implicit ordering | **Yes** | Per-mint order not guaranteed once tx routing is on (aggregator txs pinned to lane 0); `ingest_slot` is a cross-lane `fetch_max`; ClickHouse rows are not slot-ordered but boot replay assumes it. |
| Missing idempotency | **Yes** | No event id on `signals:trades`; per-bot dedupe is a 256-key ring; buy path has no durable claim. |
| Missing schema versioning | **Yes** | No versioned wire schema; pub/sub payloads are hand-mirrored structs; `proto:2` on `/ws` is the only version field. |
| Chain-specific logic leaking downstream | **Yes, total** | Bare base58 mints in every Redis key, PG column, ClickHouse sort key, WS envelope, backlog key; framing sniffers rely on base58 not containing `|`, `{`, `*`. |

### 3.4 Maturity assessment (0 = prototype … 5 = world-class)

| Area | Score | Why |
|---|---|---|
| Ingestion | **2** | Production-proven on one chain at ~1 k ev/s with bounded lanes, gap healing and a coverage ledger; but processed-only with no dedupe, no fork handling, provider-socket backpressure, and one lane per mint. Not 3 because correctness under reconnect is wrong, not just slow. |
| Event transport | **1** | Fire-and-forget pub/sub, no replay, no event ids, unbounded client buffers that have OOM'd twice, four duplicate firehoses. "Early production" is generous. |
| Storage (ClickHouse) | **2** | Real MergeTree design with dedup tokens, tiering, profiles, a shed ledger; but slot-first sort key on the hot table, additive MVs that double-count on re-insert, no replication, backups drifted, cold tier op-priced incidents. |
| State management | **1** | The registry is the only market state, it is not deduped, not fork-aware, races its own reconcilers, persists to a non-atomic Redis hash with AOF off, and rebuilds "from ~0 cards" on loss. |
| WebSockets | **2** | `/pulse` is a genuinely good design (refcounted frames, ring + snapshot, epoch/tick clock, O(1) per slow client). `/ws` is O(F×S) with no subscription index, unbounded ingest, a conflation key that loses candle closes, guests admitted with no caps. |
| Bots | **1** | Money-safe on sells only; buys unguarded across restart; O(frames × bots); one mailbox for exits and discovery; 22 % class-blind event loss; paper and live share every path. |
| APIs | **2** | Clear separation of money (Postgres) from market data; leader-gated writers; but an unfenced leader, fail-open idempotency and rate limits, the browser coupled to the indexer's 1-thread read runtime. |
| Multi-chain | **0** | No chain id in any type, key, column or envelope; the EVM lane is a one-shot probe with zero shared code. |
| Multi-region | **0** | Every stateful component is a singleton in one region; the only cross-site primitive is an unauthenticated plaintext tee. |
| Reliability | **1** | Leader loss = process exit; Redis is a liveness dependency for a service that does not need it for ingest; every deploy of st-botd is a multi-minute engine outage (sequential spawn of 446 bots, `Recreate`); readiness probes are TCP. |
| Observability | **3** | Excellent: 72 `ws_*` metrics, per-stage pulse histograms, dead-man switch, Loki, Tempo, alert bridge to Linear; the gaps are per-room/per-key hot-spot gauges and a `signals:trades` frame-age gauge. The strongest area. |
| Disaster recovery | **1** | ClickHouse backup sidecar present in the manifest, absent on the running pod (drift); Redis RDB every 15 min; registry recovery = Redis hash + ClickHouse replay bounded by TTL; no runbook-tested restore. |
| Data correctness | **1** | Counters inflate on reconnect, forked slots persist, MVs double-count, `event_index` bases collide, two leaders in the step-down window double-fold rollups. |
| Cost efficiency | **2** | Helius plan at 106 %; ~90 % of bot CPU is paper bots; every WS pod ingests everything; but the team has already found the big levers (cold-tier discipline, tee instead of second feed, arm64). |

**Overall: an early-production single-chain system with a world-class observability layer bolted onto a state core that is not yet correct.** The scores that must move before multi-chain are data correctness, state management and event transport — in that order — because everything built on top of a wrong fold is wrong at scale too.

---

## 4. First Architecture Proposal Assessment

This section takes the first proposal's decisions one by one and states for each: correct / partially correct / wrong, with the evidence. The proposal's own tags (PROD/CODE/DECISION/ASSUMPTION/FUTURE) are honoured; where it tagged something CODE and the code disagrees, that is called out.

### 4.1 The verdict paragraph (§0) and the "missing layer" thesis (§1)

**Partially correct.** "The platform does not have a broker problem; it has a missing durable, replayable record" is true and well measured (Redis 0.11 cores today). But the diagnosis stops one layer too high. The missing layer is not only durability; it is **a correct fact stream**. Adding a durable log downstream of a fold that duplicates and never un-applies gives durable, replayable wrong data. The proposal's own P0-1 ("no durable normalized-event log") must be preceded by a P0-0: "no deduplicated, finality-aware normalized events exist anywhere, durable or not."

### 4.2 "The Solana indexer's ingest/decode/registry core does not change" (§1, §7.1, §20 "the Solana registry rewrite (never)")

**Wrong, and this is the most consequential error.** Evidence (all CODE, re-verified on `origin/main`):

- No dedupe of provider re-deliveries in the apply path; the daemon documents it (`M:st-indexerd.rs:7654, 8987`). The SDK rewinds 31 slots on every reconnect. Every `INGEST_QUEUE_SATURATED` event (`M:laser.rs:1556`) makes a reconnect more likely. Counters, volumes and windows over-count after every blip.
- No un-apply of forked slots at `processed` commitment (grep `unapply|reorg|fork|SLOT_DEAD|dead_error` in `crates/st-indexer/src` returns nothing but comments and the blockhash ring). Solana's official guidance: roughly 5 % of processed blocks are not finalized (CONFIRMED, solana.com confirmation guide); explorer skip rates today are 0.1–0.4 % (INFERRED lower bound on fork-out). Either number means forked trades are in production data permanently.
- The registry's apply is copy-on-write of the entire card with a partial max-merge; reconcilers race the lanes (`registry/mod.rs:5364-5371, 5087-5093` acknowledge it).
- O(cards) walks every second (`M:discover.rs:195` `RANKER_INTERVAL = 1s`; snapshot tick 1 s) contradict the phase-2.7 verdict's precondition that "the O(N) work is gone".

The proposal's plan to emit `ChainEvent` "at the existing `SignalsEvent` build site, since that is already every trade, compact, post-registry" (§7.1) is therefore exactly backwards: the emission point must be **pre-registry**, at the decoder, and the registry must become a *consumer* of the deduped, fork-aware stream. The proposal does this for EVM (`state-evm` is "a new, small state builder on canonical events") and refuses to do it for Solana. The refusal is understandable (26 k lines) and wrong: the decoders and card arithmetic can be kept verbatim; what has to change is the ~200 lines around `handle_trade` that decide *whether* an event applies (dedupe, fork status) and the persistence/boot path. §28 shows how without a rewrite.

### 4.3 "The EVM lane already decided … watermark, heal walks, reorg via `newHeads`; land it properly" (§2.3, §7.2)

**Wrong as a statement of fact.** The lane has: a one-shot probe re-run by bash (no daemon), no `newHeads`, no reconnect (`backoff_delay` is dead code), no reorg handling (`removed` parsed and ignored; `block_hash` dropped), heal ranges written and never read, one `INSERT` per 15-minute pass, `value_usd` always 0, zero shared code, zero metrics, zero tracing. The schema (`ReplacingMergeTree(ver)` + `is_deleted`, UInt128, explicit quote asset) is good and should be kept. Everything the proposal says "stays" must be built. The proposal's §2.3 checkmarks ("Correct", "Correct — the sort key lesson was paid for once") are about the *design doc*, not the code, and the proposal tagged them CODE.

### 4.4 Bottleneck ranking (§3)

- P0-1 no durable log: **correct**, but see 4.1 (must be P0 after correctness).
- P0-2 registry persistence in Redis, AOF off: **correct**. Add: the standby does a full ~90 MB HSCAN every 3 s; Redis hit 98.5 % of `maxmemory` on 2026-08-11 and rejected the flush; snapshot flush failures 7 d = 76 k (PROD).
- P0-3 bot engine O(trades × bots): **correct**, understated. PROD adds: 90 % of the load is paper bots; the internal broadcast loses 22 % of emitted events class-blind; one FIFO mailbox delays exits behind discovery frames; buys have no durable guard. The "5.4 cores" figure is not what Prometheus shows today (2.2–3.2 cores, limit 4).
- P0-4 chain-blind identity: **correct**, understated: Postgres has no chain column in any migration; `wt.*` chain keys exist only on the `robinhood` branch; Redis keys are not namespaced on `main`.
- P1-1 every WS pod ingests every channel: **correct but stale** — the per-user twins and board plane were retired as flags on 2026-09-06 (`966a93aa6`) and are hard-on; PROD per-pod `bots:events:*` is now 176/s, not 501/s. Phase 0 as written is already done.
- P1-2, P1-3, P1-4, P1-5: **correct.**
- Missing from the ranking entirely: no reorg handling; no dedupe; unbounded redis-rs pub/sub queues in every consumer (the cause of both OOM incidents); `/ws` O(F×S) fan-out; unauthenticated tee; guests receiving the full firehose on `/ws`.

### 4.5 Principles (§4)

All nine are **correct** and this review adopts them. Two are not followed by the proposal's own later sections: principle 5 ("idempotent by event id, everywhere") is violated by emitting post-registry, and principle 7 ("isolation per plane, per chain, per consumer group") is violated by keeping paper and live bots in one process.

### 4.6 Data model (§5) and event schema (§8.4)

**Partially correct.** The six classes and the "a client away 30 min gets a snapshot; a bot away 30 min gets 30 min of events" rule are right. The `ChainEvent` proto is missing the fields that make it fork-safe and chain-agnostic:

- `Finality` as a static enum on the event is insufficient; the industry pattern (Firehose, reth ExEx, Goldsky) is a **step** (`NEW | UNDO | IRREVERSIBLE`) plus `height`, `hash`, `parent_hash` and a **cursor**, so consumers can roll back *a range* and resume *from a fork*. A `Retract` body per event is the wrong granularity for Solana, where a fork invalidates every event in a slot; the UNDO must be per `(chain, height)` and reach every partition.
- `event_id` as `(slot, signature, instruction_index, inner_index)` is right in spirit; today's `event_index` is a per-venue base with a known collision (CPMM/DAMM-v1 both 14000). The id must be minted at the decoder from the instruction path, not from a venue table.
- Protobuf via `prost` is a defensible choice (typed, compact, evolvable); the justification the brief asks for: ~400 B/event × 1–10 k/s is trivially cheap in any format; the value of Protobuf here is *schema discipline and forward-compatible evolution across five consumers in two languages* (Rust and the Python st-ai service), not bytes. JSON stays acceptable on the human-facing board plane; msgpack stays on rooms. (§11.)

### 4.7 Proposed architecture (§6), boundaries, topics (§8)

**Largely correct** with these corrections:

- `evt.{chain}.market.v1` partition key `(chain, token)` with 64 partitions reusing `partition.rs` (`u64(mint[..8]) % 64`): fine for ordering; but UNDO-per-slot must be written to **all** partitions and consumers must buffer a slot's events until `SlotSealed` if they need slot-atomic application (bots do not; the state builder does for holder balances). §11.
- `evt.{chain}.wallet.v1` dual-emitted "for tracked/bot wallets only": premature. Wallet interest is served today by `account_include` on the provider filter; a wallet topic is a second copy of the same trades. Defer; derive wallet feeds from the market topic with a consumer-side wallet index until measured otherwise (§27).
- `rt.{chain}.board.v1` / `rt.*.snap` on the log "only for edges": defer with the edge region. When an edge is built, a NATS leaf/mirror or a Redpanda Connect kafka→kafka pipeline moves 37–100 KB/s; the topics are a detail of that phase, not of this design.
- `bot.events.v1` durable output: **correct and needed now** (money-truth events are being lost today).
- Topics `notify`, `analytics`, `posthog` consumer groups on day one: dumping-ground risk; add when a consumer exists.

### 4.8 Redis design (§9)

**Correct**, including "never replicate cross-region" and removing the registry snapshot. Two additions: (1) every consumer must move off `redis::aio::PubSub` (still `unbounded_channel()` in redis-rs 1.7, CONFIRMED) to the RESP3 push path with a bounded `mpsc::Sender` (added in 0.29; the workspace is on 0.27, `M:Cargo.toml:142`) — this is the actual fix for the OOM class and the proposal does not mention it; (2) `botcmd:{region}`'s consumer XACKs on error (`control.rs:742-749`), so "exactly the right tool" is only true once the consumer stops acknowledging failures.

### 4.9 ClickHouse design (§10)

- One cluster per region, DB family per VM type, shard on trigger: **correct.**
- "Complete the mint-first re-key (`trades_v2`)" as the way to fix per-token reads: **partially correct.** The log changes the calculus: with a replayable stream, a new table can be populated by a second sink from the log plus a one-time backfill from the old table, with no `EXCHANGE TABLES` ceremony on the live table. The re-key should happen *through* the sink, not before it.
- `Retract` as a tombstone on `ReplacingMergeTree`: **incomplete.** Eight MVs are additive `AggregatingMergeTree` fed by raw inserts (`history_heal.rs:20-30` documents the double-count). A tombstone never reaches them; candles, rollups and `mint_daily` keep the forked trade. UNDO must trigger a bounded bucket rebuild (§13, §19).
- "Native Kafka engine not used for money-path tables": **correct** (ClickHouse docs: at-least-once, needs `fsync_after_insert`, CONFIRMED).

### 4.10 WebSocket design (§11)

**Correct for `/pulse`, wrong about `/ws`.** The proposal assumes rev 5 makes per-session cost "one refcounted byte slice per tick". That holds for the board relay. On `/ws` every room, pulse and typed event walks every session on the pod (`M:manager.rs:2857, 2943, 3040, 3340`). The hot-token cost is O(F×S) per pod, on one task, under DashMap guards. The rev 5 review asked for a subscription index at ~300 sessions; it was not built. Also: the proposal's "admission stays stateless JWT; per-user caps move to Cloudflare when needed" leaves production `/ws` admitting guests with no caps and 64 MiB inbound frames today.

### 4.11 Bot design (§12)

**Right shape, wrong precondition.** Interest index, per-bot actor with lanes, sharding by user, durable outputs, fenced lease: all correct. But "a decision that would execute re-checks Postgres (existing claims), so a replayed buy_signal cannot double-buy" is false — there is no buy claim. Replay must not be enabled for live bots until a durable buy intent exists (§16). And the design should split paper bots out before sharding live ones: 404 of 446 tasks are paper.

### 4.12 Multi-region (§13), failure model (§14), backpressure (§15), semantics (§16)

- Multi-region: **correct** (home per chain, edges relay derived frames, mutations proxy home, no cross-region Redis). Add the cost correction from §23: the "$5–15 egress" line omits client-facing WS egress, which dominates.
- Failure model: **mostly correct once the log exists**, but two rows are wrong today and stay wrong under the proposal: "Reorg → `Retract` → state builder un-applies" (no such path; §19) and "Bot shard crash → replays from per-bot offsets, dedupes, execution guarded by PG claims → none lost" (buys are not guarded).
- Backpressure: **correct in shape**; the proposal misses that the adapter's *only* current overflow policy is blocking the provider, and that the log's producer must sit *between* the decoder and the registry so that a slow registry never blocks the socket (§22).
- Semantics: **correct table**, wrong facts in two cells (bot execution "exactly-once per order — Postgres" applies to sells only; "Log → state builder effectively-once because the registry replaces `Arc<TokenState>` per mint" is not idempotence, it is last-writer-wins).

### 4.13 Technology selection (§18)

- Redpanda for the log: **defensible on ecosystem grounds**; the stated reasons need repair. "1 broker on dataarm8 now": **reject** (dev-only, write-caching acks before fsync, single node froze for 13 min on 2026-08-02). "NATS rejected: async-nats pre-1.0 with unbounded-by-bytes buffers": pre-1.0 is true (0.50.0), unbounded is **false** (65,536-message bound with drop; JetStream pull bounded by count and bytes) — and it is *better* bounded than the redis-rs path the platform uses today. §9.
- Redis Streams rejected as the log: **correct** (RAM-bound; async replication can lose acked writes, CONFIRMED).
- Kafka/Redpanda rejected as the WS transport: **correct.**

### 4.14 Cost model (§17)

Numbers that check out (CONFIRMED against Azure retail prices): 1 TB Premium = P30 $148.68; 3 × D4ps ≈ $368 compute; 13 MB/s WAN ≈ $1,712/mo. Numbers that do not: "$5–15/mo egress per edge" (ingest only; client WS egress at 1 MB/s is +$229/mo in the US, +$316 in APAC); "$250/mo per new chain" (holds only for a provider-fed chain on a shared plan; Alchemy Flashblocks alone ≈ $326/mo; self-hosting a Base node ≈ $840/mo + L1 RPC); "3 brokers ~$370/mo" omits disks ($230–446). The "stop paying for two full LaserStream copies … saves ~40 % of credits" lever is **unverified**: staging consumes the prod tee at 25 % (an in-cluster copy, zero provider credits); the second LaserStream connection that does cost credits is the holder-account stream, which the proposal does not mention.

### 4.15 Migration plan (§20)

Phase 0 is already done (flags retired 09-06). Phase 1 ("dual-emit at the `SignalsEvent` site") records post-registry data and should be re-pointed to the decoder. Phase 2 enables bot log consumption "paper-only first, then live" — the live step needs the buy intent first. Phase 4 (persistence off Redis + RF=3) is the phase that actually removes the P0-2 coupling and should move earlier. The plan omits: dedupe/fork work, the EVM daemon rebuild, paper/live split, bounded pub/sub consumers, `/ws` subscription index, admission control. §29 gives the corrected sequence.

### 4.16 Provenance

The proposal states it read `main @ 7c567a451`. That commit is 2026-09-01; `origin/main` is 1,046 commits ahead as of 2026-09-10 and production runs `origin/main`. The proposal's Phase 0, its WS ingest numbers and its channel inventory are from the stale tree. Every architecture document for this platform should pin the `origin/main` SHA it read and the date.

---

## 5. Code-Level Findings (ranked)

Severity: **S0** = corrupts money or data now; **S1** = breaks at 10× or under a common failure; **S2** = cost/debt. Each finding names the fix that the recommended architecture (§28) applies.

| # | Sev | Finding | Evidence | Fix in §28 |
|---|---|---|---|---|
| F1 | S0 | No dedupe of provider re-deliveries; SDK rewinds 31 slots on every reconnect; lane saturation blocks the socket and causes reconnects | `M:st-indexerd.rs:7654, 8987`; SDK `client.rs:133-140`; `M:laser.rs:1532-1557` | Adapter dedupe ring by `event_id` over the last N heights; producer between decoder and registry |
| F2 | S0 | No reorg/fork un-apply at `processed`; forked trades permanent in RAM, Redis snapshot, ClickHouse and MVs | grep evidence §4.2; `M:laser.rs:717` | Slot-status tracking (`SLOT_DEAD`, parent), UNDO step on the log, reversible tail in the state builder, bucket rebuild in the sink |
| F3 | S0 | Bot buys have no durable claim; restart between submit and confirm can double-buy; `swap:idem` not in the bot path | grep `swap:idem|try_claim_buy` in st-sniper/st-engine/st-db = none | `bot_order_intents` row with unique `(bot_id, mint, intent_epoch)` before submit; confirmation watcher on boot |
| F4 | S0 | Bot internal broadcast loses ~22 % of emitted events class-blind, incl. `BotTradeOpened/Closed`; no durable backstop | PROD `botd_events_lagged_total` 238 M, 1.9 k/s; `main.rs:145` cap 1024 | Classify before the broadcast; durable `bot.events.v1`; per-class bounded queues |
| F5 | S0 | Two leaders in the step-down window double-fold MVs (dedup token includes writer epoch; ClickHouse writes unfenced) | `clickhouse.rs:3313, 7258-7261`; `leader.rs:37` | Producer epoch on every event; sink drops lower-epoch events; single writer per partition by consumer group |
| F6 | S1 | Every pub/sub consumer in st-ws, st-api, st-botd uses redis-rs `aio::PubSub` = `unbounded_channel()`; two OOM incidents | `redis_bridge.rs:38-65`; `bot_engine.rs:4606`; redis-rs `aio/pubsub.rs` (CONFIRMED still unbounded in 1.7) | Upgrade redis-rs ≥ 1.x, RESP3 push with bounded `mpsc::Sender`, `try_send` + drop + metric |
| F7 | S1 | `/ws` fan-out is O(sessions) per event, no subscription index, on one task under DashMap guards | `M:manager.rs:2857, 2943, 3040, 3340` | Per-key subscriber index (`room → Vec<session>`), fan-out off the subscriber task |
| F8 | S1 | Bot engine O(frames × bots): deep clone per bot per frame, ~4–5 M allocations/s, `gate_tally` global DashMap 16× per frame | `bot_engine.rs:4709, 2628-2650`; `bot_decision.rs:869-1040` | Interest index; evaluate once per (mint, config class); paper bots in a separate deployment |
| F9 | S1 | One FIFO mailbox per bot for discovery, exits and manual sells; 2 s heartbeat competes with the mailbox | `bot_engine.rs:4763-4840, 5337-5399` | Two lanes per actor: critical (positions, manual) drains first |
| F10 | S1 | Registry persistence = 350–480 MB Redis hash rewritten every second, non-atomic, AOF off; standby full-HSCANs every 3 s; leader loss = `exit(70)` | `snapshot.rs:84, 1148`; `M:st-indexerd.rs:7313`; `redis.yaml` | Local checkpoint (redb) + log offset; standby tails the log |
| F11 | S1 | Uncapped 24 h window ring per mint (≈27 GB/day for a 10 k-tps mint); holder scans O(holders) per trade | `window_ring.rs:110-175`; `registry/mod.rs:2938-2946` | Ring-buffered time buckets (fixed 1 s/1 m slots); cached holder-class counters updated incrementally |
| F12 | S1 | O(cards) full-map walks every second (ranker, snapshot) + 30 s/600 s sweeps holding index guards | `M:discover.rs:195`; `registry/mod.rs:10774, 11227, 11319-11386` | Incremental top-N maintenance; dirty set instead of walk; read/write runtime separation with lock-free snapshots |
| F13 | S1 | Per-mint ordering not guaranteed across lanes (aggregator txs on lane 0); `ingest_slot` is a cross-lane max | `laser.rs:809-847`; `registry/mod.rs:2761` | Route by slot then mint within a slot; seal slots with a barrier before publishing `SlotSealed` |
| F14 | S1 | Additive MVs double-count on any re-insert; no tool rebuilds `candles_1s` from trades | `history_heal.rs:20-30`; runbooks | Null-stage table fed only by NEW steps from the sink; bucket rebuild job on UNDO; `candles_1s` rebuildable from the fact table |
| F15 | S1 | `pulse.trades` slot-first sort key; per-mint reads are bloom-pruned scans; re-key never executed | `0001_init.sql:104`; no `trades_v2` object | New fact table keyed `(chain, token, block_time, height, tx, idx)` populated by the sink + one-time backfill |
| F16 | S1 | EVM lane: no daemon, no reconnect, no reorg, heal ranges never walked, one INSERT per pass, no metrics | `evm_probe.rs`, `transport.rs:82-85, 149-232`, `writer.rs:352-362` | Rebuild as `st-adapter-evm` on the adapter contract (§10, §28) |
| F17 | S1 | Production `/ws` admits guests, no per-IP/user caps, no handshake limit, 64 MiB inbound; the hardening work is uncommitted against a stale tree | WS audit §8 | Land admission on `origin/main`; `WS_DENY_GUESTS` for non-FE clients |
| F18 | S1 | Chain-blind identity everywhere: Redis keys, PG columns (no `chain` in any migration), CH sort keys, WS envelopes, backlog keys, base58-dependent framing | §3.3 | `(chain, address)` in every key; envelope with explicit length-prefixed ids |
| F19 | S2 | Four "every trade" fan-outs + duplicate tape on two lanes + `price:updates` triple hop + st-api embedded `/ws` + dead `grpc:*`, `token:*`, `birdeye:sub_ref` subscriptions | §3.2 | Retire `price:updates` and st-api `/ws`; one tape lane |
| F20 | S2 | Tee is plaintext h2c, unauthenticated, no replay | `tee/server.rs` | Replace with a log mirror; keep the tee for parser CI only, behind mTLS |
| F21 | S2 | Boot spawns 446 bots sequentially with ~5 PG queries each under `Recreate`; every deploy is a multi-minute engine outage | `bot_engine.rs:2434-2442`; `st-botd.yaml:15-17` | Batch load; warm standby with fenced lease |
| F22 | S2 | `event_index` base collision CPMM/DAMM-v1 (14000) | `st-indexerd.rs:4760, 5010` | `event_id` from instruction path |
| F23 | S2 | Backups: sidecar in manifest, absent on the running StatefulSet | `clickhouse.yaml:1565` vs final storage doc §1.1 | Restore drift; test restore quarterly |
| F24 | S2 | `botcmd` consumer XACKs on error; failed manual money commands are dropped | `control.rs:742-749` | ACK only on success; dead-letter stream |

Findings F1–F5 are the reason the log cannot be "phase 1". They are also cheap relative to the log: F1 is a dedupe ring; F3 is one table and one insert; F4 is moving a match statement; F5 is one comparison in the sink.

---

## 6. Industry Research

What follows is the evidence base the rest of this review measures the platform against. Every item is CONFIRMED at the URL in §33 unless tagged otherwise. The full research notes (with quotes) are in the review's companion files; this section keeps the facts that change a decision.

### 6.1 Blockchain data platforms: the five decisions they all converge on

| Decision | Firehose / Substreams (The Graph) | Goldsky Mirror | Envio | SQD | Ponder | Dune |
|---|---|---|---|---|---|---|
| Layered pipeline raw → decoded → derived → sinks | Reader → Merger → Relayer → Firehose gRPC → Substreams modules → sinks | Redpanda topics per dataset → Flink SQL → ClickHouse/Postgres/Kafka | HyperSync (Arrow batches) → HyperIndex handlers → Postgres | Parquet lake + hot blocks → Portal → squid | RPC cache (`ponder_sync`) → indexing functions → Postgres | raw → decoded (15–60 s) → curated spells (hourly; Solana DEX spells every 6 h) |
| Reorg/finality as a first-class stream signal | ForkDB emits steps **NEW / UNDO / IRREVERSIBLE**; `BlockUndoSignal(last_valid_block, cursor)` | re-emit the orphaned block's rows with a **DELETE marker**; reorgs modelled as late events under a per-chain finality watermark | `rollback_on_reorg` default true, `max_reorg_depth` per chain (default 200) | Portal "communicates reorgs as structured rollback events" | trigger-based undo log, rolled back to the common ancestor | deliberately delays ingestion on reorg-prone chains |
| Reversible tail vs irreversible body | sink history table "only in the reversible segment" | finality watermark per chain | entity history until `max_reorg_depth` | hot blocks vs finalized lake | undo log "periodically drops finalized data" | — |
| Consumer-owned cursor encoding fork position | cursor = block num + hash + LIB + step; resumable "even if the block was on a fork that has since been abandoned" | Kafka offset + per-key order | — | — | `_ponder_checkpoint` per chain | — |
| ClickHouse shape | ClickHouse sink "with a slight delay" vs Postgres | **default sink = `ReplacingMergeTree(insert_time, is_deleted)`, `is_deleted` derived from the op code, `primary_key` becomes ORDER BY, read with FINAL** | — | — | — | Trino, not ClickHouse |

Two facts that bind this platform specifically:

- **Base Flashblocks in Substreams:** partial blocks are delivered with `is_partial`, `partial_index`, `is_last_partial`; "Substreams only sends an undo signal in case of a reorg, or if the sent partial blocks are being discarded … It will not send undo signals between each partial block with the same block height." That is a ready-made rule for representing Base 200 ms preconfirmations and Solana `processed` updates in one envelope.
- **Goldsky's Kafka sink is at-least-once, per-key ordered only, with the op code in a Debezium-style header** ("Idempotent produce is not enabled"). The most mature commercial pipeline in this space does not claim more than that; neither should this platform.

Side effects: Envio ("Side effects in your handler code are not rolled back"), SQD ("Database rollback does not undo external side effects such as Kafka messages or HTTP requests. Make those effects idempotent … or delay irreversible actions until finality") and Ponder all state the same rule. For a trading terminal that rule reads: **no order may be triggered by a provisional event without an explicit finality gate or an idempotent, reconcilable intent record.**

### 6.2 Solana finality and provider semantics

- Yellowstone gRPC proto: `SlotStatus { PROCESSED, CONFIRMED, FINALIZED, FIRST_SHRED_RECEIVED, COMPLETED, CREATED_BANK, DEAD }`, `SubscribeUpdateSlot { slot, parent, status, dead_error }`, `from_slot` on subscribe. INFERRED: at `processed` a subscriber sees forked slots; the undo signal is `SLOT_DEAD` or a later `CONFIRMED`/`FINALIZED` on a different parent chain. Neither Triton nor Helius states the un-apply rule in prose; the indexer today does not implement it at all.
- Helius LaserStream: replay "up to ~24 hours (~216,000 slots)"; **"LaserStream keeps roughly the last ~20 minutes of slots in memory; anything older is served from a historical store that holds finalized blocks only"**; older replays "won't see forked or dropped slots … even on a processed or confirmed subscription". Seven to nine regional endpoints; Professional plan $999/200 M credits; streaming 20 credits/MB since 2026-04-07; overage $5/M credits = $100/TB.
- Solana docs: "Roughly 5 % of blocks don't end up being finalized"; confirmed = ≥ 66 % stake, one or two slots later; finalized ≥ 32 slots. Explorer skip rates in Aug 2026: 0.08–0.44 % (INFERRED lower bound on fork-out).
- **Alpenglow activation begins 2026-09-28** (Agave 4.3), target ~150 ms finality. The reversible tail on Solana shrinks from ~32 slots to a handful within weeks of this review.
- Jito ShredStream shut down 2026-09-05; DoubleZero Edge is the successor at $1,500/mo per machine in Frankfurt.
- Old Faithful (full Solana history as CAR files) + Anza's `jetstreamer` (ClickHouse integration, `async_insert`, ~2.7 M TPS replay) is the provider-independent deep-backfill path.

### 6.3 Base / OP Stack and Robinhood Chain

- OP Stack: unsafe (sequencer-only) → safe (derivable from L1) → finalized (L1 finalized, ~two epochs). Base Flashblocks: 10 × 200 ms sub-blocks per 2 s block; infra stream "for node operators only"; consume via the `pending` tag or a provider WSS; `newHeads` every ~200 ms; logs carry `removed: true` on reorg. Safe ≈ 5–10 min, finalized ≈ 15–20 min (Chainstack, third-party).
- Robinhood Chain: Arbitrum Orbit/Nitro rollup with blob DA, chain id 4663 (testnet 46630), mainnet 2026-07-01, ~100 ms preconfirmations from a centralised Robinhood sequencer, public RPC rate-limited; providers Alchemy, QuickNode, Blockdaemon, dRPC, Validation Cloud (official), Dwellir/OrbitFlare/Goldsky/Chainstack (third-party). Nitro soft finality "depends on the Sequencer operating honestly".
- Alchemy `eth_subscribe(logs)`: reorged logs re-emitted with `removed: true`; new-chain logs re-emitted (duplicates possible); 1,000 subscriptions per connection, 2,000 connections; **no missed-event guarantee on reconnect**; subscriptions are bandwidth-priced at 0.04 CU/byte (≈ $16–18/GB); Base Flashblocks per-event (60 CU). QuickNode Streams: parent-hash reorg detection, `reorgs`/`blocks_reorged` payload fields, `keep_distance_from_tip`, backfill with guaranteed delivery.

### 6.4 Exchange and market-data distribution patterns

| Pattern | Who | Fact |
|---|---|---|
| Per-key monotonic sequence on every frame; heartbeat carries latest seq | Coinbase Exchange WS; Nasdaq MoldUDP64 | Coinbase: "each new message being exactly one sequence number greater"; "the WebSocket servers … can result in dropped messages"; heartbeat every second with `sequence` and `last_trade_id`. MoldUDP64: heartbeat = count 0 carrying next-expected seq; unicast re-request server; GLIMPSE snapshot ends with "join ITCH at seq S". |
| Snapshot + absolute-value deltas; declared lossy vs guaranteed channels | Coinbase `level2` (guaranteed) vs `matches` (lossy); Binance depth `U/u` ranges with a REST-snapshot-then-replay recipe; Kraken CRC32 of top-10 on every update | Deltas carry absolute sizes so duplicates are harmless; the client can *prove* sync with a checksum. |
| Server-side conflation at fixed cadence for state, never for events | Binance `@100ms`/`@1000ms` (20/50 ms on the SBE feed); Coinbase `level2_batch` 50 ms; Refinitiv "Trade Safe" (conflate quotes, pass every trade); Bloomberg `interval=x` | The knob is per subscription; browsers get batched, bots get raw. |
| Per-connection caps on client commands, not server pushes | Binance 1,024 streams/conn, 5 msg/s inbound, 24 h forced reconnect; Discord 120 cmds/60 s | Forced reconnects keep the snapshot+resume path exercised. |
| Sequenced replicated log as the core; everything else a consumer | Coinbase International (Aeron Cluster, Raft, single-threaded, p99 < 1 ms); LMAX (6 M orders/s on one thread, event-sourced) | "As long as the input event stream is kept in a durable store … you can always recreate the current state." |
| Bus in its own failure domain | Coinbase 2026-05-07 postmortem | Two MSK clusters "stuck in healing", 2-AZ cluster "increased the blast radius"; backlog drained the next afternoon. |
| Consumer mechanics isolated from strategy | Robinhood Kafkaproxy sidecar; LMAX input disruptor | Offsets/rebalances/retries live outside business logic. |
| Idempotent orders by client id | Binance `clientOrderId` (active duplicate rejected); Coinbase `X-Idempotency-Key` (UUIDv4, 24 h, same key + different payload = error) | Nobody claims exactly-once across an external boundary (Confluent EOS docs, Ably). |
| Hot-key fan-out | Discord (guild process → sessions, 0.9–2.1 s for 30 k members before batching; Manifold batching by node; zstd-stream; deltas for passive sessions −40 % bandwidth); Phoenix fastlane (encode once, write N); Cloudflare DO soft 1 k req/s per object | The hot key is one owner; fan-out cost is the problem; serialize once, shard the fan-out. |
| Resume ladder | Ably (2-minute RAM history in Redis, resume by timeserial, rewind ≤ 100, then "your problem"); Centrifugo (offset + **epoch**, stream vs cache recovery, `force_positioning` kicks laggards) | Epoch alongside offset so a restart cannot masquerade as continuity; cache-mode recovery for prices. |
| Redis Pub/Sub ceiling and scaling | Centrifugo 2026-06-29 | ~650 k msg/s per instance; 5.2 M across 8 shards with hash-tagged partitions, batched SUBSCRIBE, one connection per node; Redis 7 `SSUBSCRIBE`. |
| Home region + edge sockets | Slack (channel servers consistent-hashed at home, gateway servers per region, Flannel edge cache 4 M conns); Coinbase/Binance/Kraken single home region with "colocate with us" | No exchange fans market data out multi-region for latency. |
| Replay with an explicit "caught up" marker | Databento intraday replay (24 h, "replay completed" system message); Flashbots mev-share `/api/v1/history` | Every push stream ships with a pull "history" endpoint. |

### 6.5 ClickHouse facts that bind the storage design

- `ReplacingMergeTree`: "Data deduplication occurs only during a merge … at an unknown time"; `is_deleted` soft-deletes; prefer `argMax`/`LIMIT 1 BY` or MV state over `FINAL` for latest-value reads.
- `insert_deduplication_token` names a batch so retries are no-ops; designed for Replicated tables, limited on non-replicated; since 26.2 async inserts dedupe too.
- Kafka table engine is at-least-once, needs `fsync_after_insert`, cannot scale consumers independently; ClickPipes is Cloud-only ($0.05/replica-h + $0.04/GB); the Kafka Connect sink is exactly-once via KeeperMap.
- Projections "should be deployed sparingly"; no lightweight deletes on tables with projections.
- Koinju (featured by ClickHouse): a refreshable MV detects `trade_id` sequence gaps every 5 s, a validator backfills from REST, `ReplacingMergeTree` dedupes — provable completeness "in under 10 seconds".

### 6.6 What this means for the review

Every serious system in both worlds (blockchain data and exchange market data) has the same skeleton: **one sequenced, fork-aware fact log per key; consumers that own their cursors; derived state that is snapshot + replay; state channels conflated at a cadence, event channels never; idempotent side effects keyed by a client id.** The first proposal reaches for that skeleton. The current code has none of its joints: no sequence on `signals:trades`, no epoch on anything but the board plane, no undo, no re-request path except the provider's 20-minute ring, no client order id for buys.

---

## 7. Competitor Research

Method: official docs, official API docs, YC/job pages, DNS/header observation on 2026-09-10, and two reverse-engineered client SDKs (Axiom Rust SDK, GMGN Python client) for wire-level facts. Nothing below asserts a competitor's *backend* technology unless a job posting or official page names it.

### 7.1 Confirmed product facts

- **GMGN.** Agent API trades SOL/BSC/Base; skills accept `sol|bsc|base|eth|robinhood|arc|stable` plus dynamically enabled `tron|monad|megaeth|xlayer|hyperevm` (≈ 10 chains); per-chain Telegram bot fleets with numbered replicas; wallet alerts fan out through *user-owned* BotFather tokens (max 10) to sidestep Telegram limits; public REST only ("No websockets or streaming"), weighted leaky bucket rate 20/capacity 20, 5-minute bans, IPv4-only, Ed25519 request signing; partner trading API 1 req/5 s, client-side signing, Jito anti-MEV, 60 s tx expiry; browser WS `wss://gmgn.ai/ws` with chain-scoped channels `new_pools`, `pair_update`, `token_launch`, `chain_stats`, `wallet_trades`, `limit_orders` (reverse-engineered client, quality Q2/Q3); 30 s klines with arbitrary `from` ⇒ full history since creation (INFERRED); wallet tags include `"photon"` (they fingerprint competitor bots); self-claims "zero-latency", "< 0.3 s order submission" — no independent measurement. Infra: AWS Route 53 DNS behind Cloudflare.
- **Axiom (axiom.trade, not axiom.co).** YC W25; stack from the Founding Engineer posting: "TypeScript, Rust, NextJS, Jotai, TailwindCSS, PostgreSQL, uWebsockets"; "$100M+ in volume every day"; six Austin roles including Rust/Systems. Nine regional WS hostnames (`socket8`, `cluster2–9.axiom.trade`: US W/C/E, EU W/C/E, Asia, AU, Global) all resolving to the same two Cloudflare anycast IPs, i.e. hostname-routed regional origins behind Cloudflare's WS proxy; room protocol `{"action":"join","room":"new_pairs" | "<mint>" | "v:<wallet>"}`; REST rotated across `api2–api10`, market data on `api6`; client health-checks 0slot (5 cities), Nozomi/Temporal (8), Jito (4) and its own `tx.axiomext.net`; custody via Turnkey; chains: Solana spot + Hyperliquid perps confirmed, BNB inferred, Base/ETH not live. Incidents: Feb-2026 insider "god-mode" dashboard abuse (confirmed by Axiom); Aug-2025 pump.fun API change broke sells for hours. Latency: "under 400 ms" (Sacra), unmeasured independently.
- **BullX NEO.** The most explicit public submission topology: "HyperRouter (BullX-exclusive BDN, fallback to BloxRoute)", plus bloXroute, NextBlock, Temporal; "SWQoS Coverage: Tokyo, Frankfurt, Amsterdam, London, US West, US East"; MEV-only mode = Jito exclusively; Neo Vision three-stage pulse; `neo.bullx.io` is a Vercel SPA behind Cloudflare.
- **Photon.** Smart-MEV: bribe < 0.001 SOL → Jito, above → bloXroute (Fast); 0.002 threshold in Secure; SOL + ETH docs, Base host resolves, BNB host dead; no Telegram, no copy-trade, no wallet tracking (third-party citing official docs).
- **Trojan.** Solana only; 1 % fee with 20 % cashback; Telegram-native; web terminal launched 2026; rails beyond Jito unknown.
- **Secondary.** Maestro 9 chains; **Bloom lists Robinhood, Arc and HyperEVM**; Nova appears defunct; DEX Screener has no public price WS (300 req/min REST); Birdeye WS needs a Business plan, 1 s Solana candles, 500 connections default.
- **axiom.co (the data company)**: immutable columnar blocks on object storage, ephemeral query workers, `_time` column was ~40 % of deserialization CPU until adaptive encoding. Transferable to the cold/replay plane only.

### 7.2 Capability matrix

C = CONFIRMED (official/observed), I = INFERRED, U = UNKNOWN. "Ours" = production today; "Proposal" = the first proposal as written; "Target" = §28.

| Capability | GMGN | Axiom | BullX | Photon | Trojan | Ours today | Proposal | Target §28 |
|---|---|---|---|---|---|---|---|---|
| Multi-chain in one UI | C (~10 chains) | C (SOL + HL perps), I (BNB) | I (6) | C (SOL, ETH), I (Base) | C (SOL only) | 0 chains beyond Solana; no chain id anywhere | 2–3 (design) | N chains via adapters + `(chain, address)` identity |
| Real-time token discovery | C (3 stages, WS) | C (Pulse rooms) | C (Neo Vision) | C | I | C (board plane, `/pulse`) | kept | kept, chain-keyed |
| Real-time market data | C | C (per-token rooms) | I | I | I | C (rooms, msgpack, 250 ms coalesce) | kept | kept + seq/epoch on every frame |
| Wallet intelligence | C (smart_degen, kol, bundler, rat, insider) | C (Trackers, creator analysis) | C (deployer %, bot-holder count) | U | I | Partial (pro/smart/KOL/insider reconcilers, `wt.*`) | unchanged | unchanged; near-line pipeline off the log |
| Bot / Telegram integration | C (15+ bots) | U | I | C (none) | C (native) | C (bots in-product; no Telegram) | sharded | isolated paper/live, interest index |
| High-frequency WS to clients | C | C (9 regional hosts) | I | I | N/A | C (2–3 pods, one region) | edges | edges via relay/leaf |
| Historical analytics | C (klines since creation) | C | C | I | I | C (ClickHouse, candles 1s/1m, PnL daily) | kept | rebuildable from the log |
| Hot-token scalability | I (rooms + rate limits) | I (rooms, api6) | U | U | U | `/pulse` O(1)/session; `/ws` O(F×S) | claims O(1) | subscription index + sharded fan-out |
| Multi-region | U | C (9 WS regions) | C (6 SWQoS cities, submission only) | U | U | none | home + edges | home + edges (trigger-gated) |
| Replay | I (full retention) | I | U | U | U | provider only (24 h; fork-true 20 min) | 7 d log | 7 d log + finalized backfill lane |
| Reorg handling | U | U | U | U | U | none | `Retract` (incomplete) | NEW/UNDO/IRREVERSIBLE steps |
| Chain expansion cadence | C/I weeks (Robinhood, Arc) | I 6–12 mo | I slow | I slow | none | none | adapter per chain | adapter + registry row |
| Tx rails named | C (Jito + private nodes) | C (0slot, Nozomi, Jito, own relay) | C (HyperRouter, bloXroute, NextBlock, Temporal) | C (Jito, bloXroute) | I (Jito) | C (RPC, Helius staked, Helius Sender, Jito bundles) | out of scope | out of scope |

### 7.3 What a GMGN/Axiom-class system must possess (derived requirements)

1. **A launchpad/venue adapter layer per chain** with < 500 ms lifecycle events, so a new launchpad or chain is an adapter and a registry row (GMGN and Bloom onboarded Robinhood Chain within weeks of mainnet).
2. **Room-keyed pub/sub with compute-once hot-key broadcast** (Axiom rooms; uWebSockets in the stack is a tell that they optimise the edge for raw connection count).
3. **Region-local socket termination with hostname routing** behind Cloudflare, sequencing at home (Axiom's nine hosts on two anycast IPs).
4. **Full trade retention per token from creation** and incremental candle materialisation (GMGN arbitrary-`from` klines).
5. **A near-line wallet-classification pipeline** joined onto the hot path via a fast label lookup (GMGN's tag set).
6. **A per-wallet subscription index** across the fleet (`v:<wallet>` rooms; "zero-latency" alerts).
7. **Multi-rail submission with client-measured RTT** (Axiom, BullX) — out of scope here but it constrains where bots live: next to the leader/sequencer, not next to the user.
8. **Launchpad adapters as canaried failure domains** (Axiom's pump.fun sell outage).
9. **Least-privilege internal tooling** (Axiom's insider incident) — a data-platform requirement, because the support/ops read path must not expose live positions by default.
10. **Reorg handling**: no competitor documents it. SPECULATION: they show `processed`-level data optimistically and silently correct. The platform should do the same visibly (a `provisional` flag on cards and a corrected count on UNDO).

---

## 8. Architecture Pattern Comparison: Where Our Architecture Differs From Mature Systems

| Pattern (industry) | Our design (production) | First proposal | Why we differ | Justified? |
|---|---|---|---|---|
| One sequenced, fork-aware fact log per key (Firehose steps; Aeron Cluster; Goldsky changelog) | None. Facts live in a fold (registry) and in ClickHouse rows without fork status. | Adds a log, emitted post-fold, with a per-event `Retract`. | History: single chain, Solana forks "rarely matter" at the UI level. | **No.** Every downstream correctness property depends on this. The proposal's post-fold emission point must move to the decoder. |
| Consumer-owned cursors with fork position (Firehose cursor; Ponder checkpoint; Databento replay) | Only ClickHouse's `pulse.watermark` (a slot number) and the bot control stream's PEL. | Offsets per consumer group. | — | Proposal is right; add height + hash to the cursor so a consumer can detect a fork on resume. |
| Reversible tail + irreversible body, per-chain depth (graph-node 250; Envio 200; LaserStream 20 min) | None. | Implicit. | — | Must be explicit and a runtime parameter (Alpenglow). |
| Snapshot + absolute-value deltas with per-key seq and epoch (Coinbase, Centrifugo) | `/pulse` yes (epoch, tick); rooms have per-room seq; `signals:trades` has none; `bots:events` none. | Keeps `/pulse`; per-user bot topics get offsets. | rev 5 built the board plane first. | Partially. Every plane needs `(key, seq, epoch)`; bots need it most. |
| Conflate state at a cadence, never events (Binance 100 ms; Refinitiv Trade Safe) | Board 100 ms ticks, rooms 250 ms; but `pulse:events` still emits one frame per trade; bots get every frame. | Same. | pulse frames feed the board's per-card price deltas. | Partially. Trades are events (never drop, sequence them); price is state (conflate). The pulse plane conflates the wrong thing (drops frames on lag) and the bot plane conflates nothing. |
| Bus in its own failure domain, RF=3 (Coinbase postmortem; Redpanda/NATS docs) | One Redis pod, no auth, AOF off, co-located with the indexer. | One Redpanda broker on the same node, "3 later". | Cost, team size. | **No** for the durable log. Yes for the in-region Pub/Sub leaf (loss is by contract). |
| Consumer mechanics outside strategy (Kafkaproxy; LMAX) | Bot engine parses, clones, evaluates and executes in one task graph; exits share a mailbox with discovery. | Interest index + lanes. | Organic growth. | Proposal is right; add the split of paper from live. |
| Idempotent orders by client id in the same transaction as the trigger (Binance, Coinbase) | Sells: yes (`bot_sell_claims`). Buys: no. Manual swaps: `swap:idem` in Redis, fail-open. | Assumed present. | — | **No.** Must be built before replay. |
| Hot-key fan-out sharded, serialize-once (Discord Manifold; Phoenix fastlane) | `/pulse` yes; `/ws` walks all sessions per event. | Assumes `/ws` is O(1)/session. | rev 5 review P1 not built. | No; a subscription index is a day of work. |
| Slow consumers kicked or bounded, never buffered without bound (Centrifugo, Ably) | Every redis-rs consumer is unbounded; WS sessions are bounded (good). | Not addressed. | Library default. | No; upgrade redis-rs and use the bounded push sender. |
| Home region + edge sockets; bots at home (Slack, Ably, exchanges) | Single region. | Same shape. | — | Yes. Correct and deliberately simple. |
| Named insert batches + gap-detection MV (StockHouse, Koinju) | Dedup token per batch: yes. Gap MV: `slot_expected`/coverage ledger exists (raise-only). | `event_offsets` table. | — | Yes; add a per-`(chain, token)` seq-gap MV once events carry seq. |
| Per-chain raw + shared envelope + canonical derived (everyone) | Per-chain raw with no envelope; EVM lane shares zero code. | Canonical `ChainEvent` with chain-specific bodies. | — | Proposal is right. |
| `ReplacingMergeTree(ver, is_deleted)` keyed by access pattern (Goldsky default) | `ReplacingMergeTree(block_time)` keyed by slot; no tombstones on Solana tables. | Adds `is_retracted` + `ver`; keeps additive MVs. | — | Partially; MVs must be fed from NEW-only staging and repaired on UNDO. |
| Public API as REST-poll with weighted quotas; WS private (GMGN) | Indexer read plane public through the browser; `/ws` admits guests with no caps. | "Admission stays stateless JWT". | — | No; land admission and guest scoping. |
| Explicit "caught up" marker on replay (Databento) | None. | None. | — | Add to the bot consumer contract (§16). |

**Where we should deliberately stay simpler than the industry:** no Flink (the state builder *is* the stream processor; the fold is in Rust already); no Kafka Connect cluster (Rust sinks with dedup tokens); no ClickHouse Keeper/replication until an edge needs a read replica; no service mesh; no global consensus; one Postgres; one home region per chain; Redis Pub/Sub (not NATS, not Kafka) for the in-region leaf while the measured ceiling (~650 k msg/s/instance) is two orders of magnitude away.

---

## 9. Kafka / Redpanda / NATS / Redis Analysis

### 9.1 Should there be one central event backbone at all?

**No — there should be one durable *fact* log per chain and a separate lossy *state* broadcast per region.** The question in the brief ("Everything → Kafka → Everything") is the right worry. Measured facts settle it:

- Facts (normalized chain events): 0.4 MB/s today, 4 MB/s at 10× per chain; need per-key order, days of replay, N independent consumers with cursors. A disk log is the right tool and it is cheap.
- State (board ticks, room frames, per-user bot events): ~1 k msg/s per WS pod, delivered as *latest-wins* with snapshot repair; durability buys nothing a client consumes. Every WS pod as a Kafka consumer-group member means rebalances on every scale event and a broker hop on every tick. Pub/Sub at 0.11 cores is the right tool.
- Bot inputs: facts (the log). Bot outputs: facts for notifications and money truth (the log), plus a latency twin on Pub/Sub for the UI.

Both the first proposal and this review land on two planes. The difference is *what goes in* (§4.2: decoder output, not fold output) and *what does not* (§9.4).

### 9.2 Technology comparison for the durable log, scored on this workload

Workload: Rust services; ARM64 AKS; 0.4–4 MB/s per chain; ~400 B/event; per-key order; 7-day replay ≈ 1.5–2.5 TB NVMe per chain at RF=3 after compression; consumer groups for sink, state builder, bots, notifications; edge mirroring at ~40–100 KB/s; team < 10.

| | Kafka 4.x | Redpanda Community | NATS JetStream | Pulsar | Redis Streams | WarpStream/AutoMQ/Bufstream | Azure Event Hubs Premium |
|---|---|---|---|---|---|---|---|
| p99 at 4–40 MB/s | single-digit ms (NVMe) | single-digit ms | 1–5 ms persisted | ms–tens ms | sub-ms (RAM) | **e2e p99 400–900 ms** (vendor docs) | not published |
| Durability | RF3 fsync | RF3 Raft fsync (write-caching optional) | R3 Raft file store | BookKeeper | async replication; acked writes can be lost on failover | object store | AZ-redundant |
| Replay window | disk; tiered via third-party plugin | disk; tiered = Enterprise | disk limits | BK + tiered | RAM only (2.4 TB/7 d impossible) | unlimited | 90 days, 1 TB/PU |
| Multi-region | MM2 (JVM Connect, renamed topics) | Shadowing/Remote Read Replicas = Enterprise; Connect kafka→kafka free | leaf nodes + mirrors + S2, free | geo-rep built in | none | control-plane dependent | geo-replication (Premium) |
| Per-key ordering | partition | partition | subject + `partition()` mapping | key | single stream | partition | partition |
| Backpressure | pull | pull | pull, bounded by count and bytes | flow control | XREADGROUP COUNT | pull | pull |
| Rust client | rust-rdkafka 0.39 (C FFI; no share groups) | same | async-nats 0.50 (0.x by policy) | pulsar 6.9 | redis 1.7 | rdkafka | rdkafka |
| Min production footprint | 3 controllers + 3 brokers (JVM, 6 GB heap guidance) | **3 brokers, 2 GB/core, local NVMe** (official floor) | 3 servers, tens of MB each | brokers + bookies + Oxia | 1 + replica | agents + Blob | 1 PU ≈ $975/mo |
| Ops for < 10 | high | low–medium (`rpk`, single binary, arm64) | low | very high | very low (wrong tool) | low, vendor CP | zero |
| License | Apache-2.0 | BSL → Apache after 4 y; Enterprise gates listed | Apache-2.0 (CNCF, settled 2025-05-01) | Apache-2.0 | AGPL (Redis 8) / BSD (Valkey) | proprietary/BSL | proprietary |
| ClickHouse ecosystem | engine, Connect sink, ClickPipes | same | NATS engine only | engine | — | ClickPipes (WarpStream) | ClickPipes |
| Verdict | the protocol, not the deployment | **selected for the log** (3 × RF3) | **runner-up; preferred for edge mirroring** | reject | reject as log; keep for `botcmd` | reject for hot path; option for cold/replay lane | **zero-ops alternative if the team refuses to run brokers** |

### 9.3 The first proposal's two transport claims, corrected

- **"Redpanda: 1 broker on dataarm8 now, 3 brokers RF=3 when bots depend on it."** Reject. Single-broker is documented dev/learning; dev mode enables write caching (acks before fsync); the escape hatch (tiered storage) is Enterprise and only offloads closed segments. On 2026-08-02 Azure froze the only `servearm` node for ~13 minutes; a lone broker there would have stalled every durable consumer with no failover. The cost of doing it right is ~$600–815/mo all-in (3 × D4ps_v6 $368 + disks $230–446), or Event Hubs Premium at ~$975/mo with nothing to operate. "Single node" is acceptable **only** for a shadow lane while the producer still writes the current path.
- **"NATS rejected: async-nats pre-1.0 with unbounded-by-bytes buffers."** Pre-1.0 is true (0.50.0, July 2026, 0.x by policy). "Unbounded" is false: core subscriptions default to a 65,536-message buffer and *drop* on overflow (slow-consumer error); JetStream pull consumers are bounded by `max_messages_per_batch` (200) and optionally `max_bytes_per_batch`. At 400 B/event that is ~33 MB worst case per subscription — better bounded than the redis-rs `aio::PubSub` path the platform runs today, which is still `unbounded_channel()` in redis-rs 1.7. The valid reasons to prefer a Kafka-protocol log are ecosystem (ClickPipes/Connect/Kafka engine), one Raft group per stream in NATS (self-sharding), and `rpk`/Console operability. The valid reasons to prefer NATS are free leaf nodes + mirrors + S2 compression for edge regions. **Decision: Kafka protocol (Redpanda Community) for the home-region log; NATS leaf/mirror or Redpanda Connect kafka→kafka for edge mirroring, decided at the edge phase.**

### 9.4 What must NOT go on the durable log

- Raw provider frames (13 TB/mo; provider replay + a 7-day blob spool for chains without replay).
- Board ticks, room frames, per-session anything (state; Pub/Sub in-region; edge mirror is a separate small topic or a NATS mirror).
- Registry snapshots (local checkpoint).
- Money rows (Postgres first; the log carries the *fact* that an order intent exists, never the ledger).
- Per-wallet duplicate of the market stream on day one (§4.7).
- Analytics/notification/PostHog "just in case" consumer groups without a consumer.

### 9.5 Redis's future role

Keep Redis (or Valkey, BSD) as: in-region Pub/Sub leaf for derived frames; current-state hash for st-api scalar reads; locks with fencing tokens; `swap:idem` and the money-headroom Lua ledger (home region only, **fail-closed** on error for money paths); `botcmd` stream with ACK-on-success. Remove: the registry snapshot (350–480 MB rewritten every second), `price:updates`, dead channels. Move every consumer to RESP3 push with a bounded `mpsc::Sender` (redis-rs ≥ 1.x). The measured ceiling for Pub/Sub is ~650 k msg/s per instance with batched subscriptions; today's aggregate is ~3 k msg/s. Redis is not the bottleneck and the review does not propose replacing it.

---

## 10. Multi-Chain Architecture Analysis

### 10.1 The abstraction boundary

The industry answer (§6.1) is unambiguous: **per-chain raw, one chain-agnostic envelope, canonical derived events.** Nobody normalises raw Solana and raw EVM into one schema; everybody normalises trades, transfers, token lifecycle and liquidity into one. The first proposal draws the line in the right place ("chain-specific code stops at the canonical event") and then breaks its own rule for Solana by emitting the canonical event after the Solana-specific fold.

The boundary, stated as ownership:

| Owned by the chain adapter (chain-specific) | Owned by the platform (chain-agnostic, keyed `(chain, …)`) |
|---|---|
| Provider transport, reconnect, replay window, raw spool | The log topics and their partitioning |
| Decoders per program/venue (Solana instruction + log parsers; EVM topic0 decoders; Robinhood Pons curve) | State builder: cards, boards, rooms, windows, holder ledgers — on `ChainEvent` |
| Finality tracking: slot status / head parent-hash; reversible-tail depth | UNDO application: roll back a height range in state and mark tombstones in the sink |
| `event_id` minting from chain-native identity | Dedupe by `event_id`; cursor persistence |
| Venue registry (pool address books, curve params) | ClickHouse fact table per VM family, MV ladders |
| Native units: lamports vs wei; decimals discovery; quote asset detection | Amount representation on the event: raw integer + decimals + quote asset; USD joined at read time |
| Tx submission and signing (`Signer` enum, 64 vs 65-byte signatures) | Bot decisions, order intents, positions, ledgers |
| Provider health, credit metering | WS contracts, edge relays, APIs |

What must stay chain-specific and *not* be over-normalised:

- **Slot vs block**: both are a `height: u64`; but Solana has skipped slots and forked slots at the same height; EVM has reorgs that reassign a height to a different hash. The envelope therefore carries `height`, `hash` and `parent_hash`, and a fork is detected by hash, not height.
- **Reserves and curve state**: pump.fun virtual reserves, PumpSwap pools, Meteora DBC, Pons curves have different math. The event carries `post_reserves` in raw units plus a `venue` label; price derivation lives in a per-venue pricing function inside the state builder, registered per `(chain, venue)`.
- **Quote asset**: SOL is implicit today; on EVM "only 44 % of Pons trades are native-quoted" (EVM schema doc). The event carries `quote_asset` explicitly, always.
- **Signatures and addresses**: 32-byte pubkeys vs 20-byte addresses; 64 vs 65-byte signatures; base58 vs hex. The envelope carries `bytes` with a chain-tagged type; wire envelopes for WS must stop relying on base58 alphabet properties for framing.
- **Finality model**: `commitment ∈ {provisional, confirmed, final}` maps Solana `processed/confirmed/finalized`, OP-stack `unsafe/safe/finalized` and Nitro `feed/L1-batch/assertion`; depth-to-final is a per-chain runtime parameter (Solana ~32 slots → Alpenglow small; Base ~15–20 min; Robinhood: L1 batch + challenge).

### 10.2 Indexer-per-chain feeding a canonical model — or independent pipelines?

**Adapter per chain (one binary per VM family, `chain=` as config), canonical events, shared downstream.** The alternative (independent pipeline per chain) is what the EVM lane is drifting into and it fails the product requirement in §2.1: GMGN/Bloom-class expansion cadence (weeks) is only reachable if a chain is an adapter plus a registry row.

Per VM family, not per chain: Base and Robinhood Chain share `st-adapter-evm` (transport = WSS logs + `newHeads`; decoders per venue; finality per chain config). A third family (SVM-compatible chains, Move chains) is a new adapter binary.

### 10.3 Chain onboarding checklist (what "adding a chain" must mean)

1. Adapter config: provider endpoints (two providers), chain id, finality depths, block-time hint, venue list.
2. Decoders for the chain's launchpads/DEXes emitting canonical `Swap`, `TokenCreated`, `PoolCreated`, `LiquidityChanged`, `Graduated`.
3. Topics `evt.{chain}.v1` and `ctl.{chain}.v1` created with the standard partition count for the family.
4. Instances of existing binaries with `CHAIN={chain}`: `ch-sink`, `state-builder`, bot shard(s).
5. ClickHouse: the family database exists (`pulse` for SVM, `pulse_evm` for EVM); per-chain rows carry `chain`.
6. FE chain registry row; `/pulse?chains=` and room ids `{chain}:{address}`.
7. Execution adapter (signer, router, rails) — a separate track; the data platform must not wait for it.

Anything else that has to change is a design defect to fix, not a cost to pay per chain.

### 10.4 The EVM lane: what to keep and what to rebuild

Keep: the `pulse_evm` schema decisions (family DB, `(chain, token, block_number, tx_hash, log_index)` sort key, UInt128, explicit quote asset, `ReplacingMergeTree(ver)` + `is_deleted`, no TTL at create), the `FlushToken` watermark discipline, the Pons decoder and curve math, the `get_logs_walked` range planner, the read API's bounded SETTINGS.

Rebuild: everything else, as a daemon on the adapter contract: persistent WSS with `newHeads` + `logs`, reconnect with checkpoint + `eth_getLogs` gap-fill, `removed: true` → UNDO, parent-hash mismatch → UNDO for the orphaned range then NEW for the canonical range, `safe`/`finalized` polling → IRREVERSIBLE markers, a second provider (Robinhood's public RPC is rate-limited and Alchemy WSS is bandwidth-priced at ≈ $16–18/GB — QuickNode Streams or Chainstack for the firehose, Alchemy for targeted subscriptions), metrics and tracing from day one, emission to the log rather than direct ClickHouse inserts.

---

## 11. Event Model Analysis

### 11.1 Canonical event envelope

```proto
syntax = "proto3";
package st.events.v1;

enum Commitment  { PROVISIONAL = 0; CONFIRMED = 1; FINAL = 2; }
enum Step        { NEW = 0; UNDO = 1; IRREVERSIBLE = 2; }

message Cursor {                 // consumer persists this; encodes fork position
  string chain = 1;
  uint64 height = 2;             // slot or block number
  bytes  hash = 3;               // blockhash / block hash (empty when unknown at processed)
  uint64 last_final_height = 4;  // LIB / finalized height known to the producer
  int64  offset = 5;             // log offset (filled by the consumer, not the producer)
}

message EventId {                // stable identity, minted at the decoder
  uint64 height = 1;
  bytes  tx = 2;                 // signature (64 B) or tx hash (32 B)
  uint32 tx_index = 3;           // position in block (0 when unknown)
  uint32 ix_path = 4;            // Solana: top-level ix index << 16 | inner index; EVM: log_index
  uint32 sub = 5;                // n-th event from one instruction/log (multi-swap)
}

message ChainEvent {
  string     chain = 1;          // "solana" | "base" | "robinhood" | ...
  uint32     schema = 2;         // 1
  Step       step = 3;
  Commitment commitment = 4;
  EventId    id = 5;             // NEW/IRREVERSIBLE: the event; UNDO: unused (see UndoRange)
  Cursor     at = 6;             // height/hash/parent of the block this event belongs to
  bytes      parent_hash = 7;
  uint64     block_time_ms = 8;
  uint64     ingest_ts_us = 9;   // adapter receive time (latency accounting)
  uint64     producer_epoch = 10;// adapter leadership term; consumers fence on it
  string     venue = 11;         // "pump.fun" | "pumpswap" | "pons" | ...
  oneof body {
    Swap            swap = 20;
    Transfer        transfer = 21;
    TokenCreated    token_created = 22;
    PoolCreated     pool_created = 23;
    LiquidityChanged liquidity = 24;
    Graduated       graduated = 25;
    HolderDelta     holder = 26;   // optional per chain
    UndoRange       undo = 30;     // step == UNDO: every event with height in [from, to] and hash != canonical is void
    Sealed          sealed = 31;   // producer has emitted every event it will emit for this height (slot barrier)
    Watermark       watermark = 32;// last_final_height advanced (IRREVERSIBLE marker for a range)
  }
}

message Swap {
  bytes  token = 1; bytes pool = 2; bytes trader = 3;
  bool   is_buy = 4;
  bytes  quote_asset = 5;  uint32 quote_decimals = 6;  bool quote_decimals_known = 7;
  bytes  quote_amount_raw = 8;   // u128 big-endian
  bytes  token_amount_raw = 9;   // u128
  uint32 token_decimals = 10; bool token_decimals_known = 11;
  Reserves post_reserves = 12;   // raw units, venue-specific meaning
  bytes  fee_raw = 13;
  double price_quote_hint = 14;  // convenience, never authoritative
}
```

Decisions embedded in this shape, each tied to a requirement:

- **`step` + `UndoRange` per height, not `Retract` per event.** A Solana fork voids every event in a slot; an EVM reorg voids a range of blocks. Consumers roll back by `(height, hash)`; they never need to know individual event ids to undo. `UndoRange` is written to **every partition** of the chain's topic (64 small messages per dead slot; skip/fork rates are 0.1–0.4 % of slots today).
- **`commitment` on every event and `Watermark` markers.** A bot rule can read "act on CONFIRMED", a board can show PROVISIONAL with a flag, a ledger can settle on FINAL. Depth is not on the event; the adapter derives it per chain.
- **`Sealed` per height per partition.** The state builder needs a slot barrier for holder balances and windows (F13: per-mint order is not guaranteed across lanes today). Bots and the sink do not wait for it.
- **`producer_epoch`.** Fences a stale adapter after failover (F5). A consumer that has seen epoch *e* drops events with epoch < *e* for the same chain.
- **`EventId` minted from the instruction path.** Fixes the CPMM/DAMM-v1 base collision (F22) and gives every consumer the same 32-byte dedupe key (`blake3(chain, height, tx, ix_path, sub)`).
- **Amounts as raw u128 + decimals + explicit quote asset.** The EVM schema doc's rules become platform rules; USD is joined at read time from the oracle series.
- **`schema` integer + topic version suffix.** Forward-compatible additions within `v1` (Protobuf field addition); any semantic change is `v2` with dual-produce.

### 11.2 Serialization

Protobuf via `prost` for the log. Justification against the alternatives, tied to this workload:

| Format | Fit here |
|---|---|
| JSON | The current wire format everywhere; hand-mirrored structs (`WindowVolsWire`) have already drifted once; ~3.4 kB per `Trade` frame; no schema discipline. Fine for the human-facing board plane; wrong for a fact log consumed by five services in two languages. |
| Protobuf | ~150–250 B per `Swap`; typed; forward-compatible field addition; first-class in Rust (`prost`) and Python (st-ai); Redpanda Schema Registry supports it; ClickHouse can read Protobuf natively. **Selected.** |
| Avro | Same discipline; weaker Rust story; no advantage for a Rust-first team. |
| FlatBuffers / Cap'n Proto | Zero-copy read is valuable at 100 k+ events/s per consumer; at ≤ 10 k/s per chain the decode cost is noise (< 1 % of a core). Revisit only if a consumer becomes decode-bound. |
| Custom binary (Databento DBN style) | Fastest and smallest; costs schema tooling and evolution discipline the team does not have time to own. Not now. |
| msgpack | Keep on room frames (already binary, already shipped). |

The 400 B/event × 10 k/s = 4 MB/s arithmetic says the format is not a cost question; it is a *contract* question, and Protobuf is the cheapest contract that two languages and a schema registry can enforce.

### 11.3 Identity and idempotency

`event_id = (chain, height, tx, ix_path, sub)`; `event_key = blake3(event_id)` (32 bytes) for dedupe sets. For Solana, `tx` is the 64-byte signature and `ix_path` encodes the top-level and inner instruction indexes; for EVM, `tx` is the transaction hash and `ix_path` is `log_index`. Every consumer dedupes on `event_key` over a bounded recent window (state builder: last N heights; sink: dedup token per batch + `ReplacingMergeTree` key; bots: per-bot ring of the last 4,096 keys plus the durable intent row).

### 11.4 Ordering

Required and delivered: per `(chain, token)` — the partition. Per `(chain, height)` — only via `Sealed` barriers within a partition. Per chain — no. Global — no. Wallet-ordered feeds are derived by the consumer that needs them (wallet tracker) from the market topic; a dedicated wallet topic is deferred until the wallet index's ingest CPU dominates (§27).

---

## 12. State Model Analysis

### 12.1 Events versus state, made concrete

| | Event (fact) | State (fold) |
|---|---|---|
| Example | "Swap at height H, tx T, 0.4 SOL for 1.2 M tokens" | "Current price 0.00231; 24 h volume 1,240 SOL; 812 holders" |
| Owner | Adapter (mints), log (stores) | State builder (one per chain, leader + standby) |
| Mutability | Immutable; voided only by an UNDO of its height | Always latest; versioned per card |
| Durability | Days on the log; forever in ClickHouse | Rebuildable: checkpoint + replay from the checkpoint's cursor |
| Delivery to clients | Never raw to browsers; to bots as ordered stream | As versioned diffs at a cadence; snapshot on join or gap |
| Delivery to bots | Yes, by offset | As a last-value cache for cold-start decisions only |

The first proposal states this rule correctly (§5). The current registry violates it by being the fact store, the fold, and the read API at once, with the fold's correctness depending on the provider never re-delivering.

### 12.2 Where state lives

- **State builder RAM** (the registry for Solana; a new small builder for EVM): cards, boards, rooms, windows, holder books. Single writer per `(chain, token)` — one owner task per partition range, no reconcilers writing cards concurrently. Reconcilers become *event producers* into the log (`HolderDelta`, metadata updates as a separate low-volume topic) or write their own side tables; they stop mutating cards directly. This removes the lost-update race (F1 §4.2) without touching the card math.
- **Local checkpoint** (redb or RocksDB on a PVC): the RAM state serialized every N seconds plus the per-partition cursor. Boot = load checkpoint + replay from cursor. Standby = tails the log continuously and holds a warm state; takeover ≤ 10 s. Redis `registry:snapshot` is deleted.
- **Redis current-state hash** `state:{chain}:{token}`: scalar fields (price, mc, liq, holders, phase, version) written on change by the state builder for st-api's reads. Replaces `registry:snapshot` HMGET (350–480 MB) with ~50 B per token.
- **ClickHouse**: facts and folds *of facts* (candles, rollups); never the live card.
- **Postgres**: money and identity only.

### 12.3 Versioning and the client contract

Every diff carries `(chain, token, version)` where `version` is assigned by the state builder per card on every applied change (the rev 5 review's P0-2), and every plane carries `(epoch, seq)` per stream. A client never applies a diff with `version <= held`; a gap in `seq` means loss and triggers snapshot repair; a changed `epoch` means a new producer lineage and forces a snapshot. This is Centrifugo's offset+epoch and Coinbase's sequence+heartbeat, applied uniformly to `/pulse` (already true), rooms (seq exists, epoch does not), user facts (neither) and bot events (neither).

### 12.4 Reversible tail in state

The state builder keeps, per `(chain, height)` in the reversible tail, the list of `(token, pre-image of the fields it changed)` — an undo log truncated at `IRREVERSIBLE`. On `UndoRange`, it restores pre-images in descending height order, bumps each affected card's version, and emits diffs with a `corrected: true` flag so the board can show a brief correction. Holder ledgers already keep slot-fenced rows; they gain a "voided heights" set consulted before applying older writes. Cost: at 0.1–0.4 % fork rate and ~32 slots of tail (soon fewer), the undo log is a few MB.

### 12.5 What the frontend needs

Snapshot + latest deltas, per card version, per plane seq/epoch, a `provisional` marker on cards whose latest change is not yet CONFIRMED, and a `corrected` marker after UNDO. It does not need history of state transitions; it does not need raw events. The rev 5 contracts already have most of this on `/pulse`; the change is uniformity across planes.

---

## 13. ClickHouse Analysis

### 13.1 Role

ClickHouse is the **historical fact store and the fold-of-facts store** (candles, rollups, PnL, holder snapshots). It is not an event bus (no per-consumer cursors; merges reorder), not the current-state store (the state builder and Redis are), and not the replay source for the hot window (the log is; ClickHouse is the replay source *beyond* the log's retention, via a finalized-only export).

### 13.2 Topology

One cluster per home region; one database family per VM type (`pulse` for SVM chains, `pulse_evm` for EVM chains); `chain` column first in every EVM sort key, and added to `pulse.*` tables with `DEFAULT 'solana'` only where a second SVM chain appears. Shard on a named trigger (merge CPU > 60 % sustained, or parts count > 50 % of `parts_to_throw_insert` on the fact table); the split unit is a shard of the same cluster with `Distributed` tables for cross-chain surfaces only. No `Replicated*` engines and no Keeper until an edge needs a read replica or an RPO below the log's retention is required. The `clickhouse-evm` StatefulSet in `k8s/testing` stays a fixture.

Rejected: one ClickHouse per chain (the first proposal is right: N × backups, tiering configs, users.d, dashboards; cross-chain queries become application joins). Rejected: one table across VM types (per-table `parts_to_throw_insert`, numeraire conditionals in MV bodies, destructive per-day `DROP PARTITION` across chains).

### 13.3 The fact table, re-keyed through the sink

```sql
CREATE TABLE pulse.trades_v2 (
  chain LowCardinality(String), token String, block_time DateTime64(3), height UInt64,
  tx FixedString(64), ix_path UInt32, sub UInt16,
  event_key FixedString(32), venue LowCardinality(String), pool String, trader String, is_buy UInt8,
  quote_asset String, quote_amount_raw UInt128, token_amount_raw UInt128, quote_decimals UInt8, token_decimals UInt8, decimals_known UInt8,
  reserves_a UInt128, reserves_b UInt128, fee_raw UInt128, price_quote Float64,
  commitment Enum8('provisional'=0,'confirmed'=1,'final'=2),
  ver UInt64,            -- (producer_epoch << 40) | offset
  is_deleted UInt8       -- 1 on UNDO
) ENGINE = ReplacingMergeTree(ver, is_deleted)
PARTITION BY (chain, toYYYYMMDD(block_time))
ORDER BY (chain, token, block_time, height, tx, ix_path, sub)
SETTINGS non_replicated_deduplication_window = 1000, ttl_only_drop_parts = 1;
```

Populated by `ch-sink-{chain}` from the log with `insert_deduplication_token = "{topic}:{partition}:{first_offset}-{last_offset}"`, plus a one-time backfill from `pulse.trades` (finalized rows only, `commitment='final'`, `is_deleted=0`). Reads switch table by table behind a flag; `pulse.trades` is retired when parity holds for 7 days. This replaces the "most dangerous migration this team runs" (`EXCHANGE TABLES` on the live table) with a second sink and a cutover, which is the concrete operational dividend of the log. A time-first projection is added only if the feed-shaped reads (`WHERE block_time > …` over all tokens) measurably need it.

### 13.4 Materialized views and UNDO

Eight MVs are additive `AggregatingMergeTree`. A tombstone on the fact table does not reach them (F14). Design:

- The sink writes NEW events to a `Null`-engine staging table `pulse.trades_stage`; MVs hang off the stage; the fact table is a second MV target. UNDO events are written **only** to the fact table (as `is_deleted=1` rows) and to a small `pulse.undo_log (chain, height, hash, undone_at)`.
- A `bucket_repair` job (in the sink, on receipt of `UndoRange`) recomputes the affected `(token, bucket)` rows for `candles_1s`, `candles_1m`, `trade_rollup_5m` and `mint_daily` from the fact table with `FINAL` semantics and writes them with a higher version (the AMT targets gain a `ver`-bearing twin or are switched to `ReplacingMergeTree` state rows). At 0.1–0.4 % of slots and ~1 minute of buckets per undo, this is a few hundred small rewrites per day.
- Any *re-insert* path (heal walks, backfills) writes to the fact table only, never to the stage — the `history_heal.rs` double-count class disappears by construction.

### 13.5 Ingestion settings

Batches ≤ 5 s / ≤ 50 k rows of contiguous offsets per partition range; `async_insert` off on the sink path (the sink batches); `max_insert_threads=1`; `parts_to_delay_insert`/`parts_to_throw_insert` set explicitly per table (today unset = 3000 default); old-partition lane semantics kept (they are correct). Commit offset only after the ClickHouse ack. The native Kafka engine is not used for money-path tables (at-least-once, no dedup token, consumers not independently scalable); it is acceptable for analytics-only tables later.

### 13.6 Retention, tiering, backups

Unchanged from the storage-architecture final doc except: `trades_v2` inherits the 60-day hot / cold-to-Blob policy after the cutover; `candles_1s` 14 d; `event_offsets`/`undo_log` 30 d; a nightly finalized-only Parquet export to Blob (`cold_export.rs` exists, inert) becomes the beyond-log replay source. Backups: restore the `clickhouse-backup` sidecar to the running StatefulSet (F23) and rehearse a restore before the log migration begins.

### 13.7 Query patterns the schema must serve

Per-token history and candles (token-first key); per-wallet fills (`wt.fills`, wallet-first, keep); feed-shaped "everything in the last N minutes" (partition prune + optional time-first projection); cross-chain surfaces (`Distributed` only when sharded); AI market tools (bounded SETTINGS, `st_ai_sql` profile). The deleted per-trader read stays deleted; `wt.*` is the per-wallet surface.

---

## 14. Redis Analysis

### 14.1 What Redis should be

| Role | Keep? | Notes |
|---|---|---|
| In-region Pub/Sub leaf for derived frames (`board:{chain}`, `{chain}:room:events`, `bots:events:{user}`, `bots:events:critical`, scalar channels) | **Yes** | Contracts assume loss + repair. Consumers move to RESP3 push with bounded senders. Partition channels by chain from day one. |
| Current-state hash `state:{chain}:{token}` | **Yes** | ~50 B per token; written on change by the state builder; TTL-less; replaces the 350–480 MB snapshot hash for st-api reads. |
| Locks with fencing tokens (`indexer:leader`, `st-api:writers:leader`, per-task locks) | **Yes, home region only** | Add a fencing epoch to `st-api:writers:leader` (today "no fencing", `leader.rs:31-33`). |
| Idempotency `swap:idem`, money headroom `walletfree/*` Lua, `ADMIT_LUA` | **Yes, home region only, fail-closed** | `swap:idem` fails open on Redis error today (`swap_idempotency.rs:252-255`); for money paths the correct failure is *refuse*. |
| Rate limits `rl:user`, `authip` | Yes | Fail-open is acceptable here. |
| `botcmd:{shard}` stream + PEL | Yes | ACK on success only; dead-letter on repeated failure; rename `REGION` → `BOT_SHARD`. |
| Address books, small caches | Yes | Chain-namespaced. |
| Registry snapshot / ledger / meta | **No** | Local checkpoint + log cursor. Removes the 1 s rewrite, the Lua write fences on snapshots, the standby's 3 s full HSCAN, and the 2026-08-11 OOM class. |
| Event transport for durable consumers (`signals:trades`, `grpc:wallet:*`, `bots:events` for the notification writer) | **No** | The log. Pub/Sub twins may remain for latency-only consumers. |
| `price:updates`, `token:*`, `grpc:new_tokens/pump_trades/raydium_pools`, `birdeye:sub_ref`, `trenches:*` | **Delete** | Dead or duplicate. |
| Cross-region replication | **Never** | A replica ships the whole keyspace and every write primitive breaks on the replica (§C.4 of the audit); edges run an independent Redis filled by the relay. |

### 14.2 Memory, hot keys, fan-out, failure

- Memory: 1.42 GB today, ~1.0 GB of which is the snapshot hash. After removal: < 200 MB. `maxmemory` stays `noeviction` (correctness keys must fail loudly).
- Hot keys: none remain after the snapshot hash is gone; `state:*` writes are O(changed tokens per tick).
- Pub/Sub amplification: 3.6× today (79.5 MB/s out for 22 MB/s in per the August measurement; 5.9 MB/s out at 16:30 today). With per-user bot channels hard-on and `price:updates` removed, per-pod ingest is dominated by `pulse:events` + `room:events` (~500 msg/s per pod). Ceiling ~650 k msg/s per instance (Centrifugo measurement) — two orders of magnitude of headroom. Sharded Pub/Sub (`SSUBSCRIBE`) or client-side sharding by chain is the scaling path if ever needed.
- Failure: after the snapshot moves off Redis, a Redis loss costs *staleness* (relays STALE → snapshot on return; st-api scalar reads fall back to the state builder's HTTP) and *halts money paths fail-closed* (no idempotency, no headroom ⇒ no new buys/swaps; sells continue on the Postgres claim). Ingest and the log are unaffected. The indexer must stop treating lease loss as `exit(70)` — a lost lease should stop *publishing* (fenced), not stop the process.
- HA: warm standby + promotion (the `anand/redis-replica-setup` branch) is sufficient once Redis holds no truth. Sentinel is not needed at this size.
- Client library: redis-rs 0.27 → ≥ 1.x; every `get_async_pubsub()` site (13 in st-ws-server, st-sniper and st-api on `origin/main`) moves to `MultiplexedConnection` RESP3 push with `tokio::sync::mpsc::Sender` (bounded), `try_send` on overflow with a per-channel drop counter and a `resync` signal. This is the fix for both recorded OOM incidents and it is independent of every other decision in this document.

---

## 15. WebSocket Analysis

### 15.1 What exists (production, `origin/main`)

Two sockets. `/pulse` (board plane): per-pod `PulseRelay`, `(epoch, tick)` clock from the indexer's fenced publisher, refcounted `Bytes` per frame, one-slot mailbox per session (a behind session costs O(1)), ring of ≤ 15 s / 226 frames, snapshot every 10 s, `?enc=deflate` shared compression, measured 0.49 MiB + 0.10 mCPU per session (≈ 2,560 sessions per pod at the 1280 Mi limit). This is a sound design and it matches the industry pattern (§6.4). `/ws` (session plane): rooms, per-token data, user facts, global scalars, request lanes; per-session conflating backlog with latest-wins keys and a bounded reliable lane; **but every broadcast walks every session on the pod** (`M:manager.rs:2857, 2943, 3040, 3340`), the room conflation key merges four frame kinds (a parked candle close is superseded by a stats tick), every Redis subscription is unbounded, and guests are admitted with no caps and 64 MiB inbound frames.

### 15.2 Design from first principles

```
client ──(CF anycast, WS proxied, hostname per region)──► Azure LB (no affinity) ──► ws-relay pod (stateless)
                                                                                      │
        ┌──────────────── per pod ────────────────┐                                   │
        │ Subscriptions: per-key index              │◄─ subscribe/unsubscribe ─────────┤
        │   room:{chain}:{token} → [session ids]    │                                  │
        │   user:{id}            → [session ids]    │                                  │
        │   board:{chain}:{group}→ [session ids]    │                                  │
        │ Ingress: one bounded RESP3 push consumer per channel family (try_send + drop counter)
        │ Fan-out: encode once per (frame, encoding); lookup index; try_send Arc<Bytes> per subscriber; never O(all sessions)
        │ Per session: one-slot latest map per key (state) + bounded FIFO (facts) + cursor per plane
        └──────────────────────────────────────────┘
                     ▲ Redis Pub/Sub (in-region leaf): board:{chain}, {chain}:room:events, bots:events:{user}, bots:events:critical, scalars
                     │
        state-builder-{chain} (leader, fenced): board ticks ≤ 10 Hz + snapshot 10 s; room frames ≤ 4 Hz coalesced per token; per-card version
```

Decisions, each answering a brief item:

- **Consume state, not events.** Relays consume derived frames only (board ticks, room frames, user facts, bot events); never raw chain events. The reduction happens once, upstream.
- **Subscription registry stays per-pod, in memory, rebuilt by the client on reconnect.** No shared subscription store; that is what keeps relays stateless and lets them run anywhere. Add the missing **per-key index** (F7).
- **Connection count.** 2,560 pulse sessions per pod at today's limits; `/ws` sessions cost ~0.5 MiB worst case each when stalled (4,096-key backlog). Target: 10 k sessions per pod at 2 GiB with the index in place; scale by pods behind the LB with `topologySpreadConstraints` (present) and readiness on `/pulse/ready` (not the TCP probe).
- **Hot subscriptions.** One frame per tick per hot room regardless of viewers (indexer coalesces); per pod the cost is one encode + N `try_send`. 100 k viewers × ~2 KB × 4 Hz ≈ 0.8 GB/s of *identical* bytes across the fleet — an egress and pod-count problem (≈ 8–16 pods at 1 Gbps), not a compute one. Above that, a Cloudflare Durable Objects broadcast tier per hot room (hibernation, free egress; §23) — trigger-gated, not now.
- **Slow clients.** Latest-wins per key for state; bounded reliable lane; `user_resync` after overflow; 4008 kick after 10 s of continuous refusal. Fix the conflation key to `(BK_ROOM, token, kind)` so `Bar` is never superseded by `Stats`. Keep `/pulse`'s one-slot mailbox.
- **Reconnect and missed events.** `/pulse`: dial with `(epoch, tick)` → ring ticks or snapshot (built). Rooms: per-room `seq` exists; add `epoch`; a gap or foreign epoch ⇒ room snapshot. User facts: `user_resync` → REST `since_id` (built). Bot events: per-user `(epoch, seq)` from the durable `bot.events` topic so a reconnecting client can ask "since seq S" (today: nothing).
- **Sequence numbers.** Every frame on every plane carries `(key, seq, epoch)`; a 1 s heartbeat per plane carries the latest seq (Coinbase/MoldUDP64 pattern) so "quiet token" and "dead subscription" are distinguishable.
- **Compression.** Shared raw-DEFLATE once per frame per pod is the right call given axum/tungstenite have no `permessage-deflate`; consider zstd-stream per socket only if bandwidth becomes the cost driver (Discord: −40 %).
- **Batching.** Board 100 ms, rooms 250 ms today; expose per-subscription `interval` (Bloomberg-style) so a passive tab can ask for 1 s and an active terminal for 100 ms.
- **Regional routing.** Hostname per region behind Cloudflare (Axiom's shape); a relay pod in an edge region is identical except its Redis is the edge's, filled by the relay sink (§17).
- **Admission.** Land the uncommitted admission work on `origin/main`: per-IP/per-user caps, handshake bucket, 32 KiB inbound cap, `WS_DENY_GUESTS` for `/ws` (the FE never opens a logged-out `/ws`), guest scope `Viewport` for `/pulse`.
- **Retire** st-api's embedded `/ws` and `price:updates`; deliver the tape on one lane (room `Trades`), not two.

### 15.3 Should WS consume events or state changes?

State changes, only. The one place raw events would be justified is a "raw tape" for power users; that is a room frame with a bounded window, still produced by the state builder. Bots are the only consumers of the event log.

---

## 16. Bot Architecture Analysis

### 16.1 What exists

One process, one region, 446 tasks (42 live, ~404 paper), every `signals:trades` frame deep-cloned into every bot's single FIFO mailbox, gates evaluated per frame per bot (~90 k evaluations/s, ~4–5 M allocations/s), a 2 s heartbeat that competes with the mailbox, in-RAM buy guards, a Postgres sell claim, an internal broadcast that loses 22 % of emitted events before classification, and a 7.7 k/s output stream of which ~99 % is `BotWatchUpdate` scorecards. Restart = sequential spawn with ~5 Postgres queries per bot under `Recreate`.

### 16.2 Design

```
evt.{chain}.v1 (log, consumer group bot-{chain}-{shard})        ctl.{chain}.v1 (UndoRange, Watermark)
        │                                                              │
        ▼                                                              ▼
 bot-shard (one per shard; fenced lease in Postgres: bot ownership + lease epoch)
   ├─ Consumer sidecar task: decode once → dedupe ring (event_key) → classify commitment/step → interest lookup
   ├─ Interest index: token → {bot ids with a position, watch entry, or config match}; wallet → {copy bots}
   ├─ Last-value cache: token → latest Swap-derived scalars (for cold-start decisions, never for sells)
   ├─ Per-bot actor: TWO lanes — critical (own positions' tokens, manual buy/sell/stop, UNDO for held tokens) drains first;
   │                 discovery (new tokens, filters) bounded latest-wins per token; per-bot cursor (partition → offset)
   ├─ Decision → durable intent BEFORE any signing:
   │     INSERT bot_order_intents(bot_id, chain, token, side, intent_epoch, trigger_event_key, client_order_id) ON CONFLICT DO NOTHING
   │     (unique (bot_id, chain, token, side, intent_epoch)); a replayed trigger hits the same row ⇒ no second submit
   ├─ Execution: unchanged rails; confirmation watcher survives restart (reads open intents on boot, polls signature status)
   ├─ Sell claim: unchanged (bot_sell_claims), now keyed (bot_id, chain, token, sell_epoch)
   └─ Outputs: bot.events.v1 (durable, key=user_id, classified BEFORE any queue) + Pub/Sub twins bots:events:{user} / :critical (latency)
 paper-shard: same binary, PAPER=1, its own deployment, its own consumer group, never in the live process
```

Why each element:

- **Isolation from WS**: bots read the log, not Pub/Sub. A relay stall, a Redis hiccup, or a WS burst cannot touch bot latency; a slow bot shard accumulates lag on *its* group only.
- **Delivery guarantees**: at-least-once from the log, effectively-once decisions by `event_key` + cursor, exactly-once *orders* by the intent row. This is the Binance `clientOrderId`/Coinbase idempotency-key pattern moved to the only place that can enforce it (Postgres), and it is the precondition for enabling replay on live bots (F3).
- **Ordering**: per token from the partition; UNDO for a held token goes to the critical lane and raises `position_review` — the on-chain trade landed regardless; the *signal* was wrong (the first proposal has this right).
- **Replay and "caught up"**: on boot or after lag, the shard replays from its cursor with decisions in *dry* mode until it sees an event with `ingest_ts_us` within N seconds of now, emits `caught_up`, then arms execution — Databento's "replay completed" marker. Time-based exits are evaluated against block time, not wall time, during replay.
- **Interest index**: turns O(frames × bots) into O(frames + interested bots). Today's discovery filters run all 16 gates for every bot on every frame of every old token; with an index keyed by `(token, config class)` a gate set is evaluated once per frame per distinct config class.
- **Paper isolation**: 404 paper bots are 90 % of CPU and events and 0 % of money. Their executor is a single `StdMutex` AMM. A separate deployment gives live bots their own core budget and lets paper scale on cheap nodes. This is the single cheapest large win in the bot tier and it needs no transport change.
- **Sharding**: by user (`crc32(user_id) % N`), each shard subscribing to all partitions of its chains at N ≤ 4 (deserialize cost is O(events); evaluation is O(interested)); partition-range ownership only when a shard's decode CPU dominates. Fenced lease per shard in Postgres (`bot_engine_heartbeat` exists, warn-only today) — a shard refuses to act on a bot whose lease epoch it does not hold.
- **Outputs**: classify *before* the broadcast (today the class-blind broadcast drops money-truth events); `BotTradeOpened/Closed/Failed` go to the durable topic and the `:critical` channel; `BotWatchUpdate` scorecards are throttled per bot to ≤ 1 Hz and go only to the shed lane. Notification/gamification/PostHog writers consume the durable topic with an idempotent `event_key` index.
- **Restart**: batch-load bot state (one query per shard, not five per bot); warm standby with the lease; deploys are no longer engine outages.

### 16.3 Copy-trade

Today runs in st-api and only paper-logs from a wallet event that carries no mint/amount/side. Under the target design a copy bot is a bot with a wallet interest; the shard's wallet index maps `trader → {copy bots}` from the same `Swap` events (which carry trader, token, side, amounts). No wallet topic is needed for this.

---

## 17. Multi-Region Analysis

### 17.1 Options

| Option | Verdict |
|---|---|
| Global event bus (stretched cluster) | Reject: cross-region Raft/ISR latency on every produce; egress on every event; nobody in the industry does this for market data. |
| Regional event buses with global aggregation | Reject as premature: no consumer needs region-local *durable* data; money is single-writer; a global aggregation layer is a second product. |
| Global ingestion + regional distribution | **Selected in degenerate form:** ingestion is per *chain home region* (not "global"); distribution of derived frames to edges. |
| Regional ingestion + global aggregation | Reject: duplicating a LaserStream feed per region is ~$900–1,300/mo per region for *worse* data (Frankfurt is closest to ~67 % of Solana stake). |
| Hybrid | The selected design is the hybrid: chain home regions (Solana FRA; EVM chains where their sequencer/providers are closest) + user edge regions. |

### 17.2 What lives where

| Concern | Home region (per chain) | Edge region |
|---|---|---|
| Adapter, log, state builder, ClickHouse, bots, st-ai | yes | never |
| Redis | core (locks, idempotency, control stream, state hash, Pub/Sub leaf) | independent local instance: Pub/Sub leaf + cache only |
| WS relays | yes | yes (identical image) |
| st-api | RW | read-only; every mutation proxies home (split `swap:idem`/headroom = double spend) |
| Postgres | one, global | via home |
| Relay sink | — | one small consumer: tails a compact mirror (`rt.{chain}.*` topics via Redpanda Connect kafka→kafka, or a NATS mirror), republishes into the edge Redis; interest-filtered per-user bot events |
| Cloudflare | geo-steering to `ws-{region}` hostnames; REST base global | |

Bandwidth: a region needs the derived planes (~37 KB/s measured for the board tick; ~100 KB/s with rooms and per-user events at today's population) — $5–15/mo of inter-region egress. Client-facing egress is the real line item: 1 MB/s aggregate ≈ $229/mo in the US, $316 in APAC (§23).

### 17.3 Consistency and failure

Strong: money, locks, bot ownership (home). Eventual (seconds): boards, rooms, caches at edges. Never replicated: raw, the event log beyond home. Edge dies → Cloudflare re-steers, clients reconnect with cursors. Home of chain X dies → chain X is down (boards freeze STALE with the flag visible, bots halt with no double-execution risk), other chains unaffected; recovery via a standby adapter region for that chain (an HA measure, not a scaling one). Network partition home↔edge → edge serves STALE; relay resumes from the mirror's offset or snapshot.

### 17.4 When

Not in 2026 unless a measured cohort of users outside Europe has TTFB > 300 ms on the board *after* the terminal snapshot is served from cache and Cloudflare Pro's routing fix (2026-09-01) is in place. The first edge should be Cloudflare Durable Objects for the board plane if the trigger fires before the log migration completes (no new region, no new Redis, free egress), and a full edge region only if `/ws` rooms and user facts also need locality.

---

## 18. Failure Analysis

Each scenario: what happens today (PROD/CODE), what happens under the first proposal, what happens under §28. "Loss" means facts lost, not latency.

| # | Scenario | Today | First proposal | Recommended (§28) |
|---|---|---|---|---|
| 1 | Solana indexer dies (30 min) | Boards freeze; bots blind but heartbeat re-evaluates on stale reserves every 2 s (stop-losses fire on stale prices); on restart: Redis hydrate + CH replay bounded by TTL; LaserStream 24 h replay but fork-true only 20 min ⇒ the replayed 30 min is finalized-only (fine) **but re-delivered into a registry with no dedupe** ⇒ over-count. Loss: forked-slot handling, counters inflate. Recovery: minutes to an hour (cold boot at 341 k cards). | Same registry, same over-count; standby takes lease ≤ 10 s after Phase 4. | Standby state builder already tailing the log takes over ≤ 10 s; adapter standby resubscribes with `from_slot` = last cursor; dedupe ring drops re-deliveries; UNDO for any slot that died meanwhile arrives from the provider's slot statuses (within the 20-min ring) or from the confirmed/finalized reconciliation (beyond it). Loss: none. Recovery: seconds (state), minutes (adapter gap). |
| 2 | Base indexer 30 min behind | (EVM lane) permanent gap: heal ranges recorded, never walked. | Heal walk feeds the log. | Adapter checkpoint + `eth_getLogs` gap-fill emits NEW events with `commitment` derived from current safe/final heads; consumers see a burst; bots in replay mode until `caught_up`. Loss: none. |
| 3 | Redis unavailable | Indexer leader lease lapses → `exit(70)` → cold boot; WS dark; bots trade blind; `swap:idem` and rate limits **fail open**; snapshot flush fails. | After Phase 4: staleness only; bots halt execution (no `swap:idem`) — but the bot path has no `swap:idem` today, so this row was wrong. | Ingest, log, sinks, bot *decisions* continue; lease loss stops publishing (fenced), not the process; money paths fail **closed** (no new buys/swaps), sells continue on the Postgres claim; relays STALE → snapshot on return. Loss: none. |
| 4 | Log loses a broker | N/A | 1 broker: total stall of every durable consumer until the node returns (13-min Azure freeze precedent). | RF=3, `min.insync.replicas=2`: leader election in ms; producers retry; no loss. Two brokers down: producers spool to local disk (bounded, alert at 50 %); consumers pause. |
| 5 | ClickHouse unavailable | Writer retries 3× then drops to the gap healer; 30 k flush errors in 30 d; creates/graduations `let _ = try_send` silently. | Sink resumes from offset — no loss within 7 d. | Same; plus the fact table's dedup token makes the retried batch a no-op; MVs fed from stage are consistent because the stage insert and the fact insert are one batch. |
| 6 | One WS region disappears | N/A | CF re-steer; cursors → catch-up or snapshot. | Same. |
| 7 | Bot consumer stops acknowledging | Pub/Sub: frames are gone; internal broadcast lags; nothing durable. | Lag on its group; replay on recovery with per-bot offsets; "PG claims prevent double-buy" (false today). | Lag on its group; on recovery replay in dry mode until `caught_up`; intents make any re-decision a no-op; alerts on lag > 2 s and on "no `caught_up` within N min". |
| 8 | One token at 100× | One lane saturates (all its txs hash to one lane) → `send().await` blocks the provider socket → disconnect → rewind → duplicates; 24 h window ring grows ~1 GB/h; room mailbox (1024) overflows in 100 ms silently; `/ws` fan-out O(F×S). | Relay tier OK; indexer unchanged. | Adapter: lanes route by slot then mint, and the *producer* absorbs bursts (async, byte-bounded, disk spool) so the socket is never blocked; state builder: fixed-slot time buckets, incremental holder counters, one owner task per partition range; relays: index + one encode per frame. Measured reality (§21): Solana's hottest mint is 92 trades/s; the design is sized for 10 k/s on one key anyway. |
| 9 | Provider sends duplicates | Counted twice in RAM, Redis and MVs; collapsed only in the CH fact table at merge. | Dedupe by `event_id` "everywhere" — but emission is post-registry, so RAM state is already double-counted. | Adapter dedupe ring before the log; sink dedup token; state builder `event_key` window; bots `event_key` ring + intents. |
| 10 | Reorg (Solana fork / Base sequencer reorg / Robinhood feed change) | Nothing; forked trades permanent. | `Retract` per event on a ledger that does not exist; tombstone reaches the fact table only. | Adapter emits `UndoRange(height, hash)` to every partition; state builder restores pre-images and bumps versions with `corrected`; sink tombstones + bucket repair; bots `position_review` on held tokens; clients see a correction flag. Loss: none; latency: one tick. |
| 11 | Network partition home ↔ edge | N/A | Edge STALE; relay reconnects, reads `snap`. | Same. Money never at the edge. |
| 12 | Bad deploy emits malformed events | Consumers panic or mis-parse silently (hand-mirrored structs). | Schema by Protobuf; unknown fields ignored. | Protobuf + schema registry with compatibility checks in CI; sink quarantines undecodable records to a DLQ topic with the offset; state builder skips and counts; producer epoch lets a rollback fence the bad term. |
| 13 | Incompatible schema migration | Break. | `v2` topic, dual-produce, consumer switch. | Same; plus the fact table's `schema` column and a parity job for the overlap window. |
| 14 | Consumer bug needs a 48 h replay | Impossible (provider 24 h, fork-true 20 min; no consumer cursors). | Reset group offset to a timestamp; CH dedupes; bots dedupe. | Reset the group's cursor; sink: replay is idempotent by dedup token, MVs unaffected because replays go to the fact table only; state builder: rebuild from checkpoint + replay; bots: dry-mode replay with intents making re-decisions no-ops; beyond 7 d: the nightly finalized Parquet export. |

Recovery times under §28: state builder failover ≤ 10 s (standby warm), adapter gap ≤ provider replay window, sink and bots = lag only, ClickHouse outage = lag only, Redis loss = staleness plus money paths closed until return.

---

## 19. Reorg / Finality Analysis

### 19.1 Model

`commitment ∈ {PROVISIONAL, CONFIRMED, FINAL}` on every event; `step ∈ {NEW, UNDO, IRREVERSIBLE}`; a per-chain reversible tail depth *d* (runtime parameter). Chain mapping:

| Chain | PROVISIONAL | CONFIRMED | FINAL | Undo signal | Tail depth today |
|---|---|---|---|---|---|
| Solana | `processed` | `confirmed` (≥ 66 % stake, 1–2 slots) | `finalized` (≥ 32 slots) | Yellowstone `SlotStatus::DEAD` / a `CONFIRMED` on a different `parent`; beyond the 20-min ring, reconciliation of `processed` events against `confirmed` blocks | ~32 slots (Alpenglow: a few, from 2026-09-28) |
| Base | `unsafe` / Flashblocks `pending` | `safe` | `finalized` | `newHeads` parent-hash mismatch; `removed: true` logs; Substreams rule for partials (no undo between partials of one height) | minutes (safe ~5–10 min; finalized ~15–20 min) |
| Robinhood Chain | sequencer feed (~100 ms preconf) | L1 batch posted | assertion confirmed | parent-hash mismatch; feed reorg "in exceptional circumstances" | L1 batch cadence + challenge window (measure) |

### 19.2 Propagation

- **Adapter**: tracks `(height → hash, parent)` for the tail; emits `UndoRange` when a height's canonical hash changes or a slot is declared dead; emits `Watermark` when `last_final_height` advances; re-emits the canonical events for a reorged EVM range as NEW after the UNDO.
- **Log**: UNDO and Watermark are written to every partition (the producer fans them out) so any single-partition consumer sees them in order relative to that partition's events.
- **State builder**: undo log of pre-images for the tail; on UNDO restore in descending height order, bump card versions, publish diffs with `corrected: true`; on Watermark drop pre-images ≤ the watermark and clear `provisional` on cards.
- **ClickHouse sink**: on UNDO write `is_deleted=1` rows (same key, higher `ver`) for every event of the voided heights (the sink keeps a small `(height → event keys)` map for the tail) and enqueue bucket repair (§13.4); on Watermark update `commitment` via the next batch's rows (or leave `commitment` as ingested and expose "final ≤ H" from the `watermark` table — cheaper; chosen).
- **Bots**: UNDO on a held token → critical lane → `position_review` event; never auto-reverse. Buy triggers may be gated per bot config on `CONFIRMED` (default for live money) or `PROVISIONAL` (opt-in "degen" mode with the risk stated).
- **WS clients**: `provisional` and `corrected` flags on cards and tape rows; a corrected count in the board tick.

### 19.3 What the 20-minute provider ring implies

LaserStream carries true fork semantics for ~20 minutes and finalized-only beyond (CONFIRMED). Therefore: (a) live UNDO handling is exercised only inside that window; (b) any replay/backfill beyond it is a **separate, finalized-only code path** that must never emit PROVISIONAL events; (c) an adapter outage longer than 20 minutes must reconcile the PROVISIONAL events it emitted before the outage against the finalized stream on return (emit UNDO for any not present). Alpenglow shrinks the tail but does not change this structure.

---

## 20. Backfill / Replay Analysis

### 20.1 Two paths, never mixed

- **Live path**: adapter → log (`evt.{chain}.v1`), all steps, PROVISIONAL → FINAL.
- **Backfill path**: `backfill-{chain}` job → `evt.{chain}.backfill.v1`, **IRREVERSIBLE only**, sourced from the provider's finalized replay (LaserStream `from_slot`, Alchemy 48 h), from `eth_getLogs`, from Old Faithful + `jetstreamer` for deep Solana history, or from the nightly finalized Parquet export. Consumers: the ClickHouse sink (writes to the fact table only, never the stage) and, optionally, a rebuild-mode state builder. Live bots and relays never subscribe to it.

### 20.2 Operations this enables without stopping the platform

| Operation | How |
|---|---|
| Re-index a chain / add a protocol | Deploy the new decoder in a shadow adapter that reads the raw spool (EVM) or provider replay (Solana) into `backfill.v1` with a new `venue`; the sink writes the new rows; the live adapter picks up the decoder on the next deploy. |
| Fix a parser bug | Same shadow adapter over the affected range; rows carry a higher `ver`; `ReplacingMergeTree` keeps the corrected row; MVs repaired per bucket. |
| Rebuild derived state | Start a state builder with an empty checkpoint against `evt.{chain}.v1` from the earliest retained offset (7 d) or from a checkpoint + `backfill.v1` for older ranges; promote when `caught_up`. |
| Rebuild ClickHouse | New table + new sink consumer group from offset 0 of the log (7 d) + backfill topic for older ranges + one-time copy from the old table; cut over reads table by table. |
| Replay events for a consumer | Reset the group's cursor; consumers are idempotent by design (§20.3). |
| Recover from an outage | Adapter resumes from cursor within the provider window; beyond it, the backfill job fills `[last_cursor, resume_height)` as IRREVERSIBLE and the live adapter reconciles PROVISIONAL leftovers with UNDO. |

### 20.3 Idempotency contract for every consumer

Sink: `insert_deduplication_token` per contiguous batch + `ReplacingMergeTree` key + `ver`. State builder: `event_key` window + checkpoint cursor. Bots: `event_key` ring + intent rows; dry-mode replay until `caught_up`. Notifications: unique index on `event_key`. Relays: none needed (state).

### 20.4 Replay speed targets

Sink: 50 k rows/s per instance (ClickHouse insert-bound); 7 days at today's rate (≈ 180 M trade events) in ~1 h with one instance, 15 min with four partition ranges. State builder: bounded by the fold (~20 k events/s per core measured indirectly from today's 4-lane budget); checkpoint every 60 s keeps boot replay under a minute. These are benchmark items in §26.

---

## 21. Hot-Token Analysis

### 21.1 Measured skew (PROD, ClickHouse `pulse.trades`, 2026-09-10)

| Quantity | Value |
|---|---|
| Trades / 24 h | 20.0 M across 68,804 mints |
| Busiest mint share of daily trades | 0.68 % (135,789 trades) |
| Top-10 mints combined | ~5.0 % |
| Per-mint trades / 24 h: p50 / p90 / p99 / p99.9 / max | 6 / 192 / 4,880 / 36,252 / 135,789 |
| Peak trades on one mint in one minute (7 d) | 5,530 (≈ 92/s) |
| Peak total trades in one minute (7 d) | 34,650 (≈ 577/s) across 567 mints |

Event skew is real (p99.9 is 6,000× the median) but the absolute rate on the hottest key is under 100 events/s. A Solana hot token is therefore **a subscriber problem** (one room, up to 100 k viewers) and, secondarily, an **accumulation problem** (uncapped windows and holder maps on one key), not a partition-throughput problem. Base or Robinhood launches on a single launchpad could produce a hotter single key; the design below tolerates 10 k/s on one key anyway.

### 21.2 Where one hot key breaks the system today

1. Ingest: all single-mint txs for the key hash to one of four lanes; the lane blocks the provider socket when full (F1, F8 scenario).
2. Registry: whole-card clone per trade; three holder-map scans per trade; 24 h window ring grows without a count cap (≈ 1 GB/h at 10 k tps).
3. Fan-out inside the indexer: `broadcast(16_384)` wraps in 1.6 s at 10 k tps; every bridge lags and drops.
4. Room actor: input mailbox 1024 overflows in 100 ms; drops are silent.
5. `/ws`: O(all sessions) per frame on one task; for 100 k viewers on one pod that is 100 k HashSet probes and mutex locks per frame.
6. Bots: every frame to every bot regardless of interest.

### 21.3 Design for hot keys

| Layer | Mechanism |
|---|---|
| Adapter | Route by `(slot, mint)` with work-stealing across lanes within a slot; producer with byte-bounded async queue + disk spool; never block the socket. |
| Log | Per-key partition is fine at 10 k/s (a partition handles tens of MB/s); no special casing. |
| State builder | One owner task per partition range; fixed-size time buckets (1 s × 86,400 or 1 m × 1,440 slots per window) instead of a per-trade deque; incremental holder-class counters updated on delta, not rescanned; coalesce card diffs per tick (already true for the board). Cost per hot key becomes O(1) per trade + O(1) per tick. |
| Room frames | Coalesced per token per 250 ms (exists); tape rows capped per frame with `dropped_n` (exists); bounded mailbox with a **metered** drop and a `resync` marker (drops are silent today). |
| Relays | Per-key subscriber index; one encode per (frame, encoding); N `try_send`s of an `Arc<Bytes>`; fan-out off the subscriber task. 100 k viewers × 2 KB × 4 Hz ≈ 0.8 GB/s of identical bytes across the fleet ⇒ 8–16 relay pods at 1 Gbps, or a Cloudflare DO broadcast shard per hot room (hibernation, free egress) above that. |
| Subscription sharding | A hot room's viewers are spread across relay pods by the LB already (no affinity); no per-room pod pinning is needed because relays are stateless replicas of the same stream. |
| Sampling | Only on the tape (bounded rows per frame) and the bot discovery lane (latest-wins per token). Never on price/state (conflated, not sampled) and never on facts (the log). |
| Latest-value cache | `state:{chain}:{token}` in Redis and the bot shard's LVC serve cold starts without touching the fold. |
| Bots | Interest index; a hot token with 1,000 interested bots costs 1,000 evaluations per frame, not 446 × every frame. |

---

## 22. Backpressure Analysis

Scenario: the adapter emits 10× what a consumer can take.

| Stage | Today | Recommended |
|---|---|---|
| Provider → adapter | Bounded lanes; full lane blocks the socket → provider disconnect → 31-slot rewind → duplicates. **Positive feedback loop.** | Provider stream is read unconditionally into a byte-bounded ring; the decoder is the one component sized vertically (it is ~2 cores today); if the ring fills, the adapter *sheds by skipping to the provider's cursor and emitting a `CoverageGap` control event* rather than stalling the socket, and the backfill job fills the gap as IRREVERSIBLE. A metric on ring depth pages before shedding. |
| Adapter → registry (today) / adapter → log (target) | The registry fold is inline on the lane thread. | The producer is async with a byte-bounded queue and a bounded on-disk spool; the log is the buffer. The registry becomes a consumer and can lag without touching ingest. |
| Log → consumers | N/A | Pull; lag is a number per group; nothing upstream slows. Sink: bigger batches. State builder: it is the conflation point. Bots: critical lane first; discovery lane latest-wins per token; dry mode when lag > 2 s. |
| State builder → Pub/Sub | Broadcast lag = silent drop with a throttled `resync`. | Ticks at a fixed cadence carry *net* diffs; a burst changes tick size (bounded by table caps), not tick count. Publish failures counted; a fenced publisher never blocks the fold. |
| Pub/Sub → relays | Unbounded redis-rs queues (OOM class). | Bounded push sender; overflow = drop + counter + `resync`; relay readiness drops when its ingest lags > N s. |
| Relay → client | Per-session latest-wins + bounded reliable lane + kick. (Good.) | Same; fix the room conflation key; per-subscription `interval`. |
| Home → edge | N/A | Pull (mirror consumer) + compacted snapshot; a slow WAN yields lag then snapshot, never a backlog. |

Priorities under overload: structural facts (creates, graduations) > money facts (fills, UNDO for held tokens) > state (prices, boards) > tape > scorecards. Sampling only in the tape and the discovery lane; dropping only at the relay's per-session caps and the bounded push sender (metered).

---

## 23. Cost Analysis

### 23.1 Where money goes today (PROD, September 2026)

| Driver | Value | Note |
|---|---|---|
| Helius | 212.1 M / 200 M credits (106 %); LaserStream 142.8 M (67 %), RPC 53.7 M, DAS 14.3 M; 13.0 TB/mo uncompressed stream; overage $5/M credits ⇒ ~$60 this cycle, rising | Professional $999/mo; streaming 20 credits/MB (billed compressed, ~3.2× less than the dashboard number) |
| Azure compute (list) | apparm 2 × $108, botdf4 $213 (x86 F4als, 74 % dearer than D4ps with half the RAM), chpoole4 2 × $161, dataarm8 $245, obsd4 $123, staging 2 nodes ≈ $284 | ≈ $1.4 k/mo |
| Disks | P20 $80.54 (ClickHouse), Redis P10 | Blob cold tier op-priced; $250–680/mo in July before fixes, ~$5–30 after |
| Egress | in-region free (inter-AZ free) | no cross-region traffic yet |

### 23.2 Red-team of the first proposal's cost claims (Azure retail prices, GWC, 2026-09-10)

| Claim | Check | Verdict |
|---|---|---|
| 1 TB Premium PVC ≈ $150/mo | P30 = $148.68; Premium SSD v2 at P30 spec = $112.5 (zonal) | Holds; v2 is 24 % cheaper |
| 3 × D4ps brokers ≈ $370/mo | $367.9 compute; + 3 disks $230–446 ⇒ **$600–815 all-in** | Understated by ~2× |
| 13 MB/s WAN ≈ $1.7 k/mo | 34.2 TB × $0.05 = $1,712 (inter-continental from EU); $2,880 as internet egress | Holds |
| Edge region $250–350 + $5–15 egress | Compute holds for a 2-node pair with AKS Standard ($73) and LB ($22); the "$5–15" is *ingest replication only*. **Client WS egress at 1 MB/s aggregate = +$229/mo (US) / +$316 (APAC)** | Omits the dominant line |
| New chain ≈ $250/mo | Provider-fed via a shared QuickNode Scale ($499, includes Yellowstone) or Chainstack Pro ($199) + Flashblocks: $250–450. Alchemy Flashblocks alone ≈ $326/mo; an Alchemy logs firehose is bandwidth-priced ($16–18/GB). Self-hosted Base Reth node ≈ $840 + L1 RPC | Holds only with the right provider mix; 4× off if self-hosted |
| Staging tee → log mirror "saves ~40 % of LaserStream credits" | Staging consumes the prod tee (in-cluster copy, zero credits). The second billed connection is the holder-account stream. | **Unverified; likely wrong** |
| Redis memory −1.3 GB after Phase 4 | Snapshot hash is ~1.0 GB of 1.42 GB | Holds |

### 23.3 Where a 10× cost overrun would come from

1. Duplicating the provider feed per region or per environment (each full LaserStream copy ≈ $900–1,300/mo). Mitigation: one subscription per chain; mirror derived frames; keep the tee for parser CI on a schedule.
2. Client-facing egress at scale: 100 k concurrent viewers on a hot token at 2 KB × 4 Hz = 0.8 GB/s ≈ 2 PB/mo ≈ $100 k+/mo on Azure egress. Mitigation: shared compression (−60 %), per-subscription cadence, and a Cloudflare DO/Workers broadcast tier (egress free; ~$220/mo per ~5 k continuously-active clients per the official pricing example scaled) once viewers per hot room exceed what 8–16 pods serve.
3. Alchemy WSS as a firehose (bandwidth-priced). Mitigation: QuickNode Streams / Chainstack for the firehose; Alchemy only for targeted subscriptions.
4. ClickHouse cold tier operations (already bitten twice). Mitigation: immutable cold parts, no re-merges, nightly Parquet export instead of hot-path cold reads.
5. Kafka retention creep: "keep 30 days just in case" at 10 chains × 10× = 2.4 TB × 30/7 × 10 ≈ 100 TB. Mitigation: 7 days on disk; beyond that the fact table and the finalized export.
6. Paper bots on the money node (90 % of bot CPU on an x86 F-series node). Mitigation: paper shard on a D-series arm node at ~$61–123/mo.
7. Per-pod full-firehose ingest on relays (fixed by per-user channels; keep it fixed with the subscription index and channel partitioning).

### 23.4 A cheaper architecture that keeps the guarantees

The recommended architecture is the cheaper one relative to the first proposal because it removes work rather than adding boxes: no wallet topic, no `rt.*` topics until an edge exists, no analytics/notify/posthog groups without consumers, no second ClickHouse, paper bots off the money node, `price:updates` and the st-api `/ws` deleted, the registry snapshot deleted. Its incremental spend is the broker cluster ($600–815/mo self-hosted, or $975 managed) and one D4ps for the state-builder standby ($123). The Helius overage is a provider-mix question (holder-account stream and RPC lanes), not an architecture one.

---

## 24. Security / Isolation Analysis

| Boundary | Today | Required |
|---|---|---|
| Tee (`:50052`) | Plaintext h2c, no auth, ClusterIP; frames are raw provider data | mTLS + token; scheduled parser-CI use only; the log mirror replaces it for environments |
| `/ws` | Guests admitted; no per-IP/user caps; no handshake limiter; 64 MiB inbound; a guest receives the full public firehose | Land admission (caps, 32 KiB inbound, handshake bucket, CF-connecting-IP trust); `WS_DENY_GUESTS` on `/ws`; `/pulse` guest scope Viewport |
| Redis | No auth, no ACLs, one instance shared by money keys and firehoses | Per-service ACLs (the `anand/redis-replica-setup` branch); money keys (`swap:idem`, `walletfree/*`) on a separate logical DB or instance from Pub/Sub |
| Log | N/A | SASL/SCRAM per service; ACLs per topic (adapters produce, sinks consume; bots never produce to `evt.*`); TLS in-cluster is optional at RF=3 on one VNet, mandatory for any mirror leaving the VNet |
| ClickHouse | Per-user profiles exist; st-api interpolates SQL text guarded by a base58 check; st-ai has a read-only user | Keep; parametrised queries where the driver allows; `st_ai_sql` stays `readonly=2` |
| Postgres | Migrations run by every st-api replica at boot; leader unfenced | Migrations from a job, not the app; fenced leader |
| Internal read paths (ops "view-as", support dashboards) | ops-view kill switch exists | Role-scoped, logged, no live position maps by default (Axiom's insider incident is the reference failure) |
| Providers | Helius ToS §7 forbids distribution "for the benefit of third party"; undefined | Serving our own users with derived data is the universal customer case; relaying raw frames to a partner is not. Get written confirmation before any partner-operated edge |
| Tenancy | Testing cluster is multi-tenant with per-namespace tenants | Fine; production stays single-tenant |
| Failure-domain isolation | Bus, indexer and Redis on one node (`dataarm8`); botd on one x86 node | Log on 3 nodes across AZs (inter-AZ free); state builder + standby on different nodes; paper bots elsewhere |

---

## 25. Observability Requirements

The platform's observability is its strongest layer (§3.4). The new planes need these additions before they carry money:

| Plane | Metric / signal | Alert |
|---|---|---|
| Adapter | `adapter_dedupe_dropped_total{chain}`, `adapter_undo_total{chain}`, `adapter_ring_depth_bytes`, `adapter_coverage_gap_total`, provider reconnects, `producer_epoch` gauge, `ingest_to_produce_seconds` histogram | ring > 50 %; gap emitted; epoch changed |
| Log | per-group lag (events and seconds), under-replicated partitions, disk % , produce latency p99 | lag > 2 s for bots, > 60 s for sink; ISR shrink; disk > 70 % |
| State builder | `apply_lag_seconds` (event block time → applied), `undo_applied_total`, checkpoint age, `cards_provisional`, per-card version rate, standby lag | apply lag > 1 s; checkpoint age > 120 s; standby lag > 30 s |
| Sink | rows/s, batch dedup hits, `bucket_repairs_total`, offset commit age, DLQ count | commit age > 60 s; DLQ > 0 |
| Bots | per-shard lag, `caught_up` boolean, intents created/confirmed/orphaned, critical-lane wait p99, discovery drops, lease epoch | lag > 2 s; orphaned intents > 0 for 5 min; lease flap |
| Relays | per-room session counts (top-N gauge), per-channel push-sender drops, subscription-index size, fan-out iteration cost, `ws_pulse_age_seconds`, readiness on relay state | drops > 0 sustained; age > 5 s |
| Redis | `client_output_buffer` per consumer, pub/sub channel count, memory | memory > 60 % (noeviction) |
| ClickHouse | seq-gap MV over `(chain, token, ix_path)` per day (Koinju pattern), parts per partition, merge CPU | gap rows > 0; parts > 50 % of throw threshold |
| Correctness | parity jobs: log events vs fact rows per height; registry counters vs fact-table folds per token (sampled); UNDO count vs provider dead-slot count | any divergence > 0.01 % |
| Cost | Helius credits by lane (exists), broker disk growth, egress by region, Alchemy CU by subscription | plan > 90 % by day 20 |

Tracing: one span per event through adapter → log → consumer keyed by `event_key`; Tempo is already wired for server spans.

---

## 26. Benchmark Plan

### 26.1 What to measure, how

| Metric | Method | Today (PROD) | 10× | 100× | 1000× |
|---|---|---|---|---|---|
| Adapter decode throughput (events/s per core) | replay the tee capture through the adapter offline | ~1.3 k/s peak on ~2 cores | 13 k/s | 130 k/s (multi-chain) | 1.3 M/s (multi-chain) |
| Produce latency p50/p99 (adapter → log ack) | producer metrics, `acks=all` | — | < 5 / < 20 ms | same | same |
| End-to-end: block time → relay frame p50/p99 | `ingest_ts_us` on events, `ws_pulse_stage_seconds` | ~0.5–2.5 s (ingest lag p99 2.48 s over 7 d) | ≤ 1 s p99 | ≤ 1 s | ≤ 1 s |
| Consumer lag (sink, state builder, bots) under a 10× burst of 60 s | replay a captured burst at 10× speed | — | < 2 s recovery | < 30 s | sharded |
| ClickHouse ingest rows/s per sink instance | sink with 50 k-row batches | 5 k rows/s batches | 50 k/s | 200 k/s (4 ranges) | shard trigger |
| Replay speed (log → sink; log → state builder) | reset a group cursor 24 h back | — | sink 50 k/s; builder 20 k/s per core | | |
| State builder RAM per card and per hot key | heap sampler (`st_heap_live_bytes`) | ~12.9 GB / 341 k cards (37 KB all-in) | ≤ 15 KB/card target | | |
| Hot key: one token at 10 k trades/s for 10 min | synthetic events on one partition | untested | no socket block; RAM growth < 100 MB; tick cadence unchanged | | |
| Relay fan-out: 10 k, 50 k, 100 k sessions on one room | synthetic clients (`st-bench`), one pod | 2,560 pulse sessions/pod by memory model | 10 k/pod | 100 k across ≥ 10 pods | DO tier |
| Relay CPU per session per tick; bytes per session per second | `ws_pulse_*`, `ws_egress_bytes_total` | 0.10 mCPU, 0.49 MiB per pulse session | | | |
| Bot engine: evaluations/s and p99 decision latency at 1 k / 10 k / 100 k bots | paper shard with synthetic bots | 90 k evals/s at 446 bots | interest index ⇒ O(interested) | | |
| Bot replay: 48 h replay with 0 duplicate intents | dry-mode replay against a Postgres snapshot | — | 0 duplicates; `caught_up` < 10 min | | |
| Redis Pub/Sub: msg/s per instance, amplification | redis-exporter | 24 k cmd/s, 3.6× amplification | 240 k | shard | shard |
| Recovery: state builder failover; adapter restart; broker loss; Redis loss; ClickHouse 10-min stop | chaos jobs in staging | cold boot minutes | ≤ 10 s; ≤ provider window; 0 loss; staleness only; 0 loss | | |
| Reorg drill | inject `UndoRange` for a synthetic slot; verify state, fact table, MVs, bots | none | all four corrected within one tick | | |

### 26.2 Load-test design

- **Source**: the tee capture (raw `SubscribeUpdate`s) recorded for 24 h including at least one launch burst; replayed at 1×/10×/100× wall speed through a staging adapter. This is the only faithful workload generator; synthetic events are for hot-key and fan-out tests.
- **Hot-token scenario**: take the 2026-09-04 14:30 minute (5,530 trades on one mint) and time-compress it 100× onto one partition while the rest of the stream runs at 1×.
- **Launch burst**: 50 new tokens per second for 60 s (creates + first trades), the discovery lane's worst case.
- **Chaos**: kill a broker; kill Redis for 5 min; stop ClickHouse 10 min; SIGKILL the state builder leader; partition the edge relay.
- **Parity**: every run ends with the parity jobs from §25 green.

Passing criteria are the "10×" column for the Solana chain alone and the "100×" column for the platform across five chains; 1000× is a design review, not a test, because it cannot come from one chain.

---

## 27. Alternative Architectures

### 27.1 Alternatives considered

| Alternative | Shape | Why rejected (or kept) |
|---|---|---|
| **A. Status quo + fixes** (dedupe, undo, bounded consumers, interest index, buy intents; Redis Streams for bot signals) | No new system | Fixes correctness (and is the P0 of this review), but leaves no replay beyond RAM, no consumer isolation for the ClickHouse sink, and the registry as the only fact holder. Fine to ~10×; cannot serve a second chain's durable consumers without duplicating everything. **Kept as Phase 0–1**, rejected as the end state. |
| **B. Kafka/Redpanda for everything** (relays as consumer groups, Redis removed) | One transport | Relays rebalance on every scale event; ticks gain a hop; locks/idempotency/control stream still need Redis; broker incidents become client-visible. Violates events ≠ state. **Rejected.** |
| **C. The first proposal as written** (log emitted post-registry, `Retract` per event, 1 broker, registry kept whole) | Two planes | Records a corrupted fold; reorg model incomplete; SPOF broker; bot replay unsafe. **Rejected in its details, kept in its shape.** |
| **D. Regional event buses + chain-local storage + global aggregation** | N regions × full stack | No consumer needs region-local durable data; money is single-writer; aggregation is a second product; duplicated provider feeds. **Rejected as premature**; the home-region design is its degenerate case. |
| **E. NATS JetStream as the single system** | One Go binary, leaf nodes | Technically viable; loses ClickPipes/Connect/Kafka-engine ecosystem; per-stream Raft ceiling requires self-sharding; Rust client 0.x. **Runner-up; chosen for edge mirroring if edges are built.** |
| **F. Managed log (Azure Event Hubs Premium)** | Zero-ops Kafka endpoint, 90-day retention | ~$975/mo, no idempotent producer/transactions, vendor lock, no published latency SLO. **Acceptable substitute** if the team will not operate 3 brokers; same consumer code. |
| **G. Object-storage-native log (WarpStream/AutoMQ)** | Agents + Blob | e2e p99 400–900 ms disqualifies the hot path; fine as the cold/replay lane later. **Rejected now.** |
| **H. Per-chain full pipelines** (what the EVM lane is drifting into) | N × (indexer + CH + API) | Fails the weeks-per-chain requirement; N× operational surface; FE integrates N pipelines. **Rejected.** |
| **I. Recommended (§28)**: correctness-first adapters, decoder-boundary log on Redpanda 3×RF3, state builders as consumers, Pub/Sub state plane, isolated bots with intents, sink-driven ClickHouse re-key, trigger-gated edges | Two planes, correct facts | Selected. |

### 27.2 Overengineering check: what is required when

| Item | Now | Soon (≤ 6 mo) | 10× | 100× | 1000× |
|---|---|---|---|---|---|
| Dedupe + fork-aware apply in the adapter | **Required** | | | | |
| Durable buy intent; paper/live split; bounded pub/sub consumers; `/ws` index; admission | **Required** | | | | |
| Canonical `ChainEvent` at the decoder; 3-broker log; sink; state builder as consumer; checkpoint off Redis | | **Required** (it is what makes a second chain a config change) | | | |
| EVM adapter daemon on the contract | | **Required** for Robinhood/Base | | | |
| Bot interest index + two lanes + fenced lease | | Required | | | |
| `trades_v2` through the sink; MV repair on UNDO | | Required | | | |
| Bot sharding by user | | | Required (> ~2 k live bots or decode > 40 % of a core) | | |
| ClickHouse shard 2 / Keeper | | | Trigger-gated (merge CPU > 60 %, parts > 50 % of throw) | Required | |
| Edge region (relay sink + local Redis + relays) or DO broadcast tier | | | Trigger-gated (non-EU cohort TTFB > 300 ms after CDN fixes) | Required | |
| Wallet topic | | | Only if the wallet index's decode CPU dominates a shard | | |
| `rt.*` mirror topics | | | With the first edge | | |
| Second ingest region per chain (HA) | | | | Required | |
| Per-partition-range state builders (sharded fold) | | | | Trigger-gated (cards > 3 M or apply lag > 1 s on one core) | Required |
| Multiple Redis instances / sharded Pub/Sub | | | | Trigger-gated (> 200 k msg/s per instance) | Required |
| Global consensus, service mesh, second Postgres, per-chain ClickHouse | never | never | never | never | never |

The first proposal builds `rt.*`, wallet, control, notify/analytics/posthog groups and a wallet topic in Phases 1–2. None of them is required before 10×.

---

## 28. Recommended Architecture

### 28.1 Principles (adopted from the first proposal, with two additions)

1. Events and state ride different transports. 2. Chain-specific code stops at the canonical event — **emitted at the decoder, before any fold.** 3. One home region per chain; edges are relays. 4. Every consumer owns its cursor. 5. Idempotent by `event_key` everywhere; exactly-once only at the Postgres order intent. 6. Reduce once at the state builder; fan out by byte copy after it. 7. Isolation per plane, per chain, per consumer group — **and paper money never shares a process with live money.** 8. Vertical before horizontal, trigger-gated. 9. No big bang. **10. Correctness before durability: nothing is made replayable until it is deduplicated and fork-aware.**

### 28.2 High-level architecture

```
                         HOME REGION for chain C (Solana = FRA; Base/Robinhood = where their providers are closest)
 ┌───────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
 │  Provider(s) ──► st-adapter-{vm} (chain=C)                                                                     │
 │                   decode → event_id → dedupe ring → finality tracker → ChainEvent (NEW/UNDO/IRREVERSIBLE)      │
 │                   raw spool → Blob (7 d, chains without provider replay)     producer: async, byte-bounded,   │
 │                                                                              disk spool, producer_epoch       │
 │                           │                                                                                  │
 │                           ▼                                                                                  │
 │   ╔══════ Redpanda Community, 3 brokers, RF=3, arm64, local NVMe, prod mode (or Event Hubs Premium) ══════╗  │
 │   ║ evt.{C}.v1        key = token   32 partitions (SVM) / 8 (EVM)   7 d      NEW + UNDO(all parts) + Sealed ║  │
 │   ║ ctl.{C}.v1        key = chain    1 partition                   30 d      Watermark, EpochChanged, Gap  ║  │
 │   ║ evt.{C}.backfill.v1  IRREVERSIBLE only                          3 d      backfill jobs → sink only      ║  │
 │   ║ bot.events.v1     key = user     16 partitions                 30 d      classified TradingEvent facts ║  │
 │   ╚═════╤═══════════════════╤══════════════════════╤══════════════════════╤═════════════════════════════════╝  │
 │         │                   │                      │                      │                                    │
 │   ch-sink-{C}         state-{C} (leader + warm standby, fenced)     bot-{C}-{shard} (live)   notify/gamify   │
 │   dedup token/batch   fold → cards/boards/rooms/windows/holders     interest index, 2 lanes,  (idempotent)   │
 │   stage(NEW) + fact   undo log for the tail; checkpoint (redb, PVC)  intents in PG, lease in PG              │
 │   UNDO → tombstone    version per card; publishes diffs                bot-{C}-paper (separate deployment)   │
 │   + bucket repair            │                                                │                               │
 │         ▼                    ▼                                                ▼                               │
 │   ClickHouse (1 cluster/region; pulse + pulse_evm DBs)    Redis / Valkey (home): Pub/Sub leaf, state:{C}:{t} hash,
 │   trades_v2 RMT(ver,is_deleted); MVs off stage           fenced locks, swap:idem + headroom (fail-closed), botcmd
 │                                                                   │                                           │
 │   st-api (RW: PG money/identity; reads state hash + CH)   st-ws-relay ×N (stateless): /pulse board, /ws rooms ─► clients
 │   serving tier: /{chain}/pulse|terminal|discover from state-{C} snapshots + CH history                       │
 └───────────────────────────────────────────────────────┬───────────────────────────────────────────────────────┘
                                                         │ mirror of derived frames only (~40–100 KB/s, zstd)
 ┌─── EDGE REGION (trigger-gated) ────────────────────────▼──────────────────────────────────────────────────────┐
 │  relay-sink ──► local Redis (Pub/Sub leaf + cache) ──► st-ws-relay ×N ──► clients ; st-api read-only (proxies writes home)
 └───────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
 Postgres (Supabase, one, global): users, orders, bot intents, positions, ledgers. Never on the event path.
```

### 28.3 Solana data flow

```
Helius LaserStream (fra; processed; from_slot = last cursor on reconnect)  ──►  st-adapter-svm (= today's st-indexerd ingest + decoders)
   laser.rs: read socket unconditionally → byte-bounded ring (shed to CoverageGap, never block the socket)
   lanes: route by (slot, mint); Sealed(slot) barrier per partition when all lanes drained the slot
   decoders (unchanged) → TradeEvent → EventId{slot, sig, ix_path, sub} → blake3 event_key
   dedupe ring: last 256 slots of event_keys → drop repeats (metered)
   finality: SubscribeUpdateSlot{slot, parent, status} → tail map; DEAD or non-canonical parent ⇒ UndoRange(slot) to all partitions;
             CONFIRMED/FINALIZED ⇒ commitment upgrades folded into Watermark(ctl) ; reconcile PROVISIONAL leftovers after any gap > 20 min
   producer (rdkafka, acks=all, idempotent, linger 5 ms, zstd) → evt.solana.v1
        │
        ├─► ch-sink-solana ──► pulse.trades_stage (Null) ─MV─► pulse.trades_v2 + candles/rollups ; UNDO → tombstones + bucket repair
        ├─► state-solana (= today's TokenRegistry fold, wrapped as a consumer; one owner task per partition range; no reconciler card writes)
        │       ├─ card version, undo log for the tail, checkpoint 60 s to PVC, cursor per partition
        │       ├─ PUBLISH board:solana (ticks ≤ 10 Hz, snapshot 10 s), solana:room:events (≤ 4 Hz per watched token), scalars
        │       ├─ HSET state:solana:{mint} scalars on change (st-api reads)
        │       └─ HTTP snapshot endpoints (/solana/pulse/*, /solana/terminal/{mint}/snapshot) on the read runtime
        ├─► bot-solana-{shard} (live) and bot-solana-paper
        └─► notify / gamification (idempotent by event_key)
   Reconcilers (holders via gPA, metadata, insider graph, cohorts): produce to a low-volume enrich.solana.v1 topic consumed by state-solana
   (they stop writing cards directly); RPC budget shared.
```

Migration of the registry is a wrap, not a rewrite: the decoders, `update_with_trade`, window math and holder ledgers stay; the entry point changes from "lane thread calls `handle_trade`" to "consumer task calls `handle_trade` after dedupe/fork checks, then commits a cursor". The lost-update race disappears because the consumer is the only card writer.

### 28.4 Base / Robinhood Chain data flow

```
Provider A (QuickNode Streams or Chainstack: logs firehose + newHeads)   Provider B (Alchemy WSS: targeted subs; webhooks as backstop)
        └───────────────┬────────────────────────────────────────────────────────┘
                        ▼
 st-adapter-evm (chain=base | robinhood; long-running daemon)
   transport: persistent WSS (newHeads + logs by topic0 set); checkpoint (last_block, hash) in ctl; on reconnect: eth_getLogs gap-fill
   head tracker: parent-hash chain for the tail; mismatch ⇒ UndoRange(from_orphan, to_head) then re-emit canonical NEW; removed:true ⇒ same
   finality: poll safe/finalized heads → Watermark(ctl); Flashblocks/preconfs = PROVISIONAL with the "no undo between partials" rule
   decoders: venues/pons.rs (kept), uniswap-v4 hook, aerodrome, … per (chain, venue) registry; curve registry persisted (not rebuilt per pass)
   raw spool: NDJSON per 1k-block range → Blob (7 d) — the replay source a WSS provider does not give
   producer → evt.{chain}.v1 (8 partitions, key = token)
        ├─► ch-sink-evm → pulse_evm.trades (schema kept), tokens, watermark; tombstones already in the DDL
        ├─► state-evm (new, small, on ChainEvent; reuses board_contract/room_contract wire types) → board:{chain}, {chain}:room:events
        ├─► bot-{chain}-* (decisions only until an EVM executor exists)
        └─► evm-api → st-serve: /{chain}/pulse|terminal from state-evm snapshots + CH history
```

### 28.5 New-chain onboarding

```
1. chains.toml: id, vm=svm|evm, providers[2], finality depths, block-time hint, venues[]
2. decoders for its launchpads → canonical bodies (one module per program, reviewed in PR, canonical output tests)
3. rpk topic create evt.{chain}.v1 / ctl.{chain}.v1 / evt.{chain}.backfill.v1 (standard partition count per vm)
4. deploy: st-adapter-{vm} CHAIN=…, ch-sink CHAIN=…, state-{vm} CHAIN=…, bot-{chain}-live, bot-{chain}-paper
5. ClickHouse: family DB exists; rows carry chain; per-chain partition key
6. FE chain registry row; /pulse?chains=…; room ids {chain}:{address}
Nothing else changes. Execution (signer/router/rails) is a separate track.
```

### 28.6 Event-bus architecture

```
 Redpanda Community 26.x, 3 brokers on 3 nodes (D4ps_v6 or Dpds v5 with local NVMe), RF=3, min.insync.replicas=2, prod mode, XFS
 topics: evt.{chain}.v1 [32 SVM / 8 EVM parts, 7 d, zstd]   ctl.{chain}.v1 [1 part, 30 d]   evt.{chain}.backfill.v1 [8 parts, 3 d]
         bot.events.v1 [16 parts, 30 d]                      enrich.{chain}.v1 [4 parts, 7 d]
 producers: adapters (idempotent, acks=all), bot shards (bot.events), reconcilers (enrich)
 consumer groups: ch-sink-{chain}, state-{chain}, bot-{chain}-{shard}, bot-{chain}-paper, notify, gamify, relay-{region} (edge only)
 partition count fixed for a topic's life; growth = v2 topic + dual-produce + consumer switch
 UNDO/Sealed/Watermark: producer writes to every partition of evt.{chain}.v1 (UNDO, Sealed) and to ctl (Watermark)
 schema: Protobuf (prost), Redpanda Schema Registry, backward-compatible additions only within v1
 mirroring to edges: Redpanda Connect kafka_franz → kafka_franz (free) or NATS mirror; never evt.* beyond home
 Rust: rust-rdkafka; consumers commit after side effect; `queue.buffering.max.kbytes` bounded; no share groups (librdkafka lacks them)
 Alternative with identical consumer code: Azure Event Hubs Premium (1 PU, 90 d, Kafka endpoint)
```

### 28.7 ClickHouse architecture

```
 clickhouse (home region, 1 pod now; shard on trigger; Keeper only when a replica is wanted)
 ├─ pulse           (SVM)  trades_stage(Null) ─MV─► trades_v2 RMT(ver,is_deleted) ORDER BY (chain, token, block_time, height, tx, ix_path, sub)
 │                         candles_1s/1m, trade_rollup_5m, mint_daily, trader_pnl_daily  ← MVs off trades_stage (NEW only)
 │                         undo_log(chain,height,hash), event_offsets(topic,partition,offset,height,ts), watermark(chain)
 │                         creates, graduations, transfers, holder_*, cohorts, coverage (unchanged)
 ├─ pulse_evm       (EVM)  trades, tokens, watermark as designed (0051/0052); candle ladder as a template copy with (chain, token, ts)
 ├─ wt              wallet tracking; chain in every sort key (0050 shape)
 └─ pulse_meta      parity results, replay ledgers
 ingestion: ch-sink per chain; batches ≤ 5 s / ≤ 50 k rows contiguous offsets; insert_deduplication_token per batch; commit after ack
 UNDO: tombstone rows (is_deleted=1, ver↑) to the fact table + bucket_repair job for affected (token, bucket) rows
 tiering: 60 d hot (P30 when growth demands), cold to Blob with immutable parts; nightly finalized Parquet export (beyond-log replay)
 backups: clickhouse-backup sidecar restored to the running pod; quarterly restore drill
```

### 28.8 Redis / state architecture

```
 Redis/Valkey (home): 
   Pub/Sub leaf:   board:{chain}   {chain}:room:events   bots:events:{user}   bots:events:critical   fee|tip|blockhash:updates
   state hash:     state:{chain}:{token} → {price, mc, liq, holders, phase, version}   (written on change by state-{chain})
   locks:          indexer:leader:{chain} (fenced epoch), st-api:writers:leader (fenced), per-task locks
   money:          swap:idem, walletfree/* Lua, ADMIT_LUA  (fail-closed on error)
   control:        botcmd:{shard} stream (ACK on success), botd:status:{shard}
   removed:        registry:snapshot/ledger/meta, price:updates, token:*, grpc:new_tokens/pump_trades/raydium_pools, birdeye:sub_ref
 State builder RAM + redb checkpoint (PVC): the only market state; standby tails the log
 Clients: RESP3 push + bounded mpsc::Sender (redis-rs ≥ 1.x); overflow = drop + counter + resync
```

### 28.9 WebSocket architecture

```
 CF (WS proxied, hostname per region) → Azure LB (no affinity) → st-ws-relay ×N (topologySpread; readiness = relay ready)
   /pulse: PulseRelay per chain group; (epoch, tick) clock; ring 15 s + snapshot 10 s; one-slot mailbox/session; shared deflate  (kept)
   /ws:    per-key subscriber index; encode once per (frame, enc); Arc<Bytes> try_send per subscriber; latest-wins per (key, kind);
           bounded reliable lane; 4008 kick; per-plane (seq, epoch) + 1 s heartbeat with latest seq; per-subscription interval
   ingress: one bounded push consumer per channel family; drop + counter + resync
   admission: caps per IP/user, handshake bucket, 32 KiB inbound, deny guests on /ws, viewport scope for guests on /pulse
   retired: st-api /ws, price:updates, duplicate tape lane
   hot rooms: fleet of relays; DO broadcast shard per hot room when viewers × bytes exceed the fleet's NIC budget
```

### 28.10 Bot architecture

See §16.2. Live shards and paper shards are separate deployments; live shards hold a fenced lease in Postgres; every buy is an intent row before signing; outputs are classified before any queue and written durably.

### 28.11 Multi-region architecture

See §17.2. Home per chain; edges get derived frames through a relay sink into an independent local Redis; st-api read-only at edges with writes proxied; Postgres single; Cloudflare hostname routing. First "edge" is a Durable Objects broadcast tier for the board plane if the latency trigger fires before the log migration completes.

### 28.12 Failure / recovery architecture

```
 adapter crash     → standby adapter (second region for HA later) resubscribes from cursor; dedupe ring absorbs overlap; UNDO reconciles leftovers
 broker loss       → RF=3 election; producers retry from RAM/disk spool
 state-builder loss→ warm standby (already caught up) promotes ≤ 10 s; fenced epoch
 sink loss         → resume from committed offset; dedup token makes retries no-ops
 bot shard loss    → lease expires; new shard replays in dry mode → caught_up → arms; intents prevent re-submission
 Redis loss        → fenced publishers stop publishing (not the process); money paths fail closed; relays STALE → snapshot on return
 ClickHouse loss   → sink lag; zero loss within retention
 provider loss     → second provider instance with its own producer_epoch; consumers dedupe by event_key
 region loss       → chain down (home) or re-steer (edge); other chains unaffected
```

### 28.13 Backfill / replay architecture

See §20. Two topics (`evt` live, `backfill` IRREVERSIBLE-only), one sink that writes both to the fact table (backfill never touches the stage), shadow adapters for parser fixes, nightly finalized export for beyond-retention replay, `caught_up` markers for every replaying consumer.

### 28.14 Technology decisions with justification

| Component | Choice | Why this | Why not the alternatives |
|---|---|---|---|
| Durable log | Redpanda Community 3×RF3 (or Event Hubs Premium) | Kafka semantics (per-partition order, offsets, idempotent producer, days on disk) at the lowest ops weight; arm64 single binary; ClickHouse ecosystem | Kafka: 6 JVMs. NATS: no ClickPipes/Connect, per-stream Raft, 0.x client (but wins for edges). Redis Streams: RAM-bound, lossy replication. Pulsar: three tiers. Object-storage Kafkas: 400–900 ms. Direct gRPC: replay window and isolation become app code. |
| State plane | Redis/Valkey Pub/Sub in-region | 0.11 cores today, ~650 k msg/s ceiling, loss-with-repair contract already built | Kafka/Redpanda: rebalances, hop, durability nobody consumes. NATS core: viable; no reason to move yet. |
| Serialization | Protobuf (prost) on the log; JSON board; msgpack rooms | Contract discipline across Rust + Python; registry; forward-compatible | JSON: drifted mirrors already. FlatBuffers: decode is not the bottleneck. |
| Historical store | ClickHouse (kept) | Proven here; MergeTree + dedup tokens + tiering | Postgres: wrong shape for 20 M rows/day. Object storage only: no fast per-token reads. |
| Current state | State builder RAM + redb checkpoint; Redis scalar hash | Single writer; rebuildable; no 1 s 400 MB rewrite | Redis as the state store: the P0-2 coupling. ClickHouse: seconds. |
| Money | Postgres (kept) | Strong consistency, unique indexes for intents/claims | Anything else. |
| Edge mirror | Redpanda Connect kafka→kafka or NATS leaf/mirror | Free, interest-filterable, tens of KB/s | Redis replica: ships everything, breaks write primitives. Enterprise Remote Read Replicas: unnecessary at this scale. |
| Hot-room broadcast tier | Cloudflare Durable Objects (trigger-gated) | Free egress, hibernation, per-room objects | More relay pods: NIC/egress bound. Front Door: 3,000 WS connections per profile, disqualified. |

---

## 29. Migration Plan

No big bang. Every step is flag-gated, has a parity gate, a rollback, and names the observability that proves it. Order is chosen so that *nothing is made durable before it is correct*, and *nothing consumes replay before it is idempotent*. Durations assume 2–3 engineers on the platform.

| Step | What | Risk | Rollback | Validation gate | Observability | Downtime |
|---|---|---|---|---|---|---|
| **0. Pin the tree** (days) | Every design doc and audit cites `origin/main` SHA + date. Land the uncommitted `/ws` admission work rebased on `origin/main`. Delete dead flags from manifests/secrets. | Low | revert | CI green on `origin/main` | `ws_rejected_total` appears | none |
| **1. Correctness in the adapter** (2–3 wks) | Dedupe ring by `event_key` in `laser.rs`/`handle_trade`; `event_id` from the instruction path (fix the 14000 collision); route lanes by `(slot, mint)`; slot-status tracking from `SubscribeUpdateSlot`; undo log for the tail + un-apply in the registry behind `ST_FORK_AWARE=1`; provider socket never blocked (byte-bounded ring + `CoverageGap`). | Medium: registry apply path | flag off ⇒ old behaviour | 7-day shadow: counters from a fork-aware shadow registry vs live; `adapter_dedupe_dropped_total` > 0 on every reconnect; UNDO count ≈ provider dead-slot count | new adapter metrics (§25) | none |
| **2. Bot money safety + paper split** (2 wks) | `bot_order_intents` table + insert-before-sign; confirmation watcher on boot; classify before broadcast; `bots:events:critical` durable backstop into Postgres (interim, until the log); paper shard as its own deployment; `botcmd` ACK-on-success. | Medium: live money path | intents table is additive; paper deployment can be merged back | induced restart during a submit ⇒ 0 duplicate buys over 100 trials in staging; live CPU drops ≥ 50 % after the split | intents created/confirmed/orphaned | one `Recreate` of botd |
| **3. Bounded consumers everywhere** (1–2 wks) | redis-rs ≥ 1.x; RESP3 push + bounded senders in st-ws, st-api, st-botd; drop counters + `resync`. Retire `price:updates`, st-api `/ws`, dead channels. | Low | per-service revert | 24 h soak with a synthetic 5× publish burst: RSS flat, drops metered | `redis_push_dropped_total` | rolling |
| **4. Log exists, nobody depends on it** (2–3 wks) | `st-events` crate (proto, `event_key`, partitioner); Redpanda 3×RF3 (or Event Hubs); adapter dual-emits at the **decoder** behind `EVT_LOG=1`; `event_offsets` written by a shadow consumer. | Low | flag off | 7 days: events on the log vs `pulse.trades` rows per slot = 100 % after dedupe; UNDO fan-out observed on real dead slots | producer latency, group lag | none |
| **5. ClickHouse sink** (3 wks) | `ch-sink-solana` → `pulse_shadow.trades_v2` from the log + one-time backfill from `pulse.trades`; parity 7 days; then `CH_WRITER=log`, MVs re-pointed to the stage; bucket repair on UNDO; direct writer kept one release behind a flag. | Medium: the fact table is money-adjacent for PnL | flip `CH_WRITER=direct` | `consistency_parity` 0 diff for 7 d; induced 10-min ClickHouse stop ⇒ 0 lost rows; induced UNDO ⇒ candles corrected | sink lag, DLQ, repairs | none |
| **6. State builder as consumer + checkpoint off Redis** (3–4 wks) | Registry wrapped as `state-solana` consumer with cursor; reconcilers produce to `enrich.solana.v1`; redb checkpoint on PVC; warm standby tailing; delete `registry:snapshot`; lease loss stops publishing, not the process. | High: the core fold | keep the in-process path behind `STATE_SOURCE=inline` | `board_shadow` parity for 7 d between inline and consumer paths; kill Redis 5 min in staging ⇒ ingest flat, boards STALE then converge; leader kill ⇒ standby ≤ 10 s | apply lag, checkpoint age, standby lag | none (dual path) |
| **7. Bots on the log** (2–3 wks) | Paper shard consumes `evt.solana.v1` first; then live with `BOT_INPUT=log`, dry-mode replay + `caught_up`; interest index; two lanes; fenced lease; `bot.events.v1` durable; notification writer consumes it. `signals:trades` retired one release later. | High: live money | `BOT_INPUT=pubsub` | 48 h replay in staging ⇒ 0 duplicate intents; latency p99 log→decision < 20 ms; class-blind loss = 0 | shard lag, `caught_up`, intents | none |
| **8. EVM adapter daemon + second chain in production** (5–6 wks) | Rebuild `st-adapter-evm` on the contract (daemon, `newHeads`, gap-fill, UNDO, two providers, spool, metrics); `ch-sink-evm` on the production cluster; `state-evm`; `st-serve` `/{chain}/…`; `(chain, address)` in WS envelopes, backlog keys, PG (`chain TEXT NOT NULL DEFAULT 'solana'` additive), `wt.*` (0050 shape) and Redis keys. | High: breadth | per-user feature flag on the Robinhood board | Robinhood board visible behind a flag; Solana channel names byte-identical (test exists); parity for EVM: log vs `eth_getLogs` per 1k-block range | full adapter metrics for EVM | none |
| **9. Legacy removal** (1–2 wks) | Delete `signals:trades`, direct CH writer flag, `registry:*` hashes, the tee for environments (parser CI keeps a scheduled tee behind mTLS). | Low | — | staging consumes the log mirror; parser CI green | — | none |
| **10. Edge / DO tier** (trigger-gated) | DO broadcast for the board plane, or a full edge region with relay sink + local Redis + relays + read-only st-api. | Medium | CF re-steer | non-EU TTFB < 150 ms; WAN egress < $20/mo; zero mutations at the edge (proxy audit metric) | relay lag, ring age | none |

Cutovers inside steps 5–7 are "shadow → parity → flag flip → keep old path one release". The only irreversible operation is the deletion in step 9, which happens after every consumer has run on the log for a full release cycle.

---

## 30. Prioritized Engineering Roadmap

| Priority | Item | Why this order |
|---|---|---|
| **P0 (this month)** | Adapter dedupe + `event_id` from instruction path + fork-aware apply (undo log) + no socket blocking | Every counter, chart and bot decision is wrong after a reconnect today; a log would make the wrongness durable |
| P0 | `bot_order_intents` before signing; confirmation watcher; classify-before-broadcast; ACK-on-success on `botcmd` | Money; also the precondition for any replayable bot input |
| P0 | Paper bots into their own deployment | 90 % of bot CPU and events off the money node; no design risk |
| P0 | Bounded pub/sub consumers (redis-rs ≥ 1.x, push senders); `/ws` subscriber index; land admission; fix the room conflation key; retire `price:updates` and st-api `/ws` | Two OOM incidents, O(F×S) fan-out, open firehose to guests — all cheap |
| P0 | Restore the ClickHouse backup sidecar; rehearse a restore | No tested backup of 219 GiB of facts |
| **P1 (next quarter)** | `st-events` contract; 3-broker log; adapter dual-emit at the decoder; `event_offsets` | The durable layer, now recording true facts |
| P1 | ClickHouse sink; `trades_v2` through the sink; MVs off the stage; bucket repair on UNDO | Fixes F14/F15 without the dangerous migration |
| P1 | State builder as consumer; checkpoint off Redis; warm standby; reconcilers as producers | Removes the P0-2 coupling and the lost-update race |
| P1 | Bots on the log with interest index, two lanes, fenced lease, durable `bot.events.v1` | Isolation from WS; effectively-once decisions |
| P1 | EVM adapter daemon on the contract; second chain in production; `(chain, address)` everywhere | The multi-chain goal, on the correct foundation |
| **P2 (following quarter)** | Per-plane `(seq, epoch)` + heartbeat on rooms, user facts, bot events; per-subscription interval; `provisional`/`corrected` flags in the FE | Uniform client contract |
| P2 | Bot sharding by user when live bots > ~2 k; parity and seq-gap MVs; nightly finalized Parquet export | Trigger-gated scale |
| P2 | Redis ACLs + warm standby applied; log mirror for staging; scheduled parser-CI tee behind mTLS | Hardening |
| **P3 (trigger-gated)** | DO broadcast tier or first edge region; ClickHouse shard 2 + Keeper; second ingest region per chain; wallet topic; sharded Pub/Sub | Only when the named metrics fire |

---

## 31. Final Architecture Decision

### Recommended architecture

Build the two-plane design **with its correctness foundation first**:

1. Per-chain adapters that emit a canonical, fork-aware `ChainEvent` (`NEW/UNDO/IRREVERSIBLE`, `commitment`, `event_id`, `producer_epoch`) **at the decoder**, deduplicated, never blocking the provider.
2. A durable per-chain log on a 3-broker Redpanda Community cluster (or Event Hubs Premium), topics keyed by token, UNDO fanned to every partition, 7-day retention, backfill on a separate IRREVERSIBLE-only topic.
3. Consumers that own cursors: a ClickHouse sink (dedup tokens, tombstones, bucket repair), a state builder per chain (the Solana registry wrapped as a consumer, single writer, local checkpoint, warm standby), live bot shards (interest index, two lanes, intents in Postgres, fenced lease), paper bot shards in their own deployment, idempotent notification writers.
4. A lossy, conflating state plane on in-region Redis Pub/Sub with bounded consumers, versioned diffs, `(seq, epoch)` and heartbeats on every plane, stateless relays with a subscription index, and admission control.
5. One ClickHouse cluster per home region with a database family per VM type; `(chain, address)` identity in every key from the first multi-chain commit.
6. Postgres as the single global money ledger; exactly-once only at the order intent.
7. One home region per chain; edges receive derived frames only, trigger-gated; a Durable Objects broadcast tier for hot rooms before a second region.

### Why this architecture (the ten reasons)

1. It records **facts, not folds**: dedupe and fork handling precede durability, so replay reproduces the chain, not the bugs.
2. It matches the pattern every mature system converged on (Firehose steps, Goldsky changelogs, Aeron logs, exchange feeds): one sequenced fact log per key, consumer-owned cursors, snapshot + delta state.
3. It keeps the parts of the current system that are good (`/pulse`, the decoders, the card math, the ClickHouse discipline) and changes the joints, not the boxes.
4. It makes a chain an adapter plus a registry row, which is the only way to reach the weeks-per-chain cadence GMGN and Bloom demonstrate.
5. It separates money from noise at every layer: paper from live, critical from discovery, intents from decisions, fail-closed from fail-open.
6. It sizes for the measured skew: subscriber-heavy hot rooms (index, encode-once, DO tier) rather than imagined 10 k/s partitions — while still tolerating the latter.
7. It removes the two couplings that have caused incidents: Redis as the indexer's disk, and unbounded pub/sub buffers.
8. It makes the most dangerous migration (`trades` re-key) a sink cutover instead of an `EXCHANGE TABLES` ceremony.
9. It is cheaper than the first proposal (fewer topics, fewer consumer groups, no second ClickHouse, paper bots off the money node) and its only new spend is the broker cluster.
10. Every later scaling step (shards, edges, regions) is a capacity decision behind a named trigger, not a redesign.

### What we should NOT build

- A log emitted after the registry, or a single-broker log.
- A `Retract`-per-event reorg model, or tombstones without MV repair.
- Bot replay before durable buy intents; paper and live bots in one process.
- Redis replication across regions; Redis as any component's persistence.
- Kafka/Redpanda as the WebSocket transport; relays as consumer-group members.
- A ClickHouse cluster per chain; `Replicated*` engines and Keeper before a replica is needed.
- Wallet topics, `rt.*` mirror topics, notify/analytics/PostHog consumer groups before a consumer exists.
- A second full provider feed per region or per environment; Alchemy WSS as a firehose.
- Front Door for WebSockets; a service mesh; global consensus; a second Postgres.
- Per-chain pipelines with private storage and private APIs (the EVM lane's current trajectory).

### What we should build first

**P0:** adapter dedupe + fork-aware apply; bot buy intents + classification before broadcast; paper/live split; bounded consumers + `/ws` index + admission; restore backups. **P1:** the event contract and 3-broker log at the decoder; sink with `trades_v2`; state builder as consumer with local checkpoint; bots on the log; the EVM adapter daemon and the second chain with `(chain, address)` identity. **P2/P3:** uniform client contract, trigger-gated shards, edges and DO tier.

### The primary question, answered

> If we were starting the platform today and knew we eventually wanted to operate at the scale of the leading multi-chain memecoin terminals, what architecture would we choose, and what decisions would we make now so that we do not have to rebuild when traffic becomes 100× larger?

We would choose exactly the two-plane architecture above, and we would make seven decisions now that are cheap today and unaffordable to retrofit at 100×:

1. **One chain-agnostic event envelope with finality steps** (`NEW/UNDO/IRREVERSIBLE`, `commitment`, `event_id`, `cursor`, `producer_epoch`), emitted at the decoder of every chain. Retrofitting fork-awareness into a fold that has run for a year at 100× the data is a rebuild; adding it now is a few hundred lines around `handle_trade`.
2. **Events and state on different transports, with every consumer owning its cursor.** The log can be a single small cluster today; what must not change later is that the registry, the sink and the bots are *consumers*, not the lane thread's callees.
3. **`(chain, address)` identity in every key, column, envelope and backlog entry from the first multi-chain commit.** Every key that is a bare mint today is a migration later; the EVM lane already shows the cost of starting without it.
4. **Effectively-once by `event_key` everywhere; exactly-once only at the Postgres order intent.** Idempotency is a property you design in once; at 100× the number of places that "assume no duplicates" is the number of incidents.
5. **Reduce once, at the state builder; fan out by byte copy after it; conflate state at a cadence and never conflate facts.** This is the property that makes hot rooms an egress problem instead of a compute problem, and it fixes the shape of every plane's contract (`seq`, `epoch`, heartbeat, snapshot).
6. **One home region per chain; edges relay derived frames; money never leaves home.** Multi-region is then a relay sink and a hostname, not a redesign.
7. **Paper and live money paths never share a process, and every money path fails closed.** At 100× the bot fleet, the difference between a shared mailbox and two lanes is the difference between a slow exit and a lost one.

Everything else — the exact broker, the number of ClickHouse shards, the number of relay pods, whether the first edge is a region or a Durable Object — is a capacity decision that these seven properties let us make later without touching the code that makes money.

---

## 32. Open Questions / Unknowns

1. **Solana fork-out rate at `processed`** for the venues we index (not the cluster skip rate): needs a two-week measurement from `SubscribeUpdateSlot` dead/parent transitions once step 1 lands. Sizes the undo log and the UI's `corrected` frequency.
2. **Alpenglow tail depth** after 2026-09-28: make depth a runtime parameter and re-measure.
3. **Helius ToS §7** scope for a mirror into a partner-operated edge (not needed for self-operated edges); written confirmation before any partner arrangement.
4. **Robinhood Chain sequencer reorg frequency and depth**: no public number; measure from the parent-hash tracker in the first month.
5. **Provider mix for Base/Robinhood firehose**: QuickNode Streams multipliers for Base datasets are behind a login; Alchemy WSS bandwidth pricing makes it unsuitable for a firehose — confirm costs at the planned event rates before committing.
6. **Registry fold throughput as a consumer** (events/s per core when the lane thread no longer does decode): benchmark in step 6; determines when per-partition-range state builders are needed.
7. **Memory per card after windows move to fixed buckets**: target ≤ 15 KB all-in; measure.
8. **Supabase Postgres region** and its RTT from the home region for the intent insert on the buy path (adds one round trip before signing); if > 20 ms, consider an in-region Postgres for the intents table with async replication to Supabase — a change to the money-path topology that needs its own review.
9. **Whether any third-party client depends on st-api's `/ws`** before it is removed; measure connection counts for 30 days (there are no session metrics on it today).
10. **The exact production value of `WS_ENFORCE_VIEWPORT_DEFAULT`** in the SOPS secret and whether `beb97d2a0` is on `origin/main`.
11. **Redpanda Community vs Event Hubs**: the team's appetite for operating three brokers vs ~$975/mo and vendor lock; either is compatible with the consumer code.
12. **Holder-account LaserStream stream (stream B)** cost share and whether `HolderDelta` events from it belong on the log or stay a reconciler output.

---

## 33. Sources

### Repository and production (read/measured for this review)
- `solana-terminal` @ `origin/main` `35c5c31f0` (2026-09-10) and the 2026-09-01 tree `7c567a451`; `st-wt-robinhood` @ `ffea58fe2`. Key files: `crates/st-indexer/src/{laser.rs, registry/mod.rs, persistence/{clickhouse,snapshot}.rs, fanout/*.rs, board_publisher.rs, discover.rs, window_ring.rs, holder_ledger.rs, gap_heal.rs, leader.rs, tee/*, http_server.rs, runtime.rs, partition.rs}`; `crates/st-ws-server/src/{redis_bridge.rs, pulse_relay.rs, pulse_route.rs, ws_route.rs, main.rs}`; `crates/st-ws/src/manager.rs`; `crates/st-sniper/src/{bot_engine.rs, bot_decision.rs, coordinator.rs, wallet_ledger.rs}`; `crates/st-botd/src/{events.rs, control.rs, main.rs}`; `crates/st-api/src/{price_publisher.rs, alerts.rs, leader.rs, swap_idempotency.rs, rate_limit.rs, clickhouse_trades.rs, wallet_ledger/ch.rs}`; `crates/st-common/src/{redis_keys.rs, bot_channels.rs, board_contract.rs, room_contract.rs, signals.rs}`; `crates/st-bus`, `crates/st-cache`; `crates/st-indexerd-evm/src/*` (robinhood); `migrations/clickhouse/0001…0053`; `k8s/frankfurt/**`, `k8s/staging/**`, `k8s/testing/evm/**`; `docs/architecture/{st-ws-server.md, st-botd.md, st-sniper.md, st-indexerd-evm.md, pulse-evm-schema.md, st-indexerd-phase2-shard.md}`; `architect/{realtime-ws-architecture.md, realtime-ws-architecture-review.md, clickhouse-storage-architecture-final.md, multi-chain-data-platform-architecture.md}`.
- Production Prometheus (`franktrench-production`) and ClickHouse (`clickhouse-0`) queries, 2026-09-10 17:50–18:00 UTC; Helius billing API via the ops MCP.
- Companion audit and research files (full quotes and line references): `code-indexer.md`, `code-ws.md`, `code-botd.md`, `code-api-ch-redis.md`, `code-evm-k8s.md`, `research-transport.md`, `research-indexing.md`, `research-competitors.md`, `research-marketdata.md`, `research-cost.md` (this session's scratchpad).

### Blockchain data platforms
- StreamingFast Firehose architecture and data flow: https://firehose.streamingfast.io/firehose/architecture/data-flow ; bstream steps: https://pkg.go.dev/github.com/streamingfast/bstream ; Substreams reliability/cursors: https://docs.substreams.dev/reference-material/core-concepts/reliability-guarantees.md ; SQL sink reorg handling: https://docs.substreams.dev/reference-material/sql/sql/reorg-handling.md ; Flashblocks: https://github.com/streamingfast/substreams/blob/develop/docs/references/flashblocks.md ; Solana: https://github.com/streamingfast/substreams-solana ; https://thegraph.com/docs/en/substreams/developing/solana/account-changes/
- graph-node time travel: https://github.com/graphprotocol/graph-node/blob/master/docs/implementation/time-travel.md ; env vars: https://github.com/graphprotocol/graph-node/blob/master/docs/environment-variables.md
- Goldsky: https://goldsky.com/blog/changelogs-streams-blockchain-data ; https://docs.goldsky.com/mirror/sinks/clickhouse ; https://docs.goldsky.com/mirror/extensions/channels/kafka ; https://docs.goldsky.com/mirror/references/pipeline-configuration ; https://clickhouse.com/blog/clickhouse-redpanda-architecture-with-goldsky ; https://clickhouse.com/blog/announcing-cryptohouse-free-blockchain-analytics
- Envio: https://docs.envio.dev/docs/HyperIndex/reorgs-support ; https://docs.envio.dev/docs/hypersync — SQD: https://docs.sqd.dev/sdk/resources/unfinalized-blocks/ ; https://sqd.dev/portal/ — Ponder: https://ponder.sh/docs/indexing/overview ; https://ponder.sh/docs/api-reference/ponder/database — Dune: https://docs.dune.com/data-catalog/data-freshness
- Yellowstone proto: https://github.com/rpcpool/yellowstone-grpc/blob/master/yellowstone-grpc-proto/proto/geyser.proto ; Triton: https://docs.triton.one/project-yellowstone/dragons-mouth-grpc-subscriptions ; Old Faithful: https://docs.triton.one/project-yellowstone/old-faithful-historical-archive ; jetstreamer: https://github.com/anza-xyz/jetstreamer
- Helius: https://www.helius.dev/docs/laserstream/historical-replay ; https://www.helius.dev/blog/introducing-laserstream ; https://www.helius.dev/blog/laserstream-websockets ; https://www.helius.dev/docs/sending-transactions/sender ; https://www.helius.dev/pricing ; https://www.helius.dev/docs/billing/plans ; https://www.helius.dev/terms ; https://www.helius.dev/blog/solana-commitment-levels
- Solana: https://solana.com/developers/guides/advanced/confirmation ; https://docs.anza.xyz/consensus/commitments ; https://solana.com/upgrades/alpenglow ; https://neodyme.io/en/blog/solana_consensus/ ; Jito ShredStream shutdown: https://docs.jito.wtf/lowlatencytxnfeed/ ; DoubleZero Edge: https://docs.malbeclabs.com/Edge%20Subscriber%20Connection/
- OP Stack / Base: https://specs.optimism.io/glossary.html ; https://blog.base.dev/flashblocks-deep-dive ; https://docs.base.org/base-chain/api-reference/flashblocks-api/flashblocks-api-overview ; https://docs.base.org/specifications/node-operators/performance-tuning ; https://chainstack.com/base-transaction-lifecycle-sequencer-finality-rpc/
- Robinhood Chain: https://blog.arbitrum.io/robinhood-chain-mainnet/ ; https://robinhood.com/us/en/newsroom/robinhood-chain-launches-public-testnet ; https://robinhood.com/us/en/newsroom/robinhood-accelerates-global-expansion-robinhood-chain-mainnet-stock-tokens-agentic-trading/ ; https://www.dwellir.com/blog/what-is-robinhood-chain ; https://docs.arbitrum.io/how-arbitrum-works/deep-dives/sequencer
- Alchemy: https://www.alchemy.com/docs/reference/logs ; https://www.alchemy.com/docs/reference/subscription-api ; https://www.alchemy.com/docs/reference/compute-unit-costs ; https://www.alchemy.com/pricing — QuickNode: https://www.quicknode.com/docs/streams/reorg-handling ; https://www.quicknode.com/docs/streams/backfilling ; https://www.quicknode.com/pricing ; https://www.quicknode.com/blog/solana-grpc-is-now-included-with-scale-and-business-plans/ — Chainstack: https://chainstack.com/yellowstone-grpc-more-streams-same-price/
- Flashbots / Paradigm: https://docs.flashbots.net/flashbots-mev-share/searchers/event-stream ; https://www.paradigm.xyz/2024/05/reth-exex ; https://reth.rs/docs/reth_exex/enum.ExExNotification.html ; https://github.com/paradigmxyz/cryo

### Event transports
- Kafka: https://kafka.apache.org/blog/2025/03/18/apache-kafka-4.0.0-release-announcement/ ; https://kafka.apache.org/blog/2026/02/17/apache-kafka-4.2.0-release-announcement/ ; https://kafka.apache.org/42/operations/kraft/ ; https://cwiki.apache.org/confluence/display/KAFKA/Kafka+Tiered+Storage+GA+Release+Notes ; https://github.com/Aiven-Open/tiered-storage-for-apache-kafka ; https://cwiki.apache.org/confluence/spaces/KAFKA/pages/95650722/KIP-382+MirrorMaker+2.0 ; https://github.com/confluentinc/librdkafka/issues/5441 ; https://github.com/fede1024/rust-rdkafka ; https://github.com/influxdata/rskafka
- Redpanda: https://docs.redpanda.com/current/get-started/licensing/overview/ ; https://docs.redpanda.com/current/deploy/redpanda/manual/production/requirements/ ; https://docs.redpanda.com/current/deploy/redpanda/kubernetes/k-requirements/ ; https://docs.redpanda.com/current/develop/config-topics/ ; https://docs.redpanda.com/current/reference/rpk/rpk-redpanda/rpk-redpanda-mode/ ; https://docs.redpanda.com/current/manage/disaster-recovery/shadowing/overview/ ; https://docs.redpanda.com/current/develop/data-transforms/ ; https://docs.redpanda.com/redpanda-connect/components/outputs/sql_insert/ ; https://www.redpanda.com/blog/redpanda-vs-kafka-performance-benchmark ; https://jack-vanlightly.com/blog/2023/5/15/kafka-vs-redpanda-performance-do-the-claims-add-up
- NATS: https://www.cncf.io/blog/2025/05/01/protecting-nats-and-the-integrity-of-open-source-cncfs-commitment-to-the-community/ ; https://docs.nats.io/running-a-nats-service/configuration/clustering/jetstream_clustering ; https://docs.nats.io/nats-concepts/jetstream/source_and_mirror ; https://docs.nats.io/running-a-nats-service/configuration/leafnodes/leafnode_conf ; https://docs.rs/async-nats/latest/async_nats/struct.ConnectOptions.html ; https://docs.rs/async-nats/latest/async_nats/jetstream/consumer/pull/struct.StreamBuilder.html ; https://crates.io/crates/async-nats
- Redis / forks: https://redis.io/docs/latest/develop/data-types/streams/ ; https://redis.io/docs/latest/operate/oss_and_stack/management/replication/ ; https://docs.rs/redis/latest/src/redis/aio/pubsub.rs.html ; https://docs.rs/redis/0.29.0/redis/aio/trait.AsyncPushSender.html ; https://github.com/redis-rs/redis-rs/releases ; https://valkey.io/blog/ ; https://github.com/dragonflydb/dragonfly/blob/main/LICENSE.md
- Object-storage Kafkas and others: https://docs.warpstream.com/warpstream/kafka/advanced-agent-deployment-options/low-latency-clusters ; https://www.warpstream.com/pricing ; https://docs.automq.com/automq/architecture/s3stream-shared-streaming-storage/wal-storage ; https://iggy.apache.org/blogs/2026/08/24/apache-iggy-top-level-project-tlp-graduation/ ; https://pulsar.apache.org/docs/next/concepts-replication/ ; https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-quotas ; https://learn.microsoft.com/en-us/azure/event-hubs/geo-replication

### Exchanges, market data, fan-out platforms
- Coinbase: https://docs.cdp.coinbase.com/exchange/websocket-feed/overview ; https://docs.cdp.coinbase.com/exchange/websocket-feed/channels ; https://docs.cdp.coinbase.com/exchange/introduction/systems-operations ; https://www.coinbase.com/blog/how-we-scaled-data-streaming-at-coinbase-using-aws-msk ; https://www.coinbase.com/blog/kafka-infrastructure-renovation ; https://www.coinbase.com/en-gb/blog/a-postmortem-of-our-may-7-2026-outage ; https://d1.awsstatic.com/events/Summits/reinvent2023/FSI309_Coinbase-Building-an-ultra-low-latency-crypto-exchange-on-AWS.pdf ; https://docs.cdp.coinbase.com/api-reference/v2/idempotency
- Binance: https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams ; https://developers.binance.com/docs/binance-spot-api-docs/sbe-market-data-streams ; https://developers.binance.com/docs/binance-spot-api-docs/websocket-api/trading-requests
- Kraken: https://docs.kraken.com/api/docs/guides/spot-ws-book-v2/ ; https://blog.kraken.com/crypto-education/performance-at-kraken ; https://blog.kraken.com/product/engineering/rust-part-2-from-bet-to-backbone
- Robinhood: https://www.confluent.io/events/current/2023/robinhoods-kafkaproxy-decoupling-kafka-consumer-logic-from-application/
- Nasdaq: https://www.nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/moldudp64.pdf ; https://www.nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/NQGlimpseSpecification_5.0.pdf — Databento: https://databento.com/blog/real-time-tick-data ; https://databento.com/docs/api-reference-live/basics/intraday-replay — LMAX: https://martinfowler.com/articles/lmax.html — Aeron Cluster: https://github.com/real-logic/aeron/blob/master/aeron-cluster/README.md — Chronicle: https://github.com/OpenHFT/Chronicle-Queue
- Fan-out: https://developers.cloudflare.com/durable-objects/best-practices/websockets/ ; https://developers.cloudflare.com/durable-objects/platform/limits/ ; https://developers.cloudflare.com/durable-objects/platform/pricing/ ; https://developers.cloudflare.com/network/websockets/ ; https://ably.com/docs/platform/architecture ; https://ably.com/docs/platform/architecture/connection-recovery ; https://centrifugal.dev/docs/server/history_and_recovery ; https://centrifugal.dev/blog/2026/06/29/scaling-redis-pub-sub ; https://discord.com/blog/how-discord-scaled-elixir-to-5-000-000-concurrent-users ; https://discord.com/blog/how-discord-reduced-websocket-traffic-by-40-percent ; https://slack.engineering/real-time-messaging/ ; https://slack.engineering/flannel-an-application-level-edge-cache-to-make-slack-scale/ ; https://zguide.zeromq.org/docs/chapter5/ ; https://www.confluent.io/blog/exactly-once-semantics-are-possible-heres-how-apache-kafka-does-it/
- ClickHouse: https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree ; https://clickhouse.com/docs/guides/developer/deduplication ; https://clickhouse.com/docs/optimize/asynchronous-inserts ; https://clickhouse.com/docs/integrations/kafka ; https://clickhouse.com/docs/engines/table-engines/integrations/kafka ; https://clickhouse.com/docs/data-modeling/projections ; https://clickhouse.com/docs/guides/oss/deployment-and-scaling/shards ; https://clickhouse.com/blog/building-stockhouse ; https://koinju.io/blog/provable-completeness-how-we-achieve-zero-data-loss-in-trade-collection-from-crypto-exchanges ; https://clickhouse.com/docs/cloud/reference/supported-regions ; https://clickhouse.com/docs/cloud/manage/billing/overview

### Competitors
- GMGN: https://docs.gmgn.ai/index/gmgn-agent-api ; https://docs.gmgn.ai/index/cooperation-api-integrate-gmgn-solana-trading-api ; https://docs.gmgn.ai/index/gmgn-fees-settings.md ; https://docs.gmgn.ai/index/gmgn-telegram-bot-list ; https://docs.gmgn.ai/index/zero-latency-wallet-tracking-bot ; https://github.com/GMGNAI/gmgn-skills ; https://github.com/ChipaDevTeam/GmGnAPI (reverse-engineered)
- Axiom: https://www.ycombinator.com/companies/axiom ; https://www.ycombinator.com/companies/axiom/jobs/PYj0leR-founding-engineer ; https://github.com/vibheksoni/axiomtrade-rs (reverse-engineered) ; https://www.coindesk.com/markets/2026/02/26/zachxbt-alleges-axiom-employee-conducted-insider-trading ; https://sacra.com/c/axiom/ ; https://axiompedia.com/
- BullX: https://bullx.gitbook.io/bullx-neo-docs (fees-and-gas, neo-vision, explore-page) — Photon: https://pies-organization.gitbook.io/photon-trading/ — Trojan: https://docs.trojanonsolana.com/ — Maestro: https://docs.maestrobots.com/ — Bloom: https://docs.bloombot.app/ — DEX Screener: https://docs.dexscreener.com/api/reference — axiom.co: https://axiom.co/docs/platform-overview/architecture

### Cost
- Azure retail prices API (GWC, 2026-09-10): https://prices.azure.com/api/retail/prices ; bandwidth: https://azure.microsoft.com/en-us/pricing/details/bandwidth/ ; AZ transfer: https://learn.microsoft.com/en-us/azure/reliability/availability-zones-overview ; Front Door WS limits: https://learn.microsoft.com/en-us/azure/frontdoor/standard-premium/websocket ; AKS multi-region: https://learn.microsoft.com/en-us/azure/aks/reliability-multi-region-deployment-models ; Azure Cache for Redis retirement: https://learn.microsoft.com/en-us/azure/azure-cache-for-redis/retirement-faq
- Providers: https://triton.one/pricing ; https://shyft.to/solana-rpc-grpc-pricing ; https://docs.anza.xyz/operations/requirements ; https://www.cherryservers.com/blog/solana-node-cost ; https://docs.synadia.com/cloud/pricing ; https://www.confluent.io/confluent-cloud/pricing/ ; https://developers.cloudflare.com/workers/platform/pricing/ ; https://www.cloudflare.com/application-services/products/cloudflare-spectrum/ ; https://clickhouse.com/docs/cloud/manage/network-data-transfer ; https://github.com/valkey-io/valkey/blob/unstable/COPYING
