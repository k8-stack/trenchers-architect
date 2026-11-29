# QUERY WORKLOAD AUDIT

| Field | Value |
|---|---|
| Purpose | Every ClickHouse read that serves Base (reader, SQL, tables, access pattern, cost, frequency), and the defects in them |
| Summary | Base inherits the old Robinhood reader byte for byte (`read.rs` md5 is identical on `origin/Base` and `origin/robinhood`). The board scans whole tables on every refresh, the token header re-aggregates a token's whole life on every 4 s poll, and 10 of about 120 statements a minute per open tab scan the whole `tokens` table. `chain` is in every filter and leads every sort key. No Base data exists on any reachable ClickHouse, so costs are MEASURED on Robinhood data held in `pulse_evm` (a proxy) and scaled by ESTIMATE |
| Status | COMPLETE (read side). Open: Base cardinalities, `windows` and `/tokens/{t}` not replayed |
| Owner session | Phase 1 audit, reader side |
| Last updated | 2026-11-25 |
| Sources | `origin/Base` @ 281b81d25a: `crates/st-indexerd-evm/src/read.rs`, `candles.rs`, `http_server.rs`, `bin/evm_api.rs`; `crates/st-api/src/hood/adapters.rs`; `migrations/clickhouse/0051..0197_pulse_evm_*`; testing cluster `clickhouse-evm-0` (ns ft-1), read-only SELECTs, query ids `baseaudit_*`; Robinhood docs 04a, 04e, Q01, phase6 audit |
| Open questions | See section 9 |
| Next actions | Phase 2: load a Base sample into `base_scratch`, rerun section 5 statements on it; decide the fate of `windows` and `/tokens/{t}` in QUERY_DESIGN |

## 1. The answer

1. The Base read path is the old Robinhood design. Nothing in `read.rs` was changed for Base (only `http_server.rs`: 14 lines, `config.rs`, `quote_usd.rs`, `verified_quotes.rs`).
2. `chain` is the first filter in every reader statement I read and the first key of every table's ORDER BY. No query is missing it. This is the one thing that is right.
3. Four statements are structurally wrong for Base volume: the board (`/pulse`, `/board`), the token header (`pulse_token`), the holders panel's trade join, and the top-traders fallback. Two more scan the whole `tokens` table per call: `dev_tokens` and `search`.
4. Under the code's own limits the board cannot run at Base scale: `max_execution_time=10` and `max_rows_to_read=200,000,000` (`read.rs:67-87`).
5. The candle ladder (`candles_1s`, `candles_1m`) and `trader_daily` are read only when a `derived_populated` marker exists. On the test cluster all three tables are empty, so every chart read takes the slow `trades` fallback.

## 2. What was measured, and what was not

| Item | Value |
|---|---|
| Base data on any ClickHouse I can reach | NONE. `pulse_evm` on `clickhouse-evm-0` holds only `chain='robinhood'`: 8,309,413 trades, 194,203 tokens, 2,544,472 holder rows, 2026-09-08 to 2026-11-06 (MEASURED) |
| Other databases there | `robinhood` (34.5 M rows), `robinhood_raw` (6.16 B rows). No `base*` database |
| Production / ops MCP | `trenchers-ops-ro` failed to connect (HTTP 401, token invalid). No production `query_log` was read |
| Live Base traffic | None exists. Frequencies are ESTIMATE from frontend poll constants (section 6) |
| Method | I cut each SQL string out of `read.rs` at `origin/Base`, bound the parameters, set `now()` to the data end for the 7 day window, and ran it as `SELECT ... FORMAT Null` with the code's limits (4 threads, 1.5 GB group-by spill). Cost comes from `system.query_log` (rows, bytes, memory, parts, marks) |
| Caveat on time | The server ran 8 heavy `INSERT SELECT` jobs into `robinhood_raw` (load average 66). All durations are inflated. Rows, bytes, parts and marks do not depend on load |
| Proxy limit | The busiest Robinhood token in `pulse_evm` has only 6,333 trades. Base heavy tokens will be far larger. Per-token numbers below are floors |
| Schema gap | `pulse_evm.tokens` on the cluster lacks `launchpad`, `progress_*` (migrations 0196, 0197). The Base SQL fails there with Code 47 (MEASURED). I replaced those columns with constants for the replay |

## 3. Tables the reader touches (ORDER BY from migrations)

| Table | Engine, partition | ORDER BY | Migration |
|---|---|---|---|
| `trades` | ReplacingMergeTree(ver), `toYYYYMMDD(block_time)` | `(chain, token, block_number, tx_hash, log_index)` | 0051 (+0054, 0190) |
| `tokens` | RMT(ver), none | `(chain, token)` | 0052 (+0057, 0068, 0071, 0196, 0197) |
| `holders` | RMT(ver), none | `(chain, token, holder)` | 0055 |
| `token_holders` | RMT(ver), none | `(chain, token)` | 0056 (+0069) |
| `wallet_cohorts` | RMT(ver), none | `(chain, token, wallet)` | 0070 |
| `image_mirror` | RMT(ver), none | `(chain, token)` | 0066 |
| `quote_assets` | RMT(ver) | `(chain, address)` | 0067 |
| `pools` | RMT(ver), none | `(chain, pool_id)` | 0193 |
| `candles_1s`, `candles_1m` | AggregatingMT, `toYYYYMMDD(ts)`, TTL 30 d | `(chain, token, ts)` | 0058, 0060 (MVs 0059, 0061) |
| `trader_daily` | AggregatingMT, `toYYYYMM(day)`, TTL 90 d | `(chain, token, trader, day)` | 0062 (MV 0063) |
| `watermark`, `derived_populated` | RMT | `chain` / `(chain, target)` | 0051, 0053, 0064 |

## 4. Reader to query map, ranked by estimated cost

Cost rank is by rows a Base request must read at scale (ESTIMATE), worst first. "Match" says whether the filter equals a prefix of the ORDER BY. FINAL means `FROM trades FINAL` or `holders FINAL`.

| Rank | Reader (file:line) | Route | Tables | Filter / sort / LIMIT | FINAL | ORDER BY prefix match | Cost evidence |
|---|---|---|---|---|---|---|---|
| 1 | `pulse_for` `read.rs:2303`, SQL `2346-2830` | `/{chain}/pulse` | `trades` (7 d, all tokens), `tokens`, `token_holders`, `holders`, `image_mirror` | chain only; window on `block_time`; per-stage `row_number()`, LIMIT 500 | trades, holders | `chain` only. Every token scanned | MEASURED proxy: 8,425,349 rows, 934 MiB read, 732 to 776 MiB RAM, 21 parts, 1,028 marks (qid `baseaudit_pulse_1795612997`, `..._pulse2_1795613107`) |
| 2 | `board_for` `read.rs:1370`, SQL `2916-2974` | `/{chain}/board` | `trades` (7 d), `tokens`, `image_mirror` | chain; `GROUP BY token ORDER BY last_block DESC LIMIT 500` | trades | `chain` only | Same shape as 1 without holders. NOT replayed. ESTIMATE: trades 7 d + whole `tokens` |
| 3 | `pulse_token` `read.rs:2205`, SQL via `pulse_token_sql` `835` | `/overview`, called again by `/holders`, `/top-traders` | `trades` (whole life of token), `tokens`, `token_holders`, `holders`, `image_mirror` | chain AND token; no window | trades, holders | Full match (chain, token). Reads the token's whole history | MEASURED: 8-trade token 261,898 rows, 50.7 MiB, 48 marks; 6,333-trade token 247,098 rows, 46.8 MiB, 44 marks. All floor. Not cached (only `windows` is) |
| 4 | `holders` `read.rs:1546` (SQL `1562-1669`) | `/holders` (5 s cache) | `token_holders`, `holders`, `wallet_cohorts`, `trades` | chain, token; `ORDER BY balance DESC LIMIT 100` | none; uses `GROUP BY chain, token, block_number, tx_hash, log_index` hash over the token's whole trade history | Match, but hashes all of the token's trades to enrich 100 holders | MEASURED: 194,313 rows / 38.6 MiB RAM (busy), 209,079 rows (median). Floor again. At Base scale the hash is O(token trades) |
| 5 | `top_traders` `read.rs:2039`, fallback SQL `1203-1235` | `/top-traders` | `tokens`, `trader_daily` or `trades`, `wallet_cohorts` | chain, token; `ORDER BY pnl DESC LIMIT 200` | none, same hash form | Match | MEASURED: 169,654 / 184,420 rows, 17 MiB RAM. Plus 7 to 9 statements per call (see 4a) |
| 6 | `dev_tokens` `read.rs:1823` | `/dev-tokens`; also inside `/top-traders` for the deployer | `tokens` | 1 point read, then 2 whole-chain `GROUP BY chain, token HAVING dep = ?` scans (list, count) | none | Point read matches. The two scans read every token row of the chain | MEASURED (query_log): 194,203 rows, 18.6 MiB, 69 ms (count); 175 ms, 168 MiB RAM (list) |
| 7 | `search` `read.rs:1786`, SQL `1050-1090` | `/search` (2 s cache) | `tokens` | chain; `startsWith(lower(symbol), ?)`; `ORDER BY ... LIMIT 20` | none | `chain` only. Whole dimension per distinct query | MEASURED (query_log): 194,203 rows, 31 MiB, 177 MiB RAM, 343 ms first run |
| 8 | `candles` `read.rs:2146`, `candles.rs ladder_sql/trades_fallback_sql` | `/candles` | `candles_1s`/`1m`, else `trades` | chain, token, time range | none (argMax hash) | Ladder: full match. Fallback: chain, token, then `block_time` prunes day partitions | MEASURED: ladder tables EMPTY (0 rows) and `derived_populated` EMPTY on the cluster, so the fallback runs. Fallback replay on 1 m bars: 27 ms, 0 rows (token outside its range). Base cost ESTIMATE: per bar range reads (days x parts) granules |
| 9 | `terminal_trades` `read.rs:1509`, SQL `387-424` | `/terminal/{t}/trades` (4 s) | `trades`, `wallet_cohorts` | chain, token, optional trader, keyset `(block_number, log_index) <`; `ORDER BY ... DESC LIMIT 101` | trades | Match | MEASURED: 8-trade token 184,420 rows, 47.9 MiB, 33 marks; 6,333-trade token 169,654 rows, 43.8 MiB, 31 marks. Needs 101 rows. FINAL plus a CTE filter on `token` is pushed into the primary key (rows are about 1 granule per part, not 8.3 M) |
| 10 | `token_windows` `read.rs:2235`, SQL `689-730` | `/overview` (2 s per-token cache) | `trades` (8 d window), 6 windows, `uniqExactIf(trader)` | chain, token, `block_time` | trades | Match | Not replayed. ESTIMATE: reads token's last 8 days of FINAL rows; for a Base heavy token this is its busiest 8 days |
| 11 | `marks_groups` `read.rs:1752`, SQL `954-993` | `/marks` (10 s cache) | `trades`, `wallet_cohorts` | chain, token, time range, cohort filter | trades | Match | Not replayed. Robinhood Q01 busiest token with 21 wallets: 3.6 M rows, 398 MiB |
| 12 | `token` `read.rs:2836` | `/tokens/{t}` | `trades`, `tokens`, `image_mirror` | `tok_lite` and `mir` filter only `chain` (read.rs:2849, 2856); `d.token = ?` is on the outer query | trades | `tok_lite` scans every token of the chain even for one token | NOT MEASURED (my replay hit an alias error that is mine, not the code's). ESTIMATE: whole `tokens` plus `image_mirror` per call |
| 13 | `status` `read.rs:1911` | `/status` | `tokens`, `watermark` | point reads | none | Match | MEASURED query_log: 10.6 to 12 K rows, 3 marks, 8 ms |
| 14 | `token_facts`, `token_deployer`, `quote_token_of`, `top_traders` age read | many | `tokens` | `chain, token` point | none | Match | MEASURED query_log: 16,401 rows (3 parts, 3 marks), 4 to 12 ms. Called 2 to 4 times per request |
| 15 | `quote_assets`, `populated` | evm-api loop every 60 s; `/candles`, `/top-traders` | `quote_assets`, `derived_populated` | chain | none | Match | MEASURED query_log: 1,613 runs in 13.5 h, 70 rows, 4 ms avg |
| 16 | `trades` `read.rs:1392` | `/tokens/{t}/trades` | `trades` | token, `LIMIT <=1000` | trades | Match | No frontend caller. Not measured |
| 17 | Trading path `adapters.rs:44-76` (st-api) | `/evm/{chain}/trade/*` | `tokens`, `pools` | `CURVE_SQL`, `LISTING_SQL`: chain, token point. `POOLS_OF_TOKEN_SQL`: `chain, token, kind` on `pools` whose key is `(chain, pool_id)` | none | Tokens: match. `POOLS_OF_TOKEN_SQL`: NO. Scans all pools of the chain (code comment `adapters.rs:60-62`) | Robinhood Q01 whole-pool read: 1,775,928 rows, 626 ms. Base ESTIMATE: grows with every launch (each v4 launch makes a pool). 3 s timeout, `LIMIT 9`, more than 8 pools refuses |

### 4a. Statements per request (counted in source)

| Route | Statements | Source |
|---|---|---|
| `/overview` | `pulse_token` + `windows` (cached 2 s per token) | `http_server.rs:1036-1039` |
| `/trades` (tape) | `token_facts` + tape = 2 | `http_server.rs:3418-3430` |
| `/holders` | holders join, `token_facts`, `pulse_token` (+1 summary read if empty) | `http_server.rs:2127-2160` |
| `/top-traders` | age, rollup or trades fallback, `quote_token_of`, `dev_tokens(1)` = 3, `pulse_token` = 8 to 9; 2 of them scan all tokens | `http_server.rs:3104-3150`, `read.rs:2039-2110` |
| `/open` | the six cores in parallel: about 20 to 25 statements | `http_server.rs:3527-3556` |

## 5. Replay results (MEASURED, Robinhood proxy in `pulse_evm`, SELECT only)

| Statement | Token | Rows read | Bytes read | Peak RAM | Parts | Marks | Rows returned | Duration (load inflated) |
|---|---|---|---|---|---|---|---|---|
| `/pulse` board, 7 d window set to data end | all | 8,425,349 | 934 MiB | 732 to 776 MiB | 21 | 1,028 | 500 | 3.75 s warm; 54.2 s first run |
| `pulse_token` | 8 trades | 261,898 | 50.7 MiB | 81.6 MiB | 48 | 48 | 1 | 12.7 s (load) |
| `pulse_token` | 6,333 trades | 247,098 | 46.8 MiB | 52.3 MiB | 44 | 44 | 1 | 23.5 s first, 0.44 s second (load) |
| `holders` | 6,333 | 194,313 | 11.0 MiB | 38.6 MiB | 35 | 35 | 0 | 0.44 s |
| `holders` | 8 | 209,079 | 10.9 MiB | 29.2 MiB | 37 | 37 | 0 | 0.06 s |
| tape (newest 101) | 6,333 | 169,654 | 43.8 MiB | 47.9 MiB | 31 | 31 | 101 | 3.1 s |
| tape (newest 101) | 8 | 184,420 | 47.9 MiB | 53.5 MiB | 33 | 33 | 8 | 2.4 s |
| top traders (trades fallback) | 6,333 | 169,654 | 9.6 MiB | 17.1 MiB | 31 | 31 | 22 | 36 ms |
| top traders (trades fallback) | 8 | 184,420 | 9.6 MiB | 12.5 MiB | 33 | 33 | 8 | 31 ms |

What these say:

- The filter is pushed into the primary key through the CTE with FINAL. Reads are about one granule (8,192 rows) per part, not the table. That is the "parts x granule" floor (L2). Here 31 to 48 parts hold the token's day partitions.
- The floor is the same for an 8-trade token and a 6,333-trade token. A cheap token costs 250 K rows to show 8 rows.
- `trades` is partitioned by day. A token that trades on N days has at least N parts, so the floor is about N x 8,192 rows. A Base token alive for 400 days costs at least 3.3 M rows per read (ESTIMATE). The 7 day board limits itself to 8 partitions, which is why it works at all here.
- The board reads about 43 times the rows of one token header and cannot be served from a cache keyed by token.

## 6. Frequency (ESTIMATE)

No Base traffic exists. Poll constants from the frontend: `HOOD_TERMINAL_FAST_POLL_MS = 4000`, `PANEL = 15000`, `META = 60000` (`terminal-source.tsx:162-164`, branch `origin/ft-1-hood`); dev-tokens hook 60 s (`use-terminal-dev-tokens.ts:30`). Server caches: board and pulse 2 s (`coalesce.rs:52`), windows 2 s, search 2 s, holders 5 s, marks 10 s (`http_server.rs:409-421`).

| Read | Per open tab per minute | Server-wide cap with caches |
|---|---|---|
| `/pulse` board | 15 requests | 30 statements a minute total, whatever the tab count (coalesced) |
| `pulse_token` (overview) | 15, plus 4 from holders, 4 from top traders = 23 | None. Not cached |
| tape | 15, 2 statements each = 30 | None |
| holders | 4 (cache 5 s per token) | one per token per 5 s |
| top traders | 4, 8 to 9 statements each = about 34 | None |
| `dev_tokens` whole-chain scans | 8 (inside top traders) + 2 (dev-tokens route) = 10 | None |
| Total statements | about 115 to 125 | |

Matches the Robinhood estimate of 125 a minute per tab (04a section 1). With 100 open tabs that is about 12,000 statements a minute, of which 1,000 are whole-`tokens` scans and 2,300 are the uncached header (ESTIMATE).

## 7. Other findings of the read side

| Item | Fact | Evidence |
|---|---|---|
| chain in every filter | Yes. Every reader statement read, all 4 trading statements, MVs group by chain | `read.rs`, `adapters.rs:44-76`, 0059 to 0063 |
| `chain` position in sort key | First in every table | section 3 |
| Reader bounds | `max_execution_time 10`, `max_memory_usage 3 GB`, `max_rows_to_read 200 M`, `max_threads 4` | `read.rs:67-87` |
| Role limits | `evm_reader` profile `max_execution_time 2 (max 5)`, `max_memory 1 GB`, `max_result_rows 10,000` exist in 0192 but the API connects with `ChCredentials::from_env`, so which role it uses is an operations question | `0192_pulse_evm_v2_roles.sql` |
| SETTINGS in SQL | `search_sql` and `search_by_address_sql` end with `SETTINGS max_execution_time = 2` (`read.rs:1069`, `1089`), while the module says a SETTINGS clause breaks under `readonly=1` (`read.rs:51-66`). A test is said to forbid it for other reads. Not run here | verify on Base ClickHouse |
| Candle ladder trust | Read only with `derived_populated` marker. Empty on the cluster. MVs run on insert and drop tombstones' effect: a row marked `is_deleted=1` later never subtracts from `candles_1s` or `trader_daily` | 0059, 0063, `read.rs:2003-2031` |
| Unknown vs zero | Reader returns NULL/Option for price, supply, market cap, cohort figures when decimals or ledger are unknown (`PRICE_SQL`, `read.rs:289`; `cohort_reason`). Volume sums use only `quote_decimals_known = 1` rows. Good | `read.rs:2369-2397` |
| USD for Base | Only native ETH, WETH and USDC are verified quotes (`verified_quotes.rs:173-189`). Any other Base quote asset has no rate, so USD is null (unknown, not 0) | `verified_quotes.rs` |

## 8. Defects

| ID | Severity | Defect | Evidence |
|---|---|---|---|
| B-QRY-01 | HIGH | The board (`/pulse`, `/board`) reads 7 days of every trade with FINAL plus every row of `tokens`, `holders` (FINAL), `token_holders`, `image_mirror`. Proxy: 8.4 M rows, 934 MiB, 54 s cold under load. It exceeds the code's own 10 s limit, and at Base scale the 200 M row cap | `read.rs:2346-2830`, `67-87`; qid `baseaudit_pulse_*` |
| B-QRY-02 | HIGH | The token header `pulse_token` is not cached, aggregates the token's whole life, and is run by `/overview`, `/holders` and `/top-traders` | `http_server.rs:1036`, `2150`, `3140`; floor 247 K to 262 K rows measured |
| B-QRY-03 | HIGH | Holders panel and top traders hash a token's whole trade history (`GROUP BY chain, token, block_number, tx_hash, log_index`) to enrich 100 or 200 rows. No per-token state exists | `read.rs:1608-1634`, `1203-1235` |
| B-QRY-04 | HIGH | Read floor is days x parts x 8,192 rows because `trades` is partitioned by day with the token key second. Measured floor 170 K to 260 K rows for a token with 8 trades | section 5 |
| B-QRY-05 | MED | `dev_tokens` scans all tokens twice per call, and `/top-traders` calls it only to learn the deployer: 8 whole-chain scans a minute per tab | `read.rs:1853-1897`, `http_server.rs:3118-3125` |
| B-QRY-06 | MED | `search` scans and hashes the whole `tokens` dimension per distinct query | `read.rs:1050-1070`; 194 K rows measured |
| B-QRY-07 | MED | `/tokens/{t}` builds `tok_lite` and `mir` over the whole chain before joining one token | `read.rs:2838-2858` (not measured) |
| B-QRY-08 | MED | Candle ladder and `trader_daily` are empty without a population marker, so charts always use the `trades` fallback; the MVs never undo a tombstoned trade and count a retried insert twice outside the dedup window | 0059, 0063, `read.rs:2175`; cluster tables empty |
| B-QRY-09 | MED | Migration order hazard: the Base SQL needs 0196 and 0197 columns. The cluster's `pulse_evm.tokens` lacks them and the reader fails with Code 47. 0190 also throws unless `trades` has the dev 0051 shape | MEASURED; 0190 header check |
| B-QRY-10 | MED | Trading `POOLS_OF_TOKEN_SQL` scans every pool of the chain (no token key) on each quote, 3 s timeout | `adapters.rs:57-65` |
| B-QRY-11 | LOW | `SETTINGS max_execution_time` inside search SQL contradicts the module's readonly rule; verify it runs | `read.rs:1069` |
| B-QRY-12 | LOW | `trades` route allows `LIMIT 1000` with FINAL and has no caller | `read.rs:1392`, `http_server.rs:777` |
| B-QRY-13 | INFO | Positive: `chain` is in every filter and leads every key; unknown values are NULL, not 0 | section 7 |

## 9. Open questions

1. How many tokens, pools, trades per day and holder rows will Base have? Needed to turn the floors above into numbers. Resolve in phase 2 with the HyperSync download.
2. Which ClickHouse user does the production `evm-api` use (`evm_reader` with 2 s cap, or the default)?
3. Does `SETTINGS` inside `search_sql` run under the driver's `readonly` mode?
4. Production `system.query_log` for `pulse_evm` was not readable (ops MCP 401). Re-run section 4 against it if a `pulse_evm` Base deployment exists.
