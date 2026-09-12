# Scaling and capacity model

*Measured baseline: production Frankfurt cluster and testing tenant `ft-1`, 2026-09-12 (Prometheus 10-minute rates, ClickHouse `system.parts`, Redis `INFO`). Every number below is either **MEASURED** (with where it came from), **PUBLISHED** (with a source in `research/`), or **DERIVED** (an equation applied to measured/published inputs). Nothing is a round-number guess unless labelled **ASSUMPTION**.*

The purpose of this document is not to predict production numbers for 2028. It is to expose which component saturates first, at which multiplier, so the architecture in `target-architecture.md` can name its scaling unit per component and the migration plan can gate work on measurable triggers instead of intuition.

---

## 1. What we measured (the baseline)

### 1.1 Solana lane, production (the "elephant chain")

| Quantity | Value | Source |
|---|---|---|
| Decoded updates into the registry | **574 /s** (10-min avg), **1,279 /s** (7-day 1-min peak) | `st_indexer_ingest_handler_updates_total` |
| Trades written to ClickHouse | **510 rows/s** avg, **4,490 rows/s** 1-min peak (7 d) | `st_indexer_ch_rows_total{table="trades"}` |
| Other ClickHouse rows | holder_state 386/s, transfers 132/s, trades_unpriced 30/s, everything else < 10/s | same metric by `table` |
| Trades per day | **19–20 M** (19.58 M, 18.97 M, 19.34 M on 09-09/10/11) | `pulse.trades` on ft-1 (full tee) |
| Distinct mints traded per day | **57–62 k** | same |
| Busiest single mint | 92 trades/s peak minute; 0.68 % of daily trades | prior analysis, `pulse.trades` 7 d |
| Ingest lag (block time → applied) | **p50 1.55 s, p99 2.48 s** | `st_indexer_ingest_lag_ms` |
| Raw provider stream | **504 GB/day uncompressed** (~5.8 MB/s), ~150 GB/day on the wire (3.2× zstd) | Helius billing + `dataTransfer` audit (2026-08-31) |
| Registry (cards in RAM) | **600 k** cards prod, 783 k staging; ~7.5 KB/card | `st_indexer_card_count`; ft-extras.yaml sizing note |
| Indexer process | **1.68 cores, 9.4 GB RSS** | container metrics |
| Board plane out of the indexer | **67 KB/s** | `st_indexer_board_tick_bytes_total` |

### 1.2 ClickHouse, production and ft-1

| Quantity | Value | Source |
|---|---|---|
| `pulse.trades` compressed bytes/row | **166 B** (296 B uncompressed, 1.8×) | ft-1 `system.parts` |
| `pulse.candles_1s` bytes/row | 64 B compressed; ~0.31 candle rows per trade | ft-1 (29.1 M candles / 92.6 M trades) |
| `pulse.candles_1m` | 71 B compressed; 0.037 rows/trade | ft-1 |
| Production `pulse.trades` size | 1.38 B rows / 219 GiB (≈ 170 B/row) | prior doc §11.2 (2026-09-11) |
| Production ClickHouse node | E4ps_v6 (4 vCPU / 32 GB), **1.58 cores, 19.8 GB RSS** (mostly page cache), P20 disk | container metrics; `architect/clickhouse.md` |
| Storage growth, trades only | ≈ 20 M × 166 B = **3.3 GB/day** | DERIVED |
| Storage growth, all Solana tables | ≈ **4.5–5 GB/day** hot (trades + candles + holders + unpriced) | DERIVED from ft-1 ratios |
| Tiering | SSD hot 30 d → Azure Blob cold, immutable parts | `k8s/frankfurt/data/clickhouse.yaml` |

### 1.3 Robinhood Chain lane, ft-1 (a "small L2" chain)

| Quantity | Value | Source |
|---|---|---|
| Blocks/s | **~9.9–10.2** (Arbitrum Orbit, ~100 ms blocks) | `evm-lane.yaml` measured note; watermark advance |
| DEX trades per day (deduped by `tx_hash, log_index`) | **0.92 M, 0.91 M, 1.07 M** (09-09/10/11) ≈ **11–12 /s** | `pulse_evm.trades` by `block_time` |
| Active tokens / traders per day | 17–19 k tokens, 33–36 k traders | same |
| `pulse_evm.trades` bytes/row | **112 B** compressed (334 B uncompressed, 3×) | ft-1 `system.parts` |
| Storage growth | ≈ 1 M × 112 B = **0.11 GB/day** trades; ~0.2 GB/day with holders/candles | DERIVED |
| Board query (`/robinhood/pulse`) | reads **~7.1 M rows in 9.9 s** against a 10 s cap (7-day window × ~1 M trades/day, `FINAL`, four joins) | ft-1 `system.query_log` 2026-09-12 |
| Indexer process | 93 mCPU, 267 MB | `kubectl top` |
| Provider calls | `eth_getLogs` walk every 2 s + WSS `logs`/`newHeads` + `eth_getBlockByNumber` ×8 in flight + rate refresh every 30 s | `research/code-trace-evm-lane.md` §1 |

### 1.4 Fan-out and serving, production

| Quantity | Value | Source |
|---|---|---|
| Redis | **25.8 k cmd/s, 5.57 MB/s out, 1.50 GB used, 0.13 cores** | redis-exporter |
| ft-1 Redis (one tenant, full tee) | 1,939 ops/s, 849 MB (registry:snapshot hash 541,799 fields), 59 clients, 22 pub/sub channels | `INFO`, `--bigkeys` |
| WebSocket sessions | **34 now, 47 peak (7 d)** | `ws_active_connections` |
| WS egress | **4.0 MB/s** across 2 pods | `ws_egress_bytes_total` |
| st-api | 2 pods, ~0.13 cores each, 0.4–0.6 GB | container metrics |
| st-ws-server | 2 pods, ~0.1 cores each, ~0.1 GB | container metrics |
| Indexer terminal HTTP | 1.8 req/s | `st_indexer_terminal_http_requests_total` |
| st-botd | 2.65 cores, 1.7 GB (458 bot tasks; 407 paper) | container metrics; prior doc §4.5 |

The striking fact in this table: **at 34 concurrent users, WS egress is already 4 MB/s (~118 KB/s per session)**. Egress, not compute, is the serving-side cost driver, and it is linear in sessions.

---

## 2. The equations

Per chain `c`:

```
blocks_per_s(c)            = 1 / block_time(c)
decoded_events_per_s(c)    = blocks_per_s(c) × tx_per_block(c) × decode_ratio(c)
                             where decode_ratio = share of tx that touch a tracked venue,
                             × events per matching tx (a swap is 1; a launch 1–3)
canonical_bytes_per_s(c)   = decoded_events_per_s(c) × B_event         (B_event ≈ 250–350 B)
raw_ingest_bytes_per_s(c)  = firehose ? bytes_per_block(c) × blocks_per_s(c) : filtered log bytes
ch_rows_per_s(c)           = decoded_events_per_s(c) × (1 + derived_factor)   (derived ≈ 0.35 for candles+holders)
ch_hot_bytes_per_day(c)    = ch_rows_per_s(c) × 86400 × B_row_compressed(c)   (166 B Solana, 112 B EVM)
ch_hot_bytes_total(c)      = ch_hot_bytes_per_day(c) × hot_days                (30 today)
cold_bytes_per_year(c)     = ch_hot_bytes_per_day(c) × 365 × cold_ratio        (immutable parts, ~1.0)

state_cards(c)             = tokens_alive(c) (600 k Solana; 96 k Robinhood after 5 days)
state_ram(c)               = state_cards(c) × 7.5 KB

bus_out_bytes_per_s        = Σ_channels msg_rate × msg_bytes × subscribers   (subscribers = pods, not users)
ws_egress_bytes_per_s      = sessions × bytes_per_session_per_s              (118 KB/s raw today; 7–18 KB/s with the rev-5 cadence+compression targets)
api_query_load             = users × req_per_user_per_s × bytes_scanned_per_req
```

Two things fall out immediately:

1. **Ingest cost scales with chains; serving cost scales with users.** They are independent axes, and the architecture must let them scale independently. A chain that adds 12 events/s (Robinhood) is noise to ingest; a token that adds 10 k viewers is not.
2. **Bus and ClickHouse cost scale with `Σ decoded_events`, not with raw chain throughput**, provided the adapter filters at the decoder. The Solana firehose is 504 GB/day but the canonical event stream it produces is ~0.15–0.2 MB/s. A per-chain adapter must never ship raw frames downstream.

---

## 3. Chain classes

Chains are not equal. For planning, three classes (PUBLISHED throughput figures are in `research/external-research.md`; the per-class DEX event rates are ASSUMPTIONS anchored on the two we measured):

| Class | Examples | Block time | DEX events/s (decoded) | Canonical bytes/s | CH hot GB/day | Tokens alive |
|---|---|---|---|---|---|---|
| **A: elephant** | Solana | 400 ms | 500 avg / 1,300 peak (**MEASURED**) | 0.15–0.4 MB/s | 4.5–5 | 600 k |
| **B: busy EVM** | Base, BNB, HyperEVM | 0.25–2 s | 50–200 (**ASSUMPTION**; Goldsky publishes ~1.74 M *all* events/day for Base ≈ 20/s, DEX-only is a fraction; peak launchpad bursts higher) | 15–60 KB/s | 0.5–2 | 50–200 k |
| **C: small L2 / app-chain** | Robinhood Chain, Orbit/OP-stack chains | 0.1–2 s | 5–20 (**MEASURED** 11–12 on Robinhood) | 2–6 KB/s | 0.1–0.3 | 10–100 k |

A second Solana-class chain does not exist today; the model treats a 25-chain platform as 1 A + ~6 B + ~18 C. If a second elephant appears (e.g. full Ethereum L1 DEX coverage), it is its own line item, not a multiplier.

---

## 4. Scenarios

Derived with the equations in §2 and the class table in §3. "Ingest" = decoded canonical events; "sink" = ClickHouse rows including derived; "hot store" = 30-day SSD tier; "state" = cards in RAM across state builders. User-side numbers are held constant per scenario row (they scale on the other axis, §5).

| Scenario | Chains | Ingest events/s (avg / peak) | Canonical bus MB/s | Sink rows/s | Hot store (30 d) | Cold/yr | State RAM | Adapter cores | Sink+CH cores |
|---|---|---|---|---|---|---|---|---|---|
| **1 — today** | Solana | 574 / 1,279 | 0.2 / 0.45 | ~700 / 4,500 | ~150 GB | ~1.7 TB | 4.5 GB | 1.7 (MEASURED) | 1.6 CH (MEASURED) |
| **1b — today + Robinhood** | Solana + Robinhood | 586 / 1,300 | 0.2 | ~715 | ~156 GB | ~1.75 TB | 5.2 GB | 1.8 | 1.8 (2 CH pods today) |
| **2 — 5 chains** | 1 A + 2 B + 2 C | ~900 / 2,000 | 0.3 / 0.7 | ~1,200 | ~240 GB | ~2.8 TB | 8 GB | ~3 | ~3 |
| **3 — 12 chains** | 1 A + 4 B + 7 C | ~1,300 / 3,000 | 0.45 / 1.0 | ~1,750 | ~360 GB | ~4.2 TB | 12 GB | ~5 | ~4–5 |
| **4 — 25 chains** | 1 A + 6 B + 18 C | ~1,800 / 4,500 | 0.6 / 1.5 | ~2,400 | ~500 GB | ~5.8 TB | 18 GB | ~7 | ~6–8 |
| **4× — 25 chains, all 10× busier** | same | ~18 k / 45 k | 6 / 15 | ~24 k | ~5 TB | ~58 TB | 60 GB+ | ~40 | ~30 |

Reading the table honestly:

- **Ingest and storage stay small far longer than intuition says.** 25 chains at today's per-chain rates is ~2 k events/s and ~2.4 k ClickHouse rows/s. ClickHouse's own tick-data benchmark ingests one month of 5 pairs (191 GiB raw) in 90 s; CryptoHouse sustains 6 k rows/s live and 500 k rows/s backfill on Cloud (PUBLISHED). A single well-sized ClickHouse node absorbs scenario 4 on the write side; it is scenario 4× (a 10× busier market across all chains) that forces a second shard/cluster. The write path is not the first bottleneck.
- **What does grow linearly with chains is *process count* and *operational surface*:** adapters, sinks, state builders, RPC providers, Keeper ensembles if one cluster per chain, secrets, dashboards. That is what the control plane (`multi-chain-architecture.md`) has to make cheap.
- **State RAM is the sleeper.** 600 k cards × 7.5 KB is 4.5 GB for one chain; the registry snapshot of that is the 1.5 GB Redis hash. At 25 chains the *sum* is fine, but only if each chain's state builder is its own process — a single registry holding 2.4 M cards across chains is the shape that fails (§7.1).

---

## 5. The user axis

Serving load is independent of chain count. From the rev-5 measurements (`architect/realtime-ws-architecture.md`) and today's egress:

| Concurrent sessions | WS pods (memory-bound, 0.49 MiB/session) | Origin egress @ today's 118 KB/s per session | @ rev-5 target 7–18 KB/s | Azure internet egress ($0.05–0.087/GB) at target | What breaks first |
|---|---|---|---|---|---|
| 34 (today) | 2 | 4 MB/s (MEASURED) | — | ~$500–900/mo at today's rate | nothing |
| 1,000 | 2–3 | 118 MB/s | 7–18 MB/s | $1–4 k/mo | egress cost if cadence/compression are not done |
| 10,000 | 4–6 | 1.2 GB/s (not viable) | 70–180 MB/s | $9–40 k/mo | egress; `/ws` fan-out CPU without a per-key index |
| 100,000 | 40 | — | 0.7–1.8 GB/s | $90–400 k/mo | egress from the origin is not viable; needs CDN/edge fan-out |

Consequences for the architecture:

- The **per-session egress today (118 KB/s) is 7–17× the rev-5 design target.** Before any region is added, the cheapest capacity work in the whole platform is making per-session bytes match the design (cadence, shared deflate, board diffs). That is a serving-plane fix, unrelated to chains.
- Multiplying regions does not reduce origin egress; it moves it. **Only a CDN/edge fan-out that sends one stream per board group / hot room to a shard changes the slope** (origin egress O(shards) instead of O(sessions)). `multi-region-architecture.md` gates edge regions on this.
- Query load (`api_query_load`) is dominated by terminal reads (candles, tape, holders) which the indexer serves from RAM rings and 30-day ClickHouse tables. It scales with users, not chains, and is cache-friendly (a hot token's candles are the same bytes for every viewer). Read replicas per region are the scaling unit; the write path is never in that loop.

---

## 6. Where each component saturates (the scaling unit per component)

| Component | Saturates on | First visible symptom | Scaling unit | Headroom today |
|---|---|---|---|---|
| **Chain adapter (Solana)** | decode CPU per lane; socket blocking when a lane is full | `st_indexer_ingest_queue_saturated_total` > 0; lag p99 rising | one adapter **per chain**; lanes by `(slot, token)` inside it; never more than one writer per chain | ~20× (max lane depth 192 / 4,096 in 7 d) |
| **Chain adapter (EVM)** | RPC calls per walk (`eth_getLogs` ranges, header fetches) and provider rate limits | walk lag (`behind=` rising), `RangeTooLarge` bisections | one adapter per chain; range size and header concurrency are config | Robinhood at 12 ev/s uses 93 mCPU; a class-B chain is ~10–20× |
| **Durable log** | disk (retention × bytes/s), partition count per broker | produce p99, under-replicated partitions | brokers (3 → 6), partitions per topic (fixed at creation) | 0.6 MB/s × 7 d = 360 GB at 25 chains: one small 3-node cluster |
| **State builder** | cards × per-trade work; `O(holders)` scans on hot tokens; RAM | apply lag p99 > 1 s; RSS > 70 % of node | **one process per chain** (never one for all chains); shard by partition range only for a chain > ~3 M cards | 600 k cards, 1.7 cores, 9.4 GB: one chain per D4/D8 node |
| **ClickHouse (write)** | merge CPU, parts count, disk | `parts > 50 % of parts_to_throw_insert`, insert p99 > 2 s, disk > 70 % | vertical first (E8 → E16); then **cluster per chain group** (chain = shard key, no Distributed table) | 1.6 cores of 4; write rate 2.4 k rows/s at scenario 4 is well inside one node |
| **ClickHouse (read)** | query concurrency × bytes scanned; `FINAL` over unbounded dimension tables | `max_execution_time` hits (Robinhood board today), memory-cap kills | **replica** (read/write split by router), then read replicas per region | Robinhood board already at the 10 s cap on a 6 GB-capped test pod |
| **Redis (pub/sub)** | O(N subscribers) per publish; single-threaded command loop; client output buffers | `client-output-buffer-limit` disconnects, `ws_redis_sub_reconnects_total`, CPU > 50 % of one core | **one Redis per region and per plane** (never a cross-region replica); shard channels by chain when > 100 k msg/s | 0.13 cores, 25.8 k cmd/s, 6 pod subscribers: 10× before pain |
| **Redis (snapshot)** | memory (1.5 GB for one chain's registry) | `maxmemory` evictions, snapshot flush failures | remove the responsibility (checkpoint on PVC), not scale Redis | at 25 chains this is 20+ GB of Redis for no reason |
| **WS relays** | sessions per pod (memory), fan-out CPU (O(events × sessions) without an index), **egress** | fan-out CPU > 30 % of pod; egress bill | pods, then per-key index, then CDN/edge shards | 47 peak sessions; index needed > 300 sessions/pod |
| **st-api** | CPU per request; Postgres pool for money paths | p95 latency, pool timeouts | pods (HPA), read replicas per region for read routes | 0.13 cores/pod |
| **Postgres (Supabase)** | money-path writes, intents, notifications | pool saturation | single global writer; not a data-plane component | out of scope here |
| **RPC providers** | credits (Helius 106 % of plan this cycle), rate limits (Alchemy CU) | plan > 90 % by day 20; 429s | one subscription per chain per home region; a second provider per chain for failover, never per region | Helius at plan limit today |

---

## 7. Where it breaks first — by multiplier

### 7.1 Growth in chains (users constant)

| Multiplier | First break | Second | Third |
|---|---|---|---|
| **+1 chain (Robinhood, now)** | Nothing on capacity. The break is *organisational*: a second full stack (own CH, own API, own FE base URL) with hand-baked venue/quote constants. | Board query at the 10 s cap on the test pod: unbounded `tokens`/`holders` joins, `FINAL` over 7 days. | No metrics on the lane; nobody can see the first two. |
| **5 chains** | Operator surface: 5 adapters, 5 provider contracts, 5 sets of secrets, 5 dashboards. If each chain repeats the ft-1 pattern (own ClickHouse + own API + own Redis channel namespace) that is 5 ClickHouse StatefulSets and 15 pods of overhead. | A single registry process holding all chains' cards (if the Solana registry is "extended" rather than instantiated per chain): RAM and tick time. | ClickHouse `system.parts` count: 5 databases × daily partitions × tables. |
| **12 chains** | ClickHouse operational load if cluster-per-chain (12 Keeper ensembles = 36 Keeper pods) **or** merge CPU on a single node if every chain shares one node with daily partitions (parts count). Resolution: chain groups + monthly partitions. | Redis pub/sub channel count × relay subscriptions: each relay pod subscribes to every chain's channels; ingest per pod = Σ chains. Needs per-chain subscription (relays subscribe only to chains they serve). | Provider spend: 12 provider contracts; the second-provider-per-chain policy doubles it. |
| **25 chains** | Adapter deployments as a fleet: config drift, image versions, chain-specific decoder releases. Needs the chain registry + templated deployment (control plane). | State RAM sum (18 GB) and CPU (7 cores) — spread over nodes by placement rules, one builder per chain; fine if per-process, impossible if one process. | Cold storage cost is dominated by blob *operations* (merges/moves), not bytes — the July 2026 cold-tier cost lesson applies ×25. |
| **25 chains × 10× busier** | ClickHouse write path (24 k rows/s, 5 TB hot): second cluster for the elephant chains. | Bus: 6 MB/s and 15 MB/s peaks — still one 3-broker cluster, but partitions per topic must have been sized for it at creation. | Adapter decode CPU: 40 cores across the fleet; lanes per chain must be configurable. |

### 7.2 Growth in users (chains constant)

| Multiplier | First break | Second | Third |
|---|---|---|---|
| 30× (1 k sessions) | Egress bill if per-session bytes stay at 118 KB/s | — | — |
| 300× (10 k) | `/ws` fan-out CPU without the per-key subscriber index; egress even at target bytes | Redis pub/sub → relay bytes if relays subscribe to everything (28× waste measured 2026-08-31) | Terminal read QPS on the indexer's HTTP: needs read replicas / cache |
| 3,000× (100 k) | Origin egress not viable: CDN/edge fan-out required | Regional read replicas for history | Per-region Redis + relays (edge kit) |

**The order of user-side work is therefore: bytes per session → per-key index → CDN/edge shards → regions.** A second region before the first three is the most expensive way to make egress worse.

### 7.3 The one place both axes meet: hot tokens

A hot token is *subscriber skew* (many viewers of one key), not *event skew* (92 trades/s on one mint is 0.68 % of trades). Per-key work in the state builder must be O(1) per trade (fixed time buckets, incremental holder-class counters) so one hot key costs one owner task, and fan-out for that key must be one encode per frame with per-key cadence. Neither depends on chain count.

---

## 8. Cost shape (Azure list, INFERRED where noted)

| Line | Today | Scenario 2 (5 chains) | Scenario 4 (25 chains) | Notes |
|---|---|---|---|---|
| Ingest nodes (adapters + state builders) | dataarm8 D8 (~$250) + ft1evm D4 ($123) | 2–3 × D4/D8 (~$500) | 6–8 × D4/D8 (~$1,200–1,800) | one builder per chain, packed by class |
| Durable log | 0 | 3 × D4 + premium disks (~$600–800, INFERRED) | same cluster, +disks | flat with chains until 4× |
| ClickHouse | E4ps_v6 + P20 (~$250 + $80) + test EVM CH | 1 × E8 + Keeper ×3 small (~$700) | 2 clusters (elephant + rest), 2 × Keeper (~$1,500) | replicas double it when read HA is needed |
| Object cold tier | ~$5–30/mo (post-July fix) | ~$50 | ~$200 (op-dominated) | Parquet + DROP PARTITION for multi-year |
| RPC providers | Helius ~plan limit; Alchemy free/low tier | +2–4 contracts ($200–450 each, INFERRED) | +25 contracts | the real linear cost of chains |
| Serving (api + ws + redis) | apparm ×2 (~$250) | same | same | scales with users, not chains |
| Egress | ~$500–900 at 34 sessions | scales with sessions | scales with sessions | see §5 |

The line that is linear in chains and cannot be engineered away is **provider contracts**. Everything else is sub-linear once the platform has a per-chain adapter, a shared bus, chain-grouped ClickHouse, and one state builder per chain.

---

## 9. Triggers (what to alert on, so "scale when necessary" is a policy)

Reproduced from and aligned with `migration-plan.md`; each is a rule, sustained 1 h unless stated.

| Action | Trigger |
|---|---|
| Split ClickHouse into elephant + rest clusters | merge CPU > 60 % for 6 h, or parts > 50 % of `parts_to_throw_insert`, or insert p99 > 2 s, or disk > 70 % |
| Add a ClickHouse replica (read/write split) | read-path `max_execution_time` hits > 0.1 % of queries, or memory-cap kills on the write path caused by reads |
| Add brokers / disk to the log | disk > 60 % at 7 d retention, or produce p99 > 20 ms |
| Shard a state builder (by partition range) | apply lag p99 > 1 s, or cards > 3 M, or RSS > 70 % of node |
| Per-chain relay subscriptions | relay ingest bytes > 5× relay egress bytes |
| Per-key subscriber index on `/ws` | > 300 sessions on any pod, or fan-out CPU > 30 % of a pod |
| CDN/edge fan-out shards | client egress > 50 MB/s sustained, or a single room > 10 k viewers |
| Edge region | CDN shards deployed **and** non-EU p75 time-to-first-board > 300 ms |
| Second provider for a chain | any provider outage > 10 min, or plan > 90 % by day 20 twice |
| Second ingest region for a chain | a provider/region outage > 15 min recurs after provider failover exists |

---

## 10. What this model does not cover

- Bot engine CPU (scales with bots × interested events; the interest index is the fix and is outside the data platform).
- Postgres (money ledger; single global writer by design).
- AI service load (proportional to chat, not to chains).
- Backfill throughput for deep history (a batch job; sized when a chain needs > 30 days of history at onboarding — see `ingestion-architecture.md` §backfill).
