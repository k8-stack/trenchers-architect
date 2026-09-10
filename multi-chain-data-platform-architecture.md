> **SUPERSEDED (2026-09-11)** by [`multi-chain-data-platform-final-architecture.md`](multi-chain-data-platform-final-architecture.md),
> the architecture of record. This rev 1 is kept unmodified below as the audit trail. It read a tree
> 1,138 commits behind `origin/main`; its decoder-vs-registry emission point, bot money-safety claim,
> single-broker plan, NATS rejection and Phase 0 are corrected in the final document §6.2.

# Multi-Chain Data Platform — Target Architecture (rev 1)

**Date:** 2026-09-10 · **Author:** architecture review requested by Anand
**Scope:** the canonical pipeline between chain ingestion, normalized events,
persistence, state, real-time distribution, APIs, bots and clients — across
Solana, Robinhood Chain / Base and future chains, across regions.
**Status:** DESIGN. Nothing here is built; every code claim was read on
`robinhood` @ `ffea58fe2` (which contains `main` + the in-flight EVM lane) and
`main` @ `7c567a451`. Every production number was measured on
`franktrench-production` on 2026-09-10 16:30 UTC unless dated otherwise.

Every claim carries one tag, matching the house convention in
`realtime-ws-architecture.md`: **PROD** (measured), **CODE** (read),
**DECISION** (this document decides it), **ASSUMPTION** (unverified),
**FUTURE** (scale-gated, do not build yet).

**Companion docs this builds on, not repeats:** `realtime-ws-architecture.md`
(rev 5, the board/session plane — kept), `solana-terminal/docs/architecture/
st-indexerd-phase2-shard.md` (the "do not shard the Solana indexer" verdict —
kept), `pulse-evm-schema.md` + `st-indexerd-evm.md` (the EVM family DB and
sibling-crate decisions — kept with one amendment, §10), and the 2026-08-31
multi-region findings (a region needs a 37 KB/s pipe, not a firehose — kept).

---

## 0. The verdict in one paragraph

The platform does **not** have a broker problem. Redis runs at 0.25 cores and
6 MB/s. What it has is a **missing layer**: there is no durable, replayable
record of normalized chain events anywhere between the provider socket and
ClickHouse. Every consumer that matters for money or completeness — the
ClickHouse writer, the bot engine, the notification writer, the EVM lane that
has no upstream replay at all — hangs off a fire-and-forget Redis Pub/Sub
channel or a direct in-process write, and each has built its own partial
recovery machinery (LaserStream 24 h replay, `eth_getLogs` heal walks, PG
reconcile sweeps, the 1 s `registry:snapshot` dump). The correct architecture
adds **one durable normalized-event log per chain home-region** (Redpanda,
Kafka protocol), moves every *durable* consumer onto it, and keeps the
*real-time* plane exactly as rev 5 built it — an indexer-owned current-state
broadcast over Redis Pub/Sub in-region, relayed to edge regions as a few tens
of KB/s. Events and state get **different transports** because they have
different contracts. Kafka/Redpanda is selected for the event log **only**; it
is explicitly rejected as the WebSocket transport. "One ClickHouse per chain"
is rejected; "one ClickHouse *database family* per VM type on a shared,
sharded cluster" is adopted. Migration is six phases, none of them a rewrite,
and phase 0 is flipping three flags that are already merged.

---

## 1. Executive Summary

**The fundamental problem, in plain terms.** Today one Rust process
(`st-indexerd`, 14.8 k lines in its `main`) does five jobs for one chain:
it subscribes to Helius LaserStream, decodes eleven venue programs, maintains
the entire market state in RAM (~340 k token cards), serves the Pulse/terminal
HTTP API from that RAM, and publishes six Redis Pub/Sub channels that every
other service hangs off. Its only durable outputs are ClickHouse rows
(analytical, batched, not a replay source) and a gzipped JSON dump of its own
RAM into a Redis hash every second. Nothing downstream can ask "give me every
trade since offset N". If the process, Redis, ClickHouse, or the provider
hiccups, each consumer loses a different slice of reality and repairs it a
different way — or does not (PROD: 1.06 M failed ClickHouse flushes in July
2026 were silent data loss; bots miss `signals:trades` frames on every
reconnect; `OrderFilled` has no durable backstop).

Adding a second chain into this shape means either (a) a second copy of the
whole daemon with its own Redis channel namespace and its own ClickHouse —
which is exactly what the EVM lane is becoming today — or (b) a redesign of
the boundaries so the chain-specific part is small and the chain-agnostic part
is shared. This document does (b), and does it in a way that lets the
already-built EVM lane land without being thrown away.

**What changes.**

1. A canonical `ChainEvent` schema (§5, §8) that every chain adapter emits.
2. A durable log — Redpanda — carrying normalized events, partitioned by
   `(chain, token)`, retained days, consumed by independent groups (ClickHouse
   sink, bot shards, state builder, analytics, notifications).
3. The real-time plane stays as rev 5: an indexer-owned **current-state**
   broadcast (`board_tick`/`board_snapshot`, room frames) over Redis Pub/Sub
   in-region; edge regions receive a compressed relay of those derived frames.
4. Redis is demoted to what it is good at: in-region Pub/Sub leaf, current-
   state cache, locks, idempotency, the bot control stream. It stops being the
   indexer's persistence layer.
5. ClickHouse becomes one cluster per region with one database family per VM
   type (`pulse` for Solana, `pulse_evm` for EVM), sharded when a shard earns
   it, fed from the log so a ClickHouse outage costs latency, not rows.
6. Chains get a **home region** (where their data source is closest); edge
   regions get WS relays + read-only API + a local cache, never a firehose.

**What does not change.** The Solana indexer's ingest/decode/registry core.
The rev 5 wire contracts. The EVM lane's decoder, writer, watermark and
`pulse_evm` schema. Postgres as the money ledger. The trade execution path.

---

## 2. Current Architecture (as the code actually is)

### 2.1 Services and what they really do (CODE)

| Service | Replicas | CPU (PROD) | What it actually does |
|---|---|---|---|
| `st-indexerd` | 1 (leader lock, standby optional) | 4.2 cores | ONE LaserStream gRPC subscription (`processed` commitment, 11 venue programs in `account_include`, `laser.rs:740`) → parse → in-RAM `TokenRegistry` (26 k lines, ~340 k cards × 10–17 KiB) → (a) batched ClickHouse inserts (`persistence/clickhouse.rs`, 16 k lines), (b) 1 s gzip-JSON snapshot into Redis hash `registry:snapshot` (1.41 GB of Redis is mostly this), (c) six Redis Pub/Sub channels, (d) an HTTP read plane (`/pulse/*`, `/terminal/*`, `/discover/*`, `/search`) served from RAM on a separate tokio runtime (`runtime.rs`), (e) a gRPC **tee** re-broadcasting the raw firehose to staging (`tee/`). Also: holder ledgers, candle rings, room actors, seven reconcilers, backfills. |
| `st-ws-server` | 2 | 0.2 each | Stateless relay. Every pod subscribes to **every** channel (`redis_bridge.rs:78-83` + `pulse_route.rs`): `pulse:events`, `room:events`, `board:pulse`, `price:updates`, `bots:events` (or per-user twins), `grpc:wallet:*`, `fee/tip/blockhash:updates`. Two client sockets: `/pulse` (board plane, Web Worker) and `/ws` (session: rooms, user facts, bot events). |
| `st-botd` | **1, hard-locked** | 5.4 cores (66 % of its node) | Bot engine (`st-sniper`, 46 k lines). Consumes **every trade** on `signals:trades` (`bot_engine.rs:4767`) and evaluates it against every running bot; control via Redis Stream `botcmd:{region}` (consumer group, PEL reclaim); publishes `TradingEvent`s to `bots:events` (+ per-user twins, flag OFF); money in Postgres. |
| `st-api` | 2 | 0.3 each | REST. Reads Postgres (63 tables: users, orders, bots, positions, money), ClickHouse (`pulse.*` for history, **writes** `wt.*` wallet-tracking tables itself: `wallet_ledger/ch.rs:279`), Redis (caches, `swap:idem` SET NX, rate limits, `botd:status`). Still runs a `price_publisher` emitting **714 msg/s** on `price:updates` (PROD) and an embedded `WsManager`. Leader-elects for background writers. |
| `st-indexerd-evm` (branch) | testing only | — | Sibling crate. WSS `eth_subscribe(logs)` via Alchemy (no gRPC, **no replay**, no mempool), topic0 filter, curve registry, batched writer into a **separate** `clickhouse-evm` StatefulSet with `pulse_evm.*`, watermark that "never advances past an uncommitted write". **No Redis, no WS, no bots, no board** yet. Read API is a separate binary `evm-api`. |
| Redis | 1 | 0.25 cores | 24 k cmd/s, 5.9 MB/s out, 91 clients, 148 k keys, 1.41 GB. Roles: Pub/Sub bus, registry snapshot store, leader locks (indexer, st-api writers) with Lua write-fences, `botcmd` stream, idempotency keys, pool address books, caches, rate limits. **AOF off.** |
| ClickHouse | 1 (E4ps_v6) | 2.5 cores | `pulse.*` (40 tables + 6 MVs), `wt.*` (12), `pulse_evm.*` (design). `pulse.trades` ordered `(slot, signature, event_index)` — per-token reads are partition scans; the mint-first `trades_v2` re-key is "the most dangerous migration this team runs". Hot 60 d on P20 SSD, then Azure Blob (`prefer_not_to_merge`). ~63 GB/mo growth, accelerating. |
| Postgres (Supabase) | managed | — | Money and identity. Not on the event path. |

### 2.2 The actual data flow, traced (CODE)

```
Helius LaserStream (one subscription, processed commitment)
  │ SubscribeUpdate (tx + accounts + blocks_meta)
  ▼
st-indexerd :: laser.rs supervise_laserstream → ingest lanes (bounded queue, memory budget)
  │ parsers::{pump_fun, pumpswap, raydium_*, meteora_*, boop, trench, …}   (self-rejecting per venue)
  ▼
TokenRegistry::handle_* (single writer; per-mint Arc<TokenState> replace)
  ├──► persistence/clickhouse.rs   batched INSERT pulse.trades/transfers/creates/…  (290 + 88 rows/s PROD)
  ├──► persistence/snapshot.rs     1 s HSET registry:snapshot (gzip JSON per mint), Lua-fenced on leader
  ├──► fanout/broadcast.rs         tokio::broadcast<PulseEvent>   (New | Trade | PriceUpdate | Migrated | …)
  │       ├─ redis_bridge.rs       PUBLISH pulse:events  "<mint>|{json}"  batched pipeline, trade→price_update downsample  (905 msg/s PROD)
  │       ├─ signals_bridge.rs     PUBLISH signals:trades  compact ints, EVERY trade → st-botd
  │       └─ wallet_index.rs       PUBLISH grpc:wallet:{w} / grpc:botwallet:{w}  (174 msg/s)
  ├──► board_publisher.rs (own runtime)  PUBLISH board:pulse  board_tick ≤4 Hz + board_snapshot ~10 s, (epoch,tick) clock  (19 msg/s)
  ├──► terminal/rooms.rs → room_bridge.rs  PUBLISH room:events "<mint>|<msgpack>"  (566 msg/s)
  └──► http_server.rs (read runtime)  GET /pulse/*, /terminal/{mint}/*, /discover/*  ← FE + st-api

Redis Pub/Sub  ──► st-ws-server ×2 (each pod ingests everything: ~2.9 k msg/s, ~2 MB/s)
                     ├─ /pulse  PulseRelay: one encoded frame, refcounted bytes to every session, ring + snapshot catch-up
                     └─ /ws     WsManager: per-session conflating backlog, rooms by subscription, user facts by id
Redis Pub/Sub  ──► st-botd  signals:trades → BotEngine (all bots × all trades) → swaps → PG → bots:events
Redis Pub/Sub  ──► st-api   bots:events (remote mode), grpc:wallet:*  (WalletTracker → PG batch upsert)
```

Two things the diagram makes obvious: **(1)** the registry is the only place
market state exists, and its only persistence is a Redis hash that is
overwritten every second and lost on a Redis restart (AOF off) — the
2026-08-28 migration rebuilt the registry "from ~0 cards"; **(2)** the
platform has *three different* "every trade" fan-outs (`pulse:events`,
`signals:trades`, `room:events`) plus a fourth legacy one from st-api
(`price:updates`), all lossy, none replayable.

### 2.3 What the EVM lane already decided (CODE, agreed)

- Sibling crate, not a generalisation of the Solana money path (`Signer` is an
  enum; 64- vs 65-byte signatures; no trait seam). **Correct.**
- Family database `pulse_evm` with `ORDER BY (chain, token, block_number,
  tx_hash, log_index)`, `UInt128` amounts, quote asset on the row, tombstone
  reads. **Correct — the sort key lesson was paid for once.**
- Chain-namespaced Redis channels (`robinhood:pulse:events`), Solana
  unprefixed for a zero-skew rollout. **Correct as a transitional step.**
- Separate `evm-api` read binary so a read spike cannot stall ingest.
  **Correct**, and it is the seed of the chain-agnostic serving tier (§7).
- Separate `clickhouse-evm` StatefulSet. **Fine for `testing`; must not
  become the production pattern** (§10).

---

## 3. Current Bottlenecks and Risks (ranked)

**P0 — will lose money or data, or block the second chain**

| # | Bottleneck / risk | Evidence | Consequence |
|---|---|---|---|
| P0-1 | **No durable normalized-event log.** The only replayable source is the provider (LaserStream 24 h; EVM: none). | CODE §2.2; PROD Jul-2026 1.06 M failed CH flushes = rows gone; `bot_engine.rs:6032` acknowledges `signals:trades` repeats *and* loss. | ClickHouse outage = data loss; bot restart = missed exits; EVM socket blip = permanent gap unless the heal walk catches it; no analytics consumer can be added without touching the indexer. |
| P0-2 | **Registry persistence = Redis hash, AOF off.** 1.4 GB rewritten every second; Redis restart or pod move = registry rebuilt from ~0 cards, boards empty until re-prime. | CODE `snapshot.rs`; PROD 2026-08-28 rebuild; `redis_memory_used_bytes` 1.41 GB. | Redis is simultaneously bus, lock, and the indexer's disk. A Redis incident is an ingest incident. Multi-region is impossible while this holds. |
| P0-3 | **Bot engine is O(trades × bots) on one x86 core-bound box.** Every trade on `signals:trades` is deserialized and evaluated against every running bot; single replica by design (fenced lease not yet built). | PROD st-botd 5.4 cores, 66 % node CPU — the hottest service on the platform at ~12 pulse sessions; `st-botd-multi-replica-blockers`. | 10× users or 10× trade rate saturates it; a slow bot tick delays *every* bot's exit; cannot add a chain's trades to it without a second engine. |
| P0-4 | **Chain-blind identity everywhere downstream.** Room ids, viewport entries, conflation keys, `wt.*` joins, FE caches are keyed by bare mint. | CODE commit `a4c63a36c` "NOT in this change"; `pulse-evm-schema.md` §1. | Two chains cannot share a session until every key is `(chain, address)`. This is the actual blocker to "Base in the same UI", not the transport. |

**P1 — will hurt at 10×**

| # | Bottleneck / risk | Evidence |
|---|---|---|
| P1-1 | Every WS pod ingests every channel; `bots:events` alone was 88 % of pod ingest before the per-user twins (which are merged, default OFF, in no manifest). | `redis-bus-and-edge-architecture` memory; PROD `ws_bus_messages_total`: `bots:events:*` 501/s, `price:updates` 714/s, `pulse:events` 905/s, `room:events` 566/s per pod. |
| P1-2 | Single indexer = single ingest + serve + publish process; a read spike or reconciler can still starve ingest (executor isolation ≠ CPU reservation, `runtime.rs`). | PROD 2026-08-18 ingest lag 1.8 s → 90 s. |
| P1-3 | LaserStream single region, static env var; 28 min dead feed on 2026-09-02 needed two manual restarts. Plan over budget (211 M / 200 M credits, LaserStream = 67 %). | `laserstream-region-failover.md`; `helius_usage` PROD. |
| P1-4 | `pulse.trades` sort key is slot-first; every per-token history read scans partitions; re-key pending. | `pulse-evm-schema.md` §3. |
| P1-5 | ClickHouse is one pod; `parts_to_throw_insert` is per table; blob cold tier is operation-priced and has bitten twice. | `ch-cold-storage-cost`, `clickhouse-p20-disk-expand`. |

**P2 — debt that becomes cost**

| # | Item |
|---|---|
| P2-1 | Four "every trade" fan-outs (`pulse:events`, `signals:trades`, `room:events`, st-api `price:updates`) + dead `grpc:new_tokens/pump_trades/raydium_pools` subscriptions + `trenches:row_update:*` legacy + st-api's embedded `WsManager` (its `ws_event_loop_lagged_total` pollutes every `ws_*` query). |
| P2-2 | `REGION` env means *bot shard*, defaults to `us-east` on a Frankfurt cluster. Any geo use of it silently breaks `botcmd:{region}` routing. |
| P2-3 | The tee (`:50052`) is plaintext h2c, ClusterIP-only, no replay on reconnect — fine for staging, not a cross-region primitive. |

**What is *not* a bottleneck** (and should stop being treated as one): Redis
CPU/NIC (0.25 cores, 6 MB/s); Solana indexer sharding (the phase-2.7 verdict
stands — 1 M cards ≈ 8–14 GiB RAM); WS pod CPU (0.2 cores at 12 sessions,
fan-out is O(sessions) per tick after rev 5).

**On "1000×".** Today's Solana ingest is 300–1,000 handler updates/s (PROD,
7-day range). 1000× of *that* on one chain is 0.3–1 M events/s — several
times Solana's entire non-vote transaction rate. It cannot come from one
chain. It comes from **many chains**, each 3–30× today's rate. So the scaling
axis that matters is *per-chain isolation with linear cost*, not per-chain
throughput heroics. That is what the design optimises for.

---

## 4. Architectural Principles (DECISION)

1. **Events and state ride different transports.** A durable, ordered,
   replayable log for *facts*; a lossy, conflating, latest-wins broadcast for
   *current state*. Never force one through the other.
2. **Chain-specific code stops at the canonical event.** An adapter owns:
   provider connection, decoding, finality/reorg, venue registry, raw spool.
   Everything after `ChainEvent` is chain-agnostic and keyed `(chain, …)`.
3. **One home region per chain; edges are relays.** Ingest, the log, the
   state builder, bots and money live where the chain's data source is
   closest. Edge regions receive derived frames (tens of KB/s), never raw or
   normalized firehoses.
4. **Every consumer owns its cursor.** Recovery = "resume from my offset",
   never "ask the indexer to re-ingest". The indexer is not a replay service.
5. **Idempotent by event id, everywhere.** At-least-once delivery; dedupe by
   `(chain, block, tx, index)`. Exactly-once only where Postgres already
   provides it (atomic claims).
6. **Reduce early, fan out late.** Conflation (trade → price delta, board
   diffs, room coalescing) happens once at the state builder; relays copy
   bytes.
7. **Isolation is per plane, per chain, per consumer group.** A slow bot
   shard, a jammed ClickHouse partition, or a bad minute on Robinhood Chain
   may each degrade only itself.
8. **Vertical before horizontal, trigger-gated.** Same as phase 2.7: shard
   the log topic, the ClickHouse cluster, or the state builder only when a
   named metric fires.
9. **No big bang.** Every phase is dual-write/shadow/flag, with parity tools
   the team already has (`board_shadow`, `consistency_parity`,
   `final_parity`).

---

## 5. Data Model — the six classes and their contracts

| Class | Examples | Durable? | Streamed? | Replay? | Ordered? | Latency | Fan-out | Where it lives |
|---|---|---|---|---|---|---|---|---|
| **A. Raw chain data** | LaserStream `SubscribeUpdate`, EVM logs/heads | **Provider-side** for Solana (24 h). **Spool 7 d** for chains with no replay (EVM: NDJSON per block range to blob, keeps `raw_words`). | no (internal tee only) | via provider / spool | by chain | — | none | Never on the bus. Never in ClickHouse. |
| **B. Normalized events** | `Swap`, `Transfer`, `TokenCreated`, `PoolCreated`, `LiquidityChanged`, `Graduated`, `Retract` | **yes — the log**, 7 d | yes | **yes, by offset** | per `(chain, token)` partition; block-monotonic | ≤ 10 ms broker hop | consumer groups | `evt.{chain}.market.v1`, `evt.{chain}.wallet.v1` (Redpanda); archived in ClickHouse forever |
| **C. Market-data events** | trades with derived price/MC/liq, OHLC bars, holder deltas | derived from B; the *bars* and *rollups* are ClickHouse MVs | trades: yes (same topic as B, enriched fields on the row) | yes | same as B | same | same | ClickHouse `pulse*.trades` + MV ladder; not a second topic |
| **D. Derived state** | token card, current price/liq/holders, board membership, top traders, wallet positions | **rebuildable** from B (+ periodic checkpoints on local disk) | as **diffs** (`board_tick`, room frames) | no — snapshot + diff | per card version `(epoch, tick)` | ≤ 250 ms tick | broadcast | State builder RAM (+ local changelog); Redis current-state hash for API reads |
| **E. Real-time client updates** | `board_tick`, `board_snapshot`, room `Trades`/`Marks`, `price_update`, user facts | no (contracts differ per plane: board = current, rooms = bounded window, user facts = PG row first) | yes | cursor + ring, else snapshot | per plane | ≤ 1 s to screen | O(sessions) per tick, shared bytes | Redis Pub/Sub in-region → WS relays; `rt.*` mirror topics to edges |
| **F. Bot events** | `new_token_detected`, `buy_signal`, `wallet_activity`, `price_threshold`, `OrderFilled`, `BotTrade` | **inputs**: B via the bot consumer group; **outputs**: `bot.events.v1` durable 30 d | yes | inputs: by offset; outputs: by offset | inputs per token partition; outputs per user | ≤ 10 ms in, ≤ 100 ms out | inputs: per shard; outputs: per user | Redpanda; money rows in Postgres |

**The Event vs State rule, concretely.** "A trade happened" (B) is appended
once and never mutated; a reorg appends a `Retract` for the same key. "Current
price = 0.00231" (D) is a fold over B held by one owner (the state builder),
published as a versioned diff (E), and readable as a snapshot. A client that
was away 30 min gets the snapshot, not the 30 min of B. A bot that was away
30 min gets the 30 min of B — that is the whole distinction.

**What is reconstructible from what.** D from B + checkpoint. ClickHouse from
B (7 d) + its own backups beyond that. E from D. Postgres money rows from
nothing — they are the source of truth and are written first (rev 5 §10).
A/raw is reconstructible only from the provider; that is why it is spooled
where the provider cannot replay.

---

## 6. Proposed Architecture

```
                         ┌──────────────── HOME REGION (per chain; Solana = FRA) ────────────────┐
                         │                                                                        │
  Solana ── LaserStream ─┼─► st-indexerd  (adapter: decode, finality, registry, board, rooms)     │
                         │      │  ChainEvent (proto)                                             │
  Robinhood ─ Alchemy ───┼─► st-adapter-evm (decode, reorg/retract, watermark, raw spool→blob)    │
  Base ──────────────────┼─► st-adapter-evm (same binary, chain=base)                             │
                         │      │                                                                 │
                         │      ▼                                                                 │
                         │   ╔══════════════ Redpanda (durable normalized-event log) ═══════════╗ │
                         │   ║ evt.{chain}.market.v1   key=(chain,token)  64/8 parts  7 d       ║ │
                         │   ║ evt.{chain}.wallet.v1   key=(chain,wallet)               7 d     ║ │
                         │   ║ evt.{chain}.control.v1  epoch/watermark/coverage         30 d    ║ │
                         │   ║ bot.events.v1           key=user                          30 d    ║ │
                         │   ║ rt.{chain}.board.v1 / rt.{chain}.board.snap.v1 (compacted) 5 min ║ │
                         │   ╚═══╤══════════╤═══════════════╤════════════════╤══════════════════╝ │
                         │       │          │               │                │                    │
                         │  ch-sink-{chain} bot-shard-{n}  state-{chain}    notify/analytics/     │
                         │       │          │        (EVM: new; Solana: the registry)  future      │
                         │       ▼          ▼               │                                     │
                         │  ClickHouse   st-botd ──► PG    ├──► Redis Pub/Sub  board:{chain}, room:{chain}:events, bots:events:{user}
                         │  (1 cluster,  (per shard,        │        │                             │
                         │   pulse +      fenced lease)     │        ▼                             │
                         │   pulse_evm)                     │   st-ws-server ×N (relays)  ──► clients (in-region)
                         │                                  │                                     │
                         │   st-api (RW)  ◄── Redis current-state hash ◄──┘  + PG + CH             │
                         └──────────────────────────────┬─────────────────────────────────────────┘
                                                        │ mirror rt.*, bot.events (per-user), ~40–100 KB/s, zstd
                         ┌──────────────── EDGE REGION (US-East, APAC …) ─────────────────────────┐
                         │  relay-sink ──► local Redis (cache only) ──► st-ws-server ×N ──► clients│
                         │                              └──► st-api (read-only; mutations proxy home)│
                         └──────────────────────────────────────────────────────────────────────────┘
```

**Boundaries, named:**

| Boundary | Contract | Scales by |
|---|---|---|
| Provider → adapter | chain-specific | one adapter per chain (per region for HA) |
| Adapter → log | `ChainEvent` proto, key `(chain, token)` | partitions per topic; topics per chain |
| Log → durable consumers | consumer group + offset | consumer instances per group |
| State builder → real-time plane | rev 5 `board_contract` / `room_contract` (unchanged wire) | ticks, not events |
| Real-time plane → clients | Redis Pub/Sub → relays | WS pods (stateless) |
| Home → edge | mirrored `rt.*` + per-user `bot.events` | one relay-sink per edge |

---

## 7. Detailed Data Flow

### 7.1 Solana (today's chain, minimal change)

```
LaserStream ──► laser.rs ──► parsers ──► TokenRegistry::handle_trade(...)
                                            │
                     ┌──────────────────────┼─────────────────────────────┐
                     ▼                      ▼                             ▼
            evt.solana.market.v1     board_publisher / rooms        (Phase 2+) no direct CH write:
            (NEW: the same point       (UNCHANGED, Redis Pub/Sub)    ch-sink-solana consumes the log
             that today builds the                                   and writes pulse.* with
             CH row + SignalsEvent                                   insert_deduplication_token =
             emits one ChainEvent)                                   "{partition}:{first}-{last}"
```

- The adapter **is** `st-indexerd`; it gains one producer (`rdkafka`,
  `acks=all`, idempotent producer, `linger 5 ms`, zstd). Emission point =
  the existing `SignalsEvent` build site (`trade_signals.rs`), since that is
  already "every trade, compact, post-registry".
- `signals:trades` and the direct ClickHouse writer are kept **during
  migration** and retired in Phase 6.
- The registry stays the Solana state builder (no rewrite). Its persistence
  moves off Redis (§9) to a local changelog + checkpoint; boot = load
  checkpoint, then replay `evt.solana.market.v1` from the checkpoint's
  offset. This kills the "rebuilt from 0 cards" class.
- Reorg/finality: the indexer runs at `processed` (CODE `laser.rs:717`).
  The `Retract` event is emitted when the slot ledger (`slot_expected` /
  `shortfall`) judges a slot dropped. ASSUMPTION: today's registry does not
  un-apply a trade on a dropped slot; the board self-corrects on the next
  tick, ClickHouse keeps the row. Phase 2 makes the `ch-sink` apply
  `Retract` as a tombstone (`is_retracted=1`, `ReplacingMergeTree(ver)`), and
  bots see it as an event.

### 7.2 Robinhood Chain / Base (the EVM lane, landed properly)

```
Alchemy WSS eth_subscribe(logs topic0 ∈ {CurveBuy,CurveSell,…}, newHeads)
  ──► st-adapter-evm :: transport → decode (venues/pons.rs, uniswap-v4 hook, …)
        │   watermark (never past an uncommitted write)     raw spool: logs per 1k-block range → blob, 7 d
        ▼
     evt.robinhood.market.v1  (8 partitions, key=(chain,token))      ← THE ONLY output of the adapter
        │
        ├─► ch-sink-evm        → pulse_evm.trades / tokens (same writer code, moved behind a consumer)
        ├─► state-evm  (NEW, chain-agnostic on ChainEvent) → cards, board, rooms → Redis Pub/Sub
        │       board:robinhood, robinhood:room:events   (already-namespaced names, commit a4c63a36c)
        ├─► bot-shard-*        → bots on Robinhood (execution via an EVM SwapExecutor — out of scope here)
        └─► reorg: newHeads hash mismatch → adapter re-reads the range → emits Retract for orphaned (block,tx,log) keys, then the canonical events
```

- `eth_getLogs` heal walks stay, but they **feed the log**, not ClickHouse
  directly, so every consumer gets the healed events.
- `evm-api` becomes the first instance of the chain-agnostic **serving
  tier**: `GET /{chain}/pulse/*`, `/{chain}/terminal/{address}/*`, backed by
  `state-{chain}` RAM (snapshot endpoints) and the chain's ClickHouse DB
  (history). Solana keeps `/pulse/*` unprefixed for compatibility and gains
  the `/solana/...` alias.
- `state-evm` is deliberately a **new, small** state builder (cards + board +
  rooms on canonical events) — not a port of the 26 k-line Solana registry.
  It reuses `board_contract` and `room_contract` wire types verbatim, so
  `st-ws-server` and the FE need only a chain id. Once it has run Robinhood
  and Base in production, and only then, evaluate moving Solana's *board and
  rooms* onto it behind `board_shadow` (FUTURE; the Solana registry's holder
  ledgers, cohorts and reconcilers stay where they are).

### 7.3 A future chain (e.g. BSC, Sui)

Implement `st-adapter-{vm}` (or a new `chain=` value of an existing VM
adapter): provider transport, decoder, finality model, raw spool policy,
emitting `ChainEvent`. Create topics `evt.{chain}.*`. Deploy `ch-sink`,
`state-{chain}` and bot shards as additional instances of existing binaries
with `CHAIN={chain}`. Add the chain to the FE chain registry. **No change to
Redis contracts, WS relays, ClickHouse cluster, or the bot engine.** If the
VM type is new, add a `pulse_{vm}` database family (types + MV ladder).

---

## 8. Event Bus Design

### 8.1 Technology: Redpanda, Kafka protocol (DECISION — see §18 for why)

Deployment: Community edition, **1 broker** on `dataarm8` (8 vCPU/31 GiB,
27 % used) with a 1 TB Premium SSD PVC; **3 brokers, RF=3** the day a money
consumer (bots) depends on it in production. ARM64 images are supported. No
tiered storage (Enterprise); ClickHouse is the archive, so retention is days.

### 8.2 Topics

| Topic | Key | Partitions | Retention | Producer | Notes |
|---|---|---|---|---|---|
| `evt.{chain}.market.v1` | `(chain, token)` — Solana: `partition.rs` `u64(mint[..8]) % 64`; EVM: `xxh3(address) % 8` | Solana 64, EVM 8 | 7 d or 500 GB | adapter | Swap, TokenCreated, PoolCreated, LiquidityChanged, Graduated, Retract, HolderDelta (optional) |
| `evt.{chain}.wallet.v1` | `(chain, wallet)` | 16 | 7 d | adapter (dual-emit for tracked/bot wallets only) | replaces `grpc:wallet:*`, `grpc:botwallet:*` durably; the WalletTracker consumer group resumes from offset |
| `evt.{chain}.control.v1` | `chain` | 1 | 30 d | adapter | `EpochChanged`, `Watermark`, `CoverageGap`, `ProviderSwitched` — the audit trail consumers gate on |
| `bot.events.v1` | `user_id` | 16 | 30 d | st-botd, st-api | `TradingEvent`; durable backstop for notifications, gamification, PostHog; WS keeps the Pub/Sub twin for latency |
| `rt.{chain}.board.v1` | table group | 1 | 5 min | state builder | `board_tick` copy for edge relays; in-region WS stays on Pub/Sub |
| `rt.{chain}.board.snap.v1` | table group | 1 | **compacted** | state builder | latest `board_snapshot` — a booting relay reads one record |
| `rt.{chain}.rooms.v1` | `(chain, token)` | 8 | 60 s | state builder | only for edges (FUTURE, Phase 5) |

Never: `raw.*` (§5), per-session anything, money rows (Postgres first).

### 8.3 Partitioning and ordering

- Ordering is guaranteed **per `(chain, token)`** (one partition) and is
  block-monotonic within that partition. That is the strongest order any
  consumer here needs: a token's trades apply in chain order; a bot's
  per-token decision sees them in order. **No global order, no per-chain
  total order** — the adapter emits per token as it decodes a block; slot
  boundaries are markers (`SlotSealed` in `control`), not barriers.
- Per-wallet order is provided by the wallet topic. A consumer needing both
  (copy-trade) joins on `event_id`.
- Partition count is **fixed for the life of a topic** (the phase-2.7 lesson:
  `% N` reshuffles). Growth = `v2` topic with more partitions, dual-produce,
  consumer switch — the same discipline as the Redis channel namespacing.

### 8.4 Schema

Protobuf (`st-events` crate, `proto/chain_event.proto`), versioned by topic
suffix; forward-compatible additions only within `v1`.

```proto
message ChainEvent {
  string   chain        = 1;  // "solana" | "robinhood" | "base" | …
  EventId  id           = 2;  // {block_or_slot u64, tx bytes, index u32, sub u32}
  uint64   block_time_ms= 3;
  Finality finality     = 4;  // PROCESSED | CONFIRMED | FINALIZED | RETRACTED
  uint64   ingest_ts_us = 5;
  string   producer_epoch = 6; // adapter leadership term — consumers fence on it
  oneof body {
    Swap swap = 10;            // token, pool, venue, side, trader,
                               // quote_asset, quote_amount_raw (bytes, u128), token_amount_raw,
                               // quote_decimals, token_decimals, decimals_known,
                               // post_reserves{...}, fee_raw, price_quote (f64 hint)
    Transfer transfer = 11;
    TokenCreated created = 12; // token, creator, name, symbol, uri, supply_raw, venue, curve params
    PoolCreated pool = 13;
    LiquidityChanged liq = 14;
    Graduated graduated = 15;  // from_venue, to_venue, pool
    Retract retract = 16;      // id of the retracted event
    HolderDelta holder = 17;   // optional, chains where it is cheap
  }
}
```

Amounts are raw integers + decimals + the quote asset **on every event** —
the EVM schema's "never hardcode 1e18 / 0-means-unknown" rules become
platform rules. USD is never on the event; it is joined at read time from
the oracle series (`quote_usd.rs` is the model).

### 8.5 Consumer groups and replay

| Group | Instances | Resume semantics |
|---|---|---|
| `ch-sink-{chain}` | 1–N (one per partition range) | offset committed **after** the ClickHouse batch is acknowledged; batch = contiguous offsets; `insert_deduplication_token = "{topic}:{partition}:{first}-{last}"` makes a retried batch a no-op |
| `state-{chain}` | 1 leader + warm standby | checkpoint `(offset per partition)` with the RAM snapshot; on boot replay from checkpoint |
| `bot-shard-{n}` | one per shard; a shard = set of partitions ∪ its users' wallets | per-bot `last_applied (partition, offset)` in the bot's local state; a restarted shard replays from the min offset of its bots, dedupes by `event_id` |
| `notify`, `analytics`, `posthog` | 1 each | offset; idempotent sinks |
| `relay-{region}` | 1 per edge | tail; a gap ⇒ read `rt.*.snap` |

Recovery from **service crash / deploy / network** = resume from committed
offset. From a **bug** = reset the group's offset to a timestamp and replay
(ClickHouse dedupes on key; bots dedupe on `event_id` and never re-execute a
swap because execution is guarded by Postgres claims). From **data
corruption** = drop the affected ClickHouse partition(s) and replay the day —
within 7 d from the log, beyond that from the provider spool / CH backups.
**The adapter is never asked to re-ingest.**

---

## 9. Redis Design

**Redis is kept. Its job list shrinks to five, and one is removed.** (PROD
justification: 0.25 cores, 6 MB/s — the broker was never the problem; the
topology and the misuse as a disk were.)

| Role | Keep? | Notes |
|---|---|---|
| **In-region Pub/Sub leaf** for real-time frames (`board:{chain}`, `{chain}:room:events`, `bots:events:{user}`, pulse resync) | **Yes** | The rev 5 contracts assume loss and repair by cursor/snapshot; Pub/Sub is the right (cheapest, lowest-latency) fit. Every pod subscribing to every channel is fixed by the already-merged per-user twins + board plane (Phase 0). |
| **Current-state cache** for st-api (`token:{chain}:{addr}` hash: price, liq, mc, holders, phase; TTL-less, written by the state builder on change) | **Yes** | Replaces per-request HTTP hops to the indexer's read plane for scalar fields; the read plane stays for structured snapshots. |
| **Locks + idempotency + rate limits** (`indexer:leader`, `st-api:writers:leader`, `swap:idem`, limiter buckets) | **Yes, home region only** | These are money-safety primitives and must never be replicated to an edge. |
| **Bot control stream** `botcmd:{shard}` (Redis Streams, PEL) | **Yes** | Low volume, exactly the right tool; rename `REGION` → `BOT_SHARD` (P2-2). |
| **Address books / small hashes** (`pumpswap:pools`, `meteora:pools`) | Yes | chain-namespace them. |
| **Registry snapshot store** (`registry:snapshot`, `registry:ledger`, 1.4 GB, 1 s rewrite) | **No — remove (Phase 4)** | Replace with a local checkpoint (redb/RocksDB on the pod's PVC, fsync'd every N s) + log offset. Redis memory drops ~1.3 GB, the Lua write-fence on snapshots goes away (the fence on **Pub/Sub** publish stays), and a Redis restart no longer touches ingest. |
| **Event transport for durable consumers** (`signals:trades`, `grpc:wallet:*`, `bots:events` for the notification writer) | **No — Phase 2/3** | Moves to the log. Pub/Sub twins may remain for latency-only consumers. |
| **Cross-region replication** | **Never** | A replica ships the whole keyspace/stream and loses interest filtering (2026-08-31 finding). Edges run an *independent* Redis as cache + local Pub/Sub leaf, filled by the relay sink. |

**Answer to "should Redis receive every blockchain event?"** No. It receives
**derived real-time frames** (ticks, room frames, per-user bot events) and
**current-state writes**. Normalized events go to the log; Redis never sees
them. Today's `pulse:events` "every trade → price_update downsample" moves
into the state builder's tick (it already is, for the board plane).

**HA:** a warm-standby replica with manual/automated promotion (the
`anand/redis-replica-setup` branch) is sufficient because after Phase 4 a
Redis loss costs *staleness* (relays go STALE, API reads fall back to the
state builder's HTTP), not data.

---

## 10. ClickHouse Design

### 10.1 Topology: one cluster per region, one database family per VM type, sharded on trigger (DECISION)

Rejected: one ClickHouse per chain (operational surface × chains: backups,
tiering config, users.d limits, dashboards, cross-chain queries become app
joins). Rejected: one table with a `chain` column across VM types (the
`pulse-evm-schema.md` arguments — per-table `parts_to_throw_insert`, numeraire
conditionals, destructive per-day `DROP PARTITION` — are correct).

Adopted:

```
clickhouse (home region)                     
 ├─ database pulse       (Solana)     ─┐  shard A (chpoole4 E4ps_v6 today)
 ├─ database wt          (wallet tracking, chain column added, keyed (chain, wallet)) ┘
 └─ database pulse_evm   (robinhood, base, bsc …)  ─ starts on shard A; moves to shard B when
                                                     pulse_evm ingest > 30 % of the pod's merge
                                                     CPU or its parts count > 50 % of pulse's
```

The `clickhouse-evm` StatefulSet in `k8s/testing/evm/` is a test fixture.
Production `pulse_evm` is created on the existing cluster. Isolation the EVM
doc wanted comes from: separate database (separate tables ⇒ separate
`parts_to_throw_insert`), a separate `ch-sink-evm` consumer (a jammed EVM
partition backs up *its* consumer lag, not Solana inserts), a per-user
`max_memory_usage` profile per sink user (`users.d/`), and a per-database
storage policy. If capacity does bind, the split unit is **a shard of the same
cluster** (`remote_servers` + `Distributed` only for the cross-chain
surfaces), not a second deployment.

### 10.2 Schemas

- `pulse.trades` → complete the mint-first re-key (`trades_v2`, ordered
  `(mint, slot, signature, event_index)`); it is the last time a sort key is
  chosen under pressure. Add `is_retracted UInt8` + `ver` and switch to
  `ReplacingMergeTree(ver)` semantics on `(mint, slot, signature,
  event_index)` so `Retract` is a tombstone, not a delete.
- `pulse_evm.trades` as designed (`(chain, token, block_number, tx_hash,
  log_index)`, `UInt128`, quote asset on the row, tombstones).
- `wt.*` gains `chain LowCardinality(String)` first in every sort key
  (`0050_wt_chain_sort_keys.sql` already started this).
- MV ladders per family: `candles_1s → 1m → 1h`, `trade_rollup_5m`,
  `mint_daily`, `trader_pnl_daily`; the EVM ladder is a template copy with
  `(chain, token, ts)` keys and `quote_asset` grouping. A parity test pins
  the two templates' shapes.
- New: `pulse_meta.event_offsets (topic, partition, offset, block, ts)` written
  by each sink per batch — the join between "what ClickHouse has" and "what
  the log has", used by coverage alerts and by replay tooling.

### 10.3 Ingestion

`ch-sink-{chain}` = the existing writer code (`persistence/clickhouse.rs`
batching, cold-horizon guard, `slot_expected` bookkeeping) moved behind a
consumer loop. Batch = up to 5 s / 50 k rows of contiguous offsets;
`insert_deduplication_token` per batch; commit offset after ack. Solana
ingest today is 380 rows/s (PROD); one sink instance handles 50 k rows/s
before it needs a second partition range. ClickHouse's native Kafka engine is
**not** used for the money-path tables (no control over dedup tokens, cold
horizon, or backpressure), but is a fine zero-code path for analytics
tables (FUTURE).

### 10.4 Partitioning, retention, tiering, replication

- `PARTITION BY (toYYYYMMDD(block_time))` per table stays; on `pulse_evm` add
  `chain` to the partition key so a per-chain `DROP PARTITION` is possible.
- Hot 60 d on Premium SSD (P20 today; P30 at ~3× current growth), cold to
  Blob with `prefer_not_to_merge`, the weekly dust sweep, and the
  `max_execution_time`/`max_concurrent_queries_for_user` profiles — unchanged.
- Retention: trades/transfers forever (cold); `candles_1s` 14 d; `holder_book`
  snapshots 90 d; `slot_*` ledgers 30 d; `event_offsets` 30 d.
- Replication: **none cross-region** for `pulse*`. Edge-region APIs that need
  history call the home region (p50 +80–150 ms) or, later, a per-region
  **read replica** of hot tables only (FUTURE, `ReplicatedMergeTree` with
  ClickHouse Keeper — only when an edge's history QPS justifies a 3-node
  Keeper). Backups: `clickhouse-backup` to Blob (existing runbook), plus the
  log's 7 d as the RPO for the hot window.

### 10.5 Not stored in ClickHouse

Sessions, subscriptions, per-client cursors, bot state, registry checkpoints,
money rows, images, raw provider frames (→ Blob spool), current-state cache
(→ Redis / state builder).

---

## 11. WebSocket Design

rev 5 is the design of record and is **kept whole**: indexer/state-builder-
owned board on a fenced `(epoch, tick)` clock; relays hold one encoded frame
and a ≤ 15 s ring; `/pulse` in a Web Worker; separate Session socket with
per-plane loss contracts; per-session conflating backlog; never a 7-day
registry on a relay. What this document adds is the **multi-chain and
multi-region shape**:

1. **Chain is a routing dimension, not a new socket.** `/pulse?chains=solana,
   robinhood` subscribes a session to N board groups; each group has its own
   `(epoch, tick)` clock and its own catch-up. Room ids become
   `{chain}:{address}`; conflation keys `BK_*` get a chain prefix (the
   "NOT in this change" list from commit `a4c63a36c`). One session, one
   backlog, N chains.
2. **Hot token.** Per-token compute is O(1) in viewers (room actor coalesces
   at 10 Hz max, one msgpack frame per tick); per-session cost is one
   refcounted byte slice per tick. 100 k sessions on one token = 100 k ×
   ~2 KB × 10 Hz = 2 GB/s of *identical* bytes — that is a NIC/egress
   problem, not a compute one. The relay tier is stateless, so the answer is
   pods behind the LB (each ~1 Gbps ⇒ ~16 pods) and, above that, an edge
   broadcast tier (Cloudflare Durable Objects / Workers) speaking the same
   tick/snapshot protocol (rev 5 §19 FUTURE). Also: `deflate` per session is
   already measured (`ws_pulse_deflate_total`); a hot room should switch to
   **shared** compression (compress once, `permessage-deflate` context
   takeover off) so the byte slice stays shared.
3. **Backpressure and slow clients** — unchanged from rev 5 §15–16: latest-
   wins per key for state planes, bounded reliable lane for user facts (4008
   kick), structural frames parked never dropped, cursor + ring, snapshot on
   gap. One slow client costs one cursor.
4. **Sequence numbers, dedupe, missed events** — the `(epoch, tick)` clock
   and per-room `seq`; a missing number always means loss; a client never
   reverts to an older version (per-card version, rev 5 P0-2).
5. **Multi-pod / multi-region.** Pods are independent replicas of one stream
   (no affinity, `topologySpreadConstraints`). An edge relay pod is
   *identical* to a home pod except its Redis is the edge's local Redis,
   filled by `relay-{region}` from `rt.*`; a client roaming FRA → US-East
   presents its cursor and gets a catch-up or snapshot exactly as when
   roaming between FRA pods.
6. **Subscription registry.** Stays per-pod, per-session, rebuilt by the
   client on reconnect (the FE reconnect contract). No shared subscription
   store — it is the thing that makes relays stateless.
7. **Admission** stays stateless JWT; per-user connection caps move to
   Cloudflare rules when they are needed (per-pod caps are meaningless
   behind CF anycast).

---

## 12. Bot Architecture

**Decoupled from WS entirely** — bots never touch Redis Pub/Sub for inputs
after Phase 2. The design:

```
evt.{chain}.market.v1 (64 partitions) + evt.{chain}.wallet.v1
        │  consumer group bot-shard-{n}, shard n owns partitions [n·64/N, (n+1)·64/N)
        ▼
st-botd (shard n)
   ├─ Interest index: token → {bot ids}, wallet → {bot ids}   (built from bots' configs + positions; today every bot sees every trade — the P0-3 fix)
   ├─ Per-bot actor: ordered inbox of its tokens' events; state = positions, watch entries, last_applied offset (local redb + PG for money)
   ├─ Classes: critical (own positions' tokens: exits, stop-loss) drains before bulk (discovery filters); a lagging bulk lane sheds to sampled evaluation and reports lag
   ├─ Execution: unchanged (SwapExecutor → Jupiter/direct venue → PG claim); EVM executor is a separate future concern
   └─ Outputs: bot.events.v1 (durable, key=user) + bots:events:{user} Pub/Sub twin (latency)
```

- **Sharding key = token partition**, so a bot with positions in several
  tokens lives on the shard that owns *its user*: bots are assigned to a
  shard by `crc32(user_id) % N` (the phase-3 `botcmd:{shard}` plan) and each
  shard subscribes to the partitions its bots need — at N ≤ 4 that is all
  64 partitions per shard, which is fine at today's 380 events/s and still
  fine at 10× (the deserialize cost is O(events), the evaluation cost is
  O(interested bots)). Partition-range ownership becomes the assignment rule
  only when a shard's *ingest* CPU dominates (trigger: > 40 % of a core
  spent in decode).
- **Fenced lease per shard** (R23, already built for single-shard) — two
  shards never own the same bot; `producer_epoch` on every event lets a shard
  refuse events from a stale adapter term.
- **Replay / crash:** on boot, each bot's actor resumes from its
  `last_applied` offset; events before it are skipped by `event_id`; a
  decision that would *execute* re-checks Postgres (existing claims), so a
  replayed `buy_signal` cannot double-buy.
- **Retract:** a `Retract` for an event the bot acted on raises a
  `position_review` (the trade landed on-chain regardless; the *signal* was
  wrong) — surfaced, never auto-reversed.
- **Isolation guarantee:** a bot shard that stalls accumulates consumer lag
  on *its group*. WS relays, the ClickHouse sink and the state builder are
  different groups on the same log and do not notice. Redis Pub/Sub is not
  in the path.
- **Latency:** adapter → log → shard is one broker hop (p99 < 10 ms on
  local NVMe). Today's `signals:trades` Pub/Sub hop is ~1 ms; the extra
  ~5 ms is invisible next to a 400 ms slot and a 1–2 s swap.

---

## 13. Multi-Region Architecture

**Principle: a chain has one home region; users have many edge regions.**

| Concern | Home region (per chain) | Edge region |
|---|---|---|
| Adapter (ingest) | yes — where the provider is closest (Solana: FRA, ~72 ms to leaders; EVM: where Alchemy's endpoint for that chain is, ASSUMPTION US-East for Robinhood/Base) | never |
| Log (Redpanda) | yes; the only writer of `evt.*` | a **mirror** of `rt.*` and `bot.events` (per-user) only; never `evt.*` (37–100 KB/s vs the firehose) |
| State builder | yes (leader + standby) | no — relays serve from ring + snapshot |
| ClickHouse | yes | none initially; hot-table read replica FUTURE |
| Postgres | one, global (Supabase) — money is strongly consistent, single writer | read via home |
| Redis | core (locks, idempotency, control stream, cache, Pub/Sub leaf) | **independent** local instance: cache + Pub/Sub leaf, filled by `relay-{region}` |
| st-ws-server | yes | yes (identical image) |
| st-api | RW | read-only mode: serves cache/CH-proxied reads; **every mutation proxies to home** (split-brain on `swap:idem` = double swaps; `redis-bus-and-edge-architecture` trap) |
| st-botd | yes (per shard) | never (execution proximity is to the leader/sequencer, not the user) |
| st-ai | yes | never |
| Cloudflare | geo-steering to the nearest edge; `ws-{region}.trenchers.ai`; REST base stays global with edge caching | |

**What crosses regions and how.** `relay-{region}` is a small Rust consumer
(the tee's successor: TLS, auth, **replay on reconnect** because it is a Kafka
consumer, zstd) that tails `rt.{chain}.board.v1`, `rt.{chain}.board.snap.v1`,
`rt.{chain}.rooms.v1` and `bot.events.v1` filtered to users with a session in
that edge (the WS pod registers interest in the edge Redis; the relay
subscribes to those keys), and republishes into the edge Redis. Redpanda-
native mirroring (MirrorMaker 2 / Redpanda Connect) is an acceptable
substitute; the custom relay wins on interest filtering.

**Consistency classes.** Strong: money (PG), locks, bot ownership. Eventual
(seconds): boards, rooms, caches at edges. Eventual (minutes): ClickHouse
history at edges. Never replicated: raw, `evt.*` beyond the home region.

**Discovery.** Static: FE build-time endpoint map per region, CF geo rules.
No service-discovery layer — there are four services.

**Region failover.** Edge dies: CF steers to another edge or home; clients
reconnect with cursors. Home dies (a chain's): that chain is *down* — boards
freeze STALE with the flag visible, bots halt (no double-execution risk), other
chains are unaffected. Recovery: standby adapter in a second region for the
chain (Solana: LaserStream region failover + a warm standby indexer via a
Kafka mirror rather than the tee — FUTURE) — a second **ingest** region is an
HA measure, not a scaling one.

---

## 14. Failure Model

| Failure | Detection | What keeps working | Recovery | Data lost? |
|---|---|---|---|---|
| **Adapter crash 30 min** | `HeliusStreamSilent`, lag alerts, `control.EpochChanged` absent | everything downstream serves last state (STALE flag); bots hold | standby takes the lease (≤ 10 s after Phase 4); Solana: LaserStream replay from the last committed slot (≤ 24 h); EVM: `eth_getLogs` walk from the watermark → **feeds the log**; consumers just see a burst | none within the provider's replay window; EVM: none if watermark discipline holds |
| **Broker unavailable** | producer `acks` timeouts, consumer lag flat | WS (Pub/Sub path) unaffected in-region; API reads unaffected | adapter buffers in RAM up to a byte budget then **spools to local disk** (a bounded on-disk queue, replaying in order when the broker returns); sinks/bots resume from offset | none unless the spool fills (alert at 50 %) |
| **Partition unavailable** (RF=3, a broker down) | ISR shrink | leader election in ms | automatic | none |
| **Network partition home↔edge** | relay lag, ring age | edge serves STALE (visible) | relay reconnects, reads `snap` compacted topic, then tails | none (edge holds no truth) |
| **ClickHouse down** | sink lag, `ch_flush_errors` | ingest, WS, bots, API cached reads | sink resumes from offset — **no loss** (today: loss) | none within 7 d |
| **Redis down (home)** | subscriptions drop | adapter ingest + log unaffected (after Phase 4); bots keep decisions but **halt execution** (no `swap:idem`) — correct | promote standby; relays STALE→snapshot; API cache refills | none |
| **Redis down (edge)** | relay publish errors | home unaffected | restart; relay re-fills from `snap` | none |
| **WS pod / fleet** | probes | other pods | client reconnect with cursor → catch-up or snapshot | none (contracts assume loss) |
| **Bot shard crash** | lease expiry, group lag | other shards, WS, CH | new instance takes the lease, replays from per-bot offsets, dedupes by event id, execution guarded by PG claims | none; missed *time* only |
| **Region gone (edge)** | CF health | home + other edges | geo re-steer | none |
| **Region gone (home of chain X)** | everything for X | other chains fully | chain X paused; standby ingest region if provisioned | X's events during outage recoverable from provider replay (Solana) / spool + heal (EVM) |
| **Provider fails** (Helius, Alchemy) | stream silent, 5xx | last state | region failover (proposal exists); second provider adapter instance with the same `chain` and a different `producer_epoch` — consumers dedupe by event id, so a **dual-provider** setup is a config choice, not a design change | provider-dependent |
| **Duplicate delivery** | — | — | dedupe by `event_id` everywhere (§16) | none |
| **Out of order** (across partitions only) | — | — | consumers never assume cross-partition order; per-token order is guaranteed | none |
| **Reorg** | Solana: slot ledger; EVM: `newHeads` hash mismatch | — | `Retract` events → CH tombstone, state builder un-applies (board corrects on next tick), bots raise `position_review` | none; corrected |

---

## 15. Backpressure Strategy

The scenario: adapter emits 10× what a consumer can take.

| Stage | Mechanism | Behaviour under 10× |
|---|---|---|
| Provider → adapter | cannot shed (permanent lag otherwise); bounded lanes + memory budget (`memory_budget.rs`) | provision for peak; **the adapter is the one component sized vertically**; alert on lane depth |
| Adapter → log | producer is async with a byte-bounded queue; on broker stall, RAM → disk spool | ingest never blocks on the broker |
| Log → consumers | **pull**. Lag is a number per group; nothing upstream slows down | ClickHouse sink: bigger batches (throughput rises with batch size); bots: critical lane first, bulk lane samples when lag > 2 s; state builder: it *is* the conflation point |
| State builder → real-time plane | **conflation**: board ticks ≤ 4 Hz of net diffs regardless of trade rate (PROD: tick bytes constant in trade rate); room frames coalesced per token at ≤ 10 Hz; trade→`price_update` downsample; `terminal_trade` tape bounded per room | client-facing rate is bounded by design; a 100× burst changes tick *size* (bounded by 180 cards / room row caps), not tick *count* |
| Relay → client | per-session latest-wins backlog, structural frames parked, reliable lane bounded (kick), ring + snapshot | one slow client costs itself |
| Home → edge | Kafka consumer (pull) + compacted snapshot topic | a slow WAN link produces lag, then a snapshot, never a firehose backlog |

**Where reduction happens: once, at the state builder.** Everything before it
is lossless and pull-based; everything after it is conflated and lossy by
contract. Priorities: structural > money facts > state > tape. Sampling is
allowed only in the bot bulk lane and the tape. Dropping is allowed only at
the relay's per-session caps.

---

## 16. Ordering & Delivery Semantics

| Path | Guarantee | Mechanism |
|---|---|---|
| Adapter → log | **at-least-once**, idempotent producer, per-partition order | Kafka idempotent producer (`enable.idempotence`), `acks=all` |
| Log → ClickHouse | **effectively-once** | contiguous batches + `insert_deduplication_token`; `ReplacingMergeTree` on the event key; retract = tombstone |
| Log → state builder | **effectively-once** | fold is idempotent per `event_id` (registry already replaces `Arc<TokenState>` per mint); checkpoint carries offsets |
| Log → bots (decisions) | **effectively-once** | per-bot `last_applied` + `event_id` dedupe |
| Bots → execution | **exactly-once per order** — the only place it is claimed, and it is Postgres, not the bus | atomic `UPDATE … WHERE status='pending'` claims, `swap:idem` (already built) |
| State builder → clients | **at-most-once with repair** | Pub/Sub; `(epoch, tick)` gaps ⇒ catch-up/snapshot |
| Bot outputs → notifications | **at-least-once, idempotent sink** | `bot.events.v1` + `event_id` unique index on the notification row |

**Event id.** `event_id = (chain, block_or_slot, tx_hash_or_signature,
index, sub_index)` — Solana `(slot, signature, instruction_index,
inner_index)`; EVM `(block_number, tx_hash, log_index, 0)`. Encoded as a
32-byte hash for dedupe sets, kept structured on the row. Producer epoch
rides alongside; a consumer that sees a lower epoch than its last
`EpochChanged` drops the event (stale leader) — the same fence the Pub/Sub
bridges use today, extended to the log.

**Ordering required, explicitly:** per `(chain, token)` — yes; per `(chain,
wallet)` — yes (own topic); per chain — no (slot markers suffice); global —
no.

---

## 17. Cost Model

**Measured drivers (PROD, Sept 2026):**

| Driver | Now | Notes |
|---|---|---|
| Helius | 211 M / 200 M credits this cycle (**over plan**), LaserStream 142 M (67 %), RPC 53 M, DAS 14 M; 13 TB/mo uncompressed stream (billed compressed ~3.2× less) | the single largest bill; every extra *subscription* duplicates it — which is why edges never get a feed and the tee/log mirror exists |
| Azure compute | ~$1.4 k/mo list (apparm 2×D4pls, botdf4, chpoole4 2×E4ps, dataarm8 D8ps, obsd4, staging 2 nodes) | |
| ClickHouse storage | P20 512 Gi ~$80/mo + Blob cold (op-priced; $250–680/mo in Jul before fixes, ~$5–30 after) | growth ~63 GB/mo |
| Egress | in-region ~free; intercontinental $0.05/GB | 13 MB/s/pod WAN would be $1.7 k/mo/region; the relay at ~40–100 KB/s is **$5–15/mo/region** |
| Redis | 2 GB on dataarm8 | drops ~1.3 GB after Phase 4 |

**Where duplication happens today:** firehose → indexer (13 TB/mo) → tee →
staging indexer (another full copy, in-region, free); registry → Redis
snapshot (1.4 GB/s of rewrites, in-region); every trade → 3–4 Pub/Sub
channels → every WS pod (each pod ~2 MB/s, 2 pods). With the log: +1 durable
copy on disk (~22 GB/day at today's rate, ~160 GB for 7 d — 1 TB PVC ≈
$150/mo Premium, or Standard SSD at ~$80/mo since the workload is
sequential), +1 mirror per edge of `rt.*` (~100 GB/mo).

**Marginal cost per new chain:** one adapter pod (D4ps ≈ $120/mo), one
provider plan, topics on the existing broker, a database on the existing
ClickHouse, `state-{chain}` pod (≈ $120/mo). ≈ $250/mo + provider. **Not** a
second Redis/ClickHouse/WS fleet.

**Marginal cost per edge region:** 1 small node (relay + Redis + 2 WS + 1
read-only API) ≈ $250–350/mo + $5–15 egress. **Not** a second feed ($472+).

**Broker:** 1 node now (fits on dataarm8's headroom; $0 incremental), 3 nodes
when bots depend on it (~$370/mo for 3×D4ps + disks).

**Biggest levers, in order:** (1) stop paying for two full LaserStream copies
per environment when staging can consume the log's *mirror* instead of the raw
tee (the staging indexer then re-derives from normalized events — but it loses
parser testing; keep the tee for parser CI only, on a schedule, not 24/7:
saves ~40 % of LaserStream credits); (2) per-user bot channels + board plane
flags (already merged): −88 % WS ingest; (3) the ClickHouse cold-tier
discipline already applied; (4) never mirror `evt.*` across regions.

---

## 18. Technology Selection

### 18.1 Decision matrix, tied to this workload

Workload facts the matrix is scored against: 300–1,000 ev/s today, bursts to
~5 k/s on launches (PROD 7-day peak 1,032/s hourly average; ASSUMPTION 5×
within the hour), target 10–100× per chain across N chains; ~400 B/event;
Rust services; ARM64 nodes; ClickHouse downstream; a < 10-person team;
multi-region as *mirroring*, not stretch.

| | Throughput | Latency | Durability | Replay | Fan-out (consumer isolation) | Ordering | Backpressure | Multi-region | Ops complexity | Rust client | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Kafka** | ≫ need | ~5 ms | disk, RF | offsets, days | consumer groups | per partition | pull | MM2 / cluster linking | **high** (JVM, KRaft, 3+ nodes, tuning; heavy on 4-core ARM pools) | rdkafka (mature) | right semantics, wrong weight for this team |
| **Redpanda** | ≫ need | ~2–5 ms | disk, RF | offsets, days | consumer groups | per partition | pull | Connect / MM2 (mirroring); tiered storage is Enterprise | **medium-low** (single C++ binary, arm64, 1→3 nodes, `rpk`) | rdkafka (same) | **SELECTED** for the event log |
| **Redis Streams** | fine at ≤ 10 k/s | < 1 ms | **RAM-bound; AOF off today**; replica only | XRANGE by id while in RAM — 7 d at 400 B × 1 k/s = **240 GB RAM**: impossible | consumer groups (PEL) | per stream | pull-ish | replica ships everything, no offset semantics per region | low | redis-rs (pubsub buffer trap bit us twice) | keep for `botcmd`; **rejected** as the log |
| **Redis Pub/Sub** | fine | < 1 ms | none | none | every subscriber gets everything | per channel | none (disconnect on overflow) | none | low | redis-rs | **kept** for the in-region real-time leaf only |
| **NATS JetStream** | ≫ need | ~1–3 ms | disk, R=3 | by sequence, days | pull consumers, durable | per stream/subject | pull | **leaf nodes + stream mirrors are the best-in-class story**, S2 on WAN | low (one Go binary) | async-nats **pre-1.0**, 65 k-msg unbounded-by-bytes subscription buffer (the exact OOM class we have hit) | strong runner-up; revisit if the client matures or if edge mirroring becomes the dominant concern |
| **Pulsar** | ≫ need | ~5–10 ms | BookKeeper | yes | subscriptions | per key | pull | geo-replication built in | **very high** (brokers + bookies + ZK) | pulsar-rs (thin) | rejected |
| **Direct service-to-service (gRPC tee)** | high | lowest | none | none | one link per consumer | per stream | per-link (drop) | manual | low | tonic | keep as the *parser-CI* firehose tee only |
| **Object storage as bus** (blob spool) | batch | seconds–minutes | best | yes | anyone | by file | n/a | trivially | low | — | **used** for the EVM raw spool and as the beyond-7-d replay source; not a bus |
| **ClickHouse as bus** | high | seconds | yes | SQL | anyone | no per-consumer cursor semantics; merges reorder | none | none | — | — | the archive, not the bus |

### 18.2 Why Redpanda specifically, for the event log

1. **Kafka semantics are exactly what the consumers need**: per-partition
   order, committed offsets per group, idempotent producers, days of disk
   retention, and dedupe tokens that map 1:1 onto `insert_deduplication_token`
   and the per-bot `last_applied` cursor. Nothing lighter gives replay by
   offset over days.
2. **Operational weight fits the cluster**: one arm64 binary, one node to
   start on existing headroom, `rpk` for everything; no JVM, no ZK/KRaft
   quorum until RF=3 is wanted.
3. **Client maturity in Rust**: `rdkafka` is the one streaming client in this
   ecosystem with years of production Rust use and *bounded* buffers by
   bytes (`queue.buffering.max.kbytes`), which is the failure class this team
   has paid for twice with redis-rs Pub/Sub.
4. **ClickHouse alignment**: native Kafka engine for analytics tables and a
   large tooling ecosystem for replay/inspection (`rpk`, `kcat`, Connect).
5. **Cross-region is mirroring, not stretch**, and the relay this design
   wants is interest-filtered anyway — a 200-line consumer/producer pair.

### 18.3 Why NOT Redpanda for the WebSocket plane

Every WS pod would become a consumer group member; each tick would take an
extra broker hop (+2–5 ms — acceptable) but more importantly the plane's
contract is *current state with loss and repair*, which Pub/Sub already
provides at 0.25 cores. Putting 100 k sessions' worth of relays on a log
buys durability nobody consumes and a partition-assignment problem nobody
wants. The `rt.*` topics exist only so **edge relays** have a durable,
replayable, snapshot-compacted source — that is the one place durability of
derived frames pays.

### 18.4 The rest

Redis 7 (kept; replica + promotion). ClickHouse 24.8 LTS (kept; Keeper only
when replication is wanted). Postgres/Supabase (kept). Protobuf via `prost`
for `ChainEvent`; msgpack stays on room frames (already binary); JSON stays on
the board plane (already sized, shared bytes). redb (embedded, pure Rust) for
state-builder and bot-shard checkpoints.

---

## 19. Alternatives Considered

**A. Redis-centric (status quo + flags + Redis Streams for bots).**
Flow: unchanged; `signals:trades` → a Redis Stream with a consumer group;
AOF on. Advantages: nothing new to run; the three flags fix the WS ingest
waste today. Disadvantages: replay is bounded by Redis RAM (minutes, not
days); AOF-on with a 1.4 GB snapshot hash rewritten every second is a
fsync disaster; Redis remains bus + disk + lock (the P0-2 coupling); no
cross-region story beyond "ship everything"; adding a chain adds channels
but no isolation for durable consumers. Scaling: fine to ~10×, then RAM-
bound. Failure: a Redis loss remains an ingest + bot + data event. Cost:
lowest. Migration: trivial. **Rejected** because it cannot satisfy
replayability or consumer isolation for money consumers, and it keeps the
single worst coupling in the system.

**B. Kafka/Redpanda for everything, including WS fan-out.**
Flow: adapters → Kafka; WS pods consume topics; Redis removed. Advantages:
one transport, one mental model. Disadvantages: WS relays become consumer-
group members with rebalances on every scale event; the board plane gains
durability it does not need and a hop it does not want; the locks,
idempotency keys and `botcmd` stream still need Redis (or a second system),
so Redis is not actually removed; per-user bot delivery becomes a
partition-routing problem. Scaling: fine. Failure: a broker incident becomes
a client-visible incident. Cost: higher (3 brokers from day one). Migration:
the most disruptive. **Rejected**: it violates principle 1 (events ≠ state).

**C. Regional event buses + chain-local storage + global aggregation.**
Flow: each region has its own log and ClickHouse; a global layer merges.
Advantages: total regional independence. Disadvantages: nothing today needs
region-local *durable* consumers — users need low-latency *reads*, and money
must be single-writer; a global aggregation layer for boards/search across
regions is a second product; cross-region ClickHouse for a 63 GB/mo dataset
is cost without demand. **Rejected as premature**; the chosen design's "home
region per chain + edges" is its degenerate case and can grow into C if a
chain ever needs multi-region *ingest* for latency.

**D. (Selected) Two-plane: durable normalized log at the chain's home region
+ state-owned real-time broadcast in-region + relayed edges.** §6–§13.

**E. D with NATS JetStream instead of Redpanda.** Same shape; leaf nodes make
edge mirroring almost configuration-only. Rejected *for now* on client
maturity (async-nats pre-1.0, unbounded-by-bytes buffers) and ClickHouse
ecosystem; re-evaluate at the Phase 5 decision point if edges become the
dominant operational concern.

**F. One indexer + one ClickHouse per chain (the proposal in the brief).**
Right about the indexer (adapter per chain — but it emits canonical events,
it does not own a private pipeline). Wrong about ClickHouse (§10.1) and
silent about everything between the two: with no shared log, each chain
re-implements sink/bot/WS feeding, and the FE integrates N pipelines.

---

## 20. Migration Plan (from the code as it is)

Every phase is independently shippable, flag-gated, and reversible. Parity
tooling that already exists is named where it is the gate.

**Phase 0 — Flip what is merged (days).**
`BOTS_PER_USER_CHANNELS=1` (st-botd, st-api) → `WS_BOT_PER_USER=1` (st-ws)
→ `WS_PULSE_PLANE=1`; apply the chain-namespaced channel constants (merged);
rename `REGION` → `BOT_SHARD` with a compatibility read. Gate: `ws_bus_
messages_total{channel="bots:events"}` → ~0 on WS pods. Kill `price:updates`
from st-api (714 msg/s of legacy) once `pulse:events` price deltas are
confirmed the FE's only source (CODE: `redis_bridge.rs:73` already says so).

**Phase 1 — The log exists, nobody depends on it (2–3 weeks).**
`st-events` crate (`ChainEvent` proto, `event_id`, partitioner reusing
`partition.rs`); Redpanda single node in `trenchers` ns on dataarm8;
`st-indexerd` dual-emits `evt.solana.market.v1` + `evt.solana.wallet.v1` at
the `SignalsEvent` site behind `EVT_LOG=1`; `st-adapter-evm` (the existing
crate) emits `evt.robinhood.market.v1` behind the same flag. Gate: a shadow
consumer counts events vs `pulse.trades` rows per slot (the existing
`final_parity` shape) at 100 % for 7 days; `event_offsets` table live.

**Phase 2 — Move the durable consumers (3–4 weeks).**
`ch-sink-solana` consumes the log → writes `pulse.*` into a shadow database
`pulse_shadow` for 3 days → parity (`consistency_parity.rs`) → cut the
direct writer over (`CH_WRITER=log`), keep the direct path as a flag for one
release. Bots: `st-botd` gains the log consumer with per-bot offsets behind
`BOT_INPUT=log`, paper-only first, then live; `signals:trades` stays
published until Phase 6. `bot.events.v1` durable + the notification writer
consumes it (closes the `OrderFilled` backstop gap). Retract path: sink
applies tombstones. Gate: zero `ch_flush_errors` during an induced 10-min
ClickHouse stop; bot restart replays with 0 duplicate executions (PG claim
metrics).

**Phase 3 — Second chain in production, chain-keyed platform (4–6 weeks).**
`ch-sink-evm` writes `pulse_evm.*` on the production cluster (retire the
testing `clickhouse-evm` StatefulSet as the prod pattern); `state-evm` (new,
small) consumes `evt.robinhood.market.v1`, publishes `board:robinhood` +
`robinhood:room:events` on the existing contracts; `evm-api` becomes
`st-serve` with `/{chain}/…` routes and Solana aliases; FE, `st-ws` room ids,
`BK_*` keys, `wt.*` sort keys become `(chain, address)` (P0-4). Gate:
Robinhood board visible in prod behind a per-user feature flag; Solana
unchanged (channel names byte-identical, `solana_channel_names_are_unchanged`
test).

**Phase 4 — Persistence off Redis, HA (2–3 weeks).**
State-builder checkpoints to a PVC (redb) + log offsets; boot = checkpoint +
replay; delete the 1 s `registry:snapshot` writer and the snapshot Lua fence
(keep the Pub/Sub fence); standby promotes in ≤ 10 s; Redpanda to 3 brokers
RF=3 (bots are now a money consumer of it); Redis warm standby + promotion
applied (`anand/redis-replica-setup`). Gate: kill Redis for 5 min in staging
→ ingest lag flat, boards STALE then converge, zero lost rows.

**Phase 5 — First edge region (2–3 weeks).**
`rt.{chain}.board(.snap)` topics; `relay-{region}` (the tee's successor, with
TLS/auth); US-East node with local Redis + 2 st-ws + read-only st-api; CF
geo-steer `ws-use.trenchers.ai`. Solana ingest **stays in Frankfurt**. Gate:
US client TTFB to first board < 150 ms; WAN egress < $20/mo; no mutation
executes outside home (proxy audit metric).

**Phase 6 — Remove legacy (1–2 weeks).**
Delete `signals:trades`, `grpc:new_tokens/pump_trades/raydium_pools`
subscriptions and the dead `SniperEngine` in st-api, `trenches:row_update:*`,
st-api's embedded `WsManager`, the direct ClickHouse writer flag, the
`registry:*` hashes. Move the staging tee to scheduled parser-CI runs and let
staging consume the log mirror (LaserStream credits −40 %).

**Not in scope of this plan, deliberately:** EVM trade execution
(`SwapExecutor` for EVM), the `trades_v2` re-key (its own runbook), the
Solana registry rewrite (never; it is the Solana adapter's state builder and
it works), cross-region ClickHouse replicas (trigger-gated FUTURE).

---

## 21. Final Recommendation

Build **architecture D**: a per-chain **adapter** that emits one canonical
`ChainEvent`; a **Redpanda** log at the chain's home region carrying
normalized events on `(chain, token)` partitions with days of retention and
independent consumer groups for ClickHouse, bots, state and notifications;
**one ClickHouse cluster per region with a database family per VM type**;
the **rev 5 real-time plane unchanged** on Redis Pub/Sub in-region, relayed
to edge regions as compacted snapshots + ticks at tens of KB/s; **Redis
demoted** from the indexer's disk to cache/locks/leaf; **bots decoupled** from
WebSockets and from each other by consumer group and shard lease. Start by
flipping the three merged flags this week, land the log with zero consumers
next, and migrate consumers one parity gate at a time. Kafka/Redpanda is the
answer to the durability and replay question; it was never the answer to the
fan-out question, and the design keeps those two questions apart.

---

## Appendix A — Production measurements used (2026-09-10 16:30 UTC)

| Metric | Value |
|---|---|
| `st_indexer_ingest_handler_updates_total` rate | 658/s now; 295–1,032/s hourly over 7 d |
| `st_indexer_ch_rows_total` rate | trades 290/s, transfers 88/s, trades_unpriced 9/s, others < 4/s |
| Redis | 24,009 cmd/s; 5.9 MB/s out; 91 clients; 148,075 keys; 1.41 GB used; 0.25 cores |
| WS pod bus ingest (`ws_bus_messages_total`) | pulse:events 905/s, price:updates 714/s, room:events 566/s, bots:events:* 501/s, grpc:wallet:* 174/s, board:pulse 19/s |
| WS | 2 pods, 12 pulse sessions, 0.18–0.24 cores, 1.3–2.1 MB/s in, 1.6 MB/s out |
| st-botd | 1 pod, 5.4 cores (F4als_v6 node at 66 %), 45 MB/s tx (RPC) |
| st-indexerd | 4.2 cores, 9.5 MB/s tx, 8.1 MB/s rx |
| ClickHouse | 2.5 cores |
| Helius cycle 08-15→09-14 | 211.4 M / 200 M credits (105.7 %); LaserStream 142.3 M; RPC 53.5 M; DAS 14.3 M; stream 13.0 TB uncompressed |
| Nodes (list-price est.) | apparm 2×$108, botdf4 $213, chpoole4 2×$161, dataarm8 $245, obsd4 $123, stagingarm $123, stgdata $161 |

## Appendix B — Code locations that anchor each claim

`crates/st-indexer/src/laser.rs` (commitment `:717`, venue filter `:740`);
`fanout/{redis_bridge,signals_bridge,room_bridge,wallet_index}.rs`;
`board_publisher.rs` + `st-common/src/board_contract.rs`;
`persistence/{clickhouse,snapshot}.rs`; `leader.rs`; `runtime.rs`;
`partition.rs` (inert 64-partition math); `tee/`; `http_server.rs`;
`crates/st-ws-server/src/{redis_bridge,pulse_route}.rs`;
`crates/st-botd/src/events.rs`; `crates/st-sniper/src/bot_engine.rs:4767`;
`crates/st-common/src/{redis_keys,bot_channels}.rs` (chain namespacing,
seams); `crates/st-indexerd-evm/src/{transport,writer,read,http_server}.rs` +
`bin/evm_api.rs`; `migrations/clickhouse/{0001,0028,0040,0050,0051,0052}*.sql`;
`k8s/testing/evm/evm-lane.yaml`; `crates/st-api/src/wallet_ledger/ch.rs`.
