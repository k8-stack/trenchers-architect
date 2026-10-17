# 01 - ClickHouse write-path inventory (durable-writes program)

Repo: `/home/anand/TrenchersAI/st-wt-durable-writes`, branch `feat/durable-write-log` (== origin/dev), commit **b8b7c54d93103bd26d75d892c0debe00f28207a4**. Read-only: grep and file reads only, nothing built or run.

Shorthand: `ch.rs` = `crates/st-indexer/src/persistence/clickhouse.rs`; `d.rs` = `crates/st-indexer/src/bin/st-indexerd.rs`; `mig/NNNN` = `migrations/clickhouse/NNNN_*.sql`; `w.rs` = `crates/st-indexer/src/writer.rs`.
MEASURED = seen at the cited file:line at this commit. INFERRED = reasoned, not traced end to end. Row sizes are always INFERRED estimates (RowBinary: fixed ints at width, String = 1 varint byte + bytes; base58 pubkey 44 B, signature 88 B, short labels about 10 B).

Verdict legend:
- **SAFE**: ReplacingMergeTree latest-wins on the full key, no additive MV below it; a duplicate collapses on merge/FINAL.
- **SAFE-DEDUP**: `insert_deduplication_token` (or identical block hash) plus a non-zero `non_replicated_deduplication_window` on the table and on every MV target.
- **SAFE-REBUILD**: the unit (day / cell / partition) is deleted or dropped before each (re)insert, so a rerun replaces rather than adds.
- **UNSAFE**: plain MergeTree append, or an aggregating target without a window or rebuild; a duplicate double-counts or duplicates.

---

## 0. Ground facts used by every row

1. **One writer task.** `start` builds `mpsc::channel(config.channel_capacity)` (`ch.rs:5895`; held-standby twin `ch.rs:5977`), capacity **100_000** events (`ch.rs:162`). The loop is `writer_loop` (`ch.rs:21381`). Live producers mostly use `try_send` and drop on a full channel (examples `d.rs:460`, `d.rs:562`, `d.rs:10711`, `d.rs:12115`, `d.rs:12230`, `d.rs:12779`, `holder_stream.rs:3922`). MEASURED. Whether every backfill producer uses `send().await` instead is INFERRED.
2. **Inserter semantics.** Every small table is a `clickhouse` 0.13.3 `Inserter` (`Cargo.toml:101`, `Cargo.lock:1017-1018`) built by `build<T>` (`ch.rs:21779`) with `max_rows = small_table_batch_size` (default = `CH_WRITER_BATCH_SIZE`, 5000, `ch.rs:175`) and `period = None` while batching is on (`ch.rs:1013-1019`, `ch.rs:21794`). The age bound is the shared `small_cadence` (default 5 s, `CH_SMALL_TABLE_MAX_BATCH_AGE_MS`) through `force_flush_small_tables!` (`ch.rs:21886`), called on the event path (`ch.rs` loop top, around 22340) and on the idle tick. The code states that "an Inserter discards its buffer on a failed commit" (`ch.rs:18762`, `ch.rs:21732`). So for every Inserter table, a failed `commit`/`force_commit` loses the whole open batch, with no retry.
3. **Retry policy** (trades and the old lane only): `RetryPolicy::from_env` gives 3 retries, base 1000 ms, x4 backoff (1 s, 4 s, 16 s) (`ch.rs:1127-1166`). Code 202 "too many simultaneous" rides a separate saturation wall budget (`ch.rs:21283-21303`).
4. **Dedup token.** A content hash over every persisted field in row order: `canonical_batch_token` (`ch.rs:8765`), `trade_batch_token_of` "tb2" (`ch.rs:8786`), `transfer_batch_token_of` "xb2" (`ch.rs:8792`). It is sent with `deduplicate_blocks_in_dependent_materialized_views=1` and `query_id=st-indexer:<table>:<token>` (`trade_insert_options`, `ch.rs:8819-8833`).
5. **Boot window ALTER.** `dedup_window_tables` (`ch.rs:8965-9000`), applied at `ch.rs:14340-14356` with `CH_TRADES_DEDUP_WINDOW` (default 1000, `ch.rs:8930-8935`). It always covers `trades` and `transfers`, plus per enabled MV flag `candles_1s`, `candles_1m`, `trade_rollup_5m`, `trader_pnl_daily`, `mint_daily` and `trades_recent`. `pool_candles_1s/1m` are re-asserted to 1000 at `ch.rs:12297-12302`. Windows set in DDL: `trader_pnl_daily` (mig/0019:82), `mint_daily` (mig/0022:190), `dex_orders` (mig/0029:204), `holder_state` (mig/0034:122), `token_card` (mig/0047:203), `fee_claims` (mig/0052:122), `token_boosts` (mig/0055:171), `trades_recent` (mig/0093:224), `trades_v2` (mig/0092:252), `pool_candles_1s/1m` (mig/0163:34,55), all `wt.*` in mig/0026 except `token_identity` and `wallet_coverage` (mig/0041:280 says explicitly none). **No window anywhere** on `candles_q_1s/1m`, `candles_usd_1s/1m` (mig/0136), `mint_price_summary` (mig/0038), `quote_price_log`, `trade_key_breaks`, `ingest_pins`, `holder_book`, `venue_reconciler_price_events`, or the `*_backfill_null` Null tables. MEASURED.
6. **MV graph** (MEASURED from migrations plus the Rust DDL for the backfill staging pairs):

| Source | MV | Target (engine, window) |
|---|---|---|
| pulse.trades | candles_1s_mv (mig/0009:57) | candles_1s AggregatingMergeTree (mint,ts); window only via boot ALTER |
| pulse.candles_1s | candles_1m_mv (mig/0015:59) | candles_1m AMT (mint,ts); boot ALTER |
| pulse.candles_1s | mint_price_summary_mv (mig/0038:150) | mint_price_summary AMT ORDER BY mint, SimpleAggregateFunction max/min only (mig/0038:141-143), so duplicates are idempotent |
| pulse.trades | trade_rollup_5m_mv (mig/0013:57) | trade_rollup_5m AMT (mint,bucket); opt-in `CH_WINDOW_MV` (`ch.rs` window_mv_enabled) |
| pulse.trades | trader_pnl_daily_mv (mig/0019:90) | trader_pnl_daily AMT (mint,trader,day), window 1000 |
| pulse.trades | mint_daily_mv (mig/0022:208) | mint_daily AMT (mint,day), window 1000 |
| pulse.trades | mint_daily_gfee_mv (mig/0142:90) | mint_daily (same) |
| pulse.trades | trades_recent_mv (mig/0093:227) | trades_recent RMT(block_time) (slot,signature,event_index), window 1000 |
| pulse.trades | candles_q_1s_mv (mig/0136:143) | candles_q_1s AMT (mint,quote_mint,ts), **no window** |
| pulse.candles_q_1s | candles_q_1m_mv (mig/0136:115) | candles_q_1m AMT, **no window** |
| pulse.trades | candles_usd_1s_mv (mig/0136:292) | candles_usd_1s AMT (mint,ts), **no window** |
| pulse.candles_usd_1s | candles_usd_1m_mv (mig/0136:266) | candles_usd_1m AMT, **no window** |
| pulse.trades | pool_candles_1s_mv (mig/0163:95) | pool_candles_1s AMT (mint,pool,ts), window 1000 |
| pulse.pool_candles_1s | pool_candles_1m_mv (mig/0163:68) | pool_candles_1m AMT, window 1000 |
| pulse.mint_daily_backfill_null (Null, `AS pulse.trades`, `mint_daily_backfill.rs:367`) | mint_daily_backfill_mv (`:372`), mint_daily_gfee_backfill_mv (`:442`) | mint_daily |
| pulse.trader_pnl_backfill_null (Null, `trader_pnl_backfill.rs:254`) | trader_pnl_daily_backfill_mv (`:257`) | trader_pnl_daily |
| pulse.candles_1m_backfill_null (Null, `candle_backfill.rs:424`) | candles_1m_backfill_mv (`:426`) | candles_1m |
| wt.user_feed | user_wallet_position_mv, user_daily_mv (mig/0026:887,960; dropped and recreated in 0050) | AMT targets; **no writer of wt.user_feed exists in the repo** (grep: only comments `ch.rs:13718,13765`) |

The prior inventory's "programs_undecoded -> txs_undecodable MV (0095)" is **wrong**: mig/0095:112 says "THIS TABLE FEEDS NO MATERIALIZED VIEW". Also, `pulse.trades` may be the 0092 mint-ordered layout `(mint, slot, signature, event_index)` with window 1000 if the `EXCHANGE TABLES` runbook was executed (mig/0092:30-32). Which layout prod runs is INFERRED (not checkable read-only from the repo).

7. **MV-dedup semantics (INFERRED, ClickHouse behaviour, not in repo).** When the source block is deduplicated, dependent MVs are skipped. With `deduplicate_blocks_in_dependent_materialized_views=1`, each target is checked against its own window. So a target without a window is exposed only when a retry re-runs the MV after a partial failure.

---

## A. Writes INSIDE the st-indexerd writer task (`writer_loop`, `ch.rs:21381`)

Columns: (1) file:line and function, (2) in or out of the writer, (3) target, (4) engine and key, (5) window, (6) token, (7) MVs, (8) replay verdict, (9) row struct and est. bytes, (10) batching and failure.

| # | (1) Path | (2) | (3) Table | (4) Engine / ORDER BY / version | (5) Window | (6) Token | (7) MVs fed | (8) Verdict | (9) Row, est. B | (10) Batching / failure |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | `WriterEvent::Trade` arm `ch.rs:22571`; `trades.push` `ch.rs:22728`; flush `TradeBatchState::flush` `ch.rs:19903` -> `flush_rows` -> `insert_trades_with_retry` `ch.rs:21240` (insert at `ch.rs:21260`) | IN | pulse.trades | RMT(block_time) ORDER BY (slot,signature,event_index), mig/0001 (or the 0092 layout, see 0.6) | 1000 via boot ALTER `ch.rs:14340` | YES: `tb2` content hash `ch.rs:21245`, plus MV-dedup and query_id | all pulse.trades MVs in 0.6 | Exact retry: **SAFE-DEDUP** (except the no-window candles_q/usd rungs, INFERRED per 0.7). A replay with a different batch composition gets a new token, so RMT collapses the raw rows but every AMT target double-folds unless a pre-insert probe drops the row: boot band `split_preexisting_boot_band` (fail-closed, `ch.rs:19960-20010`), committed-frontier probe `split_preexisting_committed` (**fail-open**, `ch.rs:20030-20090`), 15-min / 72-h key door (`ch.rs:18924-18945`, `apply_trade_key_door`). Inert before the first flush (`unjudged = before_first_flush`, `ch.rs:20012`). So **UNSAFE for MV targets on non-identical replay** | TradeRow `ch.rs:17181` (53 serialized fields), about 830 B | `Vec<TradeRow>` `rows` (`ch.rs:18766`). Flushes at `batch_size` (default 5000, clamp 100..100_000, `ch.rs:875-894`) or age 1000 ms (`ch.rs:887`), plus the idle tick (5 s). Flush is awaited inline. Failure after 1+3 retries: `record_batch_loss` (`ch.rs:20619`) counts `trades_dropped`, regresses the frontier (`note_flush_lost`), clears the rows (`ch.rs:20577`); the healer re-derives them from chain. Pool-withdrawal failure keeps the batch up to `MAX_TRADE_BATCH_ROWS` 100_000 (`ch.rs:20592`, `ch.rs:20643`) |
| A2 | Trade arm old-partition branch `ch.rs:22721` -> `OldPartitionLane::admit` `ch.rs:4252`, `tick` `ch.rs:4402`, sealed insert -> `insert_old_batch` `ch.rs:3478` (insert `ch.rs:3500`) | IN | pulse.trades (block_time partition at least 2 UTC days old, `ch.rs:1216`) | as A1 | 1000 | YES: sealed-chunk `batch_token` (`ch.rs:3394`), stable across retries | same as A1 | **SAFE-DEDUP** inside the window. Past it (window is about 17 min; lane backoff 5 min to 6 h), an ambiguous chunk is checked by reading back its last row (`ch.rs:4866-4925`). That check fails open, so a probe error re-inserts: **UNSAFE for MV targets** in that corner | TradeRow, about 830 B | Per-partition batches; flush at 25_000 rows (`ch.rs:1219`) or 300 s (7200 s past the cold horizon, `ch.rs:1254`, `ch.rs:1588`). One insert is at most 50_000 rows (`ch.rs:1616`), timeout 120 s (`ch.rs` OLD_INSERT_TIMEOUT). Sealed chunks are retained across failures with backoff; after 10 fails they are shed (`ch.rs:1637`, `ch.rs:5145-5160`). Code 252 skips the in-loop retry (`ch.rs:3510`) |
| A3 | Old-lane fold `fold_committed_chunk` `ch.rs:3570` (called `ch.rs:4920`, `ch.rs:5091`) -> `mint_daily_fold::insert_fold` `mint_daily_fold.rs:345` (insert `:363`) | IN | pulse.mint_daily_backfill_null (Null) -> mint_daily | Null; target AMT (mint,day) | target 1000 | YES: `fold:<chunk token>` `mint_daily_fold.rs:321`, plus MV-dedup | mint_daily_backfill_mv, mint_daily_gfee_backfill_mv -> mint_daily | **SAFE-DEDUP** via the target window (INFERRED per 0.7; a Null source keeps no dedup log) | FoldRow `mint_daily_fold.rs:305`, about 200 B | Bounded attempts `FOLD_INSERT_ATTEMPTS` with timeout. Failure: `mint_daily_fold_failed`, and the cells go to the repair ledger (`ch.rs:3660-3675`) |
| A4 | Trade-arm quarantine copies: implausible `ch.rs:22614`, store-rule dust `ch.rs:22660` (via `unpriced_inserter`) | IN | pulse.trades_unpriced | RMT (no version) ORDER BY (reason,mint,slot,signature,event_index) mig/0046:169-171 | none | no | none (guarded, mig/0046:26) | **SAFE** | UnpricedTradeRow `ch.rs:18004`, about 550 B | Inserter. A failed commit runs `unpriced_commit_lost` (`ch.rs:495`): the rows are lost and counted |
| A5 | `WriterEvent::Create` provisional `ch.rs:22792` | IN | pulse.creates_provisional | RMT ORDER BY (mint,signature) mig/0112 | none | no | none | **SAFE** | CreateRow `ch.rs:17366`, about 290 B | Inserter; commit per event (threshold check). Failure: "batch dropped (append-only, no replay)", `flush_errors` |
| A6 | `WriterEvent::Create` `ch.rs:22817` | IN | pulse.creates | RMT(block_time) ORDER BY mint (mig/0001, 0028) | none | no | none | **SAFE** (latest block_time wins; replaying the same row collapses) | CreateRow about 290 B | Inserter. Failure: batch lost (`ch.rs:22862-22870`), `flush_errors`, `birth_memory.creates_dropped`. `creates_committing` is capped at 100_000 (`ch.rs:18393`) |
| A7 | `WriterEvent::Graduate` `ch.rs:22874` | IN | pulse.graduations | RMT(block_time) ORDER BY mint | none | no | none | **SAFE** | GraduationRow `ch.rs:17380`, about 195 B | Inserter. Failure: batch lost (`ch.rs:22896`) |
| A8 | `WriterEvent::Cohort` rederived `ch.rs:22905` | IN | pulse.cohorts | RMT(updated_at) ORDER BY mint | none | no | none | **SAFE** | CohortRow `ch.rs:17397`, about 340 B | Separate inserter, fenced on leadership (`abort_rederive_buffer` `ch.rs:18520`). Failure: lost; the job's marker recount retries |
| A9 | `WriterEvent::Cohort` `ch.rs:22944` | IN | pulse.cohorts | as A8 | none | no | none | **SAFE** | CohortRow about 340 B | Inserter. Failure: "TRUE silent loss" (code comment) |
| A10 | `Coverage` `ch.rs:22964`, `CoverageDurable` `ch.rs:22993` | IN | pulse.coverage | RMT(updated_at) ORDER BY mint | none | no | none | **SAFE** | CoverageRow `ch.rs:17420`, about 90 B | Inserter. Durable acks are held in `coverage_acks` (`ch.rs:21615`) and resolved `false` on failure, so the producer retries |
| A11 | `WriterEvent::Watermark` `ch.rs:23028` | IN | pulse.watermark | RMT(updated_at) ORDER BY id | none | no | none | **SAFE** | WatermarkRow `ch.rs:18212`, about 50 B | Inserter. Failure: lost, `flush_errors` |
| A12 | `WriterEvent::Transfer` live branch `ch.rs:23047` (inserter) | IN | pulse.transfers | RMT(block_time) ORDER BY (mint,slot,signature,event_index) mig/0004 | 1000 (boot ALTER) | no (Inserter path) | none | **SAFE** | TransferRow `ch.rs:17438`, about 275 B | Inserter. Failure: lost, `flush_errors` (`ch.rs:23105`) |
| A13 | Transfer old-partition branch `ch.rs:23059` -> old lane (A2 machinery) | IN | pulse.transfers | as A12 | 1000 | YES: `xb2` (`ch.rs:3453`) | none | **SAFE** | TransferRow about 275 B | Same as A2 |
| A14 | `WriterEvent::WalletTransfer` `ch.rs:23111` | IN | pulse.wallet_transfers | RMT(block_time) ORDER BY (owner,slot,signature,event_index) mig/0017 | none | no | none | **SAFE** | WalletTransferRow `ch.rs:17458`, about 255 B | Inserter. Failure: "batch dropped (CH-only, no replay)" |
| A15 | `WriterEvent::HolderBookMeta` `ch.rs:23132` (write only, no per-event commit) | IN | pulse.holder_book_meta | RMT(ver) ORDER BY mint mig/0034 | none | no | none | **SAFE** | HolderBookMetaRow `ch.rs:17494`, about 105 B | Inserter, committed only by the force flush. Pre-seed and unwritable rows are dropped (`holder_book_meta_dropped`) |
| A16 | `WriterEvent::HolderState` `ch.rs:23295` (batch event, no per-event commit) | IN | pulse.holder_state | RMT(ver) ORDER BY (mint,owner) mig/0034 | 1000 | no | none | **SAFE** | HolderStateRow `ch.rs:17521`, about 130 B | Inserter. Producer coalesces for 30 s (`holder_stream.rs:2951`), pending cap 200_000 (`holder_stream.rs:2956`), `try_send` drop counted (`holder_stream.rs:3922-3929`). Failure: lost |
| A17 | `WriterEvent::HolderSnapshot` `ch.rs:23356` | IN | pulse.holder_snapshots | RMT(ts) ORDER BY (mint,ts) | none | no | none | **SAFE** for an identical replay; a replay with a new ts is a new row by design | HolderSnapshotRow `ch.rs:17477`, about 310 B | Inserter. Failure: lost |
| A18 | `WriterEvent::WalletLink` `ch.rs:23375` (+ pre-0096 inserter) | IN | pulse.wallet_links | RMT(first_seen) ORDER BY wallet | none | no | none | **SAFE** | WalletLinkRow `ch.rs:17820`, about 125 B | Inserter. Failure: lost |
| A19 | `WriterEvent::FeeClaim` `ch.rs:23410` -> `flush_fee_claims` `ch.rs:20751` (insert `ch.rs:20761`) | IN | pulse.fee_claims | **MergeTree** ORDER BY (claimer,block_time,signature,event_index) mig/0052 | 1000 | no token; identical-block hash dedup only | none | Identical re-send: SAFE-DEDUP. A re-send that grew (new rows appended) can double-apply: **UNSAFE at storage**, made harmless only by the reader's `LIMIT 1 BY` (comment `ch.rs:21739-21745`) | FeeClaimRow `ch.rs:17864`, about 280 B | Owned Vec `fee_claims_buf` (`ch.rs:21746`), retained on failure up to 4096 rows (`ch.rs:20656`), oldest dropped beyond that. Timeout 15 s, backoff 1 s to 60 s. One final attempt at shutdown (`ch.rs:23963`) |
| A20 | `WriterEvent::TokenBoost` `ch.rs:23441` -> `flush_token_boosts` `ch.rs:20917` (insert `ch.rs:20927`) | IN | pulse.token_boosts | MergeTree ORDER BY (mint,payment_at,boost_id) mig/0055 | 1000 | no token | none | As A19 (reader `LIMIT 1 BY boost_id`) | TokenBoostRow `ch.rs:17888`, about 100 B | `token_boosts_buf` (`ch.rs:21761`), cap 4096 (`ch.rs:20802`), flat 60 s backoff, final attempt at shutdown (`ch.rs:23977`) |
| A21 | `WriterEvent::DexOrder` `ch.rs:23484` | IN | pulse.dex_orders | MergeTree ORDER BY (mint,order_type,payment_at,observed_at) mig/0029 | 1000 | no | none | **UNSAFE at storage** (append); readers use argMax (comment `ch.rs:21655-21661`) | DexOrderRow `ch.rs:17848`, about 100 B | Inserter plus the transition gate `dex_gate` (cap 200_000, `ch.rs:21662`). Failure: `dex_pending.clear()`, so the next observation re-emits |
| A22 | `WriterEvent::DexChecked` `ch.rs:23535` | IN | pulse.dex_checked | RMT(checked_at) ORDER BY mint | none | no | none | **SAFE** | DexCheckedRow `ch.rs:17902`, about 65 B | Inserter. Failure: lost |
| A23 | `WriterEvent::UndecodableWindow` `ch.rs:23565` | IN | pulse.txs_undecodable | RMT ORDER BY (venue,window_start) mig/0087:129-131 | none | no | none | **SAFE** | UndecodableWindowRow `ch.rs:17924`, about 660 B | `undecodable_pending` (`ch.rs:21685`), cap 10_000 (`ch.rs:481`), oldest dropped. A failed commit abandons the inserter and keeps the rows for a retry |
| A24 | `WriterEvent::UndecodedPrograms` `ch.rs:23664` | IN | pulse.programs_undecoded | RMT ORDER BY (program,window_start) mig/0095 | none | no | **none** (see 0.6) | **SAFE** | UndecodedProgramRow `ch.rs:17967`, about 470 B | `undecoded_pending` (`ch.rs:21707`), cap `ROWS_PER_WINDOW*8` (`ch.rs:411`); whole windows are retained and re-written |
| A25 | `WriterEvent::QuotePriceLog` `ch.rs:23747` | IN | pulse.quote_price_log | **MergeTree** ORDER BY (mint,ts) mig/0116 | none | no | none | **UNSAFE** (append, no window); to avoid that, the inserter is abandoned on failure and never re-sent (`ch.rs:23774-23781`) | QuotePriceLogRow `ch.rs:18045`, about 170 B | Inserter. Failure: rows lost, `quote_price_log_commit_lost` (`ch.rs:377`) |
| A26 | `WriterEvent::UnpricedTrade` `ch.rs:23783` | IN | pulse.trades_unpriced | as A4 | none | no | none | **SAFE** | UnpricedTradeRow about 550 B | Inserter. Failure: `unpriced_commit_lost` |
| A27 | `WriterEvent::SlotExpected` `ch.rs:23818` | IN | pulse.slot_expected | RMT(flushed_at) ORDER BY (slot,writer_epoch) mig/0043:115-117 | none | no | none | **SAFE** | SlotExpectedRow `ch.rs:18091`, about 28 B | Inserter. Failure: `slot_expected_dropped += sealed.len()` |
| A28 | `TokenCard` `ch.rs:23858`, `TokenCardDurable` `ch.rs:23891` | IN | pulse.token_card | RMT(ver) ORDER BY (chain,mint) mig/0047 | 1000 | no | none | **SAFE** | TokenCardRow `ch.rs:18115`, about 580 B | Inserter. Durable acks in `token_card_acks` (`ch.rs:21730`) resolve `false` on failure, so the eviction retries |
| A29 | `flush_shed_ledgers` `ch.rs:3929` -> `write_shed_ledger` `ch.rs:3889` (called from the loop top / idle tick) | IN (writer task, not an arm) | pulse.shed_ranges | RMT(shed_at) ORDER BY (table,partition,min_slot,reason) mig/0020 | none | no | none | **SAFE** | ShedRangeRow `ch.rs:3011`, about 60 B | Ranges are kept in the lane (`shed_pending`) until a write lands; timeout 5 s; retried every tick |
| A30 | `TradeBatchState::flush_key_breaks` `ch.rs:19838` -> spawned `write_trade_key_breaks` -> `insert_trade_key_breaks` `ch.rs:18887` (insert `ch.rs:18892`) | Spawned from the writer (own task; inline only at shutdown) | pulse.trade_key_breaks | **MergeTree** ORDER BY (day,mint,kind) mig/0102 | none | no | none | **UNSAFE** (advisory ledger; duplicates possible) | TradeKeyBreakRow `ch.rs:19421`, about 200 B | Staged Vec capped at 50_000 (`ch.rs:18834`); flush at 60 s / 2000 rows; timeout 10 s. Failure: rows dropped, `st_indexer_trade_key_breaks_lost_total` |

No row: `TradeFlush` `ch.rs:22762`, `MintTradesPending` `ch.rs:22783`, `LaneMark` `ch.rs:22516`, `SetCeiling` `ch.rs:22548`, `SetFloor` `ch.rs:22557`, `Mark` `ch.rs:22566`. `ExecFeeInflated` (old #19) no longer exists: the table was dropped in mig/0175 and the variant is gone from `w.rs`.

---

## B. st-indexerd writes OUTSIDE the writer task

| # | (1) Path | (2) Task | (3) Table | (4) Engine / key | (5) Window | (6) Token | (7) MVs | (8) Verdict | (9) Row, est. B | (10) Batching / failure |
|---|---|---|---|---|---|---|---|---|---|---|
| B1 | `insert_gate_audit_rows` `ch.rs:19503` (insert `ch.rs:19512`), caller `confirmed_gate_audit.rs:944` | confirmed_gate_audit task | pulse.trade_key_breaks | MergeTree (day,mint,kind) | none | no | none | **UNSAFE** (duplicate verdict rows are harmless, per the comment) | TradeKeyBreakRow about 200 B | Rows restored on error and retried next pass (`confirmed_gate_audit.rs:952`) |
| B2 | `write_ingest_pin` `ch.rs:6871` | boot schema pass | pulse.ingest_pins | MergeTree (name,pinned_at) mig/0103 | none | no | none | **UNSAFE** (duplicate pin rows; read semantics INFERRED) | IngestPinRow `ch.rs:6866`, about 19 B | One row; error returned to the caller |
| B3 | `spawn_store_schema_fingerprint` `ch.rs:10813` (INSERT VALUES `ch.rs:10828`) | spawned at boot | pulse.schema_fingerprint | RMT(written_at) ORDER BY target mig/0120 | none | no | none | **SAFE** | bound values | Timeout; on failure the next takeover re-runs the DDL |
| B4 | trades_recent seed `trades_recent_seed_sql` `ch.rs:14637` (exec around `ch.rs:14752`) | boot, flag `CH_TRADES_RECENT_SEED` | pulse.trades_recent (INSERT SELECT from trades) | RMT(block_time) (slot,signature,event_index) | 1000 | no | none | **SAFE** (RMT; already-seeded days skipped; OPTIMIZE FINAL after) | server-side | Per day; a failed day is retried on the next boot with the flag |
| B5 | `holder_walk.rs:1326` `ChStore::insert_all`, used by `write_rows` `:1366`, `write_cursor` `:1370`, `write_meta` `:1387` | holder-walk task (`d.rs`) | **pulse.holder_state, pulse.holder_walk_cursor, pulse.holder_book_meta** | RMT(ver) (mint,owner); RMT(seq) mint (mig/0167); RMT(ver) mint | 1000 / none / none | no | none | **SAFE** | StateRow about 130, cursor about 100, meta about 105 B | One insert per call; `StoreError` to the walk, which resumes from the cursor (INFERRED). **NEW vs prior inventory: bypasses the writer for holder_state and holder_book_meta** |
| B6 | `holder_book.rs:846` `write_snapshot` (`ch.inserter` `:852`, max_rows 8192) | holder reconciler (`holder_book.rs:1436`) | pulse.holder_book | **MergeTree** (mint,snap_ts,owner) mig/0007 | none | no | none | **UNSAFE** (a mid-snapshot failure leaves the earlier 8k chunks committed, so a partial snapshot is possible; INFERRED) | HolderBookRow `holder_book.rs:68`, about 106 B | Commit every 8192 rows; returns false on any error, no retry here |
| B7 | `pool_topology.rs:435` `write_batch` (SQL `:405`) | pool-topology task; feed channel 4096 (`:725`), `try_send` drop (`:535`,`:558`) | pulse.pools | RMT(ver) (mint,venue,pool), ver = slot | none | no | none | **SAFE** | VALUES, about 230 B/row INFERRED | 500 rows per insert (`:68`), buffer cap 20_000 (`:88`). Failure: rest of the batch dropped, `WRITE_ERRORS_TOTAL` (`:930`). Has its own producer confirmation gate (`:860-890`) |
| B8 | `wt_lane.rs:599` `insert_batch` -> `st-wallet-tracking/src/sink.rs:356` (`wt.fills`), `:411`/`:465` (`wt.shed`) | wt live lane (flag `WT_LIVE_FILLS`, default off) | wt.fills; wt.shed | RMT(ver) (wallet,chain,slot,signature,leg_index); RMT(rev) | 1000 / 1000 | no | none (wt.fills feeds no MV) | **SAFE** | FillRow about 300 B INFERRED | Buffer max_rows 2000, age 1 s, capacity 20_000, 4 attempts with jitter (`wt_lane.rs:138-143`); overflow or giving up becomes a wt.shed hole (`:625-640`), shed ledger cap 20_000 (`:115`) |
| B9 | `venue_reconciler.rs:2549` (spawned per event) | venue reconciler | pulse.venue_reconciler_price_events | MergeTree (mint,observed_at) | none | no | none | **UNSAFE** (telemetry) | PriceEventRow about 120 B | One row, timeout; failure logged at debug and dropped |
| B10 | `pro_trader_reconciler.rs:1826` `write_axiom_users` (`:1830`) | pro-trader reconciler | pulse.axiom_users | RMT ORDER BY wallet mig/0140 | none | no | none | **SAFE** | AxiomUserRow about 56 B | Deadline; Err to the caller |
| B11 | `dev_lifetime.rs:2351` `write_rows` (`:2357`), `flush_pending` `:2376` | dev-lifetime worker | pulse.creator_launch_history | RMT(read_at) ORDER BY creator mig/0109 | none | no | none | **SAFE** | LaunchHistoryRow `:512`, about 90 B | Pending rows kept until landed; no new fills bought meanwhile |
| B12 | `identity_ch.rs:386` (`build_identity_insert_sql`, sent `:432`) | identity lane | wt.token_identity | RMT(ver) (mint,chain) mig/0041 | none | no | none | **SAFE** | JSONEachRow about 250 B | Err to the caller |
| B13 | `terminal/open_check.rs:1008` `write` (`:1017`) | open-check dispatcher | pulse.token_completeness | RMT(ver) (mint,facet) mig/0137 | none | no | none | **SAFE** | CompletenessRow about 94 B | Err to the caller |
| B14 | `candle_trust.rs:1010` `write_rows` (`:1017`) | candle trust verifier | pulse.candle_day_trust | RMT(version) (rung,day) | none | no | none | **SAFE** | DayTrustRow about 114 B | Err to the caller |
| B15a | `candle_repair.rs:2796` `write_rows` (`:2803`); owner claim `:313` | candle repair worker | pulse.candle_repair_queue; pulse.candle_repair_owner | RMT(ver) (day,mint); RMT(at) lane | none | no | none | **SAFE** | QueueRow about 144 B | Err to the caller |
| B15b | `candle_repair.rs:1787` `reinsert` (SQL `:687`, q `:785`, usd `:862`), preceded by lightweight DELETE `:720` | candle repair worker | candles_1s or candles_1m; candles_q_*; candles_usd_* (INSERT SELECT from trades) | AMT | 1s/1m: only with the boot ALTER; q/usd: **none** | YES: `candle-repair:{day}:{nonce}:{run}` (`:2680`), `:quote`/`:usd` suffixes (`:1801`,`:1829`) | the 1m cascades | **SAFE-REBUILD** per run (DELETE then INSERT, owner-fenced). An ambiguous `with_retry` inside a run is **UNSAFE on the q/usd rungs** (no window); `verify_fenced` and the next run repair it | server-side | `with_retry` per step (`:2690-2700`) |
| B16 | `candle_backfill.rs:521` `day_insert_sql` (`:538`) after DROP PARTITION `:578`; ledger `:2068` | candle backfill task | candles_1m_backfill_null -> candles_1m; candles_1m_backfill_ledger (RMT(done_at) day) | Null / AMT | none on Null; candles_1m via boot ALTER | no | candles_1m_backfill_mv | **SAFE-REBUILD** (partition dropped first; started/done ledger) | server-side | Per day |
| B17 | `candle_quote_backfill.rs:407` `day_insert_sql` (`:425`) after DROP `:440`; ledger `:555`; `sol_usd_minute` `:693` | quote-candle rebuild (INFERRED daemon) | candles_q/usd 1s and 1m; candles_q_days RMT(written_at); sol_usd_minute RMT(written_at) | AMT / RMT | none | no | q/usd 1m cascades | **SAFE-REBUILD** / **SAFE** | server-side | Per day |
| B18 | `candle_pool.rs:696` `day_insert_sql_shard` (`:706`) after DROP `:1064`; ledger `:264`; `insert` `:990` | pool candle backfill | pool_candles_1s/1m; pool_candles_days | AMT; RMT(written_at) | 1000 | YES: `pool:{VERSION}:{day}:{uuid}` per attempt, plus a shard suffix (`:1069`), with MV-dedup | 1m cascade | **SAFE-REBUILD** plus SAFE-DEDUP | server-side | Per day and shard |
| B19 | `mint_daily_backfill.rs:507` day insert (after `ALTER DELETE` `:539` and ledger delete `:574`); ledger `:550` | mint-daily backfill (operator flag) | mint_daily_backfill_null -> mint_daily; mint_daily_backfill_ledger | Null / AMT | target 1000 | no | 2 MVs to mint_daily | **SAFE-REBUILD** | server-side | Per day; failed day skipped, not ledgered (`:1606`) |
| B20 | `trader_pnl_backfill.rs:435` (after `ALTER DELETE` `:463`, `:498`); ledger `:474` | trader-pnl backfill | trader_pnl_backfill_null -> trader_pnl_daily; ledger | Null / AMT | target 1000 | no | trader_pnl_daily_backfill_mv | **SAFE-REBUILD** | server-side | Per day |
| B21 | `mint_price_summary_backfill.rs:114` | boot backfill | pulse.mint_price_summary | AMT, max/min only | none | no | none | **SAFE** (idempotent aggregates) | server-side | Per partition |
| B22 | `rollup_repair.rs:1107` cell INSERT (token `:3104`) after `DELETE` `:657`; `persist` ledger `:3207` (insert `:3214`) | rollup repair worker | pulse.mint_daily; pulse.mint_daily_repair_pending | AMT; RMT(ver) (mint,day) mig/0094 | 1000 / none | YES: `rollup-repair:{mint}:{day}:{nonce}:{run}` (`:3815`), `rollup-batch:...` (`:3684`) | none below | **SAFE-REBUILD** plus SAFE-DEDUP | LedgerRow `:461`, about 69 B | Err to the worker |
| B23 | Repair-pending ledger producers: `global_fees.rs:1215`, `mint_daily_fp.rs:382`, `mint_daily_mv_since.rs:435`, `registry/exact_counters.rs:1128` (`record_external_inserts`), `truncation_refill.rs:1885`, `zero_exact_verify.rs:574`, `counters_reconcile.rs:2372` | daemon tasks; exact_counters also from the bins | pulse.mint_daily_repair_pending | RMT(ver) (mint,day) | none | no | none | **SAFE** | LedgerRow about 69 B | One insert each; Err to the caller (zero_exact retries the latch until durable, `zero_exact_verify.rs:591`) |
| B24 | `global_fees_fold.rs:842` `insert_deltas` (`:858`), `:970` `insert_dust_deltas` (`:986`) | global-fees fold task | pulse.mint_daily (fee-only / dust-only delta rows) | AMT (mint,day) | 1000 | YES: `gfeefold:{day}:{watermark}:{minute}:{i}` (`:850`), `gfeedustfold:...` (`:978`) | none below | **SAFE-DEDUP** within the same minute bucket. Beyond that, a redo recomputes the delta against the current cell (`:892`, `:1000`), so it stays safe while one pass runs at a time (INFERRED) | FeeOnlyRow `global_fees.rs:1858` about 79 B; DustOnlyRow `:1873` about 71 B | DELTA_BATCH chunks; Err fails the day, which is redone |
| B25 | `mint_daily.rs:1444` | mint-daily confirm observer | pulse.mint_daily_confirmed | RMT(confirmed_at) day | none | no | none | **SAFE** | VALUES | Err to the caller |
| B26 | `token_card_backfill.rs:487` | token-card backfill | pulse.token_card_backfill_ledger (DDL `:465`) | RMT (INFERRED) | none | no | none | **SAFE** | server-side | Per unit |
| B27 | ingest_breaks writers: `consistency_jobs.rs:2650`, `consistency_jobs/phantom_repair.rs:1296`, `deploy_audit.rs:536`, `gap_queue.rs:1627`, `recount.rs:1119`, `restart_gap.rs:374`, `slot_ledger.rs:3869` | J-jobs, gap queue, boot | pulse.ingest_breaks | RMT(updated_at) (kind,slot_from,slot_to) | none | no | none | **SAFE** | IngestBreakRow `recount.rs:270`, about 104 B | Timeouts 10 to 30 s; gap_queue keeps unpersisted items (`gap_queue.rs:1641`) |
| B28 | `slot_ledger.rs:3402` (shortfall), `:3418` (judged) | slot ledger J1 | pulse.slot_shortfall, slot_shortfall_judged | RMT(version) slot; RMT(judged_at) slot | none | no | none | **SAFE** | about 12 / 16 B | Err to the arm, which re-judges |
| B29 | `transfers_backfill.rs:1706` (capped), `:1740` (cursor) | transfers backfill | transfers_backfill_capped, transfers_backfill_cursor | RMT(updated_at) | none | no | none | **SAFE** | CappedRow about 134, CursorRow about 97 B | Rows kept and retried next minute |
| B30 | `gap_heal.rs:4338` `persist_lossy_confirmed` (SQL `:4340`); `live_frontier.rs:126` | gap heal; live-frontier task | pulse.watermark (id=1 / id=2) | RMT(updated_at) id | none | no | none | **SAFE** | VALUES | Retried next tick |
| B31 | `cold_export.rs:329` (`INSERT INTO FUNCTION s3`), `:346` ledger | cold export | S3 Parquet; pulse.exports RMT(exported_at) | n/a | n/a | no | none | **SAFE** (`s3_truncate_on_insert=1`) | server-side | Retried next tick (`:614`) |
| B32 | `ch_burn_ledger/plan.rs:322` (INSERT SELECT from query_log, guarded "count()=0" for the hour), `ch_burn_ledger.rs:649` (pressure); DELETE `plan.rs:191` | ops burn ledger | ops.query_burn_hourly, ops.resource_pressure_hourly | MergeTree | none | no | none | **UNSAFE** on storage, but guarded: the hour is skipped once present, plus a read-back check (`ch_burn_ledger.rs:663`) | server-side / PressureRow about 86 B | Per hour |
| B33 | `consistency_jobs/phantom_repair.rs:445` trader_pnl rewrite (`DELETE` `:440`, INSERT with `insert_deduplicate = 0` `:447`) | phantom repair job | pulse.trader_pnl_daily | AMT | 1000 (dedup disabled on purpose) | no | none | **SAFE-REBUILD** | server-side | Per (mint, day, traders) |

---

## C. st-indexer standalone binaries (human-run)

| # | Path | Table(s) | Engine / window | Token | Verdict | Notes |
|---|---|---|---|---|---|---|
| C1 | `bin/unpriced_reprice.rs:153-156` -> `insert_trade_records` `ch.rs:21328` -> `insert_trades_with_retry` | pulse.trades (+ all MVs) | as A1 | YES `tb2` (writer_epoch 0) | SAFE-DEDUP for an exact rerun; **bypasses the confirmation gate and the existence probes** | chunks of 1000 (`:67`); relabel via `insert_unpriced_records` `ch.rs:21348` (`:173`), SAFE; `record_external_inserts` (`:163`) |
| C2 | `bin/quote_scale_repair.rs:421` (`ALTER UPDATE` from `quote_scale_repair.rs:608`), then `quote_scale_repair/settle.rs:409-478` (intent `:413`, DELETE `:424`/`:432`, INSERT SELECT `rebuild_insert_sql` `quote_scale_repair.rs:701`, gfee re-insert `:747`) | trades tables (mutation), derived AMT tables, mint_daily, mint_daily_repair_pending (`:1036`) | | no | SAFE-REBUILD (delete range then re-insert) | Operator bin |
| C3 | `bin/graduate_quote_repair.rs:460` (ALTER UPDATE, `quote_scale_repair/graduate.rs:883`), `:510`/`:514` (DELETE `graduate.rs:972` plus INSERT `:976` into mint_price_summary) | trades tables, mint_price_summary | | no | SAFE-REBUILD | Operator bin |
| C4 | `bin/foreign_quote_repair.rs:316-319` (`ALTER TABLE {table} DELETE WHERE mint IN`), `:380` record_external_inserts | trade tables (mutation), repair ledger | | no | mutation | Operator bin |
| C5 | `bin/fee_leg_backfill.rs:350` (SideRow), `:864` (CoverageRow) | pulse.trade_fee_legs_backfill RMT(written_at) (mint,signature,event_index); _coverage RMT(completed_at) epoch, mig/0143 | none | no | **SAFE** | 5 retries, 2^n s (`:356-366`) |

`bin/pumpswap_pool_backfill.rs`: no ClickHouse write found (MEASURED grep). `oracle.rs:1159 pf_oracle` and the `w.rs:2362-2639` `pf_*` lane are Postgres.

---

## D. Other services

| # | Path | Table | Engine / window | Token | Verdict | Batching / failure |
|---|---|---|---|---|---|---|
| D1 | st-api `wallet_ledger/ch.rs:257` `insert_fills` (SQL `:280`, sent `:297`) | wt.fills | RMT(ver), 1000 | YES: SHA-256 of the wallet plus every row field (`:207-230`) in the SQL SETTINGS | **SAFE-DEDUP** / SAFE | 20k-row chunks, 60 s deadline; Err discards the walk |
| D2 | st-api `wallet_ledger/ch.rs:484` | wt.wallet_coverage | RMT(rev), none | no | SAFE | 15 s deadline |
| D3 | st-api `wallet_ledger/ch.rs:775` (sent `:829`) | wt.token_identity | RMT(ver) | no | SAFE | |
| D4 | st-api `consistency_parity.rs:572` (sent `:743`) | pulse.ingest_breaks | RMT(updated_at) | no | SAFE | Error logged, not retried |
| D5 | st-wallet-tracker `service/store/ch.rs:1105` `send_rows` -> `ch_queries.rs:228` `ch_insert` (insert `:237`); called by `insert_batch` `ch.rs:1166` (legs, wallet_tx, tombstones, raw_tx, slot_log, gap_log, armed_log, quarantine, sol_usd_minute), plus epochs `:1526`, schema_log `:952`, watermarks, copy_outbox | database `wallet_tracker.*` (schema `crates/st-wallet-tracker/schema/clickhouse/0001_init.sql`): legs and wallet_tx RMT(ver,is_deleted) window 1000; raw_tx RMT(norm_version); slot_log, gap_log, armed_log, quarantine MergeTree window 1000; writer_epochs, schema_log, copy_outbox MergeTree no window; sol_usd_minute RMT(ver); watermarks RMT(rev); no MVs | `Dedup::Token` content token for legs, wallet_tx, tombstones, slot_log, gap_log, armed_log, quarantine (`ch_queries.rs:907-960`); Off for the rest | SAFE / SAFE-DEDUP; **UNSAFE**: copy_outbox, writer_epochs and schema_log (MergeTree, no token) | Insert timeouts; the result is reported to the job owner (`service/writer.rs:1109`); a resend reuses the same tokens (test `ch.rs:2479-2502`) |
| D6 | st-labd `lab/client.rs:520` | pulse.signals_frames (LAB CH only) | MergeTree, 1000 (mig/0080:423) | YES caller token (`:521`) | SAFE-DEDUP | retries and bisect (st-labd metrics) |
| D7 | st-labd `lab/client.rs:393` | bots.replay_days (lab) | RMT(seal_version) | no | SAFE | |

No ClickHouse insert found in st-common, st-botd, st-ws-server, st-engine, st-db, st-ai, st-replay (reader only), st-mcp, st-sniper or st-copytrade (MEASURED greps for `insert::<`, `inserter`, `INSERT INTO`, `query_raw`).

---

## E. Mutations and destructive DML (listed separately)

| Path | Statement | Target |
|---|---|---|
| `redrive.rs:262,310,333,665,684` | `ALTER TABLE ... UPDATE redriven_at` | pulse.txs_undecodable |
| `mint_daily_backfill.rs:539`, `:574` | `ALTER ... DELETE WHERE day`, mutations_sync=1 | mint_daily, mint_daily_backfill_ledger |
| `trader_pnl_backfill.rs:463`, `:498` | `ALTER ... DELETE WHERE day` | trader_pnl_daily, ledger |
| `candle_backfill.rs:578` | `DROP PARTITION` | candles_1m |
| `candle_quote_backfill.rs:440` | `DROP PARTITION` | candles_q/usd 1s and 1m |
| `candle_pool.rs:1064` | `DROP PARTITION` | pool_candles_1s/1m |
| `candle_repair.rs:720` | lightweight `DELETE FROM` (owner-fenced) | candle rungs |
| `rollup_repair.rs:657` | lightweight `DELETE FROM pulse.mint_daily` cell | mint_daily |
| `consistency_jobs/phantom_repair.rs:365` | **lightweight `DELETE FROM` pulse.trades / trades_recent WHERE slot IN (...)** | raw trades |
| `consistency_jobs/phantom_repair.rs:440` | `DELETE FROM trader_pnl_daily` | trader_pnl_daily |
| `quote_scale_repair.rs:608`, `quote_scale_repair/graduate.rs:883` | `ALTER TABLE {trades tables} UPDATE ...` mutations_sync=1 | trades tables (bins) |
| `quote_scale_repair.rs:844`, `graduate.rs:972` | `DELETE FROM` range | derived tables, mint_price_summary |
| `bin/foreign_quote_repair.rs:317` | `ALTER TABLE {table} DELETE WHERE mint IN` | trade tables |
| `ch_burn_ledger/plan.rs:191` | `DELETE FROM ops.* WHERE hour IN` | ops ledgers |
| `ch.rs:9889`, `ch.rs:14703` | `OPTIMIZE ... FINAL` (compaction, not DML) | cold partitions, trades_recent |

## F. scripts/ that write to ClickHouse (MEASURED grep)

- `scripts/ch-repartition.sh:273,276,329,385-386`: INSERT SELECT copy plus `EXCHANGE TABLES` (operator repartition).
- `scripts/candle-0159-repair.sh:75,107,156`: INSERT mint_price_summary, INSERT candle_repair_queue, DELETE mint_price_summary.
- `scripts/ath_repair_classify.py:654,660,665`: scratch insert, DELETE plus INSERT mint_price_summary.
- `scripts/candle-{main-pool,split-volume,dust-main,0122}-requeue-recent.sh`, `candle-requeue-unverified-failed.sh`: INSERT into pulse.candle_repair_queue.
- Fixture or scratch only (INFERRED not prod): `check-ath-seed-sql.py:192,194`, `check-candle-price-golden.py:183-660`, `verify-0044-wallet-transfers-cold.sh:206-259`.

---

## G(a). Where the writer drops or abandons rows after failure

| file:line | What | Metric |
|---|---|---|
| `ch.rs:20619-20634` `record_batch_loss` (from `ch.rs:20563` after retries, and `ch.rs:20592` withdrawal at cap) | live trades batch lost; frontier regressed | `st_indexer_ch_rows_total{table="trades",outcome="dropped"}` (`trades_dropped`), `st_indexer_ch_flush_errors_total` |
| `ch.rs:19990-20005` | boot-band probe failed: batch refused (fail-closed) | `trades_dropped`, `record_resume_band_probe_failures` |
| `ch.rs:4048-4060` `shed`, called at `ch.rs:4279` (lane cap 400_000), `:4314` (64 partitions), `:4341` (per-partition 150_000), `:5145` (10 fails), shutdown `:4505-4540` | old-lane rows shed | `shed_historical` on `st_indexer_ch_rows_total`, `st_indexer_ch_old_lane_dropped_total`, pulse.shed_ranges |
| `ch.rs:4022-4025` | past-retention refusal | `st_indexer_ch_old_lane_dropped_total{reason="past_retention"}` |
| `ch.rs:21850-21883` `force_others!` and every per-arm `Err` on commit (A5-A28) | Inserter batch discarded | `st_indexer_ch_flush_errors_total`, `note_table_insert_failed` |
| `ch.rs:20733-20742` `retain_fee_claims_bounded`; shutdown `ch.rs:23963-23972` | fee_claims overflow / lost at exit | `fee_claims_dropped` |
| `ch.rs:20887-20897`; shutdown `ch.rs:23977-23986` | token_boosts overflow / lost at exit | `token_boosts_dropped` |
| `ch.rs:23577-23590` | txs_undecodable pending over 10_000 | log only, plus `st_indexer_undecodable_buffered_rows` |
| `ch.rs:23667-23684` `retain_undecoded_window` | programs_undecoded windows dropped | log |
| `ch.rs:377` `quote_price_log_commit_lost` | quote_price_log batch lost | `st_indexer_quote_price_log_lost_total` |
| `ch.rs:495` `unpriced_commit_lost` | trades_unpriced batch lost | `trades_unpriced` dropped |
| `ch.rs:23845-23853` | slot_expected commit failed | `slot_expected_dropped` |
| HolderBookMeta / HolderState gates `ch.rs:23205-23290`, `:23305-23326` | refused pre-seed or unwritable | `holder_book_meta_dropped`, `holder_state_dropped` |
| `ch.rs:18862-18876` `write_trade_key_breaks` | key-break ledger lost | `st_indexer_trade_key_breaks_lost_total` |
| `ch.rs:21074` `note_gate_dropped_events`, `ch.rs:20976` `note_gate_drops` | confirmation gate drops rows of abandoned slots (by design) | gate `dropped_abandoned` counters, `trade_key_breaks` `gate_abandoned` |
| `ch.rs:21368` `count_abandoned_events`, recorded `ch.rs:24263` | events still queued in the channel at stop | `st_indexer_ch_writer_abandoned_events_total` |
| Producer-side `try_send` failures (`d.rs:460`, `d.rs:562`, `d.rs:23170-23179`, `holder_stream.rs:3928`, `pool_topology.rs:535`) | row never reaches the writer | `outcome="send_dropped"`, `DURABLE_DROPPED`, `st_indexer_unpriced_send_dropped_total` |

## G(b). In-RAM buffers on the write path

| Buffer | file:line | Bound |
|---|---|---|
| WriterEvent channel | `ch.rs:5895` / `:5977` | 100_000 events (`ch.rs:162`) |
| Live trade batch `TradeBatchState.rows` | `ch.rs:18766`, `ch.rs:21572` | flush at batch_size (5000, max 100_000); withdrawal retention up to 100_000 (`ch.rs:20643`) |
| `recovered_room_rows` | `ch.rs:18811` | cleared with rows (same bound) |
| Duplicate-key window | `ch.rs:18924` | 400_000 keys / 15 min; fork pins 50_000 / 72 h (`ch.rs:18945`) |
| Staged key breaks | `ch.rs:18834` | 50_000 |
| Old-partition lanes (trades, transfers), including sealed chunks | `ch.rs:21551`, `:21554` | 400_000 rows per lane, 150_000 per partition, 64 partitions (`ch.rs:1219-1247`) |
| Shed ledger `shed_pending` / `in_flight` | `ch.rs:3966-3975` | UNBOUNDED in principle; keyed per (partition, reason) with 64 partitions max, so bounded in practice (INFERRED) |
| Confirmation gate held set | `confirmed_gate.rs:163` | 200_000 rows; over cap releases (not drops) `ReleasedCap` (`:991`, `:1129`) |
| Early-abandon set | `confirmed_gate_early.rs:77` | 20_000 |
| `fee_claims_buf` | `ch.rs:21746` | 4096 retained (`ch.rs:20656`) |
| `token_boosts_buf` | `ch.rs:21761` | 4096 (`ch.rs:20802`) |
| `undecodable_pending` | `ch.rs:21685` | 10_000 (`ch.rs:481`) |
| `undecoded_pending` | `ch.rs:21707` | `ROWS_PER_WINDOW * 8` (`ch.rs:411`) |
| `dex_gate` / `dex_pending` | `ch.rs:21664` / `:21666` | 200_000 / cleared each commit (about one batch, INFERRED) |
| `creates_committing` | `ch.rs:21580` | 100_000 (`ch.rs:18393`) |
| `coverage_acks`, `token_card_acks` | `ch.rs:21615`, `:21730` | UNBOUNDED Vec, drained at each commit (about one batch, INFERRED) |
| Each Inserter's open INSERT | `build` `ch.rs:21779` | max_rows = small_table_batch_size (5000), age 5 s via cadence |
| Holder-state coalescing (producer) | `holder_stream.rs:2956` | 200_000 (mint, owner) entries, flush every 30 s |
| Pool topology buffer and feed | `pool_topology.rs:74`, `:88` | 4096 feed, 20_000 buffer |
| wt_lane WriteBuffer | `wt_lane.rs:138-143` | 20_000 rows; shed ledger 20_000 (`:115`) |
| dev_lifetime pending | `dev_lifetime.rs:2376` | no new fills while unwritten (INFERRED bound) |

## G(c). WriterEvent variants (`w.rs:152-367`)

Carry rows: `Trade` `w.rs:153`; `Create` `:168`; `Graduate` `:169`; `Cohort` `:172`; `Coverage` `:175`; `CoverageDurable` `:178` (+ack); `Watermark` `:183`; `Transfer` `:189`; `WalletTransfer` `:196`; `HolderSnapshot` `:200`; `WalletLink` `:206`; `DexOrder` `:210`; `DexChecked` `:216`; `FeeClaim` `:223`; `TokenBoost` `:230`; `HolderBookMeta` `:241`; `HolderState(Vec)` `:259`; `UnpricedTrade` `:270`; `UndecodableWindow` `:271`; `UndecodedPrograms(Vec)` `:285`; `TokenCard` `:296`; `TokenCardDurable` `:306` (+ack); `SlotExpected(Vec)` `:320`; `QuotePriceLog` `:324`.
No row (control): `TradeFlush` `:159`, `MintTradesPending` `:167`, `LaneMark` `:337`, `SetCeiling` `:344`, `SetFloor` `:348`, `Mark` `:357`.

Producers (MEASURED, files constructing each variant outside tests): Trade from d.rs, gap_heal, chain_catchup, redrive, trade_backfill, seven_day_backfill, store_rule, unpriced, axiom_fees, global_fees, fanout/own_fill_stamp. Create from d.rs, creator_repair, seven_day_backfill, stonkfun_backfill. Graduate from d.rs and seven_day_backfill. Cohort from cohort_backfill and cohort_rederive. Coverage and CoverageDurable from trade_backfill. Watermark from gap_heal, chain_catchup, consistency_jobs. Transfer from transfers_live, gap_heal, trade_backfill. HolderSnapshot from holder_reconciler and registry/mod. WalletLink from insider_graph. DexOrder, DexChecked and TokenBoost from registry_dex_paid. HolderBookMeta from holder_meta_sticky. HolderState from holder_stream. TokenCard and TokenCardDurable from token_card, token_card_sticky, registry/mod, curve_age_anchor, creator_repair, token_card_backfill. SlotExpected from slot_ledger and ingest_observe. QuotePriceLog, FeeClaim, WalletTransfer, Undecodable* and UnpricedTrade from d.rs (and unpriced.rs).

## H. Candidate modules from the brief that do NOT write ClickHouse directly

`fold_proof` (no such module at this commit); `holder_ledger.rs` (RAM only); `dev_ratio_reconciler.rs` (reads pulse.creates); `quote_price_pool.rs`, `quote_prices.rs` (RAM; the log goes through `QuotePriceLog`); `safety_flags.rs` (card fields, via TokenCard); `registry_dex_profile.rs` (TokenCard events); `registry/pool_fee_config.rs` (RAM); `history_heal.rs` (a filter used by the trade_backfill HistoryHeal lane, which writes through the Trade arm); `bin/pumpswap_pool_backfill.rs` (no CH write). `exact_counters` writes only the repair-ledger record (B23) and holds commit tickets.

## I. Corrections and additions vs `03-phantom-trades/77-clickhouse-write-inventory.md`

1. NEW bypass: `holder_walk.rs:1326` writes `holder_state`, `holder_walk_cursor` and `holder_book_meta` outside the writer (B5).
2. NEW: `global_fees_fold` writes delta rows straight into `pulse.mint_daily` (B24); seven repair-ledger producers (B23); `candle_pool` (B18); `fee_leg_backfill` (C5); phantom_repair's raw `DELETE FROM pulse.trades` (E); st-wallet-tracker `wallet_tracker.*` store (D5).
3. REMOVED: `ExecFeeInflated` / `pulse.exec_fee_inflated` (dropped in mig/0175).
4. FIXED: `programs_undecoded` feeds no MV.
5. MV targets with **no dedup window**: `candles_q_1s/1m`, `candles_usd_1s/1m`. An ambiguous trades or candle-repair retry can double-fold them (INFERRED per 0.7).
