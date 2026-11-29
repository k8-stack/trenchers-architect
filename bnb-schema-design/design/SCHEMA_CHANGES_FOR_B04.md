# Schema changes for task B04

**Purpose.** The exact list of changes an implementation task must make so that `migrations/clickhouse-bnb/0001_init.sql` and the code that reads and writes it match `PHYSICAL_SCHEMA_DESIGN.md`: the DDL changes, the final DDL itself, the code constants and row structs that move with it, and the `read_v3.rs` statements to change.

**Summary.** Rewrite `0001_init.sql` as the final `CREATE`s in section 5 (25 tables, 7 views, no `ALTER`s: nothing is applied); keep `0002_bnb_quote_seed.sql`; make 12 DDL changes against the current file (section 2), update 8 code areas (section 3) and 9 statements of `read_v3.rs` (section 4). The DDL in section 5 was executed twice, without error, on ClickHouse 25.3.8 (database `bnb_scratch` on the test cluster) and the views were exercised with data.

**Status.** COMPLETE for B04's input. The DDL is NOT applied to `bnb`; the Rust changes are specified, not written (docs only).

**Owner session.** bnb-schema phase 3+4 design agent.

**Last updated.** 2026-11-25.

**Sources.** `migrations/clickhouse-bnb/0001_init.sql` (1,287 lines) and `0002_bnb_quote_seed.sql` on `origin/feat/bnb-v3` tip `9a8efcda7a`; `crates/st-indexerd-evm/src/foldv3/{rows,profile,config,commit,fetch,state,enrich}.rs`, `read_v3.rs`; `design/PHYSICAL_SCHEMA_DESIGN.md`, `design/QUERY_DESIGN.md`; test cluster checks (section 6).

**Open questions.** (1) Does any server outside the CI service container already hold `bnb` from `0001`? On the test cluster: no (MEASURED, `SHOW DATABASES`, 2026-11-25); production was not readable (INF-07). If one does, use `0003` instead of rewriting (section 1). (2) The `bnb_raw` DDL waits for the archive inventory (D4).

**Next actions.** B04 applies sections 1 to 5 and runs section 6. The benchmark task then runs `QUERY_DESIGN.md` section 7.

Labels: MEASURED, CODE as elsewhere.

---

## 1. Rewrite or add? (decision D-S35)

| Fact | Evidence | Consequence |
|---|---|---|
| No server holds `bnb`, `bnb_raw` or `bnb_scratch` | MEASURED: `SHOW DATABASES` on `clickhouse-evm-0`, 2026-11-25 (before this work created `bnb_scratch`) | The init file never ran on a persistent server |
| The CI gate (`bnb-fold-clickhouse.yml`, B02) applies the file to a throwaway service container | B02 status | Rewriting breaks no state |
| The Robinhood rule "never edit an applied file" | `0001_init.sql` header | Applies only once a persistent server has it |

So: **rewrite `0001_init.sql`** (final `CREATE`s, no `ALTER`s) and keep `0002_bnb_quote_seed.sql` unchanged. If B04 finds a persistent server that applied `0001`, do not rewrite: ship section 2 as `0003_design.sql` (the `ALTER`s listed there, each re-runnable), and rebuild the tables whose partition changes (`trades`, `candles_1m`, `ingest_log`) with `CREATE ... AS`, `INSERT SELECT`, `EXCHANGE TABLES`.

---

## 2. DDL changes against the current `0001_init.sql`

"Current" means the file's `CREATE`s plus the `ALTER`s it folds in from Robinhood 0002 to 0011.

| # | Object | Current | New | Why |
|---|---|---|---|---|
| C-01 | File shape | 1,287 lines: 24 `CREATE TABLE`s, then `ALTER ... ADD COLUMN`, `MODIFY SETTING`, `MODIFY QUERY`, `MODIFY TTL` / `REMOVE TTL`, two backfill `INSERT`s | final `CREATE`s only (section 5); no `MODIFY TTL`/`REMOVE TTL` pair, no backfill `INSERT` | nothing to back-fill; shorter, re-runnable |
| C-02 | Every written table (23 of 25; not `quote_assets`, `archive_exports`) | `non_replicated_deduplication_window = 10000` (set by `ALTER`) | `= 20000` in the `CREATE` | 12.5 h horizon at 5-block windows (D-S20) |
| C-03 | `blocks` | no millisecond part | `+ block_ms UInt16 DEFAULT 0 CODEC(T64, ZSTD(1))`, `+ block_ms_known UInt8 DEFAULT 0 CODEC(ZSTD(1))`, appended last | CEN-08, CEN-10 (D-S13) |
| C-04 | `trades` | `PARTITION BY toYYYYMM(block_time)` | `PARTITION BY toStartOfQuarter(block_time)` | D-S16; MEASURED (synthetic) 33 against 95 parts |
| C-05 | `trades.market_kind` | `Enum8('curve'=1,'portal'=2,'v4'=4,'v3'=3,'v2'=5)` | `+ 'infinity_cl'=6, 'infinity_bin'=7` | Pancake Infinity venues (D-S27) |
| C-06 | `candles_1m` | `PARTITION BY toYYYYMM(bucket)` | `PARTITION BY toStartOfQuarter(bucket)` | same floor reason as `trades` |
| C-07 | `pools.kind`, `pools_by_token.kind` | `Enum8('v2'=2,'v3'=3,'v4'=4)` | `+ 'infinity_cl'=5, 'infinity_bin'=6` | same |
| C-08 | `token_state.liquidity_market_kind`, `token_board.liquidity_market_kind` | `Enum8('none'=0,'curve'=1,'portal'=2,'v3'=3,'v4'=4,'v2'=5)` | `+ 'infinity_cl'=6, 'infinity_bin'=7` | same; the two tables must keep identical columns because `token_board_mv` is `SELECT *` |
| C-09 | `token_meta` | no launch position | `+ launch_block UInt64 DEFAULT 0`, `+ launch_log_index UInt32 DEFAULT 0` (last columns) | feeds `token_search` ranking (D-S26, D-S36) |
| C-10 | `token_search`, `token_search_mv` | do not exist | new table `ReplacingMergeTree(ver)` `ORDER BY (key, kind, token)` granule 256, and the `ARRAY JOIN` view (section 5) | search at 15 to 30 M tokens |
| C-11 | `ingest_log` | unpartitioned; TTL 14 days at `CREATE`, removed by 0011 | `PARTITION BY intDiv(window_start, 10000000)`, created with no TTL | 168 M rows a year need a droppable unit (D-S28) |
| C-12 | `checkpoints` | TTL 30 days at `CREATE`, removed by 0002 | created with no TTL | a TTL lost a checkpoint (D13) |

Unchanged on purpose: `l1_block_number` and `base_fee_wei` on `blocks` (always 0; dropping touches nine code files for no compressed byte, D-S27), the unused enum values `tokenized_stock` and `listed`, `raw_logs.tx_hash`, every `ORDER BY` and granule, all codecs, `token_board` TTL, `blocks.hash` TTL.

---

## 3. Code that moves with the DDL (B04 and the tasks after it)

Paths under `crates/st-indexerd-evm/src/foldv3/` unless stated. Line numbers are on `origin/feat/bnb-v3` tip `9a8efcda7a`.

| Area | Where | Change |
|---|---|---|
| Block row | `rows.rs:121-170` (`BlockRow`, `COLUMNS`, `encode`) | add `block_ms: u16`, `block_ms_known: u8` after `total_log_count_known`; extend `COLUMNS` and `encode` in the same order |
| Block row constructors | `fetch.rs:150-151` (parse header; set `block_ms = milliTimestamp % 1000`, `block_ms_known = 1`, assert `milliTimestamp / 1000 == timestamp`), `backfill.rs:411`, `fold.rs:3479,5211,6477`, `replay.rs:276`, `run.rs:2271`, `rows.rs:845`; test insert in `tests/fold_clickhouse_bnb.rs:242` | set `block_ms: 0, block_ms_known: 0` where the header is not read |
| Enums | `rows.rs:106-110` | add `MARKET_INFINITY_CL = 6`, `MARKET_INFINITY_BIN = 7`; pool kind and liquidity market kind constants get the matching values |
| Token meta | `enrich.rs` (`ChStore::write`, `meta_row_of`) | write `launch_block`, `launch_log_index` from the `tokens` row the worker already selects; `META_SELECT` (read API) unchanged |
| Chain profile | `profile.rs` BNB profile; `config.rs:8` `DEFAULT_WINDOW`, `:10` `DEFAULT_COMMIT_DEPTH`, `:12` `COLD_LOOKBACK`, `:14` `HEALTH_MAX_LAG`; `ws.rs:35` socket silence | profile fields: `block_time_ms_hint 450`, `safe_depth 4`, `window_blocks 5`, `health_max_lag 140`, `cold_lookback 450`, `socket_silence_secs 5`; Robinhood keeps 100, 8, 20, 600, 2000, 15 |
| Selection and raw rows | `select.rs` (`SELECTION_VERSION`), `fetch.rs`, `commit.rs` | selection list of `PHYSICAL_SCHEMA_DESIGN.md` 4.9 (bump `SELECTION_VERSION`); write `raw_transactions` only for transactions with a kept non-Transfer log; `blocks.log_count` = rows kept in `raw_logs`, `total_log_count` = all logs; `input` only for launch and pool-creation transactions; skip Transfers of verified quote assets in `balances` |
| Registry | `fold.rs` `load_boot` | replace whole-table K7 and K8 reads by the hot set (QUERY_DESIGN K7, K8) and add the per-window batched reads K11 and K12 with a 24 h negative cache |
| Harness | `tests/fold_clickhouse_bnb.rs`, `.github/workflows/bnb-fold-clickhouse.yml`, `scripts/ci/hood-fold-verdict.py` floors | table list gains `token_search` (view target, written by `token_meta`'s insert); new tests in section 6; floors raised by the number of new tests; the R3-1 guard test must run with window size 5 (REF-01) |

Not in B04: scripts that export or load archive folders (`scripts/hood/export_folder.sh:117-118`, `load_archive_folder.sh:124` name `base_fee_wei` and `l1_block_number`, which stay), the `bnb_raw` DDL, the k8s manifests (env `ST_EVM_FOLD_WINDOW`, `ST_EVM_FOLD_COMMIT_DEPTH`).

---

## 4. Statements of `read_v3.rs` to change

| Statement | Function and line | Change | Why |
|---|---|---|---|
| S1 search | `search_sql` (`read_v3.rs:1013`) | rewrite on `token_search` (QUERY_DESIGN S1); the API requires a prefix of 3 characters or more; names, symbols, images come from `meta_sql`, facts from `search_facts_sql` | D-S26, D-S32 |
| TP1a tape window | `tape_sql` (`:2345`) | add `block_time >= toDateTime(from)` when a window is given; the caller tries 1 day, 30 days, none | D-S30 |
| EB1a early buyers | `early_buyers_sql` (`:920`) | accept an optional `[from, to)` window (launch time to launch time + 1 day, then 30 days, then none) | D-S30; MEASURED (synthetic) 185,856 to 4,096 rows |
| F1 fee percent | the statement behind the header fee (QUERY_DESIGN F1) | add `AND block_time >= from` with the same widening | same |
| HO1 custodians | `chain_custodians` (`:808-820`) | read the list from the chain profile: BNB Uniswap v4 `PoolManager`, Pancake Infinity managers, Flap portal; today it returns Robinhood's `POOL_MANAGER` and Flap `PORTAL` | DES-19, B06-01 |
| Native symbol | `NATIVE_SYMBOL` use in holders and traders | from the profile (`BNB`) | B06-01 |
| Quote assets comment | `QUOTE_ASSETS_SQL` (`:779`) | comment names migration 0005 (Robinhood); BNB seed is `0002_bnb_quote_seed.sql` | accuracy |
| P2 pools of a token | trading path `st-api` `adapters.rs` (`POOLS_OF_TOKEN_SQL`) and `bnb_sql` | read `pools_by_token`, all kinds, `LIMIT 200`, no pool-count refusal | REF-07, QRY-10 |
| Boot reads | `fold.rs` `load_boot` K7, K8, K9 | hot-set tokens and pools; rates bounded to 7 days | D-S25, D-S34 |

Unchanged: `board_sql`, `meta_sql`, `identity_sql`, `state_sql`, `windows_sql`, `holders_sql` (apart from custodians), `trader_stats_sql`, `top_traders_sql`, `cohorts_sql`, `balances_sql`, `creator_tokens_sql`, `creator_total_sql`, `states_sql`, `search_facts_sql`, `candles_sql`, `marks_sql`, `CHECKPOINT_SQL`, `RATES_SQL`.

---

## 5. The final DDL (`migrations/clickhouse-bnb/0001_init.sql`)

Generated and executed twice in a row on ClickHouse 25.3.8.10042 with the database renamed to `bnb_scratch`: both runs succeeded. Tables: 25. Views: 7. `CREATE DATABASE bnb_raw` stays; no `bnb_raw` table is created (D-S23).

```sql
-- BNB Chain (56) ClickHouse schema, version 1 (task B04 design, final CREATEs).
-- Replaces migrations/clickhouse-bnb/0001_init.sql (a concatenation of the
-- Robinhood files 0001 to 0011). Nothing was applied anywhere when this was
-- written (MEASURED 2026-11-25: SHOW DATABASES on ft-1 has no bnb, bnb_raw or
-- bnb_scratch), so the file is rewritten and not followed by ALTERs.
-- Every statement can be run again (IF NOT EXISTS). Design: design/PHYSICAL_SCHEMA_DESIGN.md.
-- 0 in a *_known column, a zero address, or a zero amount with a flag means NOT KNOWN.

CREATE DATABASE IF NOT EXISTS bnb;
CREATE DATABASE IF NOT EXISTS bnb_raw;

-- 1 Raw: blocks (one row per block, forever; the hash expires after 90 days)
CREATE TABLE IF NOT EXISTS bnb.blocks
(
    `number` UInt64 CODEC(Delta, ZSTD(1)),
    `block_time` DateTime CODEC(DoubleDelta, ZSTD(1)),
    `hash` FixedString(32) CODEC(ZSTD(1)) TTL block_time + INTERVAL 90 DAY,
    `tx_count` UInt16 CODEC(T64, ZSTD(1)),
    `log_count` UInt32 CODEC(T64, ZSTD(1)),
    `gas_used` UInt64 CODEC(T64, ZSTD(1)),
    `base_fee_wei` UInt64 CODEC(T64, ZSTD(1)),
    `l1_block_number` UInt64 CODEC(Delta, ZSTD(1)),
    `gas_limit` UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    `total_log_count` UInt32 DEFAULT 0 CODEC(T64, ZSTD(1)),
    `total_log_count_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    `block_ms` UInt16 DEFAULT 0 CODEC(T64, ZSTD(1)),
    `block_ms_known` UInt8 DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(block_time)
PRIMARY KEY number
ORDER BY number
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 1 Raw (hot tail): raw_transactions (only transactions that hold a kept non-Transfer log)
CREATE TABLE IF NOT EXISTS bnb.raw_transactions
(
    `block_number` UInt64 CODEC(Delta, ZSTD(1)),
    `tx_index` UInt32 CODEC(T64, ZSTD(1)),
    `tx_hash` FixedString(32) CODEC(NONE),
    `from_addr` FixedString(20) CODEC(ZSTD(1)),
    `to_addr` FixedString(20) CODEC(ZSTD(1)),
    `value_wei` UInt256 CODEC(ZSTD(1)),
    `nonce` UInt64 CODEC(T64, ZSTD(1)),
    `gas_limit` UInt64 CODEC(T64, ZSTD(1)),
    `gas_used` UInt64 CODEC(T64, ZSTD(1)),
    `effective_gas_price` UInt64 CODEC(T64, ZSTD(1)),
    `status` UInt8 CODEC(ZSTD(1)),
    `tx_type` UInt8 CODEC(ZSTD(1)),
    `sighash` FixedString(4) CODEC(ZSTD(1)),
    `contract_address` FixedString(20) CODEC(ZSTD(1)),
    `receipt_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    `input` String DEFAULT '' CODEC(ZSTD(3)),
    `input_known` UInt8 DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY intDiv(block_number, 1000000)
PRIMARY KEY (block_number, tx_index)
ORDER BY (block_number, tx_index)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 1 Raw (hot tail): raw_logs (only logs the decoders select: see the selection list)
CREATE TABLE IF NOT EXISTS bnb.raw_logs
(
    `block_number` UInt64 CODEC(Delta, ZSTD(1)),
    `log_index` UInt32 CODEC(T64, ZSTD(1)),
    `tx_index` UInt32 CODEC(T64, ZSTD(1)),
    `tx_hash` FixedString(32) CODEC(ZSTD(1)),
    `address` FixedString(20) CODEC(ZSTD(1)),
    `n_topics` UInt8 CODEC(ZSTD(1)),
    `topic0` FixedString(32) CODEC(ZSTD(1)),
    `topic1` FixedString(32) CODEC(ZSTD(1)),
    `topic2` FixedString(32) CODEC(ZSTD(1)),
    `topic3` FixedString(32) CODEC(ZSTD(1)),
    `data` String CODEC(ZSTD(3))
)
ENGINE = MergeTree
PARTITION BY intDiv(block_number, 1000000)
PRIMARY KEY (block_number, log_index)
ORDER BY (block_number, log_index)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 2 Registry: tokens (immutable chain facts, one writer: the fold)
CREATE TABLE IF NOT EXISTS bnb.tokens
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `launch_block` UInt64 CODEC(T64, ZSTD(1)),
    `launch_log_index` UInt32 CODEC(T64, ZSTD(1)),
    `launch_time` DateTime CODEC(ZSTD(1)),
    `launch_tx` FixedString(32) CODEC(NONE),
    `creator` FixedString(20) CODEC(ZSTD(1)),
    `launch_tx_from` FixedString(20) CODEC(ZSTD(1)),
    `launchpad` LowCardinality(String) CODEC(ZSTD(1)),
    `asset_kind` Enum8('launchpad_token' = 1, 'pool_token' = 2, 'tokenized_stock' = 3) CODEC(ZSTD(1)),
    `launch_kind` Enum8('curve' = 1, 'pool' = 2, 'first_pool' = 3, 'listed' = 4) CODEC(ZSTD(1)),
    `curve` FixedString(20) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `graduation_threshold_raw` UInt256 CODEC(ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY token
ORDER BY token
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 2 Registry (derived copy of tokens): tokens_by_creator
CREATE TABLE IF NOT EXISTS bnb.tokens_by_creator
(
    `creator` FixedString(20) CODEC(ZSTD(1)),
    `launch_block` UInt64 CODEC(T64, ZSTD(1)),
    `token` FixedString(20) CODEC(ZSTD(1)),
    `launchpad` LowCardinality(String) CODEC(ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1)),
    `launch_time` DateTime DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY (creator, launch_block, token)
ORDER BY (creator, launch_block, token)
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 2 Registry: token_meta (RPC facts, one writer: the enrichment worker)
CREATE TABLE IF NOT EXISTS bnb.token_meta
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `decimals` UInt8 CODEC(ZSTD(1)),
    `decimals_known` UInt8 CODEC(ZSTD(1)),
    `name` String CODEC(ZSTD(1)),
    `symbol` String CODEC(ZSTD(1)),
    `symbol_lc` String MATERIALIZED lower(symbol) CODEC(ZSTD(1)),
    `name_lc` String MATERIALIZED lower(name) CODEC(ZSTD(1)),
    `total_supply_raw` UInt256 CODEC(ZSTD(1)),
    `supply_known` UInt8 CODEC(ZSTD(1)),
    `image_uri` String CODEC(ZSTD(1)),
    `image_key` String CODEC(ZSTD(1)),
    `description` String CODEC(ZSTD(3)),
    `socials` Array(String) CODEC(ZSTD(1)),
    `curve_virtual_quote_raw` UInt256 CODEC(ZSTD(1)),
    `curve_initial_token_raw` UInt256 CODEC(ZSTD(1)),
    `curve_reserves_known` UInt8 CODEC(ZSTD(1)),
    `complete` UInt8 CODEC(ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1)),
    `enrich_state` Enum8('settled' = 0, 'retry' = 1, 'gave_up' = 2, 'curve_retry' = 3, 'curve_gave_up' = 4) DEFAULT 'settled' CODEC(ZSTD(1)),
    `enrich_attempts` UInt16 DEFAULT 0 CODEC(ZSTD(1)),
    `enrich_next_try_at` DateTime DEFAULT 0 CODEC(ZSTD(1)),
    `launch_block` UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    `launch_log_index` UInt32 DEFAULT 0 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY token
ORDER BY token
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 2 Registry (derived copy of token_meta): token_search, two rows per token (symbol, name)
CREATE TABLE IF NOT EXISTS bnb.token_search
(
    `key` String CODEC(ZSTD(1)),
    `kind` Enum8('symbol' = 1, 'name' = 2) CODEC(ZSTD(1)),
    `token` FixedString(20) CODEC(ZSTD(1)),
    `launch_block` UInt64 CODEC(T64, ZSTD(1)),
    `launch_log_index` UInt32 CODEC(T64, ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY (key, kind, token)
ORDER BY (key, kind, token)
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 2 Registry: pools (v2 and v3 pools by address, v4 and Infinity pools by pool id)
CREATE TABLE IF NOT EXISTS bnb.pools
(
    `pool_id` FixedString(32) CODEC(NONE),
    `kind` Enum8('v2' = 2, 'v3' = 3, 'v4' = 4, 'infinity_cl' = 5, 'infinity_bin' = 6) CODEC(ZSTD(1)),
    `currency0` FixedString(20) CODEC(ZSTD(1)),
    `currency1` FixedString(20) CODEC(ZSTD(1)),
    `fee` UInt32 CODEC(ZSTD(1)),
    `tick_spacing` Int32 CODEC(ZSTD(1)),
    `hooks` FixedString(20) CODEC(ZSTD(1)),
    `token` FixedString(20) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `venue` LowCardinality(String) CODEC(ZSTD(1)),
    `init_block` UInt64 CODEC(T64, ZSTD(1)),
    `init_log_index` UInt32 CODEC(T64, ZSTD(1)),
    `init_time` DateTime CODEC(ZSTD(1)),
    `init_tx` FixedString(32) CODEC(NONE),
    `sqrt_price_x96_init` UInt256 CODEC(ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY pool_id
ORDER BY pool_id
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 2 Registry (derived copy of pools): pools_by_token
CREATE TABLE IF NOT EXISTS bnb.pools_by_token
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `pool_id` FixedString(32) CODEC(NONE),
    `kind` Enum8('v2' = 2, 'v3' = 3, 'v4' = 4, 'infinity_cl' = 5, 'infinity_bin' = 6) CODEC(ZSTD(1)),
    `currency0` FixedString(20) CODEC(ZSTD(1)),
    `currency1` FixedString(20) CODEC(ZSTD(1)),
    `fee` UInt32 CODEC(ZSTD(1)),
    `tick_spacing` Int32 CODEC(ZSTD(1)),
    `hooks` FixedString(20) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `venue` LowCardinality(String) CODEC(ZSTD(1)),
    `init_block` UInt64 CODEC(T64, ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY (token, pool_id)
ORDER BY (token, pool_id)
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 2 Registry: quote_assets (verified quote assets; seeded by 0002; no insert token: seed guard)
CREATE TABLE IF NOT EXISTS bnb.quote_assets
(
    `address` FixedString(20) CODEC(ZSTD(1)),
    `symbol` String CODEC(ZSTD(1)),
    `name` String CODEC(ZSTD(1)),
    `decimals` UInt8 CODEC(ZSTD(1)),
    `usd_method` Enum8('none' = 0, 'peg' = 1, 'onchain' = 2) CODEC(ZSTD(1)),
    `asset_class` Enum8('native' = 1, 'wrapped_native' = 2, 'stable' = 3, 'crypto' = 4, 'tokenized_stock' = 5) CODEC(ZSTD(1)),
    `quote_priority` UInt8 CODEC(ZSTD(1)),
    `ver` UInt64 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY address
ORDER BY address
SETTINGS index_granularity = 8192;

-- 3 Events: trades (one row per swap that has a non-quote side; sorted by the key the reads filter on)
CREATE TABLE IF NOT EXISTS bnb.trades
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `block_number` UInt64 CODEC(Delta, ZSTD(1)),
    `log_index` UInt32 CODEC(T64, ZSTD(1)),
    `block_time` DateTime CODEC(Delta, ZSTD(1)),
    `tx_hash` FixedString(32) CODEC(NONE),
    `side` Enum8('buy' = 1, 'sell' = 2) CODEC(ZSTD(1)),
    `trader` FixedString(20) CODEC(ZSTD(1)),
    `tx_from` FixedString(20) CODEC(ZSTD(1)),
    `market` FixedString(32) CODEC(ZSTD(1)),
    `market_kind` Enum8('curve' = 1, 'portal' = 2, 'v4' = 4, 'v3' = 3, 'v2' = 5, 'infinity_cl' = 6, 'infinity_bin' = 7) CODEC(ZSTD(1)),
    `venue` LowCardinality(String) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `token_amount_raw` UInt256 CODEC(ZSTD(1)),
    `quote_amount_raw` UInt256 CODEC(ZSTD(1)),
    `fee_raw` UInt256 CODEC(ZSTD(1)),
    `tax_raw` UInt256 CODEC(ZSTD(1)),
    `fee_known` UInt8 CODEC(ZSTD(1)),
    `price_raw` Float64 CODEC(ZSTD(1)),
    `usd_per_quote_raw` Float64 CODEC(ZSTD(1)),
    `usd_source` Enum8('none' = 0, 'peg' = 1, 'onchain' = 2, 'external' = 3) CODEC(ZSTD(1)),
    INDEX bf_token token TYPE bloom_filter(0.01) GRANULARITY 1,
    INDEX mm_time block_time TYPE minmax GRANULARITY 1,
    INDEX bf_trader trader TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = MergeTree
PARTITION BY toStartOfQuarter(block_time)
PRIMARY KEY (token, block_number, log_index)
ORDER BY (token, block_number, log_index)
SETTINGS index_granularity = 512, non_replicated_deduplication_window = 20000;

-- 3 Events: token_events (launch, graduation, liquidity changes; few rows)
CREATE TABLE IF NOT EXISTS bnb.token_events
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `block_number` UInt64 CODEC(Delta, ZSTD(1)),
    `log_index` UInt32 CODEC(T64, ZSTD(1)),
    `block_time` DateTime CODEC(Delta, ZSTD(1)),
    `tx_hash` FixedString(32) CODEC(NONE),
    `kind` Enum8('launch' = 1, 'curve_completed' = 2, 'graduated' = 3, 'liquidity_moved' = 4, 'pool_created' = 5, 'tokens_locked' = 6, 'graduation_failed' = 7, 'liquidity_added' = 8, 'liquidity_removed' = 9) CODEC(ZSTD(1)),
    `market` FixedString(32) CODEC(ZSTD(1)),
    `actor` FixedString(20) CODEC(ZSTD(1)),
    `token_amount_raw` UInt256 CODEC(ZSTD(1)),
    `quote_amount_raw` UInt256 CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toYear(block_time)
PRIMARY KEY (token, block_number, log_index)
ORDER BY (token, block_number, log_index)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 20000;

-- 3 Events (derived from pool swaps): quote_prices_1m (one row per quote asset per minute)
CREATE TABLE IF NOT EXISTS bnb.quote_prices_1m
(
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `minute` DateTime CODEC(Delta, ZSTD(1)),
    `usd_per_unit` Float64 CODEC(ZSTD(1)),
    `swaps` UInt32 CODEC(ZSTD(1)),
    `source` Enum8('peg' = 1, 'onchain' = 2, 'carried' = 3, 'external' = 4) CODEC(ZSTD(1)),
    `ver` UInt64 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PARTITION BY toYear(minute)
PRIMARY KEY (quote_token, minute)
ORDER BY (quote_token, minute)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 4 State: token_state (one row per token, carries the position it is valid for)
CREATE TABLE IF NOT EXISTS bnb.token_state
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `version` UInt64 CODEC(T64, ZSTD(1)),
    `as_of_block` UInt64 CODEC(T64, ZSTD(1)),
    `as_of_log_index` UInt32 CODEC(T64, ZSTD(1)),
    `last_activity_time` DateTime CODEC(ZSTD(1)),
    `launch_block` UInt64 CODEC(T64, ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `launchpad` LowCardinality(String) CODEC(ZSTD(1)),
    `graduated` UInt8 CODEC(ZSTD(1)),
    `graduated_block` UInt64 CODEC(T64, ZSTD(1)),
    `graduation_market` FixedString(32) CODEC(ZSTD(1)),
    `progress_bps` UInt16 CODEC(ZSTD(1)),
    `last_price_raw` Float64 CODEC(ZSTD(1)),
    `last_usd_per_quote_raw` Float64 CODEC(ZSTD(1)),
    `last_trade_block` UInt64 CODEC(T64, ZSTD(1)),
    `last_trade_time` DateTime CODEC(ZSTD(1)),
    `ath_price_raw` Float64 CODEC(ZSTD(1)),
    `ath_price_usd_raw` Float64 CODEC(ZSTD(1)),
    `ath_block` UInt64 CODEC(T64, ZSTD(1)),
    `trades` UInt64 CODEC(T64, ZSTD(1)),
    `buys` UInt64 CODEC(T64, ZSTD(1)),
    `sells` UInt64 CODEC(T64, ZSTD(1)),
    `volume_quote_raw` UInt256 CODEC(ZSTD(1)),
    `volume_usd` Float64 CODEC(ZSTD(1)),
    `vol_hour` UInt32 CODEC(T64, ZSTD(1)),
    `vol_usd_hourly` Array(Float32) CODEC(ZSTD(1)),
    `fees_quote_raw` UInt256 CODEC(ZSTD(1)),
    `fee_known_trades` UInt64 CODEC(T64, ZSTD(1)),
    `net_quote_raw` Int256 CODEC(ZSTD(1)),
    `liquidity_market` FixedString(32) CODEC(ZSTD(1)),
    `liquidity_market_kind` Enum8('none' = 0, 'curve' = 1, 'portal' = 2, 'v3' = 3, 'v4' = 4, 'v2' = 5, 'infinity_cl' = 6, 'infinity_bin' = 7) CODEC(ZSTD(1)),
    `liquidity_quote_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_token_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_as_of_block` UInt64 CODEC(T64, ZSTD(1)),
    `liquidity_known` UInt8 CODEC(ZSTD(1)),
    `supply_raw` UInt256 CODEC(ZSTD(1)),
    `holders` UInt32 CODEC(T64, ZSTD(1)),
    `top10_raw` UInt256 CODEC(ZSTD(1)),
    `creator_balance_raw` UInt256 CODEC(ZSTD(1)),
    `creator_ever_held` UInt8 CODEC(ZSTD(1)),
    `ledger_ok` UInt8 CODEC(ZSTD(1)),
    `sniper_known` UInt8 CODEC(ZSTD(1)),
    `sniper_count` UInt32 CODEC(T64, ZSTD(1)),
    `sniper_raw` UInt256 CODEC(ZSTD(1)),
    `bundler_known` UInt8 CODEC(ZSTD(1)),
    `bundler_count` UInt32 CODEC(T64, ZSTD(1)),
    `bundler_raw` UInt256 CODEC(ZSTD(1)),
    `insider_known` UInt8 CODEC(ZSTD(1)),
    `insider_count` UInt32 CODEC(T64, ZSTD(1)),
    `insider_raw` UInt256 CODEC(ZSTD(1)),
    `launch_time` DateTime DEFAULT 0 CODEC(ZSTD(1)),
    `liquidity_active_raw` UInt256 DEFAULT 0 CODEC(ZSTD(1)),
    `liquidity_sqrt_price_x96` UInt256 DEFAULT 0 CODEC(ZSTD(1)),
    `liquidity_tick` Int32 DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
PRIMARY KEY token
ORDER BY token
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 20000;

-- 5 Query representation: token_board (plain copy of token_state for the active set; 7 day storage bound)
CREATE TABLE IF NOT EXISTS bnb.token_board
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `version` UInt64 CODEC(T64, ZSTD(1)),
    `as_of_block` UInt64 CODEC(T64, ZSTD(1)),
    `as_of_log_index` UInt32 CODEC(T64, ZSTD(1)),
    `last_activity_time` DateTime CODEC(ZSTD(1)),
    `launch_block` UInt64 CODEC(T64, ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `launchpad` LowCardinality(String) CODEC(ZSTD(1)),
    `graduated` UInt8 CODEC(ZSTD(1)),
    `graduated_block` UInt64 CODEC(T64, ZSTD(1)),
    `graduation_market` FixedString(32) CODEC(ZSTD(1)),
    `progress_bps` UInt16 CODEC(ZSTD(1)),
    `last_price_raw` Float64 CODEC(ZSTD(1)),
    `last_usd_per_quote_raw` Float64 CODEC(ZSTD(1)),
    `last_trade_block` UInt64 CODEC(T64, ZSTD(1)),
    `last_trade_time` DateTime CODEC(ZSTD(1)),
    `ath_price_raw` Float64 CODEC(ZSTD(1)),
    `ath_price_usd_raw` Float64 CODEC(ZSTD(1)),
    `ath_block` UInt64 CODEC(T64, ZSTD(1)),
    `trades` UInt64 CODEC(T64, ZSTD(1)),
    `buys` UInt64 CODEC(T64, ZSTD(1)),
    `sells` UInt64 CODEC(T64, ZSTD(1)),
    `volume_quote_raw` UInt256 CODEC(ZSTD(1)),
    `volume_usd` Float64 CODEC(ZSTD(1)),
    `vol_hour` UInt32 CODEC(T64, ZSTD(1)),
    `vol_usd_hourly` Array(Float32) CODEC(ZSTD(1)),
    `fees_quote_raw` UInt256 CODEC(ZSTD(1)),
    `fee_known_trades` UInt64 CODEC(T64, ZSTD(1)),
    `net_quote_raw` Int256 CODEC(ZSTD(1)),
    `liquidity_market` FixedString(32) CODEC(ZSTD(1)),
    `liquidity_market_kind` Enum8('none' = 0, 'curve' = 1, 'portal' = 2, 'v3' = 3, 'v4' = 4, 'v2' = 5, 'infinity_cl' = 6, 'infinity_bin' = 7) CODEC(ZSTD(1)),
    `liquidity_quote_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_token_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_as_of_block` UInt64 CODEC(T64, ZSTD(1)),
    `liquidity_known` UInt8 CODEC(ZSTD(1)),
    `supply_raw` UInt256 CODEC(ZSTD(1)),
    `holders` UInt32 CODEC(T64, ZSTD(1)),
    `top10_raw` UInt256 CODEC(ZSTD(1)),
    `creator_balance_raw` UInt256 CODEC(ZSTD(1)),
    `creator_ever_held` UInt8 CODEC(ZSTD(1)),
    `ledger_ok` UInt8 CODEC(ZSTD(1)),
    `sniper_known` UInt8 CODEC(ZSTD(1)),
    `sniper_count` UInt32 CODEC(T64, ZSTD(1)),
    `sniper_raw` UInt256 CODEC(ZSTD(1)),
    `bundler_known` UInt8 CODEC(ZSTD(1)),
    `bundler_count` UInt32 CODEC(T64, ZSTD(1)),
    `bundler_raw` UInt256 CODEC(ZSTD(1)),
    `insider_known` UInt8 CODEC(ZSTD(1)),
    `insider_count` UInt32 CODEC(T64, ZSTD(1)),
    `insider_raw` UInt256 CODEC(ZSTD(1)),
    `launch_time` DateTime DEFAULT 0 CODEC(ZSTD(1)),
    `liquidity_active_raw` UInt256 DEFAULT 0 CODEC(ZSTD(1)),
    `liquidity_sqrt_price_x96` UInt256 DEFAULT 0 CODEC(ZSTD(1)),
    `liquidity_tick` Int32 DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
PRIMARY KEY token
ORDER BY token
TTL last_activity_time + INTERVAL 7 DAY DELETE
SETTINGS index_granularity = 8192, merge_with_ttl_timeout = 3600, non_replicated_deduplication_window = 20000;

-- 4 State: balances (signed sums per token and holder)
CREATE TABLE IF NOT EXISTS bnb.balances
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `holder` FixedString(20) CODEC(ZSTD(1)),
    `delta_raw` SimpleAggregateFunction(sum, Int256) CODEC(ZSTD(1)),
    `last_block` SimpleAggregateFunction(max, UInt64) CODEC(ZSTD(1)),
    `transfers` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    INDEX bf_token token TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = AggregatingMergeTree
PRIMARY KEY (token, holder)
ORDER BY (token, holder)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 20000;

-- 4 State: cohort_members (sniper, bundler, insider labels as results plus the rule version)
CREATE TABLE IF NOT EXISTS bnb.cohort_members
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `cohort` Enum8('sniper' = 1, 'bundler' = 2, 'insider' = 3) CODEC(ZSTD(1)),
    `wallet` FixedString(20) CODEC(ZSTD(1)),
    `is_member` UInt8 CODEC(ZSTD(1)),
    `detector` LowCardinality(String) CODEC(ZSTD(1)),
    `detector_version` UInt16 CODEC(ZSTD(1)),
    `first_block` UInt64 CODEC(T64, ZSTD(1)),
    `ver` UInt64 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ver)
PRIMARY KEY (token, cohort, wallet)
ORDER BY (token, cohort, wallet)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 20000;

-- 5 Query representation: candles_1m (one row per token, quote asset and minute)
CREATE TABLE IF NOT EXISTS bnb.candles_1m
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `bucket` DateTime CODEC(Delta, ZSTD(1)),
    `open` AggregateFunction(argMin, Float64, UInt64) CODEC(ZSTD(1)),
    `close` AggregateFunction(argMax, Float64, UInt64) CODEC(ZSTD(1)),
    `high` SimpleAggregateFunction(max, Float64) CODEC(ZSTD(1)),
    `low` SimpleAggregateFunction(min, Float64) CODEC(ZSTD(1)),
    `open_usd` AggregateFunction(argMin, Float64, UInt64) CODEC(ZSTD(1)),
    `close_usd` AggregateFunction(argMax, Float64, UInt64) CODEC(ZSTD(1)),
    `high_usd` SimpleAggregateFunction(max, Float64) CODEC(ZSTD(1)),
    `low_usd` SimpleAggregateFunction(min, Float64) CODEC(ZSTD(1)),
    `volume_token_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `volume_quote_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `buy_volume_quote_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `volume_usd` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `buy_volume_usd` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `trades` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `buys` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `traders` AggregateFunction(uniq, FixedString(20)) CODEC(ZSTD(1)),
    INDEX bf_token token TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = AggregatingMergeTree
PARTITION BY toStartOfQuarter(bucket)
PRIMARY KEY (token, quote_token, bucket)
ORDER BY (token, quote_token, bucket)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 20000;

-- 5 Query representation: candles_1h (one row per token, quote asset and hour)
CREATE TABLE IF NOT EXISTS bnb.candles_1h
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `bucket` DateTime CODEC(Delta, ZSTD(1)),
    `open` AggregateFunction(argMin, Float64, UInt64) CODEC(ZSTD(1)),
    `close` AggregateFunction(argMax, Float64, UInt64) CODEC(ZSTD(1)),
    `high` SimpleAggregateFunction(max, Float64) CODEC(ZSTD(1)),
    `low` SimpleAggregateFunction(min, Float64) CODEC(ZSTD(1)),
    `open_usd` AggregateFunction(argMin, Float64, UInt64) CODEC(ZSTD(1)),
    `close_usd` AggregateFunction(argMax, Float64, UInt64) CODEC(ZSTD(1)),
    `high_usd` SimpleAggregateFunction(max, Float64) CODEC(ZSTD(1)),
    `low_usd` SimpleAggregateFunction(min, Float64) CODEC(ZSTD(1)),
    `volume_token_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `volume_quote_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `buy_volume_quote_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `volume_usd` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `buy_volume_usd` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `trades` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `buys` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `traders` AggregateFunction(uniq, FixedString(20)) CODEC(ZSTD(1)),
    INDEX bf_token token TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = AggregatingMergeTree
PARTITION BY toYear(bucket)
PRIMARY KEY (token, quote_token, bucket)
ORDER BY (token, quote_token, bucket)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 20000;

-- 5 Query representation: token_trader_stats (lifetime sums per token, trader and quote asset)
CREATE TABLE IF NOT EXISTS bnb.token_trader_stats
(
    `token` FixedString(20) CODEC(ZSTD(1)),
    `trader` FixedString(20) CODEC(ZSTD(1)),
    `quote_token` FixedString(20) CODEC(ZSTD(1)),
    `buys` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `sells` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1)),
    `bought_token_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `sold_token_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `spent_quote_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `received_quote_raw` SimpleAggregateFunction(sum, UInt256) CODEC(ZSTD(1)),
    `spent_usd` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `received_usd` SimpleAggregateFunction(sum, Float64) CODEC(ZSTD(1)),
    `first_time` SimpleAggregateFunction(min, DateTime) CODEC(ZSTD(1)),
    `last_time` SimpleAggregateFunction(max, DateTime) CODEC(ZSTD(1)),
    INDEX bf_token token TYPE bloom_filter(0.01) GRANULARITY 1
)
ENGINE = AggregatingMergeTree
PRIMARY KEY (token, trader, quote_token)
ORDER BY (token, trader, quote_token)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 20000;

-- 6 Control: checkpoints (append only, no TTL: an indexer stopped for months must still find its row)
CREATE TABLE IF NOT EXISTS bnb.checkpoints
(
    `lane` LowCardinality(String) CODEC(ZSTD(1)),
    `seq` UInt64 CODEC(T64, ZSTD(1)),
    `block_number` UInt64 CODEC(T64, ZSTD(1)),
    `block_hash` FixedString(32) CODEC(NONE),
    `fork_epoch` UInt32 CODEC(ZSTD(1)),
    `written_at` DateTime64(3) CODEC(ZSTD(1))
)
ENGINE = MergeTree
PRIMARY KEY (lane, seq)
ORDER BY (lane, seq)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 6 Control: ingest_log (one row per table per window, no TTL; partitioned so an operator can drop a verified range)
CREATE TABLE IF NOT EXISTS bnb.ingest_log
(
    `window_start` UInt64 CODEC(T64, ZSTD(1)),
    `window_end` UInt64 CODEC(T64, ZSTD(1)),
    `fork_epoch` UInt32 CODEC(ZSTD(1)),
    `table_name` LowCardinality(String) CODEC(ZSTD(1)),
    `rows` UInt64 CODEC(T64, ZSTD(1)),
    `written_at` DateTime64(3) CODEC(ZSTD(1)),
    `selection_version` UInt32 DEFAULT 0 CODEC(ZSTD(1)),
    `decoder_version` UInt32 DEFAULT 0 CODEC(ZSTD(1)),
    `router_list_version` UInt32 DEFAULT 0 CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY intDiv(window_start, 10000000)
PRIMARY KEY (window_start, table_name)
ORDER BY (window_start, table_name)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 6 Control: reorg_log
CREATE TABLE IF NOT EXISTS bnb.reorg_log
(
    `detected_at` DateTime64(3) CODEC(ZSTD(1)),
    `fork_block` UInt64 CODEC(ZSTD(1)),
    `depth` UInt32 CODEC(ZSTD(1)),
    `old_hash` FixedString(32) CODEC(NONE),
    `new_hash` FixedString(32) CODEC(NONE),
    `fork_epoch` UInt32 CODEC(ZSTD(1)),
    `trades_removed` UInt64 CODEC(ZSTD(1)),
    `status` Enum8('detected' = 1, 'repaired' = 2, 'needs_operator' = 3) CODEC(ZSTD(1))
)
ENGINE = MergeTree
PRIMARY KEY detected_at
ORDER BY detected_at
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 6 Control: correction_log
CREATE TABLE IF NOT EXISTS bnb.correction_log
(
    `run_id` UInt64 CODEC(ZSTD(1)),
    `kind` Enum8('correction' = 1, 'reorg' = 2) CODEC(ZSTD(1)),
    `status` Enum8('started' = 1, 'done' = 2) CODEC(ZSTD(1)),
    `from_block` UInt64 CODEC(ZSTD(1)),
    `to_block` UInt64 CODEC(ZSTD(1)),
    `venue` LowCardinality(String) CODEC(ZSTD(1)),
    `fork_epoch` UInt32 CODEC(ZSTD(1)),
    `selection_version_before` UInt32 CODEC(ZSTD(1)),
    `decoder_version_before` UInt32 CODEC(ZSTD(1)),
    `router_list_version_before` UInt32 CODEC(ZSTD(1)),
    `selection_version_after` UInt32 CODEC(ZSTD(1)),
    `decoder_version_after` UInt32 CODEC(ZSTD(1)),
    `router_list_version_after` UInt32 CODEC(ZSTD(1)),
    `tokens_affected` UInt64 CODEC(ZSTD(1)),
    `trades_removed` UInt64 CODEC(ZSTD(1)),
    `events_removed` UInt64 CODEC(ZSTD(1)),
    `trades_added` UInt64 CODEC(ZSTD(1)),
    `events_added` UInt64 CODEC(ZSTD(1)),
    `added_known` UInt8 CODEC(ZSTD(1)),
    `balance_rows_added` UInt64 CODEC(ZSTD(1)),
    `states_rebuilt` UInt64 CODEC(ZSTD(1)),
    `written_at` DateTime64(3) CODEC(ZSTD(1))
)
ENGINE = MergeTree
PRIMARY KEY (run_id, status)
ORDER BY (run_id, status)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 20000;

-- 6 Control: archive_exports (written by the export job; no insert token)
CREATE TABLE IF NOT EXISTS bnb.archive_exports
(
    `folder` UInt32 CODEC(ZSTD(1)),
    `dataset` LowCardinality(String) CODEC(ZSTD(1)),
    `rows` UInt64 CODEC(ZSTD(1)),
    `bytes` UInt64 CODEC(ZSTD(1)),
    `checksum` UInt64 CODEC(ZSTD(1)),
    `verified` UInt8 CODEC(ZSTD(1)),
    `exported_at` DateTime CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(exported_at)
PRIMARY KEY (folder, dataset)
ORDER BY (folder, dataset)
SETTINGS index_granularity = 8192;

-- Views (created with the schema, before any data)
CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.tokens_by_creator_mv
TO bnb.tokens_by_creator
AS
SELECT creator, launch_block, token, launchpad, ver, launch_time
FROM bnb.tokens
WHERE creator != toFixedString('', 20);

CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.pools_by_token_mv
TO bnb.pools_by_token
AS
SELECT token, pool_id, kind, currency0, currency1, fee, tick_spacing, hooks, quote_token, venue, init_block, ver
FROM bnb.pools
WHERE token != toFixedString('', 20);

CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.token_board_mv
TO bnb.token_board
AS
SELECT *
FROM bnb.token_state;

CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.token_search_mv
TO bnb.token_search
AS
SELECT
    kv.1 AS key,
    CAST(kv.2, 'Enum8(\'symbol\' = 1, \'name\' = 2)') AS kind,
    token,
    launch_block,
    launch_log_index,
    ver
FROM bnb.token_meta
ARRAY JOIN [(lower(symbol), 1), (lower(name), 2)] AS kv
WHERE kv.1 != '';

CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.candles_1m_mv
TO bnb.candles_1m
AS
SELECT
    token,
    quote_token,
    toStartOfMinute(block_time) AS bucket,
    argMinState(price_raw, block_number * 1048576 + log_index) AS open,
    argMaxState(price_raw, block_number * 1048576 + log_index) AS close,
    max(price_raw) AS high,
    min(price_raw) AS low,
    argMinState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)) AS open_usd,
    argMaxState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)) AS close_usd,
    max(price_raw * usd_per_quote_raw) AS high_usd,
    min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)) AS low_usd,
    sum(token_amount_raw) AS volume_token_raw,
    sum(quote_amount_raw) AS volume_quote_raw,
    sumIf(quote_amount_raw, side = 'buy') AS buy_volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS buy_volume_usd,
    count() AS trades,
    countIf(side = 'buy') AS buys,
    uniqState(trader) AS traders
FROM bnb.trades
GROUP BY token, quote_token, bucket;

CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.candles_1h_mv
TO bnb.candles_1h
AS
SELECT
    token,
    quote_token,
    toStartOfHour(block_time) AS bucket,
    argMinState(price_raw, block_number * 1048576 + log_index) AS open,
    argMaxState(price_raw, block_number * 1048576 + log_index) AS close,
    max(price_raw) AS high,
    min(price_raw) AS low,
    argMinState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)) AS open_usd,
    argMaxState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)) AS close_usd,
    max(price_raw * usd_per_quote_raw) AS high_usd,
    min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)) AS low_usd,
    sum(token_amount_raw) AS volume_token_raw,
    sum(quote_amount_raw) AS volume_quote_raw,
    sumIf(quote_amount_raw, side = 'buy') AS buy_volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS buy_volume_usd,
    count() AS trades,
    countIf(side = 'buy') AS buys,
    uniqState(trader) AS traders
FROM bnb.trades
GROUP BY token, quote_token, bucket;

CREATE MATERIALIZED VIEW IF NOT EXISTS bnb.token_trader_stats_mv
TO bnb.token_trader_stats
AS
SELECT
    token,
    trader,
    quote_token,
    countIf(side = 'buy') AS buys,
    countIf(side = 'sell') AS sells,
    sumIf(token_amount_raw, side = 'buy') AS bought_token_raw,
    sumIf(token_amount_raw, side = 'sell') AS sold_token_raw,
    sumIf(quote_amount_raw, side = 'buy') AS spent_quote_raw,
    sumIf(toUInt256(quote_amount_raw - fee_raw - tax_raw), side = 'sell') AS received_quote_raw,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS spent_usd,
    sumIf(toFloat64(quote_amount_raw - fee_raw - tax_raw) * usd_per_quote_raw, side = 'sell') AS received_usd,
    min(block_time) AS first_time,
    max(block_time) AS last_time
FROM bnb.trades
GROUP BY token, trader, quote_token;
```

---

## 6. Checks B04 runs after applying it (all were run on `bnb_scratch`, results in brackets)

```sql
-- 1. objects: 25 tables with a MergeTree engine and 7 views
SELECT countIf(engine LIKE '%MergeTree%'), countIf(engine = 'MaterializedView') FROM system.tables WHERE database = 'bnb';
-- [25, 7]

-- 2. every written table carries the 20,000 window: expect exactly quote_assets and archive_exports
SELECT name FROM system.tables
WHERE database = 'bnb' AND engine LIKE '%MergeTree%'
  AND create_table_query NOT LIKE '%non_replicated_deduplication_window = 20000%' ORDER BY name;
-- [archive_exports, quote_assets]

-- 3. partition and sort keys
SELECT name, partition_key, sorting_key FROM system.tables WHERE database = 'bnb'
  AND name IN ('trades', 'candles_1m', 'candles_1h', 'ingest_log', 'raw_logs');
-- [trades: toStartOfQuarter(block_time) / token, block_number, log_index; candles_1m: toStartOfQuarter(bucket); candles_1h: toYear(bucket);
--  ingest_log: intDiv(window_start, 10000000); raw_logs: intDiv(block_number, 1000000)]

-- 4. no TTL on checkpoints and ingest_log; TTL on token_board and on blocks.hash
SELECT name FROM system.tables WHERE database = 'bnb' AND name IN ('checkpoints', 'ingest_log') AND create_table_query LIKE '%TTL%';   -- [none]

-- 5. views fill their targets (insert one row into token_state, tokens with a creator, pools; read the copies)
-- [token_board 1 row with liquidity_market_kind infinity_cl; tokens_by_creator 1 row (the zero-creator token is excluded); pools_by_token 1 row, kind infinity_bin]

-- 6. token_search: insert token_meta rows, expect two rows per token with a name or symbol, none for empty ones
-- [6 rows for 4 meta rows, 1 of them empty]; EXPLAIN indexes = 1 on startsWith(key, 'pe') shows PrimaryKey Condition (key in ['pe', 'pf'))

-- 7. partition pruning: EXPLAIN indexes = 1 of TP1a shows fewer partitions than TP1
-- [MEASURED (synthetic): 33 parts to 2]
```

New harness tests to add (names are suggestions): `the_trades_partition_is_a_quarter`, `a_time_window_prunes_closed_quarters`, `token_search_gets_two_rows_per_named_token`, `every_written_table_keeps_the_20000_window`, `checkpoints_and_ingest_log_have_no_ttl`, `a_block_row_with_milliseconds_round_trips`, `a_half_written_window_of_5_blocks_refolded_with_another_size_is_refused` (R3-1), `a_retried_window_is_dropped_in_every_view_target_including_token_search`.

---

## 7. Decisions

None new: this file applies D-S13, D-S16, D-S20, D-S26 to D-S28, D-S30, D-S35 and D-S36 of `PHYSICAL_SCHEMA_DESIGN.md`.

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DES-21 | The DDL was parsed and exercised by hand-written inserts only; the Rust row structs were not changed or run against it, so a column-order or enum-value mismatch can still surface in B04's harness | med | sections 3 and 6 |
| DES-22 | The pool and liquidity kind numbers (`infinity_cl`, `infinity_bin`) are new constants with no decoder behind them yet; a decoder must validate the venue before `liquidity_known` is set (L31) | low | `DATA_MODEL.md` section 6 |
