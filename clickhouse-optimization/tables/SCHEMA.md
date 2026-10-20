# Stage S · Schema review (target DDL for every REDESIGN table)

**Unit:** S Schema review · **Opened / written:** 2026-10-02 · **Server:** `clickhouse-0` 24.8.14.39 (prod `franktrench-production`, database `pulse` is `Atomic`) · **Code:** `solana-terminal` `origin/dev` = `d8e645ea3` (fetched 2026-10-02 ~12:15 UTC), read-only · **Nothing was changed on production.**

## Method

1. **Inputs.** `00-plan.md` (Stage S, 12-question checklist), `tables/INVENTORY.md` + the 24 table cards (current DDL, `system.columns` sizes, writes, reads), `queries/CATALOGUE.md` + the 27 query cards (who reads what, EXPLAIN), `final-production-clickhouse.md` §G (starting hypothesis), `evidence/2026-10-01-verification/verify-review-experiments.md` (ft-1 T1-T6), `TELEMETRY.md`.
2. **Production reads (2026-10-02 12:15-13:40 UTC)** via `kubectl --context franktrench-production-admin … clickhouse-client --readonly 1`, one statement at a time, every scan bounded (the `20261001` day partition of `trades`, single-partition small tables, or a base58 key prefix range). The statements and their answers are quoted in the section that uses them (marked **[P#]**).
3. **Codec / layout lab (new evidence, this unit).** The exact prod binary (`clickhouse-common-static-24.8.14.39`, same build as prod) was run locally as `clickhouse local`. Bounded samples were exported from prod with read-only `SELECT … FORMAT Native` (gzip + base64 over `kubectl exec`; kubectl websocket drops truncated several first attempts, every file used here was re-validated by `SELECT count() FROM file(…, Native)`):

   | sample | bound | rows |
   |---|---|---|
   | `trades` | `toYYYYMMDD(block_time)=20261001 AND cityHash64(mint)%16=0` | 1,053,559 |
   | `transfers` | same day, `%16` | 249,131 |
   | `trades_unpriced` | same day, `%4` | 240,195 |
   | `holder_state` | `mint >= '2' AND mint < '3'` | 8,424,555 |
   | `trader_pnl_daily` | `mint >= '2' AND mint < '3'` | 8,751,117 |
   | `slot_expected` | `toYYYYMMDD(flushed_at)=20261001` | 319,803 |
   | `txs_undecodable`, `ingest_breaks` | whole table | 18,231 / see card |
   | `creates`, `holder_book_meta`, `token_card`, `holder_snapshots`, `wallet_links`, `mint_daily`, `wt.*` | key prefix `'A'…'AG'` (cohorts `'A'…'A8'`) | per card |
   | `coverage`, `graduations` | `mint >= 'A' AND mint < 'B'` | 146,344 / 19,779 |

   Candle and `mint_daily` **states** were re-derived locally by running the prod MV bodies (`system.tables.as_select` of `candles_1s_mv` and `mint_daily_mv`, `FROM pulse.trades` → the trades sample), because exported `AggregateFunction` columns arrived truncated; this reproduces the exact state bytes the MVs write.
   For each table: the **current DDL** (as on prod, minus storage policy) and one or more **target variants** were filled from the same sample, `OPTIMIZE … FINAL`ed, and compared on `system.parts.bytes_on_disk / rows` and `system.columns.data_compressed_bytes`. A one-day sample understates locality for month-partitioned mint-first tables (fewer rows per mint per granule), so the gains below are **lower bounds**; the prod projection scales the sample ratio onto today's measured B/row.
4. **DDL check.** Every standalone target `CREATE TABLE` in the cards (24 statements) was executed on the local 24.8.14.39 build and created without error; `candles_1m_v2` and `wt.fills_v2` are `AS` variants of checked tables.
5. **Rows-per-read arithmetic** is index arithmetic (ft-1 T1, verified): a key-prefix read costs one granule per active part whose key range covers the key, so **rows/read ≈ parts touched × index_granularity** for point reads, and (parts touched × granules matched) for ranges.

Labels: **[P#]** prod measurement, **[L#]** local lab on prod samples, **[T#]** ft-1 experiment (verify-review-experiments.md), **UNKNOWN** + the experiment that settles it.

Index of measurements:
- **[P1]** `SELECT as_select FROM system.tables WHERE database='pulse' AND engine='MaterializedView'` (the 6 MV bodies).
- **[P2]** `trades` partition `20261001` (20,604,188 rows): value ranges (`max(slot)` 452,442,275; `max(event_index)` 28,003; `tx_index` sentinel 0 rows, max 3,591; `writer_epoch` 6 values 1,048,613-1,048,618; `quote_*_reserve_raw` max 2.39e16 / 1.58e16; `real_sol_reserves` max 2^63 and `virtual_sol_reserves` max 1.76e19 = decode artefacts, see Open observations), cardinalities (side 2, ix_name 29, venue 23, quote_path 488, quote_mint 435, pool empty 27.5 %, quote_mint empty 89.8 %, signature length 86-88), and ordinal ties (`GROUP BY mint, slot, event_index`: 11,719,239 groups, 3,826,475 with > 1 signature covering 12,711,424 rows).
- **[P3]** `tx_index` sentinel share by month on local partitions: 202608 100 %, 202609 95.2 %, 202610 0 %.
- **[P4]** since 2026-08-07: `max(event_index)` 28,003, `max(tx_index)` 4,844, `max(slot)` 452,608,524.
- **[P5]** `query_log` last hour: 783/783 `trades` inserts carry `insert_deduplication_token` and `deduplicate_blocks_in_dependent_materialized_views=1`.
- **[P6]** `system.parts` per partition for `mint_daily`, `trader_pnl_daily`, `quote_price_log`, `slot_expected`.
- **[P7]** top 4 query families per table, 24 h, `system.query_log` (text, calls, rows/call) — quoted in each card.
- **[P8]** `ingest_breaks`: kinds × status, version/detected_at stability; `txs_undecodable` parts and outcomes.
- **[P9]** `query_log` 24 h, SELECTs containing `lower(symbol)`: 17 calls, all on `token_card`, 2,708,870 rows/call; `system.data_skipping_indices` sizes (trades idx_trader 489.1 MiB, idx_mint 58.3 MiB; token_card 2.37 + 10.02 MiB; creates 2.42 + 0.52 MiB).
- **[P10]** parity on 32,839 mints `'A'…'AG'`: `mint_price_summary.first_ts` vs `argMinMerge(mint_daily.first_time)`: equal within 1 s 89.4 %, mint_daily earlier 10.5 %, later 0.07 %.
- **[P0]** `SELECT version()` = 24.8.14.39; `system.databases.engine` for `pulse` = Atomic (EXCHANGE TABLES is available).
- **[L1]** trades (7 variants), **[L2]** transfers, **[L3]** candles_1s / candles_1m / mint_daily (re-derived through the prod MV bodies), **[L4]** holder_state (incl. `is_deleted MATERIALIZED` + `OPTIMIZE FINAL CLEANUP`), **[L5]** coverage, graduations, **[L6]** creates, holder_book_meta, **[L7]** token_card, cohorts, **[L8]** trader_pnl_daily (+ projection), **[L9]** trades_unpriced, slot_expected, txs_undecodable, **[L10]** holder_snapshots, wallet_links, pools, quote_price_log, fee_claims, programs_undecoded, ingest_breaks, wt.fills, wt.token_identity, mint_daily prefix sample. Lab scripts: session scratchpad (`lab/*.sql`), reproducible from the samples above.

---

## Cross-table decisions (made once; every table section applies them)

### X1. The shared ordinal for candles and `mint_daily`

**Decision:** one expression, typed `Tuple(UInt64, Int32)`, used by `candles_1s_mv`, `mint_daily_mv`, `mint_daily_backfill_mv` and every new `argMin/argMax` column:

```sql
(if(block_time >= toDateTime64('2026-08-25 00:00:00', 3, 'UTC'),
    slot * 1073741824 + if(slot >= 451719008 AND tx_index < 1073741824, tx_index, bitAnd(cityHash64(signature), 1073741823)),
    slot),
 event_index) AS ord
```

This is **exactly** today's `candles_1s_mv` expression (read from `system.tables.as_select` [P1]). `mint_daily_mv` / `mint_daily_backfill_mv` today use `slot * 2^30 + hash30(signature)` **without** the `tx_index` arm [P1], so within one slot the trade that opens a candle and the trade `mint_daily.first_sig` names can differ (chain order vs hash order). The fix is an MV `MODIFY QUERY`, not a table rebuild.

Evidence:
- **[P2]** on `20261001`: 12,711,424 of 20,604,188 trades (62 %) share `(mint, slot, event_index)` with a different signature; this is why the pre-08-25 `(slot, event_index)` ordinal was abandoned. With the expression above, rows since slot 451,719,008 order by `(slot, tx_index, event_index)`: `tx_index` is known on **100 %** of 2026-10 rows, 4.8 % of 2026-09, 0 % of 2026-08 [P3]; max `tx_index` 4,844 and max `event_index` 28,003 since 08-07 [P4], both far inside their fields → **tie-free** for new rows; older rows keep a 30-bit hash tiebreak (deterministic; collision ≈ 2^-30 per same-slot pair).
- `slot * 2^30` overflows UInt64 only at slot 1.7 × 10^10 (today 452.6 M) [P4].
- **Overturns §G.5** wording "the same ordinal as candles (slot, tx_index | hash30(sig), event_index)" only in **form**: a 3-element tuple would change every `AggregateFunction(argMin/argMax, …, Tuple(UInt64, Int32))` type, force a rebuild of 365 days of `candles_1m` and all of `mint_daily` from raw trades, and make old and new states incomparable. Keeping the 2-tuple encoding keeps every existing state valid.
- One constant in `st_common` (Rust) emits this SQL for all MVs, so the three bodies cannot drift again.

### X2. Version and tombstone columns for `trades`, `transfers`, `trades_recent`

**Decision (confirms §G.1/§G.2/§G.3, minus `sig_hash`):**

```sql
lane            LowCardinality(String) DEFAULT 'live' CODEC(ZSTD(1)),
writer_epoch    UInt64 DEFAULT 0                      CODEC(ZSTD(1)),
ingest_version  UInt64                                CODEC(ZSTD(1)),   -- (writer_epoch << 32) | chunk_seq
is_deleted      UInt8 DEFAULT 0                       CODEC(ZSTD(1))
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
ORDER BY (mint, slot, signature, event_index) PRIMARY KEY (mint, slot)
```

- `writer_epoch` measured on 10-01: 6 distinct values, 1,048,613 … 1,048,618 (2^20 + n) [P2] → `<< 32` = 2^52, fits UInt64 with 2^11 headroom; `chunk_seq` gets 32 bits (4.3 G chunks per epoch).
- Measured cost **[L1]**: `ingest_version` 0.10 B/row with Delta, **0.08 B/row with plain ZSTD** (chosen), `is_deleted` and `lane` < 0.01 B/row. Total < 0.1 B/row.
- Today's version is `block_time` (`ReplacingMergeTree(block_time)`), identical across re-lands of one event, so the surviving copy is arbitrary; `ingest_version` makes "newest decode wins" deterministic, `is_deleted` makes fork removal a tombstone insert instead of a mutation (§J).
- **`sig_hash` is not adopted (overturns §G.1).** **[L1]** adding `sig_hash UInt64` and keying on it: **128.2 vs 120.2 B/row (+8.0 B, +6.7 %)**, = +13 GiB on today's 1.78 B rows, for no reader (no query filters or joins on it). Keying on `signature` costs only comparison CPU on `(mint, slot)` ties: 1.79 rows per `(mint, slot)` in the sample (1,053,559 rows / 589,181 pairs) [L1]. The writer's door probes keep filtering `signature` (it is in the key).
- Invariant the writer must keep (ft-1 T2): one writer chunk = one server block, and a `chunk_seq` is never reused with different rows. `writer_epoch` must be monotonic from a durable source (`leader::current_valid_epoch`, not Redis) — **UNKNOWN** whether it survives a Redis loss; experiment: kill/restore Redis on ft-1 and assert the epoch never decreases.

### X3. Dedup window on every insert target and MV target

**Decision:** `non_replicated_deduplication_window = 10000` on every table that receives a tokenised insert or an MV block (`trades`, `transfers`, `trades_recent`, `candles_1s`, `candles_1m`, `mint_daily`, `trader_pnl_daily`, and every state table once W#11 gives it a token); `deduplicate_blocks_in_dependent_materialized_views = 1` in the writer profile.

- [P5] the live writer already sends `insert_deduplication_token` and `deduplicate_blocks_in_dependent_materialized_views = 1` on 783 of 783 `trades` inserts in the last hour.
- Window arithmetic: `trades` takes 19,081 inserts/day (INVENTORY) → the current 1,000 covers **75 min**; 10,000 covers **12.6 h**, longer than any measured restart replay. Small tables at the 30 s cadence of W#9 (2,880 flushes/day) → 10,000 covers 3.5 days. Cost: one hash per block in `deduplication_logs` (no Keeper on a non-replicated server).
- `mint_price_summary` (window 0) and the state tables without a window (`creates`, `coverage`, `graduations`, `cohorts`, `wallet_links`, `holder_book_meta`, `pools`, …) get it with their rebuild.

### X4. Codec vocabulary (measured)

| data | codec | evidence (B/row in the lab, same sample, target vs alternative) |
|---|---|---|
| base58 `String` (signature, mint, trader, creator, owner, pool, funder, claimer, wallet) | `ZSTD(1)` | `trades.signature` 64.75 vs 89.0 (LZ4) [L1]; ZSTD(3) on all strings: 120.1 vs 120.2 table B/row (no gain) [L1]; `holder_state.owner` 18.2 vs 44.7 under `(mint, owner)` sort [L4] |
| free text / URLs (uri, image_url, description, socials, `detail`) | `ZSTD(3)` | `creates.uri` 29.8 vs 30.3 at ZSTD(1), 42.0 at LZ4 [L6]; only on tables ≤ 5 M rows (CPU on merge) |
| `Array(String)` of wallets | `ZSTD(1)` | `cohorts` 350.8 vs 347.1 at ZSTD(3) (−1 %, not worth it) vs 478 LZ4 [L7] |
| enumerations (≤ ~10 k distinct per part) | `LowCardinality(String) CODEC(ZSTD(1))` | `side` 0.17, `quote_path` 0.01, `quote_mint` 0.01 B/row [L1]; [P2] cardinalities: side 2, ix_name 29, venue 23, token_decimals_source 4, quote_trust 8, quote_path 488/day, quote_mint 435/day (89.8 % empty) |
| dense UInt64 amounts / reserves / fees | `T64, ZSTD(1)` | `real_sol_reserves` 4.03 vs 5.08 ZSTD-only; T64 saves 4.6 B/row on `trades` (120.2 vs 124.8) [L1] |
| sparse UInt64 (> 80 % zero: network_fee, tip, router_fee, quote_amount) | `ZSTD(1)` | `counted_tip` 0.54 vs 0.68 T64; `network_fee` 1.19 vs 1.30 [L1] |
| monotone-within-key time / slot | `Delta, ZSTD(1)` | `candles_1m.ts` 1.01 vs 1.37 DoubleDelta [L3]; trades DoubleDelta = Delta (120.2) [L1] |
| non-monotone time/slot in a mint-keyed state table | `ZSTD(1)` (or `T64, ZSTD(1)` for slots) | `coverage` slots T64: table 46.5 vs 64.0 B/row [L5] |
| Float64 prices | `Gorilla, ZSTD(1)` | `pre_price_sol` 5.92 vs 6.17; `high/low` 6.4 vs 6.8 [L1, L3] |
| Float64 sums (volumes) | `ZSTD(1)` | `vol_sol` 7.53 vs 7.90 with Gorilla [L3] |
| `SimpleAggregateFunction(sum, UInt64)` counts | `T64, ZSTD(1)` | candles `trades` 0.35 vs 0.57 [L3]; `trader_pnl_daily.buys` 0.38 vs 1.65 LZ4 [L8] |
| `AggregateFunction` states | `ZSTD(1)` | `open/close` 12.8 vs 16.2 LZ4 [L3] |
| UInt8 flags, UInt128, writer_epoch | `ZSTD(1)` | T64 does not support 128-bit; flags < 0.01 B/row [L1] |

Two type rules found in the lab: `SimpleAggregateFunction(sum, UInt32)` is **rejected** by 24.8 ("sum returns UInt64", Code 36) [L8], so sum columns cannot be narrowed — T64 crops the unused high bits instead; and a `PROJECTION` on an `AggregatingMergeTree` / `ReplacingMergeTree` requires `deduplicate_merge_projection_mode = 'rebuild'` or `'drop'` (Code 344) [L8], which §G.5's DDL omits.

### X5. Partition unit per retention class (= TTL unit = repair unit)

| class | tables | partition | why |
|---|---|---|---|
| raw facts, long retention | `trades`, `transfers` | `toYYYYMM(block_time)` | ft-1 T1: rows/read = parts × granularity; 19 day-parts = 155,648 rows vs 1 month-part = 8,192; TTL/drop/repair by month |
| raw facts, 3 days | `trades_recent` | `toYYYYMMDD(block_time)` | slot-window readers; ft-1 T1(d) |
| 30-day | `candles_1s`, `trades_unpriced` | `toYYYYMMDD` | every reader is time-bounded (charts, `block_time BETWEEN`), so partition pruning keeps parts/read at 1-2 days; TTL drops whole days |
| ≤ 14-day ledgers | `txs_undecodable`, `programs_undecoded` | `toMonday(…)` | 14-day TTL needs ≥ 2 weekly partitions; [L9] 11 day partitions → 3 week partitions, 667 → 492 B/row |
| 90-day | `trader_pnl_daily`, `slot_expected` | month (`toYYYYMM(day)`; `intDiv(slot, 6480000)` ≈ 30 days of slots) | TTL by month; `slot_expected` stops re-merging closed days (693x today) |
| 13-month | `candles_1m`, `quote_price_log` (400 d) | `toYYYYMM` | chart windows ≤ 2 partitions |
| no TTL, lifetime answers / state | `mint_daily`, all point-lookup state tables, `holder_state`, `wt.fills`, `wt.token_identity` | `tuple()` | reads carry no time bound, so every partition adds ≥ 1 granule per read: `mint_daily` today has 15 partitions holding < 3,000 rows each (202408 … 202605) [P6], i.e. 15 of its 38-47 granules per point read are dust |

### X6. String vs FixedString

**Decision: keep base58 `String` + `ZSTD(1)`; never FixedString in the first cut (confirms the final doc, now with a measurement).** `trades.signature` under ZSTD(1) costs **64.75 B/row** [L1] and `trades_unpriced.signature` (already ZSTD) **64.4 B/row** (INVENTORY: 1,890.6 MiB / 30.79 M rows); a binary `FixedString(64)` costs exactly 64.0 B/row (Ed25519 signatures are random, incompressible). The best FixedString saving is **0.6-1.2 %** of the column, against base58 encode/decode at 116 `trades` FROM sites and every writer. Same arithmetic for 32-byte keys (base58 44 chars × 5.86 bits = 32.2 B ≈ FixedString(32)); keys that repeat under the sort (mint, creator, pool) already compress 50-230x.

### X7. `index_granularity` policy for point-lookup tables (and the forced-merge question)

- Measured mechanism (Stage Q EXPLAIN): a `WHERE mint = ?` read costs one granule in **every** active part (creates 13/14 parts, coverage 7/8, holder_book_meta 10/10, graduations 4/4, mint_daily 38-47). Parts at steady state under 5 s flushes: 8-14 (INVENTORY).
- **Decision:** `index_granularity = 256` for one-row-per-key state tables (`creates`, `coverage`, `holder_book_meta`, `graduations`, `token_card`, `mint_daily`, `cohorts`, `holder_snapshots`, `wallet_links`, `wt.token_identity`), `PARTITION BY tuple()`. Expected rows/read = parts × 256 = **2.0-3.6 k** at 8-14 parts (scoreboard target < 3 k). Cost: marks per column = rows/256 (creates: 16.5 k marks, 265 KB/column; primary index 16.5 k × ~45 B = 0.7 MB) [L5: coverage 541 marks for 138 k rows]. Compression is unaffected (blocks are ≥ 64 KiB regardless of granule) [L5: coverage 46.5 B/row at 256].
- **No age-forced merges on these tables (overturns §G.7 `min_age_to_force_merge_seconds = 300`).** ft-1 T5 shows the age rule merges any range whose parts are all older than the threshold; on a single-partition table that receives a part every 5 s, every aged small part qualifies to be merged with the big part, i.e. a whole-table rewrite every few minutes (creates 1.2 GiB × up to 288/day). The parts count is instead reduced by the W#9 cadence (5 s → 30 s) and the granule size absorbs the rest. **UNKNOWN** the real merge bytes of the age rule; experiment: replay 24 h of `creates` inserts at prod cadence on ft-1 with and without `min_age_to_force_merge_seconds = 300`, compare `part_log` MergeParts bytes and active parts.

### X8. How Q-C1 (indexer cache) changes table design

Q-C1 moves ~666 k calls/day (coverage status lane, creates genesis/slot, graduations, holder-meta sticky, holder snapshot newest, search metrics) into st-indexer RAM. Consequences applied below:
1. These tables become **write-mostly durable copies**: no projection or skip index is added for the cached shapes (a measured reason must come from a residual reader).
2. They must be cheap to **scan once at boot** (cache hydration is a full read, not 2.5 M point reads): codecs matter more than granularity for that path ([L5/L6] −14 to −29 % bytes).
3. The residual point readers (reconcilers that compare RAM with ClickHouse, st-api identity, cohort fallbacks) are what `index_granularity = 256` serves.
4. Two tables keep a measured index/projection reason after Q-C1: `creates` (`p_by_creator` for `/dev-tokens`, 549 calls × 4.18 M rows; search blooms) and `token_card` (search blooms).

### X9. Small-table write cadence (dependency, not schema)

Merge amplification on the small tables (125-830x) is caused by 5 s flushes into a single partition (W#9), not by the schema. Every target below assumes W#9 (30 s, one block per flush); the schema contribution is the partition choice (closed partitions stop merging) and the dedup window (X3).

---

## Summary table (ordered by the queue: point-lookup group first, then the KEY/T units)

Columns: current → target; expected gain = bytes/row (lab ratio applied to today's prod B/row), rows per dominant read, parts/day, merge amplification; dependencies; the queue unit that applies it. Card = `tables/<table>.md` §3 (full checklist, DDL, arithmetic).

| # | table | current | target | expected gain | depends on | queue unit |
|---|---|---|---|---|---|---|
| 1 | [`pulse.creates`](creates.md) | RMT(block_time), ORDER BY mint, tuple(), G 8192, 2 search skip idx, p_by_creator (creator, mint, block_time); 4.24 M rows, 1,214.8 MiB = 300.7 B/row; 14 parts; 179 k reads/day at 169 k rows/call | RMT(ingest_time) ORDER BY mint, tuple(), G 256, ZSTD codecs, ZSTD(3) uri, p_by_creator widened with name/symbol, search indexes dropped | B/row 300.7 → ~260 (lab 324.4 → 280.2, −14 % incl. the wider projection; −19 % without it); point read 67.8 k → ≤ 3.6 k rows (14 parts × 256; ~2 k after W#9); `/dev-tokens` list 4.18 M → ~4 k rows; parts/day 16.8 k → 2.9 k (W#9) | writer: none for the columns (all exist); RMT version change needs nothing from the writer (`ingest_time` is MATERIALIZED); reader: none; migration: build-beside + `INSERT SELECT` (4.2 M rows) + `EXCHANGE`; Q-C1 removes ~160 k calls/day first; Q-F1 decides whether the worklist still pages `creates` (no `p_by_slot` here) | T#6 point tables (GRANULARITY); Q-C1 first |
| 2 | [`pulse.coverage`](coverage.md) | RMT(updated_at) ORDER BY mint, G 8192, no codecs; 2.48 M rows, 150.2 MiB = 63.6 B/row; 8 parts; 226 k reads/day at 48 k rows/call | same key/engine, G 256, T64 on slots, ZSTD | B/row 63.6 → ~46 (lab 64.0 → 46.5, −27 %); point read 55 k → ≤ 2 k rows (8 × 256); calls 226 k → ~0 after Q-C1 (residual: `cohort_coverage_have_from`, `prior_coverage` fallbacks) | writer none; reader none (Q-C1 changes callers); build-beside + EXCHANGE (2.5 M rows, seconds) | Q-C1 (cache) then T#6 |
| 3 | [`pulse.holder_book_meta`](holder_book_meta.md) | RMT(ver) ORDER BY mint, G 8192; 2.17 M rows, 127.4 MiB = 61.7 B/row; 10 active / 190 inactive parts; 162 k reads/day at 69.6 k rows/call | same engine/key, G 256, ZSTD/T64 | B/row 61.7 → ~47 (lab 62.3 → 47.7, −23 %); reconciler read 45.6 k → 2.6 k rows; sticky read (32 k/day) → RAM (Q-C1) | none (writer/reader unchanged); build-beside + EXCHANGE | T#6 point tables (holder_book_meta 256); Q-C1 for the sticky read |
| 4 | [`pulse.graduations`](graduations.md) | RMT(block_time) ORDER BY mint, G 8192; 337 k rows, 47.6 MiB = 148 B/row; 9 parts; 171 k reads/day at 38 k rows/call; 829x merge amp | RMT(ingest_time), G 256, ZSTD | B/row 148 → ~111 (lab 150 → 112.7, −25 %); point 35.9 k → 2.3 k rows; calls → ~0 (Q-C1) | none; build-beside + EXCHANGE | Q-C1 (registry `graduated_at`) then T#6 |
| 5 | [`pulse.token_card`](token_card.md) | RMT(ver) ORDER BY (chain, mint), G 1024, 2 search idx; 2.66 M rows, 609.9 MiB = 240 B/row; 11 parts; 180 k reads/day at 42.6 k rows/call | same key, G 256, ZSTD / ZSTD(3) text, search indexes dropped | B/row 240 → ~171 (lab 257.9 → 183.6, −29 %); single-mint read 11 k → 2.8 k rows; −12.4 MiB of unused index | none; build-beside + EXCHANGE; Q-F1 removes the DISTINCT walk (1.16 M rows/call) | T#6 point tables (token_card) |
| 6 | [`pulse.mint_daily`](mint_daily.md) | AMT, PARTITION BY toYYYYMM(day) (20 partitions, 15 of them < 3 k rows), ORDER BY (mint, day), G 8192, no codecs; 6.69 M rows, 1,746 MiB = 273.5 B/row; 151 k reads/day at 160-202 k rows/call | AMT, PARTITION BY tuple(), G 256, ZSTD/T64/Delta, + exec_fee_lamports, exec_fee_overflow, high_price, first_price_ts, last_price_ts, fee_model; MV ordinal per X1 | B/row 273.5 → ~206 (lab 289.1 → 217.4, −25 %) + ~10 B for the new columns; point read 160-186 k → ≤ 2.6 k rows (10 parts × 256); retires mint_price_summary (−19.4 k parts/day, −11.2 GB/day merges) and the raw counters/exec-fee/ATH reads (~27.5 TB/day, Q-R1b) | MV body change (`mint_daily_mv`, `mint_daily_backfill_mv`: X1 ordinal + price/fee expressions from `candles_1s_mv`); readers of the new columns (Q-R1b); migration = build-beside `mint_daily_v2`, backfill from `mint_daily` (existing columns, `INSERT SELECT` of states) + re-fold of the new columns from `trades` for the days still on disk, then EXCHANGE and re-point both MVs; P1 backup first | Q-R1b (new columns + MV body) and T#6 (rebuild: partition, granularity, codecs) as one build-beside |
| 7 | [`pulse.mint_price_summary`](mint_price_summary.md) | AMT ORDER BY mint, G 8192, MV from candles_1s, dedup window 0; 2.47 M rows, 135.7 MiB; 19.4 k parts/day, 11.2 GB/day merges (51x); 48 k reads/day at 45.7 k rows/call | RETIRE: readers move to `mint_daily_v2` (`max(high_price)`, `min(first_price_ts)`, `max(last_price_ts)`); MV and table dropped after 7 clean days | −135.7 MiB, −19.4 k parts/day, −11.2 GB/day merge writes; reads 45.7 k → ≤ 2.6 k rows (mint_daily point read) | mint_daily_v2 new columns + parity run (UNKNOWN in the mint_daily card); readers: `trade_backfill.rs:3528` (summary_peak), `search_ch.rs:1017/2315`, `quote_scale_repair/graduate.rs:914/972`, `mint_price_summary_backfill.rs`; then drop MV + table | Q-R1b (retire after mint_daily_v2 parity) |
| 8 | [`pulse.trades`](trades.md) | RMT(block_time), PARTITION BY toYYYYMMDD (497 partitions, 1,675 parts, 293 in one Blob day), ORDER BY (slot, signature, event_index), G 8192, codec only on block_time, idx_mint/idx_trader blooms (547 MiB), Blob tier via TTL; 1.776 B rows, 286.7 GiB = 173.4 B/row; 176 k reads/day at 3.2 M rows/call, 2,805 kills/day | RMT(ingest_version, is_deleted), PARTITION BY toYYYYMM, ORDER BY (mint, slot, signature, event_index), PRIMARY KEY (mint, slot), G 4096, X4 codecs, no skip indexes, single local tier, 13-month TTL | B/row 173.4 → ~110 (lab: 190.3 current → 168.5 mint-first sort only → 120.2 target, ratio 0.632) = 286.7 → ~181 GiB at today's rows; single-mint lifetime read 8.86 M → ≤ 135 k rows; parts/day unchanged (one per flush, W#9/W#11); merge amp UNKNOWN for month partitions | writer: new columns `lane`, `ingest_version`, `is_deleted` (TradeRow struct + chunk_seq, W#11); confirmed-slot gate (W#12) before the copy; readers: tape/marks/counters keep their SQL (mint-first serves them), slot-window readers move to `trades_recent` (G.2); migration: build-beside `trades_v3`, month-by-month `INSERT SELECT`, re-attach 4 MVs (EXCHANGE proven on 25.3, T6; `pulse` is Atomic [P0]); P1 backup + P30 disk | T#16 pulse.trades re-sort (after P1, W#11, W#12, P30 disk) |
| 9 | [`pulse.transfers`](transfers.md) | RMT(block_time), PARTITION BY toYYYYMMDD (890 partitions, 2,072 parts), ORDER BY (mint, slot, signature, event_index), G 8192, Blob tier after 30 d (never deleted); 393 M rows, 39.2 GiB = 106.9 B/row; 1.6 k reads/day at 26.6 M rows/call, p95 11.9 s | RMT(ingest_version, is_deleted), month partitions, same key + PRIMARY KEY (mint, slot), G 4096, X4 codecs, TTL 90 days (archive first) | B/row 106.9 → ~73 (lab 104.3 → 71.3, −32 %); cohort_transfers 7.65 M → ~100 k rows; transfers_backfill_landed 36.9 M → ≤ 3 M; partitions 890 → ≤ 4; disk 39.2 GiB → ~35 GiB steady state at 90 d | writer: `ingest_version`/`is_deleted`/`lane` (X2) and the transfers writer repair (30 % of its August rate, final doc G.3); readers: Q-B1 bounds (`cohort_transfers` birth bound, `transfers_backfill_landed` block_time from the slot window); retention decision (UNKNOWN); build-beside + month `INSERT SELECT` + EXCHANGE | T#20 transfers (writer repair first) |
| 10 | [`pulse.trades_unpriced`](trades_unpriced.md) | RMT (no version), day partitions, ORDER BY (reason, mint, slot, signature, event_index), G 8192, ZSTD on strings; 30.8 M rows, 2.99 GiB = 101.8 B/row; 721 first-table + 19.6 k any-position reads/day at 208 k rows/call; 48x merge amp | same engine/partition/TTL, ORDER BY (mint, slot, signature, event_index, reason), PK (mint, slot), G 1024, Delta/T64 codecs | B/row 101.8 → ~96 (lab 138.7 → 130.5, −6 %; strings were already ZSTD); bundle-leg read 208 k → ~8 k rows once Q-B1 bounds it to 1-2 days; merge amp needs W#9 | Q-B1 (block_time bound on the `bundle_buyers_window` unpriced leg) — without it a mint-first read opens every day partition (~30 × 4 parts); writer none; build-beside + EXCHANGE (30 days of data) | T (quarantine) after Q-B1 bounds the bundle leg |
| 11 | [`pulse.candles_1m`](candles_1m.md) | AMT, day partitions (366), ORDER BY (mint, ts), G 8192, TTL 365 d; 70.4 M rows, 4.8 GiB = 73.1 B/row; 10.3 k reads/day at 395 k rows/call (1 h/1 d ~690 k); 287 DELETE + 81 DROP PARTITION/day → 182 k MutatePart/day | AMT, month partitions, G 1024, X4 codecs, TTL 13 months; repair by month REPLACE PARTITION (C#14) | B/row 73.1 → ~59 (lab 76.9 → 62.1, −19 %); chart_1h 686 k → ~20 k rows (2 months × ≤ 10 parts × 1,024), < 2 k with the C#18 1 h rung; partitions 366 → 13 | P1 backup; build-beside `candles_1m_v2` filled by `INSERT SELECT` from `candles_1m` (states copy as-is, same types), re-point `candles_1m_mv` (`TO` target swap via EXCHANGE of the target); Stage C for the repair path | T#13 candles_1m month partitions (then C#14, C#18) |
| 12 | [`pulse.candles_1s`](candles_1s.md) | AMT, day partitions, ORDER BY (mint, ts), G 8192, codec only on ts; 207 M rows, 13.8 GiB = 71.6 B/row; 57 k reads/day at 21.9 k rows/call; 287 DELETE/day → 48 k MutatePart/day | same engine/key/partition/TTL, G 1024, X4 codecs; repair by REPLACE PARTITION (C#14), no lightweight DELETE | B/row 71.6 → ~58 (lab 69.7 → 56.1, −19.5 %); chart_1s 19.2 k → ~2.4 k rows; MutatePart 48 k/day → 0 (C#14) | Stage C repair rework (C#14) for the DELETE removal; MV body unchanged except X1 (already the candles expression) and `WHERE is_deleted = 0` after T#16; build-beside: rebuild 30 days from `trades` through the MV body (Null-table pattern) and EXCHANGE | C (Stage C: repair by partition swap C#14) + T granularity |
| 13 | [`pulse.holder_state`](holder_state.md) | RMT(ver), tuple(), ORDER BY (mint, owner), G 8192, no codecs, no TTL; 169 M rows, 9.1 GiB = 58.0 B/row, +8.3 M rows/day; 5.7 k reads/day at 2.2 M rows/call | RMT(ver, is_deleted) with `is_deleted MATERIALIZED balance_raw = 0`, G 2048, X4 codecs, weekly `OPTIMIZE FINAL CLEANUP` (no zero-balance TTL) | B/row 58.0 → ~42 (lab 58.3 → 41.8, −28 %); rows 169 M → ~83 M after collapse + cleanup (sample: 11 % duplicate versions, 44.9 % of keys latest-zero) → 9.1 → ~3.3 GiB; epoch groups 1.76 M → ~0.86 M rows; (mint, owner) point lists 1.3 M → ~0.33 M | writer: none (`is_deleted` is MATERIALIZED); readers: none (they already use `argMax(…, ver)` and count `balance > 0`; a cleaned key reads as absent = zero); ops: weekly CLEANUP job (`allow_experimental_replacing_merge_with_cleanup = 1`, 24.8); build-beside + EXCHANGE | T#19 holder_state |
| 14 | [`pulse.trader_pnl_daily`](trader_pnl_daily.md) | AMT, month partitions, ORDER BY (mint, trader, day), G 8192, no codecs, TTL 90 d; 151 M rows, 10.5 GiB = 75.0 B/row; 8 reads/day at 58 M rows/call | same engine/key/partition/TTL, G 2048, X4 codecs; **no `p_by_trader` projection** in this cut | B/row 75.0 → ~53 (lab 75.5 → 53.3, −29 %) → 10.5 → ~7.5 GiB; top-traders (Q-R2) rollup reads ~25-60 k rows | Q-R2 (enable the rollup read path); KOL path experiment (UNKNOWN); build-beside + INSERT SELECT + EXCHANGE of the MV target | T#17 trader_pnl_daily (codecs, granularity); KOL path decided by experiment |
| 15 | [`pulse.cohorts`](cohorts.md) | RMT(updated_at) ORDER BY mint, G 8192, no codecs; 4.29 M rows, 2.2 GiB = 557.8 B/row; 24 k reads/day at 41 k rows/call; 2.0 GB/day written (12 KB per re-appended row) | same engine/key, G 256, ZSTD on arrays | B/row 557.8 → ~409 (lab 478 → 350.8, −27 %); point read 33.7 k → 3.8 k rows (15 parts × 256) | none for schema; the 2.0 GB/day write volume is the writer re-appending whole arrays on every update (Stage W: write on change only); build-beside + EXCHANGE | T#6 point tables (cohorts); W#9 cadence |
| 16 | [`pulse.wallet_links`](wallet_links.md) | RMT(first_seen) ORDER BY wallet, G 8192; 3.48 M rows, 281.6 MiB = 84.7 B/row; 14 k reads/day at 189 k rows/call; 236x merge amp | same engine/key, G 256, ZSTD | B/row 84.7 → ~68 (lab 86.4 → 68.9, −20 %); `insider_funding_count` 44 k → 1.8 k rows; IN-list reads proportional to the list | none; build-beside + EXCHANGE | T#6 point tables (wallet_links) |
| 17 | [`pulse.holder_snapshots`](holder_snapshots.md) | RMT(ts) ORDER BY (mint, ts), G 8192, no TTL; 1.59 M rows, 455.8 MiB = 300.5 B/row; 42.5 k reads/day at 34 k rows/call | same key, G 256, ZSTD/T64/Gorilla, TTL 90 days | B/row 300.5 → ~226 (lab 304.2 → 229, −25 %); rows −39 % by the TTL (sample); point read 39 k → 2.6 k rows | Q-C1 for the newest-row reads; TTL needs the readers' consent (UNKNOWN); build-beside + EXCHANGE | Q-C1 (newest snapshot in RAM) then T#6 |
| 18 | [`pulse.pools`](pools.md) | RMT(ver) ORDER BY (mint, venue, pool), G 8192; 372 k rows, 35.9 MiB = 101 B/row; 4.9 M rows/day re-appended (13x the table/day); 2 k reads/day at 350 k rows/call | same engine/key, G 1024, ZSTD, `quote_mint` LowCardinality, dead `base_vault`/`quote_vault` dropped | B/row 101 → ~74 (lab 102.7 → 75.6, −26 %); reads ~350-860 k → ~20-40 k once the writer stops re-appending unchanged rows (unmerged versions are the read cost) | writer (Stage W): append only when (quote_mint, reserves bucket, retired, kind) changes — today 4.9 M rows/day for 30.8 k new keys/day; schema alone cannot fix it | W (write-on-change) + T (codecs) |
| 19 | [`pulse.quote_price_log`](quote_price_log.md) | MergeTree, month partitions, ORDER BY (mint, ts), G 8192, TTL 400 d; 2.96 M rows, 74 MiB = 26.2 B/row; 17.8 k inserts/day → 15.1 GB/day merges (228x); 1.2 k reads/day at 79 k rows/call | MergeTree ORDER BY (ts, mint), month partitions, codecs, `mint`/`path` LowCardinality | B/row 26.2 → ~16 (lab 26.6 → 16.0, −40 %); `sol_usd_history` window read 93 k → ~window rows (≈ 26 k/h); merges: closed months frozen, open month still needs W#9 | none in code (both readers are time-bounded); build-beside + EXCHANGE | T (re-key) + W#9 |
| 20 | [`pulse.slot_expected`](slot_expected.md) | RMT(flushed_at), PARTITION BY toYYYYMMDD(flushed_at) (23), ORDER BY (slot, writer_epoch), no codecs; 6.61 M rows, 82.7 MiB = 13.1 B/row; 17.2 k inserts/day → 14.6 GB merges/day (693x) | PARTITION BY intDiv(slot, 6480000) (≈ 30 days of slots), Delta/T64 codecs; TTL 90 d on flushed_at | B/row 13.1 → ~3.2 (lab 13.1 → 3.2, −76 %); closed partitions stop merging; merges then bounded by the open partition (W#9 for the rest) | none in code (readers filter `slot BETWEEN`); or superseded by §G.8 `slot_ledger` (Stage W/J decision) | W#9 (cadence) + T (partition) |
| 21 | [`pulse.fee_claims`](fee_claims.md) | MergeTree ORDER BY (claimer, block_time, signature, event_index), G 8192; 660 k rows, 60.4 MiB = 96 B/row; 9.5 k inserts/day (4 rows each) → 6.1 GB/day merges (288x); 0 reads | ReplacingMergeTree on the same key (replay dedup at merge), codecs, G 1024, TTL 13 months | B/row 96 → ~89 (lab 95.2 → 88.1, −7 %); merges need W#9 | none in code (reader `marks.rs:1791` already `LIMIT 1 BY signature, event_index`); build-beside + EXCHANGE | W#9 (cadence) + T (codecs, TTL) |
| 22 | [`pulse.txs_undecodable`](txs_undecodable.md) | RMT (no version), day partitions (11), ORDER BY (venue, window_start), claims as `ALTER UPDATE` of redriven_at/redrive_outcome; 18 k rows, 11.6 MiB, 35 compact parts; 5,747 ALTER UPDATE/day → 146 k MutatePart/day | append-only facts table (weekly partitions, no mutable columns) + `txs_undecodable_claims` ledger (§G.8) | MutatePart 146 k/day → 0; B/row 667 → ~492 (lab, −26 %); partitions 11 → 3 | writer + reader change in `undecodable redrive` (claim = INSERT into the ledger; read = latest claim per (venue, window_start) via `LIMIT 1 BY`); build-beside, no data migration needed beyond the 14-day window | O#15 claim ledger (txs_undecodable) |
| 23 | [`pulse.ingest_breaks`](ingest_breaks.md) | RMT(updated_at), tuple(), ORDER BY (kind, slot_from, slot_to), G 8192, no codecs/TTL; 240 k rows, 6.5 MiB; 5.5 k reads/day at 98 k rows/call (40 % of the table) for 7 rows | same engine/key, G 1024, minmax skip index on `detected_at`, codecs, TTL 90 days on detected_at | B/row 28.6 → ~13 (lab 29.8 → 13.7, −54 %); the open-break scan (`status = ? AND kind IN AND detected_at > ?`, 1.4 k/day at 232 k rows) → recent granules only | none in code; TTL needs the gap-queue owner's consent for open breaks older than 90 days (211 k `slot_missing_rows` rows are `open` since 09-10 and never closed [P8]) | T (small) after W#9 |
| 24 | [`pulse.programs_undecoded`](programs_undecoded.md) | RMT, day partitions (7), ORDER BY (program, window_start), TTL 14 d; 2.14 M rows, 382 MiB = 187 B/row; 1.4 k inserts/day; 0 app reads (2 human reads in 6.4 d) | same engine/key/TTL, weekly partitions, `program` LowCardinality, codecs | B/row 187 → ~129 (lab 181.6 → 125.6, −31 %); partitions 7 → 2-3 | none; build-beside (14 days of data) or just create and let TTL age the old one out | W#9 + T (codecs, partition) |
| 25 | [`wt.fills`](wt.fills.md) | RMT(ver), PARTITION BY intDiv(slot, 216000) (1,253 partitions, 1,897 parts), ORDER BY (wallet, slot, signature, leg_index), G 2048; 6.66 M rows, 624.8 MiB = 98.4 B/row; 41-67 reads/day at 1.66 M rows/call | PARTITION BY tuple(), same key, Delta/T64 codecs, `program`/`quote_mint` LowCardinality | B/row 98.4 → ~81 (lab 113 → 93.1, −18 %); parts 1,897 → ~10; wallet read 1.68 M → ~wallet rows + 10 × 2,048 (a 22 k-fill wallet: ~43 k rows) | none in code; build-beside + INSERT SELECT (needs `max_partitions_per_insert_block = 0` for the copy) + EXCHANGE | T (wt lane) — partition fix |
| 26 | [`wt.token_identity`](wt.token_identity.md) | RMT(ver) ORDER BY mint, G 1024, ZSTD(1) strings; 564 k rows, 74.4 MiB = 138 B/row; 76 parts (68 inactive); 12.3 k reads/day at 24 k rows/call | same engine/key, G 256, ZSTD(3) on URIs | B/row 138 → ~131 (lab 147.3 → 139.9, −5 %); point read 4-24 k → ~2 k rows | none; build-beside + EXCHANGE | T#6 point tables + W#9 |

**Totals at today's row counts (before any TTL change):** the 26 tables hold 375.3 GiB (INVENTORY); the targets above hold ≈ **244 GiB (−35 %)**, of which `trades` 286.7 → ~182 GiB. Point-lookup group (`creates`, `coverage`, `holder_book_meta`, `graduations`, `token_card`, `mint_daily`): rows per point read 36-202 k → ≤ 3.6 k (scoreboard target < 3 k reached after W#9 brings parts ≤ 10); the ~1.07 M calls/day of that group read ≈ 97 G rows/day today (INVENTORY calls × rows/call: creates 30.3, mint_daily 30.6, holder_book_meta 11.3, coverage 10.9, token_card 7.7, graduations 6.6) → ≈ 2.8 G at ≤ 2.6 k rows/call, and ≈ 1.2 G after Q-C1 removes ~590 k of those calls.

---

## Where Stage S overturns or corrects `final-production-clickhouse.md` §G

| §G | §G said | Stage S decides | evidence |
|---|---|---|---|
| G.1 trades (and G.2/G.3) | `sig_hash UInt64` in the sort key | no `sig_hash`; `ORDER BY (mint, slot, signature, event_index)` | +8.0 B/row (+6.7 %, +13 GiB) for no reader [L1]; 1.79 rows per (mint, slot) |
| G.1 trades | `index_granularity = 8192` | 4096 | lifetime read (13 + p) × G < 150 k needs G ≤ 4,545 at p = 20 (T1 arithmetic) |
| G.1 trades | `side Enum8`, `quote_path` LC | `side LowCardinality(String)` (LC for `quote_path`, `quote_mint` confirmed) | Enum8 needs an i8 in the RowBinary writer for < 0.1 B/row [L1: side 0.17 B/row] |
| G.1 trades | `event_index UInt16`, `tx_index`/amounts T64 | `event_index Int32` (ordinal tuple type), T64 only on dense amounts, plain ZSTD on sparse fees | [L1] sparse fees smaller with ZSTD alone; event_index is the `Int32` of every `Tuple(UInt64, Int32)` state |
| G.3 transfers | 13-month TTL | 90 days (archive first) **(ON HOLD 2026-10-20: holder flows now read a token's whole life; keep "never delete"; `transfers.md` §3a)** | readers need birth windows only; 13 months = 220-480 GB at 73 B/row [L2] |
| G.4 candles_1m | `index_granularity = 4096` | 1024 | chart floor = parts × G: 82 k vs 20 k rows for a 2-month window |
| G.4 candles | `formula_version` column now | added with C#18 only (its reader) | checklist #1/#9: no reader before C#18 |
| G.4 candles_1s | `min_age_to_force_merge_seconds = 21600` on day partitions | not adopted until late-row frequency is measured | T5: age rule rewrites any qualifying range |
| G.5 mint_daily | `PARTITION BY toYYYYMM(day)` + age-forced merge 3600 s | `PARTITION BY tuple()`, no age rule | 15 of 20 partitions are dust (< 3 k rows) yet cost 15 granules per point read [P6]; X7 |
| G.5 mint_daily | `exec_fee_lamports UInt128`, `last_price`, `priced_*`, `uniq_traders` | `exec_fee_lamports UInt64` + `exec_fee_overflow`; no last_price/priced_*/uniq_traders; add `first_price_ts`, `last_price_ts`, `fee_model` | no catalogue reader for the dropped ones; `first_time` ≠ `mint_price_summary.first_ts` for 10.6 % of mints [P10] |
| G.5 mint_daily ordinal | "(slot, tx_index \| hash30(sig), event_index)" (a 3-part ordinal) | the deployed 2-tuple `Tuple(UInt64, Int32)` with `slot*2^30 + (tx_index or hash30)` (X1) | keeps every existing state comparable; no rebuild of candles/mint_daily history |
| G.5 trader_pnl_daily | `PROJECTION p_by_trader`, "zero extra parts" | no projection in this cut; KOL path by experiment | projection +82.8 B/row (+155 %) and needs `deduplicate_merge_projection_mode = 'rebuild'` on 24.8 (§G's DDL fails with Code 344) [L8] |
| G.5 trader_pnl_daily | 13-month TTL | 90 days kept | 79 GB vs 18 GB at 53 B/row [L8] |
| G.6 holder_state | `TTL … DELETE WHERE balance_raw = 0` | `is_deleted MATERIALIZED balance_raw = 0` + weekly `OPTIMIZE FINAL CLEANUP` | a TTL delete inside one part resurrects the older non-zero version in another part; CLEANUP verified on 24.8 [L4] |
| G.7 state tables | `index_granularity = 512/1024` + `min_age_to_force_merge_seconds = 300` | 256 (2048 holder_state, 1024 pools) and **no** age-forced merge | X7: parts × G arithmetic; age rule on a 5 s-insert single partition = repeated whole-table rewrites |
| G.7 creates | `p_by_slot` projection; keep `p_by_creator` | no `p_by_slot` (Q-F1 decides the worklist); widen `p_by_creator` with `name, symbol`; drop both search indexes | `/dev-tokens` list cannot use the current projection (4.18 M rows/call); 0 search calls on creates in 24 h [P9] |
| G.7 token_card | (indexes kept implicitly) | drop `idx_symbol_lc` / `idx_name_ngram` | 17 calls/day read 2.71 M rows = 100 % of the table [P9] |
| G.8 txs_undecodable, slot_expected | claims ledger; month partitions or `slot_ledger` | confirmed; `slot_expected` partitioned by slot range (`intDiv(slot, 6480000)`) | insert-time day partitions re-merge late slots (693x) |

Confirmed from §G (now with measurements): String + ZSTD, no FixedString (X6); month partitions for trades/transfers (T1); `RMT(ingest_version, is_deleted)` + `lane` (X2); dedup window 10,000 (X3); `mint_price_summary` retired into `mint_daily`; no hash partition on `holder_state` (T4); no skip indexes on trades.

## UNKNOWN (each with the experiment that settles it)

- **creates**: Projection maintenance cost under 5 s inserts with `rebuild` mode: measure MergeParts bytes on ft-1 for 24 h with and without the widened projection.
- **token_card**: Whether the registry fully replaces ClickHouse search (Q-C1 `search_metrics`): if a ClickHouse search path stays, re-measure with a `tokenbf_v1` on `lower(symbol)` alone (the OR-with-LIKE shape is what defeats pruning).
- **mint_daily**: `high_price` parity vs `mint_price_summary.ath_high`: build the column in `mint_daily_v2` on ft-1 for 7 days and diff per mint (must be exact; both are max over the same eligible prices).
- **mint_daily**: `first_price_ts` vs `mint_daily.first_time`: [P10] on 32,839 mints ('A'…'AG') the summary's `first_ts` equals `argMinMerge(first_time)` within 1 s for 89.4 %, `mint_daily` is earlier for 10.5 %, later for 0.07 %: the two are different questions (first priced trade vs first trade), hence the separate column.
- **mint_price_summary**: Parity of `high_price` vs `ath_high` (see mint_daily).
- **trades**: Open-month part count p under 17-19 k flushes/day and the month-partition merge amplification (never measured; T1 caveat 3): run the ft-1 harness with a live-cadence replay for 7 days on `trades_v3`, read `system.parts` per partition hourly and `part_log` MergeParts bytes.
- **trades**: G 4096 vs 2048 vs 8192 on real shapes: replay the catalogue literals (counters, tape, ATH, coverage) on ft-1 `trades_v3` at each granularity; decide by rows read and mark-cache misses.
- **trades**: Product raw-retention requirement (13 months is the disk model's ceiling; final doc UNKNOWN).
- **transfers**: Transfers retention the product needs (holder history older than 90 days?): decide with the cohort/holders owners; measure the oldest `block_time` any transfers reader asks for over 7 days (P2 shape ids make it greppable).
- **candles_1m**: Open-month part count under the MV cadence (one 1 m block per trades flush): measure on ft-1 with the harness before choosing the compaction threshold.
- **candles_1s**: Age-forced merge on closed 1 s days (§G.4 6 h rule): measure late-row frequency into closed days (part_log NewPart by partition age) before adopting.
- **holder_state**: CLEANUP duration and peak memory on the 9 GiB table (first run) on 24.8: run once on the ft-1 copy of holder_state; the feature is "experimental" in 24.8 — verify `FINAL` results are identical before/after on 1,000 sampled mints.
- **trader_pnl_daily**: KOL path: compare on ft-1 (a) `p_by_trader` projection (+155 % bytes, rebuild merges), (b) a dictionary-filtered MV `kol_pnl_daily` (`WHERE dictHas('kol_wallets', trader)`, tiny but one more part per flush), (c) leaving KOL on `trades_v3` with Redis-sealed day chunks; decide by bytes, parts/day and the 151 calls' rows read.
- **holder_snapshots**: Whether any consumer needs snapshots older than 90 days or `top_owners`: ask the holders owner; measure with P2 shape ids that no read asks `ts < now() - 90 d`.
- **ingest_breaks**: The 211,300 `slot_missing_rows` breaks still `open` from 09-10..09-30 [P8]: are they live work or abandoned? (owner: gap queue / J3). Decides whether the 90-day TTL is safe.
- **cross-table (X2)**: whether `writer_epoch` (from `leader::current_valid_epoch`) can ever decrease after a Redis loss — kill/restore Redis on ft-1 and assert monotonicity; the dedup token contract depends on it (ft-1 T2).
- **cross-table (X7)**: merge bytes of `min_age_to_force_merge_seconds` on a single-partition table under 5 s / 30 s inserts — 24 h replay on ft-1 with and without the setting.
- **cross-table**: every lab ratio above is from a one-day / key-prefix sample, fully merged; prod parts are not all merged, and month partitions add locality. Stage T re-measures `bytes_on_disk / rows` on the built-beside table before the swap (card §5).

## Open observations (not verified defects; for the owning stage)

- `pulse.trades` 10-01: `max(real_sol_reserves)` = 9,223,372,036,854,775,808 (2^63) and `max(virtual_sol_reserves)` = 1.76e19 [P2]; `trader_pnl_daily` sample `max(buy_lamports)` and `max(sell_tokens_raw)` = 2^64 − 1 [L8] (wrapped UInt64 sums). Decoder artefacts on some venue reach the sums; not measured how many rows/mints (Stage W / decoder owners).
- `pulse.ingest_breaks`: 211,300 `slot_missing_rows` breaks are `open` since 09-10 … 09-30 with none detected after 09-30 13:35 [P8] (abandoned or live work?).
- `pulse.holder_snapshots.top_owners/top_balances` (90 % of the table's bytes) have no SQL reader in `origin/dev`.
- `pulse.pools.base_vault/quote_vault` are never written or read (`pool_topology.rs:364`): included in the target as dropped.
- `wt.fills` / `wt.token_identity` prod DDL differs from the migration text quoted in their cards (UInt64 amounts, `ORDER BY mint`): the cards' §2 DDL is the migration, the §3 target starts from prod (read 2026-10-02).
