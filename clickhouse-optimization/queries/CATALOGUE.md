# Stage Q · Query catalogue (what we ask and whether each ask is optimal)

**Unit:** Q Query catalogue · **Opened / done:** 2026-10-01 · **Server:** `clickhouse-0` 24.8.14.39, prod `franktrench-production` · **Access:** ops MCP `ch_query` as `ops_mcp_ro`, one statement at a time (two EXPLAIN pairs ran two-at-a-time without a 503) · **Code:** `solana-terminal` `origin/main` = `d159c9f12`; future shape ids from `origin/feat/ch-query-shape-ids` = `2d15fc108` (PR st#2967, not on prod) · read-only throughout.

## Window and method

- **Window:** last complete UTC day **2026-09-30 00:00 → 10-01 00:00 UTC** for every per-family number (calls, rows, bytes, latency, kills). History: whatever `system.query_log` retains, **2026-09-25 00:00 → 2026-10-01 ~12:00 UTC**, used to merge hashes whose text rotated (deploys 09-26 10:38, 09-27 16:50, 09-29 18:00, 09-30 14:04, 10-01 05:05) and for the 7-day trend table below. Queries ran 2026-10-01 11:44 → 12:30 UTC.
- **Conditions of 09-30** (from P4): `candles_1m` re-seed until 14:39, Code-164 storm until 14:06:42 (fixed by `506617379`), lightweight DELETE regime from 14:00, indexer rollout 14:04. Families that rotated at 14:06 (transfers backfill) are merged across both hashes.
- **Scope:** `query_kind = 'Select'`, `type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart')`, all users. Day totals: **1,498,309 statements, 836 hashes, 60.41 TB read, 607.4 G rows, 52.7 M result rows, 2,830 Code 159, 8,120 exceptions**.
- **Selection** (union, de-duplicated by family): top 30 hashes by `read_bytes` (finished + killed), top 30 by calls, every hash with `exception_code != 0` > 50/day, every hash with `result_rows = 0` on > 90 % of calls and `read_rows` > 10 M/day. The two `ops_mcp_ro` `system.query_log` reads that met the zero-result rule are this program's own measurement and are excluded. Text variants of one logical query (same caller, same question) are merged into one family and all hashes listed; different questions from one caller stay separate families even when they will share a shape id.
- **Family key:** `normalized_query_hash` (P2 shape ids are not on prod). Each family is mapped to the shape id it will carry by reading the call site on the shape-id branch (`.shape(shape::X, Lane::…)` / client default).
- **Caller and trigger:** `git show origin/main:<path>` / an exported tree of `origin/main`, test modules excluded by brace matching; the line is the SQL builder; trigger = HTTP route, timer constant or per-event driver read from the code and the prod manifest.
- **EXPLAIN:** for the top 25 families by bytes, one literal instance per family was taken from `system.query_log` (the call whose `read_rows` is closest to the family mean, `argMin(query, abs(read_rows - avg))`), `SETTINGS`/`FORMAT` stripped, the select list reduced where it does not change pruning (WHERE kept verbatim; `now()` replaced by the literal of the instance's day), and run as `EXPLAIN indexes = 1` on **2026-10-01 between 11:50 and 12:25 UTC**. The part layout is today's, not 09-30's (09-30's partition is now merged), so granule counts can exceed the logged read_rows of that instance; both are quoted in the cards.
- **Rows that must be read** for single-mint raw questions were taken from `pulse.mint_daily` (`sum(trades)` for the instance's mint and window), e.g. the counters instance read 3.70 M rows for a mint with 972 lifetime trades.

### Exact SQL (verbatim; window line as run)

```sql
-- S1 day totals
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT now() AS ts, count() AS n, uniq(normalized_query_hash) AS fams, round(sum(read_bytes)/1e12,2) AS rb_TB, round(sum(read_rows)/1e9,1) AS rr_G,
  sum(result_rows) AS res, countIf(exception_code=159) AS k159, countIf(exception_code!=0) AS exc
FROM system.query_log WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind='Select' LIMIT 5;

-- S2 per hash, ranked by bytes (LIMIT 45) and by calls (ORDER BY count() DESC LIMIT 40)
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT normalized_query_hash AS h, any(user) AS u, groupUniqArray(3)(Settings['priority']) AS pri, any(tables) AS tb, count() AS calls,
  countIf(exception_code=159) AS k159, countIf(exception_code!=0) AS exc, groupUniqArray(4)(exception_code) AS codes,
  round(sum(read_rows)/count()) AS rows_call, round(sum(read_rows)/1e9,2) AS rr_G, round(sum(read_bytes)/1e9,1) AS rb_GB,
  round(sum(result_rows)/count(),2) AS res_call, quantileExact(0.5)(query_duration_ms) AS p50, quantileExact(0.95)(query_duration_ms) AS p95,
  quantileExact(0.99)(query_duration_ms) AS p99, countIf(result_rows=0 AND exception_code=0) AS zero_calls
FROM system.query_log WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
  AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind='Select'
GROUP BY h ORDER BY rb_GB DESC LIMIT 45;

-- S3 exception and zero-result families
... same SELECT list ... GROUP BY normalized_query_hash
HAVING countIf(exception_code!=0) > 50 OR (countIf(result_rows=0 AND exception_code=0) > 0.9*count() AND sum(read_rows) > 10000000)
ORDER BY sum(read_bytes) DESC LIMIT 60;

-- S4 whole retained log, to find rotated text
SELECT normalized_query_hash, any(tables), count(), countIf(exception_code=159), round(sum(read_bytes)/1e12,2), round(sum(read_rows)/count()),
  min(event_time), max(event_time), countIf(toDate(event_time)='2026-09-30'), groupUniqArray(2)(Settings['priority'])
FROM system.query_log WHERE event_date >= '2026-09-24' AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select'
GROUP BY normalized_query_hash ORDER BY sum(read_bytes) DESC LIMIT 50;

-- S5 representative text: substring(normalizeQuery(query)) head and tail per hash (any())

-- S6 family aggregation (the multiIf maps every hash in the hash index below to its family)
WITH toDateTime('2026-09-30 00:00:00', 'UTC') AS t0, t0 + INTERVAL 1 DAY AS t1
SELECT fam, count(), countIf(exception_code=159), countIf(exception_code NOT IN (0,159)), groupUniqArray(5)(exception_code),
  round(sum(read_rows)/count()), round(sum(read_rows)/1e9,2), round(sum(read_bytes)/1e9,1), round(sum(result_rows)/count(),2),
  round(sum(read_rows)/greatest(sum(result_rows),1)), quantileExact(0.5)(query_duration_ms), quantileExact(0.95)(query_duration_ms),
  quantileExact(0.99)(query_duration_ms), groupUniqArray(3)(Settings['priority']), groupUniqArray(2)(user),
  round(countIf(result_rows=0 AND exception_code=0)/count()*100,1), uniq(normalized_query_hash)
FROM (SELECT *, multiIf(normalized_query_hash IN (1980060604353290175, …),'counters_rebuild', …, '') AS fam FROM system.query_log
      WHERE event_date IN (toDate(t0), toDate(t1)) AND event_time >= t0 AND event_time < t1
        AND type IN ('QueryFinish','ExceptionWhileProcessing','ExceptionBeforeStart') AND query_kind='Select')
WHERE fam != '' GROUP BY fam ORDER BY sum(read_bytes) DESC LIMIT 60;

-- S7 7-day trend of the rotated trades families: same multiIf, GROUP BY toDate(event_time), fam (09-24 →)

-- S8 representative literal for EXPLAIN
SELECT normalized_query_hash, argMin(query_id, abs(toInt64(read_rows) - toInt64(avgrr))) … (join on per-hash avg(read_rows), 2026-09-30, QueryFinish)
-- then EXPLAIN indexes = 1 <that query, SETTINGS/FORMAT stripped>

-- S9 the descending-deadline ladder
SELECT Settings['max_execution_time'] AS met, count(), countIf(exception_code=159), round(sum(read_bytes)/1e12,2), round(avg(read_rows))
FROM system.query_log WHERE event_date='2026-09-30' AND type IN ('QueryFinish','ExceptionWhileProcessing')
  AND normalized_query_hash = 1980060604353290175 GROUP BY met ORDER BY count() DESC LIMIT 20;

-- S10 candle-repair verification by day
SELECT extract(query, 'WHERE toYYYYMMDD\\(block_time\\) = (\\d+)') AS d, count(), round(sum(read_rows)/1e6), min(event_time), max(event_time)
FROM system.query_log WHERE event_date >= '2026-09-29' AND type='QueryFinish'
  AND normalized_query_hash IN (11844536446804647096, 6915726780342715240, 18440340281463554643) GROUP BY d ORDER BY min(event_time) LIMIT 40;
```

## Coverage

**49 families, 75 hashes; 57.34 TB of 60.41 TB read on 09-30 (94.9 %), 1,396,799 of 1,498,309 calls (93.2 %).** Of the 75 hashes, 68 ran on 09-30 (the rest are rotated predecessors). Not covered: 768 hashes, 3.07 TB and 101,510 calls; the largest uncovered hash reads 147.6 GB/day (11767490714079191069, `wallet_links` funders column, interactive) and the most frequent runs 4,929 calls/day (14004396887008858754, a `mint_daily` point read); both are below every selection threshold.

## The ranked catalogue (2026-09-30, rank by read_bytes incl. killed)

Columns: calls/day; rows/call = read_rows ÷ calls (killed included); result rows/call; amplification = read_rows ÷ result_rows; p95 in ms; kills = Code 159 and other exception codes per day; lane = `Settings['priority']` (10 background, 1 interactive, none = unlaned); expected rows/call after = the verdict's arithmetic in the card (or the note for uncarded families); blocking unit = the unit that must ship first (Q-x are the query units proposed below; T#n / C#n are `00-plan.md` §4 queue items).

| # | family | future shape id | tables | calls/day | GB/day | rows/call | result rows/call | amplification | p95 ms | kills/day | lane | caller | verdict | expected rows/call after | blocking unit |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | [`counters_rebuild`](counters_rebuild.md) | `counters_rebuild` | pulse.trades | 19,892 | 22,460.7 | 8.77 M | 0.87 | 10,106,144 | 15004 | 2,633 ×159 | background (10) | st-indexer `trade_backfill.rs:4263-4288` `raw_rebuild_counters` (SQL via `bound` + `LIMIT 1 BY signature, event_index`) | **ROLLUP** | 6.0 k | Q-R1b mint_daily fee tier re-cut + gate retirement (then T#6 mint_daily granularity) |
| 2 | [`candle_repair_raw_counts`](candle_repair--raw_counts.md) | `candle_repair` | pulse.trades FINAL | 874 | 10,621.1 | 52.91 M | 32 | 1,653,552 | 36048 | 0 | background (10) | st-indexer `candle_repair.rs:572` `raw_counts_sql` over `dedup_source_sql` `:455` | **FIX-CALLER** | 19.10 M | Q-F1 candle-repair verification (then T#16 trades; superseded by C#14 partition-swap repair) |
| 3 | [`exec_fee`](exec_fee.md) | `exec_fee` | pulse.trades | 26,290 | 3,536.5 | 1.31 M | 1 | 1,314,143 | 309 | 82 ×159 | background (10) | st-indexer `trade_backfill.rs:3996-4041` `rebuild_exec_fees_sql_bounded`, run from `rebuild_counters_inner` (`:4836` on the shape branch) | **ROLLUP** | 6.0 k | Q-R1b mint_daily `exec_fee_lamports` column |
| 4 | [`cohort_birth_min_slot`](cohort_birth.md) | `cohort_birth` | pulse.trades | 2,361 | 2,066.3 | 16.55 M | 1 | 16,546,266 | 2124 | 0 | background (10) | st-indexer `cohort_backfill.rs:1787` (`earliest_trade_slot`, unbounded arm) | **ROLLUP** | 6.0 k | Q-R1a (read `mint_daily` min(min_slot); `creates.slot` for pre-08-07 mints) |
| 5 | [`coverage_probe`](coverage_lookup--coverage_probe.md) | `coverage_lookup` | pulse.trades | 37,915 | 2,053.4 | 1.02 M | 1 | 1,023,917 | 848 | 3 ×159 | background (10) | st-indexer `trade_backfill.rs:2311-2324` `coverage_probe_sql_floored` (floor empty → unbounded) | **ROLLUP** | 6.0 k | Q-R1a (same question as `mint_daily_coverage`) |
| 6 | [`tape_page`](tape_page.md) | `tape_page` | pulse.trades | 363 | 2,033.0 | 35.48 M | 155.32 | 228,462 | 3389 | 8 ×159 | interactive (1) | st-indexer `terminal/trades.rs:459-525` `build_recent_trades_sql_since`; HTTP `GET /terminal/{mint}/trades` (`http_server.rs`) | **KEY** | 100.0 k | T#16 pulse.trades mint-first re-sort |
| 7 | [`transfers_backfill_worklist`](transfers_backfill--worklist.md) | `transfers_backfill` | pulse.creates FINAL | 5,448 | 1,581.5 | 4.17 M | 200 | 20,864 | 1014 | 0 | background (10) | st-indexer `transfers_backfill.rs:306-322` `worklist_sql` (keyset page `(slot, mint) > (?, ?) ORDER BY slot, mint LIMIT 200`) | **FIX-CALLER** | 16.0 k | Q-F1 (page from a once-per-pass worklist or `creates.p_by_slot`) |
| 8 | [`bundle_buyers_window`](cohort_backfill--bundle_buyers_window.md) | `cohort_backfill` | pulse.trades, pulse.trades_unpriced | 16,683 | 1,463.3 | 1.28 M | 18.32 | 69,603 | 708 | 0 | background (10) | st-indexer `cohort_backfill.rs:1003-1034` `ch_bundle_blocks_sql` (run by `run_bundle_scan`, stamped `cohort_backfill`; the `buyers_window` id exists but is unused) | **BOUND** | 250.0 k | Q-B1 (block_time bound on the trades_unpriced leg) → T#16 / trades_unpriced key |
| 9 | [`ath_seed_raw`](ath_seed--raw.md) | `ath_seed` | pulse.trades | 2,112 | 1,152.1 | 9.70 M | 0.96 | 10,122,396 | 4087 | 89 ×158/307 | background (10) | st-indexer `trade_backfill.rs:3601-3618` `trades_max_price_sql_bounded` (via `seed_ath_from_history_with`) | **ROLLUP** | 6.0 k | Q-R1b mint_daily `high_price` column |
| 10 | [`transfers_backfill_landed`](transfers_backfill--landed.md) | `transfers_backfill` | pulse.transfers | 539 | 1,054.6 | 36.90 M | 221.99 | 166,212 | 5023 | 0 | background (10) | st-indexer `transfers_backfill.rs:451-452` `landed_sql` | **BOUND** | 164.0 k | Q-B1 (derive block_time from the slot window) |
| 11 | [`candle_repair_raw_rows`](candle_repair--raw_rows.md) | `candle_repair` | pulse.trades | 874 | 1,014.7 | 19.09 M | 1 | 19,086,450 | 962 | 0 | background (10) | st-indexer `candle_repair.rs:591` `raw_rows_sql` | **KEY** | 500.0 k | T#16 pulse.trades (superseded by C#14) |
| 12 | [`pool_coverage`](coverage_lookup--pool_coverage.md) | `coverage_lookup` | pulse.trades | 498 | 810.4 | 25.53 M | 0.88 | 29,032,928 | 5001 | 60 ×159 | background (10) | st-indexer `trade_backfill.rs:5750-5776` `pool_coverage_sql_bounded` (`pool_coverage_and_venue`) | **KEY** | 150.0 k | T#16 pulse.trades |
| 13 | [`mint_daily_coverage`](mint_daily_counters--coverage.md) | `mint_daily_counters` | pulse.mint_daily | 92,634 | 799.9 | 160.0 k | 1 | 160,016 | 29 | 7 ×159 | background (10) | st-indexer `mint_daily.rs:262-275` `coverage_sql_with_guard` via `coverage_with_deadline` (`fetch_one`) | **GRANULARITY** | 3.0 k | T#6 point tables (mint_daily 1,024 + forced merge) |
| 14 | [`terminal_marks`](terminal_marks.md) | `terminal_marks` | pulse.trades | 9,980 | 749.5 | 619.7 k | 3.69 | 168,022 | 66 | 30 ×158/307 | interactive (1) | st-indexer `terminal/marks.rs:896-907` `marks_inner_sql` (`marks_query` `:2035` on the shape branch) | **BOUND** | 420.0 k | Q-B1 (slot bound from a slot clock) → T#16 |
| 15 | [`terminal_completeness`](terminal_completeness.md) | `terminal_completeness` | pulse.coverage | 228,949 | 696.6 | 55.4 k | 0.16 | 345,317 | 7 | 0 | interactive (1) | st-indexer `terminal/completeness.rs:110-136` `build_coverage_sql`/`fetch_coverage` (new client per call) | **CACHE** | 0 | Q-C1 (coverage map in st-indexer RAM; owner: the coverage writer `WriterEvent::Coverage`) |
| 16 | [`top_traders_7d`](top_traders--7d.md) | `top_traders` | pulse.trades | 1,022 | 617.6 | 4.03 M | 2033.35 | 1,983 | 1067 | 18 ×159, 2 ×210 | interactive (1) | st-indexer `terminal/traders.rs:545-583` `build_trader_agg_sql_inner` (7 d arm) | **ROLLUP** | 50.0 k | Q-R2 trader_pnl_daily read path (rollup arm `traders.rs:290-331` is dead: `has_token_decimal_provenance=false`) |
| 17 | [`creates_genesis`](creates_lookup--genesis.md) | `creates_lookup` | pulse.creates | 139,290 | 500.7 | 67.8 k | 0.08 | 882,302 | 11 | 0 | background (10) | st-indexer `cohort_backfill.rs:3194-3197` `genesis_sql` (`genesis_lookup`) | **CACHE** | 0 | Q-C1 (registry create slot + negative cache; owner: st-indexer creates writer) |
| 18 | [`top_traders_lifetime`](top_traders--lifetime.md) | `top_traders` | pulse.trades | 998 | 439.6 | 2.61 M | 2069.2 | 1,260 | 433 | 2 ×159 | interactive (1) | st-indexer `terminal/traders.rs:1049-1140` lifetime refresh (`run_full_refresh`) | **ROLLUP** | 50.0 k | Q-R2 (≤ 90 d mints; older mints wait for T#16) |
| 19 | [`mint_daily_counters`](mint_daily_counters--counters.md) | `mint_daily_counters` | pulse.mint_daily | 42,940 | 393.2 | 159.6 k | 1 | 159,567 | 41 | 0 | background (10) | st-indexer `mint_daily.rs:348-360` `counters_sql` (`fetch_one`) | **GRANULARITY** | 3.0 k | T#6 point tables |
| 20 | [`holder_book_meta_lookup`](holder_book_meta_lookup.md) | `holder_book_meta_lookup` | pulse.holder_book_meta | 128,390 | 330.8 | 45.6 k | 0.58 | 78,802 | 17 | 1 ×159 | background (10) | st-indexer `holder_state_reader.rs:831-836` `build_meta_sql` | **GRANULARITY** | 1.5 k | T#6 point tables (holder_book_meta 512) |
| 21 | [`graduations_lookup`](graduations_lookup.md) | `graduations_lookup` | pulse.graduations | 168,322 | 320.2 | 35.9 k | 1 | 35,878 | 8 | 0 | background (10) | st-indexer `cohort_backfill.rs:4266` / `:4276-4280` (`graduation_slot_from_ch`, `graduation_from_ch`) | **CACHE** | 0 | Q-C1 (token card `graduated_at` in the registry; owner: st-indexer) |
| 22 | [`holder_epoch_groups`](holder_state_owners--epoch_groups.md) | `holder_state_owners` | pulse.holder_state | 2,857 | 303.8 | 1.76 M | 70.84 | 24,879 | 304 | 1 ×394 | background (10) | st-indexer `holder_state_reader.rs:852-872` `build_epoch_groups_sql` | **KEY** | 880.0 k | T#19 holder_state (tombstones, zero-balance TTL, weekly OPTIMIZE) |
| 23 | [`chart_1h`](chart_1h.md) | `chart_1h` | pulse.candles_1m | 4,799 | 224.0 | 686.1 k | 26.83 | 25,568 | 98 | 0 | interactive (1) | st-indexer `terminal/candles.rs:664-700` MV window over `candles_1m` with `toStartOfInterval(ts, INTERVAL 1 HOUR)` | **KEY** | 80.0 k | T#13 candles_1m month partitions → C#18 1 h rung (< 2 k) |
| 24 | [`counters_bound_shadow`](counters_bound_shadow.md) | `counters_bound_shadow` | pulse.trades | 172 | 219.2 | 19.75 M | 0.99 | 19,867,410 | 3478 | 1 ×159 | background (10) | st-indexer `trade_backfill.rs:4332-4359` `bound_shadow_sql` / `maybe_shadow_bound` (`ch_bounds::spawn_shadow`) | **REMOVE** | 0 | Q-R1b (removed with the raw counters read) |
| 25 | [`kol_day_chunk`](api_kol_frontier.md) | `api_kol_frontier` | pulse.trades | 151 | 172.1 | 9.88 M | 1634.99 | 6,045 | 5009 | 0 | unlaned | st-api `providers/kol_leaderboard.rs:302-322` `build_day_chunk_sql` (raw HTTP) | **ROLLUP** | 50.0 k | T#17 trader_pnl_daily `p_by_trader` projection (+ Q-R2) |
| 26 | `dev_tokens_by_creator` | `dev_tokens` | pulse.creates | 549 | 162.6 | 4.18 M | 12.42 | 336,456 | 504 | 0 | interactive (1) | st-indexer `terminal/dev_tokens.rs:94` | **KEY** | 16.0 k | T creates `p_by_creator` projection (0037 record) |
| 27 | `token_card_lookup` | `token_card_lookup` | pulse.token_card | 159,955 | 160.5 | 12.3 k | 0.87 | 14,177 | 36 | 0 | background (10) | st-indexer `persistence/clickhouse.rs:13341-13358` `latest_token_cards_sql` | **GRANULARITY** | 3.0 k | T#6 token_card forced merge |
| 28 | `cohort_transfers` | `cohort_backfill` | pulse.transfers | 376 | 156.2 | 7.65 M | 385.79 | 19,823 | 14946 | 0 | background (10) | st-indexer `cohort_backfill.rs:1211-1214` `ch_transfers_sql` | **BOUND** | 75.0 k | Q-B1 (block_time ≥ mint birth) |
| 29 | [`creator_repair_walk`](creator_repair.md) | `creator_repair` | pulse.token_card, pulse.creates | 4,812 | 153.4 | 585.9 k | 999.51 | 586 | 388 | 0 | background (10) | st-indexer `creator_repair.rs:494` (walk) and `:586` (page), `start_creator_sentinel_repair` | **FIX-CALLER** | 4.0 k | Q-F1 (DISTINCT catalogue walk) |
| 30 | `holder_meta_sticky` | `holder_meta` | pulse.holder_book_meta | 32,178 | 141.2 | 82.8 k | 0.02 | 3,919,099 | 19 | 0 | unlaned | st-indexer `holder_meta_sticky.rs:235-240` `durable_resolved_sql` | **CACHE** | 0 | Q-C1 (resolved-supply map in RAM; owner holder_meta_sticky / the meta writer) |
| 31 | `cohort_persisted` | `cohort_backfill` | pulse.cohorts | 19,510 | 129.2 | 39.6 k | 0.6 | 65,579 | 84 | 0 | background (10) | st-indexer `cohort_backfill.rs:1927` (`fetch_persisted_cohort` `:1959`) | **GRANULARITY** | 1.5 k | T#6 cohorts |
| 32 | [`chart_trades_exist`](chart_trades_exist.md) | `chart_trades_exist` | pulse.trades | 6,924 | 114.7 | 312.4 k | 0 | 63,615,944 | 60 | 0 | interactive (1) | st-indexer `terminal/candles.rs:3341` `probe_trades_exist` (`SELECT 1 FROM pulse.trades WHERE mint = ? AND block_time range LIMIT 1`) | **REMOVE** | 0 | Q-R1a (shipped with it) |
| 33 | `transfers_backfill_traded_filter` | `transfers_backfill` | pulse.mint_daily | 5,448 | 107.8 | 367.0 k | 2.06 | 178,557 | 287 | 5,080 ×164 | unlaned + background (10) | st-indexer `transfers_backfill.rs:352-354` `traded_filter_sql` | **GRANULARITY** | 600.0 k | T#6 mint_daily |
| 34 | `holder_snapshot_newest` | `holder_meta` | pulse.holder_snapshots | 47,350 | 106.0 | 41.9 k | 0.12 | 363,559 | 10 | 0 | background (10) | st-indexer `holder_snapshot_read.rs:266` `NEWEST_ROW_SQL` (cohort `hydrate_holder_snapshot` `cohort_backfill.rs:203-241`) | **CACHE** | 0 | Q-C1 (owner: holder reconciler, which writes the snapshots) |
| 35 | `ath_summary_peak` | `ath_seed` | pulse.mint_price_summary | 38,783 | 103.9 | 48.4 k | 1 | 48,445 | 13 | 0 | background (10) | st-indexer `trade_backfill.rs:3528-3535` `summary_peak_sql` | **ROLLUP** | 6.0 k | Q-R1b (retire mint_price_summary into mint_daily `high_price`/`first_time`) |
| 36 | `chart_1s` | `chart_1s` | pulse.candles_1s | 37,801 | 83.8 | 19.2 k | 42.32 | 453 | 25 | 0 | interactive (1) | st-indexer `terminal/candles.rs:617-656` (MV window 1 s) | **GRANULARITY** | 2.4 k | Stage C (candles_1s granularity 1,024) |
| 37 | `search_metrics` | `search_mint_in` | pulse.trades | 3,481 | 60.8 | 292.8 k | 0.96 | 305,104 | 77 | 2 ×394 | interactive (1) | st-indexer `search_ch.rs:959-998` `metrics_sql_inner` | **CACHE** | 0 | Q-C1 (registry price/liq/vol windows) |
| 38 | `creates_slot_creator` | `creates_lookup` | pulse.creates | 19,826 | 53.7 | 48.6 k | 0.44 | 111,283 | 12 | 0 | background (10) | st-indexer `cohort_backfill.rs:1802` (`anchored_create_slot_from_ch`) | **CACHE** | 0 | Q-C1 |
| 39 | `api_identity_lookup` | `api_identity_lookup` | pulse.creates | 8,923 | 35.1 | 71.9 k | 1.98 | 36,416 | 12 | 0 | unlaned | st-api `clickhouse_trades.rs:335-372` `read_token_identity` | **CACHE** | 1.5 k | Q-C1 (st-api `token_identity_cache`: negative TTL 60 s, per replica) |
| 40 | `cohort_coverage_have_from` | `coverage_lookup` | pulse.coverage | 10,784 | 33.2 | 55.4 k | 0.65 | 85,207 | 15 | 0 | background (10) | st-indexer `cohort_backfill.rs:1637` | **CACHE** | 0 | Q-C1 (coverage map) |
| 41 | `insider_funding_count` | `insider_graph` | pulse.wallet_links | 11,515 | 26.9 | 44.1 k | 1 | 44,109 | 18 | 6 ×159 | background (10) | st-indexer `insider_graph.rs:897-904` `known_funding_sql` | **GRANULARITY** | 1.5 k | T#6 wallet_links |
| 42 | `j5_parity` | `api_consistency_parity` | pulse.trades | 169 | 26.7 | 2.29 M | 0 | 386,570,093 | 169 | 0 | unlaned | st-api `consistency_parity.rs:436-455` `probe_sql` | **KEY** | 80.0 k | T#16 |
| 43 | `identity_creates` | `identity_lookup` | pulse.creates | 5,658 | 22.8 | 71.7 k | 0.53 | 136,515 | 12 | 0 | interactive (1) | st-indexer `identity_ch.rs:247-258` `build_creates_identity_sql` or `search_ch.rs:797/825` (same text; which one is UNKNOWN until P2) | **GRANULARITY** | 1.5 k | T#6 creates |
| 44 | `prior_coverage` | `coverage_lookup` | pulse.coverage | 7,062 | 22.2 | 55.2 k | 1 | 55,244 | 14 | 0 | background (10) | st-indexer `trade_backfill.rs:7623-7625` `prior_coverage_sql` | **CACHE** | 0 | Q-C1 (coverage map) |
| 45 | `cohort_buys` | `cohort_birth` | pulse.trades | 17,059 | 12.6 | 9.5 k | 5.02 | 1,883 | 99 | 0 | background (10) | st-indexer `cohort_backfill.rs:886-889` `ch_buys_sql` | **OK** | 9.5 k | — |
| 46 | `dedup_probe` | `persist_probe` | pulse.trades | 14,254 | 4.1 | 1.8 k | 9.43 | 185 | 14 | 0 | background (10) | st-indexer `persistence/clickhouse.rs:2392` (old-lane dedup probe) | **OK** | 1.8 k | — |
| 47 | `wt_token_identity` | `wt_token_identity` | wt.token_identity | 9,377 | 2.7 | 3.9 k | 0.59 | 6,555 | 10 | 0 | interactive (1) | st-indexer `identity_ch.rs:143-150` `build_identity_cache_sql` | **OK** | 3.9 k | — |
| 48 | `reserves_lookup` | `reserves_lookup` | pulse.trades | 1 | 0.8 | 14.34 M | 0 | 14,342,335 | 567 | 0 | background (10) | st-indexer `trade_backfill.rs:2498` (`bootstrap_price_if_unpriced`) | **KEY** | 8.2 k | T#16 |
| 49 | `gap_queue_breaks` | `UNKNOWN (no `shape::` in gap_queue.rs; inherits its client default)` | pulse.ingest_breaks FINAL | 651 | 0.4 | 26.3 k | 0.06 | 428,416 | 14 | 0 | background (10) | st-indexer `gap_queue.rs:1617-1619` `open_overlapping_sql` | **OK** | 26.3 k | (ingest_breaks REDESIGN in Stage I) |

Notes on the table: `GB/day` = 1e9 bytes; the expected-after column is per call at today's call rate; CACHE families go to 0 ClickHouse reads (a fallback per call is in the card); kills: Code 159 = TIMEOUT_EXCEEDED (max_execution_time), 158/307 = TOO_MANY_ROWS/BYTES read caps, 164 = READONLY (F-159), 210 = NETWORK_ERROR (client closed), 394 = QUERY_WAS_CANCELLED.

## Hash index (every hash, by family)

| family | hashes | triggering cadence |
|---|---|---|
| `counters_rebuild` | 1980060604353290175 (bounded, 09-27 16:50→), 9906199482245854305 (same text ≤09-27 16:50), 9599371870107165099 (unbounded `slot <= ?` only, 09-28 01:14→09-29 18:00), 16918429976160281253, 4401459804659144601 | every per-mint counter rebuild the rollup refuses (`gate_closed`/`zero_flag_off`, 44.5 % of rollup answers on 09-30) and every post-write verify (`CH_SHADOW_VERIFY_POST_WRITE=1`, mints written in the last 3,600 s); driven by gap_heal and the coverage lane (30 s sweeps) |
| `candle_repair_raw_counts` | 11844536446804647096 (09-30 14:41 → 10-01 05:07), 6915726780342715240 (09-27 → 09-29 18:00), 18440340281463554643 (10-01 05:16 →) | candle repair worker, BUSY_TICK 10 s / IDLE_TICK 60 s (`candle_repair.rs:282-283`); one statement per 32-mint batch per queued day |
| `exec_fee` | 11405674566686903450 (bounded), 4173943633693313223 (unbounded, 09-28 01:14 → 09-29 17:59) | once per corrected card with complete coverage, inside the counter rebuild (same drivers as counters_rebuild); no rollup door |
| `cohort_birth_min_slot` | 2047730818414740887 | cohort sweep every 30 s, ≤ 40 mints per sweep (`cohort_backfill.rs:60, :99`), on a coverage/creates miss |
| `coverage_probe` | 6421796252461947740 (unbounded, 2,344 calls, 16.6 M rows/call), 15163968441040966627 (floored, 35,571 calls, 207 rows/call) | trade_backfill coverage sweep, 30 s, ≤ 128 probes/sweep (`trade_backfill.rs:180, :192`) |
| `tape_page` | 9667143818541094294, 10144202887536180337 (≤ 09-26 10:38, without quote/fill columns) | per tape request that misses the room RAM tape; stage 1 = 1 h, else `TERMINAL_TRADES_WINDOW_HOURS` 72 |
| `transfers_backfill_worklist` | 1791188618526584210 (≤ 09-30 14:06:42), 4006092265760427333 (09-30 14:06 →) | transfers backfill tick 10 s, ≤ 5 refills/tick (`transfers_backfill.rs:117, :140`), window `TRANSFERS_BACKFILL_FROM/TO` 2026-08-25 16:00 → 09-27 17:00 (prod manifest) |
| `bundle_buyers_window` | 11105056517820972097 | cohort sweep 30 s, budget 40 mints; one call per mint's birth window (≤ 27,000 slots) |
| `ath_seed_raw` | 15715532394523269787, 17887440563407603605, 12665515239544762077 (≤ 09-26 10:38) | per rebuild after a `mint_price_summary` miss ("uncovered" history before 08-20); Redis daily budget 8,000 (`trade_backfill.rs:2941`) |
| `transfers_backfill_landed` | 5913323443115246823 | transfers backfill tick 10 s, one call per worklist chunk (≤ 30 mints, one slot window) |
| `candle_repair_raw_rows` | 5121043846851595349 | with every raw_counts verification (874/day, same batches) |
| `pool_coverage` | 609493496697812899 | per adopted-card pool probe; background 5 s deadline (60 Code 159 kills on 09-30 = its 5 s cap) |
| `mint_daily_coverage` | 16343612425245415784 | trade_backfill coverage sweep 30 s (≤ 128 probes) and `ch_bounds` floors |
| `terminal_marks` | 296781294273466048, 15698282723967061476 (creator + lists: agg / list), 8780282388546297646, 566562728274620874 (KOL list only: agg / list; 96 % zero rows), 7791099215206535251, 4647615219723036125 (single trader) | HTTP `GET /terminal/{mint}/marks` per chart window (2,000 s windows seen) |
| `terminal_completeness` | 9357563112033748167 | WS status push lane every 5 s, ≤ 32 open-room mints per tick (`terminal/resync.rs:108-109, :728-752`), plus `/status` and `/open` (`http_server.rs:4461`) |
| `top_traders_7d` | 12387632361329935540 | HTTP `/terminal/{mint}/top-traders` and `/holders` on an in-process cache miss (20 s, 512 mints) |
| `creates_genesis` | 4606877484984550836 | cohort sweep 30 s (budget 40 + anchors); 139 k calls/day, 92.3 % return no row |
| `top_traders_lifetime` | 11641764741932642024 (floored), 10649137807794576389 (unfloored, 25 calls on 09-30) | spawned on every cache-expired serve; concurrency 2, fail cooldown 300 → 21,600 s |
| `mint_daily_counters` | 13466350975193384584 | every counter rebuild the gate admits (rebuild_counters, gap_heal 10/30 s, coverage lane) |
| `holder_book_meta_lookup` | 13144923561936856657 | holder trust reconciler every 30 s, sample 32 + spenders (one statement per mint) |
| `graduations_lookup` | 18301733352434587862 (min block_time), 13957654366702969828 (min slot) | cohort sweep 30 s; 168 k calls/day for a 337 k-row table |
| `holder_epoch_groups` | 5490166259359471156 | holder trust reconciler 30 s, batches of ≤ 21-32 mints |
| `chart_1h` | 7168775833690818087 | HTTP `GET /terminal/{mint}/candles?res=60` (and ws-server candle lane), 4.8 k/day |
| `counters_bound_shadow` | 4431972729542195367 | 1 % sample (`CH_SHADOW_SAMPLE_PERMILLE` 10) of bounded counter rebuilds; unbounded by design |
| `kol_day_chunk` | 2664981656471057576 | leader every 600 s (`KOL_LEADERBOARD_REFRESH_SECS`, `:88`); steady state 1-2 day chunks per run, 30 on a registry change |
| `dev_tokens_by_creator` | 8827031586811551285 | HTTP `/terminal/{mint}/dev-tokens` |
| `token_card_lookup` | 6412803169857033964 (one mint), 12720331212694678937 (mint list) | sticky-card stage per write batch |
| `cohort_transfers` | 2274781702963511153 | cohort sweep 30 s |
| `creator_repair_walk` | 16256084089101632651 (`SELECT DISTINCT mint FROM pulse.token_card WHERE chain = ? AND mint > ? ORDER BY mint LIMIT 2000`), 7753978572175885343 (per-page creates/token_card join) | sentinel sweep started at boot (first page 09-30 14:06:58, 2 min after the 14:04 rollout), one 2,000-mint page every ~5 s |
| `holder_meta_sticky` | 6548562085056628663 (list), 3210727734544270959 (one mint) | per holder-meta write batch; 98.2 % return no row |
| `cohort_persisted` | 5746543909704258593 | cohort sweep 30 s |
| `chart_trades_exist` | 9136628122401711069 | after every empty MV candle read (neg-cache 10 s / 4,096) |
| `transfers_backfill_traded_filter` | 754838915031798598 (Code 164, 5,080 failures until 09-30 14:06:42, F-159), 784307426746801688 (fixed text, 09-30 14:06 →) | per worklist page |
| `holder_snapshot_newest` | 7518957546531772271 | cohort sweep 30 s; 88.5 % no row |
| `ath_summary_peak` | 4294519044218804057 | per counter/ATH rebuild |
| `chart_1s` | 15225728350556007402 | HTTP `/terminal/{mint}/candles?res=1S` |
| `search_metrics` | 12305379732810599397, 4041044039267289009, 1254065010743460165 | per cold `/search` (≤ 8 mints per statement) |
| `creates_slot_creator` | 10408035028725610466 | cohort sweep 30 s; 56 % no row |
| `api_identity_lookup` | 15189793567460291542, 12938346354197947470 | `/portfolio*`, `/trades`, `/trackers/tokens-meta`, AI identity on a cache miss |
| `cohort_coverage_have_from` | 18155510452545523578 | cohort sweep 30 s |
| `insider_funding_count` | 11046772637843894870 | per wallet point check |
| `j5_parity` | 14942936759486392289 | daily J5 + every 5 min while breaks are pending (re-probe of one known-missing signature: 100 % empty is the expected answer) |
| `identity_creates` | 13972497452371788556 | identity fill per batch / search |
| `prior_coverage` | 12984914113831991533 | trade_backfill per mint |
| `cohort_buys` | 7829940261182563815 | cohort sweep 30 s |
| `dedup_probe` | 7148059315729177680 | per old-lane batch |
| `wt_token_identity` | 9421138780635998006 | identity fill |
| `reserves_lookup` | 3848112776704245813 | price bootstrap of an unpriced card (1 call on 09-30) |
| `gap_queue_breaks` | 7981013102813673262 | gap queue reload 300 s and per range |

## Seven-day trend of the rotated `pulse.trades` families (S7; calls · TB · rows/call)

| family | 09-25 | 09-26 | 09-27 | 09-28 | 09-29 | 09-30 | 10-01 (to ~12:00) |
|---|---|---|---|---|---|---|---|
| `counters_rebuild` | 16,784 · 8.99 · 5.34 M · 964 killed | 20,609 · 14.85 · 6.86 M · 1,691 killed | 20,056 · 15.24 · 7.18 M · 2,234 killed | 28,281 · 36.67 · 19.13 M · 1,984 killed | 26,895 · 35.7 · 17.71 M · 2,283 killed | 20,064 · 22.68 · 8.86 M · 2,634 killed | 7,127 · 8.86 · 9.63 M · 1,224 killed |
| `exec_fee` | 24,839 · 3.1 · 1.22 M · 12 killed | 23,626 · 3.5 · 1.25 M · 14 killed | 27,732 · 2.64 · 987.9 k · 29 killed | 36,039 · 32.52 · 16.26 M · 55 killed | 34,770 · 27.58 · 13.82 M · 79 killed | 26,290 · 3.54 · 1.31 M · 82 killed | 12,849 · 2.39 · 1.74 M · 68 killed |
| `coverage_probe(unbounded) + cohort_birth_min_slot` | 33,286 · 27.63 · 15.69 M · 13 killed | 37,317 · 31.38 · 15.90 M · 62 killed | 28,041 · 23.75 · 16.01 M · 8 killed | 3,437 · 2.96 · 16.26 M | 6,634 · 5.77 · 16.44 M · 6 killed | 4,705 · 4.12 · 16.55 M · 3 killed | 7,391 · 6.54 · 16.72 M · 9 killed |
| `candle_repair_raw_counts` | — | — | 1,875 · 20.41 · 49.11 M | 2,764 · 29.91 · 48.83 M | 1,904 · 22.3 · 52.85 M | 874 · 10.62 · 52.91 M | 804 · 9.72 · 52.58 M |
| `candle_repair_raw_rows` | — | — | 1,876 · 2 · 17.63 M | 2,763 · 2.99 · 17.79 M | 1,903 · 2.16 · 18.62 M | 874 · 1.01 · 19.09 M | 804 · 0.92 · 18.79 M |
| `ath_seed_raw` | 7,602 · 10.82 · 22.93 M · 631 killed | 4,466 · 4.68 · 17.37 M · 192 killed | 1,967 · 1.34 · 12.12 M | 1,586 · 0.9 · 10.01 M | 1,804 · 1.02 · 9.92 M | 2,059 · 1.15 · 9.95 M | 622 · 0.36 · 10.10 M |
| `tape_page` | 1,876 · 3.68 · 8.41 M · 98 killed | 2,096 · 2.7 · 6.55 M · 31 killed | 546 · 0.07 · 1.12 M · 4 killed | 171 · 0.04 · 1.88 M · 1 killed | 131 · 0.45 · 20.95 M · 8 killed | 363 · 2.03 · 35.48 M · 8 killed | 11 · 0 · 611.6 k |
| `top_traders_7d` | 817 · 0.59 | 720 · 0.53 | 1,193 · 0.49 | 1,645 · 0.70 | 1,197 · 0.97 | 1,022 · 0.62 | 252 · 0.06 |
| `top_traders_lifetime` | 780 · 1.02 | 680 · 0.84 | 1,162 · 0.64 | 1,601 · 1.65 | 1,154 · 1.15 | 998 · 0.44 | 250 · 0.04 |

(`killed` = Code 159 that day. The `counters_rebuild` row of this table also includes `counters_bound_shadow` (4431972729542195367: 172 calls on 09-30), hence 20,064 vs 19,892 calls.) Two facts this table carries: (1) the 09-29 18:00 deploy that bounded the exec-fee read cut it from **27.6 TB/day to 3.5 TB/day** at the same call rate, and the unbounded counter variant (9599371870107165099, 09-28/29) was the 36.7 TB/day peak, so BOUND works where the bound is tight; (2) the candle-repair verification only exists since 09-27 (20-30 TB/day on 09-27..29) and is now the second-largest family.

## Summary by verdict

| verdict | families | calls/day | % calls | GB/day | % of all SELECT bytes | expected GB/day after | Code 159/day |
|---|---|---|---|---|---|---|---|
| ROLLUP | 9 | 129,524 | 8.6 % | 32,602.2 | 54.0 % | 74.9 | 2,738 |
| FIX-CALLER | 3 | 11,134 | 0.7 % | 12,356.0 | 20.5 % | 3,840.7 | 0 |
| BOUND | 4 | 27,578 | 1.8 % | 3,423.6 | 5.7 % | 801.5 | 0 |
| CACHE | 10 | 666,165 | 44.5 % | 1,969.7 | 3.3 % | 0.7 | 0 |
| REMOVE | 2 | 7,096 | 0.5 % | 333.9 | 0.6 % | 0.0 | 1 |
| GRANULARITY | 9 | 503,851 | 33.6 % | 2,054.9 | 3.4 % | 265.5 | 14 |
| KEY | 8 | 10,110 | 0.7 % | 4,576.0 | 7.6 % | 216.6 | 68 |
| OK | 4 | 41,341 | 2.8 % | 19.8 | 0.0 % | 20.6 | 0 |
| **total** | **49** | **1,396,799** | **93.2 %** | **57,336.1** | **94.9 %** | **5,220.5** | **2,821** |

Expected GB/day after = expected rows/call × calls/day × today's bytes/row of the family (an upper bound for ROLLUP/CACHE reads, which read narrower rows). It assumes every unit ships; the per-unit split is in the order below.

## Proposed order of query units

Rule (`00-plan.md` §3): the next unit is the largest measured cost that is not blocked. Units that change only callers (FIX-CALLER, BOUND, CACHE, REMOVE, and ROLLUP onto columns that exist) ship before any table change; ROLLUP that needs new rollup columns is DDL and waits for P1; KEY and GRANULARITY wait for their Stage T unit.

| order | unit | families | GB/day today | GB/day after | Code 159/day removed | calls/day | blocked by |
|---|---|---|---|---|---|---|---|
| 1 | **Q-F1** FIX-CALLER: candle-repair verification (bound the neighbour days to ±10 min, no FINAL), transfers-backfill worklist (one pass, not one table scan per page), creator-repair DISTINCT catalogue walk, counters descending-deadline ladder (no statement started with < 15 s left) | `candle_repair_raw_counts`, `transfers_backfill_worklist`, `creator_repair_walk` | 12,356.0 | 3,840.7 | 0 | 11,134 | none (code only, st-indexer) |
| 2 | **Q-R1a** ROLLUP with columns that already exist: `min(slot)`, `min/max(slot)+count` from `mint_daily` (coverage_probe, cohort_birth_min_slot) + REMOVE `chart_trades_exist` | `coverage_probe`, `cohort_birth_min_slot`, `chart_trades_exist` | 4,234.4 | 12.8 | 3 | 47,200 | none (gate admits coverage reads today; pre-08-07 mints fall back to `creates.slot`) |
| 3 | **Q-B1** BOUND: transfers-backfill landed (block_time from the slot window), bundle-buyers unpriced leg, cohort transfers (birth bound), terminal marks (slot bound) | `transfers_backfill_landed`, `bundle_buyers_window`, `cohort_transfers`, `terminal_marks` | 3,423.6 | 801.5 | 0 | 27,578 | none (marks needs a slot clock helper) |
| 4 | **Q-C1** CACHE in st-indexer RAM (coverage map, creates/graduations from the registry, resolved supply, holder snapshots, search metrics) + st-api identity negative TTL | `terminal_completeness`, `creates_genesis`, `graduations_lookup`, `holder_meta_sticky`, `holder_snapshot_newest`, `search_metrics`, `creates_slot_creator`, `cohort_coverage_have_from`, `prior_coverage`, `api_identity_lookup` | 1,969.7 | 0.7 | 0 | 666,165 | none |
| 5 | **Q-R2** ROLLUP top traders (7 d + ≤ 90 d lifetime) from `trader_pnl_daily` (enable the dead rollup arm) | `top_traders_7d`, `top_traders_lifetime` | 1,057.2 | 16.1 | 20 | 2,020 | none for 7 d; KOL needs T#17 |
| 6 | **Q-R1b** ROLLUP with new `mint_daily` columns (fee tier re-cut, `exec_fee_lamports`, `high_price`) + retire the gate, `mint_price_summary` and the bound shadow | `counters_rebuild`, `exec_fee`, `ath_seed_raw`, `ath_summary_peak`, `counters_bound_shadow` | 27,472.4 | 45.1 | 2,716 | 87,249 | P1 backup (DDL on `mint_daily_mv` + rebuild of the affected days) |
| then | T#6 point-table GRANULARITY (Stage T) | `mint_daily_coverage`, `mint_daily_counters`, `holder_book_meta_lookup`, `token_card_lookup`, `cohort_persisted`, `transfers_backfill_traded_filter`, `chart_1s`, `insider_funding_count`, `identity_creates` | 2,054.9 | 265.5 | | 503,851 | Stage S/T |
| then | T#17 `trader_pnl_daily` trader-first projection, then ROLLUP | `kol_day_chunk` | 172.1 | 0.9 | | 151 | T#17 |
| then | KEY (T#16 trades, T#13 candles_1m, T#19 holder_state, T#17 trader_pnl_daily, creates projection) | `tape_page`, `candle_repair_raw_rows`, `pool_coverage`, `holder_epoch_groups`, `chart_1h`, `dev_tokens_by_creator`, `j5_parity`, `reserves_lookup` | 4,576.0 | 216.6 | | 10,110 | Stage T |

The descending-deadline ladder (S9) belongs to Q-F1: on 09-30 the counter rebuild started 3,105 statements with a residual `max_execution_time` of 3-14 s (the deadline left over from the rebuild's earlier statements); 914 of them (29 %) were killed, against 319 of 10,436 (3 %) at the full 60 s. The 15 s tier (6,236 calls, 1,454 kills) is the per-statement cap. Dropping the residual-budget starts removes ~914 kills/day before Q-R1b removes the family.

## UNKNOWN

- **Rows that must be read after T#16 for hot mints.** The KEY estimates use the final document's arithmetic (1-3 granules per part touched); the ft-1 A/B (0092 runbook, 14-250x) is the only measurement. Settle with the ft-1 harness replaying the literal instances quoted in the cards.
- **`identity_creates` caller.** Hash 13972497452371788556 is emitted by both `identity_ch.rs:258` and `search_ch.rs:797/825`; the split is visible only after P2 ships (`identity_lookup` vs `search_mint_in`).
- **`gap_queue_breaks` shape id.** `gap_queue.rs` stamps no shape; it inherits its client default (UNATTRIBUTED unless the client sets one).
- **Holder epoch groups after T#19.** The 0.88 M estimate assumes the duplicate (22 %) and zero-balance (36 %) shares of the table hold for the sampled mints.
- **Why the candle-repair queue walks every mint alphabetically.** S10: day 20260927 was verified in 984 batches (53.7 G rows); whether that is the 13 k-deep repair queue draining or a backfill re-walk is not established here (Stage C).
- **Marks slot bound source.** No slot↔time helper exists in st-indexer (`grep` on `origin/main`); the bound needs one (live frontier anchor, 0.4 s/slot ± margin).

## Observations (not verified defects)

- `j5_parity` returns no row on 100 % of its 169 calls: it re-probes signatures already recorded as missing, so empty is its normal answer, not a broken probe (`consistency_parity.rs:400-455`).
- `creator_repair` restarts its whole `token_card` walk at every boot (first page 2 min after the 09-30 14:04 rollout).
- The `buyers_window` shape id exists on the shape branch but no call site uses it; the bundle scan is stamped `cohort_backfill`.
- The `counters_rebuild` raw path ran 19,892 times on 09-30 for mints whose lifetime trade counts are often < 1,000 (instance: 972 trades read as 3.70 M rows); the trigger mix (gate-closed vs post-write verify) is not split in query_log and is measurable only from `st_indexer_rollup_answer_total` (Q-R1b card).

