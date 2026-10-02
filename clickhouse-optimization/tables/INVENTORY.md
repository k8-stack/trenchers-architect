# Stage I · Table inventory (what goes into ClickHouse and why)

**Unit:** I Inventory · **Opened / done:** 2026-10-01 · **Server:** `clickhouse-0` (24.8.14.39), prod `franktrench-production` · **Access:** ops MCP `ch_query` as `ops_mcp_ro` (read-only), one statement at a time · **Code:** `solana-terminal` origin/main `d159c9f12` (fetched 2026-10-01; `st-wt-chaudit2` is at `99a7270df`), exported with `git archive` and grepped read-only.

## Window and timestamps

- Queries ran **2026-10-01 09:54:04 → 10:11:41 UTC** (ClickHouse `now()`).
- **24 h figures** = trailing 24 h ending at each query (~09:55 → ~10:05 UTC), `event_time >= now() - INTERVAL 24 HOUR`.
- **"7 d" figures** = everything `system.query_log` / `system.part_log` still hold: both start **2026-09-25 00:00 UTC** (log TTL), so "7 d" is **6.4 days**; counts per day divide by 7 only where stated.
- **Growth/day** = `ops.ch_storage_snapshot` (hourly, written by the `clickhouse-workload-rollup` CronJob as `trenchers`, covers `pulse` and `wt`) at 2026-10-01 09:00 minus 2026-09-24 09:00, divided by 7. Net of TTL drops and merges; tables created inside the window (`programs_undecoded`, `quote_price_log`, `trade_key_breaks`, …) show their fill rate, not a steady state.
- Conditions in the window (from P4): lightweight-DELETE regime on candles at 42-48/h since 05:00 UTC; one `candles_1m` re-seed day at 05:12; indexer rollout 05:05 with a 9.7-min live-lane gap and a boot ALTER ladder (the 19 `ALTER` on `trades` and 10 `MODIFY QUERY` on `candles_1s_mv` below are that boot).

## What is in scope

| database | objects (`system.tables`) | storage tables | with active parts | empty | views / MVs / Null |
|---|---|---|---|---|---|
| `pulse` | 64 | 56 | 49 | 7 | 6 MV, 1 View, 1 Null |
| `ops` | 15 | 8 | 8 | 0 | 7 View |
| `wt` | not visible to `ops_mcp_ro` (`system.tables` returns 0 rows for `database = 'wt'`) | 13 seen in `query_log` | 3 (`fills`, `token_identity`, `wallet_coverage`, from `ops.ch_storage_snapshot`) | 10 (absent from the snapshot = no active parts) | 2 MV (`user_daily_mv`, `user_wallet_position_mv`) |

`wt` sizes come from `ops.ch_storage_snapshot`; `wt` engine, sort key, compression ratio and column sizes are **UNKNOWN** (need a user with `SHOW` on `wt`); the `wt` DDL quoted in cards is the migration text. Not present on prod although the code knows them: `pulse.trades_recent` (writer at `persistence/clickhouse.rs:12387`, migration 0093 not applied / flag off), and the transient re-seed pair `pulse.candles_1m_backfill_null` + `candles_1m_backfill_mv` (created and dropped 4x in the window by the re-seed; 81 `INSERT … SELECT` = 43.2 M rows into it in 24 h).

## Method (reproducible SQL, verbatim)

Every statement ran on its own through `ch_query`; two proxy 503s (`error trying to reach service: EOF`) on the `wt` snapshot query were re-run in a narrower form (Q11).

```sql
-- Q1 objects per database
SELECT now() AS ts, database, count() AS n, groupArray(engine) AS engines FROM system.tables
WHERE database NOT IN ('system','INFORMATION_SCHEMA','information_schema') GROUP BY database ORDER BY database LIMIT 50;

-- Q2 table metadata (engine, keys, policy, TTL, granularity, skip indexes, projections, MV dependencies)
SELECT database, name, engine, partition_key AS pk, sorting_key AS sk, primary_key AS prk, storage_policy AS sp, total_rows, total_bytes,
  extract(create_table_query, 'index_granularity = (\\d+)') AS ig, extract(create_table_query, '(TTL [^S]*?)(?: SETTINGS|$)') AS ttl,
  length(extractAll(create_table_query, 'INDEX ')) AS n_idx, length(extractAll(create_table_query, 'PROJECTION ')) AS n_proj,
  dependencies_table AS deps, metadata_modification_time AS mtime
FROM system.tables WHERE database IN ('pulse','ops') ORDER BY total_bytes DESC LIMIT 100;

-- Q3 parts per table
SELECT database AS db, table, countIf(active) AS act, countIf(NOT active) AS inact, uniqExactIf(partition, active) AS parts_n, sumIf(rows, active) AS rows,
  round(sumIf(bytes_on_disk, active)/1048576,1) AS MiB, round(sumIf(data_uncompressed_bytes, active)/greatest(sumIf(data_compressed_bytes, active),1),2) AS ratio,
  groupUniqArrayIf(disk_name, active) AS disks, min(min_time) AS mn, max(max_time) AS mx
FROM system.parts WHERE database IN ('pulse','ops') GROUP BY db, table ORDER BY MiB DESC LIMIT 100;

-- Q4 max active parts in one partition
SELECT db, table, max(n) AS max_parts_per_partition, argMax(partition, n) AS worst_partition
FROM (SELECT database AS db, table, partition, count() AS n FROM system.parts WHERE active AND database IN ('pulse','ops') GROUP BY db, table, partition)
GROUP BY db, table ORDER BY max_parts_per_partition DESC LIMIT 100;

-- Q5 part_log 24 h (+ whole retained window)
WITH now() - INTERVAL 24 HOUR AS t0
SELECT database AS db, table, countIf(event_type='NewPart' AND event_time>=t0) AS np24, sumIf(rows, event_type='NewPart' AND event_time>=t0) AS np_rows24,
  round(sumIf(size_in_bytes, event_type='NewPart' AND event_time>=t0)/1e6,1) AS np_MB24, countIf(event_type='MergeParts' AND event_time>=t0) AS mg24,
  round(sumIf(size_in_bytes, event_type='MergeParts' AND event_time>=t0)/1e6,1) AS mg_MB24, countIf(event_type='MutatePart' AND event_time>=t0) AS mu24,
  countIf(event_type='RemovePart' AND event_time>=t0) AS rm24, countIf(event_type='MovePart' AND event_time>=t0) AS mv24,
  round(sumIf(rows, event_type='NewPart')/7) AS np_rows_day7, countIf(event_type='NewPart')/7 AS np_day7, min(event_time) AS first_ev
FROM system.part_log WHERE event_date >= today() - 7 AND event_time >= now() - INTERVAL 7 DAY AND database IN ('pulse','ops')
GROUP BY db, table ORDER BY np24 DESC LIMIT 100;
-- same with database = 'wt' (Q5w): token_identity 4,962 NewPart / 1,593 MB merged; fills 2,094 / 629 MB; wallet_coverage 28

-- Q6 SELECT 24 h by first table
WITH now() - INTERVAL 24 HOUR AS t0
SELECT tables[1] AS t, count() AS calls, countIf(exception_code=159) AS killed, countIf(type='ExceptionWhileProcessing') AS errs,
  round(sum(read_rows)/1e6,1) AS rr_M, round(sum(read_bytes)/1e9,1) AS rb_GB, round(sum(read_rows)/count()) AS rows_call,
  round(sum(result_rows)/count(),2) AS res_call, quantile(0.95)(query_duration_ms) AS p95, uniq(normalized_query_hash) AS fams, groupUniqArray(3)(user) AS users
FROM system.query_log WHERE event_date >= toDate(t0) AND event_time >= t0 AND type IN ('QueryFinish','ExceptionWhileProcessing')
  AND query_kind='Select' AND length(tables) > 0 GROUP BY t ORDER BY rb_GB DESC LIMIT 120;

-- Q7 SELECT 24 h by any table position
WITH now() - INTERVAL 24 HOUR AS t0
SELECT arrayJoin(tables) AS t, count() AS calls_any, countIf(user='trenchers') AS calls_app, countIf(tables[1] != t) AS calls_not_first
FROM system.query_log WHERE event_date >= toDate(t0) AND event_time >= t0 AND type IN ('QueryFinish','ExceptionWhileProcessing')
  AND query_kind='Select' AND NOT startsWith(t, 'system.') GROUP BY t ORDER BY calls_any DESC LIMIT 120;

-- Q8 whole retained query_log (6.4 d): reads/inserts per table, last read (the REMOVE proof)
WITH now() - INTERVAL 7 DAY AS t0
SELECT arrayJoin(tables) AS t, countIf(query_kind='Select') AS sel7, countIf(query_kind='Select' AND user='trenchers') AS sel7_app,
  countIf(query_kind='Insert') AS ins7, max(if(query_kind='Select', event_time, toDateTime(0))) AS last_sel, min(event_time) AS first_seen
FROM system.query_log WHERE event_date >= toDate(t0) AND event_time >= t0 AND type = 'QueryFinish'
  AND (startsWith(t,'pulse.') OR startsWith(t,'ops.') OR startsWith(t,'wt.')) GROUP BY t ORDER BY sel7 ASC LIMIT 150;

-- Q9 INSERT 24 h by target (MV targets are NOT counted here: their parts are in Q5)
WITH now() - INTERVAL 24 HOUR AS t0
SELECT replaceAll(replaceAll(extract(query, '(?i)INSERT\\s+INTO\\s+(?:TABLE\\s+)?([\\w.`"]+)'), '`', ''), '"', '') AS target, count() AS inserts,
  sum(written_rows) AS w_rows, round(sum(written_bytes)/1e6,1) AS w_MB, countIf(type='ExceptionWhileProcessing') AS errs, quantile(0.95)(query_duration_ms) AS p95,
  groupUniqArray(3)(user) AS users, countIf(position(query,'SELECT')>0) AS ins_select
FROM system.query_log WHERE event_date >= toDate(t0) AND event_time >= t0 AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Insert'
GROUP BY target ORDER BY inserts DESC LIMIT 100;

-- Q10 ALTER / DELETE / DDL 24 h
WITH now() - INTERVAL 24 HOUR AS t0
SELECT query_kind, tables[1] AS t, multiIf(position(query,'UPDATE')>0 AND query_kind='Alter','ALTER UPDATE', position(upper(query),'DELETE')>0,'DELETE',
  position(query,'DROP PARTITION')>0,'DROP PARTITION', position(query,'MODIFY QUERY')>0,'MODIFY QUERY', position(query,'OPTIMIZE')>0,'OPTIMIZE','other') AS op,
  count() AS n, quantile(0.5)(query_duration_ms) AS p50
FROM system.query_log WHERE event_date >= toDate(t0) AND event_time >= t0 AND type='QueryFinish' AND query_kind NOT IN ('Select','Insert')
GROUP BY query_kind, t, op ORDER BY n DESC LIMIT 80;

-- Q11 growth/day and wt sizes from the hourly storage snapshot
WITH (SELECT max(ts) FROM ops.ch_storage_snapshot) AS t1, (SELECT max(ts) FROM ops.ch_storage_snapshot WHERE ts <= t1 - INTERVAL 7 DAY) AS t0
SELECT table, t0, t1, sumIf(rows, ts=t1) AS rows_now, sumIf(rows, ts=t0) AS rows_7d_ago, round((sumIf(rows, ts=t1) - sumIf(rows, ts=t0))/7) AS rows_per_day,
  round((sumIf(bytes_on_disk, ts=t1) - sumIf(bytes_on_disk, ts=t0))/7/1048576, 1) AS MiB_per_day
FROM ops.ch_storage_snapshot WHERE ts IN (t0, t1) GROUP BY table ORDER BY MiB_per_day DESC LIMIT 100;
SELECT table, disk_name, parts, partitions, rows, round(bytes_on_disk/1048576,1) AS MiB, ts FROM ops.ch_storage_snapshot
WHERE ts >= now() - INTERVAL 3 HOUR AND table IN ('fills','token_identity','wallet_coverage','subs','flows','user_feed','user_daily',
  'user_wallet_position','mint_mark','shed','token_dim','watch','holdings') ORDER BY ts DESC LIMIT 20;

-- Q12 columns (per card table; never system.parts_columns)
SELECT table, name, type, compression_codec AS codec, data_compressed_bytes AS c, data_uncompressed_bytes AS u FROM system.columns
WHERE database='pulse' AND table IN (<card tables>) ORDER BY table, position LIMIT 500;

-- Q13 DDL (per card table) and MV wiring
SELECT name, create_table_query FROM system.tables WHERE database='pulse' AND name IN (<card tables>) LIMIT 10;
SELECT database, name, engine, extract(create_table_query, 'TO ([\\w.]+)') AS target, extract(as_select, 'FROM ([\\w.]+)') AS source
FROM system.tables WHERE database IN ('pulse','ops') AND engine IN ('MaterializedView','View','Null') ORDER BY database, name LIMIT 50;
```

**Writer and reader code paths.** `git archive origin/main crates k8s scripts` into a scratch directory, then a Python pass over every `.rs` file outside `tests/` directories, `*tests.rs` files and inline `#[cfg(test)] mod … { }` blocks: readers = `FROM|JOIN [pulse.|ops.|wt.|{DB}.]<table>`; writers = `INSERT INTO <table>`, `build::<Row>(&client, "<table>", …)`, `insert::<Row>("<table>")`, `*_TABLE: &str = "<table>"`; mentions = any `pulse.|ops.|wt.<table>` literal. A table read through a constant or `format!` has no `FROM <name>` literal, so "reader files" is a lower bound; `0*` marks tables that query_log proves are read. `crates/st-db` hits were dropped (Postgres has its own `trades`). The `ops` writers live in `k8s/frankfurt/data/clickhouse-workload-rollup.yaml` (hourly CronJob) and `st-indexer/src/ch_burn_ledger/plan.rs`.

**Columns of the table.** bytes = active `bytes_on_disk`; ratio = uncompressed / compressed data bytes; parts "act/inact (max)" = active / inactive parts (max active in one partition); merge amp = MergeParts bytes ÷ NewPart bytes (24 h); mutations = statements (Q10) and `MutatePart` events (Q5); reads = SELECT calls/day as first table · in any position (killed = Code 159); rows/call and p95 are for first-table calls; "inserts/day" counts direct `INSERT` statements (MV targets show `0` and their parts under new parts/day).

**Decision rules.** REMOVE only with both halves proved: no code reader (no `FROM` site outside tests) **and** no app read in the 6.4 d of query_log, or no active writer (none in code, or gated off in the prod manifest) **and** 0 rows. MOVE-OUT for heartbeat/cache-shaped tables. REDESIGN when a schema-checklist item (`00-plan.md` Stage I list, cited as #n) is measurably violated, with the number. KEEP otherwise.

## The inventory (77 storage tables, sorted by bytes on disk)

| # | table | engine | rows | bytes | parts act/inact (max/partition) · partitions | growth/day (rows · MiB) | inserts/day · new parts/day | merge amp | mutations/day | reads/day (first-table · any) | rows/call | p95 ms | writer | reader files | decision | reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `pulse.trades` | ReplacingMT | 1.78 B | 286.8 GiB | 1675/130 (293) · 497 | 18.43 M · 3509.4 | 19.1 k · 19.1 k | 5.6x | 19 schema ALTER (boot) | 176.2 k · 176.3 k (2805 killed) | 3.21 M | 1,380 | st-indexer writer `flush_rows` → `insert::<TradeRow>("trades")` persistence/clickhouse.… | 42 | **REDESIGN** | #5/#6/#4: 98.8 % of read bytes filter by mint (10-01 verification) on a (slot, signature, event_index) key: 61.9 TB/day, 3.2 M rows/call, 2,805 kills/day; `signature` 50.4 % of column bytes at 1.02x, no codec on 44 of 45 columns; 293 parts in one Blob day-partition |
| 2 | `pulse.transfers` | ReplacingMT | 393.22 M | 39.2 GiB | 2072/123 (331) · 890 | 5.70 M · 540.1 | 17.8 k · 17.9 k | 10.2x | 0 | 1,621 · 1,623 | 26.56 M | 11.9 k | st-indexer writer, `WriterEvent::Transfer` → inserter persistence/clickhouse.rs:18821 (… | 2 | **REDESIGN** | #6/#4: 890 day partitions / 2,072 parts (331 in one) so a mint-first read still opens ~900 parts: 26.6 M rows/call, p95 11.9 s; `signature` 65.4 % of column bytes at 1.27x, no codecs |
| 3 | `pulse.candles_1s` | AggregatingMT | 207.12 M | 13.8 GiB | 173/822 (11) · 32 | 1.65 M · 109.5 | 287 · 19.4 k | 2.7x | 287 DELETE; 48.2 k MutatePart | 57.0 k · 57.1 k | 21.9 k | 35 | MV `candles_1s_mv` FROM pulse.trades (every trades insert); repair re-fold `INSERT INTO… | 4 | **REDESIGN** | #7/#4: 287 lightweight DELETEs/day → 48,233 MutatePart/day and 822 inactive vs 173 active parts; agg-state columns uncompressed (open/close 1.30x, high/low/vol ~1.00x) |
| 4 | `pulse.trader_pnl_daily` | AggregatingMT | 150.95 M | 10.5 GiB | 30/125 (12) · 3 | 3.79 M · 272.5 | 0 · 19.1 k | 4.7x | 0 | 8 · 8 | 58.14 M | 132.9 k | MV `trader_pnl_daily_mv` FROM pulse.trades | 3 | **REDESIGN** | #5: 8 reads/day each scanning 58 M rows (p95 133 s) because readers group by trader on a (mint, trader, day) key; `trader` 57 % of column bytes at 1.06x; 19 k parts/day for 8 reads |
| 5 | `pulse.holder_state` | ReplacingMT | 169.11 M | 9.1 GiB | 20/125 (19) · 1 | 8.33 M · 458.6 | 17.4 k · 17.4 k | 5.1x | 0 | 5,710 · 5,711 (1 killed) | 2.20 M | 873 | st-indexer writer, `WriterEvent::HolderState` → inserter persistence/clickhouse.rs:1908… | 3 | **REDESIGN** | #8/#7/#4: no TTL, +8.3 M rows/day (+459 MiB/day), 2.2 M rows/call for 45 result rows; `owner` 77 % of column bytes at 1.00x |
| 6 | `pulse.candles_1m` | AggregatingMT | 70.40 M | 4.8 GiB | 645/2714 (10) · 366 | 476.5 k · 29.7 | 81 · 19.6 k | 6.8x | 287 DELETE + 81 DROP PARTITION; 182.0 k MutatePart | 10.3 k · 10.3 k | 394.9 k | 117 | MV `candles_1m_mv` FROM pulse.candles_1s; re-seed via `candles_1m_backfill_null` candle… | 2 | **REDESIGN** | #6/#7: 366 day partitions → 395 k rows/call (1 h/1 d charts ~690 k); 287 DELETEs/day → 181,976 MutatePart/day, 2,714 inactive parts |
| 7 | `pulse.trades_unpriced` | ReplacingMT | 30.79 M | 2.9 GiB | 114/135 (10) · 29 | 1.48 M · 144.2 | 17.8 k · 17.8 k | 48.0x | 0 | 721 · 19.6 k | 208.1 k | 86 | st-indexer writer quarantine `insert::<UnpricedTradeRow>` persistence/clickhouse.rs:175… | 6 | **REDESIGN** | #5: ORDER BY (reason, mint, …) while readers filter mint: 208 k rows/call; 48x merge amplification (10.2 GB merged for 213 MB inserted) |
| 8 | `pulse.cohorts` | ReplacingMT | 4.29 M | 2.2 GiB | 15/85 (16) · 1 | 55.0 k · 64.4 | 12.1 k · 12.1 k | 3.5x | 0 | 24.3 k · 24.3 k | 41.1 k | 92 | st-indexer writer, `WriterEvent::Cohort` → inserter persistence/clickhouse.rs:18704 | 3 | **REDESIGN** | #10/#4: point reads 24 k/day at 41 k rows/call for 0.56 rows; `bundlers` Array(String) 60 % of column bytes at 1.04x; 2.0 GB/day written for 167 k rows (12 KB/row re-append) |
| 9 | `pulse.mint_daily` | AggregatingMT | 6.69 M | 1.7 GiB | 50/126 (10) · 20 | 95.0 k · 25.6 | 0 · 19.1 k | 3.9x | 0 | 151.5 k · 151.5 k (9 killed) | 202.4 k | 44 | MV `mint_daily_mv` FROM pulse.trades; `mint_daily_backfill_mv` FROM the Null table (min… | 6 | **REDESIGN** | #10/#4: 151 k point reads/day at 202 k rows/call for 2.2 rows = 1.6 TB/day; first_sig + last_sig 73 % of column bytes at 1.06x |
| 10 | `pulse.creates` | ReplacingMT | 4.24 M | 1.2 GiB | 14/184 (14) · 1 | 57.0 k · 16.3 | 16.8 k · 16.8 k | 179.5x | 0 | 179.0 k · 179.0 k (1 killed) | 169.1 k | 23 | st-indexer writer, `WriterEvent::Create` → inserter persistence/clickhouse.rs:18664 | 17 | **REDESIGN** | #10/#11: 179 k reads/day at 169 k rows/call (point LIMIT 1 ~80 k) = 1.9 TB/day; 14 parts x 8,192 granularity; 179x merge amplification |
| 11 | `wt.fills` | ReplacingMT | 6.58 M | 617.1 MiB | 1854/UNKNOWN (UNKNOWN) · 1252 | 311.0 k · 28.3 | 549 · 2,094 | 12.1x | 0 | 41 · 41 | 1.66 M | 3,118 | st-api wallet_ledger/ch.rs:279 | 2 | **REDESIGN** | #6: PARTITION BY intDiv(slot, 216000) under a wallet-first key → 1,252 partitions / 1,854 parts; 549 inserts → 2,094 parts/day; 1.66 M rows/call |
| 12 | `pulse.token_card` | ReplacingMT | 2.66 M | 609.9 MiB | 11/125 (13) · 1 | 157.8 k · 36.7 | 17.8 k · 17.8 k | 51.4x | 0 | 180.0 k · 185.1 k | 42.6 k | 76 | st-indexer writer, `WriterEvent::TokenCard` → inserter persistence/clickhouse.rs:19655 … | 5 | **REDESIGN** | #10/#11: 180 k reads/day at 42.6 k rows/call = 0.5 TB/day despite granularity 1,024 (11 parts); 51x merge amplification |
| 13 | `pulse.holder_snapshots` | ReplacingMT | 1.59 M | 455.8 MiB | 10/18 (10) · 1 | 4,902 · 1.3 | 2,137 · 2,138 | 154.6x | 0 | 42.5 k · 42.5 k | 34.0 k | 12 | st-indexer writer, `WriterEvent::HolderSnapshot` → inserter persistence/clickhouse.rs:1… | 2 | **REDESIGN** | #10/#8: 42.5 k reads/day at 34 k rows/call for 0.25 rows; no TTL; `top_owners` Array(String) 75 % of column bytes |
| 14 | `pulse.programs_undecoded` | ReplacingMT | 2.14 M | 382.1 MiB | 31/12 (6) · 7 | 304.6 k · 54.4 | 1,432 · 1,433 | 5.5x | 0 | 0 · 0 | 0 | 0 | st-indexer writer, `WriterEvent::UndecodedPrograms` → inserter persistence/clickhouse.r… | 3 | **REDESIGN** | #1/#4: no code reader (2 human reads in 6.4 d); `signatures` Array(String) sample = 89 % of column bytes at 1.04x; 1.4 k parts/day |
| 15 | `pulse.wallet_links` | ReplacingMT | 3.48 M | 281.6 MiB | 7/36 (7) · 1 | 34.6 k · 3.4 | 5,942 · 5,943 | 236.5x | 0 | 14.0 k · 14.0 k (7 killed) | 189.1 k | 69 | st-indexer writer, `WriterEvent::WalletLink` → inserter persistence/clickhouse.rs:19136… | 3 | **REDESIGN** | #10/#4: 14 k reads/day at 189 k rows/call (180 GB/day); `wallet` 53 % of column bytes at 1.00x; 236x merge amplification |
| 16 | `pulse.coverage` | ReplacingMT | 2.48 M | 150.2 MiB | 8/34 (8) · 1 | 33.6 k · 2.1 | 7,171 · 7,171 | 516.7x | 0 | 225.9 k · 226.0 k | 48.3 k | 9 | st-indexer writer, `WriterEvent::Coverage` / `CoverageDurable` → inserter persistence/c… | 4 | **REDESIGN** | #10 + move the indexer's lookups to its cache: 226 k reads/day at 48 k rows/call for 0.22 rows (0.6 TB/day); 517x merge amplification |
| 17 | `pulse.mint_price_summary` | AggregatingMT | 2.47 M | 135.7 MiB | 10/137 (8) · 1 | 53.1 k · 2.9 | 0 · 19.4 k | 51.5x | 0 | 47.9 k · 47.9 k | 45.7 k | 15 | MV `mint_price_summary_mv` FROM pulse.candles_1s; backfill mint_price_summary_backfill.… | 4 | **REDESIGN** | #9: retire into mint_daily (final doc G.5): 48 k point reads/day at 45.7 k rows/call; 11.2 GB/day of merges (51x) to keep 136 MiB; ratio 1.06 |
| 18 | `pulse.holder_book_meta` | ReplacingMT | 2.17 M | 127.4 MiB | 10/190 (10) · 1 | 57.7 k · 3.4 | 17.9 k · 17.9 k | 125.3x | 0 | 162.3 k · 162.3 k (6 killed) | 69.6 k | 23 | st-indexer writer, `WriterEvent::HolderBookMeta` → inserter persistence/clickhouse.rs:1… | 2 | **REDESIGN** | #10/#11: 162 k reads/day at 69.6 k rows/call for 1 row (0.6 TB/day); 17.9 k inserts/day, 125x merge amplification, 190 inactive parts |
| 19 | `pulse.slot_expected` | ReplacingMT | 6.61 M | 82.7 MiB | 54/190 (6) · 23 | 321.7 k · 4.0 | 17.2 k · 17.2 k | 693.1x | 0 | 874 · 875 | 71.1 k | 9 | st-indexer writer, `WriterEvent::SlotExpected` → inserter persistence/clickhouse.rs:196… | 1 | **REDESIGN** | #6/#11: day partition on `flushed_at` + 17 k inserts/day → 14.6 GB/day merged for 21 MB inserted (693x) |
| 20 | `pulse.quote_price_log` | MT | 2.96 M | 74.0 MiB | 14/198 (7) · 2 | 421.0 k · 10.5 | 17.8 k · 17.8 k | 227.8x | 0 | 1,245 · 1,245 | 78.7 k | 25 | st-indexer writer, `WriterEvent::QuotePriceLog` → inserter persistence/clickhouse.rs:19… | 2 | **REDESIGN** | #11: 17.8 k inserts/day → 15.1 GB/day merged for 66 MB inserted (228x), the largest small-table merge load; 1.2 k reads/day |
| 21 | `wt.token_identity` | ReplacingMT | 560.9 k | 74.0 MiB | 7/UNKNOWN (UNKNOWN) · 1 | 11.7 k · 1.5 | 4,929 · 4,962 | 126.5x | 0 | 12.3 k · 12.3 k | 24.1 k | 141 | st-api wallet_ledger/ch.rs:752; st-indexer identity_ch.rs:378 | 4 | **REDESIGN** | #10/#11: 12.3 k reads/day at 24 k rows/call (39 GB/day); 4.9 k inserts/day → 1.6 GB/day merged (126x) |
| 22 | `pulse.fee_claims` | MT | 659.6 k | 60.4 MiB | 8/65 (9) · 1 | 41.9 k · 3.9 | 9,485 · 9,485 | 288.2x | 0 | 0 · 0 | 0 | 0 | st-indexer writer `flush_fee_claims` persistence/clickhouse.rs:17147 | 2 | **REDESIGN** | #11/#8: 9.5 k inserts/day (4 rows each) → 6.1 GB/day merged (288x); no TTL; reader wired (marks.rs:1968) but 0 calls in 6.4 d |
| 23 | `pulse.graduations` | ReplacingMT | 337.2 k | 47.6 MiB | 9/52 (9) · 1 | 4,554 · 0.7 | 4,746 · 4,749 | 829.5x | 0 | 171.0 k · 171.5 k | 38.4 k | 9 | st-indexer writer, `WriterEvent::Graduate` → inserter persistence/clickhouse.rs:18685 (… | 5 | **REDESIGN** | #10/#11: 171 k point reads/day at 38 k rows/call (0.35 TB/day) on a 337 k-row table; 829x merge amplification |
| 24 | `pulse.pools` | ReplacingMT | 372.3 k | 35.9 MiB | 3/176 (4) · 1 | 30.8 k · 3.0 | 17.3 k · 17.3 k | 9.1x | 0 | 2,000 · 2,005 | 349.7 k | 225 | st-indexer pool_topology.rs:401 `INSERT INTO pulse.pools … VALUES` | 6 | **REDESIGN** | #11/#5: 4.9 M rows/day re-appended into a 372 k-row table (13x its size/day); reads scan ~the whole table (350 k rows/call) |
| 25 | `pulse.exec_fee_inflated` | ReplacingMT | 251.3 k | 13.0 MiB | 8/21 (8) · 1 | 26.1 k · 1.3 | 4,743 · 4,743 | 602.5x | 0 | 0 · 0 | 0 | 0 | st-indexer writer, `WriterEvent::ExecFeeInflated` → inserter persistence/clickhouse.rs:… | 0 | **REMOVE** | no reader: 0 FROM sites in code, 0 app SELECTs in 6.4 d (1 human read 09-27); 4.7 k parts/day + 3.7 GB/day merges for an unread worklist |
| 26 | `pulse.txs_undecodable` | ReplacingMT | 15.0 k | 8.0 MiB | 34/1163 (5) · 11 | 2,005 · 1.0 | 1,428 · 1,429 | 254.7x | 5,747 ALTER UPDATE; 146.1 k MutatePart | 4,024 · 4,024 | 4,332 | 20 | st-indexer writer, `WriterEvent::UndecodableWindow` → inserter persistence/clickhouse.r… | 1 | **REDESIGN** | #7: 5,747 ALTER UPDATE/day as a claim queue → 146,056 MutatePart/day and 1,163 inactive parts on an 8 MiB table |
| 27 | `pulse.ingest_breaks` | ReplacingMT | 239.5 k | 6.5 MiB | 6/0 (6) · 1 | 18.5 k · 0.5 | 934 · 934 | 25.5x | 0 | 5,517 · 5,600 | 98.4 k | 59 | st-indexer slot_ledger.rs:3769, consistency_jobs.rs:2089, recount.rs:1101, restart_gap.… | 6 | **REDESIGN** | #5: 5.5 k reads/day at 98 k rows/call (40 % of the table) for 7 rows; key (kind, slot_from, slot_to) |
| 28 | `pulse.dex_checked` | ReplacingMT | 172.2 k | 5.9 MiB | 6/24 (6) · 1 | 2,513 · 0.1 | 2,742 · 2,747 | 396.0x | 0 | 0 · 0 | 0 | 0 | st-indexer writer, `WriterEvent::DexChecked` → inserter persistence/clickhouse.rs:19291 | 0 | **REMOVE** | no reader: 0 FROM sites in code (registry hydrates the badge from token_card), 0 app SELECTs in 6.4 d (1 human) |
| 29 | `ops.query_burn_hourly` | MT | 63.5 k | 5.1 MiB | 6/3 (5) · 2 | 9,075 · 0 | 24 · 24 | 2.9x | 0 | 496 · 496 | 30.5 k | 23 | st-indexer ch_burn_ledger/plan.rs:322 `INSERT INTO ops.query_burn_hourly … SELECT` (hou… | — | **KEEP** | burn ledger read by st-indexer 496/day; 24 parts/day |
| 30 | `ops.ch_query_shapes_hourly` | MT | 104.7 k | 3.9 MiB | 6/0 (3) · 2 | 5,729 · 0 | 24 · 24 | 14.5x | 0 | 26 · 26 | 3,725 | 9 | CronJob `clickhouse-workload-rollup` k8s/frankfurt/data/clickhouse-workload-rollup.yaml… | — | **KEEP** | program measurement history (Stage Q source); 24 parts/day |
| 31 | `pulse.trade_key_breaks` | MT | 38.2 k | 3.3 MiB | 6/0 (4) · 2 | 5,409 · 0.5 | 148 · 149 | 17.3x | 0 | 4 · 86 | 24.7 k | 19 | st-indexer persistence/clickhouse.rs:15624 | 0* | **KEEP** | ledger read 81/day by the app (fork/collision evidence, Stage W input); 149 parts/day |
| 32 | `pulse.holder_book` | MT | 67.7 k | 3.3 MiB | 5/0 (5) · 1 | 0 · 0 | 875 · 875 | 7.9x | 0 | 156 · 156 | 25.0 k | 305 | st-indexer holder_book.rs:753 | 1 | **MOVE-OUT** | cache-shaped: TTL 2 h snapshot of huge-mint books; 917 k rows/day written to hold 68 k (13.5x/day); 156 reads/day returning 0.05 rows/call |
| 33 | `pulse.creator_launch_history` | ReplacingMT | 34.4 k | 1.9 MiB | 6/0 (6) · 1 | 4,888 · 0.3 | 286 · 286 | 17.1x | 0 | 336 · 336 | 30.2 k | 31 | st-indexer dev_lifetime.rs:127 | 0* | **KEEP** | 336 reads/day, 286 inserts/day, 2 MiB |
| 34 | `pulse.wallet_transfers` | ReplacingMT | 9,461 | 1.2 MiB | 82/0 (2) · 63 | 124 · 0 | 73 · 73 | 2.0x | 0 | 1 · 1 | 9,413 | 34 | st-indexer writer, `WriterEvent::WalletTransfer` → inserter persistence/clickhouse.rs:1… | 0* | **REMOVE** | no reader: 0 FROM sites in code, 0 app SELECTs in 6.4 d (7 human); 82 parts / 63 partitions on hot_cold for 9.5 k rows |
| 35 | `ops.ch_query_shapes` | ReplacingMT | 9,009 | 1.2 MiB | 3/0 (3) · 1 | 407 · 0 | 24 · 18 | 12.0x | 0 | 0 · 0 | 0 | 0 | CronJob clickhouse-workload-rollup.yaml:324 | — | **KEEP** | shape-text dictionary for Stage Q/P2; 0 reads in 6.4 d, 24 inserts/day |
| 36 | `ops.ch_parts_hourly` | MT | 50.6 k | 1.0 MiB | 5/0 (3) · 2 | 2,508 · 0 | 24 · 24 | 153.0x | 0 | 2 · 2 | 27.9 k | 11 | CronJob clickhouse-workload-rollup.yaml:343 | — | **KEEP** | program measurement history (part churn); human reads |
| 37 | `pulse.venue_reconciler_price_events` | MT | 17.7 k | 0.9 MiB | 5/6 (5) · 1 | 841 · 0 | 915 · 915 | 734.7x | 0 | 6 · 18 | 17.6 k | 19 | st-indexer venue_reconciler.rs | 1 | **KEEP** | bug-evidence log read by humans (22 reads/6.4 d); 915 one-row inserts/day (Stage W: batch) |
| 38 | `pulse.candle_repair_queue` | ReplacingMT | 15.2 k | 0.7 MiB | 5/8 (5) · 1 | 2,166 · 0.1 | 196 · 196 | 225.2x | 0 | 833 · 836 | 113.1 k | 160 | st-indexer candle_repair.rs:157 | 0* | **KEEP** | repair queue (Stage C); 833 reads/day |
| 39 | `pulse.dex_orders` | MT | 22.1 k | 0.6 MiB | 4/2 (4) · 1 | 256 · 0 | 174 · 174 | 543.5x | 0 | 809 · 809 | 7,921 | 8 | st-indexer writer, `WriterEvent::DexOrder` → persistence/clickhouse.rs:19255 | 1 | **KEEP** | marks endpoint 809 reads/day, 174 inserts/day |
| 40 | `pulse.shed_ranges` | ReplacingMT | 32.0 k | 0.6 MiB | 7/30 (2) · 4 | 912 · 0 | 4,317 · 4,317 | 170.2x | 0 | 28 · 28 | 4,366 | 45 | st-indexer persistence/clickhouse.rs:3449 / shed_redrive.rs:234 | 0* | **KEEP** | shed ledger (Stage W); 4.3 k inserts/day for 912 net rows/day (170x merge) noted for Stage W |
| 41 | `ops.ch_storage_snapshot` | MT | 15.8 k | 0.3 MiB | 4/0 (2) · 2 | 1,101 · 0 | 24 · 24 | 21.0x | 0 | 1 · 1 | 14.6 k | 6 | CronJob clickhouse-workload-rollup.yaml:405 | — | **KEEP** | hourly size history (this inventory's growth source) |
| 42 | `pulse.token_boosts` | MT | 16.7 k | 0.2 MiB | 3/0 (3) · 1 | 398 · 0 | 54 · 54 | 100.0x | 0 | 0 · 0 | 0 | 0 | st-indexer `flush_token_boosts` persistence/clickhouse.rs:17311 | 2 | **KEEP** | reader wired (marks.rs:2355) though 0 calls in 6.4 d; 54 inserts/day, 0.2 MiB |
| 43 | `ops.resource_pressure_hourly` | MT | 14.7 k | 0.2 MiB | 3/3 (2) · 2 | 2,097 · 0 | 24 · 24 | 10.0x | 0 | 314 · 314 | 12.1 k | 19 | st-indexer ch_burn_ledger | — | **KEEP** | read by st-indexer 314/day |
| 44 | `ops.ch_server_snapshot` | MT | 12.8 k | 0.1 MiB | 4/0 (2) · 2 | 792 · 0 | 24 · 24 | n/a | 0 | 0 · 0 | 0 | 0 | CronJob clickhouse-workload-rollup.yaml:424 | — | **KEEP** | hourly server counters (program history); 0 reads in 6.4 d, 0.1 MiB |
| 45 | `pulse.transfers_backfill_capped` | ReplacingMT | 578 | 0.0 MiB | 1/0 (1) · 1 | 81 · 0 | 248 · 248 | 5.0x | 0 | 0 · 0 | 0 | 0 | st-indexer transfers_backfill.rs:1205 | 1 | **KEEP** | backfill cursor table read by transfers_backfill.rs:463; negligible |
| 46 | `pulse.candle_day_trust` | ReplacingMT | 335 | 0.0 MiB | 2/0 (2) · 1 | 48 · 0 | 422 · 422 | 3.5x | 0 | 2,371 · 2,371 | 586 | 9 | st-indexer candle_trust.rs:76 | 0* | **KEEP** | trust ledger, 2.4 k reads/day (Stage C) |
| 47 | `pulse.creates_provisional` | ReplacingMT | 32 | 0.0 MiB | 1/0 (1) · 1 | 5 · 0 | 4 · 4 | — | 0 | 0 · 2 | 0 | 0 | st-indexer writer persistence/clickhouse.rs:18648 | 1 | **KEEP** | provisional creates, 4 inserts/day |
| 48 | `pulse.candles_1m_backfill_ledger` | ReplacingMT | 351 | 0.0 MiB | 1/0 (1) · 1 | 1 · 0 | 243 · 243 | 1.5x | 0 | 2,902 · 2,904 | 317 | 4 | st-indexer candle_backfill.rs:2021 | 3 | **KEEP** | re-seed ledger, 2.9 k reads/day (Stage C decides its end) |
| 49 | `pulse.mint_daily_backfill_ledger` | ReplacingMT | 448 | 0.0 MiB | 2/0 (2) · 1 | 0 · 0 | 0 · 0 | — | 0 | 644 · 968 | 1,728 | 8 | st-indexer mint_daily_backfill.rs:470 | 2 | **KEEP** | gate ledger, 968 reads/day |
| 50 | `pulse.transfers_backfill_cursor` | ReplacingMT | 3 | 0.0 MiB | 3/0 (3) · 1 | 1 · 0 | 303 · 303 | 0.3x | 0 | 5 · 5 | 1 | 11 | st-indexer transfers_backfill.rs:1235 | 1 | **KEEP** | progress cursor, 303 one-row inserts/day (negligible) |
| 51 | `pulse.watermark` | ReplacingMT | 5 | 0.0 MiB | 4/114 (1) · 1 | 0 · 0 | 17.1 k · 17.1 k | 0.2x | 0 | 2,886 · 2,886 | 3 | 7 | st-indexer writer persistence/clickhouse.rs:18788 + gap_heal.rs:3614 + live_frontier.rs… | 3 | **MOVE-OUT** | heartbeat-shaped: 17,078 one-row inserts/day to keep 5 rows; 114 inactive parts → Redis |
| 52 | `pulse.mint_daily_confirmed` | ReplacingMT | 62 | 0.0 MiB | 1/0 (1) · 1 | 1 · 0 | 1 · 1 | — | 0 | 3 · 4 | 61 | 10 | st-indexer mint_daily.rs:1326 | 0* | **KEEP** | daily confirmation ledger, 1 insert/day |
| 53 | `pulse.token_card_backfill_ledger` | ReplacingMT | 64 | 0.0 MiB | 1/0 (1) · 1 | 0 · 0 | 0 · 0 | — | 0 | 2 · 2 | 64 | 3 | st-indexer token_card_backfill.rs:481 | 1 | **KEEP** | read at boot |
| 54 | `pulse.schema_fingerprint` | ReplacingMT | 1 | 0.0 MiB | 1/0 (1) · 1 | 0 · 0 | 1 · 1 | — | 0 | 4 · 4 | 1 | 3 | st-indexer persistence/clickhouse.rs:9268 | 1 | **KEEP** | read at boot |
| 55 | `pulse.ingest_pins` | MT | 3 | 0.0 MiB | 1/0 (1) · 1 | 0 · 0 | 0 · 0 | — | 0 | 6 · 6 | 3 | 2 | st-indexer persistence/clickhouse.rs:6164 | 1 | **KEEP** | read at boot |
| 56 | `pulse.slot_shortfall` | ReplacingMT | 1 | 0.0 MiB | 1/0 (1) · 1 | 0 · 0 | 0 · 0 | — | 0 | 292 · 292 | 2 | 14 | st-indexer slot_ledger.rs:3308 | 1 | **KEEP** | writer slot_ledger.rs:3308 (no rows written in 6.4 d), 292 reads/day |
| 57 | `pulse.slot_shortfall_judged` | ReplacingMT | 1 | 0.0 MiB | 1/0 (1) · 1 | 0 · 0 | 0 · 0 | — | 0 | 0 · 292 | 0 | 0 | st-indexer slot_ledger.rs:3324 | 1 | **KEEP** | joined by the slot_shortfall read (292/day) |
| 58 | `pulse.candle_repair_owner` | ReplacingMT | 1 | 0.0 MiB | 1/0 (1) · 1 | 0 · 0 | 2 · 2 | — | 0 | 474 · 474 | 5 | 4 | st-indexer candle_repair.rs:218/243 | 0* | **KEEP** | repair lease row, 474 reads/day |
| 59 | `pulse.mint_daily_repair_pending` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 1 DELETE | 2 · 2 | 0 | 12 | st-indexer rollup_repair.rs:224, quote_scale_repair.rs:931 | 0* | **KEEP** | empty by TTL; writer rollup_repair.rs:224 active, read 2/day |
| 60 | `pulse.trader_pnl_backfill_ledger` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | st-indexer trader_pnl_backfill.rs:464 | 3 | **KEEP** | empty ledger of an operator switch (TRADER_PNL_BACKFILL=0 on prod); 0 bytes |
| 61 | `pulse.exports` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | st-indexer cold_export.rs:345 | 1 | **REMOVE** | no writer: cold export inert (S3_EXPORT_* unset in k8s/frankfurt), 0 rows since 06-12, 0 queries in 6.4 d |
| 62 | `pulse.mint_decimals` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none | 0 | **REMOVE** | no writer, no reader: 0 code sites (one comment), 0 rows, 0 queries in 6.4 d |
| 63 | `pulse.mint_decimals_conflicts` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none | 0 | **REMOVE** | no writer, no reader: 0 code sites, 0 rows, 0 queries in 6.4 d |
| 64 | `pulse.candle_unsafe_mints` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none | 0 | **REMOVE** | no writer, no reader: 0 code sites, 0 rows, 0 queries in 6.4 d |
| 65 | `pulse.candle_unsafe_days` | ReplacingMT | 0 | 0.0 MiB | 0/0 (0) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none | 0 | **REMOVE** | no writer, no reader: 0 code sites, 0 rows, 0 queries in 6.4 d |
| 66 | `ops.ch_partition_age_reads_hourly` | MT | 5,387 | 0.0 MiB | 4/0 (3) · 2 | 257 · 0 | 24 · 24 | n/a | 0 | 3 · 3 | 5,151 | 6 | CronJob clickhouse-workload-rollup.yaml:371 | — | **KEEP** | program measurement history; human reads |
| 67 | `wt.wallet_coverage` | ReplacingMT | 347 | 0.0 MiB | 1/UNKNOWN (UNKNOWN) · 1 | 10 · 0 | 28 · 28 | 5.0x | 0 | 129 · 129 | 344 | 9 | st-api wallet_ledger/ch.rs:471 | 1 | **KEEP** | coverage ledger for wallet backfill, 129 reads/day |
| 68 | `wt.shed` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | st-wallet-tracking sink.rs | 2 | **KEEP** | empty; reader read.rs:265 and writer sink.rs (seed_rev) in code, 0 queries in 6.4 d: decide with the wt lane |
| 69 | `wt.subs` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none in code | 0 | **REMOVE** | no writer, no reader: no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts (storage snapshot) |
| 70 | `wt.flows` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none in code | 0 | **REMOVE** | no writer, no reader: no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts |
| 71 | `wt.user_feed` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none | 0 | **REMOVE** | no writer ("No wt.user_feed write", wallet_ledger/mod.rs:36), 0 INSERT/SELECT in 6.4 d, no active parts |
| 72 | `wt.user_daily` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | MV `wt.user_daily_mv` FROM wt.user_feed | 0 | **REMOVE** | fed only by user_daily_mv from the never-written user_feed; 0 SELECT in 6.4 d, no active parts |
| 73 | `wt.user_wallet_position` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | MV `wt.user_wallet_position_mv` FROM wt.user_feed | 0 | **REMOVE** | fed only by an MV from the never-written user_feed; 0 SELECT in 6.4 d, no active parts |
| 74 | `wt.mint_mark` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none in code | 0 | **REMOVE** | no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts |
| 75 | `wt.token_dim` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none in code | 0 | **REMOVE** | no SQL site in code (superseded by wt.token_identity), 0 INSERT/SELECT in 6.4 d, no active parts |
| 76 | `wt.watch` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none in code | 0 | **REMOVE** | no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts |
| 77 | `wt.holdings` | UNKNOWN | 0 | 0.0 MiB | 0/- (-) · 0 | 0 · 0 | 0 · 0 | — | 0 | 0 · 0 | 0 | 0 | none in code | 0 | **REMOVE** | no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts |

\* read through a table-name constant: no `FROM <name>` literal in code, query_log proves the reads.

### Views, materialized views and the Null table (17 objects, 0 bytes of their own)

| object | engine | source → target | decision | note |
|---|---|---|---|---|
| `pulse.candles_1s_mv` | MV | `pulse.trades` → `pulse.candles_1s` | KEEP | 10 `MODIFY QUERY` re-applied at every indexer boot (formula ladder; Stage C) |
| `pulse.candles_1m_mv` | MV | `pulse.candles_1s` → `pulse.candles_1m` | KEEP | chained 1 s → 1 m (final doc keeps it) |
| `pulse.mint_daily_mv` | MV | `pulse.trades` → `pulse.mint_daily` | KEEP | follows the `mint_daily` redesign |
| `pulse.trader_pnl_daily_mv` | MV | `pulse.trades` → `pulse.trader_pnl_daily` | KEEP | follows the `trader_pnl_daily` redesign |
| `pulse.mint_price_summary_mv` | MV | `pulse.candles_1s` → `pulse.mint_price_summary` | REDESIGN | retired with its target (final doc G.5); 19.4 k parts/day, 11.2 GB/day merges |
| `pulse.mint_daily_backfill_mv` | MV | `pulse.mint_daily_backfill_null` → `pulse.mint_daily` | KEEP | Null-table backfill pattern; idle in the window |
| `pulse.mint_daily_backfill_null` | Null | — | KEEP | 0 bytes; the backfill entry point |
| `pulse.trades_ohlc` | View | `pulse.trades` | KEEP | audit view (migrations 0123/0128/0133), 8 human reads in 6.4 d |
| `ops.v_ch_reads_daily`, `v_ch_top_shapes_daily`, `v_ch_trades_scans_daily` | View | `ops.ch_query_shapes_hourly` | KEEP | re-created 24x/day by the CronJob (`CREATE` in Q10) |
| `ops.v_ch_writes_daily` | View | `ops.ch_parts_hourly` | KEEP | same |
| `ops.v_ch_storage_latest` | View | `ops.ch_storage_snapshot` | KEEP | same |
| `ops.v_ch_partition_age_daily` | View | `ops.ch_partition_age_reads_hourly` | KEEP | same |
| `ops.v_ch_counters_daily` | View | `ops.ch_server_snapshot` | KEEP | same |
| `wt.user_daily_mv`, `wt.user_wallet_position_mv` | MV | `wt.user_feed` → `wt.user_daily` / `wt.user_wallet_position` | REMOVE | source table is never written (`st-api/src/wallet_ledger/mod.rs:36`); 0 activity in 6.4 d |

## Summary

### Counts and bytes per decision (77 storage tables; views/MVs listed above add 14 KEEP, 1 REDESIGN, 2 REMOVE)

| decision | tables | of which pulse / ops / wt | bytes on disk | share |
|---|---|---|---|---|
| KEEP | 32 | 22 / 8 / 2 | 20.0 MiB | 0.005 % |
| REDESIGN | 26 | 24 / 0 / 2 | 375.3 GiB (384,352 MiB) | 99.99 % |
| REMOVE | 17 | 8 / 0 / 9 | 20.1 MiB | 0.005 % |
| MOVE-OUT | 2 | 2 / 0 / 0 | 3.3 MiB | 0.001 % |
| **total** | **77** | 56 / 8 / 13 | **375.4 GiB** | |

Everything that holds bytes or costs reads is REDESIGN: 26 tables carry 99.99 % of the bytes and 72.0 TB/day of SELECT bytes (first-table attribution; all SELECTs together read ~71-73 TB/day). The KEEP set is ledgers, leases and the program's own `ops` history (all < 6 MiB each). REMOVE and MOVE-OUT free almost no disk; their value is part churn: the REMOVE/MOVE-OUT tables with writers create **25,516 new parts/day** (watermark 17,078, exec_fee_inflated 4,743, dex_checked 2,747, holder_book 875, wallet_transfers 73) and **~5.0 GB/day of merge writes** (exec_fee_inflated 3.7, dex_checked 0.9, holder_book 0.4).

### Top 10 REDESIGN candidates by (bytes read/day + merge writes/day)

| rank | table | bytes read/day (GB) | merge writes/day (GB) | sum (GB) | headline |
|---|---|---|---|---|---|
| 1 | `pulse.trades` | 61,915.3 | 26.2 | 61,941.5 | #5/#6/#4: 98.8 % of read bytes filter by mint (10-01 verification) on a (slot, signature, event_index) key: 61.9 TB/day, 3.2 M rows/call, 2,805 kills/day; `signature` 50.4 % of column bytes at 1.02x, no codec on 44 of 45 columns; 293 parts in one Blob day-partition |
| 2 | `pulse.transfers` | 2,294.0 | 5.5 | 2,299.5 | #6/#4: 890 day partitions / 2,072 parts (331 in one) so a mint-first read still opens ~900 parts: 26.6 M rows/call, p95 11.9 s; `signature` 65.4 % of column bytes at 1.27x, no codecs |
| 3 | `pulse.creates` | 1,938.1 | 10.4 | 1,948.5 | #10/#11: 179 k reads/day at 169 k rows/call (point LIMIT 1 ~80 k) = 1.9 TB/day; 14 parts x 8,192 granularity; 179x merge amplification |
| 4 | `pulse.mint_daily` | 1,618.1 | 4.0 | 1,622.1 | #10/#4: 151 k point reads/day at 202 k rows/call for 2.2 rows = 1.6 TB/day; first_sig + last_sig 73 % of column bytes at 1.06x |
| 5 | `pulse.holder_state` | 1,004.4 | 10.0 | 1,014.4 | #8/#7/#4: no TTL, +8.3 M rows/day (+459 MiB/day), 2.2 M rows/call for 45 result rows; `owner` 77 % of column bytes at 1.00x |
| 6 | `pulse.holder_book_meta` | 624.1 | 7.1 | 631.2 | #10/#11: 162 k reads/day at 69.6 k rows/call for 1 row (0.6 TB/day); 17.9 k inserts/day, 125x merge amplification, 190 inactive parts |
| 7 | `pulse.coverage` | 601.4 | 4.8 | 606.2 | #10 + move the indexer's lookups to its cache: 226 k reads/day at 48 k rows/call for 0.22 rows (0.6 TB/day); 517x merge amplification |
| 8 | `pulse.token_card` | 506.3 | 6.7 | 513.0 | #10/#11: 180 k reads/day at 42.6 k rows/call = 0.5 TB/day despite granularity 1,024 (11 parts); 51x merge amplification |
| 9 | `pulse.graduations` | 345.6 | 4.2 | 349.8 | #10/#11: 171 k point reads/day at 38 k rows/call (0.35 TB/day) on a 337 k-row table; 829x merge amplification |
| 10 | `pulse.candles_1m` | 289.2 | 5.3 | 294.5 | #6/#7: 366 day partitions → 395 k rows/call (1 h/1 d charts ~690 k); 287 DELETEs/day → 181,976 MutatePart/day, 2,714 inactive parts |

Next after the top 10: `wallet_links` 183 GB, `cohorts` 166 GB, `candles_1s` 162 GB, `mint_price_summary` 131 GB, `holder_snapshots` 79 GB, `trader_pnl_daily` 72 GB, `pools` 69 GB, `wt.token_identity` 40 GB, `ingest_breaks` 21 GB, `trades_unpriced` 19 GB, `quote_price_log` 17 GB, `slot_expected` 15 GB. The point-lookup group (ranks 3-4, 6-9: `creates`, `mint_daily`, `holder_book_meta`, `coverage`, `token_card`, `graduations`) together reads **5.6 TB/day in 1.07 M calls**; their point shapes return 0-2 rows (P4 metric 6) while reading 36-202 k rows each; this is queue item 6. By merge writes alone the order is different: `trades` 26.2 GB, `quote_price_log` 15.1, `slot_expected` 14.6, `mint_price_summary` 11.2, `creates` 10.4, `trades_unpriced` 10.2, `holder_state` 10.0 GB/day.

### REMOVE (17) with proof

- `pulse.exec_fee_inflated` (13.0 MiB, 251.3 k rows): no reader: 0 FROM sites in code, 0 app SELECTs in 6.4 d (1 human read 09-27); 4.7 k parts/day + 3.7 GB/day merges for an unread worklist
- `pulse.dex_checked` (5.9 MiB, 172.2 k rows): no reader: 0 FROM sites in code (registry hydrates the badge from token_card), 0 app SELECTs in 6.4 d (1 human)
- `pulse.wallet_transfers` (1.2 MiB, 9,461 rows): no reader: 0 FROM sites in code, 0 app SELECTs in 6.4 d (7 human); 82 parts / 63 partitions on hot_cold for 9.5 k rows
- `pulse.exports` (0.0 MiB, 0 rows): no writer: cold export inert (S3_EXPORT_* unset in k8s/frankfurt), 0 rows since 06-12, 0 queries in 6.4 d
- `pulse.mint_decimals` (0.0 MiB, 0 rows): no writer, no reader: 0 code sites (one comment), 0 rows, 0 queries in 6.4 d
- `pulse.mint_decimals_conflicts` (0.0 MiB, 0 rows): no writer, no reader: 0 code sites, 0 rows, 0 queries in 6.4 d
- `pulse.candle_unsafe_mints` (0.0 MiB, 0 rows): no writer, no reader: 0 code sites, 0 rows, 0 queries in 6.4 d
- `pulse.candle_unsafe_days` (0.0 MiB, 0 rows): no writer, no reader: 0 code sites, 0 rows, 0 queries in 6.4 d
- `wt.subs` (0.0 MiB, 0 rows): no writer, no reader: no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts (storage snapshot)
- `wt.flows` (0.0 MiB, 0 rows): no writer, no reader: no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts
- `wt.user_feed` (0.0 MiB, 0 rows): no writer ("No wt.user_feed write", wallet_ledger/mod.rs:36), 0 INSERT/SELECT in 6.4 d, no active parts
- `wt.user_daily` (0.0 MiB, 0 rows): fed only by user_daily_mv from the never-written user_feed; 0 SELECT in 6.4 d, no active parts
- `wt.user_wallet_position` (0.0 MiB, 0 rows): fed only by an MV from the never-written user_feed; 0 SELECT in 6.4 d, no active parts
- `wt.mint_mark` (0.0 MiB, 0 rows): no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts
- `wt.token_dim` (0.0 MiB, 0 rows): no SQL site in code (superseded by wt.token_identity), 0 INSERT/SELECT in 6.4 d, no active parts
- `wt.watch` (0.0 MiB, 0 rows): no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts
- `wt.holdings` (0.0 MiB, 0 rows): no SQL site in code, 0 INSERT/SELECT in 6.4 d, no active parts

Not REMOVE although unread in the window: `pulse.fee_claims` and `pulse.token_boosts` (reader wired in `st-indexer/src/terminal/marks.rs:2352/2355`, 0 calls in 6.4 d: the frontend does not request those mark kinds), `pulse.programs_undecoded` and `pulse.venue_reconciler_price_events` (no code reader, but read by humans 2 and 22 times in 6.4 d), `pulse.trader_pnl_backfill_ledger` (empty ledger of a switch that is off), `wt.shed` (reader and writer in code, empty), `ops.ch_query_shapes` / `ops.ch_server_snapshot` (0 reads in 6.4 d; the program's measurement history, kept).

### MOVE-OUT (2) with proof

- `pulse.holder_book` (3.3 MiB): cache-shaped: TTL 2 h snapshot of huge-mint books; 917 k rows/day written to hold 68 k (13.5x/day); 156 reads/day returning 0.05 rows/call
- `pulse.watermark` (0.0 MiB): heartbeat-shaped: 17,078 one-row inserts/day to keep 5 rows; 114 inactive parts → Redis

Also moving out, but as a reader change, not a table change: the indexer's own `coverage` (226 k/day) and `creates` LIMIT 1 (~162 k/day) lookups belong in its in-process/Redis cache (final doc G.7); the tables stay as the durable copy and are REDESIGN.

### UNKNOWN

- RESOLVED 2026-10-02 (see the update at the end): `wt` engine, keys, parts read via admin kubectl. Original note: `ops_mcp_ro` cannot see `wt` in `system.tables` / `system.columns`. Sizes and parts are known from `ops.ch_storage_snapshot`; the rest needs `GRANT SHOW TABLES, SELECT ON wt.* TO ops_mcp_ro` or a read by Anand.
- Per-table bytes read when a query touches several tables: attributed to `tables[1]` only (Q6); "any" call counts (Q7) carry no bytes.
- Growth for tables created inside the snapshot window (`programs_undecoded`, `quote_price_log`, `trade_key_breaks`, `creator_launch_history`, `candle_repair_queue`, `holder_book`) is a fill rate, not steady state.
- p50/p99 per table, per-family rows read and `EXPLAIN indexes = 1`: Stage Q.

### Observations for later stages (not decisions)

- `wt.fills` is partitioned by `intDiv(slot, 216000)` (~1 day of slots) under a wallet-first key: **1,252 partitions / 1,854 parts for 617 MiB**, and each of the 549 inserts/day spans ~3.8 partitions (2,094 new parts/day). Not in the original 64-table count; first card for it here.
- `pulse.pools` re-appends **4.9 M rows/day into a 372 k-row table** (13x its size per day) and every read scans ~the whole table (350 k rows/call).
- `pulse.cohorts` writes **2.0 GB/day** (12 KB per re-appended row) to grow 64 MiB/day.
- `pulse.trader_pnl_daily` costs 19 k parts/day and 6.4 GB/day of merges for **8 reads/day** (p95 133 s).
- `pulse.holder_state` grew **+58 M rows in 7 days** (+8.3 M/day; the final doc's "+240 M/month" holds).
- `pulse.candles_1s` gets 287 `INSERT … SELECT` re-folds/day (`candle_repair.rs:526`) paired with the 287 DELETEs (`:558`), p95 86.6 s each.
- `pulse.slot_shortfall` / `slot_shortfall_judged` are read 292x/day but received 0 inserts in 6.4 d (1 row each).
- The CronJob re-creates the 7 `ops` views every hour (168 `CREATE` statements/day).

## Cards written (24)

Criteria: KEEP/REDESIGN with bytes > 100 MiB, reads > 10 k/day or > 5 k inserts/day. §1-§2 filled, §3-§7 left for Stages S/T.

- `tables/trades.md`
- `tables/transfers.md`
- `tables/candles_1s.md`
- `tables/trader_pnl_daily.md`
- `tables/holder_state.md`
- `tables/candles_1m.md`
- `tables/trades_unpriced.md`
- `tables/cohorts.md`
- `tables/mint_daily.md`
- `tables/creates.md`
- `tables/wt.fills.md`
- `tables/token_card.md`
- `tables/holder_snapshots.md`
- `tables/programs_undecoded.md`
- `tables/wallet_links.md`
- `tables/coverage.md`
- `tables/mint_price_summary.md`
- `tables/holder_book_meta.md`
- `tables/slot_expected.md`
- `tables/quote_price_log.md`
- `tables/wt.token_identity.md`
- `tables/fee_claims.md`
- `tables/graduations.md`
- `tables/pools.md`


## Update 2026-10-02: `wt` read directly (admin kubectl, read-only client)

The `GRANT SHOW TABLES, SELECT ON wt.* TO ops_mcp_ro` was not run (permission changes are a hand step for Anand); the facts below were read with `kubectl --context franktrench-production-admin ... clickhouse-client --readonly 1`.

| table | engine | partition | ORDER BY | rows | bytes | parts (inactive) | partitions | max parts/partition |
|---|---|---|---|---|---|---|---|---|
| wt.fills | ReplacingMergeTree | intDiv(slot, 216000) | (wallet, slot, signature, leg_index) | 6.66 M | 624.8 MiB | 1,897 (0) | 1,253 | 3 |
| wt.token_identity | ReplacingMergeTree(ver) | none | mint (granularity 1,024) | 564 k | 74.4 MiB | 76 (68) | 1 | 68 |
| wt.wallet_coverage | ReplacingMergeTree | none | (wallet, parser_version) | 352 | 50 KiB | 1 | 1 | 1 |
| wt.flows, holdings, mint_mark, shed, subs, token_dim, user_daily, user_feed, user_wallet_position, watch | RMT / AMT | — | — | 0 | 0 | 0 | — | — |

Findings:
- `wt.fills`: 1,253 day-sized slot partitions holding 1-3 parts each for 6.7 M rows (5,300 rows per partition); under a wallet-first key every wallet read opens every partition the wallet traded in. Codecs already present on strings and times (`signature` ZSTD(1) at 1.44x is the dominant column); amounts have no codec. `system.columns` sizes for `fills` cover only wide parts (~3.7 MiB of 625 MiB), because nearly all 1,897 parts are compact; per-column shares are therefore indicative only. Stage S: month (or no) partitions; the partition count is the defect.
- `wt.token_identity`: 68 of 76 parts inactive (merge churn from ~4.9 k inserts/day); `image_uri` 31 %, `json_uri` 25 %, `mint` 22 % of column bytes at ~1.5-2x. Stage S: ZSTD(3) on the URIs; insert cadence.
- `wt.wallet_coverage` (352 rows) was missing from the inventory; KEEP (ledger-sized).
- The 10 empty `wt` tables and 2 MVs confirmed empty (0 rows, 0 parts): REMOVE decisions stand.
