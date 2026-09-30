# ClickHouse Production Architecture (target, 2026-09-30)

**Status:** PROPOSED. Design of record for the production ClickHouse data platform of the Solana trading terminal. Every design decision here is justified by a measurement in the companion audit `clickhouse-deep-audit-and-redesign-2026-09-30.md` (sections cited as `AUD §x`); this document is the implementable specification only.
**Supersedes:** `clickhouse-target-architecture-2026-09-18.md` (its bounding + rollup + batching decisions are kept; its "one tiered table" and "trades_recent" decisions are replaced).
**Scope:** cluster topology, canonical data model, DDL for every serving table and materialized view, ingestion contract, hot-to-cold movement, repair procedure, users and profiles, retention, observability contract, and the order of implementation. Code-level changes in `st-indexerd` / `st-api` are specified by behaviour, not by patch.

---

## 1. Design principles

1. **Sort for the reader.** Every fact table is keyed by the dimension 95 % of its bytes are filtered on (`mint`), never by the order the chain produced it (`AUD §F.1`).
2. **Small tables are point-read tables.** Anything under ~10 M rows that is read by key is tuned for that (`index_granularity` 512-1024, ≤ 3 parts), or it is not in ClickHouse's hot path at all (`AUD §D.3` families 13-18).
3. **Cold data is immutable and compact.** A partition reaches object storage once, as one part, sorted, and is only ever dropped. Tiering inside a table is not used (`AUD §E.2`, `§E.5`).
4. **No mutations on serving tables.** Corrections are new versions (`ReplacingMergeTree`) or new partitions (`REPLACE PARTITION`). `ALTER UPDATE`, lightweight `DELETE` and `DROP PARTITION`-then-reinsert are not used on anything a reader depends on (`AUD §E.4`).
5. **Every insert is idempotent.** A chunk carries a deterministic deduplication token; the table and every materialized-view target reject a replay (`AUD §M`).
6. **Derived data is derived from the nearest derived layer**, not from raw: candles 1m from 1s, 5m from 1m; counters from `mint_daily`; PnL from `trader_pnl_daily`. Raw trades are read only for the tape, bounded first-N-trade probes, the current day, and repairs.
7. **One writer per chain, lanes for readers.** All writes come from `st-indexerd` through one durable, back-pressured queue; all reads carry a lane user, a deadline, a memory cap and a shape id.
8. **Backups before DDL.** No structural change on prod without a restore-tested backup less than 24 h old.
9. **Observable by contract.** Batching cadence, part counts, merge amplification, dedup outcomes, phantom judgments and repair units are metrics with alerts, not log lines.

---

## 2. Topology

### 2.1 Milestone A (single node, what to build first)

```
                     Solana (Helius LaserStream gRPC, Processed) + finalized replay
                                        │
                                        ▼
                                  st-indexerd (writer)
                       durable writer queue (spill to local disk, tokens)
                                        │ HTTP :8123, user st_writer
                                        ▼
       ┌───────────────────────── clickhouse-0 (E4ps_v6, 4 vCPU / 32 GB, P20 512 GiB) ─────────────────────────┐
       │  disk default (local SSD)                          disk blob_cached (Azure Blob Hot + 45 GiB LRU)      │
       │  ┌───────────────────────────────┐                 ┌──────────────────────────────┐                   │
       │  │ trades_hot   (60 d, day part.) │  nightly copy   │ trades_cold  (13 mo, month)   │                   │
       │  │ transfers_hot (60 d)           │ ──────────────▶ │ transfers_cold (13 mo)        │                   │
       │  └───────────────┬───────────────┘                 └──────────────────────────────┘                   │
       │                  │ MVs                                                                                  │
       │  candles_1s ─▶ candles_1m ─▶ candles_5m ─▶ candles_15m ─▶ candles_1h        (AMT chain)                │
       │  mint_daily, trader_pnl_daily (+ p_by_trader), mint_price_summary            (AMT)                     │
       │  state tables (token_card, creates, coverage, holder_book_meta, graduations, cohorts, pools, ...)       │
       │  quarantine / quality (trades_unpriced, txs_undecodable, ingest_breaks, slot ledger, repair log)        │
       │  pulse.trades = Merge('pulse','^trades_(hot|cold)$')   pulse.transfers = Merge(... transfers_ ...)      │
       │  pulse_repair.*  (scratch copies for partition rebuilds)                                                │
       └────────────────────────────────────────────────────────────────────────────────────────────────────────┘
                 ▲ user st_interactive (st-api, ws, bots)        ▲ user st_background (indexer jobs, repair, ops rollup)
       backups: clickhouse-backup sidecar → Blob `ch-backups` nightly incremental (14 d) + weekly disk snapshot; Blob soft-delete + versioning on
```

### 2.2 Milestone B (add a replica when read availability becomes a product requirement)

Same tables converted to `Replicated*` engines, 3-pod ClickHouse Keeper, `clickhouse-1` on a second E4ps_v6 + P20; `st_interactive` reads go to the replica (`load_balancing=first_or_random`, fall back to the writer when `ReplicasMaxAbsoluteDelay > 30 s`); the writer stays single. No Distributed tables, no sharding. Sharding (by chain, never by mint) only with a second chain (`AUD §H`, option C).

---

## 3. Canonical data model

```
raw chain event ──decoder──▶ decoded event ──validator──▶ canonical trade | quarantine
                                                             │                 │
                                                             ▼                 ▼
                                         trades_hot / trades_cold        trades_unpriced (dust, exotic_quote)
                                         (one row per mint, slot,        txs_undecodable, programs_undecoded
                                          sig_hash, event_index;         creates_provisional
                                          latest ingest_version wins)
                                                             │
                              ┌──────────────────────────────┼──────────────────────────────┐
                              ▼                              ▼                              ▼
                        candle chain                  mint_daily / trader_pnl_daily     data-quality ledgers
                        1s→1m→5m→15m→1h               / mint_price_summary              slot_ledger, ingest_breaks,
                                                                                         phantom judgments, repair_log
```

Row identity and states a reader can see:

| State | Where it lives | How it is expressed |
|---|---|---|
| raw | not stored (gRPC frames are not spooled today; if replay-from-raw is ever needed, spool frames to Blob files, not to ClickHouse) | |
| valid | `trades_hot`/`trades_cold` | present, `is_deleted = 0` |
| invalid / unpriceable | `trades_unpriced` (`reason`), `txs_undecodable`, `programs_undecoded` | row in the quarantine table |
| duplicate | never visible: rejected by token at insert, or collapsed by `ReplacingMergeTree(ingest_version)`; readers use `FINAL` on bounded ranges or `LIMIT 1 BY` | metric `duplicate_keys_total{lane,outcome}` |
| forked (phantom) | tombstone version `is_deleted = 1` written after the finalized judgment; `slot_ledger.status = 'forked'` | `phantom_rows_total{judged,repaired}` |
| reprocessed / corrected | a newer `ingest_version` of the same key (raw); a `REPLACE PARTITION` for derived tables, logged in `ops.ch_repair_log` | |

Key: `(mint, slot, sig_hash, event_index)` where `sig_hash = cityHash64(signature)`. Uniqueness within a mint+slot at 64 bits has a collision probability below 1e-13/day at 20 M trades/day. `signature` stays as a column (tape, links).

Encodings: `mint`, `trader`, `creator`, `pool`, `owner`, `wallet` are `FixedString(32)` (raw 32-byte public keys; the application encodes/decodes base58 at the boundary). `signature` is `FixedString(64)`. If the application cannot switch in one step, keep `String` for the first cut and change the encoding in a later rebuild; the key order is what matters (`AUD §C.4`).

---

## 4. DDL

All DDL is for milestone A (non-replicated). For milestone B replace `ReplacingMergeTree(...)` with `ReplicatedReplacingMergeTree('/clickhouse/tables/{shard}/{database}/{table}', '{replica}', ...)` and likewise for `AggregatingMergeTree`.

### 4.1 `pulse.trades_hot`

```sql
CREATE TABLE pulse.trades_hot
(
    block_time              DateTime64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
    slot                    UInt64               CODEC(Delta, ZSTD(1)),
    mint                    FixedString(32)      CODEC(ZSTD(1)),
    sig_hash                UInt64               CODEC(ZSTD(1)),
    event_index             UInt16               CODEC(T64, ZSTD(1)),
    tx_index                UInt32 DEFAULT 4294967295 CODEC(T64, ZSTD(1)),
    signature               FixedString(64)      CODEC(ZSTD(1)),
    trader                  FixedString(32)      CODEC(ZSTD(1)),
    creator                 FixedString(32)      CODEC(ZSTD(1)),
    pool                    FixedString(32) DEFAULT '' CODEC(ZSTD(1)),
    side                    Enum8('buy' = 1, 'sell' = 2),
    venue                   LowCardinality(String),
    ix_name                 LowCardinality(String),
    sol_amount_lamports     UInt64 CODEC(T64, ZSTD(1)),
    token_amount_raw        UInt64 CODEC(T64, ZSTD(1)),
    token_decimals          UInt8,
    token_decimals_known    UInt8,
    token_decimals_authority UInt8,
    token_decimals_source   LowCardinality(String),
    fee_lamports            UInt64 CODEC(T64, ZSTD(1)),
    creator_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    buyback_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    network_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    counted_tip_lamports    UInt64 CODEC(T64, ZSTD(1)),
    router_fee_gross_lamports UInt64 CODEC(T64, ZSTD(1)),
    is_mayhem               UInt8,
    virtual_sol_reserves    UInt64 CODEC(Delta, ZSTD(1)),
    virtual_token_reserves  UInt64 CODEC(Delta, ZSTD(1)),
    real_sol_reserves       UInt64 CODEC(Delta, ZSTD(1)),
    real_token_reserves     UInt64 CODEC(Delta, ZSTD(1)),
    quote_mint              FixedString(32) DEFAULT '' CODEC(ZSTD(1)),
    quote_amount_raw        UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    quote_decimals          UInt8  DEFAULT 0,
    quote_virtual_reserve_raw UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_real_reserve_raw  UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_usd               Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    sol_usd                 Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    quote_path              LowCardinality(String) DEFAULT '',
    quote_trust             LowCardinality(String) DEFAULT '',
    pre_price_sol           Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    post_price_sol          Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    ohlc_side_pool          UInt8 DEFAULT 0,
    ohlc_main               UInt8 DEFAULT 2,
    lane                    LowCardinality(String),                  -- live | gap_heal | history_walk | ...
    ingest_version          UInt64,                                  -- (writer_epoch << 32) | chunk_seq ; monotonic per writer
    is_deleted              UInt8 DEFAULT 0,                         -- tombstone for forked-out rows
    ingest_time             DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(DoubleDelta, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (mint, slot, sig_hash, event_index)
PRIMARY KEY (mint, slot)
SETTINGS index_granularity = 8192,
         non_replicated_deduplication_window = 10000,
         ttl_only_drop_parts = 1,
         min_age_to_force_merge_seconds = 3600,
         min_age_to_force_merge_on_partition_only = 1,
         max_suspicious_broken_parts = 1000;
-- No TTL: the nightly hot->cold job owns the DROP PARTITION after a verified copy (section 6).
-- No skipping indexes: idx_mint is redundant under this key; idx_trader is replaced by trader_pnl_daily.p_by_trader.
```

`PRIMARY KEY (mint, slot)` shorter than the sort key halves primary-key memory; `sig_hash`/`event_index` remain in the sort key for dedup and deterministic ordering.

### 4.2 `pulse.trades_cold`

```sql
CREATE TABLE pulse.trades_cold AS pulse.trades_hot
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, sig_hash, event_index)
PRIMARY KEY (mint, slot)
TTL toDateTime(block_time) + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 16384,
         storage_policy = 'blob_only',
         ttl_only_drop_parts = 1;
-- No materialized views are attached to trades_cold: rows were folded when they were hot.
```

Storage policy `blob_only` = single volume on disk `blob_cached`. Parts are written locally by the copy job into a same-schema staging table on `default`, optimized to one part per month partition, then `MOVE PARTITION ... TO TABLE pulse.trades_cold`? Moving across storage policies is not allowed; instead the staging table shares the `blob_only` policy and `ATTACH PARTITION ... FROM` is used (section 6).

### 4.3 Reader view

```sql
CREATE TABLE pulse.trades AS pulse.trades_hot ENGINE = Merge('pulse', '^trades_(hot|cold)$');
```

Readers keep `FROM pulse.trades`; ClickHouse pushes `WHERE mint = ...` and the partition predicate into both members. Readers that must never touch Blob (interactive lane) add `AND block_time >= now() - INTERVAL 60 DAY` or read `trades_hot` directly.

### 4.4 `pulse.transfers_hot` / `pulse.transfers_cold` / `pulse.transfers`

Same pattern; columns as today (`block_time, slot, sig_hash, event_index, mint, from_owner, to_owner, amount_raw, kind, venue, source, lane, ingest_version, is_deleted`), key `(mint, slot, sig_hash, event_index)`, hot 60 d day partitions, cold 13 months.

### 4.5 Candle chain

```sql
CREATE TABLE pulse.candles_1s
(
    mint    FixedString(32),
    ts      DateTime CODEC(DoubleDelta, ZSTD(1)),
    open    AggregateFunction(argMin, Float64, Tuple(UInt64, UInt32, UInt16)),   -- (slot, tx_index, event_index)
    high    SimpleAggregateFunction(max, Float64),
    low     SimpleAggregateFunction(min, Float64),
    close   AggregateFunction(argMax, Float64, Tuple(UInt64, UInt32, UInt16)),
    vol_sol   SimpleAggregateFunction(sum, Float64),
    vol_token SimpleAggregateFunction(sum, Float64),
    trades  SimpleAggregateFunction(sum, UInt64),
    buys    SimpleAggregateFunction(sum, UInt64),
    sells   SimpleAggregateFunction(sum, UInt64)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMMDD(ts)
ORDER BY (mint, ts)
TTL ts + INTERVAL 30 DAY DELETE
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000;

-- fed from trades_hot; price/eligibility expressions are the ones in the current candles_1s_mv (0125/0127 main-pool rule)
CREATE MATERIALIZED VIEW pulse.candles_1s_mv TO pulse.candles_1s AS
SELECT mint, toStartOfSecond(block_time) AS ts,
       argMinIfState(price_sol, (slot, tx_index, event_index), ohlc_eligible) AS open,
       maxIf(price_sol, ohlc_eligible) AS high,
       minIf(price_sol, ohlc_eligible) AS low,
       argMaxIfState(price_sol, (slot, tx_index, event_index), ohlc_eligible) AS close,
       sum(sol_amount_lamports / 1e9) AS vol_sol,
       sum(token_amount_raw / pow(10, effective_decimals)) AS vol_token,
       count() AS trades, countIf(side = 'buy') AS buys, countIf(side = 'sell') AS sells
FROM pulse.trades_hot
WHERE is_deleted = 0
GROUP BY mint, ts;   -- price_sol / effective_decimals / ohlc_eligible: reuse the exact expressions of the current MV body

CREATE TABLE pulse.candles_1m  AS pulse.candles_1s ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts) TTL ts + INTERVAL 13 MONTH DELETE SETTINGS index_granularity = 4096, ttl_only_drop_parts = 1;
CREATE TABLE pulse.candles_5m  AS pulse.candles_1m;
CREATE TABLE pulse.candles_15m AS pulse.candles_1m;
CREATE TABLE pulse.candles_1h  AS pulse.candles_1m;

CREATE MATERIALIZED VIEW pulse.candles_1m_mv TO pulse.candles_1m AS
SELECT mint, toStartOfMinute(ts) AS ts,
       argMinMergeState(open) AS open, max(high) AS high, min(low) AS low, argMaxMergeState(close) AS close,
       sum(vol_sol) AS vol_sol, sum(vol_token) AS vol_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells
FROM pulse.candles_1s GROUP BY mint, ts;
CREATE MATERIALIZED VIEW pulse.candles_5m_mv  TO pulse.candles_5m  AS SELECT mint, toStartOfInterval(ts, INTERVAL 5 MINUTE)  AS ts, argMinMergeState(open) AS open, max(high) AS high, min(low) AS low, argMaxMergeState(close) AS close, sum(vol_sol) AS vol_sol, sum(vol_token) AS vol_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM pulse.candles_1m GROUP BY mint, ts;
CREATE MATERIALIZED VIEW pulse.candles_15m_mv TO pulse.candles_15m AS SELECT mint, toStartOfInterval(ts, INTERVAL 15 MINUTE) AS ts, argMinMergeState(open) AS open, max(high) AS high, min(low) AS low, argMaxMergeState(close) AS close, sum(vol_sol) AS vol_sol, sum(vol_token) AS vol_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM pulse.candles_5m GROUP BY mint, ts;
CREATE MATERIALIZED VIEW pulse.candles_1h_mv  TO pulse.candles_1h  AS SELECT mint, toStartOfHour(ts) AS ts, argMinMergeState(open) AS open, max(high) AS high, min(low) AS low, argMaxMergeState(close) AS close, sum(vol_sol) AS vol_sol, sum(vol_token) AS vol_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM pulse.candles_15m GROUP BY mint, ts;
```

Read mapping (14 API resolutions): `1S` from `candles_1s`; `5S/15S/30S` = `GROUP BY toStartOfInterval` over `candles_1s`; `1` from `candles_1m`; `3` over `candles_1m`; `5` from `candles_5m`; `15` from `candles_15m`; `30` over `candles_15m`; `60` from `candles_1h`; `240/360/720/1440` over `candles_1h`. The open bucket (ts ≥ now − interval) is never read from ClickHouse: the indexer's per-mint live bar (already published as `live_bars` over WS/Redis) is the source; the API stitches it in front of the closed buckets.

### 4.6 Rollups

```sql
CREATE TABLE pulse.mint_daily
(
    mint FixedString(32), day Date,
    min_slot SimpleAggregateFunction(min, UInt64), max_slot SimpleAggregateFunction(max, UInt64),
    first_sig AggregateFunction(argMin, FixedString(64), Tuple(UInt64, UInt32, UInt16)),
    first_time AggregateFunction(argMin, DateTime64(3,'UTC'), Tuple(UInt64, UInt32, UInt16)),
    last_sig  AggregateFunction(argMax, FixedString(64), Tuple(UInt64, UInt32, UInt16)),
    last_price AggregateFunction(argMax, Float64, Tuple(UInt64, UInt32, UInt16)),
    trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
    priced_trades SimpleAggregateFunction(sum, UInt64), priced_buys SimpleAggregateFunction(sum, UInt64), priced_sells SimpleAggregateFunction(sum, UInt64),
    vol_lamports SimpleAggregateFunction(sum, UInt64), fees_lamports SimpleAggregateFunction(sum, UInt64),
    exec_fee_lamports SimpleAggregateFunction(sum, UInt128),           -- the executed-fee formula of trade_backfill.rs folded at write
    exec_fee_inflated SimpleAggregateFunction(max, UInt8),
    uniq_traders AggregateFunction(uniqCombined64, FixedString(32))
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day) ORDER BY (mint, day)
TTL day + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 1024, min_age_to_force_merge_seconds = 600, min_age_to_force_merge_on_partition_only = 1, non_replicated_deduplication_window = 10000;

CREATE TABLE pulse.trader_pnl_daily
(
    mint FixedString(32), trader FixedString(32), day Date,
    buy_lamports SimpleAggregateFunction(sum, UInt64), sell_lamports SimpleAggregateFunction(sum, UInt64),
    buy_tokens_raw SimpleAggregateFunction(sum, UInt64), sell_tokens_raw SimpleAggregateFunction(sum, UInt64),
    buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
    first_trade SimpleAggregateFunction(min, DateTime), last_trade SimpleAggregateFunction(max, DateTime),
    PROJECTION p_by_trader (SELECT * ORDER BY (trader, day, mint))
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day) ORDER BY (mint, trader, day)
TTL day + INTERVAL 90 DAY DELETE
SETTINGS index_granularity = 4096, non_replicated_deduplication_window = 10000;

CREATE TABLE pulse.mint_price_summary (mint FixedString(32), ath_high SimpleAggregateFunction(max, Float64), first_ts SimpleAggregateFunction(min, DateTime), last_ts SimpleAggregateFunction(max, DateTime))
ENGINE = AggregatingMergeTree PARTITION BY tuple() ORDER BY mint
SETTINGS index_granularity = 1024, min_age_to_force_merge_seconds = 600;
```

MVs `mint_daily_mv`, `trader_pnl_daily_mv`, `mint_price_summary_mv` read `FROM pulse.trades_hot WHERE is_deleted = 0` with today's bodies plus the new columns. Rollup semantics for readers: `mint_daily` is authoritative for every day before today; today is served from `mint_daily` plus a bounded raw read of `trades_hot WHERE mint = ? AND block_time >= today()` only when the rollup is more than 60 s behind the writer watermark. The gate/ledger machinery of the current program (`mint_daily_backfill_ledger`, fold confirm, repair cells) is kept for day-level parity but its raw fallback becomes the exception path, not the default (`AUD §F.3` families 1-8).

### 4.7 Holder state

```sql
CREATE TABLE pulse.holder_state
(
    mint FixedString(32), owner FixedString(32), balance_raw UInt64, slot UInt64, boot_epoch UInt32,
    ver UInt64, source LowCardinality(String), writer_epoch UInt64 DEFAULT 0, is_deleted UInt8 DEFAULT 0,
    ingest_time DateTime64(3,'UTC') MATERIALIZED now64(3)
)
ENGINE = ReplacingMergeTree(ver, is_deleted)
PARTITION BY cityHash64(mint) % 32
ORDER BY (mint, owner)
TTL toDateTime(ingest_time) + INTERVAL 7 DAY DELETE WHERE balance_raw = 0
SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 1000;
-- nightly: OPTIMIZE TABLE pulse.holder_state PARTITION <p> FINAL for the 3 partitions with the highest count()/uniq ratio
```

### 4.8 State / lookup tables

`token_card`, `creates`, `coverage`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools`, `dex_checked`, `exec_fee_inflated`, `mint_price_summary`: keep engine (`ReplacingMergeTree(ver)`) and sort keys, `PARTITION BY tuple()`, and rebuild with:

```sql
SETTINGS index_granularity = 512,              -- 1024 for tables > 3 M rows
         min_age_to_force_merge_seconds = 300,
         min_age_to_force_merge_on_partition_only = 1
```
Text-heavy columns (`creates.uri/name/symbol`, `cohorts.detail`) get `CODEC(ZSTD(3))`. `creates` keeps `p_by_creator` and gains `PROJECTION p_by_slot (SELECT mint, slot, venue, block_time ORDER BY (slot, mint))` for the slot-window paging reader. The indexer serves its own 220k/day `coverage` and 124k/day `creates` lookups from its in-process/Redis cache; ClickHouse is the durable copy.

### 4.9 Quarantine and quality tables

```sql
-- trades_unpriced: mint first (every reader filters mint), reason second
ORDER BY (mint, reason, slot, sig_hash, event_index)  PARTITION BY toYYYYMMDD(block_time)  TTL 30 DAY

-- txs_undecodable becomes append-only; claims are a ledger, not a mutation
CREATE TABLE pulse.txs_undecodable_claims (venue LowCardinality(String), window_start DateTime64(3,'UTC'), claimed_by String, claimed_at DateTime64(3,'UTC'), outcome LowCardinality(String))
ENGINE = ReplacingMergeTree(claimed_at) ORDER BY (venue, window_start);
-- claim = INSERT; read = SELECT ... ORDER BY claimed_at DESC LIMIT 1 BY venue, window_start

-- slot ledger (replaces the sampled J7 judgment): one row per slot, every slot judged by the finalized replay
CREATE TABLE pulse.slot_ledger (slot UInt64, expected UInt32, landed UInt32, status Enum8('pending'=0,'ok'=1,'missing'=2,'forked'=3,'written_off'=4), judged_at DateTime, ver UInt64)
ENGINE = ReplacingMergeTree(ver) PARTITION BY intDiv(slot, 1000000) ORDER BY slot TTL judged_at + INTERVAL 30 DAY DELETE;

-- ops.ch_repair_log
CREATE TABLE ops.ch_repair_log (ts DateTime, table LowCardinality(String), unit String, reason LowCardinality(String), rows_before UInt64, rows_after UInt64, duration_ms UInt32, actor LowCardinality(String), outcome LowCardinality(String))
ENGINE = MergeTree PARTITION BY toYYYYMM(ts) ORDER BY (ts, table);
```

`watermark` (5 rows, 16k inserts/day today) moves to Redis; if it must stay, one insert per 30 s. `slot_expected` moves to month partitions.

---

## 5. Ingestion contract (st-indexerd)

| Rule | Specification |
|---|---|
| Queue | one durable writer queue per process: in-memory ring (100k) backed by a bounded local spill file per lane (2 GiB); producers block ≤ 2 s then spill; nothing is dropped; `st_indexer_writer_spilled_rows_total{lane}` and `st_indexer_writer_queue_fill_ratio` are emitted |
| Batching | live trades lane: flush at `rows ≥ 20,000` or `age ≥ 5 s`; state tables: `age ≥ 10 s`; ledgers: `age ≥ 30 s`; the env values are asserted at boot and the cadence is exported as `st_indexer_ch_flush_reason_total{table,reason}` with the alert `ClickHouseFlushContract` (`AUD §P.2`) |
| Token | every INSERT sets `insert_deduplication_token = '<writer_epoch>:<lane>:<chunk_seq>'`; `chunk_seq` is durable in the lane cursor before the INSERT is sent; a retry or a replay after restart re-sends the same bytes with the same token |
| Server | `deduplicate_blocks_in_dependent_materialized_views = 1` in the writer profile; `non_replicated_deduplication_window = 10000` on every target of an MV |
| Version | `ingest_version = (writer_epoch << 32) | chunk_seq`; a re-decode of an existing key writes a higher version; forked-out rows get a tombstone version with `is_deleted = 1` |
| Lanes | `lane` column on every row; `log_comment = 'writer=<lane> table=<t> chunk=<seq>'`; old-partition rows (older than the hot window) are written to a day-scoped staging partition and attached to `trades_cold` by the nightly job, never to `trades_hot` |
| Timeouts | INSERT `send_timeout 30 s`, `receive_timeout 120 s`; server `http_receive_timeout 180 s`; 3 retries with the same token, then spill |
| Deploy | preStop: stop consuming → flush every lane → persist cursors → exit; readiness gate on the new pod until its cursors are loaded; `ST_RESUME_FROM_SLOT` retired once tokens make replay idempotent |
| Forks | keep Processed for latency; the finalized replay judges every slot (`slot_ledger`), a forked slot's rows get tombstones within ~3 min, affected candle/rollup cells are queued for repair (section 7) |
| Client | one `clickhouse` client per process with a pool; writer user `st_writer` (profile below); no `async_insert` |

---

## 6. Hot → cold movement (nightly job, `st_background`)

```sql
-- for day D = today - 61 (run at 03:00 UTC, one day per run, oldest first if behind)
-- 1. build the month's staging partition on the blob_only policy
INSERT INTO pulse.trades_cold_staging          -- CREATE TABLE ... AS pulse.trades_cold (same policy, same key)
SELECT * FROM pulse.trades_hot WHERE toYYYYMMDD(block_time) = D
SETTINGS max_threads = 2, max_insert_threads = 1, optimize_on_insert = 1;
-- 2. parity
SELECT count(), uniqExact(mint, slot, sig_hash, event_index) FROM pulse.trades_hot WHERE toYYYYMMDD(block_time) = D;
SELECT count(), uniqExact(mint, slot, sig_hash, event_index) FROM pulse.trades_cold_staging WHERE toYYYYMMDD(block_time) = D;
-- 3. once the month M is complete in staging (all its days copied): one part, then attach
OPTIMIZE TABLE pulse.trades_cold_staging PARTITION M FINAL;
ALTER TABLE pulse.trades_cold ATTACH PARTITION M FROM pulse.trades_cold_staging;   -- same policy, metadata-only
-- 4. drop the hot days of that month only after step 3 succeeded and the Merge view shows equal counts
ALTER TABLE pulse.trades_hot DROP PARTITION D;   -- for each day of M
```

Until a month is complete, its days live in `trades_cold_staging` and the `Merge` view includes it: `Merge('pulse', '^trades_(hot|cold|cold_staging)$')`. Rows older than 60 days that arrive late (history walks) go to `trades_cold_staging` directly through the writer's old-partition lane and are folded into the month at the next attach; a month already attached receives late rows as a small second part (accepted: bounded by the history-walk volume, compacted by a quarterly `OPTIMIZE PARTITION FINAL`).

Blob dust cleanup for the existing tables: `OPTIMIZE TABLE pulse.trades PARTITION <p> FINAL` per partition with > 20 parts (works on the cold volume despite `prefer_not_to_merge`, as recorded in July), or simply let Phase 3 of the migration rebuild everything into `trades_cold`.

---

## 7. Repair procedure (all derived tables)

```
unit = (table, partition) — day for candles_1s/candles_1m(hot months)/trades_hot; month for cold and rollups
1. INSERT INTO pulse_repair.<table> SELECT <the table's MV body> FROM pulse.trades[_hot|_cold] WHERE <partition> AND is_deleted = 0
   (st_background, max_threads 1, max_execution_time 1800, priority 10, one unit at a time, never during the nightly copy)
2. verify: count() and sum(trades)/sum(vol_sol) parity within the tolerance the trust verifier already uses; sampled key diff
3. ALTER TABLE pulse.<table> REPLACE PARTITION <p> FROM pulse_repair.<table>
4. for the candle chain: repair finest to coarsest (1s → 1m → 5m → 15m → 1h), each from the repaired finer rung
5. INSERT INTO ops.ch_repair_log (...)
```
Triggers: `slot_ledger.status = 'forked'` or `'missing'` resolved (phantom / late rows), MV formula change (versioned MV + rebuild of the affected window), rollup drift detected by the fold-confirm parity. Single-cell rollup drift (one mint, one day) is patched in the serving cache and batched into the next partition rebuild; it is never fixed by `DELETE`/`UPDATE`.

---

## 8. Users, profiles, server settings

```xml
<profiles>
  <default>   <!-- nobody runs on it; constraints keep "=0" out -->
    <max_execution_time>600</max_execution_time> <max_memory_usage>4000000000</max_memory_usage>
    <max_concurrent_queries_for_user>56</max_concurrent_queries_for_user>
    <cancel_http_readonly_queries_on_client_close>1</cancel_http_readonly_queries_on_client_close>
    <constraints><max_execution_time><min>1</min><max>1800</max></max_execution_time><max_memory_usage><max>4500000000</max></max_memory_usage></constraints>
  </default>
  <st_writer>
    <deduplicate_blocks_in_dependent_materialized_views>1</deduplicate_blocks_in_dependent_materialized_views>
    <max_insert_block_size>1048576</max_insert_block_size> <max_execution_time>300</max_execution_time>
  </st_writer>
  <st_interactive> <!-- as today: 30 s, 1.5 GB, 40 M rows, 2 GiB, 24 concurrent, priority 1, throw --> </st_interactive>
  <st_background>  <!-- as today: 300 s (1800 for repair), 400 MB (2 GB for repair), 120 M rows, 1 thread, priority 10, cache-bypass --> </st_background>
</profiles>
<users>
  <st_writer profile="st_writer"/> <st_interactive profile="st_interactive"/> <st_background profile="st_background"/> <ops_mcp_ro readonly="2"/>
</users>
```
Server: `max_server_memory_usage_to_ram_ratio 0.75` (24 GB on the 32 GB node; the pod limit rises to 28 Gi so page cache is not charged against the ClickHouse cap), `mark_cache_size 1 GiB` (after the re-sort the mark set is ~4x smaller), `background_pool_size 16`, `background_merges_mutations_concurrency_ratio 2`, `processors_profile_log` disabled, `query_log` TTL 14 d, `part_log` 14 d, `text_log` 7 d.

Storage: keep `hot_cold` for the transition only; new tables use `default` (hot) or `blob_only` (cold) explicitly; Blob cache 45 GiB, `read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1` in `st_background`.

---

## 9. Retention

| Table | Hot | Cold | Delete |
|---|---|---|---|
| trades / transfers | 60 d (day partitions) | 13 mo (month partitions, Blob) | > 13 mo `DROP PARTITION` |
| candles_1s | 30 d | | TTL |
| candles_1m / 5m / 15m / 1h | 13 mo | | TTL |
| mint_daily, mint_price_summary | 13 mo / forever | | TTL / none |
| trader_pnl_daily (+ projection) | 90 d | | TTL |
| holder_state | forever (non-zero), 7 d (zero balance) | | TTL |
| trades_unpriced, txs_undecodable, programs_undecoded | 30 d | | TTL |
| state tables | forever | | none |
| slot_ledger, ingest_breaks | 30 d / 90 d | | TTL |
| system logs | 14 / 14 / 7 d | | TTL |
| backups | 14 daily incrementals in `ch-backups`; 4 weekly disk snapshots; Blob soft-delete 14 d + versioning | | |

---

## 10. Observability contract (summary; full metric and alert list in `AUD §P`)

- Ingestion: inserts, rows, duration, flush reason, queue fill, spilled, dropped, dedup outcome, per table and lane.
- Storage: parts and bytes per table/disk, max parts per partition, disk used/available, Blob cache size and hit ratio.
- Merges: active merges, merged rows/bytes, write amplification per table per hour, mutation backlog (must be 0).
- Queries: QPS, p50/p95/p99 per lane and shape, read rows/bytes, memory, timeouts and limit kills per shape.
- Data quality: missing slots, forked slots, phantom rows (judged/repaired), duplicate keys, rollup-vs-raw disagreement, candle missing buckets, late rows by age bucket, repair units.
- Alerts: disk > 70/80 %, disk busy > 70 %, parts/partition > 150, new-part rate > 2x baseline, merge backlog, mutation backlog > 0, insert p95 > 500 ms, insert failures, spill/drop > 0, flush contract, timeouts > 100/h, interactive p95 > 250 ms / p99 > 2 s, memory > 90 % of cap, merge OOM, readonly rejections, parse errors, Blob errors > 1 %, backup age > 26 h, missing/forked slots unrepaired, gate shut, deadman.

---

## 11. Implementation order (detail and rollback per phase in `AUD §S`)

0. Backups deployed and restore-tested; observability additions live; before-benchmark taken.
1. Flags and small-table rebuilds: cancel-on-close, lane users, fix the Code-164 caller and the parse-error insert, fee-gate repair, ATH summary backfill, background lane for the lifetime refresh and classifier, small tables at granularity 512 with forced merges, log hygiene, stop the Blob re-seed.
2. Ingestion contract: tokens, MV dedup, cadence tiers, contract alert, preStop drain, spill queue, INSERT timeouts.
3. Trades storage: `trades_cold` filled month by month (oldest first), `trades_hot` filled day by day, ≤ 2 min writer pause for the rename + MV re-attach, `Merge` view, 7-day retention of the old table.
4. Candle chain and rollup extensions, trader projection, drop `idx_trader`/`idx_mint`, claim ledger instead of mutations, partition-swap repair job.
5. Nightly hot→cold job, TTLs, transfers split, dust compaction.
6. Replica + Keeper (only when read availability is required).
7. Decommission old objects.

Validation gates between phases are the "after" columns of `AUD §T`.
