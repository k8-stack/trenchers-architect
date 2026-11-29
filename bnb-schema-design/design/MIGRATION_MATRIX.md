# BNB migration matrix: old `pulse_evm` to new `bnb`

**Purpose.** Map every table, view, read statement and writer that branch `origin/BNB` has on the shared database `pulse_evm` to what replaces it on `bnb` (`origin/feat/bnb-v3`), so no reader or writer is moved by renaming and nothing is dropped without a stated reason.

**Summary.** None of the 16 live tables, 3 views, 19 reader statements and about 25 bookkeeping statements of the old BNB lane can be pointed at `bnb` by renaming. 8 tables map to a new table, 3 are split by owner, 6 disappear, and the dead schema (0190 to 0192) is not carried. **No data is migrated**: BNB has no row in `pulse_evm` on the test cluster (MEASURED), so `bnb` is built from raw and the old lane retires.

**Status.** COMPLETE (mapping only; nothing was changed).

**Owner session.** bnb-schema phase 3+4 design agent.

**Last updated.** 2026-11-25.

**Sources.** `audits/CURRENT_SCHEMA_AUDIT.md` (sections 3 and 4), `audits/QUERY_WORKLOAD_AUDIT.md` (Q1..Q16, T1..T5, B1..B10, write map), `audits/API_AND_FRONTEND_AUDIT.md`, `audits/INDEXER_CORRECTNESS_AUDIT.md`, `design/QUERY_DESIGN.md`, `design/PHYSICAL_SCHEMA_DESIGN.md`; Robinhood `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md` as the template; `DECISIONS.md` D2.

**Open questions.** (1) Does production `pulse_evm` hold chain `bsc` rows? It could not be read (INF-07); if it does, an overlap comparison needs read access first (section 6). (2) When the old BNB lane stops writing (its deployment, `ST_EVM_CHAIN=bsc` in `evm-lane.yaml`). (3) Frontend work for BNB has no owner (API-01).

**Next actions.** B04 applies the DDL; the API task ports each row of section 3; the integration task retires the old lane after the overlap check (section 6).

Labels: MEASURED, CODE, ESTIMATE as elsewhere. Old row counts and sizes are Robinhood's on ft-1 (the only data `pulse_evm` holds).

---

## 1. The answer in short

1. **Replace, do not rename.** Every old table carried `chain`, `ver`, `is_deleted`, `decimals_known` and text hex; every new table is chain-free, binary and flag-based.
2. **One owner per old fact.** The old `tokens` row mixed chain facts, RPC facts and running figures; the new design has `tokens`, `token_meta`, `token_state`.
3. **Ten of the old indexer's bookkeeping reads disappear** because the state they rebuilt is stored.
4. **No data moves.** Section 6 explains why and what comparison replaces it.
5. **PancakeSwap v2 pair trades stop being invisible** (SCH-04): the new `trades` carries no `decimals_known` filter; decimals are applied at the API.

---

## 2. Tables and views

| Old object (`pulse_evm`) | Old role | Old rows / size (ft-1, Robinhood only; MEASURED) | New object | Kind of change | Data move |
|---|---|---|---|---|---|
| `trades` (ReplacingMergeTree(ver), key `(chain, token, block_number, tx_hash, log_index)`, day partitions, `FINAL` on every read) | all trades | 8,309,413 / 908 MiB | `trades` (MergeTree, key `(token, block_number, log_index)`, quarter partitions) | replaced; amounts `UInt128` text to `UInt256`; `value_usd_e6`, `quote_usd_e6` (always 0) to `usd_per_quote_raw` + `usd_source`; `decimals_known` filters removed; `tx_from`, `fee_known` added | none |
| `tokens` | identity, metadata, running counters, progress (34+ columns, 8 `ALTER`s) | 194,203 / 45 MiB | split: `tokens` (immutable chain facts), `token_meta` (RPC facts, own writer), `token_state` (figures with position) | split by owner (L3) | none |
| `holders` (top 100 of about 1,000 tracked tokens) | holder snapshot | 2,544,472 / 122 MiB | `balances` (signed sums, every token except verified quote assets) | replaced; snapshot to ledger | none |
| `token_holders` | holder summary | 139,312 / 7 MiB | columns of `token_state` (`holders`, `top10_raw`, `creator_balance_raw`, `ledger_ok`) | folded in | none |
| `wallet_cohorts` | sniper, bundler, insider flags | 550,919 / 24 MiB | `cohort_members` (result + detector + version) and nine `token_state` columns | replaced | none |
| `image_mirror` | CDN marker | 134,881 / 16 MiB | `token_meta.image_key`, `image_uri` | folded in | none |
| `quote_assets` | verified quotes | 70 / 6 KiB | `quote_assets` (7 rows, list version 1, `0002_bnb_quote_seed.sql`) | replaced; BNB's own list | none (reseeded) |
| `pools` | v4 pools | 1,066 / 327 KiB | `pools` (kinds v2, v3, v4, infinity_cl, infinity_bin) + `pools_by_token` | extended; sorted by pool id, copy by token | none |
| `v2_pairs` (BNB only, migration 0198) | followed PancakeSwap v2 pairs, 5,000 cap | not on ft-1 | `pools` with `kind = 'v2'` | replaced; no RAM cap | none |
| `trades_secondary` | swaps against a second quote | 2,355 / 290 KiB; no reader | none | dropped (04b J22); trades against any verified quote go to `trades` | none |
| `lane_cursors`, `watermark` | per-lane cursors, read-modify-write, no hash | 3 and 1 rows | `checkpoints` (append only, real block hash) + `ingest_log` | replaced | none |
| `derived_populated` | marker for the manual view pass | 0 rows | none | dropped; views exist from the first insert | none |
| `candles_1s`, `candles_1s_mv` | 1-second bars, 30-day TTL | 0 rows | none (sub-minute from `trades`) | dropped (D-S19) | none |
| `candles_1m` (old), `candles_1m_mv` | 1-minute bars, 30-day TTL, fed from `candles_1s` | 0 rows | `candles_1m` + `candles_1m_mv` (from `trades`, no TTL, quarter partitions) | replaced | none |
| `trader_daily`, `trader_daily_mv` | per-day trader sums, 90-day TTL | 0 rows | `token_trader_stats` + `token_trader_stats_mv` (lifetime) | replaced | none |
| 0190 to 0192 tables: `block_ledger`, `reorg_log`, `transfers`, `protocol_events`, `candles`, `token_stats`, `native_usd_1m`, `token_meta`, `wallet_funding`, `audit_findings`, 4 roles, 1 profile | never applied, no writer, no reader (SCH-06) | not on ft-1 | none (`reorg_log` and `token_meta` exist in `bnb` with new definitions) | not carried | none |
| New with no old counterpart | | | `blocks`, `raw_transactions`, `raw_logs`, `token_events`, `quote_prices_1m`, `candles_1h`, `token_search`, `tokens_by_creator`, `pools_by_token`, `token_board`, `ingest_log`, `reorg_log`, `correction_log`, `archive_exports` | new | built from raw |

---

## 3. Reads (old statement to new statement)

Old ids are the audit's (Q = API, T = trading path, B = bookkeeping). New ids are `QUERY_DESIGN.md`.

### 3.1 API reads

| Old | Old statement (`origin/BNB`) | New | What changes for the caller |
|---|---|---|---|
| Q1 `pulse_for` | 7 days of all trades with `FINAL` plus whole-chain `tokens`, `token_holders`, `holders` x2, `image_mirror` | B1 + B2 + QR1 | One table of the active set; counters are lifetime; 24-hour volume from the state row; the `?launchpad=` filter moves to the browser or one `AND launchpad IN (...)` |
| Q2 `board_for` | flat board | B1 | route dropped (diagnostic only) |
| Q3 `token` | whole-chain `tok_lite` and `mir` joined to one token | T2 + T1 + B2 | point reads; cached |
| Q4 `trades` | newest trades with `FINAL` | TP1 / TP1a | no FE caller; may be dropped |
| Q5 `terminal_trades` | tape with `FINAL` and wallet cohorts | TP1a, TP2, TP3 + CM1 | cohort flags matched in the API |
| Q6 `token_windows` | 8 days of the token's trades | H2 | 1,440 bars at most |
| Q7 `pulse_token` | the board statement for one token, whole history | T2 + T1 + B2 + CM1 | |
| Q8 `holders` | hash of the token's whole trade history | HO1 + HO2 + CM1 | needs profile custodians (DES-19) |
| Q9 `top_traders` | `trader_daily` or whole history, 3 statements | TT1 | lifetime, one statement |
| Q10 `candles` | ladder or trades fallback, `WHERE dk = 1` | C1, C2, C2U, C3 | v2 pair trades are included |
| Q11 `marks_groups` | `trades FINAL` + cohorts | M1 + CM1 | |
| Q12 `search` | aggregate all tokens, prefix filter | S1 + B2 + S3; S2 for an address | prefix of 3 characters or more |
| Q13 `dev_tokens` | 3 statements, 2 over the whole chain | D1 + D2 | |
| Q14 `status` | `tokens` + `watermark` | K1 + T1 | "history loaded" is one global checkpoint |
| Q15 small point reads (`quote_assets`, `token_facts`, ...) | | T1, T2, `quote_assets` | |
| Q16 `populated` | marker check | none | dropped |

### 3.2 Trading path (`st-api`)

| Old | Old statement | New | Note |
|---|---|---|---|
| T1 `CURVE_SQL` | `tokens` point read | T1 | `tokens.curve`; zero address = none |
| T2 `LISTING_SQL` / `LISTING_FLAGGED_SQL` | `tokens` + `v2_pairs` count by token | T1 + P3 (`token_state.graduated`, `graduated_block`, `as_of_block`) + P2 | the three-way OR for "graduated" goes; the state row says it, with its age |
| T3 `POOLS_OF_TOKEN_SQL` | scan `pools` | P2 | by token; no refusal above 8 pools |
| T4 `POOL_BY_ID_SQL` | point | P1 | |
| T5 `V2_PAIRS_OF_TOKEN_SQL` | scan `v2_pairs`, 5,000 cap | P2 | `kind = 'v2'` rows of the same table |

### 3.3 Bookkeeping reads of the old indexer (19 kinds in Robinhood; same set plus v2 here)

| Old | What it rebuilt | New | Fate |
|---|---|---|---|
| B1 `read_max_ver` | version counter | none | gone (state `version` and insert tokens) |
| B2 `seed_inserted_from_storage` | the in-RAM insert-once set | none | gone (insert tokens, state position) |
| B3 `stored_trade_keys` | dedup per lane tail | none | gone |
| B4 `stored_launches_sql` | newest 5,000 launches | K2 + K7 | hot set from the board |
| B5 `graduated_tokens_sql` | graduated tokens for the v2 lane | K7 (graduated rows of the board) | v2 lane replaced by the pool registry |
| B6 `pool_launches_sql` | tokens with no curve plus pools | K8 | |
| B7 token and curve sets | `token IN ?`, `curve IN ?` (no index on `curve`) | K12 (`token IN`); `curve IN` not needed: the launchpad events name the token (UNVERIFIED for Flap and four.meme; B03 to confirm) | |
| B8 `stored_holder_sets_sql` | holder sets for catch-up | K3 | on first touch only |
| B9 `v2_pairs_sql`, `evicted_sql` | followed pairs, eviction | K8, K11 | |
| B10 `read_cursors`, `read_watermark`, `read_lane_cursor`, `read_pool`, `read_quote_assets`, `read_wallet_cohorts`, `read_image_mirrored`, `read_token_media` | cursors, small tables, whole `tokens` and `image_mirror` | K1, K6, K9, K10, K11, T1, `quote_assets`, CM1 | whole-table scans gone |

---

## 4. Writers

| Old writer (`writer.rs` and lanes) | Old tables | Old behaviour | New writer | New tables |
|---|---|---|---|---|
| main lane `flush_inner` (1479) | `trades` | batched RowBinary insert, no token; RAM set | fold window commit | `trades` (+ 3 views), one insert per window with a token |
| `write_tokens*` (1529 to 1585) | `tokens` | full row per known token per commit (242 B) | fold: `tokens` on launch only; `token_state` once per touched token per window | `tokens`, `token_state` (+ `token_board`) |
| `write_holders`, `write_token_holders` (1626, 1646) | `holders`, `token_holders` | snapshot of the RAM ledger | fold: signed deltas | `balances`, `token_state` columns |
| `write_wallet_cohorts` (1662) | `wallet_cohorts` | snapshot | fold detectors | `cohort_members` |
| `write_quote_assets` (1588) | `quote_assets` | boot write | seed file | `quote_assets` |
| `write_image_mirror` (1878) | `image_mirror` | mirror job | enrichment worker (single writer of `token_meta`) | `token_meta.image_key` |
| pool lane (`pool_lane.rs`; 2255, 2318, 2340) | `pools`, `trades_secondary`, `trades`, `lane_cursors` | own loop, cursor, version scheme | same ordered pass as everything | `pools`, `trades` |
| v2 lane (`v2_lane.rs`; 1986, 2362) | `v2_pairs`, `trades` (flags 0) | pair row first, `PAIR_CAP` 5,000 | same ordered pass; pairs are `pools` rows | `pools`, `trades` |
| `commit_watermark` (2182) | `watermark` | read-modify-write, no hash | window commit | `checkpoints`, `ingest_log` |
| `migrate.sh` view pass | `derived_populated`, truncates three stores | manual, chain-blind | none: views exist with the schema | |
| ClickHouse views | `candles_1s`, `candles_1m`, `trader_daily` | fold every insert, no window, TTL | views from `trades`, window on every target, no TTL | `candles_1m`, `candles_1h`, `token_trader_stats` |
| nothing | | no raw capture | fold | `blocks`, `raw_transactions`, `raw_logs` |
| nothing | | no quote rates stored | fold | `quote_prices_1m` |

---

## 5. Components

| Component | Old (`origin/BNB`) | New | Kind | Depends on |
|---|---|---|---|---|
| Indexer | `evm-indexer` (`ST_EVM_CHAIN=bsc`), shared `pulse_evm` | `evm-fold` with the BNB profile, database `bnb` (D2) | exists; decoders and constants needed (B03, `SCHEMA_CHANGES_FOR_B04.md` section 3) | B03 |
| Decoders | launchpad curves, Pancake v2 pairs of graduated tokens, a v4 lane | the eight venues of `REQUIREMENTS.md` section 5 | code | B03, B03X |
| Read API | `evm-api` `read.rs` on `pulse_evm` | `read_v3.rs` on `bnb` via `ST_EVM_API_DB_V3` (B06 merged) | exists; section 4 of `SCHEMA_CHANGES_FOR_B04.md` | B04 |
| Trading path | `st-api` `adapters.rs` | `bnb_sql` (B10 merged), P2 with no cap | exists; one statement change | B04 |
| Live push | `publisher.rs`, channel `bsc:pulse:events` | `foldv3/live.rs` with its own channel prefix (B01-02, B06-03) | code | decoders |
| Frontend | none for BNB (`HOOD_CHAIN = "robinhood"`) | a chain-aware FE | not started (API-01) | API |
| Deploy | `evm-lane.yaml` (BSC lines are comments), `migrate.sh` applies 22 old files then the chain's directory | `k8s` BNB manifests; `migrations/clickhouse-bnb/` only | config | |
| Solana crate coupling | `st-indexer` pins every `pulse_evm` migration by hash (SCH-18) | `bnb` migrations are in their own directory and need no pin; verify B02's workflow | CI | |
| CI | live ClickHouse tests `#[ignore]`d (IDX-12) | `bnb-fold-clickhouse.yml` gates; floors raised (SCHEMA_CHANGES section 3) | CI | B05 |

---

## 6. Data and cut-over

| Question | Answer | Evidence |
|---|---|---|
| Is there BNB data in the old database to move? | **No** on the test cluster | MEASURED: `SELECT chain, venue, count() FROM pulse_evm.trades GROUP BY chain, venue` returned only `robinhood` rows (CURRENT_SCHEMA_AUDIT section 2); no `bsc` row in `tokens` |
| And in production? | Unknown | INF-07: production ClickHouse could not be read |
| What would be moved if there were data? | Nothing as rows: the old rows have `decimals_known = 0` for every v2 pair trade, no dollar, a different trader meaning and no block hash. A move would carry those defects into `bnb` | SCH-04, SCH-14, IDX-06 |
| How is `bnb` filled? | From raw: replay of the other engineer's archive into `bnb_raw` and the fold (D4, parked), then a hash-bearing hand-over checkpoint to live | `ARCHIVE_AND_REPLAY_AUDIT`, PROMPT section 8 |
| How is the new data checked against the old where they overlap? | Only when production `pulse_evm` becomes readable: for the overlap range, every old trade key `(token, block_number, log_index)` must exist in `bnb.trades`, and every difference must be explained by a rule (trader rule, v2 pair trades now present, dollars now stored). Until then the check is "not run", not "passed" | PROMPT section 8 last bullet |
| Order of cut-over | (1) `bnb` built and checked on the test cluster; (2) the BNB API on `bnb` in parallel with the old lane; (3) a BNB frontend; (4) stop the old BNB lane; (5) remove the BSC lines of `evm-lane.yaml` and the `pulse_evm` BNB readers | |
| Rollback | The old lane keeps writing `pulse_evm` until step 4; `bnb` is a separate database, so a rollback is to stop reading it | |
| Never done | Truncate, drop or edit `pulse_evm` (Robinhood's data lives there) | PROMPT section 2 |

---

## 7. Decisions

| ID | Decision | Rationale |
|---|---|---|
| D-S38 | No data migration from `pulse_evm`; `bnb` is built from raw; the overlap comparison runs only when production is readable and is reported "not run" until then | no BNB row exists in `pulse_evm` on the test cluster; old rows carry known defects (SCH-04, IDX-06) |
| D-S39 | The old BNB lane stays untouched and keeps writing `pulse_evm` until the BNB API and frontend run on `bnb` | D2 ("the old lane stays untouched until retirement"); gives a rollback |

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DES-23 | The "no BNB data in `pulse_evm`" fact is MEASURED on the test cluster only; production may hold BNB rows from the old lane, and the old-versus-new overlap check (PROMPT section 8) cannot run without read access | med | INF-07; section 6 |
| DES-24 | Old bookkeeping read B7 `curve IN ?` is dropped on the assumption that Flap and four.meme events name the token; if one does not, a curve address to token lookup has no index (`curve` is not in any key) | low | audit B7; section 3.3 |
| DES-25 | No frontend owner for BNB, so the new API has no consumer to compare against | high | API-01 |
