# Phase 2: ClickHouse query inventory for the `pulse` database (code side)

Read-only code research. Code read at commit `7541a10fc9` (equals origin/main when read, 2026-11-23) through git objects only. No production access, no build. Every `file:line` is a line in that commit. Production numbers (calls per day, GB per day, rows per call) come from `evidence/phase1/top_shapes_7d.tsv`, which only keeps the heaviest families. A shape with no row there has no measured volume in this file.

## Contents

1. How queries are named and laned
2. The inventory (six slices: A to F)
3. Feature-to-query map (with the HTTP route table, chart read ladder and token card assembly)
4. Table-to-reader map (regrouped by table, then the per-slice lines)
5. Overlaps (cross-slice summary, then per-slice detail)
6. Joins and repeated lookups (per-slice detail)
7. Could not determine

## Scope and coverage

- The shape registry (`crates/st-common/src/ch_shapes.rs:172-593`) declares 155 shape ids. Counting statements as distinct SQL texts (a shape with several statements gets sub-entries), the six slices below cover about 600 statements: roughly 62 (A), 95 (B), 125 (C), 120 call sites grouped into about 75 distinct statements (D), about 180 (E), 35 sub-entries (F).
- Covered fully (verbatim SQL, caller chain, cadence): all shapes that carry production volume in `top_shapes_7d.tsv` for `pulse` and `wt.token_identity`, plus nearly all others.
- Covered briefly (table list or fragments only): `schema_boot` (59 DDL call sites, no SELECT on data), `schema_gate`, the `*_relayout.rs` files, `ops_burn_ledger`, `persist_insert` (a list of the tables it writes), `repair_bin` (one-shot operator binaries), `trader_pnl_rebuild` (done phase), `quote_scale_repair`, and the macro expansions of the candle price/eligibility fragments. Each slice lists exactly what it left brief under its own "Could not determine".
- Registry ids with no SELECT call site at this commit (confirmed by grep in the slices): `wallet_pnl`, `buyers_window`, `classifier`, `chart_newest_bucket`, `trades_recent_mint`, `chart_1h` (tag branch exists, no SQL reaches it), `ch_bounds` (declared only), `kol_frontier` (the indexer has no KOL queries; `api_kol_frontier` is the st-api one), `venue_price_events` (write only), `image_push` (no ClickHouse use), `gap_queue`, `trades_insert`, `trades_fold`, `transfers_insert` (writers). `window_rollup` has a function but no caller and is gated off by default.
- Crates that query ClickHouse `pulse`/`wt` themselves: `st-indexer` (and `st-indexer-core`), `st-api` (raw HTTP), `st-wallet-tracker` (service, reads prod `pulse.*` and `wt.*` besides its own database), `st-wallet-tracking` (wt writer; read builders have no production caller), `st-chlog` (writes), `st-lab*`/`st-replay` (fenced lab cluster, not production). `st-ai`, `st-mcp`, `st-botd`, `st-sniper`, `st-copytrade`, `st-engine`, `st-common`, `st-ws-server`, `st-rt-canary` have no direct pulse SELECT; they reach ClickHouse through st-api or st-indexerd HTTP (table in Part F, extra deliverable 1).
- The `wallet_tracker` database is out of scope (another agent). Where `st-wallet-tracker` reads `pulse.*`, the statement is listed in Part F.

## 1. How queries are named and laned

### 1.1 The log_comment mechanism

- Every production statement carries the ClickHouse setting `log_comment` with the text `shape=<id> lane=<lane>`. A writer statement adds fixed labels after the lane (`writer=<live|old_partition> table=<t> producer=<lane>`). Format and rules: `crates/st-common/src/ch_shapes.rs:14-21`. Builders: `log_comment` (`ch_shapes.rs:96-104`), `log_comment_labelled` (`108-115`), `writer_log_comment` (`120-122`). The id must match `^[a-z0-9_]+$` (`ch_shapes.rs:126-132`). Parsers `shape_of` / `lane_of` (`ch_shapes.rs:135-150`) mirror the ops rollup, which extracts `shape=(\w+)` and `lane=(\w+)` from `log_comment`.
- The comment is always a URL option, never an in-SQL `SETTINGS` clause. Reason: the `clickhouse` crate POSTs with `readonly=1` once a statement passes 8,192 bytes, and the server then rejects in-statement `SETTINGS` with Code 164 (F-159, 2026-09-29/30) (`ch_shapes.rs:23-37`, `ch_shape.rs:6-14`). The option name constant is `LOG_COMMENT_OPTION = "log_comment"` (`ch_shapes.rs:92`).
- The shape registry is the `shapes!` macro (`ch_shapes.rs:151-170`) with the `pub mod shape` list (`ch_shapes.rs:172-593`). `shape::ALL` is the list of ids, pinned unique and snake_case by tests (`ch_shapes.rs:602-615`). Naming: one id per query family, `<subject>_<verb|noun>`; prefixes `api_` (st-api only), `ai_`, `wt_`, `ops_` (`ch_shapes.rs:153-171`).
- st-indexer glue (`crates/st-indexer-core/src/ch_shape.rs`): trait `Shaped` with `.shape(id, lane)` on a `Query`, `Insert`, `Inserter` or `Client` (`ch_shape.rs:38-70`). On a `Query` it returns a `ShapedQuery` that also times and counts the statement into `st_indexer_ch_query_*` (`ch_shape.rs:95-250`). A query-level option overrides the client-level one (`ch_shape.rs:20-22`). Every `Client::default()` chains `.shape(shape::UNATTRIBUTED, lane)` so no statement is anonymous (`default_comment`, `ch_shape.rs:312`); a call site that forgets its own id shows up as `unattributed`.
- st-api glue (`crates/st-api/src/clickhouse_trades.rs`): raw HTTP POST to `CLICKHOUSE_URL`. `attribution_params` (`:165-175`) puts `log_comment` in the URL query unless the caller's settings already name one (the AI free-form read adds a conversation id: `shape=ai_market_sql lane=ai conversation=<id|none>`, `:880-890`, `routes/internal_ai.rs:6375`). `exec_as` (`:255`) sends the statement with the headers `X-ClickHouse-User` / `X-ClickHouse-Key` and records the client-side scoreboard `st_api_ch_query_*`. The AI market reads run as the read-only user `st_ai_ro` (`:138-160`).
- st-wallet-tracker uses its own comment `wt:<name>` (for example `wt:seed_trades`) with lane `wallet_tracker`, not a registry shape id (`crates/st-wallet-tracker/src/service/store/ch_queries.rs`, see Part F). The rollup's numeric ids for the `wallet_tracker` lane in `top_shapes_7d.tsv` are those.

### 1.2 Lanes

Five lane tokens (`ch_shapes.rs:46-88`): `interactive` (a user is waiting: chart, tape, search, token page, wallet page, API request), `background` (reconciler, backfill, probe, export), `writer` (INSERT, DDL, ALTER, and the read a writer makes to decide what to write), `ops` (ops MCP, rollup, ledger), `ai` (statements composed by or for the AI service). The lane mirrors the server-side priority split (`priority` 1 / 10) and the `ops_mcp_ro` and `st_ai_ro` users (`ch_shapes.rs:42-46`).

### 1.3 Priorities, timeouts and limits per lane (st-indexer)

All in `crates/st-indexer/src/trade_backfill.rs`.

| Item | Value | Where |
|---|---|---|
| `ChLane` enum (Interactive, Background) | decides `priority` and cache population | `trade_backfill.rs:1521` |
| Lanes switch `CH_QUERY_LANES` | default on (`DEFAULT_CH_QUERY_LANES = true`); `0` falls back to one lane | `:1535-1550` |
| `priority` | Interactive = 1, Background = 10 (lower wins on 24.8); both must be non-zero for the yield to work | `lane_setting_pairs_for` `:1753-1771` and doc `:1538-1575` |
| Background cache rule | `read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1` (read the cache, never populate it) | `:1753-1771` |
| `max_threads` | Interactive = `CH_INTERACTIVE_THREADS` (default 4, clamp 1..=8); Background = 1; lanes off = 1 | `interactive_threads` `:1581`, `lane_threads_from` `:1594-1600` |
| `cancel_http_readonly_queries_on_client_close` | `= 1` on both lanes, even with lanes off (stops abandoned reads: 3,105 queries/day read 16.7 TiB before this) | `:1633`, `:1753-1771` |
| Memory | `max_memory_usage` = `CH_QUERY_MEM_BYTES`, default 2,000,000,000; spill thresholds `max_bytes_before_external_group_by` and `_sort` = one third of it | `DEFAULT_CH_QUERY_MEM_BYTES` `:1421`, `spill_for_budget` `:1497`, `guard_settings_lane` `:1737-1751` |
| Deadline | `max_execution_time` = `CH_QUERY_MAX_SECS`, default 60 s, clamp 5..=600 | `DEFAULT_CH_QUERY_MAX_SECS` `:1453`, `ch_query_max_secs` `:1481` |
| Interactive deadlines | candles 5 s (`TERMINAL_CANDLE_MAX_SECS`, 1..30), tape 5 s (`TERMINAL_TRADES_MAX_SECS`), trader aggregation 8 s, funders 5 s | `mem_guard_with_deadline` `:1677`; Part A entries |
| Row/byte caps | `read_cap_pairs`: `max_rows_to_read`, `max_bytes_to_read`, `read_overflow_mode = 'throw'`; `capped_guard_bg` | `:1808-1830` |
| Chart guard | `candle_query_guard`: interactive settings plus `max_rows_to_read = 20000000`, `max_bytes_to_read = 1073741824`, `max_result_rows = 2000`, `result_overflow_mode = 'throw'` | `terminal/candles.rs:2013-2175` |
| Rendering | the same pairs are rendered either as a `SETTINGS` clause (`render_settings_clause` `:1773`) or as URL options (`with_guard_options` `:1792`); statements that may pass 8 KiB must use the URL form | `:1773-1800` |
| One-call helper | `guarded_query(ch, sql, shape, lane, max_secs)` attaches guard and `log_comment` as URL options | `:1832-1840` |

The lane in the `log_comment` and the lane in the `SETTINGS` are set separately. Three statements carry an `interactive` tag with background SETTINGS or the reverse: `holder_book_read` (`holder_book.rs:1421`), boot candle ring hydration (`terminal/candles.rs:4322`), and the `top_traders` lifetime refresh (`terminal/traders.rs:1524`) (Part A, "Could not determine").

### 1.4 Priorities and limits in st-api

st-api sends no `priority`. Each statement carries its own `SETTINGS` clause, with small bounds (`clickhouse_trades.rs`):

| Statement family | Bounds | Where |
|---|---|---|
| Client HTTP timeout, all calls | 150 s (`CH_HTTP_TIMEOUT`), must exceed the longest server deadline (KOL, 120 s) | `clickhouse_trades.rs:135` |
| `api_identity_lookup` | `max_threads = 2`, memory 512 MiB, `max_execution_time = 5` | `:496-497`, consts `:122-123` |
| `api_created_mints` | `max_threads = 2`, memory 256 MiB, `max_execution_time = 3`, `max_result_rows = {limit}`, `result_overflow_mode = 'break'` | `:392-393` |
| `api_bot_dev_launches` | settings as URL params: `max_execution_time = DEV_LAUNCH_MAX_SECS`, memory `DEV_LAUNCH_MAX_MEMORY_BYTES`, `max_threads = 2` | `:662-664` |
| `api_cost_basis_lookup` | `max_threads = 2`, `max_execution_time = 1`, `max_rows_to_read = 5000000`, `read_overflow_mode = 'throw'`, memory 250 MB, `max_result_rows = 200` | `cost_basis_lookup.rs:46-48` |
| `api_last_trade_price` | `max_threads = 2`, `max_execution_time = 1`, `max_rows_to_read = 1000000`, `read_overflow_mode = 'throw'`, memory 250 MB | `last_trade_price.rs:128-129` |
| `api_consistency_parity` | `max_threads = 2`, `max_execution_time = PROBE_MAX_SECS` (30) | `consistency_parity.rs:451-452` |
| `api_kol_*` | `max_threads = 1`, memory `KOL_QUERY_MEM_BYTES` (500 MB), external group by spill, `max_execution_time = 120` | `providers/kol_leaderboard.rs:285-295` |
| `ai_*` reads | `max_threads = 2`, `MARKET_READ_MAX_MEMORY_BYTES`, `MARKET_READ_MAX_SECS` | `routes/internal_ai.rs:1321, 1562-1578, 1745-1770, 2150-2185` |
| `ai_market_sql` (model SQL) | runs as `st_ai_ro` under profile `st_ai_sql`; the server grants and profile bound it | `clickhouse_trades.rs:138-160`, `internal_ai.rs:3514-3537` |

### 1.5 Where a production family's name comes from, and its limits

- The production join key is `shape_id` in `ops.ch_query_shapes_hourly` (the `shape_hash` column) and `log_comment`. In `top_shapes_7d.tsv`, rows with a number as `shape_id` are `wallet_tracker` lane statements that use the `wt:` comment.
- Some shape ids cover several tables: the chart tag is picked from the SQL text by substring (`candle_shape_for_sql`, `terminal/candles.rs:4021-4037`), so `pool_candles_1m`, `candles_usd_1m` and `candles_q_1m` reads also land in `chart_1m`. The `main_table` column in the rollup is the table the rollup attributes, not necessarily where the bytes were read: `terminal_pools` is labelled `pulse.pools` but its bytes are most likely the activity scan over `pulse.trades` (`terminal/pools.rs:2395`, INFERRED).



# 2. The inventory

Six slices. Each entry gives: shape id and lane, feature or job and trigger, source (crate path, function, line), the SQL, tables, columns, predicates, joins, aggregates, order, limit, bounds, FINAL/argMax use, result shape, frequency and caches. INFERRED marks an inference. The slice preambles explain the shared SQL fragments and guard clauses used by the statements.

## Part A: Interactive terminal and chart reads (S1)


Source: repo solana-terminal at commit 7541a10fc9 (read through git objects only). All `file:line` are lines in that commit. Crate paths are under `crates/st-indexer/src/` unless stated. Per-shape production numbers come from `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase1/top_shapes_7d.tsv` (that file only carries the heaviest rows; shapes missing from it have no number here). Table layouts come from `evidence/phase1/tables.tsv`.

### How to read the SQL below


Common fragments (all in `terminal/mod.rs`, not expanded here because they are long macro texts; quoted by const name):

- `TOKEN_UI_AMOUNT_SQL` (mod.rs:67) = `"token_amount_raw / pow(10, " + effective_token_decimals_sql!() + ")"`. `effective_token_decimals_sql!` (mod.rs:29) = `if(token_decimals = 0 AND token_decimals_known = 0, if(venue IN ('boop', 'daos_fun', 'printr', 'moonit', 'heaven'), 9, 6), token_decimals)`.
- `TRADE_PRICE_SOL_SQL` (mod.rs:528, macro 156) = `if(virtual_token_reserves > 0, virtual_sol_reserves / (virtual_token_reserves * <virtual_price_divisor>), if(real_token_reserves > 0, (real_sol_reserves + virtual_sol_reserves) / real_token_reserves * pow(10, <effective decimals>) / 1e9, 0.0))`.
- `CANDLE_CLOSE_PRICE_SQL` (730, macro 323), `CANDLE_OPEN_PRICE_SQL` (726, macro 342), `CANDLE_DUST_COND_SQL` (722, macro 190), `CANDLE_ELIGIBLE_SQL` (738, macro 389), `CANDLE_ELIGIBLE_POOL_SQL` (792, macro 446): per-fill price, dust and eligibility expressions shared with the candle MVs. Not expanded.
- `CANDLE_OPEN_SQL` = `argMinIf(open_price, ord, ohlc_eligible)`, `CANDLE_CLOSE_SQL` = `argMaxIf(price_sol, ord, ohlc_eligible)`, `CANDLE_HIGH_SQL` = `max(if(ohlc_eligible, greatest(open_price, price_sol), 0.))`, `CANDLE_LOW_SQL` = `min(if(ohlc_eligible, least(open_price, price_sol), inf))` (mod.rs:823-830).
- `CANDLE_FOLD_INPUT_COLUMNS` (mod.rs:1172) = `block_time, slot, signature, event_index, mint, side, ix_name, sol_amount_lamports, token_amount_raw, token_decimals, token_decimals_known, is_mayhem, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves, venue, pre_price_sol, post_price_sol, ohlc_side_pool, tx_index, ohlc_main`.
- `candle_ord_sql()` (mod.rs:126) = `(<packed ord>, event_index)` where packed ord is `slot * 1073741824 + bitAnd(cityHash64(signature), 1073741823)` (CANDLE_ORD_PACKED_SQL, mod.rs:115) or the tx-order variant after the 0125 pin.
- Guard `SETTINGS` clause (trade_backfill.rs:1737-1747, rendered by `render_settings_clause` 1773): `SETTINGS max_threads = N, max_bytes_before_external_group_by = mem/3, max_bytes_before_external_sort = mem/3, max_memory_usage = mem [, priority = 1 (interactive) | priority = 10 + read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1 (background)], cancel_http_readonly_queries_on_client_close = 1, max_execution_time = secs`. `mem` defaults to 2,000,000,000 (DEFAULT_CH_QUERY_MEM_BYTES, trade_backfill.rs:1421). Which helper a statement uses decides its SETTINGS lane:
  - `mem_guard_with_deadline(s)` (1677) and `ch_mem_guard_interactive()` (1699): INTERACTIVE settings.
  - `ch_mem_guard()` (1394), `mem_guard_with_deadline_bg(s)` (1695): BACKGROUND settings.
  - The `log_comment` lane (shape tag) is set separately by `.shape(id, Lane)`. A few statements below carry an `interactive` tag but background SETTINGS; flagged where found.
- Tables (sort key from tables.tsv): `pulse.trades` ORDER BY (slot, signature, event_index), PARTITION toYYYYMMDD(block_time), TTL 60 d to cold volume (the mint-ordered 0092 layout is NOT what production runs); `pulse.candles_1s` (mint, ts) TTL 30 d; `pulse.candles_1m` (mint, ts) TTL 13 months; `pulse.candles_usd_1s` / `_usd_1m` (mint, ts); `pulse.candles_q_1s` / `_q_1m` (mint, quote_mint, ts); `pulse.pool_candles_1s` / `_1m` (mint, pool, ts); `pulse.trades_marks` (mint, block_time, slot, signature, event_index) TTL 30 d; `pulse.pools` (mint, venue, pool); `pulse.transfers` (mint, slot, signature, event_index), primary key only (mint, slot); `pulse.creates` (mint); `pulse.coverage` (mint); `pulse.mint_price_summary` (mint); `pulse.trader_pnl_daily` (mint, trader, day); `pulse.holder_state` (mint, owner); `pulse.holder_book` (mint, snap_ts, owner) TTL 2 h; `pulse.wallet_links` (wallet).


Shapes declared in `crates/st-common/src/ch_shapes.rs` with NO call site in code at 7541a10fc9 (grep of `shape::NAME`, the string literal and the id text across `crates/`, only comments or the registry itself match): `WALLET_PNL` (`wallet_pnl`, ch_shapes.rs:254; only a comment at terminal/traders.rs:4), `BUYERS_WINDOW` (`buyers_window`, 262), `CLASSIFIER` (`classifier`, 264), `CHART_NEWEST_BUCKET` (`chart_newest_bucket`, 493; doc says "TRE-7179 quote chart jump", no reader exists), `TRADES_RECENT_MINT` (`trades_recent_mint`, 274). `CHART_1H` has call sites only as a label in `candle_shape_for_sql` (candles.rs:4022-4023) and never matches any statement (no SQL names a `candles_1h` table). These seven have no production rows in top_shapes_7d.tsv either.

### tape_page
- Lane: interactive. Feature: the terminal trades tape (history hydrate, "load older", per-trader and per-pool filtered tape, forward catch-up `?since=`, cold `/open` tape). Production (7 d): `pulse.trades`, 2,506 calls/day, 654.4 GB/day, 1,598,444 rows/call, p95 max 6,135 ms, 502 bad hours.
- Trigger: HTTP `GET /terminal/{mint}/trades` (`handle_terminal_trades` http_server.rs:4569; `since` path `serve_trades_since` 4955) and `GET /terminal/{mint}/open` cold branch (`cold_open_tape_page` -> `fetch_anchored_tape` http_server.rs:6790). Shape set at trades.rs:808, 974, 977, 1024, 1028, 1104.
- Caller chain: route -> `fetch_recent_trades` (trades.rs:795) -> `run_recent_trades` (1095). Anchored: `fetch_anchored_tape` (957). Forward: `fetch_trades_after` (1010).
- Frequency: per tape hydrate / page / filter click / reconnect catch-up. The RAM tape answers first when it can fill the page, with zero ClickHouse (http_server.rs:4653-4695); the CH read runs only for cold tokens, short tapes, any `trader`/`pool` filter, `before` paging, and `since` that RAM cannot prove (5025). No cache, no coalescer, no semaphore; guard deadline 5 s (`trades_query_guard` trades.rs:511, env `TERMINAL_TRADES_MAX_SECS`, 1..30), mem 2 GB, interactive settings.
- Window: `TERMINAL_TRADES_WINDOW_HOURS` default 72 h (clamp 1..720, trades.rs:425); `TERMINAL_TRADES_TRADER_WINDOW_HOURS` default 72 h for a trader filter (clamp 1..720, 488). Two stages for an unfiltered first page with window > 1 h: stage 1 = newest hour only (`first_stage_cutoff_unix` 1078); a full page from it is the answer, else stage 2 = full window. Anchored read (TRE-7957) for an empty unfiltered page on a quiet mint: window ends at the mint's last trade, floored at 30 days (`ANCHORED_HORIZON_HOURS` 720).

#### tape_page.1 newest-first / keyset tape (stage 1, stage 2, anchored)
- Source: trades.rs `build_tape_sql_until` 642-770 (callers `build_recent_trades_sql_since` 606, `build_recent_trades_sql` 591, `build_anchored_tape_sql` 916). Call: `run_recent_trades` 1095-1127.
- SQL (format! at trades.rs:724-769; fragments `{token_ui}`=`super::TOKEN_UI_AMOUNT_SQL`, `{price_sol}`=`super::TRADE_PRICE_SOL_SQL`, `{pool_after}`=`CANDLE_CLOSE_PRICE_SQL`, `{open_price}`=`CANDLE_OPEN_PRICE_SQL`, `{dust}`=`CANDLE_DUST_COND_SQL`, `{eligible}`=`CANDLE_ELIGIBLE_SQL` (or `CANDLE_ELIGIBLE_POOL_SQL` when a pool is selected) with `price_sol` replaced by `close_price_sol`, `{since}`, `{until_pred}`, `{trader_pred}`, `{pool_pred}`, `{before_scan}`, `{before_keyset}`, `{order}`, `{guard}` as defined at trades.rs:648-723):
```
SELECT signature, ts, side_is_buy, trader, sol_amount, token_amount, price_sol, is_dev, slot, event_index, \
        quote_mint, quote_amount_raw, quote_decimals, fill_sol_usd, pool_price_after_sol, is_wash_dust, \
        execution_provider, execution_route_program, execution_liquidity_dex, execution_attribution_status, \
        execution_evidence_version, execution_evidence_kind, execution_attribution_reason, \
        pool_price_before_sol \
 FROM ( \
    SELECT \
        signature, \
        toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, \
        slot, \
        event_index, \
        toUInt8(side = 'buy') AS side_is_buy, \
        trader, \
        sol_amount_lamports / 1e9 AS sol_amount, \
        {token_ui} AS token_amount, \
        if(is_wash_dust = 1 AND token_amount > 0, sol_amount / token_amount, {price_sol}) AS price_sol, \
        toUInt8(trader = creator) AS is_dev, \
        quote_mint, \
        quote_amount_raw, \
        quote_decimals, \
        sol_usd AS fill_sol_usd, \
        {pool_after} AS close_price_sol, \
        {open_price} AS open_price, \
        {dust} AS is_dust, \
        {eligible} AS shapes_line, \
        if(shapes_line, close_price_sol, 0.) AS pool_price_after_sol, \
        is_wash_dust, \
        execution_provider, \
        execution_route_program, \
        execution_liquidity_dex, \
        execution_attribution_status, \
        execution_evidence_version, \
        execution_evidence_kind, \
        execution_attribution_reason, \
        if(shapes_line, open_price, 0.) AS pool_price_before_sol \
    FROM pulse.trades \
    WHERE mint = ? \
      AND block_time >= {since}{until_pred}{trader_pred}{pool_pred}{before_scan} \
    LIMIT 1 BY signature, event_index \
 ) \
 WHERE isFinite(price_sol) AND price_sol > 0{before_keyset} \
 ORDER BY {order} \
 LIMIT ? \
 {guard}
```
  Fragments: `{since}` = `now() - INTERVAL {window_hours} HOUR` (full window) or `toDateTime64({cutoff}, 3, 'UTC')` (stage 1 / anchored since). `{until_pred}` = ` AND block_time < toDateTime64({u}, 3, 'UTC')` (anchored only). `{trader_pred}` = ` AND trader = ? `. `{pool_pred}` = ` AND pool = ? {venue_clause}` (venue clause ` AND venue IN ('..') ` for a curve family, empty for an AMM address) or ` AND ohlc_side_pool = 0 ` when no pool. `{before_scan}` = ` AND block_time < fromUnixTimestamp64Milli(toInt64(?)) `. `{before_keyset}` = ` AND (ts, slot, event_index, signature) < (toInt64(?), toUInt64(?), toInt32(?), ?) `. `{order}` = `ts DESC, slot DESC, event_index DESC, signature DESC`.
- Binds (trades.rs:1102-1125): mint; trader if set; pool if set; if `before`: scan bound ms, ts, slot, event_index, signature; then limit (clamped to `TapeFilter::max_limit` trades.rs:396: `MAX_TRADES_LIMIT` = 200 (trades.rs:31) unfiltered, `MAX_TRADER_TRADES_LIMIT` = 1000 (trades.rs:42) with a trader filter; default `DEFAULT_TRADES_LIMIT` = 50, trades.rs:29).
- Reads: `pulse.trades` only. Columns: block_time, signature, slot, event_index, side, trader, sol_amount_lamports, token_amount_raw (via fragments: token_decimals, token_decimals_known, venue, reserves, ix_name, pre/post prices through the shared fragments), creator, quote_mint, quote_amount_raw, quote_decimals, sol_usd, is_wash_dust, pool, ohlc_side_pool, ohlc/pool fields, and the seven execution_* columns. WHERE: mint (eq), block_time (range), optional trader (eq), optional pool (eq) + venue IN, ohlc_side_pool = 0 when no pool, optional keyset tuple. Dedup: `LIMIT 1 BY signature, event_index` (no FINAL). ORDER BY total keyset order. LIMIT = page size. Result: up to 200 rows (1000 for a trader filter).
- FINAL / argMax: none. JOIN: none.

#### tape_page.2 forward catch-up (`?since=`)
- Source: trades.rs `build_trades_after_sql` 624 -> `build_tape_sql(.., forward=true)`; call `fetch_trades_after` 1010-1046 (limit = page + 1).
- SQL: same text as tape_page.1 with `{before_scan}` = ` AND block_time >= fromUnixTimestamp64Milli(toInt64(?)) `, `{before_keyset}` = ` AND (ts, slot, event_index, signature) > (toInt64(?), toUInt64(?), toInt32(?), ?) `, `{order}` = `ts ASC, slot ASC, event_index ASC, signature ASC`, `{since}` = `now() - INTERVAL {window_hours} HOUR`. Binds: mint, trader?, pool?, cursor.ts*1000, cursor.ts, slot, event_index, signature, limit.
- Frequency: client-driven loop after a lost WS frame; a cursor older than the window answers `since_expired` with no read (http_server.rs:4969). RAM first via `room_ledger::get_tape` + `ram_rows_after` (4985-4989).

#### tape_page.3 last-activity point read for the anchored tape
- Source: `search_ch::build_card_last_activity_sql` search_ch.rs:3075-3081, called at trades.rs:975-980 (shape set at 977).
- SQL: `format!("SELECT toUnixTimestamp(max(last_ts)) AS last_ts_unix FROM pulse.mint_price_summary WHERE mint = ? {mem_guard}")` with `mem_guard` = `ch_mem_guard_interactive()`.
- Reads `pulse.mint_price_summary` (mint eq), one row; no window. Frequency: only on an empty unfiltered first page for a mint quiet longer than the window, once per `/trades` miss or cold `/open`.

(The genesis "Add" row lookups `create_block_time_sql` (trades.rs:1138) and `pool_init_create_sql` (1188) on `pulse.creates` / `pulse.creates_provisional` are tagged `creates_lookup`, another slice, but are issued from the same `/trades` request when a short page walked back to birth, http_server.rs:4797-4804.)

### top_traders
- Lane: interactive (client shaped `Lane::Interactive`, traders.rs:1443 and 1656; guard `trader_agg_guard` traders.rs:353 = interactive settings, `TERMINAL_TRADER_AGG_MAX_SECS` default 8 s, clamp 1..30). Feature: Top Traders panel PnL columns and the Holders panel's bought/sold/PnL columns (one per-mint aggregate feeds both). No row in top_shapes_7d.tsv under this id (its heavy cousin is top_traders_rollup).
- Trigger: HTTP `GET /terminal/{mint}/top-traders` (http_server.rs:9305) and `GET /terminal/{mint}/holders` (8842), both via `fetch_trader_aggregates_served` (traders.rs:1836) -> `fetch_trader_aggregates_scoped_with` (1671).
- Frequency and protection: per-mint cache `AGG_CACHE_TTL` 20 s, 512 mints (traders.rs:736-738, 899-970); per-mint single-flight mutex (904-910, 1678-1682); stale-while-revalidate: an expired FULL entry is served for up to 90 s while the refresh runs (923, 1717); failure cooldown with doubling back-off 300 s to 6 h (1027-1030) and serve-failure shed (1113-1160); a global semaphore of 2 full refreshes (`TERMINAL_TRADER_AGG_FULL_CONCURRENCY`, default 2, clamp 1..8, 1296-1324) with a 5 s permit wait. Opening a terminal calls it twice (holders + top-traders), served by one scan.
- Two phases: phase 1 serves a window-bounded raw aggregate (default 7 days, `TERMINAL_TRADER_AGG_WINDOW_DAYS`, clamp 1..90, traders.rs:365) and then spawns ONE background full-lifetime refresh per mint (`spawn_full_refresh` 1351). With `TRADER_ROLLUP_READ=on` the serving read and the refresh answer from the rollup half-and-half read (see top_traders_rollup) and no bounded read happens. With `TRADER_BOOK=on` and a ready book neither runs (the book answers).

#### top_traders.1 window-bounded raw aggregate (serving path)
- Source: `build_trader_agg_sql_bounded(window_days)` traders.rs:671 -> `build_trader_agg_sql_inner` 677-729; call traders.rs:1784-1788 (inside `note_serve_outcome`).
- SQL (format! at 695-728; `{token_ui}`=`TOKEN_UI_AMOUNT_SQL`, `{recency_clause}` = ` AND block_time >= now() - INTERVAL {window_days} DAY`, `{mem_guard}` = `trader_agg_guard()`):
```
SELECT \
    trader, \
    sumIf(sol_amount_lamports, side = 'buy') / 1e9 AS bought_sol, \
    sumIf(sol_amount_lamports, side = 'sell') / 1e9 AS sold_sol, \
    sumIf(token_ui, side = 'buy') AS bought_tokens, \
    sumIf(token_ui, side = 'sell') AS sold_tokens, \
    countIf(side = 'buy') AS buy_count, \
    countIf(side = 'sell') AS sell_count, \
    toInt64(toUnixTimestamp(toDateTime(min(block_time)))) AS first_ts, \
    toInt64(toUnixTimestamp(toDateTime(max(block_time)))) AS last_ts, \
    if(sumIf(token_ui, side = 'buy') > 0, \
       (sumIf(sol_amount_lamports, side = 'sell') \
         - (sumIf(sol_amount_lamports, side = 'buy') \
             / sumIf(token_ui, side = 'buy')) \
           * least(sumIf(token_ui, side = 'sell'), \
                   sumIf(token_ui, side = 'buy'))) / 1e9, \
       sumIf(sol_amount_lamports, side = 'sell') / 1e9) AS realized_pnl_sol, \
    if(countIf(side = 'buy') > 0, \
       toInt64(toUnixTimestamp(toDateTime(minIf(block_time, side = 'buy')))), \
       toInt64(0)) AS first_buy_ts, \
    if(countIf(side = 'sell') > 0, \
       toInt64(toUnixTimestamp(toDateTime(minIf(block_time, side = 'sell')))), \
       toInt64(0)) AS first_sell_ts \
 FROM ( \
    SELECT trader, side, sol_amount_lamports, \
           {token_ui} AS token_ui, block_time \
    FROM pulse.trades \
    WHERE mint = ? AND ohlc_side_pool = 0 AND trader != ''{recency_clause} \
    LIMIT 1 BY signature, event_index \
 ) \
 GROUP BY trader \
 {mem_guard}
```
- Reads `pulse.trades`: trader, side, sol_amount_lamports, token_amount_raw (+decimals columns via fragment), block_time. WHERE mint eq, ohlc_side_pool = 0, trader != '', block_time range (7 d). Dedup `LIMIT 1 BY signature, event_index`. GROUP BY trader, aggregates above. Result: one row per trader of the mint in the window (thousands for hot mints); no ORDER BY, no LIMIT (ranking is done in Rust, `cmp_top_traders`). Bind: mint.

#### top_traders.2 full-lifetime raw refresh (background, with lifecycle floor)
- Source: `run_full_refresh` traders.rs:1453; SQL `build_trader_agg_sql_floored(&bound)` 661 -> same builder as .1 with `{recency_clause}` = `bound.predicate()` = ` AND slot >= {floor.slot} AND block_time >= toDateTime64({floor.block_time_unix}, 3, 'UTC')` (ch_bounds.rs:353-366) or empty. Call at traders.rs:1524-1528. Same SQL text as top_traders.1 otherwise. Bind: mint.
- Trigger: spawned by `maybe_spawn_full_refresh` (1007) after a bounded serve or an expired-Full stale serve, once per mint, behind the global 2-permit semaphore. Runs off the request path but is tagged `interactive` with interactive settings (client shaped at 1443, `trader_agg_guard` 8 s).
- The floor comes from two extra point reads, only when `ch_bounds::fallbacks_wanted(TraderAgg)` (traders.rs:1513): `pulse.creates` (`ch_bounds::creates_floor_sql` ch_bounds.rs:831-838: `SELECT toUInt64(min(slot)) AS slot, toInt64(toUnixTimestamp(min(block_time))) AS block_time FROM pulse.creates WHERE mint = ? {mem_guard}`, shape creates_lookup, background) and `pulse.mint_daily` earliest floor (`mint_daily::earliest_floor_with_deadline` mint_daily.rs:3161, other slice). The lower of the two is used (traders.rs:1405-1420).
- With rollup mode `shadow` the raw result is cached first and then compared with the rollup read (traders.rs:1529-1533).

#### top_traders.3 dormant rollup SQL (dead code at this commit)
- `build_trader_agg_rollup_sql(window_days)` (traders.rs:410) and `build_trader_agg_rollup_sql_full()` (427) over `pulse.trader_pnl_daily` are called at traders.rs:1759 and 1491, but both are guarded by `rollup_read_enabled()` (385) which is `requested && has_token_decimal_provenance` with the second argument hard-coded `false` (390): it can never be true. SQL (traders.rs:433-455): `SELECT trader, sum(buy_lamports) / 1e9 AS bought_sol, sum(sell_lamports) / 1e9 AS sold_sol, sum(buy_tokens_raw) / 1e6 AS bought_tokens, sum(sell_tokens_raw) / 1e6 AS sold_tokens, sum(buys) AS buy_count, sum(sells) AS sell_count, toInt64(toUnixTimestamp(min(first_trade))) AS first_ts, toInt64(toUnixTimestamp(max(last_trade))) AS last_ts, if(sum(buy_tokens_raw) > 0, (sum(sell_lamports) - (sum(buy_lamports) / sum(buy_tokens_raw)) * least(sum(sell_tokens_raw), sum(buy_tokens_raw))) / 1e9, sum(sell_lamports) / 1e9) AS realized_pnl_sol, toInt64(0) AS first_buy_ts, toInt64(0) AS first_sell_ts FROM pulse.trader_pnl_daily WHERE mint = ?{day_clause} GROUP BY trader {mem_guard}` with `{day_clause}` = ` AND day >= today() - {window_days}` or empty. Never executed.
- Its gates would have read `pulse.trader_pnl_backfill_ledger FINAL` and `system.parts` (`trader_pnl_backfill_gap_sql` traders.rs:476) and `pulse.creates` (`mint_age_days_sql` 562, shape creates_lookup); also unreachable for the same reason except `mint_lifetime_inside_rollup_retention`, called only inside the same dead `if`.

### top_traders_rollup
- Lane: interactive. Feature: lifetime Top Traders / Holders trade columns from the daily rollup plus the open raw window (PR 4 of the Holders plan, issue 11). Production (7 d): `pulse.trader_pnl_daily`, 891 calls/day, 940 GB/day, 5,504,189 rows/call (!), p95 max 8,136 ms, 607 ms avg, 188 bad hours. Because it has production calls, `TRADER_ROLLUP_READ` is `on` or `shadow` there (INFERRED; default off, trader_rollup.rs:31, 119).
- Trigger: `trader_rollup::read_lifetime` called from `fetch_trader_aggregates_scoped_with` (traders.rs:1736, path Serve) and `run_full_refresh` (1460, path Refresh) when mode is `on`, and from `shadow_compare` (trader_rollup.rs:639, path Shadow) after a raw refresh in `shadow` mode. Gates (trader_rollup.rs:430-437): `CH_TRADER_PNL_CHECK` must be on (else `gate_check_off`), and `layout_ready` (cached 300 s, 2 s timeout) must find both `*_tokens_e18` columns and no TTL on `trader_pnl_daily`; failure falls back to the raw reads. Result cached as Full for 20 s.
- Frequency: serve path once per cache miss per mint (20 s TTL, single-flight); refresh path once per mint per cooldown; same protections as top_traders.

#### top_traders_rollup.1 lifetime read (closed days from rollup UNION open window from raw)
- Source: `lifetime_sql(open_from, None, false)` trader_rollup.rs:218-276 (`build_lifetime_sql` 192); call 438-443, shape set at 440. Binds: mint, mint. `open_from` = today UTC (or yesterday during the first 3 h of the day, `OPEN_GRACE_SECS` 10,800, trader_rollup.rs:79, 160). `{guard}` = `trader_agg_guard()`.
- SQL (format! 235-275; `{columns}` = `LIFETIME_COLUMNS` (204-208), `{ls_sum}`/`{ls_rollup}`/`{ls_raw}`/`{slot}`/`{before}` empty for this variant):
```
SELECT {columns} \
 FROM ( \
    SELECT trader, sum(bl) AS bl, sum(sl) AS sl, sum(bt) AS bt, sum(st) AS st, \
           sum(bc) AS bc, sum(sc) AS sc, min(ft) AS ft, max(lt) AS lt{ls_sum} \
    FROM ( \
       SELECT trader, \
              toUInt64(sum(buy_lamports)) AS bl, \
              toUInt64(sum(sell_lamports)) AS sl, \
              toFloat64(sum(buy_tokens_e18)) / 1e18 AS bt, \
              toFloat64(sum(sell_tokens_e18)) / 1e18 AS st, \
              toUInt64(sum(buys)) AS bc, \
              toUInt64(sum(sells)) AS sc, \
              toDateTime(min(first_trade), 'UTC') AS ft, \
              toDateTime(max(last_trade), 'UTC') AS lt{ls_rollup} \
       FROM pulse.trader_pnl_daily \
       WHERE mint = ? AND day < toDate('{day}') \
       GROUP BY trader \
       UNION ALL \
       SELECT trader, \
              toUInt64(sumIf(sol_amount_lamports, side = 'buy')), \
              toUInt64(sumIf(sol_amount_lamports, side = 'sell')), \
              toFloat64(sumIf(token_ui, side = 'buy')), \
              toFloat64(sumIf(token_ui, side = 'sell')), \
              toUInt64(countIf(side = 'buy')), \
              toUInt64(countIf(side = 'sell')), \
              toDateTime(min(block_time), 'UTC'), \
              toDateTime(max(block_time), 'UTC'){ls_raw} \
       FROM ( \
          SELECT trader, side, sol_amount_lamports, {token_ui} AS token_ui, block_time{slot} \
          FROM pulse.trades \
          WHERE mint = ? AND ohlc_side_pool = 0 AND trader != '' \
            AND block_time >= toDateTime('{day} 00:00:00', 'UTC'){before} \
          LIMIT 1 BY signature, event_index \
       ) \
       GROUP BY trader \
    ) \
    GROUP BY trader \
 ) \
 {guard}
```
  `LIFETIME_COLUMNS` = `trader, bl / 1e9 AS bought_sol, sl / 1e9 AS sold_sol, bt AS bought_tokens, st AS sold_tokens, bc AS buy_count, sc AS sell_count, toInt64(toUnixTimestamp(ft)) AS first_ts, toInt64(toUnixTimestamp(lt)) AS last_ts, if(bt > 0, (sl - (bl / bt) * least(st, bt)) / 1e9, sl / 1e9) AS realized_pnl_sol, toInt64(0) AS first_buy_ts, toInt64(0) AS first_sell_ts`.
- Reads: `pulse.trader_pnl_daily` (mint eq, day < open_from, GROUP BY trader) UNION ALL `pulse.trades` (mint eq, ohlc_side_pool = 0, trader != '', block_time >= open_from 00:00 UTC, dedup LIMIT 1 BY). Two-level GROUP BY trader. Result: one row per trader, whole lifetime (up to hundreds of thousands of rows for hot mints; the book caps at `TRADER_BOOK_MAX_WALLETS`).
- Gate probe (shape gate_screen, other slice): `LAYOUT_PROBE_SQL` trader_rollup.rs:302-308 over `system.columns` / `system.tables`, cached 300 s.

### trader_book_seed
- Lane: interactive. Feature: the live trader book (`TRADER_BOOK`, default off, trader_book.rs:27) that serves Top Traders and Holders trade columns from an in-RAM per-mint book seeded once from ClickHouse and then kept current from the live fill stream. No row in top_shapes_7d.tsv (book appears off or rarely seeded in the measured window; INFERRED).
- Trigger: `trader_book::ensure(mint)` (trader_book.rs:801), called from `handle_holders` (http_server.rs:8794), `handle_top_traders` (9252), `ram_top_traders` (9631, which `/snapshot` and `/open` call), and `table_window_live.rs:327`. `ensure` never waits; it spawns `run_seed` (1068) which builds its own `clickhouse::Client` with no default shape (1072-1076) and calls `trader_rollup::read_seed` (trader_rollup.rs:475-494, shape set at 485).
- Frequency: once per book open; reseed when dirty (>= 20 s after it first knew, at most once per 60 s) and periodically every 1,800 s (trader_book.rs:39-41); retry delays 30/60/300/600 s after failure; 4 concurrent seeds (`SEED_CONCURRENCY` 62); waits up to 60 s for `complete_to` to pass the cut (35); book dropped after 600 s unread (53).

#### trader_book_seed.1 seed read
- Source: `lifetime_sql(open_from, Some(cut_unix), true)` via `build_seed_sql` trader_rollup.rs:199; call 483-489. Binds: mint, mint.
- SQL: the same statement as top_traders_rollup.1 with the seed variant fragments: `{columns}` = `SEED_COLUMNS` = `trader, bl AS buy_lamports, sl AS sell_lamports, bt AS bought_tokens, st AS sold_tokens, bc AS buys, sc AS sells, toInt64(toUnixTimestamp(ft)) AS first_ts, toInt64(toUnixTimestamp(lt)) AS last_ts, ls AS last_slot`; `{ls_sum}` = `, max(ls) AS ls`; `{ls_rollup}` = `, toUInt64(0) AS ls`; `{ls_raw}` = `, toUInt64(max(slot))`; `{slot}` = `, slot`; `{before}` = ` AND block_time < toDateTime64({cut_unix}, 3, 'UTC')`.
- Gates identical to top_traders_rollup (check flag + layout). Result: one row per trader (exact lamports, last slot).

### trader_funders
- Lane: interactive. Feature: the "Funding" column of the Top Traders panel (funder wallet, amount, time, proven flag) and the room table windows. No row in top_shapes_7d.tsv under this id.
- Trigger: `fetch_funders(wallets)` traders.rs:2198 from `handle_top_traders` (http_server.rs:9374, only the shown page, post-truncate, after ranking) and `table_window_live.rs:470`. Client shaped at traders.rs:2214; each statement through `guarded_query(..., shape::TRADER_FUNDERS, Interactive, FUNDERS_MAX_SECS=5)` (trade_backfill.rs:1832), settings as URL options (statements can pass the 8 KiB GET limit).
- Frequency: per `/top-traders` request (no cache); input at most `limit` (default 100, max 200) wallets; wallet literals inlined after `is_safe_wallet` (<= 64 alphanumeric). Falls back through three statements only when the column is missing (0188 `walk_final`, 0096 funding columns).
- Application-side join: the wallet IN list comes from the ranked rows of `top_traders`.

#### trader_funders.1 proven funder read (migration 0188)
- Source: `build_final_funders_sql(in_list)` traders.rs:2125-2135; call 2221-2230.
- SQL:
```
SELECT wallet, funder, funded_lamports, funded_at, proven FROM ( \
    SELECT wallet, funder, funded_lamports, funded_at, \
    (walk_final = 1 OR funded_lamports IS NOT NULL) AS proven \
    FROM pulse.wallet_links \
    WHERE wallet IN ({in_list}) \
    ORDER BY wallet, proven DESC, first_seen DESC LIMIT 1 BY wallet \
 ) WHERE funder != ''
```
- Reads `pulse.wallet_links` (wallet IN, primary key). No FINAL; dedup by `ORDER BY .. LIMIT 1 BY wallet`. Result: <= one row per wallet.

#### trader_funders.2 funder read with funding amount (pre-0188 fallback)
- `build_funders_sql(in_list, true)` traders.rs:2101-2114; call 2247-2256 (only after `final_column_missing`). SQL: `SELECT {cols} FROM ( SELECT {cols} FROM pulse.wallet_links WHERE wallet IN ({in_list}) ORDER BY wallet, first_seen DESC LIMIT 1 BY wallet ) WHERE funder != ''` with `{cols}` = `wallet, funder, funded_lamports, funded_at`.

#### trader_funders.3 funder read without funding columns (pre-0096 fallback)
- Same builder with `with_funding = false`, `{cols}` = `wallet, funder`; call 2273-2281 (only after `funding_columns_missing`).

### chart_1s
- Lane: interactive (all chart statements are tagged by `chart_query` candles.rs:4045 `.shape(id, Lane::Interactive)`, with `caller=` and `warm=` labels added inside an HTTP chart request by `read_tag`). Feature: the token chart, 1s rung and everything folded from it (sub-minute resolutions, and every resolution while `TERMINAL_CANDLE_1M_READ` is off), USD chart below a minute, quote chart below a minute, pool chart below a minute. Production (7 d): `pulse.candles_1s` 109,405 calls/day, 275.6 GB/day, 15,771 rows read/call, 23.6 result rows/call, p95 max 577 ms, avg 43 ms, 351 bad hours; `pulse.candles_usd_1s` 6,385 calls/day, 37.8 GB/day, 56,374 rows/call, 82.3 result rows/call, p95 489 ms. (No `pool_candles_1s` or `candles_q_1s` row in the file.)
- Trigger: HTTP `GET /terminal/{mint}/candles` and `/open` (see ladder), `POST /terminal/candles/mini`, boot ring hydration, WS room seeding. Shape chosen per statement by `candle_shape_for_sql` (candles.rs:4021) in `bind_candles_query` (4061), all four statements below bind `(mint, from_unix, to_unix)` (+ `quote_mint` or `pool` last).
- Protections: see route table; guard `candle_query_guard` (candles.rs:2013).

#### chart_1s.1 SOL ladder on candles_1s
- Source: `build_candles_from_mv_sql` candles.rs:964-1001 (via `pick_mv_ladder_sql` 1113; `ReadShape::apply` swaps the final `ORDER BY bucket ASC` for `ORDER BY bucket DESC LIMIT n` in count mode, 2826). Call: `run_candles_query` -> `execute_candles_query` (3980) -> `bind_candles_query`.
- SQL (format! 981-999; `{interval}` = `res.interval_clause()` candles.rs:207; `{volume}` = `candle_main_volume_projection_sql()` mod.rs:1024 = `if(sum(split_trades) = sum(n_trades), greatest(sum(vol_sol) - sum(vol_sol_off), 0.), sum(vol_sol)) AS volume_sol, <same for vol_token> AS volume_token, <count form> AS trades, AS buys, AS sells`; `{split}` = `CANDLE_MAIN_VOLUME_INPUT_SQL` = `vol_sol, vol_token, trades AS n_trades, buys AS n_buys, sells AS n_sells, vol_sol_off, vol_token_off, trades_off, buys_off, sells_off, split_trades`):
```
SELECT \
    toInt64(toUnixTimestamp(bucket)) AS ts, \
    argMinMerge(open) AS open, \
    max(high) AS high, \
    min(low) AS low, \
    argMaxMerge(close) AS close, \
    {volume} \
 FROM ( \
    SELECT \
        toStartOfInterval(ts, {interval}) AS bucket, \
        open, high, low, close, {split} \
    FROM pulse.candles_1s \
    WHERE mint = ? \
      AND ts >= fromUnixTimestamp(?) \
      AND ts <  fromUnixTimestamp(?) \
 ) \
 GROUP BY bucket \
 ORDER BY bucket ASC \
 {mem_guard}
```
- Reads `pulse.candles_1s`: ts, open/high/low/close (aggregate states), volume and split columns. WHERE mint eq, ts range (window <= 2,000 bars; `MAX_CANDLE_BARS` candles.rs:95). GROUP BY bucket, `-Merge` combinators, no FINAL. ORDER BY bucket; LIMIT only in count mode. Result: <= 2,000 rows.

#### chart_1s.2 USD ladder on candles_usd_1s (res < 60 s)
- Source: `build_usd_candles_sql` candles.rs:626-655; `usd_rung_table` 602. Call chain `fetch_usd_read` (843) / `fetch_usd_page` (757) -> `run_candles_query`. Trigger `unit=usd` (http_server.rs:2319).
- SQL (format! 630-654; `{table}` = `pulse.candles_usd_1s` here, `{guard}` = `candle_query_guard()`):
```
SELECT \
    toInt64(toUnixTimestamp(bucket)) AS ts, \
    argMinMerge(open) AS open, \
    max(high) AS high, \
    min(low) AS low, \
    argMaxMerge(close) AS close, \
    sum(vol_sol) AS volume_sol, \
    sum(vol_token) AS volume_token, \
    sum(trades) AS trades, \
    sum(buys) AS buys, \
    sum(sells) AS sells \
 FROM ( \
    SELECT \
        toStartOfInterval(ts, {interval}) AS bucket, \
        open, high, low, close, vol_sol, vol_token, trades, buys, sells \
    FROM {table} \
    WHERE mint = ? \
      AND ts >= fromUnixTimestamp(?) \
      AND ts <  fromUnixTimestamp(?) \
 ) \
 GROUP BY bucket \
 ORDER BY bucket ASC \
 {guard}
```
- Reads `pulse.candles_usd_1s` (or `_1m`, see chart_1m.2). Whole-mint volumes (no main-pool split). Window starts at `usd_from` (from coverage, 60 s cached). Not day-pruned. Count mode steps `usd_page_step_starts` (candles.rs:725).

#### chart_1s.3 quote rung on candles_q_1s (res < 60 s, mint-wide only)
- Source: `build_quote_rung_candles_sql` quote_candles.rs:410-424 -> `quote_bars_rollup_sql` 377-398; call `fetch_quote_rung_candles` candles.rs:576-597 (binds mint, from, to, quote_mint).
- SQL (format! 380-397, `{states}` = `pulse.candles_q_1s WHERE mint = ? AND ts >= fromUnixTimestamp(?) AND ts <  fromUnixTimestamp(?) AND quote_mint = ?`, `{input}` = `QUOTE_ROLLUP_INPUT_SQL`, `{volume}` = `quote_volume_projection_sql(true)`):
```
SELECT \
    toInt64(toUnixTimestamp(bucket)) AS ts, \
    argMinMerge(open) AS open, \
    max(high) AS high, \
    min(low) AS low, \
    argMaxMerge(close) AS close, \
    {volume} \
 FROM ( \
    SELECT \
        toStartOfInterval(ts, {interval}) AS bucket, \
        open, high, low, close, {input} \
    FROM {states} \
 ) \
 GROUP BY bucket \
 ORDER BY bucket ASC \
 {guard}
```
- Only when `candle_quote_backfill::coverage(Quote)` covers the window (http_server.rs:2154). Empty rung answer falls through to chart_from_trades.3.

#### chart_1s.4 pool ladder on pool_candles_1s (res < 60 s or unaligned range)
- Source: `candle_pool::read_sql` candle_pool.rs:161-171 + `read_from_sql` 128-141; call `fetch_pool_candles_shaped` candles.rs:4194-4204 (binds mint, from, to, pool). Only with `TERMINAL_POOL_CANDLE_MV` on, an AMM-address pool, and `candle_pool::covered` true.
- SQL: `read_from_sql(res, source)` with `source` = `(SELECT * FROM pulse.pool_candles_1s WHERE mint = ? AND ts >= fromUnixTimestamp(?) AND ts <  fromUnixTimestamp(?) AND pool = ?)`:
```
SELECT toInt64(toUnixTimestamp(bucket)) AS ts, \
argMinMerge(open) AS open, max(high) AS high, min(low) AS low, \
argMaxMerge(close) AS close, sum(vol_sol) AS volume_sol, \
sum(vol_token) AS volume_token, sum(trades) AS trades, \
sum(buys) AS buys, sum(sells) AS sells \
FROM (SELECT toStartOfInterval(ts, {interval}) AS bucket, \
open, high, low, close, vol_sol, vol_token, trades, buys, sells \
FROM {source}) GROUP BY bucket ORDER BY bucket ASC {guard}
```
- Same shape tag as the SOL rung because the table name contains `candles_1s`. The reported `candle_read_path` label is `pool_mv_1s` (candles.rs:3700).

### chart_1m
- Lane: interactive. Feature: token chart at 1 minute and coarser once `TERMINAL_CANDLE_1M_READ` is on (3m, 5m, 15m, 30m, 1h, 4h, 6h, 12h, 1D), deep history up to 13 months (table TTL; trust-extended reads up to 365 days), USD / quote / pool at >= 60 s. No separate row in top_shapes_7d.tsv, so either the 1m gate is off in production or those reads are tagged chart_1s; INFERRED from the 1s rows above carrying `candles_1s` only (the `candles_1m` table has 170 M rows, so it is being written regardless).
- Trigger and protections: as chart_1s. The 1m SOL statement is day-pruned (chart_day_bounds).

#### chart_1m.1 SOL ladder on candles_1m
- Source: `build_candles_from_1m_sql` candles.rs:1015-1048; chosen by `pick_candle_rung` (1102) when `one_m_read && res.seconds() >= 60`; pruned by `day_prune::prune` (day_prune.rs:316) before `run_candles_query` (candles.rs:3096-3110).
- SQL: identical to chart_1s.1 with `FROM pulse.candles_1m` (format! 1028-1046). After pruning ` AND (ts >= fromUnixTimestamp({lo}) AND ts < fromUnixTimestamp({hi}) OR ...)` is inserted right after `AND ts <  fromUnixTimestamp(?)` (`day_prune::clause` day_prune.rs:222-232, `WINDOW_ANCHOR` 80).
- Other callers: `/open`, ring hydration (candles.rs:4322, background settings), WS room seeding.

#### chart_1m.2 USD ladder on candles_usd_1m (res >= 60 s)
- Same SQL as chart_1s.2 with `{table}` = `pulse.candles_usd_1m`. NOT day-pruned (day_prune.rs:44-56).

#### chart_1m.3 quote rung on candles_q_1m (res >= 60 s, mint-wide)
- Same SQL as chart_1s.3 with `pulse.candles_q_1m` (quote_candles.rs:360-366).

#### chart_1m.4 pool ladder on pool_candles_1m
- Same SQL as chart_1s.4 with `pulse.pool_candles_1m`, chosen when `res.seconds() >= 60 && from % 60 == 0 && to % 60 == 0` (candle_pool.rs:146-152); the label is `pool_mv_1m`.

### chart_1h
- Declared (ch_shapes.rs:260: "1 h candles and the day-multiple folds"). The only code is the branch `if sql.contains("candles_1h") { shape::CHART_1H }` at candles.rs:4022-4023. `git grep candles_1h` over the whole tree finds no other occurrence, so no statement carries this tag. 1h / 4h / 6h / 12h / 1D charts are folds over `candles_1m` or `candles_1s` and are tagged chart_1m / chart_1s.

### chart_from_trades
- Lane: interactive. Feature: the chart's raw fallback and the raw-only chart variants: untrusted or unfloored ranges, MV error, MV-empty with trades present, `?pool=` charts without a covered pool ladder (always for curve pools), `unit=quote` raw arm, quote-mint resolution. Not in top_shapes_7d.tsv (raw chart reads appear as `chart_from_trades` only when they run; at production load they are shed by the permit or rare).
- Trigger: `GET /terminal/{mint}/candles`, `/open`, `POST /terminal/candles/mini` (never: raw arm refused), room seeding. Protections: raw-scan semaphore (2 permits, 2.5 s wait, shed -> empty), coalescer for the mint-wide statement only (pool and quote raw reads skip it), `candle_query_guard`.

#### chart_from_trades.1 mint-wide SOL raw aggregation
- Source: `build_candles_sql` candles.rs:311 -> `build_candles_sql_with_pool(res, None)` 360-441; call `run_raw_candles_query` (3959) at candles.rs:3364 over `[raw_from, to)`.
- SQL (format! 409-440; `{open}`..`{close}` = the `CANDLE_*_SQL` consts above; `{ord_sql}` = `candle_ord_sql()`; `{price_sol}` = `candle_price_sql()` (mod.rs:888); `{open_price}` = `CANDLE_OPEN_PRICE_SQL`; `{dust}` = `CANDLE_DUST_COND_SQL`; `{eligible}` = `CANDLE_ELIGIBLE_SQL`; `{token_ui}` = `TOKEN_UI_AMOUNT_SQL`; `{volume}` = `MINT_RAW_VOLUME_SQL` = `sumIf(vol_sol, ohlc_eligible) AS volume_sol, sumIf(vol_token, ohlc_eligible) AS volume_token, countIf(ohlc_eligible) AS trades, countIf(is_buy AND ohlc_eligible) AS buys, countIf(NOT is_buy AND ohlc_eligible) AS sells`; `{pool_pred}` = ` AND ohlc_side_pool = 0 `):
```
SELECT \
    toInt64(toUnixTimestamp(toDateTime(bucket))) AS ts, \
    {open} AS open, \
    {high} AS high, \
    {low} AS low, \
    {close} AS close, \
    {volume} \
 FROM ( \
    SELECT \
        toStartOfInterval(block_time, {interval}) AS bucket, \
        {ord_sql} AS ord, \
        {price_sol} AS price_sol, \
        {open_price} AS open_price, \
        {dust} AS is_dust, \
        {eligible} AS ohlc_eligible, \
        sol_amount_lamports / 1e9 AS vol_sol, \
        {token_ui} AS vol_token, \
        side = 'buy' AS is_buy, \
        signature, \
        event_index \
    FROM pulse.trades \
    WHERE mint = ? AND is_wash_dust = 0 \
      AND block_time >= fromUnixTimestamp(?) \
      AND block_time <  fromUnixTimestamp(?){pool_pred} \
    LIMIT 1 BY signature, event_index \
 ) \
 WHERE isFinite(price_sol) AND price_sol > 0 \
 GROUP BY bucket \
 ORDER BY bucket ASC \
 {mem_guard}
```
- Reads `pulse.trades` (mint eq, is_wash_dust = 0, ohlc_side_pool = 0, block_time range, dedup LIMIT 1 BY). Note `pulse.trades` is sorted slot-first in production, so the mint predicate prunes only through the mint bloom/skip index (INFERRED from tables.tsv + comments, candles.rs:2099-2101).

#### chart_from_trades.2 pool raw aggregation
- AMM address: `candle_pool::raw_sql(res)` candle_pool.rs:173-186 = `read_from_sql(res, "(" + fold + ")")` where `fold = fold_sql(CandleFoldBucket::Second, candle_ord_sql(), source)` and `source` = `(SELECT {CANDLE_FOLD_INPUT_COLUMNS}, pool FROM pulse.trades WHERE mint = ? AND is_wash_dust = 0 AND block_time >= fromUnixTimestamp(?) AND block_time <  fromUnixTimestamp(?) AND pool = ? LIMIT 1 BY signature, event_index)`. The fold select is `candle_fold_select_sql_with` (terminal/mod.rs, other file; not expanded).
- Curve scope: `build_candles_sql_with_pool(res, Some(scope))` with `{pool_pred}` = ` AND pool = ? {venue_clause}` and `POOL_RAW_VOLUME_SQL` = `sum(vol_sol) AS volume_sol, sum(vol_token) AS volume_token, count() AS trades, countIf(is_buy) AS buys, countIf(NOT is_buy) AS sells`, eligibility `CANDLE_ELIGIBLE_POOL_SQL`.
- Call `fetch_pool_candles_shaped` candles.rs:4230-4240, binds mint, from, to, pool; window reads bounded to 24 h (`pool_window_read_from` 4146), no coalescer.

#### chart_from_trades.3 quote raw aggregation
- Source: `build_quote_raw_candles_sql_scoped` quote_candles.rs:478-523 (guard `candle_query_guard()`), call `fetch_quote_candles` candles.rs:528-559. Binds mint, from, to, quote_mint, pool?. Source subquery (quote_candles.rs:506-515): `(SELECT {CANDLE_FOLD_INPUT_COLUMNS}, {CANDLE_Q_EXTRA_INPUT_COLUMNS} FROM pulse.trades WHERE mint = ? AND is_wash_dust = 0 AND block_time >= fromUnixTimestamp(?) AND {to_pred} AND quote_mint = ?{pool_pred} AND {leg} LIMIT 1 BY signature, event_index)` where `{to_pred}` = `block_time <  fromUnixTimestamp(?)` (1s grain) or `toStartOfMinute(block_time) <  fromUnixTimestamp(?)` (1m grain), `{pool_pred}` = ` AND ohlc_side_pool = 0 ` or ` AND pool = ?{venue_clause}`, `{leg}` = `CANDLE_Q_LEG_FILTER_SQL`; folded by `candle_quote_fold_select_sql_with` then rolled up by `quote_bars_rollup_sql` (same outer text as chart_1s.3).

#### chart_from_trades.4 window quote-mint resolution
- Source: `build_window_quote_mint_sql_scoped` candles.rs:872-893; call `fetch_window_quote_mint` 914-938 (binds mint, from, to, pool?). Tagged chart_from_trades by default (SQL contains none of the rung table names).
- SQL: `format!("SELECT quote_mint FROM pulse.trades WHERE mint = ? AND block_time >= fromUnixTimestamp(?) AND block_time <  fromUnixTimestamp(?) AND quote_mint != '' AND quote_trust != '{stable}' AND quote_usd > 0 AND sol_usd > 0{pool_pred} ORDER BY block_time DESC LIMIT 1 {mem_guard}")` (`{stable}` = `writer::STABLE_QUOTE_TRUST`). Runs only when the card does not already carry a `stock`/`other` quote mint (http_server.rs:2102-2111). Raw-scan permit applies.

### chart_trades_exist
- Lane: interactive. Feature: the MV-empty arbitration probe behind an empty chart read ("does the raw trade store hold any trade in this window the rung missed?"). Production (7 d): `pulse.trades`, 29,140 calls/day, 228.3 GB/day, 147,758 rows read/call, 0 result rows/call, p95 max 328 ms, avg 33 ms, 168 bad hours: almost every probe returns nothing (the empty window is final), at ~8 MB per probe.
- Trigger: `probe_trades_exist` candles.rs:4341-4359 from `fetch_candles_single_route` (3195/3207) after an empty MV read. Not run: when the probe's negative cache remembers `false` (10 s, window reads only, and not for a mint this process wrote a row for, `memory_tail::holds`), when `qt_on_empty` is set, when the window has no bounded raw part, or for mini charts. Shape set via `chart_query` at 4347 (comment carries `caller`/`warm`).
- SQL (`build_trades_exist_sql` candles.rs:1965-1976; binds mint, raw_from, to):
```
SELECT 1 \
 FROM pulse.trades \
 WHERE mint = ? AND is_wash_dust = 0 AND ohlc_side_pool = 0 \
   AND block_time >= fromUnixTimestamp(?) \
   AND block_time <  fromUnixTimestamp(?) \
 LIMIT 1 \
 {mem_guard}
```
  with `{mem_guard}` = `candle_query_guard()`.
- Reads `pulse.trades`: mint eq, is_wash_dust, ohlc_side_pool, block_time range. LIMIT 1. Result 0 or 1 row.

### chart_carry_close
- Lane: interactive. Feature: count-mode chart paging when a page holds only traded-but-unpriced buckets (migration 0122): look up the last eligible close below them so the bars carry at it. No row in top_shapes_7d.tsv (rare).
- Trigger: `fetch_carry_close` candles.rs:1183 called from `candles/page.rs:285` inside `fetch_candle_page` (count-mode `serve_candle_page` http_server.rs:2601). Shape at candles.rs:1194.
- SQL (`build_carry_close_sql(rung)` candles.rs:1154-1177; `{table}` = `pulse.candles_1s` or `pulse.candles_1m` by `pick_candle_rung`; binds mint, mint, from, to as u32):
```
SELECT argMaxMerge(close) AS carry_close \
 FROM {table} \
 WHERE mint = ? \
   AND high > 0 \
   AND ts IN ( \
      SELECT ts FROM {table} \
      WHERE mint = ? \
        AND ts >= fromUnixTimestamp(?) \
        AND ts <  fromUnixTimestamp(?) \
        AND high > 0 \
      ORDER BY ts DESC \
      LIMIT 1 \
   ) \
 GROUP BY ts \
 {mem_guard}
```
- Reads one rung (mint eq, ts via an IN-subquery, high > 0). One row or none. Note: tagged chart_carry_close even though it reads `candles_1s`/`candles_1m` (the explicit id overrides the table-based choice).

### chart_day_bounds
- Lane: interactive. Feature: day pruning of the long 1m-rung chart read (TRE-7113; `TERMINAL_CANDLE_DAY_PRUNE` default on). No row in top_shapes_7d.tsv.
- Trigger: `day_prune::prune` day_prune.rs:316, called at candles.rs:3097-3106 only when the route's rung is the 1m rung and `mv_read`. Cheap exits first: window inside the live days (today and yesterday UTC, `LIVE_DAYS`), window > 400 days, no prunable day. Needs `candle_day_high::complete(client)` (completion record, candle_day_high.rs:245; its own statement, shape not traced). A singleflight (`prune_shared`, 1 s TTL cache, 4,096 keys, day_prune.rs:355-364) lets identical concurrent reads share one plan.
- SQL (`days_sql` day_prune.rs:251-263; binds mint, from, live_start as u32; `{table}` = `crate::candle_day_high::TABLE` = `pulse.candles_1m_day_high`, `{guard}` = `candle_query_guard()`):
```
SELECT DISTINCT toInt64(toUnixTimestamp(toDateTime(day, 'UTC'))) AS d \
 FROM {table} \
 WHERE mint = ? \
   AND day >= toDate(fromUnixTimestamp(?), 'UTC') \
   AND day <  toDate(fromUnixTimestamp(?), 'UTC') \
 ORDER BY d ASC \
 {guard}
```
- Reads `pulse.candles_1m_day_high` (mint, day) point range. Result: <= ~400 day rows. The result is an application-side join: the days become `ts` ranges appended to the chart_1m.1 statement.

### chart_newest_bucket
- Registered (ch_shapes.rs:491-493: "newest priced bucket of a mint before a window (the quote chart's jump past an empty narrowed raw read, TRE-7179)"). No call site in code at this commit (grep `chart_newest_bucket` / `CHART_NEWEST_BUCKET` finds only the registry).

### terminal_marks
- Lane: interactive. Feature: chart bubbles ("marks"): per time bucket and kind (dev, sniper, bundler, KOL, pro, platform, outlier trade lanes; migration, dex_paid, fee_claim, boost, cashback event lanes; wallet lane for a user's wallets). Production (7 d): `pulse.trades_marks`, 62,796 calls/day, 175.7 GB/day, 11,284 rows read/call, 8.6 result rows/call, p95 max 5,047 ms, avg 21 ms, 1,014 bad hours (highest bad-hour count in the slice).
- Trigger: HTTP `GET /terminal/{mint}/marks` (`handle_marks` http_server.rs:3718) and `POST /terminal/{mint}/marks/wallets` (3950) -> `serve_marks` (marks.rs:2891) / `serve_wallet_marks_until` (3760). Shape set in `marks_query` marks.rs:2682-2687 (also adds `readonly=2` so the in-SQL guard survives the POST path past 8,192 bytes).
- Protections: cache per (mint, kind, window, outlier, settled) with TTL 60 s past / 10 s live / 5 s unsettled (marks.rs:153-158); flight lock per `(mint, bucket_secs, from, to)` (3044); scan permit `MARKS_SCAN_CONCURRENCY` default 2, clamp 1..4, 2.5 s wait then shed (292, 203); guard `marks_query_guard` (marks.rs:1020): interactive settings + `max_rows_to_read = 20000000, max_bytes_to_read = 1073741824, read_overflow_mode = 'throw', max_result_rows = {n}, result_overflow_mode = 'throw'`, `max_execution_time` default 5 s (`TERMINAL_MARKS_MAX_SECS`); window <= 672 h (`MARKS_MAX_WINDOW_SECS`). Trade-lane kinds run as ONE statement; each event kind is its own statement, in parallel (marks.rs:3130-3177).
- Source choice: `fetch_trade_marks` (marks.rs:3306): slim copy `pulse.trades_marks` when `marks_slim_read()` and `slim_covered_from` covers the window, else `pulse.trades`; a slim error falls back to `pulse.trades`.

#### terminal_marks.1 trade-lane marks, global (merged counts + top K)
- Source: `build_marks_merged_sql_from` marks.rs:1335 -> `marks_inner_sql_from` 1163-1203 + `merged_sql_over` 1472-1485; call `read_trade_marks_rows` 3343-3373 (`marks_trades_query` binds the registry creator first when the `dev` arm carries it, then mint, from, to).
- SQL: outer (`merged_sql_over`):
```
SELECT bucket_ts, kind, toUInt32(count()) AS n, toUInt32(countIf(side_is_buy = 1)) AS n_buy, \
        groupArraySorted({top_k})(tuple(-sol_amount, -ts, sig, side_is_buy, trader, \
            execution_provider, execution_route_program, execution_liquidity_dex, \
            execution_attribution_status, execution_evidence_version, execution_evidence_kind, \
            execution_attribution_reason, sol_usd)) AS top \
 FROM ({inner}) \
 GROUP BY bucket_ts, kind \
 ORDER BY bucket_ts DESC, kind \
 LIMIT {max_result_rows} \
 {guard}
```
  inner (`marks_inner_sql_from`; `{table}` = `pulse.trades` or `pulse.trades_marks`; `{sol_usd}` = `source.sol_usd_item()` (marks.rs:404: the column `sol_usd` for `pulse.trades` and the slim copy; the literal `toFloat64(0) AS sol_usd` for the slim copy before migration 0181 fully landed); `{kinds_expr}` = `arrayConcat(<arms>)` or `emptyArrayString()`; each arm `if({cond}, ['{name}'], emptyArrayString())` with `{cond}` = `(trader = creator OR trader = ?)` / `trader = creator` (dev), `trader IN ('..',..)` (sniper, bundler, kol, pro), `platform_mark_sql()` = `execution_attribution_status = '<PLATFORM_MARK_STATUS>' AND execution_provider IN ('..')`, or `sol_amount_lamports >= {outlier_lamports}` (outlier)):
```
SELECT \
    intDiv(toInt64(toUnixTimestamp(toDateTime(block_time))), {bucket_secs}) * {bucket_secs} AS bucket_ts, \
    toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, \
    toUInt8(side = 'buy') AS side_is_buy, \
    trader, \
    sol_amount_lamports / 1e9 AS sol_amount, \
    signature AS sig, \
    execution_provider, \
    execution_route_program, \
    execution_liquidity_dex, \
    execution_attribution_status, \
    execution_evidence_version, \
    execution_evidence_kind, \
    execution_attribution_reason, \
    sol_usd, \
    arrayJoin({kinds_expr}) AS kind \
 FROM ( \
    SELECT block_time, side, trader, sol_amount_lamports, signature, creator, event_index, \
           execution_provider, execution_route_program, execution_liquidity_dex, \
           execution_attribution_status, execution_evidence_version, execution_evidence_kind, \
           execution_attribution_reason, {sol_usd} \
    FROM {table} \
    WHERE mint = ? AND ohlc_side_pool = 0 \
      AND block_time >= fromUnixTimestamp(?) \
      AND block_time <  fromUnixTimestamp(?) \
      AND side IN ('buy', 'sell') \
    LIMIT 1 BY signature, event_index \
 )
```
- Reads `pulse.trades_marks` (mint, block_time range: sort-key prefix) or `pulse.trades`. Cohort wallet lists (snipers, bundlers, KOL, pro) are INLINED from RAM (registry) into `trader IN (...)`: an application-side join of in-memory sets into SQL.
- Result: one row per (bucket, kind), newest first, at most `min(grid x kinds + 16, 100,000)` (`MARKS_MAX_RESULT_ROWS` marks.rs:142; top K = 3, `MARKS_TOP_K` 106).

#### terminal_marks.2 wallet-lane marks (user's wallets)
- Source: `build_wallet_marks_merged_sql` marks.rs:3624 -> `merged_sql_over(&marks_inner_sql_from(bucket_secs, &wallet_arm(wallets), source), ...)`; `wallet_arm` (3586) = `if(trader IN ('..',..), ['wallet'], emptyArrayString())`. Call `fetch_wallet_marks_from` 3786-3818 (binds mint, from, to). Same SQL as terminal_marks.1 with the wallet arm; slim copy first, `pulse.trades` fallback (3877-3886). Wallet list from the POST body (validated base58, max `marks_wallets_max()`).

#### terminal_marks.3 slim-copy coverage
- `slim_coverage_sql` marks.rs:1378-1390, run at 1441 (cache 60 s, failures included):
```
SELECT toInt64(toUnixTimestamp(min(covered_from))) AS c, \
        toInt64(toUnixTimestamp(min(written_at))) AS w, \
        toInt64(ifNull((SELECT toInt64(intDiv(max(ver), 1000)) \
          FROM pulse.mint_daily_repair_pending WHERE mint = '{marker}'), 0)) AS u, \
        toUInt64(count()) AS n \
 FROM pulse.trades_marks_coverage WHERE {switch_guard} {guard}
```
  `{marker}` = `fold_proof::UNPROVEN_MARKER_MINT`, `{switch_guard}` = `trades_marks_relayout::coverage_guard_sql()`, `{guard}` = `marks_query_guard(1)`. Reads `pulse.trades_marks_coverage` and `pulse.mint_daily_repair_pending` (scalar subquery). A read-before-decide: the result decides which table the marks statement reads.

#### terminal_marks.4 event lanes (one statement per kind, bind mint unless stated)
- migration (`build_migration_sql` marks.rs:2362): `SELECT toInt64(toUnixTimestamp(min(block_time))) AS grad_ts, argMin(target_dex, block_time) AS target_dex FROM pulse.graduations WHERE mint = ? {guard}`; guard `marks_query_guard(4)`; call 2745-2752.
- dex_paid (`build_dex_paid_sql(limit)` 2392): `SELECT toInt64(toUnixTimestamp(payment_at)) AS payment_at, toInt64(toUnixTimestamp(observed_at)) AS observed_at, order_type FROM ( SELECT payment_at, observed_at, order_type FROM pulse.dex_orders WHERE mint = ? AND status = 'approved' ORDER BY payment_at DESC, observed_at DESC, order_type DESC LIMIT {limit} ) ORDER BY payment_at ASC, observed_at ASC, order_type ASC {guard}`; limit 64; call 2771-2776.
- fee_claim (`build_fee_claims_sql(limit)` 2442): `SELECT toInt64(toUnixTimestamp(block_time)) AS ts, venue, quote_mint, quote_amount_raw, base_amount_raw FROM ( SELECT block_time, venue, quote_mint, quote_amount_raw, base_amount_raw, signature, event_index FROM pulse.fee_claims WHERE claimer = ? AND (mint = '' OR mint = ?) ORDER BY block_time DESC, signature DESC, event_index DESC LIMIT 1 BY signature, event_index LIMIT {limit} ) ORDER BY ts ASC, signature ASC, event_index ASC {guard}`; binds creator, mint; limit 64; call 2615-2623. The creator comes from the card, the trader book, or (last resort, 3622-3631) the next statement.
- boost (`build_token_boosts_sql(limit)` 2478): `SELECT toInt64(toUnixTimestamp(payment_at)) AS ts, amount FROM ( SELECT payment_at, amount, boost_id FROM pulse.token_boosts WHERE mint = ? ORDER BY payment_at DESC, boost_id DESC LIMIT 1 BY boost_id LIMIT {limit} ) ORDER BY ts ASC, boost_id ASC {guard}`; limit 64; call 2506-2512.
- cashback (`build_cashback_sql` 2699): `SELECT toInt64(toUnixTimestamp(min(block_time))) AS create_ts, max(cashback_enabled) AS cashback_on FROM pulse.creates WHERE mint = ? {guard}`; call 2734-2740.
- creates creator (`build_creates_creator_sql` 2571): `SELECT argMin(creator, block_time) AS birth_creator FROM pulse.creates WHERE mint = ? {guard}`; call 2589-2596 from http_server.rs:3627, only for `fee_claim` when every cheaper creator source is empty, under a scan permit.
- All event statements are point reads on the leading key column (graduations/creates/token_boosts/dex_orders by mint; fee_claims by claimer) with 4..64-row result caps.

### terminal_pools
- Lane: interactive (every client built in pools.rs is `.shape(shape::TERMINAL_POOLS, Lane::Interactive)`: lines 1801, 1891, 2823, 3078, 3224, 3344, 3483). Feature: pool selector on the token page (pool list, per-pool 24 h volume, pool header price/TVL/fee, `?pool=` validation on trades and candles), and the mint-existence probe behind a 404. Production (7 d): `pulse.pools`, 1,179 calls/day, 1,832.2 GB/day, 9,299,711 rows read/call, 6.7 result rows/call, p95 max 6,114 ms, avg 804 ms, 685 bad hours. 1.55 GB per call cannot be the `pulse.pools` reads (the whole table is 437 MB); it matches the 24 h activity scan over `pulse.trades` (pools.rs:2395), so the `main_table = pulse.pools` label is probably the table the activity statement lists last; INFERRED, not proven.
- Statements, in order of cost:

#### terminal_pools.1 24 h pool activity book (volume and txns per pool)
- Source: `build_pool_activity_sql` pools.rs:2366-2427; call `fetch_mint_activity` 2815-2844 (binds mint x3). Callers: `pool_volume_scoped_cached` (3447, from `handle_token_pools` http_server.rs:8456), `build_pool_snapshot` (pools.rs:3134-3140, from `handle_snapshot` http_server.rs:10598), the in-process refresh task `warm_activity_book` (2718-2750).
- SQL (format! 2395-2426; `{curve_cases}` = `newest_venue IN ('<venues>'), '<family key>'` per curve family; `{liquid}` = the `LIQUID_QUOTE_MINTS` list; `ACTIVITY_SOURCE_COLUMNS` = `slot, signature, event_index, pool, venue, sol_amount_lamports, ingest_time`; `VOLUME_WINDOW_HOURS` = 24; `MAX_ACTIVITY_POOLS` = 1,000; guard `mem_guard_with_deadline(VOLUME_MAX_SECS = 5)`):
```
SELECT activity_pool, sum(sol_lamports) AS sol_lamports, uniqExact(signature) AS txns FROM ( \
    SELECT signature, sol_lamports, \
        multiIf(newest_pool != '', newest_pool, {curve_cases}, '') AS activity_pool FROM ( \
        SELECT \
            signature, \
            argMax(pool, ingest_time) AS newest_pool, \
            argMax(venue, ingest_time) AS newest_venue, \
            argMax(sol_amount_lamports, ingest_time) AS sol_lamports, \
            max(own) AS own_mint \
        FROM ( \
            SELECT {ACTIVITY_SOURCE_COLUMNS}, 1 AS own FROM pulse.trades \
            WHERE mint = ? \
              AND block_time > now() - INTERVAL {VOLUME_WINDOW_HOURS} HOUR \
            UNION ALL \
            SELECT {ACTIVITY_SOURCE_COLUMNS}, 0 AS own FROM pulse.trades \
            WHERE mint IN ( \
                SELECT quote_mint FROM pulse.pools \
                WHERE mint = ? AND pool != '' AND quote_mint NOT IN ({liquid})) \
              AND block_time > now() - INTERVAL {VOLUME_WINDOW_HOURS} HOUR \
        ) \
        GROUP BY slot, signature, event_index \
    ) \
    WHERE own_mint = 1 \
       OR newest_pool IN (SELECT pool FROM pulse.pools WHERE mint = ? AND pool != '') \
) WHERE activity_pool != '' \
GROUP BY activity_pool \
LIMIT {MAX_ACTIVITY_POOLS + 1} \
{guard}
```
- Reads `pulse.trades` twice (own mint, and the quote mints of this mint's token/token pools) plus `pulse.pools` in two subqueries (an IN subquery on the same table, mint eq). SQL JOIN-like constructs: `UNION ALL`, two `IN (SELECT ...)` subqueries. Dedup by `GROUP BY slot, signature, event_index` with `argMax(.., ingest_time)`. Window 24 h, no FINAL. Result: <= 1,001 rows (one per pool).
- Frequency by design: once per mint per 300 s (`ACTIVITY_BOOK_MAX_AGE`, cache TTL 300 s, 65,536-weight cache, pools.rs:2566-2575); a book older than 60 s (`VOLUME_CACHE_TTL`) is refreshed in a detached task, one refresh per mint (`claim_refresh`); at most 4 reads in flight (`ACTIVITY_READS_IN_FLIGHT`, 1 s permit wait, 2582-2587); a cold read joins a single cold claim (`join_cold_read`). The header read does not block on the activity read (`join_header_reads` 2792).

#### terminal_pools.2 pool list for one mint
- Source: `build_pools_sql_pinned` pools.rs:200-300 (format! 277-299), call `fetch_pool_rows` 3473-3497 (bind mint), from `handle_token_pools` http_server.rs:8386. `{mem_guard}` = `ch_mem_guard_interactive()`, `MAX_ROWS_READ` = LIMIT.
```
SELECT venue, pool, newest_quote_mint, newest_ver, newest_retired, newest_sol_reserve, \
        newest_pool_kind, newest_base_vault, newest_quote_vault \
 FROM ( \
    SELECT \
        venue, \
        pool, \
        argMax(quote_mint, ver) AS newest_quote_mint, \
        argMax(retired, ver) AS newest_retired, \
        argMax(sol_reserve_lamports, ver) AS newest_sol_reserve, \
        argMax(pool_kind, ver) AS newest_pool_kind, \
        argMaxIf(base_vault, ver, base_vault != '') AS newest_base_vault, \
        argMaxIf(quote_vault, ver, quote_vault != '') AS newest_quote_vault, \
        max(ver) AS newest_ver \
    FROM pulse.pools \
    WHERE mint = ? \
    GROUP BY venue, pool \
) \
ORDER BY {pool_first}{liquid_first}{venue_first}newest_retired ASC, \
         newest_ver DESC, pool \
LIMIT {MAX_ROWS_READ} \
{mem_guard}
```
  `{pool_first}` = `pool = '<addr>' DESC, ` per pinned address, `{liquid_first}` = `newest_quote_mint IN (<liquid quote mints>) DESC, `, `{venue_first}` = `venue = '<v>' DESC, ` per card pricing venue (all sanitised, pools.rs:229-276). Reads `pulse.pools` (mint eq; primary key prefix). argMax over `ver` replaces FINAL.

#### terminal_pools.3 one pool row (pool header)
- Source: `build_pool_row_sql` pools.rs:3046-3070; call `fetch_pool_row` 3073-3089 from `handle_snapshot` http_server.rs:10562 (only with `?pool=`). Binds mint, pool. SQL: the same inner SELECT as terminal_pools.2 with `WHERE mint = ? AND pool = ?`, outer `ORDER BY newest_ver DESC LIMIT 1 {mem_guard}`, guard `mem_guard_with_deadline(POOL_SNAPSHOT_MAX_SECS = 5)`.

#### terminal_pools.4 pool membership probe
- Source: `build_pool_membership_sql` pools.rs:3371-3379; call `resolve_pool_membership` 3339-3365 (binds pool, pool, pool, mint) from `handle_candles_tagged` (http_server.rs:1731) and `handle_terminal_trades` (4610) for every request that carries `?pool=`.
- SQL: `format!("SELECT count() AS mint_pools, countIf(pool = ?) AS this_pool, toString(argMaxIf(pool_kind, ver, pool = ?)) AS this_kind, toString(argMaxIf(venue, ver, pool = ?)) AS this_venue FROM pulse.pools WHERE mint = ? {}", mem_guard_with_deadline(MEMBERSHIP_MAX_SECS = 3))`. Reads `pulse.pools` (mint eq). One row. Decides how the next read (candles, tape) is scoped (read-before-read): `PoolScope::Address` (an AMM pool address) or `Curve(family)` (empty pool plus venue IN), or drops the pool filter.

#### terminal_pools.5 last fill of a pool (pool header price)
- Source: `build_pool_last_fill_sql_scoped_within` pools.rs:2268-2290; call `last_pool_fill` 3215-3255 via `tiered_last_fill` (3266): three windows tried newest first, `INTERVAL 10 MINUTE`, `INTERVAL 6 HOUR`, `INTERVAL 30 DAY` (`LAST_FILL_WINDOWS` 2255, `POOL_SNAPSHOT_LOOKBACK_DAYS` 2188) under one 5 s budget; stops at the first non-empty window. Binds mint, `scope.bound_pool(pool)`.
```
SELECT \
    argMax({price_sol}, ingest_time) AS price_sol, \
    argMax(toInt64(toUnixTimestamp(toDateTime(block_time))), ingest_time) AS ts \
 FROM pulse.trades \
 WHERE mint = ? \
   AND pool = ?{venues} \
   AND block_time > now() - {interval} \
 GROUP BY slot, signature, event_index \
 ORDER BY ts DESC, slot DESC, event_index DESC \
 LIMIT 1 \
 {guard}
```
  `{price_sol}` = `TRADE_PRICE_SOL_SQL`, `{venues}` = `scope.venue_clause()` (` AND venue IN (..) ` for a curve), guard `mem_guard_with_deadline(deadline_secs)`. Reads `pulse.trades` (mint, pool eq, block_time range). One row.

#### terminal_pools.6 mint-existence ladder (404 vs unknown)
- Source: `existence_ladder_sql` pools.rs:1867-1882; runner `probe_mint_uncached` 1886-2044; entry `mint_seen_by_clickhouse` 1647 from `handle_token_pools` http_server.rs:8411, only when the mint has no card and no pool rows. Four statements tried in order until one hits (each bound `mint`):
  1. `SELECT mint FROM pulse.creates WHERE mint = ? LIMIT 1 {ch_mem_guard_interactive()}` (`build_creates_probe_sql` 2047)
  2. `SELECT mint FROM pulse.pools WHERE mint = ? LIMIT 1 {ch_mem_guard_interactive()}` (2055)
  3. `SELECT mint FROM pulse.mint_daily WHERE mint = ? LIMIT 1 {ch_mem_guard_interactive()}` (2098, only when `mint_daily_read_enabled()`)
  4. `SELECT mint FROM pulse.trades WHERE mint = ? AND block_time > now() - INTERVAL 90 DAY LIMIT 1 {mem_guard_with_deadline(3)}` (`build_trades_probe_sql` 2110; measured in the code at 658 MiB / 13.0 M rows per miss, pools.rs:1655)
- Protections: verdict cache 60 s TTL / 16,384 entries with single-flight (1676-1678); trades-scan rung limited to 2 in flight and 30 per 60 s (1726-1742, shed -> "cannot say").
- Statements 1-3 carry the client-level tag (`terminal_pools`, 1890-1895); statement 4 sets it explicitly (1801).

### terminal_holder_flows
- Lane: interactive. Feature: transfer-flow columns of the Holders and Top Traders panels (received / sent / burned, first receipt, main sender, exit state, acquired via, "unexplained tokens"). Production (7 d): `pulse.transfers`, 2,149 calls/day, 57.2 GB/day, 116,014 rows read/call, 80.1 result rows/call, p95 max 6,696 ms, avg 69 ms, 314 bad hours.
- Trigger: `fetch_holder_flows` holder_flows.rs:1033 from `handle_holders` (http_server.rs:9017) and `handle_top_traders` (9375); also `holder_flows_live::read_seed` (holder_flows_live.rs:1613) when `HOLDER_FLOWS_LIVE=on`, which calls `holder_flows::read_seed` (944) with a `max_slot` bound. Shape set at holder_flows.rs:951 (client) and 961 (query).
- Protections: per-mint cache 20 s (`FLOWS_CACHE_TTL`, holder_flows.rs:120) holding wallet-level results, merge-on-demand for wallets not yet read (`wallets_to_read` 808); per-mint single-flight lock (1054-1058); failure cooldown (836-880); guard = URL options `holder_flows_guard` (373-378): interactive lane, `HOLDER_FLOWS_MAX_SECS` = 5 s. The live fold (when enabled) answers first without ClickHouse.
- Application-side join: the `IN` list is the page's wallets from the already-ranked rows (`page_wallets` 881: sorted, deduped, `is_safe_wallet`).

#### terminal_holder_flows.1 per-page flows (read 1)
- Source: `build_holder_flows_sql(in_list, max_slot)` holder_flows.rs:237-262 (format! 240-261; `{per_group}` = `LEG_CAP + 1` = 257 with `LEG_CAP` = 256 (holder_flows.rs:135); `{slot_bound}` = ` AND slot <= {s}` or empty); call 957-965; bind mint.
```
SELECT \
    tupleElement(leg, 1) AS owner, \
    tupleElement(leg, 2) AS side, \
    toString(kind) AS flow_kind, \
    tupleElement(leg, 3) AS counterparty, \
    sum(amount_raw) AS amt, \
    count() AS legs, \
    toInt64(toUnixTimestamp(toDateTime(min(block_time)))) AS first_ts, \
    argMax(slot, amount_raw) AS top_slot, \
    max(amount_raw) AS top_amt \
 FROM ( \
    SELECT slot, block_time, from_owner, to_owner, amount_raw, kind \
    FROM pulse.transfers \
    WHERE mint = ? AND (to_owner IN ({in_list}) OR from_owner IN ({in_list})){slot_bound} \
    LIMIT 1 BY signature, event_index \
 ) \
 ARRAY JOIN [(to_owner, 'in', from_owner), (from_owner, 'out', to_owner)] AS leg \
 WHERE tupleElement(leg, 1) IN ({in_list}) \
 GROUP BY owner, side, flow_kind, counterparty \
 LIMIT {per_group} BY owner, side, flow_kind
```
- Reads `pulse.transfers` (mint eq via `(mint, slot)` primary key; `to_owner`/`from_owner` IN a list of up to 200 wallets, filtered after the mint range is read). The owner filter sits in the inner WHERE, before `LIMIT 1 BY signature, event_index`, so the dedup only remembers the page wallets' rows (comment holder_flows.rs:220-222). `ARRAY JOIN` (a SQL join-like construct) unrolls each transfer into an inbound and an outbound leg. No guard SETTINGS in the SQL text (URL options). Result: <= 257 rows per (owner, side, kind).

#### terminal_holder_flows.2 (see terminal_holder_fanout.1 for the second statement of the same read)

### terminal_holder_fanout
- Lane: interactive. Feature: "did this wallet's main sender fan out to many recipients around the same slot" (airdrop / distributor detection), the `sender_fanout` flag on Holders / Top Traders rows. No row in top_shapes_7d.tsv.
- Trigger: `read_seed` holder_flows.rs:973-1003, only for wallets whose read-1 fold names a main sender with a receipt slot (`fanout_target` 923: `received_count > 0 && top_sender_slot > 0 && is_safe_wallet(top_sender)`). Shape set at 986. Runs immediately after terminal_holder_flows.1 in the same function; its failure only leaves `sender_fanout` null.
- Application-side join: the senders and slot ranges are produced by the Rust fold of read 1's rows (`fold_legs`, `fanout_ranges`), capped at 128 ranges (`FANOUT_MAX_RANGES` 128).

#### terminal_holder_fanout.1 sender fan-out buckets
- Source: `build_fanout_sql(senders, ranges)` holder_flows.rs:356-369; call 979-989; bind mint. `FANOUT_SLOT_BUCKET` = 300, `FANOUT_KEEP` = 16.
```
SELECT from_owner AS sender, intDiv(slot, {FANOUT_SLOT_BUCKET}) AS bucket, \
        groupUniqArray({FANOUT_KEEP})(to_owner) AS recipients \
 FROM pulse.transfers \
 WHERE mint = ? AND kind = 'transfer' AND from_owner IN ({senders}) AND ({slots}) \
 GROUP BY sender, bucket
```
  `{slots}` = `slot BETWEEN {lo} AND {hi}` joined by ` OR `. Reads `pulse.transfers` (mint eq, slot range via the (mint, slot) primary key, from_owner IN). No dedup needed (groupUniqArray).

### terminal_completeness
- Lane: interactive. Feature: "does ClickHouse hold this token's full birth-to-now trade history" (`complete` / `partial` / `absent` status badge, history banner, `/open` status block). Production (7 d): `pulse.coverage`, 14,786 calls/day, 38.3 GB/day, 41,175 rows read/call, 0.6 result rows/call, p95 max 204 ms, avg 7 ms, 168 bad hours.
- Trigger: `history_completeness` completeness.rs:154 -> `fetch_coverage` 124-150 from `build_status` (http_server.rs:7277; used by `GET /terminal/{mint}/status` 6495 and `GET /terminal/{mint}/open` 7127) and from the WS status-push lane (`resync.rs:1650`). No cache; per call a fresh point read.
- SQL (`build_coverage_sql` completeness.rs:111-118; bind mint; `{mem_guard}` = `ch_mem_guard_interactive()`):
```
SELECT birth_slot, have_from, have_to, reached_birth \
 FROM pulse.coverage WHERE mint = ? \
 ORDER BY updated_at DESC LIMIT 1 {mem_guard}
```
- Reads `pulse.coverage` (mint eq, primary key). `ORDER BY updated_at DESC LIMIT 1` replaces FINAL (module doc 94-110 states FINAL was measured 32-45 ms vs 9-10 ms). One row or none. Shape set on both the client (133) and the query (137).
- Read-before-write: the answer decides nothing in ClickHouse, but a `partial`/`absent` verdict makes the caller mark the mint viewed so the backfill walks it (completeness.rs:12-15, `interest::global().mark` in the handlers).

### terminal_first_candle
- Lane: interactive. Feature: the chart's "First Candle" jump (scroll to the token's earliest candle second). No row in top_shapes_7d.tsv.
- Trigger: `GET /terminal/{mint}/first-candle` (`handle_first_candle` http_server.rs:6578; read at 6610), on demand, no cache.
- SQL (`build_first_candle_sql` first_candle.rs:81-87; bind mint; guard `ch_mem_guard_interactive()`): `format!("SELECT toUnixTimestamp(min(first_ts)) AS first_ts_unix FROM pulse.mint_price_summary WHERE mint = ? {mem_guard}")`; call `fetch_first_candle` first_candle.rs:107-118 (`fetch_one`). Reads `pulse.mint_price_summary` (mint eq, `min(first_ts)`). One row (0 means none).

### terminal_first_fill
- Lane: interactive. Feature: the chart's first-bar open (the mint's first eligible fill, with its oldest candle second as the "lifetime" proof) so the genesis bar opens at the first fill, not the launch price. No row in top_shapes_7d.tsv.
- Trigger: `first_fill_open::ensure(client, registry, mint)` first_fill_open.rs:277 from `handle_candles_tagged` (http_server.rs:1870, 2404, 2619, 2648), `handle_terminal_open` (7123) and the USD window path; only for a mint the registry holds (285). Caches the verdict per mint forever for a genesis hit or a not-genesis verdict (`put(.., None)`), and 10 s (`NO_VALUE_RETRY`) / 15 s (`FAILED_RETRY`) for no-row and failure; 800 ms lookup timeout (`LOOKUP_TIMEOUT` 93); at most 200,000 entries (103). So per mint the read runs once per process lifetime in the normal case.
- SQL (`build_first_fill_sql` first_fill_open.rs:137-146; binds mint, mint; guard `ch_mem_guard_interactive()`):
```
SELECT tupleElement(argMinMerge(first_fill), 1) AS price_sol, \
 tupleElement(argMinMerge(first_fill), 2) AS ts_unix, \
 (SELECT toUnixTimestamp(min(first_ts)) FROM pulse.mint_price_summary \
 WHERE mint = ?) AS first_candle_unix \
 FROM pulse.mint_first_fill WHERE mint = ? {mem_guard}
```
- Reads `pulse.mint_first_fill` (mint eq; argMinMerge) and a scalar subquery on `pulse.mint_price_summary` (mint eq). One row. Call `fetch_first_fill` 168-177.

### terminal_token_anchor
- Lane: interactive. Feature: "where is this token's history" anchor for tokens older than the 1s ring and the summary tables (first and last priced 1m bar, last close, first and last trading day, trade-day count); used by `/first-candle` and `/open` for tokens not in the registry. No row in top_shapes_7d.tsv.
- Trigger: `read_token_anchor` http_server.rs:6551 from `handle_first_candle` (6611) and `handle_terminal_open` (7148, only when the mint is not in the registry); gated by `TERMINAL_TOKEN_ANCHOR` (default on, token_anchor.rs:62-76). No cache.
- SQL (`build_token_anchor_sql` token_anchor.rs:143-164; four mint binds, `ANCHOR_MINT_BINDS` 168; guard `ch_mem_guard_interactive()`):
```
SELECT \
   toUInt32(ifNull((SELECT toUnixTimestamp(ts) FROM pulse.candles_1m \
     WHERE mint = ? AND high > 0 ORDER BY ts ASC LIMIT 1), 0)) AS first_bar_unix, \
   toUInt32(ifNull((SELECT toUnixTimestamp(ts) FROM pulse.candles_1m \
     WHERE mint = ? AND high > 0 ORDER BY ts DESC LIMIT 1), 0)) AS last_bar_unix, \
   toFloat64(lc.1) AS last_close_sol, \
   toUInt32(lc.2) AS last_close_unix, \
   toUInt32(md.1) AS first_trade_unix, \
   toUInt32(md.2) AS first_day, \
   toUInt32(md.3) AS last_day, \
   toUInt32(md.4) AS trade_days \
 FROM (SELECT \
   (SELECT (argMaxMerge(last_close), toUnixTimestamp(max(last_ts))) \
      FROM pulse.candles_1m_last_close WHERE mint = ?) AS lc, \
   (SELECT (toUnixTimestamp(argMinMerge(first_time)), toYYYYMMDD(min(day)), \
            toYYYYMMDD(max(day)), uniqExact(day)) \
      FROM pulse.mint_daily WHERE mint = ?) AS md) \
 {mem_guard}
```
- Reads four sources in one statement via scalar subqueries (each a leading-key read): `pulse.candles_1m` twice (first and last priced bar), `pulse.candles_1m_last_close`, `pulse.mint_daily`. One row. Call `fetch_token_anchor` 220-232.

### terminal_resync
- Lane: BACKGROUND (client and query shaped `Lane::Background`, resync.rs:1978, 1997). Feature: the WS room "loss" force-refresh: when the ingest-break ledger records a judged loss of trade rows, the terminal rooms are told to refetch. Not a user request. No row in top_shapes_7d.tsv.
- Trigger: boot step `start_break_watch` (resync.rs:1956; spawned at `bin/st-indexerd.rs:28112`; opt out with `ST_WS_RESYNC_LOSS_TRIGGER=0`), a loop of its own: one poll every `ST_WS_RESYNC_BREAKS_SECS` (default 60 s, resync.rs:186, 238) with `limit` = `ST_WS_RESYNC_BREAKS_LIMIT` (default 50, clamp 1..1,000). The cursor starts at boot time (1983) and moves to the newest `detected_at` seen (`advance_cursor` 1944). The loop stops for the process lifetime if `pulse.ingest_breaks` is absent (2006-2011).
- SQL (`breaks_poll_sql` resync.rs:1874-1888; binds cursor, limit; guard `mem_guard_with_deadline_bg(BREAKS_POLL_MAX_SECS)`; `{kinds}` = the four `LOSS_BREAK_KINDS`: `'slot_missing_rows', 'deploy_discard', 'recount_delta', 'pg_pulse_parity'` pinned by the test at resync.rs:3079-3083):
```
SELECT slot_from, slot_to, toUnixTimestamp(detected_at) AS detected_at \
 FROM pulse.ingest_breaks FINAL \
 WHERE status = 'open' AND kind IN ({kinds}) \
 AND toUnixTimestamp(detected_at) > ? \
 ORDER BY detected_at ASC LIMIT ? {mem_guard}
```
- Reads `pulse.ingest_breaks` (192,413 rows; sort key (kind, slot_from, slot_to)): `FINAL`, filter status/kind/detected_at, LIMIT 50. FINAL is used here deliberately on a small ledger. Result <= 50 rows.
- Read-before-write: each returned row triggers `on_ingest_break` (publishes a force-refresh frame); a refused enqueue self-restores into a pending hull (2023-2026).

### dev_tokens
- Lane: interactive. Feature: the Dev Tokens tab (other tokens launched by this token's creator: list, total created, with `DEV_TOKENS_ENRICH` also migrated counts and an overlay of launches ClickHouse has not committed yet). Production (7 d): `pulse.creates`, 429 calls/day, 135.7 GB/day, 3,096,834 rows read/call, 47.4 result rows/call, p95 max 6,080 ms, avg 413 ms, 199 bad hours (INFERRED: the 3.1 M rows per call is the `creator = ?` read on `pulse.creates`, whose sort key is `mint` only and which holds 6.76 M rows, i.e. a scan of about half the table per call).
- Trigger: `GET /terminal/{mint}/dev-tokens` (`handle_dev_tokens` http_server.rs:8547). Plain branch (default): `dev_ratio_state::panel_answer` (RAM) gives creator and total -> `fetch_dev_tokens_for` (dev_tokens.rs:254) which runs only the birth list; with no RAM answer -> `fetch_dev_tokens` (184): creator, total, list (three statements). Enriched branch (`DEV_TOKENS_ENRICH=on`, 311): `fetch_enriched` (526) -> cached `list_cached` -> `read_list_v2` (581); falls back to `fetch_enriched_fallback` (559) when RAM has no answer.
- Protections: enriched branch only: per-creator list cache 15 s (`LIST_CACHE_TTL` 607), max 512 creators, per-creator lock, invalidation memory 60 s (614). Plain branch: none. All statements use `ch_mem_guard_interactive()`.
- Application-side join: the creator (statement 1 or RAM) is bound into statements 2-5.

#### dev_tokens.1 creator of this mint (fallback branch only)
- `build_creator_sql` dev_tokens.rs:109-112, call 199-206 (bind mint): `format!("SELECT any(creator) AS creator FROM pulse.creates WHERE mint = ? {mem_guard}")`. Reads `pulse.creates` (mint eq, primary key).

#### dev_tokens.2 count of tokens by creator (fallback branch only)
- `build_count_sql` 116-122, call 215-222 (bind creator): `SELECT toUInt64(uniqExact(mint)) AS total FROM pulse.creates WHERE creator = ? AND creator != '' {mem_guard}`. Reads `pulse.creates`: `creator` is NOT in the sort key (mint), so this scans the table.

#### dev_tokens.3 plain list of tokens by creator (fallback branch only)
- `build_list_sql` 126-145, call 233-246 (binds creator, limit):
```
SELECT mint, ts, name, symbol \
 FROM ( \
    SELECT \
        mint, \
        toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, \
        name, \
        symbol, \
        block_time \
    FROM pulse.creates \
    WHERE creator = ? AND creator != '' \
    LIMIT 1 BY mint \
 ) \
 ORDER BY block_time DESC \
 LIMIT ? \
 {mem_guard}
```
- Scans `pulse.creates` by `creator`; dedup `LIMIT 1 BY mint`; LIMIT = page (default 30, max 100).

#### dev_tokens.4 birth-rule list (plain branch)
- `build_birth_list_sql` 154-178, call `fetch_dev_tokens_for` 273-281 (binds creator x3, limit); `{pools}` = `dev_ratio_state::pool_native_sql_list()`:
```
SELECT mint, ts, nm AS name, sy AS symbol FROM ( \
    SELECT \
        mint, \
        argMin(creator, (block_time, -toUnixTimestamp64Milli(ingest_time))) AS birth, \
        argMin(name, (block_time, -toUnixTimestamp64Milli(ingest_time))) AS nm, \
        argMin(symbol, (block_time, -toUnixTimestamp64Milli(ingest_time))) AS sy, \
        min(block_time) AS born, \
        toInt64(toUnixTimestamp(toDateTime(min(block_time)))) AS ts, \
        groupUniqArrayIf(creator, venue NOT IN ({pools})) AS lp \
    FROM pulse.creates \
    WHERE mint IN (SELECT mint FROM pulse.creates WHERE creator = ? AND creator != '') \
    GROUP BY mint \
 ) \
 WHERE birth = ? AND (has(lp, birth) OR mint NOT IN ( \
    SELECT mint FROM pulse.graduations \
    WHERE mint IN (SELECT mint FROM pulse.creates WHERE creator = ?))) \
 ORDER BY born DESC \
 LIMIT ? \
 {mem_guard}
```
- Reads `pulse.creates` twice (the inner IN subquery scans by `creator`, then the outer by `mint IN`) and `pulse.graduations` (mint IN). Subqueries stand in for joins.

#### dev_tokens.5 birth-rule list v2 (enriched branch)
- `build_birth_list_v2_sql` 347-374, call `read_list_v2` 581-600 (binds creator x3, `MAX_DEV_TOKENS_LIMIT` = 100); `{candidates}` = `SELECT mint FROM pulse.creates WHERE creator = ? AND creator != '' ORDER BY block_time DESC LIMIT 1 BY mint LIMIT {LIST_CANDIDATE_MINTS}` (200). Same outer text as dev_tokens.4 with `mint IN ({candidates})` and `mint IN ({candidates})` for graduations. Reads `pulse.creates` x2 and `pulse.graduations`. The candidate subquery text appears twice (once for `mint IN`, once inside the graduations filter), each with its own `creator = ?`, plus `birth = ?`: three binds of the creator.

### holder_book_read
- Lane: interactive tag, BACKGROUND settings on the statement (see below). Feature: the Holders tab's list when the in-RAM book is not complete: the durable full-book snapshot of `pulse.holder_book` (truncation-proof gPAv2 walk). No row in top_shapes_7d.tsv.
- Trigger: `handle_holders` http_server.rs:8898-8939: when `holders_prefer_stored` (RAM book incomplete and not a holder-only shell) and `durable_book_top` (9092, `pulse.holder_state` path) gave nothing, `holder_book::read_holder_book` (holder_book.rs:1574) on a client shaped `HOLDER_BOOK_READ / Interactive` (8912-8915). The `durable_book_top` reads use the same client shape (9106-9109) but their statements are re-tagged `holder_state_owners` (see below). `listed_holders.rs:221-224` also builds a `HOLDER_BOOK_READ` client for the listed-owner read, also re-tagged. Per `/holders` request; no cache for this statement.
- SQL (`holder_book_sql` holder_book.rs:1421-1428; binds mint, mint, limit; `{mem_guard}` = `ch_mem_guard()` = BACKGROUND settings with `CH_QUERY_MAX_SECS`):
```
SELECT owner, balance FROM pulse.holder_book \
 WHERE mint = ? AND snap_ts = (SELECT max(snap_ts) FROM pulse.holder_book WHERE mint = ?) \
 ORDER BY balance DESC LIMIT ? {mem_guard}
```
- Reads `pulse.holder_book` (mint eq, snap_ts via scalar subquery on the same table; sort key (mint, snap_ts, owner); TTL 2 h). `LIMIT want` where `want = overfetch(limit)` = `min(max(2*limit, limit+32), 1024)` (holder_book.rs:987); the empty-book marker row is seen and not filtered. Up to two statements per request: a second read at `READ_OVERFETCH_CAP` = 1,024 rows when program accounts exhaust the margin (`should_widen_read`, 1669-1680). Result: up to 400 rows (first read at limit 200), 1,024 on the widened read.

### holder_state_owners
- Lane: BACKGROUND for every statement (`read_client` holder_state_reader.rs:769 default tag, and `fetch` re-tags each read by label via `guarded_query(.., shape_for(label), ChLane::Background, secs)`, 1043-1049; `shape_for` 777 maps `holder_book_meta` to `holder_book_meta_lookup` and everything else to `holder_state_owners`). Feature in this slice: the Holders tab's durable book (`pulse.holder_state`, the holder walk's ClickHouse book) and the "listed" rows (vault, curve, pool). No row in top_shapes_7d.tsv. Other callers (holder_hydrate boot, holder_reconciler sweep, search_ch) belong to other slices.
- Trigger: `handle_holders` -> `durable_book_top` (http_server.rs:9092; reached only when `holders_prefer_stored`, the RAM book not complete) -> `holder_state_reader::read_durable_top` (holder_state_reader.rs:1199-1286), under `DURABLE_BOOK_READ_BUDGET` 1.5 s (http_server.rs:9170); and `fetch_listed_balances` (listed_holders.rs:201) -> `read_owner_balances` (holder_state_reader.rs:1314) under `LISTED_READ_BUDGET` 2 s, cached 10 s per mint with single-flight and failure cooldown (listed_holders.rs:58-66, 239-310). Server deadline = remaining client budget, rounded up (`server_deadline_secs` 1021).
- Order inside `read_durable_top`: meta (holder_book_meta_lookup, other slice) -> epoch groups -> trusted? -> top owners. Each read is skipped when the previous one refuses (read-before-read): `assess_book` after meta, then again after the groups; the top-owners read happens only when the book is `Trusted`.

#### holder_state_owners.1 epoch groups
- `build_epoch_groups_sql` holder_state_reader.rs:937-945; call 1231-1236 (label `holder_state_epochs`; mint inlined via `quote_list`):
```
SELECT mint, tupleElement(w, 1) AS boot_epoch, \
    toUInt32(countIf(tupleElement(w, 2) > 0)) AS owners FROM ( \
    SELECT mint, owner, argMax(tuple(boot_epoch, balance_raw), ver) AS w \
    FROM pulse.holder_state WHERE mint IN ({in_list}) GROUP BY mint, owner \
 ) GROUP BY mint, tupleElement(w, 1)
```
- Reads the WHOLE `pulse.holder_state` book of the mint (every owner row, mint eq via sort key (mint, owner)), collapses each owner with argMax over `ver`. Result: a few rows (epoch, owner count). This is the heavy statement per Holders open for a non-RAM-complete mint.

#### holder_state_owners.2 top owners at the trusted epoch
- `build_top_owners_sql(mint, boot_epoch, limit)` holder_state_reader.rs:1154-1162; call 1261-1266 (label `holder_state_top`, `limit` = `DURABLE_OWNER_READ_CAP + 1` = 250,001):
```
SELECT owner, tupleElement(w, 2) AS balance_raw FROM ( \
    SELECT owner, argMax(tuple(boot_epoch, balance_raw), ver) AS w \
    FROM pulse.holder_state WHERE mint = '{mint}' GROUP BY owner \
 ) WHERE tupleElement(w, 1) = {boot_epoch} AND tupleElement(w, 2) > 0 \
 ORDER BY balance_raw DESC LIMIT {limit}
```
- Reads the whole book again (mint eq), ranked by balance, up to 250,001 rows; the page is cut and program accounts filtered in Rust (`filter_durable_holders`, `spawn_blocking`, http_server.rs:9127). Result: up to 250,001 rows (`owner_limit` refusal above that).

#### holder_state_owners.3 listed owners' last balances
- `build_owner_balances_sql(mint, owner_list)` holder_state_reader.rs:1300-1308; call 1327-1333 (label `holder_state_listed`):
```
SELECT owner, tupleElement(w, 2) AS balance_raw FROM ( \
    SELECT owner, argMax(tuple(boot_epoch, balance_raw), ver) AS w \
    FROM pulse.holder_state WHERE mint = '{mint}' AND owner IN ({owner_list}) \
    GROUP BY owner \
 )
```
- Reads `pulse.holder_state` on (mint, owner) (up to a handful of owners: the pump.fun Mayhem vault, the curve, the pool). One granule per owner. Result: <= 3 rows.

(The creator-balance statement `build_creator_balance_sql` (holder_state_reader.rs:953-961, label `holder_state_creator`) and the meta statements are used by the holder reconciler and boot hydrate, not by this slice's routes.)

### trades_recent_slots
- Lane: BACKGROUND (client shaped `Lane::Background`, persistence/clickhouse.rs:17865). Feature: not a user feature. Restart-gap replay at boot and at leader handover: stream every trade the previous run committed after the registry snapshot's slot, in ascending slot order, back into the `TokenRegistry` so counters, holder balances and cards are exact. No row in top_shapes_7d.tsv (rare, per deploy).
- Trigger: boot / takeover step: `st_indexer::stream_trades_between(after_slot, until, ..)` called from `replay_durable_window` (`bin/st-indexerd.rs:8192`), via `stream_trades_between` persistence/clickhouse.rs:17853. The route: a head probe (`candle_ord_headroom_probe_sql`, shape min_max_slot, other slice) then `crate::trades_recent::route_slot_window_from(..)` picks `pulse.trades` or `pulse.trades_recent` (3-day TTL, slot-first) depending on `trades_recent_read_on` and the gap, then one statement per chunk of `CATCHUP_CHUNK_SLOTS` = 5,000 slots (`catchup_chunks_until`), the last chunk open-ended; seam dedup keeps the 64 slots around each chunk boundary (`CATCHUP_SEAM_SLOTS` 64).
- SQL (`trades_after_sql(source, bounded)` persistence/clickhouse.rs:16953-16978; call 17913-17918 via `client.query(&sql).bind(lo)[.bind(hi)]`, `fetch` (streaming cursor); `{table}` = `pulse.trades` or `pulse.trades_recent`; `{upper}` = ` AND slot <= ?` for every chunk but the last; `{mem_guard}` = `ch_mem_guard()`, background):
```
SELECT \
    toUnixTimestamp64Milli(block_time) AS block_time_ms, \
    slot, signature, event_index, mint, trader, creator, \
    CAST(side AS String) AS side, CAST(ix_name AS String) AS ix_name, \
    sol_amount_lamports, token_amount_raw, token_decimals, fee_lamports, \
    creator_fee_lamports, buyback_fee_lamports, is_mayhem, \
    virtual_sol_reserves, virtual_token_reserves, \
    real_sol_reserves, real_token_reserves, \
    CAST(venue AS String) AS venue, \
    network_fee_lamports, counted_tip_lamports, router_fee_gross_lamports \
 FROM ( \
    SELECT * FROM {table} \
    WHERE slot > ?{upper} AND ohlc_side_pool = 0 \
    ORDER BY (network_fee_lamports + counted_tip_lamports \
              + router_fee_gross_lamports) DESC, \
             slot ASC, event_index ASC \
    LIMIT 1 BY signature, event_index \
 ) \
 ORDER BY slot ASC, event_index ASC \
 {mem_guard}
```
- Reads `SELECT *` from `pulse.trades` / `pulse.trades_recent`: WHERE slot (range), ohlc_side_pool = 0; ORDER BY a fee-sum tiebreak then slot; `LIMIT 1 BY signature, event_index`; then ORDER BY slot. No mint predicate: the whole firehose over the gap. Result: every trade of the gap (a gap of about 20 hours is where the 2 GB guard trips, persistence/clickhouse.rs:16940-16941; memory on the client side stays flat because the cursor streams).
- Application-side: each row is applied to the registry (`replay_gap_trade`), a read-before-write on in-process state, not on ClickHouse.

### trades_recent_mint
- Registered (ch_shapes.rs:272-274: "Recent trades for one mint (non-tape readers: cards, resync)"). No call site in code at this commit.


## Part B: Token cards, search, counters, ATH, boot seeds (S2)


Code read at commit 7541a10fc9 (all file:line refer to that commit). Paths are under `crates/st-indexer/src/` unless stated. Measurements: `architect/robinhood-schema-design/evidence/phase1/top_shapes_7d.tsv` (7-day, per day). Sort keys: `.../evidence/phase1/tables.tsv` (2026-11-23).

Shapes covered: 35 declared. 34 have call sites, 1 (`CH_BOUNDS`) has none. About 95 statements traced. Covered in full: all except the ones marked "brief" (ath_clean_pruned multi-round SQL, the CANDLE_* macro expansions, a few boot DDL probes).

### Conventions used below


Guard fragments (all in `trade_backfill.rs`). Each is a `SETTINGS` clause, or the same pairs sent as URL options when the call goes through `guarded_query` (1832):

- `{mem_guard}` = `ch_mem_guard()` (1394). Pairs from `guard_settings_lane` (1737): `max_threads = 1, max_bytes_before_external_group_by = 666666666, max_bytes_before_external_sort = 666666666, max_memory_usage = 2000000000, priority = 10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1, cancel_http_readonly_queries_on_client_close = 1, max_execution_time = 60`. Defaults: mem 2e9 (1421), deadline 60 s (1453). Lane priority pairs at 1753.
- `{mem_guard_interactive}` = `ch_mem_guard_interactive()` (1699): same, but `max_threads = 4` (default `CH_INTERACTIVE_THREADS`, 1582), `priority = 1`, no cache-bypass pair.
- `{mem_guard_bg(N)}` = `mem_guard_with_deadline_bg(N)` (1695): background guard with `max_execution_time = N`.
- `{capped_guard_bg(N, rows, bytes)}` (1820): background guard plus `max_rows_to_read, max_bytes_to_read, read_overflow_mode = 'throw'`.
- `guarded_query(ch, sql, shape, lane, secs)` (1832): the guard rides as URL options, so the SQL text carries no `SETTINGS`.

Table sort keys that matter for reading these statements: `pulse.trades` is slot-first `(slot, signature, event_index)` in prod (tables.tsv), so `WHERE mint = ?` on trades is NOT a primary-key range (the mint-first re-sort 0092 is behind `CH_TRADES_MINT_ORDERED`, default off, `persistence/clickhouse.rs:16446`). `mint_daily (mint, day)`, `candles_1m (mint, ts)`, `candles_1m_day_high (mint, day)`, `mint_price_summary (mint)`, `token_card (chain, mint)`, `creates / graduations / coverage / cohorts / holder_book_meta (mint)`, `token_completeness (mint, facet)`, `holder_snapshots (mint, ts)`, `pools (mint, venue, pool)`, `dex_checked (mint)`, `wt.token_identity (mint, chain)`.


### SEARCH_MINT_IN
Lane: interactive. Measured: `pulse.mint_price_summary` 374 calls/d, 24.6 GB/d, 1.14M rows/call, p95 5.4 s, 267 bad hours (the only row in the tsv for this id; it mixes many statements). Declared as the client default of `search_ch::ch_client` (`search_ch.rs:1129-1136`), so any statement on that client without its own shape is stamped with it.

Feature: global token search (`GET /search`, `http_server.rs:12283`, handler `handle_search` 12142, cold arm call at 12219) and the cold token card (`GET /pulse/token/{mint}` `handle_token` 8120, `GET /terminal/{mint}/open` `handle_terminal_open` 7083, `GET /pulse/token/{mint}/pools` `handle_token_pools` 8293). Chain: handler -> `search_ch::cold_card_for_mint` (2626) / `cold_card_for_mint_deferring_close` (2656) -> `cold_card_from_token_card` (3678), or `search_cold_tokens` (1850).

Frequency: per request, only when the mint is not in the in-memory registry (`handle_token` returns `served_card` first, 8128; `/open` sets `want_cold = token_card_read_enabled() && !in_registry`, 7115). Negative cache for unknown mints (`unknown_mint_cache`, `search_ch.rs:3691`). No semaphore found in front of it; `fetch_search_metrics` runs up to `METRICS_QUERY_CONCURRENCY = 4` statements at once (1495) with 8 mints per statement (`MAX_MINTS_PER_QUERY`, 1490).

#### SEARCH_MINT_IN.1 identity by mint (creates arm)
- Source: `build_identity_by_mint_sql` `search_ch.rs:1139`; call `fetch_identity_by_mint` 2294. Used when `SEARCH_COLD_TOKEN_CARD` is off (default on, 296-303), so normally NOT run.
- SQL: `SELECT mint, argMax(name, block_time) AS latest_name, argMax(symbol, block_time) AS latest_symbol, argMax(uri, block_time) AS latest_uri, argMax(venue, block_time) AS latest_venue, argMax(creator, block_time) AS latest_creator FROM pulse.creates WHERE mint = ? GROUP BY mint {mem_guard_interactive}`
- Tables: creates. PK equality on mint, one row.

#### SEARCH_MINT_IN.2 identity by text (creates arm)
- `build_identity_by_text_sql` 1167, call `fetch_identity_prefix` 2248 (arm Creates).
- SQL: `SELECT mint, argMax(name, block_time) AS latest_name, argMax(symbol, block_time) AS latest_symbol, argMax(uri, block_time) AS latest_uri, argMax(venue, block_time) AS latest_venue, argMax(creator, block_time) AS latest_creator FROM pulse.creates WHERE lower(symbol) = lower(?) OR positionCaseInsensitive(name, ?) > 0 GROUP BY mint ORDER BY max(block_time) DESC, mint LIMIT ? {mem_guard_interactive}`
- Full scan of creates (no key predicate). Only when the creates arm is on. Binds symbol, name, window; `walk_identity_prefixes` (2022) calls it with growing windows.

#### SEARCH_MINT_IN.3 identity by mint (token_card arm, default)
- `build_card_identity_by_mint_sql` 706; call `fetch_identity_by_mint` 2314. For a base58 query string in `/search`.
- SQL: `SELECT {CARD_IDENTITY_COLUMNS} FROM pulse.token_card WHERE chain = '{TOKEN_CARD_CHAIN}' AND mint = ? ORDER BY ver DESC LIMIT 1 BY chain, mint {mem_guard_interactive}` with `CARD_IDENTITY_COLUMNS = "mint, name, symbol, uri, launchpad, creator, image_url, decimals, decimals_known, supply_raw, supply_resolved"` (695).
- Dedup by `ORDER BY ver DESC LIMIT 1 BY` (no FINAL). PK point read on (chain, mint).

#### SEARCH_MINT_IN.4 identity by text (token_card arm, default)
- `build_card_identity_by_text_sql` 766; call `fetch_identity_prefix` 2248 (arm TokenCard).
- SQL: `SELECT {CARD_IDENTITY_COLUMNS} FROM ( SELECT chain, ver, created_at, {CARD_IDENTITY_COLUMNS} FROM pulse.token_card WHERE chain = '{TOKEN_CARD_CHAIN}' AND (lower(symbol) = lower(?) OR lower(name) LIKE ?) ORDER BY chain, mint, ver DESC LIMIT 1 BY chain, mint ) ORDER BY created_at DESC, mint LIMIT ? {mem_guard_interactive}`
- Full scan of token_card (6.46M rows) with a text predicate, per search keystroke that reaches the cold arm. Called repeatedly by `walk_identity_prefixes` (2022) with a growing LIMIT window.

#### SEARCH_MINT_IN.5 search metrics, 30-day trades (the heavy one)
- `metrics_sql_inner` 1319; builders 1389, 1394, 1407; run by `run_metrics` 1624-1632 via `guarded_query` (interactive). Orchestrated by `fetch_search_metrics` 1733 (called from `search_cold_tokens` 1936 and `cold_card_from_token_card` 3708).
- SQL (placeholders: `{price_sol}` = `terminal::TRADE_PRICE_SOL_SQL`, `terminal/mod.rs:528`, macro-built, brief; `{dbc_venues}` from `Venue::ALL` where `is_dbc_family` (1303); `{dbc_virtual}` = `venue::DBC_DISPLAY_VIRTUAL_QUOTE_LAMPORTS`; `{bound}` from `MetricsBound::predicate` 1279; `{side_rule}` is `" AND ohlc_side_pool = 0"` for the main-line read, empty for the side-pool read):
```
SELECT mint, argMax(price_sol, ord_pos) AS price_sol, argMax(liq_sol, ord_pos) AS liq_sol, sumIf(sol_amount, ts >= toInt64(toUnixTimestamp(now())) - 300) AS vol_5m_sol, sumIf(sol_amount, ts >= toInt64(toUnixTimestamp(now())) - 3600) AS vol_1h_sol, sumIf(sol_amount, ts >= toInt64(toUnixTimestamp(now())) - 86400) AS vol_24h_sol, max(ts) AS last_ts, max(is_mayhem) AS is_mayhem, toUInt64(max(slot)) AS max_slot
FROM ( SELECT mint, slot, is_mayhem, toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, sol_amount_lamports / 1e9 AS sol_amount, {price_sol} AS price_sol,
  if(venue IN ({dbc_venues}) AND real_token_reserves > 1 AND real_sol_reserves < real_token_reserves, ({dbc_virtual} + real_sol_reserves) * 2 / 1e9, if(real_sol_reserves > 0, real_sol_reserves * 2 / 1e9, if(virtual_sol_reserves > 0, virtual_sol_reserves * 2 / 1e9, 0.0))) AS liq_sol,
  if(isFinite(price_sol_ord) AND price_sol_ord > 0, toInt64(slot) * 1000000 + event_index, -1) AS ord_pos
  FROM ( SELECT mint, venue, block_time, slot, event_index, signature, is_mayhem, sol_amount_lamports, token_decimals, token_decimals_known, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves, {price_sol} AS price_sol_ord
         FROM pulse.trades WHERE mint IN ({mints_in}){side_rule} AND block_time >= now() - INTERVAL 30 DAY{bound} LIMIT 1 BY signature, event_index ) )
GROUP BY mint
```
- Tables: trades. Predicates: `mint IN (<=8 mints)`, `block_time >= now() - 30 DAY`, optional `toYYYYMMDD(block_time) IN (days)`, `slot >= floor`, `block_time >= floor`. Dedup `LIMIT 1 BY signature, event_index` (no FINAL). One row per mint. Carries price, liquidity, 5m/1h/24h volume, last trade time, mayhem flag, max slot.
- Routing before this statement: `window_screen` (see MINT_DAILY_COUNTERS.7), `fetch_last_activity` (SEARCH_MINT_IN.6), `plan_metrics_routes` 1527 splits mints into targeted (day-bounded), dormant (skipped), raw (floored by `resolve_raw_floor` 1693). Result of a targeted statement is accepted only if `row.max_slot >= screen.max_slot` (1600) else the mint re-runs on the raw route.
- Frequency: per search with candidates and per cold card read. In flight 4 at a time. Server deadline `search_metrics_max_secs()` default 5 s (1213).

#### SEARCH_MINT_IN.6 last activity from mint_price_summary
- `build_last_activity_batch_sql` 1437; call `fetch_last_activity` 1665-1676 (guarded_query, interactive).
- SQL: `SELECT mint, toInt64(toUnixTimestamp(max(last_ts))) AS last_ts FROM pulse.mint_price_summary WHERE mint IN ({mints_in}) GROUP BY mint`
- Application-side join: its result decides the route of statement .5 (`plan_metrics_routes`, days and floor bound), see Joins.

#### SEARCH_MINT_IN.7 single-card last activity
- `build_card_last_activity_sql` 3075; call `cold_card_from_token_card` `tokio::join!` 3710-3713.
- SQL: `SELECT toUnixTimestamp(max(last_ts)) AS last_ts_unix FROM pulse.mint_price_summary WHERE mint = ? {mem_guard_interactive}`
- Same fact as .6 for one mint (overlap).

#### SEARCH_MINT_IN.8 token_card point read (cold card header)
- `build_token_card_point_sql_with` 3039; call 3704 (and `durable_mint_decimals` 2678, used by `terminal/pools.rs:782`).
- SQL: `SELECT mint, name, symbol, uri, creator, launchpad, image_url, description, twitter, website, telegram, ver, graduated, decimals, decimals_known, supply_raw, supply_resolved, toInt64(toUnixTimestamp(created_at)) AS created_at_unix, dex_paid, toUnixTimestamp(dex_paid_at) AS dex_paid_at, {dex_paid_known} FROM pulse.token_card FINAL WHERE chain = '{chain}' AND mint = ? LIMIT 1 {mem_guard_interactive}` where `{dex_paid_known}` is `dex_paid_known` when the column probe (`dex_paid_known_column_present` 2996, shape SCHEMA_GATE, cached, reprobe 60 s) passes, else `toUInt8(0) AS dex_paid_known`.
- Uses FINAL (point read on the primary key). Runs inside the same `tokio::join!` as .5, .7, .9, .10 and the cohort read.

#### SEARCH_MINT_IN.9 pools of the mint
- `terminal::pools::build_pools_sql` -> `build_pools_sql_pinned` `terminal/pools.rs:189-300`; call `fetch_cold_pool_rows` `search_ch.rs:3572-3577`.
- SQL (with `build_pools_sql(None, None)`, so `{pool_first}` is empty and `{venue_first}` from `card_pricing_venues(None)`):
```
SELECT venue, pool, newest_quote_mint, newest_ver, newest_retired, newest_sol_reserve, newest_pool_kind, newest_base_vault, newest_quote_vault
FROM ( SELECT venue, pool, argMax(quote_mint, ver) AS newest_quote_mint, argMax(retired, ver) AS newest_retired, argMax(sol_reserve_lamports, ver) AS newest_sol_reserve, argMax(pool_kind, ver) AS newest_pool_kind, argMaxIf(base_vault, ver, base_vault != '') AS newest_base_vault, argMaxIf(quote_vault, ver, quote_vault != '') AS newest_quote_vault, max(ver) AS newest_ver
       FROM pulse.pools WHERE mint = ? GROUP BY venue, pool )
ORDER BY {pool_first}{liquid_first}{venue_first}newest_retired ASC, newest_ver DESC, pool
LIMIT 200 {mem_guard_interactive}
```
- `{liquid_first}` = `newest_quote_mint IN (<LIQUID_QUOTE_MINTS>) DESC, ` (263). Table pools, PK range on mint. Result feeds `cold_main_pool` (3509): main pool, dex, quote mint.

#### SEARCH_MINT_IN.10 ATH from mint_daily (cold card)
- `ath_daily_high::seed_high_sql(None, guard)` `ath_daily_high.rs:295`; call `fetch_cold_ath_high_sol` `search_ch.rs:3599-3612` (after `ath_daily_high::reading(client)` generation probe and `rollup_repair::trust_token`).
- SQL: `SELECT toFloat64(max(high)) AS max_price FROM pulse.mint_daily WHERE mint = ? {guard}` with `{guard}` = `ch_mem_guard_interactive()` text.
- Tables mint_daily. Same statement text as ATH_DAILY_HIGH_READ.1 but stamped SEARCH_MINT_IN/interactive.

#### SEARCH_MINT_IN.11 Dex Paid latest (fallback)
- `build_dex_checked_latest_sql` 3108; call 3874-3878; only when `card.dex_paid.is_none()` after the token_card row.
- SQL: `SELECT argMax(had_orders, checked_at) AS had_orders FROM pulse.dex_checked WHERE mint = ? AND source = 'orders-audit' GROUP BY mint {mem_guard_interactive}`
- Sequential, after the join. Overlaps DEX_CHECKED_LOOKUP.

#### SEARCH_MINT_IN.12 launch-window Mayhem flag
- `build_launch_mayhem_sql` 2745; call `fetch_launch_mayhem` 2766-2770. Only for pump.fun mints when the 30-day metrics did not show mayhem (3799-3800), and in the creates arm.
- SQL: `WITH (SELECT min(first_ts) FROM pulse.mint_price_summary WHERE mint = ?) AS born SELECT toUInt8(max(is_mayhem)) FROM pulse.trades WHERE mint = ? AND ohlc_side_pool = 0 AND block_time >= born AND block_time < born + INTERVAL 2 DAY {mem_guard_interactive}`
- Reads trades (slot-first table; `mint` is not the key) with a block_time window of 2 days from the born time (partition pruning only).

#### SEARCH_MINT_IN.13 identity fill from wt.token_identity
- `fill_missing_identity` `search_ch.rs:2369`; call 2386-2389; only in `search_cold_tokens` (1965) for cards missing name, symbol or image.
- SQL: `SELECT mint, symbol, name, image_uri FROM wt.token_identity          WHERE mint IN ({list}) ORDER BY mint, ver DESC LIMIT 1 BY mint {guard}` (the code literally has the run of spaces) with `{guard}` = `ch_mem_guard_interactive()`.
- Database `wt`, not `pulse`.

#### SEARCH_MINT_IN.14 holder stats
- `holder_snapshot_read::build_holder_metrics_sql` `holder_snapshot_read.rs:208-243`; call `fill_holder_metrics` `search_ch.rs:2457-2469`, also from `cold_card_from_token_card` 3897.
- SQL: `SELECT mint, argMaxIf(holders, ts, holders > 0) AS holder_count, countIf(holders > 0) AS holder_rows, argMaxIf(top10_pct, ts, top10_pct > 0) AS top10, countIf(top10_pct > 0) AS top10_rows, argMaxIf(dev_pct, ts, source != 'largest') AS dev, countIf(source != 'largest') AS dev_rows FROM pulse.holder_snapshots WHERE mint IN ({list}) GROUP BY mint {mem_guard_interactive}`
- Table holder_snapshots, (mint, ts), aggregate over all snapshot rows of the mint.

#### SEARCH_MINT_IN.15 last close (price fallback)
- `terminal/cold_last_close.rs:95` `build_sql`, call `read_last_closes` 146-153 via `guarded_query` interactive, deadline `READ_MAX_SECS`.
- SQL: `SELECT mint, toFloat64(c) AS close_sol, toUInt32(toUnixTimestamp(t)) AS at_unix FROM (SELECT mint, argMaxMerge(last_close) AS c, max(last_ts) AS t FROM pulse.candles_1m_last_close WHERE mint IN ({list}) GROUP BY mint) WHERE c > 0`
- Called from `search_cold_tokens` 1946 (for mints with no usable price), `fill_cold_price_from_close` (search_ch.rs:1019, from `/open` 7162 and 3844). In `/open`, if the anchor (`read_token_anchor` 6551) already holds the close, this read is skipped.

#### SEARCH_MINT_IN.16 minimal cold card probes
- `cold_minimal_card.rs`: `build_mint_daily_probe_sql` 69, call 225; `build_creates_identity_sql` 83, call 246. Reached only from the `Ok(None)` arm (no token_card row), `search_ch.rs:3734`.
- SQL A: `SELECT count() AS days, toInt64(toUnixTimestamp(toDateTime(max(day), 'UTC'))) AS last_day_unix FROM pulse.mint_daily WHERE mint = ? {mem_guard_interactive}` (only when the rollup `last_ts` is 0).
- SQL B: `SELECT name, symbol, uri, creator, CAST(venue AS String) AS launchpad, toUnixTimestamp64Milli(block_time) AS created_at_ms FROM pulse.creates WHERE mint = ? ORDER BY CAST(venue AS String) IN ({provisional}) ASC, block_time DESC LIMIT 1 {mem_guard_interactive}` with `{provisional}` = `Venue::pool_init_labels_sql()`.
- Measured: 2.42M of 6.46M traded mints had no token_card row on 2026-11-22 (module doc 1-10).

Also stamped SEARCH_MINT_IN: `cold_last_close.rs:149` (.15) and the client-level default (1135) for `cold_card_from_creates` -> `search_cold_tokens`.

### TOKENS_BATCH_COLD
Lane: interactive. Not in the tsv top list.
Feature: `POST /pulse/tokens` (bot position cards, `http_server.rs:8216` `handle_tokens_batch`, route 12291) -> `token_batch::respond` -> `cold_pass` (`token_batch.rs:1226`). Max 100 mints per request (`MAX_MINTS`, 111). Only mints that are neither warm in the registry nor in the cold-facts cache nor in the unknown-mint cache; one cold pass per request behind a route permit (module doc 6-17). No side effects on the registry (module doc 19-28).
Call site: `run_read` `token_batch.rs:1067-1080` via `guarded_query`, interactive, `COLD_QUERY_SECS = 5` (136). A, B, D (and E) run concurrently (`tokio::join!` 1240), C after B.

#### TOKENS_BATCH_COLD.A card batch
- `build_card_batch_sql` 892. SQL: `SELECT mint, name, symbol, creator, launchpad, image_url, toUnixTimestamp64Milli(created_at) AS created_at_ms, decimals, decimals_known, supply_raw, supply_resolved, graduated FROM pulse.token_card WHERE chain = '{chain}' AND mint IN ({list}) ORDER BY ver DESC LIMIT 1 BY chain, mint`
#### TOKENS_BATCH_COLD.B summary batch
- `build_summary_batch_sql` 909. SQL: `SELECT mint, max(ath_high) AS peak_high, toUnixTimestamp(max(last_ts)) AS last_ts_unix FROM pulse.mint_price_summary WHERE mint IN ({list}) GROUP BY mint`
#### TOKENS_BATCH_COLD.C last bucket close and high
- `build_last_close_sql` 999. One branch per distinct UTC day, joined `UNION ALL`: `SELECT mint, toUnixTimestamp(ts) AS bucket_unix, argMaxMerge(close) AS last_close, max(high) AS last_high FROM {table} WHERE toYYYYMMDD(ts) = {day} AND (mint, ts) IN ({tuples}) AND high > 0 GROUP BY mint, ts`, `{table}` = `pulse.candles_1m` or `pulse.candles_1s` (`rung_table` 931, by `candle_1m_read_enabled`). Application-side join: the `(mint, last_ts bucket)` tuples come from statement B (`plan_last_close` 956).
#### TOKENS_BATCH_COLD.D holders
- `build_holders_batch_sql` 1059 = `build_holder_metrics_select` (same SQL as SEARCH_MINT_IN.14 without guard).
#### TOKENS_BATCH_COLD.E graduations (only with `TOKENS_BATCH_FILL=on`)
- `build_graduations_batch_sql` 1046. SQL: `SELECT mint, argMin(target_dex, block_time) AS graduation_dex, argMin(venue, block_time) AS graduation_venue FROM pulse.graduations WHERE mint IN ({list}) GROUP BY mint`

Result: `ColdFacts` per mint (`build_cold_facts` 1112): name, symbol, image, created_at, graduated, mc supply (only from a resolved card supply), last_trade_ts, price (bucket close), ATH (max of summary peak and bucket high), holders. Cached in a bounded cold-facts cache (`cold_entry_bytes` 1386).

### TOKEN_CARD_LOOKUP
Lane: background. Measured: pulse.token_card, 87,207 calls/d, 248.3 GB/d, 23,137 rows/call, p95 10.2 s, 508 bad hours. Highest call count of the slice after the mint_daily reads. The `rows_call` of 23k suggests the sticky/anchor read does not touch one granule per mint in practice (INFERRED from the measurement; the SQL itself is a `(chain, mint)` key read).

#### TOKEN_CARD_LOOKUP.1 sticky merge read (token_card write path)
- `latest_token_cards_sql` `persistence/clickhouse.rs:18298`; call `fetch_latest_token_cards` 18334-18363. Client built once (`OnceLock`, 18340).
- SQL: `SELECT mint, ver, name, symbol, uri, creator, launchpad, also_on, toUnixTimestamp64Milli(created_at) AS created_at_ms, create_slot, creation_anchored, decimals, decimals_known, supply_raw, supply_resolved, token_program, image_url, description, twitter, website, telegram, dex_paid, toUnixTimestamp(dex_paid_at) AS dex_paid_at_s, lp_burned, graduated, toUnixTimestamp64Milli(graduated_at) AS graduated_at_ms, identity_src, identity_rank, lp_burned_known, pool_fee_bps, pool_fee_venue, toUnixTimestamp64Milli(pool_fee_at) AS pool_fee_at_ms FROM pulse.token_card WHERE chain = 'solana' AND mint IN ({list}) ORDER BY ver DESC LIMIT 1 BY mint` with guard as URL options (`lane_guard_options(Background, 10)`, 18354-18361). Mints validated base58 before interpolation (18301).
- Trigger: `token_card_sticky::spawn_sticky_merge_stage` between the token_card writer and the ClickHouse writer (`st-indexerd.rs:29264-29289`): batches of at most 128 mints or 50 ms (`token_card_sticky.rs:152-155`), one read per batch, per image the writer emits (creates + enrichments + evictions + graduations, "a few per second", module doc 31-33).
- Read-before-write: this SELECT decides what the INSERT into `pulse.token_card` contains (`keep_sticky`: durable row fills fields the image does not know).
- Also called from `curve_age_anchor.rs:1483` (`durable_birth`, one mint, bounded by a deadline) for the age anchor of curve cards.

#### TOKEN_CARD_LOOKUP.2 create-birth point read (cohort scan planner)
- `cohort_scan_marks::create_birth_sql` `cohort_scan_marks.rs:339`, call 499-502 in `plan_inner` (used when `COHORT_CARD_BIRTH` is off, else .3).
- SQL: `SELECT toInt64(toUnixTimestamp(toDateTime(created_at))) AS t, create_slot AS slot, creation_anchored AS anchored FROM pulse.token_card WHERE chain = 'solana' AND mint = ? ORDER BY ver DESC LIMIT 1 {mem_guard}`

#### TOKEN_CARD_LOOKUP.3 card anchor row (memoised)
- `card_anchor_sql` 546, call `card_anchor_row` 681-685. Memo: `moka` caches, 30 s for an unproven/absent row (`CARD_MEMO_TTL` 589, cap 16,384) and 2 h for a proven birth (`CARD_PROVEN_TTL` 605, cap 32,768).
- SQL: `SELECT toInt64(toUnixTimestamp(toDateTime(created_at))) AS t, create_slot AS slot, creation_anchored AS anchored, creator, launchpad FROM pulse.token_card WHERE chain = 'solana' AND mint = ? ORDER BY ver DESC LIMIT 1 {mem_guard}`
- Callers: `cohort_backfill::anchored_create_slot_from_ch` (3493, via `card_anchor`), `read_create_anchor_with` (3676), cohort scan `plan_inner`.

### TOKEN_CARD_HYDRATE
Lane: background. Not in tsv (once per boot).
Feature: boot step: durable enrichment restore into the in-memory registry. `st-indexerd.rs:7945-7971` in `build_registry_from_durable` (7921), gated on `TOKEN_CARD_WRITER` (default on). Runs AFTER the Redis snapshot restore (`hydrate_registry_from_env`, 27169) and `ensure_schema`, BEFORE the metadata and supply enrichers start.
Source: `stream_token_cards` `persistence/clickhouse.rs:18248`; SQL builder `token_card_hydrate_sql` 18203; streamed off a row cursor (flat RAM).
#### TOKEN_CARD_HYDRATE.1 fee-column probe
- `TOKEN_CARD_FEE_COLUMNS_PROBE_SQL` 18178: `SELECT pool_fee_bps, pool_fee_venue, pool_fee_at FROM token_card LIMIT 0` (resolves columns only).
#### TOKEN_CARD_HYDRATE.2 hydrate scan
- SQL: `SELECT mint, image_url, description, twitter, website, telegram, launchpad, ver, decimals, decimals_known, supply_raw, supply_resolved, dex_paid, toUnixTimestamp(dex_paid_at) AS dex_paid_at, {fee_cols} FROM token_card WHERE chain = 'solana' AND (image_url != '' OR description != '' OR twitter != '' OR website != '' OR telegram != '' OR supply_resolved = 1 OR dex_paid = 1{fee_filter}) ORDER BY ver DESC LIMIT 1 BY chain, mint {mem_guard}`. `{fee_cols}` = `pool_fee_bps, CAST(pool_fee_venue AS String) AS pool_fee_venue, toUnixTimestamp64Milli(pool_fee_at) AS pool_fee_at_ms` (or constants when the probe fails); `{fee_filter}` = ` OR pool_fee_bps IS NOT NULL`.
- Full table scan of `token_card` (6.46M rows, 1.8 GB), sort by ver desc and `LIMIT 1 BY`. Result applied by `registry.hydrate_durable_card` (`registry/mod.rs:39238`), fill-only and non-resurrecting: only mints that already have a card get facts (image, description, socials, supply, dex_paid, pool fee).
- Frequency: once per process boot (and once per standby takeover boot, 26719).

### KNOWN_MINTS_SEED
Lane: background. Once per boot. `stream_durable_known_mints` `persistence/clickhouse.rs:18427`; SQL `durable_known_mints_sql` 18406; caller `seed_durable_mints` `st-indexerd.rs:7786`, `seed_durable_mints_or_retry` 7804 (called at 8044, after the market-memory seed, before the window backfill); retry every 60 s until seeded (7797).
- SQL: `SELECT mint FROM ( SELECT mint FROM pulse.creates UNION ALL SELECT mint FROM pulse.creates_provisional UNION ALL SELECT mint FROM pulse.token_card WHERE chain = 'solana' ) {mem_guard}`
- Three full scans, about 7M short rows; no DISTINCT (dedup client side after sort, `durable_mints::DurableMints::install_seed`). Result: the "has this mint existed before now" set used by every birth lane (`registry/durable_mints.rs`).

### DEX_CHECKED_SEED
Lane: background. Boot of the dex-paid reconciler: `registry_dex_paid.rs:2350` `seed_unpaid_memo` (1668), `read_dex_checked(&sql, DEX_CHECKED_SEED, 10)` (1674). The client default shape is DEX_CHECKED_LOOKUP (1702); `guarded_query` overrides with the passed shape.
- SQL `dex_checked_seed_sql` 1642: `SELECT mint, toInt64(toUnixTimestamp(max(checked_at))) AS checked_at_s FROM pulse.dex_checked WHERE source = 'orders-audit' AND checked_at >= now64(3) - INTERVAL {secs} SECOND GROUP BY mint HAVING argMax(had_orders, checked_at) = 0 LIMIT 20000` (`secs` = recheck window 1800 s default, 931; `DEX_CHECKED_SEED_MAX` 1657). `BOOST_SOURCE_AUDIT = "orders-audit"` (42).
- Once per boot; result seeds the in-RAM negative memo (`last`, `unpaid_at`). Deadline 10 s.

### DEX_CHECKED_LOOKUP
Lane: background. Measured: pulse.dex_checked 1,434 calls/d, 32.3 GB/d, 424,579 rows/call, p95 1.4 s, 169 bad hours.
Feature: Dex Paid badge reconciler sweep loop (`registry_dex_paid.rs:2345-2495`), every `DEX_PAID_SWEEP_SECS` = 60 s (default 931 area, 888). Restores a latest "unpaid" answer onto cards that lost it (TRE-7507).
- SQL `dex_checked_unpaid_sql` 1748: `SELECT mint, toInt64(toUnixTimestamp(max(checked_at))) AS checked_at_s FROM pulse.dex_checked WHERE mint IN ({list}) AND source = 'orders-audit' GROUP BY mint HAVING argMax(had_orders, checked_at) = 0`. At most `DURABLE_LOOKUP_MAX = 128` mints (1737), each asked once per recheck window (`durable_looked_up`, 2455-2458), opened pages first. Deadline 5 s (2464).
- Rows/call 424k with 128 mints at most: the table `ORDER BY mint` is read fully for these mints (many check rows per mint), INFERRED.
- Another statement on the same shape: `search_ch::build_dex_checked_latest_sql` is stamped SEARCH_MINT_IN (see above), not this shape.

### POOL_INVENTORY_SEED
Lane: background, boot only. `stream_pool_mint_rows` `persistence/clickhouse.rs:18599-18620` (client shape at 18607); driven by `seed_market_memory` `st-indexerd.rs:7653` called at 8013 inside `build_registry_from_durable`, after the Redis restore, before the live subscription. Retry loop on failure (`spawn_market_memory_seed_retry`, 8035).
#### POOL_INVENTORY_SEED.1 uncarded mints
- `uncarded_pool_mints_sql` 18499: `SELECT mint, min(ver) AS slot FROM pulse.pools WHERE ingest_time >= now() - INTERVAL {days} DAY AND ver > 0 AND mint NOT IN (SELECT mint FROM pulse.creates WHERE CAST(venue AS String) != '{provisional}') GROUP BY mint ORDER BY slot ASC LIMIT {cap} {mem_guard}`. `days` = `UNCARDED_POOLS_SEED_DAYS` 28 (`registry/mod.rs:8896`), `cap` = 200,000 + card count (`UNCARDED_FILL_SLOTS_CAP` 8888). SQL anti-join (subquery IN) on creates.
#### POOL_INVENTORY_SEED.2 evicted-market mints
- `evicted_pool_mints_sql` 18563: `SELECT mint, max(ver) AS slot FROM pulse.pools WHERE ingest_time >= now() - INTERVAL {days} DAY AND ver > 0 AND mint IN (SELECT mint FROM pulse.creates WHERE CAST(venue AS String) != '{provisional}') GROUP BY mint ORDER BY slot DESC LIMIT {cap} {mem_guard}`. Only when `evicted_market_memory_enabled()`.
- `{provisional}` = `Venue::MeteoraDlmm.as_str()`.

### CREATES_LOOKUP
Lanes: background (cohort, ch_bounds, brand repair, genesis), interactive (trades tape, top traders). Measured: `pulse.creates` interactive 11,722 calls/d (the tsv row labelled identity_lookup is separate; no creates_lookup row in the tsv). The point_lookup_map memo doc says prod 10-27 was 124K calls/d, 0.50 TB/d before the map (`point_lookup_map.rs:7-12`).
All statements are `pulse.creates (mint)` point reads. In-process caching: `point_lookup_map` (flag `CH_POINT_LOOKUP_MAP`, default OFF, `point_lookup_map.rs:63`) and the 1,800 s miss memos (`cohort_backfill.rs:5922`).
- .1 create anchor, `create_anchor_sql` `cohort_backfill.rs:3470`, calls 3514, 3529, 3730: `SELECT slot, creator FROM pulse.creates WHERE mint = ? AND slot > 0 ORDER BY (toString(venue) IN ({launchers})) DESC, block_time DESC, slot DESC, signature DESC LIMIT 1 {mem_guard}` (`launchers` = `damm_v2_launchers::launcher_labels_sql()`). Caller chain: `anchored_create_slot_from_ch` 3493 / `read_creates_anchor` 3705 from the cohort backfill workers (event-driven adoption pool `cohort_backfill.rs:9249` and the visible-card sweep ~9500).
- .2 creates probe, `creates_probe_sql` 3550, call 3579-3583: `SELECT slot, creator, toInt64(toUnixTimestamp(block_time)) AS block_time, venue FROM pulse.creates WHERE mint = ? LIMIT {PROBE_LIMIT} {mem_guard}` (only with the point map on; stores answers when the mint has at most one row).
- .3 genesis, `genesis_sql` 5887, call 6013: `SELECT toInt64(toUnixTimestamp(block_time)) AS block_time, slot FROM pulse.creates WHERE mint = ? AND slot > 0 AND venue NOT IN ({pool_inits}) LIMIT 1 {mem_guard}`. Callers: `genesis_from_ch` 5964 (from 7369, and `curve_age_anchor.rs:1523`).
- .4 mint genesis table, `cohort_scan_marks::mint_genesis_sql` 926, call 961: `SELECT mint, slot, toInt64(toUnixTimestamp64Milli(block_time)) AS block_time, creator, signature FROM pulse.creates_mint_genesis WHERE mint = ? ORDER BY slot ASC, signature ASC LIMIT 1 {mem_guard}` (table `creates_mint_genesis`, 21k rows).
- .5 creates floor, `ch_bounds::creates_floor_sql` `ch_bounds.rs:831`, call 840-846 (via `resolve_floor` 775 when the card has no anchor): `SELECT toUInt64(min(slot)) AS slot, toInt64(toUnixTimestamp(min(block_time))) AS block_time FROM pulse.creates WHERE mint = ? {mem_guard_bg(FLOOR_SOURCE_MAX_SECS)}`. This is the floor that bounds raw `pulse.trades` reads (coverage, ATH, counters).
- .6 create label, `dbc_brand_repair::create_label_sql` `dbc_brand_repair.rs:51`, call 118-121: `SELECT toString(venue) AS venue FROM pulse.creates WHERE mint = ? ORDER BY block_time, slot LIMIT 1 {mem_guard_bg(10)}`. Trigger: `spawn_check` for a `meteora_dbc` card, once per mint per process (CHECKED set cap 50,000, 88-89); up to 3 attempts with backoff.
- .7 mint age (interactive), `traders.rs:562` `mint_age_days_sql`, call 579-583: `SELECT toUInt64(greatest(dateDiff('day', min(block_time), now64(3)), 0)) FROM pulse.creates WHERE mint = ? HAVING count() > 0`. Part of the top-traders full refresh decision (`traders.rs:1486-1488`), route `/terminal/{mint}/top-traders`.
- .8 create block time (interactive), `terminal/trades.rs:1138` `create_block_time_sql`, call 1157-1162: `SELECT toInt64(toUnixTimestamp(min(block_time))) FROM pulse.creates WHERE mint = ? AND creator = ? AND venue NOT IN ({pool_init_labels}) HAVING count() > 0`. Caller `http_server.rs:10051` `durable_create_for_genesis` (genesis "Add" row of the trades tape, when the live card has not seen the create).
- .9 pool-init create (interactive), `trades.rs:1188` `pool_init_create_sql`, call 1210-1215: `SELECT argMin(creator, block_time), toInt64(toUnixTimestamp(min(block_time))) FROM (SELECT creator, block_time FROM pulse.creates WHERE mint = ? AND venue IN ({labels}) AND creator != '' UNION ALL SELECT creator, block_time FROM pulse.creates_provisional WHERE mint = ? AND venue IN ({labels}) AND creator != '') HAVING count() > 0`. Caller `http_server.rs:10150` `pool_init_create_for_genesis`.

### GRADUATIONS_LOOKUP
Lane: background. Measured: pulse.graduations 18,145 calls/d, 30.1 GB/d, 30,425 rows/call, p95 460 ms, 259 bad hours.
Caller chain: cohort backfill workers (`cohort_backfill.rs:3812` in `cohort_from_ch_with`, 7653 `graduation_from_ch`). Memos: point map (flag off by default), 1,800 s miss memo (`graduation_miss_memo` 5957).
- .1 time: `graduation_time_sql` 7542, call 7592: `SELECT toInt64(toUnixTimestamp(min(block_time))) AS block_time FROM pulse.graduations WHERE mint = ? {mem_guard}`
- .2 slot: inline at 7529-7533: `SELECT min(slot) AS slot FROM pulse.graduations WHERE mint = ? {mem_guard}` (`graduation_slot_read` 7520, from `graduation_slot_from_ch` 7501).
- .3 probe: `grads_probe_sql` 3560, call 3608-3612: `SELECT toInt64(toUnixTimestamp(block_time)) AS block_time, slot FROM pulse.graduations WHERE mint = ? LIMIT {PROBE_LIMIT} {mem_guard}` (point map on only).

### HOLDER_BOOK_META_LOOKUP
Lane: background. Not in tsv. Selected by `holder_state_reader::shape_for("holder_book_meta")` 777; `fetch` 1025 passes via `guarded_query` (background, budget = remaining deadline).
- SQL `build_meta_sql` 902 (label `holder_book_meta`, call `load_meta` 1079): `SELECT mint, complete, boot_epoch, toUnixTimestamp64Milli(as_of) AS as_of_ms, holders_est, last_walk_slot, armed_slot, supply_raw, supply_resolved FROM pulse.holder_book_meta WHERE mint IN ({in_list}) ORDER BY mint ASC, ver DESC LIMIT 1 BY mint`.
- Variant `build_meta_covered_sql` 915 (label `holder_book_meta_covered`, `load_meta_covered` 1116) adds `covered_through_slot`. NOTE: `shape_for` matches only the label `holder_book_meta`, so the `_covered` label falls to `HOLDER_STATE_OWNERS` (777-781), not HOLDER_BOOK_META_LOOKUP. INFERRED mislabel.
- Callers: `holder_hydrate::hydrate` (713) and `hydrate_images` (907) when a holder book is hydrated from the durable table (`HOLDER_DURABLE_*` flags), `holder_state_reader::read_durable_top` (1222, from `http_server.rs:9110`, the holders route) and `load_trusted` (1412, holder reconciler `holder_reconciler.rs:442`). Per mint hydrate / per holders request.

### IDENTITY_LOOKUP
Lane: interactive. Measured: pulse.creates 11,722 calls/d, 82.4 GB/d, 118,494 rows/call, p95 169 ms, 336 bad hours (the tsv attributes it to pulse.creates, so the `creates` statement dominates).
Feature: token identity (name, symbol, image) for new cards. Caller chain: metadata worker `registry_metadata.rs:799-930` (batches of at most 100 mints, 100 ms debounce, `IDENTITY_BATCH_CAP` 249, `IDENTITY_BATCH_DEBOUNCE` 256) after a card is created without a name; and `supply_seed::start` (`supply_seed.rs:207`) every 60 s (`TICK` 65), 100 mints per read (`BATCH` 62), leader only.
Client: `identity_ch::client_from_env` 130, default shape IDENTITY_LOOKUP interactive. Deadline `READ_DEADLINE` 3 s (95).
- .1 `read_identities` 170 -> `build_identity_cache_sql` 149: `SELECT mint, name, symbol, json_uri, image_uri FROM wt.token_identity WHERE mint IN ({list}) ORDER BY mint, ver DESC LIMIT 1 BY mint` (database `wt`). Caller `registry_metadata.rs:847`.
- .2 `read_supplies` 258 -> `build_supply_cache_sql` 237: `SELECT mint, toUInt8(decimals) AS decimals, toUInt8(decimals_known) AS decimals_known, toString(supply_raw) AS supply_raw, toUInt8(supply_known) AS supply_known FROM wt.token_identity WHERE chain = '{SOLANA_CHAIN}' AND mint IN ({list}) ORDER BY mint, ver DESC LIMIT 1 BY mint`. Caller `supply_seed.rs:236`. Same table as .1 and as SEARCH_MINT_IN.13.
- .3 `read_create_identities` 361 -> `build_creates_identity_sql` 336: `SELECT mint, argMax(name, block_time) AS latest_name, argMax(symbol, block_time) AS latest_symbol, argMax(uri, block_time) AS latest_uri FROM pulse.creates WHERE mint IN ({list}) GROUP BY mint {mem_guard_interactive}` (this one embeds the guard in SQL, others use URL options). Application-side join: only the mints that .1 did not settle (`unknown`, `registry_metadata.rs:905-911`). Caller `registry_metadata.rs:911`.
- 119 K rows per call on creates with a 100-mint IN list suggests the creates read is not tight (INFERRED; the table is one row per mint after merges, 6.76M rows).

### COVERAGE_LOOKUP
Lane: background. Measured: pulse.trades 304 calls/d, 421.4 GB/d (!), 25.7M rows/call, p95 9.0 s, 2.6 s avg, 306 bad hours; pulse.coverage 27,851 calls/d, 68.6 GB/d, 42,052 rows/call, p95 199 ms.
Feature: trade-history backfill scheduling and completeness ("is this token's trade history complete", `have_from` / `reached_birth`), feeds the `/terminal/{mint}/open` status and the coverage queue. Chain: `trade_backfill` coverage loop (`run_coverage_round` 10406, `run_pending_promotions` 10290, `classify_pending` 9673, `promote_pending` 9746, `advance_coverage_work` 9953) -> `coverage_for_scheduling` 2185 / `coverage_durable` 2163 -> `coverage_gated` 2091 (per-mint failure backoff, `probe_admission`) -> `coverage_query` 2223. Point probe deadline `POINT_PROBE_MAX_SECS = 5` (198).
Order inside `coverage_query`: 1) rollup `mint_daily::coverage_with_deadline` (MINT_DAILY_COUNTERS.1); 2) on unproven zero, `zero_exact::decide`; 3) zero-confirm raw read floored; 4) raw read.
- .1 zero-confirm raw read, call 2334-2337, SQL `coverage_probe_sql_floored(Some(confirm))` 2460.
- .2 raw coverage read, call 2381-2384, same builder: `SELECT toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, count() AS cnt FROM pulse.trades WHERE mint = ? AND ohlc_side_pool = 0 {floor_pred}{mem_guard_bg(5)}` where `{floor_pred}` is `AND slot >= {slot} AND block_time >= toDateTime64({t}, 3, 'UTC') ` or `AND slot >= {slot} ` or empty (floor from `ch_bounds::resolve_bound_for(BoundShape::Coverage ...)`, 2361). Full-history aggregate on a slot-first table: this is the 421 GB/d statement.
- .3 oldest covered signature, `oldest_covered_sql_bounded` 2498, call 2552: `SELECT signature, toUnixTimestamp64Milli(block_time) AS block_time_ms FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0 ORDER BY slot ASC, event_index ASC LIMIT 1 {mem_guard_bg(5)}` (after the rollup `oldest_covered_with_deadline`).
- .4 newest covered signature, `newest_covered_signature_sql_bounded` 2575, call 2623: `SELECT signature FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0 ORDER BY slot DESC, event_index DESC LIMIT 1 {mem_guard_bg(5)}`.
- .5 prior coverage row, `prior_coverage_sql` `trade_backfill.rs:7040`, call 7052: `SELECT argMaxIf(birth_slot, updated_at, birth_slot > 0) AS known_birth, groupUniqArrayIf(birth_slot, reached_birth = 1 AND birth_slot > 0) AS reached_births FROM pulse.coverage WHERE mint = ? {mem_guard_bg(5)}`. Read-before-write: decides the next `pulse.coverage` row (`monotonic_reached_birth` 7085; caller 7136).
- .6 earliest trade slot, `cohort_backfill::earliest_trade_slot_sql` 2898, calls 2957 (`earliest_trade_slot`, from 3800) and 3301 (`earliest_held_slot`, from 3364 `probe_launch_window`): `SELECT slot FROM ( SELECT have_from AS slot FROM pulse.coverage WHERE mint = ? ORDER BY updated_at DESC LIMIT 1 ) WHERE slot > 0 {mem_guard}`. Then falls back to `mint_daily::earliest_slot` (MINT_DAILY_COUNTERS.5). Memo `SCAN_MEMO` 6 h, cap 50,000 (2912-2916).
- Bounds: `ch_bounds` lifecycle floor (`slot >= create_slot AND block_time >= toDateTime64(create time)`, `RawBound::condition` 351).
- The `/open` status read `history_completeness` reads `pulse.coverage` under shape TERMINAL_COMPLETENESS (not this slice; `terminal/completeness.rs:114,133`).

### TOKEN_COMPLETENESS
Lanes: background (read), writer (insert). Measured: pulse.token_completeness 28,624 calls/d, 57.1 GB/d, 37,549 rows/call, p95 201 ms.
Feature: on-open completeness check of a token page's facets (open_check). Trigger: `terminal::interest::mark` (`interest.rs:46-54`) from every terminal route (`mark(&mint, "open"|"candles"|"snapshot"|"holders"|"other")`, e.g. `http_server.rs:7092`) -> `open_check::note_open` (1064) -> `offer` 1077 (single-flight claim, skip if `fresh`) -> channel -> `OpenChecker` (GLOBAL, `start` 1094; flag `OPEN_CHECK_ENABLED` default on, 1051).
- Read: `point_read_sql` `terminal/open_check.rs:371`, call 998-1001 with `READ_DEADLINE = 2 s` (193): `SELECT facet, state, ver FROM pulse.token_completeness WHERE mint = ? ORDER BY facet, ver DESC LIMIT 1 BY facet LIMIT 16`. One row per facet.
- Write (change-only), `ChStore::write` 1009-1033: insert of `CompletenessRow` rows (`mint, facet, state, verified_at, source, ver`) for facets whose state changed. Read-before-write: the verdict read decides which facets are written (`change_rows` 379).
- 37k rows/call for a mint-keyed table suggests the table is not read by a tight key range in practice, INFERRED from the measurement.

### HOLDER_META
Lane: background. Measured: pulse.holder_book_meta 14,161 calls/d, 27.9 GB/d, 35,337 rows/call, p95 118 ms (the tsv row is attributed to holder_book_meta; the cohort statement below reads holder_snapshots).
- .1 resolved supply (sticky), `holder_meta_sticky::durable_resolved_sql` `holder_meta_sticky.rs:231`, call 248-250: `SELECT mint, toString(argMax(supply_raw, ver)) FROM pulse.holder_book_meta WHERE mint IN ({list}) AND supply_resolved = 1 AND supply_raw > 0 GROUP BY mint`. Read-before-write: runs in the resolver task started by `holder_meta_sticky::start` (264) for each queued fallback-supply `HolderBookMetaRecord`, so a resolved supply on record is never replaced by the venue constant. Batches up to `BATCH_MAX`; per-mint memo (`memo().record_lookup`, 296).
- .2 holder snapshot hydrate, `NEWEST_ROW_SQL` + guard `holder_snapshot_read.rs:279-299`, call `cohort_backfill.rs:320-324`: `SELECT holders, top10_pct, dev_pct FROM pulse.holder_snapshots WHERE mint = ? ORDER BY ts DESC LIMIT 1 {mem_guard}`. Caller `hydrate_holder_snapshot` 303 from the event-driven adoption worker (9288) and the visible-card sweep for cards with no `top10_pct` (9545-9547). A no-row memo (`holder_snapshot_read::no_row_memo_hit`, 311) skips about 30K of ~48K daily reads (comment 308-310).

### MINT_DAILY_COUNTERS
Lane: background (fetch_one), lane given by caller for the window screen (interactive from search). Measured: pulse.mint_daily 106,477 calls/d, 63.4 GB/d, 10,244 rows/call, p95 1.2 s, 473 bad hours.
All reads go through `mint_daily::fetch_one` (`mint_daily.rs:2977`): gated by `enabled()`, the cached completeness verdict (`rollup_verdict`, TTL 300 s `COMPLETENESS_TTL` 442) and the per-mint trust token (`rollup_repair::trust_token`), result discarded if the mint became distrusted mid-read. SQL builders at 285-408.
- .1 coverage `coverage_sql_with_guard` 290: `SELECT toUInt64(min(min_slot)) AS min_slot, toUInt64(max(max_slot)) AS max_slot, toUInt64(sum(trades)) AS cnt FROM pulse.mint_daily WHERE mint = ? {mem_guard_bg(5)}`. Callers: COVERAGE_LOOKUP chain (`trade_backfill.rs:2242`), `zero_exact::coverage_reread` (`zero_exact.rs:566`, 3067).
- .2 oldest `oldest_covered_sql_with_guard` 318: `SELECT argMinMerge(first_sig) AS signature, toUnixTimestamp64Milli(argMinMerge(first_time)) AS block_time_ms FROM pulse.mint_daily WHERE mint = ? {guard}` (`trade_backfill.rs:2524`).
- .3 newest `newest_covered_signature_sql_with_guard` 334: `SELECT argMaxMerge(last_sig) AS signature FROM pulse.mint_daily WHERE mint = ? {guard}` (`trade_backfill.rs:2596`).
- .4 earliest slot `earliest_slot_sql` 343: `SELECT toUInt64(min(min_slot)) AS slot FROM pulse.mint_daily WHERE mint = ? {mem_guard}` (`cohort_backfill.rs:2976, 3318`).
- .5 earliest floor `earliest_floor_sql_with_guard` 360: `SELECT toUInt64(min(min_slot)) AS slot, toInt64(toUnixTimestamp(toDateTime(min(day), 'UTC'))) AS day_unix, toInt64(intDiv(toUnixTimestamp64Milli(argMinMerge(first_time)), 1000)) AS first_time_unix FROM pulse.mint_daily WHERE mint = ? {guard}` (`ch_bounds.rs:789` `resolve_floor`; `traders.rs:1407`).
- .6 counters `counters_sql` 376: `SELECT toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count, toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports, toUInt64(max(max_slot)) AS max_slot FROM pulse.mint_daily WHERE mint = ? {mem_guard}`. Via `counters` 3416 / `counters_without_fees` 3489 from `rebuild_counters_inner` (`trade_backfill.rs:4801, 4826`), which runs from the coverage queue settle (10525), walk settle, history heal (10128) and the gap healer's touched-mint rebuild (11212).
- .7 (same shape, window screen) `window_screen_sql` 3235: `SELECT mint, toUInt64(sum(trades)) AS trades, toUInt64(min(min_slot)) AS min_slot, toUInt64(max(max_slot)) AS max_slot FROM pulse.mint_daily WHERE mint IN ({mints_in}) AND day >= today() - {window_days} GROUP BY mint`, call `window_screen` 3253-3276 via `guarded_query(.., lane, max_secs)`. Caller `search_ch::fetch_search_metrics` 1748 (interactive, 30 days). A closed History gate returns None and the search runs the raw trades route.
Frequency: per coverage probe / counters rebuild per mint, per search. About 106K calls/d.
Aggregates: `sum`, `min`, `max`, `argMinMerge`, `argMaxMerge` over all days of the mint (one key range on `(mint, day)`).

### COUNTERS_SPLIT
Lane: background. Measured: pulse.trades 158 calls/d, 376.1 GB/d, 16.6M rows/call, p95 30 s, 2.56 s avg, 10 bad hours.
Feature: counters read for a mint distrusted ONLY by its own evidence cells (TRE-6074): rollup for the other days, deduplicated raw rows for each evidence day. `mint_daily::split_counters` `mint_daily.rs:3358`, reached from `fetch_counters` 3338 when the fetch_one gate answers GateClosed and the verdict admits the tier. At most `SPLIT_MAX_DAYS = 7` evidence days (3315).
- .1 rollup minus evidence days, `counters_excluding_sql` 392, call 3374: `SELECT toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count, toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports, toUInt64(max(max_slot)) AS max_slot FROM pulse.mint_daily WHERE mint = ? AND toYYYYMMDD(day) NOT IN ({list}) {mem_guard}`.
- .2 raw legs of one day, `rollup_repair::day_legs_sql(false, true)` `rollup_repair.rs:528` (via `raw_day_legs_max_slot_sql` 524), call 3385-3390, one statement per evidence day:
`SELECT toUInt64(count()) AS trades, toUInt64(countIf(side = 'buy')) AS buys, toUInt64(countIf(side = 'sell')) AS sells, toUInt64(sum(sol_amount_lamports)) AS vol_lamports, toUInt64({FEES_SQL}) AS fees_lamports, toUInt64(max(slot)) AS max_slot FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue, slot FROM pulse.trades WHERE mint = ? AND ohlc_side_pool = 0 AND toYYYYMMDD(block_time) = ? ORDER BY {COPY_ORDER_SQL} LIMIT 1 BY signature, event_index) {mem_guard_bg(VERIFY_MAX_SECS)}` with `COPY_ORDER_SQL = "slot, signature, event_index, ingest_time DESC"` (`rollup_repair.rs:719`) and `FEES_SQL` a `sum(multiIf(...))` fee-clamp expression (`rollup_repair.rs:721`, not quoted).
- Reads one day partition of raw trades for one mint (`toYYYYMMDD(block_time) = day`; slot-first table, so mint is a filter). Dedup by `LIMIT 1 BY signature, event_index`.
- Application-side: result merged client side into the counters row (`CountersRow::plus_day` 3396); answer discarded if `split_still_holds` fails.

### COUNTERS_REBUILD
Lane: background. Measured: not in tsv top list, but see pulse.trades `ath_seed`/`counters_split` rows for neighbouring cost; the guard comment gives 1,315 failures/24h at the 2e9 memory cap (`trade_backfill.rs:1381-1386`) and "31.3 query-hours/day over 1,626 calls at p95 522 s" in the 2026-08-01 window (1425-1430).
Source: `rebuild_counters_sql_bounded` `trade_backfill.rs:4458`; call `raw_rebuild_counters` 4642-4654. Reached from `rebuild_counters_inner` 4744 only as the shadow verification of the rollup answer (sampled, `ch_bounds::shadow_sampler(ShadowCheck::RollupVsRaw)` 4870) or the raw fallback when the rollup is unavailable (4887-4903, forbidden when `CH_ROLLUP_ERROR_NO_RAW`).
- SQL (placeholders `{pred}` = `RawBound::predicate()` + `RawCeiling::predicate()`, `ch_bounds.rs:364, 419`; `{mem_guard}` = `mem_guard_with_deadline_bg(secs)` or `ch_mem_guard()`; `SLOT_DEDUP_SORT_SETTING` = `optimize_read_in_order = 0`, 4444):
```
SELECT toUInt64(count()) AS tx_count, toUInt64(countIf(side='buy')) AS buy_count, toUInt64(countIf(side='sell')) AS sell_count, toUInt64(sum(sol_amount_lamports)) AS vol_lamports,
 toUInt64(sum( multiIf( fee_lamports > toUInt64(sol_amount_lamports * if(venue = 'meteora_damm_v2', 0.55, 0.10)), toUInt64(sol_amount_lamports * 0.0030), fee_lamports ) + multiIf( creator_fee_lamports > toUInt64(sol_amount_lamports * if(venue = 'meteora_damm_v2', 0.55, 0.10)), toUInt64(sol_amount_lamports * 0.0030), creator_fee_lamports ) )) AS fees_lamports
FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0 ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index)
{mem_guard}, optimize_aggregation_in_order = 1, optimize_read_in_order = 0
```
- Dedup by `LIMIT 1 BY signature, event_index` over the mint's whole lifetime (bounded by the lifecycle floor when the card is anchored). Output: one row. Applied with `registry.set_cumulative_counters` (4967) unless the exact card owns the counters.
- Callers of `rebuild_counters` (`trade_backfill.rs:4707`): 5077 (deadline variant), 10128, 10525 (`rebuild_after_durable_coverage`), 11212 (gap heal). At the tail of every rebuild `seed_ath_from_history` runs (see ATH_SEED).

### COUNTERS_BOUND_SHADOW
Lane: background. Brief. `ch_bounds::maybe_shadow_zero` `ch_bounds.rs:1341`, call 1365-1369 inside a spawned shadow task (`spawn_shadow`, sampled by `ShadowSampler`, budget per day).
- SQL `zero_probe_sql` 1321: `SELECT count() AS cnt FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0{ceil} {mem_guard_bg(max_secs)}` (`pred` = zero-confirm lifecycle floor, `ceil` = `block_time <= fold_ceiling_unix`).
- Trigger: a rollup answer of ZERO (`mint_daily::zero_answer` 2935 -> `maybe_shadow_zero` 2953). Verifies that a rollup ZERO is true; trips `zero_authority` when raw rows exist (1398).

### CARD_BASE
Lane: background. Measured: pulse.mint_daily 38,422 calls/d, 27.8 GB/d, 10,366 rows/call, p95 898 ms, 168 bad hours.
Feature: exact card counters (the five lifetime counters on a card = mint_daily sums + committed rows + overlay, `registry/exact_counters.rs:1-81`). Trigger: `exact_counters::read_worker` 5094 (every `READ_TICK` = 200 ms, token bucket 20 reads/s default `DEFAULT_READS_PER_SEC` 387, concurrency 4, circuit breaker) drains mints due for a base read: card appearance (`ReadTrigger::Appear`), rebase, retry, wake, probe etc. (1513). Each call is `point_read` 4891 -> `mint_daily::card_base` (`mint_daily.rs:3789`).
- .1 plain base, call 3806: `counters_sql()` (same text as MINT_DAILY_COUNTERS.6): `... FROM pulse.mint_daily WHERE mint = ? {mem_guard}`.
- .2 base with global fees, `card_base_gfee_sql` 3576, call 3813: `SELECT toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count, toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports, toUInt64(max(max_slot)) AS max_slot, {gfee} FROM pulse.mint_daily WHERE mint = ? {mem_guard}`, `{gfee}` from `gfee_columns` 3556: `toUInt64(sumIf(gfee_lamports, day >= toDate('{d}'))) AS gfee_lamports, toUInt64(sumIf(gfee_unstamped_rows, day >= toDate('{d}'))) AS gfee_unstamped, {dust} AS gfee_dust, toUInt32(toYYYYMMDD(minIf(day, trades > 0))) AS first_day, toUInt64(minIf(min_slot, trades > 0)) AS first_slot` (`{dust}` = `toUInt64(sumIf(gfee_dust_rows, day >= toDate('{d}')))` or `toUInt64(0)`, chosen by `global_fees::dust_readable`, a schema probe at 3801).
- Gate before the read: `card_base_pregate` 3761 (cached verdict + per-mint trust, in memory only).

### CARD_BASE_BULK
Lane: background. Measured: pulse.mint_daily 39 calls/d, 79.9 GB/d, 18.0M rows/call (the whole table), p95 62.7 s, avg 7.3 s.
Feature: boot / reopen bulk base read for all restored cards. `exact_counters::boot_bulk` 5167 (boot) and `reopen_bulk` 5234, via `bulk_pass` 5275 -> `mint_daily::card_base_bulk` 3971. 16 hash buckets (`BULK_BUCKETS` 4285), each with a 120 s deadline (`BULK_DEADLINE_SECS` 4286); failed buckets are retried with backoff 30 s doubling to 10 min (4287-4288). 39 calls/d = about 2-3 boots per day at 16 buckets.
- .1 `bulk_counters_sql` 3912 (call 3991): `SELECT mint, toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count, toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports FROM pulse.mint_daily WHERE cityHash64(mint) % {buckets} = {bucket} GROUP BY mint {guard}`.
- .2 `bulk_counters_gfee_sql` 3928 (call 4007): same plus `{gfee}` columns, `WHERE cityHash64(mint) % {buckets} = {bucket} GROUP BY mint {guard}`.
- `{guard}` = `mem_guard_with_deadline_bg(max_secs)` with `max_secs = 120`. The predicate is a hash of the key column, so there is no key pruning: each bucket reads the whole table (1/16 of rows aggregated, all rows scanned).
- Result: about 395,641 result rows per call (`res_call`).

### CARD_BASE_PROBE
Lane: background. Brief. `mint_daily::card_presence` `mint_daily.rs:4071-4092` via `guarded_query(.., CARD_BASE_PROBE, Background, max_secs)`.
- SQL `card_presence_sql` 4058: `SELECT DISTINCT mint FROM pulse.mint_daily WHERE mint IN ({mints_in})`.
- Trigger: `exact_counters::probe_parked` (`registry/exact_counters.rs:4797`): safety presence probe for cards parked on an unproven zero, every 60 s (`PROBE_TICKS` 12 x 5 s TICK), at most 5,000 mints per pass, 500 mints per statement, deadline 30 s (4277-4281), retry 600 s.

### GATE_SCREEN
Lane: background (interactive for `traders.rs:614`, `trader_rollup.rs:344`). Not in tsv. Completeness gate for the `mint_daily` rollup (and the trader rollup). Observer: `start_mint_daily_gate_observer` `mint_daily.rs:2466` (client built with `GATE_SCREEN` shape 2471), every 270 s (`GATE_OBSERVER_INTERVAL` 2416), plus `rollup_verdict` refresh on demand when the 300 s cache is stale (2240, single-flight `RefreshFlight`). Measured cost (comment 2456): about 153 ms and 26 MiB per derive.
Per derive (`derive_verdict` 2103):
- .1 baked cutover `mint_daily_backfill::fetch_baked_cutover` `mint_daily_backfill.rs:1005`, shape MINT_DAILY_BACKFILL (not this slice): `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'mint_daily_mv'`.
- .2 ledger gap `backfill_gap_sql` 710 via `fetch_scalar_u64` 1425-1428 (stamped GATE_SCREEN): `SELECT toUInt64(count()) AS n FROM (SELECT DISTINCT partition_id FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active) WHERE toUInt32OrZero(partition_id) > 0 AND toUInt32OrZero(partition_id) < {cutover} AND toUInt32OrZero(partition_id) NOT IN (SELECT day FROM pulse.mint_daily_backfill_ledger FINAL)`.
- .3 stale fee-model days `stale_fee_model_days_sql` 1166: `SELECT toUInt64(count()) AS n FROM pulse.mint_daily_backfill_ledger FINAL WHERE done_at < toDateTime('{FEE_MODEL_EPOCH_UTC}', 'UTC') AND day NOT IN ({clean}) {mem_guard}`, `{clean}` = `fee_proved_days_sql` 1180: `SELECT day FROM {pending} WHERE mint = '{record}' GROUP BY day HAVING startsWith(argMax(reason, ver), 'reconcile:clean:') AND max(ver) > toUInt64(toUnixTimestamp(toDateTime('{FEE_MODEL_EPOCH_UTC}', 'UTC'))) * 1000` (`pending` = `rollup_repair::PENDING_TABLE`).
- .4 stale live fee days `stale_live_fee_days_sql` 1206: `SELECT toUInt64(count()) AS n FROM (SELECT arrayJoin([{list}]) AS day) WHERE day NOT IN ({clean}) {mem_guard}`.
- .5 ledgered days (zero floor) `ledgered_days_sql` 2796, call 2806-2809: `SELECT toUInt32(day) AS day FROM pulse.mint_daily_backfill_ledger FINAL ORDER BY day`.
- .6 MV identity `mv_identity_sql` `mint_daily_mv_since.rs:372`, call 380-383: `SELECT toUInt32(toYYYYMMDD(metadata_modification_time, 'UTC')) AS day, toString(uuid) AS uuid, create_table_query AS ddl FROM system.tables WHERE database = 'pulse' AND name = 'mint_daily_mv'`.
- .7 trader rollup gate (interactive) `terminal/traders.rs:476` `trader_pnl_backfill_gap_sql`, call 612-616, cached 300 s: same partition/ledger shape against `pulse.trader_pnl_backfill_ledger FINAL`. Trigger: the top-traders full refresh (`run_full_refresh` 1453).
- .8 trader rollup layout probe `trader_rollup::LAYOUT_PROBE_SQL` 302, call 342-345 (interactive, 2 s timeout, cached 300 s): `SELECT toUInt8(ifNull( (SELECT count() FROM system.columns WHERE database = 'pulse' AND table = 'trader_pnl_daily' AND name IN ('buy_tokens_e18', 'sell_tokens_e18')) = 2 AND (SELECT count() FROM system.tables WHERE database = 'pulse' AND name = 'trader_pnl_daily' AND positionCaseInsensitive(engine_full, ' TTL ') = 0) = 1, 0)) AS ready`.
- The fold screen / dedup confirm (`fold_candidates_sql` 1044, `dedup_rows_sql` 1141, hydrate of `mint_daily_confirmed` 1530) run in the same derive but under shape FOLD_CONFIRM, belong to another slice.

### MIN_MAX_SLOT
Lane: background. Not in tsv.
- Statement `candle_ord_headroom_probe_sql` `persistence/clickhouse.rs:16465`: mint-ordered mode `SELECT max(slot) FROM pulse.trades WHERE block_time >= now() - INTERVAL 2 DAY`, otherwise `SELECT max(slot) FROM pulse.trades`. `CH_TRADES_MINT_ORDERED` off in prod (tables.tsv shows slot-first), so the second text is the live one (primary-index answer, 129 rows read per comment 16457).
- Call sites: `trades_head_slot` 16477-16482 (from `restart_gap::probe_prev_committed` `restart_gap.rs:408`, 5 s timeout, at takeover) and `stream_trades_between` 17876-17880 (head probe of the restart gap replay, `st-indexerd.rs:8192`). Per boot / takeover.
- Unshaped use of the same text: `persistence/clickhouse.rs:7513` (`ingest pin` first-pin check, admin client).

### MINT_PRICE_SUMMARY
Lane: background. Two uses, both small.
- .1 MV creation instant: `summary_mv_created_sql` `trade_backfill.rs:2863`, call 3574-3577: `SELECT toInt64(toUnixTimestamp(metadata_modification_time)) AS created_unix FROM system.tables WHERE database = 'pulse' AND name = 'mint_price_summary_mv' {capped_guard_bg(5, 100000, 67108864)}`. Re-read at most every 60 s (`SUMMARY_MV_RETRY_SECS` 3229), only when a mint's summary read shows a first candle (3997); result is a process-wide horizon for the ATH seed.
- .2 backfill job client (`mint_price_summary_backfill.rs:186`, `start_mint_price_summary_backfill`, boot, flag `CH_MINT_PRICE_SUMMARY_BACKFILL`): the client default shape MINT_PRICE_SUMMARY covers `SOURCE_PARTITIONS_SQL` (98), `SUMMARY_SHAPE_SQL` (167), the system.tables wait loop (229), the `day_insert_sql` INSERT-SELECT from `pulse.candles_1s` (112) and `verify_sql` (145), a LEFT JOIN of `candles_1s` group-by against `mint_price_summary` group-by. Verify SQL: `SELECT countIf(isNotNull(s.ath) AND s.ath < c.ath - 1e-12) AS peak_mismatch, countIf(isNotNull(s.first) AND s.first > c.first) AS first_ts_mismatch, countIf(isNull(s.ath)) AS missing_mints, count() AS mints_checked FROM (SELECT mint, max(high) AS ath, min(ts) AS first FROM pulse.candles_1s GROUP BY mint) c LEFT JOIN (SELECT mint, max(ath_high) AS ath, min(first_ts) AS first FROM pulse.mint_price_summary GROUP BY mint) s USING (mint) SETTINGS join_use_nulls = 1, max_threads = 2, max_memory_usage = {DAY_INSERT_MAX_MEMORY_BYTES}, max_execution_time = {DAY_INSERT_MAX_SECS}`. Opt-in one-shot; its statements are unshaped by code (they ride the client default). SQL JOIN here.

### ATH_SEED
Lane: background. Measured: pulse.trades 5,777 calls/d, 5,001 GB/d (!!), 14.66M rows/call, p95 60 s, avg 5 s, 284 bad hours; pulse.candles_1m 49,662 calls/d, 1,564 GB/d, 578K rows/call, 28,034 bad hours. The two heaviest rows of this slice.
Feature: history seed of a card's all-time-high (`ath_market_cap_usd` / `ath_price_sol`), run at the tail of every counter rebuild (`seed_ath_from_history`, `trade_backfill.rs:3950`; doc 3920-3925: "No user request triggers it"). Called from `rebuild_counters_inner` after the rebuild (coverage queue settle, walk settle, history heal, gap healer touched-mint rebuild, see COUNTERS_REBUILD). Skipped when the card has `ath_history_seeded_at` and nothing was written since (`ath_seed_skip` 3042; ledger `ch_bounds::last_written_at`).
Ladder (3927-3948): 1) summary rung (.1); resolve the mint's lifecycle floor (`ch_bounds::resolve_floor` 775: anchored card, else rollup `earliest_floor`, else `creates_floor`); `covered` stops there; 2) column rung `mint_daily.high` (ATH_DAILY_HIGH_READ.1) when the fold is complete and the mint trusted (`ath_column_gate` 3315); 3) otherwise the raw gate `ath_raw_gate` 3707 (budgets in Redis: 8,000 fresh reads/day `DEFAULT_ATH_RAW_BUDGET_PER_DAY` 3107, over-cap memo 7 days 3188) may issue .2; 4) clean-candle check (.3) when the peak would raise the card; 5) USD history (.4).
- .1 summary peak `summary_peak_sql` 3766, call 3781-3785: `SELECT max(ath_high) AS max_high, toUnixTimestamp(min(first_ts)) AS min_ts_unix FROM pulse.mint_price_summary WHERE mint = ? {capped_guard_bg(5, 4000000, 536870912)}`.
- .2 raw trades peak `trades_max_price_sql_bounded` 3840 + `trades_max_price_body_sql` 3892, call 4145-4150 (deadline granted by the raw gate, at least 20 s `ATH_RAW_MIN_SECS` 3087; caps 50M rows and 2 GiB `ATH_RAW_MAX_ROWS/BYTES` 3094-3098, `read_overflow_mode = 'throw'`):
```
SELECT maxIf(greatest(open_price, price_sol) AS p, ohlc_eligible AND NOT {sentinel}) AS max_price FROM (SELECT {price_sol} AS price_sol, {open_price} AS open_price, {dust} AS is_dust, {eligible} AS ohlc_eligible FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0 AND is_wash_dust = 0) WHERE isFinite(price_sol) AND price_sol > 0 {capped_guard_bg(raw_secs, 50000000, 2147483648)}
```
`{price_sol}` = `terminal::candle_price_sql()` = `CANDLE_CLOSE_PRICE_SQL` (`terminal/mod.rs:888, 730`), `{open_price}` = `CANDLE_OPEN_PRICE_SQL` (726), `{dust}` = `CANDLE_DUST_COND_SQL` (722), `{eligible}` = `CANDLE_ELIGIBLE_SQL` (738), all macro-expanded multi-line expressions (brief, not quoted). `{sentinel}` = `sentinel_peak_sql("p")` 3916: `(p >= 18.4467 AND abs(p / 18.446744073709553 - 1) < 1e-12)`. `{pred}` = lifecycle floor `slot >= .. AND block_time >= ..` plus optional ceiling `slot <= summary horizon` (`ath_raw_ceiling`). One row. Dedup: none (max is replay-idempotent, comment 3814-3820). On the slot-first table the mint filter is not a key: the 5 TB/d.
- .3 clean-peak check `ath_clean_peak::read_clean_peak` (`ath_clean_peak.rs:349`) -> `read_clean_peaks_pruned` (`ath_clean_pruned.rs:1234`), the day-pruned multi-round read; fallback `read_clean_peak_existing` 379 with `clean_peak_sql_one` 247 (3 binds, one per `?`). Fallback SQL (251-277): `SELECT mint, max(if({clean}, high, 0.)) AS clean_high, max(high) AS raw_high, toInt64(toUnixTimestamp(min(ts))) AS first_bar, max(supply) AS supply_ui FROM (SELECT mint, ts, high, supply, multiIf(summary_first > toDateTime(86400), least(min(ts) OVER (PARTITION BY mint), summary_first), card_created > toDateTime(86400) AND min(ts) OVER (PARTITION BY mint) > card_created + toIntervalDay(300), card_created, min(ts) OVER (PARTITION BY mint)) AS first_ts, greatest(max(high) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN {n} PRECEDING AND 1 PRECEDING), max(high) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 1 FOLLOWING AND {n} FOLLOWING)) AS nb, median(high) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN {n} PRECEDING AND {n} FOLLOWING) AS mh FROM (SELECT b.mint AS mint, b.ts AS ts, b.bar_high AS high, s.supply AS supply, f.launch_ts AS summary_first, s.created AS card_created FROM (SELECT mint, ts, max(high) AS bar_high FROM pulse.candles_1m WHERE mint IN ({list}) GROUP BY mint, ts) AS b LEFT JOIN (SELECT mint, argMax(supply_raw, ver) / pow(10, argMax(decimals, ver)) AS supply, toDateTime(argMax(created_at, ver)) AS created FROM pulse.token_card WHERE chain = 'solana' AND mint IN ({list}) GROUP BY mint) AS s ON s.mint = b.mint LEFT JOIN (SELECT ps.mint AS mint, min(ps.first_ts) AS launch_ts FROM pulse.mint_price_summary AS ps WHERE ps.mint IN ({list}) GROUP BY ps.mint) AS f ON f.mint = b.mint WHERE isFinite(b.bar_high) AND b.bar_high > 0 AND NOT (b.bar_high >= 18.4467 AND abs(b.bar_high / 18.446744073709553 - 1) < 1e-12))) GROUP BY mint` (`{clean}` = `(supply <= 0 OR high * supply <= {MAX_FDV_SOL:?}) AND (ts < first_ts + {LAUNCH_SECS} OR ((nb = 0 OR high <= {ISOLATION_RATIO:?} * nb) AND high <= {MEDIAN_RATIO:?} * mh))`). SQL JOINs: candles_1m LEFT JOIN token_card LEFT JOIN mint_price_summary; window functions over the mint's whole 1m series. The pruned variant (`ath_clean_pruned.rs`: `day_bounds_sql` 869 over `pulse.candles_1m_day_high`, `round_sql` 926 per round with `UNION ALL` of per-segment sub-reads of `pulse.candles_1m`, `card_joins_sql` 847 same two LEFT JOINs) is multi-round and mostly brief here. `guarded_query(.., shape = ATH_SEED, Background, READ_SECS)` (1033-1040).
- .4 USD history high `usd_history_high_sql` 4255, call 4286-4292: `SELECT max(h) AS max_price FROM (SELECT u.ts AS ts, any(u.h) AS h, max(s.high) AS sh FROM (SELECT ts, max(high) AS h FROM pulse.candles_usd_1m WHERE mint = ? GROUP BY ts) AS u INNER JOIN pulse.candles_1m AS s ON s.ts = u.ts WHERE s.mint = ? GROUP BY u.ts) WHERE isFinite(h) AND h > 0 AND isFinite(sh) AND sh > 0 AND sh <= ? AND h / sh BETWEEN 1 AND 100000 {mem_guard_bg(10)}` (binds mint, mint, ceiling = card `ath_price_sol * (1 + 1e-9)`). SQL INNER JOIN candles_usd_1m with candles_1m on `ts` only (the mint equality is applied in both sides).
- Application-side reads-before-write: the summary answer decides whether the raw read runs; the result of .2 and .3 decides the `apply_ath_history_seed` (4229); everything is a max-merge into the card (never lowers).

### ATH_CANDLE_FLOOR
Lane: background. Measured: pulse.candles_1m 21,613 calls/d, 182.1 GB/d, 155,224 rows/call, p95 10.2 s, 77,286 bad hours (the tsv attributes the cost to candles_1m; the summary SQL itself is a mint_price_summary read, the candles cost is the clean check).
- .1 floor read (`ath_candle_floor.rs`): `floor_sql` 521, call 747-753 (`guarded_query`, READ_SECS 10): `SELECT mint, max(ath_high) AS max_high, toInt64(toUnixTimestamp(min(first_ts))) AS history_from FROM pulse.mint_price_summary WHERE mint IN ({list}) GROUP BY mint`. Lane: a drain every `TICK = 5 s` (97) of at most `BATCH = 500` mints (100) noted by `raise_ath_on_candle_basis` when a legacy USD ATH was converted; pending set mirrored in a Redis hash (`PENDING_KEY`).
- .2 clean check, call 775 `read_clean_peaks(ch, &need, ATH_CANDLE_FLOOR)`, same SQL as ATH_SEED.3 (batch `IN` list variant `clean_peak_sql` 232), for the mints the summary high would raise.
- .3 data-quality ATH lane (`fanout/data_quality.rs`): `ath_lane_loop` 1785 every `DQ_ATH_LANE_EVERY_SECS` = 60 (127), up to 500 mints (`pick_ath_batch` 1714 over `ath_wanted`, mints served on `Surface::Http` get noted when a card verdict is produced, 877-879), deadline 5 s, 3 attempts with backoff (156-158). If the column gate is open (`ath_daily_high::reading`), the daily route (ATH_DAILY_HIGH_READ.2) is used; the old route reads (call 1861-1867, `ath_sql` 1641): `SELECT mint, max(h) AS max_high, min(t) AS first_ts FROM (SELECT mint, maxIf(high, {candle_ok}) AS h, toInt64(min(ts)) AS t FROM pulse.candles_1m WHERE mint IN ({list}) GROUP BY mint UNION ALL SELECT mint, maxIf(ath_high, {summary_ok}) AS h, toInt64(min(first_ts)) AS t FROM pulse.mint_price_summary WHERE mint IN ({list}) GROUP BY mint) GROUP BY mint` with `{candle_ok}` = `isFinite(high) AND high > 0 AND abs(high - {s}) > {s} * 1e-12` (`s` = `U64_MAX_OVER_1E18`), `{summary_ok}` same on `ath_high`. Chunks of `DQ_ATH_LANE_CANDLE_CHUNK` = 40 mints (140) for mints distrusted by the rollup (`read_candle_chunks` 1917). Reads the whole `candles_1m` series of each mint (mint is the key prefix of `(mint, ts)`).
- Also tagged `ath_clean_pruned_tests.rs:1270,1319` (tests, ignored).

### ATH_DAILY_HIGH_READ
Lane: background. Not in tsv (small).
- .1 seed column read: `ath_daily_high::seed_high_sql` `ath_daily_high.rs:295`, call `trade_backfill.rs:4071` (shape at 4072): `SELECT toFloat64(max(high)) AS max_price FROM pulse.mint_daily WHERE mint = ?{from} {guard}` with `{from}` = ` AND day >= toDate(toDateTime({t}, 'UTC'))` from the lifecycle floor, `{guard}` = `mem_guard_with_deadline_bg(10)` (`ATH_DAILY_HIGH_READ_SECS` 3744). Taken instead of the raw trades read when the mint_daily `high` column fold is complete (`ath_column_gate` 3315). Discarded if a repair touched the mint mid-read (4080).
- .2 data-quality lane daily route: `ath_sql_daily` `fanout/data_quality.rs:1686`, call 2029-2035 (`read_daily`): `SELECT mint, max(h) AS max_high, minIf(t, t > 0) AS first_ts FROM ({daily} UNION ALL SELECT mint, maxIf(ath_high, {summary_ok}) AS h, toInt64(min(first_ts)) AS t FROM pulse.mint_price_summary WHERE mint IN ({list}) GROUP BY mint) GROUP BY mint` with `{daily}` = `ath_daily_high::dq_branch_sql` 311: `SELECT mint, maxIf(high, {usable}) AS h, minIf(t1, t1 > 0) AS t FROM (SELECT mint, toFloat64(max(high)) AS high, toInt64(toUnixTimestamp(argMinMerge(first_time))) AS t1 FROM pulse.mint_daily WHERE mint IN ({list}) GROUP BY mint, day) GROUP BY mint`. Same cadence as ATH_CANDLE_FLOOR.3 (every 60 s, up to 500 mints, deadline 5 s).
- Note: SEARCH_MINT_IN.10 runs the same text as .1 under another shape.

### ATH_REPAIR
Lane: background. `ath_auto_repair.rs`, boot one-shot survey per process (`run_once` 366, waits for registry hydrate, `HYDRATE_GRACE`). Only a pre-flight read, `preflight_contaminated` 452-492, client shape at 464 (client built per call).
- SQL `preflight_sql` 565: `SELECT DISTINCT mint FROM pulse.trades WHERE mint IN ({mint_list}) AND ohlc_side_pool = 0 AND ix_name NOT IN ({ix_list}){bound}`, `ix_list` = `fq::AFFECTED_IX_NAMES`, `bound` = lifecycle floor predicate per chunk (`plan_preflight_chunks` 520, chunk size `PREFLIGHT_CHUNK`). Guard via `with_guard_options(lane_guard_options(Background, PREFLIGHT_TIMEOUT))`. Application-side join: its input list comes from the chain pool sweep (`fq::sweep_foreign_quoted`, RPC), its output decides which cards' ATH is cleared (`plan_from_sweep` 433).

### RESERVES_LOOKUP
Lane: background. Measured: pulse.trades 77 calls/d, 79.4 GB/d, 16.2M rows/call, p95 60 s, avg 3.2 s, 281 bad hours.
- .1 newest priceable reserves `newest_priceable_reserves_sql_bounded` `trade_backfill.rs:2650`, call 2683-2687 in `bootstrap_price_if_unpriced` 2674: `SELECT virtual_sol_reserves, virtual_token_reserves, real_sol_reserves FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0 AND virtual_sol_reserves > 0 AND virtual_token_reserves > 0 ORDER BY slot DESC, event_index DESC LIMIT 1 {mem_guard}`. Trigger: a card with `price_sol == 0` and no last trade (a card with no price) during a counter rebuild; bound `BoundShape::PriceableReserves`. Result feeds `registry.bootstrap_backfill_price`. On the slot-first table with a floor bound, `ORDER BY slot DESC LIMIT 1` still needs a mint filter over many parts (the 16M rows/call).
- .2 DBC anchor read `dbc_reserve_heal::anchor_sql` `dbc_reserve_heal.rs:123`, call 224-233 (`guarded_query`, READ_SECS 10): `SELECT mint, slot, event_index, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves FROM pulse.trades WHERE slot IN ({slots}) AND mint IN ({mints}) AND startsWith(ix_name, 'dbc_') AND ohlc_side_pool = 0`. Loop `heal_pass` 213: every `TICK` = 600 s (45), batches of `BATCH` = 200 (47) cards whose DBC reserves disagree with their price, a card retried at most every 6 h (`RETRY_AFTER` 56). First pass waits for registry hydrate (up to 600 s). Application-side join: its `(mint, slot)` list comes from RAM cards (`candidates` 149). Slot-IN with a mint filter is a primary-key read on the slot-first table.

### WINDOW_BACKFILL
Lane: background, boot only. `backfill_windows_until` `persistence/clickhouse.rs:18940`, call site `st-indexerd.rs:8067` (only when a Redis snapshot slot exists, `if let Some(until_slot) = snapshot_slot`, 8054). After the durable-mints seed (8044) and before the restart replay. Re-primes each card's 5m/1h/6h/24h volume and buy/sell windows (window vitals are not snapshotted); only mints that already have a card are primed (comment 8055-8059).
- SQL `window_chunk_sql` 18825, one statement per 30,000-slot chunk (`CH_BOOT_CHUNK_SLOTS` default 30,000, clamp 5k-100k, 18801-18808) across `[until_slot - 270,000, until_slot]` (`SLOTS_PER_24H_PADDED` 18796); binds `slot >= ?`, `slot <= ?`:
`SELECT mint, toUnixTimestamp64Milli(block_time) AS block_time_ms, sol_amount_lamports, CAST(side AS String) AS side, slot, signature, event_index, CAST(venue AS String) AS venue, CAST(ix_name AS String) AS ix_name, token_amount_raw, token_decimals, token_decimals_known, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves, is_mayhem, pre_price_sol, post_price_sol, ohlc_side_pool, ohlc_main, {dust} FROM {table} WHERE block_time >= now() - INTERVAL 24 HOUR AND slot >= ? AND slot <= ? AND ohlc_side_pool = 0 ORDER BY slot ASC, signature ASC, event_index ASC {mem_guard}`
- `{table}` = `pulse.trades` or `pulse.trades_recent` (`TradesSource::bare`, chosen by `CH_TRADES_RECENT_READ` and the side-flag pin, 18958-18965); `{dust}` = `CAST(is_wash_dust AS UInt8) AS is_wash_dust` (trades) or `CAST(ix_name = 'wash_dust_buy' OR ix_name = 'wash_dust_sell' AS UInt8) AS is_wash_dust` (trades_recent). Streams the last 24 h of all trades (about 13M rows per chunk on trades per comment 18817-18818), duplicates dropped client side by `SlotDedup` (18872).
- Also an unshaped-by-id read inside the same function: `fold_proof::trades_recent_read_on` and `recent_side_flags_ready` (`read_ingest_pin(client, "trades_recent_side_flags_from")` -> `SELECT value FROM pulse.ingest_pins WHERE name = ? ORDER BY pinned_at ASC, value ASC LIMIT 1`, `persistence/clickhouse.rs:7356`).

### WINDOW_ROLLUP
Lane: background. DECLARED AND CODED BUT NOT CALLED. `fetch_window_rollup` `persistence/clickhouse.rs:19105` (shape at 19116); grep over `crates/` finds no caller (only doc comments at 7003, 13288, 19062). Also gated by `CH_WINDOW_MV` (default off, 9887).
- SQL `window_rollup_sql` 19065: `SELECT mint, sumIf(vol_sol, bucket >= now() - INTERVAL 5 MINUTE) AS vol_sol_5m, sumIf(vol_sol, bucket >= now() - INTERVAL 1 HOUR) AS vol_sol_1h, sumIf(vol_sol, bucket >= now() - INTERVAL 6 HOUR) AS vol_sol_6h, sum(vol_sol) AS vol_sol_24h, sumIf(buys, bucket >= now() - INTERVAL 5 MINUTE) AS buys_5m, sumIf(buys, bucket >= now() - INTERVAL 1 HOUR) AS buys_1h, sumIf(buys, bucket >= now() - INTERVAL 6 HOUR) AS buys_6h, sum(buys) AS buys_24h, sumIf(sells, bucket >= now() - INTERVAL 5 MINUTE) AS sells_5m, sumIf(sells, bucket >= now() - INTERVAL 1 HOUR) AS sells_1h, sumIf(sells, bucket >= now() - INTERVAL 6 HOUR) AS sells_6h, sum(sells) AS sells_24h, max(max_slot) AS max_slot FROM trade_rollup_5m WHERE bucket >= now() - INTERVAL 24 HOUR AND max_slot >= ? {mint_filter}GROUP BY mint {mem_guard}` where `{mint_filter}` is `AND mint = ? ` for a single mint. Table `trade_rollup_5m` (not in the tsv list of tables read here). No traffic in prod.

### CH_BOUNDS
Declared in `st-common/src/ch_shapes.rs:452` ("ClickHouse bounds (`ch_bounds`) probe"). NO call site: grep for `shape::CH_BOUNDS`, `CH_BOUNDS` and the string literal over `crates/` returns only the declaration and a tracing target `"ch_bounds"` at `ch_bounds.rs:853`. The `ch_bounds` module issues its statements under CREATES_LOOKUP (creates floor), MINT_DAILY_COUNTERS (rollup floor) and COUNTERS_BOUND_SHADOW (zero probe).

### LIVE_FRONTIER
Lanes: background (read), writer (insert). Not in tsv.
Feature: the live-committed frontier slot persisted as `pulse.watermark` row `id = 2`. Spawned loop `start_live_frontier` `live_frontier.rs:201`, tick `INTERVAL = 10 s` (86), leader only, flag `ST_LIVE_FRONTIER`.
- .1 read, `read_sql` 173, call 192 (`read_live_frontier`, client shape LIVE_FRONTIER via 209): `SELECT last_slot, toInt64(toUnixTimestamp64Milli(updated_at)) AS updated_at_ms FROM pulse.watermark FINAL WHERE id = {LIVE_FRONTIER_ROW_ID} {mem_guard}`. Called once at loop start (227, seeds `landed`) and by `resume::read_live_frontier` use (`resume.rs:1021`, restart gap planning at boot).
- .2 write: `insert_sql` 162 or `insert_watermark_logged` 150 (WAL), shape LIVE_FRONTIER, lane Writer (258). Read-before-write: the seed read decides the monotonic floor of later writes.

### TRADES_RECENT_SEED
Lane: writer. One-shot, flag `CH_TRADES_RECENT_SEED=1` (`trades_recent::seed_enabled`), spawned detached by `ensure_schema` (`persistence/clickhouse.rs:14173-14181`, claimed once per process 16641), `seed_trades_recent` 16667 (client shape at 16668, so every statement carries it). Seeds the 3-day `pulse.trades_recent` table (4 UTC day partitions, oldest first, `TRADES_RECENT_SEED_DAYS` 16544).
- .1 MV creation time `trades_recent_mv_created_sql` 16564: `SELECT toUInt32(coalesce(nullIf((SELECT min(value) FROM pulse.ingest_pins WHERE name = 'trades_recent_seed_created' AND chain = 'solana'), 0), toUInt64(toUnixTimestamp(metadata_modification_time)))) FROM system.tables WHERE database = 'pulse' AND name = 'trades_recent_mv'`.
- .2 per-day already-seeded probe `trades_recent_seeded_probe_sql` 16587: `SELECT toUInt64(count()) FROM pulse.trades_recent WHERE toYYYYMMDD(block_time) = {day} AND ingest_time < toDateTime64({created}, 3, 'UTC') + INTERVAL 1 SECOND {mem_guard_bg(60)}`. Read-before-write: skips the day when rows exist.
- .3 INSERT SELECT `trades_recent_seed_sql` 16599: `INSERT INTO pulse.trades_recent ({cols}) SELECT {cols} FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND block_time >= now() - INTERVAL {ttl} DAY AND {pred} SETTINGS insert_allow_materialized_columns = 1, max_threads = 2, max_insert_threads = 1, max_execution_time = 1800, max_memory_usage = {mem_bytes}` (a write; listed for completeness; about 20M rows per day).
- .4 `OPTIMIZE TABLE pulse.trades_recent PARTITION {day} FINAL` and .5 `SELECT toUInt64(count()) FROM pulse.trades_recent WHERE toYYYYMMDD(block_time) = {day} {mem_guard_bg(60)}` (16618) after each day.


## Part C: Reconcilers, analytics and one-off jobs (S3)


Source: repo solana-terminal at commit 7541a10fc9 (read through git objects). Line numbers are for that commit. Prod numbers are from `architect/robinhood-schema-design/evidence/phase1/top_shapes_7d.tsv`.

Reading notes:
* `{mem_guard}` / `{guard}` is the Background-lane SETTINGS clause (or URL options) built by `trade_backfill::guard_settings_lane` (`trade_backfill.rs:1737-1780`): `max_threads`, `max_bytes_before_external_group_by`, `max_bytes_before_external_sort`, `max_memory_usage` (2e9 default), `priority=10`, `read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`, `cancel_http_readonly_queries_on_client_close=1`, `max_execution_time`. `ch_mem_guard()` uses 60 s.
* A Query-level `.shape()` overrides the client-level shape (test `ch_shape.rs:362-397`).

Findings summary (5 most notable):
1. `quote_price_pool.rs:495-525`: the heaviest read of the slice (363.5 GB/day, 6.85 M rows per call) is a pulse.pools GROUP BY with a second scalar max(ver) scan, every 120 s while quote assets are unpriced.
2. `dev_ratio_state.rs:81-84` + `dev_ratio_reconciler.rs:1055-1058`: the per-creator sweep, fast lane, non-birth read and the `dev_lifetime` worker are dead code at this commit; only the boot seed (full pulse.creates scan), tail and point read run.
3. `persistence/clickhouse.rs:19678-19680`: persist_probe on pulse.holder_state is a whole-table `SELECT max(ver)` (450 M rows per call, 6 calls/day) at every boot/takeover.
4. `stonkfun_backfill.rs:550-556`: 8.99 M rows read per call on pulse.creates/token_card in 1,000-mint chunks over up to 300,000 pools; reruns at every boot unless the Redis ledger closes.
5. `cohort_backfill.rs:3981-3990` / `cohorts_relayout.rs:8-18`: one-mint cohort reads on pulse.cohorts cost 23.6 k rows per answer (1.03 TiB/day measured 2026-10-25); wallet-tracker ledger reads (61 sites) use a `wt:<name>` log_comment, invisible to the `shape=` rollup.


### pro_trader
Lane: background (client-level `.shape(shape::PRO_TRADER, Lane::Background)` at `crates/st-indexer/src/pro_trader_reconciler.rs:355` and `:902`). Writer lane for the one INSERT at `:2284`.
Feature: "Pro Traders" count on the trenches/pulse card (`pro_traders_count`, `smart_trader_pct`, pro chips). Internal job in st-indexerd, started by `start_pro_trader_reconciler` (`:870`). Two lanes: router lane (`spawn_router_lane`, hydrate at boot + every `ROUTER_REHYDRATE` = 6 h at `:1218`, tick 30 s at `:1211`) and the legacy profitable lane (`spawn_profitable_lane` `:1001`), which only runs when `PRO_TRADER_ROUTER=0` or `PRO_TRADER_SHADOW_COMPARE=1` (`profitable_lane_runs` `:935`, shadow flag opt-in `:941`). Skipped entirely when `CH_READ_ONLY` (`:893`).
`{mem_guard}` everywhere below = `mem_guard_with_deadline_bg(secs)` = ` SETTINGS max_threads=<bg threads>, max_bytes_before_external_group_by=<spill>, max_bytes_before_external_sort=<spill>, max_memory_usage=<CH_QUERY_MEM_BYTES default 2e9>, priority=10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1, cancel_http_readonly_queries_on_client_close=1, max_execution_time=<secs>` (`trade_backfill.rs:1695`, `:1737-1780`; the exact string is built from pairs, priority/cache only when `ch_query_lanes_enabled()`).
Prod measurement (top_shapes_7d.tsv): main_table pulse.trader_pnl_daily, 5 calls/day, 46.4 GB/day, 174,182,372 rows/call, avg 41 s, p95 113 s.

#### pro_trader.1 classify, rollup (profitable lane)
Source: `classify_rollup_sql()` `pro_trader_reconciler.rs:725-751`; call `classify()` `:769-776`, loop `:1014-1018`. Binds: `?` 1 = `threshold_lamports` (MIN_PNL_USD 1000 / sol_usd * 1e9, `:339,365`), `?` 2 = `MIN_CLOSED_POSITIONS` (5, `:341`). `CLASSIFY_ROLLUP_MAX_EXECUTION_SECS = 600` (`:219`). `WINDOW_START_DAY_SQL = "toDate(now('UTC'), 'UTC') - 28"` (`:161`).
```
SELECT trader FROM (
            SELECT trader,
                   sum(realized_lamports) AS pnl_lamports,
                   countIf(closed > 0 AND realized_lamports > 0) AS wins,
                   countIf(closed > 0) AS closed_positions
            FROM (
                SELECT mint, trader,
                       sum(sell_lamports)
                         - (sum(buy_lamports) / nullIf(sum(buy_tokens_raw), 0))
                           * least(sum(sell_tokens_raw),
                                   sum(buy_tokens_raw)) AS realized_lamports,
                       (sum(sell_tokens_raw) > 0) AS closed
                FROM pulse.trader_pnl_daily
                WHERE day >= {WINDOW_START_DAY_SQL}
                GROUP BY mint, trader
                HAVING sum(buy_tokens_raw) > 0
            )
            GROUP BY trader
            HAVING pnl_lamports >= ?
               AND closed_positions >= ?
               AND wins * 2 >= closed_positions
        ) {mem_guard}, optimize_aggregation_in_order = 1
```
Table pulse.trader_pnl_daily; columns mint, trader, day, sell_lamports, buy_lamports, buy_tokens_raw, sell_tokens_raw. Predicate: `day >= today-28` (range). No JOIN. Two-level GROUP BY (mint,trader then trader). No ORDER BY, no LIMIT, no FINAL/argMax (sums over the daily partials). Result: one row per pro wallet (about 48,629 per the code comment at `:467`, `:228`). Frequency: every `refresh_interval()` (default 600 s, clamp 300..86400, `:98,:115-118`), only on the profitable lane. Source choice by `classify_source` (`:494`): rollup if `TRADER_PNL_ROLLUP_READ` or (`PRO_TRADER_ROLLUP` default on and coverage proven), else raw. Failure retry 5/10/20 min (`next_classify_delay` `:695`). Result is installed only when non-empty (`installable` `:857`).

#### pro_trader.2 classify, raw (fallback / when coverage is unproven)
Source: `classify_sql()` `:394-421`, call `:801-805`. Same binds. `CLASSIFY_MAX_EXECUTION_SECS = 1800` (`:182`). `{mem_guard}` here is `classify_mem_guard()` (`:250-258`): ` SETTINGS max_threads = 2, max_memory_usage = 2400000000, max_bytes_before_external_group_by = <derived>, max_bytes_before_external_sort = <derived>, max_temporary_data_on_disk_size_for_query = 8589934592`. `WINDOW_START_SQL = "toDateTime(toDate(now('UTC'), 'UTC') - 28, 'UTC')"` (`:164`).
```
SELECT trader FROM (
            SELECT trader,
                   sum(realized_lamports) AS pnl_lamports,
                   countIf(closed > 0 AND realized_lamports > 0) AS wins,
                   countIf(closed > 0) AS closed_positions
            FROM (
                SELECT trader,
                       sumIf(sol_amount_lamports, side = 'sell')
                         - (sumIf(sol_amount_lamports, side = 'buy')
                             / nullIf(sumIf(token_amount_raw, side = 'buy'), 0))
                           * least(sumIf(token_amount_raw, side = 'sell'),
                                   sumIf(token_amount_raw, side = 'buy')) AS realized_lamports,
                       (sumIf(token_amount_raw, side = 'sell') > 0) AS closed
                FROM pulse.trades
                WHERE ohlc_side_pool = 0 AND block_time >= {WINDOW_START_SQL}
                GROUP BY trader, mint
                HAVING sumIf(token_amount_raw, side = 'buy') > 0
            )
            GROUP BY trader
            HAVING pnl_lamports >= ?
               AND closed_positions >= ?
               AND wins * 2 >= closed_positions
        ) {mem_guard}, max_execution_time = {CLASSIFY_MAX_EXECUTION_SECS}
```
Table pulse.trades; columns trader, mint, side, sol_amount_lamports, token_amount_raw, ohlc_side_pool, block_time. Range scan of 28 days of trades (code comment says 485M rows, 58.94 GiB, `:298`). Same schedule as .1; the code says it spills 7.6-8.0 GiB per run (`:247`). Window deliberately 28 d to stay off the 30-day cold tier (`:122-129`).

#### pro_trader.3 coverage gap probe (only when MV does not cover window)
`classify_window_gap_sql(cutover)` `:604-623`, call `:653`. `{mem_guard}` = `mem_guard_with_deadline_bg(120)` (`COVERAGE_PROBE_MAX_EXECUTION_SECS` `:631`). Only issued when the MV cutover is inside the window, never on the steady prod path (`:646-648`).
```
SELECT toUInt64(count()) AS n FROM \
         (SELECT DISTINCT partition_id FROM system.parts \
          WHERE database = 'pulse' AND table = 'trades' AND active) \
         WHERE toUInt32OrZero(partition_id) >= toYYYYMMDD({WINDOW_START_DAY_SQL}) \
           AND toUInt32OrZero(partition_id) < {cutover_id} \
           AND (toUInt32OrZero(partition_id) NOT IN \
                    (SELECT day FROM pulse.trader_pnl_backfill_ledger FINAL) \
                OR toUInt32OrZero(partition_id) NOT IN \
                    (SELECT toYYYYMMDD(day) FROM pulse.trader_pnl_daily \
                     WHERE day >= {WINDOW_START_DAY_SQL} \
                       AND day < toDate('{cutover_iso}') \
                     GROUP BY day)) \
         {mem_guard}
```
Tables: system.parts, pulse.trader_pnl_backfill_ledger (FINAL), pulse.trader_pnl_daily (`day` range). One row. Uses IN-subqueries (SQL semi-joins).

#### pro_trader.4 baked cutover (read of system.tables)
Every classify iteration (`probe_window_coverage` `:641-645`) calls `trader_pnl_backfill::fetch_baked_cutover` (`trader_pnl_backfill.rs:698-710`), which is tagged `shape::PNL_BACKFILL` not PRO_TRADER. SQL: `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'trader_pnl_daily_mv'`. (Belongs to another slice's shape; noted for completeness.)

#### pro_trader.5 router users, raw window read
`router_users_sql()` `:1279-1288`, called by `window_read` `:1771` from `fetch_router_users` `:1723`. `{mem_guard}` = bg guard with `ROUTER_HYDRATE_MAX_EXECUTION_SECS = 300` (`:1229`). Client deadline 360 s (`:1672`). Row bound `ROUTER_USERS_MAX_ROWS = 2_000_000` (`:1252`).
```
SELECT DISTINCT trader FROM pulse.trades \
         WHERE ohlc_side_pool = 0 AND block_time >= {WINDOW_START_SQL} \
           AND router_fee_gross_lamports > 0 \
           AND trader != '' \
         LIMIT {ROUTER_USERS_MAX_ROWS} {mem_guard}
```
Table pulse.trades; columns trader, ohlc_side_pool, block_time, router_fee_gross_lamports. Range on block_time (28 d). Code says EXPLAIN ESTIMATE 567.7 M rows for the raw window (`:1314`, prod 2026-10-25). Frequency: router-lane hydrate at boot and every 6 h as a safety net once the lane holds a set (`ROUTER_REHYDRATE` `:1218`); retried on backoff when failed/empty. Default path (`PRO_TRADER_P1_FROM_ROLLUP` is opt-in, `:1480`).

#### pro_trader.6 router users, rollup window read (opt-in `PRO_TRADER_P1_FROM_ROLLUP=1`)
`router_users_rollup_sql(days)` `:1319-1330`, called `:1741` from `fetch_router_users_from_rollup` `:1731`.
```
SELECT DISTINCT trader FROM pulse.trader_pnl_daily \
         WHERE day >= {WINDOW_START_DAY_SQL} \
           AND toYYYYMMDD(day) IN ({list}) \
           AND router_trades > 0 \
           AND trader != '' \
         LIMIT {ROUTER_USERS_MAX_ROWS} {mem_guard}
```
`{list}` = comma-joined `YYYYMMDD` ints of proven days (`day_list` `:1355`). Code says 118.7 M rows estimate (`:1312`).

#### pro_trader.7 router users, raw remainder (proven days cut out)
`router_users_rest_sql(days)` `:1338-1351`, call `:1758`.
```
SELECT DISTINCT trader FROM pulse.trades \
         WHERE ohlc_side_pool = 0 AND block_time >= {WINDOW_START_SQL} \
           AND toYYYYMMDD(block_time) NOT IN ({list}) \
           AND router_fee_gross_lamports > 0 \
           AND trader != '' \
         LIMIT {ROUTER_USERS_MAX_ROWS} {mem_guard}
```
Prunes by the trades partition key `toYYYYMMDD(block_time)`; 5.1 M rows estimate (today only, `:1337`).

#### pro_trader.8 day proofs (rollup path only)
`day_proofs_sql()` `:1383-1400`, run by `read_day_proofs` (called `:1733`, `:1744`; twice per rollup read).
```
SELECT w.day AS day, w.wm AS wm, r.newest_reason AS newest FROM \
           (SELECT toUInt32OrZero(partition_id) AS day, \
                   toUInt64(max(greatest(toUInt64(max_block_number), data_version))) AS wm \
            FROM system.parts \
            WHERE database = 'pulse' AND table = 'trades' AND active \
            GROUP BY partition_id) AS w \
         LEFT JOIN \
           (SELECT day, argMax(reason, ver) AS newest_reason \
            FROM pulse.mint_daily_repair_pending \
            WHERE mint = '{record}' AND day >= toYYYYMMDD({WINDOW_START_DAY_SQL}) \
            GROUP BY day) AS r USING day \
         WHERE w.day >= toYYYYMMDD({WINDOW_START_DAY_SQL}) \
         SETTINGS max_execution_time = 30, join_use_nulls = 0
```
SQL JOIN (LEFT, USING day) of system.parts and pulse.mint_daily_repair_pending (key `mint = RECORD_MINT`, argMax by `ver`). `{record}` = `trader_pnl_check::RECORD_MINT`.

#### pro_trader.9 rollup rewrite guard (rollup path only)
`rollup_guard_sql()` `:1555-1571`, `read_rollup_guard` `:1587` (60 s client timeout), called before and after the rollup read.
```
SELECT argMax(owner, at) AS owner, \
         toInt64(toUnixTimestamp64Milli(max(at))) AS at_ms, \
         toInt64(dateDiff('second', max(at), now64(3))) AS age, \
         ifNull((SELECT toUInt64(count()) FROM \
           (SELECT mint, day, argMax(reason, ver) AS newest \
            FROM pulse.mint_daily_repair_pending \
            WHERE startsWith(mint, '{PNL_INTENT_PREFIX}') \
              AND day >= toYYYYMMDD({WINDOW_START_DAY_SQL}) \
            GROUP BY mint, day) \
          WHERE newest = 'pnl_intent'), 0) AS pending \
         FROM pulse.candle_repair_owner WHERE lane = '{PNL_REWRITE_LANE}' \
         SETTINGS max_execution_time = 30
```
Tables pulse.candle_repair_owner (lane eq), pulse.mint_daily_repair_pending (prefix + day range, argMax by ver).

#### pro_trader.10 rebuild-switch probe (rollup path only)
`trader_pnl_rebuild::rollup_switched(ch, shape::PRO_TRADER, Background)` `pro_trader_reconciler.rs:1692-1697` -> `read_objects_as` `trader_pnl_rebuild.rs:1365`, SQL from `objects_sql()` `:1351`:
`SELECT name, toString(uuid) AS uuid, engine_full, comment, create_table_query FROM system.tables WHERE database = 'pulse' AND name IN ({names})` (names = LIVE, LIVE_MV, NEXT, NEXT_MV, STAGE, OLD_MV, PREV consts). Only when `PRO_TRADER_P1_FROM_ROLLUP` is on (`:1690`).

#### pro_trader.11 durable Axiom users read
`axiom_users_sql(tip_signal)` `:1811-1823`, call `:1846`, via `fetch_axiom_users` `:1843` from `read_due` (`:1899`). Same bg guard (300 s).
```
SELECT DISTINCT wallet AS trader FROM {AXIOM_USERS_TABLE} \
         WHERE wallet != '' {tip_filter}\
         LIMIT {AXIOM_USERS_MAX_ROWS} {mem_guard}
```
`AXIOM_USERS_TABLE = "pulse.axiom_users"` (`:1784`), `tip_filter` is `""` or `"AND source != 'tip' "`. `AXIOM_USERS_MAX_ROWS = 2_000_000` (`:1794`). Full table read (membership set).

#### pro_trader.12 tip-only Axiom users read
`axiom_tip_users_sql()` `:1831-1838`, call `:1858`, only when tip signal on and previous read gave rows.
```
SELECT DISTINCT wallet AS trader FROM {AXIOM_USERS_TABLE} \
         WHERE wallet != '' AND source = 'tip' \
         LIMIT {AXIOM_USERS_MAX_ROWS} {mem_guard}
```

Writes under this shape (not reads): `INSERT INTO pulse.axiom_users` (`write_axiom_users` `:2256-2297`, Writer lane, via `ch_wal::insert_outside` or direct insert).
Expected result shapes: .1/.2 one column list of wallets (tens of thousands); .5-.7, .11, .12 up to 2 M wallets; others one row or a few dozen rows.
Read-before-write: .5/.7/.11 results are merged into the in-memory set and wallets from the window not in the table are written to `pulse.axiom_users` (module doc `:44-47`). INFERRED that the diff against the durable read happens in memory (`RouterLane`).
### dev_ratio
Lane: background (client-level shape `dev_ratio_reconciler.rs:861`; `guarded_query(.., shape::DEV_RATIO, ChLane::Background, secs)` at `:464`, `:971`, `dev_ratio_state.rs:1327,1361,1388,1502,1515`). `guarded_query` (`trade_backfill.rs:1832-1840`) sets the lane guard (memory budget, `priority=10`, `max_execution_time=<secs>`, cancel-on-close) as URL options, never as in-SQL SETTINGS.
Feature: dev ratio `migrated/launched` on the trenches / pulse token card (`dev_ratio_reconciler.rs:1-17`), plus the HTTP panel read (`http_server.rs:8543` mentions the map). Boot step: `start_dev_ratio_reconciler` called from `bin/st-indexerd.rs:28794`.
IMPORTANT (live path): at 7541a10fc9 `dev_ratio_state::enabled()` is hard-coded `true` (`dev_ratio_state.rs:81-84`, "always on since 2026-10-25"), and `start_dev_ratio_reconciler` returns right after `dev_ratio_state::spawn` (`dev_ratio_reconciler.rs:1055-1058`). So only .6-.9 below run in production code. .1-.5 (sweep, fast lane, non-birth read) are unreachable at this commit (the sweep tokio task is spawned after the return, `:1073`). The prod measurement for this shape in top_shapes_7d.tsv was not listed in the top 66 rows.

#### dev_ratio.1 non-birth exclusion list (DEAD at this commit)
`non_birth_sql()` `dev_ratio_reconciler.rs:344-362`; call `refresh_non_birth` `:460-467` (guarded_query, 60 s server, 70 s client), hourly (`NON_BIRTH_REFRESH` `:238`). `{covered}` = `dev_lifetime::covered_venue_sql_list()` (`dev_lifetime.rs:382`), `{pools}` = `pool_native_venue_sql_list()` (`:368`), both compile-time venue labels.
```
SELECT creator, mint FROM (\
         SELECT c AS creator, mint FROM (SELECT mint, \
         argMin(creator, block_time) AS birth_creator, groupUniqArray(creator) AS creators \
         FROM pulse.creates \
         WHERE mint IN (SELECT mint FROM pulse.creates WHERE venue NOT IN ({covered})) \
         GROUP BY mint HAVING length(creators) > 1) \
         ARRAY JOIN creators AS c WHERE c != birth_creator \
         UNION DISTINCT \
         SELECT creator, mint FROM pulse.creates \
         WHERE venue IN ({pools}) AND mint IN (SELECT mint FROM pulse.graduations) \
         AND (mint, creator) NOT IN (SELECT mint, creator FROM pulse.creates \
         WHERE venue NOT IN ({pools}) AND mint IN (SELECT mint FROM pulse.graduations))\
         ) LIMIT {NON_BIRTH_READ_LIMIT}
```
Tables pulse.creates (self-semi-join), pulse.graduations (IN). ARRAY JOIN, UNION DISTINCT, argMin(creator, block_time), groupUniqArray. LIMIT 100001 (`:246-247`). Result about 965 pairs (`:331`). Code says 15.96 M rows / 1.24 GiB read (`:333`).

#### dev_ratio.2 launched count per creator (DEAD at this commit)
`launched_sql` `:903-925`, call `:1155-1160` via `count_by_creator` `:954` (server 20 s `COUNT_QUERY_MAX_SECS` `:234`, client 30 s). Every `DEV_RATIO_SWEEP_SECS` (default 300 s, clamp 30..3600, `:124-126`). `{in_list}` = quoted base58 creators of on-screen tokens (`quote_creator_list` `:893`), `{exclude}` = `non_birth.clause` (`:433`) = ` AND (mint, creator) NOT IN (('m','c'),...)` or empty; `{extra}` from `lifetime_columns` (`:829`): with no fill marks `toUInt32(0) AS uncovered, toUInt32(0) AS since_fill`, else `toUInt32(uniqExactIf(mint, venue NOT IN ({covered}))) AS uncovered, toUInt32(uniqExactIf(mint, {since})) AS since_fill`, where `{since}` is `venue NOT IN ({covered}) OR toUnixTimestamp64Milli(block_time) > transform(creator, CAST([{keys}] AS Array(String)), CAST([{vals}] AS Array(Int64)), toInt64(9223372036854775807))` (`:808-812`).
```
SELECT creator, toUInt32(count(DISTINCT mint)) AS n, {extra} \
         FROM pulse.creates WHERE creator IN ({in_list}){exclude} GROUP BY creator
```
Table pulse.creates; filter creator IN (about 130-180 values); served by projection `p_by_creator` (comment `:111-117`). Code-comment measurement: 19,998 calls/week, 2.5 M rows/call, 8.8 TiB/week (`:109-112`).

#### dev_ratio.3 graduated count per creator (DEAD at this commit)
`migrated_sql` `:929-946`, call `:1171-1176`.
```
SELECT c.creator AS creator, toUInt32(count(DISTINCT g.mint)) AS n, {extra} \
         FROM pulse.graduations g INNER JOIN pulse.creates c ON g.mint = c.mint \
         WHERE c.creator IN ({in_list}){exclude} GROUP BY c.creator
```
SQL INNER JOIN graduations x creates on mint. `{extra}` with `g.block_time`, `c.creator`, `c.venue`, `g.mint`, `with_uncovered=false` (`:933-940`).

#### dev_ratio.4 fast lane (DEAD at this commit)
`fast_sql` `:549-558`, call `:748-753`, every `DEV_RATIO_FAST_SECS` (default 3 s, `:176`), only for cards still unknown and 4 s old (`:201`); server 5 s (`FAST_QUERY_MAX_SECS` `:283`).
```
SELECT creator, toUInt32(uniqExact(mint)) AS n, \
         toUInt32(uniqExactIf(mint, mint IN (SELECT mint FROM pulse.graduations \
         WHERE mint IN (SELECT mint FROM pulse.creates WHERE creator IN ({in_list}))))) \
         AS graduated, \
         groupUniqArrayIf(mint, mint IN ({card_mints})) AS counted \
         FROM pulse.creates WHERE creator IN ({in_list}){exclude} GROUP BY creator
```

#### dev_ratio.5 durable lifetime lookup (shape DEV_LIFETIME, DEAD at this commit; see dev_lifetime below)

#### dev_ratio.6 seed (LIVE, once per boot, per leader)
`seed_sql()` `dev_ratio_state.rs:619-630`, call `run_seed` `:1321-1346` (guarded_query, 120 s server, 150 s client, `.with_option("optimize_aggregation_in_order","1")`). Retry backoff 30 s..300 s (`:1271-1272`, `:1316`). `{pools}` = `pool_native_sql_list()` (`:591`).
```
SELECT birth AS creator, mint, toUInt8(graduated) AS graduated, \
         toUInt8(has(lp, birth)) AS launchpad FROM (\
         SELECT mint, \
         argMin(creator, (block_time, -toUnixTimestamp64Milli(ingest_time))) AS birth, \
         groupUniqArrayIf(creator, venue NOT IN ({pools})) AS lp, \
         mint IN (SELECT mint FROM pulse.graduations) AS graduated \
         FROM pulse.creates GROUP BY mint)
```
Full scan of pulse.creates grouped by mint (about 4.9 M mints out, 5.45 M rows / 611 MiB read, 3.3 s, 0.98 GiB peak per the comment `:614-617`); `mint IN (SELECT mint FROM pulse.graduations)`. Streamed with a cursor into an in-RAM map (`SeedBuilder`).

#### dev_ratio.7 seed graduations (LIVE, once per boot)
`seed_graduations_sql()` `:638-640`, call `:1358-1364`.
`SELECT mint FROM pulse.graduations` (about 410 k rows, one column, no filter).

#### dev_ratio.8 takeover tail (LIVE, once, 120 s after the seed)
`tail_creates_sql(since_ms)` `:690-695` and `tail_graduations_sql(since_ms)` `:697-702`, calls `fetch_tail` `:1498-1525` (60 s server each). `TAIL_AFTER = 120 s` (`:1275`), reach back `TAIL_OVERLAP_MS = 120000` (`:1277`).
```
SELECT mint, creator, toString(venue) AS venue FROM pulse.creates \
         WHERE ingest_time >= fromUnixTimestamp64Milli(toInt64({since_ms}))
SELECT mint FROM pulse.graduations \
         WHERE ingest_time >= fromUnixTimestamp64Milli(toInt64({since_ms}))
```
`ingest_time` is not in the sort key; scans that one column (about 5 M rows, 40 MB per the comment `:689`).

#### dev_ratio.9 point read of a mint (LIVE, per event)
`resolve_sql()` `:653-658`, `point_read` `:1384-1403` (`.bind(mint)`, 3 s server, 5 s client; `POINT_MAX_SECS` `:1281`). Triggered when a create for an already known mint arrives under another creator; at most `RESOLVES_PER_PASS = 4` per paint pass (`:1287`), retry 30 s (`:1283`).
```
SELECT creator, toString(venue) AS venue, \
     toUnixTimestamp64Milli(block_time) AS block_time_ms, \
     toUnixTimestamp64Milli(ingest_time) AS ingest_ms \
     FROM pulse.creates WHERE mint = ?
```
Table pulse.creates, `mint =` (sort key). Rows: a handful per mint.

### dev_lifetime
Lane: background (`guarded_query(.., shape::DEV_LIFETIME, Background, 20)` `dev_lifetime.rs:1628-1634`); writer lane for the INSERT (`:1550-1553`).
Feature: on-chain "lifetime" launch history of a dev (creator), durable cache `pulse.creator_launch_history` (`TABLE` `dev_lifetime.rs:160`). Started only by `dev_lifetime::start_fill_worker` (`dev_ratio_reconciler.rs:1066`), which is spawned AFTER the early return at `:1055-1058`; so it is NOT running at 7541a10fc9 (INFERRED from the control flow; no other caller, grep `start_fill_worker` shows only `:1066`).
#### dev_lifetime.1 durable lookup (DEAD at this commit)
`lookup_sql(in_list)` `dev_lifetime.rs:526-535`, `load_durable` `:1617-1670`, chunks of `LOOKUP_CHUNK = 200` creators (`:213`), once per fill plan (about every 300 s sweep).
```
SELECT creator, toInt64(toUnixTimestamp64Milli(filled_at)) AS filled_at_ms, \
         toUInt32(pump_created + dbc_created + launchlab_created) AS chain_created, \
         toUInt32(pump_migrated + dbc_migrated + launchlab_migrated) AS chain_migrated, \
         complete, toInt64(toUnixTimestamp64Milli(read_at)) AS read_at_ms \
         FROM {TABLE} WHERE creator IN ({in_list}) \
         ORDER BY creator, read_at DESC LIMIT 1 BY creator
```
Table pulse.creator_launch_history, creator IN (point lookups on sort key, INFERRED sort key starts with creator from the comment "point read on the sort key" `:1612`), `LIMIT 1 BY creator` newest `read_at`.
Write: `INSERT INTO pulse.creator_launch_history` (`write_rows` `:1540-1580`), batched at `FLUSH_ROWS`.
### quote_price_pool
Lane: background (`.shape(shape::QUOTE_PRICE_POOL, Lane::Background)` `quote_price_pool.rs:1169`).
Feature: internal job, rung 3 of the quote-asset price book: prices a quote asset (a token used as the quote side) from a Meteora DAMM v2 pool account when no swap/DAS price exists (module doc `:1-90`). Boot step: `st_indexer::quote_price_pool::spawn(...)` at `bin/st-indexerd.rs:28324`; tick `refresh_once` (`:1016`) every `QUOTE_PRICE_POOL_INTERVAL_SECS` (default 120 s, floor 10 s, ceiling = quote-book TTL/2, `:361-407`). Master switch `QUOTE_PRICE_POOL_ENABLED` default on (`:351`). A tick reads ClickHouse only when `take_work(1000 assets, ZERO lead)` returns assets that have no price or an expired one (`:1023-1032`), so 721 calls/day measured is below the 720/day tick maximum (INFERRED from 120 s cadence).
Prod measurement: pulse.pools, 721 calls/day, 363.5 GB/day (the heaviest shape in this slice), 6,851,382 rows read per call, avg 908 ms, p95 10.1 s, 176 bad hours.
Source: `discovery_sql` `quote_price_pool.rs:495-525`, call `discover` `:1160-1192` (10 s server `DISCOVERY_DEADLINE_SECS` `:230`, 15 s client). Guard as URL options (`discovery_options` `:531`: `guard_settings_lane(mem, 10, Background)`), no in-SQL SETTINGS. `{list}` = quoted base58 of up to `max_assets_per_tick()` (default 1,000, max 5,000, `:340`) assets; `{per_asset}` = `pools_per_asset()` default 4 (`:267`); `{window_slots}` = `freshness_window_slots(ttl)` = ttl/500ms, 600 slots at 300 s TTL (`:411`).
```
SELECT asset, pool, anchor, last_fill_slot \
         FROM ( \
            SELECT \
                mint AS asset, \
                pool, \
                argMax(quote_mint, ver) AS anchor, \
                argMax(retired, ver) AS newest_retired, \
                argMax(sol_reserve_lamports, ver) AS depth_lamports, \
                max(ver) AS last_fill_slot \
            FROM pulse.pools \
            WHERE venue = 'meteora_damm_v2' \
              AND quote_mint IN ('{WSOL_MINT_B58}','{USDC_MINT_B58}') \
              AND mint IN ({list}) \
            GROUP BY mint, pool \
         ) \
         WHERE newest_retired = 0 \
           AND last_fill_slot + {window_slots} >= (SELECT max(ver) FROM pulse.pools) \
         ORDER BY asset, depth_lamports DESC, pool \
         LIMIT {per_asset} BY asset
```
Const values: `WSOL_MINT_B58` = So11111111111111111111111111111111111111112, `USDC_MINT_B58` = EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v (`:241-242`).
Table pulse.pools (read without FINAL; argMax by `ver` per (mint,pool)); columns mint, pool, quote_mint, retired, sol_reserve_lamports, ver, venue. Predicates: `venue =` eq, `quote_mint IN` (2 values), `mint IN` (up to 1,000). Scalar subquery `(SELECT max(ver) FROM pulse.pools)` is a second full read of the `ver` column of the same table. Output: up to 4 pools per asset, typically tens of rows (code measures about 29 fresh pools, `:60`). `LIMIT n BY asset`.
Application-side join: the asset list comes from the in-memory `QuotePriceBook.take_work` (`:1023`) and the result rows feed `getMultipleAccounts` RPC reads (`read_pool_accounts` `:1358`), not other ClickHouse queries.
Notes: statements over 8 KiB POST with readonly=1, which is why guards ride URL options (comment `:485-494`, 480 of 556 runs died on Code 164 before that fix).

### pool_topology
Lane: background for reads (client-level `.shape(shape::POOL_TOPOLOGY, Lane::Background)` `pool_topology.rs:409`, repeated per call `:1208`, `:1519`, `:1710`); writer lane for the INSERT (`:573`, `:602`).
Feature: internal. The writer of `pulse.pools` (pool topology for the terminal pool switcher) plus three BOOT SEEDS of in-memory quote/pool-orientation state. The reads are boot-only: `pool_topology::spawn_boot_seeds(registry.quote_asset_card_mints())` at `bin/st-indexerd.rs:27751` (after a planned cutover: `spawn_boot_seeds_after` `:27746`, post first live publish). Each read runs once per process boot; none runs in steady state. `DEPTH_MAX_AGE_SECS = 3600` (`st-indexer-parsers/.../quote_leg.rs:240`). All client-timeout = server deadline `ANCHOR_DEPTH_SEED_DEADLINE_SECS` 20 s + 5 s (`:1109`).
Not in top_shapes_7d.tsv top rows (boot-only, tiny).

#### pool_topology.1 anchor-depth seed
`anchor_depth_seed_sql(limit, max_age_secs)` `:1140-1184`, call `seed_anchor_depths` `:1199-1218`. `{guard}` = ` SETTINGS ...` from `mem_guard_for_with_deadline_lane(mem, 20, Background)` (in-SQL SETTINGS; the statement is short, no IN list over 8 KiB). `{venues}` = `'raydium_cpmm','raydium'` (`ANCHOR_DEPTH_SEED_VENUES` `:1119`), `{anchors}` = WSOL, USDC, USD1 mint b58, limit 20,000 (`:1106`), `max_age_secs` 3,600.
```
SELECT mint, pool, depth_lamports, measured_at \
         FROM ( \
            SELECT \
                mint, \
                pool, \
                argMax(sol_reserve_lamports, ver) AS depth_lamports, \
                argMax(quote_mint, ver) AS anchor, \
                argMax(retired, ver) AS newest_retired, \
                argMax(pool_kind, ver) AS newest_kind, \
                toUInt64(toUnixTimestamp(argMax(ingest_time, ver))) AS measured_at \
            FROM pulse.pools \
            WHERE ingest_time >= now() - INTERVAL {max_age_secs} SECOND \
              AND venue IN ({venues}) \
            GROUP BY mint, pool \
         ) \
         WHERE depth_lamports > 0 \
           AND newest_retired = 0 \
           AND newest_kind = 'amm' \
           AND anchor IN ({anchors}) \
         ORDER BY depth_lamports DESC, pool \
         LIMIT {limit} {guard}
```
Table pulse.pools; range on `ingest_time` (last 1 h, not the sort key per the dev_ratio comment about ingest_time), IN on venue; argMax by `ver`, no FINAL. Output up to 20,000 rows.

#### pool_topology.2 last-primary seed (live trades)
`last_primary_seed_sql(mints, max_age_secs)` `:1299-1323`, executed by `fetch_last_primary_rows` `:1511-1528` (guard as URL options `last_primary_seed_options` `:1332`). Input list: up to `LAST_PRIMARY_SEED_LIMIT = 2,000` ADOPTED quote-asset card mints from `registry.quote_asset_card_mints()` (application-side: registry list feeds the IN list). `{order}` = `block_time, slot, ingest_time, signature, event_index` (`LAST_PRIMARY_ORDER` `:1261`), `LAST_PRIMARY_LIVE_LAG_SECS = 10` (`:1249`).
```
SELECT mint, newest_pool AS pool \
         FROM ( \
            SELECT mint, argMax(pool, ({order})) AS newest_pool \
            FROM pulse.trades \
            WHERE mint IN ({list}) \
              AND ohlc_side_pool = 0 \
              AND block_time >= now() - INTERVAL {max_age_secs} SECOND \
              AND pool != '' \
              AND toUnixTimestamp(ingest_time) <= toUnixTimestamp(block_time) + {LAST_PRIMARY_LIVE_LAG_SECS} \
            GROUP BY mint \
         )
```
Table pulse.trades; `mint IN` (<=2,000), `ohlc_side_pool = 0`, `block_time` range last 3,600 s, `pool != ''`, `ingest_time` vs `block_time` lag predicate. argMax over a 5-tuple. Output one row per mint.

#### pool_topology.3 quiet last-week live trades (same SQL, longer window)
`quiet_live_week_sql(quiet, mint_ordered)` `:1479-1484` = `last_primary_seed_sql(quiet, QUIET_LIVE_LOOKBACK_SECS)` with 7 x 86,400 s (`:1410`). Runs only when `persistence::clickhouse::trades_mint_ordered()` is true (the trades table is on the mint-ordered layout, `:1440`, `:1480`), for the mints the .2 read did not return (`unseeded_mints` `:1532`).

#### pool_topology.4 quiet primary from pools
`quiet_primary_seed_sql(mints)` `:1581-1621`, call `:1455-1459`, for mints still unseeded after .3.
```
SELECT mint, any(candidate) AS pool \
         FROM ( \
            SELECT \
                mint, \
                pool AS candidate, \
                argMax(quote_mint, ver) AS anchor, \
                argMax(retired, ver) AS newest_retired, \
                argMax(pool_kind, ver) AS newest_kind \
            FROM pulse.pools \
            WHERE mint IN ({list}) \
              AND pool != '' \
            GROUP BY mint, pool, venue \
         ) \
         WHERE newest_retired = 0 \
           AND newest_kind = 'amm' \
           AND anchor IN ({anchors}) \
         GROUP BY mint \
         HAVING count() = 1
```
Application-side join: .2 -> .3 -> .4 each take the previous query's missing mints as the next IN list (`:1362`, `:1451`).

#### pool_topology.5 known-quote seed
`known_quote_seed_sql(limit, max_age_secs)` `:1657-1685`, call `seed_known_quotes` `:1701-1723`. `{limit}` = 5,000 (`:1642`), `max_age_secs` = `quote_sticky()` seconds, `{guard}` as in .1.
```
SELECT quote_mint, last_seen \
         FROM ( \
            SELECT quote_mint, toUInt64(toUnixTimestamp(max(ingest_time))) AS last_seen \
            FROM pulse.pools \
            WHERE ingest_time >= now() - INTERVAL {max_age_secs} SECOND \
              AND quote_mint != '' \
              AND quote_mint NOT IN ({anchors}) \
            GROUP BY quote_mint \
         ) \
         ORDER BY last_seen DESC, quote_mint \
         LIMIT {limit} {guard}
```
Writer: `INSERT INTO pulse.pools` built by `build_pools_insert_sql` `:452` and sent by `flush` (`:573`, `:602`), flush every 5 s (`POOL_TOPOLOGY_FLUSH_MS` `:79`), <=500 rows per statement (`:68`), via `ch_wal::Outside::durable("pulse.pools", ...)`. No read decides the write (immutable address facts, ReplacingMergeTree by `ver`).
### liquidity_events
Lane: interactive for the one read (`.shape(shape::LIQUIDITY_EVENTS, Lane::Interactive)` `liquidity_events.rs:387`); client-level default is background (`:103`); writer lane for INSERTs (`:115`, `bin/liquidity_events_backfill.rs:270`).
Feature: token page tape "LP add / remove" rows (TRE-10388). Route: `GET /terminal/{mint}/liquidity` registered at `http_server.rs:12308`, handler `handle_terminal_liquidity` `http_server.rs:4483-4535` (limit 1..=200, default 50; `before` cursor). Call `fetch_for_mint` `liquidity_events.rs:378-408`, 10 s deadline (`WRITE_DEADLINE` `:38`). No cache or coalescer in front (INFERRED: none in the handler lines `:4483-4535`; there may be a router-level layer, not checked).
Frequency: per page view of the liquidity tape (per request, per scroll page). Not in top_shapes_7d.tsv top rows.
#### liquidity_events.1 page read
`page_sql(before)` `liquidity_events.rs:331-351`. Binds in order: `mint`, then the `before` values (one i64 second; or cursor `block_time_ms`, `block_time_ms`, `signature`, `pool`), then `limit` (`:385-402`). `TABLE = "pulse.liquidity_events"` (`:30`). The `{before}` fragment is one of: empty; `AND block_time < fromUnixTimestamp64Milli(toInt64(?) * 1000, 'UTC') `; `AND block_time <= fromUnixTimestamp64Milli(toInt64(?), 'UTC') AND (block_time, signature, pool) < (fromUnixTimestamp64Milli(toInt64(?), 'UTC'), ?, ?) `.
```
SELECT mint, pool, venue, kind, signature, slot, \
         block_time, provider, \
         sol_amount_lamports, token_amount_raw, token_decimals, pool_sol_after_lamports, \
         pool_token_after_raw, closes_position, pool_drained \
         FROM {TABLE} FINAL WHERE mint = ? {before}\
         ORDER BY block_time DESC, signature DESC, pool DESC LIMIT ?
```
Table pulse.liquidity_events (ReplacingMergeTree, `FINAL`); `mint =` eq on the leading key; keyset pagination on (block_time, signature, pool); LIMIT <= 200. Result: up to `limit` rows newest first.
Writes: `INSERT INTO pulse.liquidity_events` (`write_rows` `:108-120`, 1 s batches, `FLUSH_EVERY` `:37`; writer started at boot `bin/st-indexerd.rs:27708`) and, in the one-shot bin only, an INSERT into `pulse.pools` (`liquidity_events_backfill.rs:268-273`). No reads decide those writes.

### insider_graph
Lane: background (`guarded_query(.., shape::INSIDER_GRAPH, Background, secs)` `insider_graph.rs:1320-1326`, `:1375-1381`, `:1757-1763`; client-level shape in `insider_reconciler.rs:535-536`). Writer: `pulse.wallet_links` INSERT goes through `WriterEvent` / `ClickHouseSender` (not in this slice).
Feature: insider% / bundler% on the pulse/trenches card and the Top Traders "Funding" column (funding-graph engine, `insider_graph.rs:1-27`, `:51-76`). Job: `insider_reconciler` sweep every `SWEEP_INTERVAL` = 30 s (`insider_reconciler.rs:314`, `:547`), budget 30 mints/sweep (`:321`), recheck per mint 600 s (`:319`), visible window 120 per column (`:316`). Also on demand for Top Traders wallets (`resolve_on_demand`, interval 120 ms `insider_graph.rs:1874`; INFERRED trigger = the terminal Top Traders route, not traced).
Prod: pulse.wallet_links, 8,689 calls/day, 38.5 GB/day, 77,260 rows per call, avg 70 ms, p95 20.8 s, 365 bad hours (`top_shapes_7d.tsv`). The 77 k rows/call average is dominated by the boot warm-load read (.1) (INFERRED: 50,000-row LIMIT with FINAL scans more); the point reads (.2-.4) touch about 6 of 396 granules (`insider_graph.rs:1101-1103`).
#### insider_graph.1 boot warm load of funder cache
`wallet_links_warm_sql()` `insider_reconciler.rs:366-372`, call `warm_load_links` `:410`, invoked once before the first sweep at `:539`. Bind `?` = `WALLET_LINKS_WARM_LIMIT` (default 50,000, `:328`). `{mem_guard}` = `ch_mem_guard()` (`trade_backfill.rs:1394`, default budget, 60 s deadline unless `CH_QUERY_MAX_SECS`).
```
SELECT wallet, funder FROM pulse.wallet_links FINAL \
         ORDER BY first_seen DESC LIMIT ? {mem_guard}
```
Table pulse.wallet_links (ReplacingMergeTree(first_seen)), FINAL, global ORDER BY first_seen DESC with LIMIT (full sort of a 3.08 M-row table, `:350-353`). Per boot. Result up to 50,000 (wallet, funder) pairs -> in-RAM `FunderCache`.
#### insider_graph.2 final-link lookup (batched point lookups)
`final_links_sql(wallets)` `insider_graph.rs:1622-1642`, call `read_final_links` `:1743-1786` (5 s server, 6 s client, `FINAL_LOOKUP_SECS` `:1598`), from `lookup_final_links` `:1715` which the sweep calls at `insider_reconciler.rs:661`. Up to `FINAL_LOOKUP_MAX` = 1,000 wallets per read (`:1594`): creators of the visible mints without a dev-intel cache entry plus snipers and top holders not in the funder cache (`wallets_to_look_up` `:1680`, application-side: registry cohort -> IN list).
```
SELECT wallet, argMax(funder, first_seen) AS stored_funder, \
             argMax(first_tx_at, first_seen) AS stored_first_tx_at, \
             argMax(funded_lamports, first_seen) AS stored_lamports, \
             argMax(funded_at, first_seen) AS stored_funded_at \
             FROM pulse.wallet_links \
             WHERE wallet IN ({in_list}) \
             AND (walk_final = 1 OR funded_lamports IS NOT NULL) \
             AND (funder != '' OR source = 'no_funder') \
             GROUP BY wallet
```
`{in_list}` = quoted base58 wallets. No FINAL (argMax by `first_seen`). Frequency: once per sweep batch (30 s cadence).
#### insider_graph.3 known-link point read (read-before-write)
`known_link_sql(wallet)` `:1195-1203`, call `known_funding` `:1303-1369` (line `:1320-1327`; 2 s server, 3 s client, `KNOWN_FUNDING_CHECK_SECS` `:1103`). Called from the persist path at `:2164` and from `retry_held_links` `:2313-2318` (held links retried 64 per sweep, `:2231`). Issued only when `check_needed` / `final_check_needed` says the fresh row would land without a funding pair or as a final row (`:1309-1316`).
```
SELECT countIf(funded_lamports IS NOT NULL) AS pairs, \
             countIf(walk_final = 1) AS finals, count() AS stored_rows \
             FROM pulse.wallet_links WHERE wallet = '{wallet}'
```
Fallbacks when migration 0188 columns are missing (`final_columns_missing`): `known_funding_sql` `:1178-1188` = `SELECT count() FROM pulse.wallet_links WHERE wallet = '{wallet}' AND funded_lamports IS NOT NULL`, and `stored_rows_sql` `:1208-1211` = `SELECT count() FROM pulse.wallet_links WHERE wallet = '{wallet}'` (both via `count_point_read` `:1374`).
Point read on the sort key `wallet` (`ORDER BY wallet`), no FINAL. READ-BEFORE-WRITE: the answer (`KnownFunding`, `:1120-1148`) decides whether the fresh `pulse.wallet_links` row is written (`writes()` only for NotAsked/Absent, `:1157`).
### cohort_backfill
Lane: background. All queries built from `read_client()` (`cohort_backfill.rs:572-582`, client-level `.shape(shape::COHORT_BACKFILL, Lane::Background)`) or with an explicit `.shape(shape::COHORT_BACKFILL, Lane::Background)` at the call sites listed per statement. Queries without an own `.shape` inherit the client default (INFERRED where I note it).
Feature: sniper %, bundler % and insider % on the trenches/pulse card and the token page, for tokens whose launch the indexer did not see (module doc `:1-37`). Job: `start_cohort_backfill` (`:9146`), sweep `SWEEP_INTERVAL` = 30 s over the visible window (`:61`); per-mint reconstruct paced by `RECHECK` = 600 s, open-page unknown cards by `OPEN_UNKNOWN_RECHECK` = 60 s (`:129,142`); event-driven reload pool `COHORT_RELOAD_PER_SWEEP` = 50 per sweep (`:95`); durable drain 500 per sweep (`:72`). Entry points `reconstruct_cohort` / `reconstruct_cohort_visit` (`:7733`, `:7805`).
`{mem_guard}` = `ch_mem_guard()` (`trade_backfill.rs:1394`) = ` SETTINGS max_threads, max_bytes_before_external_*, max_memory_usage, priority=10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1, cancel_http_readonly_queries_on_client_close=1, max_execution_time=60` (60 s default `CH_QUERY_MAX_SECS`, `trade_backfill.rs:1453`), exact string from `render_settings_clause` (`:1773`).
Prod: pulse.cohorts, 39,947 calls/day, 36.2 GB/day, 3,166 rows/call, avg 31 ms, p95 2.7 s, 432 bad hours (`top_shapes_7d.tsv`). INFERRED: the bulk of these calls are the per-mint cohort row reads (.1, .2), because those are the only statements here that scan `pulse.cohorts`.

#### cohort_backfill.1 stored cohort row, cached (stamped)
`stamped_cohort_sql()` `:3981-3990`, call `persisted_cohort_rows` `:4177-4217` (statement `:4188-4194`, `.bind(mint)`), behind `cohort_readback_cache::lookup/fill` (a hit returns without a query, `:4182-4186`). Callers `:4352`, `:4415`.
```
SELECT creator, create_slot, anchored, snipers, bundlers, insiders, venue, sniper_window, \
         complete_through_slot, rule_epoch, insiders_checked, \
         toInt64(toUnixTimestamp64Milli(updated_at)) AS updated_at_ms \
         FROM pulse.cohorts WHERE mint = ? \
         ORDER BY updated_at DESC LIMIT 2 {mem_guard}
```
Table pulse.cohorts (ReplacingMergeTree by updated_at, no FINAL): `mint =` eq, ORDER BY updated_at DESC LIMIT 2. Per mint reconstruct (600 s / 60 s pacing).
#### cohort_backfill.2 stored cohort row, uncached fallbacks (missing-column tolerant)
`persisted_cohort_sql` `:3920`, `persisted_cohort_no_checked_sql` `:3931`, `persisted_cohort_no_complete_sql` `:3942`, `persisted_cohort_legacy_sql` `:3956`, all `persisted_cohort_sql_projecting(window, complete, checked)` `:3964-3973`; executed by `fetch_persisted_cohort` `:4143-4152` (`.shape` `:4149`) from `persisted_cohort_rows_uncached` `:4244`. Used when the cache bypasses or a column is missing.
```
SELECT creator, create_slot, anchored, snipers, bundlers, insiders, venue, {window}, {complete}, {checked} \
         FROM pulse.cohorts WHERE mint = ? \
         ORDER BY updated_at DESC LIMIT 1 {mem_guard}
```
Fragments: `{window}` = `sniper_window` or `toUInt8(0) AS sniper_window`; `{complete}` = `complete_through_slot, rule_epoch` or `toUInt64(0) AS complete_through_slot, toUInt16(0) AS rule_epoch`; `{checked}` = `insiders_checked` or `toUInt8(0) AS insiders_checked`.
#### cohort_backfill.3 durable insiders
`durable_insiders` `:4892-4903` (`.shape` `:4900`; callers `:4957`, `:5043`, `:5095`; sweep over `cohorts_blocked_on_durable_insiders(cap)` `:4981`).
```
SELECT insiders FROM pulse.cohorts WHERE mint = ? \
         ORDER BY updated_at DESC LIMIT 1 {mem_guard}
```
#### cohort_backfill.4 touched cohort re-read (repair lane commits)
`touched_cohort_sql()` `:8499-8509`, call `:8556-8561` (`.shape` `:8558`). READ-BEFORE-WRITE: the row read is re-written (`pulse.cohorts` INSERT via `WriterEvent`) after a repair lane committed rows for the mint (`cohort_trust::note_repair_commits`, `:8511`).
```
SELECT creator, create_slot, anchored, snipers, bundlers, insiders, venue, \
         sniper_window, complete_through_slot, \
         toInt64(toUnixTimestamp64Milli(updated_at)) AS updated_at_ms, rule_epoch, \
         insiders_checked \
         FROM pulse.cohorts WHERE mint = ? \
         ORDER BY updated_at DESC LIMIT 1 {mem_guard}
```
#### cohort_backfill.5 snapshot proof check (batched)
`verify_sql()` `cohort_proof_close.rs:296-299`, call `:328-333` (`.shape` `:330`), `VERIFY_BATCH` mints per read, at the top of every durable-drain sweep (30 s) when proofs are queued (`:312`). `.bind(mints)` = array.
```
SELECT mint, toInt64(toUnixTimestamp64Milli(max(updated_at))) AS at_ms \
     FROM pulse.cohorts WHERE mint IN ? GROUP BY mint
```
#### cohort_backfill.6 buy scan (snipers), priced + refused arms
`ch_buys_sql_from(arm, quarantined, card_venue, venue_scoped)` `:1806-1835`, executed by `run_buy_scan` `:2779-2800`+ with shape COHORT_BIRTH (see cohort_birth below). Included here for the fragments; `{priced}` is `PricedArm::source_where` (`:1708-1716`): Trades = `FROM pulse.trades WHERE mint = ?`; Marks = `FROM pulse.trades_marks WHERE mint = ? AND block_time >= toDateTime64(?, 3, 'UTC') AND block_time <= toDateTime64(?, 3, 'UTC')`. See cohort_birth.1.
#### cohort_backfill.7 bundle-block scan
`ch_bundle_blocks_sql_from(arm, venue_scoped, counted_sides, quarantined, card_venue)` `:1986-2029`, call `ch_bundle_blocks` `:2233`+ (`.shape` `:2407`); `{mem_guard}` = `bundle_scan_guard()` `:1853` = `mem_guard_with_deadline_bg(min(BUNDLE_SCAN_MAX_SECS = 15, ch_query_max_secs()))` (`:176`). `{venue}` = ` AND venue = ?` when venue-scoped; `{window}` = `` or ` AND block_time >= toDateTime64(?, 3, 'UTC') AND block_time <= toDateTime64(?, 3, 'UTC')` (`:1727-1735`). Four SQL forms (priced only, buys-only counting / counted sides, quarantined union):
```
SELECT groupUniqArray(trader) AS buyers {priced} AND ohlc_side_pool = 0 AND side = 'buy' AND slot >= ? AND slot <= ?{venue} \
                 AND NOT startsWith(ix_name, 'pumpswap_') \
                 GROUP BY slot HAVING uniqExact(signature) >= ? {mem_guard}
```
```
SELECT groupUniqArrayIf(trader, side = 'buy') AS buyers {priced} AND ohlc_side_pool = 0 AND slot >= ? AND slot <= ?{venue} \
             AND NOT startsWith(ix_name, 'pumpswap_') \
             GROUP BY slot HAVING uniqExact(signature) >= ? AND notEmpty(buyers) {mem_guard}
```
```
SELECT groupUniqArrayIf(trader, side = 'buy' AND trader != '') AS buyers FROM (\
         SELECT slot, signature, trader, side {priced} AND ohlc_side_pool = 0{side} AND slot >= ? AND slot <= ?{venue} \
         AND NOT startsWith(ix_name, 'pumpswap_') \
         UNION ALL \
         SELECT slot, signature, trader, side FROM pulse.trades_unpriced \
         WHERE reason IN ('dust', 'exotic_quote') AND mint = ?{window}{side} AND slot >= ? AND slot <= ?{venue} \
         AND venue NOT IN ({unfed})\
         ) GROUP BY slot HAVING uniqExact(signature) >= ? AND notEmpty(buyers) {mem_guard}
```
`{side}` = `` or ` AND side = 'buy'`; `{unfed}` = `'pumpswap'` for card venue send_fun / send_dex_native else `'pumpswap', 'send.fun'` (`:2037-2043`). Table pulse.trades (or pulse.trades_marks) + pulse.trades_unpriced; `mint =` eq + slot range (the creating window, up to 27,000 slots per the rederive doc). Scan arms 1 or 2 (`bundle_scan_arms` `:2047`). Result: one row per bundle block, or one row.
#### cohort_backfill.8 transfers of the mint (airdrop follower)
`ch_transfers_sql(era_bounded)` `:2214-2227`, call `ch_transfers` `:2532-2538` (`.shape` `:2535`). `{era}` = `` or `AND slot >= ? AND slot <= ? AND block_time >= toDateTime(?, 'UTC') AND block_time <= toDateTime(?, 'UTC') `. `CH_TRANSFERS_LIMIT` = 20,000 (`:2212`).
```
SELECT from_owner, to_owner FROM pulse.transfers \
         WHERE mint = ? AND kind = 'transfer' {era}\
         ORDER BY slot, event_index LIMIT {CH_TRANSFERS_LIMIT} {mem_guard}
```
#### cohort_backfill.9 era trade days (bounds the transfers read)
`era_trade_days_sql()` `:2500-2508`, call `era_trade_days` `:2513-2527` (`.shape` `:2516`).
```
SELECT toInt64(toUnixTimestamp(toDateTime(min(day), 'UTC'))) AS first, \
         toInt64(toUnixTimestamp(toDateTime(max(day), 'UTC'))) AS last, count() AS days \
         FROM (SELECT day, min(min_slot) AS mn, max(max_slot) AS mx FROM pulse.mint_daily \
         WHERE mint = ? GROUP BY day) WHERE mx >= ? AND mn <= ? {mem_guard}
```
Application-side join: .9's result feeds .8's `block_time` bounds (`:3865-3869`).
#### cohort_backfill.10 refute: ever-transferred candidates
`ch_ever_transferred_sql(candidates, create_slot, floor_unix, settings)` `:945-967`, call `:1444-1454` (`.shape` `:1451`, binds mint, create_slot). `{list}` = quoted candidate wallets; `{floor}` = `` or ` AND block_time >= toDateTime({floor_unix}, 'UTC') - INTERVAL 1 DAY`; `{limit}` = candidates+2; `{settings}` = `ch_mem_guard()`.
```
SELECT DISTINCT if(slot = {create_slot}, '{CREATE_SLOT_TRANSFER}', w) AS hit \
         FROM pulse.transfers ARRAY JOIN [from_owner, to_owner] AS w \
         WHERE mint = ? AND kind = 'transfer' AND slot >= ?{floor} \
         AND (slot = {create_slot} OR w IN ({list})) LIMIT {limit} {settings}
```
`CREATE_SLOT_TRANSFER` = `*` (`:972`). ARRAY JOIN. Application-side: the candidate list comes from the in-RAM cohort (sniper/bundler set), the result removes members.
#### cohort_backfill.11 refute: traded-after candidates
`ch_traded_after_sql(candidates, scan_to, unpriced, settings)` `:1011-1035`, per chunk of `REFUTE_CANDIDATES_MAX` = 64 candidates (`:911`, `ch_traded_after_sqls` `:1042`), call `:1471-1485` (`.shape` `:1479`, `.bind(mint)` twice when `unpriced`).
```
SELECT DISTINCT hit FROM (SELECT trader AS hit FROM pulse.trades \
         WHERE mint = ? AND ohlc_side_pool = 0 AND slot > {scan_to} AND trader IN ({list}){unpriced_arm}) {settings}
```
`{unpriced_arm}` = `` or ` UNION ALL SELECT trader AS hit FROM pulse.trades_unpriced WHERE reason IN ('dust', 'exotic_quote') AND mint = ? AND slot > {scan_to} AND trader IN ({list})`.
#### cohort_backfill.12 transfers coverage, full
`ch_transfers_coverage_sql(settings)` `:1099-1114`, call `ch_transfers_coverage_full_row` `:1312-1318` (`.shape` `:1317`). Process-wide coverage state of the transfers table (not per mint); full read counted `kind="full"` (`cohort_coverage_state::note_read`), the incremental form used when the stateful switch is on (`:1368-1396`).
```
WITH (SELECT minOrNull(slot) FROM pulse.transfers WHERE source IN ('stream_a', 'stream_t') \
         AND block_time >= now() - INTERVAL {TRANSFERS_COVERAGE_LOOKBACK_DAYS} DAY) AS live_from \
         SELECT live_from AS from_slot, \
         toUInt8(ifNull((SELECT max(block_time) FROM pulse.transfers \
         WHERE block_time >= now() - INTERVAL 1 DAY) >= now() - INTERVAL {TRANSFERS_FRESH_SECS} SECOND, 0)) AS fresh, \
         groupArray({cap})((prev * {b}, (b + 1) * {b})) AS holes \
         FROM (SELECT b, lagInFrame(b) OVER (ORDER BY b ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS prev \
         FROM (SELECT DISTINCT intDiv(slot, {b}) AS b FROM pulse.transfers \
         WHERE block_time >= now() - INTERVAL {TRANSFERS_COVERAGE_LOOKBACK_DAYS} DAY AND slot >= ifNull(live_from, 0))) \
         WHERE prev > 0 AND b - prev > 1 {settings}
```
Consts: lookback 45 d (`:1072`), fresh 120 s (`:1076`), bucket 25 slots (`:1067`), `cap` = `TRANSFERS_HOLES_MAX + 1` = 1,001 (`:1080`). Scans the transfers table over a 45-day window (distinct 25-slot buckets) each time.
#### cohort_backfill.13 transfers coverage, incremental
`cohort_coverage_state::incremental_sql(lo_slot, since_unix, settings)` `cohort_coverage_state.rs:95-103`, call `cohort_backfill.rs:1333-1338` (`.shape` `:1335`).
```
SELECT toUInt8(max(block_time) >= now() - INTERVAL {TRANSFERS_FRESH_SECS} SECOND) AS fresh, \
         toUInt64(toUnixTimestamp(max(block_time))) AS max_time, \
         arraySort(groupUniqArray(intDiv(slot, {b}))) AS buckets \
         FROM pulse.transfers WHERE block_time >= fromUnixTimestamp({since_unix}) AND slot >= {lo_slot} {settings}
```
#### cohort_backfill.14 anchor and creation reads (OWN shapes, not cohort_backfill)
These statements live in `cohort_backfill.rs` but stamp a different shape on the Query, so they are NOT attributed to `cohort_backfill` in `system.query_log` (each `.shape` is the Query-level one; the client default is overridden, INFERRED from how `ShapedQuery` is applied):
* `create_anchor_sql()` `:3470-3480`, calls `:3515`, `:3530`, `:3731`, shape `CREATES_LOOKUP`: `SELECT slot, creator FROM pulse.creates WHERE mint = ? AND slot > 0 ORDER BY (toString(venue) IN ({launchers})) DESC, block_time DESC, slot DESC, signature DESC LIMIT 1 {mem_guard}` where `{launchers}` = `damm_v2_launchers::launcher_labels_sql()`. `anchored_create_slot_from_ch` (`:3493-3521`) first tries `cohort_scan_marks::card_anchor` (pulse.token_card, shape TOKEN_CARD_LOOKUP) and, with `CH_POINT_LOOKUP_MAP` on, `creates_held` (`creates_probe_sql`).
* `creates_probe_sql()` `:3550-3557`, call `:3580`, shape `CREATES_LOOKUP`: `SELECT slot, creator, toInt64(toUnixTimestamp(block_time)) AS block_time, venue FROM pulse.creates WHERE mint = ? LIMIT {limit} {mem_guard}` (`point_lookup_map::PROBE_LIMIT`).
* `grads_probe_sql()` `:3560-3567`, call `:3609`, shape `GRADUATIONS_LOOKUP`: `SELECT toInt64(toUnixTimestamp(block_time)) AS block_time, slot FROM pulse.graduations WHERE mint = ? LIMIT {limit} {mem_guard}`.
* `genesis_sql()` `:5887-5895`, call `:6013`, shape `CREATES_LOOKUP`: `SELECT toInt64(toUnixTimestamp(block_time)) AS block_time, slot FROM pulse.creates WHERE mint = ? AND slot > 0 AND venue NOT IN ({pool_inits}) LIMIT 1 {mem_guard}` (`Venue::pool_init_labels_sql()`).
* `earliest_trade_slot_sql()` `:2898-2908`, calls `:2957`, `:3301`, shape `COVERAGE_LOOKUP`: `SELECT slot FROM ( SELECT have_from AS slot FROM pulse.coverage WHERE mint = ? ORDER BY updated_at DESC LIMIT 1 ) WHERE slot > 0 {mem_guard}`.
* `graduation_time_sql()` `:7542-7548`, call `:7592`, shape `GRADUATIONS_LOOKUP`: `SELECT toInt64(toUnixTimestamp(min(block_time))) AS block_time FROM pulse.graduations WHERE mint = ? {mem_guard}`.
* graduation slot `:7528-7537`, shape `GRADUATIONS_LOOKUP`: `SELECT min(slot) AS slot FROM pulse.graduations WHERE mint = ? {mem_guard}`.
All point reads on mint. Left to the slices that own those shapes; listed here for the call chain.
#### cohort_backfill.15 trades_marks stale-column probe
`cohort_scan_marks::stale_cols_sql()` `cohort_scan_marks.rs:384-392`, call `:412-419` (`.shape` `:415`). Binds mint, t_lo, t_hi.
```
SELECT toUInt64(count()) AS n FROM (SELECT 1 FROM pulse.trades_marks WHERE mint = ? \
         AND block_time >= toDateTime64(?, 3, 'UTC') \
         AND block_time <= toDateTime64(?, 3, 'UTC') \
         AND ix_name = '' AND venue = '' LIMIT 1) {mem_guard}
```
Also `:1096` has the same statement text in another function (not traced further). The same module reads `pulse.token_card` (`create_birth_sql` `:339`, `card_anchor_sql` `:546`, shape TOKEN_CARD_LOOKUP) and `pulse.creates_mint_genesis` (`mint_genesis_sql` `:926`, shape CREATES_LOOKUP): other slices' shapes.

### cohort_birth
Lane: background (`.shape(shape::COHORT_BIRTH, Lane::Background)` at `cohort_backfill.rs:2795`, `:3062`, `:3082`, `:3201`).
Feature: same cohort reconstruction (above): the launch-window buy scan and the birth probes that anchor an unanchored cohort. Same triggers as cohort_backfill.
#### cohort_birth.1 launch-window buy scan (snipers)
`ch_buys_sql_from` `:1806-1835`, run by `run_buy_scan` `:2779+` (binds mint per arm, then window and slots). `{mem_guard}` = `ch_mem_guard()`.
```
SELECT trader, slot {priced} AND ohlc_side_pool = 0 AND side = 'buy' AND slot >= ? AND slot <= ? \
             AND NOT startsWith(ix_name, 'pumpswap_') {mem_guard}
```
(not quarantined), and quarantined:
```
SELECT trader, slot FROM (\
         SELECT trader, slot {priced} AND ohlc_side_pool = 0 AND side = 'buy' AND slot >= ? AND slot <= ? \
         AND NOT startsWith(ix_name, 'pumpswap_') \
         UNION ALL \
         SELECT trader, slot FROM pulse.trades_unpriced \
         WHERE reason IN ('dust', 'exotic_quote') AND mint = ?{window} AND side = 'buy' \
         AND slot >= ? AND slot <= ? AND trader != '' AND venue NOT IN ({unfed}){venue}\
         ) {mem_guard}
```
`{priced}` / `{window}` / `{unfed}` / `{venue}` as in cohort_backfill.7. Fallbacks re-run on pulse.trades when the marks read fails (`:2732-2747`).
#### cohort_birth.2 birth probe (min slot of the mint)
`birth_probe_sql(bound, mem_guard)` `:3105-3108`, calls `:3060-3066` (zero-confirm bounded) and `:3080-3086` (unbounded, `Unbounded::ByDesign`, cold-tier comment `:3074-3077`: about 296 MiB and 33 s per call measured 2026-08-01, memoised 6 h `SCAN_MEMO_TTL` `:2912`).
```
SELECT min(slot) AS slot FROM pulse.trades WHERE mint = ?{pred} AND ohlc_side_pool = 0 {mem_guard}
```
`{pred}` = `RawBound::predicate()` (a bounded slot/time predicate or empty).
#### cohort_birth.3 trade-held-in-window probe
`window_trade_sql()` `:3188-3194`, call `window_trade_held` `:3198-3205`.
```
SELECT min(slot) AS slot FROM pulse.trades \
         WHERE mint = ? AND ohlc_side_pool = 0 AND slot >= ? AND slot <= ? {mem_guard}
```

### cohort_rederive
Lane: background (`rq()` `cohort_rederive.rs:1244-1255`: `guard_settings_lane(min(ch_query_mem_bytes(), 1.5e9), ch_query_max_secs(), Background)` as URL options + `.shape(shape::COHORT_REDERIVE, Background)`); writer lane for the checkpoint (`:2210`).
Feature: internal one-time bulk re-derivation of stored cohorts under the current rule (TRE-6288 part 2). Default OFF: `COHORT_REDERIVE=off|dry|on` default `off` (`:110`); leader only, spawned by `start_cohort_backfill`; at most three passes. No production measurement in top_shapes_7d.tsv. Reads per creation day D over all anchored rows created that day, with the token list inlined (`mint IN (ALL)` filled by `fill()` `:820`). `CHUNK_SLOTS` 27,000 (`:141`), `MAX_CANDIDATES_PER_DAY` 250,000 (`:1294`), client opts `max_query_size=64 MiB`, `max_ast_elements=4,000,000` (`:1285-1287`).
Statements (all via `rq`):
* `day_starts` `:1300-1302`: `SELECT toUInt32(toYYYYMMDD(block_time)) AS d, min(slot) AS lo FROM pulse.creates WHERE slot > 0 GROUP BY d ORDER BY d` (full scan of creates).
* `candidates` `:1310-1319`: `SELECT mint, cs, cv, cr, anch, sw, ep, v FROM (SELECT mint, argMax(create_slot, updated_at) AS cs, argMax(venue, updated_at) AS cv, argMax(creator, updated_at) AS cr, argMax(anchored, updated_at) AS anch, argMax(sniper_window, updated_at) AS sw, argMax(rule_epoch, updated_at) AS ep, toInt64(toUnixTimestamp64Milli(max(updated_at))) AS v FROM pulse.cohorts WHERE mint IN (SELECT mint FROM pulse.cohorts WHERE create_slot >= {lo} AND create_slot <= {hi}) GROUP BY mint) WHERE cs >= {lo} AND cs <= {hi} AND anch >= 1`.
* `graduations` `:1327-1328`: `SELECT mint, min(slot) AS s FROM pulse.graduations WHERE mint IN (ALL) GROUP BY mint`.
* `last_fill_slots` `:1484` and `:1498-1502`: `SELECT mint, max(max_slot) AS s FROM pulse.mint_daily WHERE mint IN (ALL) GROUP BY mint` and `SELECT mint, max(slot) AS s FROM pulse.trades_unpriced WHERE reason IN ('dust', 'exotic_quote') AND venue != 'pumpswap' AND mint IN (ALL){day_floor} GROUP BY mint`.
* `recently_traded_sql` `:257-262`: `SELECT DISTINCT mint FROM pulse.mint_daily WHERE mint IN ({mints}) AND day >= today() - {ACTIVE_DAYS}`.
* `blocks_sql_from` `:865-895` (bundle blocks, chunked slot range): 
```
SELECT mint, slot, groupUniqArrayIf(trader, counted AND side = 'buy' AND trader != '') AS buyers \
         FROM (SELECT mint, slot, signature, trader, side, {counted} AS counted FROM (\
         SELECT mint, slot, signature, trader, side, venue, 0 AS src {priced} \
         AND ohlc_side_pool = 0 AND mint IN (ALL) \
         AND NOT startsWith(ix_name, 'pumpswap_'){refused})) \
         GROUP BY mint, slot \
         HAVING uniqExactIf(signature, counted) >= {min_txs} AND notEmpty(buyers)
```
with `{priced}` = `FROM pulse.trades WHERE slot >= {lo} AND slot <= {hi}` or `FROM pulse.trades_marks WHERE block_time >= toDateTime64({t_lo}, 3, 'UTC') AND block_time <= toDateTime64({t_hi}, 3, 'UTC') AND slot >= {lo} AND slot <= {hi}` (`:325-335`), `{refused}` = ` UNION ALL SELECT mint, slot, signature, trader, side, venue, 1 AS src FROM pulse.trades_unpriced WHERE slot >= {lo} AND slot <= {hi}DAY_BOUND AND reason IN ('dust', 'exotic_quote') AND mint IN (ALL)`, `{counted}` from `counted_sql` `:803`.
* `buys_sql_from` `:924-965` (snipers, SQL INNER JOIN against an inline array of (mint, create_slot)):
```
SELECT mint, trader, slot FROM (\
         SELECT mint, trader, slot, venue, 0 AS src {priced} \
         AND ohlc_side_pool = 0 AND side = 'buy' AND mint IN (ALL) \
         AND NOT startsWith(ix_name, 'pumpswap_'){refused}) AS t \
         INNER JOIN (SELECT tupleElement(p, 1) AS m, tupleElement(p, 2) AS cs \
         FROM (SELECT arrayJoin(arrayZip(CS_MINTS, CS_SLOTS)) AS p)) AS c ON t.mint = c.m \
         WHERE slot >= cs AND slot <= cs + {scan} \
         AND NOT ((src = 1 AND (venue = 'pumpswap' OR (venue = 'send.fun' AND NOT ({send})))){dbc})
```
* `transfer_era_sql` `:1363-1371`: `SELECT DISTINCT mint FROM pulse.transfers WHERE kind = 'transfer' AND mint IN (ALL) AND slot >= {lo} AND slot <= {hi+ERA_SPAN_SLOTS}{day_floor}`.
* per-mint transfers `:1762-1767`: `SELECT from_owner, to_owner, slot FROM pulse.transfers WHERE mint = ? AND kind = 'transfer' AND slot >= ? AND slot <= ?{day_floor} ORDER BY slot, event_index LIMIT {TRANSFERS_LIMIT}` (20,000).
* `skewed_refused_fills_sql` `:1464-1472`: `SELECT DISTINCT mint FROM pulse.trades_unpriced WHERE reason IN ('dust', 'exotic_quote') AND venue != 'pumpswap' AND mint IN ({mints}) AND slot >= {lo} AND slot <= {read_end} AND NOT ({inside})`.
* `stale_cols_batch_sql` `:409-416`: `SELECT toUInt64(count()) AS n FROM (SELECT 1 FROM pulse.trades_marks WHERE mint IN (ALL) AND block_time >= toDateTime64({t_lo}, 3, 'UTC') AND block_time <= toDateTime64({t_hi}, 3, 'UTC') AND ix_name = '' AND venue = '' LIMIT 1)`.
* `stored_rows_sql` `:1917-1926` (read-before-write: stored row compared before REPLACE): `SELECT mint, argMax(creator, updated_at) AS creator, argMax(snipers, updated_at) AS snipers, argMax(bundlers, updated_at) AS bundlers, argMax(insiders, updated_at) AS insiders, argMax(venue, updated_at) AS venue, toInt64(toUnixTimestamp64Milli(max(updated_at))) AS v, argMax(rule_epoch, updated_at) AS ep, {checked} AS checked FROM pulse.cohorts WHERE mint IN ({}) GROUP BY mint`.
* checkpoint read `CHECKPOINT_READ_SQL` `:1959-1960`: `SELECT argMax(reason, ver) AS reason FROM pulse.mint_daily_repair_pending WHERE mint = '~rederive_done' AND day = 0`; checkpoint write `CHECKPOINT_SQL` `:1955-1956`: `INSERT INTO pulse.mint_daily_repair_pending (mint, day, reason, state, ver) VALUES (?, 0, ?, 2, ?)` (writer lane `:2210`).
Writes: `pulse.cohorts` rows (versioned via `HolderLedger::reserve_external_write`, `:55-57`).
### holder_book
Lane: background for `holder_book::read_client()` (`holder_book.rs:89-98`, client-level `.shape(shape::HOLDER_BOOK, Lane::Background)`), writer lane for `ch_wal::Outside::landed("holder_book", shape::HOLDER_BOOK, Lane::Writer)` (`holder_book.rs:1292`, `holder_walk.rs:1662-1666`).
Findings first: (a) `holder_ledger.rs` issues NO ClickHouse statement at 7541a10fc9 (grep for `clickhouse::`, `.query`, `pulse.` in that file finds none; it only counts atomics). (b) The HOLDER_BOOK client is used by two jobs: the holder-book snapshot worker (`start_holder_book_snapshots` `:1752`, every `HOLDER_BOOK_SNAPSHOT_SECS` default 1800 s `:49`; its job is RPC `getProgramAccounts` walk then INSERT into `pulse.holder_book`; it issues no SELECT in production code, INFERRED from grep of `FROM`/`.query` in holder_book.rs above line 2400 which shows only `holder_book_sql` at `:1424`) and the durable holder walk (`holder_walk::start_holder_walk` `holder_walk.rs:1848`, leader only, `ch = holder_book::read_client()` `:1870`, `ChStore { ch }` `:1933`).
Feature: Holders tab for huge mints (durable book `pulse.holder_state` / `pulse.holder_book_meta`, resumable getProgramAccounts walk).
Not in top_shapes_7d.tsv top rows (the closest rows are `holder_meta` on pulse.holder_book_meta, 14,161 calls/day, 27.9 GB/day, another shape).
`{guard}` in holder_walk = `guard()` = `ch_mem_guard()` (`holder_walk.rs:1606`).
#### holder_book.1 walk: persisted epoch
`persisted_epoch_sql()` `holder_walk.rs:1610-1617`, call `persisted_epoch` `:1687-1695` (binds mint, mint), at the start of each walk of a mint.
```
SELECT greatest(\
         (SELECT max(boot_epoch) FROM pulse.holder_book_meta WHERE mint = ?), \
         (SELECT max(boot_epoch) FROM pulse.holder_state WHERE mint = ?)) {guard}
```
#### holder_book.2 walk: load cursors
`load_cursors_sql()` `:1619-1624`, call `:1677-1683` (at walk start / scan, once per lane start).
```
SELECT ?fields FROM pulse.holder_walk_cursor FINAL {guard}
```
Whole table, FINAL (ReplacingMergeTree(seq)); no predicate.
#### holder_book.3 walk: owner count of a finished walk
`walk_owner_count_sql()` `:1626-1632`, call `walk_owner_count` `:1735-1743` (binds mint, epoch). `WALK_SOURCE` const names the walk source.
```
SELECT toUInt32(uniqExact(owner)) FROM pulse.holder_state \
         WHERE mint = ? AND boot_epoch = ? AND source = '{WALK_SOURCE}' AND balance_raw > 0 {guard}
```
READ-BEFORE-WRITE: the count decides the `holder_book_meta` row written at walk end (`write_meta` `:1718`, `holders_est`/completeness INFERRED).
#### holder_book.4 walk: supply on record
`supply_sql()` `:1634-1640`, call `supply_on_record` `:1745-1756`.
```
SELECT supply_raw, supply_resolved FROM pulse.holder_book_meta \
         WHERE mint = ? ORDER BY ver DESC LIMIT 1 {guard}
```
#### holder_book.5 latest snapshot page (route read, shape holder_book_read)
`holder_book_sql()` `holder_book.rs:1421-1428`, call `CountedBookReads::page` `:1616-1625` (binds mint, mint, want); wrapper `read_holder_book` `:1574`; widening second read when the filtered page is short (`:1430-1440`, `latest_snapshot_page` `:1641`).
```
SELECT owner, balance FROM pulse.holder_book \
         WHERE mint = ? AND snap_ts = (SELECT max(snap_ts) FROM pulse.holder_book WHERE mint = ?) \
         ORDER BY balance DESC LIMIT ? {mem_guard}
```
`{mem_guard}` = `ch_mem_guard()`. Sort key (mint, snap_ts, owner) per the comment `:1408-1410`. Rows up to `overfetch(limit)`.
Who runs it: the route `GET /terminal/{mint}/holders` handler at `http_server.rs:8880-8935`. It builds its own client with `.shape(shape::HOLDER_BOOK_READ, Lane::Interactive)` (`:8907-8916`) and calls `read_holder_book` only when `prefer_stored` and the durable walk book (`durable_book_top` `:9092`) did not answer (`:8898-8905`). So these statements are shape `holder_book_read` (interactive), not `holder_book`. Frequency: per Holders-tab request for a mint whose RAM book is incomplete (`holders_prefer_stored`). Row count of the snapshot table is gated to opened + huge mints (`holder_book.rs:12`).
Writes: `INSERT INTO pulse.holder_book` (snapshot worker, `write_snapshot` with `Snapshot::EmptyMarker`, `:1405`), `pulse.holder_state`, `pulse.holder_walk_cursor`, `pulse.holder_book_meta` (via `ChStore::insert_all` `holder_walk.rs:1647-1675`, `ch_wal::insert_outside`, order rows -> cursor -> meta).

### holder_book_read (brief, shape not in my list but met)
Registered `HOLDER_BOOK_READ` call sites: `http_server.rs:8913` (see holder_book.5), `http_server.rs:9107` (`durable_book_top` client for `holder_state_reader::read_durable_top`), `terminal/listed_holders.rs:222` (client for `holder_state_reader::read_owner_balances`). The statements issued through `holder_state_reader::fetch` carry their own shape via `guarded_query(.., shape_for(label), ..)` (`holder_state_reader.rs:1043-1049`), i.e. `holder_state_owners` for every label but `holder_book_meta` (INFERRED: the per-Query shape replaces the client-level one). SQL there: `build_top_owners_sql` `:1154-1162` (`SELECT owner, tupleElement(w, 2) AS balance_raw FROM ( SELECT owner, argMax(tuple(boot_epoch, balance_raw), ver) AS w FROM pulse.holder_state WHERE mint = '{mint}' GROUP BY owner ) WHERE tupleElement(w, 1) = {boot_epoch} AND tupleElement(w, 2) > 0 ORDER BY balance_raw DESC LIMIT {limit}`), `build_owner_balances_sql` `:1300-1308` (`... FROM pulse.holder_state WHERE mint = '{mint}' AND owner IN ({owner_list}) GROUP BY owner`, listed holders, cached per mint, `listed_holders.rs:205-235`). Left to the slice that owns `holder_state_owners`.

### holder_book_meta_lookup (brief)
`holder_state_reader.rs:779` (`shape_for("holder_book_meta")`), SQL `build_meta_sql(in_list)` `:902-910`:
```
SELECT mint, complete, boot_epoch, \
            toUnixTimestamp64Milli(as_of) AS as_of_ms, holders_est, \
            last_walk_slot, armed_slot, supply_raw, supply_resolved \
         FROM pulse.holder_book_meta WHERE mint IN ({in_list}) \
         ORDER BY mint ASC, ver DESC LIMIT 1 BY mint
```
Call `load_meta` `:1079` from `holder_hydrate.rs:713` (one mint per call). The `_covered` variant `build_meta_covered_sql` `:915-923` (label `holder_book_meta_covered`, maps to `holder_state_owners`) adds `covered_through_slot`, called at `holder_hydrate.rs:907`. Point read on the mint key; background lane via `guarded_query`.
### stonkfun_backfill
Lane: background (client-level `.shape(shape::STONKFUN_BACKFILL, Lane::Background)` `stonkfun_backfill.rs:637`).
Feature: internal one-off backfill of StonkFun LaunchLab pools discovered from account state (module doc `:1-60`). Boot step: `start_stonkfun_backfill` (`:750`), spawned once per process; skipped when `STONKFUN_BACKFILL_ENABLED=0`, when there is no paid RPC URL (`:754-761`), or when the Redis run-once ledger `done_key()` is set (`:769-772`). The ledger is closed only when the scans were complete and nothing was unconfirmed/dropped (`ledger_may_close` `:592-600`); otherwise the job re-runs on every boot (INFERRED from `ledger_may_close`; the 73 calls/day below fits repeated boots with chunked reads).
Prod: pulse.creates, 73 calls/day, 34.7 GB/day, 8,989,597 rows read per call (the IN list is up to 1,000 mints, the table is read through the mint key), 996 result rows/call, avg 403 ms (`top_shapes_7d.tsv`).
`query_mints` `:625-661`: chunks of `DURABLE_CHUNK` = 1,000 mints (`:318`), each query timed 30 s (`DURABLE_TIMEOUT` `:320`), `{list}` from `foreign_quote_repair::sql_mint_list` (refuses a non-base58 mint). Up to `MAX_POOLS` = 300,000 pools discovered (`:324`) -> up to 300 sequential reads per pass.
#### stonkfun_backfill.1 durable-known mints
`durable_known_sql(list)` `:550-556`, `durable_known_mints` `:561`, call `:793` (before seeding; fail closed).
```
SELECT mint FROM pulse.creates WHERE mint IN ({list}) \
         UNION DISTINCT \
         SELECT mint FROM pulse.token_card WHERE chain = 'solana' AND mint IN ({list})
```
Tables pulse.creates and pulse.token_card, `mint IN` up to 1,000. Result: mints already recorded; `unseeded()` (`:665`) drops them. APPLICATION-SIDE JOIN: result set filters the pool list from `getProgramAccounts` (RPC) before create rows are sent to the writer. READ-BEFORE-WRITE: yes, decides which `WriterEvent::Create` rows are written (`:808-830`).
#### stonkfun_backfill.2 create read-back (confirmation)
`creates_present_sql(list)` `:570-572`, `creates_present` `:575`, call `unconfirmed_creates` `:608-623` (up to `CONFIRM_ATTEMPTS` = 6 tries, 20 s apart, `:603-604`).
```
SELECT DISTINCT mint FROM pulse.creates WHERE mint IN ({list})
```
READ-AFTER-WRITE: decides whether the run ledger may close.
Writes: `pulse.creates` (via `WriterEvent::Create`), relabelled `pulse.token_card` rows (`persist_relabels`).

### token_card_backfill
Lane: background (`read_client()` `token_card_backfill.rs:1915-1925`, client-level `.shape(shape::TOKEN_CARD_BACKFILL, Lane::Background)`).
Feature: internal one-shot, resumable, idempotent backfill of `pulse.token_card` from `pulse.creates`, `wt.token_identity`, `pulse.graduations` and the registry RAM card (module doc `:1-50`). Boot step: `start_token_card_backfill(registry, tx, rpc_url)` called at `bin/st-indexerd.rs:29553`; `TOKEN_CARD_BACKFILL` flag default ON (`token_card_backfill.rs:224`, log text `:2692`), leader-only (`holds_leadership` `:1911`), units = one `pulse.creates` day partition each, ledgered in `pulse.token_card_backfill_ledger`; a second "missing" lane by mint prefix under `TOKEN_CARD_BACKFILL_MISSING` (`:2228`). After the ledger is complete a boot reads only the ledger and the partition list (INFERRED from the resumable ledger design `:496`, `:2656`). Pause 250 ms between units (`:319`). Not in the top_shapes_7d.tsv rows.
`{guard}` = `ch_mem_guard()`.
#### token_card_backfill.1 ledger read
`LEDGER_SQL` `:496`, call `:2656`: `SELECT unit FROM pulse.token_card_backfill_ledger FINAL ORDER BY unit`. Once per boot.
#### token_card_backfill.2 creates partitions
`creates_partitions_sql()` `:585-595`: `SELECT DISTINCT partition_id FROM system.parts WHERE database = 'pulse' AND table = 'creates' AND active ORDER BY partition_id {guard}`.
#### token_card_backfill.3 per-day compose source (the heavy read)
`creates_source_sql(day, tables)` `:689-693` -> `compose_source_sql(mints, outer_where, tables)` `:699-810`, run at `:2201` (`ch.query(sql).fetch_all::<SourceRow>()`). `{mints}` = `SELECT mint FROM pulse.creates WHERE toYYYYMMDD(block_time) = {day}`; `{outer_where}` = `WHERE toYYYYMMDD(block_time) = {day} `. `{ti_cols}`, `{g_cols}`, `{ti_join}`, `{g_join}` depend on whether `wt.token_identity` / `pulse.graduations` exist (`SourceTables`). Verbatim assembly:
```
SELECT \
            c.mint AS mint, \
            c.name AS name, \
            c.symbol AS symbol, \
            c.uri AS uri, \
            c.creator AS creator, \
            CAST(c.venue AS String) AS launchpad, \
            toUnixTimestamp64Milli(c.block_time) AS created_at_ms, \
            c.slot AS create_slot, \
            {ti_cols}, \
            {g_cols} \
         FROM ( \
            SELECT mint, name, symbol, uri, creator, venue, block_time, slot \
            FROM ( \
               SELECT mint, name, symbol, uri, creator, venue, block_time, slot \
               FROM pulse.creates \
               WHERE mint IN ({mints}) \
               ORDER BY {provisional_key} ASC, block_time DESC \
               LIMIT 1 BY mint \
            ) \
            {outer_where}\
         ) AS c \
         {ti_join}{g_join}\
         {guard}
```
`{provisional_key}` = `CAST(venue AS String) IN ({Venue::pool_init_labels_sql()})`. `{ti_join}` = `LEFT JOIN ( SELECT mint, decimals, decimals_known, toUInt128(supply_raw) AS supply_raw, supply_known, CAST(token_program AS String) AS token_program, image_uri FROM wt.token_identity WHERE mint IN ({mints}) ORDER BY ver DESC LIMIT 1 BY mint ) AS ti ON ti.mint = c.mint `. `{g_join}` = `LEFT JOIN ( SELECT mint, toUInt8(1) AS graduated, toUnixTimestamp64Milli(min(block_time)) AS graduated_at_ms FROM pulse.graduations WHERE mint IN ({mints}) GROUP BY mint ) AS g ON g.mint = c.mint `. `{ti_cols}` = `ti.decimals AS ti_decimals, ti.decimals_known AS ti_decimals_known, ti.supply_raw AS ti_supply_raw, ti.supply_known AS ti_supply_known, ti.token_program AS ti_token_program, ti.image_uri AS ti_image_uri` (zero literals when the table is absent); `{g_cols}` = `g.graduated AS graduated, g.graduated_at_ms AS graduated_at_ms`.
SQL JOINs: 2 LEFT JOINs (pulse.creates x wt.token_identity, x pulse.graduations), with `mint IN (subquery)`. Tables pulse.creates (day filter `toYYYYMMDD(block_time) = day`, i.e. the day partition), wt.token_identity, pulse.graduations. Result: one row per mint born that day (tens of thousands). Overlap: identity / creator / venue of a token (see Overlaps).
#### token_card_backfill.4 missing lane source
`missing_source_sql(prefix, tables)` `:2268-2278`, run by `run_missing_unit` `:2281-2290`; `{mints}` replaces the day subquery:
```
SELECT mint FROM pulse.mint_daily WHERE mint >= '{lo}' AND mint < '{hi}' \
         AND mint NOT IN (SELECT mint FROM pulse.token_card \
                          WHERE chain = '{chain}' AND mint >= '{lo}' AND mint < '{hi}') \
         GROUP BY mint
```
then fed to `compose_source_sql(&mints, "", tables)` (.3 text with no outer WHERE). `TOKEN_CARD_CHAIN` const. Mint-prefix ranges.
#### token_card_backfill.5 other probes
* `reserved_max_ver_sql` `:607-610`: `SELECT max(ver) FROM pulse.token_card WHERE ver <= {RESERVED_VER_MAX} {guard}`.
* `table_exists_sql` `:613-618`: `SELECT count() FROM system.tables WHERE database = '{database}' AND name = '{table}' {guard}`.
* `creates_membership_sql(mint_list)` `:823-825`: `SELECT DISTINCT mint FROM pulse.creates WHERE mint IN ({mint_list})`.
* `das_tail_sql(limit)` `:927-942`: `SELECT {STORED_CARD_COLUMNS} FROM ( SELECT {STORED_CARD_SOURCE_COLUMNS} FROM pulse.token_card WHERE chain = 'solana' ORDER BY ver DESC LIMIT 1 BY chain, mint ) WHERE ver <= {RESERVED_VER_MAX} AND name = '' AND symbol = '' LIMIT {limit} {guard}` (finds still-nameless cards; READ-BEFORE-WRITE for the DAS identity fill, budget `DAS_BATCH` 100 mints per call, `:302`).
* parity: `parity_source_sql` `:945-948` `SELECT uniqExact(mint) FROM pulse.creates {guard}`; `parity_card_sql` `:956-961` `SELECT uniqExact(mint) FROM pulse.token_card WHERE chain = 'solana' AND ver <= {RESERVED_VER_MAX} {guard}`.
Writes: `pulse.token_card` rows (via `WriterEvent`), `INSERT INTO pulse.token_card_backfill_ledger (unit, rows_written, done_at) SELECT '{key}', {rows}, now()` (`ledger_insert_sql` `:507-513`).
### creator_repair
Lane: background (`read_client().map(|c| c.shape(shape::CREATOR_REPAIR, Lane::Background))` `creator_repair.rs:1623`; all reads go through that client).
Feature: internal repair of the all-zero / empty / platform-wallet CREATOR in `pulse.token_card` (module doc `:1-45`; affects the dev/creator shown on cards). Boot step: `start_creator_sentinel_repair` (`:1606`, called at `bin/st-indexerd.rs:29594`), on by default (`CREATOR_SENTINEL_REPAIR`, `:1611`), requires `TOKEN_CARD_WRITER` (`:1615`). One whole-table walk at boot in windows of `DEFAULT_WINDOW` = 2,000 mints (max 20,000, `:441-442`), 250 ms between windows (`:465`), write batch 1,000 (`:460`); then a re-pass every `REPASS_INTERVAL` = 6 h (`:1803`) over recent candidates in pages of `RECENT_PAGE` = 20,000 (`:1808`). Not in the top_shapes_7d.tsv rows.
`{guard}` = `ch_mem_guard()`. `{bound}` = `Scope::mint_bound()` (`:654-667`): `mint > '{after}' AND mint <= '{end}'`, plus in the re-pass scope ` AND mint IN (SELECT mint FROM pulse.token_card PREWHERE ver > {floor} WHERE chain = 'solana' AND mint > '{after}' AND mint <= '{end}' AND creator IN ({damaged}))`. `{damaged}` = `'{ZERO_PUBKEY_B58}', '', <DBC platform wallets>` (`:722-724`); `{empty}` = `'{ZERO_PUBKEY_B58}', ''` (`:707-709`).
#### creator_repair.1 mint window (cursor)
`window_mints_sql(after, rows)` `:556-562`, call `:2115`.
```
SELECT mint FROM pulse.token_card \
         WHERE chain = 'solana' AND mint > '{after}' \
         ORDER BY mint ASC LIMIT {rows}
```
Keyset pagination on mint (sort key), `rows` = window x `WINDOW_ROWS_PER_MINT` = 2 (`:569`).
#### creator_repair.2 damaged winning cards
`sentinel_rows_sql(scope)` `:750-765`, call `:2331`.
```
SELECT {STORED_CARD_COLUMNS} \
         FROM ( \
            SELECT {STORED_CARD_SOURCE_COLUMNS} \
            FROM pulse.token_card \
            WHERE chain = 'solana' AND {bound} \
            ORDER BY mint ASC, ver DESC \
            LIMIT 1 BY chain, mint \
         ) \
         WHERE creator IN ({damaged}) {guard}
```
Dedup by `LIMIT 1 BY chain, mint` on newest `ver`, then damage filter. Full row columns (`STORED_CARD_COLUMNS`) because the repaired card is re-written.
#### creator_repair.3 empty-creator cards (launchpad)
`empty_cards_sql(scope)` `:907-920`, call `:960`.
```
SELECT mint, launchpad FROM ( \
            SELECT mint, creator, CAST(launchpad AS String) AS launchpad \
            FROM pulse.token_card \
            WHERE chain = 'solana' AND {bound} \
            ORDER BY mint ASC, ver DESC \
            LIMIT 1 BY chain, mint \
         ) WHERE creator IN ({empty}) {guard}
```
#### creator_repair.4 birth creator from creates
`creates_creators_sql(scope)` `:846-857`, call `:2292`. `{damaged}` here = `winning_rows_with(scope, empty)` (`:737-747`) = `SELECT mint FROM ( SELECT mint, creator FROM pulse.token_card WHERE chain = 'solana' AND {bound} ORDER BY mint ASC, ver DESC LIMIT 1 BY chain, mint ) WHERE creator IN ({creators})`; `{births}` = quoted bonding-curve venue labels (`birth_venues_sql` `:874`).
```
SELECT mint, argMin(venue, block_time) AS birth_venue, \
         argMin(creator, block_time) AS birth_creator FROM pulse.creates \
         WHERE {bound} AND mint IN ({damaged}) AND venue IN ({births}) \
         GROUP BY mint {guard}
```
APPLICATION/SQL SEMI-JOIN: pulse.token_card winners feed pulse.creates through an inline `IN (subquery)`. READ-BEFORE-WRITE: the birth creator decides the card rewrite.
#### creator_repair.5 platform-wallet creates
`platform_creates_sql(scope)` `:996-1007`, call `:1340`.
```
SELECT mint, slot, signature, toUnixTimestamp64Milli(block_time) AS block_time_ms, \
         name, symbol, uri, venue, cashback_enabled FROM pulse.creates \
         WHERE {bound} AND mint IN ({platform}) AND creator IN ({wallets}) \
         ORDER BY mint ASC, block_time ASC LIMIT 1 BY mint {guard}
```
`{platform}` = `winning_rows_with(scope, platform wallets)`, `{wallets}` = `platform_creators_sql()` (`:713`).
#### creator_repair.6 create-tx buyers (application-side join)
`create_buyers_sql(creates)` `:1057-1096`, call `:1352` (`with_guard_options(ch.query(&sql), &buyer_read_options())`). IN lists built from .5's result (slots, signatures, mints; `BUYERS_PER_CREATE` = 4, `:1042`).
```
SELECT mint, signature, groupUniqArray({BUYERS_PER_CREATE})(trader) AS buyers, \
         uniqExact(trader) AS buyer_count \
         FROM pulse.trades \
         WHERE slot IN ({slots}) AND signature IN ({sigs}) AND mint IN ({mints}) \
         AND side = 'buy' AND ohlc_side_pool = 0 \
         AND block_time >= fromUnixTimestamp64Milli(toInt64({lo}), 'UTC') \
         AND block_time <= fromUnixTimestamp64Milli(toInt64({hi}), 'UTC') \
         GROUP BY mint, signature LIMIT {n}
```
Table pulse.trades; filters slot IN, signature IN, mint IN, time range of the creates plus `BUYER_TIME_MARGIN_MS`.
#### creator_repair.7 recent candidates (re-pass)
`recent_candidates_sql(floor, after)` `:1854-1863`, call `:1958`.
```
SELECT DISTINCT mint FROM pulse.token_card \
         PREWHERE ver > {floor} \
         WHERE chain = 'solana' AND mint > '{after}' AND creator IN ({damaged}) \
         ORDER BY mint ASC LIMIT {RECENT_PAGE} {guard}
```
Writes: re-written `pulse.token_card` rows through the token-card writer channel (`ch_tx: mpsc::Sender<WriterEvent>`, `:1608`).
### quote_scale_repair
Lane: background for reads, writer for DDL/claim INSERTs (`.shape(shape::QUOTE_SCALE_REPAIR, Lane::Background|Writer)` at `quote_scale_repair/settle.rs:76, 178, 191, 206, 220, 252, 264, 288, 325, 543, 582, 593 (Writer), 616 (Writer), 799, 821 (Writer), 981, 1012, 1021, 1185`; the client default is `repair_bin`, `settle.rs:47-57`).
Feature: operator-run one-shot repair binaries (`bin/quote_scale_repair`, `bin/graduate_quote_repair`; module doc `settle.rs:1-12`) that fix raw `pulse.trades` rows and rebuild derived tables (`mint_daily`, `trader_pnl_daily`, candles) per `(mint, day)` cell. NOT a service loop; not in production steady state. Frequency: only while an operator runs the binary; per cell it issues the statements below. Not in top_shapes_7d.tsv rows (INFERRED: no steady traffic). Left BRIEF (statement list with file:line and tables).
Statements:
* `trade_tables` `settle.rs:70-81`: `SELECT concat(database, '.', name) FROM system.tables WHERE database = 'pulse' AND name IN ('trades', 'trades_recent', 'trades_v2', 'trades_marks')`.
* `view_bodies` `:170-228`: `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = ?` (bind view name; each derived view and the Global Fees view `GFEE_VIEW`) and `SELECT name FROM system.columns WHERE database = 'pulse' AND table = ? ORDER BY position`.
* `stale_tables` `:232-335` per cell: raw sums `raw_sums_sql` (`quote_scale_repair.rs:1179-1195`): `SELECT toUInt64(sum({count})) AS n, toFloat64(sum({amount})) AS amount, {lamports} AS lamports FROM ({body}) SETTINGS max_execution_time = 120` where `{body}` is the deployed view SELECT bounded to the mint and the day (`bounded_view_body`), i.e. a re-run of the view over `pulse.trades` for that mint/day; derived sums `derived_sums_sql` (`quote_scale_repair.rs:1152`) over `pulse.mint_daily` / `pulse.trader_pnl_daily` / candle tables; fee sums `gfee_raw_sums_sql` / `gfee_derived_sums_sql` (`:904`, `:927`); ATH high `high_raw_sql` / `high_derived_sql` (`:958`, `:969`) after `ath_daily_high::high_write_enabled`.
* PnL rewrite lane (`pulse.candle_repair_owner`): `PNL_HOLDER_SQL` `:562-564` = `SELECT argMax(owner, at) AS owner, toInt64(dateDiff('second', max(at), now64(3))) AS age FROM pulse.candle_repair_owner WHERE lane = 'trader_pnl_rewrite'`; `pnl_still_owner` `:540-544` = `SELECT toUInt8({pnl_owner_is_sql(owner)})`; claim INSERT `pnl_claim_sql` (`:592`, Writer) and heartbeat `pnl_renew_sql` (`:615`, Writer, `INSERT ... SELECT ... WHERE <owner holds the lane>`).
* Cell markers (`pulse.mint_daily_repair_pending`): `PNL_CELL_MARKER_SQL` `:785-786` = `SELECT argMax(reason, ver) FROM pulse.mint_daily_repair_pending WHERE mint = ? AND day = ?`; `PNL_INTENT_SQL` `:761` (Writer) `INSERT INTO pulse.mint_daily_repair_pending ...`; `PNL_PENDING_SQL` `:779-782` = `SELECT substring(mint, 14) AS cell_mint, day FROM ( SELECT mint, day, argMax(reason, ver) AS newest FROM pulse.mint_daily_repair_pending WHERE startsWith(mint, '~pnl_rewrite:') GROUP BY mint, day) WHERE newest = 'pnl_intent' ORDER BY day DESC, cell_mint LIMIT 10000`.
* Post-rewrite check `pnl_trader_diff_sql(body, mint, from, until)` (`:842`, call `:977-982`): per-trader diff of `pulse.trader_pnl_daily` against the raw rows (text not read).
* `TRADES_ENGINE_SQL` `:718-719` = `SELECT engine_full FROM system.tables WHERE database = 'pulse' AND name = 'trades'`.
* `:1180-1186` = `SELECT toUInt64(count()) FROM system.columns WHERE database = 'pulse' AND table = 'mint_daily' AND name = 'gfee_dust_rows'`.
Writes (rebuild): `DELETE`/`ALTER ... UPDATE` of `pulse.trades` copies and `INSERT ... SELECT` rebuilds (`rebuild_insert_sql` `quote_scale_repair.rs:817`, `delete_range_sql` `:1000`), written under these statements' Writer shape (INFERRED for lines not shown).
Read-before-write: every table is compared with the raw rows first and only a disagreeing table is rebuilt (module doc `settle.rs:6-12`).
### venue_price_events
Lane: writer (client-level `.shape(shape::VENUE_PRICE_EVENTS, Lane::Writer)` `venue_reconciler.rs:2456`; `ch_wal::Outside::durable("pulse.venue_reconciler_price_events", shape::VENUE_PRICE_EVENTS, Lane::Writer)` `:2581-2585`).
WRITE-ONLY: no SELECT is issued under this shape (grep `FROM `/`.query(` in `venue_reconciler.rs` below line 3000 finds none; the sink is an append of a forensic row per price change, `:2440-2449`, `:2595-2600`, `INSERT` into `pulse.venue_reconciler_price_events`, migration 0042). Suppressed under `CH_READ_ONLY` (`:2451`). Nothing reads the table at request time (comment `:2440`). No read to inventory.

### sol_usd_history
Lane: background (`.shape(shape::SOL_USD_HISTORY, Lane::Background)` `sol_usd_history.rs:302` and client-level `:505`).
Feature: internal. SOL/USD rate at a past moment for repair lanes (gap heal, chain catch-up, redrive, truncation refill, trade backfill) that convert USDC/USD1-quoted fills to SOL-equivalent lamports (module doc `:1-40`). Callers: `gap_heal.rs:6330, 6813`, `chain_catchup.rs:2747`, `trade_backfill.rs:9149`, `truncation_refill.rs:2257`; boot step `spawn_warmer_from_env()` at `bin/st-indexerd.rs:29097`. The warmer reads the last `WARM_HOURS` = 24 hours at boot (`:474`, `:488`) and then ticks every `WARM_EVERY_SECS` = 30 s (`:476`, `:491`); an hour is read at most once per `RETRY_SECS` while incomplete, and a complete hour is never read again (`:482`). In-process cache of up to `MAX_HOURS` = 336 hours (`:54`) and a per-hour single-flight gate (`:264-267`); a fill within `CURRENT_RATE_HORIZON_SECS` of now uses the live rate with no read (`:32`).
#### sol_usd_history.1 hour read
`hour_sql(hour)` `:245-260`, calls `:301-304`, 10 s server (`READ_MAX_SECS` `:59`), 12 s client (`READ_TIMEOUT_SECS` `:216`). `{guard}` = ` SETTINGS ...` from `mem_guard_for_with_deadline(ch_query_mem_bytes(), 10)` (`trade_backfill.rs:1653-1655` = Background lane guard with `max_execution_time = 10`).
```
SELECT toInt64(toUnixTimestamp(toStartOfMinute(ts))) AS minute, \
         median(sol_usd) AS rate \
         FROM pulse.quote_price_log \
         WHERE ts >= toDateTime64({hour}, 3, 'UTC') \
         AND ts < toDateTime64({end}, 3, 'UTC') \
         AND sol_usd > 0 \
         GROUP BY minute ORDER BY minute LIMIT 60 {guard}
```
Table pulse.quote_price_log (about 0.74 M rows on prod 2026-09-28, `:22`); range on `ts` (1 hour); `sol_usd > 0`; GROUP BY minute, `median`. At most 60 rows. Overlap: SOL/USD price is also held live in the registry oracle; this table is the stored history of the same value.
### transfers_backfill
Lane: background reads (`start_transfers_backfill` builds `cohort_backfill::read_client().map(|c| c.shape(shape::TRANSFERS_BACKFILL, Background))` `transfers_backfill.rs:2028-2029`); writer lane for the cursor and capped-mint INSERTs (`:1718-1722`, `:1765-1769`).
Feature: internal. Scoped repair of the `pulse.transfers` hole (per-mint launch-era walks, module doc `:1-60`) feeding the DBC-family airdrop arm of bundler%. Boot step `start_transfers_backfill` (`:2009`, called at `bin/st-indexerd.rs:30017`); INERT unless a window is armed via `TRANSFERS_BACKFILL_FROM/TO` env (`:2013-2019`), needs a paid RPC URL. Tick every 10 s (`TICK` `:140`), credit budget 60,000/hour default (`:149`), worklist fetch 50,000 `pulse.creates` rows per read, handed out 200 at a time from RAM (`:169-180`). Not in top_shapes_7d.tsv rows (INFERRED: lane not armed, or tiny). `read()` (`:1140-1142`) = `with_guard_options(self.ch.query(sql), &read_options())` with `read_options()` = `guard_settings_lane(mem, ch_query_max_secs() (60 s), Background)` as URL options (`:805-811`; reason: the IN list is about 9.2 KiB and the in-SQL clause died on Code 164, `:795-804`).
#### transfers_backfill.1 worklist (launches in the window)
`worklist_sql(scope, limit)` `:377-396`, calls `:1191`, `:1215`. Binds: window start ms, window end ms, cursor slot, cursor mint. `{venue}` = `` for `Scope::Traded` or ` AND venue IN ({DBC_FAMILY_VENUES})` for `Scope::Dbc`.
```
SELECT mint, slot, venue FROM pulse.creates FINAL \
         WHERE block_time >= fromUnixTimestamp64Milli(toInt64(?)) \
         AND block_time < fromUnixTimestamp64Milli(toInt64(?)) \
         AND (slot, mint) > (toUInt64(?), ?){venue} \
         ORDER BY slot, mint LIMIT {limit}
```
Table pulse.creates with FINAL, time range + keyset on (slot, mint) (comment `:22`: "every read scans the table"). Frequency: once per 50,000 mints consumed (each fetch refills the RAM buffer).
#### transfers_backfill.2 traded filter (application-side join)
`traded_filter_sql()` `:603-607`, call `:1244`. `mint IN ?` bound as an array of the fetched mints.
```
SELECT mint FROM pulse.mint_daily WHERE mint IN ? \
     GROUP BY mint HAVING sum(trades) >= toUInt64(?)
```
Bind 2 = `TRANSFERS_BACKFILL_MIN_TRADES` (default 100, `:155`). Application-side join: worklist mints (.1) -> IN list of .2 (only for `Scope::Traded`).
#### transfers_backfill.3 landed-row check (read-before-write)
`landed_sql()` `:724-729`, call `:1815`.
```
SELECT mint, slot, signature, event_index FROM pulse.transfers \
     WHERE mint IN ? AND slot >= toUInt64(?) AND slot <= toUInt64(?) \
     LIMIT 1000000
```
Used to verify written rows landed before the cursor passes a mint (`VERIFY_BATCH` = 100 mints, `:1086`); READ-AFTER-WRITE decides cursor advance.
#### transfers_backfill.4 capped-mint resume rows
`capped_open_sql()` `:771-779` (call `:1331`) and `capped_open_all_sql()` `:784-791` (call `:1285`):
```
SELECT lane, mint, create_slot, span_from, span_to, resume_token, done, \
         toUnixTimestamp64Milli(updated_at) AS updated_at \
         FROM pulse.transfers_backfill_capped FINAL \
         WHERE lane = ? AND done = 0 \
         ORDER BY create_slot, mint LIMIT {WORKLIST_BATCH}
```
(the `_all` form has no LIMIT).
#### transfers_backfill.5 cursor load
`load_cursor` `:1144-1160`:
```
SELECT lane, cursor_slot, cursor_mint, mints_done, pages, credits, done, \
                   toUnixTimestamp64Milli(updated_at) AS updated_at \
                   FROM pulse.transfers_backfill_cursor FINAL WHERE lane = ?
```
Once at start. Writes: `pulse.transfers` rows (via the writer channel, `source = backfill`), `pulse.transfers_backfill_capped`, `pulse.transfers_backfill_cursor` (each 60 s, `CURSOR_WRITE_EVERY` `:162`).

### hot_transfers
Lane: background (`.shape(shape::HOT_TRANSFERS, Lane::Background)` on the `cohort_backfill::read_client()` clone, `hot_transfers.rs:1932-1933`).
Feature: internal lane that walks launch-era plain SPL transfers of open-page / Final Stretch / Migrated mints (airdrop arm of bundler%, insider%, module doc `:1-40`). Boot step: `start_hot_transfers` (`:1883`), on unless `HOT_TRANSFERS_ENABLED=0`, needs paid RPC URL. The lane itself has NO SQL of its own; its two ClickHouse reads are calls into `cohort_backfill`:
* `anchored_create_slot_from_ch(ch, mint)` (`hot_transfers.rs:1326`) -> `create_anchor_sql()` `cohort_backfill.rs:3470-3480` (verbatim in cohort_backfill.14: `SELECT slot, creator FROM pulse.creates WHERE mint = ? AND slot > 0 ORDER BY (toString(venue) IN ({launchers})) DESC, block_time DESC, slot DESC, signature DESC LIMIT 1 {mem_guard}`).
* `graduation_slot_from_ch(ch, mint)` (`hot_transfers.rs:1340`) -> `graduation_slot_read` `cohort_backfill.rs:7520-7538`, which stamps its own shape `GRADUATIONS_LOOKUP` (so that one is not attributed to `hot_transfers`): `SELECT min(slot) AS slot FROM pulse.graduations WHERE mint = ? {mem_guard}`.
CORRECTION from tracing: both statements stamp their own shapes (`CREATES_LOOKUP` at `cohort_backfill.rs:3516`, `GRADUATIONS_LOOKUP` at `:7533`; `card_anchor` uses `TOKEN_CARD_LOOKUP`), so NO ClickHouse statement is attributed to `hot_transfers` at 7541a10fc9 (the shape is on the client only and every statement it carries is overridden). Frequency: per hot mint at walk start (era anchor), then held in the lane (`walks`, `:1938`). Not in the top rows.
### wt_lane
Lane: background client (`Client::default().shape(shape::WT_LANE, Lane::Background)` `wt_lane.rs:890-895`).
Feature: internal tracked-wallet LIVE lane, writes `wt.fills` (and `wt.shed` hole ledger) from the stream (module doc `wt_lane.rs:1-46`). Off by default: `WT_LIVE_FILLS` absent means off (`:857-864`); off under `CH_READ_ONLY` (`:875`). Boot step `start_from_env` (`:857`). All reads are boot probes, once per process:
* `wt_lane.rs:898` `SELECT 1` (connectivity).
* `wt_lane.rs:912-914` `SELECT count() FROM system.tables WHERE database = 'wt' AND name IN ('fills', 'shed')` (the schema must exist; refuses to start unless 2).
* `sink.seed_rev()` -> `st-wallet-tracking/src/sink.rs:382-385` `SELECT max(rev) FROM wt.shed` (runs on the same shaped client: the sink is built from `insert_client = client.with_option(..)` `wt_lane.rs:934-937`, so it carries `wt_lane`). READ-BEFORE-WRITE: it raises the shed version floor above what is stored before any `wt.shed` write (`wt_lane.rs:938-949`).
Writes: `INSERT INTO wt.fills`, `wt.shed` (not reads; table-level, not enumerated here). Not in top_shapes_7d.tsv. The `wt.*` reads that matter for volume (`wt.token_identity`, shape `wt_token_identity`, 630 calls/day, 81 GB/day) are other shapes.

### image_push
Registered (`ch_shapes.rs:460`) with NO call site and NO ClickHouse statement: `git grep` for `IMAGE_PUSH` / `image_push` finds only the registry line, Prometheus counters (`st-common/src/metrics.rs:20881-20910`) and the module `crates/st-indexer/src/image_push.rs` (no `clickhouse`, `pulse.`, or `FROM` in it; it is an HTTP uploader fed by `image_cache.rs:1243`, started at `bin/st-indexerd.rs:27828`). So the id is declared but unused by any ClickHouse statement.

### persist_probe
Lane: writer (almost all) and background (`trade_backfill.rs`). These are the persistence layer's reads that decide what to write. Statements:
#### persist_probe.1 old-partition active part count
`old_parts_probe_sql()` `persistence/clickhouse.rs:1899-1902`, call `active_parts_of` `:1918-1933` (`.shape` `:1927`, binds database, table, day id, month id). Fails open (the INSERT itself is 252-guarded, `:1910`).
```
SELECT count() FROM system.parts \
     WHERE database = ? AND table = ? AND partition IN (?, ?) AND active
```
Frequency: per old-partition batch write (INFERRED from "old-lane batch key").
#### persist_probe.2 pre-existing keys of a sealed old-partition chunk (dedup before insert)
`preexisting_keys_sql(table, partition_key, slots)` `:1988-2002`, call `probe_once` `:2079-2094` (`.shape` `:2088`; guard as URL options `preexisting_probe_options` `:2008`: `lane_guard_options(Background, timeout)`; one immediate retry, fails OPEN, comment `:2066-2078`).
```
SELECT slot, signature, event_index FROM {table} \
         WHERE toYYYYMMDD(block_time) = {partition_key} AND slot IN ({list})
```
`{table}` = `TradeRow::TABLE` (trades) or another old-lane table. Partition-pruned slot-IN probe. READ-BEFORE-WRITE: rows already present are dropped from the INSERT.
#### persist_probe.3 scoped variant (transfers: scope = mint)
`preexisting_scoped_keys_sql` `:2169-2191`, call `:2273-2276`.
```
SELECT {scope_column} AS scope, slot, signature, event_index FROM {table} \
         WHERE toYYYYMMDD(block_time) = {partition_key} \
         AND {scope_column} IN ({scope_list}) AND slot IN ({slot_list})
```
#### persist_probe.4 boot-band replay filter (fail CLOSED)
`split_preexisting_boot_band` `:2427-2447` uses `preexisting_keys_sql(TradeRow::TABLE, partition_key, &slots)` (statement as .2), executed by `boot_band_probe` `:2499-2517` (`.shape` `:2511`; 3 attempts, 5 s each, backoff 250 ms, `:2395-2402`). Per boot-band replay batch.
#### persist_probe.5 committed-frontier probe (live lane)
`committed_keys_sql(table, partition_key, slots, mint_binds)` `:2671-2689`, call `committed_probe_once` `:2718-2736` (`.shape` `:2729`, binds mints).
```
SELECT slot, signature, event_index FROM {table} \
         WHERE toYYYYMMDD(block_time) = {partition_key} AND slot IN ({list}){mint_pred}
```
`{mint_pred}` = `` or ` AND mint IN (?, ?, ...)`.
#### persist_probe.6 committed band keys
`committed_band_keys_sql(table, from, to)` `:2874-2879`, call `committed_trade_keys` `:2901`+ (`.shape` `:3045`, wall cap `COMMITTED_BAND_MAX_WALL`).
```
SELECT slot, signature, event_index FROM {table} \
         WHERE slot BETWEEN {from} AND {to}
```
#### persist_probe.7 single-row existence
`old_row_exists_sql(table)` `:3069-3074`, call `:3085-3092`:
```
SELECT count() FROM {table} \
         WHERE slot = ? AND signature = ? AND event_index = ? LIMIT 1
```
#### persist_probe.8 version-floor seeds (boot / takeover; the heavy one)
* `holder_ver_seed_sql(table)` `:19678-19680`: `SELECT max(ver) FROM pulse.{table}` for `holder_book_meta` and `holder_state` (`HOLDER_VER_SEED_TABLES` `:19655`), both run concurrently with `max_execution_time` 30 s (`read_holder_ver_max` `:19743-19756`, shape `:19747`; also the pre-lock seed client `:12320-12325`). Prod: pulse.holder_state, writer lane, 6 calls/day, 22.7 GB/day, 450,970,746 rows per call, avg 6.4 s, p95 8.3 s, 16 bad hours (`top_shapes_7d.tsv`): a whole-table `max(ver)` scan per boot/takeover. Called by `seed_holder_version_source` `:19726` and `prelock_holder_version_seed_from_env` `:12313`.
* `token_card_ver_seed_sql()` `:17955-17957`: `SELECT max(ver) FROM pulse.token_card`, `seed_token_card_version_source` `:18105-18114` (30 s, `:17942`; shape `:18109`).
READ-BEFORE-WRITE: the maximum raises the process version counter so new rows outrank stored ones.
#### persist_probe.9 write-log probes (ch_wal)
* `ch_wal.rs:3104-3111` `SELECT name, type FROM system.columns WHERE database = ? AND table = ? ORDER BY position` (column types of a replay target, cached per table `:3101`).
* `ch_wal.rs:3463-3475` and `ch_wal/spool.rs:2166-2177`: `existing_keys_sql(table, scoped, partition, slots, mints)` `ch_wal.rs:3317-3345`, 5,000 slots per statement, `max_execution_time=30`, retried fail-closed:
```
SELECT mint AS scope, slot, signature, event_index FROM {table} \
             WHERE toYYYYMMDD(block_time) = {partition} AND mint IN ({mint_list}) AND slot IN ({slot_list})
```
(scoped = transfers) or
```
SELECT '' AS scope, slot, signature, event_index FROM {table} \
             WHERE toYYYYMMDD(block_time) = {partition} AND slot IN ({slot_list})
```
Per replay of a logged/adopted trades or transfers record (drain after restart or leader takeover).
#### persist_probe.10 trade-backfill probes (background lane)
* `persisted_trade_keys` `trade_backfill.rs:7345-7375`, `persisted_trade_keys_sql(rows)` `:7275-7284`, via `persisted_key_probe_query` `:7314-7317` (shape PERSIST_PROBE, Background; options: 128 MiB memory, 5 s, `max_rows_to_read` 1,000,000, `:7290-7296`), chunks of `PERSISTED_KEY_CHUNK` = 256 keys (`:7287`):
```
SELECT slot, signature, event_index FROM pulse.trades \
         WHERE mint = ? AND (slot, signature, event_index) IN ({tuples}) \
         GROUP BY slot, signature, event_index
```
with `{tuples}` = repeated `(?, ?, ?)`. Fails closed.
* `heal_existing_rows` `trade_backfill.rs:10766-10783` using `history_heal::existing_keys_sql(mint, lo, hi)` `history_heal.rs:243-254`:
```
SELECT signature, virtual_sol_reserves, virtual_token_reserves, \
         real_sol_reserves, real_token_reserves \
         FROM pulse.trades WHERE mint = '{}' AND slot >= {} AND slot <= {} \
         {}
```
(last `{}` = `ch_mem_guard()`; never FINAL).

### persist_insert
Lane: writer. INSERTs only, plus the one read that decides a write. Tables it inserts into (shape `persist_insert`): `shed_ranges` (`persistence/clickhouse.rs:4155`, `:4168`), `pulse.ingest_pins` (`:7395`), `trade_key_breaks` (`:21164`, `:21173`), `fee_claims` (`:23169`, `:23187`), `token_boosts` (`:23362`, `:23380`), `trades_unpriced` (`:24043`), via `build::<T>` -> `LoggedInserter::new(..., shape::PERSIST_INSERT, Lane::Writer)` (`:24526-24543`): `txs_undecodable` (`:24850`), `trades_unpriced` (`:25444`, `:25491`), `creates_provisional` (`:25629`), `creates` (`:25647`), `graduations` (`:25703`), `cohorts` (`:25790`, plus the unlogged re-derive inserter `:25745-25750`), and, outside that file, `pulse.creates_mint_genesis` (`cohort_scan_marks.rs:1000-1004`, `MINT_GENESIS_TABLE`) and `pulse.ingest_breaks` (`deploy_audit.rs:541-546`, through `slot_ledger::insert_breaks_logged`). `lane_comment` maps any non-trades/transfers writer table to this shape (`:9741-9747`). The numbers are the lines of the shape call; the exact table behind a few `build::<..>` lines (25444, 25491, 25629..25790) is by their type arguments and table-name literals read from the grep, not from each statement.
READ that decides a write: none under this shape itself; the decision reads are persist_probe (above), `cohort_backfill.4` / cohort_rederive `stored_rows_sql`, and `insider_graph.3`.

### schema_gate
Lane: background / writer / interactive (see per site). The schema gate's `system.columns` / `system.tables` / ledger probes:
* `ath_daily_high.rs:348-364` (`probe`): `SELECT toUInt64(count()) FROM system.columns WHERE database = 'pulse' AND table = 'mint_daily' AND name = 'high'` and `SELECT toUInt64(count()) FROM system.tables WHERE database = 'pulse' AND name = 'mint_daily_high_mv'` (Background).
* `global_fees.rs:956-961` `COLUMNS_PROBE_SQL`: `SELECT toUInt64(countIf(name IN ('gfee_lamports', 'gfee_unstamped_rows'))), toUInt64(countIf(name = 'gfee_dust_rows')) FROM system.columns WHERE database = 'pulse' AND table = 'mint_daily' AND name IN ('gfee_lamports', 'gfee_unstamped_rows', 'gfee_dust_rows')` (`:976`) and `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'mint_daily_gfee_mv'` (`:984`).
* `mint_daily_fp.rs:213-227`: `SELECT toUInt64(count()) FROM system.columns WHERE database = 'pulse' AND table = 'mint_daily' AND name = 'fp'` and `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'mint_daily_mv'`; record read `record_read_sql()` `:356-361`: `SELECT toUInt32(max(day)) FROM {PENDING_TABLE} WHERE mint = '{RECORD_MINT}' AND state = {RECORD_STATE}` (`.shape` `:366`, `pulse.mint_daily_repair_pending`); record write `:384-392` (Writer INSERT).
* `mint_daily_mv_since.rs:405-417`: `SELECT day, reason FROM {PENDING_TABLE} WHERE mint = '{RECORD_MINT}' AND state = {RECORD_STATE} ORDER BY ver DESC LIMIT 1`; write `:437-445`.
* `cohort_scan_marks.rs:371-376` `cols_floor_sql()` (cached 60 s, `:439-460`, `.shape` `:447`): `SELECT toInt64(toUnixTimestamp(metadata_modification_time)) AS t FROM system.tables WHERE database = 'pulse' AND name = 'trades_marks_mv' AND position(create_table_query, 'ix_name') > 0 AND position(create_table_query, 'venue') > 0 LIMIT 1`.
* `search_ch.rs:2917-3003`: `TOKEN_CARD_DEX_PAID_KNOWN_PROBE_SQL` = `SELECT dex_paid_known FROM pulse.token_card LIMIT 0` (Interactive lane, `execute()`, reprobed at most every 60 s, `:2923`; runs on the token search path).
* `persistence/clickhouse.rs:12040-12090` `ensure_schema_at_takeover`, `:12261`, `:12447` (Writer clients): the schema fingerprint read/store and `schema_fingerprint::shape_sql` (`schema_fingerprint.rs:239-250`): `SELECT database, name, create_table_query FROM system.tables WHERE database IN ({}) AND name IN ({})` and `SELECT name AS database, '' AS name, '' AS create_table_query FROM system.databases WHERE name IN ({})` joined `UNION ALL`. Once per takeover/boot. (`read_schema_fingerprint` SQL not read.)
Brief: no table data is read.

### schema_boot
Lane: writer. Boot-time DDL and probes. Sites (shape call lines): `persistence/clickhouse.rs:1591` (`trades_engine_full_sql` probe), `:6302` and `:6423` (`SELECT 1` connectivity checks), `:6558` (`install_candle_live_order_from_deployed_view`), `:6824` (`retry_cohort_window_schema`), `:12485` (`SchemaAdmin`, the main `ensure_schema` admin client, every boot-time DDL/ALTER), `:18041` (`retry_token_card_schema`), `:26064` (holder schema retry). Plus the relayout migrations (one-shot, operator-armed, default OFF): `candle_day_high_relayout.rs:163,171` (flag `CH_CANDLE_DAY_HIGH_RELAYOUT` `:84`), `candles_1m_relayout.rs:857,1072,1090,1128,1183,1193,1209,1234,1252`, `cohorts_relayout.rs:840,1051,1070,1107,1154,1162,1188` (`CH_COHORTS_RELAYOUT` `:262`), `holder_snapshots_relayout.rs:953,1191,1210,1248,1295,1303,1329` (`CH_HOLDER_SNAPSHOTS_RELAYOUT` `:315`), `mint_daily_relayout.rs:270,290`, `mint_price_summary_relayout.rs:737,948,967,1008,1055,1072,1079` (`CH_MINT_PRICE_SUMMARY_RELAYOUT` `:244`), `trades_marks_relayout.rs:601,767,772,819` (`CH_TRADES_MARKS_RELAYOUT` `:226`), `trades_unpriced_relayout.rs:798,992,1010,1081,1091,1107,1119` (`CH_TRADES_UNPRICED_RELAYOUT` `:295`), `wallet_links_relayout.rs:670,881,900,974,991,998` (`CH_WALLET_LINKS_RELAYOUT` `:226`).
What the relayout files READ (all `pulse`): `system.tables` (`SELECT name, toString(uuid) AS uuid, engine_full, comment[, create_table_query] FROM system.tables WHERE database = 'pulse' ...`, e.g. `cohorts_relayout.rs:835`), `system.processes` (`SELECT count() FROM system.processes WHERE query_id != queryID() ...`, e.g. `cohorts_relayout.rs:1082`), `system.mutations` (`:1089`, `:1098`), `system.parts` (`:1150`, `candles_1m_relayout.rs:1179`, `:1311` `sum(bytes_on_disk)`), `system.columns` (`:1168`), `system.disks`, and DATA reads: the digest `digest_sql(table, filter, hash, final_)` = `SELECT toUInt64(count()) AS rows, sum({hash}) AS digest FROM pulse.{table}{ FINAL} WHERE {filter}` (`cohorts_relayout.rs:730-735`, same text in `holder_snapshots_relayout.rs:844`, `mint_price_summary_relayout.rs:628`, `trades_unpriced_relayout.rs:637`, `wallet_links_relayout.rs:561`), per-day digests `SELECT toUInt32(toYYYYMMDD(ts)) AS day, toUInt64(count()) AS rows, sum({hash}) AS digest FROM pulse.{table} WHERE {filter} GROUP BY day ORDER BY day` (`candles_1m_relayout.rs:642`), per-partition digests (`trades_unpriced_relayout.rs:627`), staging counts (`candles_1m_relayout.rs:1458`, `:1700`, `trades_unpriced_relayout.rs:1298`) and the copy statements `INSERT INTO pulse.{STAGING} SELECT * FROM pulse.{LIVE} WHERE {filter}` / `INSERT INTO pulse.{LIVE} SELECT * FROM pulse.{STAGING} FINAL WHERE {filter}` (`cohorts_relayout.rs:1346,1502`, `holder_snapshots_relayout.rs:1490,1646`, `mint_price_summary_relayout.rs:1238,1394`, `wallet_links_relayout.rs:1153,1308`, `candles_1m_relayout.rs:631`, `trades_unpriced_relayout.rs:608,616`). They run inside the leader's `ensure_schema` Execute pass, once per (armed) boot, not in steady state. Evidence the layouts target specific read shapes: `cohorts_relayout.rs:8-18` (one-mint cohort read: 87,235 calls, 1.03 TiB/day, 23.6 k rows / 12.9 MB per one-row answer, prod 2026-10-25).
Left BRIEF.

### cold_compact
Lane: writer (`admin.shape(shape::COLD_COMPACT, Lane::Writer)` `persistence/clickhouse.rs:11048`). Internal maintenance: `cold_compact_and_materialize` (`:11047`) behind `CH_COLD_COMPACT` (off unless set, `:10644-10646`), re-run every `COLD_COMPACT_PERIOD` = 6 h (`:10783`), paced 2 s per statement (`:10767`), table list creates / graduations / trades (`:10727`), run byte budget 2 GiB (`:10803`), parts ceiling 5,000 (`:10763`). Reads (all `system.parts`, `pulse`):
```
SELECT partition_id, count() AS parts, \
         countIf(rows < {COLD_COMPACT_TINY_PART_ROWS}) AS tiny_parts, \
         sum(bytes_on_disk) AS bytes \
         FROM system.parts \
         WHERE database = 'pulse' AND table = '{table}' AND active \
         GROUP BY partition_id{having} ORDER BY partition_id
```
(`cold_compact_partitions_sql` `:10827-10850`; `{having}` = ` HAVING countIf(disk_name = 'default') = 0` for trades), `cold_partition_stats_sql` `:10864-10873` (same SELECT plus `AND partition_id = '{partition_id}' GROUP BY partition_id`), and `SELECT count() AS parts FROM system.parts WHERE database = 'pulse' AND table = '{table}' AND active AND length(move_ttl_info.expression) = 0` (`cold_unmaterialized_parts_sql` `:10883-10890`). Writes: `OPTIMIZE TABLE pulse.{table} PARTITION ID '{partition_id}' FINAL SETTINGS optimize_throw_if_noop = 1` (`:10897-10901`) and `MATERIALIZE TTL`. Brief.

### cold_export
Lane: background (`trade_backfill::read_client().map(|c| c.shape(shape::COLD_EXPORT, Lane::Background))` `cold_export.rs:478-479`). Internal job (S3 Parquet export of old `pulse.trades` / `pulse.transfers` daily partitions, module doc `:1-40`); inert unless `S3_EXPORT_BUCKET_URL` + `S3_EXPORT_ACCESS_KEY_ID` + `S3_EXPORT_SECRET_ACCESS_KEY` are set (`:471-477`), off under `CH_READ_ONLY`. Not in top_shapes_7d.tsv rows (INFERRED: not configured, or tiny). `{mem_guard}` = `ch_mem_guard()`. Statements:
* candidate days `candidate_days_sql(table)` `:293-298`, call `:561`: `SELECT DISTINCT toString(toDate(block_time)) AS d FROM pulse.{table} WHERE block_time < now() - INTERVAL ? DAY ORDER BY d ASC {mem_guard}` (full distinct-day scan over old data per tick).
* ledger `ledger_days_sql()` `:304-310`, call `:550`: `SELECT DISTINCT toString(partition_day) FROM pulse.exports WHERE table_name = ? {mem_guard}`.
* local count `local_count_sql(table)` `:314-317`, call `:575`: `SELECT count() FROM pulse.{table} WHERE toDate(block_time) = ? {mem_guard}`.
* export (read+write) `export_sql` `:326-333`, call `:610`: `INSERT INTO FUNCTION s3('{object_url}', '{key}', '{secret}', 'Parquet') SELECT * FROM pulse.{table} WHERE toDate(block_time) = ? {mem_guard}, s3_truncate_on_insert = 1` (reads a whole day, no FINAL).
* verify `verify_count_sql` `:337-339`, call `:620`: `SELECT count() FROM s3('{object_url}', '{key}', '{secret}', 'Parquet') {mem_guard}`.
* ledger insert `ledger_insert_sql()` `:345-348`: `INSERT INTO pulse.exports (table_name, partition_day, rows, s3_path, exported_at) VALUES (?, ?, ?, ?, now64(3))`.
READ-BEFORE-WRITE: local count and S3 count decide whether the ledger row is written.

### ops_burn_ledger
Lane: ops (`read_client().map(|c| c.shape(shape::OPS_BURN_LEDGER, Lane::Ops))` `ch_burn_ledger.rs:271-272`). Internal leader-only job rolling `system.query_log` into `ops.query_burn_hourly` (and a pressure ledger from Prometheus), `start` `:259`; off under `CH_READ_ONLY`; flag `ENV_FLAG`. Reads `system.query_log` hourly via `rollup_insert_sql` and its own ledger tables. Brief; statements (`ch_burn_ledger/plan.rs`): `present_hours_sql` `:142-151` (`SELECT toUnixTimestamp(hour) AS h, toUInt8(count() != uniqExact({key})) AS doubled FROM {table} WHERE hour >= {} AND hour <= {} GROUP BY hour ORDER BY hour {guard}`), `hour_rows_sql` `:201-207`, `rollup_insert_sql` `:306-333` (`INSERT INTO {QUERY_BURN_TABLE} ({columns}) SELECT {exprs} FROM system.query_log WHERE event_date >= toDate(toDateTime({hour})) AND event_date <= toDate(toDateTime({last})) AND event_time >= toDateTime({hour}) AND event_time < toDateTime({end}) AND type IN ('QueryFinish', 'ExceptionBeforeStart', 'ExceptionWhileProcessing') AND is_initial_query AND (SELECT count() FROM {QUERY_BURN_TABLE} WHERE hour = {}) = 0 GROUP BY {QUERY_BURN_KEY} {guard}`, READ-BEFORE-WRITE inside one statement), `top_hashes_sql` `:338`, `hash_history_sql` `:353`, `covered_hours_sql` `:374`, `window_totals_sql` `:385`. Call sites `ch_burn_ledger.rs:533, 550, 602, 615, 754, 764, 773, 806`. The ClickHouse reads touch no `pulse` table.

### kol_frontier
Registered `KOL_FRONTIER = "kol_frontier"` (`ch_shapes.rs:269-270`, doc "KOL leaderboard ingest frontier"). NO call site anywhere: `git grep` for `shape::KOL_FRONTIER` and for the string `kol_frontier` finds only the registry line. The indexer does not use it: `kol_reconciler.rs`, `kol_day_late.rs`, `kol_identity.rs` contain no `.query(`, `.shape(` or `FROM pulse` (grep). The live KOL frontier reads are in st-api under the DIFFERENT id `api_kol_frontier` (`API_KOL_FRONTIER`, `ch_shapes.rs:561`), Background lane, via `query_raw`: `st-api/src/providers/kol_leaderboard.rs:1149` (`build_ingest_frontier_parts_sql()` `:346-354`: `SELECT toUnixTimestamp(max(max_time)) FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active AND max_time > now() - INTERVAL 3 DAY {guard} FORMAT TabSeparated`), `:1168` (fallback `build_ingest_frontier_scan_sql()` `:372-381`: `SELECT toUnixTimestamp(max(block_time)) FROM pulse.trades WHERE slot >= (SELECT max(slot) FROM pulse.trades WHERE block_time > now() - INTERVAL 3 DAY) - {INGEST_FRONTIER_BAND_SLOTS} AND block_time > now() - INTERVAL 3 DAY {guard} FORMAT TabSeparated`) and `:1514` (`build_clock_sql()` `:567-569`: `SELECT toUnixTimestamp64Milli(now64(3)) FORMAT TabSeparated`). Those belong to the st-api slice.

### unattributed
Registry id `unattributed` (`ch_shapes.rs:179`): the client-level default that `ch_shape.rs:290-314` documents (`default_comment(lane)` = `shape=unattributed lane=<lane>`). Verified that a query-level `.shape()` overrides it (`ch_shape.rs:362-397`, test: client default `UNATTRIBUTED`, query `TAPE_PAGE` produces `log_comment=shape=tape_page lane=interactive`). Method for this list: (1) every non-test `.query(` site in `crates/` (142 files) was scanned for a `.shape(` / `guarded_query` in the next 9 lines; (2) every `Client::default()` construction was checked for a `.shape(` within 12 lines. Result for `st-indexer`: every ClickHouse client is shaped at construction, except `terminal/trader_book.rs:1072` (`run_seed`), whose only read (`trader_rollup::read_seed`) stamps its own `TRADER_BOOK_SEED` shape (`trader_rollup.rs:485`). `trade_backfill::read_client()` carries `UNATTRIBUTED` Background as its default (comment `gap_queue.rs:3369-3377`); statements run on it that carry no own `.shape` stay `unattributed` (candidate users from the scan, not individually proven: `slot_ledger.rs:2743-4080`, `redrive.rs:383-1092`, `consistency_jobs.rs:1594-2854`, `gap_queue.rs:1308-2301`, `recount.rs:855-1057`, `shed_redrive.rs:1144-1636`, `history_integrity.rs:576-653`, `ch_scoreboard.rs:585-613`, `terminal/pools.rs:1953-3084`, `terminal/traders.rs:1491-1784`, `live_frontier.rs:192,261`, `holder_walk/lanes.rs:514`, `registry/exact_counters.rs:1232`; each uses a client built elsewhere, so whether it is shaped depends on that client. NOT determined).
Statements with NO shape at all (no query-level shape, client has no shape):
* `st-wallet-tracking/src/sink.rs:385` `SELECT max(rev) FROM wt.shed` on a bare `ClickHouseSink` client. In the indexer the sink is built on the `WT_LANE` client (`wt_lane.rs:937`), so there it is attributed; any other constructor of `ClickHouseSink` would not be (`ClickHouseSink::new` call sites: only `wt_lane.rs:937`).
* `st-wallet-tracker/src/service/legacy_copy.rs:466` source client and `:505` destination client (one-shot legacy copy tool): `SELECT ... FROM wt.fills` (`:214`), `FROM wt.wallet_coverage WHERE chain = {chain:String}` (`:228`), `FROM wallet_tracker.legacy_fills` (`:241`, `:256`, `:268`), `system.parts` (`:196`). No `.shape` and no log_comment seen in the file. Operator tool.
* `st-wallet-tracker/src/service/store/ch.rs` (61 query sites through `self.query(client, &NamedQuery)`, `ch.rs:991-997`): attributed by a different vocabulary, `log_comment = ch_queries::log_comment(named.name)` (a `wt:<name>` comment per the test helper `:2523-2600`), NOT `shape=<id>`. In `system.query_log` the ops shape rollup (`extract(log_comment, 'shape=(\w+)')`) therefore does not match them; they surface as raw numeric hashes in `top_shapes_7d.tsv` under lane `wallet_tracker` (e.g. 29,784 calls/day on `wallet_tracker.raw_tx` 8,203 GB/day; `wallet_tracker.wallet_card` 882,196 calls/day 5,546 GB/day). Tables: `wallet_tracker.*` (not `pulse` / `wt`). Sites: tombstone/fold/page reads `ch.rs:822-961`, `:1010`, wallet rows `:1303-1308`, `:1355`, activity `:1872-1897`, feed `:1952-1984`, gaps `:2009-2038`, watermarks `:2058`, epochs `:2089-2151`, quarantine `:2178`, sol_usd minutes `:2199` (`SOL_USD_MINUTE_RANGE`), cards `:2302-2432`, checkpoints `:2456-2481`, schema/fence reads `:1068`, `:1186-1278`.
* Other crates (not pulse/wt, listed for completeness): `st-labd/src/lab/client.rs`, `st-replay/src/reader.rs`, `st-chlog/src/sender.rs:215`, `st-botd/src/copy_repair.rs:236`, `st-ws-server/src/resync.rs:286`, `st-api/src/share_watcher.rs:125,157`, `st-api/src/pnl_studio_blob.rs:74`, `st-api/src/routes/wallet_tracker_proxy.rs:335`.
Raw `reqwest` paths in st-api carry `log_comment` as a URL parameter (`ch_shape` module doc) and are owned by the st-api slices.


## Part D: Candle pipeline: backfill, repair, trust (S4)


Commit 7541a10fc9. All line numbers are lines in that commit's file. `.shape(...)` lines are cited as the call site; the `.query(...)` is the line before (or a few lines before).

Files: `crates/st-indexer/src/` candle_backfill.rs, candle_repair.rs, candle_trust.rs, candle_parity.rs, candle_pool.rs, candle_quote_backfill.rs, candle_fold.rs, candle_day_high.rs, candle_last_close.rs, ath_daily_high.rs, ath_high_fold.rs. Shared builders in `terminal/mod.rs`, `trade_backfill.rs`, `candles_1m_layout.rs`, `global_fees_fold.rs`.

Registry: all six shape ids are declared in `st-common/src/ch_shapes.rs` and all have call sites. Counts of `.shape(shape::X` sites outside tests: CANDLE_BACKFILL 48 (candle_backfill 17, candle_pool 20, candle_quote_backfill 11), CANDLE_REPAIR 39 (candle_repair 36, candle_parity 3), CANDLE_TRUST 21 in candle_trust.rs (the registry-wide count of 22 includes one test use, ch_wal/tests.rs:860), CANDLE_DAY_HIGH_FILL 1 (candle_day_high.rs:171, in the `Fold` const, executed by candle_fold.rs), CANDLE_LAST_CLOSE 3 (candle_last_close.rs:161 const, :392, :402) plus the same `Fold` use in candle_fold.rs, ATH_HIGH_FOLD 11 (ath_daily_high 3, ath_high_fold 8).

Out of slice, seen in these files: `candles_1m_relayout.rs` uses `shape::SCHEMA_BOOT` (lines 857, 1072, 1090, 1128, 1183, 1193, 1209), not this slice. `ath_daily_high.rs:201,210` (column and view probe) use `shape::SCHEMA_GATE`. The builders in `ath_daily_high.rs` (priced_rows_sql, high_agg_sql, cell_high_sql, cells_high_sql, range_*_sql, seed_high_sql, dq_branch_sql) are read by other shapes (ATH seed, data-quality lane); they are quoted here only where ATH_HIGH_FOLD uses them.

### Common text used by every statement below


`{guard}` is `crate::trade_backfill::mem_guard_with_deadline_bg(N)` (trade_backfill.rs:1695) or `ch_mem_guard()` (trade_backfill.rs:1394, deadline default 60 s). Both render a `SETTINGS` clause from `guard_settings_lane(bytes, max_secs, ChLane::Background)` (trade_backfill.rs:1737, rendered by `render_settings_clause` 1773):

```
SETTINGS max_threads = 1, max_bytes_before_external_group_by = <bytes/3>, max_bytes_before_external_sort = <bytes/3>, max_memory_usage = <bytes>, priority = 10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1, cancel_http_readonly_queries_on_client_close = 1, max_execution_time = <N>
```

`bytes` = `CH_QUERY_MEM_BYTES`, default 2,000,000,000 (trade_backfill.rs:1421, clamp 200 MB to 16 GB at 1402-1411). `max_threads = 1` for background (trade_backfill.rs:1594-1603). Lanes can be turned off with `CH_QUERY_LANES=0` (1556). `rebuild_marker(day)` = a SQL comment `/* candle_rebuild:{day} */` appended to rebuild statements so other writers can see them in system.processes (candle_backfill.rs ~995-1000).

### The candle fold body (shared by backfill, repair, pool, quote, usd)

`terminal/mod.rs:1291 candle_fold_select_sql(bucket, ord, source)` -> `candle_fold_select_sql_with(.., by_pool=false)` (1297). Verbatim template:

```
SELECT {identity}, {ts} AS ts, \
 {open} AS open, \
 {high} AS high, \
 {low} AS low, \
 {close} AS close, \
 sum(vol_sol) AS vol_sol, \
 sum(vol_token) AS vol_token, \
 count() AS trades, \
 countIf(is_buy) AS buys, \
 countIf(NOT is_buy) AS sells{split} \
 FROM ( SELECT {identity}, block_time, ({ord}) AS ord, \
 {close_price} AS price_sol, \
 {open_price} AS open_price, \
 {dust} AS is_dust, \
 {eligible} AS ohlc_eligible, \
 sol_amount_lamports / 1e9 AS vol_sol, \
 {token_ui} AS vol_token, \
 side = 'buy' AS is_buy{split_row} \
 FROM {source} ) \
 WHERE isFinite(price_sol) AND price_sol > 0{pool_filter} \
 GROUP BY {identity}, ts
```

`{identity}` = `mint` (mint family) or `mint, pool` (pool family). `{ts}` = `toStartOfSecond(block_time)` or `toStartOfInterval(block_time, INTERVAL 1 MINUTE)` (terminal/mod.rs:1157-1163). Fragments:

- `{open}` = `CAST(argMinIfState(open_price, ord, ohlc_eligible) AS AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)))` (mod.rs:819)
- `{close}` = `CAST(argMaxIfState(price_sol, ord, ohlc_eligible) AS AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)))` (821)
- `{high}` = `max(if(ohlc_eligible, greatest(open_price, price_sol), 0.))`; `{low}` = `min(if(ohlc_eligible, least(open_price, price_sol), inf))` (826-829)
- `{split}` (mint family only) = `, sum(off_sol) AS vol_sol_off, sum(off_token) AS vol_token_off, countIf(NOT ohlc_eligible) AS trades_off, countIf(is_buy AND NOT ohlc_eligible) AS buys_off, countIf(NOT is_buy AND NOT ohlc_eligible) AS sells_off, count() AS split_trades`; `{split_row}` = `, if(ohlc_eligible, 0., vol_sol) AS off_sol, if(ohlc_eligible, 0., vol_token) AS off_token` (982-993)
- `{token_ui}` = `token_amount_raw / pow(10, if(token_decimals = 0 AND token_decimals_known = 0, if(venue IN ('boop', 'daos_fun', 'printr', 'moonit', 'heaven'), 9, 6), token_decimals))` (67, 29-33)
- `{close_price}` = `candle_price_sql()` = `CANDLE_CLOSE_PRICE_SQL` (888, 730): `multiIf(post_price_sol > 0, post_price_sol, <pumpswap_post_cond>, <pumpswap_post_price>, <trade_price_sol>)` (macro 323-334; sub-macros 297-320)
- `{open_price}` = `CANDLE_OPEN_PRICE_SQL` (726): `multiIf(pre_price_sol > 0, pre_price_sol, <curve_pre_cond>, <curve_pre_price>, post_price_sol > 0, post_price_sol, <trade_price_sol>)` (macro 342-354; 278-296)
- `{dust}` = `CANDLE_DUST_COND_SQL` (722, macro 190): `(ix_name IN ('pumpswap_buy', 'pumpswap_sell', 'cpmm_buy', 'cpmm_sell', 'damm_v2_buy', 'damm_v2_sell') AND if(side = 'buy', <q> < sol_amount_lamports + 100000000, <q> + sol_amount_lamports < 100000000))` with `<q>` = `if(virtual_token_reserves = 0, real_sol_reserves + virtual_sol_reserves, real_sol_reserves)` (184-188)
- `{eligible}` = `CANDLE_ELIGIBLE_SQL` (738, macro 389) = `NOT is_dust AND ohlc_side_pool = 0 AND <candle_pool_price_guard> AND ohlc_main != 0`; pool family uses `CANDLE_ELIGIBLE_POOL_SQL` (792) = `NOT is_dust AND <candle_pool_price_guard>`. The pool price guard (macro 452) = `NOT (<exec_price> > 0 AND NOT (<exec_price> >= least(open_price, price_sol) * 0.9990234375 AND <exec_price> <= greatest(open_price, price_sol) * 1.0009765625) AND (greatest(open_price, price_sol) > <exec_price> * 10 OR least(open_price, price_sol) * 10 < <exec_price>)) AND NOT (greatest(open_price, price_sol) * (token_amount_raw / pow(10, <eff decimals>)) > 1000000000) AND isFinite(open_price) AND open_price > 0`. `<exec_price>` (174-181) = `if(ix_name IN ('pumpswap_buy', 'pumpswap_sell', 'cpmm_buy', 'cpmm_sell', 'damm_v2_buy', 'damm_v2_sell', 'dbc_buy', 'dbc_sell') AND (token_decimals > 0 OR token_decimals_known = 1) AND token_amount_raw > 0 AND sol_amount_lamports > 0, (sol_amount_lamports / 1e9) / (token_amount_raw / pow(10, token_decimals)), 0.0)`.
- `<trade_price_sol>` (156) = `if(virtual_token_reserves > 0, virtual_sol_reserves / (virtual_token_reserves * <divisor>), if(real_token_reserves > 0, (real_sol_reserves + virtual_sol_reserves) / real_token_reserves * pow(10, <eff decimals>) / 1e9, 0.0))`, `<divisor>` = `if(venue IN ('boop', 'moonit', 'heaven'), 1.0, 1000.0)` (35).
- `{ord}`: read off the deployed `pulse.candles_1s_mv` DDL by `fetch_candles_1s_deployed_ord` (candle_backfill.rs:3113); renders `if(block_time >= toDateTime64('{cut}', 3, 'UTC'), {packed}, slot), event_index` or `slot, event_index` (candle_backfill.rs:335-352). `{packed}` = `slot * 1073741824 + if(slot >= {from_slot} AND tx_index < 1073741824, tx_index, bitAnd(cityHash64(signature), 1073741823))` (terminal/mod.rs:140-151) or the older `slot * 1073741824 + bitAnd(cityHash64(signature), 1073741823)` (115).

The input column lists (terminal/mod.rs:1172-1200):
- `CANDLE_FOLD_INPUT_COLUMNS` = `block_time, slot, signature, event_index, mint, side, ix_name, sol_amount_lamports, token_amount_raw, token_decimals, token_decimals_known, is_mayhem, virtual_sol_reserves, virtual_token_reserves, real_sol_reserves, real_token_reserves, venue, pre_price_sol, post_price_sol, ohlc_side_pool, tx_index, ohlc_main`
- `CANDLE_HISTORY_INPUT_COLUMNS` = same plus `, pool`
- `CANDLE_FOLD_INPUT_COLUMNS_BUT_MAIN` = the fold list without `ohlc_main`

### The history source (rebuilds only: backfill day insert, repair snapshot, pool rebuild, parity)

`candle_history_source_sql(rows)` (terminal/mod.rs:1258) verbatim:

```
(SELECT {CANDLE_FOLD_INPUT_COLUMNS_BUT_MAIN}, {main} AS ohlc_main FROM (SELECT {CANDLE_FOLD_INPUT_COLUMNS_BUT_MAIN}, pool, ohlc_main AS ohlc_main_stored FROM {rows}))
```

`{main}` = `candle_main_history_expr("ohlc_main_stored", rows)` (1245):

```
if(ohlc_main_stored != 2, ohlc_main_stored, if((mint, toStartOfHour(block_time), pool) IN ({losers}), 0, 2))
```

`{losers}` = `candle_main_pool_losers_sql(rows)` (1209), which READS `{rows}` A SECOND TIME:

```
SELECT mint, hr, arrayJoin(arrayFilter(p -> p != main, pools)) AS pool FROM ( SELECT mint, hr, groupArray(pool) AS pools, argMax(pool, (known, v, pool)) AS main FROM ( SELECT mint, toStartOfHour(block_time) AS hr, pool, countIf(ohlc_main = 1) > 0 AS known, sumIf(sol_amount_lamports, ohlc_side_pool = 0 AND ohlc_main != 0 AND NOT ({dust})) AS v FROM {rows} WHERE pool != '' GROUP BY mint, hr, pool HAVING v > 0 OR known ) GROUP BY mint, hr HAVING length(pools) > 1 )
```

So every rebuild reads its day source twice (rows + hour contest), application-visible as one statement.

---


### candle_backfill (shape id `candle_backfill`; lanes background and writer)

Production (top_shapes_7d.tsv): `pulse.trades` background, 45 calls/day, 173.7 GB/day, 22.4M rows/call, 1 result row/call, p95 max 46.6 s, avg 9.6 s (the day insert). Shape also covers candle_pool (20 sites) and candle_quote_backfill (11 sites), which have no row of their own in the TSV (they are small or absent).

Feature: internal 1m rung backfill and adoption. Not user-facing. It rebuilds whole UTC days of `pulse.candles_1m` from `pulse.trades` so old-token charts are not empty (candle_backfill.rs:1-60). Trigger: boot step in `st-indexerd.rs:29482` `start_candle_1m_backfill` (leader only, candle_backfill.rs:2393 region). A spawned walk loop re-plans every `REWALK_EVERY` = 6 h (candle_backfill.rs:2508) and backs off up to 1 h on failure (LEASE_RETRY_MAX 2519). Each walk: run lease (`run`, 2616), prepare (`prepare_walk`, 2700), then one `seed_leased_day` per planned day, newest first, under per-day Redis leases (heartbeat 60 s, 1729). A day is planned again (drop and re-insert whole day) when its ledger row is `started`, an older SEED_VERSION (3), adopted from the live cascade, or when the day's `pulse.trades` watermark moved since it was marked done (`PlanReason::SourceMoved`, classify_day 715-731; reseed default ON, 173-181). INFERRED: the 45 calls/day on trades are mostly SourceMoved/Adopted day rebuilds, i.e. any late insert into an old trades partition triggers a full-day rebuild of that day.

#### candle_backfill.1 day insert (the heavy statement)
- Source: `day_insert_sql(day, mem_bytes)` candle_backfill.rs:522-545; settings `day_insert_settings` 556-571; call site 2137-2138 (`ch.query(&day_insert_sql(day, mem_bytes)).shape(CANDLE_BACKFILL, Writer).execute()` inside `under_lease`, within `seed_leased_day`). Deadline `DAY_INSERT_MAX_SECS` = 1800 (269), `INSERT_BLOCK_BYTES` = 10,485,760 (252).
- SQL verbatim (placeholders kept):

```
INSERT INTO pulse.candles_1m_backfill_null ({cols}) SELECT {cols} FROM {source} {settings}
```
where `cols` = `CANDLE_FOLD_INPUT_COLUMNS`, `source` = `candle_history_source_sql(rows)` (see above), and
```
rows = (SELECT {CANDLE_HISTORY_INPUT_COLUMNS} FROM pulse.trades FINAL WHERE ohlc_side_pool = 0 AND is_wash_dust = 0 AND toYYYYMMDD(block_time) = {day})
settings = SETTINGS max_threads = 1, max_bytes_before_external_group_by = .., max_bytes_before_external_sort = .., max_memory_usage = <mem_bytes>, priority = 10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1, cancel_http_readonly_queries_on_client_close = 1, max_execution_time = 1800, max_insert_threads = 1, min_insert_block_size_rows = 0, min_insert_block_size_bytes = 10485760, do_not_merge_across_partitions_select_final = 1
```
- What it writes: `pulse.candles_1m_backfill_null` is a Null table `AS pulse.trades ENGINE = Null`; the staging MV `pulse.candles_1m_backfill_mv TO pulse.candles_1m` (DDL at 416-437) folds each block with `candle_fold_select_sql(Minute, ord, "pulse.candles_1m_backfill_null")`. So the result of this SELECT lands in `pulse.candles_1m` (all columns of the fold body incl. split volumes).
- Reads: `pulse.trades` (twice, one partition: `toYYYYMMDD(block_time) = {day}`), columns = CANDLE_HISTORY_INPUT_COLUMNS (23 columns). Predicates: equality on day partition expression, `ohlc_side_pool = 0`, `is_wash_dust = 0`. FINAL (ReplacingMergeTree dedup; the comment at 470-505 argues FINAL over LIMIT 1 BY: 107 parts/28 M rows/9.8 s/90.8 MiB at max_threads=1). GROUP BY only in the hour contest (mint, hr, pool); the main fold groups by (mint, ts minute) in the MV. No ORDER BY, no LIMIT.
- Result shape: no result rows to the client (1 row ack). 20-30 M physical rows per day read twice.
- Frequency: once per rebuilt day, serial (one at a time), per walk (6 h). No cache; the lease and `trade_writes_in_flight_sql` settle loop sit in front (below).

#### candle_backfill.2 partition drop / day delete (write, no SELECT)
- `day_clear_sql` 600-614; call 2117-2118 (Writer). Day layout: `ALTER TABLE pulse.candles_1m DROP PARTITION {day}`. Month layout: `DELETE FROM pulse.candles_1m WHERE ts >= toDateTime({start}) AND ts < toDateTime({end}) SETTINGS lightweight_deletes_sync = 2, max_execution_time = 1800 {rebuild_marker}`.

#### candle_backfill.3 trade-write probe (settle loop)
- `trade_writes_in_flight_sql` 1135-1146, call 1148-1149 (Background). Verbatim:
```
SELECT toUInt64(count()) FROM system.processes WHERE query_kind = 'Insert' AND (match(lower(query), '^[[:space:]]*insert[[:space:]]+into[[:space:]]+`{0,1}pulse`{0,1}[.]`{0,1}trades`{0,1}[[:space:](]') OR (current_database = 'pulse' AND match(lower(query), '^[[:space:]]*insert[[:space:]]+into[[:space:]]+`{0,1}trades`{0,1}[[:space:](]'))) {guard}
```
- Table: `system.processes`. Called from `settled_source_watermark` (1177): up to 150 polls at 200 ms (SETTLE_POLLS/SETTLE_POLL 1170-1171), each poll = one source_watermark (4.1) + one of this. Also called by candle_trust verify_pass (candle_trust.rs ~1990).

#### candle_backfill.4 source watermark
- `source_watermark_sql` 1090-1097, call 1100-1101 (Background):
```
SELECT toInt64(max(max_block_number)) FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '{day}' {guard}
```
- Read before the day insert (`before`) and after (`after`), read-before-write: `source_moved(before, after)` decides `SeedOutcome::Raced` vs writing the ledger `done` row (2176).

#### candle_backfill.5 foreign day-writes probe
- `day_writes_in_flight_sql(day)` 1016-1035, call 1051-1052 (Background). Verbatim:
```
SELECT toUInt64(count()) FROM system.processes WHERE startsWith(query, 'INSERT INTO pulse.candles_1m_backfill_null') OR startsWith(query, 'DELETE FROM pulse.candles_1m WHERE ts >= '){repair} {guard}
```
`{repair}` for a day = ` OR position(query, concat('/* candle_rebuild', ':{day} */')) > 0 OR position(query, concat('/* candle_rebuild', '_month:{month} */')) > 0`. Used at walk start (`wait_for_foreign_inserts`, 1075, polls every 30 s up to DAY_INSERT_MAX_SECS+60) and by candle_repair, candle_pool, candle_quote_backfill, candle_parity before rebuilding or judging a day.

#### candle_backfill.6 rung rows probe (post-insert verify)
- `day_rows_sql_for(layout, day)` 620-650, call 2195-2196 (Background). Day layout: `SELECT sum(rows) FROM system.parts WHERE database = 'pulse' AND table = 'candles_1m' AND active AND partition_id = '{day}' {guard}`. Month layout: `SELECT toUInt64(count()) FROM pulse.candles_1m WHERE ts >= toDateTime({start}) AND ts < toDateTime({end}) {guard}` (ts-range scan of one day inside a month partition). Read-before-write: its result is the `rows` written into the ledger `done` row and, for a Gap day, `rung_rows(...) > 0` returns `NoLongerGap` before any insert (2085).

#### candle_backfill.7 ledger version read
- `ledger_version_sql` 2260-2266, call 2336-2337 (Writer):
```
SELECT toUInt32(now()), toUInt32(max(done_at)) FROM pulse.candles_1m_backfill_ledger WHERE day = {day} {guard}
```
Read-before-write: sets the ReplacingMergeTree version of the next ledger row (`next_ledger_version` 2282). Ledger insert (write only, 2349-2350): `INSERT INTO pulse.candles_1m_backfill_ledger (day, state, rows, done_at, seed_version, source_watermark) SELECT {day}, '{state}', {rows}, toDateTime({version}), {seed_version}, {source_watermark}`.

#### candle_backfill.8 walk preparation probes (per walk, background)
- trades partitions + watermarks, `trades_partitions_sql` 906-914, call 2756-2757: `SELECT partition_id, toInt64(max(max_block_number)) FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active GROUP BY partition_id {guard}`
- rung days: `rung_days_sql_for(layout)` 933-945, call 2773-2774. Day layout `SELECT DISTINCT partition_id FROM system.parts WHERE database = 'pulse' AND table = 'candles_1m' AND active {guard}`; month layout `SELECT DISTINCT toString(toYYYYMMDD(ts)) FROM pulse.candles_1m {guard}` (a full ts-column scan of candles_1m, once per walk).
- layout: `LAYOUT_SQL` (candles_1m_layout.rs:44) `SELECT engine_full FROM system.tables WHERE database = 'pulse' AND name = 'candles_1m'`, call through `read_layout(ch, shape::CANDLE_BACKFILL)` at candle_backfill.rs:2771 (shape applied at candles_1m_layout.rs:79; same helper is also used by candle_repair 2540 and candle_trust 1878 with their own shape).
- deployed ord: `mv_ddl_sql` 3092-3098, call 3115-3116: `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'candles_1s_mv' {guard}`. Also called from candle_repair, candle_pool, candle_quote_backfill.
- rung TTL: `rung_engine_sql` 3101-3107, call 3145-3146: `SELECT engine_full FROM system.tables WHERE database = 'pulse' AND name = 'candles_1m' {guard}`
- ledger: `ledger_sql` 947-953, call 3192-3193: `SELECT day, state, seed_version, source_watermark FROM pulse.candles_1m_backfill_ledger FINAL {guard}`
- Staging DDL (Writer, 2727-2728) and drop DDL (Writer, 2847-2848): DROP/CREATE of `pulse.candles_1m_backfill_null`, `_mv`, and `CREATE TABLE IF NOT EXISTS pulse.candles_1m_backfill_ledger`. Not SELECTs.
- Read-before-write: plan = f(partitions, watermarks, rung_days, ledger, today) decides which days are dropped and re-inserted (`plan_days`, `classify_day` 715). The `drops_first()` rule at 668 means every plan reason except Gap drops the day first.

After a rebuilt day, `crate::candle_last_close::refold_day_or_warn` (2182) runs the refold of `candles_1m_last_close` (see candle_last_close).

### candle_backfill in candle_pool.rs (20 sites; pool candles, migration 0163)

Family: SOL pool ladder `pulse.pool_candles_1s`, `pool_candles_1m`, ledger `pulse.pool_candles_days`. Feature: pool-scoped chart (`pool=<address>` charts) and its rebuild/verify. Two kinds of statement.

#### candle_pool.1 coverage check on the READ path (user-facing, per request)
- `covered()` (candle_pool.rs ~795-850), called by `fetch_pool_candles_shaped` (terminal/candles.rs:4190-4192) when `selected.scope == PoolScope::Address && candle_pool::reads_enabled()` (env `TERMINAL_POOL_CANDLE_MV`). Trigger: the terminal candles HTTP route in st-indexer for a pool-selected chart (the pool chart for one token pair). Lane label background even though a user waits. Gate in front: semaphore `coverage_slots()` (772) with `try_acquire` shed and a 10 s timeout (`bounded_coverage` 925-935); on error or shed it returns false and the raw trades arm serves (candle_pool.rs:836-845). No cache (unlike the quote family's 60 s cache). Each admitted call runs these statements in order:
  1. line 795 (shape at 798): `SELECT toUInt64(count()) FROM system.tables WHERE database = 'pulse' AND name IN ('pool_candles_1s', 'pool_candles_1m', 'pool_candles_1s_mv', 'pool_candles_1m_mv') SETTINGS max_execution_time = 10`
  2. `read_owned_from` (257-285): pin read `read_candle_pool_live_from` (persistence/clickhouse.rs, not in this slice: a `pulse.ingest_pins` read), then 260-264 `POOL_VIEW_BOUNDARIES_SQL` (verbatim, line 253): `SELECT name, toInt64(toUnixTimestamp(metadata_modification_time)) FROM system.tables WHERE database = 'pulse' AND name IN ('pool_candles_1s_mv', 'pool_candles_1m_mv') AND (name != 'pool_candles_1s_mv' OR positionCaseInsensitive(as_select, 'ohlc_side_pool') = 0) SETTINGS max_execution_time = 10`; and `view_created` (200-224): `view_identity_sql('pool_candles_1s_mv')` (see 5.3) then `SELECT toUInt64(min(value)) FROM pulse.ingest_pins WHERE name = ? AND chain = 'solana'` bind `created_pin_name(view, identity)` (lines 211-216).
  3. line 947 (`latest_days_sql`, 372-381): 
```
SELECT day, tupleElement(newest, 1) AS state, tupleElement(newest, 2) AS recorded_watermark FROM (SELECT day, argMax(tuple(state, source_watermark), written_at) AS newest FROM pulse.pool_candles_days WHERE version = {VERSION} GROUP BY day) {settings}
```
  (`{settings}` = `mem_guard_with_deadline_bg(10)`, VERSION = 2, line 12)
  4. line 295 `watermarks()`: `crate::candle_trust::trades_watermarks_sql()` (see candle_trust.4).
  That is up to 6 metadata statements per pool-scoped chart read. Application-side join: ledger days with `state == "done"` and `source_watermark(day, current) == recorded` form the trusted set (977-990), compared with the requested window by `QuoteCoverage::covers`.
- After coverage, the data read itself is `read_sql` (candle_pool.rs:152-160, via `read_from_sql` 120-134), executed by terminal/candles.rs admit_and_execute, NOT under this shape:
```
SELECT toInt64(toUnixTimestamp(bucket)) AS ts, argMinMerge(open) AS open, max(high) AS high, min(low) AS low, argMaxMerge(close) AS close, sum(vol_sol) AS volume_sol, sum(vol_token) AS volume_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM (SELECT toStartOfInterval(ts, {interval}) AS bucket, open, high, low, close, vol_sol, vol_token, trades, buys, sells FROM (SELECT * FROM pulse.{pool_candles_1s|pool_candles_1m} WHERE mint = ? AND ts >= fromUnixTimestamp(?) AND ts <  fromUnixTimestamp(?) AND pool = ?)) GROUP BY bucket ORDER BY bucket ASC {guard}
```
  and the raw fallback `raw_sql` (162-181): `(SELECT {CANDLE_FOLD_INPUT_COLUMNS}, pool FROM pulse.trades WHERE mint = ? AND is_wash_dust = 0 AND block_time >= fromUnixTimestamp(?) AND block_time <  fromUnixTimestamp(?) AND pool = ? LIMIT 1 BY signature, event_index)` folded with `fold_sql(Second, candle_ord_sql(), source)` and rolled up by `read_from_sql`. Those two belong to the candle chart slice; listed here because they are built in this file.

#### candle_pool.2 re-verify lane (background loop)
- `start_reverify` (2085-2155), boot step `st-indexerd.rs:29507`. Loop every `REVERIFY_INTERVAL` = 120 s (2110) calls `reverify_withdrawn_live_days` (2016-2083): `latest_days_sql()` (call 2028, same text as 1.3) every 120 s; only if days are `replayed` it runs, per day, `watermark` (= candle_trust watermarks, 1481), `marker_at` (1483-1493):
```
SELECT toInt64(toUnixTimestamp(max(written_at))) FROM pulse.pool_candles_days WHERE day = {day} AND version = {VERSION} AND state = '{REPLAYED}' AND source_watermark = {token} HAVING count() > 0
```
  `settled_fingerprint_sql` (1385-1395), call 1769 (hourly scan budget, ScanBudget, CANDLES_POOL_REVERIFY_MAX_ROWS_PER_HOUR):
```
SELECT toUInt64(count()), toInt64(toUnixTimestamp64Milli(max(ingest_time))) FROM pulse.trades FINAL WHERE toYYYYMMDD(block_time) IN ({before}, {day}, {after}) AND pool != '' AND {day_slot_bound_sql(day)} AND (toYYYYMMDD(block_time) != {day} OR toUnixTimestamp(block_time) < {upto}) {guard}
```
  plus `validation_sql_shard_upto` (below) per shard, `source_count_upto` (below), `in_flight` (candle_backfill.5), `day_partition_rows` (call 2147-2149, shape 2147 is `read_client()` map): `SELECT toUInt64(sum(rows)) FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active AND partition = '{day}' SETTINGS max_execution_time = 10`.
  Flag: only started when `reverify_enabled_from(CANDLES_POOL_REVERIFY, reads_enabled())` (2118). INFERRED: with no replayed days, steady state is one small ledger read every 2 minutes.

#### candle_pool.3 rebuild and verify of a pool day (admin-triggered)
- Route `POST /admin/candle-pool-backfill` (http_server.rs:12364, handler 11627-11671, `candle_pool::run_day`, candle_pool.rs:1020; admin token; defaults to dry run; also `invalidate_days` from the quote repair binaries graduate_quote_repair.rs:440, quote_scale_repair.rs:401, and `with_replay_withdrawal` from ch_wal.rs:2824 and persistence/clickhouse.rs:5276). Statements, all through `execute()` (call 977, Background) or typed reads:
  - `source_count_upto` (call 947-952; one per shard, default 16 shards `DEFAULT_BACKFILL_SHARDS`, 69):
```
SELECT toUInt64(count()) FROM {source_sql_shard_upto(day, shard, upto)} WHERE isFinite({price}) AND ({price}) > 0 {guard}
```
  `source_sql_shard_upto` (115-127) = `(SELECT * FROM {dedup_source_sql_filtered(day, "cityHash64(mint) % {of} = {index} AND ", true)} WHERE pool != ''{cut})`, where `cut` = ` AND toUnixTimestamp(block_time) < {cut}`. `dedup_source_sql_filtered` is candle_repair.rs:662 (quoted under candle_repair.0).
  - Rebuild INSERT per shard and rung `day_insert_sql_shard` (candle_pool.rs:~915-931): `INSERT INTO pulse.pool_candles_{1s|1m} (mint, pool, ts, open, high, low, close, vol_sol, vol_token, trades, buys, sells) {fold_sql(bucket, ord, source_sql_shard(day, shard))} {guard(1800 s)} {rebuild_marker}`; fold = `candle_fold_select_sql_with(.., by_pool=true)`.
  - Verification join `validation_sql_shard_upto` (candle_pool.rs:~1056-1105), call 977 via `PoolStore::mismatches` (1186-1190). Verbatim tail:
```
SELECT toUInt64(count()) FROM (SELECT *, toUInt8(1) AS present FROM ({expected})) AS a FULL OUTER JOIN (SELECT *, toUInt8(1) AS present FROM ({actual})) AS b ON a.mint = b.mint AND a.pool = b.pool AND a.ts = b.ts WHERE ifNull(a.present, 0) = 0 OR ifNull(b.present, 0) = 0 OR a.trades != b.trades OR a.buys != b.buys OR a.sells != b.sells OR {floats} {settings}
```
  `expected` = `finalize_sql("(" + fold_sql(bucket, ord, source_sql_shard_upto(day, shard, upto)) + ")")` and `actual` = `finalize_sql("(SELECT * FROM pulse.pool_candles_{1s|1m} WHERE {shard.filter()}toYYYYMMDD(ts) = {day}{stored_cut})")`, where `finalize_sql(source)` = `SELECT mint, pool, ts, argMinMerge(open) AS open, max(high) AS high, min(low) AS low, argMaxMerge(close) AS close, sum(vol_sol) AS vol_sol, sum(vol_token) AS vol_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM {source} GROUP BY mint, pool, ts`. One SQL FULL OUTER JOIN.
  - Drops, ledger inserts (`ledger_sql` 247-253: `INSERT INTO pulse.pool_candles_days (day, version, state, source_rows, source_watermark) VALUES ({day}, {VERSION}, '{state}', {rows}, {watermark})`), `ledger_rows` (1170-1176 call 1163-1164, `SELECT toUInt64(count()) FROM pulse.pool_candles_days WHERE day = {day} {guard(10)}`), `ledger_state` (call 350-357: `SELECT state, recorded_watermark FROM ({latest_days_sql}) WHERE day = {day}`), `invalidate_days` probe (call 699-700: `SELECT toUInt64(count()) FROM system.tables WHERE database = 'pulse' AND name = 'pool_candles_days' SETTINGS max_execution_time = 10`), `replay_schema_present` (call 544-545: `SELECT toUInt64(countIf(name = 'pool_candles_days')), toUInt64(countIf(name != 'pool_candles_days')) FROM system.tables WHERE database = 'pulse' AND name IN ('pool_candles_days', 'pool_candles_1s', 'pool_candles_1m', 'pool_candles_1s_mv', 'pool_candles_1m_mv') SETTINGS max_execution_time = 10`), `view_identity_sql` (5.3), `correction_fence` = candle_backfill.5 (call 422-423).
- Read-before-write here: ledger state, fingerprint, watermark and in-flight probes decide whether the drop/insert may run; `withdraw_repair_day_under_lease` (candle_pool.rs:~565, called from candle_repair.rs:2597) and `with_replay_withdrawal` (ch_wal.rs:2824) write the withdrawal marker BEFORE a trades UPDATE/replay.
- Table list for 1.1-3: system.tables, pulse.ingest_pins, pulse.pool_candles_days, pulse.pool_candles_1s/1m (verify side), system.parts, pulse.trades (FINAL, whole day plus neighbour days within a slot bound), system.processes.

### candle_backfill in candle_quote_backfill.rs (11 sites; migration 0136, quote and USD rungs)

Feature: `unit=quote` and `unit=usd` charts. Owner backfill of `pulse.candles_q_1s/1m` (Quote) and `pulse.candles_usd_1s/1m` (Usd). Admin route `POST /admin/candle-quote-backfill` (http_server.rs:12368; script scripts/candle-quote-backfill.sh). Reader: `candle_quote_backfill::coverage(ch, family)` called from `serve_quote_candles` (http_server.rs:2087, call 2154) and `serve_usd_candles` (2319, call 2338) on the terminal candles route.

#### candle_quote.1 coverage on the READ path (cached)
- `coverage()` 1132-1215; process-wide cache per family, `COVERAGE_TTL` = 60 s (1108, check at 1145); failures are not cached and fall back to raw. Per cache miss (at most once per 60 s per family per process) it runs, all Background:
  1. `read_owned_from` (283-310): `read_candle_q_live_from` (pins), `read_view_created_with_identity` (call 248 and 257-265): `view_identity_sql(view)` (204-210):
```
SELECT toString(cityHash64(toString(uuid))), toInt64(toUnixTimestamp(metadata_modification_time)) FROM system.tables WHERE database = 'pulse' AND name = '{view}'
```
  then `SELECT toUInt64(min(value)) FROM pulse.ingest_pins WHERE name = ? AND chain = 'solana'` (bind `created_pin_name(view, identity)`), and for Quote `read_candle_q_owned_from(ch, identity)`.
  2. `done_days_sql(family)` 565-575 (call 1160-1161):
```
SELECT day, tupleElement(newest, 2) AS recorded_watermark FROM ( SELECT day, argMax(tuple(state, source_watermark), written_at) AS newest FROM pulse.candles_q_days WHERE family = '{label}' GROUP BY day) WHERE tupleElement(newest, 1) = 'done' {guard(10)}
```
  3. `candle_trust::trades_watermarks_sql()` (call 1172-1173, see candle_trust.4).
  Application-side join: `trusted_done_days(done, current)` (610-620) keeps days whose recorded watermark equals the current trades watermark.

#### candle_quote.2 owner rebuild (admin)
- `run_day` (700-860): dry run reads `day_counts_sql` (453-485, call 535-536), `day_ledger_sql` (579-588, call 1028-1029), `day_ledger_rows_sql` (591-594, call 895-896), `candle_trust::day_watermark_sql` (call 903-904), `day_writes_in_flight_sql` (call 883-884), `fetch_candles_1s_deployed_ord`; `apply` runs drops (`ALTER TABLE {t} DROP PARTITION {day} {marker}`, `day_drop_sqls` 600-610), the rebuild INSERT, the sol_usd minute mirror INSERT (`INSERT INTO pulse.sol_usd_minute (minute, rate) VALUES ...` call 787-788; day's minutes read from Postgres via `postgres_minutes`/`read_postgres_minutes` 651-690, an application-side join into ClickHouse), and ledger writes through `execute` (call 871).
- `day_counts_sql` verbatim shape (Quote):
```
SELECT (SELECT count() FROM {day_source_sql(day)} WHERE {CANDLE_Q_LEG_FILTER_SQL}) AS source_rows, toUInt64(0) AS unpriced_rows, (SELECT count() FROM {rung1s} WHERE toYYYYMMDD(ts) = {day}) AS rows_1s, (SELECT count() FROM {rung1m} WHERE toYYYYMMDD(ts) = {day}) AS rows_1m {day_settings}
```
  Usd: `source_rows` = `(SELECT count() FROM {usd_day_source_sql(day)})`, `unpriced_rows` = `(SELECT count() FROM {usd_day_source_sql(day)} WHERE NOT ({USD_BACKFILL_RATE_SQL} > 0)[ AND NOT has([{minutes}], bt_minute)])`.
- `day_source_sql(day)` (364-369):
```
(SELECT {CANDLE_FOLD_INPUT_COLUMNS}, {CANDLE_Q_EXTRA_INPUT_COLUMNS} FROM pulse.trades FINAL WHERE ohlc_side_pool = 0 AND is_wash_dust = 0 AND toYYYYMMDD(block_time) = {day})
```
- `usd_day_source_sql(day)` (380-392), contains an SQL LEFT JOIN:
```
(SELECT {CANDLE_FOLD_INPUT_COLUMNS}, sol_usd, minute_rate, bt_minute FROM (SELECT {CANDLE_FOLD_INPUT_COLUMNS}, sol_usd, toInt64(toUnixTimestamp(toStartOfMinute(block_time))) AS bt_minute FROM pulse.trades FINAL WHERE ohlc_side_pool = 0 AND is_wash_dust = 0 AND toYYYYMMDD(block_time) = {day}) AS t LEFT JOIN (SELECT toInt64(toUnixTimestamp(minute)) AS m_minute, argMax(rate, written_at) AS minute_rate FROM pulse.sol_usd_minute WHERE toYYYYMMDD(minute) = {day} GROUP BY minute) AS m ON t.bt_minute = m.m_minute)
```
  `USD_BACKFILL_RATE_SQL` = `if(sol_usd > 0, sol_usd, minute_rate)` (375).
- `day_insert_sql(day, family, rung, ord)` (408-428): `INSERT INTO {table} ({columns}) {fold} {day_settings} {rebuild_marker}`; fold = `candle_quote_fold_select_sql` or `candle_usd_fold_select_sql` (terminal/quote_candles.rs, not quoted; same body as the SOL fold with a quote leg or USD rate).
- Tables: pulse.trades FINAL (1 day), pulse.sol_usd_minute, pulse.candles_q_days, pulse.candles_q_1s/1m, pulse.candles_usd_1s/1m, pulse.ingest_pins, system.tables, system.parts, system.processes.

### candle_repair (shape id `candle_repair`; lanes background and writer)

Production: `pulse.candles_1m` background, 26 calls/day, 160.3 GB/day, 28.5M rows/call, res_call 0, p95 211.6 s, avg 29.5 s (calls with zero result rows, so INSERT or DELETE, not a read-to-client). INFERRED: the heavy rows are `delete_sql` on candles_1m and the `publish_sql` INSERT...SELECT into candles_1m (the SOL rung publish), plus the folded counts reads; the parity shard queries return rows and would show res_call > 0, so they are less likely the 211 s p95 but cannot be separated here (they share the shape id, see candle_parity).

Feature: internal per-(mint, day) candle repair. Not user-facing. Keys come from `pulse.candle_repair_queue`, filled by (a) candle_trust verifier extra mints (`enqueue_candle_repairs_or_hold`, candle_trust.rs:2075-2095), (b) the trade-key-break ledger scan every 15 min (`consume_break_ledgers`, candle_repair.rs:4706, BREAK_SCAN_EVERY 4490), (c) candle_parity when `CANDLE_PARITY_ENQUEUE` is on (candle_parity.rs:~400), (d) other enqueuers outside this slice (not traced). Trigger: boot step `st-indexerd.rs:29494 candle_repair::start` (candle_repair.rs:5207-5300), a spawned worker loop on the leader; tick `IDLE_TICK` 60 s, `BUSY_TICK` 10 s (429-430). Flag CANDLE_REPAIR (`repair_enabled` 452), not on CH_READ_ONLY. Writes only while `may_mutate()` (4750): not read-only, candle MV reads enabled, 1m backfill not running in-process.

Queue read statements, per worker pass (~every 60 s idle), all background:

#### candle_repair.1 owner and queue probes
- `current_owner_sql` 394-397, call 2377-2378: `SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'candle_repair' {guard(30)}`. Claim (Writer, 2390-2391): `INSERT INTO pulse.candle_repair_owner (lane, owner) VALUES ('candle_repair', '{owner}')`. Read-before-write: `ownership(current, me, ..)` (415) decides Claim/Wait/Mutate.
- `queue_depth_sql` 1656-1666, call 4953-4960 (worker_pass 4949 region, line numbers 4949 shape):
```
SELECT toUInt64(count()) FROM ( SELECT argMax(state, tuple(ver, toUInt8(state = 'queued'))) AS newest_state FROM pulse.candle_repair_queue GROUP BY day, mint) WHERE newest_state = 'queued' {guard(30)}
```
- `failed_keys_sql(now_ms)` 1692-1720, call 5006:
```
SELECT toUInt64(count()) FROM ( SELECT tupleElement(newest, 1) AS newest_state, tupleElement(newest, 2) AS newest_attempts, tupleElement(newest, 3) AS newest_detail, tupleElement(newest, 4) AS newest_finished_ms, newest_ver FROM ( SELECT argMax(tuple(state, attempts, detail, finished_ms), tuple(ver, toUInt8(state = 'queued'))) AS newest, max(ver) AS newest_ver FROM pulse.candle_repair_queue GROUP BY day, mint)) WHERE newest_state = 'failed' AND NOT (newest_attempts < {MAX_TOTAL_ATTEMPTS} AND {temporary} AND greatest(intDiv(newest_ver, {VER_PER_MS}), newest_finished_ms) + {wait_ms} + {grace_ms} >= {now_ms}) {guard(30)}
```
  (`{temporary}` from `temporary_detail_sql` 2047, `{wait_ms}` from `retry_wait_ms_sql` 2065.)
- `pending_publishes_sql` 1244-1252, call 2436-2437: 
```
SELECT day, last_target, last_mints FROM (SELECT day, argMax(state, ver) AS last_state, argMax(target, ver) AS last_target, argMax(mints, ver) AS last_mints FROM pulse.candle_repair_publish GROUP BY day) WHERE last_state = 'publishing' ORDER BY day DESC {guard(30)}
```
- `load_due_sql(limit, newest_settled_day, backed_off)` 1631-1654, call 5093-5101 (limit LOAD_LIMIT = MAX_BATCH_MINTS, 435):
```
SELECT day, mint, tupleElement(newest, 2) AS reason, tupleElement(newest, 3) AS attempts, newest_ver AS ver FROM ( SELECT day, mint, argMax(tuple(state, reason, attempts), tuple(ver, toUInt8(state = 'queued'))) AS newest, max(ver) AS newest_ver FROM pulse.candle_repair_queue GROUP BY day, mint) WHERE tupleElement(newest, 1) = 'queued' AND day <= {newest_settled_day}{skip} ORDER BY day DESC, mint LIMIT {limit} {guard(30)}
```
  `{skip}` = ` AND day NOT IN ({days})`.
  All four are full-table `GROUP BY day, mint` argMax scans of the queue table (no WHERE on state before the aggregate). Frequency: queue_depth, failed_keys, load_due once per pass (every 10 to 60 s); pending_publishes per pass and per day. INFERRED cost: scales with total queue history (ReplacingMergeTree(ver) by (day, mint)).
- `retryable_keys_sql(now_ms, limit)` 2086-2110, call 4949-4953 (retry scan, in `retry_failed_keys` 4942, every BREAK_SCAN pass 4881): same GROUP BY day, mint shape with `WHERE tupleElement(newest, 1) = 'failed' AND tupleElement(newest, 3) < {MAX_TOTAL_ATTEMPTS} AND {temporary} AND greatest(...) + {wait_ms} <= {now_ms} ORDER BY day DESC, mint LIMIT {limit}`.
- `failed_keys_of_sql(day, mints_in)` 1669-1688, call 4220-4221 (`settle_resumed_keys`): same shape with `WHERE day = {day} AND mint IN ({mints_in}) GROUP BY day, mint` and outer `WHERE tupleElement(newest, 1) = 'failed'`.
- Break ledger reads: `fork_reinclusion_keys_sql` 4526-4538 via `unconsumed_keys_sql` 4512-4523, call 4618-4619 (`ledger_keys`, 4615), every 15 min. Verbatim:
```
SELECT k.key_day, k.mint, k.break_ms FROM (SELECT toYYYYMMDD(day) AS key_day, mint, toUInt64(toUnixTimestamp64Milli(max(detected_at))) AS break_ms FROM pulse.trade_key_breaks WHERE kind = 'fork_reinclusion' AND detected_at >= now64(3) - INTERVAL 30 DAY GROUP BY key_day, mint) AS k LEFT JOIN (SELECT day, mint, max(ver) AS newest_ver FROM pulse.candle_repair_queue GROUP BY day, mint) AS q ON k.key_day = q.day AND k.mint = q.mint WHERE intDiv(ifNull(q.newest_ver, 0), {VER_PER_MS}) <= k.break_ms ORDER BY k.key_day DESC, k.mint LIMIT 64 {guard(60)}
```
  and `queued_versions_sql(days, mints_in)` 4539-4549, call 4653: `SELECT day, mint, max(ver) AS ver FROM pulse.candle_repair_queue WHERE day IN ({days}) AND mint IN ({mints_in}) GROUP BY day, mint` (via `guarded_query`, 30 s). Application-side: its result `queued` map plus the ledger keys feed `plan_break_keys` and then the queue INSERT (`write_rows` 4227-4252, shape at 4237/4244, Writer). Read-before-write.

#### candle_repair.2 per-batch repair (the heavy path)
Called as `repair_batch` (3620) from `worker_pass`, `day, mints` = up to 2048 mints (`DEFAULT_BATCH_MINTS` 248; clamp MAX_BATCH_MINTS) of one day. Steps (see header 38-73): load source snapshot, stage x3 families, check, record 'publishing', delete live, publish from stage, record 'published', verify, refold last close, restore trust.

- Trust withdrawal/restore around the batch: `candle_trust::withdraw_day_for_repair` and `restore_day_after_repair` (candle_repair.rs:2593-2618 -> candle_trust.2/3). Day-leases via `candle_backfill::Leases` (2581).
- `rungs_present` (2539-2556): `read_layout` + `rung_partitions_sql_for` (1602-1627), call 2547-2548. Day layout: `SELECT table FROM system.parts WHERE database = 'pulse' AND table IN ('candles_1s', 'candles_1m') AND active AND partition_id = '{day}' GROUP BY table {guard(30)}`. Month layout: `SELECT table FROM (SELECT table FROM system.parts WHERE database = 'pulse' AND table = 'candles_1s' AND active AND partition_id = '{day}' GROUP BY table UNION ALL SELECT 'candles_1m' AS table FROM (SELECT 1 FROM pulse.candles_1m WHERE {range} LIMIT 1)) {guard(30)}`.
- `day_writes_in_flight` (call 2624) = candle_backfill.5. `backfill_rebuilding` (call 2635, `backfill_state_sql` 1580): `SELECT state FROM pulse.candles_1m_backfill_ledger FINAL WHERE day = {day} {guard(30)}`.
- `source_fence_sql` (828-838), call 2422-2425 (`guarded_query`, 300 s):
```
SELECT toUInt64(count()) FROM pulse.trades WHERE mint IN ({mints_in}) AND ohlc_side_pool = 0 AND toYYYYMMDD(block_time) IN ({before}, {day}, {after}) AND {day_slot_bound_sql(day)}
```
  (no FINAL: physical row count of three days incl. neighbours; read before and after the snapshot to prove the source did not move: read-before-write.)
- LOAD SOURCE `load_source_sql` (791-803), call 2890-2896 (`guarded_query`, background, 300 s, plus `do_not_merge_across_partitions_select_final = 1`, `use_skip_indexes_if_final = 1`). Session-pinned (`session_client`, SOURCE_SESSION_SECS 900) so the TEMPORARY table survives:
```
CREATE TEMPORARY TABLE candle_repair_source ENGINE = Memory AS SELECT {HISTORY cols}, {CANDLE_Q_EXTRA_INPUT_COLUMNS} FROM (SELECT {cols} FROM ( SELECT {cols}, is_wash_dust FROM pulse.trades FINAL WHERE mint IN ({mints_in}) AND ohlc_side_pool = 0 AND toYYYYMMDD(block_time) IN ({before}, {day}, {after}) AND {day_slot_bound_sql(day)} ORDER BY slot ASC LIMIT 1 BY signature, event_index) WHERE toYYYYMMDD(block_time) = {day} AND is_wash_dust = 0)
```
  with `day_slot_bound_sql(day)` (710-720):
```
slot >= (SELECT toUInt64(greatest(min(slot), 1500) - 1500) FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day}) AND slot <= (SELECT toUInt64(max(slot) + 1500) FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day})
```
  and `dedup_rows_sql` (677-697) is the `(SELECT {cols} FROM ( ... ) WHERE toYYYYMMDD(block_time) = {day} AND is_wash_dust = 0)` wrapper shown above. Reads `pulse.trades FINAL` for three UTC days, `mint IN (<=2048 inlined mints)`, with the slot bound (sub-selects over the day to find min/max slot; `ORDER BY slot ASC LIMIT 1 BY signature, event_index` collapses fork re-inclusions). `idx_mint` skip index kept in use (use_skip_indexes_if_final). Request-level `max_query_size` raised to REPAIR_MAX_QUERY_SIZE 4 MiB (255). Loaded ONCE per pass (TRE-7417 D3), then every fold and count reads the session table, so trades are scanned once per batch rather than once per statement. Drop: `DROP TEMPORARY TABLE IF EXISTS candle_repair_source` (call 2920, Background). Keepalive `SELECT 1` (2931).
- STAGE (Writer, 2717 via `stage`, 2682-2733): three INSERT ... SELECT per target rung into `pulse.<rung>_repair_stage` (plain MergeTree), `insert_deduplicate = 0`. Each = fold over the snapshot table; SOL: `snapshot_reinsert_sql` (848-861) = `{fold_insert_statement(target, ord, snapshot_rebuild_source_sql())} HAVING {owner_is_sql(owner)} {rebuild_settings()} {rebuild_marker(day)}` where
```
fold_insert_statement = INSERT INTO pulse.candles_{1s|1m} ({sol_columns()}) {candle_fold_select_sql(bucket, ord, source)}
snapshot_rebuild_source_sql = candle_history_source_sql((SELECT {CANDLE_HISTORY_INPUT_COLUMNS} FROM candle_repair_source))
owner_is_sql(owner) = (SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'candle_repair') = '{owner}'
rebuild_settings() = {guard(300)}, max_insert_threads = 1, do_not_merge_across_partitions_select_final = 1, use_skip_indexes_if_final = 1
```
  (the `INSERT INTO live (` text is rewritten to `INSERT INTO {live}_repair_stage (` by `stage_insert_sql` 1154). Quote: `quote_reinsert_sql` 979-998 over `quote_source_sql()` (967: `(SELECT {FOLD cols}, {Q extra cols} FROM candle_repair_source)`); USD: `usd_reinsert_sql` 1044-1063 over `usd_source_sql(day)` (1027-1042, a LEFT JOIN of the snapshot with `pulse.sol_usd_minute` for the day, the same text as candle_quote.2 with `FROM candle_repair_source` instead of trades). The `HAVING (SELECT argMax(owner, at) FROM candle_repair_owner ...) = owner` is an ownership fence evaluated inside the SELECT (fail-closed).
- CHECK reads: `raw_counts_sql` (1315-1331), call 2945-2946 (session client):
```
SELECT mint, toUInt64(count()) AS trades, toUInt64(countIf(side = 'buy')) AS buys, toUInt64(countIf(side != 'buy')) AS sells FROM (SELECT mint, side, {candle_price_sql} AS price_sol FROM (SELECT {FOLD cols} FROM candle_repair_source)) WHERE isFinite(price_sol) AND price_sol > 0 GROUP BY mint
```
  `staged_counts_sql(stage, day, mints_in)` (1194-1205), call 2746-2748 (twice: SOL and USD stage when `usd_rung_present`):
```
SELECT mint, toUInt64(sum(trades)) AS trades, toUInt64(sum(buys)) AS buys, toUInt64(sum(sells)) AS sells FROM {stage} WHERE toYYYYMMDD(ts) = {day} AND mint IN ({mints_in}) GROUP BY mint
```
  `usd_rung_present_sql` (1448-1455, call 2982): `SELECT toUInt64(count()) FROM system.tables WHERE database = 'pulse' AND name = 'candles_usd_1m' {guard(30)}`. `usd_rows_without_rate_sql(day, minutes)` (1387-1417, call 2998-3000) and `usd_bars_missing_price_sql` (1420-1446, call 3041-3043; a SQL LEFT JOIN of the USD fold of the snapshot against `pulse.candles_usd_1m`) run on the session client.
- PUBLISH (Writer): `delete_sql` (935-952), call 2652-2653 (and quote/usd twins 2670, `replacen` of the table name):
```
DELETE FROM pulse.candles_{1s|1m} WHERE mint IN ({mints_in}) AND ts >= toDateTime({day_start}) AND ts < toDateTime({day_end}) AND {owner_is_sql(owner)} SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300 {rebuild_marker(day)}
```
  then `publish_sql` (1178-1192), call 2802-2803 (dedup token per family, `insert_deduplicate = 1`):
```
INSERT INTO {live} ({cols}) SELECT {cols} FROM {stage} WHERE toYYYYMMDD(ts) = {day} AND mint IN ({mints_in}) AND {owner fence} ORDER BY {order} {rebuild_settings()} {rebuild_marker(day)}
```
  Copying the staged 1s rows triggers `candles_1m_mv` (1m rows are rebuilt by the cascade; see header 75-95). `mark_publish_sql` (1225-1240): `INSERT INTO pulse.candle_repair_publish (day, state, target, mints, owner, ver) SELECT {day}, '{state}', '{target}', [{mints_in}], '{owner}', {ver} WHERE {owner fence}`. `clear_stage_sql` (1163-1176, 6 stage tables, call 2859): `DELETE FROM {stage} WHERE toYYYYMMDD(ts) = {day} AND {owner fence} SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300 {marker}`.
- VERIFY (`verify_fenced`, 3138): `folded_counts_sql(rung, day_start, mints_in)` (1334-1349), call 2965-2967:
```
SELECT mint, toUInt64(sum(trades)) AS trades, toUInt64(sum(buys)) AS buys, toUInt64(sum(sells)) AS sells FROM pulse.candles_{1s|1m} WHERE mint IN ({mints_in}) AND ts >= toDateTime({day_start}) AND ts < toDateTime({day_end}) GROUP BY mint
```
  and `usd_folded_counts_sql` (1352-1358, call 3101) = the same text on `pulse.candles_usd_1m`; both through `guarded_query` background 300 s. This plus the DELETE and publish INSERT are the statements that touch `pulse.candles_1m` in the TSV row. `mirror_usd_minutes`/`refresh_usd_minutes` write `INSERT INTO pulse.sol_usd_minute (minute, rate) VALUES ...` (calls 3017, 3074, Writer), data read from Postgres (`read_postgres_minutes`), at most hourly per day (USD_MIRROR_EVERY 3600).
- After publish: `crate::candle_last_close::refold_mints_or_warn` (candle_repair.rs:2815) deletes and re-folds `candles_1m_last_close` rows for the batch mints (candle_last_close below).
- Frequency: one batch per pass while keys are due, `not_before` backoff per day on failure (`retry_delay_secs` 1833), retries up to MAX_TOTAL_ATTEMPTS (1895).

### candle_repair in candle_parity.rs (3 sites; shape id `candle_repair`, background)

Feature: daily candle parity gauges (`st_indexer_candle_parity_*`, alerts `CandleParity*`). Internal, not user-facing. Boot step `st-indexerd.rs:29501 candle_parity::start` (candle_parity.rs:~340-425). Loop sleeps `PASS_EVERY` = 15 min (78), judges the newest settled day (`candle_repair::newest_settled_day`) only when it has not judged it yet (judged != Some(day)); on failure retries after `RETRY_AFTER` 1 h (81). Per judged day: `SHARDS` = 8 (75) shard queries, one at a time, each under the day's rebuild lease and the in-flight probe (candle_backfill.5), plus two counts.

#### candle_parity.1 shard parity read (heavy)
- `shard_mints_sql(day, shard, shards)` (candle_parity.rs:107-136), call 288-291 (`guarded_query`, 600 s `STATEMENT_MAX_SECS` 84, options `do_not_merge_across_partitions_select_final = 1`, `use_skip_indexes_if_final = 1`). Verbatim:
```
SELECT mint, toUInt64(countIf(c < r)) AS short_cells, toUInt64(countIf(c > r)) AS over_cells, toUInt64(sumIf(r - c, c < r)) AS short_trades, toUInt64(sumIf(c - r, c > r)) AS over_trades, toUInt64(sum(r)) AS raw_trades, toUInt64(sum(c)) AS candle_trades FROM ( SELECT mint, m, sum(r) AS r, sum(c) AS c FROM ( SELECT mint, toDateTime(toStartOfMinute(block_time)) AS m, toUInt64(count()) AS r, toUInt64(0) AS c FROM (SELECT mint, block_time, {price} AS price_sol FROM {source}) WHERE isFinite(price_sol) AND price_sol > 0 GROUP BY mint, m UNION ALL SELECT mint, toDateTime(ts) AS m, toUInt64(0) AS r, toUInt64(sum(trades)) AS c FROM pulse.candles_1m WHERE toYYYYMMDD(ts) = {day} AND cityHash64(mint) % {shards} = {shard} GROUP BY mint, m) GROUP BY mint, m) GROUP BY mint HAVING short_cells > 0 OR over_cells > 0 OR (raw_trades > 0 AND candle_trades = 0)
```
  with `{source}` = `dedup_source_sql_filtered(day, "ohlc_side_pool = 0 AND cityHash64(mint) % {shards} = {shard} AND ", true)` (the three-day FINAL + slot bound + LIMIT 1 BY text of candle_repair.0) and `{price}` = `candle_price_sql()`.
- Tables: `pulse.trades FINAL` (3 days incl. slot bound, sharded by mint hash; the hash filter is not a sort-key prefix so each shard scans the whole three-day range: INFERRED, 8 shards = 8 full scans of the day), `pulse.candles_1m` (`toYYYYMMDD(ts) = {day}` whole partition per shard: 8 scans). Result: only mints that disagree (HAVING).
- Application: `DayParity::add` sums, publishes gauges; with `CANDLE_PARITY_ENQUEUE` the mints list feeds `enqueue_candle_repairs_or_hold` (read-then-write into the repair queue).

#### candle_parity.2 count reads
- `read_count` (candle_parity.rs:204-217, call 208-211): `sol_usd_zero_sql(day)` (139-145): `SELECT toUInt64(count()) FROM pulse.trades FINAL WHERE toYYYYMMDD(block_time) = {day} AND sol_usd = 0 AND ohlc_side_pool = 0 AND is_wash_dust = 0`; `exotic_quote_sql(day)` (148-153): `SELECT toUInt64(count()) FROM pulse.trades_unpriced FINAL WHERE toYYYYMMDD(block_time) = {day} AND reason = 'exotic_quote'`; and the in-flight probe (candle_backfill.5). Option `do_not_merge_across_partitions_select_final = 1`.
- Line 363 is the client default `c.shape(CANDLE_REPAIR, Background)` for the lane.

### candle_trust (shape id `candle_trust`; lanes background and writer)

Production: `pulse.candles_1m` background 201 calls/day, 114.8 GB/day, 109.9M rows/call, 6,747 result rows/call, p95 10.1 s; `pulse.trades` background 53 calls/day, 78.2 GB/day, 6.57M rows/call, 24,440 result rows/call, p95 20.6 s. INFERRED: the trades row is `raw_day_counts_sql` (one per verified day pass) and the candles row is `folded_day_counts_sql` (one per rung per pass, S1 and M1), which explains ~2 candle statements per trades statement.

Feature: per-(rung, day) trust verdicts that decide whether a chart window may be served from the candle MV or must use raw trades (`terminal::candles::plan_candle_route`, `routing_snapshot`, terminal/candles.rs:1724-2850; the snapshot is in-process memory, no ClickHouse per request). Internal jobs: trust cache refresher and verifier, both boot steps in `st-indexerd.rs:29481` (`start_trust_cache`) and `:29484` (`start_day_trust_verifier`), plus repair withdraw/restore called from candle_repair.

#### candle_trust.1 trust cache refresher (every 60 s, per process)
- `start_trust_cache` (1360-1432), loop sleep `REFRESH_EVERY` 60 s (81); snapshot age limit `MAX_SNAPSHOT_AGE` 180 s (89). Flag `TERMINAL_CANDLE_DAY_TRUST` (default on). Each tick runs three reads, all must succeed (1394-1399):
  - verdicts: `read_verdicts_sql()` (767-796, call 1217-1218) or, with per-mint trust on, `read_verdicts_mints_sql()` (689-717, call 1237-1238, falls back to the plain read on error). Verbatim (plain):
```
SELECT rung, day, tupleElement(newest, 1) AS trusted, tupleElement(newest, 2) AS formula_version, newest_version AS version, tupleElement(newest, 3) AS verdict_source, tupleElement(newest, 4) AS verdict_watermark FROM ( SELECT rung, day, argMax(tuple(trusted, formula_version, source, source_watermark), tuple(version, toUInt8(trusted = 0))) AS newest, max(version) AS newest_version FROM pulse.candle_day_trust {filter} GROUP BY rung, day) {guard(SNAPSHOT_READ_MAX_SECS)}
```
  `{filter}` empty for the snapshot, `WHERE rung = '1m' AND day = {day}` for a day read. The mint variant adds `tupleElement(newest, 5) AS verdict_short_mints` and `short_mints` in the argMax tuple.
  - ledger: `ledger_sql()` (850-868, call 918-919; fallback `ledger_sql_before_0100` 856, call 930): `SELECT day, state, toUInt64(toUnixTimestamp(done_at)) AS done_at, seed_version AS seed_version FROM pulse.candles_1m_backfill_ledger FINAL {guard}` (fallback replaces `seed_version AS ..` by `toUInt32(0) AS seed_version`).
  - watermarks (candle_trust.4).
- Application-side join: `build_and_install_with_in` combines verdict rows, rebuilding days from the ledger and watermarks (`source_moved_since` 821) into the `DayTrustSnapshot` (1143-1185). Table list: pulse.candle_day_trust (full table GROUP BY rung, day), pulse.candles_1m_backfill_ledger FINAL, system.parts.

#### candle_trust.2 verifier pass (loop; `start_day_trust_verifier` 2539-2583)
- Loop: `VERIFY_BUSY_PAUSE` 30 s after a judged day, `VERIFY_IDLE_PAUSE` 15 min otherwise (122-123). Not on CH_READ_ONLY; needs `candle_mv_read_enabled`.
- `verify_pass` (1949-2191) per pass: `read_watermarks` (830), `read_verdicts` (1216), `read_ledger` (916), `rung_partitions` (1877-1903: `read_layout` + `rung_partitions_sql_for`, call 1880-1881):
  Day layout `SELECT table, partition_id FROM system.parts WHERE database = 'pulse' AND table IN ('candles_1s', 'candles_1m') AND active GROUP BY table, partition_id {guard}`; month layout `SELECT table, partition_id FROM (SELECT table, partition_id FROM system.parts WHERE database = 'pulse' AND table = 'candles_1s' AND active GROUP BY table, partition_id UNION ALL SELECT 'candles_1m' AS table, toString(toYYYYMMDD(ts)) AS partition_id FROM pulse.candles_1m GROUP BY partition_id) {guard}` (full `ts` scan of candles_1m per pass).
  Then, for the chosen day (`next_day_to_verify`, newest unjudged closed day newest first): `settled_source_watermark` (candle_backfill.3/4), then:
  - RAW COUNTS `raw_day_counts_sql_bounded(day, slot_bound)` (1550-1580), call 2008-2010 (heavy; trades):
```
SELECT mint, toUInt64(count()) AS trades FROM ( SELECT mint, {price} AS price_sol, slot, cityHash64(signature, event_index) AS k FROM pulse.trades FINAL WHERE ohlc_side_pool = 0 AND is_wash_dust = 0 AND toYYYYMMDD(block_time) = {day}) WHERE isFinite(price_sol) AND price_sol > 0 AND (k, slot) NOT IN ({later}) GROUP BY mint {guard(VERIFY_READ_MAX_SECS)}, do_not_merge_across_partitions_select_final = 1
```
    `{later}` = `later_copies_sql(day, slot_bound)` (1584-1597):
```
SELECT k, arrayJoin(arrayPopFront(arraySort(groupUniqArray(slot)))) AS slot FROM ( SELECT cityHash64(signature, event_index) AS k, slot FROM pulse.trades FINAL WHERE ohlc_side_pool = 0 AND toYYYYMMDD(block_time) IN ({before}, {day}, {after}) AND {day_slot_bound_sql(day)}) GROUP BY k HAVING count() > 1
```
    So trades FINAL is scanned for the day AND (three days, slot-bounded) a second time for the fork-pair detection, with a `(k, slot) NOT IN (subquery)` anti-join (SQL IN-subquery).
  - FOLDED COUNTS per rung `folded_day_counts_sql(rung, day_start)` (1647-1661), call 2022-2024 (candles; heavy):
```
SELECT mint, toUInt64(sum(trades)) AS trades FROM pulse.candles_{1s|1m} WHERE ts >= toDateTime({day_start}) AND ts < toDateTime({day_end}) GROUP BY mint {guard(VERIFY_READ_MAX_SECS)}
```
    one per rung to judge (S1 and/or M1) per pass.
  - Application-side joins: raw (mint -> count) and folded (mint -> count) HashMaps are compared in Rust (`day_totals`, `short_mints`, `short_mint_list`, `extra_mints`, `day_is_complete` thresholds MIN_FOLD_PERCENT/MAX_FOLD_PERCENT 1504-1520); `extra_mints` (folded mints with no trades) are enqueued into `pulse.candle_repair_queue`.
  - Read-before-write: ledger re-read after the compare (`read_ledger` again, `verdict_still_current`), `day_watermark_sql` re-read (call 841), `day_verdict_sql` re-read (call 2150: the newest verdict for the day) decide whether the verdict row is written (`write_verdicts` 2193, insert via `write_rows` 1439-1465 and `write_mint_rows` 1467-1495, Writer, through the ch_wal outside-landed log).

#### candle_trust.3 repair withdraw and restore
- `withdraw_day_for_repair` (2308-2330) -> `read_day_verdict_mints` (720-760, calls 726, 735; day-filtered version of the verdict SQL above, falls back to the plain read when the `short_mints` column is absent) -> `write_repair_withdrawal` (2356-2398: insert, then `day_verdict_sql(day)` read-back, call 2379-2380, up to 3 tries).
- `restore_day_after_repair` (2401-2465): `read_day_verdict_mints`, then `tied_foreign_verdicts_sql(day, version)` (2491-2497, call 2414-2415):
```
SELECT count() FROM pulse.candle_day_trust WHERE rung = '1m' AND day = {day} AND version = {version} AND source != '{REPAIR_WITHDRAWN_SOURCE}' {guard}
```
  then the restore insert. Triggered per repair batch (candle_repair.rs:2593-2618).

#### candle_trust.4 trades watermarks (shared)
- `trades_watermarks_sql` (797-805), call 829-830; `day_watermark_sql` (807-817), call 840-841:
```
SELECT toUInt32OrZero(partition_id) AS day, toInt64(max(max_block_number)) AS watermark FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active GROUP BY partition_id {guard}
SELECT toInt64(max(max_block_number)) FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '{day}' {guard}
```
  Same text is also executed by candle_pool (295), candle_quote_backfill (1172, 903).

### candle_day_high (shape id `candle_day_high_fill`, 1 site)

Feature: internal. Per-(mint, UTC day) upper bound of 1m bar highs, `pulse.candles_1m_day_high`, fed by `pulse.candles_1m_day_high_mv` from `pulse.candles_1m`; read by the day-pruned clean ATH read (`ath_clean_pruned`, other slice) which gates on `candle_day_high::complete(ch)` (candle_day_high.rs:~230-262, process cache `DONE_TTL` 300 s / `DONE_RETRY` 60 s, candle_fold.rs:~215-230). Boot step: `candle_day_high::start()` (`st-indexerd.rs:29621`), spawned loop (`watched::spawn_watched("candle_day_high")`) tick 60 s waiting, 600 s idle/retry. The shape id appears once in code, candle_day_high.rs:171, in `const FOLD`; every statement is built and sent by `candle_fold.rs`. Statements (each `.shape(fold.shape, Background)` except the fill `Writer`):
1. `identity_sql_for(view, table)` (candle_fold.rs:~125-134, call `read_identity`):
```
SELECT toString(v.uuid) AS view_uuid, toInt64(toUnixTimestamp(v.metadata_modification_time)) AS view_mtime, toString(t.uuid) AS table_uuid, toInt64(toUnixTimestamp(t.metadata_modification_time)) AS table_mtime FROM (SELECT uuid, metadata_modification_time FROM system.tables WHERE database = 'pulse' AND name = '{view}') AS v CROSS JOIN (SELECT uuid, metadata_modification_time FROM system.tables WHERE database = 'pulse' AND name = '{table_name}') AS t
```
2. `records_sql_for(done_mint)`:
```
SELECT argMax(reason, ver) AS newest_reason FROM {rollup_repair::PENDING_TABLE} WHERE mint = '~c1mhigh_done' AND state = 2 GROUP BY mint, day {guard(30)}
```
3. `NOW_SQL`: `SELECT toInt64(toUnixTimestamp64Milli(now64(3)))`; `quiet_sql(t_ms)`: `SELECT toUInt64(count()) FROM system.processes WHERE query_id != queryID() AND toUnixTimestamp64Milli(now64(3)) - toInt64(elapsed * 1000) <= {t_ms + 1000}`; `ENGINE_SQL`: `SELECT engine FROM system.tables WHERE database = 'pulse' AND name = 'candles_1m'`; `PARTITIONS_SQL`: `SELECT DISTINCT partition_id FROM system.parts WHERE database = 'pulse' AND table = 'candles_1m' AND active ORDER BY partition_id`.
4. The one-time fill per candles_1m partition, `fill_sql(partition_id)` (candle_day_high.rs:124-137), executed via candle_fold.rs `fill_once` (Writer):
```
INSERT INTO pulse.candles_1m_day_high (mint, day, high, n_rows, last_at) SELECT mint, day, toFloat64(maxIf(h, {kept})) AS high, toUInt64(count()) AS n_rows, max(now64(9, 'UTC')) AS last_at FROM (SELECT mint, toDate(ts, 'UTC') AS day, high AS h FROM pulse.candles_1m WHERE _partition_id = '{partition_id}') GROUP BY mint, day {guard(600)} {month marker on month layout}
```
   `{kept}` = `isFinite(h) AND h > 0 AND NOT (h >= 18.4467 AND abs(h / 18.446744073709553 - 1) < 1e-12)` (kept_sql, 93-100). Same text is the live view's SELECT (`view_select_sql`, 111).
- Frequency: while complete, steady state per tick (every 600 s IDLE) is: identity probe, records read (the `fill_once` start 262-266: `read_identity` then `read_done`). After completion readers read `complete()`: identity probe plus a cached done set (5 min). Fill: once per identity; reads each partition once (all candles_1m).

### candle_last_close (shape id `candle_last_close`, sites 161 const, 392, 402)

Feature: internal. `pulse.candles_1m_last_close` (newest positive 1m close per mint), view `candles_1m_last_close_mv`, flag `CANDLE_LAST_CLOSE` default on. Reader is the wallet tracker rung 1 price fallback (header 1-30; reader code is outside this slice). Boot step `candle_last_close::start()` (`st-indexerd.rs:29625`), same loop and cadence as candle_day_high. Statements:
1. Fill path: same `candle_fold.rs` statements as candle_day_high (identity, records with `mint = '~c1mlast_done'`, now, quiet, engine, partitions), plus per partition `fill_sql` (candle_last_close.rs:~126-139):
```
INSERT INTO pulse.candles_1m_last_close (mint, last_close, last_ts) SELECT mint, argMaxMergeState(close_state) AS last_close, max(bar_ts) AS last_ts FROM (SELECT mint, ts AS bar_ts, close AS close_state FROM pulse.candles_1m WHERE _partition_id = '{partition_id}') WHERE finalizeAggregation(close_state) > 0 GROUP BY mint {guard(600)} {partition_marker(id)}
```
2. Refold of a rebuilt day (write path, called after backfill day rebuild candle_backfill.rs:2182 and after repair publish candle_repair.rs:2815): `TABLE_EXISTS_SQL` (call 391-392): `SELECT toUInt64(count()) FROM system.tables WHERE database = 'pulse' AND name = 'candles_1m_last_close'`; then Writer (call 402) `refold_delete_sql(day, mints)`: `DELETE FROM pulse.candles_1m_last_close WHERE [mint IN ({mints}) AND ]toYYYYMMDD(last_ts) = {day} SETTINGS lightweight_deletes_sync = 2, max_execution_time = 600 {rebuild_marker(day)}` and `refold_insert_sql(day, mints)` (the same SELECT as above with `FROM pulse.candles_1m WHERE {day_ts_range}[ AND mint IN ({mints})]`, `{guard(600)} {rebuild_marker(day)}`, `insert_deduplicate = 0`). Read-before-write: the delete picks rows by the `last_ts` day of the stored state.
- Table: `pulse.candles_1m` read per partition (`_partition_id` filter) or one day's `ts` range (month layout), `pulse.candles_1m_last_close`.

### ath_high_fold (shape id `ath_high_fold`, 11 sites)

Feature: internal one-time fold of `pulse.mint_daily.high` (the per-day ATH column, migration 0174) for every `pulse.trades` day up to the view activation day, plus recovery after a withdrawal. Boot step `ath_high_fold::start()` (`st-indexerd.rs:29616`); runs only with `CH_MINT_DAILY_MV` on and not read-only (ath_high_fold.rs:~277-285). A `tokio::time::interval(TICK = 30 s)` loop; while the day backfill runs it waits; each tick runs `slice` (TICK_BUDGET 120 s, PACE 2 s between chunks).

#### ath_high_fold.1 plan, EVERY 30 s tick, even when complete (INFERRED from code)
`plan` (ath_high_fold.rs:~513-640): `adh::deployed_state` (cached probes, shape SCHEMA_GATE, not this slice), then:
- `adh::read_state` -> `records_sql()` (ath_daily_high.rs:354-363, call 574-575):
```
SELECT mint, day, argMax(reason, ver) AS newest_reason FROM {rollup_repair::PENDING_TABLE} WHERE mint IN ('{ACTIVATION_MINT}', '{FOLD_MINT}', '{DONE_MINT}') AND state = {RECORD_STATE} GROUP BY mint, day {guard(30)}
```
- `global_fees_fold::watermarks_sql()` (global_fees_fold.rs:205-214, call ath_high_fold.rs:552):
```
SELECT toUInt32OrZero(partition_id) AS day, toUInt64(max(greatest(toUInt64(max_block_number), data_version))) AS wm FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active GROUP BY partition_id {guard(30)}
```
- When `state.done` is true, `owed()` is false for every day, `completion_due` is false, `days_due` is empty and `plan` returns `None` at `due.first()?`, so the steady state is these 2 metadata reads per 30 s (about 2,880 statements/day) forever. INFERRED; the ledger table is `pulse.rollup_repair` pending ledger (`PENDING_TABLE`, name not traced).

#### ath_high_fold.2 per day fold (only while a day is owed; sealed 12 h after day end, SEAL_SECS)
- `trades_mutations_sql(since_unix)` (ath_high_fold.rs:~200-207, call 700-701; before planning, and twice in finish_day):
```
SELECT toUInt64(count()) FROM system.mutations WHERE database = 'pulse' AND table = 'trades' AND (create_time >= toDateTime({since_unix}) OR NOT is_done) {guard(110)}
```
- Dirty reset write (Writer, call 612): `ALTER TABLE pulse.mint_daily UPDATE high = 0 WHERE day = toDate('{iso}') SETTINGS mutations_sync = 2` (`adh::reset_day_sql`, ath_daily_high.rs:820).
- Planning, one of (call 623 and 633, Background): mint-ordered layout (`CH_TRADES_MINT_ORDERED`): `day_mints_sql` (global_fees_fold.rs:226-232): `SELECT mint, toUInt64(count()) AS rows FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} GROUP BY mint ORDER BY mint {guard(110)}`; else `slot_buckets_sql(day)` (ath_high_fold.rs:~190-198): `SELECT toUInt64(intDiv(slot, 2000)) AS b, toUInt64(count()) AS rows FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0 GROUP BY b ORDER BY b {guard(110)}`. Application-side: rows -> `plan_slot_ranges`/`plan_mint_chunks` (target 5,000,000 rows per chunk) -> the `chunks` list that drives the next queries.
- Chunk read (468-469 call/shape, Background), `chunk_sql(day, chunk)` (ath_high_fold.rs:~208-228):
```
SELECT mint, toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, {high} AS high FROM ({rows}) WHERE isFinite(price_sol) AND price_sol > 0 GROUP BY mint HAVING high > 0 {capped_guard_bg(110 s, 20,000,000 rows, 8,000,000,000 bytes)}
```
  `{high}` = `toFloat64(maxIf(greatest(open_price, price_sol), ohlc_eligible AND NOT (greatest(open_price, price_sol) >= {SENTINEL_FLOOR} AND abs(greatest(open_price, price_sol) / {U64_MAX_OVER_1E18} - 1) < 1e-12)))` (`high_agg_sql`, ath_daily_high.rs:~163; `sentinel_peak_sql` trade_backfill.rs:3916). `{rows}` = `priced_rows_sql("mint, slot, ", "toYYYYMMDD(block_time) = {day} AND {range}")` (ath_daily_high.rs:~110-123):
```
SELECT mint, slot, {candle_price_sql} AS price_sol, {CANDLE_OPEN_PRICE_SQL} AS open_price, {CANDLE_DUST_COND_SQL} AS is_dust, {CANDLE_ELIGIBLE_SQL} AS ohlc_eligible FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND {range} AND is_wash_dust = 0 AND ohlc_side_pool = 0
```
  `{range}` = `slot >= {lo} AND slot < {hi}` or `mint >= ? AND mint <= ?`. No FINAL. The read caps THROW past 20 M rows or 8 GB.
- Insert (Writer, 683-685 via `insert_rows`, batches of 50,000, `insert_deduplicate = 0`): `pulse.mint_daily` rows `(mint, day, min_slot, max_slot, high)`.
- Post-check reads, (call 713 `read_highs`, Background): `rollup_check_sql(iso, n)` (ath_high_fold.rs:~230-236): `SELECT mint, toFloat64(max(high)) AS high FROM pulse.mint_daily WHERE day = toDate('{iso}') AND mint IN (?, ...) GROUP BY mint` for a 16-mint sample; for cells above expectation `adh::cells_high_sql(day, n)` (ath_daily_high.rs:~173-184): `SELECT mint, {high} AS high FROM ({rows}) WHERE isFinite(price_sol) AND price_sol > 0 GROUP BY mint` with `rows` = `priced_rows_sql("mint, ", "toYYYYMMDD(block_time) = {day} AND mint IN (?, ...)")`.
- Record writes: `write_record` (ath_daily_high.rs:~590-606, Writer, 597/605) into the 0094 ledger.
- Frequency: while the fold is incomplete one chunk per 2 s pace within a 120 s tick budget. Read-before-write: the ledger state (`FoldState`), the mutation probe and the post-check decide whether the day is recorded.

---


## Part E: Consistency, backfill, folds, gap and ledger loops (S5)


Commit 7541a10fc9. All line numbers are in that commit. Paths are relative to crates/st-indexer/src/ unless they start with crates/.

Conventions used below (verified in code):
- `{guard}` = `mem_guard_with_deadline_bg(N)` (trade_backfill.rs:1695) = `render_settings_clause(guard_settings_lane(ch_query_mem_bytes(), N, Background))` (trade_backfill.rs:1760ff). Rendered text with lanes enabled: `SETTINGS max_threads = 1, max_bytes_before_external_group_by = <spill>, max_bytes_before_external_sort = <spill>, max_memory_usage = <bytes>, priority = 10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1, cancel_http_readonly_queries_on_client_close = 1, max_execution_time = N`. When the statement has an `IN (?, ..)` list that can pass the 8 KiB GET limit, `guarded_query` (trade_backfill.rs:1832) attaches the same pairs as URL options instead of a SETTINGS clause.
- Every shape here is lane Background for reads, Writer for INSERT/DELETE, unless stated.
- Production numbers (top_shapes_7d.tsv, calls_d / gb_d / rows_call): rollup_repair 93 / 133.5 / 10.25M; consistency_jobs 4701 / 100.7 / 346k; counters_reconcile 132 / 42.4 / 2.41M; slot_ledger 867 / 20.5 / 222k; fold_confirm (table pulse.mint_daily) 323 / 63.3 / 18.0M. Other shapes of this slice are not in the top list.


### rollup_repair   (Background reads; its mutations are REPAIR_MUTATION / REPAIR_INSERT_SELECT, Writer)
Feature: internal job, self-healing of the `pulse.mint_daily` rollup (per-mint-per-day trade count / volume / fees / fingerprint / fee legs / ATH high). Not a user feature; protects the card counters read path (a mint with a suspect cell is served from a raw `pulse.trades` scan instead of the rollup).
Trigger: one spawned worker `run_worker` (rollup_repair.rs:5179, spawned by `start()` at rollup_repair.rs:5289-5303 from boot). Loop wakes every `WORKER_TICK` = 5 s (rollup_repair.rs:225) or on `wake()`. Cells enter the ledger from: post-write trigger after a walk/heal settles (`note_post_write`, rollup_repair.rs:5136), fail-open insert notes, reconcile (counters_reconcile mass lane, rollup_repair.rs:4560), operator list env `CH_MINT_DAILY_REPAIR_MINTS` (`enqueue_operator_mints`, rollup_repair.rs:5156), day sweeps. Budgets: `CH_MINT_DAILY_REPAIR_PER_HOUR` default 60 routine (rollup_repair.rs:177), `CH_MINT_DAILY_REPAIR_EVIDENCE_PER_HOUR` default 600 (rollup_repair.rs:183); the production manifest sets both to 60 (st-indexerd.yaml:1057-1068), one successful repair per cell per 3600 s (`CELL_COOLDOWN_SECS` rollup_repair.rs:188), at most `CELLS_PER_PASS` = 32 cells per pass (rollup_repair.rs:226); claims taken before any read (process_cell). Verification read deadline `VERIFY_MAX_SECS` = 30 (rollup_repair.rs:167), repair statements `REPAIR_MAX_SECS` = 120 (rollup_repair.rs:169). The raw side is ~2.2 GB per read (comment rollup_repair.rs:3640-3650), one raw read per verified cell.
All statements are bound with `?` (mint, day). Day param is `YYYYMMDD` UInt32 for raw reads and an ISO string (`toDate(?)`) for rollup reads.

Fragments used below (verbatim):
- `COPY_KEY_SQL` (rollup_repair.rs:717) = `(slot, -toInt64(toUnixTimestamp64Milli(ingest_time)))`
- `COPY_ORDER_SQL` (rollup_repair.rs:719) = `slot, signature, event_index, ingest_time DESC`
- `FEES_SQL` (rollup_repair.rs:720) =
```
sum( \
                multiIf( \
                    fee_lamports > toUInt64(sol_amount_lamports * \
                        if(venue = 'meteora_damm_v2', 0.55, 0.10)), \
                        toUInt64(sol_amount_lamports * 0.0030), \
                    fee_lamports \
                ) \
                + multiIf( \
                    creator_fee_lamports > toUInt64(sol_amount_lamports * \
                        if(venue = 'meteora_damm_v2', 0.55, 0.10)), \
                        toUInt64(sol_amount_lamports * 0.0030), \
                    creator_fee_lamports \
                ) \
            )
```
- `crate::mint_daily_fp::FP_SQL` (mint_daily_fp.rs:80) = `sum(cityHash64(signature, event_index))`
- `global_fees::KEY_GFEE_SQL` (global_fees.rs:171) = `max(` effective_fee_sql `)`; `KEY_UNSTAMPED_SQL` (global_fees.rs:175) = `min(toUInt8(network_fee_lamports = 0))`; `KEY_DUST_SQL` (global_fees.rs:210) = `min(toUInt8((network_fee_lamports = 0) AND (is_wash_dust = 1)))`.
- effective_fee_sql! (global_fees.rs:145) = `if(fee_rule_version > 0, fee_counted_lamports, ` legacy_fee_sql! `)` where legacy_fee_sql! (global_fees.rs:139) = `toUInt64(toUInt128(network_fee_lamports) + toUInt128(counted_tip_lamports) + intDiv(toUInt128(if(toUInt128(router_fee_gross_lamports) * 10 > toUInt128(sol_amount_lamports) * 9 AND sol_amount_lamports > 10000000, 0, router_fee_gross_lamports)) * 5000 + 5000, 10000))`.
- Schema-state probes called before reads (not SELECTs on pulse data; `fp_tracked_checked`, `gfee_tracked`, `gfee_dust_tracked`, `gfee_write_cols`, `fp_write_checked`, `high_write_enabled`, `fetch_baked_ord_cutover`): they read system tables / ledger tables; the ledger-table reads are owned by their own shapes (see FOLD_CONFIRM / GLOBAL_FEES_FOLD / MINT_DAILY_BACKFILL). Each rollup_legs/raw_legs/canonical_cell call first runs them (rollup_repair.rs:3248-3262, 3306-3320, 3380-3384, 3406-3410).

#### rollup_repair.1 raw_legs, plain (no fp, no fee legs)
Source: `raw_day_legs_sql()` -> `day_legs_sql(false,false)` rollup_repair.rs:507-562; call site `ChStore::raw_legs` rollup_repair.rs:3289-3300 (shape at 3296). Caller: `verify_fenced` (rollup_repair.rs:3650-3690) which reads rollup, raw, rollup (comment 3640-3650).
```
SELECT toUInt64(count()) AS trades, \
                toUInt64(countIf(side = 'buy')) AS buys, \
                toUInt64(countIf(side = 'sell')) AS sells, \
                toUInt64(sum(sol_amount_lamports)) AS vol_lamports, \
                toUInt64({FEES_SQL}) AS fees_lamports{fp_leg}{slot_leg} \
         FROM (SELECT side, sol_amount_lamports, fee_lamports, \
                      creator_fee_lamports, venue{fp_cols}{slot_col} FROM pulse.trades \
               WHERE mint = ? AND ohlc_side_pool = 0 AND toYYYYMMDD(block_time) = ? \
               ORDER BY {COPY_ORDER_SQL} \
               LIMIT 1 BY signature, event_index) \
         {guard}
```
`fp_leg` = `, toUInt64(sum(cityHash64(signature, event_index))) AS fp` when fp (`format!(", toUInt64({}) AS fp", FP_SQL)`) and `fp_cols` = `, signature, event_index`; else empty. `slot_leg` = `, toUInt64(max(slot)) AS max_slot` and `slot_col` = `, slot` only for `raw_day_legs_max_slot_sql` (used by mint_daily counters split read; call site not in this file). guard = bg(30).
Table pulse.trades. WHERE: mint = (eq, bloom/PK), toYYYYMMDD(block_time) = (day partition), ohlc_side_pool = 0. Dedup: `ORDER BY slot, signature, event_index, ingest_time DESC LIMIT 1 BY signature, event_index` (no FINAL). Aggregates count/countIf/sum. One row. Read cost: 10.25M rows/call average for the shape (production).
#### rollup_repair.2 raw_legs, fp-tracked
Same builder with fp = true: `raw_day_legs_sql_for(true)` rollup_repair.rs:515; call site rollup_repair.rs:3277-3292. Text = rollup_repair.1 with `fp_leg` and `fp_cols` filled. Chosen when `mint_daily_fp::fp_tracked_checked(day)` is true.
#### rollup_repair.3 raw_legs, fee-tracked (copy rule, group by)
Source `raw_day_legs_gfee_sql_with(fp, dust)` rollup_repair.rs:591-632; call site rollup_repair.rs:3267-3274. Chosen when `global_fees::gfee_tracked(day)` is true; dust leg when `gfee_dust_tracked(day)`.
```
SELECT toUInt64(count()) AS trades, \
                toUInt64(countIf(side = 'buy')) AS buys, \
                toUInt64(countIf(side = 'sell')) AS sells, \
                toUInt64(sum(sol_amount_lamports)) AS vol_lamports, \
                toUInt64({FEES_SQL}) AS fees_lamports{fp_leg}, \
                toUInt64(sum(k_gfee)) AS gfee_lamports, \
                toUInt64(sum(k_unstamped)) AS gfee_unstamped_rows{dust_leg} \
         FROM (SELECT tupleElement(k_pick, 1) AS side, \
                      tupleElement(k_pick, 2) AS sol_amount_lamports, \
                      tupleElement(k_pick, 3) AS fee_lamports, \
                      tupleElement(k_pick, 4) AS creator_fee_lamports, \
                      tupleElement(k_pick, 5) AS venue, \
                      k_gfee, k_unstamped{fp_mid}{dust_mid} \
               FROM (SELECT argMin((side, sol_amount_lamports, fee_lamports, \
                                    creator_fee_lamports, venue), {COPY_KEY_SQL}) AS k_pick, \
                            {kg} AS k_gfee, {ku} AS k_unstamped{fp_inner}{dust_inner} \
                     FROM pulse.trades \
                     WHERE mint = ? AND toYYYYMMDD(block_time) = ? AND ohlc_side_pool = 0 \
                     GROUP BY signature, event_index)) \
         {guard}
```
with `kg` = KEY_GFEE_SQL, `ku` = KEY_UNSTAMPED_SQL, `dust_leg` = `, toUInt64(sum(k_dust)) AS gfee_dust_rows`, `dust_mid` = `, k_dust`, `dust_inner` = `, {KEY_DUST_SQL} AS k_dust`, `fp_leg` = `, toUInt64(sum(k_fp)) AS fp`, `fp_mid` = `, k_fp`, `fp_inner` = `, cityHash64(signature, event_index) AS k_fp`. Columns read from pulse.trades: signature, event_index, side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue, slot, ingest_time, network_fee_lamports, fee_rule_version, fee_counted_lamports, counted_tip_lamports, router_fee_gross_lamports, is_wash_dust, mint, block_time, ohlc_side_pool. Group by (signature, event_index) inside one mint-day. One row.
#### rollup_repair.4 rollup_legs, plain / fp
Source `rollup_day_legs_sql_for(fp)` rollup_repair.rs:681-693; call site rollup_repair.rs:3331-3355 (shape at 3335 and 3351). guard = bg(30).
```
SELECT toUInt64(sum(trades)) AS trades, \
                toUInt64(sum(buys)) AS buys, \
                toUInt64(sum(sells)) AS sells, \
                toUInt64(sum(vol_lamports)) AS vol_lamports, \
                toUInt64(sum(fees_lamports)) AS fees_lamports{fp_leg} \
         FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) {guard}
```
`fp_leg` = `, toUInt64(sum(fp)) AS fp` when tracked. Table pulse.mint_daily, point read on (mint, day) sort key; sums over state rows (no FINAL). One row. Run twice per verification (before and after the raw read).
#### rollup_repair.5 rollup_legs, fee-tracked
Source `rollup_day_legs_gfee_sql_with(fp, dust)` rollup_repair.rs:653-671; call site rollup_repair.rs:3319-3330.
```
SELECT toUInt64(sum(trades)) AS trades, \
                toUInt64(sum(buys)) AS buys, \
                toUInt64(sum(sells)) AS sells, \
                toUInt64(sum(vol_lamports)) AS vol_lamports, \
                toUInt64(sum(fees_lamports)) AS fees_lamports{fp_leg}, \
                toUInt64(sum(gfee_lamports)) AS gfee_lamports, \
                toUInt64(sum(gfee_unstamped_rows)) AS gfee_unstamped_rows{dust_leg} \
         FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) {guard}
```
`dust_leg` = `, toUInt64(sum(gfee_dust_rows)) AS gfee_dust_rows`.
#### rollup_repair.6 canonical_cell (single cell raw pass, the heavy one)
Source `canonical_cell_sql(ord, with_gfee)` rollup_repair.rs:1053 -> `canonical_body(ord, with_gfee, None)` rollup_repair.rs:1085-1170 + ` {guard}` with REPAIR_MAX_SECS = 120; call site `ChStore::canonical_cell` rollup_repair.rs:3376-3402, `ord` from `deployed_ord_sql` (rollup_repair.rs:3210, = `mint_daily_backfill::staging_ord_sql(cutover)`, cutover read by `fetch_baked_ord_cutover` which reads the deployed MV DDL from system tables). Caller: `repair_cell` (rewrite step) after the intent row is persisted.
```
SELECT {out_mint}toUInt64(count()), \
                toUInt64(countIf(side = 'buy')), \
                toUInt64(countIf(side = 'sell')), \
                toUInt64(sum(sol_amount_lamports)), \
                toUInt64({FEES_SQL}), \
                toUInt64(sum(k_fp)), \
                {gfee_out}, \
                toUInt64(min(slot)), \
                toUInt64(max(slot)), \
                argMin(signature, k_ord), \
                toUInt64(tupleElement(min(k_ord), 1)), \
                toInt32(tupleElement(min(k_ord), 2)), \
                toInt64(toUnixTimestamp64Milli(argMin(block_time, k_ord))), \
                argMax(signature, k_ord), \
                toUInt64(tupleElement(max(k_ord), 1)), \
                toInt32(tupleElement(max(k_ord), 2)) \
         FROM (SELECT {mid_mint}signature, event_index, k_slot AS slot, \
                      tupleElement(k_pick, 1) AS block_time, \
                      tupleElement(k_pick, 2) AS side, \
                      tupleElement(k_pick, 3) AS sol_amount_lamports, \
                      tupleElement(k_pick, 4) AS fee_lamports, \
                      tupleElement(k_pick, 5) AS creator_fee_lamports, \
                      tupleElement(k_pick, 6) AS venue, \
                      cityHash64(signature, event_index) AS k_fp, \
                      ({ord}) AS k_ord{gfee_mid} \
               FROM (SELECT {inner_mint}signature, event_index, min(slot) AS k_slot, \
                            argMin((block_time, side, sol_amount_lamports, fee_lamports, \
                                    creator_fee_lamports, venue), {COPY_KEY_SQL}) AS k_pick{gfee_inner} \
                     FROM pulse.trades \
                     WHERE {filter} \
                     GROUP BY {inner_group})){out_group}
```
Single-cell substitutions: `out_mint` = `` (empty), `mid_mint` = ``, `inner_mint` = ``, `filter` = `mint = ? AND toYYYYMMDD(block_time) = ? AND ohlc_side_pool = 0`, `inner_group` = `signature, event_index`, `out_group` = ``. `gfee_out`/`gfee_mid`/`gfee_inner` by GfeeCols:
 - FeeDust: out `toUInt64(sum(k_gfee)), toUInt64(sum(k_unstamped)), toUInt64(sum(k_dust))`, mid `, k_gfee, k_unstamped, k_dust`, inner `, {KEY_GFEE_SQL} AS k_gfee, {KEY_UNSTAMPED_SQL} AS k_unstamped, {KEY_DUST_SQL} AS k_dust`
 - Fee: out `toUInt64(sum(k_gfee)), toUInt64(sum(k_unstamped)), toUInt64(0)`, mid `, k_gfee, k_unstamped`, inner `, {KEY_GFEE_SQL} AS k_gfee, {KEY_UNSTAMPED_SQL} AS k_unstamped`
 - Off: out `toUInt64(0), toUInt64(0), toUInt64(0)`, mid and inner empty.
`{ord}` is the deployed mint_daily MV ordering-key tuple expression (a tuple of (slot-like UInt64, event_index-like Int32); exact text from `mint_daily_backfill::staging_ord_sql`, see MINT_DAILY_BACKFILL section).
Table pulse.trades; WHERE mint = ?, toYYYYMMDD(block_time) = ? (partition), ohlc_side_pool = 0; group by (signature, event_index); aggregates argMin/argMax/min/max. One row. Output decoded into CanonicalRow (rollup_repair.rs:786ff).
#### rollup_repair.7 canonical_cells (day-batched, same body)
`canonical_cells_sql(ord, with_gfee, day, n)` rollup_repair.rs:1064-1072; call site `ChStore::canonical_cells` rollup_repair.rs:3445-3475 via `guarded_query(..., REPAIR_MAX_SECS)`; no SETTINGS in text (URL options). Batch substitutions: `out_mint` = `k_mint, `, `mid_mint` = `k_mint, `, `inner_mint` = `mint AS k_mint, `, `filter` = `toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0 AND mint IN ({?, ?, ...n})`, `inner_group` = `mint, signature, event_index`, `out_group` = ` GROUP BY k_mint`. Day is inlined as a number, mints are `?` binds. Caller `day_batch_pass` (rollup_repair.rs:3920-4050), for reconciliation cells, one raw pass per day-batch of n mints. N rows (one per mint with rows; missing ones filled with `empty_cell`).
#### rollup_repair.8 canonical high, single
`ath_daily_high::cell_high_sql(guard)` (ath_daily_high.rs:213); call site `ChStore::canonical_high` rollup_repair.rs:3146-3162 (guard = bg(REPAIR_MAX_SECS=120)). Runs only when column `high` exists (`high_write_enabled`). Text:
```
SELECT {high} AS high FROM ({rows}) WHERE {PRICED_FILTER} {guard}
```
with `high` = `high_agg_sql()` = `toFloat64(maxIf({p}, ohlc_eligible AND NOT {sentinel}))`, p = `greatest(open_price, price_sol)`, sentinel = `trade_backfill::sentinel_peak_sql(p)` (ATH sentinel, S2 owns the text); `rows` = `priced_rows_sql("", "mint = ? AND toYYYYMMDD(block_time) = ?")` = `SELECT {priced} FROM pulse.trades WHERE mint = ? AND toYYYYMMDD(block_time) = ? AND is_wash_dust = 0 AND ohlc_side_pool = 0` with `priced` = `priced_columns_sql()` = `{price_sol} AS price_sol, {open_price} AS open_price, {is_dust cond} AS is_dust, {eligible} AS ohlc_eligible` (fragments `terminal::candle_price_sql()`, `terminal::CANDLE_OPEN_PRICE_SQL`, `terminal::CANDLE_DUST_COND_SQL`, `terminal::CANDLE_ELIGIBLE_SQL`; text belongs to the candle slice); `PRICED_FILTER` = `isFinite(price_sol) AND price_sol > 0` (ath_daily_high.rs:114). One row (aggregate with no GROUP BY). Second pass over the same mint-day of pulse.trades, in the same fenced window.
#### rollup_repair.9 canonical highs, day batch
`ath_daily_high::cells_high_sql(day, n)` (ath_daily_high.rs:223); call site `ChStore::canonical_highs` rollup_repair.rs:3174-3196 via guarded_query(REPAIR_MAX_SECS). Text: `SELECT mint, {high} AS high FROM ({rows}) WHERE {PRICED_FILTER} GROUP BY mint` with `rows` = `priced_rows_sql("mint, ", "toYYYYMMDD(block_time) = {day} AND mint IN (?, ...)")`. N rows (one per mint with a qualifying row; others default to 0.0).
#### rollup_repair.10 readback_cell (single)
`readback_cell_sql_with(with_fp, with_gfee, with_high)` rollup_repair.rs:1305-1330, call site rollup_repair.rs:3514-3533 (3520). guard = bg(30).
```
SELECT toUInt64(sum(trades)), toUInt64(sum(buys)), toUInt64(sum(sells)), \
                toUInt64(sum(vol_lamports)), toUInt64(sum(fees_lamports)), \
                {fp}, {gfee}, \
                toUInt64(min(min_slot)), toUInt64(max(max_slot)), \
                argMinMerge(first_sig), \
                toInt64(toUnixTimestamp64Milli(argMinMerge(first_time))), \
                argMaxMerge(last_sig), \
                toUInt64(count()), {high} \
         FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) {guard}
```
`fp` = `toUInt64(sum(fp))` or `toUInt64(0)`; `gfee` per GfeeCols: FeeDust `toUInt64(sum(gfee_lamports)), toUInt64(sum(gfee_unstamped_rows)), toUInt64(sum(gfee_dust_rows))`, Fee `toUInt64(sum(gfee_lamports)), toUInt64(sum(gfee_unstamped_rows)), toUInt64(0)`, Off `toUInt64(0), toUInt64(0), toUInt64(0)`; `high` = `toFloat64(max(high))` or `toFloat64(0)`. Table pulse.mint_daily point read; merge of aggregate states; one row.
#### rollup_repair.11 readback_cells (day batch)
`readback_cells_sql_with(...)` rollup_repair.rs:1345-1385; call site rollup_repair.rs:3478-3511 via guarded_query(VERIFY_MAX_SECS=30).
```
SELECT mint, toUInt64(sum(trades)), toUInt64(sum(buys)), toUInt64(sum(sells)), \
                toUInt64(sum(vol_lamports)), toUInt64(sum(fees_lamports)), \
                {fp}, {gfee}, \
                toUInt64(min(min_slot)), toUInt64(max(max_slot)), \
                argMinMerge(first_sig), \
                toInt64(toUnixTimestamp64Milli(argMinMerge(first_time))), \
                argMaxMerge(last_sig), \
                toUInt64(count()), {high} \
         FROM pulse.mint_daily WHERE day = toDate('{iso}') AND mint IN ({}) GROUP BY mint
```
`{}` = `?, ?, ...` (n binds). N rows. Called by `day_batch_pass` at rollup_repair.rs:3955 (snapshot BEFORE the raw pass, rollup_repair.rs:3955-3962) and for post-write verification of the batch.
#### rollup_repair.12 ledger hydrate: load_pending
`load_pending_sql(limit)` rollup_repair.rs:1424-1440; call sites `ChStore::load_pending` rollup_repair.rs:3554-3563 (shape 3559), from `hydrate_pass` rollup_repair.rs:4597 (boot, then every worker pass while the ledger is truncated, rollup_repair.rs:5224-5230) and from the `read_only()` borrower branch every `BORROWER_REFRESH` = 60 s (rollup_repair.rs:237, loop 5189-5210). limit = `LEDGER_CAP * 2` = 131072 (LEDGER_CAP 65536, rollup_repair.rs:201).
```
SELECT mint, day, newest_reason AS reason, newest_state AS state, \
                newest_ver AS ver FROM ( \
             SELECT mint, day, argMax(reason, ver) AS newest_reason, \
                    argMax(state, ver) AS newest_state, max(ver) AS newest_ver \
             FROM {PENDING_TABLE} GROUP BY mint, day) \
         WHERE newest_state = 1 ORDER BY newest_ver LIMIT {limit} {guard}
```
`PENDING_TABLE` = `pulse.mint_daily_repair_pending` (rollup_repair.rs:239). argMax(ver) instead of FINAL. Whole-table scan, no WHERE (the table is small).
#### rollup_repair.13 day sweep page: day_mints
`day_mints_sql(limit)` rollup_repair.rs:1412-1420; call site rollup_repair.rs:3565-3581; caller `sweep_pass` rollup_repair.rs:4650-4665 (each worker pass while a day sweep is pending, one page = `SWEEP_PAGE` 512, rollup_repair.rs:235).
```
SELECT mint FROM pulse.mint_daily WHERE day = toDate(?) AND mint > ? \
         GROUP BY mint ORDER BY mint LIMIT {limit} {guard}
```
Keyset pagination on mint (cursor `mint > ?`). N rows (<=512).
#### rollup_repair.14 operator hook: mint_days
`mint_days_sql()` rollup_repair.rs:1399-1406; call site rollup_repair.rs:3583-3595; caller `enqueue_operator_mints` rollup_repair.rs:5158-5175 once per boot per mint in `CH_MINT_DAILY_REPAIR_MINTS` (<= 512 mints).
```
SELECT toUInt32(toYYYYMMDD(day)) AS d FROM pulse.mint_daily \
         WHERE mint = ? GROUP BY day ORDER BY day DESC LIMIT {OPERATOR_DAYS_PER_MINT_MAX} \
         {guard}
```
OPERATOR_DAYS_PER_MINT_MAX = 64 (rollup_repair.rs:196). N rows (<=64).
#### rollup_repair.15 writes of the same shape (not SELECTs, listed for completeness)
- ledger intent insert `ChStore::persist` rollup_repair.rs:3536-3552, `INSERT` via `ch_wal` or `insert::<LedgerRow>(PENDING_TABLE)`, shape ROLLUP_REPAIR lane Writer.
- see REPAIR_MUTATION and REPAIR_INSERT_SELECT below.

### repair_mutation   (Writer)   [rollup_repair.rs and quote_scale_repair/settle.rs]
#### repair_mutation.1 delete_cell
`delete_cell_sql()` rollup_repair.rs:697-702; call site rollup_repair.rs:3365-3376 (shape REPAIR_MUTATION at 3369, Lane::Writer). Mutation, no SELECT.
```
DELETE FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) \
         SETTINGS lightweight_deletes_sync = 2, max_execution_time = {REPAIR_MAX_SECS}
```
#### repair_mutation.2..4 quote_scale_repair/settle.rs
Call sites quote_scale_repair/settle.rs:959, 1124, 1158 (Writer). Text in the quote repair section below.

### repair_insert_select   (Writer) [only the SELECT part of an INSERT ... SELECT is an inventory item]
#### repair_insert_select.1 rollup_repair insert_cell
`insert_cell_sql_with(with_fp, with_gfee, with_high)` rollup_repair.rs:1183-1228; call site rollup_repair.rs:3411-3436 (shape at 3423). The SELECT part reads NO table: it selects bound literals and aggregate-state constructors from `?` binds (`SELECT ?, toDate(?), toUInt64(?), ... argMinState(toString(?), tuple(toUInt64(?), toInt32(?))), ...`). Not a table read. Full text:
```
INSERT INTO pulse.mint_daily \
         (mint, day, min_slot, max_slot, first_sig, first_time, last_sig, \
          trades, buys, sells, vol_lamports, fees_lamports{gfee_cols}{fp_col}{high_col}) \
         SELECT ?, toDate(?), toUInt64(?), toUInt64(?), \
                argMinState(toString(?), tuple(toUInt64(?), toInt32(?))), \
                argMinState(fromUnixTimestamp64Milli(toInt64(?), 'UTC'), \
                            tuple(toUInt64(?), toInt32(?))), \
                argMaxState(toString(?), tuple(toUInt64(?), toInt32(?))), \
                toUInt64(?), toUInt64(?), toUInt64(?), toUInt64(?), toUInt64(?)\
                {gfee_vals}{fp_val}{high_val} \
         SETTINGS max_execution_time = {REPAIR_MAX_SECS}
```
with insert_deduplicate=1 + insert_deduplication_token client options.
Other INSERT...SELECT sites (quote_scale_repair/settle.rs:967, 1111, 1169, 1200, 1223) are listed under quote_scale_repair below.

### consistency_jobs   (Background; client-level shape)
Feature: internal detectors J3, J4, J8, J9 and the T7 phantom audit/repair/follow-up; no user feature. The ONE client `job_client()` (consistency_jobs.rs:2272-2283, `.shape(shape::CONSISTENCY_JOBS, Lane::Background)` at 2276) is cloned into every job, so every query below, including `history_integrity::run_j9` (history_integrity.rs:570) and `phantom_repair` reads (consistency_jobs/phantom_repair.rs:1228, 1244, 1262, 1282, 1298, 1589, 1701), carries log_comment `shape=consistency_jobs lane=background`. Also INSERT sites at consistency_jobs.rs:2656 and phantom_repair.rs:1635 (`insert_breaks_logged`, not reads).
Armed by `start_consistency_jobs` (consistency_jobs.rs:2125-2255) from boot; `ST_CONSISTENCY_JOBS` default ON (J3, J4, J8, J9). Guard for all: `guard(max_secs)` = `mem_guard_for_with_deadline(QUERY_MEM_BYTES = 256 MiB, max_secs)` (consistency_jobs.rs:154, 144): daily jobs `QUERY_MAX_SECS` = 30 (consistency_jobs.rs:146), freshness `FRESHNESS_QUERY_MAX_SECS` = 10 (consistency_jobs.rs:151). Production: 4701 calls/day, 346k rows/call average, 100.7 GB/day.
Cadences: J3, J4, J9 daily (`DAILY_INTERVAL` 24 h, first tick after `DAILY_FIRST_DELAY` 300 s: consistency_jobs.rs:125-130, 2261-2268). J8 every `FRESHNESS_INTERVAL` 60 s (consistency_jobs.rs:135, loop 2232-2246). Phantom audit every 5 min inside the J8 loop (`PHANTOM_AUDIT_INTERVAL` consistency_jobs.rs:1157, `maybe_run` 1854). Break census every 5 min inside J8 loop (consistency_jobs.rs:1744, 1772). INFERRED: the 4701 calls/day are dominated by J8 (watermark + canary = 2 reads x 1440 = 2880/day), phantom audit (288 windows/day x 1-2 reads + T26 + follow-ups), break census (288/day), J4 (up to 50 pairs x 3 reads = 150/day), J9 (~3 reads per retained day x up to 400 days of trades = ~1000+/day); this split is not measured.

#### consistency_jobs.1 J3 band_sql (daily, 4 windows)
Source `band_sql(source, from, to)` consistency_jobs.rs:231-240; call `run_j3` consistency_jobs.rs:2307-2316 (4 windows from `band_windows`, consistency_jobs.rs:186-205: tip - 4000 - i*54000, width 4000 slots). `source` from `trades_recent::route_slot_window(ConsistencyBand, from)` (consistency_jobs.rs:2302), table is `pulse.trades` or `pulse.trades_recent` (trades_recent.rs:147-150).
```
SELECT toUInt64(count()) AS physical, \
         toUInt64(uniqExact((slot, signature, event_index))) AS distinct_rows \
         FROM {table} \
         WHERE slot >= {from} AND slot <= {to} \
         {guard}
```
guard = guard(30) (non-lane-suffixed `mem_guard_for_with_deadline`, Background). Window = 4000 slots; on `pulse.trades` this is one partition (comment consistency_jobs.rs:225-229: 12.2 M rows / 3.6 s per window). One row per window, no FINAL; dedup measured by uniqExact.
#### consistency_jobs.2 J4 busiest hour
`busiest_hour_sql(mint, from_unix, to_unix)` consistency_jobs.rs:2369-2386; call run_j4 consistency_jobs.rs:2528-2535. Per candidate mint (up to `J4_CANDIDATES` = 200, consistency_jobs.rs:308) until 50 pairs sampled, with 2 s pause (`J4_SAMPLE_GAP` 293).
```
SELECT \
            toInt64(toUnixTimestamp(toStartOfHour(block_time))) AS hour_start, \
            toUInt64(count()) AS trades \
         FROM pulse.trades \
         WHERE mint = '{mint}' AND ohlc_side_pool = 0 \
           AND block_time >= fromUnixTimestamp({from_unix}) \
           AND block_time <  fromUnixTimestamp({to_unix}) \
         GROUP BY hour_start \
         ORDER BY trades DESC, hour_start ASC \
         LIMIT 1 \
         {guard}
```
Window from `settled_hour_window` consistency_jobs.rs:2391 (2 h to 26 h old, hour aligned). One row or none. Mint inlined (validated by `is_sql_safe_mint`, consistency_jobs.rs:894).
#### consistency_jobs.3 J4 raw recompute (heavy, POST because >8 KiB)
`raw_recompute_sql(mint, from_unix, to_unix)` consistency_jobs.rs:483-565; call run_j4 consistency_jobs.rs:2542-2551 with guard as URL options `raw_recompute_guard()` (consistency_jobs.rs:573-579), Background, 256 MiB, 30 s. Text (consts expand from `terminal::*`, text belongs to the candle slice):
```
SELECT \
            toUInt64(count()) AS trades, \
            toUInt64(countIf(is_buy)) AS buys, \
            toUInt64(countIf(NOT is_buy)) AS sells, \
            sum(vol_sol) AS vol_sol, \
            sum(vol_token) AS vol_token, \
            max(if(price_rp > 0, greatest(price_g, price_rp), 0.)) AS high, \
            min(if(price_rp > 0, least(price_g, price_rp), inf)) AS low, \
            max(if(is_dust OR NOT price_rp > 0, 0., least(price_g, price_rp))) AS high_floor, \
            min(if(is_dust OR NOT price_rp > 0, inf, greatest(price_g, price_rp))) AS low_ceiling, \
            arrayConcat( \
                groupUniqArrayIf(price_g, price_g != price_rp AND NOT is_dust AND price_rp > 0), \
                groupUniqArrayIf(price_rp, (price_g != price_rp OR is_dust) AND price_rp > 0)) \
                AS off_formula, \
            max(if(ohlc_eligible, greatest(open_price, price_sol), 0.)) AS high_now, \
            min(if(ohlc_eligible, least(open_price, price_sol), inf)) AS low_now, \
            max(if(ohlc_eligible_hist, greatest(open_price, price_sol), 0.)) AS high_hist, \
            min(if(ohlc_eligible_hist, least(open_price, price_sol), inf)) AS low_hist \
         FROM ( \
            SELECT \
                {price_sol} AS price_sol, \
                {open_price} AS open_price, \
                {dust} AS is_dust, \
                {eligible} AS ohlc_eligible, \
                {main_hist} AS ohlc_main_hist, \
                {eligible_hist} AS ohlc_eligible_hist, \
                {price_rp} AS price_rp, \
                {price_xp} AS price_xp, \
                if(price_rp > 0 AND price_xp > 0 AND (price_rp > price_xp * 10 OR \
                   price_rp * 10 < price_xp), price_xp, price_rp) AS price_g, \
                sol_amount_lamports / 1e9 AS vol_sol, \
                {token_ui} AS vol_token, \
                side = 'buy' AS is_buy, \
                signature, \
                event_index \
            FROM pulse.trades \
            WHERE mint = '{mint}' AND ohlc_side_pool = 0 \
              AND block_time >= fromUnixTimestamp({from_unix}) \
              AND block_time <  fromUnixTimestamp({to_unix}) \
            LIMIT 1 BY signature, event_index \
         ) \
         WHERE isFinite(price_sol) AND price_sol > 0
```
Fragments: `price_sol` = `terminal::candle_price_sql()`, `open_price` = `terminal::CANDLE_OPEN_PRICE_SQL`, `dust` = `terminal::CANDLE_DUST_COND_SQL`, `eligible` = `terminal::CANDLE_ELIGIBLE_SQL`, `price_rp` = `terminal::TRADE_PRICE_SOL_SQL`, `price_xp` = `terminal::EXEC_PRICE_SOL_SQL`, `token_ui` = `terminal::TOKEN_UI_AMOUNT_SQL`, `eligible_hist` = `CANDLE_ELIGIBLE_SQL.replace("ohlc_main", "ohlc_main_hist")`, `main_hist` = `terminal::candle_main_history_expr("ohlc_main", &hist_rows)` where `hist_rows` (consistency_jobs.rs:509-514) =
`(SELECT {CANDLE_HISTORY_INPUT_COLUMNS} FROM pulse.trades WHERE mint = '{mint}' AND ohlc_side_pool = 0 AND block_time >= fromUnixTimestamp({from_unix}) AND block_time < fromUnixTimestamp({to_unix}) LIMIT 1 BY signature, event_index)`. So pulse.trades is read TWICE for the same mint-hour inside one statement (main read and the history-arm subquery). Dedup: `LIMIT 1 BY signature, event_index` without ORDER BY (arbitrary copy). One row. Hour partition + mint prefix of the sort key.
#### consistency_jobs.4 J4 folded side
`folded_sql(mint, from_unix, to_unix)` consistency_jobs.rs:596-615; call consistency_jobs.rs:2553-2556.
```
SELECT \
            toUInt64(sum(trades)) AS trades, \
            toUInt64(sum(buys)) AS buys, \
            toUInt64(sum(sells)) AS sells, \
            sum(vol_sol) AS vol_sol, \
            sum(vol_token) AS vol_token, \
            max(high) AS high, \
            min(low) AS low, \
            high AS high_floor, \
            low AS low_ceiling \
         FROM pulse.candles_1s \
         WHERE mint = '{mint}' \
           AND ts >= fromUnixTimestamp({from_unix}) \
           AND ts <  fromUnixTimestamp({to_unix}) \
         {guard}
```
Table pulse.candles_1s (hour of one mint, up to 3600 rows), no FINAL. One row.
#### consistency_jobs.5 J8 watermark
`watermark_sql()` consistency_jobs.rs:930-937; call `run_j8_watermark` consistency_jobs.rs:2797-2800. Every 60 s. guard(10).
```
SELECT last_slot, heal_from, heal_to, heal_lossy, heal_lossy_from, heal_lossy_to, \
                toInt64(toUnixTimestamp64Milli(updated_at)) AS updated_at_ms \
         FROM pulse.watermark FINAL WHERE id = 1 {guard}
```
One row (singleton, FINAL, point read on id).
#### consistency_jobs.6 J8 canary probe
`canary_sql(mints, window_secs)` consistency_jobs.rs:1035-1055; call `run_j8_canaries` consistency_jobs.rs:2854. Every 60 s; mints = top 20 (`CANARY_MINTS` consistency_jobs.rs:850) of the registry's three board pages (depth `CANARY_PAGE_DEPTH` 120, line 856) filtered by `is_live_canary` (60 s, line 879) and ranked by trailing 5 min tx count, from the in-RAM registry (`canary_mints` 1096); `CANARY_PROBE_WINDOW_SECS` = 900 (line 862). Mints inlined in the `IN` list.
```
SELECT mint, toUInt32(toUnixTimestamp(max(block_time))) AS newest \
         FROM pulse.trades \
         WHERE mint IN ({list}) AND ohlc_side_pool = 0 \
           AND block_time >= now() - INTERVAL {window_secs} SECOND \
         GROUP BY mint \
         {guard}
```
N rows (<=20). Application-side join: mint list comes from the registry, not from a prior ClickHouse read.
#### consistency_jobs.7 break census
`BREAK_CENSUS_SQL` consistency_jobs.rs:1755-1758; call `BreakCensus::maybe_run` consistency_jobs.rs:1779. Every 300 s inside J8 loop. No guard text in the statement.
```
SELECT CAST(kind AS String) AS kind, \
     CAST(status AS String) AS status, count() AS n, \
     toInt64(dateDiff('second', min(detected_at), now())) AS oldest_age_secs \
     FROM pulse.ingest_breaks FINAL GROUP BY kind, status
```
Table pulse.ingest_breaks FINAL, full table, few rows out.
#### consistency_jobs.8 T26 missing-slot breaks
`missing_breaks_sql(from, to)` consistency_jobs.rs:1681-1688; call `missing_slots_by_chain_verdict` consistency_jobs.rs:1729-1731, after each judged phantom window (every 5 min). No guard text.
```
SELECT slot_from, slot_to FROM pulse.ingest_breaks FINAL \
         WHERE kind = '{kind}' AND slot_to >= {from} AND slot_from <= {to} \
         LIMIT {limit}
```
kind = `slot_ledger::BREAK_KIND_SLOT_MISSING` = `slot_missing_rows` (slot_ledger.rs:2983), limit = `T26_MAX_BREAK_ROWS` 20000 (consistency_jobs.rs:1678). Result feeds a pure split against the `getBlocks` answer (RPC, not ClickHouse).
#### consistency_jobs.9 T7 phantom rows count (every 5 min window)
`phantom_rows_sql(source, skipped)` consistency_jobs.rs:1321-1340; call `PhantomAudit::maybe_run` consistency_jobs.rs:1908 (only when the window has skipped slots from the `getBlocks` RPC answer; typically 0 to a few per window). guard(10) (`PHANTOM_AUDIT_QUERY_MAX_SECS`). `PHANTOM_AUDIT_LOOKBACK_SECS` = 6*3600 (consistency_jobs.rs:1209).
```
SELECT toUInt64(uniqExact(slot, signature, event_index)) AS rows, toUInt64(uniqExact(slot)) AS slots, \
         toUInt64(min(slot)) AS sample_slot, any(signature) AS sample_signature \
         FROM {table} \
         WHERE block_time >= now() - INTERVAL {PHANTOM_AUDIT_LOOKBACK_SECS} SECOND \
           AND slot IN ({list}) \
         {guard}
```
table = `pulse.trades` or `pulse.trades_recent`. Application-side join: `{list}` = skipped slots computed from the Solana RPC `getBlocks` answer.
#### consistency_jobs.10 O5 twins (follow-up, 45 min after a window, <= 2 per pass)
`phantom_twins_sql` consistency_jobs.rs:1452-1485; call `run_phantom_followup` consistency_jobs.rs:1606-1670 (reads array at the `let reads = [..]`). Follow-up delay `PHANTOM_FOLLOWUP_DELAY` 45 min (1368), lookback `PHANTOM_FOLLOWUP_LOOKBACK_SECS` 12*3600 (1382), search span `[s-20, s+200]` (1388-1389), at most 500 skipped slots (1393), `PHANTOM_FOLLOWUP_PER_PASS` = 2 (1378).
```
SELECT \
           toUInt64(uniqExactIf(slot, signature, event_index, \
             (signature, event_index) IN ({phantom_keys}))) AS n, \
           toUInt64(uniqExactIf(slot, signature, event_index, \
             (signature, event_index) NOT IN ({phantom_keys}))) AS other_leg \
         FROM {table} \
         WHERE block_time >= now() - INTERVAL {lb} SECOND \
           AND {ranges} \
           AND slot NOT IN ({list}) \
           AND signature IN (\
             SELECT signature FROM {table} \
             WHERE block_time >= now() - INTERVAL {lb} SECOND AND slot IN ({list})) \
         {guard}
```
`phantom_keys` = `SELECT signature, event_index FROM {table} WHERE block_time >= now() - INTERVAL {lb} SECOND AND slot IN ({list})`; `ranges` = `(slot BETWEEN a AND b OR ...)` (consistency_jobs.rs:1424-1431). SQL subqueries (IN) on the same table (3 reads of the same table in one statement).
#### consistency_jobs.11 O5 missing real
`phantom_missing_real_sql` consistency_jobs.rs:1495-1527.
```
SELECT toUInt64(uniqExact(signature, event_index)) AS n, \
           toUInt64(uniqExactIf(signature, event_index, signature IN (\
             SELECT signature FROM {table} WHERE {produced}))) AS other_leg \
         FROM {ledger} \
         WHERE day >= toDate(now() - INTERVAL {lb} SECOND, 'UTC') \
           AND kind = '{fork}' AND kept = 1 \
           AND slot IN ({list}) \
           AND (signature, event_index) NOT IN (\
             SELECT signature, event_index FROM {table} WHERE {produced}) \
         {guard}
```
`ledger` = `pulse.trade_key_breaks` (candle_repair.rs:4480), `fork` = `fork_reinclusion` (consistency_jobs.rs:1397), `produced` = `block_time >= now() - INTERVAL {lb} SECOND AND {ranges} AND slot NOT IN ({list})`. Reads pulse.trade_key_breaks plus two subqueries on trades/trades_recent.
#### consistency_jobs.12 O6 phantom transfers
`phantom_transfer_rows_sql` consistency_jobs.rs:1529-1545.
```
SELECT toUInt64(uniqExact(mint, slot, signature, event_index)) AS n, \
           toUInt64(0) AS other_leg \
         FROM pulse.transfers \
         WHERE block_time >= now() - INTERVAL {lb} SECOND \
           AND slot IN ({list}) \
         {guard}
```
Table pulse.transfers; slot not in sort key (comment 1529-1534), pruned by block_time partition.
#### consistency_jobs.13 J9 partitions (daily)
`partitions_sql()` history_integrity.rs:157-175; call `run_j9` history_integrity.rs:576. system.parts, no pulse data (listed because it is under this shape).
```
SELECT table, partition, toUInt64(count()) AS parts, \
         toUInt64(countIf(disk_name IN (SELECT arrayJoin(disks) FROM system.storage_policies \
         WHERE prefer_not_to_merge = 1))) AS cold_parts \
         FROM system.parts \
         WHERE database = 'pulse' AND active AND table IN ({tables}) \
         GROUP BY table, partition \
         ORDER BY table, partition \
         {guard}
```
tables = `'trades', 'transfers', 'wallet_transfers'` (history_integrity.rs:75).
#### consistency_jobs.14 J9 first slot of day
`first_slot_sql(day)` history_integrity.rs:250-256; call history_integrity.rs:588. Per retained settled day (up to `DEFAULT_HISTORY_DAYS` 400 (history_integrity.rs:85), env `INTEGRITY_HISTORY_DAYS`, `history_days_from` history_integrity.rs:133), 200 ms pause between (`PAUSE_BETWEEN_READS` line 72).
```
SELECT slot FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} \
         ORDER BY slot LIMIT 1 {guard}
```
#### consistency_jobs.15 J9 trades window
`trades_window_sql(day, from, to)` history_integrity.rs:273-283; call history_integrity.rs:594; 2 windows per day at offsets 20000 and 120000 of width 1200 slots (`WINDOW_OFFSETS` history_integrity.rs:103, `WINDOW_SLOTS` 1200).
```
SELECT toUInt64(count()) AS physical, \
         toUInt64(uniqExact((slot, signature, event_index))) AS distinct_rows \
         FROM pulse.trades \
         WHERE toYYYYMMDD(block_time) = {day} AND slot >= {from} AND slot <= {to} \
         {guard}
```
Application-side join: `from`/`to` derive from the first-slot read (consistency_jobs.14).
#### consistency_jobs.16 J9 prefix slice (transfers, wallet_transfers)
`prefix_slice_sql(table, key, lead, day)` history_integrity.rs:311-325; call history_integrity.rs:602. For `transfers` (key `mint, slot, signature, event_index`, lead `mint`) and `wallet_transfers` (key `owner, slot, signature, event_index`, no slice) (`keyed_table` history_integrity.rs:291).
```
SELECT toUInt64(count()) AS physical, \
         toUInt64(uniqExact(({key}))) AS distinct_rows \
         FROM pulse.{table} \
         WHERE toYYYYMMDD(block_time) = {day} \
         {slice}{guard}
```
`slice` = `AND {lead} >= 'A' AND {lead} < 'AM' ` (PREFIX_FROM / PREFIX_TO, history_integrity.rs:108-110).
#### consistency_jobs.17 J9 rollup drift (2 statements: trader_pnl_daily, candles_1m)
`rollup_drift_sql(rollup, oldest)` history_integrity.rs:427-470; call history_integrity.rs:653. SQL JOIN: `mint_daily` LEFT JOIN `{side}` on day. For `trader_pnl_daily` since = max(horizon, baked MV cutover, today-88d), for `candles_1m` since = max(horizon, today-90d) (history_integrity.rs:629-650).
```
SELECT m.d AS day, m.n AS base, {pnl} AS pnl, {candles} AS candles FROM \
         (SELECT toUInt32(toYYYYMMDD(day)) AS d, toUInt64(sum(trades)) AS n \
          FROM pulse.mint_daily \
          WHERE day >= toDate('{oldest_iso}') AND day < today() {base_slice} GROUP BY d) AS m \
         LEFT JOIN {side} AS s ON s.d = m.d \
         ORDER BY day \
         {guard}
```
`side` for trader_pnl_daily = `(SELECT toUInt32(toYYYYMMDD(day)) AS d, toUInt64(sum(buys + sells)) AS n FROM pulse.trader_pnl_daily WHERE day >= toDate('{oldest_iso}') AND day < today() {slice} GROUP BY d)` with `slice` = `AND mint >= 'A' AND mint < 'AM'` and `base_slice` = same slice; `pnl` = `s.n`, `candles` = `toUInt64(0)`. For candles_1m: `side` = `(SELECT toUInt32(toYYYYMMDD(ts)) AS d, toUInt64(sum(trades)) AS n FROM pulse.candles_1m WHERE ts >= toDateTime('{oldest_iso} 00:00:00', 'UTC') AND ts < toStartOfDay(now()) GROUP BY d)`, `base_slice` = empty (whole days), `pnl` = `toUInt64(0)`, `candles` = `s.n`. N rows (<=400 days). `trader_pnl_backfill::fetch_baked_cutover` (trader_pnl_backfill.rs:698, called history_integrity.rs:629) reads the MV DDL from system.tables.
#### consistency_jobs.18 phantom_repair reads (only when a window holds phantom rows, ~6/day on prod per the module doc, phantom_repair.rs:89-93)
Called from `repair_window` (phantom_repair.rs:1695-1760), one window at a time, from a spawned task (`spawn`, phantom_repair.rs:1660ff) fed by the audit's channel. Timeout `READ_TIMEOUT` 35 s, `READ_MAX_SECS` 30.
 - `repaired_slots_sql` phantom_repair.rs:291-303, call 1701 (read_all):
```
SELECT slot_from FROM pulse.ingest_breaks FINAL \
         WHERE kind = '{kind}' AND status = '{BREAK_STATUS_RESOLVED}' \
           AND slot_from = slot_to AND slot_from IN ({list}) \
           AND startsWith(detail, '{LEDGER_DETAIL_PREFIX}') {guard}
```
   kind = `recount::BREAK_KIND_PHANTOM_FINALIZED`, prefix `T7 repair:` (phantom_repair.rs:160).
 - `phantom_keys_sql(table, slots)` phantom_repair.rs:307-322:
```
SELECT DISTINCT slot, signature, event_index, mint, trader, \
                toUInt32(toYYYYMMDD(block_time)) AS day, \
                toInt64(toUnixTimestamp(block_time)) AS block_secs \
         FROM {table} \
         WHERE block_time >= now() - INTERVAL {lookback} SECOND \
           AND slot IN ({list}) \
         LIMIT {limit} {guard}
```
   limit = `KEYS_LIMIT + 1` = 5001.
 - `twins_sql(slots)` phantom_repair.rs:327-346:
```
SELECT DISTINCT signature, event_index FROM {TRADES} \
         WHERE block_time >= now() - INTERVAL {outer} SECOND \
           AND slot BETWEEN {lo} AND {hi} AND slot NOT IN ({list}) \
           AND (signature, event_index) IN ( \
               SELECT signature, event_index FROM {TRADES} \
               WHERE block_time >= now() - INTERVAL {lookback} SECOND AND slot IN ({list})) \
         {guard}
```
   outer = 6h+3600 s, TRADES = `pulse.trades`; lo/hi = min/max slot -/+ `TWIN_SLOT_SPAN` 100.
 - `dropped_canonicals_sql` phantom_repair.rs:348-359:
```
SELECT slot, signature, event_index FROM {table} \
         WHERE kind = '{FORK_REINCLUSION}' AND kept = 0 \
           AND other_slot IN ({list}) \
           AND detected_at >= now64(3) - INTERVAL 2 DAY {guard}
```
   table = `pulse.trade_key_breaks`.
 - `rows_left_sql` phantom_repair.rs:382-396 via `ChIo::count` phantom_repair.rs:1582-1596: `SELECT count() FROM {TRADES} WHERE slot IN ({list}) AND toYYYYMMDD(block_time) IN ({days}) {guard}`.
 - PnL lane reads: `PNL_HOLDER_SQL` (quote_scale_repair/settle.rs:562) = `SELECT argMax(owner, at) AS owner, toInt64(dateDiff('second', max(at), now64(3))) AS age FROM pulse.candle_repair_owner WHERE lane = 'trader_pnl_rewrite'` (phantom_repair.rs:1227); `SELECT toUInt8({pnl_owner_is_sql(owner)})` = `SELECT toUInt8(ifNull((SELECT argMax(owner, at) FROM pulse.candle_repair_owner WHERE lane = 'trader_pnl_rewrite') = '{owner}', 0))` (settle.rs:501-506, phantom_repair.rs:1244).
 - DDL reads: `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = '{TRADER_PNL_VIEW}'` (phantom_repair.rs:1262; TRADER_PNL_VIEW = `trader_pnl_daily_mv`) and `SELECT name FROM system.columns WHERE database = 'pulse' AND table = '{TRADER_PNL_VIEW}' ORDER BY position` (phantom_repair.rs:1282).
 - Mutations under this shape: lightweight deletes of the skipped slots on pulse.trades, pulse.trades_recent, pulse.trades_marks (`delete_sql` phantom_repair.rs:363-380 -> `DELETE FROM {table} WHERE slot IN ({list}) AND toYYYYMMDD(block_time) IN ({days}) SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300`), and `trader_pnl_cell_sql` phantom_repair.rs:427ff: `DELETE FROM pulse.trader_pnl_daily WHERE mint = '{mint}' AND day = toDate('{iso}') AND trader IN ({traders}) AND {fence} SETTINGS lightweight_deletes_sync = 2, max_execution_time = 120` and `INSERT INTO pulse.trader_pnl_daily ({cols}) SELECT {cols} FROM ({body}) WHERE trader IN ({traders}) AND day = toDate('{iso}') AND {fence} SETTINGS insert_deduplicate = 0, max_execution_time = 120`. The `{body}` is the DEPLOYED `trader_pnl_daily_mv` SELECT bounded by `quote_scale_repair::bounded_view_body(view_body, mint, from, until)` over pulse.trades (the SELECT part of an INSERT...SELECT; exact text depends on the deployed view DDL, INFERRED read of pulse.trades by mint and day window with the view's own aggregation).
Application-side joins here: slot list from the audit (RPC) feeds `phantom_keys_sql`; its keys feed `twins_sql` and delete and trader cell rebuilds.

### counters_reconcile   (Background reads; Writer insert of its own records)
Feature: internal daily EXACT reconciliation of `pulse.mint_daily` against deduplicated `pulse.trades` (TRE-6074). Hands every differing (mint, day) cell to rollup_repair as evidence. Not user facing; its result gates the mint_daily rollup path used by card counters.
Trigger: `counters_reconcile::observer_slice` (counters_reconcile.rs:1855-1935) called from the mint_daily gate observer loop (`start_mint_daily_gate_observer`, mint_daily.rs:2479-2515, loop at mint_daily.rs:2494-2512) every `GATE_OBSERVER_INTERVAL` = 270 s (mint_daily.rs:2416) after `refresh_verdict` and `zero_exact_verify::observer_slice`. Client: `client()` counters_reconcile.rs:1812-1816 = `read_client().shape(COUNTERS_RECONCILE, Background)`. Skipped on read-only borrowers, when the MV is off, and while the day backfill runs (counters_reconcile.rs:1865-1874). Heavy statements need `mint_daily::try_heavy_scan_permit` (mint_daily.rs:694; it is the refresh single-flight token so no fold-confirm scan overlaps), at most the statements that fit in the 270 s tick (`tick_has_room`, counters_reconcile.rs:1850). One day is walked chunk by chunk across ticks; one day finishes per tick (counters_reconcile.rs:1911-1930). Days: every closed UTC day once sealed (+7200 s) going back `CH_COUNTERS_RECONCILE_DAYS` (default 7), plus any day of any age whose partition watermark moved (counters_reconcile.rs header, `plan` 2011-2345).
Constants (counters_reconcile.rs): `TWIN_OVERLAP_SLOTS` = 1024 (290), `CHUNK_MAX_SECS` = 110 (296), `PLAN_MAX_SECS` = 30 (298), `DAY_PLAN_MAX_SECS` = 110 (300), `CHUNK_MAX_ROWS` = 80_000_000 (304), `CHUNK_MAX_BYTES` = 24_000_000_000 (305), `RECORD_MINT` = `~reconcile` (313), `DUST_RECORD_MINT` = `~reconcile_dust` (320), chunk width default `CH_COUNTERS_RECONCILE_CHUNK_SLOTS` 20000 (clamp 2000..=200000, header table). pulse.trades sort key in production is `slot, signature, event_index` (tables.tsv), so the SLOT chunk form is the live one; the Mints form runs only under `CH_TRADES_MINT_ORDERED=1` (`trades_mint_ordered()` branch, counters_reconcile.rs:2299-2320).
Guards: `{guard}` = `mem_guard_with_deadline_bg(N)`; `{capped}` = `capped_guard_bg(110, 80000000, 24000000000)` (trade_backfill.rs:1820-1824) = the Background pairs + `, max_rows_to_read = 80000000, max_bytes_to_read = 24000000000, read_overflow_mode = 'throw'`.
Production: 132 calls/day, 2.41M rows/call, 8577 result rows/call (per-mint result of a chunk), 42.4 GB/day, avg 3039 ms, p95 7878 ms.

#### counters_reconcile.1 partition watermark
`watermarks_sql()` counters_reconcile.rs:1308-1318; call `plan` counters_reconcile.rs:2014-2018. Every plan (once per tick while no day is running). system.parts only.
```
SELECT toUInt32OrZero(partition_id) AS day, \
                toUInt64(max(greatest(toUInt64(max_block_number), data_version))) AS wm \
         FROM system.parts \
         WHERE database = 'pulse' AND table = 'trades' AND active \
         GROUP BY partition_id {guard}
```
guard = bg(PLAN_MAX_SECS = 30).
#### counters_reconcile.2 records (this module's durable rows)
`records_sql_for(mint)` counters_reconcile.rs:1327-1334; calls counters_reconcile.rs:2031 (`records_sql()` with RECORD_MINT) and 2154 (`records_sql_for(DUST_RECORD_MINT)`, only with GLOBAL_FEES_RECONCILE on).
```
SELECT day, argMax(reason, ver) AS newest_reason, max(ver) AS newest_ver \
         FROM {PENDING_TABLE} WHERE mint = '{mint}' GROUP BY day {guard}
```
PENDING_TABLE = `pulse.mint_daily_repair_pending` (rollup_repair.rs:239). Read-before-write: its result decides which days are due (`days_due`, counters_reconcile.rs:2186-2190) and whether the baseline record is written.
#### counters_reconcile.3 ledgered days
`ledgered_days_sql()` counters_reconcile.rs:1336-1340; call counters_reconcile.rs:2085-2089.
```
SELECT day FROM pulse.mint_daily_backfill_ledger FINAL {guard}
```
Result decides `owner_of(day, cutover, ledgered)` (which writer owns a day: live MV vs backfill).
#### counters_reconcile.4 truncation refill records
`crate::truncation_refill::records_sql()` (text under TRUNCATION_REFILL below); call counters_reconcile.rs:2123-2127. Decides which days are skipped while the refill writes into them.
#### counters_reconcile.5 slot buckets (plan, slot layout)
`slot_buckets_sql(day, width)` counters_reconcile.rs:1342-1350; call counters_reconcile.rs:2316-2322 (with `query_id` option `counters-reconcile-{day}-{nonce}-plan`). guard = bg(DAY_PLAN_MAX_SECS = 110).
```
SELECT toUInt64(intDiv(slot, {width})) AS b FROM pulse.trades \
         WHERE toYYYYMMDD(block_time) = {day} GROUP BY b ORDER BY b {guard}
```
One day partition, one column. N rows (non-empty buckets): INFERRED ~11 per day (a UTC day is ~216,000 slots at 400 ms/slot, slot_ledger.rs:421-434 comments; bucket width 20,000).
#### counters_reconcile.6 day mints (plan, mint layout only)
`day_mints_sql(day)` counters_reconcile.rs:1352-1359; call counters_reconcile.rs:2306-2310.
```
SELECT mint, toUInt64(count()) AS rows FROM pulse.trades \
         WHERE toYYYYMMDD(block_time) = {day} GROUP BY mint ORDER BY mint {guard}
```
Only under `CH_TRADES_MINT_ORDERED=1`.
#### counters_reconcile.7 raw chunk, plain (slot layout)
`raw_chunk_sql(day, Chunk::Slots{lo,hi})` counters_reconcile.rs:1382-1427; call `fetch_chunk` counters_reconcile.rs:1935-1956; used when the day is neither gfee- nor high-tracked. One chunk per call, ~110 s deadline, `read_lo = lo - 1024`.
```
SELECT mint, {legs} \
                 FROM (SELECT {cols} FROM pulse.trades \
                       WHERE toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0 \
                         AND slot >= {read_lo} AND slot < {hi} \
                       ORDER BY {copy_order} \
                       LIMIT 1 BY mint, signature, event_index) \
                 WHERE slot >= {lo} \
                 GROUP BY mint {guard}
```
Here `{guard}` is `capped_guard_bg(CHUNK_MAX_SECS, CHUNK_MAX_ROWS, CHUNK_MAX_BYTES)`; `copy_order` = `COPY_ORDER_SQL` (`slot, signature, event_index, ingest_time DESC`); `cols` = `mint, slot, signature, event_index, side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue`; `legs` = `legs_projection()` (counters_reconcile.rs:1361-1372):
```
toUInt64(count()) AS trades, \
         toUInt64(countIf(side = 'buy')) AS buys, \
         toUInt64(countIf(side = 'sell')) AS sells, \
         toUInt64(sum(sol_amount_lamports)) AS vol_lamports, \
         toUInt64({FEES_SQL}) AS fees_lamports, \
         toUInt64({fp}) AS fp
```
with fp = `sum(cityHash64(signature, event_index))`. Mint-layout variant (Chunk::Mints, counters_reconcile.rs:1410-1425): `SELECT mint, {legs} FROM (SELECT {cols} FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0 AND mint >= ? AND mint <= ? ORDER BY mint, {copy_order} LIMIT 1 BY mint, signature, event_index) GROUP BY mint {guard}`.
Slot range is a primary-key range (slot is the leading sort column). INFERRED chunk size ~2M rows (a day holds ~18.4M to 21M physical rows per mint_daily.rs:1118-1123 and counters_reconcile.rs header 'one pass ... ~2.3 GiB compressed', spread over ~11 chunks), consistent with the 2.41M rows/call production average. Returns one row per mint present in the chunk (per-mint partial legs, summed in Rust across chunks: `absorb_rows`, counters_reconcile.rs:1169).
#### counters_reconcile.8 raw chunk, fee-tracked / dust / high (the live form once a day is fee-tracked)
`raw_chunk_keyed_sql(day, chunk, legs)` counters_reconcile.rs:1480-1565; calls `fetch_chunk_gfee` (counters_reconcile.rs:1958-1980, `raw_chunk_gfee_sql_with` = keyed with gfee=true, dust=run.dust_tracked, high=false) and `fetch_chunk_high` (counters_reconcile.rs:1982-2009, gfee = run.gfee_tracked, dust, high=true). Chosen per day: high_tracked > gfee_tracked > plain (counters_reconcile.rs:1893-1908). Text:
```
SELECT mint, {leg_cols}, \
                {gfee_out} AS gfee_lamports, \
                {unstamped_out} AS gfee_unstamped_rows, \
                {dust_out} AS gfee_dust_rows{high_out} \
         FROM (SELECT k_mint AS mint, signature, event_index, k_slot AS slot, \
                      tupleElement(k_pick, 1) AS side, \
                      tupleElement(k_pick, 2) AS sol_amount_lamports, \
                      tupleElement(k_pick, 3) AS fee_lamports, \
                      tupleElement(k_pick, 4) AS creator_fee_lamports, \
                      tupleElement(k_pick, 5) AS venue{gfee_mid}{dust_mid}{high_mid} \
               FROM (SELECT mint AS k_mint, signature, event_index, \
                            min(slot) AS k_slot, \
                            argMin((side, sol_amount_lamports, fee_lamports, \
                                    creator_fee_lamports, venue), {copy_key}) AS k_pick\
                            {gfee_inner}{dust_inner}{high_inner} \
                     FROM {source} \
                     GROUP BY k_mint, signature, event_index)) \
         {owned}GROUP BY mint {guard}
```
Substitutions: `leg_cols` = `legs_projection()` (above); `copy_key` = `COPY_KEY_SQL`; gfee on: `gfee_out` = `toUInt64(sum(k_gfee))`, `unstamped_out` = `toUInt64(sum(k_unstamped))`, `gfee_mid` = `, k_gfee, k_unstamped`, `gfee_inner` = `, {KEY_GFEE_SQL} AS k_gfee, {KEY_UNSTAMPED_SQL} AS k_unstamped`; gfee off: `toUInt64(0)`, `toUInt64(0)`, empty, empty. dust on: `dust_out` = `toUInt64(sum(k_dust))`, `dust_mid` = `, k_dust`, `dust_inner` = `, {KEY_DUST_SQL} AS k_dust`, else `toUInt64(0)`. high on: `high_out` = `, toFloat64(max(k_high)) AS high`, `high_mid` = `, k_high`, `high_inner` = `, {ath_daily_high::key_high_sql()} AS k_high` where key_high_sql = `toFloat64(maxIf(greatest(open_price, price_sol), is_wash_dust = 0 AND isFinite(price_sol) AND price_sol > 0 AND ohlc_eligible AND NOT {sentinel_peak_sql(greatest(open_price, price_sol))}))` (ath_daily_high.rs:157-163). Slot chunk: `window` = `AND slot >= {lo-1024} AND slot < {hi+1024}`, `owned` = `WHERE slot >= {lo} AND slot < {hi} `; Mint chunk: `window` = `AND mint >= ? AND mint <= ?`, `owned` empty. `source`: high off = `pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0 {window}`; high on = `(SELECT *, ingest_time, {priced} FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0 {window})` with `priced` = `ath_daily_high::priced_columns_sql()` (see rollup_repair.8). `{guard}` = capped_guard_bg(110, 80M rows, 24 GB). NOTE the high form selects `*` of pulse.trades (every column) plus the candle price fragments.
Group by (mint, signature, event_index); per-mint output; the window is 1024 slots wider on each side than the owned range.
#### counters_reconcile.9 rollup day read (the compared side)
`rollup_day_sql(iso, fp_tracked)` counters_reconcile.rs:1636-1652, `rollup_day_gfee_sql_with(iso, fp_tracked, dust)` 1611-1634, `rollup_day_high_sql(iso, fp_tracked, gfee, dust)` 1570-1601; call `finish_day` counters_reconcile.rs:2394-2432 once per day after all chunks. guard = bg(CHUNK_MAX_SECS = 110).
Plain:
```
SELECT mint, toUInt64(sum(trades)) AS trades, toUInt64(sum(buys)) AS buys, \
                toUInt64(sum(sells)) AS sells, toUInt64(sum(vol_lamports)) AS vol_lamports, \
                toUInt64(sum(fees_lamports)) AS fees_lamports, {fp} AS fp \
         FROM pulse.mint_daily WHERE day = toDate('{iso}') GROUP BY mint {guard}
```
Fee-tracked: same plus `toUInt64(sum(gfee_lamports)) AS gfee_lamports, toUInt64(sum(gfee_unstamped_rows)) AS gfee_unstamped_rows, {dust} AS gfee_dust_rows` after `{fp} AS fp`. High-tracked: adds `{gfee_sum} AS gfee_lamports, {unstamped_sum} AS gfee_unstamped_rows, {dust} AS gfee_dust_rows, toFloat64(max(high)) AS high` (same FROM/GROUP BY). `fp` = `toUInt64(sum(fp))` when tracked else `toUInt64(0)`. All rows of the day in pulse.mint_daily (~one row per mint traded that day, tens of thousands; INFERRED from rollup_repair.rs comment "78,328 measured 2026-09-18" mints per prod day).
Application-side comparison: the per-mint maps from raw chunks (counters_reconcile.7/8) and rollup (counters_reconcile.9) are joined in Rust (`compare_day*`, counters_reconcile.rs:1235-1295, full outer join; a mint on one side only is a mismatch).
#### counters_reconcile.10 cost accounting
`read_bytes_sql(prefix, since)` counters_reconcile.rs:1654-1664; call `account_cost` counters_reconcile.rs:2775-2778 (60 s after a pass, `COST_READ_DELAY_SECS` line 351). Reads `system.query_log`.
```
SELECT toUInt64(sum(read_bytes)) FROM system.query_log \
         WHERE event_date >= toDate(toDateTime({since_unix})) \
           AND event_time >= toDateTime({since_unix}) \
           AND type IN ('QueryFinish', 'ExceptionWhileProcessing') \
           AND startsWith(query_id, '{prefix}') {guard}
```
#### counters_reconcile.11 INSERT (not read)
`write_record_for` counters_reconcile.rs:2733-2765: INSERT of a `LedgerRow` into `pulse.mint_daily_repair_pending` (via `rollup_repair::insert_ledger_logged` or `insert::<LedgerRow>`), shape COUNTERS_RECONCILE Writer.
Other reads performed with this client but owned by other modules: `mint_daily_backfill::fetch_baked_cutover` (system.tables DDL read, counters_reconcile.rs:2111), `mint_daily_fp::fp_tracked` (2290s), `global_fees::gfee_tracked`, `gfee_dust_tracked`, `deployed`, `refresh_view`, `ath_daily_high::high_tracked` (these use their own `ch` argument; shape depends on client passed, here the COUNTERS_RECONCILE client: their SELECT text is listed under GLOBAL_FEES_FOLD and FOLD_CONFIRM only where it lives in this slice).

### slot_ledger   (Background; client-level shape)
Feature: internal J1 slot audit: compares per-slot expected rows (`pulse.slot_expected`, written by the ingest ring) against rows landed in `pulse.trades`, writes breaks to `pulse.ingest_breaks`, re-judges open breaks and routes the real remainder to the gap queue. Not user facing.
Trigger: `start_slot_audit()` (slot_ledger.rs:3200-3232) spawns a loop on `tokio::time::interval(AUDIT_INTERVAL)` = 300 s (slot_ledger.rs:421); each tick runs `audit_pass` (slot_ledger.rs:3299-3335). Client `audit_client()` slot_ledger.rs:3234-3245 (`.shape(shape::SLOT_LEDGER, Lane::Background)` at 3243); every read below uses this client. Guard for all: `mem_guard_for_with_deadline(AUDIT_QUERY_MEM_BYTES = 256 MiB, AUDIT_QUERY_MAX_SECS = 30)` (slot_ledger.rs:462-465), a Background guard. `AUDIT_SETTLE` = 300 s (426), `AUDIT_MAX_SPAN_SLOTS` = 4000 (434).
Per pass (slot_ledger.rs:3299-3335): settled_max (banded read, full scan only if empty) -> live arm `judge_window` (expected + landed [+ written_off]) -> shortfall arm -> re-judge arm (two cursors, recent and backlog, each one bounded step) -> backfill sweep step (one 4000-slot window per pass down to the ledger floor, resumed after restart: first pass reads `settled_min`). Production: 867 calls/day, 222,693 rows/call avg, 3133.8 result rows/call, 20.5 GB/day, avg 173 ms, p95 1664 ms.
Application-side joins: expected (slot_expected) and landed (trades) are two reads folded in Rust by slot (`fold_audit`, slot_ledger.rs:3071; `judge_window` slot_ledger.rs:3419-3470).
#### slot_ledger.1 expected leg
`expected_sql(from, to)` slot_ledger.rs:2620-2636; calls slot_ledger.rs:3433 (judge_window), 4076 (shortfall chunks). Window <= 4000 slots.
```
SELECT slot, \
         toUInt64(max(expected_txs)) AS expected_txs, \
         toUInt64(max(expected_rows)) AS expected_rows, \
         toUInt64(max(committed_rows)) AS committed_rows \
         FROM pulse.slot_expected \
         WHERE slot >= {from} AND slot <= {to} \
         GROUP BY slot \
         {guard}
```
Table pulse.slot_expected (sort key slot, writer_epoch; ReplacingMergeTree(flushed_at)); max() instead of FINAL. N rows (<=4000).
#### slot_ledger.2 landed leg (the heavy one)
`landed_sql(source, from, to)` slot_ledger.rs:2651-2666; calls slot_ledger.rs:3437 (live and backfill arms), 3873 (re-judge step), 4080 (shortfall chunks); `source` = `landed_source(from)` -> `trades_recent::route_slot_window(F5SlotLanded, from)` (slot_ledger.rs:2670-2676): `pulse.trades_recent` under `CH_TRADES_RECENT_READ=1` for windows in the last ~2.5 days else `pulse.trades`.
```
SELECT slot, toUInt64(count(DISTINCT (signature, event_index))) AS landed \
         FROM {table} \
         WHERE slot >= {from} AND slot <= {to} \
         GROUP BY slot \
         {guard}
```
Slot range read in the slot-first sort key of pulse.trades; replacement-key distinct count, no FINAL. N rows (<=4000). Catalogue F5 per comment slot_ledger.rs:2645-2649.
#### slot_ledger.3 settled frontier, banded
`settled_max_banded_sql(settle_secs)` slot_ledger.rs:2719-2733; call `settled_max` slot_ledger.rs:2741-2754 (every pass).
```
SELECT max(slot) FROM pulse.slot_expected \
         WHERE slot >= (SELECT max(slot) FROM pulse.slot_expected) - {SETTLED_MAX_BAND_SLOTS} \
           AND flushed_at <= now() - INTERVAL {settle_secs} SECOND \
           AND flushed_at >= now() - INTERVAL {settle_secs} SECOND - INTERVAL 1 DAY \
         {guard}
```
SETTLED_MAX_BAND_SLOTS = 20000 (slot_ledger.rs:2704). One row. Read-before-write: result is the audit window top and decides all later windows.
#### slot_ledger.4 settled frontier, full scan fallback
`settled_max_sql(settle_secs)` slot_ledger.rs:2685-2695; call slot_ledger.rs:2750 only when the banded read returns 0.
```
SELECT max(slot) FROM pulse.slot_expected \
         WHERE flushed_at <= now() - INTERVAL {settle_secs} SECOND \
         {guard}
```
#### slot_ledger.5 settled floor (first pass after boot)
`settled_min_sql(settle_secs)` slot_ledger.rs:2764-2775; call `seed_audit_cursors` slot_ledger.rs:3404-3407.
```
SELECT min(slot) FROM pulse.slot_expected \
         WHERE flushed_at <= now() - INTERVAL {settle_secs} SECOND \
         {guard}
```
#### slot_ledger.6 written-off breaks
`written_off_breaks_sql(from, to)` slot_ledger.rs:3766-3774; call `judge_window` slot_ledger.rs:3449-3453, only when the window produced breaks.
```
SELECT slot_from FROM pulse.ingest_breaks FINAL \
         WHERE kind = '{BREAK_KIND_SLOT_MISSING}' AND status = '{BREAK_STATUS_WRITTEN_OFF}' \
         AND slot_from BETWEEN {from} AND {to} {}
```
`{}` = `rejudge_guard()` (slot_ledger.rs:3731-3733, same guard as above). kind = `slot_missing_rows`.
#### slot_ledger.7 re-judge: next open break
`next_open_break_sql(next, ceil)` slot_ledger.rs:3734-3741; call `rejudge_step` slot_ledger.rs:3860-3864 (two steps per pass: recent and backlog cursors, slot_ledger.rs:3530-3560).
```
SELECT min(slot_from) FROM pulse.ingest_breaks FINAL \
         WHERE kind = '{BREAK_KIND_SLOT_MISSING}' AND status = '{BREAK_STATUS_OPEN}' \
         AND slot_from BETWEEN {next} AND {ceil} {}
```
#### slot_ledger.8 re-judge: open breaks of one window
`open_breaks_sql(from, to)` slot_ledger.rs:3743-3750; call slot_ledger.rs:3868-3872.
```
SELECT slot_from, slot_to, expected, landed, detail FROM pulse.ingest_breaks FINAL \
         WHERE kind = '{BREAK_KIND_SLOT_MISSING}' AND status = '{BREAK_STATUS_OPEN}' \
         AND slot_from BETWEEN {from} AND {to} ORDER BY slot_from LIMIT {REJUDGE_MAX_BREAKS} {}
```
REJUDGE_MAX_BREAKS = 4000 (slot_ledger.rs:3540). Followed by `landed_sql` (slot_ledger.2) over the same window (slot_ledger.rs:3873).
#### slot_ledger.9 re-judge: heal ranges
`heal_ranges_sql(from, to)` slot_ledger.rs:3753-3764; call slot_ledger.rs:3881-3885.
```
SELECT kind, slot_from, slot_to, detail FROM pulse.ingest_breaks FINAL \
         WHERE kind IN ('{}', '{}') AND status = '{BREAK_STATUS_RESOLVED}' \
         AND slot_to >= {from} AND slot_from <= {to} {}
```
kinds = `gap_queue::BREAK_KIND_GAP_QUEUE`, `restart_gap::BREAK_KIND_RESTART_GAP`.
#### slot_ledger.10 shortfall arm: open shortfalls
`short_open_sql(settle_secs)` slot_ledger.rs:2799-2830; call `fetch_open_shortfalls` slot_ledger.rs:4049-4052 (every pass, from `judge_shortfalls`). SQL JOIN (LEFT JOIN of two aggregated subqueries on slot).
```
SELECT s.slot AS slot_from, toUInt64(s.notes_at_max) AS notes, \
                s.max_version AS version \
         FROM ( \
           SELECT slot, argMax(notes, version) AS notes_at_max, \
                  max(version) AS max_version, \
                  max(updated_at) AS updated_at_max \
           FROM pulse.slot_shortfall GROUP BY slot \
         ) AS s \
         LEFT JOIN ( \
           SELECT slot, argMax(judged_version, judged_at) AS judged_at_max \
           FROM pulse.slot_shortfall_judged GROUP BY slot \
         ) AS j ON s.slot = j.slot \
         WHERE s.max_version > j.judged_at_max \
         AND s.updated_at_max <= now64(3) - INTERVAL {settle_secs} SECOND \
         ORDER BY s.slot \
         LIMIT {MAX_SHORTFALL_SLOTS} \
         {guard}
```
MAX_SHORTFALL_SLOTS = 4096 (slot_ledger.rs:375). Reads whole pulse.slot_shortfall and pulse.slot_shortfall_judged (both small).
Writes (not reads): `pulse.ingest_breaks` (write_breaks slot_ledger.rs:3965-3983, shape arg SLOT_LEDGER at 3975), `pulse.slot_shortfall`, `pulse.slot_shortfall_judged`.
Read-before-write: slot_ledger.8 and 9 decide which open breaks to flip resolved/written_off/route (rewritten rows) and which ranges to enqueue with `gap_queue::write_open_range` (slot_ledger.rs:3896ff).

### trades_insert / trades_fold / transfers_insert   (writers, persistence/clickhouse.rs)
Declared at persistence/clickhouse.rs:9741-9755 (`lane_comment`): the three ids are the `log_comment` of the batch writer's INSERT statements (Lane::Writer), chosen as `(fold, table)`: fold = Some -> TRADES_FOLD; table `trades` -> TRADES_INSERT; table `transfers` -> TRANSFERS_INSERT; else PERSIST_INSERT. The `lane_comment` call sites are persistence/clickhouse.rs:3612 (old-partition raw insert), 3886 (`old_lane_log_comment(&sealed.rows, Some("mint_daily"))`, the write-time mint_daily fold through `mint_daily_fold::insert_fold`, which INSERTs the committed pre-cutover rows into the backfill staging Null table `pulse.mint_daily_backfill_null`, whose MVs `mint_daily_backfill_mv` and `mint_daily_gfee_backfill_mv` fold them; tables.tsv) and 9777 (live insert). These are INSERTs of row data (no SELECT, no read of pulse), so nothing for the SELECT inventory. The MV bodies that run inside these inserts (mint_daily_mv, mint_daily_gfee_mv, trader_pnl_daily_mv, candles MVs, ...) are server-side and are not application SELECTs.

### fold_confirm   (Background reads; Writer inserts of its ledger rows)
Feature: internal, the mint_daily "completeness gate" confirmation (gate decides whether the `pulse.mint_daily` rollup may answer card counters / history reads) and the writer's write-time auto-ledger. Not a user feature itself; its verdict gates user-facing reads (INFERRED from `RollupAnswer`, `RollupAnswer` at mint_daily.rs:2576 wraps every rollup read with Served / Zero / Unavailable and the comment at mint_daily.rs:2517-2521 says the caller runs its raw read only when `permits_raw_read` allows; no named user feature in this file).
Trigger: the gate observer loop `start_mint_daily_gate_observer` (mint_daily.rs:2479-2515) every `GATE_OBSERVER_INTERVAL` = 270 s (mint_daily.rs:2416): `refresh_verdict` (mint_daily.rs:2300) -> `derive_verdict` -> `fetch_fold_gaps_confirmed` (mint_daily.rs:1788ff). Also `hydrate_fold_confirmed` (boot, retried each tick until it succeeds, mint_daily.rs:1612ff) and `flush_pending_persist` (each tick). The observer's own client is `read_client().shape(GATE_SCREEN, Background)` (mint_daily.rs:2457-2459) but these statements override the shape to FOLD_CONFIRM. Single-flight `RefreshFlight` (mint_daily.rs:660ff). Production: 323 calls/day, 17.99M rows/call, 545 result rows/call, 63.3 GB/day (INFERRED: the dominant call is #1 below, ~one per 270 s tick = 320/day, reading ~18.4M rows of pulse.mint_daily per tables.tsv).
Guard of #1: `ch_mem_guard()` (trade_backfill.rs:1394) = the shared Background guard at the shared default deadline `ch_query_max_secs()`; #2 uses `mem_guard_with_deadline_bg(FOLD_CONFIRM_MAX_SECS = 240)` (mint_daily.rs:820).
#### fold_confirm.1 screen candidates (every tick)
`fold_candidates_sql(cutover, today)` mint_daily.rs:1044-1070; call mint_daily.rs:1788-1793 (shape at 1788).
```
SELECT d, \
                toUInt8(ledgered) AS ledgered, \
                toUInt64(rollup_rows) AS rollup_rows, \
                toUInt64(raw_rows) AS raw_rows \
         FROM (SELECT p.d AS d, \
                      p.raw_rows AS raw_rows, \
                      ifNull(r.rollup_rows, 0) AS rollup_rows, \
                      p.d IN (SELECT day FROM pulse.mint_daily_backfill_ledger FINAL) \
                        AS ledgered \
               FROM (SELECT toUInt32OrZero(partition_id) AS d, \
                            toUInt64(sum(rows)) AS raw_rows \
                     FROM system.parts \
                     WHERE database = 'pulse' AND table = 'trades' AND active \
                     GROUP BY d HAVING d > 0 AND raw_rows > 0) AS p \
               LEFT JOIN (SELECT toUInt32(toYYYYMMDD(day)) AS d, \
                                 toUInt64(sum(trades)) AS rollup_rows \
                            FROM pulse.mint_daily GROUP BY d) AS r USING (d)) \
         WHERE d < {today} AND ((d >= {cutover}) OR ledgered) \
         ORDER BY rollup_rows * 100 / raw_rows ASC {mem_guard}
```
SQL JOIN: system.parts subquery LEFT JOIN pulse.mint_daily day aggregate (USING d); IN-subquery on `pulse.mint_daily_backfill_ledger FINAL`. Reads the `day` and `trades` columns of ALL of pulse.mint_daily (no WHERE on the rollup subquery; table has no TTL, 18.4M rows in tables.tsv). N rows (one per retained day, ~545 on average per the production result size). `cutover` from `mint_daily_backfill::fetch_baked_cutover` (system.tables DDL read). Comment mint_daily.rs:1631-1635 states the aggregate is run once per refresh because a second GROUP BY doubled the cost.
#### fold_confirm.2 confirm / audit scan (heavy, one day per tick at most)
`dedup_rows_sql(days)` mint_daily.rs:1141-1157; call mint_daily.rs:1901-1906. `FOLD_CONFIRM_MAX_DAYS` = 1 (mint_daily.rs:806): one suspect day, or one audit day, per probe; only days whose cached physical count is stale (`confirmation_is_fresh`) are scanned (mint_daily.rs:1861-1880), so settled days are scanned once per process (cache `FOLD_CONFIRMED`, durable twin `pulse.mint_daily_confirmed`).
```
SELECT toUInt32(toYYYYMMDD(block_time)) AS d, \
                toUInt64(count()) AS deduped_rows \
         FROM pulse.trades FINAL \
         WHERE ohlc_side_pool = 0 AND toYYYYMMDD(block_time) IN ({list}) \
         GROUP BY d {mem_guard}
```
Uses FINAL. One day partition (~18.4M rows; comment mint_daily.rs:1118-1123: 3.7 s / 71 MiB on a clean day, 18.1 s / 207 MiB worst). One row.
#### fold_confirm.3 hydrate (boot)
`hydrate_confirmed_sql()` mint_daily.rs:1530-1532; call mint_daily.rs:1624-1628.
```
SELECT day, physical_rows, deduped_rows FROM {CONFIRMED_TABLE} FINAL
```
CONFIRMED_TABLE = `pulse.mint_daily_confirmed` (mint_daily.rs:1482). Runs once per boot (and every tick until it succeeds).
#### fold_confirm.4 persist confirmations (INSERT, Writer)
`persist_confirmed_sql(rows)` mint_daily.rs:1539-1556, sent by `send_confirmed` mint_daily.rs:1687-1700 (via ch_wal `insert_outside` when active, else query execute at 1698): `INSERT INTO {CONFIRMED_TABLE} (day, physical_rows, deduped_rows, confirmed_at) VALUES {values}`.
#### fold_confirm.5 writer auto-ledger probes (mint_daily_fold.rs)
After a write-time fold into a pre-cutover day that is not ledgered, `maybe_auto_ledger(client, day)` (mint_daily_fold.rs:520, called from persistence/clickhouse.rs:3916 `mint_daily_fold::maybe_auto_ledger(client, partition_key)`) spawns `auto_ledger_day` (mint_daily_fold.rs:546-625) once per day at a time. Per-statement via `fetch_u64` (mint_daily_fold.rs:502-516, shape FOLD_CONFIRM Background at 505):
 - `ledger_has_day_sql(day)` (mint_daily_backfill.rs:559-564): `SELECT toUInt64(count()) AS n FROM pulse.mint_daily_backfill_ledger FINAL WHERE day = {day}`
 - `partition_rows_sql(day)` (mint_daily_fold.rs:471-477): `SELECT toUInt64(sum(rows)) FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '{day}'`
 - only if the partition has <= `AUTO_LEDGER_MAX_ROWS` = 1,000,000 physical rows (mint_daily_fold.rs:116): `rollup_day_trades_sql(iso)` (483-488): `SELECT toUInt64(sum(trades)) FROM pulse.mint_daily WHERE day = toDate('{iso}') {guard}` and `raw_day_dedup_sql(day)` (494-500): `SELECT toUInt64(count()) FROM pulse.trades FINAL WHERE ohlc_side_pool = 0 AND toYYYYMMDD(block_time) = {day} {guard}`; guard = `mem_guard_with_deadline_bg(AUTO_LEDGER_PROBE_SECS = 30)` (mint_daily_fold.rs:131).
 - If rollup == deduplicated raw: `ledger_insert_sql(day)` = `INSERT INTO pulse.mint_daily_backfill_ledger (day, done_at) SELECT {day}, now()` (mint_daily_backfill.rs:549-551; the SELECT reads no table), shape FOLD_CONFIRM Writer at mint_daily_fold.rs:576.
Read-before-write: rollup and raw reads decide whether the ledger row is written (mint_daily_fold.rs:555-585). Frequency: per pre-cutover day that receives a folded chunk and has no ledger row; INFERRED rare (old partitions).
Application-side joins: `fold_candidates` result (screen) selects the days fed to `dedup_rows_sql` (day list inlined).

### fold_proof_probe   (shape declared; call sites in fold_proof.rs)
Call sites: fold_proof.rs:208, 480, 1212, 1234, 1359, 1370, 1441.
Feature: internal writer-side proof that every `pulse.trades` INSERT was folded by every materialized view (TRE-6190). Lane Writer. Reads only server metadata plus one ledger read; no pulse data scan.
Trigger and frequency: `pre_probe(client)` before each trades/transfers insert (persistence/clickhouse.rs:3653, 3764, 3785, 23745, 23866, 23881, 23965; ch_wal.rs:2889, 3022) reuses a probe younger than `PRE_PROBE_MAX_AGE` = 10 s (fold_proof.rs:95), else runs `probe`; a post-probe after each OK insert (`POST_PROBE_BUDGET` 15 s); `start_monitor` loop every `TARGETS_MAX_AGE` = 600 s (fold_proof.rs:105, `start_monitor` 649); `redrive_safe` only on a re-drive.
#### fold_proof_probe.1 server probe
`PROBE_SQL` fold_proof.rs:151-156; call `probe` fold_proof.rs:205-210 (shape at 208). No table in `pulse`.
```
SELECT toUInt64(uptime()) AS uptime_s, \
     (SELECT count() FROM system.asynchronous_loader \
      WHERE status = 'PENDING' AND job LIKE '% pulse.%') AS pending_loads, \
     toUInt8((SELECT count() FROM system.server_settings \
      WHERE name = 'async_load_databases' AND value IN ('1', 'true')) > 0) AS async_load \
     SETTINGS max_execution_time = 5
```
#### fold_proof_probe.2 tables walk
`TABLES_SQL` fold_proof.rs:358-360; call `read_targets_safe` fold_proof.rs:477-481 (from `redrive_safe` and the 10-min monitor).
```
SELECT name, engine, dependencies_table, engine_full, \
     create_table_query FROM system.tables WHERE database = 'pulse' \
     SETTINGS max_execution_time = 10
```
#### fold_proof_probe.3 candles_1s_mv body (price-summary refold)
fold_proof.rs:1208-1213 (call at 1233 is the INSERT): `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'candles_1s_mv'`. Then `summary_refold_sql(body, mint, day)` fold_proof.rs:1195-1204 (INSERT...SELECT, shape at 1234):
```
INSERT INTO pulse.mint_price_summary (mint, ath_high, first_ts, last_ts) \
         SELECT mint, max(high), min(ts), max(ts) FROM ({body}) GROUP BY mint \
         SETTINGS max_execution_time = 60
```
`{body}` = the deployed `candles_1s_mv` SELECT bounded to (mint, day) by `quote_scale_repair::bounded_view_body` (reads pulse.trades for that mint-day; the body text is whatever the deployed view DDL says, not in this code; INFERRED rare, only for unproven blocks).
#### fold_proof_probe.4 marker write and read (0094 ledger)
`UNPROVEN_MARKER_SQL` fold_proof.rs:1288-1289 `INSERT INTO pulse.mint_daily_repair_pending (mint, day, reason, state, ver) VALUES (?, ?, 'fold_unproven', 2, ?)` (call fold_proof.rs:1367-1375, or ch_wal `insert_ledger_logged` at 1359 path). Read: `LAST_UNPROVEN_SQL` fold_proof.rs:1293-1295, call `hydrate_once` fold_proof.rs:1438-1443:
```
SELECT toUInt64(max(ver)) FROM \
     pulse.mint_daily_repair_pending WHERE mint = '~fold_unproven' \
     SETTINGS max_execution_time = 10
```
Frequency: `hydrate_trades_recent_guard` re-reads at most every `MARKER_REFRESH` = 60 s (fold_proof.rs:1309); invoked by `trades_recent_read_on` from the restart-gap replay (persistence/clickhouse.rs:17892) and a 24 h window read (persistence/clickhouse.rs:18959) and at monitor start (fold_proof.rs:657). Read-before-write? It decides routing of reads to `pulse.trades` vs `pulse.trades_recent` (trades_recent::distrust_until).

### zero_exact_verify
(zero_exact_verify, Background reads; Writer inserts of ledger rows)
Feature: internal safety net for the exact-zero rule (a token with no stored trade is answered from `pulse.mint_daily` without a raw read): daily verification of a sample of served zeros against `pulse.trades`, the durable trip latch, and the self-heal of a reconcile-triggered trip. Not user facing; guards the zero answers served to user reads.
Trigger: (a) `start_trip_latch` (zero_exact_verify.rs:984-1004) spawned loop reads the latch every `LATCH_REFRESH_SECS` = 300 s (zero_exact_verify.rs:216), retry on failure; (b) `observer_slice` (zero_exact_verify.rs:1735ff) in the mint_daily gate observer every 270 s (mint_daily.rs:2511 before counters_reconcile), leader only, once per sealed answer day (`SEAL_SECS` 7200, zero_exact_verify.rs:199), each read under `mint_daily::try_heavy_scan_permit`; (c) `self_heal_slice` (zero_exact_verify.rs:1243-1320) every tick but only while the zero guard is tripped or a latch is held (zero_exact_verify.rs:1243-1247 returns early otherwise). Client `client()` zero_exact_verify.rs:1722-1728 `.shape(ZERO_EXACT_VERIFY, Background)`. Small reads use `mem_guard_with_deadline_bg(SMALL_READ_MAX_SECS = 30)` (zero_exact_verify.rs:205).
#### zero_exact_verify.1 latch read
`latch_sql()` zero_exact_verify.rs:750-759; calls 921-925 (every 300 s) and 1252-1256 (self-heal ticks).
```
SELECT mint, day, argMax(reason, ver) AS newest_reason, max(ver) AS newest_ver \
         FROM {PENDING_TABLE} \
         WHERE mint IN ('{TRIP_MINT}', '{TRIP_RECONCILE_MINT}', '{TRIP_CLEAR_MINT}', \
                        '{TRIP_CLEAR_LEGACY_MINT}') \
         GROUP BY mint, day ORDER BY day {guard}
```
PENDING_TABLE = `pulse.mint_daily_repair_pending`; sentinels `~zero_trip`, `~zero_trip_reconcile`, `~zero_trip_clear`, `~zero_trip_clear_legacy` (zero_exact_verify.rs:223-238). Read-before-write: the active trip decides whether zero authority stays tripped for the process (`trip_zero_authority`, 927-940).
#### zero_exact_verify.2 unexplained findings
`unexplained_sql()` zero_exact_verify.rs:1065-1071; call 1273-1277.
```
SELECT day, max(ver) AS newest_ver FROM {PENDING_TABLE} \
         WHERE mint = '{UNEXPLAINED_MINT}' GROUP BY day ORDER BY day {guard}
```
#### zero_exact_verify.3 reconcile records for trip cause days
`recon_records_sql(days)` zero_exact_verify.rs:1109-1121; call 1298-1302. Days inlined.
```
SELECT day, argMax(reason, ver) AS newest_reason, max(ver) AS newest_ver \
         FROM {PENDING_TABLE} \
         WHERE mint = '{}' AND day IN ({list}) GROUP BY day ORDER BY day {guard}
```
`{}` = `counters_reconcile::RECORD_MINT` = `~reconcile`.
#### zero_exact_verify.4 last-run seed (boot)
zero_exact_verify.rs:1762-1769 (`seed_last_run`):
```
SELECT day, ver FROM {PENDING_TABLE} WHERE mint = '{VERIFY_MINT}' \
             ORDER BY ver DESC LIMIT 1 {guard}
```
VERIFY_MINT = `~zero_verify` (zero_exact_verify.rs:249). Once per boot (INFERRED from `seeded` state flag at 1706).
#### zero_exact_verify.5 verification read (heavy, once per day per partition read)
`verify_sql(day, n, min_slot)` zero_exact_verify.rs:1582-1597; call zero_exact_verify.rs:1887-1895 with guard as URL options `read_options()` (zero_exact_verify.rs:1599-1610: Background lane guard `READ_MAX_SECS` = 110 plus `max_rows_to_read` = 40,000,000 (line 209), `max_bytes_to_read` = 3,000,000,000 (210), `read_overflow_mode = throw`). One read per partition day needed (answer day A and A-1 for anchored mints created before A).
```
SELECT mint, \
                toInt64(toUnixTimestamp64Milli(min(greatest(block_time, ingest_time)))) AS first_ms, \
                toInt64(toUnixTimestamp64Milli(min(block_time))) AS first_block_ms, \
                toUInt64(count()) AS rows \
         FROM pulse.trades \
         WHERE toYYYYMMDD(block_time) = {day} AND ohlc_side_pool = 0{slot} AND mint IN ({marks}) \
         GROUP BY mint
```
`slot` = ` AND slot >= {min_slot}` when every mint of the read is anchored (else empty); `marks` = `?, ?, ...` (up to `SAMPLE_PER_DAY` = 200 mints, zero_exact_verify.rs:194). Columns: mint, block_time, ingest_time, ohlc_side_pool, slot. Module doc measured on prod: 18,966,238 rows / 1.18 GiB / 1.2 s for one partition day with 200 mints (zero_exact_verify.rs header "Cost"). Application-side join: the mint sample comes from the in-memory `Sampler` of served rollup zeros (not from ClickHouse). N rows (<=200). Writes: `write_record` (zero_exact_verify.rs:770-790) inserts into `pulse.mint_daily_repair_pending` under shape ZERO_EXACT_VERIFY Writer.

### trader_pnl_check
(trader_pnl_check shape `trader_pnl_check`; the section above is the heading)
Feature: internal daily exact check and fenced repair of `pulse.trader_pnl_daily` against `pulse.trades` (issue 11 R-B, TRE-7416). The rollup it protects is read by Top Traders (`TRADER_ROLLUP_READ=on`) and the pro-trader P1 lane (`PRO_TRADER_P1_FROM_ROLLUP=1`) per the manifest comments (k8s/frankfurt/apps/st-indexerd.yaml:1171-1190); the check itself is not user facing. ON in the manifest at this commit (`CH_TRADER_PNL_CHECK=1`, st-indexerd.yaml:1173).
Trigger: spawned task, `TICK` = 600 s (trader_pnl_check.rs:87), leader only, one day per tick, oldest first; days = sealed days of the last `CH_TRADER_PNL_CHECK_DAYS` (default 7) not yet checked at the partition's current watermark, plus older changed days (module doc trader_pnl_check.rs:1-60). Deadlines: `LIGHT_DEADLINE` 60 s, `HEAVY_DEADLINE` 930 s, heavy URL options `HEAVY_OPTIONS` = max_threads 2, max_insert_threads 1, max_memory_usage 2 GB, spill 500 MB, max_execution_time 900, priority 10 (trader_pnl_check.rs:97-105). Shape of every statement TRADER_PNL_CHECK; heavy are Background, light writes Writer.
Per tick (clean day): `deployed` (3 system reads, trader_pnl_check.rs:324-367), pending drain (`PNL_PENDING_SQL` read, `TRADES_ENGINE_SQL`), watermarks, records, `TRADES_ENGINE_SQL`; if a day is due: `fp_ddl` CREATE, plan (slot buckets), one raw fingerprint INSERT-SELECT per chunk, one rollup fingerprint INSERT-SELECT, one mismatch SELECT, then per nominated mint a `pnl_trader_diff_sql`.
SQL inventory (all verbatim above or below):
 - trader_pnl_check.1 `deployed`: `SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = '{LIVE_MV}'`; `SELECT name FROM system.columns WHERE database = 'pulse' AND table = '{LIVE_MV}' ORDER BY position`; `SELECT engine_full FROM system.tables WHERE database = 'pulse' AND name = '{LIVE}'` (trader_pnl_check.rs:321-367); LIVE_MV = `trader_pnl_daily_mv`, LIVE = `trader_pnl_daily` (trader_pnl_rebuild.rs:131-133).
 - trader_pnl_check.2 `watermarks_sql()` = counters_reconcile.1 (call trader_pnl_check.rs:421-428).
 - trader_pnl_check.3 records: `SELECT day, argMax(reason, ver) AS newest_reason, max(ver) AS newest_ver FROM pulse.mint_daily_repair_pending WHERE mint = ? GROUP BY day` bound `~pnl_check` (trader_pnl_check.rs:433-444).
 - trader_pnl_check.4 `TRADES_ENGINE_SQL` (settle.rs:718): `SELECT engine_full FROM system.tables WHERE database = 'pulse' AND name = 'trades'` (call trader_pnl_check.rs:488-495, 719-725).
 - trader_pnl_check.5 pending drain `PNL_PENDING_SQL` (settle.rs:779-782, call trader_pnl_check.rs:708-715): `SELECT substring(mint, 14) AS cell_mint, day FROM ( SELECT mint, day, argMax(reason, ver) AS newest FROM pulse.mint_daily_repair_pending WHERE startsWith(mint, '~pnl_rewrite:') GROUP BY mint, day) WHERE newest = 'pnl_intent' ORDER BY day DESC, cell_mint LIMIT 10000`.
 - trader_pnl_check.6 plan: `slot_buckets_sql(day, 20000)` (or `day_mints_sql(day)` under mint layout) = counters_reconcile.5/6 (trader_pnl_check.rs:531-552).
 - trader_pnl_check.7 raw fingerprints `raw_fp_sql(run, day, chunk, wide)` (trader_pnl_rebuild.rs:896-918; call trader_pnl_check.rs:560-572). INSERT...SELECT; the SELECT reads pulse.trades (deduplicated by `ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index` over a slot window `[lo-1024, hi)` inside `chunk_rows_sql`, trader_pnl_rebuild.rs:754-777, then `WHERE slot >= {lo}`):
```
INSERT INTO pulse.{FP} ({cols}) SELECT toUInt64({run}), toUInt32({day}), mint, toUInt8(0), \
         toUInt64(count()), min(toDateTime(block_time)), max(toDateTime(block_time)), {fps} \
         FROM ({view_rows_sql}) GROUP BY mint
```
   where `FP` = `trader_pnl_fp`, `fps` = per leg `sum(toUInt128(cityHash64(trader, '{tag}')) * {raw}) AS f_{tag}` (legs b, s, bl, sl, bt, st plus wide: be, se, rt, tm; trader_pnl_rebuild.rs:826-885), `view_rows_sql` (trader_pnl_rebuild.rs:779-786) = `SELECT * FROM ({chunk_rows_sql}) WHERE ohlc_side_pool = 0 AND trader != '' AND block_time >= toDateTime('2024-08-20 00:00:00', 'UTC')`, `chunk_rows_sql` slot form = `SELECT {RAW_COLS} FROM (SELECT {RAW_COLS} FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND slot >= {read_lo} AND slot < {hi}{fence} ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index) WHERE slot >= {lo}` with `RAW_COLS` (trader_pnl_rebuild.rs:194-196) = `mint, trader, side, sol_amount_lamports, token_amount_raw, block_time, token_decimals, token_decimals_known, venue, router_fee_gross_lamports, ohlc_side_pool, slot, signature, event_index`.
 - trader_pnl_check.8 rollup fingerprints `rollup_fp_sql(run, LIVE, day, day, wide)` (trader_pnl_rebuild.rs:920-950; call trader_pnl_check.rs:573-579):
```
INSERT INTO pulse.{FP} ({cols}) SELECT toUInt64({run}), toUInt32(toYYYYMMDD(day)), mint, \
         toUInt8(1), toUInt64(sum(buys) + sum(sells)), min(first_trade), max(last_trade), {fps} \
         FROM pulse.{table} \
         WHERE day >= toDate('{from}') AND day <= toDate('{to}') GROUP BY mint, day
```
   with `fps` = `sum(toUInt128(cityHash64(trader, '{tag}')) * toUInt128({col})) AS f_{tag}`. Table pulse.trader_pnl_daily (month partitions, key mint, trader, day).
 - trader_pnl_check.9 mismatch `mismatch_sql(raw_run, rollup_run, day, day, wide, MASS_CELLS+1)` (trader_pnl_rebuild.rs:952-980; call trader_pnl_check.rs:581-596; MASS_CELLS 2000):
```
SELECT mint, day FROM pulse.{FP} \
         WHERE ((run = {raw_run} AND src = 0) OR (run = {rollup_run} AND src = 1)) \
           AND day >= {from_day} AND day <= {to_day} \
         GROUP BY mint, day HAVING {cmp joined by OR} ORDER BY day, mint LIMIT {limit}
```
   with `cmp` = `sumIf(n, src = 0) != sumIf(n, src = 1)`, `minIf(ft, src = 0) != minIf(ft, src = 1)`, `maxIf(lt, src = 0) != maxIf(lt, src = 1)` and per leg `sumIf(f_{t}, src = 0) != sumIf(f_{t}, src = 1)`. Reads only the fingerprint table `pulse.trader_pnl_fp` (written moments earlier). Read-before-write within the pass: the nominated mints decide which cells get per-trader diff and rewrite.
 - trader_pnl_check.10 per-trader exact diff `pnl_trader_diff_sql(body, mint, from, until)` (settle.rs:842-912; call trader_pnl_check.rs:622-637 under `pnl_bounded`): SQL JOIN (FULL OUTER JOIN USING trader) between the deployed view body bounded to the mint-day over deduplicated pulse.trades and the stored rollup rows:
```
SELECT toUInt64(count()) FROM ( \
           SELECT trader, {cols} FROM ({body}) GROUP BY trader) AS r \
         FULL OUTER JOIN ( \
           SELECT trader, {cols} FROM {table} \
           WHERE mint IN ({mint_list}) AND day >= toDate(toDateTime({from_secs})) \
             AND day < toDate(toDateTime({until_secs})) GROUP BY trader) AS d USING trader \
         WHERE {differs} \
         SETTINGS max_execution_time = 120, join_use_nulls = 0
```
   `body` = `bounded_view_body` (quote_scale_repair.rs:772-815): the deployed view SELECT with its single `FROM pulse.trades` replaced by `FROM (SELECT * FROM pulse.trades WHERE mint IN ({mint_list}) AND block_time >= toDateTime64({from_secs}, 3, 'UTC') AND block_time < toDateTime64({until_secs}, 3, 'UTC') ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index)`; `cols` and `differs` per settle.rs:884-905; `table` = `pulse.trader_pnl_daily`.
 - writes: `fp_ddl()` CREATE TABLE IF NOT EXISTS pulse.trader_pnl_fp (Writer), `write_record` INSERT into pulse.mint_daily_repair_pending (trader_pnl_check.rs:379-394), rewrites via `pnl_rewrite_cell` (settle.rs:922-1000): intent INSERT, fenced `DELETE FROM pulse.trader_pnl_daily WHERE mint IN (..) AND day >= .. AND day < .. AND {fence} SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300` (shape REPAIR_MUTATION), fenced `INSERT INTO pulse.trader_pnl_daily ({cols}) SELECT {cols} FROM ({bounded body}) WHERE {fence} SETTINGS max_execution_time = 300` (shape REPAIR_INSERT_SELECT, settle.rs:952-960 and rebuild_insert_sql quote_scale_repair.rs:817-834), then the per-trader diff again.
 - Frequency in production: INFERRED one due day per 600 s tick at most; most ticks only the light reads. Cost not in top_shapes_7d (not a top shape).

### trader_pnl_rebuild
Feature: one-shot rebuild/switch of `pulse.trader_pnl_daily` into the wide table (issue 11 R-A). `CH_TRADER_PNL_REBUILD=1` in the manifest at this commit (st-indexerd.yaml:1171) and the manifest comments say "prod switched and verified" (st-indexerd.yaml:~1180), so in steady state the task sits in `Phase::Done` and only runs its light 30 s tick (trader_pnl_rebuild.rs:1785-1800 `TICK` = 30 s; Done branch trader_pnl_rebuild.rs:1844-1847).
Per 30 s leader tick in Done: `read_objects` = `objects_sql()` (system.tables, `SELECT name, toString(uuid) AS uuid, engine_full, comment, create_table_query FROM system.tables WHERE database = 'pulse' AND name IN ({names})`, trader_pnl_rebuild.rs:1352-1363) + `SELECT storage_policy FROM system.tables WHERE database = 'pulse' AND name = '{LIVE}'` (trader_pnl_rebuild.rs:1384-1391) (shape TRADER_PNL_REBUILD Writer lane, 1380-1392), then `seed_after_switch` (trader_pnl_rebuild.rs:2395-2425): `read_objects` again and `ledger_rows` = `SELECT day, argMax(reason, ver) AS newest FROM {PENDING} WHERE mint = ? GROUP BY day` (trader_pnl_rebuild.rs:1458-1465; PENDING = `pulse.mint_daily_repair_pending`). About 5 light reads per 30 s (INFERRED ~14k/day). Also `rollup_switched(ch, id, lane)` (trader_pnl_rebuild.rs:1396-1404) is a reusable reader of the same objects query called by readers that gate on the switch under THEIR shape (not counted here).
Heavy statements when a build is in progress (not the steady state): day plan (`slot_buckets_sql`), `backfill_chunk_sql` (trader_pnl_rebuild.rs:797-808):
```
INSERT INTO pulse.{STAGE} ({cols}) SELECT {cols} FROM ( \
           SELECT {select_list} FROM ({view_rows_sql}) GROUP BY mint, trader, day) \
         WHERE {owner_is_sql}
```
(`select_list()` trader_pnl_rebuild.rs:302-320, `view_body()` 322-331; STAGE `trader_pnl_daily_rebuild_stage`), the fingerprint INSERT-SELECTs and `mismatch_sql` (see trader_pnl_check.7-9), `window_inserts_sql`/`trades_inserts_running_sql` (system.query_log / system.processes), disk probes (`system.disks`, `system.parts`), `claim` read of `pulse.candle_repair_owner` (trader_pnl_rebuild.rs:1527-1545), `watermarks_sql`. Row counts for the not-built case are unknown (not observed in production).

### pnl_backfill   (shape PNL_BACKFILL, Background reads / Writer writes)
Feature: one-shot seeding of `pulse.trader_pnl_daily` from `pulse.trades` older than the MV cutover (migration 0019). `TRADER_PNL_BACKFILL=0` in the manifest at this commit (st-indexerd.yaml:1241-1242), so the run loop is OFF in production; two things still run: `provision_ledger_at_boot` (one DDL, Writer, trader_pnl_backfill.rs:309-345, `LEDGER_DDL`, not a SELECT) and `fetch_baked_cutover` (a SELECT called by other jobs, see below).
Trigger when enabled: `start_trader_pnl_backfill` (trader_pnl_backfill.rs:804-840) spawns `run` (trader_pnl_backfill.rs:842-1260) once per boot (one day per step with a pause `TRADER_PNL_BACKFILL_PAUSE_SECS`, parts guard `TRADER_PNL_BACKFILL_MAX_PARTS`, trader_pnl_backfill.rs:175-210).
#### pnl_backfill.1 baked cutover (called also from J9, history_integrity.rs:629)
`fetch_baked_cutover` trader_pnl_backfill.rs:698-713:
```
SELECT create_table_query FROM system.tables WHERE database = 'pulse' AND name = 'trader_pnl_daily_mv'
```
(call shape PNL_BACKFILL Background; the client passed decides lane: J9 passes the consistency client but the statement sets `.shape(PNL_BACKFILL, Background)` itself at trader_pnl_backfill.rs:704, so it is logged as pnl_backfill even when J9 calls it, once per J9 pass.)
#### pnl_backfill.2 partitions and ledger (once per run)
`TRADES_PARTITIONS_SQL` trader_pnl_backfill.rs:402-405 (call 911): `SELECT DISTINCT partition_id FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active ORDER BY partition_id`. `LEDGER_SQL` (trader_pnl_backfill.rs:413, call 928): `SELECT day FROM pulse.trader_pnl_backfill_ledger FINAL ORDER BY day`.
#### pnl_backfill.3 parts guard (before each day)
`parts_guard_sql("trader_pnl_daily")` trader_pnl_backfill.rs:418-425 via `fetch_u64`/`wait_parts_drain` (716-745): `SELECT max(c) FROM (SELECT count() AS c FROM system.parts WHERE database = 'pulse' AND table = 'trader_pnl_daily' AND active GROUP BY partition_id)`.
#### pnl_backfill.4 existing-rows probe and verification
`day_count_sql(iso)` trader_pnl_backfill.rs:452-455: `SELECT count() FROM pulse.trader_pnl_daily WHERE day = toDate('{iso}') {guard}` with guard = `ch_mem_guard()`; run before the heal and after the insert (`rows_after`, trader_pnl_backfill.rs:1176). `ledger_has_day_sql(day)` trader_pnl_backfill.rs:483-488: `SELECT toUInt64(count()) AS n FROM pulse.trader_pnl_backfill_ledger FINAL WHERE day = {day}`.
#### pnl_backfill.5 day seed (the heavy INSERT...SELECT)
`day_insert_sql(day, mem_bytes)` trader_pnl_backfill.rs:432-449, executed at trader_pnl_backfill.rs:1125 (Writer lane). The SELECT part:
```
INSERT INTO pulse.trader_pnl_backfill_null \
         (mint, trader, block_time, sol_amount_lamports, token_amount_raw, side) \
         SELECT mint, trader, block_time, sol_amount_lamports, token_amount_raw, side \
         FROM pulse.trades FINAL \
         WHERE ohlc_side_pool = 0 AND toYYYYMMDD(block_time) = {day} \
         SETTINGS max_threads = 1, max_insert_threads = 1, \
         min_insert_block_size_rows = 0, \
         min_insert_block_size_bytes = {INSERT_BLOCK_BYTES}, \
         max_bytes_before_external_group_by = {spill}, \
         max_memory_usage = {mem_bytes}, \
         max_execution_time = {DAY_INSERT_MAX_SECS}
```
INSERT_BLOCK_BYTES = 10_485_760 (trader_pnl_backfill.rs:163), DAY_INSERT_MAX_SECS = 1800 (154). FINAL read of one day partition; the Null table's MV folds into the rollup. Mutations: `day_delete_sql` `ALTER TABLE pulse.trader_pnl_daily DELETE WHERE day = toDate('{iso}') SETTINGS mutations_sync = 1` (trader_pnl_backfill.rs:461-466), `ledger_delete_sql`, `ledger_insert_sql` = `INSERT INTO pulse.trader_pnl_backfill_ledger (day, done_at) SELECT {day}, now()` (reads no table).
Read-before-write: #2 and #4 decide which days are re-seeded, healed (delete+reinsert), and ledgered.

### mint_daily_backfill   (shape MINT_DAILY_BACKFILL, Background reads / Writer writes)
Feature: one-shot seeding of `pulse.mint_daily` from `pulse.trades` older than the live MV cutover, newest day first, through a Null staging table (`pulse.mint_daily_backfill_null` + MVs `mint_daily_backfill_mv`, `mint_daily_gfee_backfill_mv`, tables.tsv). `CH_MINT_DAILY_BACKFILL=0` in the manifest at this commit (st-indexerd.yaml:1229-1230), so the run loop is OFF in production. What runs in production from this file: the helper reads below, which other jobs call, and the boot-time `provision_staging_at_boot` (mint_daily_backfill.rs:1165-1200: `ensure_staging` DDLs, the staging-pair probe, the ledger read) for the old-partition lane's write-time fold.
Trigger: `start_mint_daily_backfill` (mint_daily_backfill.rs:1204-1246) spawns `run` (mint_daily_backfill.rs:1248ff) only with the flag; helper reads are called by counters_reconcile (every plan tick, counters_reconcile.rs:2079), global_fees_fold (global_fees_fold.rs:759), rollup_repair (`deployed_ord_sql`, rollup_repair.rs:3232, once per process, cached in a OnceLock at rollup_repair.rs:3223-3240), `ensure_staging`.
#### mint_daily_backfill.1 baked cutover (the per-tick one)
`fetch_baked_cutover` mint_daily_backfill.rs:1005-1018 (shape at 1011):
```
SELECT create_table_query FROM system.tables \
             WHERE database = 'pulse' AND name = 'mint_daily_mv'
```
System table, ~once per 270 s tick from counters_reconcile plus once per global_fees_fold pass.
#### mint_daily_backfill.2 baked ordering cutover
`fetch_baked_ord_cutover` mint_daily_backfill.rs:985-1002 (shape at 991): same statement text as #1 (`... name = 'mint_daily_mv'`). Once per process via rollup_repair, and at `ensure_staging`. The returned value feeds `staging_ord_sql(cutover)` (mint_daily_backfill.rs:338-356) which is the `{ord}` of rollup_repair.6:
 - `Some(cut)`: `if(block_time >= toDateTime64('{cut}', 3, 'UTC'), {CANDLE_ORD_PACKED_SQL}, slot), event_index`  (CANDLE_ORD_PACKED_SQL text is in the terminal/candle code, not this slice)
 - `None`: `slot, event_index`.
#### mint_daily_backfill.3 staging probe, ledger read, partition list
 - `SELECT count() FROM system.tables WHERE database = 'pulse' AND name IN ('mint_daily_backfill_null', 'mint_daily_backfill_mv')` (mint_daily_backfill.rs:1135-1142 via `fetch_u64`, 799-810).
 - `LEDGER_SQL` (mint_daily_backfill.rs:463, calls 1149 and 1337): `SELECT day FROM pulse.mint_daily_backfill_ledger FINAL ORDER BY day`.
 - `TRADES_PARTITIONS_SQL` (mint_daily_backfill.rs:456, call 1321): `SELECT DISTINCT partition_id FROM system.parts WHERE database = 'pulse' AND table = 'trades' AND active ORDER BY partition_id`.
 - `parts_guard_sql("mint_daily")` (mint_daily_backfill.rs:470-476): `SELECT max(c) FROM (SELECT count() AS c FROM system.parts WHERE database = 'pulse' AND table = '{table}' AND active GROUP BY partition_id)`.
#### mint_daily_backfill.4 existing rows probe
`day_count_sql(iso)` mint_daily_backfill.rs:525-529: `SELECT count() FROM pulse.mint_daily WHERE day = toDate('{iso}') {guard}` guard = `ch_mem_guard()`. Also the post-insert count (`rows_after`).
`ledger_has_day_sql(day)` mint_daily_backfill.rs:559-564: `SELECT toUInt64(count()) AS n FROM pulse.mint_daily_backfill_ledger FINAL WHERE day = {day}` (also used by mint_daily_fold auto ledger, see fold_confirm.5).
#### mint_daily_backfill.5 day seed (the heavy INSERT...SELECT; flag-gated)
`day_insert_sql(day, mem_bytes, with_gfee)` mint_daily_backfill.rs:499-523; executed Writer at mint_daily_backfill.rs:1471-1473 region.
```
INSERT INTO pulse.mint_daily_backfill_null ({cols}) \
         SELECT {cols} \
         FROM pulse.trades FINAL \
         WHERE ohlc_side_pool = 0 AND toYYYYMMDD(block_time) = {day} \
         SETTINGS max_threads = 1, max_insert_threads = 1, \
         min_insert_block_size_rows = 0, \
         min_insert_block_size_bytes = {INSERT_BLOCK_BYTES}, \
         max_bytes_before_external_group_by = {spill}, \
         max_memory_usage = {mem_bytes}, \
         max_execution_time = {DAY_INSERT_MAX_SECS}
```
`cols` = `STAGING_COLUMNS` = `mint, block_time, slot, event_index, signature, side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue` (mint_daily_backfill.rs:488), plus with `with_gfee` the `GFEE_STAGING_COLUMNS` = `network_fee_lamports, counted_tip_lamports, router_fee_gross_lamports, fee_counted_lamports, fee_rule_version, is_wash_dust` (mint_daily_backfill.rs:496). FINAL on one day partition. Mutations: `day_delete_sql` `ALTER TABLE pulse.mint_daily DELETE WHERE day = toDate('{iso}') SETTINGS mutations_sync = 1` (mint_daily_backfill.rs:537-542); `ledger_delete_sql` and `ledger_insert_sql` (`INSERT INTO pulse.mint_daily_backfill_ledger (day, done_at) SELECT {day}, now()`, rows read none).
Read-before-write: #3 and #4 decide which days are healed (delete + re-seed), retracted from the ledger first, re-inserted, and ledgered.
Other statement shapes at call sites 1578, 1605, 1684 are Writer ledger/retraction statements (writes).


### global_fees_fold   (shape GLOBAL_FEES_FOLD, Background reads / Writer inserts) [global_fees_fold.rs and global_fees.rs]
Feature: internal, the one-time Global Fees Paid fee fold and the dust fold (TRE-6078): completes `pulse.mint_daily.gfee_lamports / gfee_unstamped_rows / gfee_dust_rows` for each sealed day by comparing raw fees under the copy rule with the rollup cells and writing fee-only delta rows (or evidence for rollup_repair). Not user facing; its output backs the Global Fees Paid card figure (INFERRED from the module name; the user feature is not named in this file).
Trigger: `global_fees_fold::start()` (global_fees_fold.rs:608-632, boot, leader and non-read-only, `CH_MINT_DAILY_MV` on) spawns a watched loop every `TICK` = 60 s (global_fees_fold.rs:85) that calls `global_fees::refresh_view` (cached 600 s, `VIEW_TTL` global_fees.rs:1462) then `slice` (global_fees_fold.rs:672-728); `TICK_BUDGET` = 150 s; off while the day backfill runs. `refresh_view` is also called by counters_reconcile.plan (counters_reconcile.rs:2143). Client `.shape(GLOBAL_FEES_FOLD, Background)` at global_fees_fold.rs:614. Per tick with no day due: `plan` (watermarks, baked cutover, view refresh). A day (fee fold, then dust fold) is read in chunks as a few heavy statements, then a rollup read, a delta insert, a re-read.
#### global_fees_fold.1 watermarks (every plan)
`watermarks_sql()` global_fees_fold.rs:205-215, call 740-744: identical text to counters_reconcile.1 with guard `mem_guard_with_deadline_bg(30)`.
#### global_fees_fold.2 plan: slot buckets / day mints
`slot_buckets_sql(day, CHUNK_SLOTS = 20000)` (global_fees_fold.rs:217-224, call 795) and `day_mints_sql(day)` (global_fees_fold.rs:226-233, call 785), identical text to counters_reconcile.5 / .6 with guard `mem_guard_with_deadline_bg(PLAN_MAX_SECS = 110)`.
#### global_fees_fold.3 raw fee chunk (heavy; slot layout)
`raw_chunk_sql(day, Chunk::Slots{lo,hi})` global_fees_fold.rs:237-268; call global_fees_fold.rs:685-690; guard `capped_guard_bg(110, 80_000_000, 24_000_000_000)`, `OVERLAP_SLOTS` 1024 (global_fees_fold.rs:80).
```
SELECT k_mint AS mint, toUInt64(sum(k_gfee)) AS gfee_lamports, \
                        toUInt64(sum(k_unstamped)) AS gfee_unstamped_rows \
                 FROM (SELECT mint AS k_mint, min(slot) AS k_slot, \
                              {kg} AS k_gfee, {ku} AS k_unstamped \
                       FROM pulse.trades \
                       WHERE toYYYYMMDD(block_time) = {day} \
                         AND ohlc_side_pool = 0 AND slot >= {read_lo} AND slot < {read_hi} \
                       GROUP BY mint, signature, event_index) \
                 WHERE k_slot >= {lo} AND k_slot < {hi} \
                 GROUP BY k_mint {guard}
```
`kg` = `global_fees::KEY_GFEE_SQL`, `ku` = `KEY_UNSTAMPED_SQL` (see rollup_repair fragments). Mint layout: `SELECT k_mint AS mint, toUInt64(sum(k_gfee)) AS gfee_lamports, toUInt64(sum(k_unstamped)) AS gfee_unstamped_rows FROM (SELECT mint AS k_mint, {kg} AS k_gfee, {ku} AS k_unstamped FROM pulse.trades WHERE toYYYYMMDD(block_time) = {day} AND mint >= ? AND mint <= ? AND ohlc_side_pool = 0 GROUP BY mint, signature, event_index) GROUP BY k_mint {guard}`.
#### global_fees_fold.4 raw dust chunk (heavy; dust fold)
`raw_dust_chunk_sql` global_fees_fold.rs:289-318 (same call site by `FoldKind::Dust`, global_fees_fold.rs:681-684):
```
SELECT k_mint AS mint, toUInt64(sum(k_dust)) AS gfee_dust_rows \
                 FROM (SELECT mint AS k_mint, min(slot) AS k_slot, {kd} AS k_dust \
                       FROM pulse.trades \
                       WHERE toYYYYMMDD(block_time) = {day} \
                         AND ohlc_side_pool = 0 AND slot >= {read_lo} AND slot < {read_hi} \
                       GROUP BY mint, signature, event_index) \
                 WHERE k_slot >= {lo} AND k_slot < {hi} \
                 GROUP BY k_mint HAVING sum(k_dust) > 0 {guard}
```
`kd` = `KEY_DUST_SQL`. Mint layout variant analogous (`... AND mint >= ? AND mint <= ? ... GROUP BY k_mint HAVING sum(k_dust) > 0`).
#### global_fees_fold.5 rollup cells of the day
`rollup_day_sql(iso)` global_fees_fold.rs:272-283, call `read_cells` global_fees_fold.rs:830-836 (twice per fee day: before and after the delta, "re-read the cells and compare again"):
```
SELECT mint, toUInt64(sum(gfee_lamports)) AS gfee_lamports, \
                toUInt64(sum(gfee_unstamped_rows)) AS gfee_unstamped_rows, \
                toUInt64(min(min_slot)) AS min_slot, toUInt64(max(max_slot)) AS max_slot, \
                toUInt64(sum(trades)) AS trades \
         FROM pulse.mint_daily WHERE day = toDate('{iso}') GROUP BY mint {guard}
```
`rollup_dust_day_sql(iso)` (global_fees_fold.rs:320-331, call 965-969): `SELECT mint, toUInt64(sum(gfee_dust_rows)) AS gfee_dust_rows, toUInt64(min(min_slot)) AS min_slot, toUInt64(max(max_slot)) AS max_slot, toUInt64(sum(trades)) AS trades FROM pulse.mint_daily WHERE day = toDate('{iso}') GROUP BY mint {guard}`.
Application-side join: raw per-mint map (#3/#4) vs cell per-mint map (#5) compared in Rust (`FoldAction`, global_fees.rs); the delta rows written (`FeeOnlyRow` / `DustOnlyRow`) are INSERTs into `pulse.mint_daily` (global_fees_fold.rs:840-880, 983-1003). Read-before-write: yes, the cell read decides the delta.
#### global_fees_fold.6 fold view records (every 600 s)
`records_sql()` global_fees.rs:1591-1601, call `refresh_view` global_fees.rs:1665-1669:
```
SELECT mint, day, argMax(reason, ver) AS newest_reason FROM {PENDING_TABLE} \
         WHERE mint IN ('{MV_RECORD_MINT}', '{FOLD_RECORD_MINT}', '{REFILL_RECORD_MINT}', \
                        '{DUST_MV_RECORD_MINT}', '{DUST_FOLD_RECORD_MINT}') \
         AND state = {RECORD_STATE} \
         GROUP BY mint, day {guard}
```
guard bg(30). Sentinels `~gfee_mv`, `~gfeefold`, `~gfee_refill`, `~gfee_dust_mv`, `~gfee_dust_fold` (INFERRED from the module docs, global_fees_fold.rs:11, global_fees.rs header; constants not re-read).
#### global_fees_fold.7 cutover day (log-cap cutover resolution)
`cutover_day_sql(slot)` global_fees.rs:1519-1531, call `resolve_cutover_day` global_fees.rs:1546-1551 (only when `venue::truncation_recovery_cutover()` is set and not yet resolved; cached forever once found):
```
SELECT toYYYYMMDD(block_time) AS day FROM pulse.trades \
         WHERE slot >= {slot} \
         AND block_time >= {pin} - INTERVAL 1 HOUR \
         AND block_time < {pin} + INTERVAL 1 DAY \
         ORDER BY slot LIMIT 1 {guard}
```
`pin` = `(SELECT min(pinned_at) FROM pulse.ingest_pins WHERE name = 'truncation_recovery_from_slot')`. SQL subquery on `pulse.ingest_pins`.
Also under this shape: `write_record` global_fees.rs:1205-1229 (Writer INSERT into `pulse.mint_daily_repair_pending`). The deployed-state probes `COLUMNS_PROBE_SQL` and the `mint_daily_gfee_mv` DDL read (global_fees.rs:973-995) carry shape SCHEMA_GATE (not this slice).

### truncation_refill
(truncation_refill, shape TRUNCATION_REFILL)
Feature: one-shot refill of pump.fun / PumpSwap trades the 10,000-byte log cap cut before the CPI-recovery cutover (TRE-6078). Internal; adds missing rows to `pulse.trades` by signature via RPC `getTransaction`. `TRUNCATION_REFILL=0` ("PAUSED, Anand 2026-10-16", st-indexerd.yaml:1329-1341 region) at this commit, so the task does not start in production (`start` returns None, truncation_refill.rs:1640-1700). Its `records_sql` is nevertheless called by counters_reconcile (counters_reconcile.4, under the COUNTERS_RECONCILE shape).
Trigger when enabled: `start` (truncation_refill.rs:1640ff) spawns a lane that takes the next due day from `read_records` then walks it newest first in `CHUNK_SLOTS` = 54,000-slot chunks (truncation_refill.rs:158); guards `capped_guard_bg(READ_MAX_SECS 110, READ_MAX_ROWS 30,000,000, READ_MAX_BYTES 4,000,000,000)` (truncation_refill.rs:168-170).
#### truncation_refill.1 records
`records_sql()` truncation_refill.rs:794-801; call `read_records` truncation_refill.rs:1861-1871 (also from counters_reconcile). guard bg(PLAN_MAX_SECS = 30, line 172):
```
SELECT day, argMax(reason, ver) AS newest_reason FROM {PENDING_TABLE} \
         WHERE mint = '{RECORD_MINT}' AND state = {RECORD_STATE} GROUP BY day {guard}
```
RECORD_MINT = `global_fees::REFILL_RECORD_MINT` (truncation_refill.rs:221).
#### truncation_refill.2 day bounds
`day_bounds_sql(day)` truncation_refill.rs:840-847, call `day_bounds` truncation_refill.rs:1898-1907:
```
SELECT min(slot) AS lo, max(slot) AS hi, count() AS n FROM pulse.trades \
         WHERE _partition_id = '{day}' {guard}
```
guard = bg(READ_MAX_SECS = 110). One row; day partition metadata plus slot column.
#### truncation_refill.3 chunk rows (candidates, pre-write re-read, verification)
`chunk_rows_sql(day, lo, hi)` truncation_refill.rs:855-877; call `read_chunk` truncation_refill.rs:1909-1928. Three reads per chunk (candidates, pre-write re-read, and verification after `VERIFY_DELAY` 420 s). No FINAL.
```
SELECT signature, slot, event_index, mint, trader, side, venue, \
                sol_amount_lamports, token_amount_raw, quote_mint, quote_amount_raw, \
                toUInt8(_partition_id = '{day}' AND slot >= {lo} AND slot < {hi}) AS owned \
         FROM pulse.trades \
         WHERE _partition_id IN ({parts}) AND slot >= {read_lo} AND slot < {read_hi} \
           AND signature IN ( \
             SELECT signature FROM pulse.trades \
             WHERE _partition_id = '{day}' AND slot >= {lo} AND slot < {hi} \
               AND venue = '{PUMP_VENUE}' \
             GROUP BY signature \
             HAVING (uniqExact(event_index) >= 2 AND uniqExact(trader) >= 2 AND uniqExact(side) = 1) \
                 OR uniqExact(event_index) >= 3) \
         {guard}
```
`read_lo/read_hi` = chunk +/- `TWIN_WINDOW_SLOTS` 1024 (truncation_refill.rs:163); `parts` = the day and its two neighbours (`partitions_of`, truncation_refill.rs:830); PUMP_VENUE = `pump.fun`. SQL subquery (IN) on the same table. Application-side join: the candidates feed RPC `getTransaction` calls, whose decoded events are aligned in Rust with the stored rows (`plan_tx`) before the INSERTs into pulse.trades via the writer channel. Read-before-write: yes (alignment decides what is inserted).
Writes: `write_record` (truncation_refill.rs:1873-1897) INSERT into `pulse.mint_daily_repair_pending`; trade rows via the normal writer (`WriteLane::HistoryHeal`), shape TRADES_INSERT.

### repair_bin   (one-shot operator binaries; Background client-level shape)
Feature: operator-run repair binaries; not a running service. `settle::read_client()` (quote_scale_repair/settle.rs:46-58) builds the client with `.shape(shape::REPAIR_BIN, Lane::Background)`; call sites: quote_scale_repair/settle.rs:55, bin/cashback_backfill.rs:244, 442, 590, bin/fee_leg_backfill.rs:192, 227, 351, 865, bin/foreign_quote_repair.rs:382. Statements that stamp their own shape (QUOTE_SCALE_REPAIR, REPAIR_MUTATION, REPAIR_INSERT_SELECT) override it. None of these run without a human launching the binary (INFERRED from "Only the one-shot repair binaries build it", settle.rs:44-46). Not observed in production top shapes. Given the limited time, the bin contents are listed briefly (file:line and tables), not quoted in full.
Statements found in the three bins (all Background, REPAIR_BIN; operator only):
 - bin/cashback_backfill.rs:267-273 `candidates_sql()` (call 442-452, paged, `optimize_aggregation_in_order = 1`): `SELECT mint FROM pulse.creates WHERE venue = 'pump.fun' AND mint > ? AND block_time >= parseDateTime64BestEffort(?, 3, 'UTC') GROUP BY mint HAVING max(cashback_enabled) = 0 ORDER BY mint LIMIT ?`. `apply_sql()` (bin/cashback_backfill.rs:276-281, call 590-597) INSERT...SELECT: `INSERT INTO pulse.creates (block_time, slot, signature, mint, creator, name, symbol, uri, venue, cashback_enabled) SELECT block_time, slot, signature, mint, creator, name, symbol, uri, venue, 1 FROM pulse.creates FINAL WHERE mint >= ? AND mint <= ? AND has(?, mint) AND venue = 'pump.fun'` (SELECT part reads `pulse.creates FINAL`, by mint range and IN-array). Application-side: the candidate mints (read) are filtered by an RPC check, then fed to the re-insert's `has(?, mint)`. Read-before-write.
 - bin/fee_leg_backfill.rs:192 ch client; export `plan::export_events_sql(first, last, include_stamped)` (fee_backfill/plan.rs:95-113, call bin/fee_leg_backfill.rs:227): `SELECT signature, event_index, mint, slot, toUnixTimestamp64Milli(block_time) AS block_time_ms, network_fee_lamports, counted_tip_lamports, router_fee_gross_lamports FROM pulse.trades WHERE slot >= {first_slot} AND slot <= {last_slot}{filter} SETTINGS max_execution_time = 1800, max_threads = 4` with `filter` = ` AND (block_time < toDateTime64({FEE_LEGS_CUTOVER_UNIX}, 3, 'UTC') OR network_fee_lamports = 0)` unless `--include-stamped`. Writes (not reads): inserts into `fee_backfill::SIDE_TABLE` (call 351) and `COVERAGE_TABLE` (call 865).
 - bin/foreign_quote_repair.rs:382 is only the client constructor (`read_client`); statements are built in `foreign_quote_repair` (not in this slice list; their shape would be their own).
 - quote_scale_repair/settle.rs:46-58 client builder.
Statements with shape REPAIR_MUTATION / REPAIR_INSERT_SELECT in settle.rs (writers; SELECT part of INSERT...SELECT only):
 - settle.rs:959 delete (`delete_range_sql`, quote_scale_repair.rs:1000-1020: `DELETE FROM {table} WHERE mint IN ({mint_list}) AND {column} >= {lo} AND {column} < {hi} SETTINGS lightweight_deletes_sync = 2, max_execution_time = 300`), settle.rs:967 re-insert of trader_pnl_daily (`rebuild_insert_sql`: `INSERT INTO {target} ({cols}) SELECT {cols} FROM ({bounded view body}) SETTINGS max_execution_time = 300`, quote_scale_repair.rs:817-834; SELECT reads pulse.trades via bounded_view_body (see trader_pnl_check.10)).
 - settle.rs:1111 `mint_daily_intent_sql()` (quote_scale_repair.rs:1204, INSERT of a durable intent row; text not re-read), settle.rs:1124 `DELETE` of `pulse.candles_1m` (delete_range_sql), settle.rs:1158 delete of the derived table, settle.rs:1169 re-insert of the derived table via `rebuild_insert_sql` (view bodies: `candles_1s_mv`, `candles_1m_mv`, `mint_daily_mv`, `trader_pnl_daily_mv`, `candles_usd_1s_mv`, ... as deployed; the SELECT reads pulse.trades (or candles_1s for candles_1m) through the bounded body).
 - settle.rs:1200 fee re-insert `gfee_rebuild_insert_sql_with(mint, from, until, with_dust)` (quote_scale_repair.rs:856-905), SELECT part (reads pulse.trades per mint and time range, GROUP BY mint, signature, event_index):
```
INSERT INTO pulse.mint_daily \
         (mint, day, min_slot, max_slot, gfee_lamports, gfee_unstamped_rows{dust_col}) \
         SELECT mint, day, min(slot) AS min_slot, max(slot) AS max_slot, \
                toUInt64(sum(k_gfee)) AS gfee_lamports, \
                toUInt64(sum(k_unstamped)) AS gfee_unstamped_rows{dust_out} \
         FROM (SELECT k_mint AS mint, toDate(k_time) AS day, k_slot AS slot, \
                      k_gfee, k_unstamped{dust_mid} \
               FROM (SELECT any(mint) AS k_mint, argMin(block_time, slot) AS k_time, \
                            min(slot) AS k_slot, {kg} AS k_gfee, {ku} AS k_unstamped{dust_inner} \
                     FROM pulse.trades \
                     WHERE mint IN ({mint_list}) AND ohlc_side_pool = 0 \
                       AND block_time >= toDateTime64({from_secs}, 3, 'UTC') \
                       AND block_time < toDateTime64({until_secs}, 3, 'UTC') \
                     GROUP BY mint, signature, event_index)) \
         GROUP BY mint, day \
         SETTINGS max_execution_time = 300
```
   (`dust_col` = `, gfee_dust_rows`, `dust_out` = `, toUInt64(sum(k_dust)) AS gfee_dust_rows`, `dust_mid` = `, k_dust`, `dust_inner` = `, {KEY_DUST_SQL} AS k_dust`).
 - settle.rs:1223 high re-insert `ath_daily_high::range_insert_sql(mint_list, from, until)` (ath_daily_high.rs:238; ATH slice S2 owns the full text): `INSERT INTO pulse.mint_daily (mint, day, min_slot, max_slot, high) SELECT mint, toDate(block_time) AS day, toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, {high} AS high FROM ({rows}) WHERE {PRICED_FILTER} GROUP BY mint, day SETTINGS max_execution_time = 300` with `rows` = `priced_rows_sql("mint, block_time, slot, ", "mint IN ({mint_list}) AND block_time >= toDateTime64({from_secs}, 3, 'UTC') AND block_time < toDateTime64({until_secs}, 3, 'UTC')")` (see rollup_repair.8).
 - also in settle.rs (shape QUOTE_SCALE_REPAIR, S-other): `gfee_raw_sums_sql`, `gfee_derived_sums_sql` (quote_scale_repair.rs:910-950), `pnl_trader_diff_sql` (settle.rs:842), `pnl_claim`/`pnl_still_owner`/`PNL_HOLDER_SQL`/`PNL_PENDING_SQL` readers. Listed for completeness, not my shape.

### gap_heal   (Background; client-level shape `gap_heal`)
Feature: internal gap healer (durable watermark `pulse.watermark`, global slot-gap healer, multi-range gap queue in `pulse.ingest_breaks` kind `gap_queue`, targeted re-ingest and block-walk lanes). Keeps `pulse.trades` complete after stream resets/restarts. Not a user feature.
Trigger: `start_gap_heal` (gap_heal.rs:10027-10130) creates `ctx.ch = read_client().shape(GAP_HEAL, Background)` (gap_heal.rs:10030-10031) and a sweep loop every `GapHealConfig.cadence` = 30 s (gap_heal.rs:400; `run_sweep` gap_heal.rs:7999). Also `gap_queue::drain_client` (gap_queue.rs:1515-1523) shapes the shutdown-drain client as GAP_HEAL. Whether it RUNS depends on `GAP_HEAL_ENABLED`, a paid RPC url and a writer (`healer_stand_down_reason`). `GAP_HEAL_ENABLED`, `TRADE_BACKFILL_ENABLED` and `CATCHUP_ENABLED` default ON in code and are deliberately NOT pinned in the prod manifest (st-indexerd.yaml:1855-1880), so the healer runs unless an operator flipped it with `kubectl set env` (current live value UNKNOWN); staging pins `GAP_HEAL_ENABLED=0` (monitoring-alerts.yaml:1953 text). Statements issued with `ctx.ch` or a GAP_HEAL-shaped client (the client's default `log_comment`; no per-query override unless noted):
#### gap_heal.1 watermark read (every sweep)
`read_watermark(&ctx.ch)` gap_heal.rs:3318-3380 (call gap_heal.rs:8001 in `run_sweep`), `watermark_read_sql(with_lossy)` gap_heal.rs:3281-3295:
```
SELECT last_slot, toInt64(toUnixTimestamp64Milli(updated_at)) AS updated_at_ms, \
                heal_from, heal_to{lossy} \
         FROM pulse.watermark FINAL WHERE id = 1 {mem_guard}
```
`lossy` = `, heal_lossy, heal_lossy_from, heal_lossy_to` or empty (pre-0048 fallback retry); `mem_guard` = `ch_mem_guard()` (Background shared guard, trade_backfill.rs:1394). One row (singleton, FINAL).
#### gap_heal.2 coverage probe (per detected unadopted range)
`coverage_probe_sql(source, r)` gap_heal.rs:803-821; call `probe_range_coverage` gap_heal.rs:856-880 (called from the sweep gap arm at gap_heal.rs:8578). `source` = `route_slot_window(GapHealCoverage, r.from)` (`pulse.trades` or `pulse.trades_recent`, gap_heal.rs:861-864). `COVERAGE_PROBE_WINDOWS` = 5 (asserted at gap_heal.rs:806).
```
SELECT {columns} FROM {table} WHERE {predicate} {mem_guard}
```
`columns` = for i in 0..5 `toUInt64(uniqExactIf(slot, slot >= {lo} AND slot < {hi})) AS w{i}` (a window that does not exist uses `(0, 0)`), `predicate` = windows joined by ` OR ` as `(slot >= {lo} AND slot < {hi})`. Slot range read of at most 5 sampled windows (`coverage_probe_windows`, gap_heal.rs:724). Read-before-write: decides whether the loss marker is written to `pulse.watermark` (gap_heal.rs:8590ff).
#### gap_heal.3 gap queue reads (through gap_queue.rs; clients GAP_HEAL via ctx.ch, or RESTART_GAP when called from restart_gap)
 - `gq::reload` -> `open_rows_sql()` gap_queue.rs:1613-1622, call `read_open_rows` gap_queue.rs:1624-1631 (boot, then every `RELOAD_INTERVAL` = 300 s, or on request: gap_heal.rs:8766-8777):
```
SELECT kind, slot_from, slot_to, detail, toUnixTimestamp(detected_at) AS detected_secs \
         FROM pulse.ingest_breaks FINAL \
         WHERE kind IN ('{BREAK_KIND_GAP_QUEUE}', '{}') \
         AND status = '{BREAK_STATUS_OPEN}' AND slot_to >= slot_from {}
```
   with `{}` = `restart_gap::BREAK_KIND_RESTART_GAP` and `ch_mem_guard()`.
 - `open_overlapping_sql(from, to)` gap_queue.rs:2126-2133, call `write_open_range` gap_queue.rs:1308-1312: `SELECT slot_from, slot_to FROM pulse.ingest_breaks FINAL WHERE kind = '{BREAK_KIND_GAP_QUEUE}' AND status = '{BREAK_STATUS_OPEN}' AND slot_to >= {from} AND slot_from <= {to} {}` (also called by slot_ledger rejudge routing).
 - `overlapping_sql(from, to)` gap_queue.rs:2138-2144, call gap_queue.rs:2218-2222: same text without the status predicate, for the one-shot scan's idempotence.
 - `scan_marker_sql(from, to)` gap_queue.rs:2146-2152, call gap_queue.rs:2301: `SELECT count() FROM pulse.ingest_breaks FINAL WHERE kind = '{BREAK_KIND_GAP_QUEUE_SCAN}' AND slot_from = {from} AND slot_to = {to} {}`. The one-shot backfill scan is armed in the manifest: `GAP_QUEUE_BACKFILL_SCAN=1`, `GAP_QUEUE_BACKFILL_FROM=441617872` (st-indexerd.yaml:370-373), so at each boot it asks this marker read and (marker absent) scans.
 - `hole_scan_sql(from, to, min_run, recent_secs)` gap_queue.rs:1782-1793 and `window_bounds_sql` gap_queue.rs:1796-1804, called per `SCAN_CHUNK_SLOTS` = 500,000-slot window by `scan_holes` (gap_queue.rs:1845-1885):
```
SELECT prev + 1 AS hole_from, slot - 1 AS hole_to FROM (\
           SELECT slot, lagInFrame(slot, 1, 0) OVER (ORDER BY slot ASC \
             ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS prev \
           FROM (SELECT DISTINCT slot FROM pulse.trades WHERE slot BETWEEN {from} AND {to}{})\
         ) WHERE prev > 0 AND slot - prev - 1 >= {min_run} ORDER BY hole_from {}
```
   (`{}` = `recent_bound_sql(recent_secs)` = ` AND block_time >= now() - INTERVAL {s} SECOND` or empty, then `ch_mem_guard()`), and `SELECT min(slot) AS lo, max(slot) AS hi FROM pulse.trades WHERE slot BETWEEN {from} AND {to}{} {}`. Callers: the legacy-cursor conversion and the one-shot backfill scan (`enqueue_scanned_holes`, gap_queue.rs:2192-2240), and restart_gap's claim check (`scan_runs`, restart_gap.rs:1330-1340, client RESTART_GAP). Both statements read the `slot` column of `pulse.trades` over the whole window: for a 500k-slot window this is a DISTINCT over ~1.25 M+ slots of rows (INFERRED row counts ~8 x 500k).
 - `density_scan_sql(lo, hi)` gap_queue.rs:1908-1913, call `density_prescan` gap_queue.rs:2014-2018 (legacy-cursor remainder rows only): `SELECT slot, count() AS n FROM pulse.trades WHERE slot BETWEEN {lo} AND {hi} GROUP BY slot ORDER BY slot {}`.
Writes: `write_rows` (gap_queue.rs:1633-1676) inserts into `pulse.ingest_breaks` through `insert_breaks_logged(.., GAP_QUEUE)` (shape GAP_QUEUE Writer, gap_queue.rs:1647) or direct insert; `persist_lossy_confirmed` (gap_heal.rs:4660-4705) INSERT into `pulse.watermark` (shape GAP_HEAL at 4687).
Committed-band / quarantine key probes used by the replay lanes (`committed_trade_keys`, `quarantined_trade_keys`: persistence/clickhouse.rs:2901-2960) are stamped `shape=persist_probe lane=writer` at persistence/clickhouse.rs:3045-3046, not this shape.
Application-side join: the sweep reads the watermark (#1) and the open rows (#3), derives gap ranges in Rust, then probes coverage (#2) and later probe-filters the replay with PERSIST_PROBE reads; the targeted re-ingest enqueued by `restart_gap` and `slot_ledger` re-judge arrives through `enqueue_targeted_reingest`.
Frequency: 30 s sweep -> 1 watermark read per sweep (2880/day); queue reload every 300 s (288/day); the coverage probe, scans and densities only on events. INFERRED these dominate this shape's calls (not in the top list, so small).

### gap_queue   (shape declared; only the INSERT call site)
Call site gap_queue.rs:1647 is `insert_breaks_logged(logged, shape::GAP_QUEUE)` (a Writer INSERT into `pulse.ingest_breaks` through the durable write log), the only use of GAP_QUEUE in code (grep `shape::GAP_QUEUE`, `crate::ch_shape::shape::GAP_QUEUE`). All gap queue SELECTs are listed under gap_heal.3 because they run on the caller's client.

### restart_gap   (Background; client-level shape)
Feature: internal "restart gap record": every leader boot writes one `restart_gap` row into `pulse.ingest_breaks` covering the slots between the previous run's committed slot and this boot's first slot, proves the previous run's claim from data, queues non-empty gaps for targeted re-ingest, and counts unhealed rows. Not user facing.
Trigger: `restart_gap::client()` (restart_gap.rs:331-345, `.shape(RESTART_GAP, Background)` at 337) is used by the boot recorder (`verify_claim` restart_gap.rs:1075, `ChBootIo` restart_gap.rs:1284), by `hole_floor_time`, `range_holds_at_least` and by `spawn_monitor` (restart_gap.rs:1470-1500, `MONITOR_INTERVAL` = 60 s, restart_gap.rs:152; leader only).
#### restart_gap.1 monitor (every 60 s, leader)
 - `read_ingest_watermark(&ch)` -> `watermark_anchor_sql()` gap_heal.rs:3412-3420 (call restart_gap.rs:1476):
```
SELECT last_slot, toUnixTimestamp64Milli(updated_at) AS updated_at_ms \
         FROM pulse.watermark FINAL WHERE id = 1 {mem_guard}
```
 - `unhealed_sql()` restart_gap.rs:1443-1451 (call restart_gap.rs:1486):
```
SELECT count() FROM pulse.ingest_breaks FINAL \
         WHERE kind = '{BREAK_KIND_RESTART_GAP}' AND status = '{BREAK_STATUS_OPEN}' \
         AND detected_at < now() - INTERVAL {UNHEALED_AFTER_MINUTES} MINUTE {}
```
   UNHEALED_AFTER_MINUTES = 30 (restart_gap.rs:142), guard `ch_mem_guard()`.
 Two reads per minute, ~2880/day (INFERRED dominant for this shape).
#### restart_gap.2 boot-time reads (once per leader boot, plus heal polls)
 - `hole_floor_sql(prev_committed, hole_slots)` restart_gap.rs:641-651, call `hole_floor_time` restart_gap.rs:656-672 (5 s timeout): `SELECT toInt64(toUnixTimestamp(max(block_time))) FROM pulse.trades WHERE block_time >= now() - INTERVAL {secs} SECOND AND slot BETWEEN {lo} AND {prev_committed} {guard}` (lo = prev_committed - 1500; secs = `scan_horizon_secs(hole_slots)`, restart_gap.rs:797, clamp 2 d..40 d).
 - `range_holds_at_least(lo, hi, want)` restart_gap.rs:763-785: `SELECT toUInt64(count()) FROM pulse.trades WHERE slot BETWEEN {lo} AND {hi} {guard}` polled up to 12 times, 5 s apart, until `n >= want`, after a heal drains.
 - claim check `density_sql(lo, hi, recent_secs)` restart_gap.rs:1244-1251: `SELECT toUInt64(count()) AS n_rows, toUInt64(uniqExact(slot)) AS n_slots FROM pulse.trades WHERE slot BETWEEN {lo} AND {hi}{recent_bound} {guard}`; `scan_runs` = `gap_queue::scan_holes(ch, lo, hi, VERIFY_MIN_RUN_SLOTS, false, recent_bound(lo))` (hole scan, see gap_heal.3; `VERIFY_MIN_RUN_SLOTS` = `HOLE_MIN_RUN_SLOTS` = 20, restart_gap.rs:179); `known_ranges_sql(lo, hi)` restart_gap.rs:1265-1272: `SELECT slot_from, slot_to FROM pulse.ingest_breaks FINAL WHERE kind IN ('{BREAK_KIND_GAP_QUEUE}', '{BREAK_KIND_RESTART_GAP}') AND slot_to >= {lo} AND slot_from <= {hi} AND slot_to >= slot_from {guard}`.
 - `write_row` (restart_gap.rs:362-410): INSERT into `pulse.ingest_breaks` (`insert_breaks_logged(.., RESTART_GAP)` at restart_gap.rs:381 or direct). Read-before-write: the claim check reads decide the row written.
Production frequency: INFERRED 1 boot recorder run per leader boot plus the 60 s monitor.

### redrive   (Background; client-level shape `redrive`)
Feature: internal "replay quarantined windows after a parser fix": re-fetches and re-parses transactions recorded in `pulse.txs_undecodable`, emits recovered trades through the writer, marks windows healed/partial. Not a user feature.
Trigger: `start_redrive_lane` (redrive.rs:1116) spawns a loop on `PASS_INTERVAL_SECS` = 300 s (redrive.rs:1160, 1193); needs `ST_REDRIVE_UNDECODABLE` on (redrive.rs:134-150), an RPC url and a writer channel. Client built at redrive.rs:1130-1139 (`.shape(REDRIVE, Background)`). Production on/off: UNKNOWN (not seen in manifest grep; see Could not determine).
Per pass: `publish_backlog` (two counts), `select_pending_sql`, then claim / owner confirm / existing-key probe per window, `claimed_awaiting_verify_sql`, reclaim, mark. No per-query shape override found: all statements carry shape redrive.
#### redrive.1 pending windows
`select_pending_sql(limit)` redrive.rs:213-222, call redrive.rs:381-385 (limit `MAX_ROWS_PER_PASS` = 50, redrive.rs:49): `SELECT venue, window_start, tx_count, first_slot, last_slot, signatures, sampled, discriminators FROM pulse.txs_undecodable FINAL WHERE redriven_at IS NULL ORDER BY window_start ASC LIMIT {limit}`.
#### redrive.2 backlog gauges
`pending_range_replays_sql()` redrive.rs:230-234: `SELECT count() FROM pulse.txs_undecodable FINAL WHERE redrive_outcome = 'range_replay_required'`; `partial_windows_sql()` redrive.rs:282-293: `SELECT count() FROM pulse.txs_undecodable FINAL WHERE redrive_outcome = 'partial'` (via `publish_backlog`, called at the start of every pass, redrive.rs:1075, called at the start of every pass, redrive.rs:1146).
#### redrive.3 verification candidates
`claimed_awaiting_verify_sql(limit, grace_secs)` redrive.rs:626-639, call redrive.rs:898-908 (grace `VERIFY_GRACE_SECS` = 600): `SELECT venue, window_start, tx_count, first_slot, last_slot, signatures, sampled, discriminators FROM pulse.txs_undecodable FINAL WHERE redrive_outcome LIKE 'claimed%' AND redriven_at < now64(3) - toIntervalSecond({grace_secs}) ORDER BY window_start ASC LIMIT {limit}`.
#### redrive.4 claim owner confirm
`claim_owner_sql(venue, window_start_ms)` redrive.rs:266-277, calls redrive.rs:743, 967: `SELECT redrive_outcome FROM pulse.txs_undecodable FINAL WHERE venue = '{venue}' AND window_start = fromUnixTimestamp64Milli({window_start_ms}) LIMIT 1`.
#### redrive.5 already-written key probe (reads pulse.trades FINAL)
`already_written_sql(first_slot, last_slot, signatures)` redrive.rs:601-612, call redrive.rs:796-802:
```
SELECT DISTINCT signature, event_index FROM pulse.trades FINAL \
         WHERE slot BETWEEN {first_slot} AND {last_slot} AND signature IN ({list})
```
`list` = the window's signatures (<= a sampled cap) quoted inline. Run per window before re-emitting. Read-before-write: yes (skips already-stored keys).
Mutations (not reads): `claim_sql`, `mark_sql`, `mark_owned_sql`, `reclaim_sql`, `release_claim_sql` are `ALTER TABLE pulse.txs_undecodable UPDATE ...` statements (redrive.rs:247-262, 295-330, 654-668, 673-681).
Application-side joins: window list (#1) -> per-window RPC `getTransaction` -> keys probed in pulse.trades (#5) -> re-emitted rows through the writer.

### recount   (Background; client-level shape `recount`)
Feature: internal J7 daily finalized recount (one random past hour replayed count-only vs `pulse.trades`) and J6 weekly coverage spot-check (`pulse.coverage` claims vs chain). Not user facing. Armed by default (`ST_RECOUNT`, recount.rs header).
Trigger: `start_recount` (recount.rs:706ff) spawns a daily loop sleeping until `DAILY_HOUR_UTC_DEFAULT` = 05:00 UTC (recount.rs:116, loop 784-790) and a weekly interval `SPOTCHECK_INTERVAL` = 7 d (recount.rs:175, 800). Client `recount_client()` recount.rs:676-690 (`.shape(RECOUNT, Background)`). Guards: `mem_guard_with_deadline_bg(QUERY_MAX_SECS = 120)` (recount.rs:173) except `slot_band_sql` which uses `ch_mem_guard()`.
Per J7 pass (once a day): 1 band read, 1 landed read, 1 landed-signature read; per J6 pass (weekly): 1 claims read + up to 20 `mint_rows_in_range` reads.
#### recount.1 slot band
`slot_band_sql(source, hour_start, hour_end)` recount.rs:544-559, call recount.rs:855-860:
```
SELECT min(slot) AS lo, max(slot) AS hi FROM {table} \
         WHERE block_time >= toDateTime({hour_start_unix}) \
           AND block_time < toDateTime({hour_end_unix}) {mem_guard}
```
table = `pulse.trades` or `pulse.trades_recent` (`route_unix_window(RecountBand, ...)`, recount.rs:845-850).
#### recount.2 landed per slot
`landed_sql(source, from, to)` recount.rs:569-580, call recount.rs:923: `SELECT slot, toUInt64(count(DISTINCT (signature, event_index))) AS landed FROM {table} WHERE slot >= {from} AND slot <= {to} GROUP BY slot {mem_guard}` (same shape as slot_ledger.2 over one hour band, ~9k to 14k slots per recount.rs doc text; band cap `recount::BAND_MAX_SLOTS` = 20,000, recount.rs:143).
#### recount.3 landed signatures per slot (phantom leg)
`landed_signatures_sql(source, from, to)` recount.rs:582-593, call recount.rs:941: `SELECT slot, signature FROM {table} WHERE slot >= {from} AND slot <= {to} GROUP BY slot, signature {mem_guard}`.
#### recount.4 J6 coverage claims
`spotcheck_mints_sql(limit)` recount.rs:598-606, call recount.rs:1018-1021 (limit `SPOTCHECK_MINTS` = 20, recount.rs:162): `SELECT mint, have_from, have_to FROM pulse.coverage FINAL WHERE reached_birth = 1 AND have_to > have_from ORDER BY (have_to - have_from) DESC LIMIT {limit} {mem_guard}` (`ch_mem_guard()`).
#### recount.5 J6 stored rows per claimed mint
`mint_rows_in_range_sql(from, to)` recount.rs:613-622, call recount.rs:1057-1060:
```
SELECT toUInt64(count(DISTINCT signature)) \
         FROM pulse.trades \
         WHERE mint = ? AND ohlc_side_pool = 0 AND slot >= {from} AND slot <= {to} \
         {mem_guard}
```
Application-side join: the claim rows (#4) feed per-mint RPC `getSignaturesForAddress` walks and then #5 (mint bound).
Writes: `insert_breaks_logged(.., RECOUNT)` (recount.rs:1268) = INSERT into `pulse.ingest_breaks`; targeted re-ingest requests via `gap_heal::enqueue_targeted_reingest`. Quarantined-key probes (`quarantined_trade_keys`, `committed_trade_keys`) run with shape PERSIST_PROBE (not this shape).
Frequency: ~3 reads/day for J7 plus ~21 reads/week for J6.

### shed_redrive   (Background; client-level shape `shed_redrive`)
Feature: internal automatic recovery of shed write ranges recorded in `pulse.shed_ranges`: claims an open range, drives the affected mints through the trade backfill, then verifies with a counter. Default ON (`ST_SHED_REDRIVE`, shed_redrive.rs:225, `enabled: true` shed_redrive.rs:347); needs a writer channel and a ClickHouse client.
Trigger: `start_shed_redrive` (shed_redrive.rs:1050-1130) loop at `config.cadence` = 3600 s default (shed_redrive.rs:348, interval at 1110; env `ST_SHED_REDRIVE_CADENCE_SECS` min 60), at most `ranges_per_tick` = 1 range (shed_redrive.rs:349). Client built at shed_redrive.rs:1059-1063. Guard `mem_guard_with_deadline_bg(PROBE_DEADLINE_SECS = 15)` (shed_redrive.rs:259). Statements per tick: 1 open-range read; per open range: mint pages, barrier keys, in-flight marker, landed counts.
#### shed_redrive.1 open ranges (every tick)
`open_ranges_sql(stale_secs, limit)` shed_redrive.rs:578-590, call shed_redrive.rs:1144-1148 (limit `OPEN_RANGE_READ` = 32, shed_redrive.rs:266):
```
SELECT CAST(table AS String) AS shed_table, partition, min_slot, max_slot, rows, \
                CAST(reason AS String) AS shed_reason \
         FROM pulse.{SHED_LEDGER_TABLE} FINAL \
         WHERE recovered = 0 AND table = 'trades' AND rows > 0 \
           AND (reason != 'in_flight' OR shed_at < now() - INTERVAL {stale_secs} SECOND) \
         ORDER BY shed_at ASC LIMIT {limit} {guard}
```
SHED_LEDGER_TABLE = `shed_ranges` (shed_redrive.rs:235). `stale_secs` default 60.
#### shed_redrive.2 mints of a range (keyset pages)
`range_mints_sql(source, partition, min_slot, max_slot, after, limit)` shed_redrive.rs:629-651, call shed_redrive.rs:1262-1275 (up to `MAX_MINT_PAGES` = 64 pages, `max_mints_per_range` = 64 per page, shed_redrive.rs:297, 350):
```
SELECT DISTINCT mint FROM {table} \
         WHERE toYYYYMMDD(block_time) = {partition} AND slot >= {min_slot} AND slot <= {max_slot} \
           {cursor}\
         ORDER BY mint ASC LIMIT {limit} {guard}
```
`cursor` = `AND mint > '{mint}' ` or empty. `source` = `route_partition(ShedRedriveRange, partition)` (`range_source`, shed_redrive.rs:653): `pulse.trades` or `pulse.trades_recent`. Application-side join: these mints are enqueued to the trade-backfill worker.
#### shed_redrive.3 in-flight marker (leg 2 of the release gate)
`in_flight_marker_sql(stale_secs)` shed_redrive.rs:596-604, call shed_redrive.rs:1559-1566: `SELECT count() FROM pulse.{SHED_LEDGER_TABLE} FINAL WHERE table = ? AND partition = ? AND reason = 'in_flight' AND recovered = 0 AND shed_at >= now() - INTERVAL {stale_secs} SECOND {guard}`.
#### shed_redrive.4 barrier key sample
`range_keys_sql(source, partition, min_slot, max_slot, limit)` shed_redrive.rs:671-687, call shed_redrive.rs:1580-1587: `SELECT mint, slot, signature, event_index FROM {table} WHERE toYYYYMMDD(block_time) = {partition} AND slot >= {min_slot} AND slot <= {max_slot} LIMIT {limit} {guard}` (limit `BARRIER_KEY_SAMPLE` = 256, shed_redrive.rs:262).
#### shed_redrive.5 landed counter (leg 3, before and after the drive)
`landed_rows_sql(source, partition, min_slot, max_slot, mints)` shed_redrive.rs:701-716, call `count_landed` shed_redrive.rs:1636-1648: `SELECT uniqExact((slot, signature, event_index)) FROM {table} WHERE toYYYYMMDD(block_time) = {partition} AND slot >= {min_slot} AND slot <= {max_slot} AND mint IN ({mints}) {guard}`. Mints inlined (`quote_mints`, base58-validated).
Read-before-write: the counters decide whether a claimed range is released.
No SELECT of this shape reads `pulse.trades_unpriced` or other tables.

### resume_anchor   (Background; client built per call)
Feature: internal boot resume anchors. Not a user feature.
Trigger: boot (once per leader start): `read_boot_anchor()` resume.rs:773-794 and `read_frontier_anchor()` resume.rs:1011-1031; each builds its own client `.shape(RESUME_ANCHOR, Background)` (resume.rs:776, 1016).
#### resume_anchor.1 boot anchor (durable watermark)
`gap_heal::read_ingest_watermark(&client)` -> `watermark_anchor_sql()` gap_heal.rs:3412-3420 (see restart_gap.1): `SELECT last_slot, toUnixTimestamp64Milli(updated_at) AS updated_at_ms FROM pulse.watermark FINAL WHERE id = 1 {mem_guard}`.
#### resume_anchor.2 crash resume frontier
`live_frontier::read_live_frontier(&client)` (live_frontier.rs, call with a 5 s timeout, resume.rs:1019-1026) -> `read_sql()` live_frontier.rs:172-180: `SELECT last_slot, toInt64(toUnixTimestamp64Milli(updated_at)) AS updated_at_ms FROM pulse.watermark FINAL WHERE id = {LIVE_FRONTIER_ROW_ID} {mem_guard}` (`LIVE_FRONTIER_ROW_ID` = 2, live_frontier.rs:82).
Frequency: once per boot each. Read-before-write: decides the stream resume slot (planner, not a ClickHouse write).

### chain_catchup   (declared client shape only)
Client-level shape at chain_catchup.rs:4679-4680 for `history_ch`, used only to hand a ClickHouse client to `GapWalk::history_ch` (chain_catchup.rs:922-923, 4816), whose single use is `sol_usd_history::ensure(Some(ch), block_time)`. That statement overrides the shape with SOL_USD_HISTORY (`hour_sql`, sol_usd_history.rs:244-262 and the call at sol_usd_history.rs:301-304), so I found NO statement that logs as `chain_catchup` (INFERRED from reading chain_catchup.rs references; not exhaustively proven: the file is >5000 lines and other helpers could pass this client). `hour_sql(hour)` (not my shape): `SELECT toInt64(toUnixTimestamp(toStartOfMinute(ts))) AS minute, median(sol_usd) AS rate FROM pulse.quote_price_log WHERE ts >= toDateTime64({hour}, 3, 'UTC') AND ts < toDateTime64({end}, 3, 'UTC') AND sol_usd > 0 GROUP BY minute ORDER BY minute LIMIT 60 {guard}`.

### quarantine_replay   (Background; client-level shape)
Feature: internal lane that nominates mints with quarantined `exotic_quote` trades for the trade backfill (writes nothing itself). Default ON (`QUARANTINE_REPLAY_ENABLED`, quarantine_replay.rs enabled()).
Trigger: `start_quarantine_replay` spawns a loop every `interval()` = 300 s default (`QUARANTINE_REPLAY_INTERVAL_SECS`, quarantine_replay.rs:424ff); skipped when the trade-backfill sink is not installed (quarantine_replay.rs:552-566). Client built at quarantine_replay.rs:530-536. One statement per sweep, timeout `query_timeout()` = 30 s default (quarantine_replay.rs:353).
#### quarantine_replay.1 sweep
`sweep_sql(window, row_cap, salt, guard)` quarantine_replay.rs:483-503, call quarantine_replay.rs:615-640. guard = `mem_guard_with_deadline_bg(query_timeout)`.
```
SELECT DISTINCT mint, quote_mint FROM pulse.trades_unpriced \
         WHERE reason = 'exotic_quote' \
         AND block_time > now() - INTERVAL {end} HOUR \
         {newer_edge}\
         AND mint != '' AND quote_mint != '' \
         AND venue NOT IN ({unwalkable}) \
         ORDER BY cityHash64(mint, {salt}) \
         LIMIT {row_cap} {guard}
```
`unwalkable` = `'pumpswap', 'pump.fun'` (quarantine_replay.rs:481), `newer_edge` = `AND block_time <= now() - INTERVAL {start} HOUR ` when start > 0, `row_cap` = `max(500, max_mints_per_sweep() * 20)` where `max_mints_per_sweep` default 50 (quarantine_replay.rs:243), window = a rotating slice of the 30-day retention (`sweep_window(sweep, lookback_hours())`, default width 6 h, `RETENTION_HOURS` = 720, quarantine_replay.rs:269-285). Reads only `pulse.trades_unpriced`. N rows (<= row_cap). Application-side join: the (mint, quote_mint) pairs become backfill nominations (`trade_backfill` enqueue). Frequency: 288 sweeps/day.

### confirmed_gate_audit   (Background reads; Writer inserts)
Feature: internal audit of trades the confirmation gate dropped as abandoned: checks each dropped slot against the finalized chain (`getBlocks` RPC) and re-ingests wrongly dropped slots. Not user facing.
Trigger: `start_confirmed_gate_audit` (confirmed_gate_audit.rs:678) loop every `AUDIT_EVERY` = 300 s (confirmed_gate_audit.rs:138); ClickHouse is touched only by the boot/pass rebuild (`Auditor::rebuild`, confirmed_gate_audit.rs:959-990, until it succeeds once) and verdict writes. Client `.shape(CONFIRMED_GATE_AUDIT, Background)` at confirmed_gate_audit.rs:697-698. Guard `mem_guard_with_deadline_bg(BOOT_READ_MAX_SECS = 30)`, `BOOT_READ_LIMIT` = 500,000 (confirmed_gate_audit.rs:168-170). Lookback `CH_CONFIRMED_GATE_AUDIT_LOOKBACK_HOURS` default 24 h (line 165).
#### confirmed_gate_audit.1 ledger drops
`ledger_drops_sql(hours)` confirmed_gate_audit.rs:767-778, call confirmed_gate_audit.rs:964:
```
SELECT slot, toUInt64(count()) AS rows, \
                toInt64(toUnixTimestamp(min(detected_at))) AS first_unix \
         FROM pulse.trade_key_breaks \
         WHERE kind = '{kind}' AND detected_at >= now64(3) - INTERVAL {hours} HOUR \
         GROUP BY slot ORDER BY slot LIMIT {BOOT_READ_LIMIT} {guard}
```
kind = `persistence::clickhouse::TRADE_KEY_BREAK_GATE_ABANDONED` = `gate_abandoned` (persistence/clickhouse.rs:21689).
#### confirmed_gate_audit.2 ledger audited
`ledger_audited_sql(hours)` confirmed_gate_audit.rs:781-791, call 968: `SELECT DISTINCT slot FROM pulse.trade_key_breaks WHERE kind = '{kind}' AND detected_at >= now64(3) - INTERVAL {hours+24} HOUR LIMIT {BOOT_READ_LIMIT} {guard}` with kind = `TRADE_KEY_BREAK_GATE_AUDITED` = `gate_audited` (persistence/clickhouse.rs:21694).
Application-side join: drops minus audited slots = the pending set (`merge_ledger`, confirmed_gate_audit.rs:975-980); `getBlocks` RPC then decides verdicts.
Writes: `insert_gate_audit_rows` persistence/clickhouse.rs:21820-21860 (shape CONFIRMED_GATE_AUDIT Writer at 21843 and 21852; INSERT into `trade_key_breaks`), repairs via `gap_heal::enqueue_targeted_reingest`.
Frequency: reads once per boot (until success) INFERRED from `self.rebuilt` flag (confirmed_gate_audit.rs:955-960).

### trade_backfill   (client-level shape; no statement logs under it)
Call sites trade_backfill.rs:11298 (legacy visible sweep) and trade_backfill.rs:11800 (deterministic scheduler): `read_client().map(|c| c.shape(shape::TRADE_BACKFILL, Lane::Background))`, built into `BackfillCtx.ch`. Scan of every `.query(` / `guarded_query(` site in trade_backfill.rs (non-test, lines 1-12300): each one stamps its own shape within 6 lines (COVERAGE_LOOKUP 2334, 2381, 2552, 2623, 7052; RESERVES_LOOKUP 2684; MINT_PRICE_SUMMARY 3575; ATH_SEED 3782, 4146, 4287; ATH_DAILY_HIGH_READ 4071; COUNTERS_REBUILD 4651; PERSIST_PROBE 7315, 10781), so I found no statement that logs as `trade_backfill` (INFERRED; helpers in other files that receive `ctx.ch` and do not set a shape would log as trade_backfill: `crate::sol_usd_history::stamp_trade_time_rate` stamps SOL_USD_HISTORY (sol_usd_history.rs:303); `dbc_brand_repair::spawn_check` stamps CREATES_LOOKUP (dbc_brand_repair.rs:119-121)). ATH_SEED parts are S2's and skipped per the brief. The coverage / reserves / summary / counters rebuild shapes belong to other slices.
Other trade-backfill reads in this file that carry their own shape and are not in my shape list: `prior_coverage_sql` (trade_backfill.rs:7041-7048, COVERAGE_LOOKUP): `SELECT argMaxIf(birth_slot, updated_at, birth_slot > 0) AS known_birth, groupUniqArrayIf(birth_slot, reached_birth = 1 AND birth_slot > 0) AS reached_births FROM pulse.coverage WHERE mint = ? {guard}`.

### quote_scale_repair (settle.rs read paths under REPAIR_BIN lane)
See repair_bin above.


## Part F: st-api, AI, wt ledger and other crates (S6)


All paths are crates/... at commit 7541a10fc9. Line numbers are lines in that commit's file.
Mnemonic: CT = crates/st-api/src/clickhouse_trades.rs, IA = crates/st-api/src/routes/internal_ai.rs, KL = crates/st-api/src/providers/kol_leaderboard.rs, WL = crates/st-api/src/wallet_ledger/ch.rs, CP = crates/st-api/src/consistency_parity.rs.

Facts that apply to every st-api shape here:
- st-api has no `clickhouse` crate dependency. Every statement goes through `ChConfig` (CT:234 `exec`, CT:255 `exec_as`) over raw HTTP, so every st-api statement carries `log_comment = shape=<id> lane=<lane>` (CT:197 `attribution_params`). There is no unshaped st-api SELECT (grep of `ChConfig|query_raw` in crates/st-api/src finds only the files listed in this slice).
- Interpolated values are base58-guarded (`is_base58_pubkey`, CT:~95) or integers; no bind params.
- Client timeout for all of them is 150 s (CT:~118 `CH_HTTP_TIMEOUT`).
- Measurements come from evidence/phase1/top_shapes_7d.tsv. Only shapes above its cut appear there: `api_identity_lookup`, `api_consistency_parity`, `api_kol_day_chunk`, `wt_token_identity`, `ai_token_summary`, `ai_pulse_window`. All other shapes in this slice have no measurement in that file.
- Prod table facts from evidence/phase1/tables.tsv: `pulse.trades` ORDER BY (slot, signature, event_index), PARTITION BY toYYYYMMDD(block_time), bloom skip indexes `idx_mint` and `idx_trader`; `pulse.creates` ORDER BY mint plus projection `p_by_creator`; `pulse.transfers` ORDER BY (mint, slot, signature, event_index); `pulse.graduations` ORDER BY mint; `pulse.cohorts` ORDER BY mint; `pulse.token_card` ORDER BY (chain, mint); `pulse.candles_1m_last_close` ORDER BY mint; `wt.fills` ORDER BY (wallet, slot, signature, leg_index) PARTITION BY intDiv(slot,216000); `wt.token_identity` ORDER BY (mint, chain); `wt.wallet_coverage` ORDER BY (wallet, parser_version).


### API_IDENTITY_LOOKUP
Lane: interactive. Registered at CT; only call site is CT:500-502 (`read_token_identity`); the other site, CT:875, is a test.
Measured (7d): 13,611 calls/day, 147 GB/day, 195,309 rows read per call, 4.1 result rows per call, p95 max 5,021 ms, avg 16 ms, 353 bad hours.

#### API_IDENTITY_LOOKUP.1 durable token identity by mint list
- Feature: token symbol/name gap-fill ("identity layer 5") on every surface that shows a token, plus the AI assistant's identity reads. Not one feature; it is a shared helper behind a process cache.
- SQL source: CT:492-499 `ChConfig::read_token_identity`; call CT:500-502; wrapper `fetch_token_identity` CT:453 -> `fetch_token_identity_via` CT:462 -> `IdentityCache::get_or_fetch`.
- SQL, verbatim (format! at CT:492):
```
"SELECT mint, argMax(symbol, block_time) AS symbol, \
 argMax(name, block_time) AS name \
 FROM pulse.creates WHERE mint IN ({list}) GROUP BY mint \
 SETTINGS max_threads = 2, max_memory_usage = {IDENTITY_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {IDENTITY_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
  `{list}` = `'m1','m2',...` of the cache-missing mints (CT:487-490). `IDENTITY_READ_MAX_SECS` = 5, `IDENTITY_READ_MAX_MEMORY_BYTES` = 512 MiB (CT:122-123).
- Tables/columns: pulse.creates; mint, symbol, name, block_time. WHERE: `mint IN (list)` (PK prefix on ORDER BY mint). GROUP BY mint with argMax by block_time (newest create row wins). No ORDER BY, no LIMIT. No FINAL.
- Result: one row per found mint (TSV).
- Callers (all through `ChConfig::fetch_token_identity`):
  - routes/portfolio.rs:84 `enrich_identity_via_clickhouse`, hard deadline 6 s (`IDENTITY_ENRICH_DEADLINE`, portfolio.rs:54), called from: `GET /portfolio` get_portfolio (portfolio.rs:1822); `GET /portfolio/positions` get_positions (3151); `GET /portfolio/holdings` read_wallet_holdings (4406; also via get_all_holdings 4521/4559); `POST /trackers/tokens-meta` and `POST /public/tokens-meta` resolve_tokens_meta (routes/trackers.rs:3116; router.rs:1499, 176; the FE identity fallback for every surface); `GET /trades` build_trade_responses (routes/trades.rs:236; router.rs:1028); `GET /portfolio/pnl/calendar` token_markets (routes/pnl_calendar.rs:693; router.rs:1017).
  - wallet_ledger/tracker_read.rs:3869 `creates_identities`, chunks of 200 mints (CREATES_CHUNK 3866), 4 concurrent (CREATES_CONCURRENCY), under `IDENTITY_DEADLINE` 750 ms (tracker_read.rs:107): the strict wallet card, for mints the `wt.token_identity` store did not name. Reached from `strict_mint_facts` (tracker_read.rs:3697, join at 3750) <- routes/trackers.rs:1341 `build_priced_scan` <- `GET /trackers/{id}/scan` (router.rs:1517) and `GET /wallets/{addr}/scan` (router.rs:1540 region), and the warm/prewarm variants.
  - routes/internal_ai.rs:1103 `POST /internal/ai/token-identity` (5 s `IDENTITY_DEADLINE`, IA:1038; max 128 mints, IA:1031); IA:1470 (migrations list names); IA:2004 (token analysis name).
- Frequency/protection: process-wide `IdentityCache::shared()` (token_identity_cache.rs:118): positive TTL 6 h (:82), negative ("no create row") TTL 60 s (:85), cap 100,000 entries (:88), a failed read is not cached (:230), one batch per call of all distinct misses (:204). Per pod, not shared across pods. The header comment of CT says the read used to run about 172k times/day uncached (7.15 TiB/day read). Client deadlines above. FE trigger: the portfolio polls every 30 s (trenchers_fe src/hooks/use-portfolio.ts:224) and holdings/positions/trades/tokens-meta per page view, so this fires per request for mints not in the pod cache.
- Residual cost (measured): 195k rows read per call although the answer is about 4 rows; INFERRED: an `IN` list over a bloom/PK on `mint` still reads wide granules for cold mints.

### API_LAST_TRADE_PRICE
Lane: interactive. Call site CT:535-537 `fetch_last_trade_closes`. No measurement in top_shapes_7d.tsv.

#### API_LAST_TRADE_PRICE.1 last close per held mint
- Feature: pricing a held token no live price source answered ("last_trade" price, TRE-10749) in `GET /portfolio`.
- Trigger: routes/portfolio.rs:1837 `price_from_last_trade` (last_trade_price.rs:222) inside get_portfolio (`GET /portfolio`, router.rs:1005). Only for held mints whose live price is missing (`missing` filter, last_trade_price.rs:229). Skipped when none missing or CH unconfigured.
- SQL source: last_trade_price.rs:107 `last_trade_price_sql`, format! at :124. Verbatim:
```
"SELECT mint, toString(c) AS close_sol, toInt64(toUnixTimestamp(t)) * 1000 AS at_ms \
 FROM (SELECT mint, argMaxMerge(last_close) AS c, max(last_ts) AS t \
 FROM pulse.candles_1m_last_close WHERE mint IN ({list}) GROUP BY mint) WHERE c > 0 \
 SETTINGS max_threads = 2, max_execution_time = 1, max_rows_to_read = 1000000, \
 read_overflow_mode = 'throw', max_memory_usage = 250000000, \
 max_result_rows = {MAX_MINTS_PER_READ}, result_overflow_mode = 'throw' \
 FORMAT TabSeparated"
```
- Table: pulse.candles_1m_last_close (AggregatingMergeTree, ORDER BY mint). Columns: mint, last_close (state, `argMaxMerge`), last_ts. WHERE `mint IN (list)`, at most 200 mints (`MAX_MINTS_PER_READ`, :54), sorted and deduped. GROUP BY mint. No time bound (by design "however old"); the application withholds closes older than `STALE_PRICE_AFTER_MS` (last_trade_price.rs:171).
- Result: up to 200 rows `(mint, close SOL, at_ms)`.
- Protection: client deadline 800 ms (`READ_DEADLINE`, :60), server `max_execution_time = 1`, row/memory caps with throw. No cache (INFERRED: none; each `/portfolio` call re-reads for unpriced mints). Frequency: per `/portfolio` poll (every 30 s per open client) that has at least one unpriced held mint.

### API_COST_BASIS_LOOKUP
Lane: interactive. Call site CT:551-553 `fetch_cost_basis_rows`, driven by cost_basis_lookup.rs:~381 `read`. No measurement in top_shapes_7d.tsv.

Two statements share the shape. Shared SETTINGS const (cost_basis_lookup.rs:50-52):
```
const SETTINGS: &str = "SETTINGS max_threads = 2, max_execution_time = 1, \
     max_rows_to_read = 5000000, read_overflow_mode = 'throw', \
     max_memory_usage = 250000000, max_result_rows = 200, result_overflow_mode = 'throw' \
     FORMAT TabSeparated";
```
- Feature: cost basis for held rows labelled `no_buy_in_history` in `pair_pnl[]` of `GET /portfolio` (buy older than the history page, or tokens that arrived by transfer).
- Trigger: routes/portfolio.rs:1955 `fill_cost_basis_beyond_history` (cost_basis_lookup.rs:307) in get_portfolio. Only for held rows with status NoBuyInHistory, at most 50 mints (`MAX_MINTS`, :37) and 8 wallets (`MAX_WALLETS`, :39).
- Protection: in-process cache keyed (sorted wallets, mint), TTL 600 s (`CACHE_TTL`, :45), cap 10,000 entries then clear (:47); found and not-found both cached, a failed or late read caches nothing (:341-345). Client deadline 800 ms per read (`READ_DEADLINE`, :41).

#### API_COST_BASIS_LOOKUP.1 acquisition read (one statement, two UNION ALL arms)
- Source: cost_basis_lookup.rs:92 `acquisition_sql`, format! at :98. Verbatim:
```
"SELECT mint, 'buy' AS via, toString(sum(sol_amount_lamports)) AS sol, \
 toString(sum(token_amount_raw)) AS raw, \
 toInt64(toUnixTimestamp(max(block_time))) * 1000 AS at_ms \
 FROM pulse.trades WHERE mint IN ({m}) AND trader IN ({w}) AND side = 'buy' \
 AND ohlc_side_pool = 0 \
 AND token_amount_raw > 0 GROUP BY mint \
 UNION ALL \
 SELECT mint, 'transfer_in' AS via, '0' AS sol, toString(sum(amount_raw)) AS raw, \
 toInt64(toUnixTimestamp(min(block_time))) * 1000 AS at_ms \
 FROM pulse.transfers WHERE mint IN ({m}) AND to_owner IN ({w}) \
 AND from_owner NOT IN ({w}) AND amount_raw > 0 GROUP BY mint \
 {SETTINGS}"
```
- Arm 1: pulse.trades; reads mint, trader, side, ohlc_side_pool, token_amount_raw, sol_amount_lamports, block_time; WHERE `mint IN`, `trader IN`, `side='buy'`, `ohlc_side_pool=0`, `token_amount_raw>0`; GROUP BY mint; sums. No time bound (all history). Raw rows, no dedup (no LIMIT 1 BY, no argMax): a doubly written fill would be summed twice (INFERRED risk, table is ReplacingMergeTree).
- Arm 2: pulse.transfers; reads mint, to_owner, from_owner, amount_raw, block_time; WHERE `mint IN`, `to_owner IN`, `from_owner NOT IN` (the same wallets), `amount_raw>0`; GROUP BY mint; sum(amount_raw), min(block_time).
- Join: UNION ALL only (no join). Result up to 2 rows per mint.
- Note: the header comment of the file says both tables are `ORDER BY (mint, slot, ..)`. Prod tables.tsv says pulse.trades is ORDER BY (slot, signature, event_index) (mint only via bloom `idx_mint`); pulse.transfers is mint-first. So arm 1 does not prune by sort key in prod (see Could not determine).

#### API_COST_BASIS_LOOKUP.2 transfer price read (only when arm 2 found a transfer with no buy)
- Source: cost_basis_lookup.rs:145 `transfer_price_sql`, format! at :161. The `{clauses}` are `(mint = '{m}' AND block_time >= toDateTime({from}) AND block_time <= toDateTime({to}))` per mint, joined with ` OR ` (:150-156), `from` = first transfer second minus 86,400 (`TRANSFER_PRICE_WINDOW_SECS`). Verbatim:
```
"SELECT mint, toString(argMax(sol_amount_lamports / token_amount_raw, block_time)) AS lpr \
 FROM pulse.trades WHERE ({}) AND ohlc_side_pool = 0 \
 AND token_amount_raw > 0 AND sol_amount_lamports > 0 \
 GROUP BY mint {SETTINGS}"
```
  (`{}` = the OR of per-mint clauses.)
- Table: pulse.trades; WHERE per-mint 1-day window range on block_time (partition-pruned), `ohlc_side_pool=0`, amounts > 0. GROUP BY mint, argMax price by block_time. Result: one row per mint.
- Application-side join: statement 1's `transfer_in_ms` per mint feeds statement 2's per-mint time clauses (cost_basis_lookup.rs:~417-425 `read_acquisitions`).

### API_CREATED_MINTS
Lane: interactive. Call site CT:396-398 `fetch_created_mints`. No measurement in top_shapes_7d.tsv.

#### API_CREATED_MINTS.1 mints a wallet launched
- Feature: "Dev Tokens" list (legacy path) and the dev-token count on the wallet scan dialog (FE: src/hooks/use-dev-tokens.ts, polls every 60 s, `GET /wallets/{creator}/created-mints?limit=50`; src/components/terminal/trades-tab-labels.ts:120 names it "legacy").
- Trigger: routes/wallets.rs:758 inside `get_created_mints` (`GET /wallets/{addr}/created-mints`, router.rs:155, public `tokens` router with ConcurrencyLimitLayer 30, router.rs:163), under a 4 s timeout (wallets.rs:757-760), run concurrently with a Redis ZSET read (`wallet:created:{addr}`) and, for `?total=1` only, the wallet-tracker proxy walk (`tracker_read::fetch_created_mints`, wallets.rs:771; that part is the wallet_tracker database, not this slice).
- SQL source: CT:382 `fetch_created_mints`. Verbatim:
```
"SELECT mint, t FROM ( \
   SELECT mint, \
     argMin(creator, (block_time, -toUnixTimestamp64Milli(ingest_time))) AS birth, \
     toInt64(toUnixTimestamp(min(block_time))) AS t \
   FROM pulse.creates \
   WHERE mint IN (SELECT mint FROM pulse.creates WHERE creator = '{creator}') \
   GROUP BY mint) \
 WHERE birth = '{creator}' \
 ORDER BY t DESC, mint ASC LIMIT {limit} \
 SETTINGS max_threads = 2, max_memory_usage = 268435456, \
 max_execution_time = 3, max_result_rows = {limit}, result_overflow_mode = 'break' \
 FORMAT TabSeparated"
```
- Table pulse.creates, read twice in one statement (an IN-subquery by `creator`, then the outer by `mint IN`). Columns: mint, creator, block_time, ingest_time. Inner: `creator = X` served by projection `p_by_creator` (ORDER BY creator, mint; CT comment at 322-330). Outer: `mint IN (subquery)` on the base table PK. Birth rule: a mint counts only if the earliest create row (tie: latest ingested) names this creator, so pool creates by others on the creator's token are excluded. GROUP BY mint. ORDER BY t DESC, mint ASC, LIMIT = `read_limit` (= limit + page offset, or 5,001 with `total=1`, wallets.rs:220-235, `CREATED_TOTAL_BOUND` 5000).
- Result: up to `limit` rows `(mint, launched_unix)`; mint metadata for each row is then taken from Redis `tokens:meta:{mint}` one GET per row (wallets.rs:~790), not from ClickHouse.
- Protection: 3 s server, 4 s client, 256 MiB. No cache of this statement. Frequency: per page view and every 60 s per open Dev Tokens panel (FE staleTime 30 s); per wallet scan dialog open.

### API_BOT_DEV_LAUNCHES
Lane: interactive. All through `exec_dev_launches` (CT:568-579) with URL settings from `dev_launch_settings` (CT:660-669): `max_execution_time=3`, `max_memory_usage=268435456`, `max_threads=2`, `max_result_rows=<n>`, `result_overflow_mode=break`, `output_format_json_quote_64bit_integers=0`. No measurement in top_shapes_7d.tsv. (Three statements, never one SQL with CTEs: CT:~641 comment, TRE-10671.)
- Feature: "Dev Sniper" bot page: the past pump.fun launches of the bot's listed devs (`GET /bots/{id}/dev-launches`, router.rs:1376; handler routes/bot_dev_launches.rs:366; not exposed to MCP).
- Trigger chain: get_bot_dev_launches -> load_dev_launches (bot_dev_launches.rs:303) -> `collect` (dev_launches.rs:727; up to `MAX_FACT_ROUNDS`=3 rounds, :104) -> `candidates_for` (:479) / `facts_for` (:598) -> `LiveDevLaunchSource` (dev_launches.rs:~960-1100) -> CT fetch fns.
- Protection: per-dev candidate cache TTL 15 s (`CANDIDATE_TTL`, dev_launches.rs:72), one flight per dev; per-mint facts cache up to 50,000 entries, card TTL 10 min (:88), incomplete card TTL 60 s (:93), missing 60 s (:83), young 60 s (:98); at most 1,500 mints per request (:108); at most 200 mints per card/mayhem statement (`DEV_LAUNCH_FACT_CHUNK`, CT:652); at most 20 devs (module doc). Redis `wallet:created:{dev}` is read first and ClickHouse candidates are read only for devs Redis does not cover (`redis_covers`, dev_launches.rs:231, :550).

#### API_BOT_DEV_LAUNCHES.1 candidates by creator
- Source: CT:709 `build_dev_launch_candidates_sql`, format! at CT:734; fetch fn CT:582 `fetch_dev_launch_candidates`; source call dev_launches.rs:1065-1081. Verbatim:
```
"SELECT creator, mint, toInt64(toUnixTimestamp(min(block_time))) AS t \
 FROM pulse.creates \
 WHERE creator IN ({list}) AND block_time >= toDateTime64({since_unix}, 3, 'UTC'){bound} \
 GROUP BY creator, mint{having} \
 ORDER BY creator ASC, t DESC, mint ASC \
 LIMIT {depth} BY creator \
 FORMAT TabSeparated"
```
  `{bound}` is empty, or ` AND block_time < toDateTime64({b}, 3, 'UTC')`, or with a mint cursor ` ... {b+1} ...`; `{having}` is empty or ` HAVING t < {b} OR (t = {b} AND mint > '{mint}')` (CT:~712-731). `depth` = `CANDIDATE_DEPTH` 100 (dev_launches.rs:68). Window = last 7 days (`WINDOW_SECS`, :55).
- Table pulse.creates via projection `p_by_creator`; it names only creator, mint, block_time so the projection serves it (a test pins the column set, CT:~690 comment). WHERE `creator IN`, block_time range. GROUP BY creator, mint. Keyset paging by `before=<unix>:<mint>`. No birth rule (differs from API_CREATED_MINTS.1).
- Result: up to `depth` rows per dev.

#### API_BOT_DEV_LAUNCHES.2 token cards point read
- Source: CT:764 `build_dev_launch_cards_sql`, format! at CT:766; fetch CT:603; source dev_launches.rs:1086. Verbatim:
```
"SELECT mint, name, symbol, image_url, creator, launchpad, create_slot, \
    toUnixTimestamp64Milli(created_at) AS created_at_ms \
 FROM pulse.token_card \
 WHERE chain = 'solana' AND mint IN ({list}) \
 ORDER BY ver DESC \
 LIMIT 1 BY chain, mint \
 FORMAT JSONEachRow"
```
- Table pulse.token_card (ORDER BY chain, mint); WHERE chain pinned + `mint IN` (sort-key prefix); `LIMIT 1 BY chain, mint` newest `ver` (no FINAL). Result: one row per found mint; up to 200 mints.

#### API_BOT_DEV_LAUNCHES.3 Mayhem flag of the launch slot
- Source: CT:815 `build_dev_launch_mayhem_sql`, format! at CT:840; fetch CT:620; source dev_launches.rs:1098. Verbatim:
```
"SELECT mint, slot, max(is_mayhem) AS m \
 FROM pulse.trades \
 WHERE slot IN ({slots}) AND mint IN ({mints}) AND side = 'buy' \
   AND ohlc_side_pool = 0 \
   AND block_time >= toDateTime64({from_unix}, 3, 'UTC') \
   AND block_time < toDateTime64({to_unix}, 3, 'UTC') \
 GROUP BY mint, slot \
 FORMAT TabSeparated"
```
- Table pulse.trades; WHERE `slot IN` (sort-key prefix), `mint IN`, side buy, `ohlc_side_pool=0`, block_time range = the launches' own times plus/minus 3,600 s (`MAYHEM_MARGIN_SECS`, dev_launches.rs:115). Only pump.fun cards with create_slot > 0 are asked. No dedup.
- Application-side join: statement 2's `(mint, create_slot, created_at_ms)` feeds statement 3's slot and mint lists and its time window (dev_launches.rs:~625-660); statement 1's mints feed statement 2. Then PG `list_activity_for_mints(bot_id, mints)` (bot_dev_launches.rs:~330).

### API_CONSISTENCY_PARITY
Lanes: background (probe SELECT), writer (the INSERT into `pulse.ingest_breaks`, CP:~742). Measured (7d, trades, background): 57 calls/day, 258.3 GB/day, 30,689,816 rows per call, 1.2 result rows, p95 max 25,157 ms, avg 4,255 ms, 47 bad hours.
- Feature: job J5, daily Postgres-vs-`pulse.trades` parity of confirmed user fills (alert `UserFillMissingFromPulse`). Internal job, no user feature.
- Trigger: `consistency_parity::spawn` (CP:~820) spawned from st-api boot, leader-gated (`SingletonLeader`), daily `PASS_INTERVAL` 24 h (CP:113), first pass 600 s after boot (:117); recheck of the missing set every 5 min (`RECHECK_INTERVAL`, :135) only while a pending set exists. Disabled by `ST_CONSISTENCY_JOBS` without j5.
- Source: CP:445 `probe_sql`; calls CP:703 (pass), CP:783 (recheck), CP:744 (INSERT).

#### API_CONSISTENCY_PARITY.1 presence probe
```
"SELECT DISTINCT signature FROM pulse.trades \
 WHERE ohlc_side_pool = 0 AND mint IN ({mint_list}) \
   AND signature IN ({sig_list}) \
   AND block_time >= fromUnixTimestamp({from}) \
   AND block_time <  fromUnixTimestamp({to}) \
 SETTINGS max_threads = 2, max_memory_usage = {PROBE_MAX_MEMORY_BYTES}, \
 max_execution_time = {PROBE_MAX_SECS} \
 FORMAT TabSeparated"
```
`PROBE_MAX_SECS` 30, `PROBE_MAX_MEMORY_BYTES` 512 MiB (CP:126-127). Window = the audited 24 h ending 2 h ago (`SETTLE_SECS` 7200, `WINDOW_SECS` 86,400) widened by 30 min each side (`BLOCK_TIME_SLACK_SECS`, :120-ish). Up to 2,000 fills per pass (`MAX_FILLS_PER_PASS`).
- Table pulse.trades; WHERE `ohlc_side_pool=0`, `mint IN` (bloom `idx_mint`), `signature IN`, block_time range (about 25 daily partitions touched). SELECT DISTINCT signature. Result: signatures found.
- Application-side join: Postgres `trades` (status confirmed, last 24 h window, LIMIT 2000, CP:~512) -> in-scope mints and signatures -> this probe's IN lists; the diff is computed in process (`fold_parity`).

#### API_CONSISTENCY_PARITY.2 break row insert (read-before-write)
- CP:572 `IngestBreak::insert_sql`, sent through `query_raw` with Lane::Writer at CP:742-747. Verbatim:
```
"INSERT INTO pulse.ingest_breaks (kind, slot_from, slot_to, expected, landed, detail) \
 VALUES ('{kind}', {slot_from}, {slot_to}, {expected}, {landed}, '{detail}')"
```
- The only st-api write under `pulse.`. Written only if the probe in .1 shows missing signatures (read-before-write).

#### API_CONSISTENCY_PARITY.3 recheck probe
Same `probe_sql` (CP:445) with the pending pass's own mints, signatures and window (`recheck_once`, CP:~773-800; call CP:783, Lane::Background). Only the count still missing is used; no write.

### API_KOL_FRONTIER
Lane: background. Call sites KL:1149, KL:1168, KL:1514 (CT:981 and CT:1002 are tests). No measurement in top_shapes_7d.tsv. Producer: `KolLeaderboardReconciler` (spawned at crates/st-api/src/main.rs:859-870 when `KOL_SOURCE` is `inhouse` or `both`, the default `both`), loop in KL:1056-1075: every `KOL_LEADERBOARD_REFRESH_SECS` (default 600 s, clamp 300..86,400, KL:278), leader-gated (`writers_leader`). Feature: the Trackers "KOLs" tab (`GET /trackers/kols`, `GET /public/kols`), fed through Redis keys `kols:leaderboard:{daily|weekly|monthly}`.
Mode in prod: `KOL_DAY_INCREMENT=1` (k8s/frankfurt/apps/st-api.yaml:108-109, also staging), i.e. `KolDayMode::On` (st-common kol_day.rs:~55), so the sweep is `sweep_incremental` (KL:1311). The code default is Off (`parse_mode`, kol_day.rs:~62), which runs `sweep` (KL:1227) instead.
Common guard appended to every statement, `kol_mem_guard()` (KL:290): `SETTINGS max_threads = 1, max_bytes_before_external_group_by = {KOL_SPILL_BYTES}, max_bytes_before_external_sort = {KOL_SPILL_BYTES}, max_memory_usage = {KOL_QUERY_MEM_BYTES}, max_execution_time = {KOL_QUERY_MAX_EXECUTION_SECS}` with 500,000,000 bytes memory, spill at half, 120 s.

#### API_KOL_FRONTIER.1 ingest frontier from part metadata
- KL:346 `build_ingest_frontier_parts_sql`, call KL:1149 (`fetch_ingest_frontier`, KL:1145). Verbatim:
```
"SELECT toUnixTimestamp(max(max_time)) FROM system.parts \
 WHERE database = 'pulse' AND table = 'trades' AND active \
   AND max_time > now() - INTERVAL 3 DAY \
 {guard} FORMAT TabSeparated"
```
- system.parts (metadata only, about 140 active parts). Once per sweep. Result: one number.

#### API_KOL_FRONTIER.2 fallback row scan (only if .1 errors or reads epoch)
- KL:372 `build_ingest_frontier_scan_sql`, call KL:1168. Verbatim:
```
"SELECT toUnixTimestamp(max(block_time)) FROM pulse.trades \
 WHERE slot >= (SELECT max(slot) FROM pulse.trades \
                WHERE block_time > now() - INTERVAL 3 DAY) - {INGEST_FRONTIER_BAND_SLOTS} \
   AND block_time > now() - INTERVAL 3 DAY \
 {guard} FORMAT TabSeparated"
```
- pulse.trades; subquery `max(slot)` over 3 daily partitions, outer `slot >= max-1000` and a 3-day block_time bound. Read-before-write: the result decides whether days may be sealed (`may_seal`, KL:872).

#### API_KOL_FRONTIER.3 ClickHouse clock
- KL:567 `build_clock_sql`, call KL:1514 (`ch_clock_ms`, once per incremental sweep): `"SELECT toUnixTimestamp64Milli(now64(3)) FORMAT TabSeparated"`. No table.

### API_KOL_DAY_CHUNK
Lane: background. Call sites KL:1194 (`fetch_chunk`, Off mode) and KL:1595 (`full_pass`, On/Shadow mode). Measured: 32 calls/day, 109.4 GB/day, 15,753,821 rows read per call, 2,731.6 result rows, p95 max 120,031 ms, avg 10,992 ms, 160 bad hours.
Feature and trigger as API_KOL_FRONTIER. In On mode `full_pass` runs for a day with no chunk, a different registry fingerprint, a dirty day (late-write mark or `system.part_log` mutation), the sealing pass, the dup guard, and every `KOL_DAY_FULL_PASS_SECS` (default 3,600 s, clamp 600..21,600) for the unsealed day (`plan_day`, KL:764). Sealed days come from Redis `kols:pnl:v3:*` (key TTL 32 d). Pacing 250 ms between days (`CHUNK_FETCH_PACING_MS`).

#### API_KOL_DAY_CHUNK.1 one UTC day of registry-wallet PnL sums
- KL:459 `build_day_chunk_sql_at` (KL:451 `build_day_chunk_sql` passes `None`), format! at KL:469. Verbatim (real newlines in source):
```
"SELECT trader, mint,
        sumIf(sol_amount_lamports, side = 'buy')  AS buy_sol,
        sumIf(sol_amount_lamports, side = 'sell') AS sell_sol,
        sumIf(token_amount_raw, side = 'buy')     AS buy_tok,
        sumIf(token_amount_raw, side = 'sell')    AS sell_tok
 FROM (
     SELECT trader, mint, side, sol_amount_lamports, token_amount_raw,
            slot, signature, event_index
     FROM pulse.trades
     PREWHERE trader IN ({in_list})
     WHERE ohlc_side_pool = 0 AND block_time >= toDateTime('{start} 00:00:00', 'UTC')
       AND block_time < toDateTime('{end} 00:00:00', 'UTC'){ingest}
     ORDER BY block_time DESC
     LIMIT 1 BY slot, signature, event_index
 )
 GROUP BY trader, mint
 {guard} FORMAT TabSeparated"
```
  `{ingest}` is empty or ` AND ingest_time <= fromUnixTimestamp64Milli(toInt64({f}))` (frontier-bounded full pass). `{in_list}` = sorted base58 registry wallets from Postgres `kol_wallets` (about 109 wallets).
- Table pulse.trades; PREWHERE `trader IN` (bloom `idx_trader`), WHERE `ohlc_side_pool=0`, one day block_time range (one daily partition), optional `ingest_time <=`. Dedup by `ORDER BY block_time DESC LIMIT 1 BY slot, signature, event_index`. GROUP BY trader, mint; four sumIf per group. No LIMIT. Result: one row per (registry trader, mint) traded that day (about 2.7k).
- Application-side join: Postgres registry wallet list -> `IN` list; the per-day sums are added across days and joined to registry identity by wallet in process (`window_rows` KL:944, `build_entries` KL:1007), written to Redis, not ClickHouse.

### API_KOL_DAY_INCREMENT
Lane: background. Call sites KL:1630 (`max_slot_at`, via `full_pass` KL:1580 and `increment`) and KL:1658 (`increment`). On/Shadow mode only. No measurement in top_shapes_7d.tsv.

#### API_KOL_DAY_INCREMENT.1 rows ingested since the last read
- KL:504 `build_day_increment_sql`, format! at KL:517. Verbatim:
```
"SELECT k_trader, k_mint,
        sumIf(k_sol, k_side = 'buy' AND fresh_only)  AS buy_sol,
        sumIf(k_sol, k_side = 'sell' AND fresh_only) AS sell_sol,
        sumIf(k_tok, k_side = 'buy' AND fresh_only)  AS buy_tok,
        sumIf(k_tok, k_side = 'sell' AND fresh_only) AS sell_tok,
        countIf(NOT fresh_only)                      AS dup_keys
 FROM (
     SELECT slot, signature, event_index,
            argMax(trader, block_time)              AS k_trader,
            argMax(mint, block_time)                AS k_mint,
            argMax(side, block_time)                AS k_side,
            argMax(sol_amount_lamports, block_time) AS k_sol,
            argMax(token_amount_raw, block_time)    AS k_tok,
            min(ingest_time) > fromUnixTimestamp64Milli(toInt64({prev_ms})) AS fresh_only,
            max(ingest_time) > fromUnixTimestamp64Milli(toInt64({prev_ms})) AS has_fresh
     FROM pulse.trades
     PREWHERE trader IN ({in_list})
     WHERE ohlc_side_pool = 0 AND slot > {prune_slot}
       AND ingest_time <= fromUnixTimestamp64Milli(toInt64({new_ms}))
       AND block_time >= toDateTime('{start} 00:00:00', 'UTC')
       AND block_time < toDateTime('{end} 00:00:00', 'UTC')
     GROUP BY slot, signature, event_index
     HAVING has_fresh
 )
 GROUP BY k_trader, k_mint
 {guard} FORMAT TabSeparated"
```
- pulse.trades; PREWHERE `trader IN`, `slot > prune_slot` (max slot at the previous frontier minus `PRUNE_BAND_SLOTS` 2,000), `ingest_time <= new frontier`, one-day block_time bound; GROUP BY slot, signature, event_index (dedup by argMax(block_time)); HAVING a copy ingested after `prev_ms`. Result small (registry traders touched in the interval) plus `dup_keys`.
- Read-before-write: `dup_keys > 0` makes the sweep run a full pass (API_KOL_DAY_CHUNK) instead of adding (KL:1665-1672); the result is added to the Redis chunk (`add_rows`).

#### API_KOL_DAY_INCREMENT.2 newest slot at a frontier
- KL:555 `build_max_slot_sql`, format! at KL:557, call KL:1630 (`max_slot_at`). Verbatim:
```
"SELECT max(slot) FROM pulse.trades \
 WHERE block_time >= fromUnixTimestamp64Milli(toInt64({frontier_ms})) - INTERVAL 600 SECOND \
   AND ingest_time <= fromUnixTimestamp64Milli(toInt64({frontier_ms})) \
 {guard} FORMAT TabSeparated"
```
- pulse.trades; block_time within 10 minutes before the frontier and `ingest_time <=` frontier; measured in code comment at 248k rows / 4.6 MiB. Run after every full pass of an unsealed day and after every increment. Result: one number stored as the next increment's prune slot (Redis).

### API_KOL_PART_LOG
Lane: background. Call site KL:1720 (`scan_part_log`, KL:1692). On/Shadow mode only, once per sweep. No measurement in top_shapes_7d.tsv.
#### API_KOL_PART_LOG.1 inserts and mutations into older day partitions
- KL:577 `build_part_log_sql`, format! at KL:579. Verbatim:
```
"SELECT partition_id, countIf(event_type = 'NewPart') > 0, \
        countIf(event_type = 'MutatePart') > 0, \
        toUnixTimestamp64Milli(max(event_time_microseconds)) \
 FROM system.part_log \
 WHERE event_date >= toDate(fromUnixTimestamp64Milli(toInt64({since_ms}))) \
   AND event_time_microseconds >= fromUnixTimestamp64Milli(toInt64({since_ms})) \
   AND database = 'pulse' AND table = 'trades' \
   AND event_type IN ('NewPart', 'MutatePart') \
   AND partition_id >= '{lo}' AND partition_id <= '{hi}' \
 GROUP BY partition_id \
 {guard} FORMAT TabSeparated"
```
- system.part_log (TTL 7 days; scan starts at the Redis cursor minus 120 s overlap, or marks every day if the cursor is older than 6 days). Result: up to 30 rows (one per day partition). Read-before-write: the dirty days become Redis marks (`kols:pnl:late:{day}`, ZADD GT) that force a full pass of that day; the cursor `kols:pnl:v3:partlog_cursor_ms` moves after the marks are stored.

### WT_FILLS_INSERT
Lane: writer. Call site WL:297 `insert_fills`. Not a SELECT. Listed because the shape is in the registry: `INSERT INTO wt.fills ({cols}) SETTINGS insert_deduplication_token = '{token}' FORMAT JSONEachRow\n<rows>` (WL:279-282), 28 columns (`FILL_COLUMNS` 24 + `FILL_COLUMNS_TAIL` 4), chunks of 20,000 rows, 60 s client deadline (WL:296). Caller: `reconcile_now` (wallet_ledger/reconcile.rs:708). Trigger: `ensure_reconciled` (reconcile.rs:~236) from `POST /wallets/{addr}/prewarm` (routes/wallet_ledger.rs:186; router.rs:1556), a one-time RPC walk per wallet, allowance-gated (per caller and fleet), lock in Redis. Read-before-write: see WT_COVERAGE.

### WT_COVERAGE
Lanes: interactive (read), writer (write). Call sites WL:407 (read), WL:502 (INSERT). No measurement in top_shapes_7d.tsv.
Feature: the wallet card's "ledger" source (`wt`) and its ledger status for the Trackers scan popup. Internal state record of how much of a wallet's history is stored.

#### WT_COVERAGE.1 newest coverage generation
- WL:384 `read_coverage`, format! at WL:391, call WL:407 (8 s client deadline, `with_deadline(8, ...)`). Verbatim:
```
"SELECT rev, covered_from_slot, covered_to_slot, walk_complete, stop_reason, pages, \
 txs_walked, fills_written, txs_quarantined, \
 toUnixTimestamp64Milli(oldest_block_time), toUnixTimestamp64Milli(newest_block_time), \
 toUnixTimestamp64Milli(reconciled_at), \
 state, lanes, walk_ms, \
 funder, funder_name, funder_type, funded_lamports, funded_slot, \
 toUnixTimestamp64Milli(funded_at), funding_src \
 FROM wt.wallet_coverage \
 WHERE wallet = '{wallet}' AND parser_version = {parser_version} \
 ORDER BY rev DESC LIMIT 1 FORMAT TSV{guard}"
```
  `{guard}` = `read_guard(5)` (WL:75): ` SETTINGS max_threads = 1, max_execution_time = 5, max_memory_usage = <WT_QUERY_MEM_BYTES default 256 MiB, clamp 64 MiB..1 GiB>, max_bytes_before_external_group_by = <mem/3>, max_bytes_before_external_sort = <mem/3>`.
- wt.wallet_coverage (ORDER BY wallet, parser_version; 688 rows); WHERE equality on both key columns; newest `rev` by ORDER BY ... LIMIT 1 (no FINAL). One row. Not behind the read semaphore.
- Callers: `coverage_of` (reconcile.rs:179) from `ledger_state` (reconcile.rs:206), `ensure_reconciled` (:242), `reconcile_now` (:760). `ledger_state` is called by `ledger_card` (card.rs:806; every scan card build) and `GET /wallets/{addr}/ledger/status` (routes/wallet_ledger.rs:287; router.rs:1563). `ledger_card` is reached through `card::augment_with` (card.rs:1699) from `build_priced_scan` (routes/trackers.rs:1429), i.e. `GET /trackers/{id}/scan`, `GET /wallets/{addr}/scan`, `/scan/core`, their SWR/pre-warm recomputes, and `GET /internal/ai/market/wallet-activity` (IA:3453 `warm_wallet_scan` -> compute_scan_by_wallet).
- Frequency: per scan-card build and per status poll; no cache in front (INFERRED).

#### WT_COVERAGE.2 coverage append
- WL:455 `write_coverage`: `INSERT INTO wt.wallet_coverage FORMAT JSONEachRow\n{line}\n` (WL:504), 15 s deadline. Callers: reconcile.rs:801 (provisional "walking" row), :1212 and :1217 (final rows).
- Read-before-write (c): `reconcile_now` reads coverage (`coverage_of`, reconcile.rs:760, fail closed: a CH error aborts rather than restarting from slot 0) and derives `resume_at = covered_to_slot`, `prior_rev`, then writes `rev = prior_rev + 1` rows and the fills. `ensure_reconciled` reads coverage first and skips the walk when `settled(&c)` (reconcile.rs:~240-250).

### WT_FILLS_READ
Lane: interactive. Call site WL:546 `read_fills` (client deadline = server deadline + 5 s). No measurement in top_shapes_7d.tsv.
#### WT_FILLS_READ.1 a wallet's whole ledger
- Feature: wallet card PnL/positions/activity fold (strict and legacy cards). Caller: card.rs:811 `ledger_card` (`read_fills(wallet, read_row_cap(), 8)`; `WT_CARD_MAX_LEGS` default 200,000, clamp 1,000..2,000,000, card.rs:1736; 8 s). Trigger as WT_COVERAGE.1 (only when coverage exists).
- SQL: WL:532. Verbatim:
```
"SELECT slot, signature, leg_index, side, mint, token_raw, token_decimals, \
 value_kind, value_lamports, quote_mint, quote_raw, quote_decimals, \
 activity, venue, source, toUnixTimestamp64Milli(block_time), \
 tx_fee_lamports, is_fee_payer \
 FROM wt.fills \
 WHERE wallet = '{wallet}' \
 ORDER BY slot, signature, leg_index, ver DESC \
 LIMIT 1 BY wallet, slot, signature, leg_index \
 LIMIT {max_rows} FORMAT TSV{guard}"
```
  `{guard}` = `read_guard(deadline_secs)`.
- wt.fills; WHERE `wallet =` only (sort-key prefix), no slot bound, no time bound. Dedup by `LIMIT 1 BY` with `ver DESC` last in ORDER BY. Result: up to `max_rows` rows (up to 200,000 by default), 18 columns. Protection: process semaphore `WT_READ_CONCURRENCY` (default 2, clamp 1..8, WL:117-130) held across the read, `max_threads = 1`, 256 MiB.

### WT_TRANSFERS_READ
Lane: interactive. Call site WL:658 `read_transfers`. No measurement in top_shapes_7d.tsv.
#### WT_TRANSFERS_READ.1 a wallet's transfer legs
- Feature: Transfers tab for a tracked wallet when the paid provider page is empty or `ST_PAID_RPC=off`. Caller: routes/trackers.rs:464 `ledger_transfers`, from `fetch_transfers_for` (trackers.rs:422, fallback at :450) used by `GET /trackers/transfers` (router.rs:1505), tracker_transfers (trackers.rs:493), wallet transfers `GET /wallets/{addr}/transfers` (router.rs:1586, trackers.rs:731). `limit` clamp 1..500, 5 s deadline.
- SQL: WL:645. Verbatim:
```
"SELECT signature, side, mint, token_raw, token_decimals, \
 toUnixTimestamp64Milli(block_time) \
 FROM wt.fills \
 WHERE wallet = '{wallet}' AND value_kind = 'none' AND token_raw > 0 \
 ORDER BY slot DESC, signature DESC, leg_index DESC, ver DESC \
 LIMIT 1 BY wallet, slot, signature, leg_index \
 LIMIT {max_rows} FORMAT TSV{guard}"
```
- wt.fills; WHERE wallet (prefix), `value_kind = 'none'`, `token_raw > 0`. Same dedup. Newest first, LIMIT up to 500. Same semaphore and guard as WT_FILLS_READ.

### WT_TOKEN_IDENTITY
Lanes: interactive (read), writer (write, st-api and st-indexer). Measured (7d, interactive): 630 calls/day, 81 GB/day, 920,432 rows read per call, 148.9 result rows, p95 max 5,183 ms, avg 1,387 ms, 69 bad hours.
#### WT_TOKEN_IDENTITY.1 stored identity for a mint chunk
- Feature: token identity (symbol, name, image, decimals, supply) of the wallet card's mints; tier 1 of the three-tier resolver. Callers: wallet_ledger/identity.rs:112 `resolve` (`read_token_identities`, 8 s) from card.rs:911; and `strict_mint_facts` (tracker_read.rs:3744, `read_token_identities_with`, concurrency and deadline of the card's budget, 750 ms `IDENTITY_DEADLINE`). Trigger: scan card builds (see WT_COVERAGE.1).
- SQL: WL:766 (read_token_identities_with, chunks of 200, `IDENTITY_CHUNK` WL:699, 4 chunks at a time `IDENTITY_CONCURRENCY`). Verbatim:
```
"SELECT mint, symbol, name, image_uri, json_uri, decimals, decimals_known, \
 supply_raw, supply_known, token_program, src, toUnixTimestamp64Milli(fetched_at) \
 FROM wt.token_identity WHERE mint IN ({list}) \
 ORDER BY mint, ver DESC LIMIT 1 BY mint FORMAT TSV{guard}"
```
  `{guard}` = `read_guard(5)`. Call WL:776 (8 s `with_deadline`).
- wt.token_identity (ORDER BY mint, chain; 1.86M rows); WHERE `mint IN`; newest `ver` per mint by `LIMIT 1 BY mint`. Note: no `chain` predicate; the sort key is (mint, chain). Result: one row per stored mint.
- App-side join and read-before-write: mints with no or non-naming row go to the market resolver, then the chain (`onchain_identity::fetch_identities`), then back as an INSERT (next sub-entry); the decision `needs_fetch(stored, now_ms)` is made on the SELECT result (identity.rs:~150).
#### WT_TOKEN_IDENTITY.2 identity write
- WL:927 `build_identity_insert_sql`: `INSERT INTO wt.token_identity ({cols}) FORMAT JSONEachRow\n...` 14 columns (WL:~865), call WL:981 (20 s deadline), from identity.rs:213 and identity.rs:496.
- Other users of the same shape id outside st-api (not mine): crates/st-indexer/src/identity_ch.rs:772, :906 (system.columns / system.tables metadata reads of wt.token_identity, Lane::Writer), :1016 and :1034 (inserts).

### AI_MIGRATIONS
Lane: ai. Call site IA:1444-1448 (`internal_market_migrations`, IA:1427). No measurement in top_shapes_7d.tsv.
- Feature: the AI assistant tool `get_recent_migrations` (st-ai engine/client.py:952 `recent_migrations` -> `GET /internal/ai/market/recent-migrations?limit=N`, router.rs:677; route group `internal_ai_market`, concurrency limit 4, router.rs:~662-718; internal token auth).
- Protection: in-process answer cache 30 s keyed `migrations:{limit}` (IA:1196 `MARKET_READ_CACHE_TTL`, lookup IA:1432), client deadline 12 s (`MARKET_READ_DEADLINE`), server 10 s, 512 MiB, result byte cap 16 KiB, rows 1..100 (default 20).
#### AI_MIGRATIONS.1 graduations in the last 24 h
- IA:1310 `migrations_sql`. Verbatim:
```
"SELECT mint, toUnixTimestamp64Milli(migrated_at) AS migrated_at_ms, \
 target_dex, count() OVER () AS total \
 FROM (SELECT mint, max(block_time) AS migrated_at, \
 argMax(target_dex, block_time) AS target_dex \
 FROM pulse.graduations \
 WHERE block_time >= toDateTime64('{from}', 3, 'UTC') \
 GROUP BY mint) \
 ORDER BY migrated_at DESC \
 LIMIT {limit} \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
- pulse.graduations (ORDER BY mint, 516k rows); WHERE block_time >= now-24 h (no PK use, whole table scan of a small table, INFERRED); GROUP BY mint; window total via `count() OVER ()`. Result up to 100 rows.
- Application-side join: the mints go to `ch.fetch_token_identity(&mints)` (IA:1470; API_IDENTITY_LOOKUP.1) to attach symbol/name.

### AI_PULSE_WINDOW
Lane: ai. Call sites IA:1671 and IA:1676, run concurrently with `try_join!` under a 12 s deadline. Measured: 265 calls/day, 37.3 GB/day, 2,707,497 rows per call, 1 result row, p95 max 2,144 ms, avg 218 ms, 167 bad hours.
- Feature: AI tool `get_market_pulse` (client.py:960 -> `GET /internal/ai/market/pulse`, router.rs:681; handler IA:1651). Answer cached 30 s under key `pulse` (IA:1653).
#### AI_PULSE_WINDOW.1 trades, active mints, active traders in the last hour
- IA:1557 `pulse_trades_sql`. Verbatim:
```
"SELECT count() AS trades, uniqExact(mint) AS active_mints, \
 uniqExact(trader) AS active_traders \
 FROM pulse.trades WHERE ohlc_side_pool = 0 AND block_time >= {from} \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
  `{from}` = `toDateTime64('<now-1h>', 3, 'UTC')` (IA:1550 `ch_datetime`).
- pulse.trades; WHERE `ohlc_side_pool=0` and block_time >= now-1 h (partition-pruned to 1 to 2 days). Full-column scan of the last hour (about 2.7M rows). One row, no dedup (counts raw rows).
#### AI_PULSE_WINDOW.2 launches and migrations in the last hour
- IA:1572 `pulse_events_sql`. Verbatim:
```
"SELECT \
 (SELECT uniqExact(mint) FROM pulse.creates WHERE block_time >= {from}) AS launches, \
 (SELECT uniqExact(mint) FROM pulse.graduations WHERE block_time >= {from}) AS migrations \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
- pulse.creates and pulse.graduations; block_time >= now-1 h; two scalar subqueries. One row.

### AI_TOKEN_SUMMARY
Lane: ai. Call sites IA:1958, 1959, 1961 (token analysis) and IA:2652, 2653 (trader breakdown). Measured: 81 calls/day, 42.2 GB/day, 8,471,102 rows per call, 1 result row, p95 max 8,010 ms, avg 673 ms, 118 bad hours.
- Features: AI tool `get_token_analysis` (client.py:975 -> `GET /internal/ai/market/token-analysis?mint=`, router.rs:685, handler IA:1941, cached 30 s per mint, IA:1947) and the launch/migration half of `get_token_traders` (below). Mint is guarded by `validated_analysis_mint` (IA:1730).
#### AI_TOKEN_SUMMARY.1 launch row
IA:1739 `token_launch_sql`:
```
"SELECT toUnixTimestamp64Milli(min(block_time)) AS launched_ms, \
 argMin(creator, block_time) AS creator, argMin(venue, block_time) AS venue, \
 count() AS n \
 FROM pulse.creates WHERE mint = '{mint}' \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
pulse.creates, `mint =` (PK point). One aggregate row.
#### AI_TOKEN_SUMMARY.2 migration row
IA:1751 `token_migration_sql`:
```
"SELECT toUnixTimestamp64Milli(max(block_time)) AS migrated_ms, \
 argMax(target_dex, block_time) AS target_dex, count() AS n \
 FROM pulse.graduations WHERE mint = '{mint}' \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
pulse.graduations, `mint =` (PK point). One row.
#### AI_TOKEN_SUMMARY.3 30-day trade summary of one mint
IA:1762 `token_trades_sql` (call IA:1961-1965):
```
"SELECT count() AS trades, uniqExact(trader) AS traders, \
 toUnixTimestamp64Milli(min(block_time)) AS first_ms, \
 toUnixTimestamp64Milli(max(block_time)) AS last_ms, \
 countIf(side = 'buy') AS buys, countIf(side = 'sell') AS sells \
 FROM pulse.trades WHERE ohlc_side_pool = 0 AND mint = '{mint}' AND block_time >= {from} \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
`{from}` = now minus 30 days (`TOKEN_ANALYSIS_TRADE_WINDOW_DAYS`, IA:1525). pulse.trades; `mint =` via bloom `idx_mint` over up to 30 daily partitions (this is the 8.5M rows/call), `ohlc_side_pool=0`. One row; no dedup.
- The three statements run concurrently (`try_join!`, 12 s). Afterwards a fourth read of pulse.creates for the same mint: API_IDENTITY_LOOKUP.1 (IA:2004, symbol/name). A mint with no row in any of the three is a 404 (`token_never_seen`).
- In `get_token_traders` the same launch and migration statements are re-issued (IA:2652-2653), so one traders call reads pulse.creates and pulse.graduations for the mint again even when `get_token_analysis` just did (cached 30 s per tool read, keys `analysis:{mint}` and `traders:{mint}:{limit}` are separate).

### AI_TOKEN_TRADERS
Lane: ai. Call sites IA:2643, 2648, 2654 (`internal_market_token_traders`, IA:2623). No measurement in top_shapes_7d.tsv (below the cut).
- Feature: AI tool `get_token_traders` (client.py:991 -> `GET /internal/ai/market/token-traders?mint=&limit=`, router.rs:689). Cached 30 s per (mint, limit) (IA:2631). Five statements concurrently under 12 s. Other inputs: KOL names from Redis `kols:leaderboard:*` (IA:2328 `fetch_kol_boards`, 2 s).
#### AI_TOKEN_TRADERS.1 per-trader aggregate
IA:2126 `token_traders_sql`:
```
"SELECT trader, countIf(side = 'buy') AS buys, countIf(side = 'sell') AS sells, \
 sumIf(sol_amount_lamports, side = 'buy') AS bought_lamports, \
 sumIf(sol_amount_lamports, side = 'sell') AS sold_lamports, \
 sumIf(token_amount_raw, side = 'buy') AS bought_raw, \
 sumIf(token_amount_raw, side = 'sell') AS sold_raw, \
 toUnixTimestamp64Milli(min(block_time)) AS first_ms, \
 toUnixTimestamp64Milli(max(block_time)) AS last_ms, \
 count() OVER () AS total \
 FROM (SELECT trader, side, sol_amount_lamports, token_amount_raw, block_time \
 FROM pulse.trades WHERE ohlc_side_pool = 0 AND mint = '{mint}' AND trader != '' AND block_time >= {from} \
 LIMIT 1 BY signature, event_index) \
 GROUP BY trader \
 ORDER BY if(sumIf(token_amount_raw, side = 'buy') > 0, \
 sumIf(sol_amount_lamports, side = 'sell') \
 - (sumIf(sol_amount_lamports, side = 'buy') / sumIf(token_amount_raw, side = 'buy')) \
 * least(sumIf(token_amount_raw, side = 'sell'), sumIf(token_amount_raw, side = 'buy')), \
 toFloat64(sumIf(sol_amount_lamports, side = 'sell'))) DESC \
 LIMIT {limit} \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
pulse.trades; mint equality (bloom), 30 d, `ohlc_side_pool=0`, `trader != ''`; dedup `LIMIT 1 BY signature, event_index` (note: `LIMIT 1 BY` with no ORDER BY inside, so which copy is kept is arbitrary); GROUP BY trader; ORDER BY the realized-PnL expression; LIMIT 1..100 (default 20). This runs as the service credential (not `st_ai_ro`) because it reads sol_amount_lamports, which `st_ai_ro` cannot.
#### AI_TOKEN_TRADERS.2 last usable trade (mark)
IA:2159 `token_mark_sql`:
```
"SELECT toUnixTimestamp64Milli(max(block_time)) AS marked_ms, \
 argMax(sol_amount_lamports, block_time) AS mark_lamports, \
 argMax(token_amount_raw, block_time) AS mark_raw, count() AS n \
 FROM (SELECT sol_amount_lamports, token_amount_raw, block_time \
 FROM pulse.trades WHERE ohlc_side_pool = 0 AND mint = '{mint}' AND block_time >= {from} \
 AND token_amount_raw > 0 AND sol_amount_lamports > 0 \
 LIMIT 1 BY signature, event_index) \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
pulse.trades, same predicate plus amounts > 0; one row. Reads the same mint-30-day rows as .1 a second time.
#### AI_TOKEN_TRADERS.3 persisted launch cohort
IA:2179 `token_cohort_sql`:
```
"SELECT creator, anchored, snipers, bundlers, insiders \
 FROM pulse.cohorts WHERE mint = '{mint}' \
 ORDER BY updated_at DESC LIMIT 1 \
 SETTINGS max_threads = 2, max_memory_usage = {MARKET_READ_MAX_MEMORY_BYTES}, \
 max_execution_time = {MARKET_READ_MAX_SECS} \
 FORMAT TabSeparated"
```
pulse.cohorts (ORDER BY mint), `mint =`, newest `updated_at`, LIMIT 1 (no FINAL). One row.
- The other two statements of the five are AI_TOKEN_SUMMARY.1 and .2. Application-side joins: sniper/bundler/insider wallets from .3 and creator from AI_TOKEN_SUMMARY.1 (fallback: cohort creator) are matched against .1's trader rows in process (`trader_flags`, IA:2434), KOL names from Redis.

### AI_MARKET_PROBE
Lane: ai. Call sites IA:3685, 3697, 3706 (`internal_market_guardrails`, IA:3667), run as the read-only role `st_ai_ro` (`query_raw_as`). Feature: boot gate of the free-form `query_market` tool: st-ai calls `GET /internal/ai/market/guardrails` (client.py:1052; router.rs:703) in a background task at boot and again after a 60 s retry cooldown only while unverified (`GUARDRAIL_RETRY_COOLDOWN_SECS`, client.py:1096; 15 s timeout, client.py:1107); a definitive verdict is cached for the process.
#### AI_MARKET_PROBE.1 18 refusal probes and 2 sentinel statements
- `GUARDRAIL_PROBES` (IA:3528-3575), 18 table-free statements, each must be refused with code 452, e.g. `SELECT 1 SETTINGS max_rows_to_read = 999999999`, `SELECT 1 SETTINGS max_rows_to_read = 0`, `... max_bytes_to_read = 1099511627776`, `... max_bytes_to_read = 0`, `... max_execution_time = 604800`, `... = 0`, `... max_memory_usage = 1099511627776`, `... = 0`, `... max_memory_usage_for_user = 1099511627776`, `... = 0`, `... max_concurrent_queries_for_user = 10000`, `... = 0`, `... max_result_rows = 1000000000`, `... = 0`, `... max_threads = 16`, `... read_overflow_mode = 'break'`, `... result_overflow_mode = 'break'`, `... log_query_threads = 1`.
- `GUARDRAIL_SENTINEL_PROBE` (IA:3577): `("SELECT getSetting('max_threads') SETTINGS max_threads = 0", "SELECT getSetting('max_threads')")`.
- No table read. Counted here because they carry a shape.

### AI_MARKET_SCHEMA
Lane: ai. Call site IA:3924 (`internal_market_schema`, IA:3902), as `st_ai_ro`. Feature: AI tool `describe_market_schema` (client.py:1023 -> `GET /internal/ai/market/schema[?table=]`, router.rs:709). Not cached (IA doc comment); called before each `query_market` composition (registry.py:1436).
#### AI_MARKET_SCHEMA.1 table list
IA:3824:
```
"SELECT name FROM system.tables WHERE database = '{MARKET_SCHEMA_DATABASE}' \
 ORDER BY name FORMAT TabSeparated"
```
(`MARKET_SCHEMA_DATABASE` = "pulse".)
#### AI_MARKET_SCHEMA.2 columns of one table
IA:3831:
```
"SELECT name, type FROM system.columns \
 WHERE database = '{MARKET_SCHEMA_DATABASE}' AND table = '{table}' \
 ORDER BY position FORMAT TabSeparated"
```
`{table}` passes `validated_schema_table` (bare identifier, <= 64 chars). Because the role's grant is column-limited, the answer only lists what `st_ai_ro` may read (see the AI section of the other-crate table).

### AI_MARKET_SQL
Lane: ai. Production call site IA:4162-4171 (`internal_market_query`, IA:4146); CT:890 is a test. Measurement: none in top_shapes_7d.tsv (the "ai" lane rows there are the direct reads above).
- Feature: AI tool `query_market` (free-form read-only SQL composed by the model; client.py:1033 -> `POST /internal/ai/market/query`, router.rs:713). Offered to the model only after the guardrail probe passes (registry.py:2548). At most 2 calls per turn (tool description, registry.py:1467; enforced in agent/tools/market.py:~1483). Never cached.
#### AI_MARKET_SQL.1 model-authored statement
- SQL text is whatever the model wrote (max 8,000 chars, `MAX_QUERY_SQL_CHARS` IA:3846, non-empty), passed verbatim; the handler inspects nothing (IA:4146 doc). Attribution and bounds ride as URL settings (`market_query_settings`, IA:4034): `default_format=JSONCompact`, `wait_end_of_query=1`, `read_overflow_mode=throw`, `result_overflow_mode=throw`, `max_execution_time=10`, `log_comment=shape=ai_market_sql lane=ai conversation=<uuid|none>`.
- Executed as `st_ai_ro` (profile `st_ai_sql`, k8s/frankfurt/data/clickhouse.yaml:1188-1333): `max_execution_time 30`, `max_rows_to_read 40,000,000` (pre-read estimate guard), `max_bytes_to_read 2 GiB`, `max_memory_usage 1.5 GB`, `max_memory_usage_for_user 3 GB`, `max_concurrent_queries_for_user 4`, `max_result_rows 1000`, `readonly=2`. Handler concurrency limit 4 (router.rs:~718). Relay caps: 100 rows, 32 KiB.
- What the agent is allowed to read (grants, clickhouse.yaml:1348-1384): `SELECT` on `pulse.creates` (all columns), `pulse.graduations` (all columns), `pulse.trades` only these 17 columns (block_time, slot, signature, event_index, mint, trader, creator, side, ix_name, token_decimals, token_decimals_known, token_decimals_authority, token_decimals_source, is_mayhem, ingest_time, venue, writer_epoch), `system.tables`, `system.columns`. No sol_amount_lamports, token_amount_raw, no other pulse table. What the agent is told: only the tool descriptions (agent/tools/registry.py:1430-1490) and the schema it fetches itself; no table names are in the prompt (grep of crates/st-ai/src for `pulse.` finds only comments/docstrings). The tool description steers it away from per-wallet history and from recomputing the cached tools.


# 3. Feature-to-query map

How to read it. "Needed to build the response" means statements the code can issue while serving that response. Statements marked (RAM) are not queries: the registry holds the data in memory, filled earlier by the background statements named in Part B "Token card assembly". All route handlers are in `crates/st-indexer/src/http_server.rs` (router `build_router` `:12273-12381`); details and cache layers are in 3.2.

## 3.1 The map

| Feature (route) | Statements (shape.n) needed to build the response | Tables touched |
|---|---|---|
| Token page: card for a mint in the registry (`GET /pulse/token/{mint}`, `http_server.rs:8120`) | none (RAM: `served_card`, `registry/served_quote_fee.rs:327`). Fields were filled earlier by creates_lookup, token_card_hydrate, identity_lookup, window_backfill, card_base / card_base_bulk, ath_seed, dex_checked_*, holder_book_meta_lookup, holder_meta, cohort_backfill, coverage_lookup | (earlier fills) creates, token_card, wt.token_identity, trades, mint_daily, mint_price_summary, candles_1m, dex_checked, holder_book_meta, holder_state, holder_snapshots, cohorts, coverage |
| Token page: cold card, mint not in registry (`GET /pulse/token/{mint}`, `handle_token` `:8151`; also search cold arm and `/open`) | `cold_card_from_token_card` (`search_ch.rs:3678`): search_mint_in.8 (token_card FINAL), .5 (metrics from trades), .6 and .7 (mint_price_summary last_ts), .9 (pools), .10 (mint_daily max high), cohorts via `cohort_backfill::stored_cohort`; then 0-1 each of .12 (Mayhem), .15 (candles_1m_last_close), .11 (dex_checked), .14 (holder_snapshots), holder_state owners; minimal card .16 (mint_daily + creates) when no token_card row. About 11-13 statements, six in one `tokio::join!` (`search_ch.rs:3702`) | token_card, trades, mint_price_summary, mint_daily, pools, cohorts, candles_1m_last_close, dex_checked, holder_snapshots, holder_state, creates |
| Token page open bundle (`GET /terminal/{mint}/open`, `:7083`) | candles window (chart_1s/chart_1m, optionally chart_day_bounds, chart_trades_exist, chart_from_trades), terminal_first_fill (mint_first_fill + mint_price_summary), terminal_completeness (coverage), terminal_token_anchor (candles_1m x2, candles_1m_last_close, mint_daily; only when the mint is not in the registry), cold card (above, only when not in registry), tape_page (cold branch only; hot is RAM), trader_book_seed (via `ram_top_traders`), creates_lookup genesis row (cold tape) | candles_1s, candles_1m, candles_1m_day_high, mint_price_summary, mint_first_fill, coverage, candles_1m_last_close, mint_daily, trades, trader_pnl_daily, creates + the cold card tables |
| Chart (`GET /terminal/{mint}/candles`, `:1526`; `POST /terminal/candles/mini`, `:8247`) | chart_1s or chart_1m (rung: candles_1s, candles_1m, candles_usd_*, candles_q_*, pool_candles_*), chart_day_bounds (candles_1m_day_high, 1m rung only), chart_trades_exist (trades) after an empty read, chart_from_trades (raw fold of trades), chart_carry_close (candles_1s/1m), terminal_first_fill (first bar open), terminal_pools.4 (pool membership when `?pool=`), candle_backfill coverage reads (`candle_quote_backfill::coverage`, `candle_pool::covered`: system.tables, ledgers, watermark) | candles_1s, candles_1m, candles_1m_day_high, candles_usd_1s/1m, candles_q_1s/1m, pool_candles_1s/1m, trades, mint_first_fill, mint_price_summary, pools, candles_1m_backfill_ledger, candle_day_trust, system.tables |
| Trade tape (`GET /terminal/{mint}/trades`, `:4569`; WS tape rooms use RAM) | tape_page.1/.2 (trades, keyset paged), tape_page.3 (mint_price_summary last_ts anchor), terminal_pools.4 (pool filter), creates_lookup (genesis row) | trades, mint_price_summary, pools, creates |
| Top traders tab (`GET /terminal/{mint}/top-traders`, `:9243`) | top_traders.1/.2 (trades) or top_traders_rollup.1 (trader_pnl_daily UNION ALL trades, flag `TRADER_ROLLUP_READ`), trader_book_seed.1, trader_funders.1-3 (wallet_links), terminal_holder_flows.1 (transfers), terminal_holder_fanout.1 (transfers); `funder_on_demand` request for missing funder rows | trades, trader_pnl_daily, wallet_links, transfers |
| Holders tab (`GET /terminal/{mint}/holders`, `:8785`) | holder_book_read.1 (holder_book), holder_book_meta_lookup, holder_state_owners.1-3 (holder_state), terminal_holder_flows.1, terminal_holder_fanout.1, top_traders (same aggregate as the top traders tab, 20 s shared cache), trader_funders | holder_book, holder_book_meta, holder_state, transfers, trades, trader_pnl_daily, wallet_links |
| Pools tab and pool header (`GET /pulse/token/{mint}/pools`, `:8293`; `?pool=` on snapshot) | terminal_pools.2 (pool list), .3, .4, .6 (existence ladder over creates, pools, mint_daily, trades), .1 (24 h activity per pool over trades, cached 300 s), .5 (last fill per pool) | pools, trades, creates, mint_daily |
| Dev tokens tab (`GET /terminal/{mint}/dev-tokens`, `:8547`) | dev_tokens.1-5 (creates by `creator`, graduations); st-api `api_created_mints.1` serves the same tab for a wallet page (`routes/wallets.rs`) | creates, graduations |
| Marks (event markers on the chart) (`GET /terminal/{mint}/marks`, `:3718`; `POST .../marks/wallets`, `:3950`) | terminal_marks.1/.2 (trades_marks or trades, `arrayJoin` over cohort lists), .3 (trades_marks_coverage + mint_daily_repair_pending switch), .4 (graduations, dex_orders, fee_claims, token_boosts, creates) | trades_marks, trades, trades_marks_coverage, mint_daily_repair_pending, graduations, dex_orders, fee_claims, token_boosts, creates |
| Status / history completeness (`GET /terminal/{mint}/status`, `:6489`; status push lane) | terminal_completeness (coverage), token_completeness (open check, once per fresh open) | coverage, token_completeness |
| First candle jump (`GET /terminal/{mint}/first-candle`, `:6578`) | terminal_first_candle (mint_price_summary) and terminal_token_anchor (candles_1m x2, candles_1m_last_close, mint_daily) in parallel | mint_price_summary, candles_1m, candles_1m_last_close, mint_daily |
| Liquidity events (`GET /terminal/{mint}/liquidity`, `:4483`) | liquidity_events.1 (keyset paged) | liquidity_events |
| Token search (`GET /search`, `:12142`) | warm hits from RAM; cold arm `search_cold_tokens` (`:12219`): search_mint_in.1-.7 (token_card, creates by name/symbol, mint_price_summary, trades) | token_card, creates, mint_price_summary, mint_daily, trades |
| Position cards, batch (`POST /pulse/tokens`, `:8216`) | per mint: warm card (RAM) else cold-facts cache else `token_batch::cold_pass`: tokens_batch_cold (4 key-pruned batch reads for up to 100 mints: token_card, mint_price_summary, last traded candle, holder_snapshots) | token_card, mint_price_summary, candles_1m, holder_snapshots |
| Pulse boards and discover (`/pulse/new`, `/pulse/final_stretch`, `/pulse/migrated`, `/discover/*`, `http_server.rs:12273-12290`) | no ClickHouse statement found on the request path: handlers read registry page functions (`handle_new` `:523-565`, `board_page`). INFERRED that all ClickHouse reads behind these boards ran earlier in the background fills listed under "Token card assembly". Not traced further | (RAM) |
| Portfolio and positions (st-api `/portfolio*`, `/trades`, `/portfolio/pnl/calendar`) | api_identity_lookup.1 (creates), api_last_trade_price.1 (candles_1m_last_close), api_cost_basis_lookup.1a/.1b/.2 (trades, transfers), plus Postgres positions (not ClickHouse) | creates, candles_1m_last_close, trades, transfers |
| Wallet page dev tab and tracker token meta (st-api `routes/wallets.rs`, `/trackers/tokens-meta`, `/public/tokens-meta`, strict wallet card) | api_created_mints.1, api_identity_lookup.1, wt_token_identity.1 (+ api_identity_lookup for unanswered mints) | creates, wt.token_identity |
| Wallet tracker ledger (st-api `wallet_ledger/*`) | wt_fills_read.1, wt_transfers_read.1, wt_coverage.1/.2, wt_token_identity.1/.2, wt_fills_insert | wt.fills, wt.wallet_coverage, wt.token_identity |
| Bot dev launches (st-api `GET /bots/{id}/dev-launches`) | api_bot_dev_launches.1 (creates via projection `p_by_creator`), .2 (token_card), .3 (trades, create-slot Mayhem read) | creates, token_card, trades |
| KOL leaderboard (st-api `providers/kol_leaderboard.rs`, increment mode in production: `k8s/frankfurt/apps/st-api.yaml:108`) | api_kol_frontier.1-.3, api_kol_part_log.1, api_kol_day_increment.1/.2, api_kol_day_chunk.1 (per day, `trader IN` of the KOL wallets) | trades, system.parts, system.part_log |
| AI agent tools (st-ai calls st-api `/internal/ai/market/*`, `routes/internal_ai.rs`) | ai_migrations.1, ai_pulse_window.1/.2, ai_token_summary.1-.3, ai_token_traders.1-.3 (+ api_identity_lookup.1), ai_market_schema, ai_market_probe, ai_market_sql (model-written SQL as `st_ai_ro`) | graduations, creates, trades, cohorts, system.tables, system.columns |
| MCP tools (st-mcp) | no direct SQL; calls st-api `/portfolio*` (above) | see portfolio |
| Bot gate / sniper / copytrade / engine | no ClickHouse reads found in `st-botd`, `st-sniper`, `st-copytrade`, `st-engine`; st-botd calls st-wallet-tracker HTTP; st-wallet-tracker itself reads prod `pulse.candles_1m*`, `pulse.trades` and `wt.*` (Part F extra deliverable 2) | (candles_1m, candles_1m_day_high, candles_1m_last_close, trades, wt.fills) |
| Funding / insider graph (Top Traders funding column, cohort insiders) | insider_graph.1 (warm load of wallet_links), .2 (batched final-link lookup), .3 (point check, read-before-write) | wallet_links |
| WS rooms: candle ring, room seeding, table windows | same shapes as the HTTP chart, tape and top traders: ring hydration (chart_1s/chart_1m, background SETTINGS, interactive tag), `room_seed.rs:484-510`, `table_window_live.rs:470`, `holder_flows_live.rs:1613`, `trader_book.rs:1127` | as above |
| Ingest-break watch (live status banner) | terminal_resync.1 (`pulse.ingest_breaks FINAL`) | ingest_breaks |

## 3.2 Features whose single response needs several tables

1. Cold token card: up to 11-13 statements over token_card, trades, mint_price_summary, mint_daily, pools, cohorts, candles_1m_last_close, dex_checked, holder_snapshots, holder_state, creates. Assembled in `cold_card_from_token_card` (`search_ch.rs:3678-3918`); see "Token card assembly" in 3.4.
2. Chart: one request can touch a candle rung, `candles_1m_day_high` (day pruning), the raw `trades` table (existence probe, then raw fold), the quote and pool coverage ledgers, `mint_first_fill` and `mint_price_summary` (first bar), `pools` (membership); ladder in 3.3.
3. Holders and top traders tabs: the tab body needs holder_book, holder_state, holder_book_meta, trades (or trader_pnl_daily plus trades), transfers (flows and fan-out) and wallet_links (funders). Application-side joins feed the wallet list into the next statements (Part A joins).
4. `/open`: candle window, completeness, first fill, token anchor, cold card, cold tape and trader book seed in one request (`http_server.rs:7083-7280`).
5. Pools header: `pools` list, plus an activity scan of `trades` unioned over the mint and the quote mints of its pools, plus a mint-existence ladder across creates, pools, mint_daily and trades (`terminal/pools.rs:2395`, Part A).
6. Dev tokens (enriched): creates (twice) plus graduations (`terminal/dev_tokens.rs:116-143`).
7. Counters and ATH on a card (background): mint_daily sums (`card_base`), raw trades (`ath_seed`, `counters_split`, `counters_rebuild`), mint_price_summary, candles_1m clean check, token_card ATH floor (Part B).

## 3.3 Indexer HTTP route table and chart read ladder (Part A)

### Part A: Interactive terminal and chart reads (S1)

### Indexer HTTP route table


Router: `build_router` http_server.rs:12273-12381. Every route is wrapped by `observe_terminal_request` (12342), gzip and permissive CORS. Handler line numbers are the `async fn` lines. "Shapes" lists the shape ids this slice owns that the handler can issue; shapes owned by other slices are noted as "(other slice)" only where they sit on the same call path.

| Route | Method | Handler (file:line) | S1 shapes it can issue | Cache / coalescer / admission in front |
|---|---|---|---|---|
| `/terminal/{mint}/candles` | GET | `handle_candles` http_server.rs:1526 -> `handle_candles_tagged` 1655 | chart_1s, chart_1m (also pool_candles_* and candles_usd_* and candles_q_* tables, tagged by table name), chart_from_trades, chart_trades_exist, chart_day_bounds, chart_carry_close (count mode), terminal_pools (pool membership, 1731), terminal_first_fill (`first_fill_open::ensure`, 1870/2404/2619); (other slice) candle_backfill coverage reads | RAM ring `candle_ring` for window reads (2792); page cache `candles/page_cache.rs` TTL 5 s, 1024 entries, 32 MiB (count mode); candle coalescer `candle_coalesce` (1 s in-flight TTL, key = mint+sql+arm+from+to+history word); probe negative cache (10 s default); count-mode admission `CANDLE_PAGE_SEM` 24 permits + 64 mint stripes x 4 permits, 500 ms wait (2541-2551); raw-scan semaphore 2 permits, 2.5 s wait (candles.rs:2119-2131); `with_usd=1` runs two reads in parallel (1585) |
| `/terminal/candles/mini` | POST | `handle_candles_mini` 8247 -> `candles/mini.rs` respond | chart_1s, chart_1m via `fetch_candles_shaped_with_trust` with `RawArm::RefusedUnprobed` (mini.rs:339) | `MiniCandlesState` (mini.rs); never the raw arm, no existence probe |
| `/terminal/{mint}/open` | GET | `handle_terminal_open` 7083 | chart_* (window read, NOT via ring: `fetch_candles_with_client` 7126), terminal_first_fill (7123), terminal_completeness (`build_status` 7277), terminal_token_anchor (`read_token_anchor` 7148, only when mint not in registry), tape_page (cold branch, `fetch_anchored_tape` 6790), trader_book_seed (via `ram_top_traders` -> `trader_book::ensure` 9631); (other slice) cold card search_ch | tape/holders/top traders first paint is RAM (`open_tape_page`, `open_holders_page`, `build_snapshot`); no CH cache for candles here |
| `/terminal/{mint}/trades` | GET | `handle_terminal_trades` 4569 (`serve_trades_since` 4955 for `?since=`) | tape_page, terminal_pools (membership probe 4610); (other slice) creates_lookup (genesis row 4798/4803) | RAM tape first when it fills the page (4653-4695, zero CH); no cache or coalescer for the CH path; 5 s guard (`TERMINAL_TRADES_MAX_SECS`); two-stage newest-hour read (trades.rs:814) |
| `/terminal/{mint}/liquidity` | GET | `handle_terminal_liquidity` 4483 | none (liquidity_events shape, other slice) | none |
| `/terminal/{mint}/marks` | GET | `handle_marks` 3718 | terminal_marks (trade lane + event lanes + slim coverage + creates creator 3627) | marks cache TTL 60 s past / 10 s live / 5 s unsettled (marks.rs:153-158); per-window flight lock (marks.rs:3044); scan permits `MARKS_SCAN_CONCURRENCY` default 2, 2.5 s wait (marks.rs:203, 292); slim-coverage cache 60 s |
| `/terminal/{mint}/marks/wallets` | POST | `handle_marks_wallets` 3950 | terminal_marks (wallet lane) | same marks cache/permit machinery plus per-IP in-flight limiter (marks.rs:3725), body limit |
| `/terminal/{mint}/snapshot` | GET | `handle_snapshot` 10518 | terminal_pools only when `?pool=` is given (`fetch_pool_row` 10562, `build_pool_snapshot` 10598); trader_book_seed via `ram_top_traders` | card/holders/traders from RAM; pool header uses the 24 h activity cache (TTL 300 s, pools.rs:2566) |
| `/terminal/{mint}/holders` | GET | `handle_holders` 8785 | top_traders (+top_traders_rollup when TRADER_ROLLUP_READ=on), terminal_holder_flows, terminal_holder_fanout, holder_book_read, holder_state_owners (via `durable_book_top` 9092 and `fetch_listed_balances`), trader_book_seed; (other slice) holder_book_meta_lookup | per-mint aggregate cache 20 s + single-flight + 90 s stale-while-revalidate + failure cooldown (traders.rs:736, 904, 923); holder-flows cache 20 s (holder_flows.rs:120); listed-balances cache 10 s + single-flight (listed_holders.rs:58); durable-book read budget 1.5 s (http_server.rs:9170) |
| `/terminal/{mint}/top-traders` | GET | `handle_top_traders` 9243 | top_traders, top_traders_rollup, trader_book_seed, trader_funders, terminal_holder_flows, terminal_holder_fanout | same aggregate cache as /holders (one scan serves both panels); holder-flows cache 20 s; funders: no cache (5 s deadline, traders.rs:2182) |
| `/terminal/{mint}/holders/window` | GET | `handle_holders_window` 9498 | none (RAM only) | n/a |
| `/terminal/{mint}/traders/window` | GET | `handle_traders_window` 9508 | none (RAM only) | n/a |
| `/terminal/{mint}/dev-tokens` | GET | `handle_dev_tokens` 8547 (enriched variant 8631 when `DEV_TOKENS_ENRICH=on`) | dev_tokens | enriched only: per-creator list cache TTL 15 s, max 512 (dev_tokens.rs:607-609) with per-creator lock; plain variant: none |
| `/terminal/{mint}/status` | GET | `handle_terminal_status` 6489 -> `build_status` 7277 | terminal_completeness | none |
| `/terminal/{mint}/first-candle` | GET | `handle_first_candle` 6578 | terminal_first_candle, terminal_token_anchor (run in parallel, 6609) | none (anchor read unconditionally per call when `TERMINAL_TOKEN_ANCHOR` is not off, default on, token_anchor.rs:62) |
| `/pulse/token/{mint}/pools` | GET | `handle_token_pools` 8293 | terminal_pools (pool list 8386, mint-existence ladder 8411, 24 h activity book 8456) | mint-seen cache 60 s TTL / 16,384 entries (pools.rs:1702-1707) + trades-probe in-flight 2 and 30 probes per 60 s (1726-1742); activity book cache TTL 300 s with 4 concurrent reads (2566-2582); pool list: none |
| `/pulse/token/{mint}` | GET | `handle_token` 8120 | none of S1 (cold card = search_ch, other slice) | registry RAM first |
| `/pulse/token/{mint}/quality` | GET | `handle_token_quality` 8179 | none | RAM |
| `/pulse/tokens` | POST | `handle_tokens_batch` 8216 | none of S1 (`token_batch`, other slice) | token_batch state |
| `/debug/holders/{mint}`, `/debug/pulse/{mint}/visibility`, `/debug/cohorts/{mint}` | GET | 10781 / 10817 / 10895 | not traced (debug routes) | n/a |

Other routes the router serves that are NOT terminal/token-page and belong to other slices: `/pulse/new`, `/pulse/final_stretch`, `/pulse/migrated`, `/discover/*`, `/search`, `/img/{mint}`, `/kol-avatar/{wallet}`, `/healthz`, `/backfill/status`, `/admin/*` POST routes (12343-12374).

#### Non-HTTP triggers of S1 shapes (same code, different caller)

| Trigger | Where | Shapes |
|---|---|---|
| Boot candle ring hydration (`TERMINAL_CANDLE_RING_HYDRATE`, default on) | `start_ring_hydration` ring_hydrate.rs:691, read at ring_hydrate.rs:635 via `fetch_candles_mv_background` candles.rs:4322 (background guard, but log_comment is tagged `lane=interactive` by `chart_query` 4045) | chart_1s / chart_1m |
| WS room seeding | `room_seed.rs:484-510` `read_rows_scoped_with_client` calls `fetch_candles_with_client` and `fetch_pool_candles_shaped` | chart_1s, chart_1m, chart_from_trades |
| WS table windows | `table_window_live.rs:470` `fetch_funders`; `holder_flows_live.rs:1613` `holder_flows::read_seed`; `trader_book.rs:1127` seed | trader_funders, terminal_holder_flows, terminal_holder_fanout, trader_book_seed |
| Status push lane | `resync.rs:1650` `history_completeness` | terminal_completeness |
| Ingest-break watch loop | `start_break_watch` resync.rs:1956, spawned at `bin/st-indexerd.rs:28112` | terminal_resync |
| Restart-gap replay | `stream_trades_between` persistence/clickhouse.rs:17853, caller `bin/st-indexerd.rs:8192` | trades_recent_slots |

### Chart read ladder


Entry points: `handle_candles_tagged` (http_server.rs:1655) picks one of four serving paths by `unit` and `limit`, then the candle module picks the table.

1. Request parse (http_server.rs:1663-1704): `res` in {1S,5S,15S,30S,1,3,5,15,30,60,240,360,720,1D} (`CandleResolution`, candles.rs:103), `limit` present means count mode, `unit` in {sol (default), usd, quote}, optional `pool`. A `pool` is first checked with `resolve_pool_membership` (terminal_pools, pools.rs:3339); a pool that is not this mint's is dropped and the mint chart is served.
2. Path by unit and pool:
   - `unit=quote` -> `serve_quote_candles` (http_server.rs:2087). Quote mint comes from the card (`stock`/`other` quotes) else from `fetch_window_quote_mint` (candles.rs:866-893, raw `pulse.trades` read, tagged chart_from_trades because the SQL names no candle table). Mint-wide (no pool): if `candle_quote_backfill::coverage` (cached 60 s, shape candle_backfill) says the quote rung covers the window, read `pulse.candles_q_1m` (res >= 60 s) or `pulse.candles_q_1s` (candles.rs:576-597, quote_candles.rs:360-424), tagged chart_1m / chart_1s. Rung empty, uncovered, errored, or a pool is selected: raw arm `fetch_quote_candles` (candles.rs:528) over `pulse.trades`, tagged chart_from_trades, behind the raw-scan permit.
   - `unit=usd` -> `serve_usd_candles` (2319). Reads only the USD rung: `pulse.candles_usd_1m` for res >= 60 s else `pulse.candles_usd_1s` (`usd_rung_table` candles.rs:602). Window starts at `usd_from` from `candle_quote_backfill::coverage(Usd)`; no raw fallback and no day pruning. A pool selection returns nothing (`usd_unavailable`). The USD ring is used only when `usd_ring_admits` (2950). Tagged chart_1s (1s rung) or chart_1m (1m rung).
   - `unit=sol`, count mode (`limit`) -> `serve_candle_page` (2601): `page_cache` then `candles/page.rs::fetch_candle_page`. Step 1 reads `[to-1 day, to)`; step 2 only if step 1 did not fill the page and the MV arm serves the deeper range, `[to-7 days, step 1 start)`, with `RawArm::Refused`; every step is the ordinary window read with `ORDER BY bucket DESC LIMIT n` (`ReadShape::NewestFirst`, candles.rs:2803-2835). If a page returns only unpriced bars it looks up `build_carry_close_sql` (chart_carry_close).
   - `unit=sol`, window mode: with a pool -> `fetch_pool_candles_shaped` (candles.rs:4180); without -> `serve_candles_via_ring` (http_server.rs:2792): RAM ring hit (full or head-split + tail read), else `fetch_candles_with_client` and ring fill. `/open` skips the ring and calls `fetch_candles_with_client` directly.
3. Mint-wide SOL window read `fetch_candles_single_route` (candles.rs:2974-3401), in order:
   1. Optional trust-span split (`read_span_runs` 2912): a window crossing an untrusted day is read as its trusted runs, each an ordinary route.
   2. Route plan (`plan_candle_route` 1609): rung = `pick_candle_rung` (1102): `candles_1m` only when `TERMINAL_CANDLE_1M_READ` is on and res >= 60 s, else `candles_1s` for every resolution (the 1s rung folds up to any bucket via `toStartOfInterval`). `from` is clamped up to the rung's served-history floor (28 days default, `TERMINAL_CANDLE_MV_FLOOR_DAYS_1S/_1M`, env `TERMINAL_CANDLE_MV_FLOOR_DAYS`), aligned up to the bucket. MV read requires `TERMINAL_CANDLE_MV` not off AND the whole window at or after `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` (else the whole response goes raw, `mv_blocked_untrusted`). Per-day trust (`candle_trust`, migration 0104) can extend the 1m rung back up to 365 days across contiguous trusted days only; raw reads never go deeper than the legacy window (`raw_from`).
   3. A window clamped past its own `to` answers empty with no query ("inverted-window").
   4. MV arm (if `mv_read`): SQL = `pick_mv_ladder_sql` = `build_candles_from_mv_sql` (candles_1s, candles.rs:974) or `build_candles_from_1m_sql` (candles_1m, 1021). For the 1m rung the statement is first day-pruned (`day_prune::prune`, candles/day_prune.rs:316): one read of `pulse.candles_1m_day_high` (chart_day_bounds) lists the days the mint has any 1m row on, then `AND (ts >= .. AND ts < ..) OR ..` ranges are appended after the window anchor (max 32 ranges, 7,000 bytes). Day pruning needs `TERMINAL_CANDLE_DAY_PRUNE` not off, a completion record (`candle_day_high::complete`), and a window older than the live days.
   5. MV rows non-empty -> served (arm Mv). Includes all-dust windows (unpriced bars come back as rows).
   6. MV empty -> ONE existence probe `build_trades_exist_sql` (chart_trades_exist, candles.rs:1965) over `[raw_from, to)`; remembered `false` outcomes are cached 10 s per (mint, span bucket) for window reads only (`TERMINAL_CANDLE_PROBE_NEG_TTL_SECS`, candles.rs:2198-2300); probe `true` -> raw fallback; probe false -> empty is final; probe error -> non-answer (empty, nothing proven). `TERMINAL_CANDLE_QT_ON_EMPTY=1` skips the probe and always falls back. Mini charts skip the probe (served as final).
   7. MV error with resource pressure (codes 241, 307, 159) -> same ladder SQL retried over `degrade_windows` sub-windows (MV arm only); other MV error -> raw.
   8. Raw arm `build_candles_sql` (candles.rs:360-441) over `pulse.trades` from `raw_from`: `WHERE mint = ? AND is_wash_dust = 0 AND block_time >= .. AND block_time < .. AND ohlc_side_pool = 0 ... LIMIT 1 BY signature, event_index`, folded per bucket. Admission: 2 process-wide permits, 2.5 s wait, else shed (empty). Identical in-flight statements share one run (coalescer; the permit is charged to the leader only). Callers with `RawArm::Refused` get a non-answer instead of the raw arm.
4. Pool chart (`?pool=`), `fetch_pool_candles_shaped` (candles.rs:4180-4292): when `TERMINAL_POOL_CANDLE_MV` is on, scope is an AMM address (not a curve), and `candle_pool::covered` (system.tables + ledger + watermark reads, 4 slots, 10 s deadline, shape candle_backfill) says covered: `candle_pool::read_sql` over `pulse.pool_candles_1m` (res >= 60 s and both ends minute-aligned) else `pulse.pool_candles_1s` (candle_pool.rs:146-171), tagged chart_1m / chart_1s. Otherwise (curve, uncovered, error): raw pool read `build_pool_candles_sql_scoped` (`candle_pool::raw_sql` for an AMM address, `build_candles_sql_with_pool` for a curve) over `pulse.trades`, bounded to 24 h for window reads (`POOL_RAW_WINDOW_SECS` 86,400), behind the raw-scan permit, no coalescer; pressure or shed returns empty.
5. Table to shape mapping (`candle_shape_for_sql`, candles.rs:4021-4037, substring match on the SQL text): contains `candles_1h` -> chart_1h (no SQL in this commit names that table, so chart_1h never fires); contains `candles_1m`, `candles_q_1m` or `candles_usd_1m` -> chart_1m (this also catches `pool_candles_1m`); contains `candles_1s`, `candles_q_1s` or `candles_usd_1s` -> chart_1s (also `pool_candles_1s`); anything else -> chart_from_trades. The raw-versus-MV label for metrics is `candle_read_path` (3691).
6. After the read: `finish_served_candles` / `room_bars::finish_api_candles` overlay RAM bars, `genesis_bar` and `first_fill_open::overlay_*` patch the first bar's open, unpriced bars are carried at the previous close (`carry_unpriced_bars` 2504), `live_tail::mark` flags provisional bars. None of those overlays issue ClickHouse reads except `first_fill_open::ensure` (terminal_first_fill, cached per mint).
7. Guard on every chart statement: `candle_query_guard` (candles.rs:2013-2175) = interactive lane SETTINGS + `max_rows_to_read = 20000000`, `max_bytes_to_read = 1073741824`, `read_overflow_mode = 'throw'`, `max_result_rows = 2000`, `result_overflow_mode = 'throw'`, `max_execution_time` default 5 s (`TERMINAL_CANDLE_MAX_SECS`, 1..30).



## 3.4 Token card assembly (Part B)

### Part B: Token cards, search, counters, ATH, boot seeds (S2)

### Token card assembly


Two assembly paths exist for one token's card: the HOT path (registry in RAM) and the COLD path (ClickHouse on demand). `/terminal/{mint}/open` also assembles page parts (candles, status, snapshot, trades, holders) beside the card.

#### Routes and which path they take

| Route | Handler | Path |
|---|---|---|
| `GET /pulse/token/{mint}` | `handle_token` `http_server.rs:8120` | HOT: `registry.served_card(mint, sol_usd)` (8128) else COLD `search_ch::cold_card_for_mint` (8151) else 404 |
| `GET /terminal/{mint}/open` | `handle_terminal_open` 7083 | one request, parts in `tokio::join!` (7125): candles, `build_status` (7277), cold card (only if `!in_registry` and `token_card_read_enabled`, 7115-7140), token anchor (`read_token_anchor` 6551, only if not in registry). Then sequential: `open_tape_page` 6733 (RAM), `cold_open_tape_page` 6779 (cold only), `open_holders_page` 6871 (RAM), `build_snapshot` 10647 (RAM). |
| `GET /terminal/{mint}/snapshot` | `handle_snapshot` | HOT snapshot (`build_snapshot`) |
| `GET /pulse/token/{mint}/pools` | `handle_token_pools` 8293 | RAM card fields + `terminal::pools::fetch_pool_rows`, cold card when not in registry (8371) |
| `GET /pulse/token/{mint}/quality` | `handle_token_quality` 8179 | RAM only (`data_quality::verdict_in`) |
| `GET /search` | `handle_search` 12142 | warm: `registry.search_where` (12181); cold: `search_cold_tokens` (12219) when fewer than `limit` warm hits |
| `POST /pulse/tokens` | `handle_tokens_batch` 8216 | per mint: warm card, else cold-facts cache, else `token_batch::cold_pass` (see TOKENS_BATCH_COLD) |

#### Registry hydration at boot (what makes the HOT path warm)

Order in `st-indexerd.rs` (registry hydrate at 27169; durable steps in `build_registry_from_durable` 7921):
1. `hydrate_registry_from_env` (27169): restores card states (`TokenState`) from the Redis snapshot (`persistence::snapshot`), returns `last_slot`. No ClickHouse read. Standby warm-hydrate alternative at 27158.
2. `token_card` hydrate (7945-7971, TOKEN_CARD_HYDRATE): fills image, description, socials, supply (+width), dex_paid, pool fee ONLY into cards that already exist (`hydrate_durable_card`, `registry/mod.rs:39238`), fill-only. Before the metadata and supply enrichers start.
3. Market-before-birth memory seed from `pulse.pools` (POOL_INVENTORY_SEED, 8007-8038).
4. Durable known-mint set seed (KNOWN_MINTS_SEED, 8044).
5. Window backfill of 5m/1h/6h/24h from the last 24 h of trades (WINDOW_BACKFILL, 8054-8094), card-bearing mints only.
6. Restart gap replay of trades after the snapshot slot (`stream_trades_between`, `st-indexerd.rs:8192`, MIN_MAX_SLOT head probe) folds missed trades through the live handlers.
7. After that, background lanes refine cards over time: `exact_counters::boot_bulk` (CARD_BASE_BULK, 16 hash-bucketed reads of the entire `mint_daily`), `ath` seeds at counter rebuilds (ATH_SEED), cohort and holder hydrates (cohort_backfill), dex-paid sweep (DEX_CHECKED_*), identity and supply enrichment (IDENTITY_LOOKUP), coverage and backfill queue (COVERAGE_LOOKUP). Cards are evicted on purpose (`prune_cold_cards`, budget evictor), so a token page can be COLD even for a token the process once knew; the sticky merge (TOKEN_CARD_LOOKUP.1) protects `pulse.token_card` from being overwritten by a thin re-adopted card.

#### HOT path: field by field (served_card)

`served_card` (`registry/served_quote_fee.rs:327`) = `snapshot_state(mint)` (`registry/mod.rs:38680`, an `Arc<TokenState>` clone from the dashmap `by_mint`) -> `with_served_ath(state, sol_usd)` (`registry/mod.rs:41402`, re-expresses the ATH market cap on the candle basis at the current SOL/USD, clones only when the value moves) + `served_quote_pool_fee` (RAM pool fee config). `handle_token` then attaches `data_quality::verdict_in` (`fanout/data_quality.rs:1158`, RAM books) and calls `note_served_visible` and `registry_dex_paid::note_terminal_open` (queues a Dex Paid check, 8129-8132). NO ClickHouse query is issued on a request that hits the registry (the `/open` hot path still runs candles and status, see below).

Where each part of the in-RAM card comes from (all are ClickHouse reads done earlier by background lanes, not at request time):

| Card field group | Filled by | CH statement (shape) | Cadence |
|---|---|---|---|
| name, symbol, uri, creator, launchpad, created_at, create slot, anchored flag | live create/trade streams; snapshot restore; cohort anchor reads for the birth | `pulse.creates` (CREATES_LOOKUP.1-.3), `pulse.token_card` anchor row (TOKEN_CARD_LOOKUP.3) | per adopted/unanchored mint, memoised |
| image, description, socials, supply (+width), dex_paid, pool fee | boot hydrate `hydrate_durable_card` | `pulse.token_card` scan (TOKEN_CARD_HYDRATE.2); sticky stage restore (`restore_from_durable_image`, `st-indexerd.rs:29273`) | boot; per re-adopted image |
| name/symbol/image for nameless cards | `registry_metadata.rs:799-930` identity worker | `wt.token_identity` (IDENTITY_LOOKUP.1), `pulse.creates` (IDENTITY_LOOKUP.3) | per new card, batches of <=100 |
| supply for market cap | `supply_seed.rs` | `wt.token_identity` (IDENTITY_LOOKUP.2) | every 60 s, 100 mints |
| price, liquidity, last trade, 5m/1h/6h/24h volume and buys/sells, price change | live trades; windows primed at boot | `pulse.trades` (WINDOW_BACKFILL) | boot |
| lifetime counters tx/buy/sell/volume/fees | exact counters store: BASE (mint_daily) + COMMITTED + OVERLAY (`registry/exact_counters.rs:1-81`); older path `rebuild_counters` | `pulse.mint_daily` (CARD_BASE, CARD_BASE_BULK), `pulse.trades` only as shadow/fallback (COUNTERS_REBUILD, COUNTERS_SPLIT) | card appearance, boot bulk, rebase, wake |
| ATH price/market cap | live raise; history seed at counter rebuilds | `mint_price_summary`, `mint_daily.high`, `pulse.trades` (ATH_SEED), `candles_1m` clean check; ATH floor lane (ATH_CANDLE_FLOOR) | per rebuild; every 5 s drain; DQ lane 60 s |
| Dex Paid | `registry_dex_paid.rs` sweep (DexScreener), memo from CH | `pulse.dex_checked` (DEX_CHECKED_SEED/LOOKUP) | boot + every 60 s sweep (<=128 mints) |
| holder count, top10 %, dev % | holder ledger (RAM) with durable hydrate | `pulse.holder_book_meta` (HOLDER_BOOK_META_LOOKUP), `pulse.holder_state`, `pulse.holder_snapshots` (HOLDER_META.2) | per hydrate / per adoption / per visible card without top10 |
| sniper/bundler/insider % (cohorts) | `cohort_backfill` | `pulse.cohorts` (other slice), trades marks | per adopted/visible mint |
| history completeness (have_from, reached_birth) | `trade_backfill` coverage queue; served by `history_completeness` | `pulse.coverage` (COVERAGE_LOOKUP.5-.6; TERMINAL_COMPLETENESS shape for the `/open` status read, `terminal/completeness.rs:114`) | per queued unit; per `/open` |
| open-check facets | `open_check` | `pulse.token_completeness` (TOKEN_COMPLETENESS) | once per fresh open per mint |

HOT `/open` extras that still hit ClickHouse even for a warm token: `fetch_candles_with_client` (candles, other slice), `build_status` -> `history_completeness` (pulse.coverage, TERMINAL_COMPLETENESS shape), `facets_for` (RAM + coverage), and `crate::terminal::first_fill_open::ensure` (`http_server.rs:7123`). `build_snapshot` (10647) is pure RAM: holders from the holder ledger (`ledger.top_holders`), top traders (`ram_top_traders`), trades (`ram_trades`), card and quality.

#### COLD path: `cold_card_from_token_card` (search_ch.rs:3678)

Trigger: mint not in registry (or search cold arm). Steps and statements (all interactive lane, each guard `ch_mem_guard_interactive`):
1. Validate base58 (3686); unknown-mint negative cache (3691, ttl from `unknown_mint_ttl` 132).
2. `dex_paid_known_column_present` probe (cached; SCHEMA_GATE shape).
3. `tokio::join!` (3702-3722) of six reads: (a) `pulse.token_card FINAL` point read (SEARCH_MINT_IN.8): identity, socials, supply, graduated, created_at, dex_paid; (b) `fetch_search_metrics` (SEARCH_MINT_IN.5 plus `mint_daily` window screen MINT_DAILY_COUNTERS.7 and `mint_price_summary` last_ts SEARCH_MINT_IN.6): price, liquidity, volumes, last trade, mayhem; (c) `mint_price_summary` max(last_ts) (SEARCH_MINT_IN.7); (d) `pulse.pools` (SEARCH_MINT_IN.9): main pool, dex, quote mint; (e) `mint_daily` max(high) (SEARCH_MINT_IN.10): ATH price, ATH market cap; (f) `cohort_backfill::stored_cohort` (4557): `pulse.cohorts` point read behind a read-back cache: sniper/bundler/insider %.
4. If no card row: minimal card path (SEARCH_MINT_IN.16, `pulse.mint_daily` probe + `pulse.creates` identity). If a row exists: continue.
5. Sequential extras: launch-window Mayhem (SEARCH_MINT_IN.12, pump.fun only); side-pool last-known price (`build_side_pool_metrics_sql`, same SQL as .5 without `ohlc_side_pool = 0`, only when the card has no main-line rows and is younger than 30 days, `side_pool_metrics_floor` 1420); last stored close (`candles_1m_last_close`, SEARCH_MINT_IN.15) when no usable price, taken from the anchor on `/open`; durable member balances (`holder_state_reader::read_owner_balances`, up to 256 owners, 400 ms budget, `search_ch.rs:3440-3498`) for non-empty cohort sets; Dex Paid fallback `pulse.dex_checked` (SEARCH_MINT_IN.11) only when the row has no answer; holder stats `pulse.holder_snapshots` (SEARCH_MINT_IN.14).
6. Each field is built by: `card_from_durable_row` (3272) = identity + `ColdMoney` from `token_card_money` (price, mc, liquidity, volumes from the metrics row and `durable_mc_supply` 3088); `cold_card_detail` (3336) = phase, created_at, main pool, ATH (price, USD, market cap), mc supply; `apply_cold_cohort` (3383) = cohort %; `apply_holder_metrics` (2521) = holders/top10/dev (`holder_metrics_for_creator` 2533); `fallback_dex_paid` (3127).
7. Side effect: `registry.hydrate_durable_card(...)` (3905), a cache-warm that is a no-op for a card the registry does not hold.
8. `handle_token` attaches `data_quality::cold_card_in` (8157, quality verdict from `from_token_card`).

Number of statements for one cold card served from a row: about 11-13 sequential or parallel (`token_card` 1, metrics 1-4 incl. screen and summary, last_activity 1, pools 1, ath 1, cohorts 1, mayhem 0-1, close 0-1, owners 0-1, dex_checked 0-1, holders 1). The module doc for `token_batch` quotes "13+ statements for 100 mints" for the old per-mint cold card (`token_batch.rs:32-33`).

#### In-memory versus on-demand summary

- Served from RAM with no ClickHouse query: every field of `TokenState` for a registry-resident mint (`/pulse/token/{mint}` warm, `/terminal/{mint}/snapshot`, holders and tape pages on `/open`, `/quality`, warm `/search` hits).
- Read from ClickHouse on demand: any mint without a card (the cold path above, about 2.42M traded mints had no token_card row at all on 2026-11-22, `cold_minimal_card.rs:6-9`), the batch endpoint's misses, candles, the `/open` status (pulse.coverage), pools list (`/pulse/token/{mint}/pools`), top traders aggregates, trades history.
- Hydrated at boot only: `token_card` enrichment, durable known-mints, market-before-birth memory, 24 h windows, exact-counter bulk base. After boot they refresh by background lanes, not per request.



## 3.5 Which crates query ClickHouse, and how (Part F)

### Part F: st-api, AI, wt ledger and other crates (S6)

### Extra deliverable (1): per-crate verdict (does the crate query ClickHouse pulse/wt itself, or call st-indexer/st-api over HTTP)


| Crate | Direct ClickHouse? | HTTP to another service | Notes |
|---|---|---|---|
| st-api | Yes, raw HTTP via `ChConfig` (this slice) | none to st-indexerd (grep for indexer URLs finds none; token data comes from Redis registry snapshot and the CH reads above) | Reads wallet_tracker data through the st-wallet-tracker proxy (`wallet_tracker_proxy`, `tracker_read`), not this slice. |
| st-ai (python) | No. "st-ai never gets a ClickHouse client" (agent/state.py:312, api/__init__.py:445, lab/replay_runner.py:4). | Yes: st-api `/internal/ai/market/*` and `/internal/ai/token-identity` (engine/client.py:440-1080, `MarketReadClient`), internal token auth | Route to shape map: recent-migrations -> AI_MIGRATIONS (+API_IDENTITY_LOOKUP); pulse -> AI_PULSE_WINDOW; token-analysis -> AI_TOKEN_SUMMARY (+API_IDENTITY_LOOKUP); token-traders -> AI_TOKEN_TRADERS and AI_TOKEN_SUMMARY; kol-leaderboard -> none (Redis only, IA:3024); wallet-activity -> none directly, runs `warm_wallet_scan` (WT_COVERAGE, WT_FILLS_READ, WT_TOKEN_IDENTITY, API_IDENTITY_LOOKUP via ledger/strict card); guardrails -> AI_MARKET_PROBE; schema -> AI_MARKET_SCHEMA; query -> AI_MARKET_SQL; `POST /internal/ai/token-identity` -> API_IDENTITY_LOOKUP. The lab (tuner replay) is read only by the `st-replay` binary, which holds the `lab_ro` key (replay_runner.py). |
| st-mcp | No | Yes: st-api only. `/portfolio` and `/portfolio/positions` (tools/portfolio.rs:140,143) -> API_IDENTITY_LOOKUP, API_LAST_TRADE_PRICE, API_COST_BASIS_LOOKUP; `/portfolio/realized*`; bot routes (`/bots/{id}/...`); `/ai/conversations/*` (-> st-ai). `/bots/{id}/dev-launches` is deliberately NOT on the MCP surface (bot_dev_launches.rs:430 test). | |
| st-botd | No | st-wallet-tracker `GET /internal/v1/copy/fills` (copy_repair.rs:236, `HttpFramePuller`); wallet_tracker database, not pulse/wt | |
| st-sniper | No (comments only: copy_decision.rs:392, 965, 1097 mention pulse.trades measurements) | none to indexer/st-api for CH data | |
| st-copytrade | No | none | |
| st-engine | No (comments only: executor.rs:76302; pinned_pool.rs:19-20 says membership is proven on chain, never from `pulse.pools`) | none | |
| st-common | No (constants and metrics only: ch_shapes.rs, ch_metrics.rs, ch_limits.rs, kol_day.rs, consistency_flag.rs; metric descriptions at metrics.rs:16037, 16132 refer to st-indexerd reads) | none | Registry of shape ids lives here. |
| st-replay | Yes, but the LAB cluster only (`LAB_CLICKHOUSE_URL`, name-fenced against production, st-lab-schema fence.rs; reads `pulse.signals_frames`/replay-day tables of the lab) | none | Not production `pulse`. reader.rs:309-450 reads lab `system.*` and `signals_frames`. |
| st-labd, st-lab-schema | Yes, lab cluster only (writer/sealer of `pulse.signals_frames` and replay_days; lab/client.rs:307-507, seal.rs:1392/1814) | none | Fenced to `clickhouse-lab`; production hostnames refused (lab/fence.rs test). |
| st-chlog | Writes only (HTTP replay of a write-ahead log, sender.rs) | none | No SELECT. |
| st-wallet-tracking | Reads defined (`read.rs` builders: live_trades_seed :76-103, live_trades_since, fills_for_mint, revisions_since, open_shed_ranges, all on `wt.fills`/`wt.shed`) but NO non-test caller at 7541a10fc9 (only tests/it/read_queries.rs). Writer `sink.rs` used by st-indexer `wt_lane.rs:61` (shape WT_LANE). Unshaped: sink.rs:385 `SELECT max(rev) FROM wt.shed` (boot, wt_lane.rs:942). | none | |
| st-wallet-tracker (service; wallet_tracker database is another agent's slice) | Yes, direct, user `wt_api`, lane wallet_tracker, `log_comment = 'wt:<name>'`, no registry shape id. It also reads production `pulse.*` and `wt.*` (listed in table below). | consumers: st-api `tracker_read`/`wallet_tracker_proxy`, st-botd | |
| st-ws-server | No | st-indexerd `GET /terminal/{mint}/candles` (resync.rs:271; `WS_RESYNC_INDEXER_URL`, default `http://st-indexerd`) | Served by st-indexer shapes CHART_1M / CHART_1S / CHART_1H / CHART_FROM_TRADES / CHART_CARRY_CLOSE (terminal/candles.rs:2323, 4023-4035); not in this slice. |
| st-rt-canary | No | st-indexerd `GET /discover/{board}` and `GET /terminal/{mint}/trades` (main.rs:386, 720) | Trades route -> TAPE_PAGE (terminal/trades.rs); not in this slice. |
| st-support, st-chat, st-users, st-gamification, st-perps, st-perpsd, st-bus, st-cache, st-solana, st-db, st-analysis, st-bench | No ClickHouse reference found | none to indexer/st-api for pulse/wt | Greps for `clickhouse`, `pulse.`, indexer URLs. |



# 4. Table-to-reader map

## 4.1 By table

Generated by regrouping the per-slice lines of 4.3 by the `pulse.*` / `wt.*` table named in them (a statement that reads several tables appears under each). Slice letters: A S1, B S2, C S3, D S4, E S5, F S6. `system.*` tables are in 4.3 only.

### pulse.axiom_users

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | pro_trader.11/12 | wallet != '', source (!= / =) 'tip' |

### pulse.candle_day_trust

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_trust.1a | none (full) GROUP BY rung, day |
| S4 | candle_trust.3 | rung eq, day eq, version eq |

### pulse.candle_repair_owner

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | pro_trader.9 | lane eq; startsWith(mint), day range |
| S3 | quote_scale_repair (all) | mint eq, day range; lane eq |
| S4 | candle_repair.1a | lane eq |
| S5 | consistency_jobs.18 | slot IN/BETWEEN lists, block_time >= now()-6 h/8 h, kind, status |

### pulse.candle_repair_publish

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_repair.1c | none GROUP BY day; outer state eq |

### pulse.candle_repair_queue

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_repair.1b | none (full) GROUP BY day, mint; outer state eq |
| S4 | candle_repair.1d | kind eq, detected_at range 30 d |

### pulse.candles_1m

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | chart_1s.1 / chart_1m.1 | mint eq; ts range (+ day ranges on 1m) |
| S1 | chart_carry_close | mint eq; high > 0; ts IN (subquery: ts range, high > 0, ORDER BY ts DESC LIMIT 1) |
| S1 | terminal_token_anchor | mint eq each; high > 0; ORDER BY ts ASC/DESC LIMIT 1 |
| S2 | - TOKENS_BATCH_COLD.C | toYYYYMMDD(ts) eq, (mint, ts) IN, high > 0 |
| S2 | - ATH_SEED.3 | mint IN, day/ts ranges |
| S2 | - ATH_SEED.4 | mint eq on both, ts |
| S2 | - ATH_CANDLE_FLOOR.3 | mint IN (<=40 per chunk) |
| S4 | candle_backfill.6 | partition_id eq day, or ts range of one day |
| S4 | candle_backfill.8b | active (day layout) / none (month: full ts scan) |
| S4 | candle_parity.1 | day triple IN, cityHash64(mint) % 8 eq, slot bound; toYYYYMMDD(ts) eq |
| S4 | candle_trust.2c | active |
| S4 | candle_day_high.fill | _partition_id eq |
| S4 | candle_last_close.fill / refold | _partition_id eq or one day ts range, mint IN |
| S5 | consistency_jobs.17 | day range, mint prefix range (pnl only); ts range (candles) |

### pulse.candles_1m_backfill_ledger

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_backfill.7 | day eq |
| S4 | candle_backfill.8d | none (full) |
| S4 | candle_repair.2f | partition_id eq / day eq |
| S4 | candle_trust.1b | none |

### pulse.candles_1m_day_high

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | chart_day_bounds | mint eq; day range |

### pulse.candles_1m_last_close

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_token_anchor | mint eq each; high > 0; ORDER BY ts ASC/DESC LIMIT 1 |
| S2 | - SEARCH_MINT_IN.15 | mint IN |
| S6 | API_LAST_TRADE_PRICE.1 | mint IN |

### pulse.candles_1s

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | chart_1s.1 / chart_1m.1 | mint eq; ts range (+ day ranges on 1m) |
| S1 | chart_carry_close | mint eq; high > 0; ts IN (subquery: ts range, high > 0, ORDER BY ts DESC LIMIT 1) |
| S2 | - MINT_PRICE_SUMMARY.2 | partition lists, day eq |
| S4 | candle_repair.2d | day eq, mint IN |
| S4 | candle_repair.2e | mint IN, ts range of one day |
| S4 | candle_trust.2b | ts range of one day |
| S5 | consistency_jobs.4 | mint eq, ts range (1 h) |

### pulse.candles_q_1s

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | chart_1s.3 / chart_1m.3 | mint eq; quote_mint eq; ts range |
| S4 | candle_quote.2a | day eq, quote leg filter |

### pulse.candles_q_days

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_quote.1b | family eq |
| S4 | candle_quote.2b | day eq |

### pulse.candles_usd_1m

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - ATH_SEED.4 | mint eq on both, ts |

### pulse.candles_usd_1s

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | chart_1s.2 / chart_1m.2 | mint eq; ts range |
| S4 | candle_quote.2a | day eq, quote leg filter |

### pulse.cohorts

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | cohort_backfill.1/2/3/4 | mint eq |
| S3 | cohort_backfill.5 | mint IN |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S6 | AI_TOKEN_TRADERS.3 | mint = |

### pulse.coverage

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_completeness | mint eq; ORDER BY updated_at DESC LIMIT 1 |
| S2 | - COVERAGE_LOOKUP.5 | mint eq |
| S2 | - COVERAGE_LOOKUP.6 | mint eq |
| S5 | recount.4/5 | reached_birth, have range; mint eq, slot range, ohlc_side_pool |

### pulse.creates

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.4 | mint eq (fee_claims: claimer eq, mint '' or eq) |
| S1 | terminal_pools.6 | mint eq (trades: block_time > now-90 d) |
| S1 | dev_tokens.1 | mint eq |
| S1 | dev_tokens.2 | creator eq (not a sort-key column) |
| S1 | dev_tokens.3 | creator eq; LIMIT 1 BY mint; ORDER BY block_time DESC LIMIT n |
| S1 | dev_tokens.4 | mint IN (SELECT mint WHERE creator = ?); creator = birth; graduations mint IN |
| S1 | dev_tokens.5 | candidate subquery (creator eq, ORDER BY block_time DESC LIMIT 1 BY mint LIMIT 200) |
| S2 | - SEARCH_MINT_IN.1 | mint eq |
| S2 | - SEARCH_MINT_IN.2 | lower(symbol) eq OR name substring (no key) |
| S2 | - SEARCH_MINT_IN.16 | mint eq |
| S2 | - KNOWN_MINTS_SEED | none (token_card chain eq) |
| S2 | - POOL_INVENTORY_SEED.1 | ingest_time >= now-28d, ver > 0; mint NOT IN creates(venue != dlmm) |
| S2 | - POOL_INVENTORY_SEED.2 | same, mint IN creates |
| S2 | - CREATES_LOOKUP.1 | mint eq, slot > 0 |
| S2 | - CREATES_LOOKUP.2 | mint eq |
| S2 | - CREATES_LOOKUP.3 | mint eq, slot > 0, venue NOT IN pool-inits |
| S2 | - CREATES_LOOKUP.5 | mint eq |
| S2 | - CREATES_LOOKUP.6 | mint eq |
| S2 | - CREATES_LOOKUP.7 | mint eq |
| S2 | - CREATES_LOOKUP.8 | mint eq, creator eq, venue NOT IN pool-inits |
| S2 | - CREATES_LOOKUP.9 | mint eq, venue IN pool-inits, creator != '' |
| S2 | - IDENTITY_LOOKUP.3 | mint IN |
| S3 | dev_ratio.1 (dead) | venue NOT IN / IN, mint IN (subquery) |
| S3 | dev_ratio.2 (dead) | creator IN (list), optional (mint,creator) NOT IN |
| S3 | dev_ratio.3 (dead) | c.creator IN |
| S3 | dev_ratio.4 (dead) | creator IN, mint IN |
| S3 | dev_ratio.6 | none (full scan by mint) |
| S3 | dev_ratio.8 | ingest_time range |
| S3 | dev_ratio.9 | mint eq |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S3 | stonkfun_backfill.1/2 | mint IN (<=1000) |
| S3 | token_card_backfill.3 | toYYYYMMDD(block_time) = day; mint IN |
| S3 | token_card_backfill.5 | chain eq; ver band; mint IN |
| S3 | creator_repair.1-7 | mint keyset; creator IN; chain eq; (slot,signature,mint) IN |
| S3 | transfers_backfill.1 | block_time range, (slot, mint) keyset, venue IN |
| S5 | repair_bin | mint range, block_time; slot range |
| S6 | API_IDENTITY_LOOKUP.1 | mint IN (eq/IN) |
| S6 | API_CREATED_MINTS.1 | inner creator = X; outer mint IN (subquery) |
| S6 | API_BOT_DEV_LAUNCHES.1 | creator IN, block_time range |
| S6 | AI_PULSE_WINDOW.2 | block_time >= now-1h |
| S6 | AI_TOKEN_SUMMARY.1 | mint = |
| S6 | AI_MARKET_SQL.1 | model-chosen |

### pulse.creates_mint_genesis

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - CREATES_LOOKUP.4 | mint eq |

### pulse.creates_provisional

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - KNOWN_MINTS_SEED | none (token_card chain eq) |
| S2 | - CREATES_LOOKUP.9 | mint eq, venue IN pool-inits, creator != '' |

### pulse.creator_launch_history

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | dev_lifetime.1 (dead) | creator IN |

### pulse.dex_checked

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - SEARCH_MINT_IN.11 | mint eq, source eq |
| S2 | - DEX_CHECKED_SEED | source eq, checked_at >= now-recheck |
| S2 | - DEX_CHECKED_LOOKUP | mint IN (<=128), source eq |

### pulse.dex_orders

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.4 | mint eq (fee_claims: claimer eq, mint '' or eq) |

### pulse.exports

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | cold_export | toDate(block_time) eq or < now - N d; table_name eq |

### pulse.fee_claims

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.4 | mint eq (fee_claims: claimer eq, mint '' or eq) |

### pulse.graduations

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.4 | mint eq (fee_claims: claimer eq, mint '' or eq) |
| S1 | dev_tokens.4 | mint IN (SELECT mint WHERE creator = ?); creator = birth; graduations mint IN |
| S1 | dev_tokens.5 | candidate subquery (creator eq, ORDER BY block_time DESC LIMIT 1 BY mint LIMIT 200) |
| S2 | - TOKENS_BATCH_COLD.E | mint IN |
| S2 | - GRADUATIONS_LOOKUP.1 | mint eq |
| S2 | - GRADUATIONS_LOOKUP.2 | mint eq |
| S2 | - GRADUATIONS_LOOKUP.3 | mint eq |
| S3 | dev_ratio.1 (dead) | venue NOT IN / IN, mint IN (subquery) |
| S3 | dev_ratio.3 (dead) | c.creator IN |
| S3 | dev_ratio.4 (dead) | creator IN, mint IN |
| S3 | dev_ratio.6 | none (full scan by mint) |
| S3 | dev_ratio.7 | none |
| S3 | dev_ratio.8 | ingest_time range |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S3 | token_card_backfill.3 | toYYYYMMDD(block_time) = day; mint IN |
| S6 | AI_MIGRATIONS.1 | block_time >= now-24h |
| S6 | AI_PULSE_WINDOW.2 | block_time >= now-1h |
| S6 | AI_TOKEN_SUMMARY.2 | mint = |
| S6 | AI_MARKET_SQL.1 | model-chosen |

### pulse.holder_book

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | holder_book_read.1 | mint eq; snap_ts = (SELECT max(snap_ts) ... mint eq); ORDER BY balance DESC LIMIT want |
| S3 | holder_book.5 | mint eq, snap_ts = (subquery max) |

### pulse.holder_book_meta

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - HOLDER_BOOK_META_LOOKUP | mint IN |
| S2 | - HOLDER_META.1 | mint IN, supply_resolved = 1, supply_raw > 0 |
| S3 | holder_book.1 | mint eq |
| S3 | holder_book.4 | mint eq |
| S3 | holder_book_meta_lookup | mint IN |
| S3 | persist_probe.8 | none |

### pulse.holder_snapshots

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - SEARCH_MINT_IN.14 | mint IN |
| S2 | - TOKENS_BATCH_COLD.D | mint IN |
| S2 | - HOLDER_META.2 | mint eq |

### pulse.holder_state

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | holder_state_owners.1 | mint IN (1); GROUP BY mint, owner |
| S1 | holder_state_owners.2 | mint eq; GROUP BY owner; epoch = trusted; balance > 0; ORDER BY balance DESC LIMIT 250,001 |
| S1 | holder_state_owners.3 | mint eq; owner IN (listed owners); GROUP BY owner |
| S3 | holder_book.1 | mint eq |
| S3 | holder_book.3 | mint eq, boot_epoch eq, source eq, balance_raw > 0 |
| S3 | persist_probe.8 | none |

### pulse.holder_walk_cursor

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | holder_book.2 | none |

### pulse.ingest_breaks

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_resync | status = 'open'; kind IN (4 loss kinds); detected_at > cursor; LIMIT |
| S5 | consistency_jobs.7/8 | kind, status, slot range |
| S5 | consistency_jobs.18 | slot IN/BETWEEN lists, block_time >= now()-6 h/8 h, kind, status |
| S5 | slot_ledger.6-9 | kind, status, slot range |
| S5 | gap_heal.3 | kind, status, slot range; slot BETWEEN windows (500k) |
| S5 | restart_gap.1/2 | id; kind, status, detected_at; slot BETWEEN, block_time |
| S6 | API_CONSISTENCY_PARITY.2 | INSERT |

### pulse.ingest_pins

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - TRADES_RECENT_SEED.1-.5 | name eq; day; ingest_time < created |
| S4 | candle_pool.1c | name eq, chain eq |
| S5 | global_fees_fold.6/7 | mint IN(sentinels), state; slot >= cutover, block_time pinned window |

### pulse.liquidity_events

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | liquidity_events.1 | mint eq, block_time/(block_time, signature, pool) keyset |

### pulse.mint_daily

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_pools.6 | mint eq (trades: block_time > now-90 d) |
| S1 | terminal_token_anchor | mint eq each; high > 0; ORDER BY ts ASC/DESC LIMIT 1 |
| S2 | - SEARCH_MINT_IN.10 | mint eq |
| S2 | - SEARCH_MINT_IN.16 | mint eq |
| S2 | - MINT_DAILY_COUNTERS.1-.6 | mint eq |
| S2 | - MINT_DAILY_COUNTERS.7 | mint IN, day >= today()-N |
| S2 | - COUNTERS_SPLIT.1 | mint eq, toYYYYMMDD(day) NOT IN |
| S2 | - CARD_BASE | mint eq |
| S2 | - CARD_BASE_BULK | cityHash64(mint) % 16 eq bucket (no key) |
| S2 | - CARD_BASE_PROBE | mint IN (<=500) |
| S2 | - ATH_DAILY_HIGH_READ.1 | mint eq, [day >= floor day] |
| S2 | - ATH_DAILY_HIGH_READ.2 | mint IN (<=500) |
| S3 | cohort_backfill.9 | mint eq |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S3 | token_card_backfill.4 | mint range prefix, NOT IN |
| S3 | quote_scale_repair (all) | mint eq, day range; lane eq |
| S3 | transfers_backfill.2 | mint IN |
| S4 | ath_high_fold.2d | day eq, mint IN (16) |
| S5 | rollup_repair.4/5/10 | mint eq, day eq |
| S5 | rollup_repair.11 | day eq, mint IN(n) |
| S5 | rollup_repair.13 | day eq, mint range (mint > cursor) |
| S5 | rollup_repair.14 | mint eq |
| S5 | consistency_jobs.17 | day range, mint prefix range (pnl only); ts range (candles) |
| S5 | counters_reconcile.9 | day eq |
| S5 | fold_confirm.1 | partition, d < today, d >= cutover |
| S5 | fold_confirm.3/5 | day eq |
| S5 | global_fees_fold.5 | day eq |

### pulse.mint_daily_backfill_ledger

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - GATE_SCREEN.2 | database, table, active; partition < cutover |
| S2 | - GATE_SCREEN.3-.5 | done_at < epoch; day NOT IN |
| S5 | counters_reconcile.3 | none |
| S5 | fold_confirm.1 | partition, d < today, d >= cutover |
| S5 | fold_confirm.3/5 | day eq |

### pulse.mint_daily_confirmed

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | fold_confirm.3/5 | day eq |

### pulse.mint_daily_repair_pending

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.3 | switch guard; scalar subquery by marker mint |
| S3 | pro_trader.8 | mint eq (record), day range |
| S3 | pro_trader.9 | lane eq; startsWith(mint), day range |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S3 | quote_scale_repair (all) | mint eq, day range; lane eq |
| S3 | schema_gate | database, table/name |
| S5 | rollup_repair.12 | none (whole table); argMax(ver) |
| S5 | counters_reconcile.2 | mint eq (sentinel) |
| S5 | fold_proof_probe.1/2/3/4 | mint eq (`~fold_unproven`) |
| S5 | zero_exact_verify.1-4 | mint IN / eq (sentinels), day IN |
| S5 | trader_pnl_rebuild (Done) | name IN, mint eq |
| S5 | global_fees_fold.6/7 | mint IN(sentinels), state; slot >= cutover, block_time pinned window |
| S5 | truncation_refill.1/2/3 | mint eq; partition IN, slot window, signature IN (GROUP BY ... HAVING) |

### pulse.mint_first_fill

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_first_fill | mint eq both |

### pulse.mint_price_summary

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | tape_page.3 | mint eq |
| S1 | terminal_first_candle | mint eq |
| S1 | terminal_first_fill | mint eq both |
| S2 | - SEARCH_MINT_IN.6 | mint IN |
| S2 | - SEARCH_MINT_IN.7 | mint eq |
| S2 | - SEARCH_MINT_IN.12 | mint eq; block_time in [born, born+2d), ohlc_side_pool = 0 |
| S2 | - TOKENS_BATCH_COLD.B | mint IN |
| S2 | - MINT_PRICE_SUMMARY.2 | partition lists, day eq |
| S2 | - ATH_SEED.1 | mint eq |
| S2 | - ATH_CANDLE_FLOOR.1 | mint IN (<=500) |
| S2 | - ATH_CANDLE_FLOOR.3 | mint IN (<=40 per chunk) |
| S2 | - ATH_DAILY_HIGH_READ.2 | mint IN (<=500) |

### pulse.pool_candles_1s

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | chart_1s.4 / chart_1m.4 | mint eq; pool eq; ts range |
| S4 | candle_pool.3b | day eq, cityHash64(mint) % N eq |

### pulse.pool_candles_days

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_pool.1d | version eq, GROUP BY day |

### pulse.pools

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_pools.1 | mint eq / mint IN (quote mints of this mint's pools); block_time > now-24h; GROUP BY slot, signature, event_index; newest_pool IN pools of mint |
| S1 | terminal_pools.2 | mint eq; GROUP BY venue, pool; LIMIT MAX_ROWS_READ |
| S1 | terminal_pools.3 | mint eq; pool eq |
| S1 | terminal_pools.4 | mint eq |
| S1 | terminal_pools.6 | mint eq (trades: block_time > now-90 d) |
| S2 | - SEARCH_MINT_IN.9 | mint eq |
| S2 | - POOL_INVENTORY_SEED.1 | ingest_time >= now-28d, ver > 0; mint NOT IN creates(venue != dlmm) |
| S2 | - POOL_INVENTORY_SEED.2 | same, mint IN creates |
| S3 | quote_price_pool.1 | venue eq, quote_mint IN (2), mint IN (<=1000) |
| S3 | pool_topology.1 | ingest_time range (1 h), venue IN |
| S3 | pool_topology.4 | mint IN, pool != '' |
| S3 | pool_topology.5 | ingest_time range, quote_mint NOT IN anchors |

### pulse.quote_price_log

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | sol_usd_history.1 | ts range (1 h), sol_usd > 0 |

### pulse.shed_ranges

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | shed_redrive.1-5 | recovered, table, rows; day eq, slot range, mint > cursor / IN |

### pulse.slot_expected

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | slot_ledger.1 | slot range (<=4000) |
| S5 | slot_ledger.3/4/5 | slot >= max-20000, flushed_at range |

### pulse.slot_shortfall

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | slot_ledger.10 | none (whole tables); updated_at <= now()-300 s |

### pulse.slot_shortfall_judged

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | slot_ledger.10 | none (whole tables); updated_at <= now()-300 s |

### pulse.sol_usd_minute

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_quote.2a | day eq, quote leg filter |

### pulse.token_boosts

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.4 | mint eq (fee_claims: claimer eq, mint '' or eq) |

### pulse.token_card

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - SEARCH_MINT_IN.3 | chain eq, mint eq |
| S2 | - SEARCH_MINT_IN.4 | chain eq, lower(symbol) eq / lower(name) LIKE (no key) |
| S2 | - SEARCH_MINT_IN.8 | chain eq, mint eq |
| S2 | - TOKENS_BATCH_COLD.A | chain eq, mint IN |
| S2 | - TOKEN_CARD_LOOKUP.1 | chain eq, mint IN (<=128) |
| S2 | - TOKEN_CARD_LOOKUP.2 | chain eq, mint eq |
| S2 | - TOKEN_CARD_LOOKUP.3 | chain eq, mint eq |
| S2 | - TOKEN_CARD_HYDRATE.1 | none (LIMIT 0) |
| S2 | - TOKEN_CARD_HYDRATE.2 | chain eq, OR of non-empty facts (full scan) |
| S2 | - KNOWN_MINTS_SEED | none (token_card chain eq) |
| S3 | stonkfun_backfill.1/2 | mint IN (<=1000) |
| S3 | token_card_backfill.4 | mint range prefix, NOT IN |
| S3 | token_card_backfill.5 | chain eq; ver band; mint IN |
| S3 | creator_repair.1-7 | mint keyset; creator IN; chain eq; (slot,signature,mint) IN |
| S3 | persist_probe.8 | none |
| S3 | schema_gate | database, table/name |
| S6 | API_BOT_DEV_LAUNCHES.2 | chain = 'solana', mint IN |

### pulse.token_completeness

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - TOKEN_COMPLETENESS.read | mint eq |

### pulse.trade_key_breaks

| slice | shape.statement | filter columns |
|---|---|---|
| S4 | candle_repair.1d | kind eq, detected_at range 30 d |
| S5 | consistency_jobs.9/10/11 | block_time >= now()-6 h/12 h, slot IN(list), slot BETWEEN ranges, signature IN subquery; kind, kept, day, slot IN |
| S5 | consistency_jobs.18 | slot IN/BETWEEN lists, block_time >= now()-6 h/8 h, kind, status |
| S5 | confirmed_gate_audit.1/2 | kind eq, detected_at >= now()-24 h/48 h |

### pulse.trader_pnl_backfill_ledger

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - GATE_SCREEN.7-.8 | as above |
| S3 | pro_trader.3 | partition_id range/NOT IN; day range |

### pulse.trader_pnl_daily

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | top_traders.3 | mint eq; day range (opt) |
| S1 | top_traders_rollup.1 | rollup: mint eq, day < open_from; raw: mint eq, ohlc_side_pool = 0, trader != '', block_time >= open_from, LIMIT 1 BY |
| S1 | trader_book_seed.1 | as above plus block_time < cut |
| S3 | pro_trader.1 | day range (28 d) |
| S3 | pro_trader.3 | partition_id range/NOT IN; day range |
| S3 | pro_trader.6 | day range, toYYYYMMDD(day) IN, router_trades > 0 |
| S3 | quote_scale_repair (all) | mint eq, day range; lane eq |
| S5 | consistency_jobs.17 | day range, mint prefix range (pnl only); ts range (candles) |
| S5 | trader_pnl_check.8 | day range |
| S5 | trader_pnl_check.10 | mint IN(1), block_time range / day range |

### pulse.trader_pnl_fp

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | trader_pnl_check.7 | day eq, slot window, dedup; ohlc_side_pool, trader, block_time floor |
| S5 | trader_pnl_check.8 | day range |
| S5 | trader_pnl_check.9 | run, src, day |

### pulse.trades

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | tape_page.1 | mint eq; block_time range; trader eq (opt); pool eq + venue IN (opt) else ohlc_side_pool = 0; keyset (ts, slot, event_index, signature) < (opt); dedup LIMIT 1 B |
| S1 | tape_page.2 | same, keyset > ; block_time >= cursor |
| S1 | top_traders.1 | mint eq; ohlc_side_pool = 0; trader != ''; block_time >= now-7d; LIMIT 1 BY |
| S1 | top_traders.2 | mint eq; ohlc_side_pool = 0; trader != ''; slot >= floor AND block_time >= floor (opt); LIMIT 1 BY |
| S1 | top_traders_rollup.1 | rollup: mint eq, day < open_from; raw: mint eq, ohlc_side_pool = 0, trader != '', block_time >= open_from, LIMIT 1 BY |
| S1 | trader_book_seed.1 | as above plus block_time < cut |
| S1 | chart_from_trades.1 | mint eq; is_wash_dust = 0; ohlc_side_pool = 0; block_time range; LIMIT 1 BY |
| S1 | chart_from_trades.2 | mint eq; is_wash_dust = 0; pool eq (+ venue IN for curves); block_time range; LIMIT 1 BY |
| S1 | chart_from_trades.3 | mint eq; is_wash_dust = 0; quote_mint eq; pool eq or ohlc_side_pool = 0; leg filter; block_time range; LIMIT 1 BY |
| S1 | chart_from_trades.4 | mint eq; block_time range; quote_mint != ''; quote_trust != stable; quote_usd > 0; sol_usd > 0; pool or ohlc_side_pool = 0; ORDER BY block_time DESC LIMIT 1 |
| S1 | chart_trades_exist | mint eq; is_wash_dust = 0; ohlc_side_pool = 0; block_time range; LIMIT 1 |
| S1 | terminal_marks.1 | mint eq; ohlc_side_pool = 0; block_time range; side IN ('buy','sell'); LIMIT 1 BY; arrayJoin kinds via trader IN (cohort lists) / creator / platform / amount |
| S1 | terminal_pools.1 | mint eq / mint IN (quote mints of this mint's pools); block_time > now-24h; GROUP BY slot, signature, event_index; newest_pool IN pools of mint |
| S1 | terminal_pools.5 | mint eq; pool eq (+ venue IN); block_time > now-10 min / 6 h / 30 d; GROUP BY slot, signature, event_index |
| S1 | terminal_pools.6 | mint eq (trades: block_time > now-90 d) |
| S1 | trades_recent_slots.1 | slot > lo [AND slot <= hi]; ohlc_side_pool = 0; LIMIT 1 BY signature, event_index |
| S2 | - SEARCH_MINT_IN.5 | mint IN (<=8), block_time >= now-30d, [day IN], [slot >=], [block_time >=], ohlc_side_pool = 0 |
| S2 | - SEARCH_MINT_IN.12 | mint eq; block_time in [born, born+2d), ohlc_side_pool = 0 |
| S2 | - COVERAGE_LOOKUP.1-.2 | mint eq, ohlc_side_pool = 0, [slot >=, block_time >=] |
| S2 | - COVERAGE_LOOKUP.3 | mint eq, floor, ohlc_side_pool = 0 |
| S2 | - COVERAGE_LOOKUP.4 | mint eq, floor, ohlc_side_pool = 0 |
| S2 | - COUNTERS_SPLIT.2 | mint eq, ohlc_side_pool = 0, toYYYYMMDD(block_time) eq |
| S2 | - COUNTERS_REBUILD | mint eq, ohlc_side_pool = 0, [floor, ceiling] |
| S2 | - COUNTERS_BOUND_SHADOW | mint eq, ohlc_side_pool = 0, floor, block_time <= ceiling |
| S2 | - MIN_MAX_SLOT | none (or block_time >= now-2d) |
| S2 | - ATH_SEED.2 | mint eq, floor, ohlc_side_pool = 0, is_wash_dust = 0, [ceiling] |
| S2 | - ATH_REPAIR | mint IN, ohlc_side_pool = 0, ix_name NOT IN, floor |
| S2 | - RESERVES_LOOKUP.1 | mint eq, floor, reserves > 0 |
| S2 | - RESERVES_LOOKUP.2 | slot IN, mint IN, startsWith(ix_name,'dbc_'), ohlc_side_pool = 0 |
| S2 | - WINDOW_BACKFILL | block_time >= now-24h, slot range per chunk, ohlc_side_pool = 0 |
| S2 | - TRADES_RECENT_SEED.1-.5 | name eq; day; ingest_time < created |
| S3 | pro_trader.2 | ohlc_side_pool eq, block_time range (28 d) |
| S3 | pro_trader.5 | ohlc_side_pool eq, block_time range, router_fee_gross_lamports > 0, trader != '' |
| S3 | pro_trader.7 | as .5 plus toYYYYMMDD(block_time) NOT IN |
| S3 | pool_topology.2/3 | mint IN (<=2000), ohlc_side_pool eq, block_time range, pool != '', ingest-lag |
| S3 | cohort_backfill.7/6/birth.1 | mint eq, slot range, side, ohlc_side_pool, reason IN |
| S3 | cohort_backfill.11 | mint eq, slot >, trader IN (<=64) |
| S3 | cohort_birth.2/3 | mint eq, ohlc_side_pool, slot range |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S3 | creator_repair.1-7 | mint keyset; creator IN; chain eq; (slot,signature,mint) IN |
| S3 | quote_scale_repair (all) | mint eq, day range; lane eq |
| S3 | persist_probe.2-7 | toYYYYMMDD(block_time) eq, slot IN, [scope IN / mint IN]; slot BETWEEN; (slot, signature, event_index) eq |
| S3 | persist_probe.10 | mint eq, (slot, signature, event_index) IN (<=256); mint eq, slot range |
| S3 | cold_export | toDate(block_time) eq or < now - N d; table_name eq |
| S4 | candle_backfill.1 | block_time day via toYYYYMMDD (eq), ohlc_side_pool eq 0, is_wash_dust eq 0 |
| S4 | candle_pool.3a | day triple IN, pool != '', cityHash64(mint) % N eq, slot bound, block_time range |
| S4 | candle_pool.3b | day eq, cityHash64(mint) % N eq |
| S4 | candle_pool.2 | day IN triple, pool != '', slot bound |
| S4 | candle_quote.2a | day eq, quote leg filter |
| S4 | candle_repair.2a | mint IN (<=2048), day IN triple, slot bounds |
| S4 | candle_repair.2b | mint IN, day IN triple, slot bounds |
| S4 | candle_parity.1 | day triple IN, cityHash64(mint) % 8 eq, slot bound; toYYYYMMDD(ts) eq |
| S4 | candle_parity.2 | day eq, sol_usd eq 0; reason eq |
| S4 | candle_trust.2a | day eq, ohlc_side_pool, is_wash_dust, (k, slot) NOT IN |
| S4 | ath_high_fold.2a | day eq, slot range or mint range, ohlc_side_pool eq 0, is_wash_dust eq 0 |
| S4 | ath_high_fold.2b | day eq |
| S5 | rollup_repair.1/2 | mint eq, toYYYYMMDD(block_time) eq (partition), ohlc_side_pool eq |
| S5 | rollup_repair.3 | mint eq, day eq, ohlc_side_pool eq; GROUP BY signature, event_index |
| S5 | rollup_repair.6/7 | mint eq or IN(n), day eq, ohlc_side_pool eq; GROUP BY mint, signature, event_index |
| S5 | rollup_repair.8/9 | mint eq or IN, day eq, is_wash_dust, ohlc_side_pool |
| S5 | consistency_jobs.1 | slot range (4000 slots) |
| S5 | consistency_jobs.2 | mint eq, block_time range (<=26 h), ohlc_side_pool |
| S5 | consistency_jobs.3 | mint eq, block_time range (1 h), ohlc_side_pool, LIMIT 1 BY |
| S5 | consistency_jobs.6 | mint IN(<=20), block_time >= now()-900 s, ohlc_side_pool |
| S5 | consistency_jobs.9/10/11 | block_time >= now()-6 h/12 h, slot IN(list), slot BETWEEN ranges, signature IN subquery; kind, kept, day, slot IN |
| S5 | consistency_jobs.14/15 | toYYYYMMDD(block_time) eq, slot (ORDER BY slot LIMIT 1; slot range 1200) |
| S5 | consistency_jobs.18 | slot IN/BETWEEN lists, block_time >= now()-6 h/8 h, kind, status |
| S5 | counters_reconcile.5/6 | toYYYYMMDD(block_time) eq |
| S5 | counters_reconcile.7/8 | day eq, ohlc_side_pool eq, slot window [lo-1024, hi (+1024)) or mint range; dedup ORDER BY slot, signature, event_index, ingest_time |
| S5 | slot_ledger.2 | slot range (<=4000) |
| S5 | fold_confirm.2 | day IN (1 day), ohlc_side_pool |
| S5 | fold_confirm.3/5 | day eq |
| S5 | zero_exact_verify.5 | day eq, ohlc_side_pool, slot >= (opt), mint IN(<=200) |
| S5 | trader_pnl_check.7 | day eq, slot window, dedup; ohlc_side_pool, trader, block_time floor |
| S5 | trader_pnl_check.10 | mint IN(1), block_time range / day range |
| S5 | pnl_backfill.5 | day eq, ohlc_side_pool |
| S5 | mint_daily_backfill.5 | day eq, ohlc_side_pool |
| S5 | global_fees_fold.3/4 | day eq, ohlc_side_pool, slot window; GROUP BY mint, signature, event_index |
| S5 | global_fees_fold.6/7 | mint IN(sentinels), state; slot >= cutover, block_time pinned window |
| S5 | truncation_refill.1/2/3 | mint eq; partition IN, slot window, signature IN (GROUP BY ... HAVING) |
| S5 | gap_heal.2 | slot windows (5 sampled) |
| S5 | gap_heal.3 | kind, status, slot range; slot BETWEEN windows (500k) |
| S5 | restart_gap.1/2 | id; kind, status, detected_at; slot BETWEEN, block_time |
| S5 | redrive.1-5 | redriven_at IS NULL, redrive_outcome; slot BETWEEN, signature IN |
| S5 | recount.1-3 | block_time hour; slot band (<=20000) |
| S5 | recount.4/5 | reached_birth, have range; mint eq, slot range, ohlc_side_pool |
| S5 | shed_redrive.1-5 | recovered, table, rows; day eq, slot range, mint > cursor / IN |
| S5 | repair_bin | mint range, block_time; slot range |
| S6 | API_COST_BASIS_LOOKUP.1a | mint IN, trader IN, side='buy', ohlc_side_pool=0, token_amount_raw>0 |
| S6 | API_COST_BASIS_LOOKUP.2 | per mint (mint = AND block_time range 1 day) OR-ed, ohlc_side_pool=0, amounts>0 |
| S6 | API_BOT_DEV_LAUNCHES.3 | slot IN, mint IN, side='buy', ohlc_side_pool=0, block_time range |
| S6 | API_CONSISTENCY_PARITY.1 and .3 | ohlc_side_pool=0, mint IN, signature IN, block_time range |
| S6 | API_KOL_FRONTIER.2 | slot >= (max slot subquery)-1000, block_time > now-3d |
| S6 | API_KOL_DAY_CHUNK.1 | trader IN (PREWHERE), ohlc_side_pool=0, block_time one day, optional ingest_time <= |
| S6 | API_KOL_DAY_INCREMENT.1 | trader IN (PREWHERE), ohlc_side_pool=0, slot > prune, ingest_time <=, block_time one day |
| S6 | API_KOL_DAY_INCREMENT.2 | block_time >= frontier-600s, ingest_time <= frontier |
| S6 | AI_PULSE_WINDOW.1 | ohlc_side_pool=0, block_time >= now-1h |
| S6 | AI_TOKEN_SUMMARY.3 | ohlc_side_pool=0, mint =, block_time >= now-30d |
| S6 | AI_TOKEN_TRADERS.1 | ohlc_side_pool=0, mint =, trader != '', block_time >= now-30d |
| S6 | AI_TOKEN_TRADERS.2 | ohlc_side_pool=0, mint =, block_time >= now-30d, amounts>0 |
| S6 | AI_MARKET_SQL.1 | model-chosen |

### pulse.trades_marks

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.1 | mint eq; ohlc_side_pool = 0; block_time range; side IN ('buy','sell'); LIMIT 1 BY; arrayJoin kinds via trader IN (cohort lists) / creator / platform / amount |
| S3 | cohort_backfill.7/6/birth.1 | mint eq, slot range, side, ohlc_side_pool, reason IN |
| S3 | cohort_backfill.15 | mint eq, block_time range, ix_name = '', venue = '' |

### pulse.trades_marks_coverage

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_marks.3 | switch guard; scalar subquery by marker mint |

### pulse.trades_recent

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | trades_recent_slots.1 | slot > lo [AND slot <= hi]; ohlc_side_pool = 0; LIMIT 1 BY signature, event_index |
| S2 | - WINDOW_BACKFILL | block_time >= now-24h, slot range per chunk, ohlc_side_pool = 0 |
| S2 | - TRADES_RECENT_SEED.1-.5 | name eq; day; ingest_time < created |
| S5 | consistency_jobs.1 | slot range (4000 slots) |

### pulse.trades_unpriced

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | cohort_backfill.7/6/birth.1 | mint eq, slot range, side, ohlc_side_pool, reason IN |
| S3 | cohort_backfill.11 | mint eq, slot >, trader IN (<=64) |
| S4 | candle_parity.2 | day eq, sol_usd eq 0; reason eq |
| S5 | quarantine_replay.1 | reason eq, block_time window (6 h slice of 30 d), venue NOT IN |

### pulse.transfers

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | terminal_holder_flows.1 | mint eq; to_owner IN / from_owner IN (page wallets); slot <= max_slot (opt); LIMIT 1 BY signature, event_index |
| S1 | terminal_holder_fanout.1 | mint eq; kind = 'transfer'; from_owner IN (senders); slot BETWEEN ranges |
| S3 | cohort_backfill.8 | mint eq, kind eq, slot/block_time range |
| S3 | cohort_backfill.10 | mint eq, kind eq, slot >=, w IN |
| S3 | cohort_backfill.12/13 | block_time range 45 d, slot |
| S3 | cohort_rederive (all) | day/slot range with mint IN (list up to 250,000 candidates per day) |
| S3 | transfers_backfill.3 | mint IN, slot range |
| S3 | persist_probe.2-7 | toYYYYMMDD(block_time) eq, slot IN, [scope IN / mint IN]; slot BETWEEN; (slot, signature, event_index) eq |
| S3 | cold_export | toDate(block_time) eq or < now - N d; table_name eq |
| S5 | consistency_jobs.12 | block_time >= now()-12 h, slot IN(list) |
| S5 | consistency_jobs.16 | toYYYYMMDD(block_time) eq, mint or owner prefix range 'A'..'AM' |
| S6 | API_COST_BASIS_LOOKUP.1b | mint IN, to_owner IN, from_owner NOT IN, amount_raw>0 |

### pulse.transfers_backfill_capped

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | transfers_backfill.4/5 | lane eq (done = 0) |

### pulse.transfers_backfill_cursor

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | transfers_backfill.4/5 | lane eq (done = 0) |

### pulse.txs_undecodable

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | redrive.1-5 | redriven_at IS NULL, redrive_outcome; slot BETWEEN, signature IN |

### pulse.wallet_links

| slice | shape.statement | filter columns |
|---|---|---|
| S1 | trader_funders.1-3 | wallet IN (page, <= 200); LIMIT 1 BY wallet |
| S3 | insider_graph.1 | none (ORDER BY first_seen DESC LIMIT 50,000) |
| S3 | insider_graph.2 | wallet IN (<=1000), walk_final / funded_lamports, funder |
| S3 | insider_graph.3 | wallet eq |

### pulse.wallet_transfers

| slice | shape.statement | filter columns |
|---|---|---|
| S5 | consistency_jobs.16 | toYYYYMMDD(block_time) eq, mint or owner prefix range 'A'..'AM' |

### pulse.watermark

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - LIVE_FRONTIER.1 | id eq |
| S5 | consistency_jobs.5 | id eq |
| S5 | gap_heal.1 | id eq |
| S5 | restart_gap.1/2 | id; kind, status, detected_at; slot BETWEEN, block_time |
| S5 | resume_anchor.1/2 | id eq (1 and 2) |

### wt.fills

| slice | shape.statement | filter columns |
|---|---|---|
| S6 | WT_FILLS_INSERT | INSERT |
| S6 | WT_FILLS_READ.1 | wallet = |
| S6 | WT_TRANSFERS_READ.1 | wallet =, value_kind='none', token_raw>0 |

### wt.shed

| slice | shape.statement | filter columns |
|---|---|---|
| S3 | wt_lane | database, name IN; none |

### wt.token_identity

| slice | shape.statement | filter columns |
|---|---|---|
| S2 | - SEARCH_MINT_IN.13 | mint IN |
| S2 | - IDENTITY_LOOKUP.1 | mint IN |
| S2 | - IDENTITY_LOOKUP.2 | chain eq, mint IN |
| S3 | token_card_backfill.3 | toYYYYMMDD(block_time) = day; mint IN |
| S6 | WT_TOKEN_IDENTITY.1 | mint IN |
| S6 | WT_TOKEN_IDENTITY.2 | INSERT |

### wt.wallet_coverage

| slice | shape.statement | filter columns |
|---|---|---|
| S6 | WT_COVERAGE.1 | wallet =, parser_version = |
| S6 | WT_COVERAGE.2 | INSERT |


## 4.2 Readers in other crates, unshaped (Part F)

### Part F: st-api, AI, wt ledger and other crates (S6)

### Extra deliverable (2): other-crate and unshaped readers of pulse/wt (no shape id)


| Where | Statement | Tables | Shape id | Note |
|---|---|---|---|---|
| st-api | none | | | Every st-api statement is shaped (see top). |
| st-wallet-tracking sink.rs:385 | `SELECT max(rev) FROM wt.shed` | wt.shed | none (clickhouse crate client, no `.shape()`; counted `unattributed` INFERRED) | Boot step of the wt lane writer in st-indexer (wt_lane.rs:942). |
| st-wallet-tracking read.rs:76-103, 108-145, 150-180, 215-235, 265 (all five builders) | live_trades_seed, live_trades_since, fills_for_mint, revisions_since, open_shed_ranges | wt.fills, wt.shed | none | No production caller at this commit (tests only). |
| st-wallet-tracker store/ch_queries.rs:683 | CANDLE_MARKS_LAST: `argMaxMerge(close)` per (mint, ts) over last 7 days, `mint IN`, `ts >= now()-7d` | pulse.candles_1m | none; `log_comment='wt:candle_marks_last'`, lane wallet_tracker | 6 mints per statement, user `wt_api` |
| st-wallet-tracker ch_queries.rs:706 | CANDLE_MARKS_NEWEST_DAY | pulse.candles_1m_day_high | `wt:candle_marks_newest_day` | |
| st-wallet-tracker ch_queries.rs:729 | CANDLE_MARKS_ON_DAYS | pulse.candles_1m | `wt:candle_marks_on_days` | |
| st-wallet-tracker ch_queries.rs:757 | CANDLE_DAY_HIGH_COMPLETE | pulse.mint_daily_repair_pending, system.tables (CROSS JOIN) | `wt:candle_day_high_complete` | |
| st-wallet-tracker ch_queries.rs:792 | CANDLE_MARKS_LATEST: `argMaxMerge(last_close)`, `max(last_ts)` per mint | pulse.candles_1m_last_close | `wt:candle_marks_latest` | Overlaps API_LAST_TRADE_PRICE.1 (same table, same fact). |
| st-wallet-tracker ch_queries.rs:811 | CANDLE_LAST_CLOSE_COMPLETE | pulse.mint_daily_repair_pending, system.tables | `wt:candle_last_close_complete` | |
| st-wallet-tracker ch_queries.rs:863 | QUOTED_TRADES: `argMax(.., ingest_time)` per (slot, signature, event_index), `slot IN`, `signature IN`, block_time range | pulse.trades | `wt:quoted_trades` | Candidate for the numeric-id wallet_tracker row in top_shapes_7d.tsv (3,986 calls/day, 32.5 GB/day). |
| st-wallet-tracker ch_queries.rs:915 | SEED_TRADES: `trader = {wallet}`, `block_time >= since`, argMax per key, LIMIT up to 5,100 | pulse.trades | `wt:seed_trades` | Filters on `trader` (bloom `idx_trader` only); the same pattern st-api deleted (routes/trackers.rs:1165-1172 comment). |
| st-wallet-tracker legacy_copy.rs:201, 214, 228 | one-time copy: partitions, fills by partition, coverage | system.parts (wt.fills), wt.fills, wt.wallet_coverage | `wt:legacy_source_*` | Operator CLI, not a request path. |
| st-wallet-tracker store/ch.rs:5359 | test-only scratch `pulse.candles_1m` (WT_TEST_*) | | | Not production. |
| st-labd / st-replay / st-lab-schema | lab cluster `pulse.signals_frames`, `system.*` | lab only | none | Not production `pulse`. |
| st-indexer identity_ch.rs:772, 906 | `system.columns` / `system.tables` on wt.token_identity | system | WT_TOKEN_IDENTITY (Lane::Writer) | Shaped; belongs to the indexer slice. |



## 4.3 Per-slice lines (shape.n | table | filter columns | selects)

### Part A: Interactive terminal and chart reads (S1)

### Table-to-reader lines


Format: `shape.n | table | filter columns (eq / range / IN) | selects`.

| shape.n | table | filter columns | selects |
|---|---|---|---|
| tape_page.1 | pulse.trades | mint eq; block_time range; trader eq (opt); pool eq + venue IN (opt) else ohlc_side_pool = 0; keyset (ts, slot, event_index, signature) < (opt); dedup LIMIT 1 BY signature, event_index | tape row (24 cols incl. 7 execution_* and price/dust/eligibility fragments) |
| tape_page.2 | pulse.trades | same, keyset > ; block_time >= cursor | same, oldest first |
| tape_page.3 | pulse.mint_price_summary | mint eq | max(last_ts) |
| top_traders.1 | pulse.trades | mint eq; ohlc_side_pool = 0; trader != ''; block_time >= now-7d; LIMIT 1 BY | per-trader sums/counts/first-last time, realized pnl, first buy/sell time |
| top_traders.2 | pulse.trades | mint eq; ohlc_side_pool = 0; trader != ''; slot >= floor AND block_time >= floor (opt); LIMIT 1 BY | same, lifetime |
| top_traders.3 | pulse.trader_pnl_daily | mint eq; day range (opt) | same columns from daily sums (dead code) |
| top_traders_rollup.1 | pulse.trader_pnl_daily UNION ALL pulse.trades | rollup: mint eq, day < open_from; raw: mint eq, ohlc_side_pool = 0, trader != '', block_time >= open_from, LIMIT 1 BY | per-trader lifetime sums |
| trader_book_seed.1 | pulse.trader_pnl_daily UNION ALL pulse.trades | as above plus block_time < cut | per-trader exact lamports, last slot |
| trader_funders.1-3 | pulse.wallet_links | wallet IN (page, <= 200); LIMIT 1 BY wallet | wallet, funder, funded_lamports, funded_at, proven |
| chart_1s.1 / chart_1m.1 | pulse.candles_1s / pulse.candles_1m | mint eq; ts range (+ day ranges on 1m) | merged open/high/low/close + main-pool volume and counts |
| chart_1s.2 / chart_1m.2 | pulse.candles_usd_1s / _usd_1m | mint eq; ts range | merged OHLC + whole-mint volume and counts |
| chart_1s.3 / chart_1m.3 | pulse.candles_q_1s / _q_1m | mint eq; quote_mint eq; ts range | merged quote OHLC + volume |
| chart_1s.4 / chart_1m.4 | pulse.pool_candles_1s / _1m | mint eq; pool eq; ts range | merged OHLC + volume |
| chart_from_trades.1 | pulse.trades | mint eq; is_wash_dust = 0; ohlc_side_pool = 0; block_time range; LIMIT 1 BY | per-bucket OHLCV fold |
| chart_from_trades.2 | pulse.trades | mint eq; is_wash_dust = 0; pool eq (+ venue IN for curves); block_time range; LIMIT 1 BY | per-bucket OHLCV fold |
| chart_from_trades.3 | pulse.trades | mint eq; is_wash_dust = 0; quote_mint eq; pool eq or ohlc_side_pool = 0; leg filter; block_time range; LIMIT 1 BY | per-bucket quote OHLCV fold |
| chart_from_trades.4 | pulse.trades | mint eq; block_time range; quote_mint != ''; quote_trust != stable; quote_usd > 0; sol_usd > 0; pool or ohlc_side_pool = 0; ORDER BY block_time DESC LIMIT 1 | quote_mint |
| chart_trades_exist | pulse.trades | mint eq; is_wash_dust = 0; ohlc_side_pool = 0; block_time range; LIMIT 1 | constant 1 |
| chart_carry_close | pulse.candles_1s or pulse.candles_1m | mint eq; high > 0; ts IN (subquery: ts range, high > 0, ORDER BY ts DESC LIMIT 1) | argMaxMerge(close) |
| chart_day_bounds | pulse.candles_1m_day_high | mint eq; day range | DISTINCT day as unix |
| terminal_marks.1 | pulse.trades_marks (slim) or pulse.trades | mint eq; ohlc_side_pool = 0; block_time range; side IN ('buy','sell'); LIMIT 1 BY; arrayJoin kinds via trader IN (cohort lists) / creator / platform / amount | per (bucket, kind) count, buys, top 3 rows |
| terminal_marks.2 | same | same, trader IN (user wallets) | same, single kind `wallet` |
| terminal_marks.3 | pulse.trades_marks_coverage; pulse.mint_daily_repair_pending | switch guard; scalar subquery by marker mint | min(covered_from), min(written_at), unproven marker, count |
| terminal_marks.4 | pulse.graduations / pulse.dex_orders / pulse.fee_claims / pulse.token_boosts / pulse.creates | mint eq (fee_claims: claimer eq, mint '' or eq) | one event row set per kind (<= 64) |
| terminal_pools.1 | pulse.trades (x2) + pulse.pools (x2 IN subqueries) | mint eq / mint IN (quote mints of this mint's pools); block_time > now-24h; GROUP BY slot, signature, event_index; newest_pool IN pools of mint | per-pool sum(lamports), uniqExact(signature) |
| terminal_pools.2 | pulse.pools | mint eq; GROUP BY venue, pool; LIMIT MAX_ROWS_READ | newest quote mint, ver, retired, reserve, kind, vaults |
| terminal_pools.3 | pulse.pools | mint eq; pool eq | same, one row |
| terminal_pools.4 | pulse.pools | mint eq | count, countIf(pool = ?), argMaxIf kind and venue |
| terminal_pools.5 | pulse.trades | mint eq; pool eq (+ venue IN); block_time > now-10 min / 6 h / 30 d; GROUP BY slot, signature, event_index | newest fill price and ts |
| terminal_pools.6 | pulse.creates; pulse.pools; pulse.mint_daily; pulse.trades | mint eq (trades: block_time > now-90 d) | mint (LIMIT 1) |
| terminal_holder_flows.1 | pulse.transfers | mint eq; to_owner IN / from_owner IN (page wallets); slot <= max_slot (opt); LIMIT 1 BY signature, event_index | per (owner, side, kind, counterparty) sums, counts, first_ts, top slot/amount |
| terminal_holder_fanout.1 | pulse.transfers | mint eq; kind = 'transfer'; from_owner IN (senders); slot BETWEEN ranges | per (sender, 300-slot bucket) up to 16 distinct recipients |
| terminal_completeness | pulse.coverage | mint eq; ORDER BY updated_at DESC LIMIT 1 | birth_slot, have_from, have_to, reached_birth |
| terminal_first_candle | pulse.mint_price_summary | mint eq | min(first_ts) |
| terminal_first_fill | pulse.mint_first_fill + pulse.mint_price_summary | mint eq both | argMinMerge(first_fill) (price, ts); min(first_ts) |
| terminal_token_anchor | pulse.candles_1m (x2), pulse.candles_1m_last_close, pulse.mint_daily | mint eq each; high > 0; ORDER BY ts ASC/DESC LIMIT 1 | first/last bar ts, last close, first trade time, first/last day, trade days |
| terminal_resync | pulse.ingest_breaks FINAL | status = 'open'; kind IN (4 loss kinds); detected_at > cursor; LIMIT | slot_from, slot_to, detected_at |
| dev_tokens.1 | pulse.creates | mint eq | any(creator) |
| dev_tokens.2 | pulse.creates | creator eq (not a sort-key column) | uniqExact(mint) |
| dev_tokens.3 | pulse.creates | creator eq; LIMIT 1 BY mint; ORDER BY block_time DESC LIMIT n | mint, ts, name, symbol |
| dev_tokens.4 | pulse.creates (x2) + pulse.graduations | mint IN (SELECT mint WHERE creator = ?); creator = birth; graduations mint IN | mint, ts, name, symbol |
| dev_tokens.5 | pulse.creates (x2) + pulse.graduations | candidate subquery (creator eq, ORDER BY block_time DESC LIMIT 1 BY mint LIMIT 200) | same |
| holder_book_read.1 | pulse.holder_book | mint eq; snap_ts = (SELECT max(snap_ts) ... mint eq); ORDER BY balance DESC LIMIT want | owner, balance |
| holder_state_owners.1 | pulse.holder_state | mint IN (1); GROUP BY mint, owner | boot_epoch, live owner count |
| holder_state_owners.2 | pulse.holder_state | mint eq; GROUP BY owner; epoch = trusted; balance > 0; ORDER BY balance DESC LIMIT 250,001 | owner, balance_raw |
| holder_state_owners.3 | pulse.holder_state | mint eq; owner IN (listed owners); GROUP BY owner | owner, balance_raw |
| trades_recent_slots.1 | pulse.trades or pulse.trades_recent | slot > lo [AND slot <= hi]; ohlc_side_pool = 0; LIMIT 1 BY signature, event_index | SELECT * projected to 24 trade columns |


### Part B: Token cards, search, counters, ATH, boot seeds (S2)

### Table-to-reader lines


Format: `shape.n | table | filter columns (eq / range / IN) | selects`

- SEARCH_MINT_IN.1 | pulse.creates | mint eq | argMax name/symbol/uri/venue/creator by block_time
- SEARCH_MINT_IN.2 | pulse.creates | lower(symbol) eq OR name substring (no key) | same argMax, group by mint, limit
- SEARCH_MINT_IN.3 | pulse.token_card | chain eq, mint eq | identity cols + supply cols, LIMIT 1 BY
- SEARCH_MINT_IN.4 | pulse.token_card | chain eq, lower(symbol) eq / lower(name) LIKE (no key) | identity cols, LIMIT 1 BY chain,mint, order created_at
- SEARCH_MINT_IN.5 | pulse.trades | mint IN (<=8), block_time >= now-30d, [day IN], [slot >=], [block_time >=], ohlc_side_pool = 0 | price, liq, 5m/1h/24h volume, last_ts, mayhem, max slot (LIMIT 1 BY signature,event_index)
- SEARCH_MINT_IN.6 | pulse.mint_price_summary | mint IN | max(last_ts)
- SEARCH_MINT_IN.7 | pulse.mint_price_summary | mint eq | max(last_ts)
- SEARCH_MINT_IN.8 | pulse.token_card FINAL | chain eq, mint eq | 20 card columns
- SEARCH_MINT_IN.9 | pulse.pools | mint eq | venue, pool, newest quote_mint/ver/retired/sol_reserve/pool_kind/vaults
- SEARCH_MINT_IN.10 | pulse.mint_daily | mint eq | max(high)
- SEARCH_MINT_IN.11 | pulse.dex_checked | mint eq, source eq | argMax(had_orders, checked_at)
- SEARCH_MINT_IN.12 | pulse.mint_price_summary + pulse.trades | mint eq; block_time in [born, born+2d), ohlc_side_pool = 0 | min(first_ts); max(is_mayhem)
- SEARCH_MINT_IN.13 | wt.token_identity | mint IN | symbol, name, image_uri, LIMIT 1 BY mint
- SEARCH_MINT_IN.14 | pulse.holder_snapshots | mint IN | argMaxIf holders/top10/dev, counts
- SEARCH_MINT_IN.15 | pulse.candles_1m_last_close | mint IN | argMaxMerge(last_close), max(last_ts)
- SEARCH_MINT_IN.16 | pulse.mint_daily; pulse.creates | mint eq | count/max(day); name, symbol, uri, creator, venue, block_time
- TOKENS_BATCH_COLD.A | pulse.token_card | chain eq, mint IN | identity, supply, created_at, graduated
- TOKENS_BATCH_COLD.B | pulse.mint_price_summary | mint IN | max(ath_high), max(last_ts)
- TOKENS_BATCH_COLD.C | pulse.candles_1m or candles_1s | toYYYYMMDD(ts) eq, (mint, ts) IN, high > 0 | argMaxMerge(close), max(high)
- TOKENS_BATCH_COLD.D | pulse.holder_snapshots | mint IN | holder metrics
- TOKENS_BATCH_COLD.E | pulse.graduations | mint IN | argMin(target_dex, block_time), argMin(venue, block_time)
- TOKEN_CARD_LOOKUP.1 | pulse.token_card | chain eq, mint IN (<=128) | 33 card columns, LIMIT 1 BY mint
- TOKEN_CARD_LOOKUP.2 | pulse.token_card | chain eq, mint eq | created_at, create_slot, creation_anchored
- TOKEN_CARD_LOOKUP.3 | pulse.token_card | chain eq, mint eq | created_at, create_slot, creation_anchored, creator, launchpad
- TOKEN_CARD_HYDRATE.1 | pulse.token_card | none (LIMIT 0) | 3 fee columns
- TOKEN_CARD_HYDRATE.2 | pulse.token_card | chain eq, OR of non-empty facts (full scan) | 17+ columns, LIMIT 1 BY chain,mint
- KNOWN_MINTS_SEED | pulse.creates, pulse.creates_provisional, pulse.token_card | none (token_card chain eq) | mint
- DEX_CHECKED_SEED | pulse.dex_checked | source eq, checked_at >= now-recheck | mint, max(checked_at), HAVING argMax(had_orders)=0
- DEX_CHECKED_LOOKUP | pulse.dex_checked | mint IN (<=128), source eq | mint, max(checked_at), HAVING argMax(had_orders)=0
- POOL_INVENTORY_SEED.1 | pulse.pools; pulse.creates | ingest_time >= now-28d, ver > 0; mint NOT IN creates(venue != dlmm) | mint, min(ver)
- POOL_INVENTORY_SEED.2 | pulse.pools; pulse.creates | same, mint IN creates | mint, max(ver)
- CREATES_LOOKUP.1 | pulse.creates | mint eq, slot > 0 | slot, creator (ORDER BY launcher flag, block_time desc)
- CREATES_LOOKUP.2 | pulse.creates | mint eq | slot, creator, block_time, venue (LIMIT PROBE_LIMIT)
- CREATES_LOOKUP.3 | pulse.creates | mint eq, slot > 0, venue NOT IN pool-inits | block_time, slot
- CREATES_LOOKUP.4 | pulse.creates_mint_genesis | mint eq | slot, block_time, creator, signature
- CREATES_LOOKUP.5 | pulse.creates | mint eq | min(slot), min(block_time)
- CREATES_LOOKUP.6 | pulse.creates | mint eq | venue (first by block_time)
- CREATES_LOOKUP.7 | pulse.creates | mint eq | age days
- CREATES_LOOKUP.8 | pulse.creates | mint eq, creator eq, venue NOT IN pool-inits | min(block_time)
- CREATES_LOOKUP.9 | pulse.creates, pulse.creates_provisional | mint eq, venue IN pool-inits, creator != '' | argMin(creator), min(block_time)
- GRADUATIONS_LOOKUP.1 | pulse.graduations | mint eq | min(block_time)
- GRADUATIONS_LOOKUP.2 | pulse.graduations | mint eq | min(slot)
- GRADUATIONS_LOOKUP.3 | pulse.graduations | mint eq | block_time, slot (LIMIT PROBE_LIMIT)
- HOLDER_BOOK_META_LOOKUP | pulse.holder_book_meta | mint IN | complete, boot_epoch, as_of, holders_est, last_walk_slot, armed_slot, supply_raw, supply_resolved, [covered_through_slot]
- IDENTITY_LOOKUP.1 | wt.token_identity | mint IN | name, symbol, json_uri, image_uri
- IDENTITY_LOOKUP.2 | wt.token_identity | chain eq, mint IN | decimals, supply_raw, known flags
- IDENTITY_LOOKUP.3 | pulse.creates | mint IN | argMax name/symbol/uri
- COVERAGE_LOOKUP.1-.2 | pulse.trades | mint eq, ohlc_side_pool = 0, [slot >=, block_time >=] | min(slot), max(slot), count()
- COVERAGE_LOOKUP.3 | pulse.trades | mint eq, floor, ohlc_side_pool = 0 | signature, block_time (ORDER BY slot ASC LIMIT 1)
- COVERAGE_LOOKUP.4 | pulse.trades | mint eq, floor, ohlc_side_pool = 0 | signature (ORDER BY slot DESC LIMIT 1)
- COVERAGE_LOOKUP.5 | pulse.coverage | mint eq | argMaxIf(birth_slot), groupUniqArrayIf
- COVERAGE_LOOKUP.6 | pulse.coverage | mint eq | have_from (newest row)
- TOKEN_COMPLETENESS.read | pulse.token_completeness | mint eq | facet, state, ver (LIMIT 1 BY facet)
- HOLDER_META.1 | pulse.holder_book_meta | mint IN, supply_resolved = 1, supply_raw > 0 | argMax(supply_raw, ver)
- HOLDER_META.2 | pulse.holder_snapshots | mint eq | holders, top10_pct, dev_pct (ORDER BY ts DESC LIMIT 1)
- MINT_DAILY_COUNTERS.1-.6 | pulse.mint_daily | mint eq | min/max/sum aggregates, argMin/argMaxMerge
- MINT_DAILY_COUNTERS.7 | pulse.mint_daily | mint IN, day >= today()-N | sum(trades), min(min_slot), max(max_slot)
- COUNTERS_SPLIT.1 | pulse.mint_daily | mint eq, toYYYYMMDD(day) NOT IN | 5 sums + max_slot
- COUNTERS_SPLIT.2 | pulse.trades | mint eq, ohlc_side_pool = 0, toYYYYMMDD(block_time) eq | count, buys, sells, volume, fees, max(slot) (LIMIT 1 BY)
- COUNTERS_REBUILD | pulse.trades | mint eq, ohlc_side_pool = 0, [floor, ceiling] | count, countIf buy/sell, sum volume, fee multiIf (LIMIT 1 BY)
- COUNTERS_BOUND_SHADOW | pulse.trades | mint eq, ohlc_side_pool = 0, floor, block_time <= ceiling | count()
- CARD_BASE | pulse.mint_daily | mint eq | 6 aggregates [+ gfee columns]
- CARD_BASE_BULK | pulse.mint_daily | cityHash64(mint) % 16 eq bucket (no key) | per mint sums [+ gfee]
- CARD_BASE_PROBE | pulse.mint_daily | mint IN (<=500) | DISTINCT mint
- GATE_SCREEN.2 | system.parts, pulse.mint_daily_backfill_ledger | database, table, active; partition < cutover | count
- GATE_SCREEN.3-.5 | pulse.mint_daily_backfill_ledger, rollup_repair pending table | done_at < epoch; day NOT IN | count; day list
- GATE_SCREEN.6 | system.tables | database, name | day, uuid, DDL
- GATE_SCREEN.7-.8 | system.parts, pulse.trader_pnl_backfill_ledger; system.columns, system.tables | as above | count; ready flag
- MIN_MAX_SLOT | pulse.trades | none (or block_time >= now-2d) | max(slot)
- MINT_PRICE_SUMMARY.1 | system.tables | database, name | metadata_modification_time
- MINT_PRICE_SUMMARY.2 | system.parts, system.tables, pulse.candles_1s, pulse.mint_price_summary | partition lists, day eq | counts, partition list, verify counts
- ATH_SEED.1 | pulse.mint_price_summary | mint eq | max(ath_high), min(first_ts)
- ATH_SEED.2 | pulse.trades | mint eq, floor, ohlc_side_pool = 0, is_wash_dust = 0, [ceiling] | maxIf(greatest(open, close price))
- ATH_SEED.3 | pulse.candles_1m (+token_card, mint_price_summary JOINs); candles_1m_day_high | mint IN, day/ts ranges | clean_high, raw_high, first_bar, supply
- ATH_SEED.4 | pulse.candles_usd_1m JOIN pulse.candles_1m | mint eq on both, ts | max(h)
- ATH_CANDLE_FLOOR.1 | pulse.mint_price_summary | mint IN (<=500) | max(ath_high), min(first_ts)
- ATH_CANDLE_FLOOR.2 | same as ATH_SEED.3 | mint IN | same
- ATH_CANDLE_FLOOR.3 | pulse.candles_1m + pulse.mint_price_summary | mint IN (<=40 per chunk) | max(high) per source
- ATH_DAILY_HIGH_READ.1 | pulse.mint_daily | mint eq, [day >= floor day] | max(high)
- ATH_DAILY_HIGH_READ.2 | pulse.mint_daily + pulse.mint_price_summary | mint IN (<=500) | max(high), argMinMerge(first_time), max(ath_high)
- ATH_REPAIR | pulse.trades | mint IN, ohlc_side_pool = 0, ix_name NOT IN, floor | DISTINCT mint
- RESERVES_LOOKUP.1 | pulse.trades | mint eq, floor, reserves > 0 | 3 reserve columns (ORDER BY slot DESC LIMIT 1)
- RESERVES_LOOKUP.2 | pulse.trades | slot IN, mint IN, startsWith(ix_name,'dbc_'), ohlc_side_pool = 0 | 7 columns
- WINDOW_BACKFILL | pulse.trades or pulse.trades_recent | block_time >= now-24h, slot range per chunk, ohlc_side_pool = 0 | 22 columns per trade row
- WINDOW_ROLLUP | trade_rollup_5m | bucket >= now-24h, max_slot >= ?, [mint eq] | sumIf volume/buys/sells windows (NO CALLER)
- LIVE_FRONTIER.1 | pulse.watermark FINAL | id eq | last_slot, updated_at
- TRADES_RECENT_SEED.1-.5 | system.tables, pulse.ingest_pins; pulse.trades_recent; pulse.trades (INSERT SELECT) | name eq; day; ingest_time < created | scalars, counts, copied rows


### Part C: Reconcilers, analytics and one-off jobs (S3)

### Table-to-reader lines

Format: `shape.n | table | filter columns (eq/range/IN) | selects`.
pro_trader.1 | pulse.trader_pnl_daily | day range (28 d) | mint, trader, sell_lamports, buy_lamports, buy_tokens_raw, sell_tokens_raw (2-level GROUP BY)
pro_trader.2 | pulse.trades | ohlc_side_pool eq, block_time range (28 d) | trader, mint, side, sol_amount_lamports, token_amount_raw
pro_trader.3 | system.parts, pulse.trader_pnl_backfill_ledger FINAL, pulse.trader_pnl_daily | partition_id range/NOT IN; day range | partition_id, day
pro_trader.4 | system.tables | database, name eq | create_table_query
pro_trader.5 | pulse.trades | ohlc_side_pool eq, block_time range, router_fee_gross_lamports > 0, trader != '' | DISTINCT trader
pro_trader.6 | pulse.trader_pnl_daily | day range, toYYYYMMDD(day) IN, router_trades > 0 | DISTINCT trader
pro_trader.7 | pulse.trades | as .5 plus toYYYYMMDD(block_time) NOT IN | DISTINCT trader
pro_trader.8 | system.parts LEFT JOIN pulse.mint_daily_repair_pending | mint eq (record), day range | day, wm, newest reason
pro_trader.9 | pulse.candle_repair_owner, pulse.mint_daily_repair_pending | lane eq; startsWith(mint), day range | owner, at, pending count
pro_trader.10 | system.tables | database eq, name IN | name, uuid, engine_full, comment, create_table_query
pro_trader.11/12 | pulse.axiom_users | wallet != '', source (!= / =) 'tip' | DISTINCT wallet
dev_ratio.1 (dead) | pulse.creates, pulse.graduations | venue NOT IN / IN, mint IN (subquery) | mint, creator
dev_ratio.2 (dead) | pulse.creates | creator IN (list), optional (mint,creator) NOT IN | creator, count(DISTINCT mint), uncovered, since_fill
dev_ratio.3 (dead) | pulse.graduations JOIN pulse.creates | c.creator IN | creator, count(DISTINCT g.mint)
dev_ratio.4 (dead) | pulse.creates, pulse.graduations | creator IN, mint IN | creator, uniqExact(mint), counted
dev_ratio.6 | pulse.creates, pulse.graduations | none (full scan by mint) | birth creator, graduated, launchpad
dev_ratio.7 | pulse.graduations | none | mint
dev_ratio.8 | pulse.creates, pulse.graduations | ingest_time range | mint, creator, venue / mint
dev_ratio.9 | pulse.creates | mint eq | creator, venue, block_time, ingest_time
dev_lifetime.1 (dead) | pulse.creator_launch_history | creator IN | creator, filled_at, chain counts, complete, read_at
quote_price_pool.1 | pulse.pools (+ scalar max(ver)) | venue eq, quote_mint IN (2), mint IN (<=1000) | asset, pool, anchor, last_fill_slot
pool_topology.1 | pulse.pools | ingest_time range (1 h), venue IN | mint, pool, depth, measured_at
pool_topology.2/3 | pulse.trades | mint IN (<=2000), ohlc_side_pool eq, block_time range, pool != '', ingest-lag | mint, argMax(pool, 5-tuple)
pool_topology.4 | pulse.pools | mint IN, pool != '' | mint, any(pool)
pool_topology.5 | pulse.pools | ingest_time range, quote_mint NOT IN anchors | quote_mint, max(ingest_time)
liquidity_events.1 | pulse.liquidity_events FINAL | mint eq, block_time/(block_time, signature, pool) keyset | 15 columns, LIMIT <= 200
insider_graph.1 | pulse.wallet_links FINAL | none (ORDER BY first_seen DESC LIMIT 50,000) | wallet, funder
insider_graph.2 | pulse.wallet_links | wallet IN (<=1000), walk_final / funded_lamports, funder | argMax(funder, first_tx_at, funded_lamports, funded_at)
insider_graph.3 | pulse.wallet_links | wallet eq | countIf pairs / finals, count
cohort_backfill.1/2/3/4 | pulse.cohorts | mint eq | cohort row (creator, create_slot, anchored, snipers, bundlers, insiders, venue, sniper_window, complete_through_slot, rule_epoch, insiders_checked, updated_at)
cohort_backfill.5 | pulse.cohorts | mint IN | max(updated_at)
cohort_backfill.7/6/birth.1 | pulse.trades or pulse.trades_marks, pulse.trades_unpriced | mint eq, slot range, side, ohlc_side_pool, reason IN | trader, slot / groupUniqArray(trader) by slot
cohort_backfill.8 | pulse.transfers | mint eq, kind eq, slot/block_time range | from_owner, to_owner (LIMIT 20,000)
cohort_backfill.9 | pulse.mint_daily | mint eq | min/max day
cohort_backfill.10 | pulse.transfers (ARRAY JOIN) | mint eq, kind eq, slot >=, w IN | DISTINCT hit
cohort_backfill.11 | pulse.trades, pulse.trades_unpriced | mint eq, slot >, trader IN (<=64) | DISTINCT trader
cohort_backfill.12/13 | pulse.transfers | block_time range 45 d, slot | min slot, buckets, holes
cohort_backfill.15 | pulse.trades_marks | mint eq, block_time range, ix_name = '', venue = '' | count
cohort_birth.2/3 | pulse.trades | mint eq, ohlc_side_pool, slot range | min(slot)
cohort_rederive (all) | pulse.creates, pulse.cohorts, pulse.graduations, pulse.mint_daily, pulse.trades(_marks,_unpriced), pulse.transfers, pulse.mint_daily_repair_pending | day/slot range with mint IN (list up to 250,000 candidates per day) | see entry
holder_book.1 | pulse.holder_book_meta, pulse.holder_state | mint eq | max(boot_epoch)
holder_book.2 | pulse.holder_walk_cursor FINAL | none | all cursor fields
holder_book.3 | pulse.holder_state | mint eq, boot_epoch eq, source eq, balance_raw > 0 | uniqExact(owner)
holder_book.4 | pulse.holder_book_meta | mint eq | supply_raw, supply_resolved
holder_book.5 | pulse.holder_book | mint eq, snap_ts = (subquery max) | owner, balance (LIMIT)
holder_book_meta_lookup | pulse.holder_book_meta | mint IN | meta columns, LIMIT 1 BY mint
stonkfun_backfill.1/2 | pulse.creates, pulse.token_card | mint IN (<=1000) | mint
token_card_backfill.3 | pulse.creates (+ wt.token_identity, pulse.graduations LEFT JOIN) | toYYYYMMDD(block_time) = day; mint IN | creates columns + identity + graduated
token_card_backfill.4 | pulse.mint_daily, pulse.token_card | mint range prefix, NOT IN | mint
token_card_backfill.5 | pulse.token_card, pulse.creates | chain eq; ver band; mint IN | token_card full row / uniqExact(mint)
creator_repair.1-7 | pulse.token_card, pulse.creates, pulse.trades | mint keyset; creator IN; chain eq; (slot,signature,mint) IN | token_card rows, birth creators, buyers
quote_scale_repair (all) | system.tables/columns, pulse.trades (via view bodies), pulse.mint_daily, pulse.trader_pnl_daily, pulse.candle_repair_owner, pulse.mint_daily_repair_pending | mint eq, day range; lane eq | sums, owners, markers
sol_usd_history.1 | pulse.quote_price_log | ts range (1 h), sol_usd > 0 | minute, median(sol_usd)
transfers_backfill.1 | pulse.creates FINAL | block_time range, (slot, mint) keyset, venue IN | mint, slot, venue
transfers_backfill.2 | pulse.mint_daily | mint IN | mint, sum(trades) >=
transfers_backfill.3 | pulse.transfers | mint IN, slot range | mint, slot, signature, event_index (LIMIT 1,000,000)
transfers_backfill.4/5 | pulse.transfers_backfill_capped FINAL, pulse.transfers_backfill_cursor FINAL | lane eq (done = 0) | resume rows / cursor
wt_lane | system.tables, wt.shed | database, name IN; none | count, max(rev)
persist_probe.1 | system.parts | database, table, partition IN | count
persist_probe.2-7 | pulse.trades / pulse.transfers (R::TABLE) | toYYYYMMDD(block_time) eq, slot IN, [scope IN / mint IN]; slot BETWEEN; (slot, signature, event_index) eq | slot, signature, event_index
persist_probe.8 | pulse.holder_state, pulse.holder_book_meta, pulse.token_card | none | max(ver)
persist_probe.10 | pulse.trades | mint eq, (slot, signature, event_index) IN (<=256); mint eq, slot range | keys / signature + reserves
schema_gate | system.columns, system.tables, system.databases, pulse.mint_daily_repair_pending, pulse.token_card (LIMIT 0) | database, table/name | counts, DDL text, record day
cold_compact | system.parts | database, table | partition_id, parts, tiny_parts, bytes
cold_export | pulse.trades / pulse.transfers, pulse.exports, s3() | toDate(block_time) eq or < now - N d; table_name eq | distinct days, count, full rows
ops_burn_ledger | system.query_log, ops.query_burn_hourly | hour / event_time range | query burn aggregates
(relayouts) | system.tables/mutations/parts/columns/processes/disks; pulse.<table> | database eq; filter (part / partition) | metadata; digest count + sum(hash)


### Part D: Candle pipeline: backfill, repair, trust (S4)

### Table-to-reader lines


Format: `shape.n | table | filter columns (eq/range/IN) | selects`

candle_backfill.1 | pulse.trades FINAL (x2) | block_time day via toYYYYMMDD (eq), ohlc_side_pool eq 0, is_wash_dust eq 0 | 23 columns (CANDLE_HISTORY_INPUT_COLUMNS), writes folded rows to pulse.candles_1m via Null table + MV
candle_backfill.3 | system.processes | query_kind eq, match(lower(query)) | count
candle_backfill.4 | system.parts (trades) | database, table, active, partition_id eq day | max(max_block_number)
candle_backfill.5 | system.processes | startsWith(query), position(query) | count
candle_backfill.6 | system.parts (candles_1m) or pulse.candles_1m | partition_id eq day, or ts range of one day | sum(rows) or count()
candle_backfill.7 | pulse.candles_1m_backfill_ledger | day eq | now(), max(done_at)
candle_backfill.8a | system.parts (trades) | active | partition_id, max(max_block_number) GROUP BY partition_id
candle_backfill.8b | system.parts or pulse.candles_1m | active (day layout) / none (month: full ts scan) | DISTINCT partition_id / DISTINCT toYYYYMMDD(ts)
candle_backfill.8c | system.tables | database, name eq | engine_full / create_table_query
candle_backfill.8d | pulse.candles_1m_backfill_ledger FINAL | none (full) | day, state, seed_version, source_watermark
candle_pool.1a | system.tables | database eq, name IN (4 names) | count
candle_pool.1b | system.tables | database eq, name IN (2 views), as_select | name, metadata_modification_time
candle_pool.1c | pulse.ingest_pins | name eq, chain eq | min(value)
candle_pool.1d | pulse.pool_candles_days | version eq, GROUP BY day | day, argMax(tuple(state, source_watermark), written_at)
candle_pool.1e | system.parts (trades) | active | partition_id, max(max_block_number)
candle_pool.3a | pulse.trades FINAL | day triple IN, pool != '', cityHash64(mint) % N eq, slot bound, block_time range | count (shard counts)
candle_pool.3b | pulse.trades FINAL + pulse.pool_candles_1s/1m | day eq, cityHash64(mint) % N eq | FULL OUTER JOIN count of mismatches
candle_pool.2 | pulse.trades FINAL | day IN triple, pool != '', slot bound | count, max(ingest_time)
candle_quote.1a | system.tables | database eq, name eq | uuid hash, metadata_modification_time
candle_quote.1b | pulse.candles_q_days | family eq | day, argMax newest tuple GROUP BY day
candle_quote.2a | pulse.trades FINAL, pulse.candles_q_1s/1m or pulse.candles_usd_1s/1m, pulse.sol_usd_minute | day eq, quote leg filter | counts
candle_quote.2b | pulse.candles_q_days | day eq | family, argMax tuple GROUP BY family / count
candle_repair.1a | pulse.candle_repair_owner | lane eq | argMax(owner, at)
candle_repair.1b | pulse.candle_repair_queue | none (full) GROUP BY day, mint; outer state eq | counts and key lists
candle_repair.1c | pulse.candle_repair_publish | none GROUP BY day; outer state eq | day, last_target, last_mints
candle_repair.1d | pulse.trade_key_breaks + pulse.candle_repair_queue | kind eq, detected_at range 30 d | key_day, mint, break_ms (LEFT JOIN)
candle_repair.2a | pulse.trades | mint IN (<=2048), day IN triple, slot bounds | count (fence, no FINAL)
candle_repair.2b | pulse.trades FINAL | mint IN, day IN triple, slot bounds | 23+ columns into TEMPORARY Memory table
candle_repair.2c | candle_repair_source (session temp) | none | fold INSERTs, raw counts, usd checks
candle_repair.2d | pulse.candles_1s/1m_repair_stage etc. | day eq, mint IN | counts per mint
candle_repair.2e | pulse.candles_1s/1m, candles_q_*, candles_usd_* | mint IN, ts range of one day | DELETE; folded counts sum(trades/buys/sells) GROUP BY mint
candle_repair.2f | system.parts, pulse.candles_1m_backfill_ledger FINAL | partition_id eq / day eq | table names / state
candle_parity.1 | pulse.trades FINAL + pulse.candles_1m | day triple IN, cityHash64(mint) % 8 eq, slot bound; toYYYYMMDD(ts) eq | per-mint parity aggregates
candle_parity.2 | pulse.trades FINAL, pulse.trades_unpriced FINAL | day eq, sol_usd eq 0; reason eq | count
candle_trust.1a | pulse.candle_day_trust | none (full) GROUP BY rung, day | verdict tuple
candle_trust.1b | pulse.candles_1m_backfill_ledger FINAL | none | day, state, done_at, seed_version
candle_trust.2a | pulse.trades FINAL (x2: day and neighbour-day anti-join) | day eq, ohlc_side_pool, is_wash_dust, (k, slot) NOT IN | mint, count GROUP BY mint
candle_trust.2b | pulse.candles_1s or candles_1m | ts range of one day | mint, sum(trades) GROUP BY mint
candle_trust.2c | system.parts / pulse.candles_1m | active | table, partition_id (month layout: full ts scan)
candle_trust.3 | pulse.candle_day_trust | rung eq, day eq, version eq | count / verdict
candle_trust.4 | system.parts (trades) | active, partition_id | partition_id, max(max_block_number)
candle_day_high.fill | pulse.candles_1m | _partition_id eq | mint, toDate(ts), high, count()
candle_day_high.records | rollup_repair PENDING_TABLE | mint eq done-marker, state eq 2 | argMax(reason, ver)
candle_last_close.fill / refold | pulse.candles_1m | _partition_id eq or one day ts range, mint IN | mint, argMaxMergeState(close), max(ts)
ath_high_fold.1 | PENDING_TABLE; system.parts (trades) | mint IN 3 markers, state eq 2; active | records; partition_id, max watermark
ath_high_fold.2a | pulse.trades | day eq, slot range or mint range, ohlc_side_pool eq 0, is_wash_dust eq 0 | mint, min/max slot, max price per mint
ath_high_fold.2b | pulse.trades | day eq | slot-bucket counts or mint counts
ath_high_fold.2c | system.mutations | database, table, create_time range, is_done | count
ath_high_fold.2d | pulse.mint_daily | day eq, mint IN (16) | max(high) GROUP BY mint


### Part E: Consistency, backfill, folds, gap and ledger loops (S5)

### Table-to-reader lines

Format: `shape.n | table | filter columns | selects`. eq = equality, range = range, IN = list. "dedup" = LIMIT 1 BY or argMin copy rule; no statement in this slice uses FINAL on pulse.trades except fold_confirm.2, fold_confirm.5, redrive.5, pnl_backfill.5, mint_daily_backfill.5.

| entry | table | filter columns | selects |
|---|---|---|---|
| rollup_repair.1/2 | pulse.trades | mint eq, toYYYYMMDD(block_time) eq (partition), ohlc_side_pool eq | count, countIf(side), sum(sol_amount_lamports), fee expr (fee_lamports, creator_fee_lamports, venue), optional signature/event_index/slot (dedup LIMIT 1 BY) |
| rollup_repair.3 | pulse.trades | mint eq, day eq, ohlc_side_pool eq; GROUP BY signature, event_index | argMin tuple (side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue) by (slot, ingest_time), network_fee_lamports, fee_rule_version, fee_counted_lamports, counted_tip_lamports, router_fee_gross_lamports, is_wash_dust |
| rollup_repair.4/5/10 | pulse.mint_daily | mint eq, day eq | sum of trades, buys, sells, vol_lamports, fees_lamports, fp, gfee_lamports, gfee_unstamped_rows, gfee_dust_rows; min/max slots, argMinMerge/argMaxMerge, max(high) |
| rollup_repair.6/7 | pulse.trades | mint eq or IN(n), day eq, ohlc_side_pool eq; GROUP BY mint, signature, event_index | as .3 plus slot, block_time, ord expression |
| rollup_repair.8/9 | pulse.trades | mint eq or IN, day eq, is_wash_dust, ohlc_side_pool | candle price columns, maxIf(high) |
| rollup_repair.11 | pulse.mint_daily | day eq, mint IN(n) | same as .10 per mint |
| rollup_repair.12 | pulse.mint_daily_repair_pending | none (whole table); argMax(ver) | mint, day, reason, state, ver |
| rollup_repair.13 | pulse.mint_daily | day eq, mint range (mint > cursor) | mint (keyset pages of 512) |
| rollup_repair.14 | pulse.mint_daily | mint eq | day (<=64) |
| consistency_jobs.1 | pulse.trades or pulse.trades_recent | slot range (4000 slots) | count, uniqExact(slot, signature, event_index) |
| consistency_jobs.2 | pulse.trades | mint eq, block_time range (<=26 h), ohlc_side_pool | toStartOfHour(block_time), count |
| consistency_jobs.3 | pulse.trades (twice in one statement) | mint eq, block_time range (1 h), ohlc_side_pool, LIMIT 1 BY | all candle price columns, side, amounts |
| consistency_jobs.4 | pulse.candles_1s | mint eq, ts range (1 h) | sum(trades, buys, sells, vol_sol, vol_token), max(high), min(low) |
| consistency_jobs.5 | pulse.watermark FINAL | id eq | last_slot, heal_from, heal_to, heal_lossy*, updated_at |
| consistency_jobs.6 | pulse.trades | mint IN(<=20), block_time >= now()-900 s, ohlc_side_pool | max(block_time) per mint |
| consistency_jobs.7/8 | pulse.ingest_breaks FINAL | kind, status, slot range | kind, status, count, min(detected_at); slot_from, slot_to |
| consistency_jobs.9/10/11 | pulse.trades or trades_recent; pulse.trade_key_breaks | block_time >= now()-6 h/12 h, slot IN(list), slot BETWEEN ranges, signature IN subquery; kind, kept, day, slot IN | uniqExact keys, signature, event_index |
| consistency_jobs.12 | pulse.transfers | block_time >= now()-12 h, slot IN(list) | uniqExact(mint, slot, signature, event_index) |
| consistency_jobs.13 | system.parts, system.storage_policies | database, active, table IN | table, partition, part counts |
| consistency_jobs.14/15 | pulse.trades | toYYYYMMDD(block_time) eq, slot (ORDER BY slot LIMIT 1; slot range 1200) | slot; count, uniqExact(slot, signature, event_index) |
| consistency_jobs.16 | pulse.transfers, pulse.wallet_transfers | toYYYYMMDD(block_time) eq, mint or owner prefix range 'A'..'AM' | count, uniqExact(key) |
| consistency_jobs.17 | pulse.mint_daily LEFT JOIN pulse.trader_pnl_daily / pulse.candles_1m | day range, mint prefix range (pnl only); ts range (candles) | sum(trades) per day vs sum(buys+sells) / sum(trades) |
| consistency_jobs.18 | pulse.ingest_breaks FINAL, pulse.trades(_recent), pulse.trade_key_breaks, pulse.candle_repair_owner, system.tables, system.columns | slot IN/BETWEEN lists, block_time >= now()-6 h/8 h, kind, status | slot_from; DISTINCT slot, signature, event_index, mint, trader, day, block_secs; count |
| counters_reconcile.1 | system.parts | table, active | partition_id, max(max_block_number, data_version) |
| counters_reconcile.2 | pulse.mint_daily_repair_pending | mint eq (sentinel) | day, argMax(reason, ver), max(ver) |
| counters_reconcile.3 | pulse.mint_daily_backfill_ledger FINAL | none | day |
| counters_reconcile.5/6 | pulse.trades | toYYYYMMDD(block_time) eq | intDiv(slot, 20000) groups / mint, count |
| counters_reconcile.7/8 | pulse.trades | day eq, ohlc_side_pool eq, slot window [lo-1024, hi (+1024)) or mint range; dedup ORDER BY slot, signature, event_index, ingest_time | per mint: count, countIf(side), sum(sol_amount_lamports), fee expr, sum(cityHash64(signature,event_index)), gfee/dust/high legs |
| counters_reconcile.9 | pulse.mint_daily | day eq | per mint sums of all legs, max(high) |
| counters_reconcile.10 | system.query_log | event_date, event_time, type, query_id prefix | sum(read_bytes) |
| slot_ledger.1 | pulse.slot_expected | slot range (<=4000) | slot, max(expected_txs), max(expected_rows), max(committed_rows) |
| slot_ledger.2 | pulse.trades or trades_recent | slot range (<=4000) | slot, count(DISTINCT (signature, event_index)) |
| slot_ledger.3/4/5 | pulse.slot_expected | slot >= max-20000, flushed_at range | max(slot) / min(slot) |
| slot_ledger.6-9 | pulse.ingest_breaks FINAL | kind, status, slot range | slot_from, slot_to, expected, landed, detail, kind |
| slot_ledger.10 | pulse.slot_shortfall JOIN pulse.slot_shortfall_judged | none (whole tables); updated_at <= now()-300 s | slot, notes, version |
| fold_confirm.1 | system.parts, pulse.mint_daily (whole), pulse.mint_daily_backfill_ledger FINAL | partition, d < today, d >= cutover | day, rollup rows, raw rows |
| fold_confirm.2 | pulse.trades FINAL | day IN (1 day), ohlc_side_pool | day, count |
| fold_confirm.3/5 | pulse.mint_daily_confirmed FINAL; pulse.mint_daily_backfill_ledger FINAL; system.parts; pulse.mint_daily (day); pulse.trades FINAL (day) | day eq | counts |
| fold_proof_probe.1/2/3/4 | system.asynchronous_loader, system.server_settings, system.tables; pulse.mint_daily_repair_pending | mint eq (`~fold_unproven`) | uptime, counts, DDL, max(ver) |
| zero_exact_verify.1-4 | pulse.mint_daily_repair_pending | mint IN / eq (sentinels), day IN | mint, day, argMax(reason, ver), max(ver) |
| zero_exact_verify.5 | pulse.trades | day eq, ohlc_side_pool, slot >= (opt), mint IN(<=200) | min(greatest(block_time, ingest_time)), min(block_time), count per mint |
| trader_pnl_check.7 | pulse.trades -> pulse.trader_pnl_fp | day eq, slot window, dedup; ohlc_side_pool, trader, block_time floor | per mint count, min/max block_time, fingerprint sums over trader, side, amounts, router_fee_gross_lamports, token decimals |
| trader_pnl_check.8 | pulse.trader_pnl_daily -> pulse.trader_pnl_fp | day range | per mint, day sums |
| trader_pnl_check.9 | pulse.trader_pnl_fp | run, src, day | mint, day (mismatch) |
| trader_pnl_check.10 | pulse.trades (bounded view body) FULL OUTER JOIN pulse.trader_pnl_daily | mint IN(1), block_time range / day range | count of differing traders |
| trader_pnl_rebuild (Done) | system.tables, pulse.mint_daily_repair_pending | name IN, mint eq | DDL, ledger rows |
| pnl_backfill.5 | pulse.trades FINAL | day eq, ohlc_side_pool | mint, trader, block_time, sol_amount_lamports, token_amount_raw, side |
| mint_daily_backfill.5 | pulse.trades FINAL | day eq, ohlc_side_pool | STAGING_COLUMNS (+ gfee columns) |
| global_fees_fold.3/4 | pulse.trades | day eq, ohlc_side_pool, slot window; GROUP BY mint, signature, event_index | per mint sum of key fee / dust |
| global_fees_fold.5 | pulse.mint_daily | day eq | per mint gfee sums, min/max slot, trades |
| global_fees_fold.6/7 | pulse.mint_daily_repair_pending; pulse.trades + pulse.ingest_pins | mint IN(sentinels), state; slot >= cutover, block_time pinned window | day, reason; day |
| truncation_refill.1/2/3 | pulse.mint_daily_repair_pending; pulse.trades (_partition_id, slot) | mint eq; partition IN, slot window, signature IN (GROUP BY ... HAVING) | day, reason; min/max slot, count; per-row columns |
| gap_heal.1 | pulse.watermark FINAL | id eq | last_slot, updated_at, heal_* |
| gap_heal.2 | pulse.trades or trades_recent | slot windows (5 sampled) | uniqExactIf(slot) per window |
| gap_heal.3 | pulse.ingest_breaks FINAL; pulse.trades | kind, status, slot range; slot BETWEEN windows (500k) | slot_from, slot_to, hole bounds; DISTINCT slot; count per slot |
| restart_gap.1/2 | pulse.watermark FINAL; pulse.ingest_breaks FINAL; pulse.trades | id; kind, status, detected_at; slot BETWEEN, block_time | last_slot; count; max(block_time); count, uniqExact(slot) |
| redrive.1-5 | pulse.txs_undecodable FINAL; pulse.trades FINAL | redriven_at IS NULL, redrive_outcome; slot BETWEEN, signature IN | window columns; DISTINCT signature, event_index |
| recount.1-3 | pulse.trades or trades_recent | block_time hour; slot band (<=20000) | min/max slot; count(DISTINCT (signature, event_index)) per slot; slot, signature |
| recount.4/5 | pulse.coverage FINAL; pulse.trades | reached_birth, have range; mint eq, slot range, ohlc_side_pool | mint, have_from, have_to; count(DISTINCT signature) |
| shed_redrive.1-5 | pulse.shed_ranges FINAL; pulse.trades or trades_recent | recovered, table, rows; day eq, slot range, mint > cursor / IN | range columns; DISTINCT mint; keys; uniqExact |
| resume_anchor.1/2 | pulse.watermark FINAL | id eq (1 and 2) | last_slot, updated_at |
| quarantine_replay.1 | pulse.trades_unpriced | reason eq, block_time window (6 h slice of 30 d), venue NOT IN | DISTINCT mint, quote_mint |
| confirmed_gate_audit.1/2 | pulse.trade_key_breaks | kind eq, detected_at >= now()-24 h/48 h | slot, count, min(detected_at); DISTINCT slot |
| repair_bin | pulse.creates (FINAL), pulse.trades | mint range, block_time; slot range | operator only |


### Part F: st-api, AI, wt ledger and other crates (S6)

### Table-to-reader lines

shape.n | table | filter columns | selects

API_IDENTITY_LOOKUP.1 | pulse.creates | mint IN (eq/IN) | mint, argMax(symbol,block_time), argMax(name,block_time)
API_LAST_TRADE_PRICE.1 | pulse.candles_1m_last_close | mint IN | mint, argMaxMerge(last_close), max(last_ts)
API_COST_BASIS_LOOKUP.1a | pulse.trades | mint IN, trader IN, side='buy', ohlc_side_pool=0, token_amount_raw>0 | mint, sum(sol_amount_lamports), sum(token_amount_raw), max(block_time)
API_COST_BASIS_LOOKUP.1b | pulse.transfers | mint IN, to_owner IN, from_owner NOT IN, amount_raw>0 | mint, sum(amount_raw), min(block_time)
API_COST_BASIS_LOOKUP.2 | pulse.trades | per mint (mint = AND block_time range 1 day) OR-ed, ohlc_side_pool=0, amounts>0 | mint, argMax(sol_amount_lamports/token_amount_raw, block_time)
API_CREATED_MINTS.1 | pulse.creates (twice) | inner creator = X; outer mint IN (subquery) | mint, creator, block_time, ingest_time
API_BOT_DEV_LAUNCHES.1 | pulse.creates (projection p_by_creator) | creator IN, block_time range | creator, mint, min(block_time)
API_BOT_DEV_LAUNCHES.2 | pulse.token_card | chain = 'solana', mint IN | mint, name, symbol, image_url, creator, launchpad, create_slot, created_at
API_BOT_DEV_LAUNCHES.3 | pulse.trades | slot IN, mint IN, side='buy', ohlc_side_pool=0, block_time range | mint, slot, max(is_mayhem)
API_CONSISTENCY_PARITY.1 and .3 | pulse.trades | ohlc_side_pool=0, mint IN, signature IN, block_time range | DISTINCT signature
API_CONSISTENCY_PARITY.2 | pulse.ingest_breaks | INSERT | kind, slot_from, slot_to, expected, landed, detail
API_KOL_FRONTIER.1 | system.parts | database, table, active, max_time > now-3d | max(max_time)
API_KOL_FRONTIER.2 | pulse.trades | slot >= (max slot subquery)-1000, block_time > now-3d | max(block_time)
API_KOL_FRONTIER.3 | (none) | | now64(3)
API_KOL_DAY_CHUNK.1 | pulse.trades | trader IN (PREWHERE), ohlc_side_pool=0, block_time one day, optional ingest_time <= | trader, mint, 4 sumIf over sol_amount_lamports/token_amount_raw by side (dedup by LIMIT 1 BY slot, signature, event_index)
API_KOL_DAY_INCREMENT.1 | pulse.trades | trader IN (PREWHERE), ohlc_side_pool=0, slot > prune, ingest_time <=, block_time one day | slot, signature, event_index, argMax(trader, mint, side, sol_amount_lamports, token_amount_raw), min/max(ingest_time)
API_KOL_DAY_INCREMENT.2 | pulse.trades | block_time >= frontier-600s, ingest_time <= frontier | max(slot)
API_KOL_PART_LOG.1 | system.part_log | event_date, event_time_microseconds >=, database, table, event_type IN, partition_id range | partition_id, countIf(NewPart), countIf(MutatePart), max(event_time_microseconds)
WT_FILLS_INSERT | wt.fills | INSERT | 28 columns
WT_COVERAGE.1 | wt.wallet_coverage | wallet =, parser_version = | 22 columns, newest rev
WT_COVERAGE.2 | wt.wallet_coverage | INSERT | 25 columns
WT_FILLS_READ.1 | wt.fills | wallet = | 18 columns, newest ver per (wallet,slot,signature,leg_index)
WT_TRANSFERS_READ.1 | wt.fills | wallet =, value_kind='none', token_raw>0 | signature, side, mint, token_raw, token_decimals, block_time
WT_TOKEN_IDENTITY.1 | wt.token_identity | mint IN | 12 columns, newest ver per mint
WT_TOKEN_IDENTITY.2 | wt.token_identity | INSERT | 14 columns
AI_MIGRATIONS.1 | pulse.graduations | block_time >= now-24h | mint, max(block_time), argMax(target_dex)
AI_PULSE_WINDOW.1 | pulse.trades | ohlc_side_pool=0, block_time >= now-1h | count, uniqExact(mint), uniqExact(trader)
AI_PULSE_WINDOW.2 | pulse.creates, pulse.graduations | block_time >= now-1h | uniqExact(mint) each
AI_TOKEN_SUMMARY.1 | pulse.creates | mint = | min(block_time), argMin(creator), argMin(venue), count
AI_TOKEN_SUMMARY.2 | pulse.graduations | mint = | max(block_time), argMax(target_dex), count
AI_TOKEN_SUMMARY.3 | pulse.trades | ohlc_side_pool=0, mint =, block_time >= now-30d | count, uniqExact(trader), min/max(block_time), countIf buy/sell
AI_TOKEN_TRADERS.1 | pulse.trades | ohlc_side_pool=0, mint =, trader != '', block_time >= now-30d | trader, countIf/sumIf by side, min/max(block_time)
AI_TOKEN_TRADERS.2 | pulse.trades | ohlc_side_pool=0, mint =, block_time >= now-30d, amounts>0 | max(block_time), argMax(sol_amount_lamports), argMax(token_amount_raw), count
AI_TOKEN_TRADERS.3 | pulse.cohorts | mint = | creator, anchored, snipers, bundlers, insiders (newest updated_at)
AI_MARKET_PROBE | (none) | | constant statements
AI_MARKET_SCHEMA.1 and .2 | system.tables, system.columns | database = 'pulse' (and table =) | name; name, type
AI_MARKET_SQL.1 | model-chosen (pulse.creates, pulse.graduations, 17 columns of pulse.trades by grant) | model-chosen | model-chosen


# 5. Overlaps

## 5.0 Cross-slice summary

The same fact is fetched from several tables or statements. The summary names the sites; the per-slice sections after it carry the file:line detail (A = S1 terminal, B = S2 cards, C = S3 jobs, D = S4 candles, E = S5 consistency, F = S6 st-api).

| Fact | Where it is fetched (shape.statement, with source where the slice gives it) |
|---|---|
| Token metadata (name, symbol, image, uri, supply) | `pulse.token_card` (token_card_hydrate.2, token_card_lookup.1, search_mint_in.3/.4/.8, tokens_batch_cold.A; api_bot_dev_launches.2 `clickhouse_trades.rs:573` area); `pulse.creates` (search_mint_in.1/.2/.16, identity_lookup.3, api_identity_lookup.1 at `clickhouse_trades.rs:492`, dev_tokens.3-5 for name and symbol); `wt.token_identity` (identity_lookup.1/.2, search_mint_in.13, wt_token_identity.1). Three stores, read on different paths. The indexer shape `identity_lookup` (11.7k calls/day) and the st-api shape `api_identity_lookup` (13.6k calls/day, 147 GB/day) read the same `pulse.creates` columns for the same purpose. |
| Latest price / last trade | `pulse.candles_1m_last_close` (search_mint_in.15, api_last_trade_price.1 `last_trade_price.rs:128`, terminal_token_anchor, `wt:candle_marks_latest` in st-wallet-tracker `ch_queries.rs:792`); `pulse.mint_price_summary.last_ts` (search_mint_in.6/.7, tape_page.3, tokens_batch_cold.B); raw `pulse.trades` (search_mint_in.5, reserves_lookup.1, terminal_pools.5, ai_token_traders.2, api_cost_basis_lookup.2); candle rung close (chart_carry_close, tokens_batch_cold.C); `pulse.mint_daily` last_day (search_mint_in.16); registry RAM (live). |
| All-time high | `pulse.mint_price_summary.ath_high` (ath_seed.1, ath_candle_floor.1, tokens_batch_cold.B, ath_daily_high_read.2); `pulse.mint_daily.high` (search_mint_in.10, ath_daily_high_read.1/.2, ath_high_fold writes it from trades); `pulse.candles_1m` highs (ath_seed.3, ath_candle_floor.3); raw `pulse.trades` (ath_seed.2); `pulse.candles_usd_1m` (ath_seed.4); `pulse.candles_1m_day_high` (ath bound from candles, written by candle_day_high fill). The card takes a max-merge of these (Part B). Same SQL text appears under two shape ids: `seed_high_sql` (ath_daily_high_read.1 and search_mint_in.10), `clean_peak_sql` (ath_seed.3 and ath_candle_floor.2). |
| Volume, buys, sells, tx counts, fees | `pulse.mint_daily` (card_base, card_base_bulk, mint_daily_counters.1-.7, counters_split.1); raw `pulse.trades` (counters_rebuild, counters_split.2, search_mint_in.5, window_backfill, ai_token_summary.3, ai_pulse_window.1); candle rungs (volume per bucket, chart_1s/chart_1m); `pulse.trader_pnl_daily` and `pulse.trades` (top traders sums); `pulse.trades_marks` (marks counts); `trade_rollup_5m` (window_rollup, no caller). Part E adds the day-level recomputations: the same deduplicated `pulse.trades` day is scanned by rollup_repair, counters_reconcile, global_fees_fold and consistency_jobs with one copy rule, and by fold_confirm, slot_ledger, recount and gap_heal for counts. |
| First trade / first candle / history start | `mint_price_summary` min(first_ts) (terminal_first_candle, terminal_first_fill), `mint_first_fill` (terminal_first_fill), `candles_1m` first priced bar (terminal_token_anchor), `mint_daily` min_slot / first_time / first day (terminal_token_anchor, mint_daily_counters.1-.5, cohort_backfill.9), `coverage` (terminal_completeness, coverage_lookup.5/.6, cohort_backfill.14 `earliest_trade_slot_sql`), raw `pulse.trades` min/max slot (coverage_lookup.1-.4, min_max_slot, cohort_birth.2/.3), `creates` min(slot, block_time) (top_traders.2 floor), `token_card.create_slot` (cohort_scan_marks), `trades_recent`. |
| Creator / dev of a token | `pulse.creates.creator` (creates_lookup.1-.9, dev_tokens.1-5, dev_ratio.6/.9, creator_repair.4, ai_token_summary.1, api_created_mints.1 `clickhouse_trades.rs:397`, api_bot_dev_launches.1), `pulse.token_card.creator` (creator_repair.2, api_bot_dev_launches.2, search_mint_in.8), `pulse.cohorts.creator` (cohort_backfill.1-4, ai_token_traders.3), `pulse.creates_mint_genesis` (creates_lookup.4, cohort_scan_marks), `trades.creator` column (marks, tape `is_dev`). `creator_repair` exists because the stores disagree (sentinel, empty or platform wallet in the card). Part F notes three different creator definitions side by side (argMin with ingest tie-break, no birth rule, card value). |
| Holder balances / counts / top10 | `pulse.holder_book` (holder_book_read.1, holder_book.5), `pulse.holder_state` (holder_state_owners.1-3, holder_book.3), `pulse.holder_book_meta` (holder_book_meta_lookup, holder_book.4), `pulse.holder_snapshots` (search_mint_in.14, tokens_batch_cold.D, holder_meta.2), `pulse.transfers` flows (terminal_holder_flows), RAM ledger. |
| Pools, liquidity, reserves | `pulse.pools` (terminal_pools.2/.3/.4/.6, search_mint_in.9, quote_price_pool.1, pool_topology.1/.4/.5, pool_inventory_seed), `pulse.liquidity_events.pool_sol_after_lamports` (liquidity_events.1), raw `pulse.trades` reserves (reserves_lookup.1, terminal_pools.5, pool_topology.2/.3). Five reads of `pulse.pools` keyed by mint in Part A alone. |
| Per-trader PnL and cost basis | `pulse.trades` (top_traders.1/.2, ai_token_traders.1, api_kol_day_chunk.1, api_cost_basis_lookup.1a/.2), `pulse.trader_pnl_daily` (top_traders_rollup.1, trader_book_seed.1, pro_trader.1), `wt.fills` (wt_fills_read.1), `wallet_tracker.*`. The weighted-average-cost formula is written three times in st-api (ai_token_traders.1, api_kol_day_chunk window rows, api_cost_basis_lookup). |
| History coverage / completeness | `pulse.coverage` (terminal_completeness, coverage_lookup.5/.6), `pulse.token_completeness` (token_completeness), `pulse.trades_marks_coverage` (terminal_marks.3), candle ledgers and `candle_day_trust` (candle_quote_backfill::coverage, candle_pool::covered, candle_day_high::complete). |
| Dex Paid | `pulse.token_card.dex_paid` and `pulse.dex_checked` (dex_checked_seed/lookup, search_mint_in.11). |
| Graduation / migration | `pulse.graduations` (graduations_lookup, dev_ratio.6/.7, token_card_backfill.3, cohort_backfill.14, ai_migrations.1, ai_token_summary.2, dev_tokens.4/.5, terminal_marks.4). |
| Per-day candle and trade watermark | `system.parts` max(max_block_number) per trades partition read by candle_backfill.4/.8a, candle_trust.4, ath_high_fold.1, kol frontier: the same text from five places and by every pool/quote chart coverage check (Part D). |
| Newest-only bounds | `pulse.mint_daily.high` (from trades) and `pulse.candles_1m_day_high` (from candles) are two independent per-(mint, day) high bounds (Part D). |
| Watermark row | `pulse.watermark FINAL` id=1 read by consistency_jobs.5 (every 60 s), gap_heal.1 (30 s), restart_gap.1 (60 s), resume_anchor.1 (boot) (Part E). |
| Same SQL under two shape ids | seed_high_sql, counters_sql (mint_daily_counters.6 vs card_base.1), holders batch SQL (tokens_batch_cold.D vs search_mint_in.14), clean_peak_sql (Part B). |
| `pulse.trades` read by mint on a slot-first table | coverage_lookup.2-.4, counters_rebuild, counters_split.2, ath_seed.2, reserves_lookup.1, search_mint_in.5/.12, ath_repair, counters_bound_shadow, tape_page, chart_from_trades, chart_trades_exist, terminal_pools.1/.5, top_traders.1/.2, terminal_marks (fallback), api_cost_basis_lookup.1a. Per `evidence/phase1/tables.tsv` the ORDER BY of `pulse.trades` is (slot, signature, event_index) with bloom indexes `idx_mint` and `idx_trader`, so a `mint =` predicate is a filter, not a key range (Parts B, F note this; code comments in `cost_basis_lookup.rs` header and `kol_leaderboard.rs` still describe a mint-first layout, migration 0092: undetermined which is true in production, the TSV wins). These are the heavy `pulse.trades` lines in the TSV: ath_seed 5,001 GB/day, tape_page 654 GB/day, coverage_lookup 421 GB/day, counters_split 376 GB/day, api_consistency_parity 258 GB/day, chart_trades_exist 228 GB/day, candle_backfill 174 GB/day. |

## 5.1 Per-slice overlap detail


### Part A: Interactive terminal and chart reads (S1)

### Overlaps


The same fact fetched from more than one table or statement:

| Fact | Where it is read in this slice |
|---|---|
| First trade / first candle of a mint | `terminal_first_candle` (mint_price_summary.min(first_ts)); `terminal_first_fill` (mint_first_fill + scalar subquery on mint_price_summary.min(first_ts)); `terminal_token_anchor` (candles_1m first priced bar, mint_daily first_time and first day); `tape_page.3` (mint_price_summary.max(last_ts)); `terminal_completeness` (coverage.have_from, birth_slot); `top_traders.2` floor (creates.min(slot, block_time), mint_daily earliest slot); `chart_1m` / `chart_1s` first bar (the ladder itself) |
| Last price / last close | `terminal_token_anchor` (candles_1m_last_close); `terminal_pools.5` (last fill from raw trades per pool); `chart_carry_close` (rung, newest priced bar); candle ladder close; `tape_page.*` (every fill's price); `mint_price_summary` (last_ts via tape_page.3) |
| Creator / dev | `dev_tokens.1-5` (pulse.creates); `terminal_marks.4` creates creator + `trades.creator` column in marks / tape (`is_dev` = `trader = creator`); `top_traders.2` floor (creates); `terminal_pools.6` creates probe; `tape_page` genesis row (`creates_lookup`) |
| Holder balances / counts | `holder_book_read.1` (pulse.holder_book snapshot, 2 h TTL); `holder_state_owners.1-3` (pulse.holder_state, live book); `holder_flows` (pulse.transfers sums); RAM ledger (not ClickHouse). Three durable sources for the same "top holders" question |
| Volume / counts / buys / sells | candle ladders (candles_1s / 1m / usd / q / pool, main-pool split volume); `chart_from_trades.*` raw fold; `terminal_pools.1` (24 h per pool lamports and txns from raw trades); `terminal_marks` counts per bucket (trades_marks); `top_traders.*` per-trader sums (raw trades) vs `top_traders_rollup` (trader_pnl_daily) vs `trader_book_seed` (same rollup + raw) |
| Per-trader PnL aggregate | `top_traders.1/.2` (raw `pulse.trades`), `top_traders_rollup.1` and `trader_book_seed.1` (rollup + raw), dormant `top_traders.3` (rollup). The raw bounded 7-day read, the raw lifetime read, the rollup read and the book seed answer the same question four ways |
| Pool list / pool membership | `terminal_pools.2` (full list), `.3` (one row), `.4` (count + kind + venue), `.6` (existence), and `terminal_pools.1` (subqueries on pulse.pools): five reads of `pulse.pools` keyed by mint |
| History coverage | `terminal_completeness` (pulse.coverage), `terminal_marks.3` (trades_marks_coverage), `candle_quote_backfill::coverage` and `candle_pool::covered` (candle_backfill, other slice), `candle_day_high::complete` |
| Token trade rows | `pulse.trades` read by tape, chart raw arms, marks (slim copy `pulse.trades_marks` holds a subset of the columns), pool activity, last fill, mint-existence probe, top-trader aggregates, trades_recent_slots |
| Wallet links / funders | `trader_funders` only (S1); other slices read wallet_links too |
| Token metadata (name, symbol, image) | `dev_tokens.3-5` read name and symbol from `pulse.creates` for the creator's tokens; no S1 statement reads `pulse.token_card` |


### Part B: Token cards, search, counters, ATH, boot seeds (S2)

### Overlaps


Same fact fetched from more than one table or query:
- Token metadata (name, symbol, image, uri): `pulse.token_card` (TOKEN_CARD_HYDRATE.2, TOKEN_CARD_LOOKUP.1, SEARCH_MINT_IN.3/.4/.8, TOKENS_BATCH_COLD.A), `pulse.creates` (SEARCH_MINT_IN.1/.2/.16, IDENTITY_LOOKUP.3), `wt.token_identity` (IDENTITY_LOOKUP.1/.2, SEARCH_MINT_IN.13). Three stores for identity, read on different paths.
- Creator/dev and birth time/slot: `pulse.creates` (CREATES_LOOKUP.1-.9), `pulse.creates_mint_genesis` (.4), `pulse.token_card` created_at/create_slot/creator (TOKEN_CARD_LOOKUP.2/.3, SEARCH_MINT_IN.8), `pulse.mint_daily` min(day)/min_slot (MINT_DAILY_COUNTERS.4/.5), `pulse.coverage.have_from/birth_slot` (COVERAGE_LOOKUP.5/.6), `pulse.graduations` (graduation time/slot).
- Latest price and last trade: `pulse.trades` 30-day aggregate (SEARCH_MINT_IN.5), `pulse.mint_price_summary.last_ts` (SEARCH_MINT_IN.6/.7, TOKENS_BATCH_COLD.B), `pulse.candles_1m_last_close` (SEARCH_MINT_IN.15), last bucket close in `candles_1m/1s` (TOKENS_BATCH_COLD.C), `pulse.mint_daily` last_day (SEARCH_MINT_IN.16), newest reserves in `pulse.trades` (RESERVES_LOOKUP.1).
- ATH: `pulse.mint_price_summary.ath_high` (ATH_SEED.1, ATH_CANDLE_FLOOR.1, TOKENS_BATCH_COLD.B, ATH_DAILY_HIGH_READ.2), `pulse.mint_daily.high` (SEARCH_MINT_IN.10, ATH_DAILY_HIGH_READ.1/.2), `pulse.candles_1m` highs (ATH_SEED.3, ATH_CANDLE_FLOOR.3), `pulse.trades` raw (ATH_SEED.2), `candles_usd_1m` (ATH_SEED.4), `candles_1m_day_high`. Five stores for one number; the card takes a max-merge.
- Volume, buys, sells, tx counts: `pulse.mint_daily` (counters), `pulse.trades` raw (COUNTERS_REBUILD, COUNTERS_SPLIT.2, SEARCH_MINT_IN.5 windows, WINDOW_BACKFILL), `trade_rollup_5m` (WINDOW_ROLLUP, unused). Lifetime counters from mint_daily via CARD_BASE, MINT_DAILY_COUNTERS.6, COUNTERS_SPLIT.1 in three code paths.
- First trade / coverage / history start: `pulse.mint_daily` min_slot (MINT_DAILY_COUNTERS.1-.5), `pulse.coverage` (COVERAGE_LOOKUP.5/.6), `pulse.trades` raw min/max (COVERAGE_LOOKUP.1-.4).
- Holder count / top10 / dev: `pulse.holder_snapshots` (SEARCH_MINT_IN.14, TOKENS_BATCH_COLD.D, HOLDER_META.2), `pulse.holder_book_meta.holders_est` and `pulse.holder_state` (HOLDER_BOOK_META_LOOKUP + owners reads).
- Supply: `pulse.token_card.supply_raw` (many), `wt.token_identity.supply_raw` (IDENTITY_LOOKUP.2), `pulse.holder_book_meta.supply_raw` (HOLDER_META.1, HOLDER_BOOK_META_LOOKUP).
- Dex Paid: `pulse.token_card.dex_paid` (hydrate, cold row) and `pulse.dex_checked` (DEX_CHECKED_SEED/LOOKUP, SEARCH_MINT_IN.11).
- Market cap: derived in RAM from price x supply; ATH market cap from ATH x supply.
- Same text under two shapes: `seed_high_sql` (ATH_DAILY_HIGH_READ.1 vs SEARCH_MINT_IN.10), `counters_sql` (MINT_DAILY_COUNTERS.6 vs CARD_BASE.1), `build_holders_batch_sql` text (TOKENS_BATCH_COLD.D vs SEARCH_MINT_IN.14), `clean_peak_sql` (ATH_SEED.3 vs ATH_CANDLE_FLOOR.2).
- `pulse.trades` mint-keyed reads on a slot-first table: COVERAGE_LOOKUP.2-.4, COUNTERS_REBUILD, COUNTERS_SPLIT.2, ATH_SEED.2, RESERVES_LOOKUP.1, SEARCH_MINT_IN.5/.12, ATH_REPAIR, COUNTERS_BOUND_SHADOW. Together these are the large `pulse.trades` GB/d lines in the tsv for this slice (ath_seed 5,001 GB/d, coverage_lookup 421 GB/d, counters_split 376 GB/d, reserves_lookup 79 GB/d).


### Part C: Reconcilers, analytics and one-off jobs (S3)

### Overlaps

Same fact fetched from more than one table or query:
* Creator / dev of a token: `pulse.creates.creator` (create_anchor_sql, genesis_sql, dev_ratio.6/.9, creator_repair.4), `pulse.token_card.creator` (creator_repair.2, card reads), `pulse.cohorts.creator` (cohort_backfill.1-4), `pulse.creates_mint_genesis` (cohort_scan_marks). creator_repair exists because the three disagree (sentinel `11111111111111111111111111111111`, empty, or platform wallet in the card).
* Token identity (name / symbol / uri / venue / launchpad): `pulse.creates` (token_card_backfill.3, creator_repair.5), `wt.token_identity` (decimals, supply, image uri, token_card_backfill.3), `pulse.token_card` (stonkfun_backfill.1, creator_repair), `pulse.holder_book_meta.supply_raw` (excluded on purpose, `token_card_backfill.rs:42-50`).
* Graduation / migration: `pulse.graduations` read as `min(slot)` / `min(block_time)` (cohort_backfill.14), as `SELECT mint` whole table (dev_ratio.7), `mint IN` (dev_ratio.6, token_card_backfill.3, cohort_rederive.graduations, non_birth), and joined to creates (dev_ratio.3).
* First trade / earliest slot: `min(slot)` from `pulse.trades` (cohort_birth.2/.3), `have_from` from `pulse.coverage` (cohort_backfill.14 `earliest_trade_slot_sql`), `min(min_slot)` from `pulse.mint_daily` (cohort_backfill.9), `pulse.token_card.create_slot` (cohort_scan_marks `create_birth_sql`).
* Last fill / last trade of a mint or pool: `max(max_slot)` from `pulse.mint_daily` and `max(slot)` from `pulse.trades_unpriced` (cohort_rederive `last_fill_slots`), `max(ver)` from `pulse.pools` (quote_price_pool), `argMax(pool, 5-tuple)` from `pulse.trades` (pool_topology.2).
* Holder balance / holder count: `pulse.holder_book` snapshot (holder_book.5), `pulse.holder_state` (holder_book.3, holder_state_reader reads), `pulse.holder_book_meta.holders_est` (holder_book.4 / meta lookup): three tables for the same holder facts, deliberately different rules (`holder_book.rs:14-23`).
* Pool liquidity / reserves / TVL: `pulse.pools.sol_reserve_lamports` (pool_topology.1, quote_price_pool.1) while `pulse.liquidity_events.pool_sol_after_lamports` (liquidity_events.1) carries the post-event quote reserve of the same pools; `liquidity_events_backfill` writes both (`liquidity_events_backfill.rs:261-274`).
* Trader PnL / pro status: `pulse.trader_pnl_daily` (pro_trader.1) vs recomputation from `pulse.trades` (pro_trader.2); router users from `pulse.trades` (pro_trader.5) vs `pulse.trader_pnl_daily.router_trades` (pro_trader.6) vs durable `pulse.axiom_users` (pro_trader.11): three sources of one set.
* Wallet funding: `pulse.wallet_links` read by warm-load (insider_graph.1), batched final-link lookup (insider_graph.2) and the point check (insider_graph.3); also the Top Traders "Funding" column in the terminal (other slice).
* Cohort membership (snipers / bundlers / insiders): `pulse.cohorts` stored arrays (cohort_backfill.1-4) vs re-derivation from `pulse.trades` / `trades_marks` / `trades_unpriced` (cohort_birth.1, cohort_backfill.7, cohort_rederive) vs durable `insiders` read (cohort_backfill.3).
* SOL/USD: `pulse.quote_price_log.sol_usd` per-minute median (sol_usd_history.1) vs the live oracle in RAM (`registry.sol_usd()`, used by pro_trader `:1009-1012` for its lamports threshold).
* Per-day counts / rollups: `pulse.mint_daily` read for era days (cohort_backfill.9), traded filter (transfers_backfill.2), recent activity (cohort_rederive `recently_traded_sql`), `last_fill_slots`; `pulse.trader_pnl_daily` read for pro status. Overlaps the other slices' counter reads.
* Dev launched/migrated counters: dev_ratio state (in RAM, seed from pulse.creates + pulse.graduations) vs the dead sweep (launched/migrated per creator) vs `pulse.creator_launch_history` lifetime (dead worker).
* Transfers coverage: cohort_backfill.12 (45-day scan), cohort_backfill.13 (incremental) and cohort_backfill.8 / transfers_backfill.3 (per-mint/ landed) read pulse.transfers for the same completeness question.


### Part D: Candle pipeline: backfill, repair, trust (S4)

### Overlaps


- Same fact (day watermark / trades insert watermark = `max(max_block_number)` per trades partition): candle_backfill.4 (per day), candle_backfill.8a (all partitions), candle_trust.4 (`trades_watermarks_sql`, `day_watermark_sql`), ath_high_fold.1 (`watermarks_sql`, adds `data_version`). Same `system.parts` text issued from five places and by every pool or quote chart coverage check.
- Per-(mint, day) trade counts: candle_trust.2a raw, candle_repair.2e/raw_counts_sql (snapshot), candle_parity.1 (per mint-minute), candle_pool 3a, candle_backfill 6. The same dedup rule (`FINAL`, `LIMIT 1 BY signature, event_index` vs `(k, slot) NOT IN later copies`) is spelled two ways: candle_repair `dedup_rows_sql` (677) and candle_trust `raw_day_counts_sql` (1550). candle_parity and candle_pool reuse the repair spelling.
- The same trades day is read by trust verify (FINAL, once plus fork-pair pass), parity (8 shards, each FINAL over 3 days), backfill (FINAL twice per day), repair (FINAL 3 days per batch), pool (FINAL 3 days x 16 shards on rebuild/count/verify, plus fingerprint).
- Candle bars per day: candle_trust.2b (sum trades per mint per rung), candle_parity.1 (sum trades per mint-minute), candle_repair.2e (sum by mint for batch mints), candle_backfill.6 (row count), candle_day_high fill (max high per mint-day), candle_last_close fill (argMax close per mint). Day highs: `pulse.candles_1m_day_high` (from candles, view), `pulse.mint_daily.high` (from trades, ath_high_fold, view `mint_daily_high_mv`): two independent per-(mint, day) ATH bounds, one from candles and one from trades.
- Newest close per mint: `pulse.candles_1m_last_close` (this slice) vs the wallet tracker `wt:candle_marks_last` 7-day candles_1m scan it replaces (candle_last_close.rs header). Also overlaps `pulse.mint_price_summary` (other slice, not read here).
- `trades_watermarks` result is re-read per pool chart coverage miss (no cache) and per 60 s quote/usd coverage refresh and per 60 s trust refresh and per 120 s pool reverify (only with replayed days).
- Deployed ord (`candles_1s_mv` DDL) is read by backfill walk, repair (cached once per process via OnceLock, candle_repair.rs:2526), pool, quote, each separately.
- Metadata pins: `pulse.ingest_pins` (live-from/created pins) read by candle_pool.1 and candle_quote.1 per cache miss.


### Part E: Consistency, backfill, folds, gap and ledger loops (S5)

### Overlaps

Same fact, several statements in this slice (see also other slices):
- Trade counts per (mint, day): rollup_repair.1/.3 (raw, per cell), rollup_repair.7 (raw, day batch), counters_reconcile.7/.8 (raw, whole day, all mints), global_fees_fold.3 (fees only), consistency_jobs.3 (raw hour per mint), zero_exact_verify.5 (min times only), trader_pnl_check.7 (per trader fingerprints). Rollup side: rollup_repair.4/.5/.10/.11, counters_reconcile.9, global_fees_fold.5, fold_confirm.1 (day totals), consistency_jobs.17. All read the SAME deduplicated pulse.trades day partition under the same copy rule (COPY_ORDER_SQL / COPY_KEY_SQL), i.e. one definition computed by four separate scans (rollup_repair per cell, counters_reconcile per day, global_fees_fold per day, consistency_jobs per hour).
- Per-day totals of pulse.trades: fold_confirm.2 (FINAL count, 1 day per tick), recount-style distinct counts in consistency_jobs.1/.15, slot_ledger.2, recount.2, restart_gap.2 density, gap_heal.2 coverage, gap_queue hole scan: all count rows or slots in slot windows of pulse.trades(_recent), with different bounds and cadence.
- Watermark: pulse.watermark FINAL id=1 is read by consistency_jobs.5 (every 60 s), gap_heal.1 (every 30 s), restart_gap.1 (every 60 s), resume_anchor.1 (boot); id=2 by resume_anchor.2 (boot). Three loops read the same row at 30 to 60 s cadence.
- Break ledger `pulse.ingest_breaks FINAL`: read by consistency_jobs.7 (census, 300 s), consistency_jobs.8 (T26), slot_ledger.6-9, gap_heal.3 (reload every 300 s), restart_gap.1/.2, consistency_jobs.18.
- Repair ledger `pulse.mint_daily_repair_pending`: read by rollup_repair.12, counters_reconcile.2, zero_exact_verify.1-4, trader_pnl_check.3/.5, trader_pnl_rebuild ledger_rows, global_fees_fold.6, truncation_refill.1, fold_proof_probe.4 (many sentinel `mint` keys in one table).
- Backfill ledger `pulse.mint_daily_backfill_ledger FINAL`: counters_reconcile.3, fold_confirm.1 (subquery), fold_confirm.5, mint_daily_backfill.3/.4.
- Baked MV cutover (system.tables DDL of mint_daily_mv): mint_daily_backfill.1 called by counters_reconcile every tick and by global_fees_fold; mint_daily_backfill.2 by rollup_repair once. DDL of trader_pnl_daily_mv: pnl_backfill.1, phantom_repair, trader_pnl_check.1.
- ATH per-day high: rollup_repair.8/.9 (cell rewrite), counters_reconcile.8 (reconcile high leg), settle.rs:1223 re-insert: same expression `ath_daily_high::high_agg_sql` / `key_high_sql` computed by three paths (S2 owns the text).
- Fee legs: effective fee expression (`global_fees::EFFECTIVE_FEE_SQL`) computed by rollup_repair.3/.6, counters_reconcile.8, global_fees_fold.3, quote_scale_repair gfee insert.
- Slot window landed counts: slot_ledger.2, recount.2 and gap_heal.2 are three different statements over `slot` ranges returning per-slot or per-window distinct counts of the same rows.
- Token metadata / image / latest price / holder count / market cap: none read in this slice.
- first trade / creator: none read here except `pulse.creates` in cashback_backfill (operator) and consistency/phantom reads of trader/mint columns.


### Part F: st-api, AI, wt ledger and other crates (S6)

### Overlaps


Token metadata (symbol, name, image):
- `pulse.creates` argMax(symbol,name) (API_IDENTITY_LOOKUP.1), `pulse.token_card` name, symbol, image_url (API_BOT_DEV_LAUNCHES.2; also st-indexer `token_card_lookup`), `wt.token_identity` symbol, name, image_uri, decimals, supply (WT_TOKEN_IDENTITY.1), plus Redis `tokens:meta:{mint}` / registry snapshot, DexScreener, chain RPC (`onchain_identity`). The strict card reads `wt.token_identity` first and `pulse.creates` for the rest of the same mints in the same request.
- st-indexer has its own `IDENTITY_LOOKUP` shape on pulse.creates; both serve the same table for the same fact (13.6k + 11.7k calls/day measured).
- AI token analysis reads pulse.creates for launch (AI_TOKEN_SUMMARY.1) and again for identity (API_IDENTITY_LOOKUP.1) for the same mint in one request.

Creator/dev of a token:
- pulse.creates `creator` (AI_TOKEN_SUMMARY.1 argMin, API_CREATED_MINTS.1 birth rule argMin with ingest_time tie-break, API_BOT_DEV_LAUNCHES.1 no birth rule), pulse.token_card.creator (API_BOT_DEV_LAUNCHES.2, used to re-verify the candidate's creator), pulse.cohorts.creator (AI_TOKEN_TRADERS.3), Redis `wallet:created:{dev}`, wallet-tracker `wallet_tx.created_mints`. Three different creator definitions run side by side.

Latest price / last trade:
- pulse.candles_1m_last_close (API_LAST_TRADE_PRICE.1; same table and same SQL shape as st-wallet-tracker's CANDLE_MARKS_LATEST, ch_queries.rs:792), pulse.trades argMax last trade (AI_TOKEN_TRADERS.2 mark; API_COST_BASIS_LOOKUP.2 price at first transfer), indexer registry/DexScreener/Jupiter live layers (not CH).

Buys, sells, counts, volume, first trade:
- AI_TOKEN_SUMMARY.3 counts raw pulse.trades (no dedup) over 30 d; AI_TOKEN_TRADERS.1/.2 dedup with `LIMIT 1 BY signature, event_index`; AI_PULSE_WINDOW.1 counts raw rows; the indexer's mint_daily counters hold the same facts. `first_ms`/`last_ms` per mint (AI_TOKEN_SUMMARY.3) vs `min(block_time)` of creates (AI_TOKEN_SUMMARY.1) vs `pulse.token_card.created_at` (API_BOT_DEV_LAUNCHES.2).
- Realized-PnL "weighted average cost" formula is written three times: AI_TOKEN_TRADERS.1 ORDER BY, API_KOL_DAY_CHUNK (window_rows in process), API_COST_BASIS_LOOKUP (average buy price); st-indexer `top_traders`/`trader_pnl_daily` cover the same question for another surface.
- Wallet buys per mint: pulse.trades by trader (API_COST_BASIS_LOOKUP.1a, KOL day chunk) vs `wt.fills` (WT_FILLS_READ) vs st-wallet-tracker `wallet_tracker` tables.
- Transfers in: pulse.transfers (API_COST_BASIS_LOOKUP.1b) vs wt.fills value_kind='none' (WT_TRANSFERS_READ).
- Graduations: pulse.graduations (AI_MIGRATIONS.1, AI_TOKEN_SUMMARY.2) and the migration count over pulse.graduations (AI_PULSE_WINDOW.2).
- Launch counts: pulse.creates uniqExact (AI_PULSE_WINDOW.2) vs Redis/indexer registry.


# 6. Joins and repeated lookups

Summary. There are only a few SQL `JOIN` keywords in the whole read workload. The statement list:

- `ATH_SEED.3` (Part B): `pulse.candles_1m` LEFT JOIN `pulse.token_card` LEFT JOIN `pulse.mint_price_summary`, with window functions (heaviest SQL JOIN).
- `token_card_backfill.3` (Part C): two LEFT JOINs (`pulse.creates` x `wt.token_identity`, x `pulse.graduations`), each with `mint IN (subquery)`.
- `dev_ratio.3` (dead code at this commit): INNER JOIN `pulse.graduations` x `pulse.creates`.
- `cohort_rederive` (Part C): INNER JOIN of `pulse.trades` / `trades_marks` / `trades_unpriced` against an inline `arrayJoin(arrayZip(...))`.
- `pro_trader.8`: LEFT JOIN `system.parts` x `pulse.mint_daily_repair_pending`.
- st-wallet-tracker: `CROSS JOIN` of two `system.tables` subqueries (`ch_queries.rs:757, 811`).
- Everything else is join-like: `IN (SELECT ...)`, `UNION ALL` of the same table with two mint sets (terminal_pools.1, top_traders_rollup.1, trader_book_seed.1, api_cost_basis_lookup trades + transfers), scalar subqueries, `ARRAY JOIN` (terminal_holder_flows.1, terminal_marks).

Application-side joins (a result feeds another statement's IN list, bind or range) dominate. The patterns, each detailed below with file:line:
1. Top traders and holders: ranked wallets feed `wallet IN` of trader_funders.1 and terminal_holder_flows.1; flows feed the fan-out read (`holder_flows.rs:968-989`).
2. Chart: day bounds feed ts ranges; coverage decides the table; quote mint feeds quote candles; empty MV result plus existence probe decides the raw fold.
3. Pool selection decides the scope of tape, chart and marks reads.
4. st-api: Postgres positions or Redis created lists feed `mint IN` of identity, last-price and cost-basis reads; token_card rows feed a trades `slot IN` + `mint IN` read (`dev_launches.rs:598-680`); KOL registry feeds `trader IN` of the day chunks.
5. Backfill and repair loops: worklist reads feed IN lists (transfers_backfill.1 -> .2 -> .3, creator_repair.5 -> .6, pool_topology.2 -> .3 -> .4, cohort candidates -> trades/graduations reads).

Read-before-write: a read decides what a write does in persist_probe.1-10 (dedup, existence, version floor), `token_card_lookup.1` sticky merge before each batch of up to 128 mints (`persistence/clickhouse.rs:18298`, `token_card_sticky.rs:152`), holder_meta.1, token_completeness, coverage_lookup.5, live_frontier, trades_recent_seed, insider_graph.3, cohort_backfill.4, cohort_rederive stored rows, stonkfun_backfill.1, token_card_backfill.5, creator_repair.2-5, holder_book.3, wt_lane (`max(rev)` of `wt.shed`), cold_export, ops_burn_ledger, quote_scale_repair, transfers_backfill.3, wt_coverage.1 -> wt fills insert, wt_token_identity.1 -> .2, api_consistency_parity.1 -> `ingest_breaks` insert (`consistency_parity.rs:572`), and the Part E fold, repair and verify loops. Per-slice lists follow.

## 6.1 Per-slice detail


### Part A: Interactive terminal and chart reads (S1)

### Joins (SQL) / application-side joins / read-before-write


#### (a) SQL joins and join-like constructs
No statement in this slice uses a SQL `JOIN` keyword. Join-like constructs, all in S1 statements:
- `UNION ALL` of two reads of the same table with different mint sets: `terminal_pools.1` (own mint + the quote mints of its pools; pools.rs:2405-2415), `top_traders_rollup.1` / `trader_book_seed.1` (rollup table UNION ALL raw trades; trader_rollup.rs:250-270), `pool_init_create_sql` (creates UNION ALL creates_provisional, trades.rs:1190, adjacent shape).
- `IN (SELECT ...)` subqueries: `terminal_pools.1` (quote mints from `pulse.pools` x2), `dev_tokens.4/.5` (creator -> mints, graduations by mint), `chart_carry_close` (`ts IN (SELECT ts ...)`), `holder_book_read.1` (`snap_ts = (SELECT max(snap_ts) ...)`), `terminal_marks.3` (scalar subquery on `mint_daily_repair_pending`), `terminal_first_fill` (scalar subquery on `mint_price_summary`), `terminal_token_anchor` (four scalar subqueries).
- `ARRAY JOIN`: `terminal_holder_flows.1` (turns each transfer into an inbound and an outbound leg; holder_flows.rs:257); `arrayJoin(kinds)`: `terminal_marks.1/.2` (marks.rs:1190).

#### (b) Application-side joins (one query's result feeds another query's binds / IN list / ranges)
1. Top Traders: the ranked page of wallets from `top_traders` (or the book) is the `wallet IN (...)` list of `trader_funders.1` and of `terminal_holder_flows.1` (http_server.rs:9371-9376; `fetch_funders`, `fetch_holder_flows`).
2. Holder flows: read 1's folded rows decide the sender list and slot ranges of `terminal_holder_fanout.1` (holder_flows.rs:968-989).
3. Holders tab: the page's wallets (RAM ledger or durable book) are the IN list of `terminal_holder_flows.1`; the durable book is read as meta -> epoch groups -> top owners, each step's answer (trust verdict, epoch) gating and parameterising the next (holder_state_reader.rs:1222-1263).
4. Chart: `chart_day_bounds` days become `ts` range clauses appended to `chart_1m.1`; `candle_quote_backfill::coverage` and `candle_pool::covered` choose the table; the quote mint from `chart_from_trades.4` is bound into `chart_1s.3/1m.3` or `chart_from_trades.3`; the empty MV answer plus `chart_trades_exist` decides whether `chart_from_trades.1` runs; `chart_carry_close` supplies the price that fills unpriced bars.
5. Pool selection: `terminal_pools.4` (membership) decides the scope (AMM address vs curve venue clause vs no pool filter) of the following `tape_page.1`, `chart_from_trades.2`, `chart_1s.4/1m.4`.
6. Marks: cohort wallet lists (snipers, bundlers, KOL, pro) and the creator come from RAM or `terminal_marks.4` (creates creator) and are INLINED into the `terminal_marks.1` SQL text; `terminal_marks.3` decides `pulse.trades_marks` vs `pulse.trades`.
7. Dev tokens: creator from RAM (`panel_answer`) or `dev_tokens.1` is bound into `dev_tokens.2-5`.
8. Tape: `terminal_pools.4` / stage-1 result decides stage 2; `tape_page.3` (`mint_price_summary.last_ts`) decides the anchored window of `tape_page.1`.
9. Pools header: `terminal_pools.2` rows -> pool addresses used to look up `terminal_pools.1` activity (in Rust, `lamports_for_rows`); `terminal_pools.6` ladder stops at the first hit.
10. Top Traders full refresh: `creates_floor` (creates_lookup) and `mint_daily` earliest floor feed `top_traders.2`'s `slot >= .. AND block_time >= ..` predicate (traders.rs:1405-1528).

#### (c) Read-before-write
No S1 statement decides a ClickHouse INSERT / ALTER / DELETE directly. Indirect effects:
- Reads mark the mint "viewed" (`interest::global().mark`, e.g. http_server.rs:1673, 4615, 6494, 8793, 9251) which makes the background trade backfill and holder walk work on that mint; `terminal_completeness` returning `partial` / `absent` is the trigger described in completeness.rs:12-15.
- `trades_recent_slots.1` rows are applied to the in-process registry (`replay_gap_trade`); the registry later writes `pulse.token_card` and counters (other slices).
- `terminal_resync.1` rows trigger a WS force-refresh publish (an outbound message, not a write to ClickHouse).
- `terminal_holder_flows` / `top_traders` results are cached in process (20 s) and, for the top-trader aggregate, a lifetime full-refresh result is also handed to the warm room as the per-wallet fill baseline (`route_tx_count_baseline`, http_server.rs:9519-9538).
- Fire-and-forget request: `funder_on_demand::request` (traders panel, http_server.rs:9408) asks a background resolver to look up wallets whose `trader_funders` row is missing (a read that may lead to a later insert into `pulse.wallet_links`, other slice).


### Part B: Token cards, search, counters, ATH, boot seeds (S2)

### Joins (SQL) / application-side joins / read-before-write


#### SQL joins
1. ATH_SEED.3 / ATH_CANDLE_FLOOR.2 (`ath_clean_peak.rs:264-273`, `ath_clean_pruned.rs:847-855`): `candles_1m b LEFT JOIN (token_card ... GROUP BY mint) s ON s.mint = b.mint LEFT JOIN (mint_price_summary ... GROUP BY mint) f ON f.mint = b.mint`, plus window functions (`max/median ... OVER (PARTITION BY mint ORDER BY ts ROWS ...)`). The pruned form adds `candles_1m_day_high` day bounds.
2. ATH_SEED.4 (`trade_backfill.rs:4255`): `candles_usd_1m u INNER JOIN candles_1m s ON s.ts = u.ts` (inside an aggregate subquery).
3. MINT_PRICE_SUMMARY.2 verify (`mint_price_summary_backfill.rs:145`): `candles_1s group-by LEFT JOIN mint_price_summary group-by USING (mint)`.
4. Subquery membership joins: POOL_INVENTORY_SEED.1/.2 (`pools` with `mint [NOT] IN (SELECT mint FROM pulse.creates ...)`), GATE_SCREEN.2 (`partition_id NOT IN (SELECT day FROM pulse.mint_daily_backfill_ledger FINAL)`), GATE_SCREEN.3 (`day NOT IN (SELECT day FROM <pending table> ...)`), KNOWN_MINTS_SEED (`UNION ALL` of three tables), CREATES_LOOKUP.9 (`UNION ALL` creates + creates_provisional), TOKENS_BATCH_COLD.C (`UNION ALL` of per-day branches), ATH_DAILY_HIGH_READ.2 and ATH_CANDLE_FLOOR.3 (`UNION ALL` of mint_daily or candles_1m with mint_price_summary), SEARCH_MINT_IN.12 (`WITH (SELECT min(first_ts) FROM mint_price_summary ...) AS born`).

#### Application-side joins (one query's result feeding another)
- SEARCH_MINT_IN: identity rows (.3/.4, or .1/.2) give the mint list for `fetch_search_metrics` (.5, .6 and MINT_DAILY_COUNTERS.7), whose results feed `read_last_closes` (.15) for mints with no price, `fill_missing_identity` (.13) and `fill_holder_metrics` (.14) (`search_ch.rs:1935-1977`).
- `fetch_search_metrics`: window screen (mint_daily) + last_activity (mint_price_summary) decide per mint which trades statement variant runs (days, floor slot); the targeted result is verified against the screen's `max_slot` and may rerun as a raw read (`search_ch.rs:1783-1830`).
- TOKENS_BATCH_COLD: B's `last_ts` per mint builds C's `(mint, bucket)` tuples (`plan_last_close` 956); A, B, D, E results merged per mint in `build_cold_facts`.
- Cold card: `pulse.token_card` row (graduated, launchpad) selects the pools handling (`cold_main_pool` 3509), the supply width (`DurableSupply`), pump.fun Mayhem check, and whether the `dex_checked` fallback runs (`search_ch.rs:3794-3891`).
- IDENTITY_LOOKUP: `wt.token_identity` misses (.1) feed `pulse.creates` read (.3) (`registry_metadata.rs:905-911`).
- ATH_SEED: summary peak (.1) + lifecycle floor (`resolve_floor`: anchored card, else mint_daily floor MINT_DAILY_COUNTERS.5, else creates floor CREATES_LOOKUP.5) bound .2; .2's peak decides whether the clean check (.3) runs; .3's peak decides whether USD history (.4) runs.
- COVERAGE_LOOKUP: mint_daily coverage (MINT_DAILY_COUNTERS.1) -> zero_exact decision -> raw floored read; `resolve_bound_for` floor feeds the raw statements' predicate.
- RESERVES_LOOKUP.2: (mint, slot) list built from RAM cards whose DBC reserves disagree with price.
- ATH_CANDLE_FLOOR.3/.2: `pick_ath_batch` over RAM `ath_wanted`.
- Exact counters: boot bulk (CARD_BASE_BULK) result sets BASE for all restored cards; mints with no row go to `BulkAbsent` decisions; parked mints go to CARD_BASE_PROBE.
- ATH_REPAIR: chain sweep (RPC) output feeds the `IN` list.
- DEX_CHECKED_LOOKUP: scheduled RAM cards that show Unknown form the `IN` list (`durable_lookup_mints`).

#### Read-before-write (a SELECT decides an INSERT / ALTER / DELETE)
- TOKEN_CARD_LOOKUP.1 -> INSERT into `pulse.token_card` (sticky merge, `keep_sticky`).
- HOLDER_META.1 -> INSERT of `holder_book_meta` rows (do not overwrite a resolved supply with a fallback).
- TOKEN_COMPLETENESS read -> INSERT of changed facet rows only.
- COVERAGE_LOOKUP.5 -> INSERT of `pulse.coverage` row (monotonic reached_birth/birth slot).
- LIVE_FRONTIER.1 -> INSERT into `pulse.watermark` (monotonic floor seed).
- TRADES_RECENT_SEED.1/.2 -> per-day INSERT SELECT, OPTIMIZE.
- MINT_PRICE_SUMMARY.2: partition list and verify decide the day inserts (`mint_price_summary_backfill.rs:256-400`).
- GATE_SCREEN reads decide whether reads are served from `mint_daily` or `pulse.trades` (not a write, but gates every counter/coverage/search-metrics path and the backfill ledgers), and `mint_daily_confirmed` hydration/persist.
- COUNTERS_REBUILD / CARD_BASE results are written to registry RAM only (no ClickHouse write).


### Part C: Reconcilers, analytics and one-off jobs (S3)

### Joins (SQL) / application-side joins / read-before-write

#### (a) SQL JOINs and join-like constructs
* pro_trader.8: LEFT JOIN (USING day) system.parts x pulse.mint_daily_repair_pending subquery (`pro_trader_reconciler.rs:1386-1398`).
* pro_trader.3: `partition_id NOT IN (SELECT day FROM pulse.trader_pnl_backfill_ledger FINAL)` and `NOT IN (SELECT toYYYYMMDD(day) FROM pulse.trader_pnl_daily ...)` (`:612-620`).
* pro_trader.9: scalar subquery over pulse.mint_daily_repair_pending inside a pulse.candle_repair_owner select (`:1561-1568`).
* dev_ratio.1 (dead path): `mint IN (SELECT mint FROM pulse.creates ...)`, `ARRAY JOIN creators AS c`, `UNION DISTINCT`, `mint IN (SELECT mint FROM pulse.graduations)`, `(mint, creator) NOT IN (SELECT ...)` (`dev_ratio_reconciler.rs:348-360`).
* dev_ratio.3 (dead path): INNER JOIN pulse.graduations g x pulse.creates c ON g.mint = c.mint (`:943`).
* dev_ratio.4 (dead path): nested `mint IN (SELECT mint FROM pulse.graduations WHERE mint IN (SELECT mint FROM pulse.creates WHERE creator IN (...)))` (`:552-553`).
* dev_ratio.6: `mint IN (SELECT mint FROM pulse.graduations) AS graduated` (`dev_ratio_state.rs:627`).
* quote_price_pool.1: scalar `(SELECT max(ver) FROM pulse.pools)` against the same table (`quote_price_pool.rs:521`).
* holder_book.5: `snap_ts = (SELECT max(snap_ts) FROM pulse.holder_book WHERE mint = ?)` (`holder_book.rs:1425`).
* cohort_backfill.10: ARRAY JOIN `[from_owner, to_owner]` on pulse.transfers (`cohort_backfill.rs:964`).
* cohort_backfill.12: window function lagInFrame over distinct slot buckets plus two scalar subqueries on pulse.transfers (`:1103-1112`).
* cohort_rederive: INNER JOIN of pulse.trades(_marks)/trades_unpriced against an inline `arrayJoin(arrayZip(CS_MINTS, CS_SLOTS))` (`cohort_rederive.rs:956-962`); `mint IN (SELECT mint FROM pulse.cohorts WHERE create_slot ...)` (`:1316`).
* token_card_backfill.3: two LEFT JOINs (pulse.creates x wt.token_identity, x pulse.graduations) each with `mint IN (subquery)` (`token_card_backfill.rs:725-745`, `:796-807`); token_card_backfill.4: `mint NOT IN (SELECT mint FROM pulse.token_card ...)` (`:2273`).
* stonkfun_backfill.1: UNION DISTINCT of pulse.creates and pulse.token_card (`stonkfun_backfill.rs:552-554`).
* creator_repair.4/5: `mint IN (SELECT ... FROM pulse.token_card ... LIMIT 1 BY chain, mint)` against pulse.creates (`creator_repair.rs:737-747`, `:849-855`, `:1000-1004`).
#### (b) application-side joins (one result feeds another query's IN list or bind)
* cohort_backfill.9 -> .8 (era trade days bound the transfers read, `cohort_backfill.rs:3865-3869`).
* cohort_backfill: in-RAM cohort candidates -> .10 / .11 IN lists (`:1444-1479`).
* insider_graph: registry cohort (creators, snipers, top holders) -> insider_graph.2 IN list (`insider_graph.rs:1680-1736`).
* pool_topology.2 -> .3 -> .4: unseeded mints from each read feed the next read's IN list (`pool_topology.rs:1362`, `:1451`); registry `quote_asset_card_mints()` feeds .2.
* quote_price_pool: registry `QuotePriceBook.take_work` -> `mint IN (...)` (`quote_price_pool.rs:1023`); result -> RPC `getMultipleAccounts`.
* stonkfun_backfill: RPC `getProgramAccounts` pool list -> durable_known IN list (1,000 per chunk) -> filters the pools -> creates written -> creates_present read-back.
* transfers_backfill.1 -> .2 (worklist mints -> `mint IN ?` traded filter) -> .3 (landed check).
* creator_repair.5 -> .6 (platform creates -> slot/signature/mint IN lists on pulse.trades, `creator_repair.rs:1057-1090`).
* pro_trader.8 (days proven) -> .6 / .7 (`toYYYYMMDD(day) IN (days)` and `NOT IN (days)`, `pro_trader_reconciler.rs:1319-1351`).
* dev_ratio (dead path): registry visible creators -> `creator IN (...)`; hourly non-birth list -> `(mint, creator) NOT IN (...)` (`:433-454`).
* cohort_rederive: `candidates` (cohorts) -> `graduations` / `last_fill_slots` / `recently_traded` IN lists, then chunked trades reads.
#### (c) read-before-write (a SELECT decides an INSERT/ALTER/DELETE)
* persist_probe.1-10: dedup / existence / version-floor reads decide trades/transfers inserts and the counters.
* insider_graph.3: known-link point read decides whether a `pulse.wallet_links` row is written (`insider_graph.rs:1157`).
* cohort_backfill.4 (`touched_cohort_sql`) and cohort_rederive `stored_rows_sql` (`:1917`): stored `pulse.cohorts` row read, then re-written (versioned via `HolderLedger::reserve_external_write`).
* stonkfun_backfill.1: durable-known decides which `pulse.creates` rows are written.
* token_card_backfill.5 (`das_tail_sql`) and .1 (ledger read) decide the card rows and units written.
* creator_repair.2-5: repair candidates read, card rewritten.
* holder_book.3 (walk owner count) decides the `holder_book_meta` row; holder_book.1 persisted epoch seeds the walk epoch.
* wt_lane: `SELECT max(rev) FROM wt.shed` raises the version floor before writes.
* cold_export: local count vs S3 count decides the `pulse.exports` row.
* ops_burn_ledger: `rollup_insert_sql` embeds `(SELECT count() FROM ops.query_burn_hourly WHERE hour = ...) = 0` in the INSERT ... SELECT.
* quote_scale_repair: per-table sums decide which derived tables are rebuilt; lane claim read decides the claim write.
* transfers_backfill.3 (landed check) decides cursor advance; .4/.5 resume rows.
* pro_trader.5-7/.11: the window and durable reads are merged and wallets missing from `pulse.axiom_users` are written back (module doc `:44-47`).
* dev_ratio.9: point read decides the create/graduation moves of the in-RAM map (not a table write).
* sol_usd_history: read feeds repair-lane conversions of fills that are then written (indirect).


### Part D: Candle pipeline: backfill, repair, trust (S4)

### Joins (SQL) / application-side joins / read-before-write


SQL JOINs and anti-joins:
1. candle_pool validation: FULL OUTER JOIN of expected fold vs stored pool candles on (mint, pool, ts) (candle_pool.rs:~1085-1092).
2. candle_quote_backfill `usd_day_source_sql` LEFT JOIN trades (day) with `pulse.sol_usd_minute` on `bt_minute = m_minute` (candle_quote_backfill.rs:380-392); same join in candle_repair `usd_source_sql` (1027-1042) over the snapshot.
3. candle_repair `usd_bars_missing_price_sql` LEFT JOIN of the USD fold against `pulse.candles_usd_1m` on (mint, ts) (1420-1446).
4. candle_repair `unconsumed_keys_sql` LEFT JOIN of `pulse.trade_key_breaks` aggregate with `pulse.candle_repair_queue` aggregate (4512-4523).
5. candle_fold `identity_sql_for` CROSS JOIN of two system.tables subselects (candle_fold.rs:~125).
6. candle_trust `raw_day_counts_sql` `(k, slot) NOT IN (subquery)` anti-join over trades FINAL (1550-1597). Also `(mint, hour, pool) IN (losers)` inside every history-source rebuild (terminal/mod.rs:1245).

Application-side joins (one result feeds another statement or a decision):
- candle_trust verify: raw per-mint counts (trades) vs folded per-mint counts (candles) compared in Rust; extra mints go to `enqueue_candle_repairs_or_hold` (candle_trust.rs:2060-2100; candle_repair.rs enqueue).
- candle_trust refresher: verdicts + ledger + watermarks merged into a snapshot (1394-1410).
- candle_pool.covered and candle_quote_backfill.coverage: ledger done-days joined in Rust with trades watermarks (`source_watermark`/`trusted_done_days`).
- candle_backfill walk: partitions+watermarks, rung days, ledger -> `plan_days` -> per-day statements.
- candle_repair: queue rows (load_due) -> batch mints -> inlined `mint IN (...)` into every statement of the batch; break ledger candidates + `queued_versions_sql` -> `plan_break_keys` -> queue insert.
- candle_quote_backfill: Postgres `sol_usd_minute` minutes -> `INSERT INTO pulse.sol_usd_minute VALUES` and the `has([minutes], bt_minute)` list inlined into `day_counts_sql`.
- ath_high_fold: slot-bucket or mint-count read -> chunk list -> one range read per chunk -> in-memory accumulator -> insert batches -> sampled post-check reads.

Read-before-write (a SELECT decides an INSERT/ALTER/DELETE):
- candle_backfill: watermark before/after, `rung_rows` (Gap guard and post-insert count), `ledger_version_sql` (sets next version), `trade_writes_in_flight_sql` settle loop, plan (drops partition first unless Gap).
- candle_repair: owner read, in-flight probe, backfill ledger state, source fence before/after, staged vs raw counts check before delete/publish, pending publish ledger, verdict read before withdraw/restore, folded counts after publish.
- candle_trust: ledger re-read, day watermark re-read and verdict re-read before the verdict INSERT; tied-verdict count before restore.
- candle_pool / quote: ledger state, fingerprint, in-flight and watermark probes before drop/insert; ledger done only after the validation join returns 0.
- candle_last_close: table-exists probe then DELETE + INSERT refold.
- ath_high_fold: records state, mutation probe, post-check reads before `record_fold`.
- candle_day_high / last_close fill: identity, records, `quiet_sql` (no older query running), engine and partitions reads before the fill INSERTs.


### Part E: Consistency, backfill, folds, gap and ledger loops (S5)

### Joins (SQL) / application-side joins / read-before-write


#### SQL JOINs
- consistency_jobs.17 (history_integrity.rs:427-470): `pulse.mint_daily` per-day sums LEFT JOIN `pulse.trader_pnl_daily` OR `pulse.candles_1m` per-day sums, ON s.d = m.d.
- fold_confirm.1 (mint_daily.rs:1044-1070): system.parts day sums LEFT JOIN pulse.mint_daily day sums USING (d); IN subquery on `pulse.mint_daily_backfill_ledger FINAL`.
- slot_ledger.10 (slot_ledger.rs:2799-2830): `pulse.slot_shortfall` aggregate LEFT JOIN `pulse.slot_shortfall_judged` aggregate ON slot.
- trader_pnl_check.10 and settle.rs:842-912 (`pnl_trader_diff_sql_on`): FULL OUTER JOIN of the deployed-view recomputation over pulse.trades and stored `pulse.trader_pnl_daily` rows USING trader.
- SQL subqueries (IN / scalar): consistency_jobs.10, .11 (signature IN, (signature, event_index) NOT IN subqueries on the same trades table), truncation_refill.3 (signature IN subquery with GROUP BY HAVING), global_fees.rs:1519 `cutover_day_sql` (scalar subquery on pulse.ingest_pins), settle.rs:501 `pnl_owner_is_sql` (scalar subquery on pulse.candle_repair_owner embedded in DELETE/INSERT WHERE as a fence), consistency_jobs.13 (subquery on system.storage_policies).

#### Application-side joins (one query's result feeds another's binds or IN list)
- J8 canary: registry (RAM) -> mints inlined in consistency_jobs.6.
- J4: consistency_jobs.2 (busiest hour per mint) -> consistency_jobs.3 and .4 (hour bounds).
- T7 phantom audit: Solana RPC `getBlocks` skipped slots -> consistency_jobs.9, then 45 min later .10/.11/.12; phantom_repair `phantom_keys_sql` -> `twins_sql` (slots of confirmed phantoms) -> delete lists -> trader cell rebuild.
- J9: consistency_jobs.14 (first slot of day) -> .15 windows; `trader_pnl_backfill::fetch_baked_cutover` -> .17 `since`.
- rollup_repair: `ledger` pending set (rollup_repair.12) -> per-cell verify (.4/.1/.5/.3) -> canonical (.6) -> insert -> readback (.10); day batches (.7, .11) are `mint IN (n)` binds from the ledger's cell list (rollup_repair.rs:3955-3963).
- counters_reconcile: slot buckets (.5) -> chunk plans -> .7/.8 (lo/hi); per-mint maps merged and compared against .9 in Rust (full outer join, `compare_day*`, counters_reconcile.rs:1235-1295); mismatching cells -> rollup_repair ledger.
- global_fees_fold: .2 buckets -> .3/.4 chunks; Rust compare of raw map and cell rows (.5) -> delta INSERTs.
- fold_confirm: fold_candidates (.1) -> days list inlined in dedup_rows_sql (.2).
- slot_ledger: expected (.1) and landed (.2) joined in Rust by slot (`fold_audit`); open breaks (.8) + landed + heal ranges -> routed gap-queue ranges.
- zero_exact_verify.5: mint sample from RAM (served-zero sampler) -> `mint IN (?...)`.
- shed_redrive: .1 open range -> .2 mints (keyset pages) -> backfill enqueue -> .5 recount `mint IN (...)`.
- recount: .4 coverage claims (mint, have_from, have_to) -> RPC walk -> .5 with mint bound.
- redrive: .1 pending windows -> RPC per signature -> .5 already-written keys with signature list.
- truncation_refill: candidates (.3) -> RPC getTransaction -> alignment -> re-read (.3 again).
- trader_pnl_check: fp INSERTs (.7, .8) -> mismatch (.9) -> per-mint diff (.10) -> fenced rewrite.

#### Read-before-write (a SELECT that decides an INSERT / ALTER / DELETE)
- rollup_repair: .12 load_pending -> hydration; .1-.5 verification -> DELETE cell (REPAIR_MUTATION rollup_repair.rs:3365) -> .6 canonical -> INSERT cell (REPAIR_INSERT_SELECT rollup_repair.rs:3411) -> .10 read-back.
- counters_reconcile: .7-.9 comparison -> INSERT into `pulse.mint_daily_repair_pending` (evidence) and baseline/day records (counters_reconcile.rs:2728-2765).
- global_fees_fold: .3-.5 -> INSERT fee-only / dust-only delta rows into pulse.mint_daily.
- phantom_repair (consistency_jobs.18): keys/twins/dropped canonicals -> DELETEs on pulse.trades, pulse.trades_recent, pulse.trades_marks, and DELETE+INSERT on pulse.trader_pnl_daily.
- slot_ledger: .1/.2 -> INSERT pulse.ingest_breaks; .8/.9 -> rewritten break rows and gap-queue open rows.
- fold_confirm.5 -> INSERT `pulse.mint_daily_backfill_ledger`; fold_confirm.2 -> INSERT `pulse.mint_daily_confirmed`.
- mint_daily_backfill.4 / pnl_backfill.4 -> ALTER DELETE of a day then INSERT SELECT from trades FINAL (flag-gated).
- trader_pnl_check/rebuild: fingerprint compare -> fenced DELETE/INSERT on `pulse.trader_pnl_daily`.
- redrive.4/.5 -> ALTER UPDATE claims and the writer re-emit; shed_redrive.5 -> ledger release decision; restart_gap claim check -> INSERT ingest_breaks; confirmed_gate_audit.1/.2 -> gate_audited rows and re-ingest; zero_exact_verify.1 -> trip latch; truncation_refill.3 -> trade inserts.
- cashback_backfill apply (REPAIR_BIN): `candidates_sql` then `INSERT ... SELECT ... FROM pulse.creates FINAL`.


### Part F: st-api, AI, wt ledger and other crates (S6)

### Joins (SQL) / application-side joins / read-before-write


(a) SQL joins in this slice:
- None use `JOIN`.
- API_CREATED_MINTS.1: self IN-subquery on pulse.creates (creator -> mint set -> aggregate over all create rows of those mints).
- API_COST_BASIS_LOOKUP.1: UNION ALL of pulse.trades and pulse.transfers.
- KOL, token traders, migrations: window functions and subqueries only (`count() OVER ()` in AI_MIGRATIONS.1 and AI_TOKEN_TRADERS.1; scalar subqueries in AI_PULSE_WINDOW.2).
- st-wallet-tracker (other crate): `CROSS JOIN` of two system.tables subqueries in CANDLE_DAY_HIGH_COMPLETE and CANDLE_LAST_CLOSE_COMPLETE (ch_queries.rs:757, 811).

(b) Application-side joins (one result feeding another query's IN list/bind, or another store):
- Dev launches: Redis `wallet:created:{dev}` (or API_BOT_DEV_LAUNCHES.1 candidates) -> mints -> API_BOT_DEV_LAUNCHES.2 `mint IN` -> `(mint, create_slot, created_at)` -> API_BOT_DEV_LAUNCHES.3 `slot IN` + `mint IN` + time window (dev_launches.rs:598-680) -> Postgres `list_activity_for_mints` (bot_dev_launches.rs).
- Cost basis: API_COST_BASIS_LOOKUP.1b first-transfer ms per mint -> API_COST_BASIS_LOOKUP.2 per-mint time clauses (cost_basis_lookup.rs read_acquisitions).
- KOL leaderboard: Postgres `kol_wallets` registry -> `trader IN (...)` of API_KOL_DAY_CHUNK/INCREMENT; per-day results summed in process and joined to registry identity (name, twitter, telegram) by wallet.
- J5 parity: Postgres `trades` (signature, mint) -> API_CONSISTENCY_PARITY.1 IN lists -> set difference in process -> INSERT.
- Migrations/token analysis: graduation mints -> API_IDENTITY_LOOKUP.1 (symbol, name) in process.
- Token traders: AI_TOKEN_TRADERS.1 trader rows joined in process with cohort wallets (.3), creator (AI_TOKEN_SUMMARY.1), Redis KOL boards.
- Strict wallet card: `wt.token_identity` answered mints -> unanswered mints go to API_IDENTITY_LOOKUP.1 (pulse.creates) in chunks of 200 (tracker_read.rs:3869); `wt.fills` rows -> mint list -> identity reads (identity.rs `resolve`).
- Portfolio: held mints (Postgres positions + chain holdings) -> identity (API_IDENTITY_LOOKUP.1) -> still-unpriced mints -> API_LAST_TRADE_PRICE.1 -> held rows labelled `no_buy_in_history` -> API_COST_BASIS_LOOKUP.1/.2.
- Created mints: Redis ZSET, API_CREATED_MINTS.1 rows and the tracker walk are unioned in process (`union_created`); symbol/name per row from Redis `tokens:meta:{mint}`.

(c) Read-before-write:
- WT_COVERAGE.1 -> WT_FILLS_INSERT / WT_COVERAGE.2 (resume point, `rev+1`, settled check; fail closed on read error).
- WT_TOKEN_IDENTITY.1 -> chain fetch -> WT_TOKEN_IDENTITY.2.
- API_CONSISTENCY_PARITY.1 -> .2 (break row only if missing signatures).
- API_KOL_DAY_INCREMENT.1 `dup_keys` -> full pass instead of add; API_KOL_PART_LOG.1 -> Redis dirty marks; API_KOL_FRONTIER.1/2 -> seal decision (Redis chunk `sealed`). These write Redis, not ClickHouse.
- Cost basis cache and identity cache: SELECT result decides cache contents only.


# 7. Could not determine

Items that apply to the whole inventory first, then the per-slice lists.

- No production access was used. Which feature flags are ON in production is unknown for most gated paths: `TRADER_ROLLUP_READ`, `TRADER_BOOK`, `TERMINAL_CANDLE_1M_READ`, `TERMINAL_POOL_CANDLE_MV`, `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX`, `TERMINAL_CANDLE_DAY_PRUNE`, `DEV_TOKENS_ENRICH`, `TERMINAL_MARKS_SLIM_READ`, `CH_POINT_LOOKUP_MAP`, `CH_WINDOW_MV`, `PRO_TRADER_*`, `CH_COLD_COMPACT`, `COHORT_REDERIVE`, relayout flags, gap_heal / chain_catchup / redrive / recount / shed_redrive / quarantine_replay. The manifest `k8s/frankfurt/apps/st-indexerd.yaml` at this commit pins only some (listed in Part E). `top_shapes_7d.tsv` rows tell which shapes run at all.
- `top_shapes_7d.tsv` is `main_table x lane x shape`, so one shape's cost cannot be split across its statements. Where a shape has several statements the split is INFERRED from cadence in the slice text.
- Rows-per-call anomalies not explained by the code: token_card_lookup 23,137 rows for a point read, token_completeness 37,549, holder_meta 35,337, identity_lookup 118,494, dex_checked_lookup 424,579, graduations_lookup 30,425, wt_token_identity 920,432 for 200-mint chunks, top_traders_rollup 5.5 M, dev_tokens 3.1 M (Parts A, B, F).
- Pulse boards and Discover (`/pulse/new`, `/pulse/final_stretch`, `/pulse/migrated`, `/discover/*`): I did not trace them past the handler; they read registry page functions, no ClickHouse statement was seen on that path. INFERRED.
- Frontend feature names were taken from route docs and code comments, not from `trenchers_fe`. The FE trigger for `GET /bots/{id}/dev-launches` was not found.
- The lab backfill producer that rebuilds frames from `pulse.trades` (`st-replay` `contract.rs:77`) was not found in st-labd, st-replay, st-lab-schema or st-ai.
- The macro expansions of the candle price, open, dust and eligibility fragments (`terminal/mod.rs:156-738`), `FEES_SQL`, `ath_clean_pruned` multi-round SQL, and the deployed MV bodies (read from `system.tables` at runtime) are not quoted verbatim.

## 7.1 Per-slice lists


### Part A: Interactive terminal and chart reads (S1)

### Could not determine


- Which feature flags are ON in production: `TRADER_ROLLUP_READ` (shadow/on; `top_traders_rollup` has traffic so at least one of them), `CH_TRADER_PNL_CHECK`, `TRADER_BOOK`, `TERMINAL_CANDLE_1M_READ`, `TERMINAL_POOL_CANDLE_MV`, `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX`, `HOLDER_FLOWS_LIVE`, `DEV_TOKENS_ENRICH`, `TERMINAL_MARKS_SLIM_READ`, `TERMINAL_CANDLE_DAY_PRUNE`. They live in k8s manifests, which were not read. This decides whether chart_1m, trader_book_seed, holder_flows live fold and the enriched dev tokens path run at all; production rows for chart_1m, trader_book_seed, chart_from_trades, chart_day_bounds, chart_carry_close, trader_funders, top_traders, terminal_first_*, terminal_token_anchor, holder_book_read and holder_state_owners are absent from top_shapes_7d.tsv, which only keeps the heaviest rows, so their real volume is unknown.
- `top_traders_rollup` reads 5.5 M rows per call from a table with 473 M rows sorted by (mint, trader, day); that is a lot for a one-mint range plus an open-day raw read. Which half costs it (the raw half for the open window is likely) was not measured.
- Why `terminal_pools` is labelled `main_table = pulse.pools` with 1.55 GB per call. Argued above (activity scan on `pulse.trades`), not proven.
- `candle_day_high::complete` (candle_day_high.rs:245), `trader_pnl_backfill::fetch_baked_cutover`, `mint_daily::fetch_one` label statements: they sit on the paths of chart_day_bounds, top_traders and terminal_pools but belong to other files; their shape ids were not traced.
- `candles/mini.rs` was read only at the call into `fetch_candles_shaped_with_trust` (mini.rs:339), not end to end; its statements are those of the SOL ladder.
- `handle_marks` / `handle_marks_wallets` cohort input assembly was read around http_server.rs:3600-3640 only; the cohort sources (registry RAM, trader book) are RAM reads.
- `/debug/*` routes (10781, 10817, 10895), `search_ch::cold_card_for_mint*` (reached from `/open`, `/pulse/token/{mint}`, `/pulse/token/{mint}/pools`), `token_batch`, `liquidity_events` were not traced (other slices).
- `holder_flows_live` and `table_window_live` (WS room table windows) were identified as callers of `read_seed` and `fetch_funders` but their cadence per room was not read.
- Whether `ChLane` of the `log_comment` and of the SETTINGS clause are meant to differ on three statements: `holder_book_read.1` (tag interactive, `ch_mem_guard()` background settings), ring hydration through `chart_query` (tag interactive, `candle_hydrate_query_guard` background settings), and top_traders.2 (background task, interactive tag and settings). Recorded as found; intent not determined.

### Shapes in this slice with no call site


`wallet_pnl`, `buyers_window`, `classifier`, `chart_newest_bucket`, `trades_recent_mint` (no reader anywhere in `crates/`); `chart_1h` (tag branch exists, no statement can reach it). All other shape ids in the slice have at least one statement above.

### Unanchored or unshaped SELECTs in the files read


- `trader_book.rs:1072-1076` builds a `clickhouse::Client` with no default shape; its only query is shaped (`trader_rollup.rs:485`), so nothing is `unattributed`.
- `terminal/traders.rs` `rollup_full_history_ready` (601-636) calls `trader_pnl_backfill::fetch_baked_cutover(client)` on the client shaped `top_traders`; that function lives elsewhere (not read), so its tag is inherited from the client (INFERRED `top_traders`) unless it sets its own. Same for `mint_daily::earliest_floor_with_deadline` (mint_daily.rs:3161), tagged inside `fetch_one` (not read). Both are unreachable or conditional (see top_traders.2/.3).
- No `SELECT` touching `pulse` / `wt` in `terminal/{trades,traders,trader_rollup,candles,marks,pools,holder_flows,completeness,first_candle,first_fill_open,token_anchor,resync,dev_tokens,listed_holders}.rs`, `holder_state_reader.rs`, `holder_book.rs` (read path) or the S1 handlers in `http_server.rs` was found without a shape id, except the inherited-tag cases above. In `http_server.rs` the terminal handlers build a client themselves only at 8907 and 9101 (holder book, shaped); `handle_terminal_liquidity` uses `liquidity_events::client_from_env` (shape `liquidity_events`, other slice); the admin routes build their own clients (11317, 11666, 11726, 11829; not terminal routes, not traced); every other ClickHouse access in the terminal handlers goes through the module functions listed.


### Part B: Token cards, search, counters, ATH, boot seeds (S2)

### Could not determine


- Exact cadence of `trade_backfill` coverage units (COVERAGE_LOOKUP, ATH_SEED, COUNTERS_REBUILD trigger): the loop in `run_coverage_round` 10406 / `run_heavy_round` 10464 is queue and wake driven (`interest::mark` wakes it, `interest.rs:51`); I did not trace the round period or per-round budget.
- `CANDLE_CLOSE_PRICE_SQL`, `CANDLE_OPEN_PRICE_SQL`, `CANDLE_DUST_COND_SQL`, `CANDLE_ELIGIBLE_SQL` and `TRADE_PRICE_SOL_SQL` expansions (macros in `terminal/mod.rs:528-738`) are not quoted; ATH_SEED.2 and SEARCH_MINT_IN.5 are therefore quoted with placeholders for these.
- The `ath_clean_pruned` multi-round SQL (`round_sql` 926, ranges built per token) is described, not enumerated; its call count per batch depends on data (rounds until the stop rule).
- `FEES_SQL` (`rollup_repair.rs:721`) not quoted.
- Whether the point-lookup map (`CH_POINT_LOOKUP_MAP`) is ON in prod: default OFF in code (`point_lookup_map.rs:63`); the tsv shows CREATES_LOOKUP/GRADUATIONS_LOOKUP still at 18K to 124K calls/d, so it is probably not on (INFERRED).
- The `rows_call` anomalies (token_card_lookup 23,137 rows/call for a point read, token_completeness 37,549, holder_meta 35,337, identity_lookup 118,494, dex_checked 424,579, graduations 30,425) are measured values; the SQL is key-prefix on the sorting key, so the cause (parts count, granule size 8,192 per part, FINAL on merges, or a different statement stamped with the shape) is not determined from code. INFERRED: with many parts, a mint-key lookup reads one granule per part.
- `HOLDER_BOOK_META_LOOKUP` for label `holder_book_meta_covered` falls to `HOLDER_STATE_OWNERS` via `shape_for` (777-781); I read it as a label mismatch but did not check the dashboards that depend on it.
- Frontend feature names for `/terminal/{mint}/open`, `/pulse/token`, `/search`, `/pulse/tokens` were taken from route docs and code comments, not from `trenchers_fe`.
- Unshaped (client default or admin) SELECTs seen in my files, listed for the inventory: `live_frontier.rs:192` (carries LIVE_FRONTIER via client), `persistence/clickhouse.rs:6570` (candles_1s_mv DDL read from system.tables), `7175` (`fetch_live_candle_ord_cutover`, system.tables), `7363` (`read_ingest_pin`: `SELECT value FROM pulse.ingest_pins WHERE name = ? ORDER BY pinned_at ASC, value ASC LIMIT 1`, also called per boot and by `recent_side_flags_ready` 16532 in `backfill_windows_until` and `stream_trades_between`), `7513` (head probe on admin client), `8012` (`candle_quote_backfill::view_identity_sql`), `mint_price_summary_backfill.rs:218, 248, 267, 300, 339` (the one-shot backfill, which rides its client default shape MINT_PRICE_SUMMARY when the client is built as at line 186), `mint_daily_backfill.rs:1005` (shape MINT_DAILY_BACKFILL). No anonymous SELECT was found in `registry/mod.rs` (it issues no ClickHouse queries), `search_ch.rs`, `token_batch.rs`, `identity_ch.rs`, `registry_dex_paid.rs`, `terminal/open_check.rs`, `terminal/completeness.rs` or `fanout/data_quality.rs`.


### Part C: Reconcilers, analytics and one-off jobs (S3)

### Could not determine

* Per-call production frequency and bytes for most shapes in this slice: only quote_price_pool, pro_trader, insider_graph, cohort_backfill, stonkfun_backfill, holder_meta (not mine), persist_probe (holder_state) appear in `top_shapes_7d.tsv`; the rest are boot-only, flag-gated or operator-run and absent there. Whether flags (`CH_COLD_COMPACT`, `S3_EXPORT_*`, `TRANSFERS_BACKFILL_FROM/TO`, `WT_LIVE_FILLS`, `COHORT_REDERIVE`, relayout flags, `PRO_TRADER_P1_FROM_ROLLUP`, `PRO_TRADER_ROUTER`, `PRO_TRADER_SHADOW_COMPARE`, `HOT_TRANSFERS_ENABLED`) are set in production was not checked (no production access).
* Whether the profitable pro-trader lane (pro_trader.1-3) runs in production: depends on `PRO_TRADER_ROUTER` default and `PRO_TRADER_SHADOW_COMPARE`; the router lane default is ON (`:57-58`). The measurement (5 calls/day on pulse.trader_pnl_daily, 174 M rows) says the classify rollup does run; the exact flag state was not read.
* Which route(s) trigger `resolve_on_demand` for insider_graph (Top Traders funding); not traced.
* Exact text of `trader_pnl_backfill::fetch_baked_cutover`'s caller shape (it is tagged `pnl_backfill`, not `pro_trader`), `read_day_proofs` body, `read_schema_fingerprint`, `pnl_trader_diff_sql`, `raw_sums_sql` expansions, the per-view bodies.
* Whether the three `build::<..>` PERSIST_INSERT lines at `persistence/clickhouse.rs:25444, 25491` map to the old or new unpriced table: both are `UnpricedTradeRow`.
* Whether dev_ratio_state is the only dev-ratio path in the running binary: `enabled()` is hard-coded true at 7541a10fc9 (`dev_ratio_state.rs:81-84`), so the sweep, fast lane, non-birth read and `dev_lifetime` worker are unreachable code at this commit (the `top_shapes_7d.tsv` has no `dev_ratio` row, consistent with this).
* UNATTRIBUTED completeness: the scan flags sites with no `.shape` in nine lines; whether the clients behind slot_ledger / redrive / consistency_jobs / gap_queue / recount / shed_redrive / history_integrity / ch_scoreboard / terminal pools+traders are shaped at construction was not individually traced.
* holder_walk's real per-mint cadence (`HOLDER_WALK` lane scheduler) and the holder_book snapshot worker's SELECTs (INFERRED none).
* The statements of `candle_*` shapes and others that live in files shared with this slice (e.g. `cohort_scan_marks` token-card reads) belong to other shapes.


### Part D: Candle pipeline: backfill, repair, trust (S4)

### Could not determine


- Which ClickHouse statements produce the 26 calls/day, 160 GB/day on `pulse.candles_1m` under `candle_repair` (res_call 0): candidates are the repair DELETE/publish/verify statements or parity shard queries (parity returns rows, so INFERRED lower likelihood). `top_shapes_7d.tsv` has one row per (main_table, lane, shape); no per-statement split. A production `system.query_log` grouped by `normalizeQuery` of `log_comment shape=candle_repair` would settle it.
- Whether the 45 calls/day of `candle_backfill` on trades are SourceMoved, Adopted or Unfinished days; the ledger on production was not read. Whether `CANDLE_1M_BACKFILL_RESEED`/`ADOPT` are set differently on production is not in code.
- The 201 calls/day on candles_1m under `candle_trust` imply roughly 100 verifier days per day (2 rungs each). With a 30 s busy pause that is plausible only if many days are re-judged (verdict superseded, ledger touched or watermark moved); the reason was not traced. Both `raw_day_counts` and `folded_day_counts` are heavy; which one counts toward which TSV row is INFERRED from the result row counts.
- Which st-indexerd flags are on in production: `TERMINAL_POOL_CANDLE_MV` (pool coverage on the read path), `CANDLES_POOL_REVERIFY`, `CANDLE_PARITY`, `CANDLE_PARITY_ENQUEUE`, `CANDLE_REPAIR`, `CANDLE_DAY_TRUST_VERIFY`, `TERMINAL_CANDLE_DAY_TRUST_PER_MINT`; `read_layout` result (day or month layout) of `pulse.candles_1m` in production changes which `rung_days`/`rung_partitions`/`day_rows` variants run (month layout turns metadata probes into full ts scans of candles_1m). The code supports both; `candles_1m_relayout.rs` is off by default (`CH_CANDLES_1M_RELAYOUT`).
- Exact text of `candle_quote_fold_select_sql`, `candle_usd_fold_select_sql`, `CANDLE_Q_EXTRA_INPUT_COLUMNS`, `CANDLE_Q_LEG_FILTER_SQL` (terminal/quote_candles.rs, not read); `rollup_repair::PENDING_TABLE` name; `read_candle_q_live_from`, `read_candle_pool_live_from`, `read_candle_q_owned_from` (persistence/clickhouse.rs, pins reads on `pulse.ingest_pins` INFERRED).
- Whether each candle statement of candle_pool is exposed to any caller in st-api: `candle_pool::covered` is called inside st-indexer's terminal candles code (terminal/candles.rs:4192), reached via st-indexer HTTP; the st-api routes that proxy to it were not traced here.
- Product feature names for the candle charts the trust and coverage logic gate (fe route names): not traced; this slice names internal jobs and the `unit=quote`, `unit=usd`, pool-selected charts only through st-indexer code.
- Statements in `candle_backfill.rs` lines 6092+ and test-only `source_sql` etc. are in `#[cfg(test)]` (cfg at 320, 976, 1430 and later) and were ignored; the line ranges between those cfg markers that are production code were read individually via the call-site list.


### Part E: Consistency, backfill, folds, gap and ledger loops (S5)

### Could not determine

- Production on/off of the following loops (the manifest at this commit does not pin them, so only code defaults are known): gap_heal (GAP_HEAL_ENABLED default ON), chain_catchup, redrive (`ST_REDRIVE_UNDECODABLE`), shed_redrive (default ON), recount (`ST_RECOUNT` default ON), quarantine_replay (default ON), confirmed_gate_audit (default ON per st-indexerd.yaml:998), slot audit (`ST_SLOT_AUDIT` default ON), phantom audit/repair (default ON), consistency jobs (default ON). Live env could differ (kubectl set env). No ClickHouse or Kubernetes access was used.
- Production state of one-shots at this commit's manifest: `CH_MINT_DAILY_BACKFILL=0`, `TRADER_PNL_BACKFILL=0`, `TRUNCATION_REFILL=0`, `CH_TRADER_PNL_REBUILD=1` and `CH_TRADER_PNL_CHECK=1` (phase Done per manifest comment), `GLOBAL_FEES_RECONCILE=1`, `GAP_QUEUE_BACKFILL_SCAN=1` from slot 441617872. The deployed manifest may differ.
- Per-statement calls/day and rows/call: only five shapes are in top_shapes_7d.tsv (rollup_repair, consistency_jobs, counters_reconcile, slot_ledger, fold_confirm). The split inside each shape is INFERRED from cadence, not measured.
- `{ord}` text of the deployed mint_daily MV: it depends on the deployed DDL (`staging_ord_sql` + `terminal::CANDLE_ORD_PACKED_SQL`), whose literal is in the candle slice.
- The text of terminal candle fragments (`candle_price_sql`, `CANDLE_OPEN_PRICE_SQL`, `CANDLE_DUST_COND_SQL`, `CANDLE_ELIGIBLE_SQL`, `TRADE_PRICE_SOL_SQL`, `EXEC_PRICE_SOL_SQL`, `TOKEN_UI_AMOUNT_SQL`, `candle_main_history_expr`, `CANDLE_HISTORY_INPUT_COLUMNS`, `sentinel_peak_sql`) is not quoted; it belongs to the candle / ATH slices.
- The bodies of the deployed MVs used by phantom_repair, trader_pnl_check, settle.rs rebuilds (`candles_1s_mv`, `mint_daily_mv`, `trader_pnl_daily_mv`, `candles_usd_1s_mv`) come from system.tables at runtime and are not in code; only the wrapper (`bounded_view_body`, `rebuild_insert_sql`) is.
- foreign_quote_repair.rs statements (only its client builder is in this slice's REPAIR_BIN list) and the exact text of `quote_scale_repair::mint_daily_intent_sql` were not read.
- `chain_catchup` and `trade_backfill`: I found no statement logging under these shapes (all stamp their own shape); proven only for trade_backfill.rs by a scan, not for helper modules that receive their clients.
- Shapes with no call site other than client-level or INSERT: TRADES_INSERT, TRADES_FOLD, TRANSFERS_INSERT (writer log comments, persistence/clickhouse.rs:9741-9755), GAP_QUEUE (INSERT only, gap_queue.rs:1647). All declared in crates/st-common/src/ch_shapes.rs (TRADES_INSERT 184, TRADES_FOLD 186, REPAIR_INSERT_SELECT 205, PNL_BACKFILL 284, ROLLUP_REPAIR 368, REPAIR_BIN 464, TRADE_BACKFILL 472).
- Anonymous / unshaped SELECTs in my files: none found at statement level except those inheriting a client-level shape listed above, with two exceptions to note: `crate::gap_queue::scan_holes`, `write_open_range` etc. run on whichever client the caller passes (GAP_HEAL, RESTART_GAP or the J3 `ChClient::default()` variants at gap_queue.rs:3373-3376, a test-only `UNATTRIBUTED` client), and `counters_reconcile::plan` -> `global_fees::refresh_view` / `deployed` use the COUNTERS_RECONCILE client for their own reads (their SQL carries shape GLOBAL_FEES_FOLD / SCHEMA_GATE per statement).


### Part F: st-api, AI, wt ledger and other crates (S6)

### Could not determine


- Cache or coalescer in front of `/portfolio` itself: not found in `get_portfolio`; per-request re-execution of API_LAST_TRADE_PRICE.1 is therefore an inference.
- Sort-key conflict: code comments in cost_basis_lookup.rs (header) and kol_leaderboard.rs (migration 0092 "mint-first") say `pulse.trades` is ORDER BY mint-first; evidence/phase1/tables.tsv and the dev-launch comment (CT:~800) say ORDER BY (slot, signature, event_index) with bloom `idx_mint`/`idx_trader`. I used the prod tables.tsv. Whether migration 0092 ever ran in prod is not shown.
- Why `wt_token_identity` reads 920k rows per call for 200-mint chunks (table has 1.86M rows): measured, not explained from code (INFERRED: sort key was reshaped to (mint, chain) by st-indexer `identity_ch` and the read may not be pruned by mint).
- Which of the numeric `wallet_tracker`-lane rows in top_shapes_7d.tsv (pulse.trades, shape id 2167589509428799455, 3,986 calls/day) is `quoted_trades` vs `seed_trades`: both set `log_comment = 'wt:<name>'`; the numeric id is not in the registry.
- The BACKFILL producer that writes `reconstructed` frames "from pulse.trades" for the lab (st-replay contract.rs:77): not found in st-labd, st-replay, st-lab-schema or st-ai.
- API_KOL_* actual per-call row counts for statements other than the day chunk, and measured calls/day for every shape not in top_shapes_7d.tsv.
- Exact FE trigger per API_BOT_DEV_LAUNCHES in the frontend (no `dev-launches` caller found under trenchers_fe/src; route may be used only by another client).

---

