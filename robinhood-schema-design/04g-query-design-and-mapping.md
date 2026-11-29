# Phase 4g: query design and mapping

The exact statement for every feature, what it replaces, and how much it is expected to read.

This file is generated from `evidence/phase4/queries/queries.py`. The same file feeds the checker, so the SQL printed here is the SQL that was checked.

**Checked.** 24 of the 41 statements were type-checked and executed against empty typed inputs on the production server's ClickHouse (24.8.14.39), read-only, nothing created (`evidence/phase4/validation/query_typecheck.txt`, `query_execute_empty.txt`), on 2026-11-24, in the form printed here. The other 17 (B1, B1r, H2, F1, HO1, D1, D2, S1, S3, M1, QA1, K1, K6, K7, K8, K9, K10) were added or changed after that run (roadmap phase 8, task T08, and tasks Z07 and W3 for B1r, QA1 and K1). They have passed only the offline check, which needs no server (`evidence/phase4/validation/check_queries_offline.py`, result in `query_offline_check.txt`): placeholders, brackets, table names, and every column name against the schema. It does not check expression types or that a statement runs. Each of them says so in its own table below. Run `check_queries.py` and `execute_empty.py` against a test server before the API port relies on them.

**Run on real data (2026-11-25, task Q01).** Every statement the code runs, and the design statements of this file, were run on the test ClickHouse (25.3.8, database `robinhood`, 403.9 million trades): 300 statement and token combinations, 900 runs, 0 failed; 13 were over 100 ms warm or read a whole large table. The measured times and rows are in `review/Q01-statements-on-real-clickhouse.md` of the design folder, and the fixes of the slow ones in `review/FIX9-slow-queries.md`. Every "expected read" printed below is still the ESTIMATE made before any data was loaded; it was not replaced by the measured figure. The formula is the one measured on Solana (wallet tracker audit 06):

> rows read = (parts that hold the key) x (rows per granule) + (the key's own rows)

**Design form and served form.** The SQL printed for a statement is the design form: plain columns and a `robinhood.` prefix. The code sends the same statement without a database prefix (the client names the database: `ST_EVM_API_DB_V3` for the API, `ST_EVM_FOLD_DB` for the fold), with fixed bytes as `hex()`, 64-bit and 256-bit integers as `toString()` and times as `toUnixTimestamp()`. The row "Served by the code" of each statement names the function that holds the text and lists every other difference (columns, order, limits). It was written from the code at commit `2da6d7be2b` of `feat/hood-v3` (2026-11-28). The code is the truth; where this file and the code differ, the code wins.

**Placeholders.** `{token}`, `{quote}`, `{creator}`, `{wallet}` are 20-byte values. `{pool}` is 32 bytes. `{tokens}`, `{wallets}` and `{excluded}` are lists of 20-byte values. `{from}`, `{to}` are times. `{b}`, `{l}` are a block number and a log index. `{prefix}` is a lower-case string. `{bucket_secs}` is a whole number of seconds. `{epoch}` is a fork epoch (a small whole number). The API holds addresses as bytes and converts to hex only in its responses.

**Scaling to display units.** Prices and amounts come back raw. The API multiplies a price by `10^(token decimals - quote decimals)` and divides an amount by `10^decimals`. Decimals come from `token_meta` (query B2) and `quote_assets`, both cached. This is one multiplication per value in the API, not a join in the database.

---

## 1. Feature to statement map

| Feature | Statements | Today (CODE) | Proposed |
|---|---|---|---|

| Board | B1 (+B2 on cache miss) | 1 statement, 6 table scans, 7 days of all trades | 1 statement on the active set |
| Token page: first paint | T1, T2, H2, TP1, HO1, HO2, TT1, CM1 | 17 to 19 statements | 8 statements |
| Token page header: fee percent | F1 (cached with the header) | Two aggregates inside the header statement, over the token's whole history | 1 statement, two bounded reads from the end of the token's trades |
| Token page: 4-second poll | T2, H2, TP1 | 5 statements, each over the token's history or 8 days | 3 statements, each bounded |
| Token page: 15-second poll | HO1, HO2, TT1 | 10 to 12 statements | 3 statements |
| Token page: 60-second poll | D1, D2 | about 7 to 9 statements; three scan every token | 2 statements |
| Chart | C2U (dollars, the default) or C1, C2, C3 (quote asset); M1 | 2 to 4 statements, two code paths, quote asset only | 1 statement per request. Market cap view is the same bars times supply, multiplied in the API |
| Early buyers tab (new) | EB1, then HO2, EB2, CM1 | Does not exist | 1 bounded read of the token's first buys, plus lookups for those wallets |
| Search | S1 then S3, or S2 then S3 | 1 statement aggregating every token | 1 statement on narrow columns (or a point read), then 1 batched read of launch fields and graduation for at most 20 hits |
| Trading path | T1, P3, P2, P1 | Point reads; one scans all pools; 'graduated' never true | 4 point reads |
| Dollar rates | QR1 | Two in-memory refreshers | 1 small read a minute |
| Restart | K1, K6, K7, K8, K2, K9, K10, then T2 and K3 on demand | 19 kinds of read, then replay of transfers from each token's launch | 7 reads (two of them whole-table registry scans), then one read per token on first touch |

---

## 2. Every read statement

### B1. Board: best 100 of each stage (new, graduating, graduated)

| | |
|---|---|
| Reads | `token_board` |
| Replaces | `/pulse`: one statement over 7 days of all trades with FINAL, all tokens, all holder rows (7.7 M rows per call, authors' measurement) |
| Expected read (ESTIMATE) | The whole board table: 20,000 to 100,000 rows (ESTIMATE). Independent of the number of trades and of tokens ever launched. |
| Notes | Runs once per 2 seconds for all browsers together (the API already coalesces). Counters are lifetime. `volume_usd_24h` is the current hour plus the 23 before it, summed from the row's own hourly array: no second table is read. Eligibility is per stage (new: 24 hours after the last trade or launch; graduating and graduated: 7 days) and lives only in this WHERE clause. Compute cost of this expression measured on synthetic rows: 10 ms at 20,000 rows, 25 to 41 ms at 100,000, 85 to 98 ms at 500,000. `launch_time` (migration 0007) is the token's age on the board: 0 means not known (a row written before the column existed and not yet rewritten or back-filled), and the API then shows no age, never 1970. |
| Served by the code | `read_v3.rs` `board_sql`, route `/pulse`. Same stage rule, eligibility window, order and `LIMIT 100 BY stage`. The select list is `STATE_SELECT` of `foldv3/state.rs`: every column of the state row. It has no `volume_usd_24h` expression: `vol_hour` and `vol_usd_hourly` are returned as stored. An `AND launchpad IN (...)` follows the WHERE when the request filters by launchpad. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT
    multiIf(graduated = 1, 'migrated',
            progress_bps >= 5000 AND progress_bps <= 10000, 'about',
            'new') AS stage,
    token, launch_block, launch_time, quote_token, launchpad, graduated, progress_bps,
    last_price_raw, last_usd_per_quote_raw, last_trade_block, last_trade_time,
    ath_price_raw, ath_price_usd_raw,
    trades, buys, sells, volume_quote_raw, volume_usd, fees_quote_raw, fee_known_trades,
    liquidity_quote_raw, liquidity_token_raw, liquidity_known,
    arraySum(arraySlice(vol_usd_hourly,
             toUInt32(least(24, intDiv(toUnixTimestamp(now()), 3600) - vol_hour)) + 1)) AS volume_usd_24h,
    supply_raw, holders, top10_raw, creator_balance_raw, creator_ever_held, ledger_ok,
    sniper_known, sniper_count, sniper_raw, bundler_known, bundler_count, bundler_raw,
    insider_known, insider_count, insider_raw
FROM robinhood.token_board FINAL
WHERE last_activity_time >= now() - if(stage = 'new', toIntervalDay(1), toIntervalDay(7))
ORDER BY
    multiIf(stage = 'about', toFloat64(progress_bps),
            stage = 'migrated', toFloat64(last_trade_block),
            toFloat64(launch_block)) DESC,
    last_trade_block DESC
LIMIT 100 BY stage
```

### B1r. Board, flat list: the most recently traded tokens

| | |
|---|---|
| Reads | `token_board` |
| Replaces | `/board`: the same 7-day scan as `/pulse`, in one flat list |
| Expected read (ESTIMATE) | The whole board table, as B1 (ESTIMATE). NOT MEASURED on its own. |
| Notes | Added by task Z07 and changed by review finding R4-9: `/board` is the most recently TRADED tokens, never ordered by launch. A token that never traded (`last_trade_block = 0`) is not on it. The limit is the request's. An `AND launchpad IN (...)` follows the WHERE when the request filters by launchpad. Switch `board` of `ST_EVM_API_V3_ROUTES`. |
| Served by the code | `read_v3.rs` `recent_board_sql`, route `/board`. The text printed here is the code's, with the select list written as `*` for `STATE_SELECT`. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT 'recent' AS stage, *
FROM robinhood.token_board FINAL
WHERE last_trade_block > 0
ORDER BY last_trade_block DESC, token ASC
LIMIT 100
```

### B2. Board and token page: names, images, decimals for a set of tokens

| | |
|---|---|
| Reads | `token_meta` |
| Replaces | Inside `/pulse`: `tokens` and `image_mirror` aggregated for every token on the chain |
| Expected read (ESTIMATE) | One granule (256 rows) per requested token per part. Only for tokens the API has not cached: a complete row never changes. |
| Notes | The API keeps a cache keyed by token. Steady state is a handful of new tokens per poll, not 300. |
| Served by the code | `read_v3.rs` `meta_sql`. Same filter, order and limit. The select list is `META_SELECT` of `foldv3/enrich.rs`: the columns printed here plus `curve_virtual_quote_raw`, `curve_initial_token_raw`, `curve_reserves_known` and `ver`. The retry columns of migration 0009 are not read by the API. |

```sql
SELECT token, name, symbol, decimals, decimals_known, total_supply_raw, supply_known,
       image_uri, image_key, description, socials, complete
FROM robinhood.token_meta
WHERE token IN ({tokens})
ORDER BY token, ver DESC
LIMIT 1 BY token
```

### T1. Token page: identity

| | |
|---|---|
| Reads | `tokens` |
| Replaces | `token_facts`, `quote_token_of`, `token_deployer`, status launch read: four separate point reads of the same row |
| Expected read (ESTIMATE) | One granule (256 rows) per part; 1 to 4 parts. |
| Notes | Immutable, so the API caches it for the life of the process. |
| Served by the code | `read_v3.rs` `identity_sql`. It takes a set of tokens: `WHERE token IN ({tokens}) ORDER BY token, ver DESC LIMIT 1 BY token`. It selects `token`, `launch_block`, `launch_time`, `creator`, `launchpad`, `curve`, `quote_token` and `graduation_threshold_raw`. `launch_log_index`, `launch_tx`, `launch_tx_from` and `launch_kind` are not read by the API. |

```sql
SELECT token, launch_block, launch_log_index, launch_time, launch_tx, creator, launch_tx_from,
       launchpad, launch_kind, curve, quote_token, graduation_threshold_raw
FROM robinhood.tokens
WHERE token = {token}
ORDER BY ver DESC
LIMIT 1
```

### T2. Token page header: current state

| | |
|---|---|
| Reads | `token_state` |
| Replaces | `pulse_token`: the full board statement narrowed to one token, over the token's whole trade history, run by overview, holders and top traders |
| Expected read (ESTIMATE) | One granule (256 rows) per part; 3 to 8 parts. |
| Notes | Polled every 4 seconds per open tab; cached 2 seconds per token in the API as today. |
| Served by the code | `read_v3.rs` `state_sql`. Same, with `STATE_SELECT` in place of `*`. |

```sql
SELECT *
FROM robinhood.token_state
WHERE token = {token}
ORDER BY version DESC
LIMIT 1
```

### H2. Token page header: 1m, 5m, 30m, 1h, 6h, 24h windows

| | |
|---|---|
| Reads | `candles_1m` |
| Replaces | `token_windows`: one pass over 8 days of the token's trades with FINAL |
| Expected read (ESTIMATE) | At most 1,440 rows (one per minute that had a trade), plus one granule per part that holds the token. |
| Notes | All six windows are printed, each with the same eight figures: trades, buys, dollar volume, dollar buy volume, quote volume and quote buy volume in raw units, distinct traders, and the reference price. Sells and sell volume are the difference (trades minus buys, volume minus buy volume), and net volume is buy minus sell, so the API derives them without a column. The reference price of a window is the close of the last bar before it inside the 24 hours read; the 24-hour window has none in this statement because nothing older is read. Minute resolution: a window edge is rounded to the minute. Distinct traders are approximate above a few thousand (uniq sketch). Quote volumes are in the units of `{quote}`, the token's primary quote. |
| Served by the code | `read_v3.rs` `windows_sql`. Same expressions, windows and filter. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT
    sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)                   AS trades_1m,
    sumIf(buys, bucket >= now() - INTERVAL 1 MINUTE)                     AS buys_1m,
    sumIf(volume_usd, bucket >= now() - INTERVAL 1 MINUTE)               AS volume_usd_1m,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 1 MINUTE)           AS buy_volume_usd_1m,
    sumIf(volume_quote_raw, bucket >= now() - INTERVAL 1 MINUTE)         AS volume_quote_raw_1m,
    sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 1 MINUTE)     AS buy_volume_quote_raw_1m,
    uniqMergeIf(traders, bucket >= now() - INTERVAL 1 MINUTE)            AS traders_1m,
    argMaxMergeIf(close, bucket < now() - INTERVAL 1 MINUTE)             AS ref_price_1m,
    sumIf(trades, bucket >= now() - INTERVAL 5 MINUTE)                   AS trades_5m,
    sumIf(buys, bucket >= now() - INTERVAL 5 MINUTE)                     AS buys_5m,
    sumIf(volume_usd, bucket >= now() - INTERVAL 5 MINUTE)               AS volume_usd_5m,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 5 MINUTE)           AS buy_volume_usd_5m,
    sumIf(volume_quote_raw, bucket >= now() - INTERVAL 5 MINUTE)         AS volume_quote_raw_5m,
    sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 5 MINUTE)     AS buy_volume_quote_raw_5m,
    uniqMergeIf(traders, bucket >= now() - INTERVAL 5 MINUTE)            AS traders_5m,
    argMaxMergeIf(close, bucket < now() - INTERVAL 5 MINUTE)             AS ref_price_5m,
    sumIf(trades, bucket >= now() - INTERVAL 30 MINUTE)                  AS trades_30m,
    sumIf(buys, bucket >= now() - INTERVAL 30 MINUTE)                    AS buys_30m,
    sumIf(volume_usd, bucket >= now() - INTERVAL 30 MINUTE)              AS volume_usd_30m,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 30 MINUTE)          AS buy_volume_usd_30m,
    sumIf(volume_quote_raw, bucket >= now() - INTERVAL 30 MINUTE)        AS volume_quote_raw_30m,
    sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 30 MINUTE)    AS buy_volume_quote_raw_30m,
    uniqMergeIf(traders, bucket >= now() - INTERVAL 30 MINUTE)           AS traders_30m,
    argMaxMergeIf(close, bucket < now() - INTERVAL 30 MINUTE)            AS ref_price_30m,
    sumIf(trades, bucket >= now() - INTERVAL 1 HOUR)                     AS trades_1h,
    sumIf(buys, bucket >= now() - INTERVAL 1 HOUR)                       AS buys_1h,
    sumIf(volume_usd, bucket >= now() - INTERVAL 1 HOUR)                 AS volume_usd_1h,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 1 HOUR)             AS buy_volume_usd_1h,
    sumIf(volume_quote_raw, bucket >= now() - INTERVAL 1 HOUR)           AS volume_quote_raw_1h,
    sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 1 HOUR)       AS buy_volume_quote_raw_1h,
    uniqMergeIf(traders, bucket >= now() - INTERVAL 1 HOUR)              AS traders_1h,
    argMaxMergeIf(close, bucket < now() - INTERVAL 1 HOUR)               AS ref_price_1h,
    sumIf(trades, bucket >= now() - INTERVAL 6 HOUR)                     AS trades_6h,
    sumIf(buys, bucket >= now() - INTERVAL 6 HOUR)                       AS buys_6h,
    sumIf(volume_usd, bucket >= now() - INTERVAL 6 HOUR)                 AS volume_usd_6h,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 6 HOUR)             AS buy_volume_usd_6h,
    sumIf(volume_quote_raw, bucket >= now() - INTERVAL 6 HOUR)           AS volume_quote_raw_6h,
    sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 6 HOUR)       AS buy_volume_quote_raw_6h,
    uniqMergeIf(traders, bucket >= now() - INTERVAL 6 HOUR)              AS traders_6h,
    argMaxMergeIf(close, bucket < now() - INTERVAL 6 HOUR)               AS ref_price_6h,
    sum(trades)                                                          AS trades_24h,
    sum(buys)                                                            AS buys_24h,
    sum(volume_usd)                                                      AS volume_usd_24h,
    sum(buy_volume_usd)                                                  AS buy_volume_usd_24h,
    sum(volume_quote_raw)                                                AS volume_quote_raw_24h,
    sum(buy_volume_quote_raw)                                            AS buy_volume_quote_raw_24h,
    uniqMerge(traders)                                                   AS traders_24h
FROM robinhood.candles_1m
WHERE token = {token} AND quote_token = {quote}
  AND bucket >= now() - INTERVAL 24 HOUR
```

### F1. Token page header: fee percent of the newest buy and the newest sell

| | |
|---|---|
| Reads | `trades` |
| Replaces | `newest_fee_bps_sql`: an `argMaxIf` per side inside the header statement, over the token's whole trade history |
| Expected read (ESTIMATE) | Two reads from the end of the token's range, each stopping at the first trade of its side: one or two granules (512 rows each) per part in the usual case (HYPOTHESIS: relies on reading in key order, not measured). Worst case is a token with no trade of one side at all, which reads the token's whole range once. |
| Notes | Zero, one or two rows: one per side that has a trade. `fee_pct` is the venue fee and `tax_pct` the creator or snipe tax, each as a percent of the GROSS quote amount of that one trade. Both are NULL when the venue did not report a fee (`fee_known` = 0): the header then shows unknown, never 0%. The old header's single figure included the Pons snipe tax; the API adds the two when it wants that. Changes only when the token trades, so the API caches it with the header (2 seconds) or longer. |
| Served by the code | NOT SERVED. No code runs this statement: `/terminal/{t}/overview` answers `buy_fee_pct` and `sell_fee_pct` as `null` (`read_v3.rs`, the windows builder). |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT side, block_number, log_index, block_time, fee_known, quote_amount_raw, fee_raw, tax_raw,
       if(fee_known = 1 AND quote_amount_raw > 0,
          toFloat64(fee_raw) / toFloat64(quote_amount_raw) * 100, NULL) AS fee_pct,
       if(fee_known = 1 AND quote_amount_raw > 0,
          toFloat64(tax_raw) / toFloat64(quote_amount_raw) * 100, NULL) AS tax_pct
FROM
(
    SELECT * FROM
    (
        SELECT side, block_number, log_index, block_time, fee_known, quote_amount_raw, fee_raw, tax_raw
        FROM robinhood.trades
        WHERE token = {token} AND side = 'buy'
        ORDER BY block_number DESC, log_index DESC
        LIMIT 1
    )
    UNION ALL
    SELECT * FROM
    (
        SELECT side, block_number, log_index, block_time, fee_known, quote_amount_raw, fee_raw, tax_raw
        FROM robinhood.trades
        WHERE token = {token} AND side = 'sell'
        ORDER BY block_number DESC, log_index DESC
        LIMIT 1
    )
)
```

### TP1. Trade tape: newest 100 trades of a token

| | |
|---|---|
| Reads | `trades` |
| Replaces | `terminal_trades_sql`: `trades FINAL` for the token joined to wallet cohorts |
| Expected read (ESTIMATE) | One or two granules (512 rows each) per part that holds the token. Parts that do not hold it are skipped by the bloom filter (HYPOTHESIS). |
| Notes | 101 rows: the extra row says whether another page exists. No FINAL, no dedup subquery. |
| Served by the code | `read_v3.rs` `tape_sql`, one text for TP1, TP2 and TP3, so every page carries the same columns (`TRADE_SELECT`): the columns printed here plus `fee_known` and `usd_source`. The limit is the page size the request asks for, plus one. |

```sql
SELECT block_number, log_index, block_time, tx_hash, side, trader, tx_from,
       token_amount_raw, quote_amount_raw, fee_raw, tax_raw, price_raw,
       usd_per_quote_raw, quote_token, market, market_kind, venue
FROM robinhood.trades
WHERE token = {token}
ORDER BY block_number DESC, log_index DESC
LIMIT 101
```

### TP2. Trade tape: next page (keyset)

| | |
|---|---|
| Reads | `trades` |
| Replaces | Same statement with `(block_number, log_index) < (?, ?)` |
| Expected read (ESTIMATE) | Same as TP1: the cursor is a prefix of the sort key. |
| Notes | No frontend caller found today (audit). Kept because it costs nothing. |
| Served by the code | `read_v3.rs` `tape_sql` with a cursor. The same columns as TP1 (`TRADE_SELECT`), not the shorter list printed here. The limit is the page size plus one. |

```sql
SELECT block_number, log_index, block_time, tx_hash, side, trader, tx_from,
       token_amount_raw, quote_amount_raw, price_raw, usd_per_quote_raw, quote_token
FROM robinhood.trades
WHERE token = {token} AND (block_number, log_index) < ({b}, {l})
ORDER BY block_number DESC, log_index DESC
LIMIT 101
```

### TP3. Trade tape filtered to one trader

| | |
|---|---|
| Reads | `trades` |
| Replaces | Same statement with `AND trader = ?` |
| Expected read (ESTIMATE) | All of the token's trades in the worst case (`trader` is not in the key). |
| Notes | No frontend caller found today. Acceptable as is; see 04b. |
| Served by the code | `read_v3.rs` `tape_sql` with a trader, and a cursor on later pages. The same columns as TP1 (`TRADE_SELECT`). The limit is the page size plus one, not a fixed 200. |

```sql
SELECT block_number, log_index, block_time, tx_hash, side, token_amount_raw, quote_amount_raw, price_raw, usd_per_quote_raw
FROM robinhood.trades
WHERE token = {token} AND trader = {wallet}
ORDER BY block_number DESC, log_index DESC
LIMIT 200
```

### C1. Chart: 1-minute to 30-minute bars

| | |
|---|---|
| Reads | `candles_1m` |
| Replaces | `ladder_sql` over `candles_1s` or `candles_1m` (30-day TTL), with a fallback to raw trades |
| Expected read (ESTIMATE) | Bars requested times minutes per bar, at most. 2,000 bars of 30 minutes is at most 60,000 rows; 1,000 bars of 1 minute is at most 1,000. |
| Notes | One path for every age: no 28-day rule and no fallback. |
| Served by the code | `read_v3.rs` `candles_sql`, one builder for C1, C2, C3 and C2U. The bucket is `intDiv(toUnixTimestamp(bucket), <step>) * <step>`, not `toStartOfInterval`. Same figures. |

```sql
SELECT
    toStartOfInterval(bucket, INTERVAL 5 MINUTE) AS ts,
    argMinMerge(open)       AS open,
    max(high)               AS high,
    min(low)                AS low,
    argMaxMerge(close)      AS close,
    sum(volume_quote_raw)   AS volume_quote_raw,
    sum(volume_token_raw)   AS volume_token_raw,
    sum(volume_usd)         AS volume_usd,
    sum(trades)             AS trades,
    sum(buys)               AS buys
FROM robinhood.candles_1m
WHERE token = {token} AND quote_token = {quote}
  AND bucket >= {from} AND bucket < {to}
GROUP BY ts
ORDER BY ts
```

### C2. Chart: 1-hour to 1-day bars

| | |
|---|---|
| Reads | `candles_1h` |
| Replaces | Same ladder statement re-bucketing 1-minute bars |
| Expected read (ESTIMATE) | 2,000 daily bars is at most 48,000 rows. |
| Served by the code | `read_v3.rs` `candles_sql`. The bucket is computed with `intDiv` as in C1. The code also returns `volume_token_raw` and `buys`. |

```sql
SELECT
    toStartOfInterval(bucket, INTERVAL 1 DAY) AS ts,
    argMinMerge(open)       AS open,
    max(high)               AS high,
    min(low)                AS low,
    argMaxMerge(close)      AS close,
    sum(volume_quote_raw)   AS volume_quote_raw,
    sum(volume_usd)         AS volume_usd,
    sum(trades)             AS trades
FROM robinhood.candles_1h
WHERE token = {token} AND quote_token = {quote}
  AND bucket >= {from} AND bucket < {to}
GROUP BY ts
ORDER BY ts
```

### C2U. Chart in dollars (all quotes of the token merged)

| | |
|---|---|
| Reads | `candles_1m` |
| Replaces | Does not exist today: 'the hood API serves no unit=usd' (frontend comment) |
| Expected read (ESTIMATE) | Same as C1. |
| Notes | New capability. Product decides whether to ship it (04b). |
| Served by the code | `read_v3.rs` `candles_sql` without a quote asset. The bucket is computed with `intDiv`. The code also returns `volume_token_raw`, `trades` and `buys`. Below one minute the dollar bar is computed from `trades`: `price_raw * usd_per_quote_raw` over the trades that carry a rate (`usd_per_quote_raw > 0`). |

```sql
SELECT
    toStartOfInterval(bucket, INTERVAL 15 MINUTE) AS ts,
    argMinMerge(open_usd)   AS open_usd,
    max(high_usd)           AS high_usd,
    min(low_usd)            AS low_usd,
    argMaxMerge(close_usd)  AS close_usd,
    sum(volume_usd)         AS volume_usd
FROM robinhood.candles_1m
WHERE token = {token}
  AND bucket >= {from} AND bucket < {to}
GROUP BY ts
ORDER BY ts
```

### C3. Chart: bars finer than one minute (1, 5, 15, 30 seconds)

| | |
|---|---|
| Reads | `trades` |
| Replaces | `candles_1s` table fed by a view on every insert |
| Expected read (ESTIMATE) | The token's trades inside the window. 1,000 one-second bars is 17 minutes of one token. The per-granule min and max of `block_time` prune the rest of the token's range (HYPOTHESIS). |
| Notes | No stored 1-second table. |
| Served by the code | `read_v3.rs` `candles_sql`. The bucket is computed with `intDiv`. The code also returns `sum(token_amount_raw)`. |

```sql
SELECT
    toStartOfInterval(block_time, INTERVAL 1 SECOND)            AS ts,
    argMin(price_raw, (block_number, log_index))                AS open,
    max(price_raw)                                              AS high,
    min(price_raw)                                              AS low,
    argMax(price_raw, (block_number, log_index))                AS close,
    sum(quote_amount_raw)                                       AS volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw)        AS volume_usd,
    count()                                                     AS trades,
    countIf(side = 'buy')                                       AS buys
FROM robinhood.trades
WHERE token = {token} AND quote_token = {quote}
  AND block_time >= {from} AND block_time < {to}
GROUP BY ts
ORDER BY ts
```

### HO1. Holders tab: top 100 holders of a token

| | |
|---|---|
| Reads | `balances`, `tokens`, `pools_by_token` |
| Replaces | `holders()`: stored top 100 rows written by a snapshot of every tracked token, only for about 1,000 tracked tokens |
| Expected read (ESTIMATE) | Every (holder) row of the token: wallets that ever held it, times the number of unmerged parts that hold them. Hundreds to tens of thousands for a launchpad token. The three exclusion lists are point reads: one granule (256 rows) per part each. |
| Notes | Works for every token, not a tracked subset. Cached 5 seconds per token as today. Contracts that hold the token on behalf of others are not holders and are left out: the token's curve (`tokens.curve`), the hooks of its pools, its v2 and v3 pool contracts (the pool address is the last 20 bytes of `pool_id`), and the chain-wide contracts the API binds as `{excluded}`: the Uniswap v4 PoolManager (it holds the tokens of every v4 pool) and the Flap Portal. The zero address is never in `balances`. A zero curve or hooks value in a list is harmless for the same reason. This is the same list the indexer uses for `token_state.holders` and `top10_raw`, plus the v2 and v3 pool contracts, which the indexer does not exclude yet (see the T08 status file). |
| Served by the code | `read_v3.rs` `holders_sql`. Same exclusions; `{excluded}` is `chain_custodians()`: the v4 PoolManager and the Flap portal. `last_block` is not selected. The order is `sum(delta_raw) DESC, holder`, so equal balances keep one order. The limit is the request's, at most 100. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT holder, sum(delta_raw) AS balance_raw, max(last_block) AS last_block
FROM robinhood.balances
WHERE token = {token}
  AND holder NOT IN ({excluded})
  AND holder NOT IN (SELECT curve FROM robinhood.tokens WHERE token = {token})
  AND holder NOT IN (SELECT hooks FROM robinhood.pools_by_token WHERE token = {token})
  AND holder NOT IN
  (
      SELECT toFixedString(substring(pool_id, 13, 20), 20)
      FROM robinhood.pools_by_token
      WHERE token = {token} AND kind IN ('v2', 'v3')
  )
GROUP BY holder
HAVING balance_raw > 0
ORDER BY balance_raw DESC
LIMIT 100
```

### HO2. Holders tab: buy and sell totals of the listed holders

| | |
|---|---|
| Reads | `token_trader_stats` |
| Replaces | Inside `holders()`: an aggregate over the token's ENTIRE trade history per request |
| Expected read (ESTIMATE) | Up to 100 key lookups inside the token's range: at most one granule each per part. |
| Served by the code | `read_v3.rs` `trader_stats_sql`. Same, plus `min(first_time)` and `max(last_time)`. |

```sql
SELECT trader,
       sum(buys) AS buy_count, sum(sells) AS sell_count,
       sum(bought_token_raw) AS bought_raw, sum(sold_token_raw) AS sold_raw,
       sum(spent_quote_raw) AS spent_raw, sum(received_quote_raw) AS received_raw,
       sum(spent_usd) AS spent_usd_total, sum(received_usd) AS received_usd_total
FROM robinhood.token_trader_stats
WHERE token = {token} AND quote_token = {quote} AND trader IN ({wallets})
GROUP BY trader
```

### EB1. Early buyers tab: the first 100 distinct buyers of a token

| | |
|---|---|
| Reads | `trades` |
| Replaces | Does not exist on this chain today (new, product decision 7) |
| Expected read (ESTIMATE) | The first 2,000 buys of the token in chain order: the start of the token's range, so a few granules (512 rows each) per part that holds its early trades. Bounded whatever the token's size. |
| Notes | The answer for a token never changes once 100 distinct buyers exist, so the API caches it without expiry from then on. If 2,000 buys hold fewer than 100 distinct wallets, the tab shows what there is. Each buyer's totals come from HO2 and current holding from EB2. Cohort flags from CM1. |
| Served by the code | `read_v3.rs` `early_buyers_sql`, route `/terminal/{t}/early-buyers`. Same text (2,000 first buys read, 100 buyers kept), plus the `quote_token` of each first buy. |

```sql
SELECT trader, block_number AS first_block, log_index AS first_log_index, block_time AS first_time,
       token_amount_raw AS first_token_amount_raw, quote_amount_raw AS first_quote_amount_raw,
       price_raw AS first_price_raw, usd_per_quote_raw AS first_usd_per_quote_raw, tx_hash AS first_tx
FROM
(
    SELECT trader, block_number, log_index, block_time, token_amount_raw, quote_amount_raw,
           price_raw, usd_per_quote_raw, tx_hash
    FROM robinhood.trades
    WHERE token = {token} AND side = 'buy'
    ORDER BY block_number ASC, log_index ASC
    LIMIT 2000
)
ORDER BY block_number ASC, log_index ASC
LIMIT 1 BY trader
LIMIT 100
```

### EB2. Current balance of a given set of wallets in a token (early buyers, top traders)

| | |
|---|---|
| Reads | `balances` |
| Replaces | RPC `balanceOf` batches today for some panels; stored top 100 for others |
| Expected read (ESTIMATE) | Up to 100 key lookups inside the token's range: at most one granule (1,024 rows) each per part. |
| Served by the code | `read_v3.rs` `balances_sql`. Same. |

```sql
SELECT holder, sum(delta_raw) AS balance_raw
FROM robinhood.balances
WHERE token = {token} AND holder IN ({wallets})
GROUP BY holder
```

### TT1. Top traders tab: ranked by realized profit

| | |
|---|---|
| Reads | `token_trader_stats` |
| Replaces | `trader_agg_projection` over `trader_daily` (90-day TTL) or over raw trades, plus 6 to 8 helper statements |
| Expected read (ESTIMATE) | One row per trader of the token, times unmerged parts. A token with 10,000 traders reads about 10,000 to 30,000 rows. |
| Notes | Same average-cost formula as today. Lifetime, not 90 days. One statement plus T1 and T2 (already cached), not 7 to 9. |
| Served by the code | `read_v3.rs` `top_traders_sql`. Same profit expression. The order is `realized_pnl_quote_raw DESC, trader`. The limit is the request's, at most 200, not 50. |

```sql
SELECT
    trader,
    sum(buys) AS buy_count, sum(sells) AS sell_count,
    sum(bought_token_raw) AS bought_raw, sum(sold_token_raw) AS sold_raw,
    sum(spent_quote_raw) AS spent_raw, sum(received_quote_raw) AS received_raw,
    sum(spent_usd) AS spent_usd_total, sum(received_usd) AS received_usd_total,
    min(first_time) AS first_time, max(last_time) AS last_time,
    if(bought_raw > 0,
       toFloat64(received_raw)
         - (toFloat64(spent_raw) / toFloat64(bought_raw))
           * toFloat64(least(sold_raw, bought_raw)),
       toFloat64(received_raw)) AS realized_pnl_quote_raw
FROM robinhood.token_trader_stats
WHERE token = {token} AND quote_token = {quote}
GROUP BY trader
ORDER BY realized_pnl_quote_raw DESC
LIMIT 50
```

### D1. Dev tokens panel: a creator's launches

| | |
|---|---|
| Reads | `tokens_by_creator` |
| Replaces | Three statements that each aggregate every token on the chain, then the board statement for up to 100 tokens |
| Expected read (ESTIMATE) | The creator's rows only: one granule (256 rows) per part. |
| Notes | The total is `uniqExact(token)` over the same range. The state of the 30 tokens is D2. `launch_time` (migration 0007) is copied from `tokens`; 0 means the row was copied before the column existed and the back-fill has not run, and the API then shows no date. |
| Served by the code | `read_v3.rs` `creator_tokens_sql`. It selects `token`, `launch_block` and `launch_time`, not `launchpad`. The limit is the request's, at most 100, not 30. A second statement, `creator_total_sql`, counts the creator's launches: `SELECT uniqExact(token) FROM tokens_by_creator WHERE creator = {creator}`. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT token, launch_block, launch_time, launchpad
FROM robinhood.tokens_by_creator
WHERE creator = {creator}
ORDER BY launch_block DESC, token, ver DESC
LIMIT 1 BY token
LIMIT 30
```

### D2. State for a set of tokens (dev tokens, watch lists)

| | |
|---|---|
| Reads | `token_state` |
| Replaces | `pulse_tokens` batch: the board statement with `token IN ?` on every scan |
| Expected read (ESTIMATE) | One granule (256 rows) per token per part. |
| Notes | FIX9: the code's D2 (`read_v3.rs` `DEV_STATE_SELECT`) reads these nine columns: what a dev tokens row shows. `last_trade_time` is not shown and was dropped; `quote_token` and `volume_quote_raw` are needed by the valuation. 100 tokens of the busiest creator on the loaded chain: 30 ms against 137 ms for the whole state row (review/FIX9-slow-queries.md). |
| Served by the code | `read_v3.rs` `states_sql` with `DEV_STATE_SELECT`. Same nine columns, filter, order and limit. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT token, quote_token, graduated, last_price_raw, last_usd_per_quote_raw, ath_price_usd_raw, volume_usd, volume_quote_raw, supply_raw
FROM robinhood.token_state
WHERE token IN ({tokens})
ORDER BY token, version DESC
LIMIT 1 BY token
```

### S1. Search by symbol or name prefix

| | |
|---|---|
| Reads | `token_meta`, `tokens` |
| Replaces | `search_sql`: argMax over every token row, then a prefix filter |
| Expected read (ESTIMATE) | Two narrow columns of every token, twice (once for the names, once to restrict the registry read), plus three columns of `tokens` for the matching tokens only. NOT MEASURED in this form. The single scan it extends was measured as compute only: 33 to 35 ms at 1 million tokens, 158 to 199 ms at 5 million (`evidence/phase4/validation/search_scan_microbench.txt`). |
| Notes | An exact symbol match first, then the newest launch first: the order today's search uses. The tie-break is the launch POSITION (`launch_block`, `launch_log_index`), which only `tokens` has; the old statement ordered by the metadata write version, which says when the worker last wrote the row, not when the token launched. The last key (`token`) makes the order total. A token with a metadata row and no registry row is not returned. Launch time, launchpad and graduation of the 20 hits come from S3. Still O(tokens), on purpose, because it is narrow columns and the API caches each query for 2 seconds. Above about 5 million tokens, add a copy sorted by `symbol_lc` (04h, workload W8). |
| Served by the code | `read_v3.rs` `search_sql`. Same joins and order. `image_key` and `launch_log_index` are not returned (the second still orders the hits). The prefix is sent as `unhex('<hex of the lowercase text>')`. The limit is the request's, at most 50, not 20. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT m.token AS token, m.name AS name, m.symbol AS symbol, m.image_key AS image_key, m.image_uri AS image_uri,
       t.launch_block AS launch_block, t.launch_log_index AS launch_log_index
FROM
(
    SELECT token, name, symbol, image_key, image_uri, symbol_lc
    FROM robinhood.token_meta
    WHERE startsWith(symbol_lc, {prefix}) OR startsWith(name_lc, {prefix})
    ORDER BY token, ver DESC
    LIMIT 1 BY token
) AS m
INNER JOIN
(
    SELECT token, launch_block, launch_log_index
    FROM robinhood.tokens
    WHERE token IN
    (
        SELECT token
        FROM robinhood.token_meta
        WHERE startsWith(symbol_lc, {prefix}) OR startsWith(name_lc, {prefix})
    )
    ORDER BY token, ver DESC
    LIMIT 1 BY token
) AS t ON t.token = m.token
ORDER BY m.symbol_lc = {prefix} DESC, t.launch_block DESC, t.launch_log_index DESC, m.token
LIMIT 20
```

### S3. Search: launch fields and graduation of the hits (batched)

| | |
|---|---|
| Reads | `tokens`, `token_state` |
| Replaces | Inside `search_sql` and `search_by_address_sql`: `launch_block`, `launch_time` and `graduated` of the same `tokens` row |
| Expected read (ESTIMATE) | One granule (256 rows) per token per part, in each of the two tables: at most 20 tokens per search. |
| Notes | One read for all hits of S1, or for the one hit of S2. `state_known` = 0 means the token has no state row yet; `graduated` is then 0 because nothing was read, and the API must not present it as a fact. Launch facts never change, so the API may cache them per token and ask only for graduation. |
| Served by the code | `read_v3.rs` `search_facts_sql`. Same joins. It selects `token`, `launch_block`, `launch_time`, `state_known` and `graduated`. `launch_log_index`, `launchpad` and `asset_kind` are not read. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT t.token AS token, t.launch_block AS launch_block, t.launch_log_index AS launch_log_index,
       t.launch_time AS launch_time, t.launchpad AS launchpad, t.asset_kind AS asset_kind,
       s.state_known AS state_known, s.graduated AS graduated
FROM
(
    SELECT token, launch_block, launch_log_index, launch_time, launchpad, asset_kind
    FROM robinhood.tokens
    WHERE token IN ({tokens})
    ORDER BY token, ver DESC
    LIMIT 1 BY token
) AS t
LEFT JOIN
(
    SELECT token, graduated, toUInt8(1) AS state_known
    FROM robinhood.token_state
    WHERE token IN ({tokens})
    ORDER BY token, version DESC
    LIMIT 1 BY token
) AS s ON s.token = t.token
```

### S2. Search by address

| | |
|---|---|
| Reads | `token_meta` |
| Replaces | `search_by_address_sql` |
| Expected read (ESTIMATE) | One granule per part. |
| Notes | Launch fields and graduation come from S3. A token with no metadata row is not found here: the API then falls back to T1, so a token the enrichment worker has not reached yet still opens by address. |
| Served by the code | NO STATEMENT OF ITS OWN. A search by address reads the token's metadata with B2 (`read_v3.rs` `search`, the `Address` arm) and then S3. |

```sql
SELECT token, name, symbol, image_key
FROM robinhood.token_meta
WHERE token = {token}
ORDER BY ver DESC
LIMIT 1
```

### CM1. Cohort members of a token (flags on the tape, holders tab, top traders, chart marks)

| | |
|---|---|
| Reads | `cohort_members` |
| Replaces | `WALLET_COHORTS_CTE` joined inside four different statements; Pons V2 only |
| Expected read (ESTIMATE) | The token's member rows: tens to hundreds, plus one granule (1,024 rows) per part. |
| Notes | Fetched once per token and cached by the API for a few seconds. The API sets the sniper, bundler and insider flags on tape rows, holders and traders by matching wallets in memory, so no other statement joins this table. `token_state` says whether each cohort is known for the token. |
| Served by the code | `read_v3.rs` `cohorts_sql`. It selects `wallet` and `cohort` only. |

```sql
SELECT wallet, cohort, detector, first_block
FROM robinhood.cohort_members FINAL
WHERE token = {token} AND is_member = 1
```

### M1. Chart marks: trades of the creator and of cohort members, bucketed

| | |
|---|---|
| Reads | `trades` |
| Replaces | `marks_sql`: `trades FINAL` joined to wallet cohorts |
| Expected read (ESTIMATE) | The token's trades in the chart window. |
| Notes | `{bucket_secs}` is the chart's bar width in seconds (the API's `bucket_secs`, 60 by default); it was fixed at one minute. `{wallets}` is the creator plus the members from CM1. The statement groups by wallet; the API regroups by kind (dev, sniper, bundler, insider), and a wallet in two cohorts counts under both, as the old `arrayJoin` did. The three largest trades of a kind in a bucket are among the three largest of each of its wallets, so the API's regrouping loses nothing. |
| Served by the code | `read_v3.rs` `marks_sql`. The bucket is computed with `intDiv`. `sells` is not selected (it is the count minus the buys). Each of the top 3 trades of a group is one text: time, side, transaction, raw quote amount, quote asset and rate; they are ranked by dollar value, then by raw quote amount. The order is `bucket_ts, trader` and a `LIMIT` the caller passes bounds the answer. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT
    toStartOfInterval(block_time, INTERVAL {bucket_secs} SECOND) AS bucket_ts,
    trader,
    count() AS cnt, countIf(side = 'buy') AS buys, countIf(side = 'sell') AS sells,
    arraySlice(arrayReverseSort(groupArray((toFloat64(quote_amount_raw) * usd_per_quote_raw, toUnixTimestamp(block_time), side, tx_hash))), 1, 3) AS top
FROM robinhood.trades
WHERE token = {token} AND trader IN ({wallets})
  AND block_time >= {from} AND block_time < {to}
GROUP BY bucket_ts, trader
ORDER BY bucket_ts
```

### P1. Trading path: one pool by id

| | |
|---|---|
| Reads | `pools` |
| Replaces | `POOL_BY_ID_SQL` |
| Expected read (ESTIMATE) | One granule (256 rows) per part. |
| Served by the code | `crates/st-evm-core/src/robinhood_sql.rs` (the trading path). Not re-read by task W3. |

```sql
SELECT pool_id, kind, token, quote_token, currency0, currency1, fee, tick_spacing, hooks, venue
FROM robinhood.pools
WHERE pool_id = {pool}
ORDER BY ver DESC
LIMIT 1
```

### P2. Trading path: pools of a token

| | |
|---|---|
| Reads | `pools_by_token` |
| Replaces | `POOLS_OF_TOKEN_SQL`: scans the chain's pools because the table is sorted by pool id (code comment) |
| Expected read (ESTIMATE) | One granule (256 rows) per part. |
| Notes | The 'more than 8 pools means refuse' rule stays in the application. |
| Served by the code | `crates/st-evm-core/src/robinhood_sql.rs` `POOLS_OF_TOKEN_SQL` (the trading path). Not re-read by task W3. |

```sql
SELECT pool_id, kind, currency0, currency1, fee, tick_spacing, hooks, quote_token, venue
FROM robinhood.pools_by_token
WHERE token = {token} AND kind = 'v4'
ORDER BY pool_id, ver DESC
LIMIT 1 BY pool_id
LIMIT 9
```

### P3. Trading path: listing facts (venue, curve, graduated)

| | |
|---|---|
| Reads | `token_state` |
| Replaces | `LISTING_SQL`: reads `graduated_block > 0`, which no writer ever sets (VERIFIED in code) |
| Expected read (ESTIMATE) | One granule per part. |
| Notes | Together with T1 (launchpad, curve, quote). `as_of_block` lets the trading path refuse when the state is stale. |
| Served by the code | `crates/st-evm-core/src/robinhood_sql.rs` `STATE_SQL` (the trading path). Not re-read by task W3. |

```sql
SELECT token, graduated, graduated_block, graduation_market, as_of_block
FROM robinhood.token_state
WHERE token = {token}
ORDER BY version DESC
LIMIT 1
```

### QR1. Current dollar rate of every quote asset

| | |
|---|---|
| Reads | `quote_prices_1m` |
| Replaces | In-memory rates refreshed every 30 seconds in two processes |
| Expected read (ESTIMATE) | 58 assets times 15 minutes: under 1,000 rows. |
| Notes | Loaded by the API once a minute. |
| Served by the code | `read_v3.rs` `RATES_SQL`. Same. The API reads the asset list beside it with QA1. |

```sql
SELECT quote_token, argMax(usd_per_unit, minute) AS usd_per_unit, max(minute) AS as_of
FROM robinhood.quote_prices_1m
WHERE minute >= now() - INTERVAL 15 MINUTE
GROUP BY quote_token
```

### QA1. The quote assets: address, symbol, decimals, how the dollar rate is found

| | |
|---|---|
| Reads | `quote_assets` |
| Replaces | The compiled list `verified_quotes.rs` |
| Expected read (ESTIMATE) | The whole table: one row per quote asset, 58 seeded by migration 0005 (the count in the migration file). |
| Notes | Loaded by the API with QR1 and held for 60 seconds (`RATES_TTL`). The decimals here scale every quote amount; a quote asset without a row has no decimals and its amounts are served as `null`. |
| Served by the code | `read_v3.rs` `QUOTE_ASSETS_SQL`. The text printed here is the code's. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT hex(address) AS j_address, symbol, decimals, toString(usd_method) AS j_usd_method
FROM robinhood.quote_assets FINAL
```

### K1. Restart: where did the fold stop

| | |
|---|---|
| Reads | `checkpoints` |
| Replaces | `read_cursors` (read-modify-write of one row) |
| Expected read (ESTIMATE) | The last granule. |
| Notes | Two rows can share a `seq`: the replay's row for the archive's last block, and the row `scripts/hood/replay_archive.sh` adds with that block's real hash. The newer one wins, so the order has `written_at DESC` after `seq DESC` (changed 2026-11-28, task W3: the statement printed here before had `seq DESC` only). |
| Served by the code | `foldv3/run.rs` (the fold's start) runs this text. `read_v3.rs` `CHECKPOINT_SQL` (route `/terminal/{t}/status`) and the enrichment worker (`foldv3/enrich.rs`) run the same filter and order and select `block_number` (the worker also `written_at`). |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT block_number, block_hash, fork_epoch
FROM robinhood.checkpoints
WHERE lane = 'ingest'
ORDER BY seq DESC, written_at DESC
LIMIT 1
```

### K2. Restart: state of the active tokens

| | |
|---|---|
| Reads | `token_board` |
| Replaces | Boot reads Q1 to Q19 of the existing indexer (insert-once seed, media read-back, cohort read-back, 5,000 newest launches) |
| Expected read (ESTIMATE) | The active set, once per restart. |
| Notes | A token outside the active set is loaded by T2 the first time it has an event again. |
| Served by the code | `foldv3/fold.rs` (the boot read of the active set). Not re-read by task W3. |

```sql
SELECT *
FROM robinhood.token_board FINAL
WHERE last_activity_time >= now() - INTERVAL 7 DAY
```

### K3. Restart or first touch: the holder ledger of one token

| | |
|---|---|
| Reads | `balances` |
| Replaces | Catch-up replay of every Transfer of the token from its launch block over RPC |
| Expected read (ESTIMATE) | The token's holder rows, once per token per activation. |
| Notes | Replaces a replay of history with one read of state. |

```sql
SELECT holder, sum(delta_raw) AS balance_raw
FROM robinhood.balances
WHERE token = {token}
GROUP BY holder
HAVING balance_raw != 0
```

### K4. Audit: rows written per table in a block range

| | |
|---|---|
| Reads | `ingest_log` |
| Replaces | None |
| Expected read (ESTIMATE) | A key range. |

```sql
SELECT table_name, sum(rows) AS rows
FROM robinhood.ingest_log
WHERE window_start >= {b} AND window_start < {b} + 100000
GROUP BY table_name
```

### K5. Audit: recount one token's state from its trades

| | |
|---|---|
| Reads | `trades` |
| Replaces | None |
| Expected read (ESTIMATE) | All trades of one token. |
| Notes | Run by a low-rate sampler, not on a user path. This is the only place history is re-read, and it is one token at a time. |

```sql
SELECT count() AS trades, countIf(side = 'buy') AS buys,
       sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
       max(price_raw) AS ath_price_raw,
       argMax(price_raw, (block_number, log_index)) AS last_price_raw
FROM robinhood.trades
WHERE token = {token}
```

### K6. Restart: the hashes of the newest blocks (the hash ring)

| | |
|---|---|
| Reads | `blocks` |
| Replaces | None: the old indexer kept no block hashes |
| Expected read (ESTIMATE) | The last granule (8,192 rows) of the newest part: the read is in key order and stops after 64 rows. |
| Notes | `foldv3/run.rs`, at boot. The ring is what a reorganisation check compares against. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT toString(number) AS j_n, hex(hash) AS j_h
FROM robinhood.blocks
ORDER BY number DESC
LIMIT 64
```

### K7. Restart: the token registry (whole table)

| | |
|---|---|
| Reads | `tokens` |
| Replaces | Boot reads of the old indexer: newest 5,000 launches, launches by curve |
| Expected read (ESTIMATE) | Every row of `tokens`, once per restart: 2,213,827 tokens on the loaded chain (MEASURED, 05 section 16). Time and memory of this read are NOT MEASURED. |
| Notes | `foldv3/fold.rs` `load_boot`, read as a stream (one row at a time). `launch_log_index` tells a launch seen again in a retried window from a second launch event; `launch_time` was added by T08 so the fold can copy it into every state row. FINAL here is on a table read once per restart, not on a user path. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT hex(token) AS j_token, toString(launch_block) AS j_lb, launch_log_index,
       toUnixTimestamp(launch_time) AS j_lt,
       hex(curve) AS j_curve, hex(quote_token) AS j_quote, launchpad, hex(creator) AS j_creator,
       toUInt8(asset_kind) AS asset_kind, toUInt8(launch_kind) AS launch_kind,
       toString(graduation_threshold_raw) AS j_thr
FROM robinhood.tokens FINAL
```

### K8. Restart: the pool registry (whole table)

| | |
|---|---|
| Reads | `pools` |
| Replaces | Boot read of the old pool lane: pool by id on a cache miss |
| Expected read (ESTIMATE) | Every row of `pools`, once per restart: 1,772,838 pools on the loaded chain (MEASURED, 05 section 16). Time and memory of this read, sort included, are NOT MEASURED. |
| Notes | `foldv3/fold.rs` `load_boot`, read as a stream. Creation order matters: a token's main pool is the first one seen. The creation position tells a pool creation seen again in a retried window from a second one. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT hex(pool_id) AS j_id, toUInt8(kind) AS kind, hex(currency0) AS j_c0,
       hex(currency1) AS j_c1, hex(hooks) AS j_hooks, hex(token) AS j_token,
       hex(quote_token) AS j_quote, venue, toString(init_block) AS j_ib, init_log_index
FROM robinhood.pools FINAL
ORDER BY init_block, init_log_index
```

### K9. Restart: the newest on-chain rate of every quote asset

| | |
|---|---|
| Reads | `quote_prices_1m` |
| Replaces | In-memory rate refreshers (both old binaries), every 30 seconds |
| Expected read (ESTIMATE) | At most 7 days of minutes per asset, up to 10,080 rows each (ESTIMATE from one row per asset per minute). NOT MEASURED. Until 2026-11-25 it had no time bound and read the whole table at every boot (review finding F23). |
| Notes | `foldv3/quotes.rs` `rate_seed_sql`, run by `Fold::seed_rates_before` when the first window of a newly booted fold is settled, so the first trade after a restart is priced. `{to}` is the start of the minute of that window's first block, `{from}` is 7 days before it (`RATE_SEED_LOOKBACK_SECS`). Only minutes strictly before the window are read: a retried window must not be seeded from a minute its own first attempt closed (review finding F06). Not QR1: QR1 reads the last 15 minutes and every source; this reads 7 days and only measured rates, so a quote that last traded days ago still gets its last rate. Since task W5 the boot also reads, below the window only, `blocks` (number and time of at most 50,000 blocks), the v3 `Swap` logs of the quote pools from `raw_logs`, and the first trade of each quote asset and minute from `trades` (`quotes::reopen_lookups_sql`), to rebuild the rate minutes that were open at the stop (`run::reopen_rates`, doc 06); the seed's `{to}` is then the first rebuilt minute. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT hex(quote_token) AS j_q, toUnixTimestamp(max(minute)) AS j_m,
       argMax(usd_per_unit, minute) AS usd_per_unit
FROM robinhood.quote_prices_1m
WHERE source = 'onchain' AND minute >= {from} AND minute < {to}
GROUP BY quote_token
```

### K10. Restart: did the window in doubt already write its balances

| | |
|---|---|
| Reads | `ingest_log` |
| Replaces | None |
| Expected read (ESTIMATE) | One key lookup: `(window_start, table_name)` is the sort key, so one granule (8,192 rows) per part. |
| Notes | `foldv3/run.rs` `settle_window_in_doubt`, before the first window after a boot: `{b}` is that window's first block and `{epoch}` the fork epoch. A row means an earlier attempt stored the window's balances, so the fold reads its ledgers from `balances` and does not add the window's transfers a second time. This replaced the count over the whole `balances` table (`WHERE last_block >= ...`) that the audit listed as the late-balances check; that statement is no longer in the code. |
| Checked | Offline only (names, tables, placeholders). NOT yet type-checked or run on a server |

```sql
SELECT toString(window_end) AS j_e
FROM robinhood.ingest_log
WHERE window_start = {b} AND table_name = 'balances' AND fork_epoch = {epoch}
```


---

## 3. Per open token tab, per minute

Counting statements the frontend's poll intervals cause, before API caches (CODE for the intervals):

| | Today | Proposed |
|---|---|---|
| 4-second poll (15 times a minute) | 5 statements each = 75 | 3 each = 45 |
| 15-second poll (4 times a minute) | 10 to 12 each = 44 | 3 each = 12 |
| 60-second poll | 7 to 9 | 2 |
| Total a minute | about 125 | about 59 |
| Largest single read | The token's whole trade history, several times | The token's holders or traders, once each per 15 s |

The count roughly halves. The bigger change is what each statement reads: a bounded number of rows that does not grow with the token's age.

---

## 4. Write statements

The fold issues these once per 20-block window. Each INSERT carries its own token.

```sql
-- settings on every insert of the fold
SET insert_deduplication_token = 'trades:121480000-121480019:0'; -- '<table>:<window start>-<window end>:<fork epoch>'
SET deduplicate_blocks_in_dependent_materialized_views = 1;

INSERT INTO robinhood.blocks            (number, block_time, hash, tx_count, log_count, gas_used, base_fee_wei, l1_block_number) VALUES ...;
INSERT INTO robinhood.raw_transactions  (...) VALUES ...;
INSERT INTO robinhood.raw_logs          (...) VALUES ...;
INSERT INTO robinhood.tokens            (...) VALUES ...;      -- only launches in the window
INSERT INTO robinhood.pools             (...) VALUES ...;      -- only pools created in the window
INSERT INTO robinhood.quote_prices_1m   (...) VALUES ...;      -- minutes that closed in the window
INSERT INTO robinhood.token_events      (...) VALUES ...;
INSERT INTO robinhood.trades            (...) VALUES ...;      -- feeds candles_1m, candles_1h, token_trader_stats
INSERT INTO robinhood.balances          (token, holder, delta_raw, last_block, transfers) VALUES ...;   -- one row per (token, holder) touched
INSERT INTO robinhood.token_state       (...) VALUES ...;      -- one row per token touched; feeds token_board
INSERT INTO robinhood.ingest_log        (window_start, window_end, fork_epoch, table_name, rows, written_at) VALUES ...;
INSERT INTO robinhood.checkpoints       (lane, seq, block_number, block_hash, fork_epoch, written_at) VALUES ('ingest', 121480019, 121480019, ..., 0, now64(3));
```

Twelve inserts per window, about 6 a second. For comparison, the Solana wallet tracker alone makes 88,395 inserts a day into one table (MEASURED): about 1 a second.

---

## 5. Repair and maintenance statements

None of these runs in normal operation. They are listed so that every correction has a written, bounded statement (04c sections 6 and 7).

### 5.1 Reorganisation from block W (window start)

```sql
-- 1. balances: insert the opposite of what the removed windows added (the column is signed)
INSERT INTO robinhood.balances (token, holder, delta_raw, last_block, transfers)
SELECT token, holder, -delta, 0, 0 FROM <deltas recomputed by the fold from raw_logs WHERE block_number >= W>;

-- 2. bars: remove the buckets the removed trades touched
ALTER TABLE robinhood.candles_1m DELETE WHERE token IN (<tokens traded at or after W>) AND bucket >= toStartOfMinute(<time of W>);
ALTER TABLE robinhood.candles_1h DELETE WHERE token IN (<same>) AND bucket >= toStartOfHour(<time of W>);
-- trader totals: remove the affected tokens whole; they are refilled from trades in step 6
ALTER TABLE robinhood.token_trader_stats DELETE WHERE token IN (<same>);

-- 3. events and raw
DELETE FROM robinhood.trades           WHERE block_number >= W;
DELETE FROM robinhood.token_events     WHERE block_number >= W;
DELETE FROM robinhood.raw_logs         WHERE block_number >= W;
DELETE FROM robinhood.raw_transactions WHERE block_number >= W;
DELETE FROM robinhood.blocks           WHERE number >= W;

-- 4. the fold re-reads from W with fork_epoch + 1; views refill bars and totals
-- 5. bars of the affected tokens for the part of the first bucket before W
INSERT INTO robinhood.candles_1m <the view's SELECT> WHERE token IN (<tokens>) AND block_time >= toStartOfMinute(<time of W>) AND block_number < W;
-- 6. trader totals of the affected tokens, from their trades below W (rows at or after W arrive through the view)
INSERT INTO robinhood.token_trader_stats <the view's SELECT> WHERE token IN (<tokens>) AND block_number < W;
```

Step 6 reads the whole trade history of the tokens that traded in the removed blocks. That is the cost of a reorganisation, paid only by those tokens.

### 5.2 Rebuild the bars or totals of one token

```sql
ALTER TABLE robinhood.candles_1m DELETE WHERE token = {token};
INSERT INTO robinhood.candles_1m <the view's SELECT with: WHERE token = {token}>;
```

Reads one token's trades. Never the table.

### 5.3 Close a month

```sql
OPTIMIZE TABLE robinhood.trades     PARTITION 202610 FINAL;   -- once, a few days after the month ends
OPTIMIZE TABLE robinhood.candles_1m PARTITION 202610 FINAL;
```

This is what keeps a closed month at one part. It rewrites one month once (about 6 to 10 GB for `trades`, ESTIMATE).

### 5.4 Export a raw folder, then drop it

```sql
INSERT INTO FUNCTION azureBlobStorage('<connection>', 'hood-backfill', 'v1/logs/121/part-0.parquet', 'Parquet')
SELECT * FROM robinhood.raw_logs WHERE intDiv(block_number, 1000000) = 121 ORDER BY block_number, log_index;

-- verify: count and checksum from the file must equal the table's
SELECT count(), sum(cityHash64(block_number, log_index)) FROM azureBlobStorage('<connection>', 'hood-backfill', 'v1/logs/121/*.parquet', 'Parquet');
SELECT count(), sum(cityHash64(block_number, log_index)) FROM robinhood.raw_logs WHERE intDiv(block_number, 1000000) = 121;

INSERT INTO robinhood.archive_exports VALUES (121, 'logs', <rows>, <bytes>, <checksum>, 1, now());
ALTER TABLE robinhood.raw_logs DROP PARTITION 121;      -- only after verified = 1
```

The column mapping to the archive's existing layout (big-endian binary values) is the reverse of the handoff's conversion rules and is an implementation detail.

### 5.5 History load

Not SQL. The fold reads the archive in block order and issues the section 4 inserts with 100,000-block windows (04c section 8). `blocks` alone is loaded directly:

```sql
INSERT INTO robinhood.blocks
SELECT number, toDateTime(reinterpretAsUInt64(reverse(timestamp))), hash, 0, 0,
       reinterpretAsUInt64(reverse(gas_used)), reinterpretAsUInt64(reverse(base_fee_per_gas)), 0
FROM azureBlobStorage('<connection>', 'hood-backfill', 'v1/blocks/*/*.parquet', 'Parquet');
```

(`tx_count`, `log_count` and `l1_block_number` are not in the archive's block files. They are filled by the fold for new blocks and left 0 for history unless counted from the transaction and log files.)
