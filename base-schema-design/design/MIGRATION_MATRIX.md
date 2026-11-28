# MIGRATION MATRIX

| Field | Value |
|---|---|
| Purpose | One row for each old `pulse_evm` Base path (table, query, writer, decoder) and the new `base` table or statement that replaces it. The matrix proves coverage; it does not move data |
| Summary | Nothing migrates: `pulse_evm` holds zero Base rows and Base was never deployed (END_TO_END_AUDIT). The matrix has 75 rows (28 tables, 13 writers, 19 readers, 15 decoders). 67 map to a table or statement of `base`; 8 are retired or out of scope on purpose (T2, T12, T13, T20, W3, R2, R16, and the Balancer, Curve and Maverick row). 4 mapped rows carry a named gap: Flap curve trades on Base (G1), the Virtuals curve (G3), two unidentified Slipstream-style factories (H1) and wallet funding history (G2, accepted). The new schema serves more than the old one: Uniswap v2 and v3, Aerodrome v2 and Slipstream were never decoded by the old indexer |
| Status | COMPLETE |
| Owner session | Phase 4 schema design agent (sub-session of the main orchestrator) |
| Last updated | 2026-11-25 |
| Sources | audits/INDEXER_CORRECTNESS_AUDIT.md (writer map W1 to W13, decoder inventory 3.1 to 3.3); audits/QUERY_WORKLOAD_AUDIT.md (reader map ranks 1 to 17); audits/CURRENT_SCHEMA_AUDIT.md (table inventory); design/PHYSICAL_SCHEMA_DESIGN.md; design/QUERY_DESIGN.md |
| Open questions | Section 7 |
| Next actions | Orchestrator rules on the two gaps; phase 5 turns section 6 into the check list |

Old = `pulse_evm`, branch `Base` (`evm-indexer`, `ST_EVM_CHAIN=base`). New = database `base` on `feat/base-v3`. "W" = writer id and "R" = reader rank in the audits. File:line references are the audits' own.

## 1. The answer

1. **No data moves.** `pulse_evm` has no Base rows, so there is no copy, no back-fill and no dual read. The PROMPT section 8 check "old against new on the overlap" has no overlap; it is replaced by the chain checks in section 6.
2. **Every table the old Base reader used has a successor** (section 2). Where the old design duplicated a fact (`trades_secondary`, `holders` + `token_holders` + `wallet_cohorts`), the new design has one owner.
3. **Every old reader statement has a new statement** (section 4), except `/tokens/{t}/trades` and the flat board, which Robinhood P-decisions retired (no caller).
4. **Two gaps** (section 7): Flap curve trades on Base, and wallet funding.

## 2. Tables

| # | Old table (pulse_evm) | Old role | New home (base) | How | Gap? |
|---|---|---|---|---|---|
| T1 | `trades` (RMT(ver), day partitions, key chain, token, block, tx_hash, log_index) | Truth for swaps | `trades` (MergeTree, month partitions, key token, block_number, log_index) | New identity is the swap log; no `ver`, no FINAL; insert token on every write | No |
| T2 | `trades_secondary` | Swaps whose quote was not the pinned one; no reader | none | Retired (B-SCH-09). Swaps with no verified quote side stay in raw and are counted by reason; swaps with a second verified quote are ordinary `trades` rows with that `quote_token` | No |
| T3 | `tokens` (rewritten whole on every change) | Token dimension | `tokens` (identity, immutable) + `token_meta` (RPC enrichment) + `token_state` (running figures) | Three tables, three kinds of fact | No |
| T4 | `pools` (no dedup window) | v4 pool identity | `pools` (all kinds v2, v3, v4; `venue`; `factory` and `stable` with 0006) | Superset | No |
| T5 | `holders` (top 100 snapshot per token, full rewrite when dirty) | Holder balances | `balances` (signed deltas, every registered token) | Durable ledger, not a snapshot; top 100 is a read (HO1) | No |
| T6 | `token_holders` (cohort summary per token) | Holder and cohort figures | `token_state` columns (`holders`, `top10_raw`, `sniper_*`, `bundler_*`, `insider_*`, `*_known`) | Written by the fold with its position (`as_of_block`) | No |
| T7 | `wallet_cohorts` | Per-wallet sniper, bundler, insider, dev flags | `cohort_members` (`token, cohort, wallet`, detector, version) | Replaceable results, not rules (D-13). The dev flag is `tokens.creator` | No |
| T8 | `image_mirror` | CDN copy marker | `token_meta.image_uri`, `token_meta.image_key` | Marker is the key being non-empty | No |
| T9 | `quote_assets` (3 assets, no window) | Symbol and decimals | `quote_assets` (11 seeded, version column, window) | Seed generated from `verified_quotes.rs` | No |
| T10 | `watermark` (one row per chain, no hash) | Main lane checkpoint | `checkpoints` (lane, seq, block number, real block hash, fork epoch) | Hash checked on restart (L5) | No |
| T11 | `lane_cursors` (pool lane, hash always empty) | Pool lane checkpoint | `checkpoints` (same table, lane name) | One checkpoint design | No |
| T12 | `derived_populated` | Marks that views were back-filled by hand | none | Retired: views are written at insert time and refilled by `foldv3/correct.rs`; no population marker | No |
| T13 | `candles_1s` (TTL 30 days) | 1 s bars | none; served from `trades` (Q13) | Retired by design (Robinhood D-6); TTL removed (R-21) | No |
| T14 | `candles_1m` (TTL 30 days, day partitions) | 1 m bars | `candles_1m` (month partitions, no TTL, `quote_token` in key, USD columns, `usd_trades` with 0008) | | No |
| T15 | (none) | 1 h bars | `candles_1h` | New | No |
| T16 | `trader_daily` (TTL 90 days, day grain) | Per trader per day | `token_trader_stats` (lifetime sums per `token, trader, quote`) | Lifetime, not daily (D-7); no TTL | No |
| T17 | `candles_1s_mv`, `candles_1m_mv`, `trader_daily_mv` (not applied by default; double-count retries) | Insert-time folds | `candles_1m_mv`, `candles_1h_mv`, `token_trader_stats_mv` | Applied with the schema; dedup token on the source insert protects the views (L4) | No |
| T18 | `0190` `block_ledger` (not applied) | Block hashes | `blocks` (+ `checkpoints.block_hash`) | | No |
| T19 | `0190` `reorg_log` (not applied) | Reorg record | `reorg_log` | | No |
| T20 | `0190` `transfers` (not applied) | Transfer rows | none; effect kept in `balances`, raw Transfers in the archive | Retired (no reader; Robinhood 04f section 5) | No |
| T21 | `0190` `protocol_events` (not applied) | Launch and lifecycle events | `token_events` | | No |
| T22 | `0190` second `tokens` and `pools` (not applied) | Duplicates | `tokens`, `pools` | Duplicates dropped | No |
| T23 | `0191` `candles`, `token_stats`, `native_usd_1m`, `token_meta`, `wallet_funding`, `audit_findings` (not applied) | Never used | `candles_*`, `token_state`, `quote_prices_1m`, `token_meta`; funding history none; audit findings none | `quote_prices_1m` replaces `native_usd_1m` (USD book for every verified quote, not only ETH) | `wallet_funding`: see gap G2 |
| T24 | `0192` roles and settings profile (not applied) | `evm_reader` limits | the Base API connects as a read-only user with the limits in `read_v3.rs` (10 s, `max_memory`); profile setting `optimize_aggregation_in_order` (QUERY_DESIGN S-MEM) | | No |
| T25 | (none) | Raw hot tail | `blocks`, `raw_transactions` (with `l1_fee_wei`, `l1_fee_known`), `raw_logs` | New (B-SCH-12) | No |
| T26 | (none) | Run control | `ingest_log`, `reorg_log`, `correction_log`, `archive_exports` | New | No |
| T27 | (none) | Token to pool and creator to token lookups | `pools_by_token`, `tokens_by_creator` (fed by views) | New (B-QRY-05, B-QRY-10) | No |
| T28 | (none) | Board | `token_board` (TTL 7 days) | New (B-QRY-01) | No |

## 3. Writers (audit section 4)

| W | Old writer | Old table | New writer (foldv3) | New table | Behaviour change |
|---|---|---|---|---|---|
| W1 | `EvmWriter::flush_inner` (socket and walk, whole buffer, RAM set for dedup) | `trades` (+3 views) | window commit in `commit.rs`, one insert per table per window of 10 blocks | `trades` (+3 views) | Insert deduplication token and table window on every insert; window and commit depth in seconds (R-26) |
| W2 | `insert_trades_primary` (pool lane, 2,000-row chunks, check-then-write) | `trades` | same fold window | `trades` | One writer, one dedup rule (B-IDX-20). No read-then-write probe |
| W3 | `insert_trades_secondary` | `trades_secondary` | none | none | Retired with T2 |
| W4 | `write_tokens` (rows whose digest changed) | `tokens` | fold registry write on launch or first trade (R-01) | `tokens` | One row per token at registration; later changes are `token_state` and `token_meta` rows |
| W5 | `write_holders`, `write_token_holders`, `write_wallet_cohorts` (full snapshot when dirty) | `holders`, `token_holders`, `wallet_cohorts` | `balances` delta rows per Transfer; `token_state` row per window; `cohort_members` | `balances`, `token_state`, `cohort_members` | Incremental, with position; no full snapshot |
| W6 | `write_quote_assets` | `quote_assets` | seed migrations 0002, 0003 (generated from code) | `quote_assets` | A changed list is a new numbered seed |
| W7 | `write_image_mirror` | `image_mirror` | enrichment worker | `token_meta.image_key` | Terminal states (L25) |
| W8 | `insert_pools` | `pools` | fold pool registration (`on_v4_initialize`, `on_v3_pool_created`, `on_v2_pair_created`, Aerodrome) | `pools` (+ `pools_by_token` by view) | All kinds, all Base venues |
| W9 | `commit_watermark` (read-modify-write, no hash) | `watermark` | `checkpoints` insert per window | `checkpoints` | Real block hash |
| W10 | `write_lane_cursor` (hash written as empty) | `lane_cursors` | same | `checkpoints` | |
| W11 | Insert-time views | `candles_1s`, `candles_1m`, `trader_daily` | views over `trades` | `candles_1m`, `candles_1h`, `token_trader_stats` | No double count on retry (insert token) |
| W12 | Operator script `migrate.sh` pass | `derived_populated`, view tables | `foldv3/correct.rs` refill (versioned) | `correction_log` | Recorded, not manual |
| W13 | `Publisher` Redis frames before durable (queue 4,096, drops counted) | channel `pulse_events(chain)` | `foldv3/publish.rs` and `live.rs`, channel `base:pulse:events` | Redis | Correction frame on reorg; pending trader (R-25, B-API-04) |

## 4. Readers (audit section 4, ranked by old cost)

| R | Old reader | Route | Old tables | New statement | New table | QUERY_DESIGN row |
|---|---|---|---|---|---|---|
| 1 | `pulse_for` | `/{chain}/pulse` | `trades` 7 d FINAL, `tokens`, `token_holders`, `holders`, `image_mirror` | `board_sql` (replace with S-B1) | `token_board` | Q01 to Q05 |
| 2 | `board_for` | `/{chain}/board` | `trades` 7 d, `tokens`, `image_mirror` | none | none | Retired (flat board, no caller; 04b) |
| 3 | `pulse_token` | `/overview`, `/holders`, `/top-traders` | `trades` whole life, `tokens`, `token_holders`, `holders`, `image_mirror` | `state_sql` + `identity_sql` + `meta_sql` | `token_state`, `tokens`, `token_meta` | Q06 |
| 4 | `holders` | `/holders` | `token_holders`, `holders`, `wallet_cohorts`, `trades` (hash of whole history) | `holders_sql` + `trader_stats_sql` + `cohorts_sql` | `balances`, `token_trader_stats`, `cohort_members` | Q16, Q17 |
| 5 | `top_traders` | `/top-traders` | `tokens`, `trader_daily` or `trades`, `wallet_cohorts` | `top_traders_sql` (+ `cohorts_sql`) | `token_trader_stats`, `cohort_members` | Q18 |
| 6 | `dev_tokens` (two whole-chain scans) | `/dev-tokens`, and inside `/top-traders` | `tokens` | `creator_tokens_sql` + `creator_total_sql` (S-D1) + `states_sql` | `tokens_by_creator`, `token_state` | Q21, Q22 |
| 7 | `search` | `/search` | `tokens` | `search_sql` + `search_facts_sql` (S-S1) | `token_meta`, `tokens`, `token_state` | Q23 |
| 8 | `candles` (ladder or trades fallback) | `/candles` | `candles_1s`, `candles_1m`, else `trades` | `candles_sql` | `candles_1m`, `candles_1h`, `trades` | Q11 to Q14 |
| 9 | `terminal_trades` | `/terminal/{t}/trades` | `trades`, `wallet_cohorts` | `tape_sql` | `trades` | Q08 to Q10 |
| 10 | `token_windows` | `/overview` | `trades` 8 d | `windows_sql` | `candles_1m` | Q07 |
| 11 | `marks_groups` | `/marks` | `trades`, `wallet_cohorts` | `marks_sql` (bounded window, S-M1) + `cohorts_sql` | `trades`, `cohort_members` | Q15 |
| 12 | `token` | `/tokens/{t}` | `trades`, `tokens`, `image_mirror` | `identity_sql` + `state_sql` + `meta_sql` | `tokens`, `token_state`, `token_meta` | Q06 |
| 13 | `status` | `/status` | `tokens`, `watermark` | `CHECKPOINT_SQL` + `status_out` | `checkpoints`, `tokens` | Q27 |
| 14 | `token_facts`, `token_deployer`, `quote_token_of`, top-traders age read | many | `tokens` point reads | `identity_sql` (cached) | `tokens` | Q06 |
| 15 | `quote_assets` loop, `populated` | evm-api loop, `/candles` | `quote_assets`, `derived_populated` | `QUOTE_ASSETS_SQL` + `RATES_SQL`; no population check | `quote_assets`, `quote_prices_1m` | Q26 |
| 16 | `trades` | `/tokens/{t}/trades` (LIMIT up to 1,000, FINAL) | `trades` | none | none | Retired (no caller, B-QRY-12) |
| 17 | Trading path (`adapters.rs`: `CURVE_SQL`, `LISTING_SQL`, `POOLS_OF_TOKEN_SQL`) | `/evm/{chain}/trade/*` | `tokens`, `pools` (scan of the chain) | `TOKEN_SQL`, `STATE_SQL`, `POOLS_OF_TOKEN_SQL` (S-P2), `POOL_BY_ID_SQL` as Base copies | `tokens`, `token_state`, `pools_by_token`, `pools` | Q24, Q25 |
| 18 | `/terminal/{t}/funding`, `/wallets/{w}/balances` | RPC only | none | RPC | none | Q28 |
| 19 | `/terminal/{t}/open` (six cores in parallel, 20 to 25 statements) | bundle | all above | the same statements, each by its own route switch (`V3Routes`) | as above | about 12 statements (QUERY_DESIGN 3.1) |

## 5. Decoders (audit section 3)

| Old decoder (file) | Emitted | New decoder | New rows | Gap? |
|---|---|---|---|---|
| Uniswap v4 `Initialize`, `Swap` (`uniswap_v4.rs:211,254`) | `pools`, `trades` | `on_v4_initialize`, `on_v4_swap` with the Base PoolManager (`base_venues.rs`) | `pools`, `trades`, `token_events` | No |
| Flap Portal (`flap.rs:42`, `BASE_CURVE_VENUES`) | `trades`, `tokens` | none on Base: `robinhood_venues = false` and `base_launch.rs` names Flap only as a reference | none | **G1**: Flap emits 6.1 k logs a day on Base (MEASURED, workload 6.3) |
| Zora launch proof (`abi/zora.rs`) | `tokens`, `pools.venue` | `base_launch.rs` per-pool proof | `tokens`, `token_events` | No |
| Clanker v4 and v5 (`abi/clanker.rs`) | same | `base_launch.rs` | same | No |
| o1 (9 factories) | same | `base_launch.rs` | same | No |
| Doppler incl. Bankr (Airlock) | same | `base_launch.rs`, Airlock from the chain profile | same | No (workload finding 6: never read the module constant) |
| Long.xyz naming (`SHARED_HOOK_FRONTENDS`) | `pools.venue` | `base_launch.rs` naming | `pools.venue` | Verify |
| ERC-20 `Transfer` (`holder_ledger.rs`, newest 500 tokens) | `holders` | fold Transfer path for registered tokens, minus pure quotes (`registered_transfers_except`) | `balances` | No |
| Uniswap v3 and clones | not decoded | `on_v3_pool_created`, `on_v3_swap` | `pools`, `trades` | **H1** (DATA_MODEL): two unidentified Slipstream-style factories carry 39 percent of swaps |
| Uniswap v2 and clones | not decoded | `on_v2_pair_created`, `on_v2_swap`, `on_v2_sync` | `pools`, `trades` | No |
| Aerodrome v2 | not decoded | `aerodrome.rs` | `pools`, `trades` | No |
| Aerodrome Slipstream | not decoded | `aerodrome.rs` (original factory only) | `pools`, `trades` | H1 |
| Virtuals | not decoded | `base_launch.rs` launch; curve trades not decoded (B-P13-02) | `tokens` | Curve trades: open |
| Flaunch | not decoded | `base_launch.rs` (creator is the zap, B-P13-03) | `tokens` | Creator written as zero |
| Balancer, Curve, Maverick, aggregators | not decoded | none | none | Out of scope (no verified-quote pairs counted); aggregators are routers, not venues |

## 6. How coverage is proved (replaces the old-against-new check)

Because there is no old data, each row above is checked against the chain and against itself.

| Check | Method | Replaces |
|---|---|---|
| Stored trades equal decoded trades; 0 duplicate `(block_number, log_index)` | Replay a sample of blocks (RPC recount, public RPC allows block and receipt calls) and compare counts and keys | T1 old-vs-new |
| Bars and trader totals carry exactly the trade count | `sum(trades)` over `candles_1m` and over `token_trader_stats` against `count()` of `trades` for the token | T14, T16 |
| Token state equals a recount from trades for every traded token | Robinhood check, copied | T3, T6 |
| Holder counts equal positive balances minus the designed exclusions | `balances` against `token_state.holders` | T5 |
| Every launchpad token has a launch event and a launchpad name | `tokens` join `token_events` | W4 |
| No known router is a trader | `trader` not in `BASE_ROUTERS`; share by `trader_step` | R5, R9 |
| No unknown stored as zero | Per field of DATA_MODEL section 5: flag columns present and read | all |
| Blocks contiguous after hand-over | `blocks` gaps query, `checkpoints` hash chain | W9, W10 |
| Every reader statement of section 4 runs on a loaded database and meets QUERY_DESIGN section 3 | BM list in PHYSICAL_SCHEMA_DESIGN section 10 | R1 to R19 |

## 7. Gaps and open questions

| Id | Gap | Evidence | Options | Recommendation |
|---|---|---|---|---|
| G1 | Flap curve trades on Base: the old lane decoded them (`flap.rs`), the new fold does not on Base | `chain.rs` `robinhood_venues: false`; workload 6.3: Flap 6.1 k logs a day | (a) add the Flap decoder to the Base profile (it exists in the repo for Robinhood); (b) leave Flap tokens as plain pool tokens after graduation and skip the curve | Decide after the measured Flap share of trades (S-02 has no Flap line). The decoder exists, so (a) is a profile flag plus fixtures |
| G2 | Wallet funding history (`wallet_funding` in the unapplied 0191) | Never applied; the `funding` route reads RPC | None needed; RPC serves it | Accept: no table |
| G3 | The Virtuals curve and its trades | B-P13-02 | Decode later | Open item already tracked |
| G4 | `candles_1s` retired | Robinhood D-6 | Served from `trades` | Accepted limitation (Q13 reads at most about 140 k rows) |

Questions for the orchestrator: (1) G1 rule; (2) accept that `trades_secondary` has no successor (swaps without a verified quote side are not stored as rows).
