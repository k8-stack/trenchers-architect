# Current schema audit: `pulse_evm` as BNB inherits it

**Purpose.** Record every table, view and materialized view of the ClickHouse database `pulse_evm` that branch `origin/BNB` carries, how each one is written, how the chain id is handled, and what is wrong. Input to phase 4 (schema design).

**Summary.** BNB adds exactly one ClickHouse table (`v2_pairs`, migration 0198) to the Robinhood design. Every other table, key, partition and view is the old Robinhood design, shared with Robinhood in one database through a `chain` column. Every defect found for Robinhood in the 04a audit that touches schema still holds on BNB, and the PancakeSwap v2 lane adds one new hole: its trades are invisible to every derived store.

**Status.** COMPLETE (phase 1, part A). Part B (indexer correctness, archive, infrastructure) is another file set.

**Owner session.** Phase 1 audit agent, part A (schema, queries, API).

**Last updated.** 2026-11-25.

**Sources.**
- Code: `solana-terminal`, `origin/BNB` at `444597b2b8`, read with `git show` and `git archive` into a scratch folder. `origin/robinhood` at `d45e154138` is the merge base (`git merge-base` = `d45e154138`, i.e. BNB branched from the tip of robinhood).
- `git diff --stat origin/robinhood...origin/BNB`: 100 files, +21,551 / -677. Migrations changed: `clickhouse/0198_pulse_evm_v2_pairs.sql` (new), Postgres `20261123100001_evm_trading_chains.sql`, `20261123200001_evm_l1_fee.sql`. `read.rs` is NOT in the diff, so every Robinhood read-side defect carries over byte for byte.
- Testing cluster, read only (`~/.kube/hood-testing`, ns `ft-1`, pod `clickhouse-evm-0`): `system.tables`, `system.parts`, `system.columns`, three `EXPLAIN` statements, two `GROUP BY chain` counts. No write of any kind. Queries are quoted where used.
- Prior audits: `robinhood-schema-design/04a-existing-robinhood-codebase-audit.md` and `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` (referred to as 04a and E2E below).

**Labels.** MEASURED = I ran a query or read a result. CODE = I read the source line. ESTIMATE = arithmetic or inference, stated.

**Open questions.**
1. Is BNB meant to run in the same `clickhouse-evm` StatefulSet and database as Robinhood? The manifests answer yes by omission (same `ST_EVM_CH_URL`, one `ST_EVM_CHAIN` value to switch). Anand's rule is that BNB gets its own database.
2. What is the real BNB trade rate? Not measured here: no BNB data exists in `pulse_evm` on ft-1 (MEASURED below). Phase 2 must measure it.
3. Were `0190`/`0191`/`0192` ever applied anywhere (production)? Not on ft-1 (MEASURED). Production is out of bounds.

**Next actions.** Phase 2 workload measurement on real BNB data; phase 4 design of a separate `bnb` database. Items in "Defects" go into `open-items/OPEN_ITEMS.md`.

---

## 1. The answer in short

1. **BNB has no ClickHouse of its own and no table of its own.** One database `pulse_evm`, 16 live tables plus 3 materialized views, every row stamped with `chain = 'bsc'` or `'robinhood'` (CODE: `crates/st-evm-core/src/chain.rs:46-50`, `config.rs:75-79`). One indexer process serves one chain, chosen by the env var `ST_EVM_CHAIN` (CODE: `k8s/testing/evm/evm-lane.yaml`, the BNB lines are comments added on the branch). Both chains write into the same parts, the same partitions and the same merges.
2. **Sort keys lead with `(chain, token, ...)`.** Right for single-token reads, wrong for the board, which reads 7 days of every token.
3. **`trades` is a ReplacingMergeTree read with `FINAL`.** Every trade read pays a sorted merge. There is no `insert_deduplication_token` anywhere in the Rust code (CODE: grep over `crates/st-indexerd-evm/src` finds none).
4. **Derived stores (`candles_1s`, `candles_1m`, `trader_daily`) are fed by materialized views that count every insert, ignore retractions, skip every trade whose decimals are unknown, and expire in 30 and 90 days.** On ft-1 they hold 0 rows (MEASURED).
5. **New on BNB: PancakeSwap v2 pair trades are written with all `*_known` flags 0** (CODE: `v2_lane.rs:337-343`). The materialized views filter `decimals_known = 1 AND quote_decimals_known = 1`, so a graduated four.meme or OpenFour token has no candles, no trader totals and no volume after graduation.
6. **The v2 "truth" and "serving" tables (0190, 0191, 0192) are dead schema.** Not applied by the deploy script, no writer, no reader (CODE + MEASURED).
7. **No reorg handling.** `build_tombstone` is called from tests only; removed socket logs are skipped (CODE: `row.rs:185`, `indexer.rs:1314`, `1670`). BSC reorgs and fast finality are not modelled in the schema (no `block_hash` on `trades`, no `as_of`).

---

## 2. How the chain id is handled

| Question | Answer | Label |
|---|---|---|
| Where does the chain live? | Column `chain LowCardinality(String)` on every table, first element of every sort key, with `CONSTRAINT chain_stamped CHECK chain != ''` | CODE (0051 and every later file) |
| Values | `'robinhood'` (4663), `'bsc'` (56), `'base'` (8453). Slug is exact and lower case; `"bnb"` is refused | CODE (`chain.rs:37-60`, test at `chain.rs:366-377`) |
| Is BNB sharing tables with Robinhood? | **Yes, by design.** One database, one set of tables. `docs/architecture/pulse-evm-schema.md` section 2 chose "a family database, not a chain column on pulse.*" and "one database for three EVM chains" | CODE |
| One indexer per chain? | Yes. `ST_EVM_CHAIN` picks the chain; `ChainDefaults::for_chain` sets BSC safe depth 15, sniper window 5 blocks. Boot refuses a slug whose chain id does not match | CODE (`config.rs:160-220`) |
| Same ClickHouse server? | Yes, `ST_EVM_CH_URL = http://clickhouse-evm:8123` for both | CODE (`evm-lane.yaml:286-290`, `377-381`) |
| Partition keys | `toYYYYMMDD(block_time)` (trades), no chain in the key, except `trades_secondary` `(chain, toYYYYMMDD(block_time))`. So BNB and Robinhood rows of the same day sit in the same partition and the same parts | CODE (0051:273, 0193:116) |
| Evidence the shared database holds only Robinhood today | `SELECT chain, venue, count() FROM pulse_evm.trades GROUP BY chain, venue` on ft-1: 8,309,413 rows, all `robinhood` (pons 8,305,440; uniswap 2,750; unknown 1,132; doppler 57; pons-v2 33; pangea 1). `tokens`: 194,203 rows, all `robinhood`. No `bsc` row anywhere | MEASURED |

Consequences of sharing (the reasons `pulse-evm-schema.md` section 2 gave for splitting `pulse` from `pulse_evm`, now applying between chains):

| Shared object | What breaks | Label |
|---|---|---|
| `parts_to_throw_insert` is a per-table maximum across partitions | A jammed BNB partition throws Robinhood inserts and the reverse | CODE (the design doc says so itself, section 2 table) |
| Daily `DROP PARTITION` repair | Cross-chain destructive, because one partition holds both chains | CODE |
| `TRUNCATE TABLE candles_1m / candles_1s / trader_daily` in the manual view pass (`migrate.sh`) | Wipes every chain's derived store, then repopulates from `trades` one day at a time while only ONE deployment named `evm-indexer` is scaled to zero. A BNB indexer under another deployment name keeps writing during the pass | CODE (`migrate.sh` lines marked "truncating the derived stores") |
| `read_max_ver` | `max(ver)` over `tokens` and `trades` is chain-filtered, so safe; but the table is one merge queue | CODE (`writer.rs:2076-2092`) |
| A BNB volume 10x or more of Robinhood's | Robinhood tokens' parts and granules are interleaved with BNB's; every Robinhood read gets slower even though it filters `chain` (primary key prefix prunes granules, not parts) | ESTIMATE |
| Migration pin test in the Solana `st-indexer` crate | `crates/st-indexer/src/persistence/clickhouse.rs` pins every `pulse_evm` file by sha256; BNB's branch added 0198 to that list. Any schema change must touch that crate too | CODE (diff above) |

---

## 3. Table inventory

Common to every table below unless stated: database `pulse_evm`; non-replicated engines; no `PARTITION BY chain`; `chain` is the first sort-key column; no TTL on `trades`; **no `insert_deduplication_token` is ever sent** (CODE); the `non_replicated_deduplication_window = 1000` setting is present only where listed.

Row counts and sizes are from `system.tables` / `system.parts` on ft-1 and are Robinhood-only data (MEASURED). They show the old design's cost on 8.3M trades; BNB will be bigger.

### 3.1 Base tables

| Table | Migration | Engine | ORDER BY | PARTITION BY | TTL | Codecs | Dedup window | Skip indexes | ft-1 rows / size (MEASURED) |
|---|---|---|---|---|---|---|---|---|---|
| `trades` | 0051, 0054 (+`fee_raw`,`fee_known`) | ReplacingMergeTree(ver) | `(chain, token, block_number, tx_hash, log_index)` | `toYYYYMMDD(block_time)` | none (by design) | `block_time`, `block_number`: `DoubleDelta, ZSTD`. Nothing else | 1000 | `idx_block` minmax(block_number) gran 4; `idx_trader` bloom_filter(0.01) gran 4 | 8,309,413 / 908.42 MiB, 31 parts, 11 partitions (about 114 bytes per row) |
| `tokens` | 0052, 0057, 0068, 0071, 0196, 0197 | ReplacingMergeTree(ver) | `(chain, token)` | `tuple()` | none | none | 1000 | none | 194,203 / 44.82 MiB (about 242 bytes per row) |
| `holders` | 0055 | ReplacingMergeTree(ver) | `(chain, token, holder)` | `tuple()` | none | none | 1000 | none | 2,544,472 / 121.94 MiB |
| `token_holders` | 0056, 0069 | ReplacingMergeTree(ver) | `(chain, token)` | `tuple()` | none | none | 1000 | none | 139,312 / 7.16 MiB |
| `wallet_cohorts` | 0070 | ReplacingMergeTree(ver) | `(chain, token, wallet)` | `tuple()` | none | none | 1000 | none | 550,919 / 23.74 MiB |
| `image_mirror` | 0066, 0072 | ReplacingMergeTree(ver) | `(chain, token)` | `tuple()` | none | none | 1000 | none | 134,881 / 15.61 MiB |
| `quote_assets` | 0067 | ReplacingMergeTree(ver) | `(chain, address)` | none given | none | none | **absent** | none | 70 / 5.65 KiB |
| `pools` | 0193, 0196 | ReplacingMergeTree(ver) | `(chain, pool_id)` | `tuple()` | none | none | **absent** | none | 1,066 / 327 KiB |
| `trades_secondary` | 0193, 0194 | ReplacingMergeTree(ver) | `(chain, pool_id, block_number, tx_hash, log_index)` | `(chain, toYYYYMMDD(block_time))` | none | `block_time`, `block_number`: `DoubleDelta, ZSTD` | 1000 | none | 2,355 / 290 KiB |
| `lane_cursors` | 0193 | ReplacingMergeTree(updated_at) | `(chain, lane)` | `tuple()` | none | none | **absent** | none | 3 rows |
| `watermark` | 0051, 0053, (0190 never applied) | ReplacingMergeTree(updated_at) | `chain` | `tuple()` | none | none | **absent** | none | 1 row |
| `derived_populated` | 0064 | ReplacingMergeTree(ver) | `(chain, target)` | none given | none | none | **absent** | none | 0 rows |
| **`v2_pairs` (new on BNB)** | **0198** | ReplacingMergeTree(ver) | `(chain, pair)` | `tuple()` | none | none | **absent** | none | table does not exist on ft-1 (MEASURED: `SELECT count() FROM system.tables WHERE name='v2_pairs'` = 0) |

### 3.2 Derived stores and views

| Object | Migration | Engine | ORDER BY | PARTITION BY | TTL | Fed by | ft-1 rows (MEASURED) |
|---|---|---|---|---|---|---|---|
| `candles_1s` | 0058 | AggregatingMergeTree | `(chain, token, ts)` | `toYYYYMMDD(ts)` | `ts + 30 DAY DELETE`, `ttl_only_drop_parts = 1` | MV `candles_1s_mv` (0059) from `trades` | 0 |
| `candles_1m` | 0060 | AggregatingMergeTree | `(chain, token, ts)` | `toYYYYMMDD(ts)` | `ts + 30 DAY DELETE` | MV `candles_1m_mv` (0061) from `candles_1s` (a cascade) | 0 |
| `trader_daily` | 0062 | AggregatingMergeTree | `(chain, token, trader, day)` | `toYYYYMM(day)` | `day + 90 DAY DELETE` | MV `trader_daily_mv` (0063) from `trades` | 0 |
| `candles_1s_mv`, `candles_1m_mv`, `trader_daily_mv` | 0059, 0061, 0063 | MaterializedView TO the three stores | n/a | n/a | n/a | n/a | **not created on ft-1** (the three stores are empty and `derived_populated` is empty) |

Views are applied only by an explicit operator pass (`EVM_MV_PASS=1 ./migrate.sh`), which stops the indexer, truncates the stores and repopulates day by day (CODE: `migrate.sh`). On ft-1 that pass was never run for this data (MEASURED: 0 rows in all three stores and in `derived_populated`).

### 3.3 Dead schema (in the repo, not applied, no code uses it)

| Object | Migration | Evidence it is dead |
|---|---|---|
| `block_ledger`, `reorg_log`, `transfers`, `protocol_events`, `candles` (v2), `token_stats`, `native_usd_1m`, `token_meta`, `wallet_funding`, `audit_findings`, roles `evm_writer`, `evm_enrich`, `evm_audit`, `evm_reader`, profile `evm_interactive` | 0190, 0191, 0192 | `migrate.sh` file list omits all three (CODE). On ft-1 `system.tables` has none of these tables (MEASURED) and `trades` has no `block_hash`, `tx_index`, `phase` or `quote_gross_raw` column (MEASURED: `system.columns` query returned no row). `grep` over `crates/` for reads or writes of those tables finds none (CODE). The `0190` header guard throws on the Robinhood shape of `trades` that `0051` creates, so applying it would fail (CODE: `0190:21-30`) |
| `trades_secondary` reader | 0193 | No reader in any crate (CODE; 04a said the same for Robinhood). On BNB the v2 lane writes `trades`, not `trades_secondary`; the pool lane still writes it for non-pinned quotes |
| `watermark.heal_from`, `heal_to` | 0051 | Read by `status` and written by `commit_watermark`, but 04a found the heal never runs (always 0) | 

---

## 4. Who writes what

| Table | Writer (file:fn) | How | Insert behaviour |
|---|---|---|---|
| `trades` | main lane `writer.rs:1479-1520 flush_inner` (batched `insert::<TradeRowWire>`); pool lane and v2 lane `writer.rs:2362 insert_trades_primary` (direct, after `stored_trade_keys` check) | RowBinary insert through the `clickhouse` crate, no async insert, no `insert_deduplication_token` | A retry re-sends rows with a new `ver`; the in-RAM `inserted` set `(block_number, log_index)` and boot seeding from storage prevent most duplicates; ClickHouse's block-hash dedup (window 1000) only catches byte-identical blocks |
| `tokens` | `writer.rs:1529 write_tokens`, `1544 write_tokens_tagged`, `1554 ..._with_progress` | One new full row per change, higher `ver`. The main lane rebuilds every known token's row each commit (comment in `read.rs` near `BOARD_LAUNCHPAD_SQL`) | Write amplification: a 242-byte row per token per commit (ESTIMATE of the effect below) |
| `holders`, `token_holders`, `wallet_cohorts` | `writer.rs:1626, 1646, 1662` | Snapshot writes from the in-memory holder ledger (top 100 only for tracked tokens) | New `ver` per snapshot |
| `image_mirror` | `writer.rs:1878` via `image_mirror.rs` | One row per mirrored image | |
| `quote_assets` | `writer.rs:1588` | Verified table written at boot | |
| `pools`, `lane_cursors`, `trades_secondary` | pool lane (`pool_lane.rs`), `writer.rs:2255, 2318, 2340` | | |
| `v2_pairs` (new) | v2 lane (`v2_lane.rs`) via `writer.rs:1986 insert_v2_pairs` | Row written and acknowledged BEFORE the pair counts as followed; rewritten at most once per 600 s per pair (`BUMP_EVERY`) | New `ver` each rewrite |
| `watermark` | `writer.rs:2182 commit_watermark` | Read-modify-write of one row per chain, no block hash | |
| `derived_populated` | `migrate.sh` (shell), not Rust | Marker rows | |
| `candles_1s`, `candles_1m`, `trader_daily` | Materialized views inside ClickHouse | Fold on every insert block of `trades` | See SCH-03 |

---

## 5. Does each Robinhood schema defect still hold on BNB?

Rows from 04a section 4 (F1 to F20) and E2E sections 2.3 and 4 that concern schema or storage. "Holds" means the same code is on `origin/BNB`.

| 04a / E2E item | Status on BNB | Evidence |
|---|---|---|
| F1 state recomputed from history on every board request | **Holds** (`read.rs` unchanged) | `git diff` shows no change to `read.rs`; see QUERY_WORKLOAD_AUDIT |
| F2 holder ledger memory only, about 1,000 tokens | **Holds**, and BNB launches far more tokens per day | `config.rs:269-285` constants (500 tracked + 500 wanted) |
| F3 no reorg handling | **Holds** | `row.rs:185 build_tombstone` is referenced only in tests; `indexer.rs:1314`, `1670` skip removed logs |
| F5 trader means three things | **Holds, plus a fourth case**: v2 rows take the trader passed by the v2 lane | `v2_lane.rs` `v2_row(.., trader, ..)`; trader rule is a correctness item for part B |
| F6 pool trades excluded from candles and trader views | **Holds and now hits BNB's main flow**: every v2 pair trade has `decimals_known = 0` | `v2_lane.rs:337-343`, `0059:52-55`, `0063:35-37` |
| F7 dollars not stored | **Holds**: `value_usd_e6` and `quote_usd_e6` are 0 in the v2 and pool lane rows; dollars come from in-RAM rates | `v2_lane.rs:342-343`, `pool_lane.rs:1045-1046`, `quote_usd.rs` |
| F8 gross and net mixed | Not re-checked here (indexer correctness, part B) | |
| F9 graduation block never written | **Holds.** BNB works around it at read time only in the trading path (`flag || block || v2 pair`); the board and `tokens.graduated_block` stay 0 | `adapters.rs:75-90`, `indexer.rs:4075`, `pool_lane.rs:688,1149` |
| F10 several version counters | **Holds** (`ver.rs` plus pool-lane rows with their own ver) | CODE |
| F11 insert-once via memory set re-seeded from storage | **Holds** | `writer.rs:1451 seed_inserted_from_storage` |
| F14 amounts above 2^128 rejected | Holds; low risk on BNB (18-decimal supply of 1e9 is 1e27, under 3.4e38) | schema `UInt128` |
| F15 cursor is a read-modify-write of one row | **Holds** | `writer.rs:2182-2240` |
| F16 views need a manual operator pass with the indexer stopped | **Holds**, and the pass is chain-blind (truncates all chains) | `migrate.sh` |
| F17 migration number collisions | Holds in principle; BNB added `0198` and pinned its hash in the Solana crate | diff above |
| F19 no health probe / lag by SQL | Out of scope here | |
| E2E: "chain column on every table, 154 bound chain parameters" | **Holds** (BNB adds more: `v2_pairs` reads bind `chain`) | CODE |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| SCH-01 | BNB shares the database `pulse_evm`, every table, every partition and one merge queue with Robinhood (chain only as a column). One chain's jam, repair, truncate or growth hits the other | high | `0051:272-279` (no chain in PARTITION BY); `evm-lane.yaml` same `ST_EVM_CH_URL`; MEASURED single DB holding only `robinhood` rows today; design doc section 2 lists these exact risks |
| SCH-02 | `trades` sort key is `(chain, token, block_number, tx_hash, log_index)` with day partitions and ReplacingMergeTree. Good for one token, costs a sorted `FINAL` merge on every trade read and a 7-day all-token scan for the board | high | `0051:272-280`; `read.rs:160-183` (`DEDUPED_CTE` uses `FROM trades FINAL`); MEASURED on ft-1: a 7-day window read is pruned by the day partition, but a token read with `FINAL` still touched 28 of 31 parts (EXPLAIN below) |
| SCH-03 | The three derived stores are fed by materialized views that fold every insert block. A retried insert is counted twice, a tombstone (`is_deleted = 1`) is filtered out so a reorged trade is never subtracted, and none of the three stores has a dedup window | high | `0059`, `0061`, `0063` all `WHERE is_deleted = 0`; `0058/0060/0062` SETTINGS lack `non_replicated_deduplication_window`; `migrate.sh` comment ("the indexer ... inserts the same trade twice ... folds those duplicates into candle volumes ... permanently"); no `insert_deduplication_token` in the Rust code |
| SCH-04 | PancakeSwap v2 pair trades are stored with `decimals_known = 0` and `quote_decimals_known = 0`. Every derived store and every board volume or price filters on those flags. After graduation a four.meme or OpenFour token has no candle, no trader row, no volume, price unknown | high | `v2_lane.rs:337-343`; `0059:52-55` (`decimals_known = 1 AND quote_decimals_known = 1`); `0063:35-37`; `candles.rs:307` (`WHERE dk = 1` in the fallback); `read.rs` `PRICE_SQL` yields NULL |
| SCH-05 | Derived stores exist only after a manual, chain-blind operator pass that stops one named deployment, truncates all chains' stores and rebuilds from `trades`. Until it runs, every chart and top-traders read falls back to hashing a token's whole trade history | high | `migrate.sh` (EVM_MV_PASS block); MEASURED ft-1: `candles_1s`, `candles_1m`, `trader_daily`, `derived_populated` all 0 rows |
| SCH-06 | Dead schema in the repo: 0190, 0191, 0192 (10 tables, 4 roles, 1 profile) with no writer, no reader, not applied, and a header guard that fails on the real `trades` shape | med | `migrate.sh` list; MEASURED `system.tables` and `system.columns` on ft-1; `0190:21-30` |
| SCH-07 | No reorg support in the schema or the code: no `block_hash` on `trades`, no `block_ledger` in use, `watermark` has no hash, `build_tombstone` runs only in tests, removed socket logs are dropped | high | `0051` column list; `row.rs:185`; `indexer.rs:1314,1670`; `writer.rs:2182` `WatermarkWire` has no hash. BSC has fast finality and real reorgs (open: measure) |
| SCH-08 | `candles_1s` and `candles_1m` expire at 30 days, `trader_daily` at 90 days. Reads older than that fall back to hashing raw trades, so cost grows with age while the TTL hides the stores' real coverage | med | `0058:90`, `0060:31`, `0062:66`; `candles.rs:29,37,356` (`MAX_CANDLE_RETENTION_SPAN_SECS`, `DEFAULT_MV_FLOOR_DAYS = 28`, `TRADER_ROLLUP_RETENTION_DAYS = 90`) |
| SCH-09 | `tokens` has 34+ columns and eight ALTERs and mixes identity (immutable), metadata, RPC-derived facts and progress counters. The main lane re-writes a full row for every known token on every commit. Reads need `GROUP BY chain, token` with 25 `argMax` per row | med | `0052`, `0057`, `0068`, `0071`, `0196`, `0197`; `read.rs:1285-1320 TOKENS_CTE`. ESTIMATE: 10,000 known tokens re-written once per commit at 242 bytes is 2.4 MB per commit |
| SCH-10 | `tokens.graduated_block`, `pools`/`tokens` fields that the trading path needs are never written (`graduated_block` stays 0). BNB trading hides it with a three-way OR; Robinhood keeps the bug | med | `adapters.rs:75-90`; `indexer.rs:4075`, `pool_lane.rs:688,1149` all write 0 |
| SCH-11 | `pools` is sorted `(chain, pool_id)` and `v2_pairs` `(chain, pair)`, but the trading path looks both up by `token`. Each quote scans the chain's pools or pairs (bounded only by the v2 lane's 5,000 RAM cap and a 3 s timeout) | med | `adapters.rs:96-123` comments say so; `v2_lane.rs:84 PAIR_CAP = 5_000`; `0198:51-53` |
| SCH-12 | Address and hash columns are plain `String` holding `0x` plus 40 or 64 hex characters, with no codec and no `LowCardinality` or fixed width (token, trader, pool, tx_hash). Quote token is `String` on `trades` | med | `0051:136-141`; MEASURED 114 bytes per trade row compressed on ft-1. ESTIMATE: fixed 20/32-byte binary would cut the key columns by about half |
| SCH-13 | Dedup window is missing on `quote_assets`, `pools`, `lane_cursors`, `watermark`, `derived_populated`, `v2_pairs`, `candles_1s`, `candles_1m`, `trader_daily`. No insert in the Rust code sends a token | med | grep of `insert_deduplication`: 0 hits; migration SETTINGS lines |
| SCH-14 | Dollar columns `value_usd_e6` and `quote_usd_e6` are written as 0 by the v2 and pool lanes (and by every writer per 04a). A 0 here means "never priced", but nothing in the type says so besides `quote_usd_source = ''` | med | `v2_lane.rs:342-343`, `pool_lane.rs:1045-1046`; `0051` comment on `quote_usd_source` |
| SCH-15 | `watermark` is one row per chain updated by read-modify-write with no block hash and no `as_of` fields; `lane_cursors.block_hash` defaults to `''` | med | `0051:293-308`, `0193:64-76`; `writer.rs:2182`. Lesson L5 not applied |
| SCH-16 | `trades_secondary` has no reader and a different partition scheme from `trades` (adds `chain` to the partition key) | low | `0193:116`; grep for readers finds none |
| SCH-17 | `holders` keeps only the top 100 of about 1,000 tracked tokens, `token_holders` summary likewise; BNB's launch count is far above that, so holder figures are unknown for almost every token (flagged by `ledger_complete`, which is the right shape, but there is no full balance table) | med | `config.rs:269-285`; 04a F2; MEASURED ft-1: 139,312 `token_holders` rows against 194,203 tokens |
| SCH-18 | The Solana `st-indexer` crate pins every `pulse_evm` migration by name and sha256, so a BNB-only schema change cannot ship without editing a Solana crate | low | `crates/st-indexer/src/persistence/clickhouse.rs` diff (0198 added) |

### EXPLAIN evidence used above (MEASURED, ft-1, SELECT only)

| Statement shape | Result |
|---|---|
| `EXPLAIN indexes=1 SELECT tx_hash, log_index FROM pulse_evm.trades WHERE chain='robinhood' AND block_number BETWEEN 107970000 AND 107971000` (the `stored_trade_keys` shape, `writer.rs:2378`) | PrimaryKey on `chain` only: 1075 of 1077 granules, 30 of 31 parts; skip index `idx_block` then cuts to 4 of 1075 granules. The minmax skip index saves the read, but the index is evaluated over the whole table |
| `EXPLAIN indexes=1 SELECT token FROM pulse_evm.trades FINAL WHERE chain='robinhood' AND is_deleted=0 AND trades.block_time >= '2026-11-01'` (the board window shape) | Partition pruning works: 2 of 2 parts in range, 4 of 4 granules. Day partitions make the window cheap on this small table; the cost is rows in the window, which scale with trade rate |
| `EXPLAIN indexes=1 WITH d AS (SELECT * FROM pulse_evm.trades FINAL WHERE chain=.. AND is_deleted=0) SELECT block_number FROM d WHERE token=<busiest> ORDER BY block_number DESC LIMIT 50` (the tape shape) | The token filter outside the CTE IS pushed into the primary key (28 of 1077 granules) but 28 of 31 parts are still read: one part per day-partition holding the token. Parts per token grows with days of history, 31 parts here; BNB with fast blocks and day partitions will have many more |
