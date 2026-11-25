# Robinhood Chain: schema migration matrix

Every component and every query that assumes the old schema (`pulse_evm`), mapped to what it must become on the new schema (`robinhood`).

| | |
|---|---|
| Date | 2026-11-24 |
| Scope | Mapping only. Nothing was changed |
| Old code | `origin/robinhood` at `d45e154138` |
| New schema | `migrations/clickhouse-robinhood/0001_init.sql` on `feat/hood-fold` (identical to `evidence/phase4/ddl/robinhood_v1.sql` except one comment line) |
| New statements | The 32 statements in `evidence/phase4/queries/queries.py` (ids such as B1, T2, TP1) |
| Full detail | `evidence/phase6/old-schema-dependency-and-query-audit.md`: every statement with file and line, real SQL, and field-by-field response mapping |

**Labels.** MEASURED figures are from `05-ft1-test-results.md` sections 15 and 16: full chain, warm reads, ClickHouse 25.3.8, no concurrent writes. "After merge" means after closed months were merged to one part. CODE: read at a cited line by a helper agent. VERIFIED: I re-read it. INFERRED: follows from code, not run. "Not measured" means exactly that.

Path shorthand: `rs/` = `crates/st-indexerd-evm/src/`, `F/` = `rs/foldv3/`, `hood/` = `crates/st-api/src/hood/`, `fe:` = `trenchers_fe` `origin/ft-1-hood`, under `src/`.

---

## 1. The answer in short

- **32 old read statements and 11 old insert targets** touch `pulse_evm`: 18 in the read API, 19 bookkeeping reads in the old indexer, 4 in the trading path. All must change. None can be pointed at the new database by renaming.
- **Changing the DDL is not enough.** The row structs, the bound parameters, the response builders, the live frames, the deploy scripts and one Solana crate's tests all encode the old schema.
- **Three blockers come before any reader can move:** `token_meta` and `quote_assets` have no writer (so no number can be scaled and no name shown), and pool naming differs (so trade routing may refuse tokens).
- **Nine statement gaps** must be closed in the query file or the schema before the API port (section 5).
- **Ten of the old indexer's 19 bookkeeping reads simply disappear.** They exist to rebuild in-memory state that the new design stores.

---

## 2. Component matrix

For each component: how it works now, what old-schema assumptions it holds, what must change, which new tables it uses, the kind of change, and what it depends on.

| # | Component | Works today | Old-schema assumptions | Required change | New tables or columns | Kind | Depends on |
|---:|---|---|---|---|---|---|---|
| 1 | Indexer loop | `evm-indexer`: filtered `eth_getLogs` walk 8 blocks behind the head, plus a WebSocket fast path that writes at the head; a separate pool lane with its own cursor | Cursor is a read-modify-write of `watermark`; four version schemes; insert-once is a memory set seeded from `trades` | Replace with `evm-fold` (exists). Fix its defects D1 to D13 (audit section 5) | `checkpoints`, `ingest_log`, `reorg_log` | Code (new binary exists; fixes needed) | Nothing |
| 2 | Decoders | Pons V2, Flap, Uniswap v4 in `rs/venues/` | Schema-neutral event structs. Reused as they are | Keep. Add: launch decoders for the other launchpads, liquidity-change decoding, hook fees, post-swap price for v4. Add version constants | n/a | Code | 1 |
| 3 | Data models and Rust structs | `TradeRowWire`, `TokenInsertRow`, `PoolInsertRow`, `HolderRowWire`, `TokenHolderRowWire`, `WalletCohortRowWire`, and 5 more in `rs/writer.rs`; read structs in `rs/read.rs` | `String` hex for addresses and hashes, `u128` amounts, `chain`, `ver`, `is_deleted`, `writer_epoch`, decimals on every trade | Writer structs: replaced by `F/rows.rs` (exists). Read structs: all rewritten. The `clickhouse` 0.13 crate cannot decode 256-bit integers, so readers use `F/ch.rs` or `toString()` and `hex()` in SQL | All | Code | 1 |
| 4 | ClickHouse inserts | 11 targets, one synchronous INSERT per commit or per event | No deduplication token; duplicates prevented in memory | One INSERT per table per 20-block window with an insert token (exists). Add the missing de-duplication window on 5 tables | 13 written tables | Code and DDL | 1 |
| 5 | Materialized views | `candles_1s_mv`, `candles_1m_mv`, `trader_daily_mv`, created by a manual pass with the indexer stopped | Views count every insert again; 30-day and 90-day TTLs; a marker table says whether they exist | 6 views created with the schema (exist). Delete the manual pass and the marker | `candles_1m`, `candles_1h`, `token_trader_stats`, `token_board`, `tokens_by_creator`, `pools_by_token` | DDL done; script change | 4 |
| 6 | Aggregation logic | Counters, windows and holder totals computed by scanning `trades` at read time | 7-day and 8-day windows; one decimal scale per token | State written by the indexer; windows from 1-minute bars | `token_state`, `candles_1m` | Code (API) | 13, 17 |
| 7 | Token state updates | Only in the indexer's memory; `tokens` rows rewritten when a digest changes, gated by a read-back of stored media | One row mixes chain facts, RPC facts and progress | State row per touched token per window, carrying its position (exists) | `token_state` | Done in `evm-fold` | 1 |
| 8 | Pool state updates | One `pools` row per v4 pool; named from the creating transaction's logs | v4 only; `kind` as text | v2, v3 and v4 pools (exists). **Pool naming must be ported** (`classify_v4_launch`) | `pools`, `pools_by_token` | Code | 2 |
| 9 | Trade processing | Curve trades in the main loop, pool swaps in the pool lane, second-quote swaps in `trades_secondary` | Trader is the payer; Pons sells net; no dollar value | One decode path, gross amounts with fee and tax, dollar rate fixed at write (exists). Router list for every venue, not Flap only | `trades` | Code (small) | 2 |
| 10 | Board data | One statement over 7 days of all trades, all tokens, all holder rows | 7-day counters; holders for tracked tokens only | Read `token_board`; names and decimals from `token_meta` | `token_board`, `token_meta`, `quote_prices_1m` | Code (API) and 2 statement gaps | 13, 14, 17 |
| 11 | Token header | The board statement narrowed to one token over its whole history, plus an 8-day window scan, plus an RPC read for liquidity | Liquidity is a live RPC read, Pons only | One state read, one bars read | `token_state`, `candles_1m`, `tokens`, `token_meta` | Code (API) and 2 statement gaps | 13, 17 |
| 12 | Candles | Stored 1-second and 1-minute bars with a 28-day floor, then a fallback to raw trades | Quote units only; a `source` field names the rung | 1 minute to 30 minutes from `candles_1m`; 1 hour to 1 day from `candles_1h`; below 1 minute from `trades`; optional dollars | `candles_1m`, `candles_1h`, `trades` | Code (API, frontend for dollars) | 13 |
| 13 | Token metadata | `resolve_metadata` and `resolve_media` in the old indexer, written into `tokens` | Lives on the token row | **A new enrichment worker**. Most-recently-active tokens first: 2.21 million tokens at 4 to 7 calls each | `token_meta` | Code (new worker) | A paid RPC |
| 14 | Quote assets | Written by the old indexer from `eth_call` | | A seed (58 rows) from the compiled verified list, in the migration or a job. Remove the hard-coded decimals in `F/quotes.rs` or keep them as the single source and generate the seed from them | `quote_assets` | Data (seed) and small code | Nothing |
| 15 | Trader attribution | Three meanings | | Rule exists in `evm-fold`. Extend the router list to Pons and pools; version it | `trades.trader`, `trades.tx_from` | Code (small) | 2 |
| 16 | Holder data | Memory ledger for about 1,000 tokens; top-100 snapshots; catch-up replay; the "wanted" loop through Redis | | Durable balances for every token (exists). Delete the wanted loop, catch-up and snapshots. The holders statement must exclude the curve, pool manager, hooks and pool contracts | `balances`, `token_state` | Code (API) and 1 statement fix | 17 |
| 17 | Search | Aggregate every token, then prefix filter | | Scan of two narrow columns of `token_meta`; add launch fields and launch-order tie-break | `token_meta`, `tokens`, `token_state` | Statement fix and code | 13 |
| 18 | API response models | 14 response structs in `rs/http_server.rs` | Hex strings, `u128`, scaled figures computed in SQL, dollar at read time | Rewrite the builders: raw to display with decimals in the API; dollar from stored rates. Keep the JSON field names, including `mint`, `sol_amount`, `sol_usd` (shared chart contract) | All | Code | 10 to 17 |
| 19 | Cohorts | In-memory detectors, Pons with a known deployer only | Flags per wallet per token in `wallet_cohorts` | Port the three detectors into the indexer; write membership rows with detector name and version; set the `_known` flags | `cohort_members`, 9 columns of `token_state` | Code (new) | 1, 2 |
| 20 | Image mirror | Worker inside the old indexer, reading URIs from its memory registry; marker rows in `image_mirror` | | Move into the enrichment worker: read `token_meta` rows with an image and no key, upload, write the key. Keep the CDN key format `<token>.webp` | `token_meta.image_key` | Code | 13 |
| 21 | Live frames | `rs/publisher.rs`: 8 frame kinds on Redis channel `robinhood:pulse:events`, relayed by `st-ws-server` | Frames embed the old trader, old amounts, read-time dollar rate, registry decimals | **A publisher in `evm-fold`** that emits the same 8 shapes with a monotonic `seq` and a restart-visible `epoch`. Or accept poll-only and verify the chart's live edge | none (memory to Redis) | Code (new) | 13, 14 |
| 22 | Background workers and scheduled jobs | Quote-rate refresher in both binaries every 30 s (with an outside feed for ETH); quote-asset reload every 60 s; the manual view pass; `evm-probe` | | Rates come from `quote_prices_1m`, read once a minute. Delete the refreshers, the view pass and the probe's writes. New jobs: the export job, the enrichment worker, a low-rate recount sampler | `quote_prices_1m` | Code | 1 |
| 23 | Historical backfill and replay tools | A backward walk over RPC, off in the manifest | | Exist for the new schema: archive loader, sequential replay, parallel backfill, state builder, compare script. Missing: range and venue re-decode into a live database, a single-writer guard, v2 archive reading | All | Code | Archive design |
| 24 | Trading path (`st-api` `/hood/*`) | 4 point reads with `pulse_evm.` in the SQL text | Hex parameters; empty string means none; `graduated_block > 0` | Rewrite the 4 constants; zero address means none; read `graduated` from state. **Routing changes** (section 4) | `tokens`, `token_state`, `pools`, `pools_by_token` | Code | 8 |
| 25 | Deploy wiring | `migrate.sh` applies 22 old migrations, then the new directory; the deploy workflow smoke-tests `/robinhood/pulse` | `pulse_evm` is a literal in 5 binaries | Make the database name a setting; give `evm-fold` its own image target; remove the old migration loop when retiring | n/a | Config and code | Last |
| 26 | Solana crate coupling | `crates/st-indexer` pins every `pulse_evm` migration by name and hash; a CI workflow checks them | | Edit the list, the pins and the workflow in the same change that retires the files | n/a | Code (tests, CI) | Last |

---

## 3. Query migration matrix: the read API

Cadences are what the frontend asks for before any cache. The board is also coalesced to one run per 2 seconds for everyone.

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| Board `/pulse` | One statement, 6 table scans: `trades FINAL` over 7 days, all `tokens`, all `token_holders`, all `holders FINAL`, `image_mirror` (`rs/read.rs:2352-2831`). Asked every 4 s per browser | Cost grows with all trades of 7 days and every holder row. Counters are 7-day. Holders and cohorts for tracked tokens only | **B1** (`token_board FINAL`, 100 per stage) + **B2** (names, decimals, image) on cache miss + **QR1** (rates). Gaps: launch time, lifetime traders (section 5) | MEASURED: 38,453 rows, 16.6 MiB, 34 to 38 ms, 213 rows returned. Old: 7.7 million rows per call (the authors' figure) | Row diff on tokens in both databases with the intended differences excluded; board membership per stage (expected to differ: 24 h for new tokens) |
| Flat board `/board` | Same 7-day scan, fewer columns. Only a diagnostic page calls it | Same | Drop, or serve from B1 + B2 | Not measured | None if dropped |
| `?launchpad=` filter | Server-side filter | No frontend caller | Drop, or one extra predicate in B1 | Trivial | None |
| Search by prefix | `argMax` over every `tokens` row, then prefix match (`rs/read.rs:1050-1071`) | Scans all tokens. On the new side `token_meta` has no writer, so it would return nothing | **S1**, fixed to order by launch position, plus one batched read of `tokens` and `token_state` for launch fields and graduation | **Not measured on the loaded database.** Compute only: 33 to 35 ms at 1 million tokens, 158 to 199 ms at 5 million. The registry holds 2.21 million | 50 real prefixes on both; compare top-20 membership and order |
| Search by address | Point read on `tokens` | S2 reads `token_meta`; a token with no metadata row would be "not found" | **S2** with a fallback to **T1** | Not measured | 100 random addresses including pool-only tokens and stocks |
| Token row `/tokens/{t}` | `trades FINAL` over the token's whole history, every 4 s per tab | History scan per call | **T2** + **T1** (cached for life) + **B2** (cached) | MEASURED T2: 256 to 511 rows, 10 to 11 ms, from 7 trades to 7.03 million | Field diff on 200 sampled tokens |
| Header `/overview` | The board statement for one token, plus the window scan, plus an RPC read of the curve reserve | History scan; liquidity by RPC and one-sided | **T2** + **H2** + **T1** + **B2** + **QR1**. Displayed liquidity needs the curve's virtual reserve from `token_meta` (no writer). Fee percent needs a new statement | T2 10 to 11 ms; H2 7 to 32 ms | Compare all-time high and windows on tokens with trades in both |
| Header windows (1 m to 24 h) | One pass over 8 days of the token's trades | 8-day scan per call | **H2** from `candles_1m`, extended to return quote-unit volumes for all six windows | MEASURED: 1,024 to 7,168 rows, 7 to 32 ms | Six windows for 50 active tokens at one instant; tolerance: minute rounding and the approximate distinct count |
| Tape, newest 100 | `trades FINAL` for the token, joined to `wallet_cohorts` | Whole-token dedup on each call | **TP1** + **CM1** (flags matched in the API) + **T1** (creator) | MEASURED: median token 512 rows, 5 ms after merge; busiest 13,839 rows, 12 ms after merge (37,888 rows, 22 ms before) | Per-row diff keyed by block and log index: side and hash equal; trader and amounts differ as intended |
| Tape paging | A cursor on block and log index. No frontend caller | None | **TP2** | As TP1 | Page 1 then 2 equals one read of 200 |
| Tape per-trader filter | A trader predicate. No frontend caller | Trader is not in the sort key | **TP3**, with the bloom filter on trader | MEASURED: 512 to 86,528 rows, 5 to 14 ms after merge. On a synthetic 20-million-trade token a wallet present throughout costs about 750 ms | 20 wallets |
| `/tokens/{t}/trades` | Raw trades. No caller | | Drop | | |
| Bars 1 m to 30 m | Stored 1-minute bars re-bucketed, only inside 28 days and only if a marker says the views exist; else raw trades | Two paths; quote units only | **C1**; the API scales price and volume and picks the token's primary quote | MEASURED: 2,048 to 16,384 rows, 7 to 24 ms | Bar-by-bar diff; expect price differences on Pons buys with tax |
| Bars 1 h to 1 day | Same ladder | Same | **C2** | MEASURED: 2,048 to 23,902 rows, 6 to 22 ms | Same |
| Bars below 1 minute | A stored 1-second table | A view that folds every insert | **C3** from `trades` | MEASURED: 512 to 1,536 rows, 6 to 23 ms | A 1,000-second window on 5 tokens |
| Bars in dollars | Does not exist | | **C2U** behind a new `unit=usd` parameter; frontend toggle | Not measured separately | Compare with close times the stored rate |
| Holders tab | Stored top 100, joined to a summary, to cohorts, and to an aggregate over the token's whole trade history | History scan per call; tracked tokens only | **HO1** + **HO2** + **CM1** + **T2**. HO1 must exclude the curve, pool manager, hooks and pool contracts (section 5) | MEASURED HO1: 1,024 to 575,488 rows, 4 to 54 ms | Top-10 set, holder count and top-10 share for tokens the old indexer tracked |
| Top traders | 7 to 9 chained statements; a 90-day rollup or the whole history | Two paths, a 90-day cliff | **TT1** + **T1** + **T2** + **CM1** | MEASURED: 2,048 to 667,648 rows, 8 to 79 ms (95 ms on the third busiest token) | Top-20 ranking on tokens fully inside the old window |
| Dev tokens | Three statements that each aggregate every token on the chain, then a batch of the board statement | Scans all tokens three times | **D1** + **D2** + **B2** + **T1**. Gap: launch time | Not measured | 30 creators including Pons, Flap and none |
| Chart marks | `trades FINAL` joined to cohorts, bucketed | Per-token dedup; Pons only | **M1** + **CM1** + **T1**. M1 needs a bucket parameter and the API must regroup by kind | MEASURED: 512 to 411,058 rows, 5 to 32 ms | Creator marks on Pons tokens. Cohort marks cannot be compared until detectors exist |
| Status `/status` | Launch row plus `watermark`; a verdict about partial history | The model describes incomplete history | No new statement: **T1** + **K1** + graduation from state. Rewrite the verdict | Point reads | 100 tokens; run the frontend's coverage logic against a "complete" answer |
| Open bundle `/open` | 17 to 19 statements | Longest chain 7 to 9 | 8 statements (T1, T2, H2, TP1, HO1, HO2, TT1, CM1) plus caches | Critical path is TT1: 8 ms median, 79 ms busiest | Each part against its single route |
| Funding | One point read plus a provider RPC | | **T1** for the creator; RPC unchanged | Point read | None |
| Wallet balances | One read of quote decimals; the rest RPC | `quote_assets` has no writer | Seed `quote_assets` | n/a | n/a |
| Dollar rates and symbols | In-memory refreshers in both binaries | Dollar at read time; two refreshers | **QR1** once a minute; symbols from `quote_assets` | Not measured (under 1,000 rows by ESTIMATE) | ETH and USDG against the last stored rate |
| Early buyers | Does not exist | | **EB1** + **HO2** + **EB2** + **CM1**; new route and tab | MEASURED EB1: 1,024 to 115,840 rows, 6 to 13 ms after merge | New feature |

---

## 4. Query migration matrix: the trading path

Four statements in `hood/adapters.rs`, 3-second timeout, fail closed. They run on each availability probe (every 15 s per shown token), each quote and each swap.

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| Curve of a token | `argMax(curve, ver)` from `pulse_evm.tokens`, parameter is `0x` hex | Empty string means none; the new column is 20 bytes with zero meaning none | **T1**; convert the parameter with `unhex`, the output with `hex`; treat zero as none | One granule per part (ESTIMATE; not measured) | 20 tokens: same curve |
| Listing facts | Launchpad, curve, quote token, and `argMax(graduated_block, ver) > 0` | **`graduated` is never true today**: every old writer stores block 0 (CODE, 4 writer sites) | **T1** + **P3**. `as_of_block` lets the engine refuse stale state | Not measured | See the routing note below |
| Pools of a token | Scans every pool on the chain, `LIMIT 9`; more than 8 is a refusal | Cost grows with all pools | **P2** on `pools_by_token` | One granule per part (ESTIMATE) | Pool sets per venue |
| One pool by id | Point read | Hex parameter | **P1** | Not measured | The key's id equals the stored id |

**Two behaviour changes on this path. Both need a test with real tokens before release.**

1. **Routing after graduation.** Today a graduated Pons token still takes the curve route and a graduated Flap token still takes the portal route, because the graduated flag is never true. On the new schema the flag is true, so they route to the v4 pool and to the Flap DEX. That is the intended behaviour and it is a change in live trading. INFERRED from `hood/route.rs`.
2. **Pool naming.** `st-api` picks a route by the slugs `pons-v2`, `pools-instant`, `doppler`, `long-xyz`, `flap`. The old pool lane derived a pool's slug from its creating transaction. The new indexer uses the hook address only, which cannot tell `pools-instant`, Doppler or Long.xyz launches apart. Those tokens would likely be refused. CODE for both sides; the outcome is INFERRED and needs a comparison of `pools.venue` between the two databases.

---

## 5. Statement and schema gaps to close before the API port

| # | Need | Gap | Smallest fix | Kind |
|---:|---|---|---|---|
| 1 | Launch time on the board, in dev tokens, in search | `token_board` and `tokens_by_creator` have no time column | Add `launch_time` to `token_state` (so it flows to `token_board`), and to the creator copy. Alternative: a batched `tokens` read per request | DDL and indexer, or one statement |
| 2 | Lifetime distinct traders on the board | No column | Needs a product answer first. The frontend uses it only as a fallback when holders are missing. With holders for every token it may no longer be required | Product question |
| 3 | Buy and sell fee percent on the header | No statement | New statement: newest buy and newest sell of the token, from `trades` | Statement |
| 4 | Window volumes in quote units for all six windows | H2 returns them for 24 hours only | Extend H2 | Statement |
| 5 | Search ordering and fields | Orders by metadata version; 4 columns | Fix the tie-break; add the batched read | Statement |
| 6 | Marks bucket size and grouping | Fixed at 1 minute, grouped by trader | Parameterise the interval; regroup in the API | Statement and code |
| 7 | Holders list includes contracts | The indexer excludes them only when computing figures | Exclude in the statement using the token's curve and `pools_by_token`, or in the API | Statement or code |
| 8 | Market cap before the first trade | No stored curve price | From the curve's virtual reserves in `token_meta` once the enrichment worker writes them | Depends on enrichment |
| 9 | Reasons for "unknown" (`cohort_reason`, rate reason) | Only yes or no flags | Decide whether the frontend still needs the reason codes | Product question |

Each change to a statement goes into `evidence/phase4/queries/queries.py` and is re-checked by the existing type-checker and benchmark harness.

---

## 6. Query migration matrix: the old indexer's own statements

| Query / feature | Current implementation | Problem | Required change | Expected impact | Validation |
|---|---|---|---|---|---|
| Insert-once seed | Reads every trade key above the watermark at boot | Needed only because views count every insert | Retire. Insert tokens replace it | Removes a scan at every boot | Retry test |
| Maximum version, cursors, lane cursors | Three reads at boot; the cursor is read and rewritten on every advance | Read-modify-write | **K1**: newest row of `checkpoints` | One granule | Restart test |
| Quote assets, media, cohorts, mirror markers, newest 5,000 launches, launches by curve, stored progress, holder sets, pool by id, trade keys | 13 read-backs of derived state | State lives in memory and must be rebuilt | Retire. The new indexer reads the registry (two table scans), the active set (**K2**), state on first touch (**T2**) and a holder ledger on first touch (**K3**) | Boot cost not measured at 2.21 million tokens and 1.77 million pools | Restart, then compare state with a cold rebuild |
| Insert `trades`, `trades_secondary` | Two tables | Column set differs | One `trades` table, 20 columns | n/a | `ingest_log` counts |
| Insert `tokens`, `pools`, `holders`, `token_holders`, `wallet_cohorts`, `quote_assets`, `image_mirror`, `watermark`, `lane_cursors` | 9 targets | | `tokens`, `pools`, `balances`, `token_state`, `checkpoints` written by the new indexer. `token_meta`, `quote_assets`, `cohort_members`: **no writer yet** | n/a | n/a |

The new indexer's own statements that are not in the query file and should be added to it, so they are type-checked and benchmarked with the rest: the hash-ring read, the registry scans, the newest-rate read, and the late-balances check.

Statements in the query file with no consumer anywhere: **K4** (rows written per window) and **K5** (recount of one token). Both are for an audit job that does not exist.

---

## 7. Response fields whose meaning changes

The JSON field names stay. The numbers behind these fields change, by design. Product and the frontend should see this list before release.

| Field (where shown) | Today | On the new schema |
|---|---|---|
| `trader` (tape, top traders, holders, frames) | Payer on Pons; venue word on Flap; sender on pools | The venue's beneficiary, falling back to the sender |
| Trade amounts on Pons sells | Net of fee | Gross, with fee and tax separate |
| `trades`, `buys`, `sells`, `volume_quote` on the board | Last 7 days | Since launch. A separate 24-hour dollar volume is available and not yet exposed |
| `volume_quote` | Every trade | Primary-quote trades only. Dollar volume covers all quotes |
| Every dollar figure | Quote figure times the rate now | Sum of values fixed when each trade was written |
| `high_price_quote` on the board | Maximum over 7 days | All-time high |
| `total_supply` | One contract call | Minted minus burned, from transfers. For a token first seen mid-life it reflects only what was seen |
| `holders`, `top10_pct`, `dev_pct` | Tracked tokens only | Every token whose ledger is trusted (`ledger_ok`) |
| Sniper, bundler, insider figures | Pons with a known deployer | Unknown until detectors exist |
| `liquidity_quote`, `liquidity_usd` | Live RPC read of the real reserve, Pons curves | Stored reserves; the displayed figure is two-sided and includes the curve's virtual reserve; known for Pons curves only |
| `fees_quote` | Includes the Pons snipe tax | Venue fee only |
| `progress_approx` | Approximated from 7 days of trades | Exact running state |
| `graduated` on the trading path | Never true | True after graduation |
| Candle `source` | Names the rung used | No meaning |
| `block_time_ms` | Millisecond type | Whole seconds times 1,000 (the chain's timestamps are whole seconds in both) |

Fields with no source at all on the new schema today: names, symbols, images, descriptions, socials, decimals (no `token_meta` writer); quote symbols (no `quote_assets` writer); lifetime traders; fee percent; reason codes; market cap before the first trade.

Fields the new schema offers that the API does not expose: 24-hour dollar volume, liquidity with its known flag and market kind, the three cohort known flags, asset kind and launch kind, `tx_from`, fee and tax per trade, the state's `as_of_block`, early buyers.

---

## 8. Where hex strings are assumed

Every place below breaks when addresses become 20 raw bytes and amounts become 256-bit. CODE.

| Where | Assumption |
|---|---|
| All row structs in `rs/read.rs` | `String` for token, trader, curve, hash, holder; `u128` for raw amounts; positional decode |
| 118 bound parameters in `rs/read.rs`, 36 in `rs/writer.rs` | Token, wallet and pool as hex text; `chain` as text |
| SQL sentinels | `deployer != ''`, `curve != ''`, `launchpad != ''`: empty string as "none". The new sentinel is 20 zero bytes |
| `rs/http_server.rs` | A native-token constant as hex text; lower-casing of tokens; rate maps keyed by hex text |
| `hood/adapters.rs` | Tokens bound as `0x` hex text; empty curve treated as none |
| Redis | Frame keys and the wanted-set members are hex text |
| Frontend and Postgres | Validate `0x` plus 40 hex characters. These do not change: the API keeps emitting lowercase hex. Only the database side changes |

---

## 9. Migration order

| Order | Step | Why here |
|---:|---|---|
| 1 | Fix the indexer defects that affect stored data (D1, D2, D3, D6) | Everything below reads what the indexer writes |
| 2 | Seed `quote_assets`; build the enrichment worker for `token_meta` | No reader can scale a number or show a name without them |
| 3 | Port pool naming; extend the router list | The trading path and trader attribution depend on them |
| 4 | Close the statement gaps (section 5) | The API port needs final statements |
| 5 | Port the read API route by route, behind a setting that selects the database | Each route can be compared against the old one on the same server |
| 6 | Port the 4 trading-path statements; run the route table with real tokens | Routing changes |
| 7 | Build the publisher, or decide on poll-only | The chart's live edge |
| 8 | Cohort detectors | The cohort strip must not regress on Pons tokens |
| 9 | Retire the old indexer, the old migrations with the Solana crate pins and the CI workflow, the wanted set, the view pass, the probe | Last, in one change |

The full plan with files, tests and completion criteria is in `ROBINHOOD_IMPLEMENTATION_ROADMAP.md`.

---

## 10. Not established

| Item | Why |
|---|---|
| Real request rates and latencies of the old API | No metrics; the testing cluster is stopped |
| Whether the two databases overlap enough for a parity test | The old database holds only what the old indexer walked from its start; that range was not read |
| The effect of pool naming on real tokens | Needs a comparison query on the test server |
| Performance of D1, D2, P1, P2, S1, S2, QR1 and T1 | Not in the benchmark run |
| Any of this on ClickHouse 24.8 | Everything ran on 25.3.8 |
