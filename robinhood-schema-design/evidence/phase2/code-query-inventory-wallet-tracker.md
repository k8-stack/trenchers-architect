# Wallet tracker: code query inventory (Phase 2)

Read-only code research. Subsystem: `st-wallet-tracker` and the ClickHouse database `wallet_tracker`.
Written 2026-11-23. No production access was used. Every claim about code has a file and line.

## Summary

- 69 named reads were found in the code. 58 hit `wallet_tracker` or system tables (S01 to S58). 8 hit `pulse.*` and 3 hit the legacy `wt.*` database. All carry `log_comment = 'wt:<name>'`.
- The five heavy tables are read by a small family of statements: whole-wallet fold reads (S01 to S04), counts and probes (S05 to S07, S12), paged reads (S08 to S11), the re-derive archive read (S25), and card head, exists and position reads (S27 to S30).
- Load is mostly internal, not user polling. In prod the KOL warmer is off, and Monitor, Live Trades and ledger status do not call the tracker (strict mode is off). The loops that read are: the writer's per-trade card writes and hot-state seeds, the 15-minute prefix check, the walker's re-derive sweep (`PARSER_VERSION` 13), rebuilds after heal jobs, and the card seed sweep.
- Eight of the 13 hashes in the brief match a statement with a unique fingerprint (section 3: M1, M2, M3, M5, M5b, M7, M8, M10). The three fold-column pairs (M4, M6, M9) are UNSURE.
- The main cost drivers, with code: every wallet read touches at least one granule in every part (59, 28, 25 parts); S25 reads `raw_tx.body` with `FINAL`; S12 scans the whole wallet before every fold; seeds count and then re-read the wallet (`events/task.rs:1397,1414`); the card head with its JSON columns is read before every card write (`card_ch.rs:1112`).
- Some measured shapes are not the deployed text (section 7).

## 0. Scope, method, and what to trust

| Item | Value |
|---|---|
| Code read | `solana-terminal` at commit `7541a10fc9` (merge of PR #4849, 2026-11-23 15:11 IST), through git objects only |
| Frontend read | `trenchers_fe` working tree, branch `fix/tre-10031-filtered-feed-live-push`, last commit `767a982b0` (2026-11-17). The deployed FE commit is not known |
| Production facts used | Only the ones in the task brief and `evidence/phase1/` (`top_shapes_7d.tsv`, `reads_by_table_6d.tsv`, `tables.tsv`, `parts.tsv`) |
| Statements inventoried | 69 named reads in total: 58 against `wallet_tracker` and system tables (S01 to S58), 8 against `pulse.trades` and the candle tables (P1 to P8), 3 against the legacy `wt.*` database (L1 to L3) |
| Other crates | No other crate issues SQL against `wallet_tracker`. `git grep` for `wallet_tracker.(raw_tx\|wallet_tx\|legs\|wallet_card\|pos_state\|...)` finds only `crates/st-wallet-tracker/` plus docs. st-api and st-botd reach the tracker over HTTP (section 1.7) |

Path aliases used below.

| Alias | Path |
|---|---|
| `SV/` | `crates/st-wallet-tracker/src/service/` |
| `CQ` | `SV/store/ch_queries.rs` (the named statements) |
| `CC` | `SV/store/card_ch.rs` (the card statements and the card store) |
| `CH` | `SV/store/ch.rs` (the ClickHouse `LedgerStore`, the code that sends the statements) |
| `DOC` | `docs/architecture/st-wallet-tracker.md` |
| `API` | `SV/api/` |
| `SA/` | `crates/st-api/src/` |
| `FE/` | `trenchers_fe/src/` |

Three things the reader should know first.

1. **Every named statement carries a name in `log_comment`.** The rule is in `CQ:1-10` and `CQ:142-144`: `log_comment = 'wt:<name>'`, set in the SETTINGS clause and again as a request option by `ch_query` (`CQ:184-188`). The card statements get theirs only as a request option, because `CH:2291-2305` builds them with the same `self.query` helper (`CH:991-1001`). So `system.query_log.log_comment` should already hold the name for every statement in section 2. A one-line join from `normalized_query_hash` to `log_comment` would replace all guesses in section 3. I could not run it. If the ops table `ch_query_shapes_hourly` dropped the comment, query_log still has it for the last 7 days.
2. **Several measured shapes are not the shapes in the deployed commit.** Two commits changed statement text after or during the 2026-11-16 to 11-22 window: `e1651d291e` (2026-11-18 17:12 IST, TRE-10211, added `card_head_exists`) and `31f56ece62` (2026-11-23 00:51 IST, `card_positions` rewritten as two stages). Others landed on 11-23 (the pending floor table, `AdvanceDelta` hot writes). See section 7.
3. **The `calls_d` column in `top_shapes_7d.tsv` may undercount.** The code path of one rederive page issues at least one `fold_page_*` read pair per raw page, and raw pages are 29,784 per day, but no `fold_*_page`-like shape has that many calls. See section 7.

## 1. How the subsystem works

### 1.1 What it is

`st-wallet-tracker` keeps an exact ledger and PnL for watched Solana wallets (`DOC:69-82`). One binary, three Deployments selected by `WT_ROLE` (`DOC:149-195`, manifests `k8s/frankfurt/apps/st-wallet-tracker.yaml:197`, `st-wallet-tracker-api.yaml:122`, `st-wallet-tracker-walker.yaml:191`).

| Workload | Replicas (prod manifests) | Job | Reads ClickHouse? | Writes ClickHouse? |
|---|---|---|---|---|
| `st-wallet-tracker` (role `writer`) | 1 | LaserStream ingest, finality, ledger writes, hot state, card writes, shadow checks | yes (seeds, card heads, checkpoints, rates, shadow) | yes (legs, wallet_tx, raw_tx, cards, logs) |
| `st-wallet-tracker-api` (role `api`) | 2 (`api.yaml:83`) | HTTP reads on :8086, fold at read, fold cache 256 MB (`api.yaml:135`) | yes | cards only (`CardSink`, `SV/api/card_summary.rs:860`) |
| `st-wallet-tracker-walker` (role `walker`) | 2 (`walker.yaml:132`) | history backfill (Helius gTFA), heal, re-derive from `raw_tx`, rebuild lane, card seed sweep | yes | yes |

### 1.2 What is ingested

- Helius LaserStream lanes W1 (tracked wallets, copy leaders) and W2 (own and bot wallets) push transactions at `processed`. They are held in RAM until the slot is confirmed (`DOC:149-195`, `DOC:197-217`).
- On confirm the writer decomposes each (transaction, wallet) pair into one `wallet_tx` row plus one `legs` row per asset, and archives the whole normalized transaction as JSON in `raw_tx.body` (`SV/writer.rs:505-519` `raw_record`; `SV/writer.rs:762-766` `admit` pushes it when `WT_RAW_ARCHIVE` is on, default on, `SV/writer.rs:191`). The body is the full `SvmTx` for every wallet in the transaction, so one transaction touching two tracked wallets is archived twice (one `raw_tx` row per wallet, key `chain, wallet, height, signature`, `schema/clickhouse/0001_init.sql:79-84`).
- The walker backfills history through Helius `getTransactionsForAddress` and writes the same three tables (`DOC:6942` onward, section 11). Heal walks fill holes recorded in `gap_log`.
- The own SOL/USD minute series (Pyth) goes to `sol_usd_minute`.

### 1.3 Tables, keys, who writes, who reads

All wallet tables sort by wallet first. `wallet_tx`, `legs`, `raw_tx` are ReplacingMergeTree partitioned by `chain` (one partition, `solana`) (`schema/clickhouse/0001_init.sql:30-84`, `parts.tsv`).

| Table | Rows (2026-11-23) | Parts / granularity | Written by | Read by (statement ids) |
|---|---:|---|---|---|
| `raw_tx` | 934 M | 59 / 1,024 | writer (stream), walker (backfill, heal) | walker re-derive only: S25 |
| `wallet_tx` | 1,599 M | 28 / 2,048 | writer, walker, re-derive | fold reads S01 to S11, probe S12, audit S13, mints S14, activity S15 to S17, feed S18 to S20, tombstones S21 |
| `legs` | 839 M | 25 / 2,048 | same | S02, S04, S09, S11, S17, S20, S22, S24 |
| `wallet_card` | 17,851 | 4 / 8,192 | writer (hot advance, invalidate), walker (whole card), api (fold card) | S27, S28 |
| `pos_state` | 35 M | 14 / 8,192 | same as `wallet_card` | S29, S30, S35 |
| `pos_ckpt` | 276 K | 10 / 256 | writer (delta), walker (lineage) | S34 |
| `wallet_bucket` | 60 M | 15 / 8,192 | same as `wallet_card` | S32 |
| `wallet_card_coverage` | 0 | tiny | api (coverage reads) | S31 |
| `wallet_card_pending` | 49 | tiny | writer | S33 |
| `gap_log`, `armed_log`, `watermarks`, `writer_epochs`, `slot_log`, `quarantine`, `sol_usd_minute`, `copy_outbox` | small | small | writer, walker | S36 to S48 |

### 1.4 What "fold" means

A fold is a pure function that turns a wallet's complete ledger (`wallet_tx` rows and `legs` rows) into PnL: moving weighted-average cost (WAC) with FIFO as a second view, positions, realized and unrealized profit, windows and calendar (`DOC:69-82`, section 8). Cost basis depends on trade order, so the fold needs every row of the wallet in order (`DOC:5126-5133`).

Three ways a fold result is produced today.

1. **Fold at read.** `GET /v1/wallets/{chain}/{addr}/pnl` first tries the stored card (`API/pnl.rs:1942` `pnl_from_card`). If the card cannot answer it folds: version probe, fold cache lookup keyed by the ledger version, else read the whole wallet and fold it (`API/pnl.rs:1159` `fold_until`, `API/pnl.rs:1010` `fly`). Any new row of the wallet changes the probe result, so the cached fold is stale after every new transaction (`API/pnl.rs:1168-1186` probe then cache `get(&identity, ledger, rate_version)`, doc comment `API/pnl.rs:1-40`).
2. **Paged fold** for wallets whose row weight exceeds the fold row budget (`FOLD_ROW_BUDGET` 1,000,000 units of 1 KiB, 861 B per tx row and 453 B per leg row, `SV/fold_cache.rs:78-98`): read page bounds, then per page count rows and read the page (`API/pnl.rs:892` `fly_paged`, `API/paged_fold.rs:447-560`). Page size default 20,000 txs (`SV/config.rs:226` `FOLD_PAGE_TXS`).
3. **Per-trade advance** (the target design, `DOC:5126-5198`). The writer keeps a hot state in RAM for each wallet that traded and advances the stored card by one trade (`SV/events/task.rs:641` `apply_hot`, `:719` `card_advanced`). A wallet too big to seed (over `WT_HOT_SEED_ROWS` = 196,607 rows, `SV/events/config.rs:49`) runs in checkpoint mode: the writer steps its stored checkpoint lineage by reading the tail above the head (`SV/events/ckpt.rs:500-640` `from_head`).

### 1.5 What `wallet_card`, `pos_state`, `pos_ckpt`, `wallet_bucket` hold

DDL in `schema/clickhouse/0006_wallet_card.sql`, `0007`, `0011`, `0012`.

| Table | Grain | Holds | Derived from |
|---|---|---|---|
| `wallet_card` | one head row per (chain, wallet, method); several versions until merged | counts, balances, `slot` and `base` of the live position set, `ver` (UInt256 built from two UInt128 halves), and the JSON columns `aggregates` and `ckpt` (the wallet-level checkpoint) | fold of `wallet_tx` + `legs`, or hot advance |
| `pos_state` | one row per (wallet, method, slot, asset) | the position `report` JSON (about 3.4 KB a row, `CC:387-390` comment), `state` open or exited, `base`, `ver`; also lineage fence rows `~fence:<base>` | same |
| `pos_ckpt` | one row per (wallet, method, slot, asset) of a checkpoint lineage | `ckpt` JSON (ZSTD(3)), the full per-asset position after its last tx, granularity 256 | fold or per-trade step |
| `wallet_bucket` | one row per 15-minute bucket of a card slot | realized native and USD, disposals, wins, losses, end balances | same |
| `wallet_card_pending` | one row per (chain, wallet, method) | the floor (height, tx index, txs) of a tx the card is still missing | writer, when a catch-up is deferred |
| `wallet_card_coverage` | one row per wallet | the coverage verdict | api coverage read |

There is no compare-and-set. The store reads the head `FINAL`, checks guards in the process, writes positions first and the head last. A read takes heads, then positions, then the newest `ver` per (wallet, slot, base), and serves a card only if no row is newer or foreign (`CC:1-98` module doc).

### 1.6 Write paths that cause reads

| Event | Reads it triggers | Where |
|---|---|---|
| A confirmed tx of a tracked wallet reaches the events task | `apply_hot`. If the hot state vouches: one card advance (`write_advance`: S27 + S28, then insert positions and head). If not: a seed (S06 + S07 counts, then S03 + S04 capped reads) or a checkpoint catch-up | `SV/events/task.rs:641-717`, `CC:1427-1530` |
| A card advance or invalidation | `newest_head`: `card_head_exists` (S27), then `card_heads` (S28) if it exists. `write_stale` and `write_full` also read `card_position_vers` (S30) | `CC:1112-1132`, `CC:1186-1198` |
| Checkpoint catch-up (wallet in checkpoint mode, at most 1,024 wallets) | head (S27+S28), page counts (S06+S07), tail (S10+S11), head again with assets (S27+S28, S30, S34), then the advance (S27+S28, S30, S35) | `SV/events/ckpt.rs:406-640`, `CC:1561-1632` |
| Every 15 min per checkpoint wallet, at most 8 per 30 s tick | prefix check: S27+S28, S30, S06 over `[0, head height]`, S10 over one height | `SV/events/ckpt.rs:84,113,1581-1620` |
| Every 5 min, one hot wallet | the "I6" check re-reads the whole wallet cold (S06+S07, S03+S04) | `SV/events/task.rs:76,978`, `:1385-1450` |
| A walk or heal job ends `done` | the rebuild lane folds the wallet and writes its card; a lineage rebuild reads size, whole ledger, version | `SV/rebuild.rs:1-100`, `SV/ckpt_lineage.rs:743-780`, `SV/walker.rs:304-345` |
| Walker rederive (parser bump) | per page: S25, S06+S07, S08+S09 (and S21+S22 when it tombstones) | `SV/history/rederive.rs:470-560` |

### 1.7 Who calls the tracker over HTTP

Only st-api and st-botd. In production (`k8s/frankfurt/apps/st-api.yaml`): `WT_TRACKER_READS=on`, `WT_TRACKER_CARD=on` (lines 466-469), `WT_TRACKER_STRICT=off` (line 476), `KOL_SCAN_WARM_ENABLED=false` (line 316). Consequences, all from code.

- The KOL and tracked-wallet scan pre-warmer (`SA/kol_scan_warmer.rs:1-60`, sweep every 120 s over about 283 KOL wallets plus up to 2,000 tracked wallets) is OFF in prod, so it is not a source of tracker load.
- Live Trades (`/trackers/trades`), Monitor (`/trackers/monitor`), the list overlay, `last-active` and `ledger/status` only call the tracker when `WT_TRACKER_STRICT` is on (`SA/routes/trackers.rs:288`, `:928`, `SA/routes/wallets.rs:996`, `SA/routes/wallet_ledger.rs:279`). Strict is off in prod, so `POST /v1/feed` (S18 to S20) and `POST /v1/monitor` are not called by st-api in prod. INFERRED from the flag, not verified against a running pod.
- What does reach the tracker: scan (`/pnl` plus `/activity`), prewarm, wallet `activity` and `transfers` pages, `created-mints`, and the `/trackers/transfers` fan-out (section 5).
- st-botd pulls `GET /internal/v1/copy/fills` (`crates/st-botd/src/copy_repair.rs:63`), served by `SV/copy/pull.rs:1-30`, which reads `copy_outbox` (S47).
- No caller of `POST /v1/portfolio`, `POST .../bot-parity` or `GET .../calendar` was found in st-api (`grep` of `crates/st-api/src`). INFERRED unused in this commit.


## 2. Every SELECT against `wallet_tracker`

### 2.0 Facts shared by the statements

- **`FINAL` plus `do_not_merge_across_partitions_select_final = 1`** on every fold, activity, feed, tombstone, full, card head, position, bucket and raw_tx read. The partition key is `chain`, one value (`solana`), so the setting changes nothing in practice. INFERRED from `parts.tsv` (1 partition) and `CQ:11-13`.
- **Sort key prefix.** Every wallet read filters `chain` and `wallet` first, so the primary key is used (the `index_use` strings in `CQ`). The cost is the shape of that index, not its absence. A wallet's rows sit in a contiguous range of each part, so one wallet read touches at least one granule in every active part. Measured rows read per call match `parts x granularity` (section 4, reason 1): raw_tx 59 x 1,024 = 60,416 (measured 57,174), wallet_tx 28 x 2,048 = 57,344 (count shape measured 60,881), legs 25 x 2,048 = 51,200 (count shape measured 47,702).
- **`FINAL` reads every non-key column of every row in those granules** before it keeps the newest version. For raw_tx that means `body` (4.6 KB per row uncompressed: 4,278,672,563,485 raw bytes / 934,310,238 rows, `parts.tsv`).
- **No `SELECT *` anywhere.** Every list is explicit. `raw_tx.body` is selected by exactly one statement: S25.
- **Time bounds.** None of the wallet reads has a time bound. Height bounds exist only on the paged, tail, activity-after, feed, tombstone and span statements.
- **SQL shown below is the text ClickHouse receives.** Rust `\` line continuations are joined and parameters stay as `{name:Type}`. It is extracted by script from the named constants, so it is exact. The first line of each SQL block (`-- name (alias:line)`) is a label I added, not part of the SQL.

Column sets used by several statements.

| Set | Contents |
|---|---|
| TXCOLS | `wallet_tx`: `height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet ... pf_other_quote, quote_fee_asset, rent_* (5), swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(...) AS intent_programs (reads the `programs` array), flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty`. 44 output columns: 43 plain and the derived `intent_programs`. No `raw_tx` columns |
| LEGCOLS | `legs`: `height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps` (25) |

### 2.1 Index

| Id | Name | Table | Main trigger | Prod shape (section 3) |
|---|---|---|---|---|
| S01 | fold_wallet_tx | wallet_tx | API fold, first card, shadow P-3 and P-5 | UNSURE (M6) |
| S02 | fold_legs | legs | same, second read | UNSURE (M6) |
| S03 | fold_wallet_tx_capped | wallet_tx | hot seed and I6 check | UNSURE (M4) |
| S04 | fold_legs_capped | legs | same | UNSURE (M4) |
| S05 | fold_page_bounds | wallet_tx | paged fold | LIKELY 13129616258584715979 |
| S06 | fold_page_tx_rows | wallet_tx | count before nearly every read | LIKELY 6721473974176673329 |
| S07 | fold_page_leg_rows | legs | same | LIKELY 14574326795838504292 |
| S08 | fold_wallet_tx_page | wallet_tx | paged fold, lineage, rederive | UNSURE (M9) |
| S09 | fold_legs_page | legs | same | UNSURE (M9) |
| S10 | fold_wallet_tx_tail | wallet_tx | checkpoint catch-up, prefix check | UNSURE (M9) |
| S11 | fold_legs_tail | legs | same | UNSURE (M9) |
| S12 | version_probe | wallet_tx | before every fold read | LIKELY 9237116371234680342 |
| S13 | span_audit_rows | wallet_tx | daily span audit | LIKELY 15772641100008798921 |
| S14 | wallet_created_mints | wallet_tx | created-mints route | not in top list |
| S15 | activity_page | wallet_tx | activity, transfers, shadow P-7 | not in top list |
| S16 | activity_page_after | wallet_tx | same, later pages | not in top list |
| S17 | activity_legs | legs | same | not in top list |
| S18 | feed_page | wallet_tx | `POST /v1/feed` (strict only) | not called in prod |
| S19 | feed_page_after | wallet_tx | same | not called in prod |
| S20 | feed_legs | legs | same | not called in prod |
| S21 | tombstone_wallet_tx | wallet_tx | rederive insert | not in top list |
| S22 | tombstone_legs | legs | rederive insert | not in top list |
| S23 | wallet_tx_full | wallet_tx | tests and round-trip only | none |
| S24 | legs_full | legs | tests and round-trip only | none |
| S25 | raw_tx_wallet | raw_tx | rederive | LIKELY 4686464304178625036 |
| S26 | explain_fold_legs | EXPLAIN | env-gated test | none |
| S27 | card_head_exists | wallet_card | every card write and checkpoint read | LIKELY 9354927670764332687 |
| S28 | card_heads | wallet_card | card read, write, sweeps | LIKELY 1014813743759486814 |
| S29 | card_positions | pos_state | card read | LIKELY 11052041998276986734 (old text) |
| S30 | card_position_vers | pos_state | card read, stamp, advance | UNSURE (M11) |
| S31 | card_coverage | wallet_card_coverage | card read | small |
| S32 | card_buckets | wallet_bucket | calendar read | small |
| S33 | card_pending | wallet_card_pending | card read | small |
| S34 | ckpt_assets | pos_ckpt | checkpoint catch-up | small |
| S35 | ckpt_torn_positions | pos_state | checkpoint advance | UNSURE (M11) |
| S36 | coverage_gaps | gap_log | coverage reads | small |
| S37 | gap_log_chain | gap_log | admin and gaps listing | small |
| S38 | gap_log_after | gap_log | heal reconciler | small |
| S39 | read_watermarks | watermarks | boot, coverage cache, feed, shadow | small |
| S40 | epoch_claim | writer_epochs | boot of writer and walker | small |
| S41 | epoch_check | writer_epochs | same | small |
| S42 | armed_set | armed_log | intake, follow-up, KOL, card seed, coverage | small |
| S43 | armed_over | armed_log | heal reconciler | small |
| S44 | quarantine_page | quarantine | admin route | small |
| S45 | slot_log_range | slot_log | finality audit (no production caller found) | none |
| S46 | sol_usd_minute_range | sol_usd_minute | rate book misses | small |
| S47 | copy_outbox_page | copy_outbox | copy pull, boot | small |
| S48 | copy_outbox_recent | copy_outbox | copy boot | small |
| S49 | legacy_fills_wallets | legacy_fills | P-5 daily list | small |
| S50 | legacy_fills_wallet | legacy_fills | P-5 | small |
| S51 | legacy_fills_wallet_count | legacy_fills | P-5 | small |
| S52 to S58 | fence and schema reads | system.*, schema_log | boot of every role | trivial |

### 2.2 Fold and ledger reads (`wallet_tx`, `legs`)

#### S01 `fold_wallet_tx` (`CQ:305`, `wt:fold_wallet_tx`)

| Field | Value |
|---|---|
| Serves | The PnL fold of one wallet: the whole `wallet_tx` side. Features: wallet scan card (via `GET .../pnl`), position, calendar and bot-parity routes when the stored card cannot answer, first card of a cold wallet, shadow checks P-3 and P-5 |
| Trigger | A fold flight that is not paged: `API/pnl.rs:1010` `fly` calls `wallet_rows` at `API/pnl.rs:1025` (miss in fold cache after the probe S12). Also `SV/walker.rs:326` (first card after a wallet's first walk page, wallets up to 5,000 txs, `walker.rs:304-345`), `SV/shadow/reconcile.rs:475` (P-3, about 100 wallets a day, `shadow/mod.rs:82-90`), `SV/shadow/legacy_diff.rs:544` (P-5, up to 480 a day), `API/portfolio.rs:804`, `API/bot_parity.rs:274` (through `load_fold`), `API/calendar.rs:254`. The two routes at the end have no st-api caller found |
| Code | `CH:847-867` `fold_reads` (tx first, then legs), `CH:1648` `wallet_rows`, wrapped in `whole_snapshot` (`CH:1497-1535`) which re-reads up to `FOLD_READ_ATTEMPTS` times when the snapshot is torn |
| Tables, columns | `wallet_tx`, TXCOLS. No SELECT *. No `raw_tx.body` |
| Predicates | `chain = {chain} AND wallet = {wallet}`: key prefix. No height bound, no time bound |
| Dedup | `FINAL`. No argMax. No join |
| Order, limit | None. `max_result_rows = 2,000,000` with `result_overflow_mode = 'throw'`, `max_execution_time = 8` |
| Rows by design | Every row of the wallet, every call. The doc says the largest wallet had 175 K legs and 1.6 M txs (`CQ:264-267`, `CQ:348-353`) |
| Cache or checkpoint in front | Fold cache (256 MB per API pod, keyed by wallet, method, ledger version from S12 and rate version). Bypassed after any new row of the wallet, after a rate-book change, when evicted, and for wallets over the budget (those go paged). The stored card answers `/pnl` first when it can (`API/pnl.rs:1942`) |
| Prod shape | Section 3: M6 first choice, M4 and M9 possible (UNSURE) |

```sql
-- fold_wallet_tx (CQ:305)
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has({intent_programs:Array(String)}, p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx'
```

#### S02 `fold_legs` (`CQ:268`, `wt:fold_legs`)

| Field | Value |
|---|---|
| Serves, trigger, code | The `legs` half of S01, always read right after it (`CH:859-863`) |
| Tables, columns | `legs`, LEGCOLS. No SELECT *. No `raw_tx.body` |
| Predicates, dedup | As S01. `FINAL`. No bound |
| Rows by design | Every leg of the wallet (about 0.5 legs per tx on average: 839 M legs against 1,599 M tx rows) |
| Cache | As S01 |
| Prod shape | Section 3: M6 first choice (UNSURE) |

```sql
-- fold_legs (CQ:268)
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs'
```

#### S03 `fold_wallet_tx_capped` (`CQ:328`, `wt:fold_wallet_tx_capped`)

| Field | Value |
|---|---|
| Serves | The hot-state seed of a wallet: its whole stored ledger, capped. Feature: per-trade card advance and Monitor positions for tracked wallets |
| Trigger | Per seed. `SV/events/task.rs:1385` `build_seed`: size count first (S06+S07, `task.rs:1397`), then `wallet_rows_capped` at `task.rs:1414`. A seed starts when `apply_hot` returns `NeedsSeed` (first trade since boot, evicted, back-off over, `task.rs:641-690`, `spawn_seed` `task.rs:784`), after a dropped state, and for the 5-minute I6 check (`task.rs:76,978`). Two seeds at once (`SEED_CONCURRENCY`, `task.rs:80`) |
| Code | `CH:871-905` `fold_reads_capped`, `CH:1657` `wallet_rows_capped`, also wrapped in `whole_snapshot` |
| Tables, columns | `wallet_tx`, TXCOLS. No SELECT *. No body |
| Predicates | `chain, wallet` prefix. No height bound. `LIMIT {cap}` where cap = `WT_HOT_SEED_ROWS` + 1 = 196,608 |
| Dedup | `FINAL` |
| Rows by design | The whole wallet up to 196,608 rows. A wallet over the cap is refused earlier by the count, so the capped read mostly runs on wallets under the cap (`task.rs:1398-1403`) |
| Cache or checkpoint in front | The hot state itself (RAM, at most `WT_UI_HOT_POSITIONS` = 50,000 positions, `k8s/frankfurt/apps/st-wallet-tracker.yaml:245`). Evicted wallets are not seeded again for one hour (`SV/events/hot.rs:67-76`). Bypassed on every writer restart, eviction, dropped state and over-budget state |
| Prod shape | Section 3: M4 first choice (UNSURE) |

```sql
-- fold_wallet_tx_capped (CQ:328)
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has({intent_programs:Array(String)}, p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} LIMIT {cap:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_capped'
```

#### S04 `fold_legs_capped` (`CQ:287`, `wt:fold_legs_capped`)

| Field | Value |
|---|---|
| Serves, trigger, code | The `legs` half of S03. Runs only if the tx read returned at most the cap (`CH:891-902`): `LIMIT` is cap minus the tx rows |
| Tables, columns | `legs`, LEGCOLS. No body |
| Predicates, dedup | As S03 |
| Prod shape | Section 3: M4 first choice (UNSURE) |

```sql
-- fold_legs_capped (CQ:287)
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} LIMIT {cap:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs_capped'
```

#### S05 `fold_page_bounds` (`CQ:353`, `wt:fold_page_bounds`)

| Field | Value |
|---|---|
| Serves | Cutting a big wallet into pages by height, for the paged fold |
| Trigger | `API/paged_fold.rs:447-452` (`pages()`, first statement). Reached from a paged API fold (`API/pnl.rs:892` `fly_paged`, a wallet over the row budget, `API/pnl.rs:1011-1017`), from the walker's whale lineage (`SV/ckpt_lineage.rs:853` `whale_lineage` through `PagedJob::run_ckpt`) and from warm folds (`API/pnl.rs:1352` `warm_round`) |
| Code | `CH:1682` `wallet_page_bounds` |
| Tables, columns | `wallet_tx`, only `height` (and the key columns for the filter). No `FINAL` |
| Predicates | `chain, wallet` prefix, no height bound |
| Order, limit | `arraySort(groupArray(height))` over the whole wallet inside the server, then every `page_txs`-th height. No LIMIT. Returns about 1 row per 20,000 txs |
| Rows by design | Every row of the wallet, every call, but only the height column. The comment says about 13 MB on the server for 1.6 M txs (`CQ:348-352`) |
| Cache | None. The paged fold repeats it on every paged fold |
| Prod shape | Section 3, M7 |

```sql
-- fold_page_bounds (CQ:353)
SELECT arrayJoin(arrayDistinct(arrayMap(i -> heights[i], range(toUInt64({page_txs:UInt32}) + 1, length(heights) + 1, toUInt64({page_txs:UInt32}))))) AS bound FROM (SELECT arraySort(groupArray(height)) AS heights FROM wallet_tracker.wallet_tx WHERE chain = {chain:String} AND wallet = {wallet:String}) SETTINGS max_threads = 2, max_execution_time = 8, log_comment = 'wt:fold_page_bounds'
```

#### S06 `fold_page_tx_rows` (`CQ:369`, `wt:fold_page_tx_rows`) and S07 `fold_page_leg_rows` (`CQ:382`, `wt:fold_page_leg_rows`)

| Field | Value |
|---|---|
| Serves | A count before reading: it sizes the memory permit, and refuses a wallet too big to hold. The same two statements are the "wallet size" read |
| Trigger | Called as a pair by `wallet_page_size` (`CH:1701-1717`) and, for `wallet_tx` alone, by `wallet_tx_count` (`CH:1719-1728`). Callers: hot seed `SV/events/task.rs:1397`, checkpoint catch-up `SV/events/ckpt.rs:520` (range from the head's height to infinity), prefix check `SV/events/ckpt.rs:1597` (range `[0, head height]`, tx table only), lineage rebuild `SV/ckpt_lineage.rs:672,699,757`, first card `SV/walker.rs:311`, paged fold once per page `API/paged_fold.rs:472`, rederive once per page and for the tail `SV/history/walk.rs:1495-1504` via `SV/history/rederive.rs:618,689` |
| Tables, columns | `wallet_tx` or `legs`, key columns only. No `FINAL` (an upper bound on purpose) |
| Predicates | `chain, wallet` prefix and `height >= {from} AND height < {to}`. With `from = 0, to = u64::MAX` the height bound does nothing and the whole wallet is read |
| Order, limit | `count()` with `LIMIT 1`. Returns 1 row |
| Rows by design | All the wallet's rows inside `[from, to)`, key columns only. For small wallets the floor of one granule per part dominates |
| Cache | None |
| Prod shape | Section 3, M5 and M6 |

```sql
-- fold_page_tx_rows (CQ:369)
SELECT count() AS n_rows FROM wallet_tracker.wallet_tx WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height < {to:UInt64} LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:fold_page_tx_rows'
```

```sql
-- fold_page_leg_rows (CQ:382)
SELECT count() AS n_rows FROM wallet_tracker.legs WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height < {to:UInt64} LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:fold_page_leg_rows'
```

#### S08 `fold_wallet_tx_page` (`CQ:412`) and S09 `fold_legs_page` (`CQ:396`)

| Field | Value |
|---|---|
| Serves | One height range `[from, to)` of a wallet: a page of a paged fold, the whole ledger of a small lineage rebuild, the "identities" read of every rederive page, the tail of a lineage |
| Trigger | `CH:908-934` `fold_page_reads`, through `wallet_rows_between` (`CH:1730`) from `API/paged_fold.rs:534` (per page), `SV/ckpt_lineage.rs:682` (tail, from the head's height, and the whole ledger for small wallets), and through `wallet_rows_between_for_rewrite` (`CH:1741`, wrapped in `settled_snapshot`, which can read twice) from `SV/history/walk.rs:1520` `stored_identities_in`, called by `SV/history/rederive.rs:630,662,698` |
| Tables, columns | `wallet_tx` (TXCOLS) and `legs` (LEGCOLS). No body |
| Predicates | `chain, wallet` prefix and `height >= {from} AND height < {to}` |
| Dedup | `FINAL` |
| Rows by design | The rows of the range. A paged fold page is about 20,000 txs (`SV/config.rs:226`). A rederive page range holds the ledger rows of the heights of 1,000 archived rows |
| Cache | None per page. A fold cache entry stands behind the whole paged fold |
| Prod shape | Section 3: M9 first choice, M4 and M6 possible (UNSURE) |

```sql
-- fold_wallet_tx_page (CQ:412)
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has({intent_programs:Array(String)}, p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height < {to:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_page'
```

```sql
-- fold_legs_page (CQ:396)
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height < {to:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs_page'
```

#### S10 `fold_wallet_tx_tail` (`CQ:453`) and S11 `fold_legs_tail` (`CQ:435`)

| Field | Value |
|---|---|
| Serves | The tail above a checkpoint head, capped. Feature: card advance for a wallet in checkpoint mode. Also the prefix check's single-height read |
| Trigger | `CH:937-968` `fold_page_reads_capped`, through `wallet_rows_between_capped` (`CH:1770`): `SV/events/ckpt.rs:532` (cap `WT_CKPT_TAIL_ROWS` = 4,096, `events/config.rs:52`) and `SV/events/ckpt.rs:1602` (range one height wide, `PREFIX_HEIGHT_ROWS_MAX`). Per trade of a checkpoint wallet, plus every 15 min per such wallet |
| Tables, columns | As S08 and S09. No body |
| Predicates | `chain, wallet` prefix, `height >= {from} AND height < {to}`, `LIMIT {cap}` |
| Rows by design | The rows from the head's height to the end: usually a few. The read itself returns at most the cap |
| Cache or checkpoint in front | This is the checkpoint: the head says what was already applied |
| Prod shape | Section 3: M9 second choice (UNSURE) |

```sql
-- fold_wallet_tx_tail (CQ:453)
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has({intent_programs:Array(String)}, p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height < {to:UInt64} LIMIT {cap:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_tail'
```

```sql
-- fold_legs_tail (CQ:435)
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height < {to:UInt64} LIMIT {cap:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs_tail'
```

#### S12 `version_probe` (`CQ:479`, `wt:version_probe`)

| Field | Value |
|---|---|
| Serves | The "has the ledger moved" probe and the fold's memory size, for every fold decision |
| Trigger | `CH:1839` `wallet_version`. Callers: `API/pnl.rs:1168` at the start of every fold-path request and every Monitor background refresh (`API/monitor.rs:644-660`), `API/pnl.rs:1355` (`warm_round`, after every walk or heal), `API/portfolio.rs:710`, `API/coverage.rs:742` (floor probe, once per walk verdict), `SV/walker.rs:1606` (rederive guard, per rederive job), `SV/ckpt_lineage.rs:690`, `SV/shadow/mod.rs:234` (size check of P-3 and P-5), `SV/marks_metrics.rs:220` |
| Tables, columns | `wallet_tx`: `recorded_at`, `leg_count` (plus key columns for the filter). Not `FINAL`, so it counts unmerged copies |
| Predicates | `chain, wallet` prefix. No bound |
| Order, limit | Aggregate, 1 row. `max_execution_time = 2` |
| Rows by design | Every row of the wallet, every call. `SV/walker.rs:1608-1616` says it "scans the whole wallet under the walker's 2 s cap" and that on prod it timed out for 17 very large wallets (TRE-10463) |
| Cache | None. Cached folds are keyed on its answer, so it runs before every cache lookup |
| Prod shape | Section 3, M3 |

```sql
-- version_probe (CQ:479)
SELECT count() AS n_rows, toUnixTimestamp64Milli(max(recorded_at)) AS max_recorded_at_ms, sum(leg_count) AS n_legs FROM wallet_tracker.wallet_tx WHERE chain = {chain:String} AND wallet = {wallet:String} SETTINGS max_threads = 1, max_execution_time = 2, log_comment = 'wt:version_probe'
```

#### S13 `span_audit_rows` (`CQ:500`)

| Field | Value |
|---|---|
| Serves | The daily audit that every coverage span still has rows in ClickHouse (`SV/history/audit.rs:1-60`) |
| Trigger | `CH:1821`, called from `SV/history/audit.rs:329`, one call per span written the day before, 120 s pass budget |
| Tables, columns | `wallet_tx`: `signature`, `is_deleted`, plus key columns. Not `FINAL` |
| Predicates | `chain, wallet` prefix and `height BETWEEN from AND to` (the span) |
| Rows by design | The span's rows. `uniqExact(signature)` reads the 88-byte signature column |
| Prod shape | Section 3, M13 |

```sql
-- span_audit_rows (CQ:500)
SELECT uniqExact(signature) AS n_rows FROM wallet_tracker.wallet_tx WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {from:UInt64} AND height <= {to:UInt64} AND is_deleted = 0 LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:span_audit_rows'
```

#### S14 `wallet_created_mints` (`CQ:514`)

| Field | Value |
|---|---|
| Serves | "Dev Tokens" for a wallet: the mints it created |
| Trigger | `GET /v1/wallets/{chain}/{addr}/created-mints` (`API/created_mints.rs:151-167`), called by st-api `SA/routes/wallets.rs:770` through `tracker_read::fetch_created_mints` (`SA/wallet_ledger/tracker_read.rs:1567`) |
| Tables, columns | `wallet_tx`: `created_mints` array, `block_time`, `is_deleted` |
| Predicates | `chain, wallet` prefix, `is_deleted = 0 AND notEmpty(created_mints)`. `FINAL` |
| Order, limit | `GROUP BY` mint, order by newest, `LIMIT {limit}` (route asks 5,001 = `CREATED_MINTS_MAX` 5,000 + 1, `API/created_mints.rs:160`). `max_rows_to_read = 2,000,000` |
| Rows by design | Every row of the wallet is read to find the few that created a mint |
| Cache | st-api side only. None in the tracker |

```sql
-- wallet_created_mints (CQ:514)
SELECT arrayJoin(created_mints) AS created_mint, toUnixTimestamp64Milli(min(block_time)) AS first_block_ms FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND is_deleted = 0 AND notEmpty(created_mints) GROUP BY created_mint ORDER BY first_block_ms DESC, created_mint ASC LIMIT {limit:UInt32} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 2, max_rows_to_read = 2000000, read_overflow_mode = 'throw', log_comment = 'wt:wallet_created_mints'
```

#### S15 `activity_page`, S16 `activity_page_after` (`CQ:531`, `CQ:552`) and S17 `activity_legs` (`CQ:575`)

| Field | Value |
|---|---|
| Serves | The wallet activity list (newest first, with legs), the Transfers tab, the activity rows of the scan card, and shadow check P-7 |
| Trigger | `CH:1857` `activity` (one tx page, then the legs of its height range, `CH:1857-1906`). Callers: `GET .../activity` (`API/activity.rs:391`), `GET .../transfers` (`API/transfers.rs:131`), `SV/shadow/completeness.rs:260` (P-7: pages of 1,000 up to 50 pages for 20 wallets an hour). st-api calls: scan card under `WT_TRACKER_CARD` reads up to 8 pages of 500 in one request (`SA/wallet_ledger/tracker_read.rs:1493,1505-1520`, `ACTIVITY_EXTRA_PAGES = 7`, row cap 500, `SA/wallet_ledger/card.rs:1575`); `SA/routes/wallet_pages.rs:661-680` for the Activity and Transfers tabs |
| Tables, columns | `wallet_tx` TXCOLS and `legs` LEGCOLS. No body |
| Predicates | S15: key prefix only. S16: key prefix plus `height <= {height}` and the tuple `(height, tx_index, signature) < (...)`. S17: `height >= lo AND height <= hi` of the page |
| Order, limit | `ORDER BY height DESC, tx_index DESC, signature DESC LIMIT {limit}` (route max 500, store max 1,000, `CH:94`). The tx read uses reverse key order |
| Rows by design | The page (501 at most) plus the per-part granule floor. The leg read covers the page's height range, which holds every leg of the wallet in it, including legs of txs not on the page if heights interleave |
| Cache | Redis scan cache in st-api for the scan card (`SA/routes/scan_cache.rs` (file exists)). The raw activity route has none in the tracker |

```sql
-- activity_page (CQ:531)
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has({intent_programs:Array(String)}, p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} ORDER BY height DESC, tx_index DESC, signature DESC LIMIT {limit:UInt32} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 4, log_comment = 'wt:activity_page'
```

```sql
-- activity_page_after (CQ:552)
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has({intent_programs:Array(String)}, p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height <= {height:UInt64} AND (height, tx_index, signature) < ({height:UInt64}, {tx_index:UInt32}, {signature:String}) ORDER BY height DESC, tx_index DESC, signature DESC LIMIT {limit:UInt32} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 4, log_comment = 'wt:activity_page_after'
```

```sql
-- activity_legs (CQ:575)
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {lo:UInt64} AND height <= {hi:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 4, log_comment = 'wt:activity_legs'
```

#### S18 `feed_page`, S19 `feed_page_after`, S20 `feed_legs` (`CQ:1270`, `CQ:1290`, `CQ:1313`)

| Field | Value |
|---|---|
| Serves | Live Trades seed: the newest txs of up to 200 wallets in one page |
| Trigger | `POST /v1/feed` (`API/feed.rs:241`, store `CH:1936`). Called by st-api only under strict mode (`SA/routes/tracker_strict.rs:329`), which is off in prod. Not a production load. INFERRED |
| Tables, columns | `wallet_tx`: TXCOLS minus `intent_programs` and `transfer_counterparty`, plus `wallet` (43 columns). `legs`: LEGCOLS plus `wallet` (26 columns) |
| Predicates | `wallet IN {wallets}` and `height >= {floor}` (floor = head minus 1,512,000 heights, about 7 days, `API/feed.rs:42`), cursor tuple for page 2 |
| Order, limit | `ORDER BY height DESC, tx_index DESC, signature DESC, wallet DESC LIMIT {limit}` (max 500). `FINAL` |
| Rows by design | The 7-day window of every wallet in the set is walked in key order per wallet, then merged |

```sql
-- feed_page (CQ:1270)
SELECT wallet, height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, flags, source, parser_version, cfg_rev, writer_epoch, ver FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND height >= {floor:UInt64} ORDER BY height DESC, tx_index DESC, signature DESC, wallet DESC LIMIT {limit:UInt32} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 4, log_comment = 'wt:feed_page'
```

```sql
-- feed_page_after (CQ:1290)
SELECT wallet, height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, flags, source, parser_version, cfg_rev, writer_epoch, ver FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND height >= {floor:UInt64} AND height <= {height:UInt64} AND (height, tx_index, signature, wallet) < ({height:UInt64}, {tx_index:UInt32}, {signature:String}, {cursor_wallet:String}) ORDER BY height DESC, tx_index DESC, signature DESC, wallet DESC LIMIT {limit:UInt32} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 4, log_comment = 'wt:feed_page_after'
```

```sql
-- feed_legs (CQ:1313)
SELECT wallet, height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND height >= {lo:UInt64} AND height <= {hi:UInt64} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 4, log_comment = 'wt:feed_legs'
```

#### S21 `tombstone_wallet_tx` (`CQ:1112`) and S22 `tombstone_legs` (`CQ:1090`)

| Field | Value |
|---|---|
| Serves | Reading the stored rows a re-derived page deletes, before inserting its tombstones |
| Trigger | `CH:789-845` `tombstoned_rows`, called from `insert_batch` (`CH:1541-1556`) only when the batch has tombstones, which only rederive pages produce (`SV/history/rederive.rs:230` `page_tombstones`). Chunks of 256 signatures (`CH:102`) |
| Tables, columns | `wallet_tx` (51 columns, including `programs`, `created_mints`, `fee_base`) and `legs` (all 34 columns, including `pool`, `pool_*_post`, `accounts_*`) |
| Predicates | `chain, wallet`, `height BETWEEN lo AND hi`, `has({signatures}, signature)`. `FINAL` |
| Rows by design | All rows of the wallet in the height range `[lo, hi]` of the chunk, filtered after reading |

```sql
-- tombstone_wallet_tx (CQ:1112)
SELECT chain, wallet, height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, fee_base, fee_priority, fee_split_src, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, is_deleted, transfer_counterparty, created_mints FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {lo:UInt64} AND height <= {hi:UInt64} AND has({signatures:Array(String)}, signature) SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 100000, result_overflow_mode = 'throw', log_comment = 'wt:tombstone_wallet_tx'
```

```sql
-- tombstone_legs (CQ:1090)
SELECT chain, wallet, height, tx_index, signature, asset, asset_kind, token_program, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, accounts_opened, accounts_closed, value_asset, value_raw, value_src, route_fee_raw, counterparty, pool, pool_base_post, pool_quote_post, flags, source, parser_version, ver, is_deleted, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {lo:UInt64} AND height <= {hi:UInt64} AND has({signatures:Array(String)}, signature) SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 100000, result_overflow_mode = 'throw', log_comment = 'wt:tombstone_legs'
```

#### S23 `wallet_tx_full` (`CQ:1066`) and S24 `legs_full` (`CQ:1050`)

| Field | Value |
|---|---|
| Serves | Exact full-row reads for the round-trip test. `wallet_rows_full` (`CH:1296`) has no production caller (`grep`: only tests at `CH:4480,4943`). Not a production load |
| Tables, columns | All columns, no SELECT *. `FINAL`, wallet prefix, no bound |

```sql
-- wallet_tx_full (CQ:1066)
SELECT chain, wallet, height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, fee_base, fee_priority, fee_split_src, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, is_deleted, transfer_counterparty, created_mints FROM wallet_tracker.wallet_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:wallet_tx_full'
```

```sql
-- legs_full (CQ:1050)
SELECT chain, wallet, height, tx_index, signature, asset, asset_kind, token_program, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, accounts_opened, accounts_closed, value_asset, value_raw, value_src, route_fee_raw, counterparty, pool, pool_base_post, pool_quote_post, flags, source, parser_version, ver, is_deleted, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:legs_full'
```

#### S25 `raw_tx_wallet` (`CQ:1153`, `wt:raw_tx_wallet`)

| Field | Value |
|---|---|
| Serves | Re-deriving a wallet's ledger from the archived transactions after a parser bump, for zero Helius credits |
| Trigger | The walker's re-derive job. `CH:1341` `raw_txs`, called through `RawTxArchive` (`SV/history/rederive.rs:287-300`), loop at `SV/history/rederive.rs:476-480` with pages of `REDERIVE_PAGE_ROWS = 1,000` (`rederive.rs:87`). Jobs come from: the automatic sweep after a `PARSER_VERSION` bump (`SV/history/rederive_sweep.rs:1-60`, 2 jobs in flight, retry 6 h, default on, priority 1; `PARSER_VERSION` is 13 since 2026-11-09, `SV/core/model.rs:224`, commit `c0887ba612`), a user prewarm of a stale wallet, and an operator |
| Tables, columns | `raw_tx`: `chain, wallet, height, signature, tx_index, block_time, source, norm_version, body`. **Selects `body`**. No SELECT * |
| Predicates | `chain, wallet` prefix and `height >= {lo} AND height <= {hi}` (the page cursor). No time bound |
| Dedup, order, limit | `FINAL` (ReplacingMergeTree on `norm_version`). `ORDER BY height, signature LIMIT {limit}` (1,000). `max_block_size = 128` to bound memory. `max_execution_time = 60`. The walker user runs at `priority = 20` |
| Rows by design | 1,000 per call by design. Rows read are larger: `FINAL` must read `body` of every row in the range in every one of the 59 parts before it can keep the first 1,000 (`CQ:1134-1152` doc comment says 3,787 rows on staging with fewer parts). A full re-derive of a wallet is `ceil(rows / 1,000)` calls, and the whole table is 934 K pages |
| Cache or checkpoint in front | A checkpoint in `wallet_derivation` (Postgres) every 20 pages: `resume_height` (`rederive.rs:705` `resume_height`, `:724` `save_checkpoint`, `:748` `clear_checkpoint`). Used only to resume a run that did not end. A wallet already recorded clean at this parser version is skipped. A parser bump invalidates all |
| Prod shape | Section 3, M1 |

```sql
-- raw_tx_wallet (CQ:1153)
SELECT chain, wallet, height, signature, tx_index, block_time, source, norm_version, body FROM wallet_tracker.raw_tx FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND height >= {lo:UInt64} AND height <= {hi:UInt64} ORDER BY height, signature LIMIT {limit:UInt32} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_block_size = 128, max_execution_time = 60, log_comment = 'wt:raw_tx_wallet'
```

#### S26 `explain_fold_legs` (`CQ:1172`)

`EXPLAIN indexes = 1` of S02, run by an env-gated test (`CH:1376`). Not a production load.

```sql
-- explain_fold_legs (CQ:1172)
EXPLAIN indexes = 1 SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:explain_fold_legs'
```

### 2.3 Card statements (`wallet_card`, `pos_state`, `pos_ckpt`, `wallet_bucket`)

#### S27 `card_head_exists` (`CC:372`)

| Field | Value |
|---|---|
| Serves | A cheap "does this wallet have a card head" before reading the whole head. Added by TRE-10211 (`e1651d291e`, 2026-11-18). Comment: "most single-card reads are of wallets that have no card ... ~2.1 M a day" (`CC:361-371`) |
| Trigger | `CC:1112-1132` `newest_head`, used by `stored()` (`CC:1175-1182`), which every card write path calls: `write_full` (`CC:1237`), `write_advance` (`CC:1427`), `Invalidate`, `Pending`, `invalidate_if_head`, `stamp`, `read_ckpt` (`CC:1634`), `read_calendar`, `ckpt_invalidated`. So: every hot advance, every invalidation, every checkpoint catch-up (about 3 times, section 1.6), every rebuild stamp |
| Tables, columns | `wallet_card`: `count()`, key filter only. No `FINAL` |
| Predicates | Full key `(chain, wallet, method)` |
| Rows by design | One granule of 8,192 rows per part: up to 4 parts, so about 4 K rows (measured 4,758) |
| Prod shape | Section 3, M8 |

```sql
-- card_head_exists (CC:372)
SELECT count() AS n FROM wallet_tracker.wallet_card WHERE chain = {chain:String} AND wallet = {wallet:String} AND method = {method:String} SETTINGS max_threads = 1, max_execution_time = 8
```

#### S28 `card_heads` (`CC:349`)

| Field | Value |
|---|---|
| Serves | Reading the head row(s) of some wallets: the card read, the write guards, the sweeps |
| Trigger | (a) `newest_head` after S27 says yes (`CC:1118-1124`); (b) `read_counted` for the cards of a batch (`CC:2414`, batched `wallet IN`, from `API/card_summary.rs:552` `stored`, from `card_read::read_heads/read_head` `API/card_read.rs:300,369`, for `/pnl`, `/positions`, `/monitor`, `/portfolio`); (c) `headed` (`CC:2134`), `unservable` (`CC:2159`) for the card seed sweep (`SV/card_seed.rs:294,406`, one tick every 30 s, pages of 256 wallets) and the rebuild stamp (`SV/rebuild.rs:1189`); (d) `CardWrite::Coverage` with `method = ''` (`CC:2361`) after every coverage read (`API/card_summary.rs:517`, `API/coverage.rs:693` (`record_coverage`)). Before TRE-10211 (a) ran for every card write whether or not a card existed |
| Tables, columns | `wallet_card`: 43 columns including the JSON columns `aggregates` and `ckpt` (the wallet-level checkpoint). `FINAL`. No SELECT *. No body |
| Predicates | `chain = {chain} AND wallet IN {wallets}` and `({method} = '' OR method = {method})`. Key prefix |
| Rows by design | The rows of the named wallets. For one wallet: its versions across the 4 parts, with every column |
| Prod shape | Section 3, M2 |

```sql
-- card_heads (CC:349)
SELECT chain, wallet, method, fold_version, height, tx_index, signature, ledger_txs, writer, stale, floor_known, floor_height, floor_tx_index, floor_signature, floor_txs, usd_final, complete, native_balance_known, native_balance_raw, last_tx_known, last_tx_ms, undated_txs, ledger_known, ledger_rows, ledger_max_recorded_at_ms, ledger_legs, rate_known, rate_boot, rate_generation, rated, slot, base, base_ver_hi, base_ver_lo, write_id, ver_hi, ver_lo, recorded_at, has_buckets, aggregates_known, aggregates, ckpt_known, ckpt FROM wallet_tracker.wallet_card FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND ({method:String} = '' OR method = {method:String}) SETTINGS max_threads = 2, max_execution_time = 8
```

#### S29 `card_positions` (`CC:398`)

| Field | Value |
|---|---|
| Serves | The open and recently exited positions of a card, for the card read |
| Trigger | `read_counted` step 2 (`CC:2454`), after S28 found a servable head |
| Tables, columns | `pos_state`: all columns including `report` (about 3.4 KB). `FINAL`. Two stages in the deployed text: the inner select reads the small columns to find the keys, the outer one reads `report` by `PREWHERE` on those keys (commit `31f56ece62`, 2026-11-23). The measured week ran the earlier single-statement text (`CC:383-397` comment: "p50 13 parts, 125 MB; p99 1.8 s") |
| Predicates | `chain`, `wallet IN`, `method`, and the (wallet, slot, base) sets of the heads, `NOT startsWith(asset, '~fence')`, `state = 'open' OR last_ms >= {exited_since_ms}` |
| Order, limit | `ORDER BY wallet, (state = 'open') DESC, last_ms DESC, asset LIMIT {per_list} BY wallet, (state = 'open')` |
| Rows by design | At most `2 x per_list` rows per wallet. Rows read by the old text: one 8,192-row granule per part of the wallet's range, with `report` |
| Prod shape | Section 3, M10 |

```sql
-- card_positions (CC:398)
SELECT chain, wallet, method, slot, asset, state, last_ms, report, base, write_id, ver_hi, ver_lo FROM wallet_tracker.pos_state FINAL PREWHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND method = {method:String} AND (wallet, slot, asset) IN (SELECT wallet, slot, asset FROM wallet_tracker.pos_state FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND method = {method:String} AND concat(wallet, '/', toString(slot), '/', toString(base)) IN {sets:Array(String)} AND NOT startsWith(asset, '~fence') AND (state = 'open' OR last_ms >= {exited_since_ms:Int64}) ORDER BY wallet, (state = 'open') DESC, last_ms DESC, asset LIMIT {per_list:UInt32} BY wallet, (state = 'open')) WHERE concat(wallet, '/', toString(slot), '/', toString(base)) IN {sets:Array(String)} AND NOT startsWith(asset, '~fence') AND (state = 'open' OR last_ms >= {exited_since_ms:Int64}) ORDER BY wallet, (state = 'open') DESC, last_ms DESC, asset LIMIT {per_list:UInt32} BY wallet, (state = 'open') SETTINGS max_threads = 2, max_execution_time = 8
```

#### S30 `card_position_vers` (`CC:447`)

| Field | Value |
|---|---|
| Serves | The consistency check of a card read: the newest `ver` per (wallet, slot, base) over every row, fences included, no `FINAL` |
| Trigger | `read_counted` step 3 (`CC:2458`), `stamp` (`CC:2100`), `unservable`, `read_calendar` (`CC:2549`), `read_ckpt` (`CC:1658`), `ckpt_advance_rows` (`CC:1576`), `slot_top` (`CC:1191`, every whole card write) |
| Tables, columns | `pos_state`: `ver_hi`, `ver_lo`, `ver` (UInt256), `asset`, `slot`, `base`. No `FINAL`. Not `report` |
| Predicates | `chain, wallet IN, method`. `GROUP BY wallet, slot, base` |
| Rows by design | Every row of the wallet in `pos_state` (all positions, all bases still unmerged) |

```sql
-- card_position_vers (CC:447)
SELECT wallet, slot, base, argMax(ver_hi, ver) AS top_hi, argMax(ver_lo, ver) AS top_lo, argMaxIf(ver_hi, ver, NOT startsWith(asset, '~fence')) AS live_hi, argMaxIf(ver_lo, ver, NOT startsWith(asset, '~fence')) AS live_lo, countIf(NOT startsWith(asset, '~fence')) AS live_rows FROM wallet_tracker.pos_state WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND method = {method:String} GROUP BY wallet, slot, base SETTINGS max_threads = 2, max_execution_time = 8
```

#### S31 `card_coverage` (`CC:462`), S32 `card_buckets` (`CC:475`), S33 `card_pending` (`CC:515`)

| Statement | Table | Trigger | Rows by design |
|---|---|---|---|
| S31 | `wallet_card_coverage` FINAL | `read_counted` step 4 (`CC:2487`), only if a head is servable | one row per wallet |
| S32 | `wallet_bucket` FINAL | `read_calendar` (`CC:2523`, `API/card_summary.rs:493-505`, for `/pnl` and `/calendar`) | all 15-minute buckets of the head's slot: the wallet's active buckets (measured average 67,565 rows read per call over 40 calls a day, `reads_by_table_6d.tsv`) |
| S33 | `wallet_card_pending` FINAL | `drop_pending` (`CC:1134`) in every card read, `stamp`, `unservable`, `Pending` writes. New in st#4828, 2026-11-23, so not in the measured window | one row per wallet |

```sql
-- card_coverage (CC:462)
SELECT chain, wallet, coverage, write_id, ver FROM wallet_tracker.wallet_card_coverage FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} SETTINGS max_threads = 2, max_execution_time = 8
```

```sql
-- card_buckets (CC:475)
SELECT chain, wallet, method, slot, bucket, base, write_id, realized_native_known, realized_native, realized_usd_known, realized_usd_e6, disposals, wins, losses, rated, last_t_ms, ver_hi, ver_lo, end_native_balance, end_position_basis_native, end_known, v2_known, v2 FROM wallet_tracker.wallet_bucket FINAL WHERE chain = {chain:String} AND wallet = {wallet:String} AND method = {method:String} AND slot = {slot:UInt8} AND (empty({buckets:Array(UInt32)}) OR has({buckets:Array(UInt32)}, bucket)) ORDER BY bucket SETTINGS max_threads = 2, max_execution_time = 8
```

```sql
-- card_pending (CC:515)
SELECT chain, wallet, method, floor_height, floor_tx_index, floor_signature, floor_txs, write_id, ver, recorded_at FROM wallet_tracker.wallet_card_pending FINAL WHERE chain = {chain:String} AND wallet IN {wallets:Array(String)} AND method = {method:String} SETTINGS max_threads = 2, max_execution_time = 8
```

#### S34 `ckpt_assets` (`CQ:1346`) and S35 `ckpt_torn_positions` (`CQ:1382`)

| Field | Value |
|---|---|
| Serves | The per-asset checkpoint rows a catch-up needs, and the torn-write guard of a delta advance |
| Trigger | S34: `CC:1634` `read_ckpt` (`SV/events/ckpt.rs:558`). S35: `CC:1561` `ckpt_advance_rows`, once per delta advance |
| Tables, columns | S34 `pos_ckpt` (the `ckpt` JSON, ZSTD(3)) joined to an `arrayJoin` of the asked assets (`LEFT JOIN ... USING (asset)`), at most 256 assets. S35 `pos_state`: `asset, ver_hi, ver_lo`, no `FINAL`, `ver > head` |
| Predicates | `chain, wallet, method, slot` and `asset IN`. Bounded by the key prefix |
| Rows by design | At most 256 rows. Only 177 S34 calls a day in the measured window (`reads_by_table_6d.tsv`); the deployed commit adds hot delta advances (`9648b36bcd`, 2026-11-23), which raises both |

```sql
-- ckpt_assets (CQ:1346)
SELECT asset, toUInt8(slot_rows > 0) AS found, row_held, row_base, row_version, row_ckpt, row_hi, row_lo, top_base, top_hi, top_lo FROM (SELECT arrayJoin({assets:Array(String)}) AS asset) AS asked LEFT JOIN (WITH toUInt256({head_hi:UInt128}) * toUInt256('340282366920938463463374607431768211456') + toUInt256({head_lo:UInt128}) AS head_ver SELECT asset, count() AS slot_rows, countIf(ver <= head_ver) AS row_held, argMaxIf(base, ver, ver <= head_ver) AS row_base, argMaxIf(ckpt_version, ver, ver <= head_ver) AS row_version, argMaxIf(ckpt, ver, ver <= head_ver) AS row_ckpt, argMaxIf(ver_hi, ver, ver <= head_ver) AS row_hi, argMaxIf(ver_lo, ver, ver <= head_ver) AS row_lo, argMax(base, ver) AS top_base, argMax(ver_hi, ver) AS top_hi, argMax(ver_lo, ver) AS top_lo FROM wallet_tracker.pos_ckpt WHERE chain = {chain:String} AND wallet = {wallet:String} AND method = {method:String} AND slot = {slot:UInt8} AND asset IN {assets:Array(String)} GROUP BY asset) AS held USING (asset) LIMIT {limit:UInt32} SETTINGS join_use_nulls = 0, max_threads = 2, max_execution_time = 8, log_comment = 'wt:ckpt_assets'
```

```sql
-- ckpt_torn_positions (CQ:1382)
SELECT asset, argMax(ver_hi, ver) AS top_hi, argMax(ver_lo, ver) AS top_lo FROM wallet_tracker.pos_state WHERE chain = {chain:String} AND wallet = {wallet:String} AND method = {method:String} AND slot = {slot:UInt8} AND base = {base:UInt64} AND NOT startsWith(asset, '~fence') AND ver > toUInt256({head_hi:UInt128}) * toUInt256('340282366920938463463374607431768211456') + toUInt256({head_lo:UInt128}) GROUP BY asset ORDER BY asset LIMIT {limit:UInt32} SETTINGS max_threads = 2, max_execution_time = 8, log_comment = 'wt:ckpt_torn_positions'
```

### 2.4 Coordination, evidence and small reads

| Id | Name (line) | Table | Trigger and code | Cadence and rows |
|---|---|---|---|---|
| S36 | coverage_gaps (`CQ:600`) | `gap_log` | `CH:2021` `wallet_gaps`, from `API/coverage.rs:671` on every coverage read (`GET coverage`, `/pnl` answers, Monitor verdict kicks), `SV/shadow/completeness.rs:329` | per request; grouped, `LIMIT {limit+1}` up to 10,001; 2,515 calls a day measured |
| S37 | gap_log_chain (`CQ:619`) | `gap_log` | `CH:1996` `gaps(None)` | admin listing; newest 10,000 groups |
| S38 | gap_log_after (`CQ:638`) | `gap_log` | `CH:1797`, `SV/history/heal.rs:926-941` | heal reconciler pages, one page per reconciler pass |
| S39 | read_watermarks (`CQ:931`) | `watermarks` FINAL | `CH:2055`; boot `SV/run.rs:781`; coverage cache `API/coverage.rs:509` (TTL 15 s, `API/mod.rs:120`); feed `API/feed.rs:234`; shadow `shadow/runner.rs:156,280,494` | per chain, whole table (157 rows) |
| S40 | epoch_claim (`CQ:940`) | `writer_epochs` | `CH:2081` `mint_epoch`, `SV/epoch.rs:137`, `SV/walker.rs:1032` | boot of each writer and walker pod |
| S41 | epoch_check (`CQ:949`) | `writer_epochs` | `CH:2115` `latest_epoch` | per fence check |
| S42 | armed_set (`CQ:965`) | `armed_log` | `CH:2129`; `SV/run.rs:782`; coverage cache `API/coverage.rs:494`; walker intake `SV/walker.rs:1952`; follow-up `SV/history/followup.rs:847`; KOL feeder `SV/history/kol.rs:704`; card seed `SV/card_seed.rs:144`; shadow `runner.rs:219,281` | whole `armed_log` (11,011 rows) grouped by wallet and lane; 6,652 calls a day measured |
| S43 | armed_over (`CQ:988`) | `armed_log` | `CH:2141`, heal reconciler `SV/history/heal.rs:623` | per lane-wide hole |
| S44 | quarantine_page (`CQ:1007`) | `quarantine` | `CH:2167`, `GET /v1/admin/quarantine` (`API/admin.rs:62`) | admin only |
| S45 | slot_log_range (`CQ:1037`) | `slot_log` | `CH:1317` `slot_log_range`; no production caller found (`grep`) | none |
| S46 | sol_usd_minute_range (`CQ:1022`) | `sol_usd_minute` FINAL | `CH:2188`, `SV/rates_ch.rs:96-116` (writer rate book miss, one read per span of at most a day) and `SV/rates_pg.rs:709` | 41,775 calls a day measured; 52 K rows in table |
| S47 | copy_outbox_page (`CQ:1553`) | `copy_outbox` | `SV/copy/outbox.rs:209`, `SV/copy/pull.rs` (st-botd pull) | on a sequence gap |
| S48 | copy_outbox_recent (`CQ:1568`) | `copy_outbox` | `SV/copy/outbox.rs:231` | writer boot |
| S49 to S51 | legacy_fills_wallets (`legacy_copy.rs:239`), legacy_fills_wallet (`:249`), legacy_fills_wallet_count (`:266`) | `legacy_fills` (0 rows in prod, `tables.tsv`) | P-5 shadow check (`SV/shadow/legacy_diff.rs:520-545`) | empty table |
| S52 to S58 | fence_macro (`CQ:1187`), fence_policy (`:1195`), fence_policy_disks (`:1205`), fence_table_policies (`:1216`), schema_merge_caps (`:1228`), schema_columns (`:1251`), schema_log_read (`:1260`) | `system.*`, `schema_log` | boot fences and schema check of every pod (`SV/store/schema.rs`) | trivial |

SQL of S36 to S58 is in appendix A.

### 2.5 Statements outside `wallet_tracker` that carry lane `wallet_tracker`

The brief says shape rows tagged lane `wallet_tracker` include `pulse.trades` (row `2167589509428799455`, 3,986 calls a day, 91,120 rows read, 6.9 returned, `top_shapes_7d.tsv`). These are the candidates. All are reads of tables owned by the indexer. They are listed so the lane is complete, not analysed.

| Id | Name (line) | Table | Trigger |
|---|---|---|---|
| P1 | candle_marks_last (`CQ:678`) | `pulse.candles_1m` | mark fallback rung 1 (`SV/marks_fallback.rs:327`, 6 mints per statement, 7 daily partitions) |
| P2 | candle_marks_newest_day (`CQ:703`) | `pulse.candles_1m_day_high` | rung 2a |
| P3 | candle_marks_on_days (`CQ:724`) | `pulse.candles_1m` | rung 2b |
| P4 | candle_day_high_complete (`CQ:754`) | `pulse.mint_daily_repair_pending`, `system.tables` | trust check |
| P5 | candle_marks_latest (`CQ:787`) | `pulse.candles_1m_last_close` | rung 1 (500 mints per statement) |
| P6 | candle_last_close_complete (`CQ:808`) | same as P4 | trust check |
| P7 | quoted_trades (`CQ:852`) | `pulse.trades` | the fold's paired-pool prices: `API/pnl.rs:544,1030`, `SV/events/ckpt.rs:586`, `API/paged_fold.rs:552`. `slot IN`, `signature IN`, argMax by `ingest_time`, bounded rows read 1,600,000 |
| P8 | seed_trades (`CQ:902`) | `pulse.trades` | provisional seed card: `SV/seed_card/ch.rs:23`. Matches `trader` through bloom index `idx_trader`; bounded to 40 M rows read |
| L1 to L3 | legacy_source_partitions, legacy_source_fills, legacy_source_coverage (`legacy_copy.rs:194,207,223`) | `system.parts`, `wt.fills`, `wt.wallet_coverage` | the one-time `legacy-copy` command, not a service loop |


## 3. Match to production hashes

Method. For each shape I computed bytes read per row (`gb_d / calls_d / rows_call`) and compared it with the column set of each candidate. I used the table facts (parts and granularity from `parts.tsv`), the rows returned per call, the pairing rule (two statements the code issues back to back have equal call counts), and the commit dates for shapes that changed.

Reading the table: **LIKELY** means a unique fingerprint (a result size, a column set or a call count that only one statement has). **UNSURE** means two or more statements fit. Every pair of fold statements (S01 to S04, S08 to S11) selects the same columns, so bytes per row cannot separate them (wallet_tx about 360 B, legs about 339 B).

| Id | Shape (table) | Calls/day | GB/day | Rows read/call | Returned/call | MB/call | B/row read | Match | Confidence |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| M1 | `4686464304178625036` (raw_tx) | 29,784 | 8,203 | 57,174 | 998 | 275 | 4,817 | S25 `raw_tx_wallet` | LIKELY |
| M2 | `1014813743759486814` (wallet_card) | 882,196 | 5,546 | 3,678 | 0.1 | 6.3 | 1,709 | S28 `card_heads` | LIKELY |
| M3 | `9237116371234680342` (wallet_tx) | 19,700 | 3,667 | 2,914,082 | 0.9 | 186 | 64 | S12 `version_probe` | LIKELY |
| M4 | `65594072733638873` (wallet_tx) with `9579474124758900158` (legs) | 126,314 / 126,305 | 3,141 / 2,317 | 69,150 / 54,283 | 5,819 / 4,876 | 25 / 18 | 360 / 338 | first choice S03+S04 capped; then S08+S09 page | UNSURE |
| M5 | `6721473974176673329` (wallet_tx) | 158,693 | 567 | 60,881 | 1 | 3.6 | 59 | S06 `fold_page_tx_rows` | LIKELY |
| M5b | `14574326795838504292` (legs) | 158,681 | 443 | 47,702 | 1 | 2.8 | 59 | S07 `fold_page_leg_rows` | LIKELY |
| M6 | `14791694169065217132` (wallet_tx) with `4991562102565562705` (legs) | 8,093 / 8,093 | 331 / 252 | 112,055 / 91,713 | 20,644 / 17,530 | 41 / 31 | 365 / 340 | first choice S01+S02 plain; then S08+S09 page | UNSURE |
| M7 | `13129616258584715979` (wallet_tx) | 12,390 | 262 | 345,926 | 6.9 | 21 | 61 | S05 `fold_page_bounds` | LIKELY |
| M8 | `9354927670764332687` (wallet_card) | 969,892 | 249 | 4,758 | 1 | 0.26 | 54 | S27 `card_head_exists` | LIKELY |
| M9 | `3122138017381494722` (wallet_tx) with legs `11695165474338797520` (9,617 calls, 160 GB, 48,940 read, 2,596 returned) | 9,618 / 9,617 | 219 / 160 | 63,292 / 48,940 | 3,317 / 2,596 | 23 / 17 | 360 / 340 | first choice S08+S09 page (rederive reads); then S10+S11 tail, S01+S02 plain | UNSURE |
| M10 | `11052041998276986734` (pos_state) | 1,561 | 204 | 37,626 | 2.6 | 131 | 3,473 | S29 `card_positions`, text before `31f56ece62` | LIKELY |
| M11 | `17906420155943458130` (pos_state), not in the brief's list | 13,407 | 50 | 40,404 | 22.2 | 3.8 | 93 | S30 `card_position_vers` or S35 `ckpt_torn_positions` | UNSURE |
| M12 | `15772641100008798921` (wallet_tx), not in the brief's list | 1,133 | 29 | 194,713 | 1 | 25.6 | 131 | S13 `span_audit_rows` | LIKELY |
| M13 | `2167589509428799455` (`pulse.trades`, lane wallet_tracker), not in the brief's list | 3,986 | 33 | 91,120 | 6.9 | 8.2 | 89 | P8 `seed_trades` or P7 `quoted_trades` | UNSURE |

### Reasoning per match

**M1 raw_tx `4686464304178625036` = S25.** Only one statement reads `raw_tx`: `CQ:1153`, reached only from `CH:1341` `raw_txs`, whose only production caller is the re-derive loop (`SV/history/rederive.rs:299`, `:476`). Its page is 1,000 rows (`rederive.rs:87`) and the shape returns 998 on average. 4,817 bytes per row read equals the 4.58 KB average uncompressed row of `raw_tx` (4,278,672,563,485 B / 934,310,238 rows). 57,174 rows read per call is `59 parts x 1,024` = 60,416 minus partial granules. 29,784 calls a day x 998 = 29.7 M archived rows a day, so a full pass of the 934 M rows is about 31 days at this rate.

**M2 wallet_card `1014813743759486814` = S28.** 0.1 rows returned per call means almost every call finds nothing. The doc comment on S27 says that is what `card_heads` did for single-card reads of wallets without a card, about 2.1 M a day, before TRE-10211 (`CC:361-371`, commit `e1651d291e`, 2026-11-18). 1,709 bytes per row read fits the table: `wallet_card` is 41.8 MB raw for 17,855 rows (2.3 KB a row) because of the JSON columns `aggregates` and `ckpt`, and S28 selects both. With `FINAL` it must read every column of the granule in each of the 4 parts. INFERRED: both M2 and M8 appear in one 7-day table, which fits a deploy of the 11-18 commit inside the window (heads before it, exists after it).

**M3 wallet_tx `9237116371234680342` = S12.** One row returned, 2.9 M rows read, 64 bytes per row. The probe reads `chain`, `wallet`, `recorded_at`, `leg_count` and has no `FINAL`; it is the only statement that reads a whole wallet and returns one row. `SV/walker.rs:1608-1616` and the doc on S12 (`CQ:474-478`) confirm the whole-wallet scan. The 2.9 M average means callers are dominated by the largest wallets (the biggest has about 1.6 M tx rows).

**M4 126 K pair.** Fold-column statements (360 B and 338 B per row). 5,819 tx rows and 4,876 legs returned means an average wallet of a few thousand txs. Candidates: S03+S04 capped seed read (every seed runs a count first, `SV/events/task.rs:1397`, then the capped read at `:1414`; 158 K counts to 126 K reads is the 80% that pass the 196,607 row cap), S08+S09 page (rederive pages and small lineage rebuilds), S01+S02 plain. The code comment at `SV/events/hot.rs:67-76` records 1,847 seed reads per 15 minutes on 2026-11-11 (about 177 K a day before the 1-hour eviction back-off). I rank capped first because of that churn. Not certain.

**M5 and M5b = S06 and S07.** Return exactly 1 row, read about 59 bytes per row (three key columns), equal call counts, 158,693 and 158,681. `CH:1701-1717` issues the pair back to back. They read about 60 K and 48 K rows per call, which is `28 x 2,048` and `25 x 2,048`: one granule per part. This is the "size count" before nearly every read (section 1.6).

**M6 8,093 pair.** Same fold columns. 20,644 txs returned is more than one full page (20,000), which a paged fold page rarely exceeds (the last page of each wallet is shorter). It fits a plain whole-wallet fold of a mid-size wallet better (S01+S02, at most 19,700 a day because the probe S12 always runs first). Page (S08+S09) second.

**M7 wallet_tx `13129616258584715979` = S05.** 6.9 rows returned: one height per 20,000 txs, so a wallet of about 140 K txs. 61 bytes per row, no `FINAL` columns (a `FINAL` read would add the 88-byte signature, `ver` and `is_deleted`). Only a paged fold calls it (`API/paged_fold.rs:450`). 346 K rows read on average, so it is run mostly for the big wallets. `API/paged_fold.rs:523-531` records that on 2026-11-22 the last page's reserve check refused about 92 big wallets an hour after their bounds and counts had run. The deployed text no longer refuses there, but a refusal for lack of room before a page read still exists (`paged_fold.rs:507-519`), so bounds and counts can be spent without a page. INFERRED.

**M8 wallet_card `9354927670764332687` = S27.** `count()` of key columns, 54 bytes per row, 1 row returned. Added by the 11-18 commit.

**M9 3.3 K pair.** Same columns. Rederive pages read the ledger range of 1,000 archived rows (S08+S09 through `stored_identities_in`, `walk.rs:1520`), which gives small results. Tail reads (S10+S11) are capped at 4,097 rows, which does not fit an average of 3,317 well. Plain fold is third.

**M10 pos_state `11052041998276986734` = S29, old text.** 3,473 bytes per row read equals the `report` column (about 3.4 KB, `CC:387`). The comment on S29 says the single-statement text read the wallet's granule from every part: p50 13 parts, 125 MB. Measured 131 MB per call. The deployed text (two stages) is a different shape and a different hash.

**M11 pos_state `17906420155943458130`.** 93 bytes per row and 22 rows returned. `report` is not read, so it is not S29. S30 returns one row per (wallet, slot, base) kept unmerged; S35 returns one row per asset. The call count (13,407) is the third most used `pos_state` read after S29. UNSURE.

**M12 wallet_tx `15772641100008798921` = S13.** One row, 131 bytes per row: key columns plus `is_deleted` plus `signature`. `uniqExact(signature)` is the only statement that reads the signature column and returns one row. Calls (1,133) match a daily audit of yesterday's spans.

**M13 pulse.trades.** The lane tag includes `pulse.trades` reads made by the tracker: P8 reads by `trader` and returns up to 5,100 rows (so 6.9 returned is low for it), P7 returns at most 1,000 and is keyed by `slot IN` and `signature IN`. UNSURE. Not analysed further.

### Statements that exist but are not in the heavy list

S14, S15 to S17, S31 to S34, S36 to S48 do not appear in `top_shapes_7d.tsv`. From `reads_by_table_6d.tsv`: `wallet_bucket` 40 calls a day, `pos_ckpt` 177, `armed_log` 6,652, `sol_usd_minute` 41,775 (`SV/rates_ch.rs:96-116`), `gap_log` 2,515, `watermarks` 673, `writer_epochs` 8,646, `wallet_card_coverage` 1,115. None is heavy.

## 4. Why it is expensive, from the code's point of view

Labels: **A** re-reads history that a checkpoint could skip. **B** reads the big body column. **C** polls a row that has not changed. **D** reads the same wallet's rows in several statements. **E** deduplicates with `FINAL` over many parts. **F** minimum read per call set by the number of parts and the granularity.

1. **F and E, the base cost of every wallet read.** Every ledger read is `FINAL` on a key `(chain, wallet, ...)` (`CQ:268-460`). A wallet has rows in nearly every part, so a call reads at least one granule per part, whatever the wallet's size: `raw_tx` 59 x 1,024, `wallet_tx` 28 x 2,048, `legs` 25 x 2,048. The measured rows read per call for the count statements (S06, S07) are 60,881 and 47,702 for a result of 1 row. The same floor makes `FINAL` read every non-key column of those rows (S01 to S04, S08 to S11 read 44 output columns of `wallet_tx`).

2. **B, the body column (M1, 8.2 TB a day; raw_tx is 39% of the read bytes of the five big tables, 9.2 of 23.8 TB in `reads_by_table_6d.tsv`, where a query that touches several tables is counted per table).** S25 selects `raw_tx.body` (`CQ:1155-1157`), `FINAL`, 1,000 rows per page, in every one of 59 parts. 275 MB of uncompressed body is read per page for 1,000 returned rows. The reads exist to re-derive the whole archive after a parser bump (`rederive_sweep.rs:1-30`: every wallet whose walked rows an older parser wrote, `PARSER_VERSION` 13, default on, 2 jobs in flight). Zero credits, but about 31 days for the whole table at the current rate. The checkpoint (`rederive.rs:705-760`) only resumes an unfinished run of the same parser; the read for each page is not reduced by it. This is A and B together.

3. **C and D, the version probe before every fold (M3, 3.7 TB).** S12 scans the whole wallet (about 2.9 M rows per call on average) at the start of every fold-path request (`API/pnl.rs:1168`), every Monitor background refresh (`API/monitor.rs:644-660`, up to 8 per poll, one per wallet per 10 s, `API/monitor.rs:78,88`; st-api does not call Monitor in prod, section 1.7), every warm-up (`API/pnl.rs:1355`), every rederive job (`SV/walker.rs:1606`), the coverage floor (`API/coverage.rs:742`), and the shadow size checks (`SV/shadow/mod.rs:234`). It is polling a row that usually has not changed. It also decides whether the next, bigger read runs.

4. **D and A, the hot-state seed (M4, 5.5 TB with its legs).** Each seed counts the wallet (S06+S07) and then reads the whole wallet again, capped but unbounded in time (S03+S04) (`SV/events/task.rs:1385-1450`). A seed happens on first trade after a boot, after eviction, after a dropped state, and on the 5-minute check (`task.rs:76`). The writer holds at most 50,000 positions (`k8s/frankfurt/apps/st-wallet-tracker.yaml:245`) and re-seeds an evicted wallet after one hour (`hot.rs:67-76`). When active wallets hold more than the budget the book thrashes: the comment records 1,847 seed reads per 15 minutes for 19 hot wallets, "half of the ClickHouse query CPU". The seed re-reads history that the stored card or its checkpoint already summarises. Every wallet that is seeded is then also card-written, which reads the head (D, point 6).

5. **D, the count before every read (M5 and M5b, 1.0 TB).** The size read (S06+S07) is issued before each seed (`task.rs:1397`), each catch-up (`ckpt.rs:520`), each lineage rebuild (`ckpt_lineage.rs:672`), each first card (`walker.rs:311`), each page of a paged fold (`paged_fold.rs:472`) and each rederive page (`walk.rs:1504`). Each count is two extra statements that read the same granules as the read that follows. The 15-minute prefix check reads `[0, head height]` of the wallet's tx table, the whole history before the head, for each of up to 1,024 checkpoint wallets (`ckpt.rs:1597`).

6. **D and E, the card head (M2 and M8, 5.8 TB).** Every card write path reads the head first (`CC:1112-1132`), and a checkpoint catch-up reads it three times (head, head with assets, advance, section 1.6). S28 selects the two JSON columns of a table whose rows are 2.3 KB each, under `FINAL`, over 4 parts. The 2.1 M a day figure of the comment comes from writes that find no card. The deployed commit asks `card_head_exists` first (M8: 0.26 MB a call instead of 6.3 MB), which moves this cost down (INFERRED effect, not measured).

7. **E, `pos_state.report` (M10, 0.2 TB).** `report` is 3.4 KB and the granularity is 8,192, so a granule is about 10 MB and one call read 131 MB for 2.6 returned rows. The two-stage text of 2026-11-23 reads `report` only for the listed keys.

8. **A, the rebuild loop after heal jobs.** `SV/rebuild.rs:79-84` states that about 38,000 heal jobs a day ended `done` on 2026-11-22, mostly for the same few wallets with open gaps, and each one queued the wallet for rebuild again. A rebuild is a probe (S12), a count (S06+S07), a whole-ledger read (S08+S09 or S01+S02) and a card write (`ckpt_lineage.rs:743-852`). The queue now coalesces, but the walker still rebuilds a wallet after every `done` job.

9. **F, paged folds of the biggest wallets (M7).** Bounds (S05) scan the whole wallet's height column on every paged fold (346 K rows on average), then each page adds its own two counts (S06, S07) before its page read. A fold refused for lack of room (`paged_fold.rs:507-519`; on 2026-11-22 about 92 big wallets an hour, `paged_fold.rs:523-531`) has already spent its bounds and counts.

10. **The `raw_tx` row is per (wallet, tx).** A transaction with two tracked wallets is stored twice with the full normalized body (`writer.rs:505-519`). 18.8 M raw_tx rows a day are inserted (`inserts_6d.tsv` per the inventory). It is not a read cost by itself, but it is why S25 is the heaviest statement.

## 5. Feature map

"Prod path" is what the code does with the production switches in `k8s/frankfurt/apps/st-api.yaml` (reads on, card on, strict off, KOL warm off).

| Product feature | Frontend trigger (file:line) | st-api route | Tracker route | Statements per request or poll | Tables | Prod path |
|---|---|---|---|---|---|---|
| Wallet scan card (hover, click, KOL list) | `FE/hooks/use-wallet-scan.ts`: on open; again 1.5 s after a `tracked_wallet_activity` frame (`:62`), 0.4 s after `cache_busted` (`:68`); re-ask 2, 4, 8 s while the answer is pending (`:79-95`); fresh for 10 s (`:102`) | `GET /wallets/{addr}/scan`, `GET /trackers/{id}/scan` (`SA/router.rs:1517,1544`), Redis cached | `GET .../pnl` and `GET .../activity` up to 8 pages of 500 (`SA/wallet_ledger/tracker_read.rs:1449,1480,1493`) | `/pnl`: card path S28 (+S33, S29, S30, S31) then S32 for the calendar (`API/pnl.rs:1942-2076`); else fold path S12, then S01+S02 or paged S05+S06+S07+S08+S09 per page; S36 for coverage. `/activity` x8: S15 or S16 + S17 each | wallet_card, pos_state, wallet_bucket, wallet_tx, legs, gap_log | live |
| Wallet prewarm on paste | `FE/hooks/use-wallet-prewarm.ts:33` (250 ms debounce) | `POST /wallets/{addr}/prewarm` (`SA/routes/wallet_ledger.rs:156`) | `POST .../prewarm` | none in ClickHouse in the request. Enqueues a walk, which later causes walker reads (rows below) | Postgres | live |
| Ledger status poll | `FE/hooks/use-ledger-status.ts:40-50`: 2 s x 90, then 15 s, up to 2 h | `GET /wallets/{addr}/ledger/status` | legacy in prod (tracker only under strict, `SA/routes/wallet_ledger.rs:279`) | none from the tracker. INFERRED | none | legacy |
| Monitor tab | `FE/hooks/use-monitor.ts`: on mount, then every 15 s while a row is provisional, at most 40 times (`:47-48`), then WebSocket deltas | `GET /trackers/monitor` | tracker only under strict, off in prod (`SA/routes/trackers.rs:928`) | none in prod. INFERRED. Under strict: `POST /v1/monitor` serves from the fold cache, reads S28+S33+S29+S30+S31 for misses and starts up to 8 background folds per poll (S12 each) | n/a | legacy |
| Live Trades | `FE/lib/api-trackers.ts:226` (`/trackers/trades`) | `GET /trackers/trades` | `POST /v1/feed` only under strict (`SA/routes/trackers.rs:288`) | none in prod. INFERRED (S18 to S20 under strict) | n/a | legacy |
| Wallet Activity tab | `FE/lib/api-trackers.ts:1344` | `GET /wallets/{addr}/activity` (`SA/routes/wallet_pages.rs:661`) | `GET .../activity` | S15 or S16, S17 | wallet_tx, legs | live |
| Transfers tab, per wallet | `FE/components/trackers/transfers-tab.tsx:176-186` | `GET /wallets/{addr}/transfers` (`SA/routes/trackers.rs:731`, `tracker_wallet_transfers` `:646`, 60 s Redis cache) | `GET .../transfers` | S15 or S16, S17 | wallet_tx, legs | live |
| Transfers tab, all tracked wallets | `FE/lib/api-trackers.ts:278` | `GET /trackers/transfers` fan-out per tracked wallet (`SA/routes/trackers.rs:493`, `transfers_for_mode` `:690`) | `GET .../transfers` per wallet | S15, S17 per wallet | wallet_tx, legs | live |
| Dev tokens (created mints) | `FE/lib/api.ts:1064` | `GET /wallets/{addr}/created-mints` (`SA/routes/wallets.rs:770`) | `GET .../created-mints` | S14 (reads the whole wallet) | wallet_tx | live |
| Tracked wallets list, balances | `FE/lib/api-trackers.ts:106` | `GET /trackers` | tracker only under strict | none in prod | n/a | legacy |
| Copy trading fills (st-botd) | not a screen | none | `GET /internal/v1/copy/fills` (`SV/copy/pull.rs:1-30`) | S47 | copy_outbox | live on gaps |
| Per-trade card advance (internal) | every confirmed tx of a tracked wallet | none | none (writer) | section 1.6: S27, S28, S30, S35, S34, S06+S07, S03+S04 or S10+S11 | wallet_card, pos_state, pos_ckpt, wallet_tx, legs | live |
| Walker: history walk, heal, rebuild, re-derive, card seed sweep, follow-up, KOL feeder | none | none | none | S25, S06+S07, S08+S09, S21+S22, S12, S13 (daily), S38+S43, S42, S28 batches (every 30 s) | raw_tx, wallet_tx, legs, wallet_card, gap_log, armed_log | live |
| Shadow checks (writer) | none | none | none | P-3: S12 then S01+S02, about 100 a day. P-5: S12, S01+S02, S50, up to 480 a day. P-7: S15 pages, 20 wallets an hour. All gated by `WT_WALK` and paid-RPC flags | wallet_tx, legs | live if flags on |

## 6. Overlap

| Overlap | Statements | Code | Note |
|---|---|---|---|
| Same wallet, same rows, twice | S12 probe then S01+S02 fold | `API/pnl.rs:1168` then `:1025` | The probe scans every row to decide whether to scan every row |
| Count before read | S06+S07 then S03+S04 or S08+S09 | `task.rs:1397` then `:1414`; `paged_fold.rs:472` then `:534` | Same granules read twice |
| Same height range in two tables | `wallet_tx` and `legs` over the same `[from, to)` | `CH:908-934`, `CH:1857-1906` (`activity` reads the legs by the page's min and max height) | Always paired. Not a join: two reads by the same key |
| Card head read before and after a write | S27+S28 at `newest_head` inside every `write_advance`, `write_full`, `Invalidate`, `Pending`, `stamp`, `read_ckpt` | `CC:1112-1132` and callers | A checkpoint catch-up does it three times (`ckpt.rs:417`, `:468`/`:558`, `CC:1445` in `write_advance`) |
| Position versions read for the same wallet by several statements | S30 in `read_counted`, `read_calendar`, `stamp`, `slot_top`, `ckpt_advance_rows`, `read_ckpt` | `CC` lines in section 2.3 | One read each, with the same rows |
| Heads read by a card read and a coverage write | S28 for `read_head` and S28 (`method = ''`) for `CardWrite::Coverage` | `API/pnl.rs:1965` and `API/coverage.rs:693` -> `CC:2361` | A scan reads the same wallet's head twice |
| Same ledger in the fold and in the stored card | S01+S02 or S08+S09 (fold) and the card writes made from it | `API/pnl.rs:1030`, `CardSummaries` `card_summary.rs:860` | The fold writes a whole card at the end of every fold flight; the walker's rebuild folds the same wallet again, and so does the API warm-up (`fold_warm.rs:1-40`, claims prevent only background double work) |
| Probe in the same request path | S12 in `fold_until` and S12 again in coverage floor and in each warm round | `API/pnl.rs:1168`, `API/coverage.rs:742`, `API/pnl.rs:1355` | up to three whole-wallet scans per request in the worst path |
| Two statements for the same fact "how big is this wallet" | S12 (`LedgerVersion`) and S06+S07 (`PageSize`) | `ch.rs:1839` and `ch.rs:1701` | Used by different callers for the same purpose |
| Re-derive reads the archive and the ledger for the same height range | S25 then S06+S07 then S08+S09 (and S21+S22 on insert) | `rederive.rs:476`, `:618`, `:630` | One page reads three tables, plus the tombstone reads |
| Two walker pods rebuild one wallet | S28/S30 reads and whole-card writes, twice | `SV/card_seed.rs:1-70` (TRE-9463) | Fixed for the seed sweep only |

## 7. Could not determine

1. **Hash to name mapping is by inference.** `log_comment` exists for every statement in code (`CQ:142-144`). I could not read `system.query_log`. The confirmation is a join of `normalized_query_hash` to `log_comment`.
2. **Which commit ran in production in the window 2026-11-16 to 11-22.** Several shapes changed inside or just after it: `card_head_exists` (11-18), `card_positions` two-stage (11-23 00:51 IST), pending-floor table `wallet_card_pending` and its reads in S28 callers (11-23 13:02 to 14:32), hot delta advances (`9648b36bcd`, 11-23 07:55). The measured shapes M2, M8 and M10 are partly pre-change texts. After this deploy, `pos_ckpt` and `pos_state` torn-position reads (S34, S35) and `wallet_card_pending` reads (S33) rise, and `card_positions` has a new hash.
3. **Call counts of cheap shapes in `top_shapes_7d.tsv`.** One re-derive page issues S25, S06, S07, S08, S09 at least once each (`rederive.rs:476,618,630`). 29,784 pages a day imply at least 29,784 calls of each. The table has no fold-page shape with that many calls. Either the table keeps only the heaviest shapes per hour (then the calls of cheap shapes are undercounted) or rederive runs fewer pages than S25 says. I could not tell which.
4. **Which of S01, S03, S08, S10 is M4, M6, M9.** See section 3. The confirmation is the log_comment join.
5. **Whether the KOL pre-warmer runs.** Prod `st-api.yaml:316` pins it off. If a run-time flag overrides it, the tracker would receive 283 + up to 2,000 `/pnl` and `/activity` calls every 120 s.
6. **Callers of `POST /v1/portfolio`, `POST .../bot-parity`, `GET .../calendar`.** None found in st-api in this commit. They may be called from other repos (st-mcp, FE direct, ops tooling) that I did not read.
7. **Frontend poll intervals for the deployed FE.** I read a working tree at 2026-11-17 on a feature branch.
8. **How many tracked wallets are in checkpoint mode now** (at most 1,024, `hot.rs:84`), how many are hot, and the `WT_*` values on the running pods beyond the manifests. The manifest defaults used here are `WT_HOT_SEED_ROWS` 196,607, `WT_CKPT_TAIL_ROWS` 4,096, `WT_FOLD_PAGE_TXS` 20,000, `WT_UI_HOT_POSITIONS` 50,000.
9. **Whether `WT_COMPAT_SHADOW` runs P-5.** The writer manifest sets it on (`st-wallet-tracker.yaml:229`), P-5 needs the copied `legacy_fills` rows, and that table has 0 rows in `tables.tsv`, so P-5 reads are likely empty (S49 to S51).
10. **Cost split between API replicas, walker and writer.** The users on the ClickHouse side (`wt_api`, `wt_walker`, the writer user) are in the query log, not in the code.

## Appendix A. SQL of the remaining statements

```sql
-- coverage_gaps (CQ:600)
SELECT lane, address, from_height, to_height, reason, min(writer_epoch) AS first_writer_epoch, toUnixTimestamp64Milli(min(detected_at)) AS detected_at_ms FROM wallet_tracker.gap_log WHERE chain = {chain:String} AND address IN ('', {address:String}) AND (address != '' OR arrayExists(a -> (tupleElement(a, 1) = lane AND to_height >= tupleElement(a, 2)), {armed:Array(Tuple(String, UInt64))})) GROUP BY lane, address, from_height, to_height, reason ORDER BY from_height, detected_at_ms, lane, address, to_height, reason LIMIT {limit:UInt32} SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:coverage_gaps'
```

```sql
-- gap_log_chain (CQ:619)
SELECT lane, address, from_height, to_height, reason, min(writer_epoch) AS first_writer_epoch, toUnixTimestamp64Milli(min(detected_at)) AS detected_at_ms FROM wallet_tracker.gap_log WHERE chain = {chain:String} GROUP BY lane, address, from_height, to_height, reason ORDER BY detected_at_ms DESC, address, from_height LIMIT 10000 SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:gap_log_chain'
```

```sql
-- gap_log_after (CQ:638)
SELECT lane, address, from_height, to_height, reason, min(writer_epoch) AS first_writer_epoch, toUnixTimestamp64Milli(min(detected_at)) AS detected_at_ms FROM wallet_tracker.gap_log WHERE chain = {chain:String} AND detected_at >= fromUnixTimestamp64Milli({from_ms:Int64}, 'UTC') GROUP BY lane, address, from_height, to_height, reason HAVING (detected_at_ms, address, from_height, lane, to_height, reason) > ({from_ms:Int64}, {address:String}, {from:UInt64}, {lane:String}, {to:UInt64}, {reason:String}) ORDER BY detected_at_ms, address, from_height, lane, to_height, reason LIMIT {limit:UInt32} SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:gap_log_after'
```

```sql
-- read_watermarks (CQ:931)
SELECT name, value, epoch, rev FROM wallet_tracker.watermarks FINAL WHERE chain = {chain:String} SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:read_watermarks'
```

```sql
-- epoch_claim (CQ:940)
SELECT max(epoch) AS max_epoch FROM wallet_tracker.writer_epochs WHERE chain = {chain:String} AND role = {role:String} SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:epoch_claim'
```

```sql
-- epoch_check (CQ:949)
SELECT epoch, nonce, holder FROM wallet_tracker.writer_epochs WHERE chain = {chain:String} AND role = {role:String} ORDER BY epoch DESC, nonce DESC LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:epoch_check'
```

```sql
-- armed_set (CQ:965)
SELECT wallet, lane, argMax(action, (writer_epoch, at_height, at)) AS last_action, argMax(at_height, (writer_epoch, at_height, at)) AS last_at_height, argMax(reason, (writer_epoch, at_height, at)) AS last_reason, argMax(writer_epoch, (writer_epoch, at_height, at)) AS last_writer_epoch, toUnixTimestamp64Milli(argMax(at, (writer_epoch, at_height, at))) AS last_at_ms FROM wallet_tracker.armed_log WHERE chain = {chain:String} GROUP BY wallet, lane SETTINGS max_threads = 2, max_execution_time = 8, max_result_rows = 1000000, result_overflow_mode = 'throw', log_comment = 'wt:armed_set'
```

```sql
-- armed_over (CQ:988)
SELECT wallet, if(last_before.1 = 1 AND last_before.2 > 0, {from:UInt64}, first_arm) AS start_height FROM (SELECT wallet, argMaxIf(tuple(CAST(action, 'UInt8'), at_height), (writer_epoch, at_height, at), at_height <= {from:UInt64}) AS last_before, minIf(at_height, CAST(action, 'UInt8') = 1 AND at_height > {from:UInt64}) AS first_arm FROM wallet_tracker.armed_log WHERE chain = {chain:String} AND CAST(lane, 'UInt8') = {lane:UInt8} AND at_height <= {to:UInt64} GROUP BY wallet) WHERE (last_before.1 = 1 AND last_before.2 > 0) OR first_arm > 0 ORDER BY wallet LIMIT {limit:UInt32} SETTINGS max_threads = 2, max_execution_time = 8, log_comment = 'wt:armed_over'
```

```sql
-- quarantine_page (CQ:1007)
SELECT wallet, height, signature, reason, detail, parser_version, source FROM wallet_tracker.quarantine WHERE chain = {chain:String} AND recorded_at >= now64(3) - INTERVAL 30 DAY GROUP BY wallet, height, signature, reason, detail, parser_version, source ORDER BY max(recorded_at) DESC, wallet, height, signature, reason LIMIT {limit:UInt32} SETTINGS max_threads = 2, max_execution_time = 4, log_comment = 'wt:quarantine_page'
```

```sql
-- slot_log_range (CQ:1037)
SELECT chain, height, parent, parent_known, dead_error, status, lane, observed_at FROM wallet_tracker.slot_log WHERE chain = {chain:String} AND height >= {lo:UInt64} AND height <= {hi:UInt64} GROUP BY chain, height, parent, parent_known, dead_error, status, lane, observed_at ORDER BY height, status, lane, observed_at LIMIT 100000 SETTINGS max_threads = 2, max_execution_time = 8, log_comment = 'wt:slot_log_range'
```

```sql
-- sol_usd_minute_range (CQ:1022)
SELECT minute, expo, open, high, low, close, samples, last_conf, last_publish_time, ver FROM wallet_tracker.sol_usd_minute FINAL WHERE chain = {chain:String} AND minute >= toDateTime({from_s:UInt32}, 'UTC') AND minute < toDateTime({to_s:UInt32}, 'UTC') ORDER BY minute SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 600000, result_overflow_mode = 'throw', log_comment = 'wt:sol_usd_minute_range'
```

```sql
-- copy_outbox_page (CQ:1553)
SELECT region, seq, kind, chain, wallet, signature, height, commitment, xadd, payload, emitted_at FROM wallet_tracker.copy_outbox WHERE region = {region:String} AND seq > {after:UInt64} AND seq <= {upto:UInt64} ORDER BY seq LIMIT 1 BY seq LIMIT {limit:UInt32} SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:copy_outbox_page'
```

```sql
-- copy_outbox_recent (CQ:1568)
SELECT region, seq, kind, chain, wallet, signature, height, commitment, xadd, payload, emitted_at FROM wallet_tracker.copy_outbox WHERE region = {region:String} AND emitted_at >= fromUnixTimestamp64Milli({since:Int64}) AND height > {above:UInt64} ORDER BY seq DESC LIMIT 1 BY seq LIMIT {limit:UInt32} SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:copy_outbox_recent'
```

```sql
-- legacy_fills_wallets (SV/legacy_copy.rs:239)
SELECT wallet, count() AS n_rows FROM wallet_tracker.legacy_fills GROUP BY wallet ORDER BY wallet LIMIT 200000 SETTINGS max_threads = 1, max_execution_time = 10, log_comment = 'wt:legacy_fills_wallets'
```

```sql
-- legacy_fills_wallet (SV/legacy_copy.rs:249)
SELECT wallet, slot, signature, leg_index, ver, source, block_time, block_time_src, side, venue, mint, token_raw, token_decimals, token_decimals_src, token_post_observed_raw, token_accounts_observed, token_accounts_closed, activity, value_kind, value_leg_src, value_lamports, quote_mint, quote_raw, quote_decimals, tx_fee_lamports, is_fee_payer, writer_epoch, recorded_at FROM wallet_tracker.legacy_fills FINAL WHERE wallet = {wallet:String} ORDER BY slot, signature, leg_index SETTINGS max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:legacy_fills_wallet'
```

```sql
-- legacy_fills_wallet_count (SV/legacy_copy.rs:266)
SELECT count() AS n_rows FROM wallet_tracker.legacy_fills WHERE wallet = {wallet:String} SETTINGS max_threads = 1, max_execution_time = 2, log_comment = 'wt:legacy_fills_wallet_count'
```

```sql
-- fence_macro (CQ:1187)
SELECT substitution FROM system.macros WHERE macro = 'instance' SETTINGS log_comment = 'wt:fence_macro'
```

```sql
-- fence_policy (CQ:1195)
SELECT count() AS n FROM system.storage_policies WHERE policy_name = {policy:String} SETTINGS log_comment = 'wt:fence_policy'
```

```sql
-- fence_policy_disks (CQ:1205)
SELECT name, path, total_space, toUInt8(name IN (SELECT arrayJoin(disks) FROM system.storage_policies WHERE policy_name = {policy:String})) AS in_policy FROM system.disks WHERE name = 'default' OR in_policy = 1 ORDER BY name SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:fence_policy_disks'
```

```sql
-- fence_table_policies (CQ:1216)
SELECT name, storage_policy FROM system.tables WHERE database = 'wallet_tracker' AND engine LIKE '%MergeTree' AND storage_policy != {policy:String} ORDER BY name LIMIT 100 SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:fence_table_policies'
```

```sql
-- schema_merge_caps (CQ:1228)
SELECT name, extract(create_table_query, 'max_bytes_to_merge_at_max_space_in_pool = ([0-9]+)') AS merge_cap FROM system.tables WHERE database = 'wallet_tracker' AND name IN ('legs', 'raw_tx', 'wallet_tx') ORDER BY name LIMIT 100 SETTINGS max_threads = 1, max_execution_time = 4, log_comment = 'wt:schema_merge_caps'
```

```sql
-- schema_columns (CQ:1251)
SELECT name, type AS ty, default_kind FROM system.columns WHERE database = {database:String} AND table = {table:String} ORDER BY position SETTINGS log_comment = 'wt:schema_columns'
```

```sql
-- schema_log_read (CQ:1260)
SELECT file, toString(sha256) AS sha256_hex FROM wallet_tracker.schema_log SETTINGS log_comment = 'wt:schema_log_read'
```
