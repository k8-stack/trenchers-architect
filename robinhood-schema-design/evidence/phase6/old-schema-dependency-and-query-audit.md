# Phase 6: old-schema dependency and query migration audit (Robinhood Chain)

Read-only. Nothing was checked out, built, run, stashed or committed. No cluster or cloud resource was touched. No secret was read or printed (the SOPS files `k8s/*/secrets/secrets.enc.yaml` were not opened).

## 0. Scope, sources, labels

| Item | Value |
|---|---|
| Backend code read | worktree `/home/anand/TrenchersAI/st-wt-hood-fold`, branch `feat/hood-fold`, HEAD `86252d654c`. `git merge-base HEAD origin/robinhood` = `d45e154138`. `git diff --stat origin/robinhood..HEAD` = 56 files, all ADDED or tiny edits (foldv3, docs, scripts, migration dir, `bin/evm_fold.rs`, Dockerfile +2 lines, `Cargo.toml`, `lib.rs` +1, `http_rpc.rs` +112, `evm-lane.yaml` +83, `migrate.sh` +11). Every OLD file named below is byte-identical to `origin/robinhood`. (CODE) |
| Trap | The LOCAL ref `robinhood` in that repo is stale (`a35a402483`, 12,845 commits behind). `origin/robinhood` is `d45e154138`. Anyone running `git show robinhood:...` reads the wrong tree. (CODE: `git rev-parse`) |
| Frontend | `/home/anand/TrenchersAI/trenchers_fe`, `origin/ft-1-hood` @ `29066c2b4` (2026-11-17). Read with `git show` / `git grep` only. Paths `fe:` below are under `src/`. |
| New schema | `architect/robinhood-schema-design/04f`, `04g`, `evidence/phase4/ddl/robinhood_v1.sql` and the applied copy `migrations/clickhouse-robinhood/0001_init.sql` (23 tables, 6 materialized views; the only difference to the design file is the two header comment lines). (CODE) |
| Measured numbers | Only from `05-ft1-test-results.md` sections 15 and 16 (and one from section 4, labelled). The old-side measurements are the authors' own, quoted from `coalesce.rs:3-14` and `docs/architecture/st-indexerd-evm.md:5017-5035`. Everything else is `ESTIMATE` or `unknown`. |
| Labels | CODE = I read it at the file:line. INFERRED = derived from code or docs, not seen running. |
| Path shorthand | `rs/` = `crates/st-indexerd-evm/src/`. `fold/` = `crates/st-indexerd-evm/src/foldv3/`. `hood/` = `crates/st-api/src/hood/`. |

### 0.1 How the prior audits were used, and what was re-verified

The two prior audits (`evidence/phase4/robinhood-api-and-product-audit.md`, `robinhood-indexer-code-audit.md`) were used as an index. Re-verified against the worktree (all matched):

| Check | Result |
|---|---|
| Route table `rs/http_server.rs:3576-3601` and all 17 handler line numbers (`board` 709, `pulse` 1866, `candles` 1958, `holders` 2105, `top_traders` 3083, `dev_tokens` 2276, `terminal_trades` 3367, `overview` 1004, `status` 2933, `marks` 2741, `open` 3521, `funding` 1832, `wallet_balances` 1719, `search` 2378) | identical |
| SQL anchors in `rs/read.rs`: `WALLET_COHORTS_CTE` 105, `DEDUPED_CTE` 160, `PRICE_SQL` 289, `terminal_trades_sql` 387, `PulseRow` 432, `token_windows_sql` 689, `marks_sql` 954, `search_sql` 1050, `trader_agg_projection` 1119, `trader_agg_trades_sql` 1203, `EVENT_ORD_SQL` 1280, `TOKENS_CTE` 1285, `populated` 2003, `candles` 2146, `pulse_sql_with` 2352, `board_sql_for` 2916 | identical |
| `rs/writer.rs` boot reads (insert-once seed 1352, quote assets 1504, media 1626, cohorts 1588, `read_max_ver` 1915, cursors 1933) | identical to within the SELECT's own line (e.g. seed SELECT is at 1360) |
| `hood/adapters.rs:36-67` four SQL constants | identical |
| Publisher frame structs `rs/publisher.rs:198-480` | identical |

New findings this audit adds (none are in the prior audits): section 7.4 items N1 to N16, summarised in section 8.

### 0.2 What could not be established

| Item | Why |
|---|---|
| Whether a production deployment of the lane exists | No manifest, workflow or script for it in the repo (section 6). Secrets files are SOPS-encrypted and were not opened. A deployment made by hand would not show in git. |
| Real request rates, p50/p99 of the old API | No metrics reachable; the testing cluster is stopped (05 section 16). |
| What the loaded `robinhood` database on ft-1 holds in `token_meta`, `quote_assets`, `cohort_members` | Not queried (no cluster access). The code and scripts show NO writer for them (section 4.2); the DDL file creates them empty. |
| Behaviour on ClickHouse 24.8 (production server version) | All new-schema work ran on 25.3 (05 section 17 item 8). |

---

## 1. Inventory of every ClickHouse statement that touches the lane

### 1.1 Who talks to ClickHouse

| Process / crate | Database named in code | How the name is set | Evidence |
|---|---|---|---|
| `evm-api` (`rs/bin/evm_api.rs`) | `pulse_evm` | literal in code | `evm_api.rs:37` `EvmReader::with_credentials(&ch, "pulse_evm", &creds)` |
| `evm-indexer` main writer | `pulse_evm` | literal | `rs/bin/evm_indexer.rs:299` |
| `evm-indexer` image recorder | `pulse_evm` | literal | `evm_indexer.rs:478` |
| `evm-indexer` pool lane | `pulse_evm` | literal | `evm_indexer.rs:620` |
| `evm-probe` (diagnostic, same image) | `pulse_evm` | literal | `rs/bin/evm_probe.rs:459` |
| `st-api` `/hood/*` | `pulse_evm.` hard-coded inside the SQL text | literal in 4 constants | `hood/adapters.rs:36,43,56,65`; URL from `ST__HOOD_TRADING__TOKENS_CLICKHOUSE_URL` (`crates/st-config/src/lib.rs:17-25`, `hood/mod.rs:437-449`) |
| `evm-fold` (new) | `robinhood` | env `ST_EVM_FOLD_DB`, default `robinhood` | `fold/config.rs:223`; `evm-lane.yaml` `ST_EVM_FOLD_DB` |
| `st-ws-server`, `st-mcp`, `st-botd`, `st-ai`, `st-chat`, `st-sniper`, `st-copytrade`, `st-engine`, `st-labd`, `st-support`, `st-evm-exec`, `st-evm-core`, `st-evm-signing`, `st-db` | none | n/a | `git grep -i -E "robinhood\|pulse_evm\|st_evm\|evm-api\|hood_trading\|/hood/"` over each crate returned no hit, except `st-wallet-tracker` (chain registry row `robinhood`, "Disabled: registry row only", `st-wallet-tracker/src/core/chain.rs:51-52,105-111`; no ClickHouse read) and `st-ws-server` (Redis only, section 5) |

`st-evm-core` mentions ClickHouse only in comments ("Mirrors the ClickHouse CHECK ..." `fold/candles.rs:12`, `pons_math.rs:3`, `types.rs:20,287`); no IO (`lib.rs:2`). `st-evm-exec` has no ClickHouse reference at all (`grep -r clickhouse` over `st-evm-exec/src`, `st-evm-signing/src`: none). (CODE)

Row decoding facts that the new schema breaks (CODE):

* The `clickhouse` crate rows use `String` for every address and hash (`BoardRow.token: String`, `TradeRow.trader: String`, `TradeRow.tx_hash: String`, `HolderRow`, `PulseRow.curve: String` ...), `u128` for every raw amount (`TradeRow.quote_amount_raw: u128`, `TokenFacts.total_supply: u128`; `rs/read.rs:342-385`), and binds with `.bind(chain)` / `.bind(token)`: 118 `.bind(` calls in `read.rs`, 36 in `writer.rs`, 0 in `candles.rs` (SQL there is built with `?` placeholders and bound by `read.rs:2146-2203`).
* The new schema stores addresses as `FixedString(20)`, hashes and pool ids as `FixedString(32)`, amounts as `UInt256`/`Int256`. The `clickhouse` 0.13 crate has no 256-bit integer; the fold therefore writes RowBinary by hand and reads `FORMAT JSONEachRow` with `hex(...)` for fixed strings and `toString(...)` for wide integers (`docs/architecture/robinhood-v3/06-evm-fold-milestone-1.md` section 4 item 1; `fold/ch.rs:54,85,148`; `fold/state.rs:435`). Any API on the new schema needs the same reader (reuse `fold/ch.rs`) or the same `hex()`/`toString()` discipline.

### 1.2 evm-api read statements (`rs/read.rs`, `rs/candles.rs`)

All run through one bounded client: `max_execution_time=10`, `max_memory_usage=3e9`, `max_bytes_before_external_group_by=1.5e9`, `max_rows_to_read=2e8`, `max_threads=4` (`read.rs:67-88`); only search carries its own `SETTINGS max_execution_time = 2`. Every statement binds `chain`. Dedup rule: `trades` and `holders` through `FINAL` plus `is_deleted = 0`; every other table `argMax(col, ver) ... GROUP BY ... HAVING argMax(is_deleted, ver) = 0`.

Cadences below are the FE's asks before any API cache (FE `fe:lib/terminal-source.tsx:162-164` fast 4,000 ms, panels 15,000 ms, meta 60,000 ms; `fe:lib/trenches-feed-source.tsx:112` board 4,000 ms; CODE). The board is also coalesced server-side to one run per 2 s (`rs/coalesce.rs:52` `BOARD_COALESCE_TTL`).

| Id | Function, file:line (SQL) | Tables, columns | FINAL | Joins | Time window | LIMIT | Called by (route, trigger, rate) |
|---|---|---|---|---|---|---|---|
| A1 | `pulse_sql_with` `read.rs:2352-2831`, entry `pulse_for` 2303 | `trades` (chain, token, block_number, tx_hash, log_index, side, trader, pool, quote_amount_raw, token_amount_raw, fee_raw, fee_known, quote_token, quote_decimals(_known), token_decimals, decimals_known, block_time, venue); `tokens` (24 argMax columns, `TOKENS_CTE` 1285-1317); `token_holders` (13 argMax); `holders`; `image_mirror` | `trades FINAL`, `holders FINAL` | `tok LEFT JOIN agg, th, hold(dev), hold_n, seen` + `ARRAY JOIN` for progress | trades: 7 days (`BOARD_LOOKBACK_DAYS` 42, `deduped_cte_windowed` 189); everything else unwindowed | `rn <= limit` per stage then `LIMIT limit` (500 max `http_server.rs:335`) | R3 `/pulse`; FE `fe:lib/trenches-feed-source.tsx:265` `limit=300`, every 4 s per browser, coalesced to 1 run / 2 s |
| A1v | same function, one-token and batch variants: `pulse_token` 2205, `pulse_tokens` 2276, text swap `read.rs:830-837` | same | same | same | trades UNWINDOWED (whole token history) | 1 / up to 100 tokens | `/overview` (R12), `/holders` (R8), `/top-traders` (R9, via `top_traders_core`), `/dev-tokens` (R10, batch of 30), `/open` |
| A2 | `board_sql_for` `read.rs:2916-2974` | `trades` (same CTE), `tokens` (`tok_lite`: name, symbol, image_uri, description, socials, launchpad), `image_mirror` | `trades FINAL` | `deduped LEFT JOIN tok_lite` | 7 days | `LIMIT {limit}` (50 default, 500 max) ORDER BY `last_block DESC` | R2 `/board`; FE only the diagnostic page `fe:pages/hood-trenches-page.tsx:276` every 4 s |
| A2t | `token()` `read.rs:2836-2905` | same as A2, unwindowed, `WHERE d.token = ?` | `trades FINAL` | same | whole history | none | R5 `/tokens/{t}`: `fe:lib/terminal-source.tsx:350`, every 4 s per open terminal; also in `/open` |
| A3 | `token_windows_sql` `read.rs:689-745`, fn `token_windows` 2235 | `trades` (8-day deduped CTE: `WINDOWS_LOOKBACK_DAYS` 668) | `trades FINAL` | none | 8 days, six windows 1m,5m,30m,1h,6h,24h | none | R12 `/overview` every 4 s; windows cached 2 s per token (`http_server.rs:93,409`) |
| A4 | `trades()` `read.rs:1392-1427` (SQL 1399-1415) | `trades` | `FINAL` | none | whole token | `limit` (100, 1000) | R6 `/tokens/{t}/trades`; NO FE caller |
| A5 | `terminal_trades_sql` `read.rs:387-430`, fn `terminal_trades` 1509 | `trades`, `wallet_cohorts` | `trades FINAL` | `LEFT JOIN wc ON wc.wallet = deduped.trader` | whole token; optional `AND trader = ?`, `AND (block_number, log_index) < (?, ?)` | `limit + 1` | R11 `/terminal/{t}/trades`; FE `limit=100` every 4 s (`fe:lib/terminal-source.tsx:351,168`) and in `/open` |
| A6 | `holders()` `read.rs:1546-1750`, SQL 1562-1669; 2nd summary-only statement 1686-1715 when the first is empty | `token_holders` (sm), `holders` (bal), `wallet_cohorts` (wc), `trades` (tr: whole-token history, per-wallet sums) | none (argMax) | `bal LEFT JOIN sm, wc, tr` | whole token | `limit` (50, 100) | R8 `/holders`; FE panel poll every 15 s + on `cohort_update` frame at most every 3 s (`fe:lib/terminal-source.tsx:163,174,391,501-510`); 5 s server cache |
| A7 | `marks_sql` `read.rs:954-998`, fn `marks_groups` 1752 | `trades`, `wallet_cohorts` | `trades FINAL` | `LEFT JOIN wc` | `[from,to)` chart window, max 32 d, 1000 buckets | `LIMIT ? BY bucket_ts, kind` (3) | R14 `/marks`; chart bubbles layer, FE cache 5 s (`fe:lib/tradingview/terminal-marks.ts:539,777`) |
| A8 | `search_sql` `read.rs:1050-1071` (prefix), `search_by_address_sql` 1073-1090, fn `search` 1786 | `tokens` (name, symbol, image_uri, launch_block, launch_time, graduated) | none | none | none; scans ALL tokens of the chain for a prefix | `limit` (20, 50) | R4 `/search`; FE on typing (`fe:lib/token-search.ts:67,80,106`); 2 s cache |
| A9 | `dev_tokens()` `read.rs:1823-1910`: (a) deployer of token 1832-1836, (b) deployer's tokens 1856-1873, (c) deployer's total 1884-1891; then `pulse_tokens` (A1v batch) | `tokens` x3, then A1v | A1v only | none | (b),(c) scan every token row of the chain | 30 / 100 | R10 `/dev-tokens`; FE meta poll every 60 s (`fe:lib/terminal-source.tsx:458`) |
| A10 | `status()` `read.rs:1911-2000`: (a) launch 1931-1936, (b) watermark 1946-1952 | `tokens`, `watermark` | none | none | none | none | R13 `/status`; FE chart coverage (`fe:lib/tradingview/pulse-candles.ts:4660-4673`), also pushed as `status` frame |
| A11 | `populated()` `read.rs:2003-2037` (SQL 2010-2017) | `derived_populated` | none | none | none | none | every candles and top-traders request (60 s RAM cache, `POPULATED_TTL` 1342) |
| A12 | `top_traders()` `read.rs:2039-2115`: age 2064-2071; source A12r `trader_agg_rollup_sql` 1165-1190 or A12t `trader_agg_trades_sql` 1203-1236, both wrapped by `trader_agg_projection` 1119-1163 | `tokens`, `trader_daily` (90-day TTL) or `trades` (whole token), `wallet_cohorts` | `trades` NOT FINAL here (argMax dedup subquery) | `t LEFT JOIN wc` | rollup if token younger than 88 days (`candles.rs:356-362`) else trades | 50 default, 200 | R9 `/top-traders`; FE panel poll every 15 s (`fe:lib/terminal-source.tsx:392`) |
| A13 | `quote_token_of` `read.rs:2117-2144` (SQL ~2126) | `tokens` | none | none | none | 1 | candles, top-traders |
| A14 | `token_facts` `read.rs:1474-1507` (SQL 1480-1494) | `tokens` (deployer, quote_token, total_supply, supply_known, token_decimals, decimals_known, quote_decimals, quote_decimals_known) | none | none | none | 1 | tape (R11), marks (R14) |
| A15 | `token_deployer` `read.rs:2251-2272` | `tokens` (deployer) | none | none | none | 1 | funding (R16), top-traders |
| A16 | `quote_assets()` `read.rs:1429-1446` (SQL 1432-1436) | `quote_assets` (address, symbol) | none | none | none | all (about 58) | `evm-api` boot + every 60 s (`rs/bin/evm_api.rs:46-66`) |
| A17 | `quote_asset_decimals` `read.rs:1448-1472` (SQL 1451-1460) | `quote_assets` (decimals, decimals_known) | none | none | none | 1 | wallet balances route, once per process (`http_server.rs:1602`) |
| A18 | candles ladder `rs/candles.rs:220-250`, trades fallback `candles.rs:259-313`, fn `read.rs:2146-2203` | `candles_1s` or `candles_1m` (argMinMerge/argMaxMerge), else `trades` | none | none | `[from,to)`; ladder only if `derived_populated` AND `from` within 28 d (`DEFAULT_MV_FLOOR_DAYS`) | max 2,000 bars, 32 d (`candles.rs:22-29`) | R7 `/candles`; chart first load, paging, resolution change; meta probe `res=60` every 60 s (`fe:lib/terminal-source.tsx:459`) |

No statement in the API reads `pools`, `trades_secondary`, `lane_cursors`, `transfers`, `protocol_events`, `token_stats`, `token_meta`, `wallet_funding` or `block_ledger`. (CODE: no `FROM` of those names in `read.rs`, `candles.rs`, `http_server.rs`)

Statement count per request (prior audit's figures, spot-checked against the function bodies): `/pulse` 1 per 2 s total; `/overview` 2 parallel + RPC; `/holders` 3 (+1) + RPC; `/top-traders` 7 to 9 + RPC; `/dev-tokens` 4; `/trades` 2; `/status` 2; `/marks` 2; `/candles` 2 to 4; `/open` about 17 to 19 (INFERRED sum). Per open terminal tab about 125 statements a minute (INFERRED arithmetic from the cadences above, `04g` section 3 repeats it).

### 1.3 evm-indexer statements (`rs/writer.rs`, `rs/pool_lane.rs`, `rs/image_mirror.rs`)

Two ClickHouse clients per writer: insert client with no execution bounds, `read_client` with the same `READ_OPTIONS` as the API. Three writers: main, image recorder, pool lane. No `async_insert`; every INSERT is a synchronous HTTP INSERT.

Reads (all bookkeeping for the indexer itself; the indexer issues no read that serves a product feature):

| Id | Function, `writer.rs` line | SQL (trimmed) | Tables | When / how often |
|---|---|---|---|---|
| Q1 | `seed_inserted_from_storage` 1352 (SELECT 1360) | `SELECT block_number, log_index FROM trades WHERE chain = ? AND block_number > ?` | trades | boot, once. Scans every row above the watermark including pool-lane rows |
| Q2 | `read_quote_assets` 1504 (SQL 1510) | `SELECT address, argMax(symbol,ver), argMax(decimals,ver), argMax(decimals_known,ver) FROM quote_assets WHERE chain=? GROUP BY chain,address HAVING argMax(is_deleted,ver)=0` | quote_assets | boot |
| Q3 | `read_token_media` 1626 (SQL 1662) | `SELECT token, argMax(image_uri,ver), argMax(description,ver), argMax(socials,ver), argMax(socials_known,ver) FROM tokens WHERE chain=? GROUP BY chain, token HAVING argMax(is_deleted,ver)=0 AND (media_image != '' OR media_description != '' OR media_socials_known = 1)` | tokens | boot; retried every tick until it succeeds; GATES every `tokens` write (`indexer.rs:3593`, `3872-3881`) |
| Q4 | `read_wallet_cohorts` 1588 (SQL 1594) | chain-wide `argMax(is_sniper/is_bundler/is_insider/is_dev, ver) FROM wallet_cohorts WHERE chain=? GROUP BY chain, token, wallet HAVING argMax(is_deleted,ver)=0` | wallet_cohorts | boot, retried every 30 ticks |
| Q5 | `stored_launches_sql` 769 | newest `ST_EVM_SEED_TOKENS` (5,000) launches: 21 argMax columns FROM tokens WHERE token IN (subselect ORDER BY max(launch_block) DESC LIMIT ?) | tokens | boot, backoff 5 s to 300 s |
| Q6 | `stored_launches_by_curve_sql` 795, fn 1753 | same select list, `WHERE chain=? AND curve IN ?` | tokens | per full commit cycle, up to 200 unknown curves, 3 s timeout |
| Q7 | `stored_progress_sql` 258, fn `read_stored_progress` 1722 | `max(progress_block), argMax(progress_log_index,(progress_block,progress_log_index,ver)), argMax(progress_bps,...) FROM tokens WHERE chain=? AND token IN ? GROUP BY token HAVING p_block > 0` | tokens | before first write of each Flap token, chunks of 1,000 |
| Q8 | `read_image_mirrored` 1801 (SQL 1809) | `SELECT token, argMax(source_uri, ver) FROM image_mirror WHERE chain=? GROUP BY token` | image_mirror | boot + 60 s retry |
| Q9 | `read_max_ver` 1915 (SQL 1919-1922) | `SELECT max(v) FROM (SELECT max(ver) FROM tokens WHERE chain=? UNION ALL SELECT max(ver) FROM trades WHERE chain=?)` | tokens, trades | boot (insert client, unbounded); fatal exit 3 on failure |
| Q10 | `read_cursors` 1933 (SQL 1937) | `SELECT last_block, heal_from, heal_to, backfill_floor FROM watermark WHERE chain=? ORDER BY updated_at DESC LIMIT 1` | watermark | boot AND inside every cursor write (read-modify-write: 2 statements per watermark advance) |
| Q11 | `read_watermark` 2080 (SQL 2084) | `SELECT last_block FROM watermark ...` | watermark | no daemon caller found |
| Q12 | `launches_of_tokens_sql` 664 | `token, argMax(launch_block), argMax(graduated) FROM tokens WHERE chain=? AND token IN ? ... AND argMax(curve,ver) != ''` | tokens | each tick for wanted tokens not yet seen launching; refresh every 30 ticks until graduated |
| Q13 | `tokens_with_rows_sql` 674 | `SELECT token FROM tokens WHERE chain=? AND token IN ? ...` | tokens | pool lane before listing a token |
| Q14 | `tokens_with_launches_sql` 689 | `token, toUInt8(argMax(curve,ver) != '') FROM tokens ... AND (argMax(curve) != '' OR argMaxIf(launchpad, ver, launchpad != '') != '')` | tokens | pool lane `register_launches` |
| Q15 | `pool_launches_sql` 710 | `tokens t INNER JOIN (SELECT token, hooks, init_block FROM pools WHERE chain=? AND is_deleted=0) p ON p.token=t.token AND p.init_block=t.lb` | tokens, pools | pool lane boot, once |
| Q16 | `stored_holder_sets_sql` 812, `read_holder_sets` 1961 | `SELECT token, holder FROM holders WHERE chain=? AND token IN ? GROUP BY chain, token, holder HAVING argMax(is_deleted,ver)=0` | holders | each holder catch-up hand-over |
| Q17 | `read_pool` 2109 (SQL 2117) | `SELECT pool_id, currency0, currency1, fee, tick_spacing, hooks, is_deleted, venue FROM pools WHERE chain=? AND pool_id=? ORDER BY ver DESC LIMIT 1` | pools | pool lane on a pool-book miss (LRU 16,384) |
| Q18 | `read_lane_cursor` 2133 (SQL 2141) | `SELECT block, block_hash FROM lane_cursors WHERE chain=? AND lane=? ORDER BY updated_at DESC LIMIT 1` | lane_cursors | pool lane boot, 3 lanes |
| Q19 | `stored_trade_keys` 2217 (SQL 2225) | `SELECT tx_hash, log_index FROM trades WHERE chain=? AND block_number BETWEEN ? AND ?` | trades | pool lane before every primary insert |

Inserts (CODE: `writer.rs` lines are the `insert::<...>("table")` calls):

| Table | Wire struct and columns | `writer.rs` | Batch, cadence | Dedup |
|---|---|---|---|---|
| `trades` | `TradeRowWire`: chain, block_time, block_number, tx_hash, log_index, token, trader, pool, side, quote_amount_raw(u128), token_amount_raw(u128), fee_raw, fee_known, quote_token, quote_decimals(_known), token_decimals, decimals_known, value_usd_e6, quote_usd_e6, quote_usd_source, venue, ver, is_deleted, writer_epoch | 1402 (main), 2205 (pool lane primary) | all pending in one INSERT per walk step / idle tick / socket burst after 150 ms settle; pool lane chunks of 2,000 | insert-once RAM set + Q1 seed; pool lane Q19 |
| `trades_secondary` | `SecondaryTradeRowWire` | 2188 | chunks of 2,000 | key only |
| `tokens` | `TokenInsertRow` (34 columns) | 1434, 1473 | only digest-changed rows, per commit | RAM digest |
| `pools` | `PoolInsertRow` (18) | 2098 | one row per Initialize | key rewrite |
| `holders` | `HolderRowWire` (chain, token, holder, balance_raw, rank, ver, is_deleted, writer_epoch) | 1531 | whole snapshot of every tracked token on every `holders_dirty` | tombstones |
| `token_holders` | `TokenHolderRowWire` (holder_count, top10_raw, top10_holders, supply_raw, insider/sniper/bundler count+raw, ledger_complete, incomplete_reason, walked_floor ...) | 1554 | one per tracked token with the snapshot | summary ver outranks holders |
| `wallet_cohorts` | `WalletCohortRowWire` (is_sniper, is_bundler, is_insider, is_dev) | 1572 | only changed wallets + retirement tombstones | RAM map |
| `quote_assets` | `QuoteAssetRowWire` (address, symbol, name, decimals, decimals_known) | 1493 | 1 row per asset | RAM set |
| `image_mirror` | `ImageMirrorRowWire` (token, key `<token>.webp`, content_type, bytes, mirrored_at, ver, source_uri) | 1786 | batched, linger 5 s | boot read-back (Q8) |
| `watermark` | `WatermarkWire` | 1990 | 1 row per walk step | RMT(updated_at) |
| `lane_cursors` | `LaneCursorWire` | 2164 | 1 row per pool-lane step | RMT(updated_at) |

### 1.4 st-api `/hood/*` reads (`hood/adapters.rs`)

Four statements over HTTP with bound parameters (`param_chain`, `param_token`, `param_pool`), `FORMAT JSONEachRow`, 3 s timeout (`DIRECTORY_TIMEOUT` line 33), fail closed. Tokens are bound as `format!("{token:#x}")` = lowercase `0x` hex (`adapters.rs:353,362,371,379`). (CODE)

| Id | Const, `adapters.rs` line | SQL | Caller |
|---|---|---|---|
| H1 | `CURVE_SQL` 36 | `SELECT argMax(curve, ver) AS curve FROM pulse_evm.tokens WHERE chain = {chain:String} AND token = {token:String} GROUP BY chain, token HAVING argMax(is_deleted, ver) = 0 LIMIT 1` | `curve_of`: engine cross-check `curve_registered` (`hood/store.rs:839`) |
| H2s | `LISTING_SQL` 40-46 | `SELECT argMax(launchpad,ver) AS launchpad, argMax(curve,ver) AS curve, argMax(graduated_block, ver) > 0 AS graduated, argMax(quote_token,ver) AS quote_token FROM pulse_evm.tokens WHERE chain=.. AND token=.. GROUP BY chain, token HAVING argMax(is_deleted,ver)=0 LIMIT 1` | `listing_of`: route resolution (`hood/trade.rs:401`), `flap_listed` (`hood/store.rs:858`) |
| H3 | `POOLS_OF_TOKEN_SQL` 52-59 | `SELECT pool_id, argMax(token,ver), argMax(currency0,ver), argMax(currency1,ver), argMax(fee,ver), argMax(tick_spacing,ver), argMax(hooks,ver), argMax(venue,ver) FROM pulse_evm.pools WHERE chain=.. AND token=.. AND kind='v4' GROUP BY pool_id HAVING argMax(is_deleted,ver)=0 ORDER BY pool_id LIMIT 9` | `v4_pools_of` (`hood/trade.rs:407`, only when `needs_pools`); more than `MAX_POOLS_READ` 8 = refusal |
| H4 | `POOL_BY_ID_SQL` 61-67 | same columns `WHERE chain=.. AND pool_id=.. AND kind='v4' ... LIMIT 1` | `v4_pool`: engine cross-check `pool_registered` (`hood/store.rs:880`) |

Rate: once per availability probe (FE every 15 s per shown token, `fe:hooks/use-hood-trade-availability.ts:14,33-36`), once per quote (350 ms debounce, 15 s refresh, `fe:components/hood/hood-trade-panel.tsx:80-81,117`) and once per swap. Gated behind allowlist flag `hood_trading` and every owner setting; `spawn_background` is a no-op until all are set (`hood/adapters.rs:32,166`; `st-api/src/main.rs:2920`). (CODE)

### 1.5 The new indexer's own statements (`evm-fold`, `fold/`)

For completeness, since the new world must keep these working:

| Statement | File:line | Table | Notes |
|---|---|---|---|
| Last checkpoint (K1 shape) | `fold/run.rs:85` `SELECT toString(block_number), hex(block_hash), fork_epoch FROM checkpoints WHERE lane='ingest' ORDER BY seq DESC LIMIT 1` | checkpoints | boot |
| Hash ring | `fold/run.rs:100` `SELECT number, hex(hash) FROM blocks ORDER BY number DESC LIMIT 64` | blocks | boot; NOT in queries.py |
| Tables-exist check | `fold/run.rs:115-119` `FROM system.tables ... name IN (checkpoints, ingest_log, reorg_log, token_board, ...)` | system | refuse to start if missing |
| Late-balances check | `fold/run.rs:158` `SELECT count() FROM balances WHERE last_block >= {next_start}` | balances | restart safety; NOT in queries.py |
| Registry scans | `fold/fold.rs:526-528` `... FROM tokens FINAL`, `fold.rs:560` `... FROM pools FINAL ORDER BY init_block, init_log_index` | tokens, pools | boot, whole tables (2,213,827 tokens, 1,772,838 pools per 05 section 16); NOT in queries.py |
| Active set (K2) | `fold/fold.rs:599` `SELECT {STATE_SELECT} FROM token_board FINAL WHERE last_activity_time >= now() - INTERVAL 7 DAY` | token_board | boot |
| Newest ETH rate | `fold/fold.rs:615` `SELECT hex(quote_token), toUnixTimestamp(max(minute)), argMax(usd_per_unit, minute) FROM quote_prices_1m WHERE source='onchain' GROUP BY quote_token` | quote_prices_1m | boot; NOT QR1 |
| First-touch state (T2 shape) | `fold/fold.rs:642` `SELECT {STATE_SELECT} FROM token_state WHERE token IN (...) ORDER BY version DESC LIMIT 1 BY token` | token_state | on a token's first event after boot |
| Ledger load (K3 shape) | `fold/fold.rs:680` `... sum(delta_raw) FROM balances WHERE token IN (...) GROUP BY token, holder HAVING sum(delta_raw) != 0` | balances | first touch of a registered token |
| INSERTs | `fold/commit.rs:17-27` `TABLE_ORDER`: blocks, raw_transactions, raw_logs, tokens, pools, quote_prices_1m, token_events, trades, balances, token_state; then `ingest_log` (one row per table) and `checkpoints`; RowBinary over HTTP, `insert_deduplication_token = '<table>:<window start>:<fork epoch>'` (`fold/ch.rs:148`, `window.rs`); `reorg_log` on a halt (`run.rs:220`) | | per 20-block window |
| Backfill / replay reads | `fold/backfill.rs:141-147,410`, `fold/replay.rs:237-303`, `fold/buildstate.rs:359-433,517` | archive tables, `tokens`, `pools`, `token_events`, `trades`, `balances`, `bf_flap_progress` | one-off load jobs |

Tables the fold NEVER writes (CODE: `fold/rows.rs` `const TABLE` list = blocks, raw_transactions, raw_logs, tokens, pools, token_events, trades, balances, quote_prices_1m, checkpoints, ingest_log, reorg_log; `fold/state.rs:455` token_state; the rest are materialized views): **token_meta, quote_assets, cohort_members, archive_exports**. Section 4.2.

### 1.6 DDL, materialized views, migrations

| Item | Where | Notes |
|---|---|---|
| Old schema, applied by `migrate.sh` | `migrations/clickhouse/`: 0051 (trades, watermark), 0052 tokens, 0053 backfill_floor, 0054 fee, 0055 holders, 0056 token_holders, 0057 token media, 0058 candles_1s, 0060 candles_1m, 0062 trader_daily, 0064 derived_populated, 0066 image_mirror, 0067 quote_assets, 0068 curve_price, 0069 bundlers, 0070 wallet_cohorts, 0071 token_socials, 0072 image_mirror_source, 0193 v4 lane (pools, lane_cursors, trades_secondary), 0194, 0196 launchpad/progress_kind/graduation_target_raw/pools.venue, 0197 venue progress | `k8s/testing/evm/migrate.sh:38-58` (list), `trades` is `ReplacingMergeTree(ver) PARTITION BY toYYYYMMDD(block_time) ORDER BY (chain, token, block_number, tx_hash, log_index)` (`0051:272-278`), `block_time DateTime64(3,'UTC')` (`0051:136`) |
| Old MVs, applied only by the explicit pass `EVM_MV_PASS=1` | 0059 candles_1s_mv, 0061 candles_1m_mv (cascade from 1s), 0063 trader_daily_mv | The pass stops `evm-indexer`, creates views, TRUNCATEs `candles_1m`, `candles_1s`, `trader_daily`, repopulates day by day from deduped trades, writes the 0064 markers, resumes (`migrate.sh:103-231`). Ladder TTL 30 d (`0058`, `0060`), `trader_daily` TTL 90 d. |
| Old v2 design DDL, NOT applied by `migrate.sh` | 0190 truth, 0191 serving, 0192 roles (`block_ledger`, `reorg_log`, `tokens`, `pools`, `transfers`, `protocol_events`, `candles`, `token_stats`, `native_usd_1m`, `token_meta`, `wallet_funding`, `audit_findings`) | pinned by hash in `crates/st-indexer/src/persistence/clickhouse.rs` test `pulse_evm_v2_ddl_pinned` (~line 29803) and checked by CI workflow `.github/workflows/pulse-evm-clickhouse.yml` + `scripts/ci-pulse-evm-acceptance.sh` against clean 25.3 |
| Coupling to the SOLANA indexer crate | `crates/st-indexer/src/persistence/clickhouse.rs:29497-29650` | the Solana `st-indexer` carries a MANUAL list naming every `pulse_evm` migration file (0051-0072, 0190-0197) and tests (`pulse_evm_migration_is_hand_run_and_documented`, `pulse_evm_v2_ddl_pinned`, "migration files applied by nothing") that fail if a listed file is edited, renamed or removed. Retiring the `pulse_evm` files means editing that list and those pins in the same change. (CODE) |
| New schema | `migrations/clickhouse-robinhood/0001_init.sql` (23 tables, 6 MVs) | applied by the last loop of `migrate.sh:233-241` (`for f in migrations/clickhouse-robinhood/*.sql`); dir is separate because migration numbers collide across branches |
| MV flow in the new schema | `tokens` -> `tokens_by_creator_mv`; `pools` -> `pools_by_token_mv`; `token_state` -> `token_board_mv` (`SELECT *`); `trades` -> `candles_1m_mv`, `candles_1h_mv`, `token_trader_stats_mv` | created with the tables, no operator pass; correctness depends on `insert_deduplication_token` and `deduplicate_blocks_in_dependent_materialized_views = 1` (04g section 4) |

### 1.7 k8s, CI, scripts that name the old schema

| File | What it names |
|---|---|
| `k8s/testing/evm/evm-lane.yaml` | ConfigMap `clickhouse-evm-config`, StatefulSet `clickhouse-evm` (Altinity 25.3.8.10042, `evm-lane.yaml:147`), Deployments `evm-indexer` (line 238; `ST_EVM_CH_URL`, `REDIS_URL` from `trenchers-secrets`, `ST_EVM_BACKFILL=0`, `ST_EVM_GETLOGS_MAX_RANGE=10`), `evm-fold` (line 359, new), `evm-api` (line 431), Service and Ingress `t-hood-__NS__.trenchers.ai` (lines 503-525) |
| `k8s/testing/evm/migrate.sh` | list above; `DROP system.metric_log`; MV pass; the `robinhood` loop |
| `k8s/testing/evm/bootstrap.sh`, `README.md`, `secrets.example.yaml` | pulse_evm database creation, secrets, node pool, Cloudflare record |
| `k8s/testing/evm/evm-fold-replay-job.yaml`, `evm-fold-backfill-job.yaml` | `ST_EVM_FOLD_DB` `__DB__` only; no `pulse_evm` |
| `.github/workflows/deploy-ft-1st.yml:497-522,541,668-750` | builds `evm-api`, `evm-indexer`; applies `evm-lane.yaml` in two tiers (`evm-lane-tier=data` then `app`), runs `migrate.sh`, smoke-tests `GET /robinhood/pulse?limit=2` and `GET /base/pulse` (expects 404, "wrong chain refused") from inside the `evm-api` pod (`deploy-ft-1st.yml:744-751`) |
| `.github/workflows/build-images.yml:136-157` | `evm-api` and `evm-indexer` image targets (no `evm-fold` target: `evm-fold` is a binary inside the `evm-indexer` image, `docker/Dockerfile:111,270`) |
| `.github/workflows/pulse-evm-clickhouse.yml`, `scripts/ci-pulse-evm-acceptance.sh` | schema acceptance for 0051/0190-0192 |
| `scripts/ghcr-prune.sh:55-56` | image names |
| `scripts/hood/*.sh` | archive load, replay, backfill, compare for `robinhood.*`; no `pulse_evm` |
| Grafana dashboards, Prometheus alert rules | NONE for the lane. `git grep -l -i -E "evm\|hood\|robinhood\|pulse_evm"` over `k8s/testing/observability`, `k8s/testing/{benchmark,feed,apps,data}`, `k8s/frankfurt/monitoring` matched only unrelated words ("likelihood" in an alert description). `evm-indexer` has no metrics endpoint ("println only", indexer audit section 0 item 6); `evm-fold` has `/healthz` only (`fold/health.rs:53-54`). (CODE) |

### 1.8 Docs that describe the old schema

`docs/architecture/pulse-evm-schema.md` (49 mentions), `st-indexerd-evm.md` (49), `hood-v2.md` (30; describes a `/v2/robinhood` API that does not exist in code, prior audit section 0), `st-indexerd.md` (35, including the MANUAL migration table at ~30631-30690), `st-api.md` (3, at 23914-24020), `st-common.md` (1), `st-evm-core.md` (1), `clickhouse-query-catalogue.md` (1), `token-image-cdn-setup.md` (2, tells operators to watch `SELECT count() FROM pulse_evm.image_mirror FINAL`), `k8s/testing/evm/README.md` (5), `plan-c2.md` (4). All stay as history or need a "superseded" header when `pulse_evm` is retired; none is code.

---

## 2. Query migration matrix

Statement ids B1 ... K5 are those of `evidence/phase4/queries/queries.py` / `04g`. "NEW" means no statement exists for the need. Impact cites `05-ft1-test-results.md` sections 15 and 16 (full chain, warm, 16 vCPU node, before the closed months were merged unless stated; S16 = after merging; "small node" = 4 vCPU, section 16). Where 05 has no number the cell says `not measured`; the 04g figure is then an ESTIMATE.

### 2.0 Differences that are INTENDED, so a parity test does not report them as bugs

| Id | Old (CODE) | New (04d, 04k; CODE for the fold) |
|---|---|---|
| E1 | `trades.trader` = Pons curve `payer` / Flap portal's trader word / v4 `tx.from`; a router for ~11% of Pons curve trades and every forwarder trade (indexer audit 3.2) | `trader` = venue beneficiary (Pons `recipient`), Flap word replaced by `tx_from` when it is in `KNOWN_ROUTERS`, pools `tx_from` (`fold/fold.rs:57-67`); `tx_from` kept in its own column |
| E2 | Pons: gross on buys, NET on sells; Flap: gross rebuilt (indexer audit 3.2-3.3) | always gross, with `fee_raw` and `tax_raw` beside it (04d 4.2) |
| E3 | candle and tape price = `(quote/token)*10^(td-qd)` from the stored amounts, computed at read (`read.rs:289`) | `price_raw` stored per raw unit, decimals applied in the API; Pons `(gross-fee-tax)/tokens`, Flap `postPrice/1e18`, v4 from swap amounts (`06` section 4 items 3-5) |
| E4 | every USD figure = quote figure x the rate at READ time (`PulseRowUsd::from_row`, `http_server.rs:541-600`) | `usd_per_quote_raw` fixed in the row at write; `volume_usd`, bars, trader totals are sums of fixed values |
| E5 | board counters over 7 days (`BOARD_LOOKBACK_DAYS`); one-token reads over all history | lifetime counters plus `volume_usd_24h` (decision 4) |
| E6 | `volume_quote` sums every trade of the token with known decimals | `volume_quote_raw`, `fees_quote_raw`, `net_quote_raw` count PRIMARY-quote trades only (04d 4.5) |
| E7 | holder, top-10, dev, cohort figures only for tracked tokens (newest 500 launches + wanted set, `wanted.rs:1-40`; "4,191 of 96,692" on 2026-09-13) and only pons-v2 with a known deployer for cohorts | holder figures for every token whose ledger the fold saw from launch (`ledger_ok`); cohorts `*_known = 0` until detectors exist |
| E8 | liquidity = Pons curve `quote_reserve` read by RPC `getReserves` (`http_server.rs:1113-1156`, `liquidity_from_reserve` 532) | `token_state.liquidity_*` from reserve accounting, "2 x (virtual + running) x rate" (04k decision 8); `liquidity_known = 1` only for Pons curves |
| E9 | `graduated` = `tokens.graduated` (set by `PoolGraduated`); the trading path reads `graduated_block > 0`, never true (section 4.3) | `token_state.graduated`, `graduated_block`, `graduation_market` from the events |
| E10 | stage: `graduated=1 -> migrated`, `progress_approx >= 0.5 -> about`, else `new`; progress approximated from 7 days of trades | stage rule in B1 on `progress_bps` (state); eligibility new 24 h, others 7 d (decision 4b) |
| E11 | token set = launches seen + v4 first-sightings since the old indexer's start | 2,213,827 tokens: 1,045,522 launchpad, 1,168,252 pool-only, 53 tokenized stocks (05 section 14) |
| E12 | `block_time DateTime64(3)`, API emits `block_time_ms` | `DateTime` seconds; ms = seconds x 1000 (headers are whole seconds anyway, indexer audit 2.2) |
| E13 | Pons `fee` field includes the snipe tax (`pons.rs:109-120`, facts F6); `fees_quote` sums it | `fee_raw` and `tax_raw` separate; `fees_quote_raw` = venue fee only (`06` section 4 item 9) |

### 2.1 Parity method

(INFERRED, not run.) Both databases sit on the same ClickHouse on ft-1: "Data kept on the ft-1 disk: `robinhood` ... and the untouched `pulse_evm`" (05 section 16). A cross-database SELECT can join them. The old data covers only what the old indexer walked (cold start 20,000 blocks behind head, backfill OFF in `evm-lane.yaml:324`, depth 1,000,000 when on); the new covers block 0 to 120,632,459 (05 section 16). Parity can therefore only be checked on the overlap. Starting points:

```sql
-- key parity on the overlap: old rows missing from new (expect only the 53,729 unplaced curve trades, 05 s14)
SELECT count() FROM (
  SELECT unhex(substring(token,3)) AS t, block_number, log_index
  FROM pulse_evm.trades FINAL WHERE chain='robinhood' AND is_deleted=0 AND block_number BETWEEN {a} AND {b}) o
LEFT ANTI JOIN robinhood.trades n ON n.token=o.t AND n.block_number=o.block_number AND n.log_index=o.log_index;
-- amount parity per side (expect buys equal; Pons sells differ by fee+tax, E2)
SELECT o.side, count(), countIf(toUInt256(o.quote_amount_raw)=n.quote_amount_raw) ...
```

### 2.2 Board, search, token row, header

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| M1 Board `/pulse` | A1 `read.rs:2352-2831`; 6 table scans in one statement: `trades FINAL` 7 d, all `tokens`, all `token_holders`, all `holders FINAL`, `image_mirror`; coalesced 2 s (`coalesce.rs:52`); FE `limit=300` every 4 s (`fe:lib/trenches-feed-source.tsx:114,265`) | O(all trades of 7 d + every holder row) per run; 7.7M rows read per call, 502 for hours on 2026-09-12 (`st-indexerd-evm.md:5017-5035`); 7-day counters (E5); cohort/holders only for tracked tokens (E7); `chain` bind x6; `String` hex decode | **B1** (`token_board FINAL`, `LIMIT 100 BY stage`) + **B2** (names, decimals, image) on cache miss + **QR1** (rates, symbols). Gaps B1 does not cover (section 4.4): `launch_time` (no column in `token_board`; FE needs `launch_time_ms` for age, `fe:lib/hood-row-adapter.ts:149-262`), `curve`, `deployer_known` (both only in T1), `traders` (no source anywhere in the new schema), `description`/`socials`/`links` (token_meta, unwritten). API must convert raw to display with decimals from B2 and rewrite the row builder to read UInt256 as strings | MEASURED (05 s15): 38,453 rows (whole `token_board`), 16.6 MiB, 34-38 ms, 51-56 ms CPU, 213 rows returned. Old: 7.7M rows/call (authors, Sept 2026). 51-56 ms of CPU once per 2 s coalescing window is 2.6% to 2.8% of one core (INFERRED arithmetic) | Row-level diff on tokens present in both (E1-E13 excluded); set diff of board membership per stage (expected difference: old = traded in 7 d; new = 24 h for new, 7 d others); check `stage` counts 100/13/100 style against `token_board` directly; FE visual check of the three columns |
| M2 Flat board `/board` | A2 `read.rs:2916-2974`; FE only `/trenches/hood/raw` diagnostic page every 4 s (`fe:pages/hood-trenches-page.tsx:276`) | same 7-day FINAL scan; `first_block` here means first TRADE block in the window, not launch | Drop, or serve from B1 + B2 (`launchpad` replaces `venue`, `launch_block` replaces `first_block`, `last_trade_time` x 1000 replaces `last_trade_ms`) | not measured separately; cheaper than M1 (subset of columns) | none needed if dropped; otherwise field diff |
| M3 `?launchpad=` filter | `launchpad_in` / `board_sql_for` `read.rs:230-290`, `http_server.rs:168-327` (max 64 filters, 2 concurrent, 2 s) | No FE caller (prior audit 2.1; FE filters client-side) | Drop the server filter, or add `AND launchpad IN (...)` before `LIMIT 100 BY stage` in B1 | trivial | none |
| M4 Search by symbol/name prefix | A8 `read.rs:1050-1071` argMax over every `tokens` row, `startsWith(lower(symbol)) OR startsWith(lower(name))`, order `(lower(symbol)=q) DESC, launch_time_ms DESC`, `max_execution_time=2`; FE `fe:lib/token-search.ts:67,80,106` | O(all tokens); new side: `token_meta` has NO writer (section 4.2) so S1 returns nothing; S1 returns `token, name, symbol, image_key` but the response needs `launch_block`, `launch_time_ms`, `graduated`, `image_uri`; S1 orders by `symbol_lc = {prefix} DESC, ver DESC` where `ver` is the meta write version, not launch time (old order) | **S1** + one batched read of `tokens` (launch block/time) and `token_state` (graduated) for the <=20 hits: NEW statement (a `tokens`/`token_state` `IN` read; D2 has `graduated` but not launch time). Fix S1's tie-break to launch position | `not measured` (05 s15: "the harness did not bind its text parameter"); 04g ESTIMATE 20-30 MB per search, still O(tokens) by design | Run 50 real prefixes on both; compare top-20 membership and order; expected diffs only in tokens that exist in one DB only (E11) |
| M5 Search by address | A8b `read.rs:1073-1090` point read on `tokens` | S2 reads `token_meta`: a token with a `tokens` row but no `token_meta` row would be "not found" | **S2** with fallback to **T1** + `token_state` when `token_meta` is empty | `not measured`; one granule per part (ESTIMATE) | 100 random addresses incl. pool-only and stocks |
| M6 Token row `/tokens/{t}` | A2t `read.rs:2836-2905`; FE `fe:lib/terminal-source.tsx:350` every 4 s per tab, 404 retried every 20 s | whole-history `trades FINAL` per call | **T2** + **T1** (cached for life) + **B2** (cached); `first_block` -> launch_block, `last_trade_ms` -> `last_trade_time*1000` | MEASURED T2: 256 to 511 rows, 10-11 ms for tokens from 7 to 7.03 M trades (05 s15); small node cold 249 ms, warm 12-13 ms (s16) | per-token field diff on 200 sampled tokens |
| M7 Header / overview `/overview` | A1v `pulse_token` + A3 `token_windows` in parallel, then RPC `pons_curve_reserves` (5 s cache) `http_server.rs:1016-1085` | whole-history scan; liquidity by RPC (one-sided real reserve, E8); `high_price_quote` max over all trades; supply from eth_call once | **T2** (ATH: `ath_price_raw`, `ath_price_usd_raw`; liquidity: `liquidity_quote_raw`, `liquidity_known`; supply `supply_raw`) + **H2** (windows) + **T1** + **B2** + **QR1**. Liquidity needs `token_meta.curve_virtual_quote_raw` (unwritten) for the "2 x (virtual + running)" figure. `buy_fee_pct` / `sell_fee_pct`: NEW statement (section 4.4) | T2 10-11 ms, H2 7-32 ms (05 s15); old: 2 statements + RPC | compare `high_market_cap` and `windows` on tokens with trades after both indexers started; expect E4/E5/E8 diffs |
| M8 Windows 1m/5m/30m/1h/6h/24h | A3 `read.rs:689-745`: one pass over 8 days of FINAL-deduped trades, `countIf`, `uniqExactIf(trader)`, `sumIf(quote/10^qd)`, `argMaxIf(price, block_time <= now()-w)` | 8-day scan per call | **H2** from `candles_1m` (`WHERE bucket >= now()-24h`). Problems found: (1) 04g prints only the 5m, 1h, 24h variants; 1m, 30m, 6h "same pattern". (2) it selects `volume_usd` and `buy_volume_usd` per window but `volume_quote_raw` only for 24h, while `WindowOut` needs `volume_quote`, `buy_volume_quote`, `sell_volume_quote`, `net_volume_quote` for all six (`http_server.rs:797-830`) -> extend H2 with `sumIf(volume_quote_raw, ...)` and `sumIf(buy_volume_quote_raw, ...)`; sells = trades - buys. (3) minute resolution, `uniq` is a sketch (approximate above a few thousand) | MEASURED (05 s15): median token 3,072 rows 8 ms; 99th pct 1,024 rows 32 ms; busiest 7,168 rows 8 ms. Synthetic 20M-trade token 8,640 rows 44 ms (05 s4) | Compare six windows for 50 active tokens at one timestamp; tolerance: minute rounding and `uniq` error; trades/buys exact except at the edges |
| M9 Tape (newest N) | A5 `read.rs:387-430` `trades FINAL` for the token LEFT JOIN `wallet_cohorts`; FE `limit=100`, every 4 s + WS merge | whole-token FINAL dedup; cohort flags only Pons-with-deployer; `price_usd`/`market_cap_usd` at today's rate and today's supply | **TP1** (101 rows) + **CM1** (flags matched in API memory) + T1 (creator -> `is_dev`) + T2/B2 (supply, decimals). `price_quote` computed in API from `price_raw x 10^(td-qd)` | MEASURED (05 s15/s16) median token 1,024 rows 6 ms (S16: 512 rows, 5 ms); 99th pct 2,560 rows 7 ms; busiest 37,888 rows 22 ms (S16: 13,839 rows, 12 ms). Small node cold 627 ms, warm 12 ms | Per tape row diff on overlap keyed `(block, log_index)`: side and tx_hash equal; `trader` and amounts per E1/E2; `price_quote` per E3 |
| M10 Tape cursor `before=block:log` | `read.rs:387` `{before}` = `AND (block_number, log_index) < (?, ?)`; `tape.rs:16-34` | none structurally; no FE caller (FE asks newest 100 only) | **TP2** unchanged semantics | same as TP1 | keyset page 1 then 2 equals a single `LIMIT 200` |
| M11 Tape per-trader filter | `read.rs:387` `{trader}`; cap 1,000 | `trader` is not in the sort key; no FE caller (`trades-table.tsx` skips `useTraderTrades` for a read-only source, `trades-table-hood-reads.test.ts`) | **TP3** (bloom filter `bf_trader`); trader meaning E1 | MEASURED: 512 to 125,894 rows, 5-19 ms (S16 busiest: 86,528 rows, 14 ms) | compare for 20 wallets; expect E1 diffs |
| M12 `/tokens/{t}/trades` (R6) | A4 `read.rs:1392-1427` | no FE caller | Drop, or TP1 | n/a | none |

### 2.3 Charts

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| M13 Bars 1m-30m (also 3m, 5m, 15m) | A18 ladder `candles.rs:220-250` over `candles_1m` re-bucketed (`toStartOfInterval`), gated by A11 `derived_populated` and `from` within 28 d; `candles_1m` TTL 30 d | 28-day floor + fallback to a per-request FINAL-like dedup of `trades` for older ranges; two code paths; chart shows quote-asset units only; MV pass stops the writer | **C1** (`candles_1m`, `WHERE token AND quote_token AND bucket in [from,to)`); API converts `price_raw x 10^(td-qd)` and `volume_quote_raw / 10^qd`; `sells = trades - buys`; the response's `source` field (`ladder1s` / `ladder1m` / `trades`) loses meaning (`candles.rs:180`, `CandlesResponse` `http_server.rs:1932`); candles are keyed `(token, quote_token)`, so the API must pick the token's primary quote (`tokens.quote_token`) | MEASURED C1: 2,048 rows 7 ms (median); 99th pct 2,048 rows 24 ms; busiest 16,384 rows 9 ms | Bar-by-bar OHLC diff on overlap; expect E3 (net-of-fee price) differences on Pons buys with snipe tax; counts exact |
| M14 Bars 1h, 4h, 6h, 12h, 1D | A18 same ladder, `INTERVAL` of the resolution | same | **C2** (`candles_1h`) | MEASURED C2: 2,048 rows 6 ms; busiest 23,902 rows 8 ms | as M13 |
| M15 Sub-minute bars 1S, 5S, 15S, 30S | A18 `candles_1s` (30 d TTL, fed by `candles_1s_mv`) | a second MV and table that folds every insert | **C3** from `trades` (`toStartOfInterval(block_time, INTERVAL n SECOND)`); no stored 1 s table. Note `block_time` is `DateTime` in whole seconds and ~10 blocks share a timestamp (indexer audit 2.2), so 1 s bars are lumpy by construction (old: same) | MEASURED C3: 512 rows 6 ms; 99th pct 512 rows 23 ms; busiest 1,536 rows 6 ms | Compare 1,000 s window on 5 tokens |
| M16 Bars in USD | none: "The hood API serves no `unit=usd`" (`fe:lib/tradingview/pulse-candles.ts:2760`) | n/a | **C2U** (`open_usd`, `close_usd`, `high_usd`, `low_usd`, `volume_usd`, all quotes merged) behind a new `unit=usd` param; FE toggle disabled for EVM (`fe:components/terminal/terminal-chart-toolbar.tsx:1182`) | not measured separately (same shape as C1) | new feature; compare `close_usd` with `close x usd_per_quote_raw` |
| M17 Chart helpers | A11 `populated` (60 s cache), A13 `quote_token_of`, `quote_symbol`, `quote_usd` fields of `CandlesResponse` | markers obsolete in the new design; `quote_token_of` is one point read | Delete A11. A13 -> **T1** (cached for life). `quote_symbol` from `quote_assets` (unwritten, section 4.2) or the verified table already in the API (`rs/verified_quotes.rs`); `quote_usd` from **QR1** | T1 not measured (one granule per part, ESTIMATE) | n/a |
| M17b Marks bubbles | A7 `marks_sql` `read.rs:954-998` | see M21 | | | |

### 2.4 Holders, traders, creator

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| M18 Holders `/holders` | A6 `read.rs:1546-1750`: stored top-100 `holders` rows joined to `token_holders` summary, `wallet_cohorts`, and a per-wallet aggregate over the token's ENTIRE trade history (`tr` subselect with a per-key argMax dedup); then A1v + RPC native balances; FE every 15 s + on `cohort_update` | whole-history scan per call; tracked tokens only (E7); `balance_raw` read as `u128` | **HO1** (`balances` GROUP BY holder HAVING sum>0, top 100) + **HO2** (`token_trader_stats` for those wallets: bought/sold, counts) + **CM1** + **T2** (supply, holders, `ledger_ok`) + **EB2** not needed. Finding: HO1 reads `balances` raw: the fold excludes the zero address, the token's curve, the Flap Portal, the PoolManager and its hooks only inside `figures()` (`fold/state.rs:556-585`, `fold/fold.rs:422-434`), not from the stored `balances` rows, so HO1 lists them as holders; Uniswap v2 pair and v3 pool contracts are not in the exclusion list at all. API must filter with the token's curve, `pools_by_token` addresses and hooks. `pct` = balance / `supply_raw`. `incomplete_reason` (1 to 4) has no column: only `ledger_ok` | MEASURED HO1: median 1,024 rows 4 ms; 99th pct 2,048 rows 16 ms; busiest 575,488 rows 54 ms (S16 small node warm 41-48 ms, cold 383 ms) | For tokens tracked by the old indexer: compare top-10 set, `holder_count`, `top10_pct`; differences expected where old excluded fewer/more addresses |
| M19 Top traders `/top-traders` | A12 `read.rs:2039-2115` + helpers A13,A15,A11; rollup `trader_daily` (90-day TTL) or whole-token trades; 7 to 9 statements; FE every 15 s | 88-day cutoff and fallback; one `max(qd)` / `max(td)` scale for the whole token (`read.rs:1119-1163`); wallet cohorts; `remaining_tokens` = `max(bought - sold, 0)` (`trader_unrealized`, `http_server.rs:3035-3060`), not the actual balance | **TT1** (`token_trader_stats`) + **T1** (creator) + **T2** (price) + **CM1**; optionally **EB2** for real balances. `bought_usd`/`sold_usd` become `spent_usd`/`received_usd` fixed at write (E4); lifetime not 90 days; trader per E1; `received_quote_raw` is net of fee and tax (MV `0001_init.sql` `token_trader_stats_mv`) | MEASURED TT1: median 2,048 rows 8 ms; 99th pct 4,096 rows 26 ms; busiest (293,086 traders) 667,648 rows 79 ms; small node warm 48-57 ms, cold 513 ms | Compare ranking top-20 on tokens fully inside the old window; expect E1/E2/E4 differences |
| M20 Dev tokens `/dev-tokens` | A9 `read.rs:1823-1910`: three statements that each argMax every `tokens` row of the chain, then A1v batch of up to 100 tokens | O(all tokens) x3; heavy batch statement | **D1** (`tokens_by_creator`) + **D2** (`token_state IN`) + **B2** (names) + **T1** (creator). Gap: D1 and `tokens_by_creator` carry no launch time, response needs `ts_ms` -> NEW batched `tokens` read or `blocks` lookup. `market_cap_usd` = `last_price_raw x last_usd_per_quote_raw x supply_raw` (decimals cancel); `high_market_cap_usd` = `ath_price_usd_raw x supply_raw`; `volume_usd` lifetime. Creator is zero for Flap and many pool tokens: old 404 "unknown token" must stay | `not measured` (D1/D2 absent from 05 s15) | 30 creators incl. Pons, Flap, none |
| M21 Marks `/marks` | A7 `read.rs:954-998` `trades FINAL` LEFT JOIN `wallet_cohorts`, `arrayJoin` of kinds [dev,sniper,bundler], `LIMIT 3 BY bucket_ts, kind`; FE cache 5 s | per-token FINAL scan; cohorts Pons-only | **M1** + **CM1** + **T1**. Findings: M1 buckets by a fixed `INTERVAL 1 MINUTE` and by trader, while the API takes `bucket_secs` (ladder rung, default 60) and returns `{bucket_ts, kind, count, buys, sells, top[3]}` -> parameterise the interval and regroup by kind in the API (a wallet in two cohorts must appear under both, as the old `arrayJoin` did). `{wallets}` = creator + every cohort member: with CM1 empty only `dev` marks work | MEASURED M1: 512 to 411,058 rows, 5-32 ms (creator marks 7 d) | Compare dev marks (creator trades) on Pons tokens; sniper/bundler marks cannot be compared until CM1 has a writer |

### 2.5 Status, open bundle, funding, balances, rates

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| M22 Status `/status` | A10 `read.rs:1911-2000`: launch row (needs `curve != ''`) + `watermark` (`last_block`, `backfill_floor`, `heal_from/to`); verdict `status_verdict` `http_server.rs:2906-2936`; `following_trades = !graduated` | `have_from`/`heal_*`/`adoption` model partial history; new store is complete from block 0 | No new statement: **T1** (`launch_block`) + **K1** (`checkpoints` newest) + `token_state.graduated` (P3/T2). Rewrite the verdict: complete when `launch_block <= checkpoint`, absent when the token has no row (including the 53,729 unplaced curve trades, 05 s14). `heal_*` -> null | T1 not measured; K1 last granule | status for 100 tokens; FE coverage logic (`fe:lib/tradingview/terminal-candle-coverage.ts:144`) must be run against a `complete` answer |
| M23 Open bundle `/open` | R15 `http_server.rs:3521-3550`: R5 + R12 + R13 + R11 + R8 + R9 in `tokio::join!`, about 17 to 19 statements, critical path = top traders | 17-19 statements, longest chain 7-9 | T1, T2, H2, TP1, HO1, HO2, TT1, CM1 (8, 04g section 1) + caches (B2, QR1) | critical path = TT1: 79 ms busiest, 8 ms median (05 s15) | compare the six parts to the single routes |
| M24 Funding `/funding` | A15 `token_deployer` + RPC `alchemy_getAssetTransfers`, 600 s cache (`http_server.rs:1832-1865`) | none in ClickHouse beyond one point read | **T1** (`creator`); RPC unchanged | T1 point read | none |
| M25 Wallet balances | A17 `quote_asset_decimals` once per process; RPC `eth_getBalance` / `balanceOf` (`http_server.rs:1602,1719`) | `quote_assets` unwritten in the new DB | USDG decimals from code constant (`fold/quotes.rs:36`: USDG 6) or seed `quote_assets` | n/a | n/a |
| M26 USD rates and quote symbols | A16 `quote_assets` every 60 s into RAM (`bin/evm_api.rs:46-66`); in-RAM `QuoteUsd` refreshers in BOTH `evm-api` and `evm-indexer` every 30 s (`quote_usd.rs:343`, 12 s budget, Coinbase fallback for ETH, `MAX_AGE` 300 s) | duplicate refreshers; USD at read time (E4); `RateState` reasons (`quote_usd_reason` 0..n) | **QR1** (`quote_prices_1m WHERE minute >= now() - 15 MINUTE`) once a minute + symbols from `quote_assets` (needs seeding) or the compiled verified table. `quote_usd_reason` needs a new mapping (no rate in 15 min = stale). No Coinbase fallback in the fold (04d 4.4 open point O3) | not measured (under 1,000 rows, ESTIMATE) | compare `quote_usd` for ETH and USDG vs `last_usd_per_quote_raw x 1e18`; fold was stopped on ft-1 (05 s16) so QR1 would be empty today |

### 2.6 Trading path (st-api)

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| M27 curve of a token | H1 `adapters.rs:36`; param `{token:String}` = `0x...` lowercase | `curve` empty string means none (`parse_curve_response` `adapters.rs:318-330`); new `tokens.curve` is 20 zero bytes for no curve; FixedString param and JSONEachRow return raw bytes | **T1** (`SELECT lower(concat('0x', hex(curve))) ... WHERE token = unhex(substring({token:String}, 3)) ORDER BY ver DESC LIMIT 1`); treat the zero address as `None` | one granule per part (ESTIMATE) | 20 tokens: curve equal to old |
| M28 listing facts (launchpad, curve, graduated, quote) | H2s `adapters.rs:40-46` | `graduated_block > 0` can never be true on rows from the old indexer (`graduated_block: 0` in `indexer.rs:3808`, `pool_lane.rs:653,1096`, `pool_launch.rs:299`, `evm_probe.rs:778`); `quote_token` empty = none vs zero = native ETH | **T1** (launchpad, curve, quote_token) + **P3** (`token_state.graduated`, `graduated_block`). Two reads or one join; `as_of_block` lets the engine refuse stale state. BEHAVIOUR CHANGE (E9): `route::resolve` (`hood/route.rs`) sends a graduated pons-v2 token to its v4 pool and a graduated Flap token to FlapDex only when `graduated` is true; today it is never true, so graduated tokens take the curve/portal route (INFERRED from `route.rs`: `PONS_V2_VENUE if listing.graduated => v4_route`). | not measured | Table-driven test over `route.rs` rows with real tokens: pons-v2 before/after graduation, flap native quote graduated |
| M29 v4 pools of a token | H3 `adapters.rs:52-59`: `pools` sorted by `(chain, pool_id)`, scans the chain's pools per call, `LIMIT 9`, >8 = refuse | O(pools of chain) | **P2** (`pools_by_token`, `kind='v4'`, `LIMIT 1 BY pool_id LIMIT 9`) | not measured (one granule per part, ESTIMATE) | compare pool sets for the venues in `route.rs` |
| M30 one v4 pool by id | H4 `adapters.rs:61-67` | `pool_id` as 0x hex String | **P1** (`pools WHERE pool_id = unhex(...)`) | not measured | `key.id()` equals stored id |
| M31 pool venue naming | old: `pool_lane.rs:494-509 name_pool` calls `launchpads::classify_v4_launch(hooks, fee, tick_spacing, tx log emitters, tx.to)` using the creating tx's receipt (`pool_lane.rs:470-480`); stored in `pools.venue` | new: `fold.rs:1632-1637` names a pool from the HOOK address only (`launchpads::by_hook`, else `"uniswap"` for a zero hook, else `"unknown"`); no receipts by default (`ST_EVM_FOLD_RECEIPTS` off) | `st-api` routes on `launchpad`/`venue` slugs `pons-v2`, `pools-instant`, `doppler`, `long-xyz`, `flap` (`hood/route.rs:30-42`). `pools-instant` (a v4 pool created in the token's own launch tx) and Long.xyz/Doppler launches that `classify_v4_launch` recognises by launcher or factory in the tx are NOT recognisable from the hook alone. INFERRED: those tokens would get `launchpad = 'uniswap'/'unknown'` and every trade refused as "unknown launchpad" until the fold adopts `classify_v4_launch` (needs the creating tx's log emitters) | n/a | compare `pools.venue` old vs new for every pool that exists in both |

### 2.7 Early buyers, indexer boot, bookkeeping, inserts

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| M32 Early buyers tab | does not exist | new feature, decision 7 | **EB1** + **HO2** + **EB2** + **CM1**; new route and FE tab (no consumer today) | MEASURED EB1: median 1,024 rows 6 ms; busiest 233,336 rows 23 ms (S16: 115,840 rows 13 ms) | n/a |
| M33a Boot: insert-once seed Q1 | `writer.rs:1352` | needed because candle MVs fold every insert; new schema uses `insert_deduplication_token` | none (retire) | removes a scan of every row above the watermark | n/a |
| M33b Boot: max ver Q9, cursors Q10/Q11, lane cursors Q18 | `writer.rs:1915,1933,2133` | writer-epoch `ver` scheme (`ver.rs:33-65`) | **K1** `checkpoints` (the fold uses `ver = block_number * 1048576 + log_index`, `fold/fold.rs:1211,1672`, no epoch) | last granule | restart test |
| M33c Boot: quote assets Q2, media Q3, cohorts Q4, mirror Q8, launches Q5-Q7, Q12-Q15, holder sets Q16, pool by id Q17, trade keys Q19 | `writer.rs` lines in 1.3 | read-backs of derived state | replaced by fold boot reads K2 (`token_board FINAL`), registry scans of `tokens FINAL` and `pools FINAL`, T2, K3 (section 1.5). Registry scans read whole tables at every boot | boot cost not measured (2.2M tokens, 1.77M pools) | restart and compare state hash with a cold rebuild |
| M34 Indexer INSERT `trades` / `trades_secondary` | `writer.rs:1402,2205,2188` | `TradeRowWire` columns differ | fold `trades` columns: token, block_number, log_index, block_time, tx_hash, side, trader, tx_from, market, market_kind, venue, quote_token, token_amount_raw, quote_amount_raw, fee_raw, tax_raw, fee_known, price_raw, usd_per_quote_raw, usd_source; one table for every swap (no secondary) | n/a | `ingest_log` row counts |
| M35 Indexer INSERT `tokens`, `pools`, `holders`, `token_holders`, `wallet_cohorts`, `quote_assets`, `image_mirror`, `watermark`, `lane_cursors` | `writer.rs:1434-2164` | see section 7.3 | fold writes `tokens`, `pools`, `balances`, `token_state`, `checkpoints`; NO writer for `token_meta`, `quote_assets`, `cohort_members` | n/a | n/a |
| M36 Image mirror | `rs/image_mirror.rs:348 (start), 822 (run_recorder)`; PUT `<lowercase 0x>.webp` to Azure `trenchersimg/token-images` via `st_common::image_push`; marker row in `pulse_evm.image_mirror`; API flag `image_mirrored` = marker equals current URI (A1 `mir` CTE) | new schema has no `image_mirror` table; `token_meta.image_uri` / `image_key` unwritten; the CDN key contract (`img.trenchers.ai/<token>.webp`, FE `image_mirrored` tri-state `fe:lib/hood-row-adapter.ts:184`) must be kept | An enrichment worker that reads `token_meta WHERE image_uri != '' AND image_key = ''`, PUTs, then writes the row with `image_key`. `image_mirrored = image_key != ''`. `st-common/src/image_push.rs` is shared with Solana and stays | n/a | count of `image_key != ''` vs old markers |
| M37 Cohorts (sniper, bundler, insider, dev) | in-RAM detectors in the old indexer (`is_snipe` `indexer.rs:178-180`, `is_bundle` 160-162, insider edge 195-206), rows in `wallet_cohorts` + `token_holders` counts; published only for `pons-v2` with a known deployer (`publisher.rs:376-378`) | detectors not built in the new fold (06 section 6; 05 s17 item 6); `cohort_members` has no writer; `token_state.*_known = 0` | Port the three detectors into the fold, write `cohort_members`, set `*_known`. Until then B1 returns nulls (same as non-Pons tokens today) and CM1 returns nothing | n/a | per Pons token: member sets old vs new |

---

## 3. Response-model mapping

Rust structs are in `crates/st-indexerd-evm/src/` (`read.rs`, `http_server.rs`, `candles.rs`, `publisher.rs`); FE types are in `fe:lib/hood-api.ts` and `fe:lib/hood-pulse.ts` on `origin/ft-1-hood`. Flags: **MEANING** = the number changes meaning; **NO SOURCE** = nothing in the new schema (or nothing written) can supply it; **NEW** = the schema offers it and the API does not expose it.

Units: in the new schema amounts are raw; every "scaled" figure needs `token_meta.decimals` (token) and `quote_assets.decimals` (quote), and BOTH are unwritten today (section 4.2). USD figures built as `price_raw x usd_per_quote_raw` (per raw token) or `... x supply_raw` (market cap) need NO decimals because they cancel (INFERRED arithmetic from 04d 4.3-4.4); a USD price per WHOLE token needs `x 10^token_decimals`.

### 3.1 `/pulse` row: `PulseRowUsd` (`http_server.rs:541-615`) = `PulseRow` (`read.rs:432-590`) + links + USD view -> FE `HoodPulseRow` (`fe:lib/hood-api.ts:85-282`) -> `hoodRowToTrenchesRow` (`fe:lib/hood-row-adapter.ts:149-266`)

| Field | Today (A1) | New source | Flag |
|---|---|---|---|
| `token` | `tok.token` hex string | `token_board.token` via `hex()` | hex -> FixedString(20) |
| `curve` | `tokens.curve` | `tokens.curve` (T1), zero bytes = none | sentinel; not in `token_board` |
| `name`, `symbol` | `tokens` (eth_call, sanitised) | `token_meta` (B2) | NO WRITER |
| `quote_token` | `tokens.quote_token` (one per token, chosen in RAM, can change after restart) | `tokens.quote_token`, fixed at launch (04d 4.5) | zero = native ETH in both |
| `quote_symbol` | in-RAM `QuoteUsd.symbol_for` from `quote_assets` | `quote_assets.symbol` | NO WRITER (verified table in `rs/verified_quotes.rs` is a fallback) |
| `stage` | multiIf in SQL | B1 multiIf | rule differs: E10 |
| `progress_approx` | `(raw_in-raw_out)/graduation_threshold` over 7 d for `quote_threshold` kinds, else venue `progress_bps/10000` | `progress_bps/10000` from state (Pons running net quote / threshold, Flap event, pools none) | MEANING: exact state vs approximation. FE hard-codes `meme_progress_approx: true` (`hood-row-adapter.ts:255`) |
| `graduation_threshold` | `threshold / 10^qd` | `tokens.graduation_threshold_raw / 10^qd` | needs quote decimals |
| `total_supply` | `tokens.total_supply / 10^td`, one `eth_call` | `token_state.supply_raw / 10^td`, minted minus burned from Transfers | MEANING: moves with mint/burn; tokens first seen mid-life carry only what the fold saw |
| `market_cap_quote` | `price x total_supply`, falls back to `curve_price_quote` (getReserves) before the first trade | `last_price_raw x supply_raw / 10^qd` | NO SOURCE before the first trade (`curve_price_quote` not stored; 04k decision 8 puts virtual reserves in `token_meta`, unwritten) |
| `trades`, `buys`, `sells` | counts over 7 d (board) | lifetime `trades`, `buys`, `sells = trades - buys` | MEANING (E5) |
| `traders` | `uniqExact(trader)` over 7 d | none in `token_state`/`token_board`; `candles_1m.traders` is a uniq sketch per minute; `token_trader_stats` row count is exact but a full per-token read | NO SOURCE on the board (FE falls back to it: `total_holders: row.holders ?? row.traders`, `hood-row-adapter.ts:221`) |
| `volume_quote` | `sumIf(quote/10^qd)` over 7 d, all trades with known decimals | `volume_quote_raw / 10^qd`, primary quote only | MEANING (E5, E6) |
| `last_price_quote`, `priceable` | `argMax(price)` by event order; fallback `curve_price_quote` | `last_price_raw x 10^(td-qd)`; `priceable = last_price_raw > 0` | price net of fee (E3); needs both decimals |
| `launch_block`, `launch_time_ms` | `tokens` | `launch_block` in B1; `launch_time` only in `tokens` (T1) | `launch_time` NOT in board |
| `last_block` | `max(block_number)` | `last_trade_block` | same |
| `fees_quote`, `fee_known_trades` | sum of `fee_raw/10^qd` | `fees_quote_raw / 10^qd`, `fee_known_trades` | MEANING (E13: tax separate) |
| `holders` | `th.holder_count` when `ledger_complete`, else NULL | `token_state.holders` when `ledger_ok = 1` | MEANING: covers every token, excludes zero, curve, Flap Portal, PoolManager, hooks only (`fold/fold.rs:422-434`) |
| `top10_pct` | `top10_raw*100/supply_raw` | `top10_raw*100/supply_raw` | same formula; supply from ledger |
| `dev_pct`, `dev_ever_held` | deployer balance row (rank 0) | `creator_balance_raw`, `creator_ever_held` | same; creator zero for Flap |
| `insiders`, `insider_pct`, `snipers`, `sniper_pct`, `bundlers`, `bundler_pct` | Pons + known deployer only (`publisher.rs:376-378`), `th` columns | `insider_count/_raw`, `sniper_*`, `bundler_*` gated by `*_known` | NO SOURCE: all `*_known = 0` (no detectors, `06` section 6) |
| `cohort_reason` | `th.incomplete_reason` 0..4 (1 history not walked, 2 arithmetic contradiction, 3 overflow) | none: `ledger_ok` only | reasons NOT carried; FE reads it (`HoodPulseRow.cohort_reason`) |
| `image_uri` | `tokens.image_uri` (Pons selectors) | `token_meta.image_uri` | NO WRITER |
| `bundlers` etc. | see above | | |
| `high_price_quote` | `max(price)` over the 7-day window on the board, over all history on a one-token read | `ath_price_raw x 10^(td-qd)` lifetime | MEANING on the board (7 d -> lifetime) |
| `quote_decimals`, `quote_decimals_known` | `tokens` | `quote_assets.decimals` | NO WRITER |
| `description`, `socials`, `twitter`, `telegram`, `website` | `tokens`, classified by `socials.rs` | `token_meta.description/socials`, same classifier | NO WRITER |
| `image_mirrored` | `mir` CTE: marker equals current URI | `token_meta.image_key != ''` | NO WRITER |
| `launchpad` | `tokens.launchpad` else `trade_venue` (`if(venue='pons','pons-v2',venue)`) | `token_board.launchpad` (`pons-v2`, `flap`, pool venue slug) | FE reads `row.venue` (`hood-row-adapter.ts:256`, `hood-api.ts:101-104`), which `/pulse` never emits (prior audit section 5): polled rows get the neutral pill. Fix in either side |
| `deployer_known` | `deployer != ''` | `tokens.creator != zero` (T1) | no FE reader found |
| `quote_usd`, `quote_usd_source`, `quote_usd_reason` | in-RAM rate now; reason from `RateState` | QR1 now, or `last_usd_per_quote_raw` at the last trade | reason NO SOURCE; MEANING (E4) |
| `price_usd`, `market_cap_usd`, `volume_usd`, `high_price_usd` | quote figure x current rate | `last_price_raw x last_usd_per_quote_raw (x 10^td)`, `... x supply_raw`, `volume_usd`, `ath_price_usd_raw (x 10^td)` | MEANING (E4); `volume_usd` sums all quotes |
| NEW, not exposed | | `volume_usd_24h`, `liquidity_quote_raw`, `liquidity_token_raw`, `liquidity_known`, `liquidity_market(_kind)`, `net_quote_raw`, `graduated_block`, `graduation_market`, `ath_block`, `as_of_block`, `cohort *_known`, `asset_kind`, `launch_kind` (tokens), `creator` (named so), early buyers | |

FE-side Solana leftovers on this path (CODE): the adapter emits a Solana-shaped row with `mint: row.token`, `sol_volume_lamports: 0`, `sol_volume: 0`, `migrated_at: null`, `lp_burned`, `meme_source`, `meme_progress` (`hood-row-adapter.ts:178-266`); `HoodTradeFrame.mint` and the whole frame family keys on `mint` (`fe:lib/hood-pulse.ts:117-215`).

### 3.2 `/overview`: `OverviewOut` (`http_server.rs:980-1003`) -> FE `HoodTerminalOverview` (`hood-api.ts:324-368`)

All of 3.1, plus:

| Field | Today | New source | Flag |
|---|---|---|---|
| `liquidity_quote`, `liquidity_usd`, `liquidity_source` | RPC `getReserves` quote reserve, Pons curves only, `"curve"` | `token_state.liquidity_quote_raw` (running reserve) + `token_meta.curve_virtual_quote_raw` for "2 x (virtual + running)"; `liquidity_known` | MEANING (E8); NO WRITER for the virtual reserve; v3/v4 liquidity decoders not built (05 s17 item 6) |
| `high_market_cap_quote/usd`, `high_supply_basis` | `high_price x total_supply` | `ath_price_raw` (and `ath_price_usd_raw`) `x supply_raw` | supply is today's, as before |
| `windows.stats_{1m,5m,30m,1h,6h,24h}` (`WindowOut` 797-830) | A3 | H2 | see M8: volume_quote windows, sells, `uniq` approximation |
| `windows.buy_fee_pct`, `sell_fee_pct` | `newest_fee_bps_sql` (`read.rs:682`): newest trade per side `fee_raw/quote_amount_raw*10000`, NULL when `fee_known = 0` | none | NO STATEMENT |

### 3.3 `/board` and `/tokens/{t}`: `BoardRowOut` (`http_server.rs:685-707`, `BoardRow` `read.rs:297`) -> FE `HoodBoardRow` / `HoodTokenRow` (`hood-api.ts:50-84,649`)

`token`, `name`, `symbol`, `image_uri`, `venue`, `quote_token`, `trades..traders`, `volume_quote`, `last_price_quote`, `priceable`, `first_block`, `last_block`, `last_trade_ms`, `description`, `socials`, `image_mirrored`, `launchpad`, `twitter`, `telegram`, `website`, `quote_symbol`. Sources as in 3.1; plus `first_block` = `min(block_number)` of the trades in the window (NOT the launch block: MEANING) -> `launch_block`; `last_trade_ms` -> `last_trade_time x 1000`; `venue` -> `launchpad`.

### 3.4 Tape: `TerminalTradeOut` (`http_server.rs:3266-3296`), `TerminalTradesResponse` 3298 -> FE `HoodTerminalTradeRow`, `HoodTerminalTradesPage` (`hood-api.ts:740-779`)

| Field | Today | New | Flag |
|---|---|---|---|
| `tx_hash`, `block_number`, `log_index`, `side` | `trades` | `trades` (tx_hash FixedString(32), side Enum8) | hex/enum |
| `trader` | E1 | `trades.trader` (beneficiary) | MEANING |
| `quote_amount`, `token_amount`, `quote_amount_raw`, `token_amount_raw` | stored amounts (gross buy / net Pons sell) | gross; raw as decimal string of UInt256 | MEANING (E2); UInt256 |
| `price_quote` | `PRICE_SQL` | `price_raw x 10^(td-qd)` | E3 |
| `price_usd`, `market_cap_quote`, `market_cap_usd` | price x CURRENT rate x CURRENT supply | `price_raw x usd_per_quote_raw`; market cap at the row's own price x current supply | MEANING (E4) |
| `ts`, `block_time_ms` | `DateTime64(3)` | `block_time` seconds | E12 |
| `is_dev` | `trader = tokens.deployer` | `trader = tokens.creator` | creator zero for Flap/pool tokens |
| `is_sniper`, `is_bundler`, `is_insider` | `wallet_cohorts` LEFT JOIN | CM1 matched in memory | NO WRITER -> always false |
| `quote_token`, `quote_usd`, `quote_usd_source`, `next_cursor`, `trader` echo | | same | |
| NEW | | `tx_from`, `fee_raw`, `tax_raw`, `market`, `market_kind`, `venue`, `usd_source` | NEW |

### 3.5 Holders: `HolderOut` (`http_server.rs:2010-2036`), `HoldersResponse` -> FE `HoodTerminalHolder(sPage)` (`hood-api.ts:780-833`)

`wallet`, `rank` (old: stored rank; new: computed by the API from HO1 order), `balance_raw` (string), `pct` (balance/supply), `is_dev` (`wallet_cohorts.is_dev`; new: wallet = creator), `is_sniper/is_bundler/is_insider` (CM1, NO WRITER), `buy_count/sell_count/bought_*/sold_*` (old: whole-history aggregate of the token's trades over `(trader, decimals-known)`; new: HO2 from `token_trader_stats`, MEANING E1/E2/E4), `bought_usd/sold_usd` (old: quote x now; new: `spent_usd`/`received_usd`), `avg_buy_quote`, `remaining_quote`, `remaining_usd`, `unrealized_pnl_*` (computed in `holder_enrichment` `http_server.rs:2062-2084` from balance and price; unchanged, needs decimals), `native_balance(_at_ms)` (RPC, unchanged). `HoldersResponse.count` (holder_count, `ledger_complete`, `cohort_reason`): see 3.1. `ledger_complete` -> `ledger_ok`; `cohort_reason` NO SOURCE. Coverage: only the stored top 100 (`ST_EVM_HOLDER_TOP_N`) for tracked tokens today; every holder for every token in the new schema (E7). Rank 0 "deployer row even when zero" has no equivalent: `creator_balance_raw` is in `token_state`.

### 3.6 Top traders: `TraderOut` (`http_server.rs:2982-3023`), `TopTradersResponse` -> FE `HoodTerminalTopTrader(sPage)` (`hood-api.ts:834-893`)

`wallet` (E1), `is_dev/is_sniper/is_bundler/is_insider`, `bought_quote/sold_quote/bought_tokens/sold_tokens/buy_count/sell_count` (old: rollup or trades, 90-day cut, scaled by one `max(qd)`; new: TT1 lifetime, raw sums `/ 10^dec`), `realized_pnl_quote` (same average-cost formula, now over `spent_quote_raw`/`received_quote_raw` where received is NET of fee and tax: MEANING for sells), `bought_usd/sold_usd/realized_pnl_usd` (E4), `first_ts/last_ts` (`first_time/last_time`), `remaining_tokens/remaining_pct/remaining_quote/remaining_usd/avg_*` (derived in `trader_unrealized`, `bought - sold`, not the real balance; EB2 would give the real balance: design choice), `unrealized_pnl_*`, `total_pnl_*`, `native_balance`, `funder`, `funder_label`, `funded_ms` (RPC + static labels `known_funders.rs`, unchanged). Response envelope: `price_quote`, `quote_token`, `quote_usd`, `source: rollup or trades` (loses meaning).

### 3.7 Dev tokens: `DevTokenOut` (`http_server.rs:2238-2256`), `DevTokensResponse` -> FE `HoodTerminalDevToken(sPage)` (`hood-api.ts:894-919`)

`token` (D1), `name`, `symbol` (B2, NO WRITER), `launch_block` (D1), `ts_ms` (launch time: NOT in D1, section 4.3 N3), `market_cap_usd`, `high_market_cap_usd`, `volume_usd`, `graduated` (D2), `creator` (T1), `total` (`uniqExact(token)` over the creator's rows), `count`.

### 3.8 Candles: `Candle` (`candles.rs:163-175`), `CandlesResponse` (`http_server.rs:1932-1946`) -> FE parse in `fe:lib/tradingview/pulse-candles.ts:2775-2830`, meta `HoodCandlesMeta` (`hood-api.ts:920-927`)

`ts`, `open/high/low/close` (old: quote per token scaled at SQL time; new: raw price scaled by the API), `volume_quote`, `volume_token`, `trades`, `buys`, `sells` (= trades - buys), envelope `token`, `res`, `from`, `to`, `count`, `quote_token`, `quote_symbol`, `quote_usd`, `quote_usd_source`, `source` (`ladder1s` / `ladder1m` / `trades`: MEANING gone). New optional unit `usd`. `quote_symbol` NO WRITER (verified table fallback).

### 3.9 Marks: `MarksResponse` (`http_server.rs:2558-2575`), `MarkBucketOut` 2546, `MarkRowOut` 2532 -> FE `fe:lib/tradingview/terminal-marks.ts:60-200,445`

`mint` (the token address), `bucket_secs`, `served_from/to`, `cohorts_settled` (old: the holder ledger vouched; new: `*_known` flags), `unsupported[]`, `sol_usd` (a QUOTE USD rate under a Solana name), `quote_token`, `count`, `marks[{bucket_ts, kind, count, buys, sells, top[{ts, side, trader, sol_amount (a QUOTE amount), usd, signature (tx hash)}]}]`, `events` (always empty). Leftover Solana names are part of the shared datafeed contract (`terminal-marks.ts:71-72,197`) and cannot be renamed on one side.

### 3.10 Status: `StatusResponse` (`http_server.rs:2823-2866`) -> FE `HoodTerminalStatus` (`hood-api.ts:369-390`)

`status`, `complete`, `reached_birth`, `birth_block`, `have_from`, `have_to`, `heal_from`, `heal_to`, `following_trades`, `adoption`. Sources and rewrite: M22. `have_to` = watermark `last_block` -> checkpoint block.

### 3.11 Search: `SearchHit` (`http_server.rs:2355-2364`) -> FE `HoodSearchHit` (`hood-api.ts:953-962`)

`token`, `name`, `symbol`, `image_uri`, `launch_block`, `launch_time_ms`, `graduated`. S1/S2 return `token, name, symbol, image_key` only: `image_uri` (NO WRITER), `launch_block`, `launch_time_ms` (T1), `graduated` (`token_state`) need extra reads (M4).

### 3.12 Wallet balances, funding

`WalletBalancesOut`/`WalletAssetOut` (`http_server.rs:1556-1590`) and `FundingOut` 1823: RPC-sourced; ClickHouse needed only for `creator` (T1) and the stable asset's decimals.

### 3.13 Live frames (`publisher.rs:198-480`) -> FE `fe:lib/hood-pulse.ts:40-330`

| Frame | Body fields (CODE) | Old-schema semantics embedded |
|---|---|---|
| `terminal_trade` | chain, mint, side, trader, quote_token, quote_amount, token_amount, `*_raw`, price_quote, quote_usd, quote_usd_source, price_usd, market_cap_quote/usd, ts, block_time_ms, block_number, log_index, tx_hash, is_dev/sniper/bundler/insider, fee_quote, seq, epoch | `trader` = payer (E1); amounts as stored (E2); `quote_amount` scaled with decimals from the indexer registry; `price_usd` with the 30 s in-RAM rate AT PUSH TIME; `is_dev` = trader equals deployer; `fee_quote` includes the Pons snipe tax (E13) |
| `new`, `metadata_update` | `TokenCard`: token, curve, deployer, quote_token, name, symbol, image_uri, description, socials, links, total_supply, token_decimals, decimals_known, quote_decimals, quote_decimals_known, graduation_threshold, curve_price_quote, launch_block, launch_time_ms, graduated, stage, + `CardLive` (last_price_quote, market_cap_quote, last_trade_ms, trades_5m, buys_5m, sells_5m, volume_5m_quote) + `launchpad` | carries `deployer`, `curve`, decimals, `curve_price_quote`: all old-registry facts; max one per token per second (`board_cards.rs:40` `CARD_WINDOW_MS`) |
| `cohort_update` | CohortState: holders, top10_pct, dev_pct, dev_ever_held, insiders, insider_pct, snipers, sniper_pct, bundlers, bundler_pct, cohort_reason | only on change; Pons-with-deployer rule |
| `stats` | price_quote, price_usd, market_cap_*, quote_usd, last_ts_ms, `w5m` (trades, buys, sells, volume_*, USD views) | in-RAM vitals (`vitals.rs:23,26`, `BAR_SECS` 60, `WINDOW_MS` 5 min; `RECENT_CAP` 4,000 per the indexer audit) |
| `bar` | res_secs (60), bar{t,o,h,l,c,v,n}, closed, quote_usd | in-RAM one-minute fold, not stored |
| `status` | the `StatusResponse` | M22 |
| `resync` | reason, skipped | emitted after a dropped frame |

FE ordering uses `seq` to decide whether a polled answer or a frame is newer (`fe:lib/terminal-source-hood.ts:87,160`). A new publisher must keep monotonic `seq` and a restart-visible `epoch`.

---

## 4. Coverage in both directions

### 4.1 Every statement in `queries.py`: consumer and data

"Consumer exists" = code that would run the statement exists in the repo today. The API and the trading path still read `pulse_evm` (CODE), so the answer for every product statement is "no, to be written"; the column below says what the consumer will be.

| Id | Intended consumer | Consumer code exists | Rows exist to read |
|---|---|---|---|
| B1 | `/pulse` (M1), `/board` (M2) | no | yes (`token_state` -> `token_board_mv`), but see N3, N4 |
| B2 | board, token page, dev tokens, search names/images/decimals | no | **NO**: `token_meta` has no writer |
| T1 | token identity everywhere; st-api `curve_of`/`listing_of`; status; funding; marks | no (old: A13,A14,A15,H1,H2s) | yes (`tokens`) |
| T2 | header, `/tokens/{t}`, holders summary, top-traders price | no | yes (`token_state`) |
| H2 | overview windows | no | yes (`candles_1m`) |
| TP1 | tape, `/trades` | no | yes |
| TP2 | tape paging (`before`) | route param exists, FE never sends it | yes |
| TP3 | tape `trader=` | route param exists, FE never sends it (`trades-table.tsx` skips it for read-only sources) | yes |
| C1, C2, C3 | `/candles` | no | yes |
| C2U | none today: the FE has no USD series for Hood (`pulse-candles.ts:2760`) | no | yes |
| HO1, HO2 | holders tab | no | yes (`balances`, `token_trader_stats`) |
| EB1, EB2 | Early Buyers tab (NEW, decision 7) | no route and no FE | yes |
| TT1 | top traders | no | yes |
| D1, D2 | dev tokens | no | yes (D2 needs B2 for names) |
| S1, S2 | search | no | **NO**: `token_meta` has no writer |
| CM1 | tape flags, holders flags, top-trader flags, marks | no | **NO**: `cohort_members` has no writer, no detector |
| M1 | marks | no | yes for dev marks; cohort marks need CM1 |
| P1, P2, P3 | st-api `v4_pool`, `v4_pools_of`, `listing_of` (old SQL H4, H3, H2s) | st-api code exists, on the OLD tables | yes (`pools`, `pools_by_token`, `token_state`); venue naming caveat N2 |
| QR1 | USD rate loader for the API | no (rates are in-RAM today; the fold has its own boot read `fold.rs:615`) | yes while the fold runs; the fold is stopped on ft-1 (05 s16) |
| K1, K2, K3 | `evm-fold` boot and first-touch | yes, as differently-worded statements: K1 `fold/run.rs:85`, K2 `fold/fold.rs:599`, K3 `fold/fold.rs:680` | yes |
| K4 | audit of rows written per window | **no**: nothing in `foldv3` selects from `ingest_log` | yes |
| K5 | low-rate recount of one token | **no**: no sampler exists (`scripts/hood/compare_backfill.sql` compares two databases built from the same blocks, a different statement) | yes |

Statements with no consumer in any plan: C2U and EB1/EB2 are new features awaiting product work; K4 and K5 are unbuilt jobs; TP2/TP3 serve route parameters nobody sends.

### 4.2 Data that nothing writes in the new world

| Table / column | Needed by | Old writer (CODE) | New writer |
|---|---|---|---|
| `token_meta` (decimals, name, symbol, supply, image, description, socials, curve virtual reserves) | every scaled number, board names, search, image flag, liquidity | `resolve_metadata` `indexer.rs:2909-2966` (4 to 7 `eth_call` per token, 64 tokens per pass), `resolve_media` 2862-2900 (Pons selectors), `resolve_curve_prices` 2986-3015, written into `tokens` | NONE. `04c:81,103` assigns it to "an enrichment worker"; `06` section 6: "`token_meta` and enrichment ... not built yet". `fold/rows.rs` has no `token_meta` row type |
| `quote_assets` (symbol, name, decimals, `asset_class`, `quote_priority`, `usd_method`) | quote symbol on every row, decimals of the quote, wallet-balance stable decimals | `indexer.rs:1013-1052` -> `write_quote_assets` `writer.rs:1493` (once per asset, from `eth_call`) | NONE. `04c:90` says "operator". The fold hard-codes decimals and priority in `fold/quotes.rs:30-47` (USDG 6, cbBTC 8, else 18; priority by symbol) from `verified_quotes.rs::ROBINHOOD_QUOTE_ASSETS`. No seed SQL exists in `migrations/clickhouse-robinhood/` or `scripts/hood/` |
| `cohort_members` and `token_state.sniper_known/bundler_known/insider_known` | sniper/bundler/insider flags and strips | `indexer.rs` detectors + `write_wallet_cohorts` | NONE (`06` section 6) |
| `token_meta.image_key` and the CDN PUT | `image_mirrored`, images | `image_mirror.rs` worker + recorder | NONE |
| `token_state.liquidity_*` for Uniswap v3 and v4, and Flap/v2 `liquidity_known` | liquidity for pool tokens | n/a (old shows Pons curves only, by RPC) | partial: Pons curve accounting `liquidity_known = 1`; v2 `Sync` reserves with `known = 0`; no v3/v4 (`06` section 5) |
| `archive_exports` and the export job | disk retention of `raw_logs` | n/a | NONE (`06` section 6) |
| Automatic reorg repair | `reorg_log` status `needs_operator` halts the fold | none (old indexer never detected reorgs, indexer audit 2.3) | NONE (halts, `06` section 1 step 2) |

### 4.3 API needs that have no statement, or whose statement does not cover the need

| Id | Need | Gap |
|---|---|---|
| N3 | Token launch time (`launch_time_ms`): board age (`fe:lib/hood-row-adapter.ts:149-262`), dev-tokens `ts_ms` (`DevTokenOut`), search `launch_time_ms` | `token_board` and `tokens_by_creator` have no time column; only `tokens.launch_time` (T1) and `blocks.block_time` (by block number). D1 and B1 would need a per-row T1 batch or a new column |
| N4 | Lifetime distinct traders (`traders` on the board and header; FE falls back to it for `total_holders`) | no column in `token_state`/`token_board`; H2 gives a per-minute sketch; `token_trader_stats` can be counted per token but not for a board of 200 |
| N5 | `buy_fee_pct` / `sell_fee_pct` ("tax now") on the header | no statement; needs the newest buy and newest sell of the token from `trades` (`fee_raw / quote_amount_raw`, `tax_raw`, `fee_known`) |
| N6 | H2 window volumes in quote units for all six windows | H2 as printed selects dollar sums per window but `volume_quote_raw` only for 24 h (04g H2) |
| N8 | Search: launch fields, `graduated`, `image_uri`, launch-time ordering | S1/S2 return four columns; order by `ver` |
| N9 | Marks interval and kind regrouping | M1 is fixed to 1 minute and groups by trader |
| -- | `status` | no statement needed (compose T1 + K1 + `graduated`), but the verdict function changes (M22) |
| -- | `cohort_reason` 1 to 4, `incomplete_reason` | no column |
| -- | `quote_usd_reason` | no equivalent of `RateState` |
| N15 | `curve_price_quote` before the first trade (market cap of an untraded token) | not stored; `token_meta.curve_*` unwritten |
| N16 | Tokens whose launch or pool precedes the start block, and the 53,729 unplaced curve trades (0.16%) | no `tokens` row, so their trades are orphans (`06` section 5; 05 s14) |

### 4.4 The specific checks asked for

| Question | Answer (CODE unless marked) |
|---|---|
| Token metadata source `token_meta`: is anything writing it? | No. In the EVM scope the only mention of the table is its DDL (`migrations/clickhouse-robinhood/0001_init.sql:106-107`); the other `git grep token_meta` hits are Solana code and an unrelated RPC helper `token_meta(...)` of the OLD pool lane (`pool_lane.rs:1402`, not a ClickHouse writer). `fold/rows.rs` lists the tables the fold can insert into and `token_meta` is not one. The old indexer wrote name/symbol/decimals/supply/media into `tokens`; that code is the natural donor (`indexer.rs:2862-3015`, `http_rpc.rs:655,769-778`) |
| Image mirror markers | `pulse_evm.image_mirror` has no counterpart table; the marker is meant to become `token_meta.image_key`. The worker `image_mirror.rs` reads URIs from the in-RAM registry, not from ClickHouse, so it cannot be pointed at the new database without a source of `image_uri` |
| `quote_assets` population | no writer, no seed (section 4.2) |
| Wallet cohort flags on tape rows | CM1 empty -> `is_sniper = is_bundler = is_insider = false`; `is_dev` can be computed from `tokens.creator` |
| "Funding" | RPC `alchemy_getAssetTransfers` (`rs/http_rpc.rs:239`, `http_server.rs:1183`) + static `known_funders.rs` (intentionally empty, `known_funders.rs:1-40`) + deployer from T1. No ClickHouse change except the `creator` read |
| Status route | M22: no statement, verdict rewrite |
| `/open` bundle composition | M23: T1, T2, H2, TP1, HO1, HO2, TT1, CM1 (+ B2, QR1 caches) vs 17-19 statements. The response struct `OpenResponse` (`http_server.rs:3489-3500`) keeps its six parts; each part needs the field changes of section 3 |

---

## 5. Other dependents of the old schema

### 5.1 Redis (the push path)

| Item | Detail (CODE) |
|---|---|
| Channel | `robinhood:pulse:events` (`st_common::redis_keys::pulse_events("robinhood")`, `crates/st-common/src/redis_keys.rs:186`; asserted at `:473`); message `<token>` + `|` + `{json}`; published by the indexer's `Publisher` (`rs/publisher.rs:502-506`) in batches of 128, never on the ingest path, dropped when Redis is down with a `resync` owed (`publisher.rs:28-58`); only frames for blocks above the process's boot floor |
| Consumers | `st-ws-server` subscribes one task per chain in `WS_CHAINS`, DEFAULT `robinhood` when unset (`st-ws-server/src/redis_bridge.rs:690-705,716-760`; `main.rs:525-537`); no manifest sets `WS_CHAINS` (`git grep WS_CHAINS` hits only `k8s/testing/evm/README.md`), so any `st-ws-server` built from this branch subscribes to it. Sessions receive it after `set_pulse_chains` (`fe:lib/ws.ts:2554-2581`) |
| Not consumers | `st-api` subscribes to the bare Solana channel only (`exec_context.rs:72`, `price_publisher.rs:41`, `callouts_live.rs:62`, all `"pulse:events"`); no other crate subscribes |
| Does `evm-fold` publish? | **No.** `grep -n -i "redis\\|publish\\|pubsub" crates/st-indexerd-evm/src/foldv3/*.rs` returns only `ws.rs:2` and `ws.rs:130`, which are about the `newHeads` WebSocket HEAD SIGNAL ("publishes the highest block number seen. It is never a source of rows"). `06` section 6 lists "the Redis publisher" under "Not built yet". Env: the `evm-fold` container has no `REDIS_URL` in `evm-lane.yaml:395-425` |
| What must change on replacement | All eight frame kinds stop. The FE then lives on polls: board every 4 s, terminal 4 s / 15 s / 60 s. The chart's live bar and tape rows come from `bar` and `terminal_trade` frames, not REST (`fe:lib/tradingview/trenchers-datafeed.ts:10806-10860`; prior audit: the REST resync cadence for Hood is not determined), so the live edge of a chart would stall until a REST refresh. A publisher is needed that (a) emits the 8 shapes of 3.13, (b) fills decimals-scaled fields from `token_meta`/`quote_assets` (NO WRITER), (c) keeps monotonic `seq` and a restart-visible `epoch`, (d) tolerates that the fold commits 20-block windows about 2.1 s after the block's own timestamp (05 s10) while the old socket fast path flushed after a 150 ms settle (`indexer audit L10`; INFERRED latency difference), (e) computes `is_dev`/cohort flags from state |
| Frame semantics that embed old-schema meaning | `trader` (E1), amounts as stored (E2), `price_usd` at push time with a 30 s in-RAM rate (E4), `quote_amount` scaled by registry decimals, `fee_quote` including Pons snipe tax (E13), `curve_price_quote`, `deployer`, `status` frame body = `StatusResponse`, `stage` = new/migrated only on cards |

### 5.2 The "wanted" set loop

| Item | Detail |
|---|---|
| Key | Redis ZSET `robinhood:holders:wanted` (`redis_keys.rs:169,208`; test `:440`) |
| Writer | `evm-api` `WantedPublisher` (`rs/wanted.rs:240-290`, ZADD at 258, throttle 60 s per token, queue 4,096) fed by board, pulse, overview (`http_server.rs:742,1022,1903`) |
| Reader | `evm-indexer` every 10th tick (`wanted.rs:297-330`, `ZREVRANGEBYSCORE` at 312), TTL 1,800 s (`ST_EVM_HOLDER_WANTED_TTL_SECS` in `evm-lane.yaml:307,476`) |
| Purpose | widens the tracked set of the in-RAM holder ledger beyond the newest 500 launches |
| After replacement | Obsolete: `balances` holds every token's ledger; the API need not call `want()` and `evm-fold` never reads the key. Remove `WantedPublisher::from_env` from `evm_api.rs:45` and the `REDIS_URL` env from the `evm-api` Deployment (`evm-lane.yaml:470-476`) |

### 5.3 `st-api` `/hood/*`

Reads: H1 to H4 (section 1.4), no other ClickHouse use. Everything else on that path is chain-sourced: quote by `eth_call` on the curve or router, min-out from it, token decimals from the chain (`hood/trade.rs:550`), balances and fills from the chain and receipts (prior audit 4.3). What it needs from the market-data store: per token `launchpad`, `curve`, `graduated`, `quote_token`; per pool the v4 `PoolKey` fields and `venue`.

Required when the old indexer is replaced:

1. Rewrite the four SQL constants for the new tables and parameter style (FixedString params, `hex()`/`lower(concat('0x', ...))` on output; `JSONEachRow` would otherwise carry non-UTF-8 bytes). `TOKENS_CHAIN`/`chain` params disappear.
2. Treat zero-address `curve` as "none" and keep `quote_token = zero` as native ETH (`route.rs:51-52`: native is `Address::ZERO`, `None` when the row has none; `route.rs:102,113` compare `== Some(Address::ZERO)`).
3. Read `graduated` from `token_state` (P3). BEHAVIOUR CHANGE (N10): the current read `argMax(graduated_block, ver) > 0` is never true because every writer stores `graduated_block: 0` (`indexer.rs:3808`, `pool_lane.rs:653,1096`, `pool_launch.rs:299`, `evm_probe.rs:778`); so `resolve` never takes the graduated branches today (`route.rs`: `PONS_V2_VENUE if listing.graduated => v4_route`, `flap_dex_on_portal`). With P3 a graduated Pons token is routed to its v4 pool and a graduated Flap token to `FlapDex`. INFERRED consequence: the first release on the new schema changes live routing; test each row of the route table in `route.rs:1-25` with real tokens.
4. Pool venue slug (N2): `route.rs` selects by slug `pons-v2`, `pools-instant`, `doppler`, `long-xyz`, `flap`. The old pool lane names a pool from the creating tx (`classify_v4_launch`, `pool_lane.rs:494-509`); `evm-fold` names it from the hook alone (`fold.rs:1632-1637`). Slug `pons-v2` is safe (MEME_HOOK maps to `"pons-v2"`, `launchpads.rs:376-380`; `st-evm-exec` `PONS_V2_VENUE` = `"pons-v2"`, `routes/mod.rs:45`). The others are not recoverable from the hook (INFERRED).
5. The setting `ST__HOOD_TRADING__TOKENS_CLICKHOUSE_URL` keeps naming a server, not a database, so the move is a code change in the SQL text, not an env change.
6. `MAX_POOLS_READ` rule (more than 8 pools = refuse) stays in the application (04g P2 note).
7. 3 s timeout and fail-closed behaviour: unchanged.

`st-evm-exec` assumptions (CODE): it takes an `ExecRoute` from the caller and re-checks it through the `Store` port (`curve_registered`, `pool_registered`, `flap_listed`); it has no ClickHouse knowledge; it hard-codes the slug `"pons-v2"`. Nothing in `st-evm-exec`, `st-evm-core` or `st-evm-signing` needs to change for the schema move itself.

### 5.4 Postgres

| Table (migration `20261122210001_evm_trading.sql`, `20261122210004_evm_orders_route.sql`) | Holds | Link to token facts |
|---|---|---|
| `evm_wallets`, `evm_nonces`, `evm_orders`, `evm_trades`, `evm_positions`, `evm_fee_ledger`, `evm_approvals` | the user's wallets, orders, fills (from receipts), positions, fees owed, allowance queue | `token TEXT CHECK (token ~ '^0x[0-9a-f]{40}$')` (lines 38, 102, 151, 171); NO SQL join to ClickHouse and no foreign table. `evm_trades` comes from receipt logs, `evm_positions` is recomputed from it |
| Reader of `evm_positions` | `PgEvmPositionsRepo::list_for_user` (`st-db/src/repo_evm_positions.rs:281`): no non-test caller | none |

Nothing in Postgres needs to change. A future positions screen would join in the API: balance and price from `token_state` (T2) and decimals from `token_meta`.

### 5.5 Cron, jobs, one-off processes

| Item | Detail |
|---|---|
| Image mirror worker | in `evm-indexer` (M36) |
| Quote-rate refresher | in BOTH `evm-api` (`bin/evm_api.rs:33-35`) and `evm-indexer` (`evm_indexer.rs:410-411`), every 30 s, RPC `eth_getLogs` + Coinbase |
| Quote-asset reload | `evm-api` every 60 s (`evm_api.rs:46-66`) |
| MV population pass | operator-run `EVM_MV_PASS=1 migrate.sh` (stops the writer); dies with the old schema |
| `evm-probe` | diagnostic binary in the `evm-indexer` image; writes `trades` into `pulse_evm` if `ST_EVM_CH_URL` is set (`evm_probe.rs:381,459`); deploy deletes `deployment/evm-probe` (`deploy-ft-1st.yml:736`) |
| `evm-fold` Jobs | `evm-fold-replay-job.yaml`, `evm-fold-backfill-job.yaml`, `scripts/hood/*.sh` (archive load, replay, parallel backfill, compare, drop folder) |
| No cron | `git grep -l -i "CronJob" -- k8s/testing/evm` returns nothing; there is no scheduled job for the lane |

### 5.6 Code that must stay when `evm-indexer` is retired

`evm-fold` imports `crate::venues` (pons, flap, uniswap_v4, curve), `crate::onchain_quotes` (7 uses, incl. `median`, `V3_FACTORY`), `crate::abi`, `crate::http_rpc`, `crate::ch_auth`, `crate::verified_quotes`, `crate::transport`, `crate::rpc` (counts from `grep -h "crate::" fold/*.rs`). Removable with the old indexer: `indexer.rs` (8,650 lines), `indexer/*`, `writer.rs`, `holder_ledger.rs`, `pool_lane.rs` + `pool_lane/*`, `publisher.rs` (until re-homed), `vitals.rs`, `board_cards.rs`, `wanted.rs`, `quote_usd.rs`, `image_mirror.rs` (until re-homed), `bin/evm_indexer.rs`, `bin/evm_probe.rs`, and, with the API move, `read.rs`, `candles.rs`, `coalesce.rs`, `tape.rs`, `http_server.rs` (largely rewritten). INFERRED from imports; not compiled.

---

## 6. Deployment wiring

### 6.1 What exists

| Item | Detail (CODE) |
|---|---|
| Binaries | `evm-indexer`, `evm-api`, `evm-probe`, `evm-fold` (`Cargo.toml` `[[bin]]`; `docker/Dockerfile:106-111`) and the unused Hood v2 skeleton `st-indexerd-evm` (`main.rs`, all roles stubs) |
| Images | Dockerfile targets `evm-api` (CMD `evm-api`, `Dockerfile:251-254`) and `evm-indexer` (CMD `evm-indexer`; also carries `evm-probe` and, new, `evm-fold`; `Dockerfile:267-271`). Built by `build-images.yml:136-157` and `deploy-ft-1st.yml:501-522`. `evm-fold` has no image of its own: the Deployment runs `command: ["evm-fold"]` from the `evm-indexer` image (`evm-lane.yaml:395-396`) |
| Manifests | ONLY `k8s/testing/evm/`: `evm-lane.yaml` (ConfigMap `clickhouse-evm-config`, StatefulSet `clickhouse-evm`, Service, Deployments `evm-indexer` / `evm-fold` / `evm-api`, Service and Ingress `t-hood-__NS__.trenchers.ai`), `evm-fold-replay-job.yaml`, `evm-fold-backfill-job.yaml`, `bootstrap.sh`, `migrate.sh`, `secrets.example.yaml`, `README.md` |
| Node | a pool `<ns>evm` (e.g. `ft1evm`), one `Standard_D4ps_v6`, tainted `workload=<ns>-evm`; `deploy-ft-1st.yml:668-678` deploys the lane only if a Ready node with that label exists |
| Deploy | `deploy-ft-1st.yml` renders `evm-lane.yaml` with `__NS__`/`__SHA__`, applies the `data` tier (ClickHouse), runs `migrate.sh`, applies the `app` tier (which now includes `evm-fold`, replicas 1, `Recreate`), waits for `evm-api` and `evm-indexer` rollouts, smoke-tests `/healthz`, `/robinhood/pulse?limit=2` and that `/base/pulse` answers 404 (`:744-751`) |
| Env naming the database or tables | none for the old schema: `pulse_evm` is a string literal in `evm_api.rs:37`, `evm_indexer.rs:299,478,620`, `evm_probe.rs:459` and in the st-api SQL text. New: `ST_EVM_FOLD_DB` (`evm-lane.yaml` `evm-fold`, jobs `__DB__`). Server and credentials: `ST_EVM_CH_URL`, `ST_EVM_CH_USER`, `ST_EVM_CH_PASSWORD` (secret `evm-clickhouse`), st-api `ST__HOOD_TRADING__TOKENS_CLICKHOUSE_URL`. Chain: `ST_EVM_CHAIN=robinhood`. Other: `ST_EVM_HTTP_URL`/`ST_EVM_WSS_URL` (secret `evm-secrets`), `ST_EVM_FOLD_HTTP_URL`, `ST_EVM_FOLD_WSS_URL`/`ST_EVM_FOLD_QN_HTTP_URL` (secret `evm-fold-secrets`, optional), `REDIS_URL` (`trenchers-secrets`), `WS_CHAINS` (st-ws-server, default `robinhood`), FE `VITE_HOOD_API_BASE_URL` |
| Migration runner | `k8s/testing/evm/migrate.sh` applies, in order: `migrations/clickhouse/{0051,0052,0053,0054,0055,0056,0057,0058,0060,0062,0064,0066,0067,0068,0069,0070,0071,0072,0193,0194,0196,0197}_*.sql` (lines 38-58, comment at the top is stale: "0051 to 0064, and 0066"), then (only with `EVM_MV_PASS=1`) `0059`, `0061`, `0063` after pausing `evm-indexer` (lines 103-231), then every `migrations/clickhouse-robinhood/*.sql` (lines 233-241; today `0001_init.sql`), then lists `SHOW TABLES FROM pulse_evm` and drops `system.metric_log` when the running server has `logs.xml`. NOT applied: 0190, 0191, 0192 |
| Test cluster state | per 05 s16: `evm-fold` scaled to 0; databases `robinhood`, `robinhood_seq`, `robinhood_live1`, `robinhood_run1`, scratch databases and the untouched `pulse_evm` remain on the ft-1 disk (256 GiB, 185 GiB free) |

### 6.2 Production

**No production deployment of this lane was found.** Evidence: no `evm`, `hood` or `robinhood` string in `k8s/frankfurt/**` outside an unrelated alert description and the encrypted secrets file (not opened), none in `k8s/staging/**`, none in `.github/workflows/deploy-frankfurt.yml`, `deploy-staging.yml`, `deploy-ft-2nd.yml`; the only EVM deploy workflow is `deploy-ft-1st.yml` (testing tenant ft-1); `ci.yml:26-31` says of branch `robinhood`: "the Hood v2 lane branch. It is far behind `dev` ... Drop it from this list once `robinhood` merges back into `dev`". The `st-api` Hood module is compiled into the branch's `st-api` but is a no-op until every owner setting is present (`st-api/src/main.rs:2920`), and the manifests under `k8s/frankfurt` set none of them (grep for `hood` returns nothing there).

Could not find / not knowable from git: a production deployment made by hand, the contents of the SOPS secrets (could hold `ST__HOOD_TRADING__*`), whether `robinhood` is deployed to any tenant other than ft-1.

### 6.3 Wiring changes the move needs

1. `evm-api` image: change `pulse_evm` literal to the new database (make it env-configurable like `ST_EVM_FOLD_DB`), run the API on the new reader; drop `REDIS_URL` wanted-set env; keep `ST_EVM_HTTP_URL` (funding, balances).
2. Give `evm-fold` its own image target and build entry (today it rides in the `evm-indexer` image; `build-images.yml` and `ghcr-prune.sh` have no `evm-fold`).
3. `deploy-ft-1st.yml` applies `evm-fold` on every EVM tenant deploy once the manifest is in (N14); decide whether it is `replicas: 0` by default.
4. Smoke test (`:744-751`) must keep working or be updated: it calls `/robinhood/pulse?limit=2` and expects `/base/pulse` = 404.
5. Retire `migrations/clickhouse/*pulse_evm*` only together with the Solana `st-indexer` MANUAL list and `pulse_evm_v2_ddl_pinned` pins, the `pulse-evm-clickhouse` workflow, `ci-pulse-evm-acceptance.sh`, and the docs in section 1.8.
6. `migrate.sh`: remove the MV pass and the `pulse_evm` loop; keep the `robinhood` loop; seed `quote_assets` there or in a job.

---

## 7. Mismatches between the old implementation and the new schema

### 7.1 Tables removed or renamed

| Old (`pulse_evm`) | New (`robinhood`) | Note |
|---|---|---|
| `trades` (ReplacingMergeTree(ver), `FINAL`, per-day partition, chain-keyed) | `trades` (MergeTree, month partition, `(token, block_number, log_index)`, bloom on token/trader, no FINAL) | columns in 7.2 |
| `trades_secondary` | `trades` (every swap, own `quote_token`, `market_kind`) | consumers: none |
| `tokens` (34 columns: identity + media + decimals + supply + progress) | `tokens` (identity), `token_meta`, `token_state`, `tokens_by_creator` | split |
| `pools` | `pools`, `pools_by_token` | |
| `holders` (top-100 + tombstones), `token_holders` (summary) | `balances` (every holder), `token_state` columns | |
| `wallet_cohorts` | `cohort_members` | no writer |
| `candles_1s`, `candles_1m`, `trader_daily`, `derived_populated` | `candles_1m`, `candles_1h`, `token_trader_stats`; sub-minute from `trades` | markers disappear |
| `watermark`, `lane_cursors` | `checkpoints` (+ `ingest_log`, `reorg_log`) | `heal_from/heal_to/backfill_floor` vanish |
| `image_mirror` | `token_meta.image_key` | no writer |
| `quote_assets` | `quote_assets` (+ `usd_method`, `asset_class`, `quote_priority`) | no writer |
| v2 design tables (unused): `transfers`, `protocol_events`, `block_ledger`, `native_usd_1m`, `token_stats`, `wallet_funding`, `audit_findings` | `balances`/`raw_logs`, `token_events`, `blocks`, `quote_prices_1m`, `token_state`, none, none | never read by any code |
| column `chain` on every table | none (database = chain) | every statement binds `chain` today (118 + 36 binds) |
| column `is_deleted`, `ver`, `writer_epoch` | removed (hard deletes on reorg; `ver` only on dimension tables, = `block*2^20+log_index`) | `FINAL`/`argMax(.., ver)` rules disappear on `trades` |

### 7.2 Type changes: where hex strings are assumed

New: address `FixedString(20)`, tx hash and pool id `FixedString(32)`, amounts `UInt256`/`Int256`, time `DateTime`, side `Enum8`. Every place below assumes lowercase `0x` hex `String` or `u128` and breaks (CODE):

| Where | Assumption |
|---|---|
| `read.rs:297-385,432-590,844-930,1001-1010,1238-1262` (all Row structs) | `String` for token, trader, quote_token, curve, tx_hash, holder, wallet; `u128` for raw amounts and supply; `clickhouse::Row` positional decode |
| `read.rs` 118 `.bind(` | token, wallet, pool as hex String; `chain` as String |
| `read.rs:105-118` `WALLET_COHORTS_CTE`, `387-430` `LEFT JOIN wc ON wc.wallet = deduped.trader`, `954-998` `deduped.trader = ?`, `1285-1317` `TOKENS_CTE` (`deployer != ''`), `read.rs:2516-2526` `(token, holder) IN (SELECT token, deployer FROM tok)` | string equality on hex and `''` as "no deployer / no curve / no launchpad" sentinel; new sentinel = 20 zero bytes |
| `read.rs:1050-1090` search | `startsWith(lower(symbol), ?)` over `String` (fine) but `token = ?` is hex |
| `candles.rs:210` `to_ascii_lowercase` on tokens; `tape.rs:59-62` `normalise_wallet` returns the hex string used in the bind | |
| `http_server.rs:439` `NATIVE_TOKEN = "0x000...000"`; `:677` `normalise_token` lower-cases; quote-rate maps keyed by hex (`quote_usd.rs`, `verified_quotes.rs` by address string); `HolderOut.balance_raw`, `TerminalTradeOut.*_raw` serialised from `u128` | |
| `writer.rs` all wire structs (`TradeRowWire.tx_hash: String`, `HolderRowWire.balance_raw: u128` ...) | writes hex text into String columns |
| `hood/adapters.rs:353-379` `format!("{token:#x}")` bound `String`; `ListingRow`/`PoolRow` deserialise `String` and parse; `parse_curve_response` treats `""` as none | |
| Redis: wanted set members and frame keys are hex strings; `pulse_events` message prefix `<token>` then `|` | |
| FE: `normalizeHoodAddress` `^0x[0-9a-fA-F]{40}$` (`fe:lib/hood-types.ts`), `isEvmMint`, Postgres `^0x[0-9a-f]{40}$` | the API keeps emitting lowercase hex JSON; only the database side changes |
| Reading new rows in Rust | `clickhouse` 0.13 cannot decode `UInt256`; use the fold's hand-written reader (`fold/ch.rs`) or `toString()`/`hex()` in every SELECT |

### 7.3 Semantic changes

See E1 to E13 (section 2.0), plus: counters are state not scans; `status` model; holders ledger exclusions; `ver`; tokens set; USD fixed at write; the `quote_token` per token is fixed at launch (old: chosen in RAM, can change on restart, 04d 4.5); `trades.is_deleted` never set in the old indexer (no reorg handling) vs hard-delete repair in the new design.

### 7.4 Findings list (new in this audit)

| Id | Finding | Label |
|---|---|---|
| N1 | `token_meta`, `quote_assets`, `cohort_members`, `image_key` have no writer; decimals, names, symbols, images, search and cohorts cannot work on the new schema yet | CODE |
| N2 | Pool venue naming: `fold.rs:1632-1637` uses the hook only, the old lane used `classify_v4_launch` over the creating tx (`pool_lane.rs:494-509`); `pools-instant`, Long.xyz and Doppler launches recognised by launcher/factory in the tx would not be named; `st-api` routes on those slugs | CODE for both sides; consequence INFERRED |
| N3 | No launch time in `token_board` / `tokens_by_creator` | CODE |
| N4 | No lifetime `traders` count in `token_state` / `token_board` | CODE |
| N5 | `buy_fee_pct` / `sell_fee_pct` have no statement | CODE |
| N6 | H2 prints quote-unit volumes only for 24 h; 1m/30m/6h not printed | CODE (04g) |
| N7 | HO1 returns curve, PoolManager, hook and Uniswap v2/v3 pool contracts as holders; fold exclusions apply only inside `figures()` | CODE (`state.rs:556-585`, `fold.rs:422-434`); effect INFERRED |
| N8 | S1 orders by `ver`; S1/S2 lack launch and graduation fields | CODE (04g) |
| N9 | M1 fixed 1-minute buckets and per-trader grouping vs API `bucket_secs` and `kind` grouping | CODE |
| N10 | `st-api` `graduated` is never true today; P3 makes it true: live routing changes | CODE + INFERRED |
| N11 | The fold publishes nothing to Redis: all live frames stop | CODE |
| N12 | The Solana `st-indexer` crate pins the `pulse_evm` migration files in tests and a MANUAL list | CODE (`st-indexer/src/persistence/clickhouse.rs:29497-29650,29803-29830`) |
| N13 | `pulse_evm` is a literal in 5 binaries' code and in st-api SQL; no env switch | CODE |
| N14 | `evm-fold` Deployment is part of `evm-lane.yaml`, applied by every EVM tenant deploy; it has no image or build target of its own | CODE |
| N15 | Market cap of an untraded token has no source (no `curve_price_quote`) | CODE + INFERRED |
| N16 | Tokens launched before the fold's start block, and 53,729 unplaced curve trades, have no rows | CODE (`06` section 5) / MEASURED (05 s14) |

### 7.5 Missing writers and readers, summary

| Missing writers | Missing readers |
|---|---|
| `token_meta` (enrichment worker), `quote_assets` (seed), `cohort_members` (detectors), image PUT + `image_key`, Redis publisher, export job, reorg repair, v3/v4 liquidity | the whole API on the new schema (B1..M1, P1..P3, QR1), the st-api SQL, a loader for K4/K5 audits, a USD chart route, an Early Buyers route and tab, search fields, fee-pct statement, launch-time batch |

---

## 8. Summary and suggested order

1. Blockers before any reader can move: write `token_meta` and `quote_assets` (decimals gate every scaled number), then a pool-naming fix in the fold (N2), then cohort detectors (N1) if the cohort strip must not regress.
2. Add the missing statements: N3, N4, N5, N6, N8, N9.
3. Port the API: new reader (UInt256, FixedString), statements per section 2, response changes per section 3, hex conversion per 7.2; keep the JSON contract names (`mint`, `sol_amount`, `sol_usd` are part of a shared datafeed contract) and fix the `venue`/`launchpad` mismatch on one side.
4. Publisher for live frames (5.1), or accept poll-only and verify the chart's live edge.
5. Port the four st-api statements; run the route table with real tokens because `graduated` becomes true (N10).
6. Retire old pieces together: `evm-indexer`, `pulse_evm` migrations plus the Solana crate pins and CI workflow, MV pass, wanted set, docs.

Everything in this file is read-only analysis: no cluster, build, or write was performed.

---

## Appendix A. Column maps for the core tables (old writer wire struct to new table)

CODE: old columns from `rs/writer.rs` (`TradeRowWire`, `TokenInsertRow` ~325-372, `PoolInsertRow` 964, `HolderRowWire`, `TokenHolderRowWire`, `WalletCohortRowWire`); new columns from `migrations/clickhouse-robinhood/0001_init.sql`.

### A.1 `trades`

| Old column | New | Change |
|---|---|---|
| `chain` | none | database = chain |
| `block_time DateTime64(3)` | `block_time DateTime` | seconds |
| `block_number`, `log_index` | same | sort key `(token, block_number, log_index)`, `tx_hash` out of the key |
| `tx_hash String` | `tx_hash FixedString(32)` | bytes |
| `token`, `trader`, `pool` Strings | `token`, `trader`, `tx_from`, `market FixedString(32)` | `trader` meaning E1; `pool` (curve address, portal, or v4 pool id) -> `market`, plus `market_kind Enum8` |
| `side String` | `side Enum8('buy','sell')` | |
| `quote_amount_raw u128`, `token_amount_raw u128` | `UInt256` | gross always (E2) |
| `fee_raw`, `fee_known` | `fee_raw`, `fee_known`, **`tax_raw`** | tax separated (E13) |
| `quote_token String`, `quote_decimals`, `quote_decimals_known`, `token_decimals`, `decimals_known` | `quote_token FixedString(20)` only | decimals live in `quote_assets` / `token_meta` (both unwritten) |
| `value_usd_e6`, `quote_usd_e6`, `quote_usd_source` (always 0 / '' from every writer, `row.rs:168-170`) | `usd_per_quote_raw Float64`, `usd_source Enum8` | USD now stored (E4) |
| price: not stored (computed in MV and API) | `price_raw Float64` | stored per raw unit (E3) |
| `venue String` | `venue LowCardinality(String)` | slug per trade; `pons` normalised to `pons-v2` in the old `DEDUPED_CTE` (`read.rs:160-187`) |
| `ver`, `is_deleted`, `writer_epoch` | none | |

### A.2 `tokens` (34 old columns)

| Old column(s) | New home |
|---|---|
| `token`, `curve`, `deployer`, `quote_token`, `launch_block`, `launch_time`, `launchpad`, `graduation_threshold` | `tokens`: `token`, `curve`, `creator` (the event's deployer; `launch_tx_from` also stored), `quote_token`, `launch_block`, `launch_log_index`, `launch_time`, `launch_tx`, `launchpad`, `launch_kind`, `asset_kind`, `graduation_threshold_raw` |
| `name`, `symbol`, `image_uri`, `description`, `socials`, `socials_known`, `total_supply`, `supply_known`, `token_decimals`, `decimals_known`, `quote_decimals`, `quote_decimals_known` | `token_meta` (all unwritten): `name`, `symbol`, `symbol_lc`, `name_lc`, `image_uri`, `image_key`, `description`, `socials`, `total_supply_raw`, `supply_known`, `decimals`, `decimals_known`, `complete`; quote decimals -> `quote_assets.decimals` |
| `curve_price_quote`, `curve_price_known` | `token_meta.curve_virtual_quote_raw`, `curve_initial_token_raw`, `curve_reserves_known` (different content: virtual reserves, not a price) |
| `graduated`, `graduated_block`, `position_id` | `token_state.graduated`, `graduated_block`, `graduation_market` (`position_id` dropped) |
| `progress_kind`, `graduation_target_raw`, `progress_bps`, `progress_block`, `progress_log_index` | `token_state.progress_bps` (+ `as_of_block`, `as_of_log_index`); `progress_kind` dropped |
| `ver`, `is_deleted`, `writer_epoch`, `chain` | `ver` only |

### A.3 `pools`

`chain`, `pool_id String` -> `pool_id FixedString(32)`; `kind String` -> `Enum8('v2','v3','v4')` (old table is v4 only); `token`, `currency0`, `currency1`, `hooks` -> `FixedString(20)`; `fee`, `tick_spacing` same; `sqrt_price_x96 String` -> `sqrt_price_x96_init UInt256`; `tick` dropped; `init_block`, `init_tx`, `init_time` kept (+ `init_log_index`); `block_hash` dropped (it was for a reorg PR5 that never existed, `writer.rs:949-951`); `venue` kept; new `quote_token`. New derived table `pools_by_token` is what P2 reads.

### A.4 Holder and cohort state

| Old | New |
|---|---|
| `holders` (token, holder, `balance_raw`, `rank`, tombstones; top 100 per tracked token) | `balances` (token, holder, signed `delta_raw` summed by the merge, `last_block`, `transfers`); rank is computed at read |
| `token_holders` (`holder_count`, `top10_raw`, `top10_holders`, `supply_raw`, `insider_count/_raw`, `sniper_count/_raw`, `bundler_count/_raw`, `ledger_complete`, `incomplete_reason`, `walked_floor`) | `token_state`: `holders`, `top10_raw`, `supply_raw`, `creator_balance_raw`, `creator_ever_held`, `ledger_ok`, `sniper_known/_count/_raw`, `bundler_*`, `insider_*`; `incomplete_reason`, `walked_floor` have no equivalent |
| `wallet_cohorts` (token, wallet, `is_sniper`, `is_bundler`, `is_insider`, `is_dev`) | `cohort_members` (token, `cohort` Enum8, wallet, `is_member`, `detector`, `detector_version`, `first_block`); `is_dev` -> `tokens.creator` equality |
