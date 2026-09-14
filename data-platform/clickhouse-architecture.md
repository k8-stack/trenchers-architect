# ClickHouse architecture (rev 2)

*Rev 2, 2026-09-14. This is a serious evaluation of how ClickHouse should be deployed, modelled, isolated, backed up and grown, from today's single node to the 12–25-chain scenarios. Decisions are recorded in ADR-005 (topology and data model), ADR-009 (confirmed-only writes), ADR-010 (retention) and ADR-014 (identity). Evidence: B §4 (schema, deployment, query path), A §5 (`pulse_evm`), C §5 (who queries), D §2 and §6.3 (live measurements), F §1 (vendor guidance), E §2.8–2.9 (CryptoHouse, Helius). Labels: **FACT**, **INFERENCE**, **DERIVED**, **RECOMMENDATION**.*

---

## 1. What we are designing against

### 1.1 Measured workload (FACT, D §6.3 unless noted)

**Write path**
- Uncompressed bytes in: ~23 GiB/day ≈ **275 KB/s**.
- Inserts: ~474 k/day (5.5/s).
- Rows: ~145 M/day across all targets; trades rows into ClickHouse 469/s (24 h avg), 4,490/s (7 d 1-minute peak) (D §6.2).
- Merge volume: 495,251 merges / 513 GiB/day.

**Read path**
- 1,075,793 SELECTs/day (12.5/s).
- Execution time: 196,987 s/day, i.e. **2.28 concurrent queries on average on a 4-vCPU node**.
- Failures: 4,110 failed per day:
  - 2,476 × code 159 (60 s timeout) = **0.23 % of SELECTs**;
  - 1,089 × `max_rows_to_read`;
  - 336 × `max_bytes_to_read`;
  - 207 × memory.

**Resources**
- CPU: 7-day peak 3.37 cores of 4.
- Memory: working set peaked at **24.97 GB against a 24 Gi limit** (D §6.1).

**Storage**
- `pulse.trades` holds 1.46 B rows: 92.5 GiB on local disk (40 days) and 138.2 GiB in Blob.
- The local disk is 37.5 % used.

**Durability**
- **No replica, no Keeper, no backup** (`system.backups` empty, no CronJob, no snapshots, no sidecar on the running pod).

### 1.2 The top read costs (FACT, D §6.3; shapes from `research/prod_slow.txt`)

| Rank | Shape | Calls/day | avg / p95 | Rows read per call | Total s/day | Root cause (FACT from B §4.4, §4.7) |
|---|---|---|---|---|---|---|
| 1 | Bundle detection: `groupUniqArray(trader) … FROM pulse.trades WHERE mint=… AND side='buy' GROUP BY slot HAVING uniqExact(signature) >= 4` | 10,888 | 8.8 s / 60.0 s | **29.6 M** | **96,333 (≈ 1.11 cores)** | recomputed from raw trades on every request; `trades` sorted `(slot, signature, event_index)`, mint found via bloom index GRANULARITY 4 across every daily partition |
| 2 | Per-mint stats: `count(), countIf(side='buy') … sum(sol_amount_lamports) … WHERE mint=…` | 26,535 | 1.8 s / 5.6 s | 15.2 M | 47,645 | the same key mismatch; `mint_daily` already holds these sums and answers in 46 ms (D §6.3 row 7) |
| 3 | `min(slot), max(slot), count() FROM pulse.trades WHERE mint=…` | 25,154 | 0.7 s / 1.1 s | 15.3 M | 17,800 | same; answerable from `mint_daily` |
| 4 | ATH price `max(if(virtual_token_reserves>0 …))` from trades | 2,875 | 2.5 s / 9.7 s | 18.0 M | 7,201 | `mint_price_summary` exists, but prod reads are off (`TERMINAL_ATH_SUMMARY_READ=0`, B §4.4) |
| 5 | `argMax(price_sol, ord_pos) … vol_5m/1h` per mint | 1,568 | 2.8 s / 20.4 s | 18.0 M | 4,373 | same key mismatch |

DERIVED: ranks 1–5 total 173,352 s/day, **88 % of all SELECT execution time** (173,352 ÷ 196,987). All five are per-mint reads whose answer already exists, or could exist, in a mint-keyed structure.

INFERENCE: prod ClickHouse is saturated by **access-path mismatch**, not by node size or data volume. A read replica on the current model would halve contention by doubling the cost of scanning 15–30 M rows per request.

### 1.3 The EVM lane (FACT, D §2.3, A §5)

- **Writes:**
  - `holders` receives **392,467,260 rows/day** (4,542 rows/s, 55.4 GiB uncompressed) to maintain a 1.78 M-row table;
  - `token_holders` receives 51.8 M rows/day;
  - `trades` receives 1.29 M rows/day (15 rows/s).
- **Load:** merges 142 GiB/day, and ClickHouse CPU rose from 212 m to 928 m for **0.77 GiB of data**.
- **Board query:** fixed since 09-12 but still reads 12.2 M rows (avg 2.8 s, max 6.8 s, 880 MiB).
- **Reads (A §5b):**
  - chain-wide unbounded scans on every call of `tokens` (`tok_lite`), `token_holders`, `holders FINAL` and `image_mirror`;
  - a cold `/open` issues ~17–20 queries.
- **Materialized views are not applied on the running pod** (migrate.sh applies them only under a manual `EVM_MV_PASS`; A §1, D §2.2); the candle tables are empty and candles are computed from `trades` at read time.

INFERENCE: EVM ClickHouse cost follows **derived-state rewrite frequency**, not chain activity. The fix is architectural (holder state belongs to `st-state`, ADR-011), not a sizing change.

### 1.4 Projected ingest (DERIVED from `storage-architecture.md` §4.4 and `scaling-and-capacity-model.md`)

| Scenario | ClickHouse facts/day compressed | Hot 30 d (facts) | Read pattern |
|---|---|---|---|
| Today (Solana + Robinhood) | ~4.5 GiB + ~0.13 GiB | ~139 GiB | per-token, per-wallet, board aggregates |
| 12 chains (1 A + 4 B + 7 C) | 4.5 + 4 × (0.27–2.0) + 7 × 0.13 ≈ 6.5–13.4 GiB | 195–400 GiB | same shapes × chains; no cross-chain queries |
| 25 chains (1 A + 6 B + 18 C) | 4.5 + 6 × (0.27–2.0) + 18 × 0.13 ≈ 8.5–18.8 GiB | 255–565 GiB | same |
| 25 chains × 10× | 85–188 GiB/day | 2.5–5.5 TiB | same; the elephant chain's share dominates |

INFERENCE: through scenario 25 × 1 the write volume stays within what one well-sized replicated node pair handles. The vendor's own guidance puts sharding last (F §1.2). The design problems at scale are read isolation, merge budget on the elephant chain's tables, and operational blast radius, not insert throughput.

---

## 2. Options evaluated

Verdict key: **Adopt**, **Adopt later (trigger)**, **Reject**.

| # | Option | What it would give | Grounded against our workload | Verdict |
|---|---|---|---|---|
| 1 | **One ClickHouse cluster per home region, shared by all chains** with logical isolation (DB per VM family, users per workload, chain in keys) | one Keeper ensemble, one backup pipeline, one version, one operator | write ≈ 275 KB/s today and ≤ ~19 GiB/day at 25 chains (§1.4); no product query joins across chains; the chains after Solana are 0.13–2 GiB/day each | **Adopt** (ADR-005) |
| 2 | Cluster per chain | hard isolation per chain | 25 Keeper ensembles (75 pods), 25 backup schedules and 25 upgrade trains for chains that are rounding errors next to Solana; CryptoHouse serves many chains from one service (E §2.8) | **Reject** as default; **Adopt later** for the elephant chain only (§7 trigger) |
| 3 | Cluster per workload (analytics vs serving) | read isolation from heavy analytics | today's heavy reads are serving reads with a wrong access path (§1.2), not analytics; the same isolation comes from a read replica + chproxy users + workload scheduling at a fraction of the ops | **Reject** now; revisit if an analytics product (AI SQL, exports) grows past 20 % of read CPU |
| 4 | Regional ClickHouse clusters (edge) | local history reads | Frankfurt↔US-East 94 ms, ↔Singapore 166 ms (F §1.1); history reads are cacheable (settled candles, rollups) and a small share of requests (terminal HTTP 3.8 req/s total, D §8) | **Adopt later**: an independent regional cluster fed by its own sink group, only on the ADR-007 trigger |
| 5 | Shared cluster **without** isolation (today) | simplest | 56-query per-user cap shared by ingest and all readers; one read-write credential everywhere; memory at limit; reads kill writes (B §4.1, C §5) | **Reject** |
| 6 | **Replicated tables** (ReplicatedMergeTree family) | HA, read/write split, zonal failure survival | the only way to get HA and a read replica in OSS; needs Keeper; ~10 Keeper entries per insert block (F §1.1), fine at 5.5 inserts/s | **Adopt** (Stage 4) |
| 7 | Sharded tables | horizontal write/storage scale | resharding "requires significant compute resources"; use "the largest server available to prevent having to re-shard" (F §1.2); writes are not the bottleneck | **Reject**; only case: one chain's hot set exceeds the largest node on its own cluster |
| 8 | `Distributed` tables | query fan-out across shards | only needed with sharding; fails queries when one host is lost without replicas (F §1.2) | **Reject** |
| 9 | **ClickHouse Keeper** (3 dedicated voters) | replication coordination | ≥ 3 nodes, ~4 GB RAM, fast local disk, no more than 3 voters, hostnames not IPs, ≤ 20 ms RTT between voters (F §1.1) | **Adopt** with Option 6 |
| 10 | **Read replica** (second replica serving user reads) | read/write isolation | directly addresses "reads kill writes" and gives a zonal failover target; the 0.23 % timeout trigger has fired (ADR-012) | **Adopt** (Stage 4), **after** the §1.2 access-path fixes (Stage 0/2c) |
| 11 | Parallel replicas | scale one query across replicas | experimental; **disabled with `FINAL`**; weak with JOINs/CTEs (F §1.2) | **Reject** |
| 12 | **Tiered storage** (SSD hot → Blob-backed warm) | cheap long-hot history | already used in prod; operation-dominated cost; each replica stores its own copy (zero-copy off) | **Adopt**, bounded to 180 d, with `prefer_not_to_merge` on warm (ADR-010). Because warm parts never merge, **the warm tier receives no plain inserts**: any correction or re-sink into a partition older than the hot window goes through a staging table + `REPLACE PARTITION` (§3.6) |
| 13 | Object storage with zero-copy replication | halve warm bytes | "not recommended for production" (F §1.8) | **Reject** |
| 14 | ClickHouse Cloud (SharedMergeTree) | compute–compute separation, managed | TTL `TO DISK/VOLUME` unsupported; Azure unit prices unverified (F §1.9); but a 2-replica + Keeper + operator + backups + drills setup is real on-call load for a <10-person team (independent review §5.4) | **Reject now**; **re-run the buy-vs-build comparison at the Stage 4 decision** (before building replicas + Keeper), and again at the elephant-cluster trigger |
| 15 | **Incremental MVs into AggregatingMergeTree** | cheap per-token rollups | already in prod (`candles_1s/1m`, `mint_daily`, `trader_pnl_daily`; B §4.4); ranks 2–4 of §1.2 become rollup reads | **Adopt**; every public per-token aggregate must read a rollup |
| 16 | Refreshable MVs | periodic recompute of joins and leaderboards | fit for leaderboards, KOL views and "top N across a board" (F §1.6) | **Adopt** for joins; not for per-trade series |
| 17 | Projections | alternate sort order on the same table | one extra write per insert; no separate TTL; skipped while lightweight-update patch parts exist (F §1.5–1.6) | **Adopt selectively** (e.g. creator lookup on `creates`); for wallet access prefer a separate MV-fed table with its own TTL (§3.3) |
| 18 | **Partitioning**: monthly by time, never by chain | manageable partition counts | 100–1,000 partitions guidance (F §1.7); `wt.fills` at 1,221 partitions for 222 MiB is the anti-pattern (D §6.3) | **Adopt**; daily only for the elephant chain's hot fact table (TTL granularity). Rollups use monthly partitions. Class-A chains get their **own fact/rollup table family** so a rebuild or `REPLACE PARTITION` for one chain never rewrites other chains' rows (§3.1 principle 8) |
| 19 | **Ordering keys**: `(chain, entity, time, identity)` | primary-key pruning for every serving query | nearly every serving query filters by `mint`/`token` (B §4.7); low-cardinality `chain` first costs nothing and enables per-chain `DROP`/`BACKUP` by range | **Adopt** |
| 20 | **Retention** by class, TTL moves + Parquet export + `DROP PARTITION` | bounded hot cost | ADR-010 | **Adopt** |
| 21 | Lightweight `UPDATE`/`DELETE` for reorgs | in-place retraction | Beta; frequent small updates risk too many parts; projections unused while patches exist (F §1.5) | **Reject** for reorgs; allow for rare corrections (GDPR, bad backfill) |
| 22 | Kafka table engine / ClickPipes as the sink | no sink code | Kafka engine is at-least-once and cannot scale apart from the server; ClickPipes is Cloud-only (F §1.3); our sink must apply FinalityGate, deterministic versions and checkpoints | **Reject**; `st-sink` is an external batching consumer |

---

## 3. Target data model

### 3.1 Principles

1. **Confirmed view only** (ADR-009). The sink writes rows only after the chain's confirmation marker, so below-depth reorgs never reach ClickHouse and MVs never need to unfold.
2. **Deterministic versions** (ADR-014). `ver` is derived from event identity and pipeline state, never from wall-clock:

   ```
   ver = (decoder_version << 16) | (commitment_rank << 8) | correction_seq
   ```

   - `commitment_rank`: confirmed = 1, final = 2.
   - `correction_seq`: 0 normally, incremented by the range-rewrite runbook.

   A replayed identical event carries an identical `ver` and sorting key, so `ReplacingMergeTree` **facts** collapse it no matter how old the replay is — with three limits the design must respect (independent review C5–C7):
   - **merges must happen**: warm-tier parts never merge, so the warm tier receives no plain inserts (§3.6);
   - **the sort key is the dedup identity**: a re-placed event (new `block_time`) is a different key, so its old row must be retracted explicitly with the old key (§3.6);
   - **rollups are not facts**: incremental MVs fold every inserted block whatever the RMT later collapses, and a `decoder_version` bump inserts a higher `ver`. Therefore **any non-live insert** — replay older than the dedup window (10,000 blocks / 1 h, F §1.3), DLQ redrive, re-decode — **mandatorily triggers a rebuild of the affected rollup partitions** (§3.6).
3. **Event time is authoritative before a row is written.** `block_time` is part of the sort key, so the sink must use the chain's block time (Solana `blocks_meta`, EVM header), never an ingest estimate. Otherwise duplicates land under different keys and never collapse.
4. **Every public query shape has a key-prefix match or a rollup.** Unbounded per-entity lifetime scans on fact tables are forbidden on public routes (`query-architecture.md` §5).
5. **Derived current state lives in `st-state`**, not in ClickHouse: holders, cohorts, bundles, card counters. ClickHouse receives confirmed *facts about* that state (compact snapshots, bundle facts), not rewrites.
6. **One database per VM family** (`pulse` SVM, `pulse_evm` EVM), `chain LowCardinality(String)` first in every sort key, `wt` for wallet tracking, `ops` for pipeline tables.
7. **Enrichment comes from the event, never from the sink.** `price_quote`, `price_usd` and decimals are computed once at the adapter from **logged** oracle and decimals events and carried in the `Trade` event. The sink never looks them up, so a re-sink at the same `ver` cannot produce a different row.
8. **Table families by chain class.** Class-A chains (Solana today) get their own fact and rollup tables created from the same template (`trades_v2` for Solana; a second SVM elephant would get `trades_v2_{chain}`); class B/C chains of a VM family share one family. Rebuilds, `REPLACE PARTITION` and the elephant-cluster move then touch one chain's tables only.
9. **Sink batches end at complete heights.** A batch's `to_cursor` is always a height proven complete by `HeightMarker{Confirmed}.events_per_partition[]` and `event_id_xor` (§4.3). Without this, a lagging partition could deliver an event inside an already-committed range, and a re-batch under the same dedup token with different content would be silently dropped by ClickHouse (independent review C1).

### 3.2 Facts: `pulse.trades_v2` (SVM)

```sql
CREATE TABLE pulse.trades_v2 ON CLUSTER home
(
    chain                LowCardinality(String),
    mint                 String,                 -- base58 today; FixedString(32) binary is a later storage optimisation
    block_time           DateTime64(3, 'UTC'),   -- from blocks_meta, never estimated
    slot                 UInt64,
    tx_index             UInt32,
    event_index          UInt32,                 -- ix path ordinal
    signature            String,
    event_id             FixedString(32),        -- H(chain, signature, ix_path, ordinal, kind)  (ADR-014); copied history: legacy_event_id
    legacy               UInt8 DEFAULT 0,        -- 1 = copied from pulse.trades below the no-replay boundary
    trader               String,
    side                 Enum8('buy' = 1, 'sell' = 2),
    venue                LowCardinality(String),
    pool                 String,
    token_amount_raw     UInt64,
    quote_amount_raw     UInt64,
    quote_mint           LowCardinality(String),
    price_quote          Float64,
    price_usd            Float64,
    fee_raw              UInt64,
    virtual_sol_reserves UInt64,
    virtual_token_reserves UInt64,
    commitment           Enum8('confirmed' = 1, 'final' = 2),
    decoder_version      UInt16,
    ver                  UInt64,
    is_deleted           UInt8 DEFAULT 0,
    INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 4,
    INDEX idx_sig    signature TYPE bloom_filter(0.001) GRANULARITY 4
)
ENGINE = ReplicatedReplacingMergeTree('/clickhouse/{cluster}/tables/{shard}/pulse/trades_v2', '{replica}', ver, is_deleted)
PARTITION BY toYYYYMMDD(block_time)          -- elephant-chain exception: day-granular TTL moves and DROP
ORDER BY (chain, mint, block_time, event_id)
TTL toDateTime(block_time) + INTERVAL 30 DAY TO VOLUME 'warm',
    toDateTime(block_time) + INTERVAL 180 DAY DELETE     -- after Parquet export is verified
SETTINGS storage_policy = 'hot_warm',
         replicated_deduplication_window = 10000,
         replicated_deduplication_window_seconds = 3600;
```

- The warm volume sets `prefer_not_to_merge = true` and `perform_ttl_move_on_insert = false`, as the current cold volume does (B §4.1). Consequence: **no plain inserts into partitions older than 30 d**; corrections there use staging + `REPLACE PARTITION` (§3.6).
- **Before Stage 4** (no Keeper yet), the same DDL uses `ReplacingMergeTree(ver, is_deleted)` with `non_replicated_deduplication_window`. Moving to Replicated is an `ATTACH PARTITION FROM` per partition into the replicated table.
- **Per-mint reads**: the time window prunes by partition, the mint prunes by primary key.

DERIVED expected read cost for the rank-3 query (`min/max/count` for one mint, 30 d): the rows of that mint only, against 15.3 M rows scanned today. The hottest mint is 0.68 % of daily trades (memory `multi-chain-platform-independent-review`), about 140 k rows/day at 20.6 M/day.

- **Why `block_time` stays in the key** (deviation from the reviewer's `(chain, mint, event_id)`): hot tokens need time-range scans within a mint, which a hash-second key would turn into whole-mint reads. The price is that the sort key is not a pure identity: an event re-placed at a different `block_time` (deep EVM reorg, confirmed Solana rollback) lands under a new key.
- **Reorg retraction and old-key rule** (rare, deep corrections only): for every re-placed or removed event, the runbook inserts a row with the **old key** (old `block_time`, looked up in `ops.sink_batches` placement records) and `is_deleted = 1` at `correction_seq + 1`, then writes the new placement. Readers that need exactness either use `FINAL` on key-bounded ranges with `do_not_merge_across_partitions_select_final = 1` (F §1.4), or read the rollups rebuilt by the runbook (§3.6). Because the sink is confirmed-only, re-placement never happens in normal operation.
- **Copied history** (Stage 2c one-time copy from `pulse.trades`): historical rows cannot compute `ix_path`, so they carry `legacy_event_id = H(chain, signature, event_index)` and `event_id` equal to it. A **no-replay boundary cursor** per chain is recorded in `ops.sink_batches`; the raw spool and the log are never re-sunk below it, so identities never collide across the cutover.
- `OPTIMIZE … FINAL CLEANUP` is experimental (F §1.4) and not scheduled. Tombstones age out with TTL.

`pulse_evm.trades` **changes its sort key** from `(chain, token, block_number, tx_hash, log_index)` (A §5a) to **`(chain, token, block_time, event_id)`**. The old key embeds block-scoped positions, which contradicts ADR-014: a transaction re-included in another block gets a new `block_number` and `log_index`, so the old row would survive forever (independent review C6). Also:
- `event_id = H(chain, tx_hash, log position within the tx receipt, kind)` is added; `block_number`, `log_index` and `block_hash` stay as plain columns (A §7: `block_hash` is parsed and dropped today);
- `ver` is recomputed per §3.1.2;
- the same old-key retraction rule applies.

### 3.3 Wallet access

FACT: wallet reads exist in two places:
- per-trader PnL on `pulse.trades` (D §6.3 row 11, 15.1 M rows read);
- st-api `wt.fills` with no slot bound and `ORDER BY slot DESC` against the key order (B §4.7).

Helius moved address-to-transactions lookups off ClickHouse entirely (E §2.9).

RECOMMENDATION: a separate MV-fed table rather than a projection. Reasons: it gets its own TTL and column subset, projections cannot, and it is not affected by patch parts (F §1.6).

```sql
CREATE TABLE pulse.trades_by_trader ON CLUSTER home
(
    chain LowCardinality(String), trader String, block_time DateTime64(3,'UTC'),
    event_id FixedString(32), mint String, side Enum8('buy'=1,'sell'=2),
    token_amount_raw UInt64, quote_amount_raw UInt64, price_usd Float64,
    ver UInt64, is_deleted UInt8
)
ENGINE = ReplicatedReplacingMergeTree(..., ver, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (chain, trader, block_time, event_id)
TTL toDateTime(block_time) + INTERVAL 180 DAY DELETE;

CREATE MATERIALIZED VIEW pulse.trades_by_trader_mv ON CLUSTER home TO pulse.trades_by_trader AS
SELECT chain, trader, block_time, event_id, mint, side, token_amount_raw, quote_amount_raw, price_usd, ver, is_deleted
FROM pulse.trades_v2;
```

- **Read contract:** every wallet query carries `(chain, trader)` plus a time window of ≤ 30 d per page with a keyset cursor.
- **Scaling path:** wallet history beyond 180 d, or at p95 > 300 ms, moves to a Postgres or KV index keyed `(chain, wallet, time)` (ADR-005 §9).
- **`wt.fills`:** re-partitioned monthly (1,221 partitions today).

### 3.4 Rollups (incremental MVs, AggregatingMergeTree)

Rollups fed by an MV on `trades_v2` fold each insert block once. Live sink batches are complete-height, confirmed-only and dedup-token protected within the 1 h window (§4.3), so live writes fold exactly once. **Every non-live insert** — replay older than the dedup window, DLQ redrive, re-decode with a new `decoder_version`, backfill — is a double-fold risk, so it **mandatorily** schedules a rebuild of the affected rollup partitions (§3.6). Rebuild is cheap: one Solana day ≈ 20 M fact rows, seconds on a replica (DERIVED). All rollups below use **monthly** partitions except `candles_1s_v2`, whose 30-day TTL keeps day partitions for `ttl_only_drop_parts`.

```sql
-- 1-second candles (SVM). The EVM family has the same shape in pulse_evm.
CREATE TABLE pulse.candles_1s_v2 ON CLUSTER home
(
    chain LowCardinality(String), mint String, ts DateTime('UTC'),
    open  AggregateFunction(argMin, Float64, Tuple(UInt64, UInt32, UInt32)),
    close AggregateFunction(argMax, Float64, Tuple(UInt64, UInt32, UInt32)),
    high  SimpleAggregateFunction(max, Float64),
    low   SimpleAggregateFunction(min, Float64),
    vol_quote SimpleAggregateFunction(sum, UInt64),
    trades    SimpleAggregateFunction(sum, UInt64),
    buys      SimpleAggregateFunction(sum, UInt64)
)
ENGINE = ReplicatedAggregatingMergeTree(...)
PARTITION BY toYYYYMMDD(ts)            -- exception to monthly rollups: 30-day TTL drops whole parts
ORDER BY (chain, mint, ts)
TTL ts + INTERVAL 30 DAY DELETE
SETTINGS ttl_only_drop_parts = 1;

-- candles_1m_v2: cascade MV from candles_1s_v2, PARTITION BY toYYYYMM(ts), TTL 365 DAY (main already has 365 d, B §4.4)

CREATE TABLE pulse.mint_daily_v2 ON CLUSTER home
(
    chain LowCardinality(String), mint String, day Date,
    trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64),
    vol_quote SimpleAggregateFunction(sum, UInt64), fees SimpleAggregateFunction(sum, UInt64),
    min_slot SimpleAggregateFunction(min, UInt64), max_slot SimpleAggregateFunction(max, UInt64),
    ath_price SimpleAggregateFunction(max, Float64),
    first_trade AggregateFunction(min, DateTime64(3,'UTC')),
    uniq_traders AggregateFunction(uniq, String)
)
ENGINE = ReplicatedAggregatingMergeTree(...)
PARTITION BY toYYYYMM(day)
ORDER BY (chain, mint, day);          -- no TTL: small, serves lifetime stats

CREATE TABLE pulse.trader_daily_v2 ON CLUSTER home
(
    chain LowCardinality(String), mint String, trader String, day Date,
    bought_raw SimpleAggregateFunction(sum, UInt64), sold_raw SimpleAggregateFunction(sum, UInt64),
    spent_quote SimpleAggregateFunction(sum, UInt64), received_quote SimpleAggregateFunction(sum, UInt64),
    buys SimpleAggregateFunction(sum, UInt32), sells SimpleAggregateFunction(sum, UInt32)
)
ENGINE = ReplicatedAggregatingMergeTree(...)
PARTITION BY toYYYYMM(day)
ORDER BY (chain, mint, trader, day)
TTL day + INTERVAL 180 DAY DELETE;
```

The query mapping from §1.2 (RECOMMENDATION) is below.

| §1.2 rank | Replaced by | Expected rows read |
|---|---|---|
| 1 bundle detection | `pulse.bundles` written by `st-state` (§3.5): point lookup `(chain, mint)` | bundles of one mint |
| 2 per-mint stats | `mint_daily_v2` summed over days, plus today's delta from the `st-state` card | ≤ days since launch (FACT: `mint_daily` reads take 46 ms today, D §6.3) |
| 3 `min/max(slot)`, count | `mint_daily_v2` | same |
| 4 ATH | `mint_daily_v2.ath_price` (or `mint_price_summary`, already built) | same |
| 5 windowed vol/price | `candles_1m_v2` range `(chain, mint, ts ≥ now − 1 h)` or the `st-state` windows | ≤ 60 rows |

### 3.5 Derived-state facts written by `st-state` (through the sink)

**Bundles.** Bundle detection today groups a mint's buys by slot and flags slots with ≥ 4 distinct signatures (D §6.3).

INFERENCE: this is an O(1)-per-trade counter in the fold (per mint, per slot, a small set of signatures and traders), finalised when the slot is confirmed. `st-state` emits one confirmed fact per detected bundle.

```sql
CREATE TABLE pulse.bundles ON CLUSTER home
(
    chain LowCardinality(String), mint String, slot UInt64, block_time DateTime64(3,'UTC'),
    buy_txs UInt16, buyers Array(String), quote_amount_raw UInt64,
    rule_version UInt16, ver UInt64, is_deleted UInt8
)
ENGINE = ReplicatedReplacingMergeTree(..., ver, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (chain, mint, slot);
```

The same table in `pulse_evm` uses `block_number` for the EVM bundler cohort (block-adjacency rule; A delta, commit `5bb92a988`).

**Holder top-N snapshots** (replaces the 392 M rows/day rewrite, `storage-architecture.md` §4.5).

```sql
CREATE TABLE pulse_evm.holder_topn ON CLUSTER home
(
    chain LowCardinality(String), token String, snapshot_at DateTime('UTC'),
    rank UInt16, holder String, balance_raw UInt128, pct Float32,
    flags UInt16,               -- sniper/bundler/insider/dev bits (wallet_cohorts semantics, A §5a)
    ver UInt64
)
ENGINE = ReplicatedReplacingMergeTree(..., ver)
PARTITION BY toYYYYMM(snapshot_at)
ORDER BY (chain, token, snapshot_at, rank)
TTL snapshot_at + INTERVAL 30 DAY DELETE;

CREATE TABLE pulse_evm.token_holder_stats ON CLUSTER home   -- one row per token, latest wins
(
    chain LowCardinality(String), token String, holders UInt32, top10_pct Float32,
    bundler_count UInt32, sniper_count UInt32, updated_at DateTime('UTC'), ver UInt64
)
ENGINE = ReplicatedReplacingMergeTree(..., ver)
ORDER BY (chain, token);
```

- **Write rule:** a token is snapshotted only when its holder set changed since the last snapshot, and at most once per `holder_snapshot_interval` (registry, default 1 h).
- **Live holder reads** come from the `st-state` read model (`query-architecture.md`). ClickHouse serves history and charts.
- **Confirmed ERC-20 transfer facts** for tracked tokens go to `pulse_evm.transfers` ordered `(chain, token, block_time, event_id)`, with the same `ver`/`is_deleted` and old-key contract as trades. Balance changes without a `Transfer` log (rebasing, fee-on-transfer, native value) are declared unsupported per venue in the registry, with a budgeted `balanceOf` reconciliation.

### 3.6 Pipeline tables and deep corrections

```sql
CREATE TABLE ops.ingest_checkpoints ON CLUSTER home
(
    consumer LowCardinality(String),   -- e.g. 'sink'
    chain LowCardinality(String),
    target LowCardinality(String),     -- table family
    batch_seq UInt64,
    state Enum8('pending' = 1, 'committed' = 2),
    from_cursor String, to_cursor String,   -- ChainCursor encoded, totally ordered
    dedup_token String,                -- "{consumer}:{chain}:{target}:{from_cursor}-{to_cursor}"
    rows UInt64, written_at DateTime64(3,'UTC')
)
ENGINE = ReplicatedReplacingMergeTree(..., batch_seq)
ORDER BY (consumer, chain, target);

-- Batch ledger: replaces scanning count probes and scanning reconciliation (independent review C10)
CREATE TABLE ops.sink_batches ON CLUSTER home
(
    chain LowCardinality(String),
    target LowCardinality(String),
    batch_seq UInt64,
    from_height UInt64, to_height UInt64,        -- complete-height boundaries (§4.3)
    from_cursor String, to_cursor String,
    counts_by_kind Map(LowCardinality(String), UInt64),
    event_id_xor FixedString(32),               -- XOR of event_ids in the batch
    marker_xor FixedString(32),                  -- XOR from HeightMarker{Confirmed} for the same heights
    decoder_version UInt16,
    live UInt8,                                  -- 0 = replay/redrive/re-decode/backfill ⇒ rollup rebuild scheduled
    no_replay_below String DEFAULT '',           -- boundary cursor for copied history (set once per chain)
    committed_at DateTime64(3,'UTC')
)
ENGINE = ReplicatedReplacingMergeTree(..., batch_seq)
PARTITION BY toYYYYMM(committed_at)
ORDER BY (chain, target, from_height, batch_seq);

-- Placement records for the confirmation-depth window, so old-key retraction can find the old key
CREATE TABLE ops.sink_placements ON CLUSTER home
(
    chain LowCardinality(String), event_id FixedString(32),
    target LowCardinality(String), key_block_time DateTime64(3,'UTC'), height UInt64, batch_seq UInt64
)
ENGINE = ReplicatedReplacingMergeTree(..., batch_seq)
PARTITION BY toYYYYMMDD(key_block_time)
ORDER BY (chain, event_id)
TTL toDateTime(key_block_time) + INTERVAL 7 DAY DELETE;   -- deep corrections beyond 7 d look up the key in the raw spool
```

**Reconciliation** is a ledger comparison, not a scan: per chain, per height range, `sink_batches.event_id_xor` must equal `marker_xor`, and `counts_by_kind` must equal the marker counts. A mismatch routes the range to the correction runbook.

**Deep correction runbook** (ADR-009 §4). Triggers: `Undo` below depth, a confirmed Solana rollback, or a `sink_batches` ledger mismatch.
1. Rewrite the affected `(chain, height range)` from the raw spool: new rows at `correction_seq + 1`; for every removed **or re-placed** event, an `is_deleted = 1` row **with the old key** from `ops.sink_placements` (or the raw spool beyond 7 d).
   - If the affected fact partition is in the **hot** tier: plain inserts.
   - If it is in the **warm** tier (never merges): build the corrected partition in a staging table (`INSERT INTO facts_staging SELECT … FROM trades_v2 FINAL WHERE partition = … ` plus corrections), then `ALTER TABLE trades_v2 REPLACE PARTITION … FROM facts_staging`.
2. For each affected rollup partition (monthly; daily for `candles_1s_v2`):
   - `INSERT INTO rollup_staging SELECT … FROM trades_v2 FINAL WHERE chain = ? AND block_time ∈ partition`;
   - then `ALTER TABLE rollup REPLACE PARTITION … FROM rollup_staging`.

   Partition replacement is atomic per partition. Because class-A chains have their own table family (§3.1 principle 8), a Solana rebuild never copies other chains' rows, and a small chain's rebuild never rescans Solana.
3. Re-emit corrections to `st-state` via `ctl.{chain}`.
4. The **same rollup rebuild** (step 2 only) runs automatically after every non-live sink batch (`sink_batches.live = 0`).

**Where VersionedCollapsingMergeTree fits.** ADR-005 §6 (as adjudicated) does not use VersionedCollapsing for facts.

FACT: it collapses `+1`/`−1` pairs and is correct before merges with `sum(sign·x)` reads, and it accepts out-of-order parallel inserts (F §1.4).

INFERENCE: it does **not** collapse two `+1` rows for the same event. A long replay would therefore double-count, which is the more frequent hazard for us. RECOMMENDATION:
- keep fact tables on ReplacingMergeTree (duplicate-safe);
- rebuild AggregatingMergeTree rollups per partition on the rare deep correction;
- use VersionedCollapsing only for a chain whose registry `reorg_class = deep`, i.e. confirmation depth is not a safe bound. Such a chain gets a `trade_sums_vc` table written directly by the sink with `sign` and `ver`, and its sink must use the pending/committed checkpoint protocol (§4.3) so replays cannot insert duplicate `+1` rows.

No chain in scope today is in that class.

---

## 4. Write path

### 4.1 One writer role per cluster

- `st-sink` is the only writer to fact, rollup-source and derived-fact tables.
- `backfill` is the only writer for backfills, into staging tables, then `INSERT … SELECT` with an anti-join on `event_id`.
- **st-api stops writing `pulse.ingest_breaks`** (moves to `ops`, sink-owned). Its `wt.*` writes move behind the `wt_writer` user until the wallet ledger is re-homed.

### 4.2 Batching and settings

FACT, vendor guidance: batches of 10k–100k rows, about one insert per second per table; sync inserts are safe to retry with identical content and order (F §1.3).

RECOMMENDATION:
- Sink batch = max(50,000 rows, 1 s) per target table family.
- `async_insert = 0` (the sink batches).
- `insert_deduplication_token` = the checkpoint token `{chain}:{target}:{from_cursor}-{to_cursor}`, where `to_cursor` is a complete height (§4.3).
- `deduplicate_blocks_in_dependent_materialized_views = 1`.
- `max_insert_block_size ≥ batch`.
- `insert_quorum = 1` (default) with the sink preferring replica A and failing over to B on error (sink-side logic, to be verified in Stage 4). Replication delay is alerted (> 5 s).

### 4.3 Checkpoint protocol (exactly-once effect per complete-height range)

ClickHouse has no multi-table atomic insert, so the checkpoint is a pending/committed protocol, never "written in the same batch" (independent review C9).

0. **Cut the batch at a complete height.** The sink buffers confirmed events per height and closes a batch only at a height `h` for which `HeightMarker{Confirmed}` has arrived **and** the buffered events match its `events_per_partition[]` counts and `event_id_xor`. Events for incomplete heights wait (bounded; a height incomplete for > N s raises `dp_sink_incomplete_height_seconds` and, after a timeout, a `CoverageGap` investigation — never a partial batch). Batch content is therefore a deterministic function of `(chain, from_height, to_height)`.
1. Write `ingest_checkpoints{state=pending, from_cursor, to_cursor, dedup_token}`.
2. Insert the batch with `insert_deduplication_token = dedup_token` and `deduplicate_blocks_in_dependent_materialized_views = 1`.
3. Write the `ops.sink_batches` ledger row (counts, `event_id_xor`, `marker_xor`, `live`) and `ops.sink_placements`, then `ingest_checkpoints{state=committed}`, then commit the broker offset as a hint.
4. **On restart**, for the newest `pending` row:
   - if younger than the dedup window (1 h), re-issue the identical batch with the same token; because the batch is a deterministic function of the complete-height range, identical token ⇒ identical content, and ClickHouse drops it if it had landed (F §1.3);
   - if older, check `ops.sink_batches` for a row with the same `(chain, target, from_height, to_height)`: present ⇒ mark committed; absent ⇒ insert with `live = 0`, which schedules the mandatory rollup rebuild for that range. No scan of the fact table is ever needed.
5. A ledger row whose `event_id_xor ≠ marker_xor` routes the range to the correction runbook.

---

## 5. Read path and isolation

### 5.1 Users, profiles, workloads

FACT, today:
- Every workload uses the single read-write `trenchers` credential from a shared Secret. The `default` profile allows 600 s, 56 concurrent queries per user, 4 GB per query. Priority profiles are defined but unused (B §4.1, C §5).
- st-ai uses `st_ai_ro` (readonly = 2, 30 s).
- evm-api and evm-indexer share one user (A §5b).

RECOMMENDATION:

| User | Consumers | Grants | Profile | Workload (scheduling) | Limits |
|---|---|---|---|---|---|
| `sink` | st-sink | INSERT on fact/derived tables; SELECT on `ops.ingest_checkpoints` and probe columns | `p_sink`: `max_execution_time 120`, `max_insert_threads 2` | `ingest` (guaranteed share) | `max_concurrent_queries_for_user 8` |
| `backfill` | backfill/re-decode jobs | INSERT on staging, SELECT on facts | `p_background`: `priority 10`, `max_threads 2`, `max_execution_time 1800` | `background`, `max_bytes_per_second` cap | 4 concurrent |
| `market` | st-market | SELECT on public tables (rollups, bounded facts, dimensions) | `p_interactive`: `max_execution_time 5`, `max_memory_usage 2 GB`, `max_rows_to_read 50 M`, `max_threads 4`, `priority 1` | `interactive` | 48 concurrent, queue 64 in chproxy |
| `api` | st-api reads | SELECT on `wt.*`, identity tables, `pulse.trades_by_trader` | `p_api`: `max_execution_time 10`, `max_memory_usage 1 GB` | `interactive` | 16 concurrent |
| `ai` | st-ai via st-api (`st_ai_ro` kept) | column-allowlisted SELECT | existing `st_ai_sql` (readonly 2, 30 s) | `background` | 4 concurrent |
| `ops` | dashboards, ad-hoc | SELECT all | `p_ops`: `max_execution_time 600`, `priority 20` | `background` | 2 concurrent |
| `migrate` | migration Job only | DDL | — | — | not mounted in any long-running pod |

- Workload scheduling (`CREATE WORKLOAD`, CPU and IO shares, `max_concurrent_queries`) exists in OSS; "CPU scheduling is not supported for merges and mutations yet" (F §1.9).
- UNVERIFIED which minimum version supports all of it. Prod runs 24.8.14, so this is part of version alignment (§7).
- **Workload scheduling is not enabled before version alignment** (§6.3). Until the upgrade, `priority` settings, settings profiles, quotas and per-user concurrency through chproxy provide coarse isolation.

### 5.2 chproxy

FACT: chproxy is MIT-licensed, HTTP-only, and "not an official ClickHouse project" (F §1.9).

RECOMMENDATION: 2 chproxy pods per cluster. Every reader connects to chproxy, never to the server. Config sketch:

```yaml
server:
  http: { listen_addr: ":9090", allowed_networks: ["10.0.0.0/8"] }
clusters:
  - name: home
    nodes: ["chi-home-0-0:8123", "chi-home-0-1:8123"]   # replica A (sink-pinned), replica B
    heartbeat: { interval: 5s, timeout: 2s, request: "/ping" }
    users:
      - { name: market,  password: ${MARKET_PW},  max_concurrent_queries: 48, max_execution_time: 6s }
      - { name: api,     password: ${API_PW},     max_concurrent_queries: 16, max_execution_time: 11s }
      - { name: ai,      password: ${AI_PW},      max_concurrent_queries: 4 }
      - { name: ops,     password: ${OPS_PW},     max_concurrent_queries: 2 }
users:
  - { name: market, to_cluster: home, to_user: market, max_concurrent_queries: 48, max_queue_size: 64, max_queue_time: 2s,
      cache: shortcache, requests_per_minute: 6000 }
  - { name: api,    to_cluster: home, to_user: api,    max_concurrent_queries: 16, max_queue_size: 32, max_queue_time: 3s }
  - { name: ai,     to_cluster: home, to_user: ai,     max_concurrent_queries: 4,  max_queue_size: 8,  max_queue_time: 5s }
  - { name: ops,    to_cluster: home, to_user: ops,    max_concurrent_queries: 2 }
caches:
  - { name: shortcache, mode: file_system, file_system: { dir: /cache, max_size: 2Gb }, expire: 5s }
```

- Node preference: user reads prefer replica B (chproxy balances across healthy nodes; B-preference comes from ordering or a separate cluster entry, whose exact semantics are UNVERIFIED and must be tested).
- The sink connects to replica A directly with failover logic in `st-sink`.

---

## 6. Topology, placement, operator, backups

### 6.1 Target topology (Stage 4)

```mermaid
flowchart TB
  subgraph GWC["Germany West Central — home cluster 'home'"]
    subgraph Z1["AZ 1"]
      RA[("replica A<br/>E8ps_v6-class, local SSD hot<br/>sink writes here")]
      K1["keeper-0"]
    end
    subgraph Z2["AZ 2"]
      RB[("replica B<br/>E8ps_v6-class<br/>user reads prefer")]
      K2["keeper-1"]
    end
    subgraph Z3["AZ 3"]
      K3["keeper-2"]
    end
    CP["chproxy ×2"]
    SINK["st-sink (per chain)"]
    MK["st-market / st-api / st-ai"]
    WA[("warm Blob prefix A")]
    WB[("warm Blob prefix B")]
  end
  BK[("stchbackup (separate account)")]
  SINK --> RA
  MK --> CP --> RB
  CP -. failover .-> RA
  RA <-->|"replication"| RB
  RA & RB --- K1 & K2 & K3
  RA --> WA
  RB --> WB
  RA -. "BACKUP ON CLUSTER" .-> BK
```

**Replicas**
- 2 replicas, one per AZ.
- Vendor guidance is ≥ 3 replicas per shard, or 2 "with EBS" (F §1.2). Azure managed disks are the analogous durable network block storage (INFERENCE), and backups plus re-sink from log and raw spool cover the double-failure case.
- Node class: E8ps_v6-class (8 vCPU / 64 GB) per replica. Today's E4ps_v6 peaked at 3.37 of 4 cores with the §1.2 waste included. Vendor target CPU for analytics is 10–20 % (F §1.2). E-series price is not in the evidence set; cost it at Stage 4 planning.

**Keeper**
- 3 dedicated pods (2 vCPU / 4 GB), one per AZ, on small nodes or tainted slots on existing pools with anti-affinity.
- Log and snapshot storage on local or Premium SSD v2.
- Stable hostnames (StatefulSet DNS).
- Four-letter-word monitoring (`mntr`, `lgif`) scraped into Prometheus.
- Sizing: ~10 Keeper entries per insert block (F §1.1). At the S5 scenario (25 chains × 10×) with ~1 insert/s per table family × ~10–20 families per cluster that is ~100–200 Keeper writes/s (DERIVED), still small for 3 dedicated nodes with fast local disks; alert on Keeper p99 latency > 10 ms and outstanding requests.

**Operator**
- **Altinity clickhouse-operator 0.27.x** (CHI + CHK, CHI can reference CHK by name since 0.27.0; F §1.9).
- The ClickHouse Inc. official operator (Apache-2.0, cert-manager required) is the named alternative. Revisit after it has ~12 months of releases.
- Plain StatefulSets (today) are rejected for replicated clusters: macros, remote_servers and Keeper wiring per replica are exactly what the operator automates.

**Other placement**
- Inter-AZ traffic is free (F §5.6), so replication across AZs adds no transfer cost.
- Stretched regions are never used (Option 4, F §1.1).

### 6.2 Backups

RECOMMENDATION (details in `storage-architecture.md` §6):
- native `BACKUP DATABASE pulse, pulse_evm, wt, ops ON CLUSTER home TO AzureBlobStorage('<conn>', 'ch-backups', 'home/{date}/{kind}-{id}')`, run by a Kubernetes CronJob as a dedicated `backup` identity;
- weekly full, daily and hourly incrementals (hourly only for hot facts and checkpoints);
- written to the **new** `stchbackup{env}` account with soft delete and versioning;
- monthly restore drill into the testing cluster with per-partition row-count parity.

FACT: incremental restores need the whole chain of prior backups (F §1.8), so each full starts a new chain.

The existing `clickhouse-backup` sidecar config (B §4.1) targets the same account as cold data. It is replaced, not revived.

### 6.3 Version alignment

- FACT: prod runs 24.8.14.39; staging and testing run Altinity 25.3.8 (D §6.3, B §4.1).
- RECOMMENDATION: one pinned version across all environments, chosen at Stage 0 as the current LTS that supports workload scheduling SQL and the replacing/`is_deleted` semantics used here.
- Testing results on 25.3 do not transfer to 24.8 today.
- Upgrade order: testing → staging → prod replica B → prod replica A.

---

## 7. Topology evolution and triggers

| Phase | Topology | What changes | Entry criterion / trigger | Exit criterion |
|---|---|---|---|---|
| **Today** | 1 node 24.8, one read-write user, no backup, slot-first `trades`, per-lane test ClickHouse for EVM | — | — | — |
| **Stage 0** (now, no new cluster) | same node | backups to separate account + first drill; system-log TTLs (3–7 d) everywhere; users per workload + chproxy; bundle detection moved behind a cached, bounded read (interim) then to `st-state`; per-mint stats/`min/max` switched to `mint_daily`; ATH to `mint_price_summary`; `wt.fills` slot bound; `creates(creator)` projection; version choice | ADR-012 triggers already fired: timeouts 0.23 % > 0.1 %, memory at limit, zero backups | SELECT CPU down ≥ 50 % (§1.2 ranks 1–5 = 88 % of execution time); timeouts < 0.05 %; restore drill passed |
| **Stage 2c** | same node (or replica pair if Stage 4 lands first) | `st-sink` writes `trades_v2`, rollups v2, `pulse_evm` (new key, with `holder_topn`, `bundles`, `ingest_checkpoints`, `sink_batches`, `sink_placements`) from the confirmed view with complete-height batches; one-time history copy with `legacy_event_id` and a no-replay boundary cursor; direct indexer writer retired after 7 d parity | Stage 2b log live | ledger parity (`event_id_xor = marker_xor`) for 7 d; per-partition parity `trades` vs `trades_v2` = 0 |
| **Stage 4** | 1 shard × 2 replicas + 3 Keeper, operator-managed, warm volume per replica, Parquet export monthly | **decision gate first: re-run ClickHouse Cloud buy-vs-build** (ops load vs cost); then Replicated engines via `ATTACH PARTITION FROM`; chproxy routes reads to B; version aligned; workload scheduling enabled | read timeouts > 0.1 % after Stage 0 fixes, **or** any read-induced insert failure, **or** Stage 5 (production EVM chain on the cluster) — whichever first | replica kill drill: reads continue, sink fails over, replication delay < 5 s |
| **Elephant cluster** (trigger) | second cluster `home-sol` for Solana; `home` keeps EVM families | registry `ch_cluster` change; `BACKUP`/`RESTORE` of `pulse` + sink cursor reset | sustained 6 h: merge CPU > 60 %, **or** max parts/partition > 50 % of `parts_to_throw_insert`, **or** insert p99 > 2 s, **or** disk > 70 %, **or** Solana > 60 % of cluster read CPU | parity after move; old DB dropped |
| **Regional read cluster** (trigger) | independent cluster in an edge region fed by its own sink consumer group, rollups + 30 d facts only | edge st-market reads local | ADR-007 edge trigger **and** proxied history reads p75 > 300 ms after CDN caching | — |
| **Shard one cluster** (last resort) | shard `home-sol` by token-hash range with `Distributed` for that DB only | — | Solana's hot set does not fit the largest node on its own cluster | — |

---

## 8. What we will not do (and the evidence)

| We will not | Because |
|---|---|
| Shard or add `Distributed` tables before a single chain outgrows the largest node on its own cluster | "re-sharding your dataset will require significant compute resources"; use the largest server first (F §1.2); writes are ~275 KB/s |
| Stretch a cluster or Keeper across regions | multi-region replication should stay within two-digit ms; Altinity: ≤ 20 ms for Keeper and write replicas; Frankfurt↔US-East is 94 ms (F §1.1) |
| Enable zero-copy replication on object disks | "not recommended for production use" (F §1.8) |
| Use lightweight `UPDATE`/`DELETE` for reorgs | Beta, meant for ≤ ~10 % of rows, too-many-parts risk, projections unused while patches exist (F §1.5) |
| Plan capacity on parallel replicas | experimental and "disabled with FINAL" (F §1.2) |
| Serve tx-by-signature or deep wallet history from fact scans at scale | ~60 disk I/Os per random signature lookup at Helius; they moved to RocksDB, p95 350 ms → 30 ms (E §2.9) |
| Write provisional or socket head-start rows | MVs cannot unfold; dedup token window is 1 h (F §1.3); ADR-009 |
| Plain-insert into warm-tier partitions, or insert non-live batches without a rollup rebuild | warm parts never merge; MVs fold every block (independent review C5, C7) |
| Use VersionedCollapsingMergeTree for facts | it cancels +1/−1 pairs but does not remove a replayed duplicate +1 (ADR-005 §6) |
| Cut sink batches at arbitrary cursors | same dedup token with different content is silently dropped (independent review C1) |
| Keep a per-lane test ClickHouse as the production shape | the `clickhouse-evm` separation is a deployment choice, not a code requirement (A §5c); production EVM lands in `pulse_evm` on the home cluster |
| Use the Kafka engine or ClickPipes as the sink | at-least-once, not scalable apart from the server; ClickPipes is Cloud-only (F §1.3) |
| Give any long-running service DDL or cross-workload credentials | today's shared read-write credential is how reads and writes contend (C §5) |

---

## 9. Capacity notes

**Memory:storage ratio**
- FACT: guidance is 1:30–1:50 for frequent access, 1:100–1:130 for high-volume/long-retention (F §1.2).
- DERIVED: 25-chain hot facts of 255–565 GiB (§1.4) need 5–19 GiB RAM at 1:30–1:50, well inside 64 GB per replica.

**Parts**
- FACT: `parts_to_delay_insert` 1000, `parts_to_throw_insert` 3000; today's worst partition has 293 parts on the blob volume (D §6.3).
- The trigger in §7 alerts at 50 % of the throw threshold.

**Partition count per replica**
- DERIVED: Solana hot facts daily × 210 d = 210 partitions.
- Every other table is monthly. Over 24 months that is 24 partitions per table, well inside 100–1,000 (F §1.7).

**Keeper load**
- FACT: ~10 entries per insert block (F §1.1).
- DERIVED: sink at 1 insert/s per table family × ~10 families × 10 entries ≈ 100 Keeper writes/s. Small for a 3-node ensemble with fast disks.
