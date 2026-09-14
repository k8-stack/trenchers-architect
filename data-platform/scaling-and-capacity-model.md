# Scaling and capacity model (rev 2)

*Rev 2, 2026-09-14, updated after the independent review (`architecture-review.md` §2). This model does not predict production traffic. It shows **which component saturates first, at what multiplier, and what gets multiplied** as chains, data and users grow. Every step in `migration-plan.md` is then gated by a trigger (ADR-012).*

**Labels:**
- **MEASURED**: `research/live-measurements-2026-09-14.md` (D), measured 2026-09-14 08:29–08:42 UTC.
- **PUBLISHED**: a primary source, cited via E or F.
- **DERIVED**: arithmetic is shown.
- **ASSUMPTION**: stated explicitly, and to be replaced by measurement.
- **TO MEASURE**: unknown today; the query or command to run is given.

**Prices:** Azure list prices for Germany West Central (F §2.4, §5.6, §7). Event Hubs Standard/Premium quotas come from the Azure quotas page (F §2.4; independent review C16). E-series VM prices were not verified by F and are marked ASSUMPTION.

**Changes after review:**
- Postgres is in scope (§1.6, §4.4, T18).
- Class-A canonical events corrected from 880/s to ~600/s (§3).
- Broker object quotas modelled with the reduced partition plan (§4.2).
- State RAM model rebuilt around heap per card (§2).
- Cross-region `rt` bytes corrected to 0.4–1.2 MB/s per class-A chain (§4.2).
- `redis-coord` removed.
- "CDN broadcast shards" demoted to a research item.
- New triggers T19–T20.

---

## 1. Measured baseline

### 1.1 Solana lane, production (class A, "elephant")

| Quantity | Value | Label / source |
|---|---|---|
| Decoded updates into the fold | 491/s (10 min), **595/s (24 h)**, **1,279/s** (7 d 1-min peak) | MEASURED `st_indexer_ingest_handler_updates_total` (D §6.2) |
| Trade rows to ClickHouse | 404/s (10 min), **469/s (24 h)**, 477/s (7 d), **4,490/s** (7 d 1-min peak) | MEASURED `st_indexer_ch_rows_total{table="trades"}` |
| All base rows to ClickHouse (all tables) | **879 rows/s** (10 min), of which `holder_state` ≈ **729 rows/s** (24 h insert rate, D §6.3) is a derived-state rewrite the target removes | MEASURED |
| Rows written including MV targets | 145 M/day (1,678/s), ~474 k inserts/day (5.5/s) | MEASURED `system.query_log` (D §6.3) |
| Bytes into ClickHouse | **~23 GiB/day uncompressed ≈ 275 KB/s** | MEASURED |
| `pulse.trades` per day | 19.4–21.4 M rows (09-09 … 09-13), **~3.1 GiB/day compressed** (168–171 B/row) | MEASURED |
| All local ClickHouse tables | **~4.5 GiB/day compressed**; 139 GiB local (40 d of trades), 158 GiB on Blob | MEASURED/DERIVED (D §6.3, implication 9) |
| Cards in the registry | **857,558** (+43 % vs 600 k on 09-12) | MEASURED `st_indexer_card_count` |
| Indexer process | 1.77 cores now, 2.2–2.7 cores 7 d peak; **12.4–14.1 GB** | MEASURED |
| Process memory ÷ cards | 14.1 GB ÷ 857,558 = **~16.4 KB/card**. This is an **upper bound**: it includes allocator retention, caches and holder ledgers, not the heap of a card | DERIVED |
| Ingest lag (block → applied) | p50 **1.57 s**, p99 2.49 s; publish lag p99 620 ms | MEASURED |
| Board plane | **54.1 KB/s** | MEASURED `st_indexer_board_tick_bytes_total` |
| Provider stream (LaserStream, our filter) | 15.109 TB / 30 d = **504 GB/day = 5.83 MB/s** (dashboard "dataTransfer", uncompressed); 182.53 M credits = 67.9 % of all credits | MEASURED `helius_usage` (D §9) |
| Provider plan | 268.83 M credits used on a 200 M plan = **134.4 %**; prepaid nearly exhausted; RPC 25 req/s avg | MEASURED |
| CH flush errors | 8,696 / 7 d | MEASURED |

### 1.2 ClickHouse read side, production

| Quantity | Value | Source |
|---|---|---|
| SELECTs | **1,075,793/day (12.5/s)**, 196,987 s total ⇒ **2.28 concurrent on average** on a 4-vCPU node | MEASURED (D §6.3) |
| Timeouts (60 s) | **2,476/day = 0.23 %** of SELECTs; plus 1,089 row-limit, 336 byte-limit, 207 memory-limit | MEASURED |
| Worst shape | bundle detection: 10,888 calls/day × 29.6 M rows avg = **322 B rows/day read ≈ 3.7 M rows/s**, 96,333 s/day ≈ **1.11 cores** | DERIVED from MEASURED |
| Per-mint point lookups | 15–30 M rows/read (sort key `(slot, signature, event_index)` vs `WHERE mint=`) | MEASURED |
| Memory | working-set peak 24.97 GB ≈ 24 Gi limit; CPU 7 d peak 3.37 cores | MEASURED |
| Disk | 504 GiB, 37.5 % used; no replica, no Keeper, no running backup | MEASURED |

### 1.3 Robinhood Chain lane, ft-1 (class C)

| Quantity | Value | Source |
|---|---|---|
| Blocks/s | **9.86** (101.5 ms blocks) | MEASURED (D §2.6, E §2.13) |
| Chain tx / logs | ~145 tx/s, 4.63 logs/tx, **~750 logs/s** chain-wide | MEASURED (E §4) |
| Decoded DEX trades | 1.07 / 1.02 / **1.31 M/day** (09-11 … 09-13) ⇒ **~15 trades/s** (24 h); 11.2/s last hour; **45.6/s** peak minute | MEASURED |
| Tokens launched / graduated | 16.6–21.3 k/day / 280–375/day | MEASURED |
| Block → ClickHouse | p50 2.44 s, p99 3.54 s | MEASURED |
| `pulse_evm.trades` | 113.5 B/row compressed; 6.0 M rows = 650 MiB | MEASURED |
| **Holder write amplification** | holders: **392 M rows/day (4,542 rows/s, 55.4 GiB/day uncompressed)** vs trades 1.29 M/day; merges 142 GiB/day; ClickHouse CPU 928 m (4.4× in 2 days) | MEASURED (D §2.3) |
| Sequencer feed | 10.3 msg/s, **~120 KB/s** JSON | MEASURED (E §2.13) |
| evm-indexer | 123 m / 381 MB | MEASURED |

Robinhood is class C by **decoded events** but produces more heights per second than Solana (9.86 blocks/s vs ~3.2 slots/s). Per-height overhead (markers, header handling, bundling) must be batched, and the chain is not sized by block rate.

### 1.4 Fan-out and serving, production

| Quantity | Value | Source |
|---|---|---|
| Redis | **14.8 k cmd/s; 44.7 MB/s in, 6.0 MB/s out**; 0.16 cores; 1.46 GB used, peak 1.96 G vs 1.95 G maxmemory; 104 output-buffer disconnects; `registry:snapshot` 820 MB + `registry:ledger` 239 MB | MEASURED (D §7) |
| Redis ingress composition | measured lower bound from a truncated sample: aggregate `bots:events` ≥ 487 msg/s / ≥ 1.36 MB/s, plus ~230 per-bot channels ≈ 1.1 MB/s, ≈ **2.5 MB/s of 44.7 MB/s**. The code trace estimates ~5.8 k msg/s aggregate with zero prod consumers (B delta #9). "Dominated by bot fan-out" is **INFERENCE**; the removal's effect is TO MEASURE (per-channel `PUBSUB` byte sampling over ≥ 60 s with a bounded client) | MEASURED lower bound + B |
| Redis lifetime averages | in 37.4 MB/s, **out 56.0 MB/s** | MEASURED (D §7) |
| WS sessions | **34 now, 22.9 avg 24 h, 47 peak 7 d** | MEASURED |
| WS egress | 3.39 MB/s now ⇒ **~100 KB/s per session**; 7 d peak 5.70 MB/s | MEASURED |
| HTTP | st-api 7.43 req/s; indexer terminal HTTP 3.78 req/s (+110 % in 2 days) | MEASURED |

### 1.5 Other chains (for classes) — E §4, measured 2026-09-14

| Chain | Block time | tx/s | Logs/s | Finality model |
|---|---|---|---|---|
| Solana | ~316 ms (moving 400 → 200 ms) | ~3,414 total, ~1,276 non-vote (1 h); daily non-vote 1,148–1,991/s | n/a (DEX-program txs ~500–700/s, INFERENCE) | processed ~400 ms → confirmed → finalized ~12–15 s; Alpenglow 2026-09-28 |
| BSC | 0.450 s | ~163 | ~1,120 | ~15 blocks (~7 s) |
| Robinhood | 0.1015 s | ~145 | ~750 | sequencer soft → L1 posting |
| Base | 2.0 s (Flashblocks 200 ms) | ~91 | ~310 | L2 block ~2 s; L1 final ~20 min |
| Polygon PoS | 1.5 s | ~58 | ~640 | milestones 2–5 s |
| Monad | 0.305 s | ~63 | ~433 | 2 slots (600 ms) |
| TRON | 3.0 s | ~125 | ~23 | ~10 blocks |
| Sui | ~221 ms/checkpoint | ~91 | n/a | deterministic |
| Arbitrum One | 0.253 s | ~18 | ~83 | sequencer; Allium waits 300 blocks |
| Ethereum | 12.03 s | ~18 | ~72 | ~12.8 min |
| Avalanche C | 1.05 s | ~7 | ~109 | 2 blocks |
| HyperEVM | 0.98 s | ~4 | ~19 | HyperBFT |

**INFERENCE:** Solana alone produces more activity than all measured EVM chains combined. An N-chain platform is **one elephant plus a long tail**, and must be sized that way.

### 1.6 Postgres (Supabase), production — the user-axis bottleneck

| Quantity | Value | Label / source |
|---|---|---|
| Compute tier | **Micro** | FACT `k8s/frankfurt/apps/hpa.yaml:36-49` (st-main) |
| Saturation incident | 2026-08-23: HPA scaled st-api to 6, and "the Micro Supabase instance's QUERY THROUGHPUT (compute)" saturated. Queries queued and st-api returned 500s on `/me`, `/portfolio/holdings?wallet=all`, `/bots`, `/conversations`. `maxReplicas` was cut 6 → 3 as "a RELIEF VALVE, not a cure" | FACT hpa.yaml:42-49 |
| Pooler clients | Supavisor transaction mode; 3 replicas × pool 18 = 54 client connections vs 200 max on Micro. Connections were not the limit | FACT hpa.yaml:36-41 |
| Per-request load | `require_auth` re-checks `session_admitted` in Postgres on **every** authenticated request | FACT C §1.1 (`middleware.rs:100-152`) |
| st-api request rate | **7.43 req/s** | MEASURED (D §8) |
| Hot statement | the bot `FREE_BALANCE` query ≈ **47 % of all DB time**; fix identified (`AND cost_lamports > 0` to use the partial index) | FACT, operator memory `free-balance-cost-lamports-gap` |
| Bot attempts | 64,557 attempts in 28 d ≈ **2,306/day ≈ 0.027/s** | FACT, same memory |
| QPS, CPU, IO wait, pooler wait p99 | unknown | **TO MEASURE:** Supabase dashboard/metrics endpoint for CPU and IO wait; `SELECT sum(calls), sum(total_exec_time) FROM pg_stat_statements` sampled twice 10 min apart for QPS and DB-time/s; Supavisor client wait from pooler metrics; top 20 by `total_exec_time` and `mean_exec_time` |
| Auth lookups/s at 34 sessions | ≈ authenticated share of 7.43 req/s (≤ 7.4 QPS) | DERIVED upper bound |

**INFERENCE:** the Postgres read path (auth per request, portfolio, FREE_BALANCE) is already saturated on the smallest compute tier at single-digit req/s. On the user axis it saturates before ws egress: at 10 k req/s with no session cache, auth alone is up to 10 k QPS on one primary. Supabase read replicas cannot serve auth (F §5.4).

---

## 2. Equations

Per chain `c` (units in brackets):

```
blocks_per_sec(c)          = 1 / block_time(c)                                              [1/s]
tx_per_block(c)            = tx_per_sec(c) / blocks_per_sec(c)
events_per_tx(c)           = decoded canonical events per matching tx (swap = 1; launch = 1–3; transfer = 1)
match_ratio(c)             = fraction of tx that touch a tracked venue or tracked token
events_per_sec(c)          = blocks_per_sec × tx_per_block × match_ratio × events_per_tx     [ev/s]
bytes_per_event            = B_evt ≈ 300 B canonical (ASSUMPTION; cross-checked below)
canonical_log_bytes/s(c)   = events_per_sec × B_evt                                          [B/s]
ingest_bytes/s(c)          = provider wire bytes for our filter (Solana 5.83 MB/s uncompressed; EVM feed 0.12 MB/s)
raw_spool_bytes/day(c)     = ingest_bytes/s × 86,400 / compression_ratio                     (ASSUMPTION ratio: 3.2 Solana, 5 EVM JSON)
storage/day(c)  [CH hot]   = class A: 4.5 GiB/day MEASURED (conservative: includes today's holder_state rewrite)
                             classes B/C: events_per_sec × k, k = 7.5 GiB/day per 1,000 ev/s   (DERIVED: 4.5 GiB ÷ 600 ev/s)
storage/year(c)            = storage/day × 365  (per replica; tiers change the price, not the bytes)
state_ram(c)               = live_cards(c) × heap_per_card + tracked_holders(c) × heap_per_holder + fixed(c)
                             heap_per_card, heap_per_holder: TO MEASURE by heap profile (jemalloc/dhat) on st-indexerd
                             upper bound today: 14.1 GB ÷ 857,558 cards = 16.4 KB/card all-in
live_cards(c)              = f(eviction policy), not f(load): cards grow with the eviction budget
                             (the indexer's cgroup-tiered `memory_budget` eviction; k8s/frankfurt/data/redis.yaml 07-31/08-11 notes)
queries/sec                = sessions × req_per_session × (1 − cache_hit) × ch_fraction
pg_read_qps                = authenticated_req/s × (1 − session_cache_hit) + Σ PG-backed routes/s × queries_per_route
pg_write_rows/s            = Σ new tables' row rates (§4.4)
query_bytes_scanned/sec    = Σ_shapes qps(shape) × rows_read(shape) × bytes_per_row_read(shape)
ws_egress/s                = sessions × bytes_per_session_per_sec                            (100 KB/s MEASURED; 7–18 KB/s target)
cross_region_bytes/s       = Σ_chains rt_bytes/s(c) × edge_regions + snapshot_bootstrap_bytes/s (not the firehose)
rt_bytes/s(c)              = class A 0.4–1.2 MB/s; B 0.1–0.3; C 0.03–0.1 (see §4.2)
provider_credits/day(c)    = stream_MB/day × credits_per_MB + rpc_calls/day × credits_per_call
                             where rpc_calls and stream-B mints scale with **user-driven interest** (wanted set), not only chains
broker_partitions          = Σ_chains (evt + rt + ctl + dlq partitions)    broker_hubs = 4 × chains
```

**Cross-check of `B_evt ≈ 300 B` (DERIVED):**
- ClickHouse receives 23 GiB/day uncompressed across 145 M rows including MV targets: 23 × 1,073,741,824 ÷ 145,000,000 ≈ **170 B per written row**.
- Per base row (879/s × 86,400 = 75.9 M/day): 23 GiB ÷ 75.9 M ≈ **325 B**.
- A canonical protobuf event of ~300 B is the right order of magnitude.

**Two structural consequences:**
1. **Ingest cost scales with Σ decoded events, not with chain throughput**, as long as the adapter filters at decode. Solana's 5.83 MB/s wire becomes **~0.18 MB/s** of canonical events (§3).
2. **Serving cost scales with users, not chains**, and on the user axis **Postgres saturates first** (§1.6, §7.2). The two axes are independent, and the architecture scales them independently (§6).

---

## 3. Chain classes

| Class | Examples | events/s avg (canonical) | Canonical log | Raw spool (compressed) | ClickHouse hot/day | State RAM (upper bound; §2) | Steady cores (ingest / state / sink) |
|---|---|---|---|---|---|---|---|
| **A elephant** | Solana | **~600**: trades 469 + transfers 99 + creates/graduations/other ~30 (24 h, D §6.3). **Excludes** `holder_state` 729 rows/s, a derived rewrite the target moves into `st-state` (review C21) | 600 × 300 B = **180 KB/s = 15.6 GB/day** | 504 GB/day ÷ 3.2 = **157 GB/day** (stream A; stream B and oracle frames add a small, TO MEASURE share) | **4.5 GiB/day** (MEASURED, conservative) | ≤ 857,558 × 16.4 KB = **≤ 14.1 GB** | 1.0 / 1.2 / 0.2 = **2.4** (ASSUMPTION split of the MEASURED 1.8–2.7 cores) |
| **B busy EVM** | BSC, Base | **150**. ASSUMPTION: DEX-relevant share **15 %** of chain logs (BSC 1,120 × 0.15 = 168; Base 310 × 0.15 = 47; class value leans busy) | 150 × 300 B = **45 KB/s = 3.9 GB/day** | full-chain logs ~500 B JSON each (ASSUMPTION): BSC 1,120 × 500 B = 560 KB/s = 48 GB/day ÷ 5 ≈ **10 GB/day** | 150 × 7.5 / 1,000 = **1.1 GiB/day** | ≤ 150 k cards × 16.4 KB = **≤ 2.5 GB** (ASSUMPTION cards) | 0.3 / 0.3 / 0.1 = **0.7** (ASSUMPTION) |
| **C small L2 / app-chain** | Robinhood | **50**: MEASURED trades 15/s + ASSUMPTION ~35/s transfers/balances/pool updates for tracked tokens | 50 × 300 B = **15 KB/s = 1.3 GB/day** | feed 120 KB/s = 10.4 GB/day ÷ 5 ≈ **2 GB/day** | 50 × 7.5 / 1,000 = **0.38 GiB/day**, **only if holder state is not rewritten into ClickHouse** (today 55 GiB/day uncompressed, ~150× this) | ≤ 75 k cards × 16.4 KB = **≤ 1.2 GB** (ASSUMPTION with 24 h idle eviction) | 0.1 / 0.1 / 0.05 = **0.25** (MEASURED evm-indexer 123 m incl. writes) |

**Peak factor:** 1-min peak ≈ **5×** average for event rate (ASSUMPTION). It sits between MEASURED 2.1× (updates, 1,279 / 595) and 9.6× (trade rows, 4,490 / 469, which includes backfill bursts).

**Eviction SLO (new, ADR-011):**
- Cards idle > 24 h (class-configurable) are evicted from `st-state`, keeping live cards ≤ 110 % of `cards active in the last 24 h`. Evicted cards rehydrate from ClickHouse on demand.
- Today's +43 % card growth in 2 days, against +5 % trades, is the signal that card count follows the eviction budget, not load.
- Until `heap_per_card` is measured, every state-RAM figure below is an **upper bound**.

---

## 4. Scenarios

Mixes:
- **S1** = 1 A (today's shape);
- **S1b** = 1 A + 1 C (today + Robinhood);
- **S2** = 5 chains (1 A + 2 B + 2 C);
- **S3** = 12 chains (1 A + 4 B + 7 C);
- **S4** = 25 chains (1 A + 6 B + 18 C);
- **S5** = S4 with every chain 10× busier.

Users are held constant here; user growth is §6.

### 4.1 Data-plane volumes (DERIVED)

| Quantity | S1 | S1b | S2 (5) | S3 (12) | S4 (25) | S5 (25 × 10×) |
|---|---|---|---|---|---|---|
| Canonical events/s avg | 600 | 600+50 = **650** | 600+2·150+2·50 = **1,000** | 600+4·150+7·50 = **1,550** | 600+6·150+18·50 = **2,400** | **24,000** |
| Events/s peak (×5) | 3,000 | 3,250 | 5,000 | 7,750 | 12,000 | 120,000 |
| Log MB/s avg (× 300 B) | 0.18 | 0.20 | 0.30 | 0.47 | 0.72 | 7.2 |
| Log MB/s peak | 0.90 | 0.98 | 1.50 | 2.33 | 3.60 | 36.0 |
| Log GB/day (avg × 86,400) | 15.6 | 16.8 | 25.9 | 40.2 | 62.2 | 622 |
| Log retained 7 d | 109 GB | 118 GB | 181 GB | 281 GB | 435 GB | 4.35 TB |
| Days that 1 TB of broker storage holds | **64** | 59 | 39 | 25 | 16 | 1.6 |
| ClickHouse base rows/s (≈ events; ×1.9 with MV targets) | 600 (1,140) | 650 | 1,000 | 1,550 | 2,400 | 24,000 (~46 k) |
| ClickHouse hot/day (A = 4.5 GiB; B/C at k = 7.5 GiB per 1,000 ev/s·day) | 4.5 GiB | 4.9 GiB | 4.5+2·1.1+2·0.38 = **7.5 GiB** | 4.5+4·1.1+7·0.38 = **11.6 GiB** | 4.5+6·1.1+18·0.38 = **18.0 GiB** | 180 GiB |
| ClickHouse hot 30 d (per replica) | 135 GiB | 146 GiB | 225 GiB | 349 GiB | 540 GiB | 5.4 TiB |
| ClickHouse warm to 180 d (150 d, per replica) | 675 GiB | 731 GiB | 1,125 GiB | 1,744 GiB | 2,700 GiB | 26.4 TiB |
| ClickHouse storage/year (one replica, all tiers) | 1.6 TiB | 1.7 TiB | 2.7 TiB | 4.1 TiB | 6.4 TiB | 64 TiB |
| Raw spool GB/day | 157 | 159 | 157+2·10+2·2 = **181** | 157+40+14 = **211** | 157+60+36 = **253** | 2,530 |
| Raw spool stock (7 d hot + 23 d cool) | 4.7 TB | 4.8 TB | 5.4 TB | 6.3 TB | 7.6 TB | 76 TB |
| State RAM, leaders (upper bound) | 14.1 GB | 15.3 GB | 14.1+2·2.5+2·1.2 = **21.5 GB** | 14.1+10+8.4 = **32.5 GB** | 14.1+15+21.6 = **50.7 GB** | ~150 GB (ASSUMPTION: live cards track launches, ~3×, not 10×) |
| State RAM incl. warm standbys | 28 GB | 31 GB | 43 GB | 65 GB | 101 GB | ~300 GB |
| Steady cores (ingest+state+sink, leaders) | 2.4 | 2.65 | 2.4+1.4+0.5 = **4.3** | 2.4+2.8+1.75 = **7.0** | 2.4+4.2+4.5 = **11.1** | ~111 (ASSUMPTION linear decode) |
| + warm-standby state cores | +1.2 | +1.3 | +2.0 | +3.1 | +4.8 | +~48 |

### 4.2 Effect per component

**Broker topic plan** (ADR-004 after review): per chain, 4 event hubs/topics (`evt`, `rt`, `ctl`, one `dlq`) with partitions:

| Class | evt | rt | ctl | dlq | Partitions per chain |
|---|---|---|---|---|---|
| A | 8 | 2 | 1 | 1 | **12** |
| B | 4 | 1 | 1 | 1 | **7** |
| C | 2 | 1 | 1 | 1 | **5** |

**Quotas** (PUBLISHED, Azure quotas page via review C16 and F §2.4):
- **Standard:** 10 event hubs per namespace; 32 partitions per hub; 1 TU = 1 MB/s or 1,000 events/s ingress; 84 GB storage per TU; 7-day retention; 40 TU per namespace.
- **Premium:** 100 event hubs per PU; 200 partitions per PU at namespace level (100 per hub); 1 TB per PU included; ~5–10 MB/s per PU.

| Component | S1 | S2 (5) | S3 (12) | S4 (25) | S5 (25 × 10×) |
|---|---|---|---|---|---|
| **Broker objects** (hubs = 4 × chains; partitions = Σ per chain) | 4 hubs, 12 partitions | 20 hubs, 12+2·7+2·5 = **36** | 48 hubs, 12+4·7+7·5 = **75** | **100 hubs**, 12+6·7+18·5 = **144** | 100 hubs; elephant `evt` → 16 partitions (1.6 MB/s/partition at 10× peak ÷ 8 is at the per-partition limit) ⇒ ~152 |
| **Event Hubs Standard** (bake-off candidate) | 1 namespace; TU = max(peak ev/s ÷ 1,000, namespaces) = **3 TU**; 3 × 84 GB = 252 GB ≥ 109 GB (7 d) | ⌈20 ÷ 10⌉ = **2 namespaces**, 5 TU | **5 namespaces**, 8 TU | **10 namespaces**, 12 TU (namespace sprawl ⇒ prefer Premium) | not viable (throughput, retention) |
| **Event Hubs Premium** | 1 PU (peak 0.90 MB/s) | 1 PU | 1 PU | **2 PU**: 100 hubs is exactly the 1-PU hub quota; 144 partitions < 200. Alternative: one namespace-wide DLQ hub with a `chain` header ⇒ 76 hubs, 1 PU | throughput 2 × avg = 14.4 MB/s ⇒ **3 PU**; peak ÷ 5 MB/s ⇒ **8 PU**; storage 4.35 TB vs 3 TB included ⇒ +1.35 TB × $130/TB = +$176 |
| **Processing workers** (ingest/state/sink processes) | 3 (+2 standbys) | 15 (+10) | 36 (+24) | 75 (+50) | 75 processes; the Solana state builder at ~41 GB (upper bound) crosses the ADR-011 trigger (60 % of a 64 GB node) ⇒ sharded folds + aggregator |
| Worker nodes (D8ps_v6, 8 vCPU / 32 GB, $245) | 2 ($490) | 2 D8 + 1 D4 ($613) | 3 D8 ($735) | 4 D8 ($980): Solana leader and standby on separate nodes | ~20 D8 ($4,900) + memory-optimised for elephant shards |
| **ClickHouse** | 2 replicas × E8 (after read-path fixes; ASSUMPTION $320/mo each) + 3 Keeper ($185) | same; disk 2 × ~340 GiB | 2 × E16 (merges, reads; ASSUMPTION $640 each) | 2 × E16; insert 2.4 k base rows/s (≈ 1 % of single-node published throughput, F §1.3) | **second cluster for the elephant** (2 × E32 ASSUMPTION $1,280 each) + rest cluster (2 × E16) + 2 Keeper ensembles |
| ClickHouse disk (Premium SSD v2 $0.0949/GiB-mo; hot × 1.5 headroom × 2 replicas) | 2 × 203 GiB = **$38** | 2 × 338 = **$64** | 2 × 523 = **$99** | 2 × 810 = **$154** | 2 × 8,100 = **$1,537** |
| ClickHouse warm on Blob (× 2 replicas, zero-copy off, $0.018/GB) | 675 × 2 × 0.018 = **$24** | **$40** | **$63** | **$97** | **$972** |
| **Object storage** (raw spool; hot $0.018/GB, cool $0.01/GB ASSUMPTION) | 1,099 GB hot $20 + 3,611 GB cool $36 = **$56** | $23 + $42 = **$64** | $27 + $49 = **$75** | $32 + $58 = **$90** | $319 + $582 = **$901** |
| Raw spool PUTs (byte-driven bundles ≤ 64 MB, ADR-013) | 157 GB ÷ 64 MB ≈ 2.5 k/day | ~2.9 k/day | ~3.4 k/day | ~4 k/day ⇒ 120 k/month × $0.054/10 k ≈ **$1** | ~$7 |
| **Redis** (`redis-rt` only; bus in, after removing aggregate `bots:events`) | ~1.2 MB/s (ft-1 channel sample 1.18 MB/s CSV-inflated) + bot per-user ~1.1 MB/s | +2·0.1 +2·0.034 ⇒ ~2.6 MB/s | ~2.9 MB/s | 1.2 + 6·0.1 + 18·0.034 + 1.1 ≈ **3.5 MB/s** | ~25–35 MB/s ⇒ shard `redis-rt` by chain (T15) |
| **Network: cross-region `rt` per edge region** (A 0.4–1.2 MB/s from ft-1 `pulse:events` ~400 KB/s + `signals:trades` ~670 KB/s + `room:events` ~51 KB/s CSV-inflated, D §3; B 0.1–0.3; C 0.03–0.1 with Robinhood's measured 34 KB/s; 1 MB/s = 2,628 GB/mo) | 0.4–1.2 MB/s = 1,051–3,154 GB ⇒ **$53–158** EU→US ($0.05) / **$84–252** Asia ($0.08) | 0.66–2.0 MB/s ⇒ $87–263 / $139–420 | 1.0–3.1 MB/s ⇒ $133–407 / $212–652 | 1.5–4.8 MB/s ⇒ **$202–631 / $324–1,009** | conflated ~3× ⇒ 4.6–14.4 MB/s ⇒ $604–1,892 / $967–3,027 |
| Snapshot bootstrap bytes per edge region | read-model snapshot per chain (budget `read_model_budget_bytes`, ASSUMPTION ≤ 2 GB for Solana) × pod boots/month (ASSUMPTION 60) = ≤ 120 GB ⇒ ≤ $6 / $10 | + small chains | … | ≤ ~250 GB ⇒ ≤ $13 / $20 | — |
| **API layer** (st-market pods per region, min 2 for HA; `CHAINS=solana` pool separate) | 2 + 2 | 2 + 2 | 2 + 2 | 2–3 + 2 | users axis dominates (§6) |

### 4.3 Monthly data-plane cost that scales with chains (list; excludes providers, egress, app tier, Postgres)

| Line | S1 | S2 (5) | S3 (12) | S4 (25) | S5 |
|---|---|---|---|---|---|
| Event Hubs **Premium** ($1.336/h × 730 = $975/PU) | $975 | $975 | $975 | **$1,951** (2 PU, hub quota) or $975 with a shared DLQ hub | $2,926–7,802 (+$176 storage) |
| Event Hubs **Standard** alternative (TU $0.03/h × 730 = $21.9; ingress $0.028/M events; storage within 84 GB/TU) | 3 TU $66 + 1.58 B events $44 = **$110** | 5 TU $110 + 2.63 B $74 = **$183** | 8 TU $175 + 4.07 B $114 = **$289** | 12 TU $263 + 6.31 B $177 = **$439** (10 namespaces) | n/a |
| ClickHouse (VMs + Keeper + disk + warm Blob) | 640+185+38+24 = **$887** | 640+185+64+40 = **$929** | 1,280+185+99+63 = **$1,627** | 1,280+185+154+97 = **$1,716** | 2,560+1,280+370+1,537+972 = **$6,719** |
| Worker nodes | $490 | $613 | $735 | $980 | $4,900 |
| Raw spool | $56 | $64 | $75 | $90 | $901 |
| **Total (Premium path)** | **≈ $2.4 k** | **≈ $2.6 k** | **≈ $3.4 k** | **≈ $3.8–4.7 k** | **≈ $15.6–20.5 k** |
| **Total (Standard path)** | **≈ $1.5 k** | **≈ $1.8 k** | **≈ $2.7 k** | ≈ $3.2 k (not recommended: 10 namespaces) | — |

**Reading the tables:**
- **The platform part of the cost is nearly flat from 1 to 25 chains** (≈ $1.5–2.4 k → $3.2–4.7 k). It jumps only when every chain is 10× busier.
- **Standard is ~$800–900/month cheaper through S2.** The bake-off (ADR-004) decides on latency, including the bot lane. Premium becomes required when hub quotas (> 10 hubs per namespace wanted), retention beyond 7 d, or geo-replication (standby home) demand it.
- **Broker object count, not bytes, is the first broker quota to bind** (S4 hubs = 100).
- **Provider contracts are the line that is linear in chains.** Today one chain costs 268.8 M Helius credits/30 d, at 134 % of plan. With ADR-006's ≥ 2 providers per chain, 25 chains means ~50 provider relationships or plans. Provider credits also grow on the **user** axis through the wanted set and paid RPC (T19).
- The raw-spool line is small relative to its value: $56–90/month through 25 chains.

**Provider credit arithmetic (DERIVED):**
- 182.53 M LaserStream credits ÷ 15,109 GB of dashboard transfer ≈ **12.1 k credits per GB ≈ 12 credits/MB** of uncompressed dashboard bytes, against a list price of 20 credits/MB.
- The gap fits billing on partially compressed bytes, or a pricing difference.
- The code negotiates no compression (B §1.1). **Open question:** a 1-hour A/B with `zstd` measures the true billing effect before any saving is claimed.

### 4.4 Postgres load model (new writes introduced by the package)

Rates below are DERIVED from the cited counts or labelled ASSUMPTION; the TO MEASURE items replace them in Stage 0.

| Package change | Table / use | Row rate estimate | Label |
|---|---|---|---|
| Stage 0.8 `order_intents` for every order before broadcast | insert at sign + 2–3 state transitions | bot attempts 2,306/day × ~3 = **~7 k rows/day (0.08/s)** + user swaps (TO MEASURE: `SELECT count(*) FROM trades WHERE created_at > now() - interval '1 day'` on the user trade table) | DERIVED + TO MEASURE |
| `swap:idem` → Postgres (with intents) | unique key per swap attempt | = user swaps/day | TO MEASURE |
| Stage 3 `botcmd` → Postgres queue (`FOR UPDATE SKIP LOCKED`) | insert + claim + ack | ft-1 stream XLEN 41 (D §3); prod `MAXLEN ~10000`; rate TO MEASURE via `XINFO STREAM botcmd:us-east` `entries-added` ÷ Redis uptime. ASSUMPTION ≤ 5 k/day | TO MEASURE |
| Control cursors (`heal:*`, `backfill7d:*`, `backfill:trade_pending`, `closed_mints`, `cpmm_watch`) | upserts | gap-heal tick every 30 s × a few keys ≈ **≤ 10 k/day**; `closed_mints` bursty on migrations | ASSUMPTION |
| Leaderboard award log | insert per award | per period × ranks (hundreds/day) | ASSUMPTION |
| Notifications row-first | insert per critical bot event | ≈ bot trades/day (≤ 2.3 k/day live) + paper-bot share TO MEASURE | DERIVED + TO MEASURE |
| Fencing epoch mint (Kubernetes Lease + Postgres sequence) | one `nextval` per lease acquisition | ≤ hundreds/day | DERIVED |
| Raw spool manifest | **not Postgres**: Blob index (review rec. 1) | 0 | — |

**Total new Postgres writes: well under 1 row/s on average** (≈ 25–35 k rows/day upper estimate). **INFERENCE:** the package's write additions are not the risk. The risk is the **read path**: auth per request, portfolio, and FREE_BALANCE, on Micro compute. T18's response ladder is therefore:
1. a session/auth cache in st-api (short-TTL signed session state; revocation via a Postgres-backed deny list checked on cache miss);
2. the FREE_BALANCE index fix;
3. a Supabase compute step (Micro → Small+, per the hpa.yaml note);
4. read offload for non-auth GETs to a read replica;
5. a split of the money DB from the user/session DB.

---

## 5. What gets multiplied (scaling units)

| Growth | Multiplied | Scaling unit | Not multiplied |
|---|---|---|---|
| **+1 chain** | 1 ingest (+ cold standby), 1 state (+ warm standby), 1 sink consumer group, 4 topics (`evt`, `rt`, `ctl`, `dlq`) and 5–12 partitions, 1 spool prefix, registry entry, decoders, 1–2 provider contracts, generated dashboards/alerts | **the chain** (processes packed onto nodes by class) | broker namespace (until hub/partition quota), ClickHouse cluster, st-market, ws relays, st-api, Postgres, regions |
| **Higher block/event rate on one chain** | topic partitions (Premium can add partitions; Standard cannot), adapter decode lanes, state CPU (vertical, then sharded folds + aggregator), sink batch size; hot-key salting for a single mania token (T20) | partition → decode lane → fold shard | other chains |
| **More tokens (cards) on one chain** | state RAM (heap per card × live cards; live cards set by eviction) → eviction tuning → fold shards | fold shard | ClickHouse |
| **More history** | ClickHouse disk → Blob warm → Parquet cold; later an elephant cluster | GiB per replica; cluster per chain group | ingest, log |
| **More query traffic** | st-market pods (`CHAINS=` pools), chproxy limits, ClickHouse read replicas, rollups/projections, CDN cache rules for settled data | pod; replica; rollup | ingest, sink |
| **More concurrent users** | **Postgres read capacity** (session cache → compute → read offload), ws relay pods, per-key fan-out index, egress; wanted-set and paid-RPC provider load | session cache hit; PG compute step; session; relay pod | ingest, storage |
| **+1 region** | one edge kit (relays, local `redis-rt`, st-market read models, rt consumer) + steering pool; `rt` bytes per chain served | region kit | ingest, log writers, ClickHouse writer, money |

```
1 chain           → 1 ingest + 1 state + 1 sink        (+ standbys)
N chains          → N × (ingest + state + sink) on shared nodes; ONE broker namespace (until 100 hubs / 200 partitions per PU); ONE ClickHouse cluster per home region
higher event rate → more partitions → more decode lanes → sharded folds + aggregator; salted keys for a mania token
more data         → more GiB per replica → Blob tiers → elephant cluster
more queries      → more st-market pods → read replica → rollups/CDN
more users        → session cache → PG compute → more ws pods → fan-out index → edge regions (CDN/edge fan-out is a research item)
```

---

## 6. The user axis (chains constant)

**Egress unit price (DERIVED):**
- Internet egress costs $0.087/GB (F §5.6).
- 1 MB/s sustained is 2,628 GB/month (1 MB × 2,628,000 s ÷ 1,000), which comes to **$229/month per MB/s**.

**Request rate per session (DERIVED):**
- Today's API rate is 3.78 terminal requests/s + 7.43 st-api requests/s = 11.2 req/s across 34 sessions, or **0.33 req/s per session**.
- ClickHouse sees 12.5 SELECT/s across 34 sessions, or 0.37 per session. That rate includes internal jobs, so it is an upper bound.
- Postgres sees ≤ 7.43 auth lookups/s today (≈ 0.22 per session) plus route queries.

| Sessions | Postgres (auth lookups/s without cache; with 95 % session-cache hit, ASSUMPTION) | ws egress @ 100 KB/s (today) | @ 7–18 KB/s (target) | Egress $/month (today → target) | st-market pods (300 req/s/pod ASSUMPTION; 0.33 req/s/session; 70 % CDN/cache offload at ≥ 10 k) | ClickHouse SELECT/s (0.37/session; 90 % cache hit at ≥ 1 k ASSUMPTION) | What breaks first |
|---|---|---|---|---|---|---|---|
| 34 (today) | ≤ 7.4 → 0.4 | 3.4 MB/s | — | $778 | 2 | 12.5 | read-path data model (fired); **Postgres Micro already saturated under a 6-replica spike** |
| 1,000 | 220 → 11 | 100 MB/s | 7–18 MB/s | $22.9 k → $1.6–4.1 k | 2 (330 req/s) | 37 | **Postgres** (without cache) and **egress** (unless bytes/session reach target) |
| 10,000 | 2,200 → 110 | 1 GB/s (not viable) | 70–180 MB/s | → $16–41 k | 11 → 4 with offload | 370 ⇒ 1–2 read replicas after rollups | ws fan-out CPU without per-key index (> 300 sessions/pod); egress; PG compute step |
| 100,000 | 22,000 → 1,100 | — | 0.7–1.8 GB/s | → $160–412 k | 110 → 33 | 3,700 ⇒ replicas + regional read clusters | origin egress not viable ⇒ edge fan-out (**research item, undesigned**) and edge regions; PG read offload / DB split |

**Order of work on the user axis:**
1. Postgres session cache and compute step.
2. Bytes per session.
3. Per-key fan-out index.
4. st-market out of the singleton.
5. Edge regions.

CDN/edge WS fan-out is researched at > 10 k sessions; it is not a named step until designed. A region moves egress; it does not remove it.

**Hot tokens:** in normal weeks they are subscriber skew, not event skew. The busiest mint is 92 trades/s, 0.68 % of daily trades (memory: multi-chain-platform-independent-review). Launch manias can turn one token into a dominant share of a chain for hours (INFERENCE), which pins one partition (T20). Per-key work in `st-state` must be O(1) per event, and fan-out must encode once per frame per key.

---

## 7. Where it saturates first

### 7.1 Chains axis (users constant)

| Multiplier | 1st | 2nd | 3rd |
|---|---|---|---|
| **Today (S1b)** | ClickHouse **read path** (0.23 % timeouts, 1.1 cores on one query shape, memory at limit): *fired* | Redis memory (maxmemory, disconnects): *fired* | Provider credits (134 %): *fired*; EVM holder write amplification (392 M rows/day): *effectively fired* |
| **5 chains** | provider contracts and credits (≥ 2 per chain) | decoder maintenance per venue (golden vectors, drift detection) | Solana state RAM growth (cards follow eviction budget); ClickHouse E8 sizing |
| **12 chains** | operator surface: config drift, image versions, secrets, per-chain alerts (only a generated control plane scales) | ClickHouse node vertical step (E8 → E16) on merges and reads | ws relay subscriptions per chain (subscribe on demand); Standard broker namespace sprawl (5 namespaces) |
| **25 chains** | **broker object quotas**: 100 hubs = 1-PU hub quota ⇒ 2 PU or a shared DLQ hub | state RAM sum ≤ ~51 GB (fine only because it is per process) | cold-tier and Blob operations × chains |
| **25 × 10×** | Event Hubs 3–8 PU ⇒ ADR-004 revisit (> 4 PU) | elephant ClickHouse cluster (180 GiB/day hot) | Solana state sharded folds (~41 GB upper bound); raw spool 76 TB (still ~$0.9 k/month); `redis-rt` sharding |

### 7.2 Users axis (chains constant)

| Multiplier | 1st | 2nd | 3rd |
|---|---|---|---|
| 30× (1 k sessions) | **Postgres read path** (auth per request on Micro) | egress at today's 100 KB/s/session | singleton indexer HTTP (until st-market); wanted-set/stream-B cap (T19) |
| 300× (10 k) | ws fan-out CPU (per-key index) | egress even at target; PG compute | ClickHouse read replicas; st-market bootstrap and tick consistency |
| 3,000× (100 k) | origin egress ⇒ edge fan-out (research) | regional read models (edge kits) | PG read offload / DB split; regional read clusters for history |

---

## 8. Component saturation table

| Component | Saturates on | First visible symptom | Scaling unit | Headroom today |
|---|---|---|---|---|
| st-ingest (Solana) | decode CPU per lane; provider session throughput | `dp_ingest_lag_seconds` p99 ↑ with healthy provider | per chain; lanes by token key | lanes: max depth 192 / 4,096, 0 saturations in 7 d (D §6.2) |
| st-ingest (EVM) | RPC round-trips per block at 10 blocks/s; provider rate limits | walk lag > depth; 429s | per chain; batch receipts / sequencer feed | ~3 calls/s, no 429 (D §4) |
| Canonical log | **hubs/partitions per namespace** before bytes; per-partition ingress for a hot key; PU throughput; retention GB | quota errors on topic create; per-partition throttling; produce p99 | namespace / PU (managed); salted keys | Premium 1 PU vs 0.90 MB/s peak ⇒ ~5×; hubs 4 / 100 |
| st-state | RAM (live cards × heap per card + holders), apply CPU on hot keys | apply lag p99 > 1 s; RSS > 60 % node | per chain; sharded folds + aggregator | Solana 14 GB on a 26 Gi limit ⇒ ~1.8× (upper-bound model) |
| st-sink | ClickHouse insert latency, parts | sink lag; parts ratio | per chain consumer group | writes ~275 KB/s uncompressed |
| ClickHouse (write) | merges, parts, disk | parts > 50 % of throw; insert p99 > 2 s; disk > 70 % | vertical → elephant cluster | disk 37.5 %; ~70 days runway at current growth (D implication 9) |
| ClickHouse (read) | scan bytes × concurrency | timeouts, memory kills | query shape → replica → regional read cluster | **exceeded** |
| **Postgres (Supabase)** | compute (query throughput) on Micro; auth lookups per request | queued queries, st-api 500s on `/me`, `/portfolio`, `/bots`; pooler wait | session cache → compute tier → read replica for GETs → DB split | **exceeded under spike** (HPA capped 6 → 3 on 2026-08-23) |
| Redis (`redis-rt`) | single core; output buffers; memory while `registry:snapshot` remains (until Stage 3) | disconnects; CPU > 50 %; used/max | per region → shard by chain | 0.16 cores; memory at cap until the snapshot is removed |
| ws relays | memory per session; fan-out CPU; egress | disconnects 4008; egress bill | pods → per-key index → edge | 2,040–2,560 sessions/pod ceiling vs 47 peak |
| st-market | CPU per request; read-model bytes per chain; bootstrap time | route p95 SLO; pod ready time; tick regressions | pods; `CHAINS=` pools | new |
| Providers | credits; rate limits; stream-B mint cap (800) driven by user interest | > 90 % of plan by day 20; wanted set at cap | contract per chain; interest budget | **exceeded** (134 %) |

---

## 9. Triggers (ADR-012)

Each trigger is **sustained 1 h** unless stated. Actions route as **tickets** (observability.md §6). ✅ = fired as of 2026-09-14.

| # | Metric | Threshold | Action | Status |
|---|---|---|---|---|
| T1 | ClickHouse timeouts / SELECTs per user | > 0.1 % | query-shape fixes (mint-first key/projection, rollups, bundle detection into `st-state`), chproxy + per-workload users, then read replica routing | ✅ **fired** (0.23 %) |
| T2 | Redis `used_memory / maxmemory`, or output-buffer disconnects | > 0.6, or > 0/day | remove aggregate `bots:events`; bounded consumers; raise the container limit to 5 Gi with `maxmemory` 2.9 GB **together** (keep `maxmemory ≤ limit / 1.7`, alert constant in the same PR); move snapshots off Redis (Stage 3); Redis becomes `redis-rt` only | ✅ **fired** (peak ≥ 1.0; 104 disconnects) |
| T3 | Provider credits vs pro-rated plan | > 90 % by day 20 | compression A/B; plan resize; second provider; cache paid RPC on public routes; per-chain spend kill-switch | ✅ **fired** (134 %) |
| T4 | ClickHouse merge CPU, parts ratio, insert p99, disk | merge > 60 % for 6 h; parts > 0.5; insert p99 > 2 s; disk > 70 % | vertical node step, then elephant-chain cluster by backup/restore + cursor reset | not fired (disk 37.5 %) |
| T5 | ClickHouse memory kills on the `sink` user caused by reads | > 0 in 24 h | read/write replica routing | not yet measurable (shared user) |
| T6 | Broker: throttling, produce p99, **object quotas** | throttled > 0.1 % or p99 > 50 ms; hubs per namespace > 80 % of quota (Standard 10; Premium 100/PU) or partitions > 80 % of quota (Standard 32/hub; Premium 200/PU namespace) | +TU/+PU; Standard → Premium when namespaces > 2 or retention > 7 d or geo-replication needed; shared DLQ hub; if > 4 PU sustained, re-open ADR-004 (WarpStream/Redpanda economics) | n/a (Stage 2); S4 would fire on hubs |
| T7 | st-state apply lag p99 / RSS / live cards | > 1 s / > 60 % node / > 3 M cards | eviction tuning (eviction SLO), then sharded per-token folds by key range + single cross-token aggregator consuming shard deltas (ADR-011) | trending (cards +43 % in 2 d, eviction-driven) |
| T8 | Ingest lag p99 with provider healthy | > 3 s for 30 min | more decode lanes / partitions | not fired (2.49 s) |
| T9 | st-market route p95, CPU, read-model bytes, pod ready time | SLO breach, > 60 % CPU, read model > 50 % pod memory or > `read_model_budget_bytes`, ready > 30 s | pods; `CHAINS=` pool; Blob-checkpoint bootstrap | n/a |
| T10 | ws sessions per pod or fan-out CPU | > 300 sessions/pod or > 30 % CPU | per-key subscriber index | not fired (47 peak) |
| T11 | Client egress or single-room viewers | > 50 MB/s or > 10 k in one room | per-session bytes to target, per-key index; **open the edge/CDN WS fan-out research item** (no pre-designed step exists) | not fired (5.7 MB/s peak) |
| T12 | Non-EU p75 time-to-first-board (after per-session egress at target and the per-key index) | > 300 ms | first edge region (kit) | not measured |
| T13 | Provider outage | any > 10 min | second provider for that chain (default per ADR-006 anyway) | historic: 28 min on 2026-09-02 |
| T14 | Home-region outage | > 15 min twice per quarter, or business RTO requirement | standby home region | historic: 13 min on 2026-08-02 |
| T15 | `redis-rt` CPU or message rate | > 50 % of a core or > 100 k msg/s | shard `redis-rt` by chain | not fired (0.16 cores) |
| T16 | Blob operation cost vs storage cost | ops > storage for 2 consecutive months | larger bundles / earlier Parquet + `DROP PARTITION` | not measured |
| T17 | EVM chain ClickHouse rows/day ÷ canonical events/day | > 5 for 24 h | move derived state (holders, cohorts) out of ClickHouse into `st-state` | ✅ **effectively fired** on Robinhood (392 M + 52 M + 1.3 M rows vs ~4.3 M events ≈ 100×); ADR-012 lists it |
| **T18** | **Postgres** CPU, pooler client wait p99, st-api 5xx on PG-backed routes | CPU > 60 % for 1 h, or pooler wait p99 > 50 ms, or any PG-saturation 5xx burst | st-api session/auth cache → FREE_BALANCE index fix → Supabase compute step → read offload of non-auth GETs → money DB vs user/session DB split | ✅ **effectively fired** (2026-08-23 incident; HPA capped at 3 as a relief valve) |
| **T19** | Interest-driven provider load: wanted-set size vs cap; stream-B mints vs `HOLDER_STREAM_MAX_MINTS` (800); paid RPC credits attributable to user reads | wanted set or stream-B mints > 80 % of cap for 1 h; user-read RPC credits > 25 % of daily credits | interest budget per chain (LRU by viewers), cache enrichment results, move balances/funding to `st-state` or bounded jobs, provider plan step | not measured |
| **T20** | Hot partition / hot key | per-partition throttled requests > 0; producer spool bytes for one partition > 10 % of spool; one token > 20 % of a chain's events for 10 min | salt that token's key (`token#k`) with per-token sequence numbers restoring order; per-token bulkhead in `st-state` | not measured |

---

## 10. Out of scope for this model

- Bot engine CPU: it scales with bots × interested events; the interest index is the fix. Today st-botd runs 1.7–3.4 cores.
- AI service load.
- Deep historical backfill at chain onboarding (a batch job sized per chain: columnar reads from spool or provider archive; beyond spool retention, Solana `getBlock`/EVM archive cost is costed per onboarding, `architecture-review.md` §5).

**In scope since review:** Postgres (Supabase) read and write load (§1.6, §4.4, T18).

**Broker retention note (ADR-010):** 1 TB of Premium storage holds **~44 d** at the earlier 22.8 GB/day estimate and **~64 d** at the corrected S1 rate of 15.6 GB/day. The design retains 7 d.
