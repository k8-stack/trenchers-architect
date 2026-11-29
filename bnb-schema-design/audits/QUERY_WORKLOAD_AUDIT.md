# Query workload audit: every read and write statement on `origin/BNB`

**Purpose.** The complete map `Reader (file:fn) -> Query -> Tables -> Columns -> access pattern`, so the new BNB schema can be designed from the reads (lesson L1). Also the write map (`Writer -> Tables -> insert behaviour`) for the statements that run against ClickHouse.

**Summary.** `read.rs` is byte-identical to Robinhood's, so every defect 04a found in the read path still holds on BNB. All 19 reader statements and about 25 bookkeeping statements hit `pulse_evm`, which is shared with Robinhood. The board reads 7 days of every token with `FINAL` plus whole-chain scans of `tokens`, `token_holders`, `holders` and `image_mirror` every 2 seconds; at BNB volume that is the first thing to break. The cost of every statement below is an ESTIMATE until phase 2 measures real BNB data.

**Status.** COMPLETE (phase 1, part A).

**Owner session.** Phase 1 audit agent, part A.

**Last updated.** 2026-11-25.

**Sources.**
- `origin/BNB` at `444597b2b8`: `crates/st-indexerd-evm/src/read.rs` (5,571 lines, unchanged from robinhood), `http_server.rs`, `writer.rs`, `candles.rs`, `v2_lane.rs`, `pool_lane.rs`; `crates/st-api/src/hood/adapters.rs`. File:line references are against that commit.
- Measurements on the ft-1 testing cluster, SELECT only (`system.tables`, `system.parts`, three `EXPLAIN`). They describe Robinhood data (8,309,413 trades, 194,203 tokens), because no BNB row exists in `pulse_evm`.
- 04a, E2E (Robinhood audits); the authors' own measurements quoted inside `read.rs` comments (labelled "MEASURED by the authors, in code").

**Open questions.**
1. Real BNB request rates per route and real BNB trade, token and holder volumes: unknown. The cost tables below take them as parameters.
2. Whether the FE for BNB will poll with the same intervals as Robinhood's (4 s, 15 s, 60 s per 04a). No BNB FE exists (see API audit).
3. Whether the read pool will be one evm-api per chain (as coded) or a shared one.

**Next actions.** Phase 2: measure BNB trades per second, tokens per day, holders per token, then replace each ESTIMATE column with a measured one using the benchmark template (rows read, bytes, marks, parts, memory, cold and warm, p50/p99/p99.9 and busiest token; lesson L18).

**Labels.** MEASURED (I ran it), CODE (I read the line), ESTIMATE (arithmetic from stated inputs).

---

## 1. The answer in short

1. **One heavy statement serves the board.** `pulse_sql_with` (`read.rs:2352-2830`) joins: `deduped` = 7 days of ALL tokens' trades read with `FINAL`; `tok` = every token of the chain, grouped by `argMax` of 25 columns; `th` = every `token_holders` row of the chain; `hold` = every `holders` row of the chain with `FINAL`; `seen` = every `holders` row again; `mir` = every `image_mirror` row. It runs once per 2 s per launchpad-filter variant (coalesced, `BOARD_COALESCE_TTL = 2 s`, `coalesce.rs:52`) for as long as anyone polls.
2. **Every per-token read scans history instead of reading state.** Holders, top traders and the candle fallback hash a token's whole trade history on each cache miss (`read.rs:1546-1750`, `1203-1245`, `candles.rs:259-313`).
3. **A single-token read still scans the whole `tokens` table.** `token()` (`read.rs:2836`) builds `tok_lite` and `mir` over every token and every image of the chain, then joins one token to them.
4. **Sort-key fit.** Reads by token are served by the key. Reads by deployer, symbol, wallet, block range, pool token and v2-pair token are not (`dev_tokens`, `search`, boot reads, `pools`/`v2_pairs` directory reads).
5. **Hard ceilings are in the code.** `READ_OPTIONS`: 10 s execution, 3 GB memory, `max_rows_to_read = 200,000,000`, 4 threads (`read.rs:66-88`). When the board's rows exceed the row cap the whole board returns an error, not a partial answer. The authors recorded this failure once: `/pulse` returned 502 for twenty hours on 2026-09-12 at a peak of 670 MiB (MEASURED by the authors, in code, `read.rs:68-88`).
6. **BNB adds a blind spot to the workload.** PancakeSwap v2 pair trades are filtered out of every candle, trader and volume read (`decimals_known = 0`), so for graduated tokens the most important reads answer from the empty remainder.

---

## 2. Cost model used for every ESTIMATE

Cost of a read is about `(parts holding the key) x (rows per granule, 8192) + its own rows` (lesson L2).

| Input | Value | Label |
|---|---|---|
| Compressed size of one `trades` row | 114 bytes (908.42 MiB / 8,309,413 rows) | MEASURED, ft-1 |
| Compressed size of one `tokens` row | 242 bytes (44.82 MiB / 194,203) | MEASURED, ft-1 |
| `holders` row | 49 bytes (121.94 MiB / 2,544,472) | MEASURED, ft-1 |
| Parts of `trades` | 31 parts, 11 day partitions, 1,077 granules | MEASURED, ft-1 |
| Board window | 7 days plus 1 for the 1 day windows (`BOARD_LOOKBACK_DAYS = 7`, `WINDOWS_LOOKBACK_DAYS = 8`, `read.rs:42,668`) | CODE |
| Row cap per read | 200,000,000 rows (`max_rows_to_read`) | CODE |
| BNB trades per second R | UNKNOWN. Cost tables show R = 50, 200 and 400 per second | parameter |
| 7-day trade rows | R x 604,800: 30.2 M at R = 50; 121 M at R = 200; 242 M at R = 400 | ESTIMATE |
| Rate at which the 200 M row cap is exceeded by the trades CTE alone | R = 200,000,000 / 604,800 = 331 trades per second (less, because holders, tokens and mirror rows count too) | ESTIMATE |

Robinhood reference (the authors, in code): a board call read 7.7 M rows (04a F1) and `FINAL` dedup of 2.79 M trades cost 307 MiB and 382 ms (`read.rs:132-136`).

---

## 3. Reader map

Columns: Reader = file:function; Statement = what it asks; Tables = ClickHouse tables touched; Columns = the ones read; Access = filter / sort / cardinality; Freq = how often it runs; Latency = what the user needs; Fit = does the sort key serve it; Cost = ESTIMATE for BNB at stated R.

### 3.1 API reads (`evm-api`, one process per chain, `EvmReader` in `read.rs`)

| # | Reader | Statement | Tables | Columns | Access pattern | Freq | Latency need | Key fit | FINAL / scan | Cost (ESTIMATE unless stated) |
|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | `read.rs:2303 pulse_for` -> `2352 pulse_sql_with`; route `/{chain}/pulse` (`http_server.rs:1872`) | Three-stage board (new / about / migrated), `limit` up to 500 | `trades` (FINAL), `tokens`, `token_holders`, `holders` (FINAL, twice), `wallet_cohorts` (post-processing `with_known_cohorts`), `image_mirror` | trades: 19 columns incl. `side`, `trader`, `quote_amount_raw`, `token_amount_raw`, `fee_*`, `*_decimals*`, `block_time`, `venue`; tokens: 25 `argMax`; holders: `token`, `holder`, `balance_raw`, `ver` | Filter `chain` + 7-day `block_time`; `GROUP BY token` over all tokens (`agg`: count, uniqExact(trader), sumIf, argMax x3, max); `row_number() OVER (PARTITION BY stage ...)` | 1 per 2 s per `?launchpad=` variant while polled (coalesced) | board must refresh within about 2-5 s | Trades: key leads `chain` then `token`, so the 7-day window is served by partition pruning on `block_time` (MEASURED works), not by the sort key. Everything else: no filter beyond `chain` | **FINAL on trades and holders. Full chain scans of tokens, token_holders, holders (x2), image_mirror every run** | Trades rows: 30 M / 121 M / 242 M for R = 50 / 200 / 400 = 3.4 GB / 13.8 GB / 27.6 GB compressed read; at R >= 331/s the row cap kills the whole board. Tokens: 242 MiB per million tokens. Peak memory: authors measured 670 MiB at 2.79 M trades, so at 30 M trades the hash and merge state is about 7 GB, over the 3 GB memory cap and the 1.5 GB spill point, so the board fails even at R = 50 |
| Q2 | `read.rs:1365 board`, `1370 board_for` -> `2909 board_sql_for`; `/{chain}/board` (`http_server.rs:715`) | Flat board list | `trades` FINAL, `tokens`, `image_mirror` | as Q1, fewer | same 7-day window and full tokens/mirror | 1 per 2 s coalesced; "diagnostic page only" per 04a | low | as Q1 | FINAL; full tokens and mirror | about 60 % of Q1 |
| Q3 | `read.rs:2836 token`; `/{chain}/tokens/{t}` (`http_server.rs:752`) | One token's board row, whole life | `trades` FINAL (token filter), `tokens` (**whole chain** in `tok_lite`), `image_mirror` (**whole chain** in `mir`) | token, name, symbol, image_uri, launchpad; trades aggregates | `d.token = ?` pushes into the trades key (MEASURED pushdown works, tape EXPLAIN) but `tok_lite` and `mir` have only `WHERE chain = ?`, so they hash every token and image | per request, 4 s poll per open tab per 04a | < 300 ms | Trades: fits. tokens/mirror: **does not fit** | FINAL on trades; two full chain scans | Per call: tokens 242 MiB per million tokens read and hashed, mirror 116 B per image row. At 2 M tokens that is about 480 MB per call just to read one token |
| Q4 | `read.rs:1392 trades`; `/{chain}/tokens/{t}/trades` | Newest N trades of a token | `trades` FINAL | 11 columns + computed price | `chain`, `token`, `ORDER BY block_number DESC, log_index DESC LIMIT N` | no caller in the FE per 04a | | Fits (token prefix, tail granules) but reads all parts that hold the token (28 of 31 MEASURED) | FINAL | Parts per token grows with days of history |
| Q5 | `read.rs:1509 terminal_trades` -> `387 terminal_trades_sql`; `/terminal/{t}/trades` | The tape, keyset page | `trades` FINAL, `wallet_cohorts` | tape columns + `wc.sn/bd/ins` | `token = ?` [`trader = ?`] [`(block_number, log_index) < (?, ?)`] `ORDER BY ... DESC LIMIT` | 4 s poll per open tab | < 200 ms | Fits for token; `trader = ?` filter is served by `idx_trader` bloom only | FINAL; wallet cohorts CTE scans the token's cohort rows | 28 of 31 parts (MEASURED on Robinhood) |
| Q6 | `read.rs:689 token_windows_sql`, `2235 token_windows`; `/terminal/{t}/overview` | Six trailing windows (1m, 5m, 30m, 1h, 6h, 24h) in one pass, newest fee | `trades` FINAL, token filter | `block_time`, `side`, `trader`, `quote_*`, `fee_*` | `token = ?` over 8 days; 48+ `countIf`/`sumIf`/`uniqExactIf` expressions | 1 per 2 s per token (`WINDOWS_TTL`) | < 300 ms | Fits | FINAL; scans 8 days of the token's rows | rows = token trades in 8 days. For a token with 1,000 trades/min: 11.5 M rows per call (ESTIMATE) |
| Q7 | `read.rs:2205 pulse_token` -> `835 pulse_token_sql`; overview / open | One token's board row, ALL history, with holders and cohort CTEs | same tables as Q1 filtered by token (`WHERE chain = ? AND token = ?` substituted into every CTE) | as Q1 | token's lifetime | per open / overview | < 500 ms | Fits | FINAL on trades and holders (token-scoped) | lifetime rows of one token |
| Q8 | `read.rs:1546 holders`; `/terminal/{t}/holders` | Top holders with cohorts and per-wallet totals | `token_holders`, `holders`, `wallet_cohorts`, `trades` (**no FINAL, hash dedup GROUP BY the full key**) | holders: `holder`, `balance_raw`, `rank`, `ver`; trades: all dedup columns | `bal` = all holder rows of the token (top 100 snapshot); `tr` = every trade of the token grouped by key then by trader | 5 s cache (`HOLDERS_TTL`), 15 s poll per open tab | < 500 ms | Fits for token; `tr` builds a hash table of the token's whole history (the thing 04a F-audit named) | hash GROUP BY on full key | The busiest tokens: millions of rows hashed per cache miss (ESTIMATE) |
| Q9 | `read.rs:2039 top_traders` (+ `1119 trader_agg_projection`, `1165 rollup`, `1203 trades`) | Realized PnL by trader | `tokens` (age), `derived_populated`, then `trader_daily` OR `trades` | rollup: `buy_quote_raw`, `sell_*`, counts, `first/last_trade`; trades fallback: dedup columns | Statement 1: token age (point read). Statement 2: marker (cached 60 s). Statement 3: rollup `WHERE chain, token` OR hash-dedup of the whole token history | 15 s poll per open tab per 04a; 3 statements | < 500 ms | Rollup fits (key `(chain, token, trader, day)`). Fallback hashes the full history | rollup: AggregatingMergeTree without `FINAL` (OK, reads partial states and merges in the query). Fallback: full hash | On ft-1 the markers are absent (MEASURED), so every call takes the fallback; with BNB v2 trades missing from the rollup (SCH-04) the rollup is also incomplete after graduation |
| Q10 | `read.rs:2146 candles`; `candles.rs:220 ladder_sql`, `259 trades_fallback_sql`; `/terminal/{t}/candles` | OHLCV bars, resolutions 1 s to 1 d (14 of them) | `derived_populated`, `candles_1s`/`candles_1m`, else `trades` | ladder: aggregate states; fallback: dedup columns | `chain, token, ts` range, `GROUP BY bucket`; `MAX_CANDLE_BARS = 2000` | per chart load and per resolution change; the chart is the heaviest user surface | < 300 ms | Ladder: fits `(chain, token, ts)`. Fallback: hash dedup over the requested range | no FINAL; fallback hash | Ladder exists only after the manual pass (absent on ft-1, MEASURED). Fallback: `WHERE dk = 1` drops every v2 pair trade (`candles.rs:307`) |
| Q11 | `read.rs:1752 marks_groups`, `954 marks_sql`; `/terminal/{t}/marks` | Dev, sniper, bundler marks for chart bubbles | `trades` FINAL, `wallet_cohorts` | trades + cohort flags | `token = ?` and `block_time` window, cohort join, `LIMIT 1 BY bucket, kind` | `MARKS_TTL` 10 s | < 500 ms | Fits | FINAL | tokens window rows |
| Q12 | `read.rs:1786 search`, `1050 search_sql`, `1073 search_by_address_sql`; `/{chain}/search` | Prefix on symbol or name, or address | `tokens` | `token`, `name`, `symbol`, `image_uri`, `launch_*`, `graduated` | Prefix: aggregate EVERY token of the chain, then `startsWith(lower(symbol), ?)`. Address: point read | on typing, 2 s cache (`SEARCH_TTL`) | < 300 ms | Address: fits. Prefix: **no** (no index on symbol or name; `lower()` defeats any) | `GROUP BY` all tokens | 242 MiB read per million tokens per distinct query per 2 s; this is the statement that gets the most distinct keys |
| Q13 | `read.rs:1823 dev_tokens`; `/terminal/{t}/dev-tokens` | A deployer's other launches | `tokens` x3 statements | `deployer`, `name`, `symbol`, `launch_block`, `launch_time` | Statement 1: point read for the deployer. Statements 2 and 3: **aggregate all tokens of the chain, then filter `dep = ?`** (rows and total count) | 60 s poll per open tab | < 500 ms | Statement 1 fits, 2 and 3 do not (no deployer in the key) | 2 full chain scans | 2 x 242 MiB per million tokens per call |
| Q14 | `read.rs:1911 status`; `/terminal/{t}/status` | Is the history loaded (launch block, watermark) | `tokens` (point), `watermark` (chain row) | `launch_block`, `graduated`, cursors | point reads | per chart mount | < 100 ms | Fits | no | negligible |
| Q15 | `read.rs:1429 quote_assets`, `1448 quote_asset_decimals`, `1474 token_facts`, `2117 quote_token_of`, `2251 token_deployer` | Small point reads | `quote_assets`, `tokens` | few columns | `(chain, address)` or `(chain, token)` | per request and a 60 s reload per api process | | Fits | no | negligible |
| Q16 | `read.rs:2003 populated` | Marker check for derived stores | `derived_populated` | `target`, `populated`, `ver` | `chain = ?` | per request, 60 s cache (`POPULATED_TTL`) | | Fits | no | negligible |

### 3.2 Trading-path reads (`st-api`, `crates/st-api/src/hood/adapters.rs`, ClickHouse over HTTP, 3 s timeout, fail closed)

| # | Reader | Statement | Tables | Access | Freq | Latency | Key fit | Cost |
|---|---|---|---|---|---|---|---|---|
| T1 | `adapters.rs:44 CURVE_SQL` `curve_of` | curve of a token | `tokens` | `(chain, token)` point, `argMax` | per order (curve registered check) and per quote | 3 s hard | Fits | negligible |
| T2 | `adapters.rs:51 LISTING_SQL` (Robinhood), `adapters.rs:62 LISTING_FLAGGED_SQL` (BSC and Base) | launchpad, curve, graduated flags, quote token, plus a subquery counting `v2_pairs` rows of the token | `tokens` point + **`v2_pairs` scanned by token** | token point; subquery `WHERE chain AND token` over `v2_pairs` sorted by `(chain, pair)` | per quote and per availability check, so on every trade-panel poll | 3 s | tokens fits; v2_pairs **does not** (scans the chain's followed pairs, up to 5,000) | 5,000 rows, small today; not bounded by the schema |
| T3 | `adapters.rs:96 POOLS_OF_TOKEN_SQL` | live v4 pools of a token | `pools` | `WHERE chain AND token AND kind = 'v4'`, `pools` sorted `(chain, pool_id)` | per quote on V4 routes | 3 s | **does not fit** (comment in code says "scans the chain's pools") | pools table is small (1,066 rows MEASURED) |
| T4 | `adapters.rs:108 POOL_BY_ID_SQL` | one pool | `pools` | `(chain, pool_id)` | per order | 3 s | Fits | negligible |
| T5 | `adapters.rs:118 V2_PAIRS_OF_TOKEN_SQL` | v2 pairs of a token | `v2_pairs` | `WHERE chain AND token` over `(chain, pair)`, `LIMIT 9` | per quote on graduated four.meme / OpenFour tokens | 3 s | **does not fit** | up to `PAIR_CAP = 5,000` rows per call (CODE) |

Also Postgres (`evm_orders`, `evm_trades`, `evm_wallets`, `system_flags`) through `st-db` `repo_evm_*`: not ClickHouse, covered in the API audit.

### 3.3 Bookkeeping reads by the indexer (`st-indexerd-evm`, `evm-indexer`), `writer.rs`

| # | Reader | SQL | Tables | When | Fit | Cost |
|---|---|---|---|---|---|---|
| B1 | `writer.rs:2076 read_max_ver` | `SELECT max(ver) FROM (max(ver) FROM tokens WHERE chain=? UNION ALL max(ver) FROM trades WHERE chain=?)` | `tokens`, `trades` | every start | `ver` is not in the key, so a full read of the `ver` column of the chain | all `ver` values of the chain: 8 B x rows (66 MB at 8.3 M, 2 GB at 250 M, ESTIMATE) |
| B2 | `writer.rs:1451 seed_inserted_from_storage` | `SELECT block_number, log_index FROM trades WHERE chain=? AND block_number > ?` | `trades` | every start | not the key; `idx_block` minmax helps (MEASURED 1075 -> 4 granules for a 1,000 block range) | returns every key above the watermark into RAM |
| B3 | `writer.rs:2378 stored_trade_keys` | `SELECT tx_hash, log_index FROM trades WHERE chain=? AND block_number BETWEEN ? AND ?` | `trades` | each pool-lane and v2-lane tail range | same as B2 | small answer |
| B4 | `writer.rs:862 stored_launches_sql` | tokens `WHERE token IN (SELECT token FROM tokens WHERE chain GROUP BY token HAVING ... ORDER BY max(launch_block) DESC LIMIT n)` | `tokens` | boot seed (`ST_EVM_SEED_TOKENS` = 5,000) | full scan to find the newest 5,000 | whole tokens table at each boot |
| B5 | `writer.rs:697 graduated_tokens_sql` | graduated tokens newest first, `LIMIT ?` | `tokens` | v2 lane boot | full scan and sort | whole tokens table |
| B6 | `writer.rs:803 pool_launches_sql` | tokens with no curve and a launchpad + inner join with `pools` | `tokens`, `pools` | boot | full scans | |
| B7 | `writer.rs:668,675,685,782,888` | token sets `WHERE token IN ?`, by-curve lookups | `tokens` | per tick | `token IN` fits; `curve IN ?` does not fit (curve is not in the key; the `0190` bloom index on curve was never applied) | |
| B8 | `writer.rs:905 stored_holder_sets_sql` | `SELECT token, holder FROM holders WHERE token IN ? GROUP BY ...` | `holders` | catch-up | fits | |
| B9 | `writer.rs:711,733 v2_pairs_sql / evicted_sql` | `v2_pairs WHERE chain GROUP BY pair ... ORDER BY last_swap_block DESC LIMIT ?` | `v2_pairs` | boot and per eviction | full table | 5,000-row table |
| B10 | `writer.rs:2094 read_cursors`, `2241 read_watermark`, `2294 read_lane_cursor`, `2270 read_pool`, `1603 read_quote_assets`, `1687 read_wallet_cohorts`, `1900 read_image_mirrored`, `1725 read_token_media` | point or chain-wide reads of small tables | `watermark`, `lane_cursors`, `pools`, `quote_assets`, `wallet_cohorts`, `image_mirror`, `tokens` | boot / per tick | fits | small except `read_token_media` (full tokens) and `read_image_mirrored` (full mirror) |

04a counted 19 kinds of boot read; the same set exists here plus B9 for the v2 lane.

### 3.4 Write map: Writer -> Tables -> insert behaviour

| Writer | Table(s) | Pattern | Insert behaviour | Notes |
|---|---|---|---|---|
| Main lane `writer.rs:1479 flush_inner` | `trades` | batched `INSERT` by RowBinary, one per commit | no token; RAM set `inserted` | Each insert block also folds into 3 materialized views (when created) and is one more part |
| Main lane `write_tokens*` (`1529-1585`) | `tokens` | full row per known token per commit | no token | 242 B per token per commit |
| Main lane `write_holders`, `write_token_holders`, `write_wallet_cohorts` | `holders`, `token_holders`, `wallet_cohorts` | snapshot of in-RAM ledger for tracked tokens | no token | "most expensive persistence this loop does" per 04a |
| `write_quote_assets`, `write_image_mirror` | `quote_assets`, `image_mirror` | small | | |
| `commit_watermark`, `commit_backfill_floor` | `watermark` | read-modify-write per commit | | no hash |
| Pool lane | `pools`, `trades_secondary`, `trades` (pinned quote), `lane_cursors` | every 2 s tail | `stored_trade_keys` check first | |
| v2 lane (new) `v2_lane.rs`, `writer.rs:1986,2362` | `v2_pairs`, `trades` | pair row written before the pair counts as followed; trades via `insert_trades_primary` | `stored_trade_keys` check | trades carry `*_known = 0` (SCH-04) |
| ClickHouse MV | `candles_1s`, `candles_1m`, `trader_daily` | fold per insert block of `trades` | none | SCH-03 |

---

## 4. Frequency per open token page (CODE count, not measured)

A terminal open (`/open`, `http_server.rs:3527`) runs `token_core` (Q3), `overview_core` (Q6 + Q7 + an RPC call), `status_core` (Q14, 2 statements), `terminal_trades_core` (Q5), `holders_core` (Q8, plus token facts and quote reads) and `top_traders_core` (Q9, 3 statements): about 12 ClickHouse statements. After that the browser polls the standalone routes: overview and tape every 4 s, holders and top traders every 15 s, dev tokens every 60 s (04a, FE intervals; I did not re-measure the FE on BNB because no BNB FE exists). That is about 30 statements per minute per tab at the polls, before server caches (5 s holders, 2 s windows, 600 s funding). Q3 (whole-chain tokens and mirror) is in the 4 s poll.

---

## 5. Sort-key mismatch summary

| Table | Key | Reads that match | Reads that do not match |
|---|---|---|---|
| `trades` | `(chain, token, block_number, tx_hash, log_index)` | per token tape, windows, holders `tr`, marks, candle fallback | board (all tokens, 7 days), boot seeds by block range, any by-trader read other than the bloom filter, `pool` or `venue` filters |
| `tokens` | `(chain, token)` | point reads | board, search prefix, dev tokens by deployer, `curve IN`, `graduated_tokens`, `read_token_media` |
| `holders` | `(chain, token, holder)` | per token | board `hold` and `seen` (whole chain) |
| `pools` | `(chain, pool_id)` | by id | by token (trading path) |
| `v2_pairs` | `(chain, pair)` | seed and eviction | by token (trading path, 2 statements) |
| `trader_daily` | `(chain, token, trader, day)` | per token rollup | |
| `candles_*` | `(chain, token, ts)` | per token range | |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| QRY-01 | `/pulse` reads 7 days of all trades with `FINAL`, plus whole-chain `tokens`, `token_holders`, `holders` (twice) and `image_mirror`, every 2 s. At BNB scale it exceeds the 3 GB memory cap or the 200 M row cap and the whole board fails | high | `read.rs:2352-2830`, `66-88`, `160-182`, `coalesce.rs:52`; authors' outage record in `read.rs:68-88`; ESTIMATE 30 M to 242 M trade rows per call for R = 50 to 400 per second |
| QRY-02 | `token()` (`/tokens/{t}`) builds `tok_lite` and `mir` over the whole chain to answer one token, in the 4 s poll | high | `read.rs:2836-2905` (`WHERE chain = ?` only in both CTEs) |
| QRY-03 | Holders, top-traders fallback and candle fallback hash a token's whole trade history on every cache miss | high | `read.rs:1546-1700`, `1203-1245`; `candles.rs:259-313` |
| QRY-04 | All derived-store reads (candles ladder, top-traders rollup) are gated on a marker that is absent until a manual pass runs; so by default every chart and top-traders call takes the full-history fallback | high | `read.rs:2003`, `2146-2190`; MEASURED ft-1 `derived_populated` 0 rows |
| QRY-05 | Candle, trader, volume and price reads drop every trade with `decimals_known = 0`, which is every PancakeSwap v2 pair trade of a graduated BNB token | high | `candles.rs:307`; `read.rs` `PRICE_SQL` (`289-293`); `v2_lane.rs:337-343` |
| QRY-06 | `volume_quote` and `trades` totals sum `quote_amount_raw / 10^quote_decimals` across trades with different quote assets. On BSC a token's trades may be in BNB, WBNB, USDT or USD1 | med | `read.rs:2360-2380` (`sumIf(quote_amount_raw / pow(10, quote_decimals), quote_decimals_known = 1)` with no `quote_token` grouping); `chain.rs:239-243` lists WBNB, USDT, USD1 |
| QRY-07 | `any(venue)` picks an arbitrary venue for a token that traded on several (four-meme curve then pancake-v2) | med | `read.rs:2865`, `2381` |
| QRY-08 | Search, dev tokens, `graduated_tokens`, `stored_launches`, `read_token_media` aggregate every token of the chain before filtering; no index on symbol, name, deployer or curve | med | `read.rs:1050-1090`, `1823-1900`; `writer.rs:697,862,1725` |
| QRY-09 | Boot reads scale with chain size: `max(ver)` over `trades` and `tokens`, `block_number > watermark` keys, whole `tokens` scans | med | `writer.rs:2076`, `1451`, `862`; MEASURED EXPLAIN on `block_number` range (index prunes to 4 of 1075 granules on small data) |
| QRY-10 | Trading-path directory reads by token scan `pools` and `v2_pairs` (not keyed by token), on every quote and availability call, with a 3 s fail-closed timeout | med | `adapters.rs:62-123`; `v2_lane.rs:84` (`PAIR_CAP = 5_000`) |
| QRY-11 | The tape, windows and marks reads read one part per day-partition that holds the token; with fast BSC blocks and day partitions the number of parts grows with history | med | MEASURED tape EXPLAIN: 28 of 31 parts for the busiest token on Robinhood |
| QRY-12 | `search_sql` embeds `SETTINGS max_execution_time = 2` although the code's own comment says a SETTINGS clause is refused over `readonly=1` for large queries and the test only covers pulse and board | low | `read.rs:1050-1066` vs `3474-3482` and `60-64` |
| QRY-13 | Liquidity in `/overview` calls `pons_curve_reserves`, a Pons-only contract read; for four.meme, Flap or PancakeSwap pairs on BSC there is no reserve source, so liquidity is always absent (null, not 0, which is correct, but never served) | med | `http_server.rs:1119-1156`; `http_rpc.rs:611` |
| QRY-14 | Funding trail uses `alchemy_getAssetTransfers`, a provider-specific call; whether the BSC endpoint supports it is unverified | med | `http_rpc.rs:588-607`; open question |
