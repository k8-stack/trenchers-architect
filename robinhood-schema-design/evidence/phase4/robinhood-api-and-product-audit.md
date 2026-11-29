# Robinhood Chain: API and product audit (phase 4)

Read-only research. Nothing was checked out, pulled, built or run. No production or cluster access.

## 0. Scope, sources and caveats

| Item | Value |
|---|---|
| Backend | `solana-terminal` at `robinhood` branch commit `d45e154138`, read through `git show` and `git grep` only. Every backend `file:line` below is at that commit. Paths are relative to the repo root. |
| Backend EVM API | Binary `evm-api`: `crates/st-indexerd-evm/src/bin/evm_api.rs`, router in `crates/st-indexerd-evm/src/http_server.rs`, ALL SQL in `crates/st-indexerd-evm/src/read.rs` and `candles.rs`. Abbreviated `http_server.rs`, `read.rs`, `candles.rs` below. |
| Money path API | `crates/st-api/src/hood/` (abbreviated `hood/`). |
| Frontend | `/home/anand/TrenchersAI/trenchers_fe` working tree is on branch `fix/tre-10031-filtered-feed-live-push` and has ZERO Hood/Robinhood files in `src` (also true of `origin/dev` and `origin/main`). The Robinhood FE lives on `origin/ft-1-hood` at `29066c2b4` (2026-11-17, 209 files in `src` mention hood). All FE `file:line` below are `fe@ft-1-hood`. The older `origin/robinhood` (4bd16a14e, 2026-10-31) holds only the abandoned v2 client. |
| Usage metrics | None available. The testing cluster is stopped. Nothing below states how often a route is hit in production. "Frequency" means the cadence the code asks for, not measured traffic. |
| Time of facts | Code state of 2026-11-17 (FE) and `d45e154138` (BE). Measured numbers quoted from comments (for example "7.7M rows read per call") are the authors' own measurements on ft-1 in September 2026, quoted with their file:line. |

Two documents in the repo describe a DIFFERENT API than the code. Do not treat them as the contract:

- `docs/architecture/hood-v2.md` section 10 (lines 709-726) lists `/v2/robinhood/pulse?view=...`, `/tokens/{addr}/candles`, a WS at `/v2/robinhood/ws`. None of that exists in the code. The FE client for it (`hood-v2-api.ts`, `hood-v2-live.ts`, `hood-sync.ts`, `hood-datafeed.ts`, `hood-store.ts`) has no caller and is marked UNUSED (`fe@ft-1-hood:src/lib/hood-v2-live.ts:1-7`, `src/lib/hood-sync.ts:1-7`, `src/lib/hood-env.ts:20-24`).
- `docs/architecture/st-indexerd-evm.md:3-6` says "every serving surface [is] NOT built". The code at `d45e154138` has a full read API, so that header is stale.

What the code actually serves is the v1 chain-prefixed API: `/{chain}/board`, `/{chain}/pulse`, `/{chain}/terminal/{token}/...`.

## 1. The EVM API: every route

### 1.0 Process facts

| Fact | Evidence |
|---|---|
| Separate binary `evm-api`, port `ST_EVM_API_PORT` default 8791, one replica in the testing manifest | `bin/evm_api.rs:19-24`; `k8s/testing/evm/evm-lane.yaml:348-354,380` |
| ClickHouse database `pulse_evm`, own node, read through one HTTP client with read bounds | `bin/evm_api.rs:34-40`; `read.rs:1347-1362` |
| Serves ONE chain. Any other `{chain}` returns 404 | `check_chain` `http_server.rs:663`; `ApiState.chain` `http_server.rs:44-51` |
| CORS: allow any origin, method and header | `http_server.rs:3569-3574` |
| No auth, no rate limit in the router. Only coalescing, per-key single flight and semaphores | `http_server.rs:3576-3601` |
| NO WebSocket and no SSE endpoint. Push is a separate path: indexer to Redis pub/sub to `st-ws-server` (section 1.4) | `http_server.rs:3576-3601`; `publisher.rs:1-62` |
| Read bounds applied to every query as client options: `max_execution_time=10`, `max_memory_usage=3000000000`, `max_bytes_before_external_group_by=1500000000`, `max_rows_to_read=200000000`, `max_threads=4` | `read.rs:67-88` |
| Only search SQL carries its own `SETTINGS max_execution_time = 2` | `read.rs:1050-1071` |
| Reads Redis only to WRITE the "wanted set" (tokens being looked at) so the indexer keeps their holder ledger | `http_server.rs:381-391`; `wanted.rs:1-40`. Callers: board, pulse, overview (`http_server.rs:742,1022,1903`) |
| Non-ClickHouse sources: in-RAM quote USD rates (measured from on-chain swaps), RPC `eth_getBalance`/`balanceOf` batches, curve reserve RPC, funding RPC | `bin/evm_api.rs:26-70`; `http_server.rs:1113-1200,1254-1330` |
| Tables the API reads | `trades` (FINAL), `tokens`, `token_holders`, `holders` (FINAL and argMax), `wallet_cohorts`, `image_mirror`, `quote_assets`, `watermark`, `derived_populated`, `candles_1s`, `candles_1m`, `trader_daily` |
| Tables the API does NOT read | `pools`, `trades_secondary`, `transfers`, `protocol_events`, `token_stats`, `token_meta`, `wallet_funding`, `block_ledger`. `pools` is read only by `st-api` (section 4) |

Dedup rule used everywhere: `trades` and `holders` through `FINAL` plus `is_deleted = 0`; every other table through `argMax(col, ver) ... GROUP BY ... HAVING argMax(is_deleted, ver) = 0` (`read.rs:1-20,107-188`).

Caches in `ApiState` (all in process RAM, per replica):

| Cache | TTL | Keyed by | Source |
|---|---|---|---|
| `pulse_cache`, `board_cache` (coalesced, single flight) | 2 s (`BOARD_COALESCE_TTL`) | none (one answer, fetched at cap 500 and sliced per request) | `coalesce.rs:52`; `http_server.rs:57-62` |
| `pulse_by_pad`, `board_by_pad` | 2 s | canonical sorted launchpad slug list; max 64 filters; max 2 filtered reads in flight; 2 s wait for a permit then 503 | `http_server.rs:168-179,187-327` |
| `windows_cache` (overview windows) | 2 s | token | `http_server.rs:93,409` |
| `search_cache` | 2 s | query + limit | `http_server.rs:99,412` |
| `holders_cache` | 5 s | token + limit | `http_server.rs:106,416` |
| `marks_cache` | 10 s | token + bucket + aligned window | `http_server.rs:115,421` |
| `reserve_cache` (curve reserve via RPC) | 5 s | curve | `http_server.rs:402` |
| `funding_cache` (deployer funding via RPC) | 600 s | wallet | `http_server.rs:404` |
| `balance_cache`, `stable_cache` (RPC balances) | 30 s | wallet; cap 20,000 | `http_server.rs:425-427` |
| `populated` (does `candles_1s` / `trader_daily` hold a population marker) | 60 s | chain | `read.rs:1342` |
| quote symbols table | reloaded every 60 s from `quote_assets` | all | `bin/evm_api.rs:50-70` |

NOT cached: `/tokens/{t}`, `/tokens/{t}/trades`, `/terminal/{t}/candles`, `/terminal/{t}/trades`, `/terminal/{t}/top-traders`, `/terminal/{t}/dev-tokens`, `/terminal/{t}/status`, pulse_token inside `/overview` and `/holders`. Each request runs its statements.

### 1.1 Route index

Handler line numbers are in `http_server.rs`. Router: `http_server.rs:3576-3601`.

| # | Method and path | Handler | Query params (default, cap) | Statements per request | Cache |
|---|---|---|---|---|---|
| R1 | `GET /healthz` | `:3552` | none | 0 | none |
| R2 | `GET /{chain}/board` | `:709` | `limit` (50, 500), `launchpad` (comma slugs, max 4, 400 on unknown) | 1 per 2 s for all callers | coalesced 2 s |
| R3 | `GET /{chain}/pulse` | `:1866` | `limit` (100, 500), `launchpad` | 1 per 2 s for all callers | coalesced 2 s |
| R4 | `GET /{chain}/search` | `:2378` | `q`, `limit` (20, 50) | 1 (address lookup or prefix scan) | 2 s |
| R5 | `GET /{chain}/tokens/{token}` | `:746` | none | 1 | none |
| R6 | `GET /{chain}/tokens/{token}/trades` | `:771` | `limit` (100, 1000) | 1 | none |
| R7 | `GET /{chain}/terminal/{token}/candles` | `:1958` | `res`, `from`, `to`, `warm` (ignored) | 2 to 4, chained | none (populated flag 60 s) |
| R8 | `GET /{chain}/terminal/{token}/holders` | `:2105` | `limit` (50, 100) | 3 chained (+1 if empty) + RPC | holders read 5 s |
| R9 | `GET /{chain}/terminal/{token}/top-traders` | `:3083` | `limit` (50, 200) | 7 to 9 chained + RPC | none |
| R10 | `GET /{chain}/terminal/{token}/dev-tokens` | `:2276` | `limit` (30, 100) | 4 chained | none |
| R11 | `GET /{chain}/terminal/{token}/trades` | `:3367` | `limit` (50, 200; 1000 with `trader`), `trader`, `before` (cursor) | 2 chained | none |
| R12 | `GET /{chain}/terminal/{token}/overview` | `:1004` | none | 2 in parallel + RPC | windows 2 s, reserve 5 s |
| R13 | `GET /{chain}/terminal/{token}/status` | `:2933` | none | 2 chained | none |
| R14 | `GET /{chain}/terminal/{token}/marks` | `:2741` | `from`, `to`, `bucket_secs` (60), `kinds` | 2 chained | marks 10 s |
| R15 | `GET /{chain}/terminal/{token}/open` | `:3521` | `limit`, `trades_limit` | about 17 to 19, six parts joined in parallel | per part |
| R16 | `GET /{chain}/terminal/{token}/funding` | `:1832` | none | 1 + RPC | funding 600 s |
| R17 | `GET /{chain}/wallets/{wallet}/balances` | `:1719` | none | 0 per request (1 per process for decimals) + RPC | balances 30 s |

There is NO route for: pools, a wallet's trade history, a wallet's positions, trending or ranked lists beyond the board stages, KOLs, alerts, watchlists, a creator page other than dev-tokens.

### 1.2 Shared SQL fragments (verbatim, comment lines removed)


### 1.3 Per-route detail

Each route lists: purpose, response fields, statements. SQL is quoted in full once (sections 1.2, 1.5, 1.6) and referenced by name afterwards.

#### R2 `GET /{chain}/board` (`http_server.rs:709-744`)

- Purpose: the older "trenches" flat list: one row per token that traded in the last 7 days. The newer card board uses R3 instead (section 2).
- Params: `limit` default 50, cap 500 (`:334`); `launchpad` filter applied in SQL as `HAVING launchpad IN (...)` (`read.rs:2916-2921`).
- Response: array of `BoardRowOut` = `BoardRow` flattened + social links + `quote_symbol` (`http_server.rs:685-707`, `read.rs:297-340`). Fields: `token, name, symbol, image_uri, venue, quote_token, trades, buys, sells, traders, volume_quote, last_price_quote, priceable, first_block, last_block, last_trade_ms, description, socials[], image_mirrored, launchpad`, plus `twitter, telegram, website` (classified from socials, `socials.rs`) and `quote_symbol`.
- Statement: board SQL (section 1.5.2), 1 per 2 s regardless of callers. Binds: `chain` three times (`read.rs:1370-1390`).
- Reads: `trades FINAL` windowed to 7 days (partition pruned), `tokens` (whole chain, argMax), `image_mirror` (whole chain). ORDER BY `last_block DESC`, LIMIT 500.
- A token with no trade in 7 days is absent (GROUP BY comes from the trades CTE).

#### R3 `GET /{chain}/pulse` (`http_server.rs:1866-1906`)

- Purpose: the card board with three stages: `new`, `about` (graduating), `migrated`. This is the board the product shows (section 2).
- Params: `limit` default 100, cap 500 (`:335`); `launchpad` optional (section 6: FE never sends it).
- Stage rule (SQL `read.rs:2548-2551`, in `joined`): `migrated` when `tok.graduated = 1`; `about` when `progress_approx >= 0.5`; else `new`. `progress_approx` for `progress_kind = 'quote_threshold'` is `(raw_in - raw_out) / graduation_threshold` over the 7-day trades window, clamped 0..1; otherwise the venue's reported `progress_bps/10000` when a venue progress block exists, else NULL.
- Ranking: `row_number() OVER (PARTITION BY stage ORDER BY multiIf(stage='about', progress_approx, stage='migrated', last_block, launch_block) DESC, last_block DESC)`, keep `rn <= limit` per stage, then `ORDER BY rn ASC, launch_block DESC LIMIT limit` overall (`read.rs:2787-2830`). So with `limit=300` the answer interleaves the three stages by rank and holds about 100 per stage when each has enough rows (INFERRED from the ORDER BY and LIMIT; the test at `read.rs:4384-4414` pins the shape).
- Response: `PulseRowUsd` = `PulseRow` + `links` + `quote_symbol` + `quote_usd` + `quote_usd_source` + `quote_usd_reason` + `price_usd` + `market_cap_usd` + `volume_usd` + `high_price_usd` (`http_server.rs:541-620`).
  `PulseRow` fields (`read.rs:432-590`): `token, curve, name, symbol, quote_token, stage, progress_approx, graduation_threshold, total_supply, market_cap_quote, trades, buys, sells, traders, volume_quote, last_price_quote, priceable, launch_block, launch_time_ms, last_block, fees_quote, fee_known_trades, holders, top10_pct, dev_pct, dev_ever_held, insiders, insider_pct, snipers, sniper_pct, cohort_reason, image_uri, bundlers, bundler_pct, high_price_quote, quote_decimals, quote_decimals_known, description, socials[], image_mirrored, launchpad, deployer_known`.
  `/pulse` does NOT carry `deployer`, `venue`, `first_block`, `last_trade_ms` (the FE says so: `fe@ft-1-hood:src/lib/hood-row-adapter.ts:44-48`).
- Cohort rule: dev/insider/sniper/bundler figures are set to NULL unless `launchpad == 'pons-v2'` and the deployer is known (`publisher.rs:376-378`, `read.rs:601-615`). Holders and top10 stay for every launchpad. All cohort figures are NULL unless the token's holder ledger is complete (`ledger_complete = 1`), with `cohort_reason` 1 to 4 saying why (SQL below).
- Statements: ONE (section 1.5.1), 6 binds of `chain` (`read.rs:2303-2335`). Runs once per 2 s for all browsers together (`coalesce.rs:1-36`).

#### R4 `GET /{chain}/search` (`http_server.rs:2378-2410`, `read.rs:1786-1822`)

- Purpose: token search by 0x address (exact) or by symbol/name prefix (lowercase, max 64 chars).
- Response `{chain, query, count, results[{token, name, symbol, image_uri, launch_block, launch_time_ms, graduated}]}`. No trade figures (identity only).
- Statements: 1. Address: point read on `tokens`. Prefix: scan ALL tokens of the chain with `argMax` then `startsWith(lower(symbol), ?) OR startsWith(lower(name), ?)` ORDER BY exact-symbol first, newest launch first, LIMIT. SQL in section 1.6. 2 s cache, single flight per query.

#### R5 `GET /{chain}/tokens/{token}` (`http_server.rs:746-770`, `read.rs:2836-2905`)

- Purpose: the board row for one token (same SELECT list as board, `WHERE d.token = ?`, UNwindowed `DEDUPED_CTE`). 404 `no visible trades for that token` when the token has no trade.
- Statements: 1. Binds chain, chain, chain, token. The only difference from the board SQL is the CTE (no 7-day predicate) and `WHERE d.token = ?` before `GROUP BY d.token` (`read.rs:2838-2893`).

#### R6 `GET /{chain}/tokens/{token}/trades` (`http_server.rs:771-785`, `read.rs:1392-1427`)

- Purpose: newest trades of a token. Response `TradeRow[]`: `block_number, tx_hash, log_index, side, trader, quote_amount_raw, token_amount_raw, quote_token, price_quote, priceable, block_time_ms`. No cohort flags, no USD.
- Statements: 1 (section 1.6, `trades()`). ORDER BY `block_number DESC, log_index DESC`, LIMIT default 100 cap 1000.

#### R7 `GET /{chain}/terminal/{token}/candles` (`http_server.rs:1958-2006`, `read.rs:2146-2203`, `candles.rs`)

- Params: `res` default `1`; accepted values `1S 5S 15S 30S 1 3 5 15 30 60 240 360 720 1D` (also `D`, `1440`), anything else 400 (`candles.rs:82-100`). `from`, `to` unix seconds. Default window 1000 bars; hard cap 2000 bars and 32 days (`candles.rs:22-29,319-345`). `from >= to` is 400.
- How bars are built: from the pre-aggregated ladder. Read `candles_1s` (or `candles_1m` for res >= 60 s unless env `ST_EVM_CANDLE_1M_READ` is off) re-bucketed with `toStartOfInterval` and merged with `argMinMerge(open)`, `max(high)`, `min(low)`, `argMaxMerge(close)`, `sum(vol_quote, vol_token, trades, buys, sells)` (`candles.rs:220-250`). Ladder is used only when `derived_populated` says `candles_1s` is populated AND `from` is within 28 days (`candles.rs:37`, `read.rs:2166-2185`). Otherwise, and when the ladder read errors or is empty, bars are computed from `trades` with a per-key argMax dedup, price = `(qa/ta) * 10^(td-qd)`, only rows with both decimals known (`candles.rs:259-313`). The ladder tables have a 30 day TTL (`migrations/clickhouse/0058...sql:90`, `0060...sql:31`).
- Response: `{token, res, from, to, count, quote_token, quote_symbol, quote_usd, quote_usd_source, source: ladder1s|ladder1m|trades, candles[{ts, open, high, low, close, volume_quote, volume_token, trades, buys, sells}]}` (`http_server.rs:1932-1945`, `candles.rs:163-175`). Prices are in the QUOTE asset. The route has no `unit=usd`.
- Statements: `populated` (1, cached 60 s) then ladder (1), then trades fallback (1, only if needed), then `quote_token_of` (1). Chain of 2 to 4, sequential.

#### R8 `GET /{chain}/terminal/{token}/holders` (`http_server.rs:2105-2275`, `read.rs:1546-1750`)

- Response `{token, native_symbol, count, returned, ledger_complete, cohort_reason, holders[]}`. Holder: `wallet, rank, balance_raw, pct, is_dev, is_sniper, is_bundler, is_insider, buy_count, sell_count, bought_quote, sold_quote, bought_tokens, sold_tokens, bought_usd, sold_usd, avg_buy_quote, remaining_quote, remaining_usd, unrealized_pnl_quote, unrealized_pnl_usd, native_balance, native_balance_at_ms`.
- Statements, sequential: (1) the `holders()` read joining `token_holders` summary, `holders` top-N, `wallet_cohorts`, and a per-wallet aggregate of the token's ENTIRE `trades` history (section 1.6); if it returns no rows, a second summary-only statement (`read.rs:1686-1715`); (2) `token_facts`; (3) `pulse_token` (the full pulse SQL narrowed to one token, section 1.5.1). Then RPC native balances for the page (batched up to 200, 1.5 s deadline, 30 s cache). The holders read is cached 5 s per token+limit; (2), (3) and the RPC are not.
- Only the top `ST_EVM_HOLDER_TOP_N` (100 by default) balances are stored (`read.rs:2488` comment), so the limit cap of 100 is the stored depth.

#### R9 `GET /{chain}/terminal/{token}/top-traders` (`http_server.rs:3083-3366`, `read.rs:2039-2115`)

- Response `{token, native_symbol, price_quote, quote_token, quote_usd, quote_usd_source, source: rollup|trades, count, traders[]}`. Trader: `wallet, is_dev, is_sniper, is_bundler, is_insider, bought_quote, sold_quote, bought_tokens, sold_tokens, buy_count, sell_count, realized_pnl_quote, bought_usd, sold_usd, realized_pnl_usd, first_ts, last_ts, remaining_tokens, remaining_pct, remaining_quote, remaining_usd, avg_buy_quote, avg_sell_quote, unrealized_pnl_quote, unrealized_pnl_usd, total_pnl_quote, total_pnl_usd, native_balance, native_balance_at_ms, funder, funder_label, funded_ms`.
- Ranking: `ORDER BY realized_pnl_quote DESC` (SQL in 1.6). Realized PnL is average-cost: `sold_quote - (bought_quote / bought_tokens) * min(sold_tokens, bought_tokens)`.
- Source choice: if the token is younger than 88 days (`TRADER_ROLLUP_RETENTION_DAYS 90` minus 2 safety, `candles.rs:356-362`) AND `derived_populated` marks `trader_daily`, read the `trader_daily` rollup; if that returns zero rows, fall back to aggregating raw `trades` (`read.rs:2062-2115`).
- Statements, sequential: age (1) -> populated (1, 60 s cache) -> rollup or trades aggregate (1, or 2 on fallback) -> `quote_token_of` (1) -> `dev_tokens(limit 1)` (3, only to learn the deployer) -> `pulse_token` (1) = 7 to 9. Then in parallel under a 1.5 s deadline: RPC native balances for all traders and funding trails for the first 10 traders (`TRADER_FUNDING_MAX 10`, `http_server.rs:433`).

#### R10 `GET /{chain}/terminal/{token}/dev-tokens` (`http_server.rs:2276-2377`, `read.rs:1823-1910`)

- Response `{token, creator, total, count, tokens[{token, name, symbol, launch_block, ts_ms, market_cap_usd, high_market_cap_usd, volume_usd, graduated}]}`. 404 `unknown token` when the token has no deployer.
- Statements, sequential: deployer lookup (1) -> deployer's tokens ordered `lb DESC` LIMIT (1) -> deployer's total count (1) -> `pulse_tokens` batch of up to 100 tokens (1; the pulse SQL with `AND token IN ?` on every scan, `read.rs:830-834,2276-2296`). The deployer's tokens and total scan ALL tokens of the chain (`WHERE chain = ?` then filter `dep = ?` after argMax).

#### R11 `GET /{chain}/terminal/{token}/trades` (`http_server.rs:3367-3519`, `read.rs:1509-1545`)

- The trade tape. Params: `limit` default 50 cap 200 (cap 1000 when `trader` is set, `tape.rs:40-50`), `trader` (0x address, 400 otherwise), `before` (cursor `block:log`, keyset paging).
- Response `{chain, token, trader, count, quote_token, quote_usd, quote_usd_source, next_cursor, trades[]}`. Trade: `tx_hash, block_number, log_index, side, trader, quote_amount, token_amount, quote_amount_raw, token_amount_raw, price_quote, price_usd, market_cap_quote, market_cap_usd, ts, block_time_ms, is_dev, is_sniper, is_bundler, is_insider` (`http_server.rs:3250-3316`). Market cap per row = that trade's price times the token's current total supply.
- Statements, sequential: `token_facts` (1), then the tape query (1) fetching `limit + 1` to know whether a next page exists. SQL 1.6.

#### R12 `GET /{chain}/terminal/{token}/overview` (`http_server.rs:1004-1085`)

- The token header: the full `PulseRowUsd` for one token (section 1.5.1 narrowed to the token) plus:
  `liquidity_quote`, `liquidity_usd`, `liquidity_source` (curve reserve read from the chain, Pons curves only: `rpc.pons_curve_reserves`), `high_market_cap_quote/usd`, `high_supply_basis`, and `windows`: `stats_1m, stats_5m, stats_30m, stats_1h, stats_6h, stats_24h` each `{trades, buys, sells, traders, volume_quote, buy_volume_quote, sell_volume_quote, net_volume_quote, volume_usd, buy_volume_usd, sell_volume_usd, net_volume_usd, price_change_pct, ref_price_quote, ref_price_usd}` plus `buy_fee_pct`, `sell_fee_pct` (`http_server.rs:797-1000`).
- Statements: TWO in parallel (`tokio::join!`, `http_server.rs:1026-1029`): `pulse_token` (1.5.1 narrowed to one token) and `token_windows` (1.5.3), then the reserve RPC (5 s cache) after both.

#### R13 `GET /{chain}/terminal/{token}/status` (`http_server.rs:2933-3000`, `read.rs:1911-2000`)

- Backfill coverage verdict for the chart: `{token, status: complete|partial|absent, complete, reached_birth, birth_block, have_from, have_to, heal_from, heal_to, following_trades, adoption: unseen|live_only|partial|complete}`.
- Statements, sequential: the token's launch row (1, requires a non-empty `curve`) then the watermark row (1). Also pushed by the indexer as a `status` frame.

#### R14 `GET /{chain}/terminal/{token}/marks` (`http_server.rs:2741-2820`, `read.rs:954-998,1752-1785`)

- Chart bubbles: trades of the deployer (`dev`), snipers and bundlers, bucketed. Params `bucket_secs` (must be a ladder rung, default 60), `from`, `to` (max 1000 buckets and 32 days), `kinds` (only `dev,sniper,bundler` served; others echoed in `unsupported`).
- Response `{mint, bucket_secs, served_from, served_to, cohorts_settled, unsupported[], sol_usd, quote_token, count, marks[{bucket_ts, kind, count, buys, sells, top[{ts, side, trader, sol_amount, usd, signature}]}], events[]}`. `sol_amount` is a QUOTE amount (field name kept from Solana). `events` is always empty. Top 3 trades per bucket and kind (`MARKS_TOP_PER_BUCKET 3`).
- Statements, sequential: `token_facts` (1) then the marks read (1), 10 s cache per aligned window. SQL 1.6.

#### R15 `GET /{chain}/terminal/{token}/open` (`http_server.rs:3521-3550`)

- First-paint bundle: `{chain, token, row, overview, status, trades, holders, top_traders, errors[]}`. Runs R5 + R12 + R13 + R11 + R8 + R9 concurrently with `tokio::join!`. A failed part is reported in `errors` and the rest still returns. Statements: 1 + 2 + 2 + 2 + 3 + (7 to 9), about 17 to 19, critical path = the top-traders chain.

#### R16 `GET /{chain}/terminal/{token}/funding` (`http_server.rs:1832-1865`)

- Who first funded the token's deployer: `{token, deployer, transfers[], first_funder, first_funder_label, first_funded_ms}`. Statements: 1 (`token_deployer`) + chain RPC (`rpc.asset_transfers_to(wallet, 5)`), 600 s cache. 503 without `ST_EVM_HTTP_URL`. Funder labels come from `known_funders.rs` (a static list).

#### R17 `GET /{chain}/wallets/{wallet}/balances` (`http_server.rs:1719-1830`)

- A wallet's ETH and the chain's dollar asset balance: `{chain, wallet, native{token,symbol,decimals,amount,usd,...}, stable|null, total_usd}`. No ClickHouse per request: `quote_asset_decimals` once per process, then RPC `eth_getBalance` and `balanceOf` through a smaller public budget (2 in flight, one chain read per address per 30 s) (`http_server.rs:447,1384`).


### 1.4 Push path (WebSocket) and what it carries

`evm-api` does not push. The indexer (`evm-indexer`) publishes JSON frames on Redis channel `robinhood:pulse:events` (`st_common::redis_keys::pulse_events`, `crates/st-common/src/redis_keys.rs:186`, `publisher.rs:502-506`). `st-ws-server` subscribes (`crates/st-ws-server/src/main.rs:525-537`, `redis_bridge.rs:716-760`) and relays to sessions that declared interest in the chain (`set_pulse_chains`, default `WS_CHAINS=robinhood`, `k8s/testing/evm/README.md` "Push" row). Rooms are `robinhood:0x...` (chain-qualified). Frames are published only for blocks above the indexer's boot floor, never for backfill (`publisher.rs:32-44`). Redis down means dropped frames and a `resync` frame later; the FE then refetches (`publisher.rs:45-58`).

| Frame `kind` | Body (publisher.rs) | Meaning |
|---|---|---|
| `terminal_trade` | `chain, mint, side, trader, quote_token, quote_amount, token_amount, quote_amount_raw, token_amount_raw, price_quote, quote_usd, quote_usd_source, price_usd, market_cap_quote, market_cap_usd, ts, block_time_ms, block_number, log_index, tx_hash, is_dev, is_sniper, is_bundler, is_insider, fee_quote, seq, epoch` (`publisher.rs` TradeBody) | every accepted trade |
| `new` | token card + `launchpad` (CardBody) | a launch |
| `metadata_update` | token card + `launchpad` | name, symbol, image, socials resolved |
| `cohort_update` | `holders, top10_pct, dev_pct, dev_ever_held, insiders, insider_pct, snipers, sniper_pct, bundlers, bundler_pct, cohort_reason` (CohortState), only on change | holder-ledger figures changed |
| `stats` | `price_quote, price_usd, market_cap_quote/usd, quote_usd, last_ts_ms, w5m{trades, buys, sells, volume_quote, buy/sell/net volume, USD views}` | header ticker and 5 minute strip |
| `bar` | `res_secs, bar, closed, quote_usd` | one-minute candle, open or closed |
| `status` | the R13 body | coverage verdict changed |
| `resync` | `reason, skipped` | frames were lost; refetch |

(`publisher.rs:451-483` enum; body structs `publisher.rs:225-450`.)

### 1.5 The board SQL, verbatim

#### 1.5.1 R3 `/pulse` (and the one-token and batched variants)

Built by `pulse_sql_with(limit, cte, pads)` (`read.rs:2352-2831`). Variants:

- Board: `cte` = windowed `DEDUPED_CTE` (7 days), six `chain` binds (`read.rs:2303-2335`).
- One token (R8, R9, R12): `cte` = UNwindowed `DEDUPED_CTE`, limit 1, and EVERY `WHERE chain = ?` becomes `WHERE chain = ? AND token = ?` (`read.rs:835-837`, binds 12 values `read.rs:2205-2233`).
- Batch of up to 100 tokens (R10): every `WHERE chain = ?` becomes `WHERE chain = ? AND token IN ?` (`read.rs:830-834,2276-2296`).

Fragments the statement uses:

```sql
-- DEDUPED_CTE (read.rs:160-187). Comment lines removed, text otherwise verbatim.
WITH deduped AS (
    SELECT
        chain,
        token,
        block_number,
        tx_hash,
        log_index,
        side,
        trader,
        pool,
        quote_amount_raw,
        token_amount_raw,
        fee_raw,
        fee_known,
        quote_token,
        quote_decimals,
        quote_decimals_known,
        token_decimals,
        decimals_known,
        block_time,
        if(trades.venue = 'pons', 'pons-v2', trades.venue) AS venue
    FROM trades FINAL
    WHERE chain = ? AND is_deleted = 0
)";

/// `DEDUPED_CTE` with the board window applied, for the queries that aggregate
/// across ALL tokens. Single-token queries keep the unwindowed CTE, because the
```

Windowed variant (read.rs:189-202) replaces the WHERE line with:
```sql
    WHERE chain = ? AND is_deleted = 0
      AND trades.block_time >= now() - INTERVAL 7 DAY
```

PRICE_SQL (read.rs:289-294) and EVENT_ORD_SQL (read.rs:1280):
```sql
if(decimals_known = 1 AND quote_decimals_known = 1 AND token_amount_raw > 0,
   (quote_amount_raw / token_amount_raw)
       * pow(10, toInt32(token_decimals) - toInt32(quote_decimals)),
   NULL)";


(toUInt64(block_number) * 1048576 + toUInt64(log_index))
```

TOKENS_CTE (read.rs:1285-1317):
```sql
tok AS (
    SELECT
        token,
        argMax(curve, ver)                AS curve,
        argMax(deployer, ver)             AS deployer,
        argMax(image_uri, ver)            AS image_uri,
        argMax(description, ver)          AS description,
        argMax(socials, ver)              AS socials,
        argMax(name, ver)                 AS name,
        argMax(symbol, ver)               AS symbol,
        argMax(quote_token, ver)          AS quote_token,
        argMax(quote_decimals, ver)       AS quote_decimals,
        argMax(quote_decimals_known, ver) AS quote_decimals_known,
        argMax(token_decimals, ver)       AS token_decimals,
        argMax(decimals_known, ver)       AS decimals_known,
        argMax(total_supply, ver)         AS total_supply,
        argMax(curve_price_quote, ver)    AS curve_price_quote,
        argMax(curve_price_known, ver)    AS curve_price_known,
        argMax(supply_known, ver)         AS supply_known,
        argMax(graduation_threshold, ver) AS graduation_threshold,
        argMax(launch_block, ver)         AS launch_block,
        argMax(launch_time, ver)          AS launch_time,
        argMax(graduated, ver)            AS graduated,
        argMaxIf(launchpad, ver, launchpad != '') AS launchpad,
        argMax(progress_kind, ver)        AS progress_kind,
        max(progress_block)               AS venue_progress_block,
        argMax(progress_bps, (progress_block, progress_log_index, ver)) AS venue_progress_bps
```

WALLET_COHORTS_CTE (read.rs:105-118):
```sql
wc AS (
    SELECT
        wallet,
        argMax(is_sniper, ver)  AS sn,
        argMax(is_bundler, ver) AS bd,
        argMax(is_insider, ver) AS ins
    FROM wallet_cohorts
    WHERE chain = ? AND token = ?
    GROUP BY chain, token, wallet
    HAVING argMax(is_deleted, ver) = 0
)";

/// The most tokens one batched pulse read carries (the dev-tokens page's
```

The statement itself:

```sql
-- pulse_sql_with (read.rs:2352-2831), the string at read.rs:2360-2830. {cte} = windowed DEDUPED_CTE, {TOKENS_CTE}, {PRICE_SQL}, {EVENT_ORD_SQL} as above.
-- {limit} = 500 (PULSE_MAX_LIMIT, http_server.rs:335). {pad_filter} = empty, or "WHERE launchpad IN (...)" before the ranking.
        "{cte},
             {TOKENS_CTE},
             agg AS (
                 SELECT
                     token,
                     count()                                         AS trades,
                     countIf(side = 'buy')                           AS buys,
                     countIf(side = 'sell')                          AS sells,
                     uniqExact(trader)                               AS traders,
                     sumIf(quote_amount_raw / pow(10, quote_decimals),
                           quote_decimals_known = 1)                 AS volume_quote,
                     sumIf(quote_amount_raw, side = 'buy')           AS raw_in,
                     sumIf(quote_amount_raw, side = 'sell')          AS raw_out,
                     sumIf(fee_raw / pow(10, quote_decimals),
                           fee_known = 1 AND quote_decimals_known = 1)
                                                                     AS fees_quote,
                     countIf(fee_known = 1 AND quote_decimals_known = 1)
                                                                     AS fee_known_trades,
                     ifNull(argMax({PRICE_SQL}, {EVENT_ORD_SQL}), 0) AS last_price_quote,
                     toUInt8(argMax({PRICE_SQL}, {EVENT_ORD_SQL}) IS NOT NULL) AS priceable,
                     max(block_number)                               AS last_block,
                     any(venue)                                      AS trade_venue,
                     max({PRICE_SQL})                                AS high_price_quote
                 FROM deduped
                 GROUP BY token
             ),
             th AS (
                 SELECT
                     token,
                     toUInt8(1)                     AS present,
                     argMax(holder_count, ver)      AS holder_count,
                     argMax(top10_raw, ver)         AS top10_raw,
                     argMax(supply_raw, ver)        AS supply_raw,
                     argMax(insider_count, ver)     AS insider_count,
                     argMax(insider_raw, ver)       AS insider_raw,
                     argMax(sniper_count, ver)      AS sniper_count,
                     argMax(sniper_raw, ver)        AS sniper_raw,
                     argMax(bundler_count, ver)     AS bundler_count,
                     argMax(bundler_raw, ver)       AS bundler_raw,
                     argMax(ledger_complete, ver)   AS ledger_complete,
                     argMax(incomplete_reason, ver) AS incomplete_reason,
                     max(ver)                       AS summary_ver
                 FROM token_holders
                 WHERE chain = ?
                 GROUP BY chain, token
                 HAVING argMax(is_deleted, ver) = 0
             ),
             hold AS (
                 SELECT
                     token,
                     holder,
                     balance_raw,
                     ver AS row_ver,
                     toUInt8(1) AS present
                 FROM holders FINAL
                 WHERE chain = ? AND is_deleted = 0
             ),
             hold_n AS (
                 SELECT token, count() AS stored, max(row_ver) AS balance_ver
                 FROM hold
                 WHERE balance_raw > 0
                 GROUP BY token
             ),
             seen AS (
                 SELECT token, holder, toUInt8(1) AS ever
                 FROM holders
                 WHERE chain = ?
                   AND (token, holder) IN (SELECT token, deployer FROM tok)
                 GROUP BY chain, token, holder
             ),
             mir AS (
                 SELECT token, argMax(source_uri, ver) AS uri
                 FROM image_mirror
                 WHERE chain = ?
                 GROUP BY token
             ),
             joined AS (
             SELECT
                 tok.token                                   AS token,
                 tok.curve                                   AS curve,
                 tok.name                                    AS name,
                 tok.symbol                                  AS symbol,
                 tok.quote_token                             AS quote_token,
                 tok.image_uri                               AS image_uri,
                 tok.description                             AS description,
                 tok.socials                                 AS socials,
                 toUInt8((tok.token, '') IN (SELECT token, uri FROM mir)
                         OR (tok.token, tok.image_uri) IN (SELECT token, uri FROM mir)) AS image_mirrored,
                 multiIf(tok.graduated = 1, 'migrated',
                         ifNull(progress_approx, 0.) >= 0.5, 'about',
                         'new')                              AS stage,
                 progress_approx,
                 if(tok.quote_decimals_known = 1,
                    toFloat64(tok.graduation_threshold) / pow(10, tok.quote_decimals),
                    NULL)                                AS graduation_threshold,
                 if(tok.supply_known = 1 AND tok.decimals_known = 1,
                    toFloat64(tok.total_supply) / pow(10, tok.token_decimals),
                    NULL)                                    AS total_supply,
                 if(tok.supply_known = 1 AND tok.decimals_known = 1
                    AND (ifNull(agg.priceable, 0) = 1 OR tok.curve_price_known = 1),
                    if(ifNull(agg.priceable, 0) = 1,
                       agg.last_price_quote,
                       tok.curve_price_quote)
                       * toFloat64(tok.total_supply) / pow(10, tok.token_decimals),
                    NULL)                                    AS market_cap_quote,
                 ifNull(agg.trades, 0)                       AS trades,
                 ifNull(agg.buys, 0)                         AS buys,
                 ifNull(agg.sells, 0)                        AS sells,
                 ifNull(agg.traders, 0)                      AS traders,
                 ifNull(agg.volume_quote, 0)                 AS volume_quote,
                 if(ifNull(agg.priceable, 0) = 1,
                    agg.last_price_quote,
                    tok.curve_price_quote)                   AS last_price_quote,
                 greatest(ifNull(agg.priceable, 0), tok.curve_price_known)
                                                             AS priceable,
                 tok.launch_block                            AS launch_block,
                 toUnixTimestamp64Milli(tok.launch_time)     AS launch_time_ms,
                 ifNull(agg.last_block, tok.launch_block)    AS last_block,
                 ifNull(agg.fees_quote, 0)                   AS fees_quote,
                 ifNull(agg.fee_known_trades, 0)             AS fee_known_trades,
                 if(ifNull(th.ledger_complete, 0) = 1, th.holder_count, NULL)
                                                             AS holders,
                 if(ifNull(th.ledger_complete, 0) = 1 AND th.supply_raw > 0,
                    toFloat64(th.top10_raw) * 100 / toFloat64(th.supply_raw),
                    NULL)                                    AS top10_pct,
                 if(ifNull(th.ledger_complete, 0) = 1 AND th.supply_raw > 0
                    AND (dev.present = 1
                         OR (ifNull(hold_n.stored, 0) >= th.holder_count
                             AND ifNull(hold_n.balance_ver, 0) <= th.summary_ver)),
                    toFloat64(dev.balance_raw) * 100 / toFloat64(th.supply_raw),
                    NULL)                                    AS dev_pct,
                 if(ifNull(th.ledger_complete, 0) = 1
                    AND (dev.present = 1
                         OR (ifNull(hold_n.stored, 0) >= th.holder_count
                             AND ifNull(hold_n.balance_ver, 0) <= th.summary_ver)),
                    toNullable(ifNull(seen.ever, 0) = 1),
                    NULL)                                    AS dev_ever_held,
                 if(ifNull(th.ledger_complete, 0) = 1, th.insider_count, NULL)
                                                             AS insiders,
                 if(ifNull(th.ledger_complete, 0) = 1 AND th.supply_raw > 0,
                    toFloat64(th.insider_raw) * 100 / toFloat64(th.supply_raw),
                    NULL)                                    AS insider_pct,
                 if(ifNull(th.ledger_complete, 0) = 1, th.sniper_count, NULL)
                                                             AS snipers,
                 if(ifNull(th.ledger_complete, 0) = 1 AND th.supply_raw > 0,
                    toFloat64(th.sniper_raw) * 100 / toFloat64(th.supply_raw),
                    NULL)                                    AS sniper_pct,
                 if(ifNull(th.ledger_complete, 0) = 1, th.bundler_count, NULL)
                                                             AS bundlers,
                 if(ifNull(th.ledger_complete, 0) = 1 AND th.supply_raw > 0,
                    toFloat64(th.bundler_raw) * 100 / toFloat64(th.supply_raw),
                    NULL)                                    AS bundler_pct,
                 if(ifNull(th.ledger_complete, 0) = 1,
                    toUInt8(0),
                    if(th.present = 1,
                       toUInt8(th.incomplete_reason),
                       toUInt8(1)))                          AS cohort_reason,
                 agg.high_price_quote                          AS high_price_quote,
                 tok.quote_decimals                           AS quote_decimals,
                 tok.quote_decimals_known                     AS quote_decimals_known,
                 if(tok.launchpad != '', tok.launchpad, agg.trade_venue)
                                                              AS launchpad,
                 toUInt8(tok.deployer != '')                  AS deployer_known
             FROM tok
             LEFT JOIN agg ON agg.token = tok.token
             LEFT JOIN th  ON th.token  = tok.token
             LEFT JOIN hold AS dev
                    ON dev.token = tok.token AND dev.holder = tok.deployer
             LEFT JOIN hold_n ON hold_n.token = tok.token
             LEFT JOIN seen
                    ON seen.token = tok.token AND seen.holder = tok.deployer
             ARRAY JOIN [if(tok.progress_kind = 'quote_threshold' AND tok.graduation_threshold > 0,
                 toNullable(greatest(0., least(1.,
                    (toFloat64(ifNull(agg.raw_in, 0)) - toFloat64(ifNull(agg.raw_out, 0)))
                        / toFloat64(tok.graduation_threshold)))),
                 if(tok.venue_progress_block > 0,
                    toNullable(least(1., toFloat64(tok.venue_progress_bps) / 10000.)),
                    NULL))] AS progress_approx
             ),
             ranked AS (
                 SELECT
                     *,
                     row_number() OVER (
                         PARTITION BY stage
                         ORDER BY multiIf(stage = 'about',    progress_approx,
                                          stage = 'migrated', toFloat64(last_block),
                                          toFloat64(launch_block)) DESC,
                                  toFloat64(last_block) DESC
                     ) AS rn
                 FROM joined{pad_filter}
             )
             SELECT
                 token, curve, name, symbol, quote_token, stage, progress_approx,
                 graduation_threshold, total_supply, market_cap_quote,
                 trades, buys, sells, traders, volume_quote, last_price_quote,
                 priceable, launch_block, launch_time_ms, last_block,
                 fees_quote, fee_known_trades,
                 holders, top10_pct, dev_pct, dev_ever_held, insiders, insider_pct,
                 snipers, sniper_pct, cohort_reason, image_uri,
                 bundlers, bundler_pct, high_price_quote, quote_decimals,
                 quote_decimals_known, description, socials, image_mirrored,
                 launchpad, deployer_known
             FROM ranked
             WHERE rn <= {limit}
             ORDER BY rn ASC, launch_block DESC
             LIMIT {limit}{READ_BOUNDS}"
```


What this one statement reads, in order (all `chain = robinhood`):

| CTE | Table and how | Scope (board variant) |
|---|---|---|
| `deduped` | `trades FINAL WHERE chain=? AND is_deleted=0 AND block_time >= now() - 7 DAY` | every trade of the last 7 days, for every token |
| `tok` | `tokens` GROUP BY token, 24 aggregated columns (`argMax(.., ver)`, one `argMaxIf`, one `max`) | every token ever launched on the chain (not windowed) |
| `agg` | GROUP BY token over `deduped` | counts, `uniqExact(trader)`, volume, fees, last price via `argMax`, high via `max` |
| `th` | `token_holders` argMax per token | every token with a holder summary |
| `hold` | `holders FINAL` | every stored holder row of every token (not restricted to deployers) |
| `hold_n` | GROUP BY token over `hold` | stored-holder counts |
| `seen` | `holders` GROUP BY (chain, token, holder), restricted by `(token, holder) IN (SELECT token, deployer FROM tok)` | deployer rows only |
| `mir` | `image_mirror` argMax per token | every token |
| `joined` | `tok LEFT JOIN agg, th, hold(dev), hold_n, seen` + `ARRAY JOIN` for progress | one row per token |
| `ranked` | `row_number() OVER (PARTITION BY stage ...)` | all tokens, then `rn <= limit` |

Verification of the known issue ("`/pulse` flaky: one dedup CTE over trades + holders + token_holders + tokens read about 7 M rows in about 10 s"): CONFIRMED IN THE REPO, with the authors' own measurements.

- `docs/architecture/st-indexerd-evm.md:5017-5035`: on ft-1 on 2026-09-12 `/pulse` answered 502 for hours with `Code: 159 TIMEOUT_EXCEEDED` at its own 10 s deadline. "trades grew (4.1M rows; the FINAL dedup alone is 321 MiB and 7.7M rows read per call)". The same query took 2.1 s unbounded, 12.7 s once the group-by spilled (spill past 500 MB), 2.2 s with the spill point raised. p50 went from 22 ms to 9 s in one day.
- `docs/architecture/st-indexerd-evm.md:5049-5051`: "The read is O(all trades) per call and the table grows about 900k rows a day".
- `coalesce.rs:3-14`: on 2026-09-10 the query ran 331 times in two hours, median 539 MiB, peak 662 MiB, 2.4 s average and 8.4 s worst, 83 runs died with Code 241 because copies ran at once.
- Fixes in the code at `d45e154138` (all mitigation, none structural): 2 s coalescing (`coalesce.rs`), spill raised to 1.5 GB and kill at 3 GB (`read.rs:67-88`), `hold` read through `FINAL` instead of GROUP BY (`read.rs:2451-2494`), a 7 day lookback on the trades CTE (`read.rs:42,189-202`), `seen` restricted to deployers (`read.rs:2516-2526`). The authors name the structural answer as unbuilt: "per-token aggregates maintained at insert time" (`docs/architecture/st-indexerd-evm.md:5051-5055`).
- What is still O(chain) in this statement even after those fixes: `tok` (all tokens), `th`, `hold` (all holder rows), `mir`, plus 7 days of trades with `FINAL`.

#### 1.5.2 R2 `/board`

```sql
-- board_sql_for (read.rs:2916-2974), the string at read.rs:2922-2972. {having} = empty, or "HAVING launchpad IN (...)"
        "{cte},
             tok_lite AS (
                 SELECT
                     token,
                     argMax(name, ver)      AS name,
                     argMax(symbol, ver)    AS symbol,
                     argMax(image_uri, ver)   AS image_uri,
                     argMax(description, ver) AS description,
                     argMax(socials, ver)     AS socials,
                     argMaxIf(launchpad, ver, launchpad != '') AS launchpad
                 FROM tokens
                 WHERE chain = ?
                 GROUP BY chain, token
                 HAVING argMax(is_deleted, ver) = 0
             ),
             mir AS (
                 SELECT token, argMax(source_uri, ver) AS uri
                 FROM image_mirror
                 WHERE chain = ?
                 GROUP BY token
             )
             SELECT
                 d.token                                           AS token,
                 ifNull(any(tok_lite.name), '')                    AS name,
                 ifNull(any(tok_lite.symbol), '')                  AS symbol,
                 ifNull(any(tok_lite.image_uri), '')                AS image_uri,
                 any(venue)                                        AS venue,
                 any(quote_token)                                  AS quote_token,
                 count()                                           AS trades,
                 countIf(side = 'buy')                             AS buys,
                 countIf(side = 'sell')                            AS sells,
                 uniqExact(trader)                                 AS traders,
                 sumIf(quote_amount_raw / pow(10, quote_decimals),
                       quote_decimals_known = 1)                   AS volume_quote,
                 ifNull(argMax({PRICE_SQL}, {EVENT_ORD_SQL}), 0)   AS last_price_quote,
                 toUInt8(argMax({PRICE_SQL}, {EVENT_ORD_SQL}) IS NOT NULL) AS priceable,
                 min(block_number)                                 AS first_block,
                 max(block_number)                                 AS last_block,
                 toUnixTimestamp64Milli(max(block_time))           AS last_trade_ms,
                 ifNull(any(tok_lite.description), '')             AS description,
                 any(tok_lite.socials)                             AS socials,
                 toUInt8((d.token, '') IN (SELECT token, uri FROM mir)
                         OR (d.token, ifNull(any(tok_lite.image_uri), '')) IN (SELECT token, uri FROM mir)) AS image_mirrored,
                 {BOARD_LAUNCHPAD_SQL}
             FROM deduped AS d
             LEFT JOIN tok_lite ON tok_lite.token = d.token
             GROUP BY d.token{having}
             ORDER BY last_block DESC
             LIMIT {limit}{READ_BOUNDS}"
```

R5 `/tokens/{token}` is the same statement with the unwindowed `DEDUPED_CTE` and `WHERE d.token = ?` before `GROUP BY d.token` (`read.rs:2838-2893`).

#### 1.5.3 R12 `token_windows` (read.rs:689-745), the statement template

```sql
-- deduped_cte_windowed(8) with "WHERE chain = ?" replaced by "WHERE chain = ? AND token = ?", then:
pub fn token_windows_sql() -> String {
    let window = |w: &str, iv: &str| -> String {
        format!(
            "    countIf(block_time > now() - INTERVAL {iv}) AS trades_{w},\n    \
             countIf(side = 'buy' AND block_time > now() - INTERVAL {iv}) AS buys_{w},\n    \
             countIf(side = 'sell' AND block_time > now() - INTERVAL {iv}) AS sells_{w},\n    \
             uniqExactIf(trader, block_time > now() - INTERVAL {iv}) AS traders_{w},\n    \
             sumIf(quote_amount_raw / pow(10, quote_decimals),\n          \
                   quote_decimals_known = 1 AND block_time > now() - INTERVAL {iv}) AS volume_{w},\n    \
             sumIf(quote_amount_raw / pow(10, quote_decimals),\n          \
                   quote_decimals_known = 1 AND side = 'buy'\n          \
                   AND block_time > now() - INTERVAL {iv}) AS buy_volume_{w},\n    \
             sumIf(quote_amount_raw / pow(10, quote_decimals),\n          \
                   quote_decimals_known = 1 AND side = 'sell'\n          \
                   AND block_time > now() - INTERVAL {iv}) AS sell_volume_{w},\n    \
             argMaxIf({PRICE_SQL}, {EVENT_ORD_SQL},\n             \
                      block_time <= now() - INTERVAL {iv}) AS ref_price_{w},\n"
        )
    };
    let mut sql = deduped_cte_windowed(WINDOWS_LOOKBACK_DAYS)
        .replace("WHERE chain = ?", "WHERE chain = ? AND token = ?");
    sql.push_str("\nSELECT\n    token,\n");
    for (w, iv) in [
        ("1m", "1 MINUTE"),
        ("5m", "5 MINUTE"),
        ("30m", "30 MINUTE"),
        ("1h", "1 HOUR"),
        ("6h", "6 HOUR"),
        ("24h", "24 HOUR"),
    ] {
        sql.push_str(&window(w, iv));
    }
    let buy_fee = newest_fee_bps_sql("buy");
    let sell_fee = newest_fee_bps_sql("sell");
    sql.push_str(&format!(
        "    argMax({PRICE_SQL}, {EVENT_ORD_SQL}) AS last_price,\n    \
         {buy_fee} AS buy_fee_bps,\n    \
         {sell_fee} AS sell_fee_bps\n\
         FROM deduped\nGROUP BY token"
    ));
    sql
}

```

Expanded, the statement is one pass over the token's last 8 days of deduped trades with, for each of 1m, 5m, 30m, 1h, 6h, 24h: `countIf`, `countIf(side=..)`, `uniqExactIf(trader, ..)`, three `sumIf` of scaled quote volume, and `argMaxIf(PRICE_SQL, EVENT_ORD, block_time <= now() - INTERVAL w)` as the reference price; plus `argMax(PRICE_SQL, EVENT_ORD) AS last_price` and `nullIf(argMaxIfOrNull(if(fee_known = 1 AND quote_amount_raw > 0, fee_raw / quote_amount_raw * 10000, -1), EVENT_ORD, side = ..), -1)` per side (`read.rs:682-686,689-745`).

### 1.6 All other statements, verbatim

```sql
-- trades(): read.rs:1399-1415 (DEDUPED_CTE unwindowed + SELECT)
            "{DEDUPED_CTE}
             SELECT
                 block_number,
                 tx_hash,
                 log_index,
                 side,
                 trader,
                 quote_amount_raw,
                 token_amount_raw,
                 quote_token,
                 ifNull({PRICE_SQL}, 0)              AS price_quote,
                 toUInt8({PRICE_SQL} IS NOT NULL)    AS priceable,
                 toUnixTimestamp64Milli(block_time)  AS block_time_ms
             FROM deduped
             WHERE token = ?
             ORDER BY block_number DESC, log_index DESC
             LIMIT {limit}{READ_BOUNDS}"
```

```sql
-- terminal_trades_sql: read.rs:387-430. {trader} adds: AND trader = ?   {before} adds: AND (block_number, log_index) < (?, ?)
        "{DEDUPED_CTE},
         {WALLET_COHORTS_CTE}
         SELECT
             deduped.block_number                AS block_number,
             deduped.tx_hash                     AS tx_hash,
             deduped.log_index                   AS log_index,
             deduped.side                        AS side,
             deduped.trader                      AS trader,
             deduped.quote_amount_raw            AS quote_amount_raw,
             deduped.token_amount_raw            AS token_amount_raw,
             deduped.quote_token                 AS quote_token,
             ifNull({PRICE_SQL}, 0)              AS price_quote,
             toUInt8({PRICE_SQL} IS NOT NULL)    AS priceable,
             toUnixTimestamp64Milli(block_time)  AS block_time_ms,
             wc.sn                               AS is_sniper,
             wc.bd                               AS is_bundler,
             wc.ins                              AS is_insider
         FROM deduped
         LEFT JOIN wc ON wc.wallet = deduped.trader
         WHERE deduped.token = ?{trader}{before}
         ORDER BY block_number DESC, log_index DESC
         LIMIT ?{READ_BOUNDS}"
    )
}

/// One row of the trenches-style pulse board: a token plus its lifecycle stage.
///
/// `Default` is for tests only. It does not affect the `clickhouse::Row`
/// binding, which is POSITIONAL over the declared field order and unaffected
```

```sql
-- holders(): read.rs:1562-1669
                "WITH
                     sm AS (
                         SELECT
                             toUInt8(1)                     AS k,
                             argMax(holder_count, ver)      AS hc,
                             argMax(supply_raw, ver)        AS sr,
                             argMax(ledger_complete, ver)   AS lc,
                             argMax(incomplete_reason, ver) AS ir,
                             max(ver)                       AS sv,
                             toUInt8(1)                     AS present
                         FROM token_holders
                         WHERE chain = ? AND token = ?
                         GROUP BY chain, token
                         HAVING argMax(is_deleted, ver) = 0
                     ),
                     bal AS (
                         SELECT
                             toUInt8(1)               AS k,
                             holder,
                             argMax(balance_raw, ver) AS bl,
                             argMax(rank, ver)        AS rk,
                             max(ver)                 AS bv
                         FROM holders
                         WHERE chain = ? AND token = ?
                         GROUP BY chain, token, holder
                         HAVING argMax(is_deleted, ver) = 0 AND argMax(rank, ver) > 0
                     ),
                     wc AS (
                         SELECT
                             wallet,
                             argMax(is_sniper, ver)  AS sn,
                             argMax(is_bundler, ver) AS bd,
                             argMax(is_insider, ver) AS ins,
                             argMax(is_dev, ver)     AS dv
                         FROM wallet_cohorts
                         WHERE chain = ? AND token = ?
                         GROUP BY chain, token, wallet
                         HAVING argMax(is_deleted, ver) = 0
                     ),
                     tr AS (
                         SELECT
                             tr                                                  AS wallet,
                             toFloat64(sumIf(qa, sd = 'buy'))  / pow(10, max(qd)) AS bq,
                             toFloat64(sumIf(qa, sd = 'sell')) / pow(10, max(qd)) AS sq,
                             toFloat64(sumIf(ta, sd = 'buy'))  / pow(10, max(td)) AS bt,
                             toFloat64(sumIf(ta, sd = 'sell')) / pow(10, max(td)) AS st,
                             countIf(sd = 'buy')                                  AS nb,
                             countIf(sd = 'sell')                                 AS ns
                         FROM (
                             SELECT
                                 argMax(trader, ver)               AS tr,
                                 argMax(side, ver)                 AS sd,
                                 argMax(quote_amount_raw, ver)     AS qa,
                                 argMax(token_amount_raw, ver)     AS ta,
                                 argMax(quote_decimals, ver)       AS qd,
                                 argMax(quote_decimals_known, ver) AS qdk,
                                 argMax(token_decimals, ver)       AS td,
                                 argMax(decimals_known, ver)       AS dk
                             FROM trades
                             WHERE chain = ? AND token = ?
                             GROUP BY chain, token, block_number, tx_hash, log_index
                             HAVING argMax(is_deleted, ver) = 0
                         )
                         WHERE tr != '' AND dk = 1 AND qdk = 1
                         GROUP BY tr
                     )
                 SELECT
                     bal.holder                    AS holder,
                     bal.bl                        AS balance_raw,
                     bal.rk                        AS rank,
                     bal.bv                        AS balance_ver,
                     sm.present                    AS summary_present,
                     sm.hc                         AS holder_count,
                     sm.sr                         AS supply_raw,
                     sm.lc                         AS ledger_complete,
                     sm.ir                         AS incomplete_reason,
                     sm.sv                         AS summary_ver,
                     wc.sn                         AS is_sniper,
                     wc.bd                         AS is_bundler,
                     wc.ins                        AS is_insider,
                     wc.dv                         AS is_dev,
                     tr.bq                         AS bought_quote,
                     tr.sq                         AS sold_quote,
                     tr.bt                         AS bought_tokens,
                     tr.st                         AS sold_tokens,
                     tr.nb                         AS buy_count,
                     tr.ns                         AS sell_count
                 FROM bal
                 LEFT JOIN sm ON bal.k = sm.k
                 LEFT JOIN wc ON wc.wallet = bal.holder
                 LEFT JOIN tr ON tr.wallet = bal.holder
                 ORDER BY bal.bl DESC
                 LIMIT ?",
```

```sql
-- marks_sql: read.rs:954-998
        "{DEDUPED_CTE},
         {WALLET_COHORTS_CTE},
         flagged AS (
             SELECT
                 intDiv(toInt64(toUnixTimestamp(deduped.block_time)), ?) * ? AS bucket_ts,
                 arrayJoin(arrayConcat(
                     if(deduped.trader = ?, ['dev'], []),
                     if(wc.sn = 1, ['sniper'], []),
                     if(wc.bd = 1, ['bundler'], [])))                     AS kind,
                 toInt64(toUnixTimestamp(deduped.block_time))               AS ts,
                 deduped.side                                               AS side,
                 deduped.trader                                             AS trader,
                 if(deduped.quote_decimals_known = 1,
                    deduped.quote_amount_raw / pow(10, deduped.quote_decimals),
                    0)                                                      AS quote_amount,
                 deduped.tx_hash                                            AS tx_hash
             FROM deduped
             LEFT JOIN wc ON wc.wallet = deduped.trader
             WHERE deduped.token = ?
               AND deduped.block_time >= toDateTime64(?, 3)
               AND deduped.block_time <  toDateTime64(?, 3)
               AND (deduped.trader = ? OR wc.sn = 1 OR wc.bd = 1)
               AND deduped.side IN ('buy', 'sell')
         )
         SELECT bucket_ts, kind, cnt, buys, sells, ts, side, trader, quote_amount, tx_hash
         FROM (
             SELECT
                 bucket_ts, kind, ts, side, trader, quote_amount, tx_hash,
                 count()               OVER w AS cnt,
                 countIf(side = 'buy') OVER w AS buys,
                 countIf(side = 'sell') OVER w AS sells
             FROM flagged
             WINDOW w AS (PARTITION BY bucket_ts, kind)
         )
         ORDER BY bucket_ts, kind, quote_amount DESC, ts
         LIMIT ? BY bucket_ts, kind
         LIMIT ?"
    )
}

/// One search hit, from the token dimension alone (no trade join: a search
/// box wants a name, a picture and a way to open the terminal, and the
```

```sql
-- search_sql / search_by_address_sql: read.rs:1050-1090
    "SELECT token, name, symbol, image_uri, launch_block, launch_time_ms, graduated
     FROM (
         SELECT
             token,
             argMax(name, ver)                                 AS name,
             argMax(symbol, ver)                               AS symbol,
             argMax(image_uri, ver)                            AS image_uri,
             argMax(launch_block, ver)                         AS launch_block,
             toUnixTimestamp64Milli(argMax(launch_time, ver))  AS launch_time_ms,
             argMax(graduated, ver)                            AS graduated
         FROM tokens
         WHERE chain = ?
         GROUP BY chain, token
         HAVING argMax(is_deleted, ver) = 0
     )
     WHERE startsWith(lower(symbol), ?) OR startsWith(lower(name), ?)
     ORDER BY (lower(symbol) = ?) DESC, launch_time_ms DESC
     LIMIT ?
     SETTINGS max_execution_time = 2"
}

/// The same projection for one address: the dedup bound to the token.
pub fn search_by_address_sql() -> &'static str {
    "SELECT token, name, symbol, image_uri, launch_block, launch_time_ms, graduated
     FROM (
         SELECT
             token,
             argMax(name, ver)                                 AS name,
             argMax(symbol, ver)                               AS symbol,
             argMax(image_uri, ver)                            AS image_uri,
             argMax(launch_block, ver)                         AS launch_block,
             toUnixTimestamp64Milli(argMax(launch_time, ver))  AS launch_time_ms,
             argMax(graduated, ver)                            AS graduated
         FROM tokens
         WHERE chain = ? AND token = ?
         GROUP BY chain, token
         HAVING argMax(is_deleted, ver) = 0
     )
     SETTINGS max_execution_time = 2"
```

```sql
-- dev_tokens statement 1 (deployer of the token): read.rs:1832-1836
                "SELECT argMax(deployer, ver) AS d
                 FROM tokens
                 WHERE chain = ? AND token = ?
                 GROUP BY chain, token
                 HAVING argMax(is_deleted, ver) = 0",
```

```sql
-- dev_tokens statement 2 (the deployer's tokens): read.rs:1856-1873
                "SELECT token, nm AS name, sy AS symbol, lb AS launch_block,
                        launch_time_ms
                 FROM (
                     SELECT
                         token,
                         argMax(deployer, ver)                             AS dep,
                         argMax(name, ver)                                 AS nm,
                         argMax(symbol, ver)                               AS sy,
                         argMax(launch_block, ver)                         AS lb,
                         toUnixTimestamp64Milli(argMax(launch_time, ver))  AS launch_time_ms
                     FROM tokens
                     WHERE chain = ?
                     GROUP BY chain, token
                     HAVING argMax(is_deleted, ver) = 0
                 )
                 WHERE dep = ?
                 ORDER BY lb DESC
                 LIMIT ?",
```

```sql
-- dev_tokens statement 3 (the deployer's total): read.rs:1884-1891
                "SELECT toUInt64(count()) FROM (
                     SELECT token, argMax(deployer, ver) AS dep
                     FROM tokens
                     WHERE chain = ?
                     GROUP BY chain, token
                     HAVING argMax(is_deleted, ver) = 0
                 )
                 WHERE dep = ?",
```

```sql
-- status statement 1 (launch): read.rs:1931-1936
                "SELECT argMax(launch_block, ver),
                        argMax(graduated, ver)
                 FROM tokens
                 WHERE chain = ? AND token = ?
                 GROUP BY chain, token
                 HAVING argMax(is_deleted, ver) = 0 AND argMax(curve, ver) != ''",
```

```sql
-- status statement 2 (watermark): read.rs:1946-1952
                "SELECT
                     argMax(last_block, updated_at),
                     argMax(backfill_floor, updated_at),
                     argMax(heal_from, updated_at),
                     argMax(heal_to, updated_at)
                 FROM watermark
                 WHERE chain = ?",
```

```sql
-- populated (cached 60 s in RAM): read.rs:2010-2017
                // The NEWEST row per target must say populated. A rebuild
                // writes a populated = 0 row before it truncates, so mere
                // presence of a row proves nothing.
                "SELECT target
                 FROM derived_populated
                 WHERE chain = ? AND target IN ('candles_1s', 'trader_daily')
                 GROUP BY target
                 HAVING argMax(populated, ver) = 1",
```

```sql
-- top_traders statement 1 (token age): read.rs:2064-2071
                "SELECT toUInt64(greatest(dateDiff('day', min(lt), now64(3)), 0))
                 FROM (
                     SELECT argMax(launch_time, ver) AS lt
                     FROM tokens
                     WHERE chain = ? AND token = ?
                     GROUP BY chain, token
                     HAVING argMax(is_deleted, ver) = 0
                 )",
```

```sql
-- trader_agg_projection (read.rs:1119-1163) wrapped around the rollup or the trades source
    // source's chain and token, then the limit.
    format!(
        "WITH {WALLET_COHORTS_CTE}
         SELECT
             t.trader              AS trader,
             t.bought_quote        AS bought_quote,
             t.sold_quote          AS sold_quote,
             t.bought_tokens       AS bought_tokens,
             t.sold_tokens         AS sold_tokens,
             t.buy_count           AS buy_count,
             t.sell_count          AS sell_count,
             t.realized_pnl_quote  AS realized_pnl_quote,
             t.first_ts            AS first_ts,
             t.last_ts             AS last_ts,
             wc.sn                 AS is_sniper,
             wc.bd                 AS is_bundler,
             wc.ins                AS is_insider
         FROM (
         SELECT
             trader,
             toFloat64(sum(bq))   / pow(10, max(qd)) AS bought_quote,
             toFloat64(sum(sq))   / pow(10, max(qd)) AS sold_quote,
             toFloat64(sum(bt))   / pow(10, max(td)) AS bought_tokens,
             toFloat64(sum(st))   / pow(10, max(td)) AS sold_tokens,
             sum(nb)                                  AS buy_count,
             sum(ns)                                  AS sell_count,
             if(sum(bt) > 0,
                (toFloat64(sum(sq))
                   - (toFloat64(sum(bq)) / toFloat64(sum(bt)))
                     * toFloat64(least(sum(st), sum(bt))))
                  / pow(10, max(qd)),
                toFloat64(sum(sq)) / pow(10, max(qd)))  AS realized_pnl_quote,
             toInt64(toUnixTimestamp(min(ft)))         AS first_ts,
             toInt64(toUnixTimestamp(max(lt)))         AS last_ts
         FROM ({from_clause})
         GROUP BY trader
         ) AS t
         LEFT JOIN wc ON wc.wallet = t.trader
         ORDER BY t.realized_pnl_quote DESC
         LIMIT ?"
    )
}

```

```sql
-- trader_agg_rollup_sql source (read.rs:1165-1190)
        "SELECT
             trader,
             buy_quote_raw   AS bq,
             sell_quote_raw  AS sq,
             buy_tokens_raw  AS bt,
             sell_tokens_raw AS st,
             buys            AS nb,
             sells           AS ns,
             first_trade     AS ft,
             last_trade      AS lt,
             quote_decimals  AS qd,
             token_decimals  AS td
         FROM trader_daily
         WHERE chain = ? AND token = ?",
    )
}

/// The raw source: deduped trades, one row per event, shaped like a rollup
/// row so the same projection folds it. Aliases never shadow the columns the
/// One row of `STATUS_LAUNCH_SQL`, decoded BY POSITION.
///
/// A named alias rather than a bare tuple so the two columns cannot be read
/// in the wrong order at a glance.
pub type StatusLaunchRow = (u64, u8);
```

```sql
-- trader_agg_trades_sql source (read.rs:1203-1236)
        "SELECT
             tr AS trader,
             if(sd = 'buy',  qa, toUInt128(0)) AS bq,
             if(sd = 'sell', qa, toUInt128(0)) AS sq,
             if(sd = 'buy',  ta, toUInt128(0)) AS bt,
             if(sd = 'sell', ta, toUInt128(0)) AS st,
             toUInt64(sd = 'buy')               AS nb,
             toUInt64(sd = 'sell')              AS ns,
             toDateTime(bt0)                    AS ft,
             toDateTime(bt0)                    AS lt,
             qd,
             td
         FROM (
             SELECT
                 argMax(trader, ver)               AS tr,
                 argMax(side, ver)                 AS sd,
                 argMax(quote_amount_raw, ver)     AS qa,
                 argMax(token_amount_raw, ver)     AS ta,
                 argMax(block_time, ver)           AS bt0,
                 argMax(quote_decimals, ver)       AS qd,
                 argMax(quote_decimals_known, ver) AS qdk,
                 argMax(token_decimals, ver)       AS td,
                 argMax(decimals_known, ver)       AS dk
             FROM trades
             WHERE chain = ? AND token = ?
             GROUP BY chain, token, block_number, tx_hash, log_index
             HAVING argMax(is_deleted, ver) = 0
         )
         WHERE tr != '' AND dk = 1 AND qdk = 1",
    )
}

```

```sql
-- quote_token_of: read.rs:2126-2130
                 FROM tokens
                 WHERE chain = ? AND token = ?
                 GROUP BY chain, token
                 HAVING argMax(is_deleted, ver) = 0",
            )
```

```sql
-- token_facts: read.rs:1480-1494
            .client
            .query(
                "SELECT
                     argMax(deployer, ver)             AS deployer,
                     argMax(quote_token, ver)          AS quote_token,
                     argMax(total_supply, ver)         AS total_supply,
                     argMax(supply_known, ver)         AS supply_known,
                     argMax(token_decimals, ver)       AS token_decimals,
                     argMax(decimals_known, ver)       AS decimals_known,
                     argMax(quote_decimals, ver)       AS quote_decimals,
                     argMax(quote_decimals_known, ver) AS quote_decimals_known
                 FROM tokens
                 WHERE chain = ? AND token = ?
                 GROUP BY chain, token
                 HAVING argMax(is_deleted, ver) = 0",
```

```sql
-- quote_assets: read.rs:1432-1436 (loaded by evm-api every 60 s into RAM, bin/evm_api.rs:50-70)
                "SELECT address, argMax(symbol, ver) AS sym
                 FROM quote_assets
                 WHERE chain = ?
                 GROUP BY chain, address
                 HAVING argMax(is_deleted, ver) = 0",
```

```sql
-- quote_asset_decimals: read.rs:1451-1460 (once per process, http_server.rs stable_decimals)
        address: &str,
    ) -> Result<Option<u8>, WriterError> {
        let rows: Vec<(u8, u8)> = self
            .client
            .query(
                "SELECT argMax(decimals, ver) AS d, argMax(decimals_known, ver) AS k
                 FROM quote_assets
                 WHERE chain = ? AND address = ?
                 GROUP BY chain, address
                 HAVING argMax(is_deleted, ver) = 0",
```

#### Candle statements, then the `st-api` directory statements (section 4)

```sql
-- ladder_sql: candles.rs:220-250. {table} = candles_1s or candles_1m; {interval} = the requested resolution's INTERVAL (1 SECOND ... 1 DAY)
        "SELECT
             toInt64(toUnixTimestamp(bucket)) AS ts,
             argMinMerge(open)                AS open,
             max(high)                        AS high,
             min(low)                         AS low,
             argMaxMerge(close)               AS close,
             sum(vol_quote)                   AS volume_quote,
             sum(vol_token)                   AS volume_token,
             sum(trades)                      AS trades,
             sum(buys)                        AS buys,
             sum(sells)                       AS sells
         FROM (
             SELECT
                 toStartOfInterval(ts, {interval}) AS bucket,
                 open, high, low, close, vol_quote, vol_token, trades, buys, sells
             FROM {table}
             WHERE chain = ?
               AND token = ?
               AND ts >= fromUnixTimestamp(?)
               AND ts <  fromUnixTimestamp(?)
         )
         GROUP BY bucket
         ORDER BY bucket ASC"
```

```sql
-- trades_fallback_sql: candles.rs:259-313
        "SELECT
             toInt64(toUnixTimestamp(bucket)) AS ts,
             argMin(price_quote, ord)         AS open,
             max(price_quote)                 AS high,
             min(price_quote)                 AS low,
             argMax(price_quote, ord)         AS close,
             sum(vol_quote)                   AS volume_quote,
             sum(vol_token)                   AS volume_token,
             count()                          AS trades,
             countIf(is_buy)                  AS buys,
             countIf(NOT is_buy)              AS sells
         FROM (
             SELECT
                 toStartOfInterval(bt, {interval})                AS bucket,
                 (block_number, log_index)                        AS ord,
                 (toFloat64(qa) / toFloat64(ta))
                     * pow(10, toInt32(td) - toInt32(qd))         AS price_quote,
                 toFloat64(qa) / pow(10, qd)                      AS vol_quote,
                 toFloat64(ta) / pow(10, td)                      AS vol_token,
                 sd = 'buy'                                       AS is_buy
             FROM (
                 SELECT
                     block_number, log_index,
                     argMax(block_time, ver)            AS bt,
                     argMax(side, ver)                  AS sd,
                     argMax(quote_amount_raw, ver)      AS qa,
                     argMax(token_amount_raw, ver)      AS ta,
                     argMax(quote_decimals, ver)        AS qd,
                     argMax(quote_decimals_known, ver)  AS qdk,
                     argMax(token_decimals, ver)        AS td,
                     argMax(decimals_known, ver)        AS dk
                 FROM trades
                 WHERE chain = ?
                   AND token = ?
                   AND block_time >= fromUnixTimestamp(?)
                   AND block_time <  fromUnixTimestamp(?)
                 GROUP BY chain, token, block_number, tx_hash, log_index
                 HAVING argMax(is_deleted, ver) = 0
             )
             WHERE dk = 1
               AND qdk = 1
               AND ta > 0
         )
         WHERE isFinite(price_quote) AND price_quote > 0
         GROUP BY bucket
         ORDER BY bucket ASC"
```

```sql
-- st-api ClickHouseTokenDirectory statements: crates/st-api/src/hood/adapters.rs:36-67
const CURVE_SQL: &str = "SELECT argMax(curve, ver) AS curve FROM pulse_evm.tokens \
     WHERE chain = {chain:String} AND token = {token:String} \
     GROUP BY chain, token HAVING argMax(is_deleted, ver) = 0 LIMIT 1 FORMAT JSONEachRow";
/// The resolver's facts from the newest live `tokens` row. A point read on the sort key.
const LISTING_SQL: &str = "SELECT argMax(launchpad, ver) AS launchpad, \
     argMax(curve, ver) AS curve, argMax(graduated_block, ver) > 0 AS graduated, \
     argMax(quote_token, ver) AS quote_token \
     FROM pulse_evm.tokens \
     WHERE chain = {chain:String} AND token = {token:String} \
     GROUP BY chain, token HAVING argMax(is_deleted, ver) = 0 LIMIT 1 FORMAT JSONEachRow";
/// The most pools one token may have. The read asks for one more (`LIMIT 9`), so a token with
/// more is an error (fail closed), never a silently cut list that could hide a second pool.
pub(crate) const MAX_POOLS_READ: usize = 8;
/// The live v4 pools of one token. `pools` is sorted by `(chain, pool_id)` with no `token`
/// index, so this scans the chain's pools; the table holds one row per Initialize. Bounded by
/// `MAX_POOLS_READ` plus one and `DIRECTORY_TIMEOUT`.
const POOLS_OF_TOKEN_SQL: &str = "SELECT pool_id, argMax(token, ver) AS token, \
     argMax(currency0, ver) AS currency0, argMax(currency1, ver) AS currency1, \
     argMax(fee, ver) AS fee, argMax(tick_spacing, ver) AS tick_spacing, \
     argMax(hooks, ver) AS hooks, argMax(venue, ver) AS venue \
     FROM pulse_evm.pools \
     WHERE chain = {chain:String} AND token = {token:String} AND kind = 'v4' \
     GROUP BY pool_id HAVING argMax(is_deleted, ver) = 0 \
     ORDER BY pool_id LIMIT 9 FORMAT JSONEachRow";
/// One live v4 pool by id: a point read on the sort key.
const POOL_BY_ID_SQL: &str = "SELECT pool_id, argMax(token, ver) AS token, \
     argMax(currency0, ver) AS currency0, argMax(currency1, ver) AS currency1, \
     argMax(fee, ver) AS fee, argMax(tick_spacing, ver) AS tick_spacing, \
     argMax(hooks, ver) AS hooks, argMax(venue, ver) AS venue \
     FROM pulse_evm.pools \
     WHERE chain = {chain:String} AND pool_id = {pool:String} AND kind = 'v4' \
     GROUP BY pool_id HAVING argMax(is_deleted, ver) = 0 LIMIT 1 FORMAT JSONEachRow";
```

## 2. Who calls each route (frontend)

FE ref for this whole section: `origin/ft-1-hood` @ `29066c2b4`. All paths below are under `src/`. Base URL is `VITE_HOOD_API_BASE_URL` (`lib/env.ts:97-100`); chain segment is `robinhood` (`lib/hood-mint.ts` `HOOD_CHAIN`). One plain `fetch` per call with a 12 s timeout (`lib/hood-api.ts:603-632`).

### 2.1 Route to caller

| Route | Caller (file:line) | Params sent | Trigger and cadence |
|---|---|---|---|
| R3 `/pulse` | `lib/trenches-feed-source.tsx:265` (`fetchHoodPulse` `lib/hood-api.ts:470-477`) | `limit=300` only (`:114`). No `launchpad`. | Mounted when the Trenches page is on `?chain=hood` (`routes/hood-routes.tsx:1-30`). Immediately, then every 4 s (`HOOD_POLL_MS`, `:112,457`), skipped while one is in flight, doubling backoff after a failed poll (`:251`). WS frames fold on top (`:382-471`). |
| R2 `/board` | `pages/hood-trenches-page.tsx:276` (`fetchHoodBoard` `lib/hood-api.ts:633-642`) | `limit=50` | Only the diagnostic page `/trenches/hood/raw` (`routes/hood-routes.tsx:54`; comment `:1-30` says it exists "for diagnostics"). Every 4 s (`:62,402`). |
| R4 `/search` | `lib/token-search.ts:67,80,106` (`fetchHoodSearch` `lib/hood-api.ts:976-984`) | `q`, `limit` | User typing in the search overlay. A `0x` query goes to Hood alone; any other text goes to Solana and Hood in parallel with a 2.5 s Hood budget (`:98`). |
| R5 `/tokens/{t}` | `lib/terminal-source.tsx:350` (`fetchHoodTokenRow`) | none | Terminal "fast" poll every 4 s (`:162,526`); after a 404 retried at most every 20 s (`:171`); also inside `/open`. |
| R11 `/terminal/{t}/trades` | `lib/terminal-source.tsx:351` (`fetchHoodTerminalTrades` `lib/hood-api.ts:1013-1019`) | `limit=100` (`:168`) | Fast poll every 4 s. WS trade frames are merged between polls. |
| R12 `/terminal/{t}/overview` | `lib/terminal-source.tsx:352` | none | Fast poll every 4 s. |
| R8 `/terminal/{t}/holders` | `lib/terminal-source.tsx:391` | none (server default 50) | Panels poll every 15 s (`:163,527`); also reloaded when a `cohort_update` frame arrives, at most every 3 s (`:174,501-510`). |
| R9 `/terminal/{t}/top-traders` | `lib/terminal-source.tsx:392` | none (server default 50) | Panels poll every 15 s. |
| R15 `/terminal/{t}/open` | `lib/terminal-source.tsx:417` (`fetchHoodTerminalOpen` `lib/hood-api.ts:997-1011`) | `trades_limit=100` | Once when a terminal opens (`:523`). The generic prefetch skips Hood tokens (`lib/terminal-open-prefetch.ts:203-209`; its comment says the hood API has no `/open`, which is stale: R15 exists). If it fails, falls back to the fast and panel polls (`:420-423`). |
| R10 `/terminal/{t}/dev-tokens` | `lib/terminal-source.tsx:458` | none (server default 30) | Meta poll every 60 s (`:164,528`). |
| R7 `/terminal/{t}/candles` (meta use) | `lib/terminal-source.tsx:459` (`fetchHoodCandlesMeta` `lib/hood-api.ts:1043-1052`) | `res=60`, one minute window | Meta poll every 60 s, used only to learn `quote_symbol` (`:464-466`). |
| R16 `/terminal/{t}/funding` | `lib/terminal-source.tsx:460` | none | Meta poll every 60 s. |
| R7 `/terminal/{t}/candles` (chart) | `lib/tradingview/pulse-candles.ts:2775-2830`, URL from `terminalCandlesEndpoint` `:528` | `res` from the chart, `from`, `to`, `warm` | Chart first load, history paging when the user scrolls, resolution change. Live updates come from WS `bar` and `terminal_trade` frames, not REST (`lib/tradingview/trenchers-datafeed.ts:10806-10860`). The REST resync cadence for Hood is not determined. |
| R14 `/terminal/{t}/marks` | `lib/tradingview/terminal-marks.ts:539,777` | `from`, `to`, `bucket_secs`, `kinds` trimmed to `dev,sniper,bundler` (`:545-560`) | Chart bubbles layer; FE caches 5 s (`:262`); re-requested when a pushed trade is flagged dev/sniper/bundler (`components/terminal/tradingview-chart.tsx:2386-2392`). |
| R13 `/terminal/{t}/status` | `lib/tradingview/pulse-candles.ts:4660-4673`, called by `lib/tradingview/terminal-candle-coverage.ts:144` | none | Chart coverage logic. Cadence not determined. Also pushed as a `status` WS frame (`lib/terminal-source.tsx:501-504`). |
| R17 `/wallets/{w}/balances` | `hooks/use-hood-native-balance.ts:202-205` and `hooks/use-hood-wallet.ts:231-233` | none | Every 30 s while a Hood wallet is shown (`:190`, `:233`): trenches balance chip (`components/trenches/trenches-sol-balance-chip.tsx:39`), wallet popover (`components/wallet-value-popover-panel.tsx:85-89`), trade panel. |
| R6 `/tokens/{t}/trades` | NONE FOUND. The FE uses R11 instead. (`lib/hood-v2-api.ts:277` is a `/v2` path on a client with no caller.) | | |
| R1 `/healthz` | No FE caller. Kubernetes probes and the deploy smoke test (`k8s/testing/evm/README.md` "Every deploy after that": smoke-tests `/healthz` and `/robinhood/pulse`). | | |
| `?launchpad=` filter on R2/R3 | NONE FOUND. No FE code builds that query. The launchpad pills filter client side (`lib/apply-trenches-stage-filters.ts:231-232`, `lib/hood-protocols.ts`). | | |

Per open terminal tab the code asks for, before any cache: fast poll 3 requests per 4 s (R5 1 statement, R11 2, R12 2) = 5 statements per 4 s; panels per 15 s (R8 3, R9 7 to 9) = 10 to 12 statements; meta per 60 s (R10 4, R7 2 to 4, R16 1) = about 7 to 9; plus one `/open` (about 17 to 19) at load. That is about 75 + 44 + 8 = about 125 statements per minute per tab (INFERRED arithmetic from the statement counts in 1.1 and these cadences; the 2 s windows cache and 5 s holders cache cut some of it when several tabs share a token). The board adds 0 statements per tab beyond the one coalesced read per 2 s.

### 2.2 Hood features that call something other than the EVM API

| Feature | Calls | Caller (file:line) |
|---|---|---|
| Trade availability for a token | `GET /hood/trade/availability?token=` on `st-api` | `lib/hood-trade-api.ts:472-486`, `hooks/use-hood-trade-availability.ts:14,33-36` (every 15 s per shown token) |
| Quote | `POST /hood/trade/quote` | `lib/hood-trade-api.ts:489-520`; `components/hood/hood-trade-panel.tsx:117` (350 ms debounce, refresh every 15 s, `:80-81`), probe at `:404` |
| Swap (buy or sell) | `POST /hood/trade/swap` | `lib/hood-trade-api.ts:523-549`; `components/hood/hood-trade-panel.tsx:347` |
| Order status | `GET /hood/trade/orders/{id}` | `lib/hood-trade-api.ts:552-562`; `hood-trade-panel.tsx:155`, polled every 1.5 s while pending, 5 s on retry, 15 s once landed (`:82-84`) |
| Wallet register / revoke | `POST /hood/wallets/register` | `lib/hood-trade-api.ts:564-585`; `hooks/use-hood-wallet.ts:194,220` |
| Wallet creation and signing consent | Privy embedded Ethereum wallet in the browser | `hooks/use-hood-wallet.ts:94,120`; `components/privy-island.tsx` |
| Live frames | the shared Solana WebSocket (`lib/ws.ts`): `requirePulseChain("robinhood")`, `subscribeRoom`, `onHoodPulse` | `lib/ws.ts:2554-2581`; `lib/terminal-source.tsx:530-533`; `lib/trenches-feed-source.tsx:466-471` |
| Direct chain RPC from the browser | NONE FOUND (the only RPC hits in `src` are Solana: `lib/browser-rails.ts`, `lib/custom-rpc.ts`) | |

The trade panel mounts in the terminal sidebar and mobile strip (`components/terminal/terminal-trading-panel.tsx:752`, `pages/terminal-page.tsx:2198`). Without a "yes" from `/hood/trade/availability` it renders a disabled form (`components/terminal/terminal-read-only-trade.tsx:1-40`, `hooks/use-hood-trade-availability.ts:1-3`: "there is no frontend flag: this answer is the only switch").

## 3. Product feature map for Robinhood Chain

Legend for "Kind": EVM-specific, PORT (a straight port of the Solana feature), ABSENT (not on EVM).

| Feature (user view) | Exists today | Data it shows | API routes | ClickHouse tables | Freshness shown | Kind and notes |
|---|---|---|---|---|---|---|
| Token board: three columns New, Graduating ("about"), Migrated | BUILT | per card: name, symbol, image, age, buys/sells/trades, quote-denominated fees, price/market cap/volume in USD (null when no rate; quote label shown instead), holders (real count when ledger complete, else unique traders), top10 %, dev %, sniper %, insider %, bundler % and count, bonding progress bar (approximate), launchpad pill (`lib/hood-row-adapter.ts:149-266`) | R3 + WS | `trades` (7 d), `tokens`, `token_holders`, `holders`, `image_mirror` | polled 4 s + WS push of launches, trades, cohorts | PORT of the Solana board ("the hood board IS the Solana board with different rows", `lib/hood-row-adapter.ts:1-14`). EVM-specific: many quote assets (ETH, USDG, tokenized equities), 30+ launchpads, cohort figures only for Pons V2. |
| Flat debug board | BUILT, diagnostic | identity, counts, last price | R2 | `trades` (7 d), `tokens`, `image_mirror` | 4 s | `/trenches/hood/raw` only |
| Launchpad filter pills | BUILT, client side | launchpad slug list mirrored from `docs/architecture/hood-venues.md` | none (server `?launchpad=` unused) | n/a | static | EVM-specific |
| Token page header and stat strip | BUILT | price, market cap, FDV, ATH market cap, liquidity (Pons curve reserve), supply, fees, buy/sell tax now, 1m/5m/30m/1h/6h/24h windows (trades, buys, sells, traders, volume, net flow, price change), holders/top10/dev/insider/sniper/bundler, deployer, first funder (`lib/hood-terminal-adapter.ts:740-980`) | R5, R12, R16 + WS `stats`, `terminal_trade`, `cohort_update` | `trades` (8 d), `tokens`, `token_holders`, `holders`, `watermark` | polled 4 s + push | PORT of the Solana view. Liquidity only for Pons curves. |
| Chart | BUILT | OHLC and volume in the QUOTE asset, 14 resolutions `1S..1D` (`lib/tradingview/pulse-candles.ts:393-408`), bubbles for dev/sniper/bundler | R7, R14, R13 + WS `bar`, `terminal_trade` | `candles_1s`, `candles_1m`, `trades`, `wallet_cohorts`, `watermark`, `derived_populated` | REST history, live by push | PORT (same TradingView datafeed). No USD series: "The hood API serves no `unit=usd`" (`pulse-candles.ts:2760`). Series toggle disabled for EVM (`components/terminal/terminal-chart-toolbar.tsx:1182`). |
| Trade tape | BUILT | side, trader, amounts, price, market cap, dev/sniper/bundler/insider flags, tx link | R11 (+ R15) + WS `terminal_trade` | `trades`, `wallet_cohorts`, `tokens` | 4 s poll + push | PORT. Paging cursor exists server side (`before`); FE only asks the newest 100 (INFERRED: no `before` found in FE calls). Per-trader filter route param has no FE caller found. |
| Holders tab | BUILT | rank, balance, %, flags, buys/sells, bought/sold, avg buy, remaining, unrealized PnL, ETH balance | R8 | `holders`, `token_holders`, `wallet_cohorts`, `trades` (whole token history), `tokens` | 15 s poll + cohort push | PORT. Depth = stored top 100 per token. |
| Top traders tab | BUILT | wallet, bought/sold, realized + unrealized + total PnL, remaining, funder label, ETH balance | R9 | `trader_daily` or `trades`, `tokens`, `wallet_cohorts` | 15 s poll | PORT. Funder is EVM-specific (Alchemy asset-transfer RPC, static label list). |
| Dev tokens | BUILT | creator, total launched, each: market cap, ATH market cap, volume, graduated | R10 | `tokens`, `trades`, `holders`, `token_holders`, `image_mirror` | 60 s poll | PORT |
| Pools | NOT A USER FEATURE | none shown | none in evm-api | `pools` read by `st-api` only, to pick a swap route | n/a | EVM-specific, backend-only |
| Search | BUILT | name, symbol, image, launch time, graduated | R4 | `tokens` | on type (2 s cache) | PORT, merged with Solana results |
| Wallet page / wallet tracker | ABSENT | n/a | n/a | n/a | n/a | `st-wallet-tracker` registry row `robinhood` is `enabled: false` ("registry row only", `crates/st-wallet-tracker/src/core/chain.rs:51,105-111`). FE only shows the user's own balances (R17). |
| Portfolio, positions, PnL of the user's own EVM trades | BACKEND TABLES ONLY, no reader | none | none | Postgres `evm_orders`, `evm_trades`, `evm_positions`, `evm_fee_ledger` | n/a | STUB. `PgEvmPositionsRepo::list_for_user` exists (`crates/st-db/src/repo_evm_positions.rs:281`) but no non-test caller (git grep of `crates` finds only `st-db` tests). hood-v2.md section 11 item 9 lists it as W38/W39 work. FE has no positions view for Hood. |
| Trading (buy, sell) | BUILT, gated | quote with min-out, slippage, snipe tax, max trade, order status and fill | `st-api` `/hood/*` (section 4) | reads `tokens`, `pools` | 15 s availability, 15 s quote refresh, 1.5 s order poll | EVM-specific (curve, v4 pool and Flap routes). Needs user flag `hood_trading` AND every owner setting present, else unavailable (`hood/mod.rs:120-190,500`, `hood/adapters.rs:32,166`). |
| Bots, sniper, copy trade | ABSENT | n/a | n/a | n/a | n/a | No `evm`/`robinhood`/`hood` reference in `crates/st-botd`, `st-sniper`, `st-copytrade`, `st-engine` at `d45e154138` (git grep returned none) |
| Alerts | ABSENT | n/a | n/a | n/a | n/a | Nothing found for EVM in `st-api`, `st-evm-*`, `st-indexerd-evm` |
| KOL / callouts | ABSENT | n/a | n/a | n/a | n/a | `hooks/use-token-callouts.ts:122-125`: "Callouts live on the Solana API. A Robinhood Chain token has none" |
| Watchlist | ABSENT | n/a | n/a | n/a | n/a | star is disabled for `0x` tokens (`components/watchlist-star-button.tsx:25-31`) |
| AI tools (st-ai, st-mcp, chat) | ABSENT | n/a | n/a | n/a | n/a | no EVM reference in `crates/st-mcp`, `crates/st-ai/src`, `st-chat` |
| Token image CDN | BUILT | mirrored image | none (images served from CDN by address) | `image_mirror` | on launch | PORT of the Solana CDN |
| Callouts, snapshot, Solana-only terminal extras | OFF for EVM | n/a | n/a | n/a | n/a | `hooks/use-terminal-snapshot.ts:54` disables the snapshot for `0x`; Solscan links suppressed (`components/terminal/terminal-trader-hover-trigger.tsx:162`) |

## 4. Trading and user state on EVM (outside ClickHouse)

### 4.1 How a user trades on Robinhood Chain (built, behind an allowlist)

| Piece | What the code does | Evidence |
|---|---|---|
| Routes (all in `st-api`, all authenticated) | `GET /hood/trade/availability`, `POST /hood/trade/quote`, `POST /hood/trade/swap`, `GET /hood/trade/orders/{id}`, `POST /hood/wallets/register`. Own concurrency limit of 10. | `crates/st-api/src/hood/mod.rs:493-503`, `crates/st-api/src/router.rs:24-25,226-234,769` |
| Wallet model | The user's own Privy embedded Ethereum wallet. `register` asks Privy which wallets the user has and never trusts the body address. Server signs through Privy `eth_signTransaction` with an owner-only authorization key. No imported-key path. | `hood/wallets.rs:1-8`; `hood/mod.rs:457-461`; `crates/st-evm-signing/src/privy.rs` |
| Guards, in order | allowlist flag `hood_trading`, kill switch, config and wallet, venue route, curve state and snipe tax, caps (buys only), native balance, decimals, sell gate | `hood/trade.rs:1-8` |
| Owner settings (no defaults; any missing one keeps trading off) | `chain_id, max_trade_wei, user_daily_cap_wei, global_daily_cap_wei, max_slippage_bps, snipe_tax_max_bps, trenchers_fee_bps, max_fee_per_gas_cap_wei, treasury`, plus `rpc_url`, `tokens_clickhouse_url`, `privy_auth_key_path` | `crates/st-config/src/lib.rs:17-36`; `hood/mod.rs:110-190,440-450` |
| Venue routes (decided from indexed state only) | `pons-v2` before graduation: curve. `pons-v2` after: its v4 pool. `pools-instant`, `doppler`, `long-xyz`: v4 pool. `flap` with native ETH quote: Flap Portal, or the V2 pair after graduation. Any other slug or an ERC-20 quote on Flap: refused. | `hood/route.rs:1-25` |
| Quote | on-chain `eth_call` of the curve or router, then `min_out = quoted * (10000 - slippage)/10000` | `docs/architecture/hood-v2.md:733-736` (design); `hood/trade.rs` quote handler |
| Fee | `trenchers_fee_bps` taken post-fill through `evm_fee_ledger` | `migrations/20261122210001_evm_trading.sql` (`evm_fee_ledger`); `crates/st-db/src/repo_evm_fees.rs` |
| Background | a follower every 2 s reads receipts; finality moves every 5th tick (about 10 s) | `hood/mod.rs:49-52`; `crates/st-api/src/main.rs:2920-2921` |

### 4.2 Where the user's own trades, positions and PnL live

Postgres, not ClickHouse (`migrations/20261122210001_evm_trading.sql`, `migrations/20261122210004_evm_orders_route.sql`):

| Table | Holds | Reader found |
|---|---|---|
| `evm_wallets`, `evm_nonces` | user to Privy wallet, nonce line | `hood/` (register, signing) |
| `evm_orders` | every order with status `planned..dropped`, tx hash, raw tx, gas, finality | `GET /hood/trade/orders/{id}`; the follower |
| `evm_trades` | measured fills parsed from receipt logs only (gross = net + fee + tax), per user, token, block, finality | `evm_positions` refold; no API route |
| `evm_positions` | per (user, chain, token): bought, sold, spent, received, gas, `onchain_balance_raw`; RECOMPUTED from `evm_trades`, never incremented | no non-test reader |
| `evm_fee_ledger`, `evm_approvals` | owed fees; approvals queue | the follower |

(`repo_evm_trades.rs:1-12`, `repo_evm_positions.rs:1-10,259-300`.)

### 4.3 Does the money path read the market-data ClickHouse?

Yes, narrowly, and over a separate HTTP client from `st-api`, not through `evm-api`:

| Read | Statement | Why | Evidence |
|---|---|---|---|
| curve of a token | `SELECT argMax(curve, ver) FROM pulse_evm.tokens WHERE chain AND token GROUP BY ... HAVING argMax(is_deleted, ver) = 0` | the engine checks the answer against the order store before trusting it | `hood/adapters.rs:36-38,381-388`; `hood/store.rs:839` |
| listing facts | `argMax(launchpad), argMax(curve), argMax(graduated_block, ver) > 0, argMax(quote_token)` from `tokens` | route choice (table in 4.1) | `hood/adapters.rs:40-46`; `hood/store.rs:858`; `hood/trade.rs:401` |
| v4 pools of a token | `pools WHERE chain AND token AND kind='v4' ... LIMIT 9` (`pools` is sorted by `(chain, pool_id)` so this scans the chain's pools; more than 8 pools is a refusal) | v4 route | `hood/adapters.rs:52-59,389-395` |
| one v4 pool by id | `pools WHERE chain AND pool_id AND kind='v4'` | engine cross-check | `hood/adapters.rs:61-67`; `hood/store.rs:880` |

3 s timeout per read, fail closed (`hood/adapters.rs:31,297-326`). The money path does NOT read `trades`, candles, holders, USD rates or any price from ClickHouse: price and min-out come from the chain by `eth_call`, token decimals from the chain (`hood/trade.rs:550`), balance from the chain, fills from the receipt. `native balance` shown in the FE trade panel comes from `evm-api` R17, which is also RPC.

So the money path needs from the market-data store only: token identity (`token -> launchpad, curve, graduated, quote_token`) and v4 pool keys (`pool_id, currency0/1, fee, tick_spacing, hooks, venue, token`). It needs them as point reads by token or pool id.

## 5. Inherited-from-Solana check

| Item | On EVM backend | Shown by the Robinhood FE? |
|---|---|---|
| Snipers % | `sniper_pct` on pulse, holders, trades (`is_sniper`), WS cohort; only for `pons-v2` with known deployer (`read.rs:601-615`) | YES: board card (`lib/hood-row-adapter.ts:242`), header (`lib/hood-terminal-adapter.ts:746`), tape flag, holders flag, chart marks. Not shown for any other launchpad (null). |
| Snipers count (`snipers`), insiders count (`insiders`) | on pulse and `cohort_update` | NOT mapped by the board adapter (`lib/hood-row-adapter.ts:221-250` maps only the percentages and `bundler_count`). Header uses percentages only (`hood-terminal-adapter.ts:742-747`). No display of the counts found. |
| Bundlers % and count | yes, same rule | YES (`hood-row-adapter.ts:247-250`, `hood-terminal-adapter.ts:747-748`) |
| Insiders % | yes | YES (`hood-row-adapter.ts:243`) |
| Dev % and `dev_ever_held` | yes | YES (`hood-row-adapter.ts:234-240`) |
| Top-10 % | yes, any launchpad | YES (`hood-row-adapter.ts:241`) |
| "Dex paid" | no field in any EVM response (git grep of `crates/st-indexerd-evm` and FE hood files finds none) | no |
| "Mayhem" | none | no |
| Bonding-curve progress | `progress_approx`, `graduation_threshold`, stage `about` at >= 50 % | progress bar YES, flagged approximate (`hood-row-adapter.ts:254-255`); `graduation_threshold` not shown (only in types) |
| 1-second candles | `1S`, `5S`, `15S`, `30S` served from `candles_1s` | offered in the chart list (`pulse-candles.ts:393-398`), same list as Solana. Whether used is unknown. |
| Cashback | none | no |
| Pro traders | none | no |
| KOL counts | none; callouts disabled for EVM (`hooks/use-token-callouts.ts:125`) | no |
| Global fees paid | `fees_quote`, `fee_known_trades` (sum of decoded per-trade fees, quote units) | `fees_quote` shown in quote unit (`hood-row-adapter.ts:203`); `fee_known_trades` only in types |
| "Also on" | none | no |
| `sol_amount`, `sol_usd` in marks | field names kept from Solana, hold QUOTE amounts (`http_server.rs:2538`) | consumed by the shared marks code |
| `high_price_quote` / ATH | yes | `ath_usd` on header (`hood-terminal-adapter.ts:~810-826` via `high_market_cap_usd`); `high_price_quote` on the pulse row unused in FE (`hood-api.ts` type only) |
| `links` (twitter, telegram, website) | classified from socials | board card and header (`components/trenches/token-list-row.tsx`, `terminal-token-header.tsx`) |
| `cohort_reason`, `deployer_known`, `quote_usd_reason` | present | `cohort_reason` handled in adapters; `deployer_known` and `quote_usd_reason`: no FE reader found |
| `launchpad` on pulse rows | yes (`launchpad`, `read.rs:2798-2809` select list) | The FE reads `row.venue` (`lib/hood-row-adapter.ts:256`, `lib/hood-api.ts:101-104`), a field `/pulse` at `d45e154138` does not emit (it emits `launchpad`; `venue` is on R2/R5 rows). INFERRED mismatch: polled rows get the neutral pill unless a WS frame supplied the venue. Not verified against a running API. |

## 6. Usage evidence in the repo

No production metrics. The testing cluster is stopped. Everything below is code and comment evidence only.

| Evidence | Where |
|---|---|
| Hood trading has no default settings; any missing owner setting leaves trading off and availability says so | `hood/mod.rs:1-12,110-190`; `crates/st-config/src/lib.rs:81-84` |
| Hood trading is allowlist-only: user flag `hood_trading`, default false when absent | `hood/adapters.rs:32,166` |
| `spawn_background` is "a no-op with a warn line until every owner setting is present" | `crates/st-api/src/main.rs:2920` |
| Wallet tracker EVM rows disabled | `crates/st-wallet-tracker/src/core/chain.rs:51,105-111` |
| The `hood-v2` FE client (`hood-sync`, `hood-v2-api`, `hood-v2-live`, `hood-datafeed`, `hood-store`) is dead code: "nothing in `src` calls this module, and no server serves `/v2/robinhood/ws`" | `fe@ft-1-hood:src/lib/hood-v2-live.ts:1-7`, `src/lib/hood-sync.ts:1-7`, `src/lib/hood-env.ts:20-24`; importers listed by grep: only each other and tests |
| The routes `hood-routes.ts` paths `/hood`, `/hood/token/:addr` are "NOT registered in the route table" | `fe@ft-1-hood:src/lib/hood-routes.ts:3-7` (no importer found) |
| `hood-format.ts` has no non-test importer | grep of `from ".../hood-format"` in `src` |
| `hot/`, `fold/`, `heal/`, `enrich/`, `audit/` modules of `st-indexerd-evm` are 12-line stubs that "return at once" | `crates/st-indexerd-evm/src/{hot,fold,heal,enrich,audit}/mod.rs:1-12`; doc `st-indexerd-evm.md:552-558` |
| v2 DDL tables with no reader in `evm-api` or `st-api`: `token_stats`, `token_meta`, `candles` (v2), `native_usd_1m`, `wallet_funding`, `transfers`, `protocol_events`, `block_ledger`, `reorg_log`, `audit_findings` | `migrations/clickhouse/0190...sql`, `0191...sql`; absence of any SELECT in `read.rs`, `http_server.rs`, `hood/adapters.rs` |
| `candles` query param `warm` is accepted and ignored | `http_server.rs:1949-1951` (`#[allow(dead_code)] warm`) |
| `/overview`, `/open`, `/funding`, `/wallets/{w}/balances`, `/search`, `/marks` were each added for the FE with a "st#NNNN" review reference | comments in `http_server.rs:3585-3598`, FE `lib/hood-api.ts:951-975` |
| Doc claims vs code: `docs/architecture/hood-v2.md` section 10 routes and section 9 Redis streams and `/v2/robinhood/ws` do not exist in code | compare `hood-v2.md:681-726` with `http_server.rs:3576-3601` and `publisher.rs:502-506` |
| Holder and cohort figures cover only tracked tokens: "4,191 of 96,692 tokens had a complete ledger" before the wanted-set fix; ledger tracks the newest 500 launches plus tokens the API was asked about within 30 min | `crates/st-indexerd-evm/src/wanted.rs:1-40`; `k8s/testing/evm/evm-lane.yaml:307` |
| Row growth: about 540 launches an hour; `trades` about 900k rows a day (Sept 2026, ft-1) | `wanted.rs:5-8`; `docs/architecture/st-indexerd-evm.md:5049-5050` |
| Deploy shape: one `evm-api` replica, one `evm-indexer`, own ClickHouse on its own node, only in the testing cluster manifests (`k8s/testing/evm/`); no `frankfurt` (production) manifest for the EVM lane at `d45e154138` | `k8s/testing/evm/evm-lane.yaml:121-128,238-244,348-354`; `git ls-tree` of `k8s/frankfurt` shows none (grep for `evm-api` in `k8s/frankfurt` returns nothing) |

## 7. Inventory table

"Statements" = ClickHouse statements per request. FE refs are `fe@ft-1-hood:src/...`.

| Route / query / job | Purpose | Product feature | Frontend caller | ClickHouse tables | Statements per request | Status evidence |
|---|---|---|---|---|---|---|
| R1 `GET /healthz` | liveness | ops | none (k8s, deploy smoke test) | none | 0 | used by probes |
| R2 `GET /{chain}/board` | flat list, 7 d | debug board | `pages/hood-trenches-page.tsx:276` | trades(7d,FINAL), tokens, image_mirror | 1 per 2 s total | used by a diagnostic page only |
| R3 `GET /{chain}/pulse` | three-stage card board | token board | `lib/trenches-feed-source.tsx:265` | trades(7d,FINAL), tokens, token_holders, holders(FINAL x2), image_mirror | 1 per 2 s total (6 table scans) | used; the heavy one (7.7M rows read per call on 2026-09-12) |
| `?launchpad=` on R2/R3 | server filter by launchpad | none | none found | same as R2/R3 | 1 per 2 s per distinct filter, max 2 concurrent | no caller |
| R4 `GET /{chain}/search` | prefix or address search | search | `lib/token-search.ts:67,80,106` | tokens | 1 | used |
| R5 `GET /{chain}/tokens/{t}` | one board row | token header, tape bootstrap | `lib/terminal-source.tsx:350` | trades(FINAL), tokens, image_mirror | 1 | used |
| R6 `GET /{chain}/tokens/{t}/trades` | raw trades | none | none found | trades | 1 | no caller |
| R7 `GET /{chain}/terminal/{t}/candles` | OHLCV | chart; also quote symbol probe | `lib/tradingview/pulse-candles.ts:2775-2830`; `lib/terminal-source.tsx:459` | derived_populated, candles_1s or candles_1m, or trades; tokens | 2 to 4 | used |
| R8 `.../holders` | holder table | holders tab | `lib/terminal-source.tsx:391` | token_holders, holders, wallet_cohorts, trades, tokens | 3 (+1) | used |
| R9 `.../top-traders` | PnL ranking | top traders tab | `lib/terminal-source.tsx:392` | tokens, derived_populated, trader_daily or trades, wallet_cohorts, holders, token_holders, image_mirror | 7 to 9 | used |
| R10 `.../dev-tokens` | creator history | dev tokens panel | `lib/terminal-source.tsx:458` | tokens (x3 scans of the whole chain), pulse set | 4 | used |
| R11 `.../trades` | tape | trade tape | `lib/terminal-source.tsx:351` | tokens, trades, wallet_cohorts | 2 | used |
| R12 `.../overview` | header | header, stat strip | `lib/terminal-source.tsx:352` | pulse set (1 token), trades(8d) | 2 parallel + RPC | used |
| R13 `.../status` | coverage verdict | chart backfill state | `lib/tradingview/pulse-candles.ts:4660-4673` | tokens, watermark | 2 | used |
| R14 `.../marks` | bubbles | chart marks | `lib/tradingview/terminal-marks.ts:539,777` | tokens, trades, wallet_cohorts | 2 | used |
| R15 `.../open` | first-paint bundle | terminal open | `lib/terminal-source.tsx:417` | union of R5,R8,R9,R11,R12,R13 | about 17 to 19 | used |
| R16 `.../funding` | who funded the deployer | header, dev wallet card | `lib/terminal-source.tsx:460` | tokens (1) + RPC | 1 | used |
| R17 `GET /{chain}/wallets/{w}/balances` | ETH and dollar balance | balance chips, trade panel | `hooks/use-hood-native-balance.ts:202`, `hooks/use-hood-wallet.ts:231` | quote_assets (once) + RPC | 0 | used |
| Push: `terminal_trade` frames | live tape, price | tape, header, chart | `lib/terminal-source.tsx:493-533`, `lib/trenches-feed-source.tsx:382-471`, `lib/tradingview/trenchers-datafeed.ts:10806` | none (indexer RAM) | 0 | used |
| Push: `new`, `metadata_update` | new launches on board | board | `lib/trenches-feed-source.tsx:382` | none | 0 | used |
| Push: `cohort_update` | cohort strip | board, header, holders reload | `lib/terminal-source.tsx:505-510` | none | 0 | used |
| Push: `stats` | 5 min strip | header | `lib/terminal-source-hood.ts:231` | none | 0 | used on token page; ignored on the board (`lib/trenches-feed-source.tsx:421`) |
| Push: `bar` | 1 m candle | chart | `lib/tradingview/trenchers-datafeed.ts:10806-10850` | none | 0 | used on chart; ignored by the token slices (`lib/terminal-source-hood.ts:230`) and board |
| Push: `status` | coverage | chart | `lib/terminal-source.tsx:501-504` | none | 0 | used |
| Push: `resync` | refetch | all | `lib/terminal-source.tsx:494-499` | none | 0 | used |
| Job: ingest walk and watermark | write `trades`, `tokens`, `watermark` | all | n/a | trades, tokens, watermark | n/a | built (`crates/st-indexerd-evm/src/indexer.rs`, `writer.rs`) |
| Job: holder ledger and cohorts | write `holders`, `token_holders`, `wallet_cohorts` | holders, cohort pills | n/a | holders, token_holders, wallet_cohorts | n/a | built (`holder_ledger.rs`); scope = newest 500 launches + wanted set |
| Job: candle and trader rollups | MV `candles_1s`, `candles_1m`, `trader_daily` | chart, top traders | n/a | candles_1s/1m, trader_daily, derived_populated | n/a | built (migrations 0058-0064) |
| Job: image mirror | token image to CDN | board, header | n/a | image_mirror | n/a | built (`image_mirror.rs`) |
| Job: quote USD rates | measured from on-chain swaps | every USD figure | n/a | quote_assets (symbols) | n/a | built (`quote_usd.rs`, `onchain_quotes.rs`, `verified_quotes.rs`) |
| Job: pool lane | write v4 pools and secondary trades | route choice (st-api), v4 tokens | n/a | pools, trades, trades_secondary, lane_cursors | n/a | built (`pool_lane.rs`); `pools` read only by st-api |
| Job: vitals and board cards | derive stats, bars, cards for push | push frames | n/a | none | n/a | built (`vitals.rs`, `board_cards.rs`) |
| Job: v2 stubs hot/fold/heal/enrich/audit | none | none | n/a | none | n/a | stub (12 lines each) |
| st-api `GET /hood/trade/availability` | can this user trade this token | trade panel | `lib/hood-trade-api.ts:472`, `hooks/use-hood-trade-availability.ts:33` | tokens, pools (point reads) | 1 to 2 | used, gated |
| st-api `POST /hood/trade/quote` | quote | trade panel | `components/hood/hood-trade-panel.tsx:117,404` | tokens, pools | 1 to 2 | used, gated |
| st-api `POST /hood/trade/swap` | execute | trade panel | `components/hood/hood-trade-panel.tsx:347` | tokens, pools | 1 to 2 | used, gated |
| st-api `GET /hood/trade/orders/{id}` | order status | trade panel | `components/hood/hood-trade-panel.tsx:155` | none (Postgres) | 0 | used, gated |
| st-api `POST /hood/wallets/register` | link Privy wallet | wallet setup | `hooks/use-hood-wallet.ts:194,220` | none | 0 | used, gated |
| st-api follower | receipts, finality, approvals | trade lifecycle | n/a | none (Postgres + RPC) | 0 | built |
| `evm_positions` read | per-user positions | portfolio | none | none (Postgres) | n/a | no reader outside tests |
| FE v2 client (`hood-v2-api`, `hood-sync`, `hood-v2-live`, `hood-datafeed`, `hood-store`) | `/v2/robinhood` API | none | none | n/a | n/a | dead code, marked UNUSED |

## 8. Could not determine

- Real request rates, which routes or resolutions users actually hit, p50/p99 latency, error rates. No metrics; the testing cluster is stopped.
- Whether the Robinhood FE branch `ft-1-hood` is what production serves. The FE working tree has no Hood files and `origin/dev` and `origin/main` have none. Whether a production deploy of `evm-api` exists: no `k8s/frankfurt` manifest at `d45e154138`; only `k8s/testing/evm/`.
- Whether `fe@ft-1-hood` (2026-11-17) matches the API at `d45e154138` field for field. One mismatch is flagged in section 5 (`venue` vs `launchpad` on `/pulse`).
- The REST resync cadence of the chart for Hood tokens and the cadence of `/status` polling (callers found, interval not read).
- How many tokens have a complete holder ledger today. The only number is "4,191 of 96,692" from 2026-09-13 (`wanted.rs:6-12`).
- Whether any fee, cap or allowlist is set in the real owner configuration for Hood trading; only the code's refusal behaviour is known.
- Row counts and sizes of `pulse_evm` tables now. Only the September 2026 numbers quoted above exist in the repo.
- Whether the FE uses `before` paging or the per-trader filter on the tape (no FE call found; absence of a grep hit only).
