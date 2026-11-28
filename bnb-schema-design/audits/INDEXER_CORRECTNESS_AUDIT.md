# BNB indexer correctness audit (phase 1, part B)

**Purpose.** Find every way the BNB indexer on branch `BNB` can lose, duplicate, misattribute or mis-price data, measured against lessons L4-L6, L8-L11, L13, L15, L16 of PROMPT section 4.
**Summary.** BNB runs the old Robinhood `evm-indexer` (database `pulse_evm`), which has none of the v3 safeguards: no insert tokens, no hashes in checkpoints, no reorg handling, no rate limit, no real-ClickHouse CI. It decodes only launchpad venues, so most BNB DEX volume is not captured.
**Status.** Complete for code reading. Nothing was compiled or run. No chain or database measurement was made (read-only code audit).
**Owner session.** Phase 1 audit agent, part B (indexer correctness).
**Last updated.** 2026-11-25.
**Sources.** `origin/BNB` (tip `444597b2b8`), read via `git archive` into a scratch folder (no checkout). `origin/feat/hood-v3` for comparison. `architect/robinhood-schema-design/04a-existing-robinhood-codebase-audit.md`, `review/REVIEW-3-final.md`. Paths below are under `crates/st-indexerd-evm/src/` unless stated.
**Open questions.** (1) Real BNB reorg depth and rate: nobody has measured it (config.rs:264 says "conservative until measured"). (2) What share of BNB swap volume is outside the decoded venues (needs a chain census, not done here). (3) Is `feat/bnb-v3` meant to replace `evm-indexer` with `evm-fold` (hood-v3 `foldv3/`), as the Robinhood project did? Almost every defect below disappears if yes.
**Next actions.** (1) Decide whether BNB moves to `evm-fold` (hood-v3) or patches `evm-indexer`; the defects below say replace. (2) Run a one-day chain census of swap emitters to size IDX-04. (3) Measure reorg depth and block rate for IDX-02. (4) Build the BNB quote-asset table and USD book for IDX-05. (5) Add a router list and one trader rule for IDX-06.

Labels: CODE = read in source. DOC = stated in a repo document. ESTIMATE = my arithmetic. No MEASURED numbers in this file.

---

## 1. The answer in short

1. BNB is `evm-indexer` + `evm-api` from the Robinhood branch with a chain profile added (`st-evm-core/src/chain.rs`, `config.rs:238-261`). Nothing from `foldv3` exists on `BNB` (`git ls-tree origin/BNB` has no `foldv3/`, no `migrations/clickhouse-robinhood`) (CODE).
2. No writer sets an `insert_deduplication_token` (grep over the crate finds none). Duplicate protection is a RAM set plus ClickHouse's automatic block hash window (IDX-03).
3. Checkpoints hold no hash. `watermark` has `last_block` only. `lane_cursors.block_hash` exists but both lanes write the empty string (IDX-01).
4. A `removed` log is dropped. A stored trade is never retracted. `block_ledger` and `reorg_log` exist as tables and no code writes them (IDX-02).
5. Only launchpad venues are decoded (Flap, Four.meme, OpenFour curves), plus PancakeSwap v2 pairs of graduated launchpad tokens, plus a Uniswap v4 pool lane. PancakeSwap v3 and Infinity, Uniswap v3 and every non-launchpad token are not captured (IDX-04).
6. No dollar value is stored on any row. WBNB-quoted trades have no USD rate at all (IDX-05).
7. No request-rate limit exists. `ST_EVM_RPC_MAX_RPS` is absent (IDX-07).
8. The `evm-indexer` pod has no probes in the manifest. There is no `/livez` (IDX-08).
9. Real-ClickHouse tests are `#[ignore]`d and need a manual tunnel to ft-1. The one ClickHouse CI job tests migrations only, and only for PRs to `robinhood`, `dev`, `main` (IDX-12).

---

## 2. Writer map

`Writer (file:fn) -> table -> insert behaviour`. All writers use the `clickhouse` Rust client, one `insert()` per call, no settings, no token. "Dedup" means what stops a second copy.

| Writer (file:fn) | Table | Batching | Dedup token | Retry / idempotency |
|---|---|---|---|---|
| `writer.rs:1479 flush_inner` (main walk, socket, `commit_live_fast`) | `trades` | Whole pending buffer in one insert, no size cap | None. RAM set `inserted` of `(block, log_index)` (`writer.rs:1396 stage`), seeded at boot (`:1451`). Table has `non_replicated_deduplication_window=1000` (0051:280) so identical block bytes dedup | Buffer kept on error and retried; set updated only after success. If the buffer grew between attempts the block differs and the window cannot help (IDX-03) |
| `writer.rs:2362 insert_trades_primary` (pool lane, v2 lane `store_primary`) | `trades` | Chunks of 2,000 (`v2_lane.rs` BATCH) | None. Before insert, `stored_trade_keys` (`:2378`) reads `(tx_hash, log_index)` for the block range and drops stored keys | Safe on retry of the same range (read-back dedup). The read is a `block_number BETWEEN` on a table sorted `(chain, token, block_number, ...)`: skip-index only (IDX-11) |
| `writer.rs:2340 insert_trades_secondary` | `trades_secondary` | One insert per call | None; window=1000 on the table (0193:118) | Replacing by key. No reader (04a said the same for Robinhood) |
| `writer.rs:1529 write_tokens`, `:1544-1565 insert_tagged` | `tokens` | One insert of all changed rows, every tick | None. `ReplacingMergeTree(ver)`, window=1000 (0052:133) | Idempotent by key. Gated on media read-back (`indexer.rs:4139`) |
| `writer.rs:1626 write_holders`, `:1646 write_token_holders`, `:1662 write_wallet_cohorts` | `holders`, `token_holders`, `wallet_cohorts` | Top-N rows per tracked token plus tombstones, every change | None. Replacing(ver). window=1000 on holders and token_holders only | Idempotent by key. Snapshot is "the most expensive persistence" (CODE comment, 04a) |
| `writer.rs:2255 insert_pools` | `pools` | Per tick | None. Replacing(ver) | Idempotent. Cursor moves only after (CODE) |
| `writer.rs:1986 insert_v2_pairs` (`v2_lane.rs bump_last_swaps`) | `v2_pairs` | Rewritten at most every 600 s per pair | None. Replacing(ver) | Idempotent |
| `writer.rs:2182 commit_watermark` | `watermark` | Read-modify-write: SELECT then INSERT (2 statements) | None. `ReplacingMergeTree(updated_at)`, no window | Last writer wins. No hash. Two writers (forward walk, backfill) read-modify-write the same row (`commit_backfill_floor :2159`) |
| `writer.rs:2318 write_lane_cursor` | `lane_cursors` | One row per move | None | Hash always `""` (`pool_lane.rs:1784`, `v2_lane.rs:502`) |
| `writer.rs:1588 write_quote_assets`, `:1878 write_image_mirror` | `quote_assets`, `image_mirror` | Small | None. Replacing | Idempotent |
| Materialized views (migration 0059, 0061, 0063, applied by operator pass only: `k8s/testing/evm/migrate.sh:112`, `EVM_MV_PASS=1`) | `candles_1s`, `candles_1m`, `trader_daily` (AggregatingMergeTree) | Per source block | No window on the targets (0058, 0060, 0062 `SETTINGS` have none). They inherit protection only when the source insert is deduplicated | A trade inserted twice is counted twice. The code comment says so (`writer.rs:1451` docs, migrate.sh:63) |

Not written by any code, though migrated (0190, 0191): `block_ledger`, `reorg_log`, `transfers`, `protocol_events`, `candles` (v2), `token_stats`, `native_usd_1m`, `token_meta`, `wallet_funding`, `audit_findings` (grep for `reorg_log` and `block_ledger` in `src/` finds nothing).

Compare hood-v3 (REVIEW-3): every insert carries a token `<table>:<start>-<end>:<epoch>`, every table including view targets has a window (migration 0010), and an `ingest_log` records a window as complete.

## 3. Checkpoints

| Checkpoint | Where | Hash stored? | Verified on restart? |
|---|---|---|---|
| Forward walk | `watermark.last_block` (0051:293, `writer.rs:2182`) | No (`last_block, heal_from, heal_to, backfill_floor, updated_at` only) | No. `evm_indexer.rs:~350` reads `last_block` and resumes at `last_block+1` |
| Backward walk | `watermark.backfill_floor` | No | No |
| v4 pool lane | `lane_cursors` lane `v4` | Column exists, written `""` | No |
| v2 lane | `lane_cursors` lane `v2`, `v2_bootstrap` | Column exists, written `""` | No |
| State rows | none carry `as_of_block` / `as_of_log_index` (`holders` carry `ver`, not a chain position) | n/a | n/a |

Result: L5 fails. After a reorg deeper than the walk's safe depth, or a node that serves a different fork at restart, nothing detects it.

## 4. Reorg handling

| Mechanism | Present? | Evidence |
|---|---|---|
| Safe depth behind head | Yes, BSC 15 blocks (about 7 s at 0.45 s, DOC), Robinhood 8 | `config.rs:250,265`. The value is a guess: "Conservative until measured" |
| Header hash / parentHash check | No | grep `parent_hash` in the crate: none in the walk. `block_hash` is only parsed in `pool_lane.rs:347,422` |
| `removed` socket log | Ignored: not folded (`indexer.rs:1312`, `:1670`), not retracted if already staged or published | Frame already published stays on the tape |
| Trade tombstone | Never written. `is_deleted` is copied from the row, always 0 | `row.rs` builds 0; MV comment 0059 admits "a reorged socket row inside the reorg window stays in its candle" |
| Reorg log / block ledger | Tables only | 0190:66-105, no writer |
| Socket reconnect | Timestamp cache for blocks above `head - safe_depth` is dropped (`indexer.rs:1491`) | Fixes timestamps only, not rows |

A trade seen on the socket, stored by `commit_live`, and then reorged away is kept for ever and counted in candles (IDX-02). Deep reorg (greater than 15) is undetectable (IDX-01).

## 5. Crash and retry behaviour

| Case | Behaviour | Verdict |
|---|---|---|
| Crash after trades flush, before watermark | Boot seeds the RAM set with every key above the watermark (`writer.rs:1451`, fatal if it fails, exit 4) so the re-walk inserts nothing twice | Correct, but the seed is an unbounded read of all keys above the watermark. If the watermark is far behind (long outage) it is a full-table read into RAM (IDX-10) |
| Crash between holders snapshot and watermark | Watermark held until snapshot lands (`indexer.rs:4235`) | Correct |
| Ambiguous commit (server committed, client timed out) | Buffer retained and retried. Safe only if the retry block is byte-identical | If new rows were staged in between, block differs, window misses, rows duplicate into `trades` AND the candle views (IDX-03). The in-memory set was not updated (done only after success) |
| Window end moves between retries | Not applicable: no windows, no tokens | Hood-v3's R3-1 class is replaced by this one |
| Two writers on `trades` (main + pool lane + v2 lane) | Lanes dedup against storage; main dedups against its RAM set | The main set does not know lane rows. Keys cannot collide today (different logs), so safe by construction, not by test |
| `ver` | Main: `(epoch<<40)|seq`, epoch = minutes since 2026-01-01, raised above stored max (`ver.rs`). Lanes: wall-clock milliseconds (`pool_lane.rs:1422`) | Two schemes in one table. Lane `ver` (about 1.8e12) is far below main `ver` (about 4e17). Harmless while keys are disjoint (IDX-16) |
| Zombie second process | No lease. Epoch rule only | `ver.rs` comment: relies on epoch ordering. hood-v3 has `lease.rs`. IDX-17 low |

There are no fault-injection tests: no kill test, no "insert fails after N" hook (grep `fail_inserts` finds none in BNB; hood-v3 has `Ch::fail_inserts_after`).

## 6. Decoder inventory

What BNB code decodes (CODE: `st-evm-core/src/chain.rs`, `venues/mod.rs`, `docs/architecture/evm-chains.md`):

| Venue | Role | Address / topic | Where | Notes |
|---|---|---|---|---|
| Flap | Launchpad curve | Portal `0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0`, same topic0s as Robinhood | `venues/flap.rs` | Trader field is a `...6666` router on observed launches (flap.rs:20) |
| Four.meme TokenManager2 | Launchpad curve | `0x5c952063c7fc8610ffdb798152d69f0b9550762b`; topics `TokenCreate 0x396d5e90...`, `TokenPurchase 0x7db52723...`, `TokenSale 0x0a5575b3...`, `TradeStop 0x8f9ab4bd...` | `venues/four_meme.rs:40-56` | V1 manager (`0xec4549ca...`) not followed. `TokenPurchase2/TokenSale2` skipped ("half the manager's volume", meaning unproven). Quote asset is in no event: read per token by `eth_call` |
| OpenFour Core | Launchpad curve | `0xebe7b6c1089d9f72ad07f34e36d898e44e5e27f3`, 5 presets as slugs | `venues/openfour.rs` | WBNB-quoted |
| PancakeSwap v2 | Pairs of graduated launchpad tokens only | Factory `0xca143ce32fe78f1f7019d7d551a6402fc5350c73`, CREATE2 proof | `v2_lane.rs` | Followed set capped at 5,000 pairs (`PAIR_CAP`), oldest dropped from RAM |
| Uniswap v4 | Pool lane | PoolManager `0x28e2ea090877bf75740558f6bfb36a5ffee9e9df` | `pool_lane.rs` | Launch naming via `BSC_IDENTIFIERS` (4 rows) |
| Pons, Doppler | Robinhood only | `None` on BSC | | Off |

Not decoded (CODE: no topic, no address): PancakeSwap v3 (pools, router), PancakeSwap Infinity (CL and Bin), Uniswap v3, Biswap, ApeSwap and every other v2 fork, any non-launchpad token, aggregators, Binance Alpha tokens, plain transfers outside the tracked-holder set. `v2_lane.rs:38` states "a pool that is not (a v3 pool, another factory) is printed and not followed". ESTIMATE: most BNB DEX volume is outside this set. This is not measured here; a chain census of swap-topic emitters over a day is the missing evidence.

Scan filter: the forward walk calls `eth_getLogs` with topic0 list only, no address (`indexer.rs:1464`, `venues::curve_topics_for`). Other contracts that emit a colliding signature are filtered after download (IDX-18).

## 7. Trader attribution (L8)

| Path | Trader is | Router list? |
|---|---|---|
| Flap | event field `trader` (a router on observed launches) | No |
| Four.meme | event `account`: buy = token recipient, "not necessarily the tx sender" (`abi/four_meme.rs:280`) | No |
| OpenFour | event `trader` | No |
| v2 lane | `tx.from` (`v2_lane.rs:1383`) | No |
| v4 pool lane | `tx.from` | No |

Three rules in one table, no versioned router list (grep for `router` lists finds only constants for execution). A routed buy through an aggregator, a bot relayer or a smart-contract wallet is attributed to the relayer on pools and to the recipient on Four.meme. This is L8 failing, exactly what the Robinhood audit found (04a point 6). Cohort figures (sniper, bundler, insider) use the same `payer` (`indexer.rs:3474-3544`) (IDX-06).

## 8. Pricing and quote assets (L9)

| Item | BNB code | Verdict |
|---|---|---|
| Verified quotes | BNB (zero address), USDT, USD1, WBNB (`verified_quotes.rs:166`) | BUSD, USDC (`0x8ac76a51...`), CAKE, ETH, BTCB, FDUSD are absent. Any trade quoted in them is unverified and unpriced. Four.meme: "60% of the trades of one sampled day were NOT native BNB" (`four_meme.rs:9`) |
| Native USD | Coinbase spot `BNB-USD`, refreshed in both binaries (`quote_usd.rs:425,487`) | Single external source, no fallback, no on-chain check, no history |
| WBNB | `QuoteRate::NoFeed` (`verified_quotes.rs:171`); no code maps WBNB to the native rate (grep `wbnb` in `quote_usd.rs`, `publisher.rs`, `http_server.rs`: none) | Every WBNB-quoted trade has no USD: OpenFour (WBNB-quoted by design) and the v2 pair lane (first candidate quote is WBNB, `v2_lane.rs:901`) |
| Stored dollars | `value_usd_e6 = 0`, `quote_usd_e6 = 0`, `quote_usd_source = ''` on every row from every writer (`row.rs:168`, `v2_lane.rs:342`, `pool_lane.rs:1045`) | Unknown is encoded as 0 with an empty source string, not as a flag. No per-minute USD book. USD is computed at read time from an in-memory rate, so history re-prices at today's rate |
| One-hop quote pricing | None (`onchain_quotes` runs on Robinhood only, DOC evm-chains.md) | L9 fails |
| Four.meme amounts | Buy: `cost` excludes fee, no net; tax tokens charge an unlogged surcharge (`four_meme.rs:13-17`) | Buy volume understated on tax tokens (IDX-19) |

## 9. Unknown versus zero (L7)

Good: `decimals_known`, `quote_decimals_known`, `fee_known`, `liquidity` flags exist in the trades DDL (0051:71-98); candle views drop unknown-decimal rows instead of folding a zero price (0059 header). Bad: USD columns (section 8); `stage` publishes `fee_known` correctly but the live frame carries `trader` as final (section 11).

## 10. RPC rate limiting and liveness (L15, L16)

| Item | BNB | hood-v3 |
|---|---|---|
| Per-client request cap | None. `http_rpc.rs` retries 429 with `Retry-After` and backs off (`THROTTLE_RETRY`), no limiter (grep `rps`, `RateWindow`: none) | `RateWindow`, `ST_EVM_RPC_MAX_RPS`, batch counted per item |
| Clients in one pod | Main `Indexer`, pool lane, v2 lane each own an `HttpRpc` (`evm_indexer.rs:617,643`), plus `evm-api` for balances | One limited client per mode |
| Calls per block | v2 lane fetches a full block per block with swaps (`BLOCK_CONCURRENCY` 8); transfer walk repeats `getLogs` per range with address chunks of 100 | Fold fetches by window |
| Provider fallback | One `ST_EVM_HTTP_URL` | One, but limited |
| Probes on `evm-indexer` | None (`k8s/testing/evm/evm-lane.yaml:~270-300`; the probes at `:417-424` belong to `evm-api`) | `/livez` |
| `/healthz` | `evm-api`: returns `ok` while the process is alive (`http_server.rs:3558`), not tied to the head | n/a |
| Manifest for BSC | None. `ST_EVM_CHAIN` is `robinhood`; `bsc` is a commented line. Indexer limit 1 Gi, ClickHouse 8 Gi on the testing cluster (`:160`) | n/a |

At BSC block rate (0.45 s, DOC) the forward walk issues about 4 range calls plus one per-tick `eth_blockNumber` every 2 s; catch-up is bounded only by `max_span` 500 (`config.rs:266`). A QuickNode-style per-second cap would be hit during backfill with no governor (IDX-07).

## 11. Live publish path (L13)

| Item | BNB | Verdict |
|---|---|---|
| Wait for commit | No. Frame published on `stage` acceptance, before the flush (`indexer.rs:3526-3560`) | Good |
| Dedup of frames | Rides the writer verdict, so no double frame | Good |
| Trader on frame | Final (`payer`), not "pending" | A router can be shown as the trader, then never corrected (IDX-13) |
| Reconcile after commit | None | A trade published and later reorged or dropped is never retracted |
| v2 / pool lane frames | Published after the insert ack (`v2_lane.rs:1432`), so about one tick (2 s) later than the curve path | OK, slower |
| Redis failure | `try_send`, drop and `resync` | Good |

## 12. CI coverage (L14)

| Item | Evidence | Verdict |
|---|---|---|
| Real ClickHouse writer tests | `writer.rs:3318 live_tests` and `read.rs` 8 tests are `#[ignore]`, need `127.0.0.1:18123` port-forward to ft-1 and credentials | Never run in CI |
| ClickHouse CI job | `.github/workflows/pulse-evm-clickhouse.yml`: PRs to `robinhood`, `dev`, `main`, paths `migrations/clickhouse/**` only; runs `scripts/ci-pulse-evm-acceptance.sh` (schema checks A to G) | Schema only, not the Rust writers. A PR into `feat/bnb-v3` never triggers it |
| Fault injection | none | No kill, retry or ambiguous-commit test |
| Fork tests | `st-evm-exec` BSC fork tests are listed in `scripts/ci/ignored-tests.toml:2458` (manual, need `BSC_FORK_RPC_URL`) | Execution, not indexing |
| Unit tests | Large (`indexer.rs` 6,700+ lines, `pool_lane/tests.rs`, `v2_lane/tests.rs`) with fake chains | Logic only |

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| IDX-01 | Checkpoints carry no hash and nothing is verified on restart: `watermark` has no hash column, `lane_cursors.block_hash` is written `""` by both lanes | high | `writer.rs:2182-2230`, `pool_lane.rs:1784`, `v2_lane.rs:502`, `evm_indexer.rs:~350` |
| IDX-02 | No reorg handling: `removed` logs dropped, no trade tombstone ever written, stored and published rows from the socket never retracted, candle views cannot un-fold; `reorg_log` and `block_ledger` have no writer; BSC safe depth 15 is a guess | high | `indexer.rs:1312,1670`; 0059 header; 0190:66-105; `config.rs:264` |
| IDX-03 | No `insert_deduplication_token` anywhere. `trades` relies on a RAM set plus an automatic block-hash window that fails when the retry buffer grew; candle and trader_daily view targets have no window, so any duplicate insert doubles aggregates | high | `writer.rs:1396,1479-1510`; 0058, 0060, 0062 `SETTINGS`; compare REVIEW-3 |
| IDX-04 | Decoder coverage: only launchpad curves, v2 pairs of graduated launchpad tokens and v4 pools. PancakeSwap v3, Infinity, Uniswap v3, other v2 forks and all non-launchpad tokens are not captured. Four.meme V1 and the `*2` echo events not followed | high | `evm-chains.md`; `v2_lane.rs:38`; `venues/four_meme.rs:51-56` |
| IDX-05 | USD: no dollar stored (always 0 with empty source); WBNB has no rate so WBNB-quoted trades (OpenFour, v2 pairs) have no USD; BUSD, USDC, CAKE, ETH, BTCB, FDUSD unverified; BNB price is one Coinbase call; no per-minute book | high | `row.rs:168`; `verified_quotes.rs:166-171`; `quote_usd.rs:425`; grep `wbnb` |
| IDX-06 | Three trader rules, no router list: curve event field, Four.meme recipient, `tx.from` on pools; cohorts use the same value | high | `venues/flap.rs:20`; `abi/four_meme.rs:280`; `v2_lane.rs:1383`; `indexer.rs:3474` |
| IDX-07 | No RPC request limiter and no `ST_EVM_RPC_MAX_RPS`; three clients per pod plus the API; one URL, no fallback | high | `http_rpc.rs` (retry only); `evm_indexer.rs:617,643` |
| IDX-08 | `evm-indexer` container has no readiness or liveness probe; no `/livez`; no BSC manifest, BSC is a commented env line; limits sized for Robinhood | med | `k8s/testing/evm/evm-lane.yaml:270-300,160` |
| IDX-09 | Cold start with no watermark begins at head minus 20,000 blocks (about 2.5 h at 0.45 s, ESTIMATE) and backfills only 1,000,000 blocks (about 5 days, ESTIMATE) unless `ST_EVM_START_BLOCK` is set; no hash-bearing handover checkpoint | med | `evm_indexer.rs:94,103,~355-365`; `config.rs:171` |
| IDX-10 | Boot seed reads every stored key above the watermark into RAM; after a long outage this is a large scan and is fatal on failure. Watermark commit is a two-statement read-modify-write shared by two writers | med | `writer.rs:1451-1475,2182-2230` |
| IDX-11 | Lane dedup `stored_trade_keys` filters `block_number BETWEEN` on a table sorted `(chain, token, block_number, ...)`: minmax skip index only, will scan many parts at BNB volume | med | `writer.rs:2378-2395`; 0051:278 |
| IDX-12 | CI does not test the writers against ClickHouse: live tests are `#[ignore]`, the CH workflow covers migrations only and only PRs to `robinhood`/`dev`/`main`; no fault-injection | high | `writer.rs:3318-3326`; `pulse-evm-clickhouse.yml:6-12` |
| IDX-13 | Live frames carry the final trader (no pending), no post-commit reconcile, no retraction on reorg | med | `indexer.rs:3526-3560` |
| IDX-14 | Candle and trader views are created by a manual operator pass, not at boot; `candles_1s` and `candles_1m` TTL 30 days, `trader_daily` 90 days | med | `migrate.sh:112,231`; 0058:90, 0060:31, 0062:66 |
| IDX-15 | BNB shares database `pulse_evm` and chain-blind day partitions with Robinhood, against the rule that BNB owns its database | med | 0051:272-278, README rule in PROMPT section 0 |
| IDX-16 | Two `ver` schemes (epoch-packed vs wall-clock ms) in one table | low | `ver.rs`; `pool_lane.rs:1422` |
| IDX-17 | No writer lease; zombie protection is the epoch ordering only | low | `ver.rs`; hood-v3 `lease.rs` |
| IDX-18 | Forward walk asks `eth_getLogs` by topic0 only (no address); BSC volume and colliding signatures filtered after download | low | `indexer.rs:1464-1472` |
| IDX-19 | Four.meme buys store cost without fee and have no net; tax-token surcharge not logged, so buy volume and price are understated for tax tokens | med | `venues/four_meme.rs:13-17,100-110` |
| IDX-20 | `stage` scans the whole pending buffer linearly for each row (O(n squared) per flush) | low | `writer.rs:1396-1412` |
| IDX-21 | Unbounded in-memory state at BNB volume: holder ledger tracks 500 newest plus wanted tokens only (04a: about 1,000 tokens); `PAIR_CAP` 5,000, `PENDING_CAP` 8,192, `CATCH_UP_CAP` 256 drop work with a log line | med | `config.rs:~270`; `v2_lane.rs:97-124` |
