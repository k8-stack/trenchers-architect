# INDEXER CORRECTNESS AUDIT

| Field | Value |
|---|---|
| Purpose | Audit of the Base indexer (`st-indexerd-evm`, `st-evm-core`, EVM manifests) for correctness: chain selection, decoders, every insert, dedup, checkpoints, reorgs, unknown-vs-zero, trader rule, prices, L1 fee, RPC limits, probes, live publish. Maps the Robinhood defects D1 to D13 onto Base |
| Summary | Base is the old Robinhood indexer run with `ST_EVM_CHAIN=base`. Same binary, same database `pulse_evm`, same manifest. It decodes only Uniswap v4 pools plus the Flap curve, so most Base venues are not indexed. It has no insert tokens, no reorg handling, no real block hash in any checkpoint, no RPC rate limiter, no probe on the indexer pod, and it skips swaps of unknown pools while moving the cursor. 22 defects (B-IDX-01 to B-IDX-22): 5 critical, 9 high, 7 medium, 1 low |
| Status | COMPLETE (code read; nothing run; no live Base data seen) |
| Owner session | phase 1 audit, indexer and schema (writer side) |
| Last updated | 2026-11-25 |
| Sources | `origin/Base` at `281b81d25a` via read-only worktree `~/TrenchersAI/st-wt-base-audit-idx` (removed at the end). `crates/st-indexerd-evm/src/**`, `crates/st-evm-core/src/{chain,launchpads,base_launch,abi/*}.rs`, `k8s/testing/evm/{evm-lane.yaml,migrate.sh}`, `migrations/20261123100001_evm_trading_chains.sql`, `migrations/20261123200001_evm_l1_fee.sql`, `docs/architecture/evm-chains.md`. Robinhood: `04a-existing-robinhood-codebase-audit.md`, `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` (D1 to D13), `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` |
| Open questions | (1) Real Base block time: repo says 0.2 s (`docs/architecture/evm-chains.md:67`), PROMPT says about 2 s. Every depth and window below depends on it. (2) Which RPC and plan serves Base, and its limits? (3) Does any running Base lane exist? No Base manifest was found, only comments. (4) Real share of Base volume on venues that are not decoded: ESTIMATE only here |
| Next actions | Add B-IDX items to `open-items/OPEN_ITEMS.md`. Phase 2: measure block time, reorg depth, venue volume share, swaps per block on Base. Phase 5: test dedup tokens, crash mid-window, reorg and window change on real ClickHouse |

Labels: CODE = read in source at the cited line. MEASURED = read from a repo document quoting a chain measurement (not re-measured by me). ESTIMATE = my arithmetic or knowledge, to be verified. Paths are on `origin/Base`; `ix` = `crates/st-indexerd-evm/src`, `core` = `crates/st-evm-core/src`.

---

## 1. The answer

1. **Base is not its own project in the code.** It is `ST_EVM_CHAIN=base` of the Robinhood indexer, writing database `pulse_evm`, in the Robinhood manifest where the default and the only active value is `robinhood`. (B-IDX-01)
2. **Coverage is narrow.** Decoded on Base: Uniswap v4 `Initialize` and `Swap` on the PoolManager, Flap curve events, and launch proofs for Zora, Clanker v4 and v5, o1, Doppler. Not decoded: Uniswap v2 and v3, Aerodrome (v2-style and Slipstream), PancakeSwap, Sushi, Balancer, Virtuals, Flaunch and others (ESTIMATE of what exists on chain). (B-IDX-06)
3. **Writes are not idempotent by the database.** No `insert_deduplication_token` anywhere. A RAM set keyed `(block_number, log_index)` and a read-before-write probe stand in. (B-IDX-02)
4. **Reorgs are not handled.** No hash is checked, no row is retracted, socket rows inside the safe zone stay forever, and the dedup key can refuse canonical rows after a reorg. (B-IDX-03, 04, 05)
5. **Most Base trades are stored with unknown decimals** and so drop out of candles, trader totals and volume. (B-IDX-07)
6. **Trader is `tx.from` for pools and the router for Flap.** No router list. (B-IDX-08)
7. **L1 fee exists only in Postgres trading tables.** The indexer stores no gas or L1 fee. (B-IDX-10)

---

## 2. Chain selection: is Base an instance of the same indexer?

Yes. Evidence:

| Question | Answer | Evidence |
|---|---|---|
| Same binary? | Yes. `evm-indexer` and `evm-api` choose the chain from `ST_EVM_CHAIN` | `ix/config.rs:160-161` (default `robinhood`), `ix/bin/evm_indexer.rs:265` (`cfg.chain_kind()`), `ix/bin/evm_api.rs:20-29` |
| Chain id check | Slug must match id: `base` is 8453, mismatch refuses to boot | `ix/config.rs:210-222`, test `ix/config.rs:425-489` |
| Same database? | Yes, `pulse_evm`, hard-coded. Every table carries a `chain` column | `ix/bin/evm_indexer.rs:302,481,623`, `ix/bin/evm_api.rs:45`, `ix/config.rs:75` |
| Same ClickHouse? | Yes. One StatefulSet `clickhouse-evm` with `CLICKHOUSE_DB=pulse_evm`, 64 Gi, server cap 6 GB | `k8s/testing/evm/evm-lane.yaml:7,152,187,45` |
| Base manifest? | None. The only Base text in the manifest is a comment under `ST_EVM_CHAIN` | `k8s/testing/evm/evm-lane.yaml:286-289,377-380` |
| Same Redis channel? | Per-chain channel name, same Redis instance | `ix/publisher.rs:505` (`pulse_events(chain)`) |
| Same checkpoints? | Same tables `watermark`, `lane_cursors`, keyed by `chain` | `M/0051:293`, `M/0193:64` |
| Same Postgres trading tables? | Yes. `evm_wallets`, `evm_orders`, `evm_trades` accept chain ids 4663, 46630, 56, 8453 | `migrations/20261123100001_evm_trading_chains.sql:14-16` |
| Defaults still Robinhood's | cold start `ST_EVM_COLD_LOOKBACK=20000`, `ST_EVM_GETLOGS_MAX_RANGE=10` (Alchemy free tier), history backfill OFF, quote refresh from Robinhood pools | `evm-lane.yaml:314,333,328`, `ix/quote_usd.rs` diff (Robinhood only) |

Verdict: B-IDX-01 (critical). It violates "never share databases, checkpoints, event identities or configuration with another chain".

---

## 3. Decoder inventory for Base

### 3.1 Decoded

| Venue | What is decoded | File:line | Where it lands |
|---|---|---|---|
| Uniswap v4 (PoolManager `0x4985...2b2b`) | `Initialize` (pool key, hook, init price) and `Swap` (amounts, sender, price, liquidity) | `ix/venues/uniswap_v4.rs:211,254`; log claim at `:222,260`; lane `ix/pool_lane.rs:1-60` | `pools`, `trades` (primary), `trades_secondary` |
| Flap (Portal `0x0000bc1c...0000`) | Curve launch, buy, sell, tax, progress, graduation | `ix/venues/flap.rs:42` (portal), `:90` (`parse_flap_log_base`), `ix/venues/mod.rs:81-87` (`BASE_CURVE_VENUES`) | `trades`, `tokens` |
| Zora | Launch proof only (`CoinCreatedV4`, `CreatorCoinCreated`); the swap is a generic v4 swap | `core/abi/zora.rs:90-95,196`; row `core/launchpads.rs:835-836` | `tokens`, `pools.venue` |
| Clanker v4 and v5 | Launch proof (`TokenCreated`, `Launched`); swap is a generic v4 swap | `core/abi/clanker.rs:53-61,130`; `core/abi/rwa_launchpad.rs:63,88-90`; rows `core/launchpads.rs:838-846` | `tokens`, `pools.venue` |
| o1 | Launch proof (`Launched`), 9 factories and hooks | `core/abi/rwa_launchpad.rs:94-107,188`; rows `core/launchpads.rs:848-862` | same |
| Doppler incl. Bankr | Launch proof via Airlock `Create`; hook and decay hook; named `doppler` | `core/chain.rs:259-276`; rows `core/launchpads.rs:864-867` | same |
| Long.xyz | Naming only (refines a Doppler pool) | `core/launchpads.rs:903-907` (`SHARED_HOOK_FRONTENDS`) | `pools.venue` |
| ERC-20 `Transfer` | Holder ledger, newest 500 tokens plus wanted (cap 500) | `ix/holder_ledger.rs`, `ix/config.rs:272,283` | `holders`, `token_holders`, `wallet_cohorts` |

### 3.2 Present in `st-evm-core` but NOT used by the indexer

`abi/uniswap_v2.rs` (pair address only, for trading), `abi/universal_router.rs`, `abi/v4_quoter.rs`, `abi/permit2.rs`, `abi/pons.rs`, `pons_v2.rs`, `abi/stonkbrokers.rs`, `abi/op_gas_oracle.rs`, `v4_fill.rs` (hook-cut accounting, trading only). The indexer has zero references to `v4_fill` and zero to `uniswap_v2` (`grep` in `ix/`). Swap amounts are the raw `Swap` event amounts, with no hook-cut accounting (see B-IDX-14).

### 3.3 On Base but NOT decoded (ESTIMATE from my knowledge of the chain; verify in phase 2)

| Venue | Why it matters |
|---|---|
| Uniswap v3 (and its clones: PancakeSwap v3, Sushi v3) | Large share of Base swap volume; also the pools of older Clanker (pre-v4), Zora WOW and Doppler migrations |
| Uniswap v2 and clones (BaseSwap, SwapBased, Alien Base, RocketSwap) | Doppler v2 migrations and many small tokens |
| Aerodrome v1 (stable and volatile pools) | The largest Base DEX by volume (ESTIMATE) |
| Aerodrome Slipstream (concentrated liquidity) | Second large Aerodrome product |
| Virtuals Protocol bonding curves and their pairs | Large agent-token launchpad on Base |
| Flaunch (v4 hook launchpad) | Not in `BASE_IDENTIFIERS`; its pools would be named `unknown` |
| Balancer, Curve, Maverick, Uniswap v4 pools via hooks not listed | Stable and routed volume |
| Aggregator and router settlement (0x, 1inch, Odos, Paraswap) | Not venues, but they are why `tx.from` and `sender` mislead |

Consequence: a token whose liquidity is on v2, v3, Aerodrome or Virtuals has no trades. Only pools whose hook is in `BASE_IDENTIFIERS` get a venue name; any other hook gets `unknown` (`core/launchpads.rs:924-984`).

---

## 4. Writer map: Writer -> Tables -> insert behaviour

All inserts use the `clickhouse` crate `client.insert(table)` then `write` then `end`. No client sets `async_insert`, `insert_deduplication_token`, `insert_deduplicate`, `deduplicate_blocks_in_dependent_materialized_views` or `wait_for_async_insert` (zero hits in `ix/`). The write client carries no read limits; reads use a second bounded client (`W:1190-1196,2334-2360`).

| # | Writer (file:line) | Table | Cadence and batch | Token | Table window | Retry and failure | Dedup in use | Checkpoint |
|---|---|---|---|---|---|---|---|---|
| W1 | `EvmWriter::flush_inner` `W:1403-1432` | `trades` (+3 views if created) | Whole pending buffer per call. Walk: one flush per scanned span (`commit_scan`, `ix/indexer.rs:3865-4010`, span <= `getlogs_max_range`, k8s value 10). Socket: one flush per burst (`ix/bin/evm_indexer.rs:1350`) | none | 1000 (`M/0051:280`); views none | Buffer kept on error, same rows retried (`W:1380-1384`). No retry cap, no backoff beyond the 2 s poll | RAM set `(block_number, log_index)`, seeded at boot (`W:1306-1330,1361-1380`) | `watermark` via W9 |
| W2 | `insert_trades_primary` `W:2211-2222` | `trades` | Pool lane, chunks of 2,000 (`P:120`), one tail range per 2 s tick, range up to 5,000 blocks (`P:100`) | none | 1000 | A failed insert holds the range, cursor stays (`P:27-30` doc) | Reads stored `(tx_hash, log_index)` for the block range first (`W:2227-2246`, `P:2646`). Check-then-write, not atomic | `lane_cursors` via W10 |
| W3 | `insert_trades_secondary` `W:2189-2204` | `trades_secondary` | Pool lane, chunks of 2,000 | none | 1000 | same | none (no probe) | same |
| W4 | `write_tokens` `W:1439`, `write_tokens_tagged*` `W:1454-1475` | `tokens` | Rows whose digest changed (`ix/indexer.rs:356,3730`), each commit; pool lane writes new token rows (`P:2688`) | none | 1000 | Digest recorded only after ack (`ix/indexer.rs:3636`). Held while media read-back failed | `ReplacingMergeTree(ver)`; `ver` is epoch plus counter (`bin/evm_indexer.rs:170`, `P:1564`) | watermark held below an unwritten dimension (`ix/indexer.rs:3938-3979`) |
| W5 | `write_holders` `W:1536`, `write_token_holders` `:1556`, `write_wallet_cohorts` `:1572` | `holders`, `token_holders`, `wallet_cohorts` | Full snapshot for every tracked token whenever dirty (`ix/indexer.rs:2491-2545`) | none | 1000 | `holders_dirty` stays set until all three succeed; watermark held (`ix/indexer.rs:3965-3975`) | argMax by `ver`; tombstones `is_deleted=1` | none |
| W6 | `write_quote_assets` `W:1498` | `quote_assets` | On new quote asset | none | **none** | log only | argMax | none |
| W7 | `write_image_mirror` `W:1788` | `image_mirror` | Per mirrored image | none | 1000 | marker retried | argMax | none |
| W8 | `insert_pools` `W:2103-2113` | `pools` | Pool lane, per `Initialize` chunk | none | **none** | cursor not advanced on failure | argMax | `lane_cursors` |
| W9 | `commit_watermark` `W:2030-2085` | `watermark` | After each walk span | none | **none** | Refuses to pass the durable ceiling (`W:2036-2046`). Read-modify-write of a whole row (`W:1998`) | n/a | `last_block` only. **No hash** |
| W10 | `write_lane_cursor` `W:2167-2186` | `lane_cursors` | After each lane step | none | **none** | cursor moves only after ack | n/a | `block_hash` written as `""` (`P:1937`) |
| W11 | views (if created) | `candles_1s`, `candles_1m`, `trader_daily` | On every insert block into `trades` | n/a | **none** | folds a retried block twice | none | n/a |
| W12 | operator script | `derived_populated`, view tables | `migrate.sh` pass, indexer scaled to 0 | n/a | **none** | manual | n/a | n/a |

Redis publish (W13): `Publisher` sends frames to `pulse_events(chain)` with `PUBLISH`, queue 4,096, batch 128 (`ix/publisher.rs:63-65,505,874-882`). A frame is sent when the row is accepted at `stage`, before it is durable (`ix/publisher.rs:32`, `W:1296-1312`). Dropped frames are counted, never replayed.

---

## 5. Correctness answers by topic

| Topic | Finding | Evidence |
|---|---|---|
| Insert dedup token | Absent everywhere | grep: no `insert_deduplication_token` in `crates/st-indexerd-evm` |
| Window on tables | Present with 1000 on `trades`, `trades_secondary`, `tokens`, `holders`, `token_holders`, `wallet_cohorts`, `image_mirror`. Absent on `pools`, `quote_assets`, `watermark`, `lane_cursors`, `derived_populated`, view targets | `CURRENT_SCHEMA_AUDIT.md` section 2 |
| Retry | Transport: backoff with jitter, three tries (`ix/retry.rs:39-57,87`). HTTP 429: separate seconds-long schedule capped at 30 s, honours Retry-After (`ix/retry.rs:49-57,73`). ClickHouse insert failure: the buffer stays and the same tick repeats | `ix/retry.rs`, `W:1380` |
| Checkpoint | Main lane: `watermark.last_block`, no hash. Pool lane: `lane_cursors.block_hash`, always `""`. A restart reads the number only and checks nothing | `W:2030-2085`, `P:1937` |
| First header after restart | Not checked against any stored hash | `bin/evm_indexer.rs:355-366` |
| Reorg | None. `removed` socket logs are ignored at `observe` (`ix/indexer.rs:1240`) but rows already written are never retracted. `trades.is_deleted` is always 0. `reorg_log` and `block_ledger` are unapplied DDL | `ix/indexer.rs:1240,1578-1600`, `M/0190` |
| Safe depth | 8 blocks (`ix/config.rs:265`, Base `:259`). At the repo's 0.2 s block time that is about 1.6 s (ESTIMATE). Base's unsafe head can change for minutes before L1 batch posting (ESTIMATE; MEASURE reorg behaviour) | `ix/config.rs:226-262` |
| Socket rows | Written with `commit_live`/`commit_live_fast` and no watermark claim. They sit inside the safe zone and are not retracted if the block is replaced | `ix/indexer.rs:3578-3586,4031-4058` |
| `as_of_block` on state rows | None. `tokens`, `holders`, `token_holders`, `pools` carry `ver` only | DDL |
| Unknown vs zero | Good: `decimals_known`, `quote_decimals_known`, `fee_known`, `supply_known`, `socials_known`, `curve_price_known`; unknown amounts above u128 rejected. Bad: USD columns 0, `tick` 0, `progress_bps` 0, `launch_block` for unresolved block times held by `watermark_for` (`ix/indexer.rs:472`) | `row.rs:168-170`, `M/0193:36`, `M/0197:39` |
| Decimals on pool trades | Always unknown at write (`P:1139-1142`); quote decimals only for native ETH (`P:1119-1121`) | |
| Liquidity | Not stored for any trade or pool. `Swap.liquidity` is decoded (`ix/venues/uniswap_v4.rs:78-82`) and dropped. No default 0 problem because nothing is written, but no TVL either | |
| Trader rule | Pool trades: `tx.from` from the full block (`P:2584-2593`). Curve (Flap): the event's payer field, a router on routed trades (`ix/venues/flap.rs:168-176`; test pins it: `ix/indexer.rs:8285`). Doppler: the repo itself says `tx.from` is a bundler or router in 34 of 46 launches (`P:500-502`, MEASURED on Robinhood, not on Base). No router list, no named-beneficiary rule | |
| Price derivation | Not stored. Computed at read from `quote_amount_raw / token_amount_raw` and decimals (`R:290-294`) and in the views as Float64 from UInt128 (`M/0059`) | |
| USD | Always 0 in rows. Read-time rate: stables pegged (USDC), ETH from Coinbase spot, WETH `NoFeed` on Base. `onchain_quotes` is Robinhood-only (`ix/quote_usd.rs` start, diff) | `ix/verified_quotes.rs` `BASE_QUOTE_ASSETS`, `ix/quote_usd.rs:352` |
| L1 fee end to end | Receipt `l1Fee` read by the trading follower (`st-api/src/hood/rpc.rs:337,529-546`), stored in Postgres `evm_orders.l1_fee_wei`, `evm_trades.l1_fee_wei` (`migrations/20261123200001_evm_l1_fee.sql:10-14`), summed in positions (`st-db/src/repo_evm_positions.rs:139-161`). **Not in ClickHouse, not read by the indexer.** Robinhood and BNB rows store 0 | |
| RPC rate limit | No client-side limiter. `ST_EVM_RPC_MAX_RPS` does not exist on `origin/Base` (zero hits). Only reaction to 429. k8s forces `getlogs` range 10 | `ix/retry.rs`, `evm-lane.yaml:333` |
| RPC load shape | One `eth_getBlockByNumber` per block with logs for timestamps (`ix/block_time.rs:24`); pool lane fetches full blocks with transactions, 8 at a time (`P:104,2519-2530`); holder catch-up `eth_getLogs` per 100 addresses (`config.rs:308`). At the repo's 5 blocks/s (ESTIMATE) this is a steady paid-RPC stream | |
| Liveness probe | The indexer container has none: the Deployment block `evm-lane.yaml:273-348` has no `livenessProbe` or `readinessProbe`. Only `evm-api` has `/healthz` probes (`:417-422`). A stuck indexer is never restarted | |
| Live publish | Redis `PUBLISH`, no commit wait, from in-memory state at stage time (good, L13). But no pending-trader marker, no post-commit reconcile, no reorg correction, dropped frames not replayed | `ix/publisher.rs:32,63-65` |
| CI | `pulse-evm-clickhouse` runs DDL acceptance on migration changes only. No test runs the writer against ClickHouse with a retry, crash or reorg (L14) | `.github/workflows/pulse-evm-clickhouse.yml:6-12` |
| Metrics | None. No Prometheus in the crate (`grep` empty). Counters are log lines only | |

---

## 6. D1 to D13 status on Base

D1 to D13 describe the new Robinhood fold (`evm-fold`, `foldv3`). Base does not have that code; it has the older indexer. For each defect: does the same failure exist here, in what form.

| D | Robinhood defect | Base status | Evidence |
|---|---|---|---|
| D1 | Dedup window missing on 5 tables | **Still present, wider.** 8 applied tables lack the window; no table receives a token at all | `CURRENT_SCHEMA_AUDIT.md` B-SCH-05; no token anywhere |
| D2 | Crash between two inserts loses launch rows | **Changed, partly present.** No `token_events`. The launch fact is the `tokens` row, written before the trades and rewritten on re-walk; the watermark is held while the dimension write is refused (`ix/indexer.rs:3938-3979`). Pool lane writes `tokens` before `trades` on purpose (`P:2655`). Residual: the pool lane skips swaps of unknown pools and moves on (B-IDX-12), which loses events, not just rows | |
| D3 | Sequential replay writes zero hashes, cannot hand over | **Changed, worse.** There is no replay path and no hash in `watermark`; `lane_cursors.block_hash` is `""`. A hand-over from any bulk load has no hash to check | `W:2030-2085`, `P:1937` |
| D4 | Reorg handling is detect-and-halt only | **Still present, worse.** Not even detection. Nothing is halted, repaired or tombstoned | B-IDX-03 |
| D5 | Halt does not hold on Kubernetes (liveness restart loop) | **Changed.** No halt exists. The opposite problem: the indexer pod has no probe, so a hung process stays up (B-IDX-15). `evm-api` probes `/healthz` (`evm-lane.yaml:417-422`) | |
| D6 | Receipt fields fabricated by default | **Not present.** The indexer stores no receipts or raw transactions. But L10 is violated the other way: nothing raw is kept (B-SCH-12) | |
| D7 | No second idempotency guard on restart | **Changed.** A guard exists: the boot seed reads every `trades` key above the watermark and exits 4 on failure (`bin/evm_indexer.rs:388-398`, `W:1361-1380`). It covers the main lane only, and its query does not match the sort key (B-SCH-02). Pool lane probes storage per range instead | |
| D8 | Any error reloads the whole registry, fixed 2 s, no retry limit | **Changed.** The registry is seeded once with a limit (`ST_EVM_SEED_TOKENS` default 5,000, `bin/evm_indexer.rs:103`); a failed commit keeps its buffer. No reload loop, but tokens beyond the seed are learned late (B-IDX-16). Background loops are supervised with a 1 to 60 s backoff (`ix/supervise.rs:21-26`) | |
| D9 | Registry memory unbounded | **Changed.** Bounded by caps: pool book 16,384 (`P:102`), listed tokens 65,536 (`P:112`), metadata retry 16,384 (`P:116`), tracked holders 500. Caps were sized for Robinhood's about 250 new pools a day (`P:101`); the repo counts 3,890 v4 `Initialize` in 432,000 Base blocks (`evm-chains.md:182`, MEASURED by the repo). The pool book would turn over in about 4 days | |
| D10 | Hash ring filled, never read | **Not present.** No ring | |
| D11 | No single-writer guard in the binary | **Still present.** `replicas: 1` and `strategy: Recreate` only (`evm-lane.yaml:243-245`). Two writers write `trades` inside one process with two different dedup rules (RAM key vs storage probe). `migrate.sh` scales the Deployment to 0 for the view pass | |
| D12 | No metrics | **Still present.** No metrics at all; `unknown_pool` and `decode_failed` are log counters (`P:773-808`) | |
| D13 | Checkpoint TTL 30 days | **Not present** (`watermark` has no TTL). But without a row the cold start is head minus 20,000 blocks (`bin/evm_indexer.rs:365`, `evm-lane.yaml:314`), about 67 minutes at 5 blocks/s (ESTIMATE), leaving a silent gap | |

---

## 7. Defects

| ID | Sev | Defect | Evidence |
|---|---|---|---|
| B-IDX-01 | critical | **Base is an instance of the Robinhood indexer.** Same binary, same database `pulse_evm`, same ClickHouse pod, same manifest, same checkpoint tables, same Postgres trading tables. Default chain is `robinhood` | section 2 |
| B-IDX-02 | critical | **No insert deduplication token on any insert.** Idempotence is a RAM set (`(block_number, log_index)`) plus a read-before-write probe, and the views fold every retried block again. An ambiguous commit (server committed, client saw an error) re-inserts the same rows | `W:1306,1403`, `W:2227`, section 4 |
| B-IDX-03 | critical | **No reorg handling.** No hash check, no retraction, no tombstone, `is_deleted` always 0, socket rows in the safe zone never removed. With safe depth 8 (about 1.6 s if blocks are 0.2 s, ESTIMATE) and L2 unsafe blocks, a replaced block leaves orphan trades in `trades` and in the views | `ix/indexer.rs:1240,3578-3586`, `ix/config.rs:265` |
| B-IDX-04 | high | **Dedup key excludes the transaction.** The RAM set keys `(block_number, log_index)`. After a reorg, a canonical log at the same position as an orphan row is refused at `stage` (`W:1306-1325`) and never written | `W:1166-1181,1306-1325` |
| B-IDX-05 | high | **Checkpoints carry no real hash and nothing checks one on restart.** `watermark` has no hash column; `lane_cursors.block_hash` is `""` | `W:2030-2085`, `P:1937`, `M/0051:293` |
| B-IDX-06 | critical | **Most Base venues are not decoded.** Only v4 pools and Flap are indexed. No v2, v3, Aerodrome, Slipstream, Virtuals, Flaunch, Balancer. A hook not in the 22-row table gets `unknown` | section 3 |
| B-IDX-07 | critical | **Pool trades stored with unknown decimals, so they vanish from derived data.** `decimals_known = 0` always; `quote_decimals_known = 1` only for native ETH; Base quotes are WETH and USDC | `P:1119-1142`, `R:290-294`, `M/0059` |
| B-IDX-08 | high | **Trader rule is wrong or inconsistent.** Pools: `tx.from` (a bundler or router in 34 of 46 Doppler launches on Robinhood, `P:500-502`; Base has ERC-4337 bundlers and smart wallets, ESTIMATE). Flap: router stored as trader and pinned by a test (`ix/indexer.rs:8285`). Cohorts (sniper, bundler, insider) use this trader | `P:2584`, `ix/venues/flap.rs:168-176` |
| B-IDX-09 | high | **Dollars not stored; Base has no on-chain price source.** `value_usd_e6` and `quote_usd_e6` are 0 in every row. `onchain_quotes` runs on Robinhood only; Base WETH is `NoFeed`; ETH comes from Coinbase spot at read time. No per-minute price book, no historic dollar value | `row.rs:168-170`, `P:1143-1145`, `ix/verified_quotes.rs` (`BASE_QUOTE_ASSETS`), `ix/quote_usd.rs:352` |
| B-IDX-10 | medium | **L1 fee is not in ClickHouse.** The indexer reads no receipts, stores no gas, gas price or `l1Fee` per trade. Only Postgres trading rows carry `l1_fee_wei` | `migrations/20261123200001_evm_l1_fee.sql`, `st-api/src/hood/rpc.rs:529-546` |
| B-IDX-11 | high | **Verified quote table is three assets.** ETH, WETH, USDC. A pool quoted in cbBTC, USDT, ZORA, a creator coin or any other token goes to `trades_secondary` (reason `no_quote` or `other_quote`), which no reader uses, or is sided on the launch token with quote decimals unknown | `ix/verified_quotes.rs` `BASE_QUOTE_ASSETS`, `P:1044-1056,1117-1121`, no `trades_secondary` reader |
| B-IDX-12 | high | **Swaps of unknown pools are skipped and the cursor moves.** The code says so: "rows skipped, cursor moves (hold and alert are a later PR)". Also a swap whose tx is missing from the fetched block is skipped. Both only counted in a log line | `P:2570-2593,2622-2627` |
| B-IDX-13 | high | **No RPC rate limiter.** No `ST_EVM_RPC_MAX_RPS`. Reactive 429 backoff only. Pool lane fetches full blocks (with transactions), 8 in flight, per block with swaps; one header call per block. At about 5 blocks/s (ESTIMATE) this can exhaust a paid plan or be throttled into gaps | `ix/retry.rs:39-57`, `P:104,2519`, `ix/block_time.rs:24` |
| B-IDX-14 | medium | **Hook cuts are not accounted in indexed swaps.** Raw v4 `Swap` amounts are stored; `fee_raw = 0, fee_known = 0` on every pool row. Clanker v5 and o1 tax hooks, and Doppler and Zora fee hooks, move value outside the `Swap` amounts. The trading side accounts for them exactly (`core/v4_fill.rs`, commit `b0647825d0`); the indexer never calls it. Price and volume may be off by the hook cut (ESTIMATE; verify with the fixtures in `core/tests/fixtures/router_v4_base`) | `P:1137-1138`, grep `v4_fill` in `ix/` empty |
| B-IDX-15 | high | **No liveness or readiness probe on the indexer pod.** A hung indexer is not restarted and not marked unready. (Robinhood lesson L16 asks for `/livez`, independent of head distance.) | `evm-lane.yaml:273-348` |
| B-IDX-16 | medium | **Registry and pool caps are Robinhood-sized.** Seed 5,000 tokens, pool book 16,384, holders 500. A graduation or launch for a token outside the seed is learned late; Base has about 3,890 new v4 pools a day (MEASURED by the repo). The holder ledger covers the newest 500 tokens only | `bin/evm_indexer.rs:103`, `P:102,112`, `config.rs:272` |
| B-IDX-17 | high | **Cold start and history.** With no watermark the walk starts 20,000 blocks behind head, history backfill is off (`ST_EVM_BACKFILL=0`), the pool-lane walk starts at block 0 with 1,000,000-block spans. There is no raw archive and no replay. Anything before the cold floor and not walked is missing | `bin/evm_indexer.rs:365`, `evm-lane.yaml:314,328`, `P:94,98` |
| B-IDX-18 | medium | **Block-time constants unverified.** Repo says Base is 0.2 s a block; the sniper window (10 blocks), safe depth (8) and every "seconds" figure derive from it. PROMPT says about 2 s. If blocks are 2 s the sniper window is 20 s and safe depth 16 s. Must be MEASURED | `ix/config.rs:226-262`, `evm-chains.md:67` |
| B-IDX-19 | medium | **Many small inserts feed insert-time views.** The socket fast path flushes once per burst (`ix/bin/evm_indexer.rs:1350`); each insert block runs the 3 views (if created). No `async_insert`, no batching floor. At Base volume this means many small parts in `trades` and each view target (ESTIMATE; measure part counts in phase 2) | `W:1403`, `ix/bin/evm_indexer.rs:1350` |
| B-IDX-20 | medium | **Two writers, two dedup rules, one table.** The main lane (Flap) and the pool lane both insert into `trades`; the pool lane's probe cannot see rows staged but not yet flushed by the main lane, and the main lane's RAM set cannot see pool-lane rows. Disjoint logs hide this today; any shared log (a venue added to both) would double | `W:2211-2246`, `W:1306` |
| B-IDX-21 | medium | **Tests do not cover the failure modes.** CI runs DDL acceptance only. No test drives the writer against real ClickHouse with a failed ack, a crash mid-span, a reorg or a window change. Unit tests use fakes (`pool_lane/tests.rs` drives `LaneStore` fakes) | `.github/workflows/pulse-evm-clickhouse.yml`, `ix/pool_lane/tests.rs` |
| B-IDX-22 | low | **Postgres trading tables are shared across chains** and Base trading is kill-switched by one column `base_trading_paused`. Fine for trading, but it means "Base is its own project" needs a decision about Postgres too | `migrations/20261123100001_evm_trading_chains.sql` |

Counts: critical 5 (B-IDX-01, 02, 03, 06, 07), high 9 (04, 05, 08, 09, 11, 12, 13, 15, 17), medium 7 (10, 14, 16, 18, 19, 20, 21), low 1 (22).

---

## 8. What Base added on top of the Robinhood design

| Added | Where | Assessment |
|---|---|---|
| Chain profile, per-chain venue tables, `ST_EVM_CHAIN` and id check | `core/chain.rs`, `ix/config.rs:210-262`, `ix/venues/mod.rs:81-122` | Useful and reusable as a library idea. Does not isolate data |
| Base launch proofs (Zora, Clanker v4/v5, o1, Doppler) naming pools and registering launches | `core/base_launch.rs`, `core/abi/{zora,clanker,rwa_launchpad}.rs`, `ix/pool_lane.rs:500-700`, `ix/indexer/pool_launch.rs` | Good decoder knowledge; reusable. Fixtures in `core/tests/fixtures/base_launch` and `router_v4_base` are real-chain vectors |
| Verified quotes ETH, WETH, USDC | `ix/verified_quotes.rs` | Too small (B-IDX-11) |
| Coinbase spot for native USD | `ix/quote_usd.rs` | Read-time only (B-IDX-09) |
| Trading on Base: router, quoter, Permit2, per-family gas caps, hook-cut fills, L1 fee | `core/chain.rs:293-327`, `core/v4_fill.rs`, `st-evm-exec/**`, `st-api/src/hood/**`, Postgres migrations | Trading path, outside this audit except the L1 fee and hook-cut knowledge, which the indexer lacks |
| Base fork sell skips a covered ERC-20 approval (Doppler grants Permit2 MAX) | `st-evm-exec/src/tests_fork_base.rs` (HEAD `281b81d25a`) | Trading only |
| k8s | one comment pair in `evm-lane.yaml:286-289,377-380` | No Base deployment exists |
