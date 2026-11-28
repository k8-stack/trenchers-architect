# CURRENT SCHEMA AUDIT

| Field | Value |
|---|---|
| Purpose | Audit of every ClickHouse table that branch `Base` writes today (database `pulse_evm`): engine, keys, partitions, codecs, TTL, views, dedup window, duplicated facts, sort-key problems |
| Summary | `Base` has no Base schema. It writes the old Robinhood database `pulse_evm`, one set of tables shared by all chains through a `chain` column. The shape is the old design: token-led sort key with daily partitions, three insert-time views created by hand, no insert tokens, no block hash on trades, USD columns that are always 0, and a second copy of trades (`trades_secondary`) that nothing reads. Pool trades, which are most of Base, are excluded from every derived table. 12 schema defects (B-SCH-01 to B-SCH-12) |
| Status | COMPLETE (code and DDL read; no live Base ClickHouse measured) |
| Owner session | phase 1 audit, indexer and schema (writer side) |
| Last updated | 2026-11-25 |
| Sources | `origin/Base` at `281b81d25a`, read through a detached worktree `~/TrenchersAI/st-wt-base-audit-idx` (read only, removed at the end). `migrations/clickhouse/0051..0072`, `0190..0197`; `k8s/testing/evm/migrate.sh`; `crates/st-indexerd-evm/src/{writer,read,pool_lane}.rs`. Robinhood references: `04a-existing-robinhood-codebase-audit.md`, `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md`, `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` |
| Open questions | (1) Does a live `pulse_evm` with Base rows exist anywhere, and how big? Not seen in this audit (needs INFRASTRUCTURE_AUDIT). (2) Were the three views (0059, 0061, 0063) ever created on it? Unknown: they need a manual pass. (3) Real Base block time: repo says 0.2 s, PROMPT says about 2 s. MEASURE |
| Next actions | Feed B-SCH items to `open-items/OPEN_ITEMS.md`. Phase 2: measure the real read cost of the 30 `FINAL` reads in `read.rs` on real Base rows. Phase 4: design a separate `base` database from the query list, not from this schema |

Path shorthand: `M/` = `migrations/clickhouse/`, `W` = `crates/st-indexerd-evm/src/writer.rs`, `P` = `.../pool_lane.rs`, `R` = `.../read.rs`. All paths are on `origin/Base`.

---

## 1. The answer

1. **Base shares the Robinhood database.** The writer opens `pulse_evm` (`bin/evm_indexer.rs:302,481,623`) and the API reads `pulse_evm` (`bin/evm_api.rs:45`). Chains are told apart only by a `chain` column. There is no Base database, no Base migration directory and no Base ClickHouse manifest. Robinhood and Base would share tables, parts, merges and the `non_replicated_deduplication_window` budget. This breaks the rule "Base is its own project" (B-SCH-01).
2. **15 tables and 3 views are what the deployment applies.** `k8s/testing/evm/migrate.sh` applies 0051 to 0072 (minus the three view files) and 0193 to 0197. The "Hood v2" files 0190 to 0192 are not applied. They hold 10 more tables and 3 roles, written by no code.
3. **The trades table is sorted for token reads and partitioned by day.** `ORDER BY (chain, token, block_number, tx_hash, log_index)`, `PARTITION BY toYYYYMMDD(block_time)` (`M/0051:272-280`). A block-range read (the writer's own boot seed and its pool-lane dedup probe) does not match the key (B-SCH-02).
4. **The derived tables only see trades whose decimals are known.** Every Uniswap v4 pool trade is written with `decimals_known = 0` (`P:1142`), and a quote that is not native ETH has `quote_decimals_known = 0` (`P:1119-1121`). On Base the quote is WETH or USDC, both ERC-20. So the pool trades, which are the main Base flow, reach no candle, no trader total and no volume figure (B-SCH-04).
5. **Dollars are not stored.** `value_usd_e6` and `quote_usd_e6` are written as 0 by every writer (`row.rs:168-170`, `P:1143-1145`) (B-SCH-07).
6. **There is no reorg data on trades.** No `block_hash`, no `tx_index`, no sender, no `as_of_block`. The v2 table `reorg_log` exists in DDL only (B-SCH-06).

---

## 2. Table inventory (what is applied)

Engine for every `ReplacingMergeTree` below is `(ver)` unless stated. "Window" = `non_replicated_deduplication_window`. "Token sent" = the writer passes `insert_deduplication_token`: **no table has one** (zero hits for `insert_deduplication_token` in `crates/st-indexerd-evm` and in all pulse_evm migrations).

| Table | Migration | Engine | ORDER BY | PARTITION BY | Codecs | TTL | Window | Role |
|---|---|---|---|---|---|---|---|---|
| `trades` | M/0051:129-280, +0054, +0190 not applied | ReplacingMergeTree(ver) | `(chain, token, block_number, tx_hash, log_index)` | `toYYYYMMDD(block_time)` | DoubleDelta+ZSTD on `block_time`, `block_number`; none on the 7 String columns | none | 1000 | Truth: one row per swap or curve trade |
| `trades_secondary` | M/0193:80-118, +0194 | ReplacingMergeTree(ver) | `(chain, pool_id, block_number, tx_hash, log_index)` | `(chain, toYYYYMMDD(block_time))` | same two | none | 1000 | Same row as `trades` plus `pool_id`, `reason`; for swaps whose quote is not the pinned one. No reader (zero hits for `trades_secondary` in `read.rs`, `http_server.rs`) |
| `tokens` | M/0052:65-133, +0057, +0068, +0069, +0071, +0196, +0197 | ReplacingMergeTree(ver) | `(chain, token)` | `tuple()` | DoubleDelta+ZSTD on `launch_time` | none | 1000 | Token dimension; rewritten whole on every change (`W:1439`, `indexer.rs:3590-3640`) |
| `pools` | M/0193:21-62 | ReplacingMergeTree(ver) | `(chain, pool_id)` | `tuple()` | none | none | **none** | v4 pool identity, `init_block`, init price; has a real `block_hash` of the Initialize log |
| `holders` | M/0055:63-91 | ReplacingMergeTree(ver) | `(chain, token, holder)` | `tuple()` | none | none | 1000 | Top-100 holder balances per tracked token |
| `token_holders` | M/0056:67-131, +0069 | ReplacingMergeTree(ver) | `(chain, token)` | `tuple()` | none | none | 1000 | Per-token cohort summary |
| `wallet_cohorts` | M/0070:21-43 | ReplacingMergeTree(ver) | `(chain, token, wallet)` | `tuple()` | none | none | 1000 | Per-wallet sniper, bundler, insider, dev flags |
| `image_mirror` | M/0066:53-71, +0072 | ReplacingMergeTree(ver) | `(chain, token)` | `tuple()` | none | none | 1000 | CDN copy markers |
| `quote_assets` | M/0067:34-46 | ReplacingMergeTree(ver) | `(chain, address)` | none | none | none | **none** | Quote token symbol and decimals |
| `watermark` | M/0051:293-308, +0053 | ReplacingMergeTree(updated_at) | `chain` | `tuple()` | none | none | **none** | Main-lane checkpoint: `last_block`, `heal_*`, `backfill_floor`. No block hash column |
| `lane_cursors` | M/0193:64-77 | ReplacingMergeTree(updated_at) | `(chain, lane)` | `tuple()` | none | none | **none** | Pool-lane checkpoints; has `block_hash`, always written `""` (`P:1937`) |
| `derived_populated` | M/0064:54-64 | ReplacingMergeTree(ver) | `(chain, target)` | none | none | none | **none** | Flags that the views were back-filled by hand |
| `candles_1s` | M/0058:72-91 | AggregatingMergeTree | `(chain, token, ts)` | `toYYYYMMDD(ts)` | DoubleDelta+ZSTD on `ts` | **30 days** | **none** | Fed by `candles_1s_mv` |
| `candles_1m` | M/0060:13-32 | AggregatingMergeTree | `(chain, token, ts)` | `toYYYYMMDD(ts)` | same | **30 days** | **none** | Fed by `candles_1m_mv` from `trades`, not from `candles_1s` |
| `trader_daily` | M/0062:46-67 | AggregatingMergeTree | `(chain, token, trader, day)` | `toYYYYMM(day)` | none | **90 days** | **none** | Fed by `trader_daily_mv` |
| `candles_1s_mv`, `candles_1m_mv`, `trader_daily_mv` | M/0059, 0061, 0063 | MATERIALIZED VIEW ... TO | n/a | n/a | n/a | n/a | n/a | Insert-time folds over `trades`. **Not applied by default**: `migrate.sh` creates them only when `EVM_MV_PASS=1` and then pauses the indexer and truncates (`migrate.sh`, section "explicit pass") |

No projections anywhere. No skip index except two on `trades`: `idx_block` minmax on `block_number` and `idx_trader` bloom (`M/0051:243-244`).

**Applied by `migrate.sh`:** 0051 to 0058, 0060, 0062, 0064, 0066 to 0072, 0193, 0194, 0196, 0197. Views 0059, 0061, 0063 by the manual pass. **Not applied:** 0190 (block_ledger, reorg_log, transfers, protocol_events, plus a second `tokens` and `pools`), 0191 (candles, token_stats, native_usd_1m, token_meta, wallet_funding, audit_findings), 0192 (roles and a settings profile). 0195 and 0198 do not exist. (`k8s/testing/evm/migrate.sh`, the `for f in` list.)

---

## 3. Defects

Severity: critical = wrong data or a broken project rule; high = large cost or silent loss; medium = cost or maintenance; low = cosmetic.

| ID | Sev | Defect | Evidence |
|---|---|---|---|
| B-SCH-01 | critical | **One database for all chains.** Base rows go into `pulse_evm` beside Robinhood and BSC, keyed by a `chain` column. Same ClickHouse pod, same parts, same merge pool, same dedup budget, same retention. A Base outage, rebuild or `TRUNCATE` (the manual view pass truncates three tables, `migrate.sh`) touches Robinhood. A rebuild of one chain cannot be done without a `WHERE chain` mutation. Playbook rule: one project, one database | `bin/evm_indexer.rs:302`, `bin/evm_api.rs:45`, `M/0051:124`, `k8s/testing/evm/evm-lane.yaml:7,152` (`CLICKHOUSE_DB pulse_evm`) |
| B-SCH-02 | high | **Trades sort key does not match the writer's own reads.** Key leads with `chain, token`. The boot seed `WHERE chain=? AND block_number > ?` and the pool-lane probe `block_number BETWEEN ? AND ?` skip the second key column, so ClickHouse can use only the `chain` prefix and the `idx_block` minmax index. Each daily partition holds many parts, so each probe opens every part of every partition in range. At Base volume (ESTIMATE: at least 5 blocks/s, 3,890 new v4 pools a day, both from repo docs) the probe runs every 2 s tick. The token-led key itself is right for token pages (L1, L2), but the partition is too narrow for it: a token read touches one part set per day | `W:1361-1380`, `W:2227-2246`, `M/0051:272-280` |
| B-SCH-03 | high | **The three views are hand-made and fold every insert block.** `candles_1s`, `candles_1m` and `trader_daily` exist only after a manual pass that stops the indexer, truncates, and re-fills by day (`EVM_MV_PASS=1`). Until then every chart read falls back to `trades` (`R:2015-2025,2082,2175`). A retried insert block is folded twice, because the targets have no dedup window (B-SCH-05) and the views run on every block. The writer's RAM insert-once set exists "only because the candle views count every insert" (`W:1166-1181`) | `migrate.sh` (view pass), `M/0058` header lines 39-41, `W:1166-1181` |
| B-SCH-04 | critical (for Base) | **Pool trades never reach any derived table.** All three views filter `decimals_known = 1 AND quote_decimals_known = 1`. Pool-lane rows are written with `token_decimals = 0, decimals_known = 0` (`P:1139-1142`) and `quote_decimals_known = 1` only when the quote is native ETH (zero address) (`P:1119-1121`). On Base the verified quotes are ETH (zero), WETH and USDC (`verified_quotes.rs` `BASE_QUOTE_ASSETS`), and v4 pools quote in WETH or USDC. The read side gates every volume, price and total on the same two flags (`R:290-294,697-702,2373,2873,2957`). The token's decimals are learned later but only written to `tokens`, never back to the trade rows (`P:1225-1261`). Same defect as Robinhood finding F6 in `04a`, and Base makes it the main path | `P:1119-1142`, `M/0059`, `M/0063`, `R:290` |
| B-SCH-05 | high | **Eight applied tables have no `non_replicated_deduplication_window`:** `pools`, `quote_assets`, `watermark`, `lane_cursors`, `derived_populated`, `candles_1s`, `candles_1m`, `trader_daily`. The last three are the targets of the insert-time views (the playbook says the targets need it too: L4). No writer sends an `insert_deduplication_token` to any table, so the window only deduplicates a retry that is byte-identical, in the same order, and only until 1000 newer blocks pass | grep: zero `insert_deduplication_token`; DDL lines above |
| B-SCH-06 | high | **`trades` has no block hash, no transaction index, no sender, no `as_of_block`.** A reorg cannot be detected or repaired from stored rows. `tx_from` (the real sender) is not stored: only `trader`. The v2 design that adds `block_hash`, `tx_index`, `phase`, `block_ledger` and `reorg_log` is in migration 0190, which is not applied and has no writer. `pools.block_hash` exists (init log hash) and is the only real hash in the database | `M/0051:129-245`, `M/0190:42-105`, `M/0193:33` |
| B-SCH-07 | medium | **Unknown shown as zero.** `value_usd_e6 UInt64 DEFAULT 0`, `quote_usd_e6 UInt64 DEFAULT 0` are written 0 by every writer; "unpriced" is signalled only by `quote_usd_source = ''`. Same pattern: `fee_raw DEFAULT 0` with `fee_known`; `pools.tick Int32 DEFAULT 0` (0 is a real price tick) and `sqrt_price_x96 String DEFAULT ''`; `tokens.progress_bps DEFAULT 0`, `graduation_target_raw DEFAULT 0`; `total_supply DEFAULT 0` with `supply_known`. The flags exist for fee, supply and decimals, which is good; USD, tick and progress have no flag | `M/0051:166-170`, `row.rs:168-170`, `M/0193:36-38`, `M/0196:49-51`, `M/0197:39-41` |
| B-SCH-08 | medium | **Retention hides history.** `candles_1s` and `candles_1m` delete after 30 days, `trader_daily` after 90, with `ttl_only_drop_parts = 1`. A token older than 30 days has no stored bars; a lifetime top-traders read older than 90 days is wrong. `read.rs` gates on `derived_populated` markers and falls back to `trades`, so the cost of the fallback grows with token age (`R:1103-1106,2047`) | `M/0058:90`, `M/0060:31`, `M/0062:66` |
| B-SCH-09 | medium | **Duplicated facts (L3).** (a) `trades_secondary` copies the `trades` row shape in a second table sorted by pool, with no reader. (b) `candles_1m` and `candles_1s` both fold the same trades. (c) `holders`, `token_holders` and `wallet_cohorts` carry overlapping holder and cohort facts, all rewritten together (`indexer.rs:2491-2545`). (d) `tokens` is rewritten whole each time one field changes (media, progress, price, graduation) and `pools.token` repeats a token key. (e) `quote_assets` repeats the static verified table (`verified_quotes.rs`). (f) `image_mirror` repeats `tokens.image_uri`. Each extra copy multiplies writes and parts | tables above |
| B-SCH-10 | medium | **Types and codecs.** Addresses and hashes are `String` holding `0x` hex (42 and 66 characters) in `token`, `trader`, `pool`, `quote_token`, `tx_hash`, `holder`. No `FixedString(20)`, no `LowCardinality` on `quote_token`, no codec on any String. ESTIMATE: 2 to 3 times the bytes of binary keys before compression; not measured. `UInt128` sums in `trader_daily` and `Float64` price from `toFloat64(UInt128)` in the MV lose precision above 2^53 | `M/0051:129-170`, `M/0059` |
| B-SCH-11 | medium | **Migration identity problems.** 0190 and 0191 share numbers with unrelated Solana files (`0190_candle_repair_queue_finished_ms.sql`, `0191_creates_mint_genesis.sql`) in the same folder. `0190_pulse_evm_v2_truth.sql` throws unless `trades` is "the dev 0051 shape" (`M/0190:1-14`), and CI pins the blob id of dev's 0051 (`scripts/ci-pulse-evm-acceptance.sh:15-17`). The CI job runs only on `migrations/clickhouse/**` changes and exercises DDL, not the indexer's inserts, retries or views against real rows (L14) | `.github/workflows/pulse-evm-clickhouse.yml:6-12` |
| B-SCH-12 | high | **No raw layer and no pool state.** Nothing stores raw logs, blocks, transactions or receipts (L10), so a decoder fix or a new venue cannot be replayed. The schema also stores no liquidity, no reserves, no swap price or tick per trade, and no `ModifyLiquidity` events, so TVL and liquidity are not derivable. `pools` holds only the Initialize price | whole schema; `venues/uniswap_v4.rs` decodes `Initialize` and `Swap` only (`:211,254`) |

---

## 4. Duplicate facts and sort-key map (L2, L3)

| Fact | Copies today | Owner today | Problem |
|---|---|---|---|
| A swap | `trades`, or `trades_secondary` (never both by design), plus 3 view targets | two writers (main lane, pool lane), two dedup methods | Two owners of `trades`: main lane dedups by RAM set on `(block, log_index)`, pool lane by reading storage for `(tx_hash, log_index)` |
| Token identity and state | `tokens`, `pools.token`, `image_mirror`, `token_holders` (supply, summary) | main lane and pool lane both write `tokens` with different `ver` rules | A whole-row rewrite by either writer can erase the other's fields (`pool_lane.rs:1225-1261` comments the merge rule) |
| Candle | `candles_1s`, `candles_1m` | MVs | Both fold `trades`; 1m is not derived from 1s |
| Trader totals | `trader_daily` and a read-time scan of `trades` | MV | Token-led key; wallet reads would scan (no wallet screen on this chain per `04a`) |
| Holder state | `holders`, `token_holders`, `wallet_cohorts` | main lane | One snapshot writes all three, only for the newest 500 tokens plus wanted ones (`config.rs:272,283`) |

Sort-key problems (L2): `trades` and `trades_secondary` are sorted by token and by pool, so time-range reads need `idx_block`; `watermark` and `lane_cursors` need `FINAL`-style `ORDER BY updated_at DESC LIMIT 1` reads; `holders` leads with token (good for the holders tab) but a wallet read has no key.

---

## 5. What Base added on top (schema side)

| Item | Where | Effect on ClickHouse |
|---|---|---|
| Chain profile `base` | `st-evm-core/src/chain.rs:295-327` | None. Only a `chain = 'base'` value in the same tables |
| Base launchpad rows (zora, clanker, o1, doppler) | `st-evm-core/src/launchpads.rs:829-868` | New `venue` and `launchpad` string values; no column added |
| `tokens.launchpad` (0196), progress fields (0197) | M/0196, M/0197 | Added for Flap and v4 launchpads; Robinhood-era change inherited |
| L1 fee | `migrations/20261123200001_evm_l1_fee.sql` | **Postgres only** (`evm_orders.l1_fee_wei`, `evm_trades.l1_fee_wei`). No ClickHouse column. Indexed trades carry no gas, no L1 fee, no gas price |
| Trading chains | `migrations/20261123100001_evm_trading_chains.sql` | Postgres `evm_wallets.chain_id` allows 56 and 8453; `system_flags.base_trading_paused`. Postgres trading tables are shared across chains |

No Base-specific ClickHouse migration exists. `git diff origin/robinhood origin/Base -- migrations/clickhouse` is empty (the diff stat of `migrations` lists only the two Postgres files and their reversals).
