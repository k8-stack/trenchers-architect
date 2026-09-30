# ClickHouse ingestion + materialized-view audit — solana-terminal `origin/main` @ 99a7270df

Worktree: `/home/anand/TrenchersAI/st-wt-chaudit2`. Read-only audit performed 2026-09-30: no edits, no cargo, no database queries, no kubectl. Every claim cites `file:line` under that worktree (frontend claims cite `/home/anand/TrenchersAI/trenchers_fe`). "Prod value" means the value committed in `k8s/frankfurt/apps/st-indexerd.yaml` / `st-api.yaml`; live `kubectl set env` overrides are invisible to a git-only audit.

Path shorthands used throughout: `CH` / `CH.rs` = `crates/st-indexer/src/persistence/clickhouse.rs` (32,958 lines); `M/NNNN` = `migrations/clickhouse/NNNN_*.sql`; other `.rs` paths are relative to `crates/st-indexer/src/` unless prefixed.

## How to read this document

| Section | Covers | RISK lines |
|---|---|---|
| 1 | Write pipeline: LaserStream → lanes → `WriterEvent` channel → single writer task → every ClickHouse inserter, batch knobs, insert settings, retries, failure handling, metrics | 15 |
| 2 | Trade-writing lanes, the dedup/idempotency model end to end, fork/commitment handling, restart/resume | 15 |
| 3 | All 101 ClickHouse migrations: boot application mechanism, table catalogue, every MV body, hand-run vs boot-applied | 19 |
| 4 | Candle pipeline: rungs, read path, ring/coalescer, live candle, repair, trust, 1m backfill, main pool, frontend intervals | 17 |
| 5 | Backfill / healing jobs, and the cross-cutting double-fold analysis | 17 |
| 6 | Env-flag inventory (prod values, defaults, clamps, meaning, dead/stale flags) | 18 |
| Top 15 | Findings ranked by impact, each pointing back to its evidence | — |

## Executive summary (the shape of the system)

1. **One writer task, one channel.** LaserStream (`Processed` commitment, `laser.rs:1010`) feeds 4 ingest lanes (bounded 4,096 each, blocking on full) → parser → `WriterEvent` into a **hard-coded 100,000-slot mpsc** (`CH:162`) drained by a single `writer_loop` task. The live path never blocks: a full channel drops the trade and regresses the durable frontier so the gap healer replays it from chain (`bin/st-indexerd.rs:256-265, 2021-2036`).
2. **Two physical insert paths for `pulse.trades`.** Rows younger than 2 UTC days go through the *live lane* (batch `CH_WRITER_BATCH_SIZE`=5000 / `CH_WRITER_MAX_BATCH_AGE_MS` prod 5000, code default 1000); older rows go through the *old-partition lane* (per-day buffers, 25k-row seal, 50k-row inserts, 120 s timeout, shed to `pulse.shed_ranges` after 10 failures). Both stamp a content-hashed `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views=1`, a deterministic `query_id`, and a per-lane `log_comment` (`CH:7424-7437`). No `async_insert` anywhere.
3. **The engine does not dedup for you.** `pulse.trades` is `ReplacingMergeTree(block_time) ORDER BY (slot, signature, event_index)` on prod (0092's mint-first key is DDL'd and rehearsed on ft-1 but **not** applied to prod). `block_time` is identical on every copy of a trade, so the "version" never chooses. Meanwhile three additive MVs on prod (`candles_1s_mv`→`candles_1m_mv`, `mint_daily_mv`, `trader_pnl_daily_mv`; `trade_rollup_5m_mv` is OFF on prod because `CH_WINDOW_MV` is unset) fold **every inserted row at insert time and are never unfolded**. The real dedup contract is therefore "no duplicate may reach the INSERT", enforced by an in-RAM 15-min/400k-key door plus three table probes — two of which **fail open** and one of which is **inert until the writer's first flush** after every restart.
4. **Phantoms are permanent.** Because ingest is at `Processed` and nothing in `crates/st-indexer/src` ever deletes from `pulse.trades`, trades from forked/skipped slots stay in raw and in every MV. Detection is sampled (J7: 300 slots of one hour per day) and J1 treats `landed > expected` as "never a break" by design.
5. **Candles are two rungs plus read-time roll-ups.** Only `candles_1s` (30-day TTL) and `candles_1m` (365-day TTL, cascade from 1s) exist; all 14 API resolutions (`1S..1440`) are `toStartOfInterval` + `-Merge` at read time. The 1s MV body has been rewritten forward-only 8 times; the prod trust boundary that is supposed to advance on every rewrite is still 2026-08-18, and the constant that lets cascade days earn a verdict is 2026-11-08.
6. **Schema is applied by st-indexerd at boot from `include_str!` constants in a hard-coded order with no ledger.** `MODIFY QUERY`/`MODIFY TTL`/`MODIFY SETTING` are re-issued every boot (an older image reverts newer MV bodies); 20 files are "records of hand-run steps"; a fresh environment built from the migrations alone does not match prod's shape (30-day DELETE TTL vs 60-day cold MOVE, daily partitions on `creates`/`graduations`).

## Cross-section reconciliation (where the agents' drafts disagreed, and what is true)

- **R1 — Is prod `pulse.trades` mint-first?** No. Section 2's draft header called the table "prod, post-0092". `docs/architecture/clickhouse-remediation-log-2026-09.md:272-276` states the 0092 re-sort "is **not in prod**"; the prod manifest pins `CH_TRADES_MINT_ORDERED=0` (`k8s/frankfurt/apps/st-indexerd.yaml:592-593`). Prod is `ORDER BY (slot, signature, event_index)` with `idx_mint` + `idx_trader` blooms. Section 2's dedup analysis is key-agnostic and stands; only the RISK about `committed_band_keys_sql` scanning `idx_slot` on the mint-first table is **ft-1/future-prod**, not prod-today.
- **R2 — Is `trade_rollup_5m` folding on prod?** No. It is gated by `CH_WINDOW_MV` (opt-in, `CH:7601-7606`), which is unset in prod (`st-indexerd.yaml:624` lists it as a code default). Every RISK that names `trade_rollup_5m` alongside `mint_daily`/`trader_pnl_daily`/candles applies on prod to the latter three only.
- **R3 — Which gap-heal path is live on prod?** The durable queue (`GAP_HEAL_QUEUE` default ON, `gap_queue.rs:133`; unset in prod). The unfiltered `ReplayLane::Live` small-gap sweep (`gap_heal.rs:4627, 5866`) is the `GAP_HEAL_QUEUE=0` rollback path. It still matters (it is one env var away) but is not the steady-state prod exposure.
- **R4 — Does `quarantine_replay` re-walk through a fail-closed insert path?** Its module doc says so (`quarantine_replay.rs:33-36`); it does not. `trade_backfill` sends unfiltered `WriterEvent::Trade{lane: HistoryWalk}` (`trade_backfill.rs:9166`) and both writer filters that then apply fail open (`CH:1930`, `CH:16399`). Verified by the assembler.
- **R5 — Verified directly by the assembler (not only by the section agents):** `Processed` default (`laser.rs:1006-1010`); J1 "landed > expected is never a break" (`slot_ledger.rs:155-157`); no `DELETE`/`DROP PARTITION` against `pulse.trades` anywhere in `crates/st-indexer/src` (only `mint_daily`, `candles_1m`, `candle_repair`); shutdown takes the `None` arm without draining `rx` and no `try_recv`/`close` exists in `CH` (`CH:18151-18157`); the live insert awaits bare with no `with_timeouts`/`send_timeout`/`end_timeout` anywhere in `CH` (`CH:17243-17250`); 23 `let _ = …try_send` sites in `bin/st-indexerd.rs` and 5 in `seven_day_backfill.rs`; `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX=1787011200` = 2026-08-18 00:00Z with the manifest's own "ADVANCE this value on the next MV MODIFY QUERY" comment (`st-indexerd.yaml:1028-1040`); `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX = 1_794_096_000` = 2026-11-08 00:00Z (`terminal/mod.rs:1479`).

---


# Section 1 — Write pipeline


All paths are under `/home/anand/TrenchersAI/st-wt-chaudit2/crates/st-indexer/src/` unless stated. `CH` = `persistence/clickhouse.rs` (32,958 lines). Crate: `clickhouse = 0.13.3`, features `lz4, rustls-tls, inserter, chrono` (`/home/anand/TrenchersAI/st-wt-chaudit2/Cargo.toml:99`, `Cargo.lock:996-998`). Vendored crate source cited as `clickhouse-0.13.3/src/...` (`~/.cargo/registry/src/*/clickhouse-0.13.3`).

Note on scope: `persistence/snapshot.rs` is the **Redis** registry snapshot (`snapshot.rs:1-18`), not a ClickHouse writer. `retry_budget.rs` is a per-mint **RPC/DAS re-ask budget** for reconcilers (`retry_budget.rs:1-60`; users at `insider_reconciler.rs:273`, `holder_reconciler.rs:260`, `registry_supply.rs:180`) and is not used by any ClickHouse insert path. The Postgres `writer.rs` `WriterEvent` writer has no production caller (`CH:18274-18278`).

---

## 1. Pipeline (ingest → channels → writer task → HTTP)

```
Helius LaserStream gRPC (SubscribeUpdate)
   │  laser.rs RouterSink::route / send_lane
   ▼
[ingest lanes]  N = ST_INGEST_WORKER_LANES (default 4, clamp 1..=8)          laser.rs:2235-2249
   each lane: tokio::mpsc::channel(ST_INGEST_QUEUE_CAP) (default 4096, 64..=65_536)  laser.rs:2071-2081, 4946
   backpressure: try_send → on Full: INGEST_QUEUE_SATURATED++ then BLOCKING send().await
                 (gRPC receive stalls; nothing dropped)                       laser.rs:3268-3287
   │  handler = st-indexerd.rs per-venue arms (parse → TradeRecord)
   ▼
send_trade_and_stamp(): ch.try_send(WriterEvent::Trade(rec))                bin/st-indexerd.rs:126, 256
   on Err (channel full/closed): decode-funnel WriterSendFailed metric        bin/st-indexerd.rs:257-265
                                 + frontier.note_dropped(slot)  → healer replays from chain
                                                                              bin/st-indexerd.rs:2021-2036
   (LIVE path NEVER blocks; "a slow ClickHouse must never stall stream ingestion")  CH:16-26
   │
   ▼
[writer channel]  ClickHouseSender = mpsc::Sender<WriterEvent>              CH:4682
   capacity = ClickHouseConfig.channel_capacity = 100_000, HARDCODED (no env knob)   CH:105-107, 162, 5228, 5305
   │
   ▼
[writer task]  ONE tokio task: writer_loop(...)                               CH:5231-5240 (spawn), 17345-19600+
   tokio::select! { biased; stop.changed() ; rx.recv() ; force_tick(5s) }     CH:18151-18190
   ├─ pulse.trades LIVE lane: TradeBatchState (writer-owned Vec<TradeRow>)    CH:15338-15387
   │     flush when rows >= CH_WRITER_BATCH_SIZE or age >= CH_WRITER_MAX_BATCH_AGE_MS   CH:16287-16289, 18416-18421
   │     + idle tick every 5s (FORCE_FLUSH)                                    CH:17690-17696, 18159
   │     insert_trades_with_retry → client.insert::<TradeRow>("trades")       CH:17215-17296
   ├─ pulse.trades / pulse.transfers OLD-PARTITION lane (block_time ≥ 2 UTC days old)
   │     OldPartitionLane<R> per table, per-partition buffers, sealed chunks  CH:1211, 3511+, 18397-18413
   │     insert_old_batch under tokio::timeout(120s)                          CH:3044-3116, 4463-4475
   ├─ ~20 small tables: clickhouse::inserter::Inserter<T>, built lazily       CH:17650-17660 (build), 17500-17640
   │     max_rows = CH_SMALL_TABLE_BATCH_SIZE, period = None (batching on)     CH:1008-1015, 17663-17665
   │     force-flushed on small_cadence (CH_SMALL_TABLE_MAX_BATCH_AGE_MS) from BOTH
   │     the event path and the idle arm                                       CH:18122-18137, 18183-18186
   ├─ fee_claims / token_boosts: writer-OWNED retained Vec, 15s insert timeout, retained across failures
   │                                                                           CH:17598-17630, 16930-16975
   └─ shed_ranges ledger / trade_key_breaks ledger / mint_daily fold (side inserts)
   │
   ▼
clickhouse::Client (HTTP, lz4) → CLICKHOUSE_URL                              CH:5212-5227
```

### Backpressure / drop policy per producer

| Producer | Send mode | On full channel | Counter / accounting | Cite |
|---|---|---|---|---|
| Live venue arms (trades) | `try_send` | drop row; `frontier.note_dropped(slot)` regresses durable watermark → gap healer replays | `st_indexer_decode_funnel{stage=writer_send_failed}` | `bin/st-indexerd.rs:256-265, 2021-2036` |
| Live arms (Create/Graduate/FeeClaim) | `let _ = tx.try_send(...)` | **silent drop** (no counter, no frontier) for most Create/Graduate sends | none | `bin/st-indexerd.rs:10653, 10768, 11619, 11663, 11936, 11974, 12039, 12069, 12134, 12164, 12246, 12275, 12356, 12384, 12455, 12485, 12552, 16916, 17404` |
| Live wallet transfers | `try_send` | drop, counted | `st_indexer_ch_rows_total{table=wallet_transfers,outcome=send_dropped}` | `bin/st-indexerd.rs:20991-20997` |
| Lane marks (`LaneMark`) | `try_send` | drop (mark only) | — | `laser.rs:3091-3092, 3139` |
| chain_catchup `ch_send` | `try_send` → blocking `send` under **2s** timeout | drop, counted | `st_indexer_ch_rows_total{table=trades,outcome=dropped_catchup}` (`dropped_catchup_too_old` for past-horizon rows → `shed_redrive::note_horizon_drop`) | `chain_catchup.rs:784, 865-930` |
| trade_backfill `send_writer_batch` | `reserve_many(rows)` under **2s** timeout; refuses batch > channel cap | returns false; caller retries next pass | — | `trade_backfill.rs:249, 7551-7575` |
| transfers_backfill | same helper, **5s** | retried next minute | warn | `transfers_backfill.rs:148, 1110` |
| gap_heal replay | `try_send` | drop, counted, **"will not be retried by this lane"**, no frontier regression | `st_indexer_ch_rows_total{table=trades,outcome=heal_enqueue_refused}` | `gap_heal.rs:4008-4016, 4147-4149, 4770-4783` |
| seven_day_backfill | `let _ = tx.try_send` | **silent drop** | none | `seven_day_backfill.rs:2372, 2455, 2555, 3147, 3747` |
| redrive.rs | `try_send` | (counted in that module) | — | `redrive.rs:841` |
| shed_redrive barrier (`TradeFlush`) | `send` under 2s, ack under 30s | release refused (fail closed) | — | `shed_redrive.rs:252-255` |

### Shutdown path
`ClickHouseHandle::shutdown` drops its sender, sends `stop=true`, awaits the join (`CH:5036-5047`). The loop polls `stop.changed()` **before** `rx.recv()` (`biased;`, `CH:18151-18157`), so it exits to the `None` arm with whatever is still queued in the channel **undequeued**; the `None` arm flushes only the in-RAM batches/inserters (`CH:19520-19600`) and never drains `rx` (no `rx.try_recv`/`rx.close` anywhere in CH). Daemon order: ingest lanes drained → snapshot task → `clickhouse.shutdown()` (`bin/st-indexerd.rs:26975-27012`).

---

## 2. Every ClickHouse writer / inserter

Common to every insert issued from the writer's client: `INSERT_SETTINGS = max_insert_threads=1, max_insert_block_size=100000` stamped via `Client::with_option` (`CH:4677-4680, 5225-5227`). No `async_insert`, no `wait_for_async_insert`, no `input_format_*` anywhere in the indexer write path (grep of CH shows only `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views`, `query_id`, `log_comment`, `max_insert_threads`, `max_insert_block_size`, `max_execution_time`). Metric helpers: `note_table_commit` → `st_indexer_ch_last_insert_timestamp_seconds{table}` + `st_indexer_ch_inserts_total{table,outcome=committed}` (`CH:779-800`); `note_table_insert_failed` → `st_indexer_ch_inserts_total{outcome=failed}` (`CH:844-846`); `sync_stats_metrics` → `st_indexer_ch_rows_total{table,outcome=inserted|dropped}` per table plus trades-only outcomes `shed_historical, dedup_preexisting, dedup_boot_band, dedup_committed, dedup_in_batch, past_retention` and transfers `shed_historical` (`CH:555-690`); `st_indexer_ch_flush_errors_total`; `st_indexer_ch_newest_data_{slot,timestamp_seconds}` (`record_ch_newest_data`, `CH:16783-16785`); `st_indexer_ch_old_lane_dropped_total{lane,reason=past_retention}` (`CH:3577`). Registered freshness tables (`CH_WRITER_TABLES`, `CH:706-726`): trades, creates, graduations, cohorts, coverage, watermark, transfers, wallet_transfers, holder_snapshots, holder_book_meta, holder_state, wallet_links, dex_orders, dex_checked, trades_unpriced, exec_fee_inflated, slot_expected, token_card, fee_claims, token_boosts.

| # | Writer (fn) | Source | Target table(s) | Batch size | Max batch age | Flush trigger | Insert settings | Retry | On final failure | Metrics |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | LIVE trades: `TradeBatchState::flush_rows` → `insert_trades_with_retry` | `CH:16317-16815, 17215-17296` | `pulse.trades` | `CH_WRITER_BATCH_SIZE` default **5000**, clamp 100..=100_000 (`CH:875, 886-890`) | `CH_WRITER_MAX_BATCH_AGE_MS` default **1000**, clamp 50..=10_000 (`CH:882, 894-898`) | size OR age on each event (`CH:16287-16289, 18416-18421`); idle tick 5s (`CH:18159`); `TradeFlush` barrier (`CH:18424-18433`); shutdown (`CH:19522-19524`) | `insert_deduplication_token` = sha256 over every persisted field incl. writer_epoch (`CH:7370-7395`), `deduplicate_blocks_in_dependent_materialized_views=1`, `query_id=st-indexer:trades:<token>`, `log_comment="st-indexer writer=live table=trades lane=... rows=N"` (`CH:7407-7437, 7514-7527`), plus INSERT_SETTINGS | `CH_WRITER_RETRY_ATTEMPTS` default **3** (0..=10), `CH_WRITER_RETRY_BASE_MS` default **1000** (100..=60_000), 4x growth → 1s/4s/16s (`CH:1122-1168`); Code 202 saturation: 5s spacing, 60s wall, does not consume budget (`CH:1766-1799, 17259-17278`); **no per-attempt timeout** (`CH:17243-17250`) | rows dropped from RAM, `stats.trades_dropped += n`, `frontier.note_flush_lost(min_slot)` → healer replays from chain; `error!` (`CH:16795-16815`) | rows `inserted/dropped`, `dedup_*`, `flush_errors`, `inserts committed/failed`, newest_data, `st_indexer_trade_batch_duplicate_keys*` |
| 2 | OLD-partition lane trades: `OldPartitionLane<TradeRow>::admit/tick/try_flush` → `insert_old_batch` | `CH:3511-4675, 3044-3116` | `pulse.trades` (rows with block_time ≥ 2 UTC days old, `CH:1211`) | seal at `OLD_FLUSH_MIN_ROWS` **25_000** (`CH:1214`); ≤ `OLD_FLUSH_MAX_INSERT_ROWS` **50_000** per INSERT (`CH:1597`); per-partition hold cap 150_000 (`CH:1220`); lane cap 400_000 (`CH:1238`); ≤ 64 partitions (`CH:1242`) | `OLD_FLUSH_MAX_AGE` **300s** in hot horizon; **7200s** past cold horizon (`CH:1249, 1569`) | rows threshold on admit, age on tick (from idle arm AND event path every 5s, `CH:18120-18135`), shutdown (20s budget `CH:1624`) | same options as #1 with `writer=old_partition` (`CH:3053-3056`); pre-existence probe before seal (`PREEXISTING_FILTER=true` for trades, `CH:2902-2916, 2974`; transfers `false`, `CH:3015`), `CH_OLD_LANE_DEDUP` | same RetryPolicy but **fails fast on Code 252** (`CH:3074-3078`); each attempt wrapped in `OLD_INSERT_TIMEOUT` **120s** (`CH:1609, 4463-4475`); on failure chunk HELD under frozen token, partition backoff 300s doubling to 6h (`CH:1583-1588`) | after `OLD_SEALED_MAX_FAILS` **10** consecutive failures chunk is **shed** → `shed(InsertFailed)` → `pulse.shed_ranges` row + `frontier.note_historical_dropped` (`CH:4580-4605, 3600-3620`) | `st_indexer_ch_rows_total{trades,shed_historical|dedup_preexisting|past_retention}`, `st_indexer_ch_old_lane_dropped_total`, `shed_ranges` inserts |
| 3 | OLD-partition lane transfers (`OldPartitionLane<TransferRow>`) | `CH:17468-17471`, Transfer arm | `pulse.transfers` | same as #2 | same | same | token domain `xb2` (`CH:7397-7400`); **no pre-existence filter** (`PREEXISTING_FILTER=false`) | same | same (shed) | `{table=transfers,outcome=shed_historical}` |
| 4 | `shed_ranges` ledger: `write_shed_ledger` / `flush_shed_ledgers` | `CH:3443-3510` | `pulse.shed_ranges` | all pending rows of both lanes in one INSERT | heartbeat `CH_SHED_LEDGER_HEARTBEAT_MS` default **20_000**, clamp 1_000..=30_000 (`CH:997-1001`); real shed rows written on the tick that produced them | cadence or `has_loss_rows` | INSERT_SETTINGS only, no token | none; `OLD_PROBE_TIMEOUT` **5s** per write; failure DEBUG-logged and retried next tick; shutdown 3 attempts × 250ms (`CH:1629-1632`) | rows stay in RAM; lost on process exit | `st_indexer_ch_rows_total{shed_ranges,inserted}`, `inserts committed/failed` |
| 5 | Small-table `Inserter<T>` (creates, creates_provisional, graduations, cohorts, coverage, watermark, transfers(live), wallet_transfers, holder_snapshots, holder_book_meta, holder_state, wallet_links(+pre0096), dex_orders, dex_checked, trades_unpriced, exec_fee_inflated, quote_price_log, undecodable_windows, programs_undecoded, slot_expected, token_card) | `CH:17493-17640` (decls), `17650-17660` (`build`), arms `18436-19520` | those `pulse.*` tables | `with_max_rows(CH_SMALL_TABLE_BATCH_SIZE)` default = batch_size (5000), clamp 100..=100_000 (`CH:968-972`) | `with_period(None)` when `CH_SMALL_TABLE_BATCHING` on (default) (`CH:1008-1015`); age bound = `CH_SMALL_TABLE_MAX_BATCH_AGE_MS` default **5000**, clamp 1_000..=30_000 (`CH:959-963`); with batching off: inserter period = `max_batch_age` and force every 5s | `ins.commit()` after each write (row cap), `force_flush_small_tables!` from event path + idle arm on cadence, `end()` at shutdown | INSERT_SETTINGS only — **no dedup token, no log_comment** | **none** (crate discards buffer on failed commit, `clickhouse-0.13.3/src/inserter.rs:256-262`); crate `send_timeout`/`end_timeout` default None (`src/insert.rs:142-143`), none set in CH | buffered rows lost; counted only as `stats.flush_errors += 1` and `inserts{failed}` for most tables (e.g. transfers commit Err arm); `*_inserted` had already been incremented at `write()` — exceptions with take-back: trades_unpriced (`unpriced_commit_lost`, `CH:505`), exec_fee_inflated (`CH:386`), quote_price_log (`CH:380`); undecoded/undecodable keep pending copies (`CH:421, 491`) | per-table `rows inserted/dropped`, `inserts committed/failed`, `last_insert_timestamp` |
| 6 | fee_claims retained buffer: `flush_fee_claims` | `CH:16930-16975`, gate `16860-16900` | `pulse.fee_claims` | size trigger `CH_SMALL_TABLE_BATCH_SIZE`; retain cap `FEE_CLAIMS_RETAIN_MAX` **4096** (`CH:16828`) | `CH_SMALL_TABLE_MAX_BATCH_AGE_MS` via `retained_flush_due` (`CH:1022-1040`) | size/age from event path + idle arm (round-robin with token_boosts, `CH:18084-18120`), shutdown | INSERT_SETTINGS; no token (relies on block-hash `non_replicated_deduplication_window`) | forever, gated by exponential backoff 1s→60s (`CH:16855-16860`); per attempt `tokio::timeout(15s)` (`CH:16839`) | overflow drops oldest into `fee_claims_dropped`; at shutdown unsent rows counted lost with `error!` (`CH:19525-19535`) | `rows{fee_claims,inserted|dropped}`, `inserts committed/failed` |
| 7 | token_boosts retained buffer: `flush_token_boosts` | `CH:17090-17140` | `pulse.token_boosts` | cap **4096** (`CH:16976`) | same as #6 | same | same | same 15s timeout | same | same |
| 8 | `trade_key_breaks` ledger: `TradeBatchState::flush_key_breaks` → `insert_trade_key_breaks` | `CH:15389-15398, 15453-15462, 16231-16264` | `pulse.trade_key_breaks` (0102) | `TRADE_KEY_BREAKS_MAX_ROWS` **2000** | **60s** | age/rows after a committed trades flush; inline at shutdown; runs on its OWN spawned task | INSERT_SETTINGS | none; `TRADE_KEY_BREAKS_INSERT_TIMEOUT` **10s** | rows dropped, `record_trade_key_breaks_lost` + warn (`CH:15440-15449`) | `st_indexer_trade_key_breaks_lost_total` |
| 9 | mint_daily write-time fold: `mint_daily_fold::insert_fold` (called from old-lane `fold_committed_chunk`) | `mint_daily_fold.rs:346-392`, `CH:3136-3240` | `pulse.mint_daily_backfill_null` (staging Null table → MV → `pulse.mint_daily`) | one committed sealed chunk | n/a | after an old-lane chunk commits | `insert_deduplication_token` derived from the chunk token, `deduplicate_blocks_in_dependent_materialized_views=1`, `query_id`, `log_comment ... fold=mint_daily` (`mint_daily_fold.rs:327-343`) | **3** attempts, 500ms backoff, **60s** timeout each (`mint_daily_fold.rs:120-126`) | cells handed to `rollup_repair` ledger | `st_indexer_mint_daily_fold_rows_total{folded,fold_failed,skipped_*}` (`CH:660-680`) |
| 10 | `ingest_pins`: `write_ingest_pin` | `CH:6147-6163` | `pulse.ingest_pins` (0103) | 1 row | n/a | at boot/schema ensure (pin proposal) | plain insert on the admin client | none; refused pre-lock (`pin_writes_refused`, `CH:9334`) | provisioning stops (`Err`) unless read-back finds a pin (`CH:6230-6260`) | — |
| 11 | `insert_trade_records` / `insert_unpriced_records` (out-of-loop repair tool) | `CH:17311-17343` | `pulse.trades`, `pulse.trades_unpriced` | caller batch | n/a | `bin/unpriced_reprice` | same as #1 (`writer_epoch=0`) | same RetryPolicy | error returned | — |
| 12 | `trades_recent` seed (`seed_trades_recent`) | `CH:12200-12300` | `pulse.trades_recent` | server-side `INSERT ... SELECT` per day | n/a | one-shot at boot when `CH_TRADES_RECENT_SEED=1` | `insert_allow_materialized_columns=1, max_threads=2, max_insert_threads=1, max_execution_time, max_memory_usage` (`CH:12222-12235`) | none | logged | — |
| 13 | `holder_book::write_snapshot` (own inserter, outside writer loop) | `holder_book.rs:745-790` | `pulse.holder_book` | `with_max_rows(8192)`, commit every 8192 rows | n/a | per snapshot | client defaults | none | returns false; caller retries per lane policy | (module metrics) |
| 14 | slot_ledger / recount / consistency_jobs / deploy_audit / restart_gap / gap_queue | `slot_ledger.rs:3300-3330, 3769`; `recount.rs:1101`; `consistency_jobs.rs:2091`; `deploy_audit.rs:532`; `restart_gap.rs:249`; `gap_queue.rs:1172` | `pulse.slot_shortfall`, `pulse.slot_shortfall_judged`, `pulse.ingest_breaks` | per call | n/a | per audit pass | plain `client.insert` | none (caller-side) | error propagated/logged | (module metrics) |
| 15 | Other standalone ledgers: `rollup_repair.rs:1468` (`mint_daily_repair_pending`), `candle_repair.rs:1878` (queue), `candle_trust.rs:926`, `dev_lifetime.rs:1374` (`WRITE_TIMEOUT` wrapper), `ch_burn_ledger.rs:646`, `transfers_backfill.rs:1205,1235`, `identity_ch.rs:378` (`INSERT ... FORMAT JSONEachRow` into `wt.token_identity`), backfill ledgers via raw SQL (`candle_backfill.rs:482,2018`, `mint_daily_backfill.rs:436,470`, `trader_pnl_backfill.rs:429,464`, `token_card_backfill.rs:481`, `mint_price_summary_backfill.rs:113`, `gap_heal.rs:3611`, `live_frontier.rs:121` watermark, `pool_topology.rs:401`, `search_ch.rs:3372,3475`, `cold_export.rs:328,345`) | as listed | as listed | per call | n/a | module cadence | mostly plain; backfill SQL carries `max_execution_time`/mem guards | mostly none | logged | module-specific |

---

## 3. ClickHouse client construction and `CH_*` / `CLICKHOUSE_*` env

Client (writer): `Client::default().with_url(url).with_user(user).with_password(pw).with_database(db)` then `SELECT 1` probe, then fold `INSERT_SETTINGS` (`CH:5212-5227`; held writer `CH:5289-5299`). Crate defaults that apply because nothing overrides them:
* Compression: **LZ4** (feature `lz4` on, not `test-util`) — `clickhouse-0.13.3/src/compression/mod.rs:27-35`; no `with_compression` call in CH.
* HTTP: hyper client, `pool_idle_timeout` **2s**, TCP keepalive **60s** (`src/http_client.rs:41-45, 75`); a batch that arrives >2s after the previous one opens a new TCP connection.
* Timeouts: **none** — `Insert.send_timeout/end_timeout = None` (`src/insert.rs:142-143`); `Query::fetch_*` has no timeout (acknowledged in CH:1598-1603 and 16829-16834). Only the call sites listed in §2 wrap with `tokio::time::timeout`.
* An `Insert` opens the HTTP request on the FIRST `write` (`src/insert.rs:229-231` → `init_request`) and streams 254 KiB chunks (`src/insert.rs:23-26, 217`), so an `Inserter` holds an open streaming INSERT from first row to commit.
* Connection pool: hyper's default pool (no `pool_max_idle_per_host` set); one connection per concurrent request.

| Env var | Where read | Default | Clamp / parse |
|---|---|---|---|
| `CLICKHOUSE_URL` | `CH:136-158` | unset ⇒ writer disabled | `http://` prepended when no scheme |
| `CLICKHOUSE_USER` | `CH:149` | `trenchers` | — |
| `CLICKHOUSE_PASSWORD` | `CH:150-151` | `trenchers_dev` | — |
| `CLICKHOUSE_DATABASE` | `CH:152` | `pulse` | — |
| (channel capacity) | `CH:162` | **100_000** | no env knob |
| `CH_WRITER_BATCH_SIZE` | `CH:163, 886-890` | 5000 | 100..=100_000 |
| `CH_WRITER_MAX_BATCH_AGE_MS` | `CH:164-166, 894-898` | 1000 | 50..=10_000 |
| `CH_SMALL_TABLE_BATCHING` | `CH:167-169, 940-945` | on | off on `0/false/no/off` |
| `CH_SMALL_TABLE_MAX_BATCH_AGE_MS` | `CH:170-174, 959-963` | 5000 | 1_000..=30_000 |
| `CH_SMALL_TABLE_BATCH_SIZE` | `CH:175-178, 968-972` | = batch_size | 100..=100_000 |
| `CH_SHED_LEDGER_HEARTBEAT_MS` | `CH:179-181, 997-1001` | 20_000 | 1_000..=30_000 (compile-asserted ≤ ½ of 60s stale horizon) |
| `CH_WRITER_RETRY_ATTEMPTS` | `CH:1157-1161` | 3 | ≤10 |
| `CH_WRITER_RETRY_BASE_MS` | `CH:1164-1168` | 1000 | 100..=60_000 |
| `CH_WRITER_EPOCH` | `CH:7334-7348` | on (cached once) | off on `0/false/FALSE/no/off/OFF` |
| `CH_READ_ONLY` | `CH:5138-5140` | off | writer not started |
| `CH_TRADES_DEDUP_WINDOW` | `CH:7529-7540` | 1000 blocks | 0..=10_000 (0 = leave table) |
| `CH_LIVE_LANE_DEDUP` | `CH:2332-2342` | on | — |
| `CH_OLD_LANE_DEDUP` | `CH:1837-1847` | on | — |
| `CH_TRADES_HOT_DAYS` | `CH:1271-1279` | 30 | 30..=180 |
| `CH_TRADES_RETENTION_FLOOR_DAYS` | `CH:1419-1425, 1445` | from `engine_full` | — |
| `CH_HOLDER_SCHEMA_REQUIRED`, `CH_SCHEMA_FINGERPRINT_SKIP`, `CH_MINT_DAILY_*`, `CH_WINDOW_MV`, `CH_COLD_*`, `CH_MATERIALIZE_CANDLES_TTL`, `CH_DEX_WRITE`, `CH_BOOST_WRITE`, `CH_QUERY_*`, `CH_ZERO_*`, `CH_BOOT_CHUNK_SLOTS`, `CH_INTERACTIVE_THREADS`, `CH_TRADES_MINT_ORDERED`, `CH_ROLLUP_ERROR_NO_RAW`, `CH_MINT_PRICE_SUMMARY_BACKFILL` | grep `env::var("CH_` across `crates/st-indexer/src` | schema / read-side gates, not batching | — |
| `ST_INGEST_QUEUE_CAP` | `laser.rs:2071-2081` | 4096 | 64..=65_536 |
| `ST_INGEST_WORKER_LANES` | `laser.rs:2235-2249` | 4 | 1..=8 |
| `ST_SHED_REDRIVE` | `shed_redrive.rs:308-311` | on | — |
| `ST_SHED_REDRIVE_CADENCE_SECS` | `shed_redrive.rs:312-314, 346` | 3600 | floor 60 |
| `ST_SHED_REDRIVE_RANGES_PER_TICK` | `shed_redrive.rs:315-317` | 1 | 1..=8 |
| `ST_SHED_REDRIVE_MAX_MINTS` | `shed_redrive.rs:318-325` | 64 | 1..=512 |
| `ST_SHED_REDRIVE_IN_FLIGHT_STALE_SECS` | `shed_redrive.rs:326-330` | 60 | — |
| `ST_SHED_REDRIVE_VERIFY_DEADLINE_SECS` | `shed_redrive.rs:331-334` | 21_600 | — |
| `ST_SHED_REDRIVE_HORIZON_MAX_MINTS` | `shed_redrive.rs:335-340` | 4096 | — |

No shared crate builds the client: `st-common` has no `CLICKHOUSE`/`CH_` env reads (grep over `crates/st-common/src` returned only st-indexer hits). `st-wallet-tracking` and `st-replay` build their own (out of scope).

---

## 4. `writer_epoch`, `ingest_pins`, `trade_key_breaks`, `shed_ranges` + redrive

**writer_epoch (0012)** — `ALTER TABLE pulse.trades ADD COLUMN IF NOT EXISTS writer_epoch UInt64 DEFAULT 0` (`migrations/clickhouse/0012_writer_epoch.sql:27-28`). Stamped per trade in the Trade arm: `let writer_epoch = stamp_writer_epoch(); TradeRow::from_record(&t, writer_epoch)` (`CH:18378-18396`); `stamp_writer_epoch()` = `leader::current_valid_epoch().max(0) as u64` when `CH_WRITER_EPOCH` is on, else 0 (`CH:7351-7357`); `current_valid_epoch()` is 0 when not leader / lease lost. The value is part of the content-derived batch token, so a block rebuilt under another term gets a new token (`CH:7325-7333`). Logged on each flush as `flush_epoch` (`CH:15358-15361, 16786-16792`). Out-of-loop repair tool stamps 0 (`CH:17321-17324`).

**ingest_pins (0103)** — `pulse.ingest_pins(name, value, pinned_at DEFAULT now64(3), chain)` `ENGINE=MergeTree ORDER BY (name, pinned_at)`, no TTL (`0103_ingest_pins.sql:32-48`). Read = first-pinned wins (`ORDER BY pinned_at ASC, value ASC LIMIT 1`, `CH:6124-6136`). Write = plain insert of `IngestPinRow{name,value}` on the admin client (`CH:6147-6163`), refused before the leader lock. Every write is followed by a read-back and only the read-back decides; unreadable pin or pin==0 stops provisioning (`CH:6230-6260, 6181-6191`). Pins: event-index band cutover, PumpSwap raw-index cutover, candle tx-order (`CH:6007-6120`).

**trade_key_breaks (0102)** — `ENGINE=MergeTree PARTITION BY toYYYYMM(detected_at) ORDER BY (day, mint, kind) TTL 400 DAY, ttl_only_drop_parts=1` (`0102_trade_key_breaks.sql:58-85`). Rows are produced by `apply_trade_key_door` on a committed trades batch (`CH:16580-16600`, recorded via `record_trade_key_door`), staged in `TradeBatchState.key_breaks`, written by `flush_key_breaks` at 60s / 2000 rows / shutdown on a spawned task with a 10s timeout, no retry, loss counted (`CH:15389-15398, 15440-15462, 16231-16264`).

**shed_ranges (0020)** — `ENGINE=ReplacingMergeTree(shed_at) PARTITION BY toYYYYMM(shed_at) ORDER BY (table, partition, min_slot, reason)`, `recovered UInt8 DEFAULT 0`, no TTL (`0020_shed_ranges.sql:118-130`). What gets shed and when (old-partition lane only; live trades are never shed, they are lost-to-healer):
* `lane_full`: lane holds ≥ `OLD_TOTAL_MAX_ROWS` 400_000 rows (`CH:3822-3842`);
* `partition_full`: ≥ 64 tracked partitions and new key (`CH:3843-3866`), or a partition holds ≥ 150_000 rows (`CH:3873-3897`);
* `insert_failed`: sealed chunk failed 10 consecutive times (non-252 errors or timeouts) (`CH:4580-4605`);
* `shutdown`: rows still unflushable at writer exit;
* `in_flight`: marker for every partition holding uncommitted rows, refreshed on the 20s heartbeat, tombstoned on drain (`CH:3625-3660`, `0020:80-108`).
Each shed calls `frontier.note_historical_dropped(min_slot, rows)` (historical axis, never the live watermark, `CH:3596-3620`) and accumulates a `ShedAccum` range that `write_shed_ledger` inserts in one INSERT for both lanes (`CH:3443-3510`).

**shed_redrive.rs** (2563 lines) — background lane, ON by default, one tick per `ST_SHED_REDRIVE_CADENCE_SECS` (3600). Per tick: (a) verify previously claimed ranges via three legs — `WriterEvent::TradeFlush` barrier over ≤256 sampled keys (2s send / 30s ack), no fresh `in_flight` marker for the partition (stale after 60s), and a recount of distinct `(slot,signature,event_index)` keys scoped to the mints it drove ≥ `rows` (`shed_redrive.rs:60-95, 252-265`); (b) claim ≤ `ranges_per_tick` (1) open ranges from `SELECT ... FROM pulse.shed_ranges FINAL WHERE recovered = 0 AND table = 'trades' AND rows > 0` (`shed_redrive.rs:582`), resolve the range's mints (64/page, ≤1024 mints or the range is refused whole, `:292-296`) and call `crate::backfill::request_trade_backfill(mint)` (`:515, 1377`). The re-inserted rows therefore come back through the trade backfill → writer old-partition lane → pre-existence filter → `insert_old_batch` with a fresh token. It **never writes `recovered = 1`** (`:47-64`); released ranges go on a 6h cooldown (`:278`), unverifiable ones are abandoned after 6h to `redrive_abandoned`. It also handles chain_catchup's past-horizon drops via `note_horizon_drop` (`:504-520`).

---

## 5. Risks / fragilities

RISK: The LIVE `pulse.trades` insert has no timeout of any kind: `insert_trades_with_retry` awaits `insert.write/end` bare (`CH:17243-17250`) and the crate's `send_timeout`/`end_timeout` default to `None` (`clickhouse-0.13.3/src/insert.rs:142-143`). A hung-but-connected ClickHouse wedges the single writer task indefinitely; the 100k channel then fills and every live `try_send` fails, dropping live trades into frontier regression (the code's own fee_claims comment admits "the trades path's own un-timeouted attempts and backoff sleeps stall the same loop far harder", `CH:16829-16846`). Even on a responsive server one batch can hold the loop ~21s (1s+4s+16s) plus up to 60s of saturation waits (`CH:1766-1799`) during which no other table is served.

RISK: `ClickHouseHandle::shutdown` (`CH:5036-5047`) sets `stop`, and the loop's `biased` select polls `stop.changed()` before `rx.recv()` (`CH:18151-18157`); the `None` arm flushes in-RAM batches only and never drains `rx` (`CH:19520-19600`, no `try_recv`/`close` in the file). Up to 100_000 already-accepted `WriterEvent`s are discarded with no `frontier.note_dropped`, no counter and no log on every graceful restart/cutover. Trades among them are recoverable only if the healer happens to re-cover the slot range; creates/graduations/transfers/holder rows are simply gone.

RISK: Small-table `Inserter` commit failures are silent data loss: the crate discards the buffer on a failed `commit()`/`force_commit()` (`clickhouse-0.13.3/src/inserter.rs:256-262`), and the writer records only `stats.flush_errors += 1` / `inserts{failed}` while `*_inserted` was already incremented at `write()` (e.g. Transfer arm `CH:18602-18662`, `force_others!` `CH:17716-17730`). `st_indexer_ch_rows_total{outcome="inserted"}` therefore over-reports and `{outcome="dropped"}` under-reports for creates, graduations, transfers, wallet_transfers, holder_*, wallet_links, dex_*, cohorts, watermark, slot_expected, token_card. Only trades_unpriced, exec_fee_inflated and quote_price_log take the rows back (`CH:380-390, 505-512`).

RISK: Small-table `Inserter`s hold an open streaming HTTP INSERT from the first `write` (`src/insert.rs:229-231`) until the next commit — up to `CH_SMALL_TABLE_MAX_BATCH_AGE_MS` (5s default, 30s max) plus any writer-loop stall (old-lane insert 120s timeout `CH:1609`, live retry ~21s, saturation 60s, fee_claims 15s). ClickHouse's server-side `http_receive_timeout` (30s default) can close such an idle INSERT, which lands as the silent loss above. No client-side `with_timeouts` is set anywhere in CH.

RISK: Small-table `Inserter`s carry no `insert_deduplication_token` / `log_comment` (`build` at `CH:17650-17660` stamps only INSERT_SETTINGS), so a producer re-send after an ambiguous failure is not block-idempotent and those inserts cannot be attributed in `system.query_log`. Duplicates are absorbed only by ReplacingMergeTree merges / read-side `LIMIT 1 BY`.

RISK: Many live Create/Graduate sends are `let _ = tx.try_send(...)` with no counter, no log and no frontier note (`bin/st-indexerd.rs:10653, 10768, 11619, 11663, 11936, 11974, 12039, 12069, 12134, 12164, 12246, 12275, 12356, 12384, 12455, 12485, 12552, 16916, 17404`; also `seven_day_backfill.rs:2372, 2455, 2555, 3147, 3747` for Trade/Create/Graduate). When the channel is full (exactly the moment the writer is stalled), durable creates/graduations vanish and no heal lane replays them.

RISK: gap_heal replay rows refused by a full channel are counted (`heal_enqueue_refused`) but "will not be retried by this lane" and do not regress the frontier (`gap_heal.rs:4008-4016, 4770-4783`). Combined with the live path's lost-batch → healer design, a sustained ClickHouse outage yields a double loss: the live batch is dropped to the healer, and the healer's replay is dropped by the same full channel.

RISK: `channel_capacity` is hardcoded at 100_000 (`CH:162, 5228`) with no env knob and no memory bound; at the code's own ~540 B/TradeRow estimate (`CH:1230-1236`) a full channel is ~54 MiB plus per-event overhead, on a pod already near its 20 Gi limit (memory note). The two old-partition lanes add up to 2 × 400_000 rows (~430 MiB) of buffered history (`CH:1238`).

RISK: `shed_ranges` ledger writes are wrapped in a 5s timeout and their failure is logged at DEBUG only, retried next tick (`CH:3443-3470`); at shutdown only 3 × 250 ms attempts are made (`CH:1629-1632`). If ClickHouse is unreachable when a shed happens and the pod then exits, both the rows and the only record of which slot range to re-run are lost; the `in_flight` marker (heartbeat 20s) is the sole trace.

RISK: Old-lane sealed chunks mark `ambiguous = !too_many_parts` on failure (`CH:4563-4565`) yet after 10 consecutive failures are shed as `insert_failed` and later re-driven through the backfill with a **different** token. For `pulse.trades` the pre-existence probe (`PREEXISTING_FILTER=true`) mitigates double-folding; for `pulse.transfers` there is no filter (`CH:2905-2916, 3015`), so an ambiguous-then-shed chunk can be inserted twice (raw duplicates only; no additive MV).

RISK: The live-lane committed-frontier pre-existence probe FAILS OPEN (`CH:16400-16460`): when the probe cannot answer, replay-candidate rows are inserted unfiltered and only their `mint_daily` cells are queued for repair. Because the batch token is a content hash over the exact ordered batch (`CH:7370-7395`), a restarted pod or a zombie leader (epoch 0 after lease loss, `CH:7351-7357`) that re-seals the same trades produces a different token, and the candle MVs double-fold (ReplacingMergeTree collapses raw rows, not MV folds).

RISK: Retry idempotence for `pulse.trades` depends on `non_replicated_deduplication_window` = `CH_TRADES_DEDUP_WINDOW` (default 1000 blocks, `CH:7529-7540`); with the trade writer at up to ~1 block/s plus every other writer to `pulse.trades` (old lane, repair tool, backfill `INSERT INTO pulse.trades` at `candle_backfill.rs:979`), the window is ~17 min of blocks. A retry that lands outside it (e.g. a 120s old-lane timeout followed by 6h partition backoff, `CH:1583-1588`) re-applies the block and re-folds the MVs.

RISK: `trade_key_breaks` ledger inserts have no retry (`CH:15453-15462`), a 10s timeout and are counted-lost only; the ledger is advisory but drives repair shortcuts (`0102:35-41`).

RISK: `CLICKHOUSE_PASSWORD` defaults to `trenchers_dev` and `CLICKHOUSE_USER` to `trenchers` when unset (`CH:149-151`); a deploy missing the secret does not fail loudly at config time — it fails (or, on a dev-credentialed server, succeeds) at the `SELECT 1` probe.

RISK: With `MissedTickBehavior::Delay` and the `biased` receive, the idle `force_tick` arm never runs while the channel is non-empty (`CH:17690, 17697-17706`); the old-partition lane and small-table cadence are re-driven from the event path (`CH:18120-18137`) but the `trades.flush(..., "idle")` in the idle arm is the only path that flushes a sub-threshold live batch when events stop arriving — a channel that is continuously non-empty with only non-trade events (e.g. holder_state floods) keeps a partial trades batch buffered until the next Trade event triggers the age check (bounded by the 5s event-path cadence only for small tables, not for the live trades batch).

---

# Section 2 — Trade lanes and the dedup / idempotency model


Repo: `/home/anand/TrenchersAI/st-wt-chaudit2` (solana-terminal `origin/main` @ 99a7270df). Read-only audit, 2026-09-30.

Path shorthands used below (all under the repo root):
- `CH` = `crates/st-indexer/src/persistence/clickhouse.rs` (32,958 lines)
- other Rust files are `crates/st-indexer/src/<file>`
- `M/NNNN` = `migrations/clickhouse/NNNN_*.sql`

---

## 2.0 The table as DDL'd by 0092 (ASSEMBLER NOTE: 0092 is NOT on prod; prod `pulse.trades` is still `ORDER BY (slot, signature, event_index)` with `CH_TRADES_MINT_ORDERED=0` — see Reconciliation R1 above. Every other row in this table holds for prod.)

| Property | Value | Cite |
|---|---|---|
| Engine | `ReplacingMergeTree(block_time)` | M/0092:243, M/0001:104 |
| ORDER BY (= dedup key) | `(mint, slot, signature, event_index)` (pre-0092: `(slot, signature, event_index)`) | M/0092:245; M/0001:106 |
| Version column | `block_time` (the on-chain event time; identical on every copy of a trade, so "latest write wins" is effectively arbitrary among duplicates) | M/0001:101-103, M/0092:243 |
| PARTITION BY | `toYYYYMMDD(block_time)` | M/0092:244 |
| TTL | prod: `block_time + 60 DAY TO VOLUME 'cold'` (MOVE, not DELETE; 0040 widened 0006's 30d); ft-1: `+ 30 DAY DELETE` | M/0040:42-44, M/0006:28-30, M/0092:141-147 |
| Cold volume | `prefer_not_to_merge = true` — parts moved there NEVER merge, so raw duplicates there never collapse | `k8s/frankfurt/data/clickhouse.yaml:316` |
| Block dedup | `non_replicated_deduplication_window = 1000`, set in DDL and re-asserted at boot by `ALTER ... MODIFY SETTING` (warn-and-continue) | M/0092:250, CH:7529-7545, CH:11994-12006 |
| `writer_epoch UInt64 DEFAULT 0` | leadership term stamped by the writer (`CH_WRITER_EPOCH` default ON) | M/0012:29-30, CH:7334-7357 |
| `tx_index UInt32 DEFAULT 4294967295` | 0124; `ohlc_main` 0126 etc. | M/0124 |
| Additive MVs fed by every INSERT | `candles_1s_mv` (M/0009:57-85), `trade_rollup_5m_mv` (M/0013:57-69), `trader_pnl_daily_mv` (M/0019:90-105, cutover predicate), `mint_daily_mv` (M/0022:208-244, `WHERE block_time >= <cutover>`), `trades_recent_mv` (M/0093:222-236, `WHERE block_time >= now() - 3 DAY`, retention predicate not cutover) | as cited |

Consequence that shapes everything below: ReplacingMergeTree only collapses raw duplicates at merge time, but the four additive MVs fold every INSERTed row at insert time and are never unfolded. So the writer's real dedup contract is "no duplicate row may reach the INSERT", enforced in RAM and by pre-insert probes, not by the engine.

Copy tables:
- `pulse.trades_recent` (M/0093:1-60): same columns, OLD key `(slot, signature, event_index)`, `ReplacingMergeTree(block_time)`, 3-day DELETE TTL, `non_replicated_deduplication_window=1000`. Fed ONLY by `trades_recent_mv` plus a one-shot seed `INSERT ... SELECT` (`CH:12222`); no lane writes it directly. Gated `CH_TRADES_RECENT` / `_SEED` / `_READ`, all default OFF (`trades_recent.rs:64-90`).
- `pulse.trades_unpriced` (M/0046): `ReplacingMergeTree` with NO version column, `ORDER BY (reason, mint, slot, signature, event_index)`, 30-day DELETE; the quarantine for dust / exotic_quote / unrouted / implausible_quote rows. Feeds NO MV by design (`unpriced.rs:41-50`). Written by the live venue loops and by the writer's store-rule refusal arm (`store_rule.rs:31-47`), plus the re-price tool (`CH:17324-17344`).

---

## 2.1 Every lane that writes `pulse.trades`

The lane is a RAM-only tag `TradeRecord.lane: WriteLane` (`writer.rs:449-484`), NOT a column. It is rendered into the INSERT's `log_comment` as `st-indexer writer=<live|old_partition> table=trades lane=<label> rows=N` (or `lane=mixed lanes=live:4800,catch_up:12`) by `lane_comment` (`CH:7491-7500`), `old_lane_log_comment` (`CH:7502`), `live_lane_log_comment` (`CH:7514`). `WriteLane::ALL` has 10 members with labels `live, pool_poll, restart_replay, catch_up, gap_heal, history_walk, history_heal, seven_day_backfill, redrive, untagged` (`writer.rs:487-522`). `writer=old_partition` is not a lane but the second physical insert path (see 2.1.b).

Two physical insert paths, chosen per row at `CH:18398` by `is_old_partition_ms(row.block_time, now)` (`CH:1653`; `OLD_PARTITION_MIN_AGE_DAYS = 2`, `CH:1211`):
- (a) **live batch lane** `TradeBatchState` → `insert_trades_with_retry` (`CH:17224`), `log_comment writer=live`;
- (b) **old-partition lane** `OldPartitionLane::admit` (`CH:3804`) → `insert_old_batch` (`CH:3044`), `log_comment writer=old_partition`; one INSERT per day partition, sealed chunks ≤ `OLD_FLUSH_MAX_INSERT_ROWS = 50_000` (`CH:1597`).
A row whose `block_time` partition is ≥2 UTC days old goes to (b) WHATEVER its lane tag, including `Live` (`CH:18400-18409`, fix-01 PR 2c-1 tracks that with `note_live_row_in_old_lane`).

| Lane label | Origin (stamp site) | Data source | Slot range / commitment | Insert path | Idempotency against the others |
|---|---|---|---|---|---|
| `live` | `bin/st-indexerd.rs:126 send_trade_and_stamp`, ~20 venue arms (e.g. `bin/st-indexerd.rs:1054, 3172, 14806…20323`) | LaserStream stream-A gRPC (`laser.rs:1979 build_live_request`), or the prod tee for tee consumers | live edge, **`Processed` commitment** by default (`laser.rs:1010 DEFAULT_PUMP_COMMITMENT`, `bin/st-indexerd.rs:5789 ST_PUMP_COMMITMENT`); `failed: Some(false)` filter (`laser.rs:1917`) | (a) | in-RAM key door (2.2.c); boot-band probe while a band is armed; committed-frontier probe for rows ≤ `flushed_max_slot`; server block-dedup token for exact retries |
| `pool_poll` | `bin/st-indexerd.rs:30161` (Raydium CPMM poller) | RPC `getTransaction` polling of CPMM pools | recent; `event_index = 14_000 + i` to match the other CPMM producers (`bin/st-indexerd.rs:30142-30144`) | (a) | same as live; dust judged upstream (`store_rule.rs:181`) |
| `restart_replay` | **never stamped by a producer** (no `lane: WriteLane::RestartReplay` site exists); inferred at the writer for rows whose slot is inside the boot band (`CH:7514-7524`, `writer.rs:487-491`) | the stream-A `from_slot` replay of the boot band (`resume.rs`, `laser.rs:2024 with_from_slot`) | `[max(watermark,last_seen) .. live edge]`, ≤ `ST_RESUME_WINDOW_GUARD_SLOTS=200_000` (`resume.rs:88`), Processed only (`bin/st-indexerd.rs:22087-22096`) | (a) | boot-band probe, FAIL-CLOSED (`CH:2134-2200`) |
| `catch_up` | `chain_catchup.rs:1096, 2476, 2570, 2727, 2858` | RPC `getSignaturesForAddress` + `getTransaction` per stale mint, every 30 s | per-mint from the card's `last_signature` anchor to tip; rows older than `CATCHUP_MAX_ROW_AGE_DAYS = 30` are dropped and the mint handed to the trade backfill (`chain_catchup.rs:805, 870-900`) | (a) if <2 days old else (b) | committed-frontier probe (fail-open) on (a); `split_preexisting` (fail-open) on (b); the walk STOPS at the first unappliable tx so the anchor is contiguous (`chain_catchup.rs:1905-1925`) |
| `gap_heal` | `gap_heal.rs:1725, 1849, 2443, 3550, 4158, 4833, 5207` | two sub-lanes: (i) secondary LaserStream `from_slot` replay at Processed (`gap_heal.rs:4650`, `build_replay_request`), (ii) `getBlocks`/`getBlock` walk | small gap ≤ `small_max_slots=1_500` → gRPC replay; larger → block walk; `min_gap_slots=30` (`gap_heal.rs:305-309`); gap_queue chunks of 1,500 slots, replay lane while ≤150k slots old (`gap_queue.rs:96-100`) | (a) or (b) by row age | `ReplayLane::Live` (small-gap sweep, `gap_heal.rs:4627, 5866`) sends rows **unfiltered** on the assumption the range is a true hole; `ReplayLane::ProbeFiltered` (targeted re-ingest: restart_gap, J7 recount_delta, gap_queue) buffers, reads `committed_trade_keys` + `quarantined_trade_keys` for the band and inserts only novel keys, FAIL-CLOSED (`gap_heal.rs:3796-3812, 4059-4135`, `CH:2606, 2635`); walk lane probe-filtered under `GAP_HEAL_WALK_PROBE` (`gap_queue.rs:41-44`) |
| `history_walk` | `trade_backfill.rs:5271, 5344, 6070, 8636…16256`, `history_venues.rs:608` | per-mint RPC signature walk (trade backfill) | whole mint history, months back | mostly (b) | `split_preexisting` at seal (fail-open) + old-lane retention floor; walk re-drives refused rows via `TradeFlush` barrier + key read-back (per `CH:2312-2318`) |
| `history_heal` | `trade_backfill.rs:11410`, `unpriced_reprice.rs:710, 940` | one-shot per-`HEAL_ID` re-walk (`history_heal.rs:1-70`) + the unpriced re-price tool (`CH:17312 insert_trade_records`, writer_epoch 0) | old history | (b) (tool: direct `insert_trades_with_retry`, no lane probes) | `mv_contributed` gate in history_heal; old-lane probe; the tool relies only on the content dedup token |
| `seven_day_backfill` | `seven_day_backfill.rs:2557, 3149` | RPC program-history walk of launchpad programs (`BACKFILL_7D=1`) | 7 days back (to genesis for small venues) | (a)/(b) by age | comment claims "ClickHouse ReplacingMergeTree dedups by key" (`seven_day_backfill.rs:76-80`) — i.e. it relies entirely on the writer's probes; cursors advance at SEND time |
| `redrive` | `chain_catchup.rs:1500` (called from `redrive.rs`) | re-fetch of `pulse.txs_undecodable` windows after a parser fix | the quarantined windows | (a)/(b) | marks the window redriven BEFORE writing (at-most-once, `redrive.rs:24-38`); committed probe / old-lane probe |
| `untagged` | read-backs / tests / `unpriced.rs:1584…`, `trade_leg_bound.rs:325`, `writer.rs:3092` | — | — | — | visible in query_log as `lane=untagged` |

Not a lane, but a third row-visible insert into a trades-shaped table: the `trades_recent` seed (`CH:12222`, `insert_allow_materialized_columns=1`).

### 2.1.a Live batch lane order of operations (`TradeBatchState::flush_rows`, `CH:16317-16800`)
1. **Boot-band filter** (only while `resume::boot_band_armed()`): `split_preexisting_boot_band` (`CH:2134`) probes `SELECT slot, signature, event_index FROM trades WHERE toYYYYMMDD(block_time)=P AND slot IN (…)` per day partition (`preexisting_keys_sql`, `CH:1881`), 3 attempts × 5 s (`CH:2118-2126`), **FAIL-CLOSED**: on failure the *entire batch* (in-band and out-of-band rows alike) is dropped, `trades_dropped += rows.len()`, frontier regressed so the healer replays (`CH:16376-16396`).
2. **Committed-frontier filter** (`CH_LIVE_LANE_DEDUP`, default ON, `CH:2332-2343`): `split_preexisting_committed` (`CH:2448`) probes rows with `slot <= flushed_max_slot && !in_boot_band` (`committed_probe_scope`, `CH:2401-2407`), adds `mint IN (?)` when ≤64 distinct mints (`CH:2350`), 5 s per attempt / 12 s wall (`CH:2354-2360`), **FAIL-OPEN**: on failure the batch is inserted unfiltered, `trades_dedup_probe_failures++`, and every `(mint, day)` cell of the scoped rows is noted in the `rollup_repair` ledger (`CH:16436-16470`). Inert until this writer's first flush (`flushed_max_slot == 0`, `CH:16404-16410`, reason `before_first_flush`) and when the switch is off (`filter_off`).
3. **In-RAM key door** `count_duplicate_keys` + `apply_trade_key_door` (`CH:15757, 16059`), see 2.2.c.
4. INSERT with `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views=1`, deterministic `query_id`, `log_comment` (`trade_insert_options`, `CH:7424-7437`); bounded retries reuse the same token (`CH:17224-17300`).
5. On ack: `slot_ledger::note_committed_batch` (leg 3 of the dual-entry ledger, `CH:16685`), `recent_keys.commit` (`CH:16741`), `ch_bounds::note_mints_written` for history-writer rows (`CH:16705`), `note_flush_done` raises `flushed_max_slot` (`CH:16830-16833`).

### 2.1.b Old-partition lane (`CH:3804-4300`)
- Retention floor FIRST (`CH:3818-3825`): if `pulse.trades` has a DELETE TTL, rows older than `ttl_days - RETENTION_FLOOR_MARGIN_DAYS(1)` are refused at admit and counted `past_retention` (`CH:1328, 1436`). Source: `system.tables.engine_full` probed once at boot (`CH:1488-1560`), or forced by `CH_TRADES_RETENTION_FLOOR_DAYS` (0/unset = derive; `CH:1419`). On prod the TTL is MOVE-only, so the floor is `None` and nothing is refused (`CH:1310-1314`, `CH:1488-1520`).
- RAM caps: `OLD_TOTAL_MAX_ROWS = 400_000`, `OLD_FLUSH_MAX_ROWS = 150_000` per partition, `OLD_MAX_TRACKED_PARTITIONS = 64` (`CH:1220-1242`); overflow SHEDS the row (`shed`, `CH:3600-3625`) into `pulse.shed_ranges` (M/0020) — a range+count ledger, no keys.
- Flush trigger: ≥ `OLD_FLUSH_MIN_ROWS = 25_000` rows, or age ≥ 300 s inside the hot horizon / 7,200 s past it (`CH:1249, 1569, 1677-1690`); horizon from `CH_TRADES_HOT_DAYS` clamp 30..180 default 30 (`CH:1271-1280`) and the boundary day counts as cold (`CH:1712-1721`).
- **Seal-time pre-existence filter** (`CH:4253-4300`): `split_preexisting` (`CH:1927`) under `CH_OLD_LANE_DEDUP` default ON (`CH:1837-1848`), chunked `PREEXISTING_PROBE_SLOTS_PER_QUERY = 5_000`, 15 s wall (`CH:1853, 1863`), FAIL-OPEN; a fail-open chunk is inserted unfiltered, its cells go to the durable repair ledger BEFORE the insert, and if that ledger write cannot be made durable the chunk is held (`CH:4277-4300`).
- After commit, pre-cutover chunks are folded into `pulse.mint_daily` through the Null staging table (`fold_committed_chunk`, `CH:3136`; `mint_daily_fold.rs:1-70`) with token `fold:<chunk token>`; only a *filtered* chunk may fold.

---

## 2.2 Primary key and dedup model, end to end

### 2.2.a What is "one trade"
- Identity: `(signature, event_index)`; `slot` and `mint` are functionally determined by it (M/0001:96-100; M/0092:52-63). `event_index` is a per-venue band: LaunchLab legacy band 0, DAMM v1 band 14,000 (`venue.rs:335-336 LEGACY_EVENT_INDEX_BANDS`), CPMM `14_000 + i` (`bin/st-indexerd.rs:30142`), Send `SEND_EVENT_INDEX_BASE + i` (`seven_day_backfill.rs:3153`), PumpSwap rows offset by the tx's pump.fun event count and numbered by RAW position from `PUMPSWAP_RAW_INDEX_CUTOVER` (`gap_heal.rs:44-52`, `venue.rs:522-537`).
- The band cutover is a durable first-write-wins pin in `pulse.ingest_pins` (M/0103:1-33, `venue.rs:339-375`); before the pin exists every row keeps the legacy bands (`venue.rs:369-375`); a pinned `0` refuses trade writes (`venue.rs:655-663`).
- Version column `block_time`: never differs between copies of one trade, so among *content-differing* duplicates (re-decodes with another `venue`, fee legs, quote columns, `token_decimals_source`) the survivor is non-deterministic; M/0092:156-165 measured 1,992 such rows in one live day.

### 2.2.b Server-side block dedup
- Token = `tb2:<sha256 over every persisted field of every ordered row, incl. writer_epoch>:<n>` (`canonical_batch_token`, `CH:7370-7386`; `update_batch_identity` hashes `writer_epoch` at `CH:14941`). Query id `st-indexer:trades:<token>` (`CH:7407`). Protects ONLY byte-identical retries of one batch; any re-seal with different boundaries or another leader term is a new block (`CH:7330-7333`, `resume.rs:32-36`).
- `deduplicate_blocks_in_dependent_materialized_views=1` so a deduplicated source block skips the MV folds; the MV targets get their own 1000-block windows via `dedup_window_tables` (`CH:7548-7575`, `CH:11987-12006`).

### 2.2.c The in-RAM door (`CH:15479-16220`)
- `RecentTradeKeys`: 128-bit SipHash digests of `(signature, event_index)` (`trade_key_hash`, `CH:15592-15610`), committed only after a successful insert, window `DUPLICATE_KEY_WINDOW = 15 min`, cap `DUPLICATE_KEY_WINDOW_MAX = 400_000` keys (`CH:15479-15490`), each carrying a `CommittedTrade {slot, mint, is_buy, token_amount_raw, block_time, venue}` (`CH:15525-15545`).
- `count_duplicate_keys` (`CH:15757`) counts `within` (same batch) and `across` (window). `apply_trade_key_door` (`CH:16059-16160`) then, for each repeated key, calls `trade_key_relation` (`CH:15864-15884`): different slot → `ForkReinclusion`; different mint/side/raw amount or other side of a formerly-shared band → `Collision`; else `SameTrade`. All three DROP the later row; first-seen wins, including against a committed copy from another lane. Collisions and forks are ledgered to `pulse.trade_key_breaks` (M/0102; `TradeKeyBreakRow`, `CH:15894-15940`), batched ≤60 s / 2,000 rows, 10 s insert timeout, 50,000 staged cap, lost rows counted (`CH:15392-15402, 15431-15455`). ~13k collisions/day pre-cutover (M/0102:15-24).
- Rows dropped here never enter `expected_rows` accounting twice: live copies are netted out of `slot_expected` (`note_writer_copies`, `slot_ledger.rs:1692`, `CH:16593`).

### 2.2.d Probes
Three table-backed probes, all reading `(slot, signature, event_index)` only:

| Probe | Scope | SQL | Polarity | Cite |
|---|---|---|---|---|
| old-lane `split_preexisting` | old-partition chunks, per day partition | `preexisting_keys_sql` | fail-open | `CH:1927-2000` |
| boot band `split_preexisting_boot_band` | rows with `in_boot_band(slot)` | same | fail-closed | `CH:2134-2200` |
| committed-frontier `split_preexisting_committed` | `slot <= flushed_max_slot` and not in band | `committed_keys_sql` (+ `mint IN`) | fail-open | `CH:2448-2525` |
| band probe `committed_trade_keys` / `quarantined_trade_keys` | targeted re-ingest and J7, ≤5,000 slots per probe, 4×5,000 for the quarantine read | `slot BETWEEN` (no partition predicate on `trades`; time window on `trades_unpriced`) | fail-closed | `CH:2535-2760` |

All diff cores seed `seen` from the probe result and also collapse a key that appears twice inside the chunk (`drop_preexisting`, `CH:2073-2095`; `drop_preexisting_in_band`, `CH:2243-2265`). Note `committed_band_keys_sql` (`CH:2579`) carries no partition predicate: on the mint-first table it is an `idx_slot` minmax scan (M/0092:93-106), not the index range the comment claims.

### 2.2.e `mint_daily_confirmed` (M/0090) and `ingest_breaks`
- `pulse.mint_daily_confirmed` persists the fold-confirm cache: per day `(physical_rows, deduped_rows)` keyed on the physical count with 10 bp tolerance so background merges collapsing duplicates do not force a rescan (M/0090:1-45; `mint_daily.rs:1300-1370`). It is a gate for reading the rollup, not a dedup mechanism.
- `pulse.ingest_breaks` (M/0043) is the durable break ledger: `slot_missing_rows` (J1), `slot_expected_short`, `deploy_discard` (J2), `recount_delta`/`phantom_finalized` (J7, `recount.rs:174-176`), `restart_gap` (`restart_gap.rs:60`), `gap_queue` (`gap_queue.rs:70`), `coverage_spotcheck`. `ReplacingMergeTree(updated_at)` keyed `(kind, slot_from, slot_to)`.

### 2.2.f Where duplicates CAN still leak (concrete)
1. **Before the first flush after any restart**: the committed-frontier filter is inert (`flushed_max_slot == 0`) and the boot band is armed only on a `FromSlot` plan (`bin/st-indexerd.rs:26622-26645`). A tee consumer, `ST_RESUME_FROM_SLOT=0`, or any `LiveEdge(...)` fallback (`LiveEdgeReason`, `resume.rs:180-230`) means the first live batch that carries catch-up/gap-heal/history rows reaches the INSERT unjudged (`CH:16404-16410`). ft-1 measurement: 829/1,230 young mints inflated >1%, 679 >50% (`CH:2286-2296`).
2. **Fail-open probes**: old-lane 15 s wall, committed 12 s wall; on a ClickHouse stall both insert unfiltered and only note repair cells (`CH:1998, 2519, 4277`).
3. **Fork copies at another slot**: the probes key on the arriving row's slot, so a copy already stored at a different slot is invisible to them ("Known limit", `CH:2064-2071`); the door catches it only within 15 min / 400k keys. Two rows with different slots are two distinct RMT keys — they never collapse and both fold.
4. **Different-mint re-decode** (pump.fun vs raydium_launchpad label of one event): under the 0092 key `mint` is part of the key, so two rows persist forever if the second slipped past the door/probe (M/0092:150-156: 171 keys on one live day; the door now ledgers them as `key_collision` and drops the second).
5. **Cold volume**: any raw duplicate that reaches a partition older than 60 days (cold, `prefer_not_to_merge`) never merges; `count()` readers over cold parts overcount permanently (`k8s/frankfurt/data/clickhouse.yaml:316`; M/0092:174-186).
6. **Equal-`block_time` differing content**: RMT keeps an arbitrary survivor; readers with `LIMIT 1 BY signature, event_index` without an explicit `ORDER BY` get a lane-dependent row (`CH:15825-15835` documents lanes stamping different `venue`; M/0092:63-66).
7. **`trades_recent`**: the MV plus the seed can hold two copies of a row inserted around seed time; the old key collapses them at merge; readers dedup at read time (M/0093:82-95).
8. **Out-of-writer inserts**: `insert_trade_records` (`CH:17312`) bypasses every probe and the door; its only protection is the content token.

Reader-side dedup today: 21 `FINAL` and 45 `LIMIT 1 BY signature, event_index` sites vs 140 plain `FROM pulse.trades` reads in st-indexer; st-api has 0 `FINAL`, 3 `LIMIT 1 BY`, 11 plain reads (`consistency_parity.rs:445`, `internal_ai.rs:1435-2027`, `kol_leaderboard.rs:237-315`) — counted with grep on 2026-09-30. J1's `landed_sql` uses `count(DISTINCT (signature, event_index))` deliberately (`slot_ledger.rs:2543-2565`).

### 2.2.g Where PHANTOMS persist
- Ingest is at `Processed` (`laser.rs:1010`); every trade in a slot that is later forked or skipped is inserted and folded. No code path deletes from `pulse.trades` (grep for `ALTER TABLE pulse.trades DELETE` / `DELETE FROM pulse.trades` in `crates/st-indexer/src`: none). "A ReplacingMergeTree cannot dedup a unique WRONG row" (`recount.rs:35-42`).
- Detection only: J7 `fold_phantoms` (`recount.rs:403-445`) judges the first `PHANTOM_SLOTS = 300` slots of ONE sampled hour per day (`recount.rs:166-176`, `HOURS_PER_DAY_DEFAULT = 1`) → ~0.14 % of a day's ~216k slots; the T7 phantom audit (`consistency_jobs.rs:1100-1230, 1435-1516`) counts stored rows in slots `getBlocks` says were skipped, bounded to recent partitions. Both write `ingest_breaks` rows; `candle_repair` consumes `phantom_finalized` + `fork_reinclusion` to re-queue `(mint, day)` candle rebuilds from the same raw table (`candle_repair.rs:2091-2160`) — the raw phantom row and its `mint_daily`/`trader_pnl_daily` folds stay.
- J1 explicitly treats `landed > expected` as "never a break" (`slot_ledger.rs:155-157`), so phantoms are invisible to it by design.
- `slot_ledger` records NO slot status (no `SlotStatus`/`skipped`/`dead` column; M/0043:1-24 columns are counts only). The "reserved slot-status purge" is unbuilt and waits on the J7 phantom rate (`recount.rs:44-46`).

---

## 2.3 Fork / commitment handling
- Stream A: `ST_PUMP_COMMITMENT` default `processed` (`laser.rs:1006-1010`, `bin/st-indexerd.rs:5789-5794`); `from_slot` replay and the handover/frontier anchors are REFUSED unless commitment is processed (`bin/st-indexerd.rs:22087-22100, 22348-22364`; `bin/st-indexerd.rs:6803-6806`). Gap-heal replay also at Processed (`gap_heal.rs:4650`). Only J7's replay of an hour ≥1 h old is finalized data (`recount.rs:24-27, 145-152`).
- Processed-level trades are written to ClickHouse immediately (2.1.a) and folded by all MVs. Reconciliation on fork/skip: none at write time. The door drops a same-signature re-inclusion at a different slot (`CH:16101-16125`) keeping the FIRST copy, which "may be the abandoned fork's" (M/0102:26-35); the ledger row is the only handle for a later repair that asks the chain.
- `tx_status.rs` (failed-tx rule) is about *failed* transactions, not forks: the live stream never delivers them (`failed: Some(false)`), the RPC lanes skip `err != null` at listing and fetch (`tx_status.rs:44-60, 71-90`).
- `slot_gate.rs` is the handover writer gate (`SetCeiling`/`SetFloor`, armed by the cutover path at `bin/st-indexerd.rs:8891, 23865`) — it splits slot ownership between two leaders at slot N; it is not commitment/fork logic. Its module doc still says "built INERT" (`slot_gate.rs:8-9`), which is stale.
- `partition.rs` is inert shard-routing scaffolding, unrelated to CH partitions (`partition.rs:1-12`).

---

## 2.4 Restart / resume behaviour
- **Anchor decision at takeover** (`bin/st-indexerd.rs:22080-22380`): (1) fresh Redis handover record `indexer:handover` (≤120 s old, `handover.rs:37-45, 78-90`) → resume at `slot + 1` with `arm_exact`; (2) else `ST_RESUME_FROM_FRONTIER` (default OFF) → `pulse.watermark id=2` live frontier minus a margin, validated against a real `getSlot processed` head (`live_frontier.rs:1-60`, `resume.rs:815-835`); (3) else `plan_next` (`resume.rs:374-420`): `from = max(boot_watermark, last_seen)`, live edge when `from == 0`, head unknown, head < from, or `head - from > 200_000` (`plan_resume`, `resume.rs:259-290`); the row-1 watermark's `updated_at` is never trusted as a stamp (`resume.rs:444-462`), so a cold boot without handover/frontier takes the live edge. A `from_slot` whose run ends before any update twice in a row is latched refused (`resume.rs:484-520`).
- **`ST_RESUME_FROM_SLOT`**: kill switch, default ON (`resume.rs:70-80, 148-170`); disarms replay, band and force-heal as one unit.
- **Boot band** (`resume.rs:860-1001`): open from `from_slot` until the first frame with lag ≤ `LIVE_EDGE_LAG_MS = 3_000` or `BOOT_BAND_MAX_OPEN_MS = 15 min`; while open `contains()` is TRUE FOR EVERY SLOT (`resume.rs:975-981`), so every live batch is probed fail-closed until the band closes. Re-armed on every mid-life resubscribe (`resume.rs:374-380`, `resume.rs:905-911`).
- **`restart_replay` vs `catch_up`**: `restart_replay` = rows of the stream-A `from_slot` replay inside the band (inferred, 2.1). `catch_up` = the 30 s per-mint RPC sweep (`chain_catchup.rs:1-30`), also used at boot to close a long outage the stream cannot replay. The boot "restart replay" of ClickHouse trades into the registry (`stream_trades_after`, `CH:12795`) is a READ, not a write.
- **Restart gap record** (`restart_gap.rs:1-60`): every leader boot writes one `restart_gap` row `[prev+1, first-1]` where `prev` = handover slot, else frontier, else `trades_head_slot` = `max(slot)` over the last 2 days on the mint-first table (`CH:12128-12148`, `restart_gap.rs:262-285`), else replay-through; non-empty gaps ≤ `HEAL_MAX_SLOTS = 96_000` are queued in 1,500-slot chunks on the probe-filtered targeted lane (`restart_gap.rs:70-80`); resolved only after `range_holds_at_least(preexisting + inserted)` (`restart_gap.rs:474-486`). First-frame deadline 600 s (`restart_gap.rs:85`).
- **Overlap-window duplicate risk**: the band re-requests the boundary slot on purpose (`resume.rs:240-258`) and relies on the fail-closed probe; the handover exact band assumes the registry has applied nothing at/after the anchor (`bin/st-indexerd.rs:26628-26640`). Two leaders writing the same slots during a handover is bounded by the slot gate ceiling/floor, otherwise only by the RMT key + probes.

---

## 2.5 Findings

RISK: The committed-frontier filter (the only live-lane defence against catch-up / gap-heal / history replays) is inert until a writer's first flush (`CH:16404-16410`, `committed_probe_scope` `CH:2401`) and fails OPEN on a 12 s probe wall (`CH:2448-2470`, `CH:16436-16470`); on a tee consumer or any LiveEdge boot no band is armed, so the first batch after every restart double-folds already-stored rows into candles_1s / mint_daily / trader_pnl_daily permanently (ft-1 measured 829 of 1,230 young mints inflated, 679 by >50%, `CH:2286-2296`).

RISK: `pulse.trades` still stores Processed-commitment rows with no slot-status column, no fork/skip reconciliation and no delete path anywhere in `crates/st-indexer/src`; phantoms are only sampled (J7 `PHANTOM_SLOTS = 300` of one hour/day, `recount.rs:166-176`, `fold_phantoms` `recount.rs:403` = ~0.14 % of daily slots; T7 only for chain-skipped slots, `consistency_jobs.rs:1100-1230`), and J1 treats `landed > expected` as never a break (`slot_ledger.rs:155-157`), so the ~370/day phantom trades stay in raw, in every MV fold and in every plain reader.

RISK: Fork re-inclusion is resolved by "first copy seen wins" at Processed commitment (`apply_trade_key_door` `CH:16101-16125`, M/0102:26-35), the door only remembers keys for 15 min / 400k entries (`CH:15479-15490`), and the three table probes match on the arriving row's slot so a copy stored at another slot is invisible to them (`CH:2064-2071`); a second copy therefore persists as a distinct `(mint, slot, signature, event_index)` key that never collapses and folds twice, with only a `trade_key_breaks` row (`kept=1/0`, no canonical verdict) for a repair that does not exist yet.

RISK: The version column is `block_time`, identical on every copy of a trade (M/0001:101-103, M/0092:243), so among content-differing duplicates (lane-dependent `venue` label `CH:15825-15835`, different fee/quote/decimals columns) the surviving row is arbitrary; M/0092:156-165 counted 1,992 such rows on one live day, and 45 readers dedup with `LIMIT 1 BY signature, event_index` without a deterministic `ORDER BY`.

RISK: Rows older than 60 days sit on the `prefer_not_to_merge` cold volume (`k8s/frankfurt/data/clickhouse.yaml:316`, M/0040:42-44), where ReplacingMergeTree never collapses duplicates and no DELETE TTL applies on prod (retention floor resolves to `None`, `CH:1310-1314`); any fail-open or pre-filter duplicate that lands there is permanent, so raw `count()` over cold partitions overcounts forever and the old-lane probe on those partitions reads unmerged parts one granule at a time.

RISK: The boot-band filter fails CLOSED on the WHOLE batch: `split_preexisting_boot_band_with` returns `Err(rows)` with every row (`CH:2185-2200`) and `flush_rows` drops them all including live rows outside the band (`CH:16376-16396`), and while the band is open `BootBand::contains` is true for every slot (`resume.rs:975-981`) for up to 15 min (`BOOT_BAND_MAX_OPEN_MS`, `resume.rs:107`); a ClickHouse stall of 3×5 s during that window loses entire live batches to the gap healer's replay rather than only the suspect band rows.

RISK: gap_heal's small-gap sweep sends its gRPC replay through `ReplayLane::Live` unfiltered (`gap_heal.rs:3796-3803, 4627, 5866`) on the premise that "a gap is a hole", but the gap is computed from `pulse.watermark` row 1, which the module's own docs say has been frozen since 2026-08-28 (`live_frontier.rs:22-27`, `gap_queue.rs:7-10`); when the watermark lags what the live writer actually committed, the replay re-inserts committed rows through the live lane and the only remaining defence is the fail-open, first-flush-inert committed probe.

RISK: `insert_trade_records` (`CH:17312-17322`, the `unpriced_reprice` repair tool) and the trades_recent seed write `pulse.trades`/`trades_recent` outside the writer loop with none of the door or probes; their only protection is the content-derived block token, which any re-run with different batch boundaries defeats (`resume.rs:32-36`), so an operator re-run double-folds the additive MVs.

RISK: Pre-cutover event-index bands make two DIFFERENT trades share one key (LaunchLab band 0 vs pump.fun, DAMM v1 band 14,000 vs Raydium CPMM, `venue.rs:335-336`; ~13k legs/day per M/0102:15-24); the door drops the second trade outright (`CH:16108-16112`, `kept=0`), so every multi-hop route loses a leg from `pulse.trades` until the `ingest_pins` cutover is installed (`venue.rs:369-375` — unset pin = legacy bands forever), and the same shared-band ambiguity means PumpSwap heal rows numbered by raw position vs live's kept position produce distinct keys for one fill below the PumpSwap cutover (`gap_heal.rs:44-52`).

RISK: The old-partition lane sheds rows silently under RAM pressure (`OLD_TOTAL_MAX_ROWS = 400_000`, per-partition 150,000, 64 partitions, `CH:1220-1242`, `shed` `CH:3600-3625`) into `pulse.shed_ranges`, a range+count ledger with no keys, and `shed_redrive` can never mark a range recovered (`shed_redrive.rs:45-60`); a jammed partition (Code 252 backoff up to 6 h, `CH:1583-1588`) turns a history walk into accounted-but-unrepaired loss.

RISK: `CH_TRADES_HOT_DAYS` (default 30, `CH:1271-1280`) must trail the server MOVE TTL (60 d on prod, M/0040) or the writer routes truly-cold partitions through the hot flush rules and mints permanent tiny parts on the never-merging cold volume (`CH:1256-1270`, the 2026-07 parts bomb); nothing in code cross-checks the env against `engine_full` even though the retention-floor probe already reads it (`CH:1488-1520`).

RISK: `writer_epoch` is part of the content dedup token (`CH:14941`) and stamped 0 whenever the process is not the valid leader (`CH:7351-7357`); a zombie leader's rows are distinguishable only by that column, no reader filters on it (grep: no `WHERE writer_epoch` in st-indexer or st-api), and the door/probes ignore it, so rows written by a stepping-down leader are neither rejected nor fenced at read time — fencing is purely forensic.

RISK: `committed_band_keys_sql` reads `WHERE slot BETWEEN from AND to` with no partition predicate (`CH:2579-2584`) while the doc claims an index range on the slot-first key; on the mint-first prod table (M/0092) this is an `idx_slot` minmax scan across every part, which is exactly the shape 0093 measured at Code 241 / 2 GiB for 100k slots (M/0093:36-42); the targeted re-ingest and J7 band probes therefore risk `Unanswered` (fail-closed → no heal) on prod as partitions grow.

RISK: The trade-key-breaks ledger, the only durable record of dropped collisions and fork pairs, is best-effort: 10 s insert timeout, no retry, 50,000-row staged cap, rows lost are only counted (`CH:15392-15402, 15431-15455`), so under the same ClickHouse pressure that produces fail-open duplicates the evidence needed to repair them is the first thing discarded.

RISK: `WriteLane::RestartReplay` has no producer stamp site (only inferred in `live_lane_log_comment`, `CH:7514-7524`), yet `store_rule::judged_upstream` treats it as "dust judged upstream" (`store_rule.rs:181`); replayed band rows arrive tagged `Live` (correct today) but any future producer that stamps `RestartReplay` would bypass the writer's dust rule while the doc says the opposite — a latent contract mismatch, not a live bug.

---

# Section 3 — Migrations, MVs, boot application


Worktree: `/home/anand/TrenchersAI/st-wt-chaudit2` @ origin/main 99a7270df. Read-only audit; no DB was queried, so "applied on prod" claims below come from manifests and docs, not from `system.tables`.

Path abbreviations used in citations:
- `M/` = `/home/anand/TrenchersAI/st-wt-chaudit2/migrations/clickhouse/`
- `CH.rs` = `/home/anand/TrenchersAI/st-wt-chaudit2/crates/st-indexer/src/persistence/clickhouse.rs` (32,958 lines)
- `FP.rs` = `/home/anand/TrenchersAI/st-wt-chaudit2/crates/st-indexer/src/persistence/schema_fingerprint.rs`
- `PROD` = `/home/anand/TrenchersAI/st-wt-chaudit2/k8s/frankfurt/apps/st-indexerd.yaml`, `STG` = `/home/anand/TrenchersAI/st-wt-chaudit2/k8s/staging/apps/st-indexerd.yaml`

---

## 3.1 Boot application mechanism

### 3.1.1 Which binary, which entry point

- **st-indexerd is the only production binary that applies `pulse.*` / `ops.*` / `wt.*` DDL.** Everything goes through `ensure_schema(config, mode)` at `CH.rs:9629-12056`. There is no separate migration job, no `k8s/**` Job/CronJob that runs ClickHouse DDL (the only k8s hits for "clickhouse" are the StatefulSets, dashboards, alerts and a benchmark Job: `k8s/testing/benchmark/job.yaml`).
- Two callers:
  1. **Takeover path** `ensure_schema_from_env()` `CH.rs:5342-5364` → `ensure_schema_at_takeover()` `CH.rs:9236-9298` (fingerprint-gated Verify pass, then full Execute if needed) → `run_full_takeover_ensure()` `CH.rs:9591-9628`. A shadow standby can pre-build the Verify pass before it holds the leader lock (`prelock_schema_from_env`, `CH.rs:9390-9420`, `PrelockPinGuard` refuses slot-pin writes while it runs).
  2. **Writer start** `start_with_config()` `CH.rs:5165-5197` re-runs `ensure_schema(.., DdlMode::Execute)` unless `schema_already_ensured()` (`CH.rs:5546`, process-global `SCHEMA_ENSURED_FOR` keyed on url+database, only set when `ch_schema_not_ok()` is empty: `CH.rs:5525-5536`).
- `CH_READ_ONLY=1` skips DDL entirely and instead reads the deployed `candles_1s_mv` body from `system.tables` to learn the owner's ord/tx-order pin (`install_candle_live_order_from_deployed_view`, `CH.rs:5347-5420`).
- **st-labd** applies only the FRAMES family to the *lab* ClickHouse: `crates/st-lab-schema/src/ddl.rs:29-58` embeds 0080, 0086, 0087_signals_frames_global_fees, 0091_signals_frames_g2_tier2, 0097_signals_frames_producer_build; `crates/st-labd/src/lab/schema.rs:38-80` runs them as `lab_writer` with retries and returns a hard `SchemaError::Ddl` on failure. 0081/0082/0083/0092_candidate_log/0097_token_card_history/0117_replay_days are embedded by **no binary** (only by tests: `crates/st-indexer/tests/feature_store_ddl.rs:66-83`, and `crates/st-lab-schema/src/seal.rs:315-317` which uses 0117 for *verification*); they are applied by `scripts/apply-lab-ddl.sh` (explicit list `scripts/apply-lab-ddl.sh:58-69`, three server-side fences that refuse `trenchers/clickhouse-0`).
- **st-wallet-tracking** embeds 0026 and 0041 (`crates/st-wallet-tracking/src/lib.rs:86,96`) but does not apply them; st-indexerd's `wt_boot_plan()` (`CH.rs:6763-6781`) does, under `WT_SCHEMA` (default ON, `crates/st-wallet-tracking/src/lib.rs:118-130`).
- **st-api, st-db, st-common**: no ClickHouse DDL (grep for `include_str!("...migrations/clickhouse` hits only st-indexer, st-lab-schema, st-wallet-tracking, and tests).

### 3.1.2 Embedded vs read from disk

- Every boot-applied file is embedded at compile time by `include_str!` (`SCHEMA_DDL*` constants, `CH.rs:5689-7322`). Nothing reads `migrations/clickhouse/` from disk at runtime.
- `crates/st-indexer/build.rs:11-46` hashes `src/persistence/clickhouse.rs` plus **every file in the directory** (sorted by name in `crates/st-indexer/src/cutover/schema_source.rs:167-169`) into `ST_CH_SCHEMA_SOURCE_HASH`, used by the cutover schema gate, so any byte change in the directory (including hand-run records and lab files) changes the binary's schema identity.
- Five trades ALTERs are **not** `include_str!`'d but mirrored as Rust string constants: 0023 → `TRADES_TOKEN_DECIMALS_DDL` `CH.rs:8826`, 0084 → `TRADES_NETWORK_FEE_DDL` `CH.rs:8740`, 0085 → `TRADES_COUNTED_TIP_DDL`/`TRADES_ROUTER_FEE_DDL` `CH.rs:8760,8803`, 0088 → `POOLS_SOL_RESERVE_DDL` `CH.rs:8783`, 0089 → `TRADES_POOL_DDL` `CH.rs:8798`; 0010 → `CREATES_SEARCH_INDEX_DDL` `CH.rs:8861-8866`. The registry test `every_migration_is_registered_or_explicitly_manual` (`CH.rs:21673-21845`) accepts a file as "registered" if its **filename appears anywhere in the source text of clickhouse.rs** (`src.contains(&name)`, `CH.rs:21826`), i.e. a doc-comment mention satisfies it.

### 3.1.3 Order of application (explicit, coded; NOT filename order)

`ensure_schema` issues statements in this hard-coded sequence (`CH.rs:9649-12030`). Failure policy per block in brackets: **FATAL** = `?` aborts the ensure (boot fails / writer refuses to start); **warn** = logged and continued; **retry3** = up to `HOLDER_SCHEMA_BOOT_ATTEMPTS=3` (`CH.rs:14388`) with `500ms*attempt` backoff then warn; **gauge** = also sets `st_indexer_ch_schema_ok{migration}`.

| # | Statements | Gate | Policy | Cite |
|---|---|---|---|---|
| 1 | `CREATE DATABASE IF NOT EXISTS pulse` (+ overridden db name) | always | FATAL | `CH.rs:9649-9663` |
| 2 | 0001 (trades/creates/graduations) | always | FATAL | `CH.rs:9665-9668` |
| 3 | 0023, 0084, 0085×2, 0089 mirrors (`token_decimals`, `network_fee_lamports`, `counted_tip_lamports`, `router_fee_gross_lamports`, `pool`) | always | FATAL ("the inserter names the column") | `CH.rs:9702-9709` |
| 4 | 0113 / 0121 / 0124 / 0126 `ALTER TABLE pulse.trades` halves (`split_trades_ddl`, `CH.rs:6924`) | always | FATAL | `CH.rs:9711-9737` |
| 5 | 0123 then 0128 (`CREATE OR REPLACE VIEW pulse.trades_ohlc`) | always | warn | `CH.rs:9741-9760` |
| 6 | 0033: three `ALTER TABLE pulse.trades` FATAL; four `CREATE TABLE` warn | always | mixed | `CH.rs:9779-9795` |
| 7 | 0002, 0003, 0048, 0004, 0005, 0020, 0018, 0007, 0008 | always | warn each | `CH.rs:9799-9925` |
| 8 | 0117_transfers_source (`apply_transfers_source_schema`) | always | retry3+gauge `transfers_source` | `CH.rs:9927`, `14426-14468` |
| 9 | 0118 | always | warn | `CH.rs:9932-9940` |
| 10 | 0096 wallet_links funding cols | always | retry3+gauge `wallet_links_funding`; on failure links are written WITHOUT funding | `CH.rs:9944-9985` |
| 11 | cohort chain: 0002's `CREATE pulse.cohorts` + 0008's cohorts ALTER + 0111 (`cohort_window_schema_statements`, `CH.rs:5641-5651`) | always | retry3 with `COHORT_WINDOW_DDL_DEADLINE`, then background retry every 30 s; cohort rows HELD until it lands | `CH.rs:9990-10060`, `5525` |
| 12 | 0009 (warn), 0024 (warn), 0030 (FATAL), 0031 (FATAL), 0039 rendered (FATAL), 0101 rendered (FATAL), 0122 rendered (FATAL), 0103 ingest_pins (retry3 then FATAL, `CH.rs:6193-6230`), tx-order pin resolve, 0125 rendered (FATAL), 0127 rendered (FATAL), ord-headroom probe | `TERMINAL_CANDLE_MV` != off (default ON, `CH.rs:8670`) | mixed | `CH.rs:10077-10230` |
| 13 | 0012 writer_epoch | always | warn (comment at `CH.rs:9680-9690` admits the inserter names it, so a real failure would break INSERTs) | `CH.rs:10237` |
| 14 | 0013 (warn), 0025 (warn), 0032 (FATAL) | `CH_WINDOW_MV` truthy (default OFF, `CH.rs:7601`) | mixed | `CH.rs:10256-10285` |
| 15 | 0015 (warn), 0016 with TTL days rendered from `CANDLES_1S_TTL_DAYS` (default 30, clamp 1..3650, `CH.rs:8645-8668`) | candle MV on | warn | `CH.rs:10291-10328` |
| 16 | 0017 | always | warn | `CH.rs:10332` |
| 17 | 0044 wallet_transfers cold, only if `system.storage_policies` has `hot_cold` (`HOT_COLD_POLICY_PROBE_SQL`, `CH.rs:6578`) | probe | `run_wallet_transfers_cold` | `CH.rs:10371-10400` |
| 18 | 0029, 0052, 0106→0107→0108 (stop at first failure), 0053 (candle MV on), 0055, 0090, 0094 | always | warn+gauge | `CH.rs:10410-10570` |
| 19 | 0093 + trades_recent halves of 0113 (with re-point plan), 0121, 0124, 0126; optional seed | `CH_TRADES_RECENT=1` (+ `_SEED`) | warn+gauge `trades_recent` | `CH.rs:10584-10770` |
| 20 | 0034; 0035 + 0088 mirror + 0115; 0038; 0042; 0046+0114; 0087_txs_undecodable; 0095; 0112; 0102; 0103 again; slot pins (`event_index_band_cutover_slot`, `pumpswap_raw_index_from_slot`); 0109; 0104; 0105; 0091_exec_fee_inflated; 0116; 0043; 0047+0099 + token_card version seed | always | retry3 each, gauges | `CH.rs:10781-11600` |
| 21 | `CH_HOLDER_SCHEMA_REQUIRED=1` → `SchemaNotProvisioned` if 0034/0035 failed | env | FATAL | `CH.rs:11616-11640` |
| 22 | 0019 rendered with `TRADER_PNL_CUTOVER` | `TRADER_PNL_MV=1` (default OFF, `CH.rs:7621`) | warn | `CH.rs:11650-11668` |
| 23 | 0026 tables (warn), 0041 (retry3), `chain` column ALTERs on `WT_CHAIN_COLUMN_TABLES` (retry3), 0026 MVs (warn) | `WT_SCHEMA` != off | mixed | `CH.rs:11672-11790` |
| 24 | 0022 rendered with `CH_MINT_DAILY_CUTOVER` + `CANDLE_ORD_CUTOVER` (warn); 0027 rendered, applied only if the deployed MV's baked cutover equals the env (`mint_daily_mv_boundary_check`; Drifted/Unreadable/probe-error → ERROR and refuse) | `CH_MINT_DAILY_MV=1` | mixed | `CH.rs:11793-11815`, `11816-11870` |
| 25 | 0021 cold-tier MOVE TTLs | `CH_COLD_RETENTION` truthy (default OFF, `CH.rs:7974-7987`) | warn | `CH.rs:11822-11835` |
| 26 | `CH_MATERIALIZE_CANDLES_TTL` one-shot (forces Execute); `CH_COLD_COMPACT` loop | env | background | `CH.rs:11840-11880` |
| 27 | `idx_mint` ADD (slot-first) or DROP (`CH_TRADES_MINT_ORDERED=1`) — `trades_mint_index_boot_ddl` `CH.rs:8689-8709`; `idx_trader` ADD; 0010 search indexes; `max_suspicious_broken_parts=1000` on trades/creates/graduations/cohorts/coverage/holder_snapshots (`CH.rs:8879-8886`); `non_replicated_deduplication_window=<CH_TRADES_DEDUP_WINDOW, default 1000, cap 10000>` on trades, transfers and every gated rollup table that is enabled (`dedup_window_tables`, `CH.rs:7562-7600`) | always | warn each | `CH.rs:11883-11985` |
| 28 | 0120 schema_fingerprint table | always | warn | `CH.rs:12016-12024` |

**No migrations ledger table exists.** Idempotency is by statement content (`IF NOT EXISTS`), and the `MODIFY QUERY` / `MODIFY TTL` / `MODIFY SETTING` statements are re-issued on every boot. `scripts/check-schema-not-behind.sh:1-40` documents the consequence (a ref behind dev *reverts* MV bodies; staging candle outage 2026-08-06/07). `scripts/check-migrations.sh:22` only scans `migrations/*.sql` (Postgres), so nothing in CI checks ClickHouse prefix collisions.

### 3.1.4 Files marked hand-run / manual / NOT applied at boot

The `MANUAL` list in `CH.rs:21676-21809` (20 files), each with the reason quoted from its header:

| File | Why manual | Marker in file |
|---|---|---|
| 0006_tiered_storage.sql | needs `hot_cold` policy live first | `M/0006:10-14` "applied MANUALLY after rollout step 3" |
| 0040_trades_hot_ttl.sql | same + must precede `CH_TRADES_HOT_DAYS=60` | `M/0040:14` "APPLIED MANUALLY, like 0006" |
| 0010_creates_search_index.sql | index creation rewrites parts (but boot mirrors the ADD INDEX, `CH.rs:8861`) | `M/0010:15` "Deliberately NO MATERIALIZE INDEX" |
| 0028_mint_keyed_repartition.sql | full rebuild via `scripts/ch-repartition.sh` | `M/0028:5-6` "MIGRATION RECORD, NOT A BOOT MIGRATION. DO NOT WIRE IT INTO ensure_schema" |
| 0036_trades_mint_slot_projection.sql | MATERIALIZE PROJECTION mutation + `deduplicate_merge_projection_mode` flip | `M/0036:5-9`; retired by 0092 (`docs/architecture/clickhouse-tiering.md:528-536`: "never applied to prod") |
| 0037_creates_creator_projection.sql | same + must run AFTER 0028 | `M/0037:5-11`; applied on prod (`docs/architecture/clickhouse-query-catalogue.md:429`) |
| 0050_wt_chain_sort_keys.sql | RENAMEs every `wt` table aside; `scripts/wt-rekey-0050.sh` | `M/0050:212-289` (throwIf guards + RENAME); pinned by `boot_applied_migrations_never_drop_anything` `CH.rs:26244` |
| 0051_pulse_evm_init.sql | design record, gated on founder checkpoint F5 | `M/0051:4-9` "NOT READY TO RUN" |
| 0080, 0081, 0082, 0083, 0086, 0087_signals_frames_global_fees, 0091_signals_frames_g2_tier2, 0092_candidate_log_g2_provenance, 0097_signals_frames_producer_build, 0097_token_card_history_creator_scope, 0117_replay_days | lab feature store; `scripts/apply-lab-ddl.sh` / st-labd | `M/0080:5-16`, `M/0117_replay_days:5-13` "st-indexerd NEVER applies this file" |
| 0092_trades_mint_ordered.sql | partition-by-partition rebuild + `EXCHANGE TABLES` | `M/0092_trades_mint_ordered:7-13` |

Other "manual step inside a boot-applied file": 0038's step-2 backfill is "MANUAL, not run at boot" (`M/0038:88-103`); 0020's recovery is MANUAL (`M/0020:61`).

### 3.1.5 Dev/docker loaders apply the raw directory

- `docker/docker-compose.yml:59` and `docker/docker-compose.clickhouse.yml:34` mount `./migrations/clickhouse` at `/docker-entrypoint-initdb.d`: the image runs **all 101 files in lexical order on first boot**, including hand-run records and lab files, and including files with unrendered placeholders (`__CANDLE_ORD_CUTOVER__`, `__MINT_DAILY_CUTOVER__`, `__TRADER_PNL_CUTOVER__`, `__CANDLE_TX_ORDER_FROM_SLOT__`) which are not valid SQL.
- `scripts/dev-sync-clickhouse.sh:59-61` loops `migrations/clickhouse/*.sql` with `--multiquery ... || true`.

### 3.1.6 Schema fingerprint (0120 + schema_fingerprint.rs)

- Table `pulse.schema_fingerprint(target LowCardinality(String), fingerprint UInt64, shape UInt64, statements UInt32, build String, written_at DateTime64(3)) ReplacingMergeTree(written_at) ORDER BY target` (`M/0120:27-37`).
- **What is hashed.** `DdlLog` (`FP.rs:118-196`): every DDL statement handed to `admin.query(..).execute()` is whitespace-normalised (`normalize`, `FP.rs:52`) and, on success (Execute) or on issue (Verify), appended to a SHA-256 seeded with `"st-indexerd-schema-fingerprint-v1\n"`; each statement terminated by `"\n;\n"`; fingerprint = first 8 bytes big-endian (`FP.rs:193-202`). Text, order, count and case all matter (tests `FP.rs:~330-370`). Because the candle/rollup DDL is *rendered* (`candle_ord_ddl`, `candle_tx_order_ddl`, `mint_daily_ddl_for`, `CH.rs:6376-6480`, `7673-7780`), a changed cutover literal or tx-order pin changes the fingerprint.
- **Shape.** `target_object()` parses `CREATE TABLE/MATERIALIZED VIEW/VIEW/ALTER TABLE db.name` (`FP.rs:60-82`); `CREATE DATABASE x` is recorded as `(x, "")` (`FP.rs:88-101`). `shape_sql()` reads `system.tables.create_table_query WHERE database IN (...) AND name IN (...)` (cross product, over-selects harmlessly) plus `system.databases` presence (`FP.rs:207-245`); `shape_hash()` hashes "present\n<create_table_query>" or "absent" per object in BTreeSet order (`FP.rs:252-270`).
- **Decision at takeover** (`CH.rs:9236-9298`): if `CH_SCHEMA_FINGERPRINT_SKIP` is not off (`FP.rs:skip_enabled_from`, default on) → read stored row (`read_schema_fingerprint`, `CH.rs:9109-9131`, deadline-bounded) → run `ensure_schema(Verify)` (reads/pins/seeds execute for real, DDL only recorded) → `fingerprint_gate` (`FP.rs:~300`: forced one-shot → `OneShot`; no row → `NoRecord`; mismatch → `DdlChanged`) → `shape_gate` (`SchemaDrift` / `ShapeUnreadable`). Match ⇒ DDL skipped, Verify pass committed, metric `skipped_fingerprint`. **Any mismatch ⇒ the full Execute pass runs exactly as before the feature; it never refuses to boot.** After a clean Execute whose fingerprint equals the Verify fingerprint (`may_store`, `FP.rs:~315`), the row is stored asynchronously (`spawn_store_schema_fingerprint`, `CH.rs:9608-9616`); a pass with any failed/retried statement stores nothing so the next takeover runs the DDL again.

### 3.1.7 Environment state that decides what actually runs

Prod (`PROD`): `TRADER_PNL_MV=1` (995) with `TRADER_PNL_CUTOVER=2026-08-08` (997); `CH_MINT_DAILY_MV=1` (836) with `CH_MINT_DAILY_CUTOVER=2026-08-07` (838); `CH_COLD_COMPACT=1` (519); `CH_TRADES_RECENT=0` (600), `_SEED=0` (734), `_READ=0` (608); `CH_TRADES_MINT_ORDERED=0` (593); `CANDLE_ORD_CUTOVER=2026-08-25 00:00:00` (1102); `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX=1787011200` (1040). Unset, so code defaults: `TERMINAL_CANDLE_MV` → ON, `CH_WINDOW_MV` → OFF (trade_rollup_5m never provisioned on prod), `CH_COLD_RETENTION` → OFF (0021 never applied on prod; `docs/architecture/clickhouse-tiering.md:418-420` confirms "deliberately left OFF"), `CANDLES_1S_TTL_DAYS` → 30, `WT_SCHEMA` → ON, `CH_SCHEMA_FINGERPRINT_SKIP` → ON, `CH_TRADES_DEDUP_WINDOW` → 1000, `CH_TRADES_HOT_DAYS` → 30 (`CH.rs:1256-1260`, comment list `PROD:625`).
Staging (`STG`): `CANDLES_1S_TTL_DAYS=7` (461), `TERMINAL_CANDLE_MV_FLOOR_DAYS=5` (468), `CH_MINT_DAILY_MV=1`/`CUTOVER=2026-09-21` (492-493), `TRADER_PNL_MV=1`/`CUTOVER=2026-09-21` (497-498), `TERMINAL_CANDLE_1M_READ=1` (509), `CH_TRADES_MINT_ORDERED=0` (602), `CH_TRADES_RECENT=0` (606), `CH_COLD_COMPACT=0` (611), `CANDLE_ORD_CUTOVER=2026-08-25 00:00:00` (643).

`docs/architecture/clickhouse-remediation-log-2026-09.md:272-276`: the 0092 mint-first re-sort "is **not in prod**"; `:22,77` it is live on ft-1 since 2026-09-19 23:29:30 UTC.

---

## 3.2 Table catalogue

Engine/keys/TTL are quoted from the CREATE; "boot" = applied by st-indexerd `ensure_schema`; "gated" names the env var; "manual" = hand-run.

### 3.2.1 `pulse.trades` (the core) — every migration that touches it

| Migration | Change | Cite |
|---|---|---|
| 0001 | CREATE: `block_time DateTime64(3,'UTC') CODEC(DoubleDelta, ZSTD)`, `slot`, `signature`, `event_index Int32`, `mint`, `trader`, `creator`, `side/ix_name LowCardinality`, amounts UInt64 (`sol_amount_lamports`, `token_amount_raw`, `fee_lamports`, `creator_fee_lamports`, `buyback_fee_lamports`), `is_mayhem`, four reserve columns, `ingest_time MATERIALIZED now64(3)`; `INDEX idx_mint mint bloom_filter(0.01) GRANULARITY 4`, `INDEX idx_trader trader bloom_filter(0.01) GRANULARITY 4` (added to the CREATE text later; boot ALTERs cover existing tables). **ENGINE ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (slot, signature, event_index) TTL toDateTime(block_time)+30 DAY DELETE SETTINGS index_granularity=8192** | `M/0001:38-106` |
| 0006 (manual) | `storage_policy='hot_cold'`; TTL → `+30 DAY TO VOLUME 'cold'` | `M/0006:28-30` |
| 0008 | `ADD COLUMN venue LowCardinality(String) DEFAULT 'pump.fun'` | `M/0008:15-16` |
| 0012 | `ADD COLUMN writer_epoch UInt64 DEFAULT 0` | `M/0012:27-28` |
| 0018 | `MODIFY SETTING ttl_only_drop_parts=1` (header explains why `min_age_to_force_merge*` was removed) | `M/0018:48` |
| 0021 | not on trades (only the four small tables) | `M/0021:111-134` |
| 0023 | `ADD COLUMN token_decimals UInt8 DEFAULT 0 AFTER token_amount_raw` (file says `ALTER TABLE trades` unqualified; boot uses the qualified mirror `CH.rs:8826`) | `M/0023:38-40` |
| 0028 | not on trades (creates/graduations only) | — |
| 0033 | `token_decimals_known UInt8`, `token_decimals_authority UInt8`, `token_decimals_source LowCardinality DEFAULT 'unknown'` | `M/0033:7-17` |
| 0036 (manual, never on prod) | `MODIFY SETTING deduplicate_merge_projection_mode='rebuild'`; `ADD PROJECTION p_mint_slot (SELECT mint, slot ORDER BY (mint, slot))`; per-partition `MATERIALIZE PROJECTION` | `M/0036:174-196` (comment-embedded) |
| 0040 (manual) | TTL → `+60 DAY TO VOLUME 'cold' SETTINGS materialize_ttl_after_modify=0` | `M/0040:39-41` |
| boot only | `ADD INDEX idx_trader` (`CH.rs:8849`); `idx_mint` add or DROP (`CH.rs:8689-8699`); `max_suspicious_broken_parts=1000` (`CH.rs:11935`); `non_replicated_deduplication_window=1000` (`CH.rs:7542`) | — |
| 0084 | `network_fee_lamports UInt64 DEFAULT 0` | `M/0084:31-32` |
| 0085 | `counted_tip_lamports`, `router_fee_gross_lamports` UInt64 DEFAULT 0 | `M/0085:18-22` |
| 0089 | `pool String DEFAULT ''` (forward-only; 1.5 B rows have no pool, `M/0089:22`) | `M/0089:40-41` |
| 0092 (manual record) | `pulse.trades_v2`: same 46 columns (incl. 0113/0121/0124/0126), `INDEX idx_trader bloom`, `INDEX idx_slot slot minmax GRANULARITY 1`, **no idx_mint**; `ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY (mint, slot, signature, event_index) TTL +60 DAY TO VOLUME 'cold' SETTINGS index_granularity=8192, storage_policy='hot_cold', max_suspicious_broken_parts=1000, non_replicated_deduplication_window=1000, ttl_only_drop_parts=1`; filled per partition with `INSERT ... SELECT ... [FINAL] WHERE _partition_id=...` then `OPTIMIZE ... FINAL`, swapped by `EXCHANGE TABLES pulse.trades AND pulse.trades_v2`; MVs bind by NAME so the three trades-reading MVs keep folding (`M/0092_trades_mint_ordered:32-43`) | `M/0092_trades_mint_ordered:193-281` |
| 0113 | nine quote-leg columns: `quote_mint String`, `quote_amount_raw UInt64`, `quote_decimals UInt8`, `quote_virtual_reserve_raw UInt128`, `quote_real_reserve_raw UInt128`, `quote_usd Float64`, `sol_usd Float64`, `quote_path String`, `quote_trust LowCardinality` | `M/0113:89-98` |
| 0121 | `pre_price_sol Float64`, `post_price_sol Float64`, `ohlc_side_pool UInt8` | `M/0121:67-70` |
| 0124 | `tx_index UInt32 DEFAULT 4294967295` | `M/0124:59-60` |
| 0126 | `ohlc_main UInt8 DEFAULT 2` | `M/0126:48-49` |

Net current prod shape (per `PROD` + docs): slot-first key from 0001, `hot_cold` + 60-day MOVE TTL (0006/0040, hand-applied; `M/0053:5-7` confirms "TTL is `60 DAY TO VOLUME 'cold'`"), `ttl_only_drop_parts=1`, 46 columns, `idx_mint` + `idx_trader` bloom indexes, `deduplicate_merge_projection_mode` at default `throw`, no projection.

### 3.2.2 Everything else (one row per table)

| Table | Created / altered by | Engine · PARTITION · ORDER BY · TTL · SETTINGS · notes |
|---|---|---|
| `pulse.creates` | 0001 `M/0001:111-130`; 0008 venue; 0010 indexes (`idx_symbol_lc bloom_filter(0.01)`, `idx_name_ngram ngrambf_v1(3,4096,2,0)`, GRANULARITY 4, `M/0010:20-24`); 0028 rebuilt to `PARTITION BY tuple()` + `max_suspicious_broken_parts=1000` (`M/0028:119-123` pattern; applied prod 2026-08-13/19 per `docs/architecture/clickhouse-query-catalogue.md:211`); 0037 `p_by_creator (SELECT creator, mint, block_time ORDER BY (creator, mint))` + `deduplicate_merge_projection_mode='rebuild'` (`M/0037:119-129`) | RMT(block_time) · daily (0001) → `tuple()` (0028) · `mint` · no TTL · 8192. Latest `block_time` wins per mint (why 0112 exists, `M/0112:6-13`) |
| `pulse.graduations` | 0001 `M/0001:135-150`; 0008; 0028 | RMT(block_time) · daily → `tuple()` · `mint` · no TTL |
| `pulse.cohorts` | 0002 `M/0002:31`; 0008 venue; 0021 `hot_cold` + `updated_at+365 DAY TO VOLUME 'cold'` (gated); 0111 `sniper_window UInt8 DEFAULT 0 AFTER venue` (`M/0111:51-52`) | RMT(updated_at) · none · `mint` · move-only. PERMANENT |
| `pulse.coverage` | 0002 `M/0002:47`; 0008; 0021 (365d move) | RMT(updated_at) · none · `mint` · PERMANENT |
| `pulse.watermark` | 0003 `M/0003:33`; 0048 `heal_lossy UInt8`, `heal_lossy_from/to UInt64` (`M/0048:77-80`) | RMT(updated_at) · none · `id` · single row id=1 |
| `pulse.transfers` | 0004 `M/0004:101-119`; 0006 policy + 30d MOVE; 0008 venue; 0018 `ttl_only_drop_parts=1`; 0040 60d MOVE; 0117 `source LowCardinality DEFAULT ''` (`M/0117_transfers_source:39-40`) | RMT(block_time) · daily · `(mint, slot, signature, event_index)` · 60d TO VOLUME cold (30d DELETE on a fresh env until 0006/0040 are hand-run) |
| `pulse.holder_snapshots` | 0004 `M/0004:126`; 0008; 0021 (180d move) | RMT(ts) · none · `(mint, ts)` |
| `pulse.wallet_links` | 0004 `M/0004:147`; 0008; 0096 `funded_lamports Nullable(UInt64)`, `funded_at Nullable(DateTime('UTC'))` (`M/0096:66-70`) | RMT(first_seen) · none · `wallet` · no TTL |
| `pulse.exports` | 0005 `M/0005:31-40`; 0021 (365d move) | RMT(exported_at) · none · `(table_name, partition_day)` |
| `pulse.holder_book` | 0007 `M/0007:20-29` | MergeTree · none · `(mint, snap_ts, owner)` · `snap_ts+2 HOUR` (row-level TTL, no partition) |
| `pulse.candles_1s` | 0009 `M/0009:30-48`; 0016 `ttl_only_drop_parts=1` + `MODIFY TTL ts + INTERVAL <CANDLES_1S_TTL_DAYS> DAY DELETE SETTINGS materialize_ttl_after_modify=0` re-rendered every boot (`CH.rs:8660-8668`) | AggregatingMergeTree · `toYYYYMMDD(ts)` · `(mint, ts)` · 30 DAY DELETE (prod), 7 DAY (staging) · 8192. Columns: `open AggregateFunction(argMin, Float64, Tuple(UInt64,Int32))`, `high SimpleAggregateFunction(max)`, `low SAF(min)`, `close AggregateFunction(argMax,…)`, `vol_sol/vol_token SAF(sum, Float64)`, `trades/buys/sells SAF(sum, UInt64)` |
| `pulse.candles_1m` | 0015 `M/0015:35-53` (same columns); 0053 `MODIFY TTL ts + 365 DAY DELETE` (`M/0053:52-53`) | AggregatingMergeTree · daily · `(mint, ts)` · 30d → 365d DELETE · `index_granularity=8192, ttl_only_drop_parts=1` |
| `pulse.trade_rollup_5m` | 0013 `M/0013:36-51` | AggregatingMergeTree · `toYYYYMMDD(bucket)` · `(mint, bucket)` · `bucket+30 DAY DELETE` · gated `CH_WINDOW_MV` (never on prod) |
| `pulse.trader_pnl_daily` | 0019 `M/0019:64-82` | AggregatingMergeTree · `toYYYYMM(day)` · `(mint, trader, day)` · `day + 90 DAY DELETE` · `index_granularity=8192, non_replicated_deduplication_window=1000`; all columns `SimpleAggregateFunction(sum/min/max)`; gated `TRADER_PNL_MV` (ON prod) |
| `pulse.shed_ranges` | 0020 `M/0020:117-130` | RMT(shed_at) · `toYYYYMM(shed_at)` · `(table, partition, min_slot, reason)` · no TTL |
| `pulse.mint_daily` | 0022 `M/0022:158-190`; 0090/0094 are sibling tables | AggregatingMergeTree · `toYYYYMM(day)` · `(mint, day)` · **no TTL** · `8192, non_replicated_deduplication_window=1000`; `first_sig/first_time/last_sig AggregateFunction(argMin/argMax, …, Tuple(UInt64,Int32))`, rest SAF sums/min/max; gated `CH_MINT_DAILY_MV` (ON prod) |
| `pulse.mint_daily_confirmed` | 0090 `M/0090:59-80` | RMT(confirmed_at) · `tuple()` · `day` |
| `pulse.mint_daily_repair_pending` | 0094 `M/0094:48-68,94,104-105` | RMT(ver) · `tuple()` · `(mint, day)` · `TTL toDateTime(intDiv(ver,1000)) + 30 DAY DELETE WHERE state = 0` (+ same as MODIFY TTL for existing tables) |
| `pulse.dex_orders` | 0029 `M/0029:145-204` | **MergeTree** (not Replacing) · none · `(mint, order_type, payment_at, observed_at)` · no TTL · `non_replicated_deduplication_window=1000`; `mint CODEC(ZSTD(1))`, timestamps `CODEC(DoubleDelta, ZSTD)` |
| `pulse.dex_checked` | 0029 `M/0029:227-249` | RMT(checked_at) · none · `mint` |
| `pulse.mint_decimals`, `mint_decimals_conflicts`, `candle_unsafe_days`, `candle_unsafe_mints` | 0033 `M/0033:22-92` | RMT(version) · none · `mint` / `(mint, authority, existing_decimals, observed_decimals)` / `(day, reason)` / `(mint, day, reason)`; warn-only "foundation" tables |
| `pulse.holder_state` | 0034 `M/0034:98-122` | RMT(ver) · none · `(mint, owner)` · no TTL · dedup window 1000 |
| `pulse.holder_book_meta` | 0034 `M/0034:127-198` (+ ALTER `supply_raw UInt128`, `supply_resolved`) | RMT(ver) · none · `(mint)` |
| `pulse.pools` | 0035 `M/0035:38-63`; 0088 `sol_reserve_lamports` (`M/0088:44-45`); 0115 `quote_decimals`, `base_decimals`, `pool_kind LowCardinality DEFAULT 'amm'` (`M/0115:36-39`) | RMT(ver) · none · `(mint, venue, pool)` |
| `pulse.mint_price_summary` | 0038 `M/0038:138-148` | AggregatingMergeTree · `tuple()` · `mint` · no TTL; `ath_high SAF(max)`, `first_ts SAF(min, DateTime)`, `last_ts SAF(max)` |
| `pulse.venue_reconciler_price_events` | 0042 `M/0042:99-119` | MergeTree · none · `(mint, observed_at)` · `observed_at+90 DAY` · `index_granularity=1024`; `price_sol String` |
| `pulse.slot_expected` | 0043 `M/0043:96-119` | RMT(flushed_at) · `toYYYYMMDD(flushed_at)` · `(slot, writer_epoch)` · `flushed_at+90 DAY` · `ttl_only_drop_parts=1` |
| `pulse.ingest_breaks` | 0043 `M/0043:158-208` | RMT(updated_at DateTime64(3)) · `tuple()` · `(kind, slot_from, slot_to)` · no TTL |
| `pulse.slot_shortfall` | 0043 `M/0043:250-266` | RMT(version) where `version DEFAULT toUnixTimestamp64Milli(now64(3))*1048576 + least(notes,1048575)` · `tuple()` · `slot` |
| `pulse.slot_shortfall_judged` | 0043 `M/0043:268-280` | RMT(judged_at) · `tuple()` · `slot` |
| `pulse.wallet_transfers` | 0017 `M/0017:26-46`; 0044 `hot_cold` + `TTL toDateTime(ingest_time) + 90 DAY TO VOLUME 'cold'` (`M/0044:119-124`, only if policy exists) | RMT(block_time) · daily · `(owner, slot, signature, event_index)` · 90d DELETE → 90d MOVE on ingest_time |
| `pulse.trades_unpriced` | 0046 `M/0046:104-173`; 0114 adds `pool`, `quote_decimals`, `token_decimals_known`, four `*_reserve_raw UInt128`, `fee_quote_raw`, `creator` (`M/0114:63-72`) | **ReplacingMergeTree with no version column** · daily · `(reason, mint, slot, signature, event_index)` · `block_time+30 DAY` (DELETE) · `ttl_only_drop_parts=1` |
| `pulse.token_card` | 0047 `M/0047:105-203`; 0099 `lp_burned_known UInt8` (`M/0099:43-44`) | RMT(ver) · `tuple()` · `(chain, mint)` · no TTL · `index_granularity=1024, non_replicated_deduplication_window=1000`; `INDEX idx_symbol_lc bloom`, `idx_name_ngram ngrambf_v1` GRANULARITY 1; `updated_at MATERIALIZED now()` |
| `pulse.fee_claims` | 0052 `M/0052:72-122` | MergeTree · none · `(claimer, block_time, signature, event_index)` · no TTL |
| `pulse.token_boosts` | 0055 `M/0055:119-171` | MergeTree · none · `(mint, payment_at, boost_id)` · no TTL |
| `pulse.txs_undecodable` | 0087_txs `M/0087_txs:88-133` | RMT (no version) · `toYYYYMMDD(window_start)` · `(venue, window_start)` · `window_start+14 DAY` · `ttl_only_drop_parts=1` |
| `pulse.programs_undecoded` | 0095 `M/0095:244-303` | RMT (no version) · daily on window_start · `(program, window_start)` · 14 DAY |
| `pulse.exec_fee_inflated` | 0091_exec `M/0091_exec:92-133` | RMT(observed_at) · `tuple()` · `(mint)` |
| `pulse.trades_recent` | 0093 `M/0093:167-218`; 0113/0121/0124/0126 add the same columns as trades | RMT(block_time) · daily · `(slot, signature, event_index)` · `block_time + 3 DAY DELETE` · `8192, non_replicated_deduplication_window=1000, ttl_only_drop_parts=1`; gated `CH_TRADES_RECENT` (OFF everywhere) |
| `pulse.creator_launch_history` | 0109 `M/0109:56-71` | RMT(read_at) · none · `creator` |
| `pulse.creates_provisional` | 0112 `M/0112:53-70` | RMT (no version) · none · `(mint, signature)` |
| `pulse.trade_key_breaks` | 0102 `M/0102:58-85` | MergeTree · `toYYYYMM(detected_at)` · `(day, mint, kind)` · `detected_at+400 DAY DELETE` · `ttl_only_drop_parts=1` |
| `pulse.ingest_pins` | 0103 `M/0103:32-48` | MergeTree · none · `(name, pinned_at)` · `CONSTRAINT value > 0`; first-write-wins read `ORDER BY pinned_at ASC, value ASC LIMIT 1` (`CH.rs:6118-6121`); pins: `event_index_band_cutover_slot`, `pumpswap_raw_index_from_slot`, `candle_tx_order_from_slot` (`CH.rs:6014-6030`) |
| `pulse.candle_day_trust` | 0104 `M/0104:55-87` | RMT(version) · none · `(rung, day)`; `source_watermark Int64` also via ALTER |
| `pulse.candle_repair_queue` | 0105 `M/0105:53-89` | RMT(ver) · none · `(day, mint)` · `makeDate(day…) + 400 DAY` |
| `pulse.candle_repair_owner` | 0105 `M/0105:101-108` | RMT(at) · `lane` |
| `pulse.quote_price_log` | 0116 `M/0116:87-127` | MergeTree · `toYYYYMM(ts)` · `(mint, ts)` · `ts+400 DAY` · 8192; CREATE already has `observed_at`/`valid_until`, ALTERs add them `DEFAULT ts` on older tables |
| `pulse.transfers_backfill_cursor` / `_capped` | 0118 `M/0118:25-62` | RMT(updated_at) · `lane` / `(lane, mint)` |
| `pulse.schema_fingerprint` | 0120 | see 3.1.6 |
| `pulse.trades_ohlc` (VIEW) | 0123, replaced by 0128 | plain `CREATE OR REPLACE VIEW` (`M/0123:39`, `M/0128:24`) |
| `pulse.candles_1m_backfill_null`, `candles_1m_backfill_mv`, `candles_1m_backfill_ledger` | Rust `crates/st-indexer/src/candle_backfill.rs:366-381`; 0100 adds `seed_version UInt32`, `source_watermark Int64` to the ledger (`M/0100:54-56`) | Null table `AS pulse.trades`; ledger RMT(done_at) ORDER BY day |
| `pulse.mint_daily_backfill_null`, `_mv`, `_ledger` | Rust `crates/st-indexer/src/mint_daily_backfill.rs:352-394` | Null table; ledger `(day UInt32, done_at DateTime)` RMT(done_at) |
| `pulse.trader_pnl_backfill_null`, `trader_pnl_daily_backfill_mv`, `trader_pnl_backfill_ledger` | Rust `crates/st-indexer/src/trader_pnl_backfill.rs:248-284` | same pattern |
| `ops` database; `ops.query_burn_hourly`; `ops.resource_pressure_hourly` | 0106 `M/0106:24`; 0107 `M/0107:104-142`; 0108 `M/0108:75-90` | MergeTree · `toYYYYMM(hour)` · `(hour, normalized_query_hash, user, query_kind, exception_code)` / `(hour, scope, target, resource, kind)` · `hour+400 DAY` · `ttl_only_drop_parts=1` |
| `wt.*` (11 tables + 2 MVs) | 0026 `M/0026:76-1671` | `fills`/`flows` RMT(ver) `PARTITION BY intDiv(slot,216000)` `ORDER BY (wallet, chain, slot, signature, leg_index|event_index)` `index_granularity=2048`; `user_feed` RMT(ver) same partition `ORDER BY (user_id, rslot, wallet, chain, signature, leg_index)`; `user_wallet_position` AMT `toYYYYMM(month)` `(user_id, wallet, chain, mint, month)`; `user_daily` AMT `toYYYYMM(day)`; `subs`/`watch`/`shed` RMT(rev); `mint_mark` RMT(observed_at); `holdings` RMT(observed_slot); `token_dim` RMT(ver) with 4 CHECK constraints; **no TTLs anywhere in wt** |
| `wt.wallet_coverage`, `wt.token_identity` | 0041 `M/0041:145-340` | RMT(rev) `(wallet, chain, parser_version)` `index_granularity=256`; RMT(ver) `(mint, chain)` granularity 1024 |
| `pulse.signals_frames` | 0080 (+0086, 0087sf, 0091sf, 0097sf) `M/0080:181-407` | MergeTree · `(toYYYYMMDD(ts), provenance)` · `(chain, mint, slot, seq)` · `ingest_time+30 DAY DELETE` · 8192, dedup 1000, `ttl_only_drop_parts=1`; 9 CHECK constraints; **lab only** |
| `bots.candidate_log` | 0081 (+0092c) `M/0081:203-377` | MergeTree · daily on decision_ts · `(bot_id, chain, mint, decision_slot, eval_seq)` · 90d DELETE; 15 CHECKs |
| `bots.candidate_outcomes` | 0082 `M/0082:122-227` | RMT(label_version) · daily · same key · 90d DELETE |
| `pulse.token_card_history` | 0083 (+0097tc) `M/0083:69-175` | MergeTree · daily on ts · `(chain, mint, ts)` · 90d DELETE |
| `bots.replay_days` | 0117_replay `M/0117_replay_days:113-170` | RMT(seal_version) · `toYYYYMM(day)` · `(day, provenance)` · `sealed_at+400 DAY DELETE` |
| `pulse_evm.trades`, `pulse_evm.watermark` | 0051 (design only) `M/0051:124-262` | RMT(ver) daily `(chain, token, block_number, tx_hash, log_index)`; three CHECKs; no TTL/policy by design |

Codec conventions: `block_time`/timestamps `CODEC(DoubleDelta, ZSTD)`; base58 strings `CODEC(ZSTD(1))`; `frame_json`/`description` `ZSTD(3)`.

---

## 3.3 Materialized views and view-like objects

### 3.3.1 `pulse.candles_1s_mv` — every version

All versions: `TO pulse.candles_1s`, outer `SELECT mint, ts, <open>, <high>, <low>, <close>, sum(vol_sol), sum(vol_token), count() AS trades, countIf(is_buy) AS buys, countIf(NOT is_buy) AS sells FROM (inner) WHERE isFinite(price_sol) AND price_sol > 0 GROUP BY mint, ts`. Inner = one row per trade from `pulse.trades`. Insert-triggered only: MODIFY QUERY changes future folds; nothing rewrites stored rows (`M/0024:21-25`, `M/0105:6-12`).

| Ver | `ts` | `ord` (tie-break for open/close) | `price_sol` | volume scaling | open/high/low/close states | Cite |
|---|---|---|---|---|---|---|
| 0009 | `toStartOfInterval(block_time, 1 SECOND)` | `(slot, event_index)` | if `virtual_token_reserves>0`: `vsr/(vtr*1000)`; elif `real_token_reserves>0`: `(rsr+vsr)/(rtr*1000)`; else 0 | `vol_sol=sol/1e9`; `vol_token = raw / 10^(dec==0 ? 6 : dec)` (file edited in place to reference `token_decimals`) | `argMinState(price, ord)`, `max`, `min`, `argMaxState(price, ord)` | `M/0009:57-88` |
| 0024 | `toStartOfSecond` | same | AMM branch becomes `rsr/(rtr*1000)` (drops vsr) | same | same | `M/0024:47-77` |
| 0030 | same | same | AMM branch back to `(rsr+vsr)/(rtr*1000)` (PumpSwap keeps its validated quote reserve in vsr with vtr=0) | same | same | `M/0030:19-49` |
| 0031 | same | same | curve branch divisor `vtr * (venue IN ('boop','moonit','heaven') ? 1.0 : 1000.0)`; AMM branch `(rsr+vsr)/rtr * 10^effdec / 1e9`, **effdec = dec==0 ? (venue IN ('boop','daos_fun','printr','moonit','heaven') ? 9 : 6) : dec** | `vol_token = raw / 10^effdec` | same | `M/0031:21-55` |
| 0039 | same | **`(if(block_time >= '__CANDLE_ORD_CUTOVER__', slot*1073741824 + bitAnd(cityHash64(signature), 1073741823), slot), event_index)`** — 30-bit signature hash packed under the slot; cutover rendered from `CANDLE_ORD_CUTOVER` (`CH.rs:5927-5945`, must be an exact UTC midnight that is in the future or equals the deployed view's literal, else falls back to `2999-01-01 00:00:00` = never). Slot headroom: `CANDLE_ORD_MAX_SLOT = 2^34-1` (`crates/st-indexer/src/terminal/mod.rs:81`), probed at every boot (`CH.rs:10195-10225`) | as 0031 | as 0031 | as 0031 | `M/0039:150-187` |
| 0101 | same | as 0039 | **exec-price guard**: `exec = if ix_name IN (pumpswap/cpmm/damm_v2/dbc buy/sell) AND dec>0 AND raw>0 AND sol>0 then (sol/1e9)/(raw/10^dec) else 0`; `price_sol = if(reserves_price>0 AND exec>0 AND (reserves_price > exec*10 OR reserves_price*10 < exec), exec, reserves_price)`; **dust** `is_dust = ix_name IN (pumpswap/cpmm/damm_v2 buy/sell) AND pool_sol_reserve < (side='buy' ? sol+1e8 : 1e8)` where `pool_sol_reserve = vtr==0 ? rsr+vsr : rsr` | as 0031 | `open = CAST(argMinIfState(price, ord, NOT is_dust) AS AggregateFunction(argMin, Float64, Tuple(UInt64,Int32)))`, `high = max(if(is_dust, 0., price))`, `low = min(if(is_dust, inf, price))`, `close = argMaxIfState(..., NOT is_dust)`; dust rows still count in volume/trades | `M/0101:146-219` |
| 0122 | same | as 0039 | **true open**: `price_sol` (close side) = `multiIf(post_price_sol>0, post_price_sol; pumpswap AND vtr=0 AND rtr>0 AND leg-sanity, (rsr+vsr ± sol)/(rtr ∓ raw)*10^effdec/1e9 [post-trade price reconstructed]; else reserves formula)`; **`open_price`** = `multiIf(pre_price_sol>0, pre_price_sol; venue='pump.fun' AND vtr>0 AND is_mayhem=0 AND leg-sanity, (vsr ∓ sol)/((vtr ± raw)*1000) [pre-trade curve price]; post_price_sol>0, post_price_sol; else reserves formula)`; **`ohlc_eligible = NOT is_dust AND ohlc_side_pool=0 AND NOT(exec>0 AND (greatest(open,price) > exec*10 OR least(open,price)*10 < exec)) AND isFinite(open_price) AND open_price>0`** — eligibility replaces price substitution | as 0031 | `open = argMinIfState(open_price, ord, ohlc_eligible)`, `high = max(if(eligible, greatest(open_price, price_sol), 0.))`, `low = min(if(eligible, least(open_price, price_sol), inf))`, `close = argMaxIfState(price_sol, ord, ohlc_eligible)` | `M/0122:101-169` |
| 0125 | same | **`slot*2^30 + if(slot >= __CANDLE_TX_ORDER_FROM_SLOT__ AND tx_index < 2^30, tx_index, hash30(sig))`** — block position replaces the hash from a pinned slot; pin = `pulse.ingest_pins.candle_tx_order_from_slot` (first write wins), proposal from `CANDLE_TX_ORDER_FROM_SLOT` env or "newest stored slot + margin" (`resolve_candle_tx_order_pin`, `CH.rs:6099-6117`); opt-out renders `u64::MAX` (`CANDLE_TX_ORDER_NEVER`, `terminal/mod.rs:144`) | as 0122 | as 0122 | as 0122 | `M/0125:69-138` |
| 0127 | same | as 0125 | as 0122 | as 0031 | `ohlc_eligible` gains **`AND ohlc_main != 0`** | `M/0127:44-113` |

**"Main pool" (0126/0127).** `ohlc_main UInt8 DEFAULT 2`: 1 = fill is on the token's main pool (may draw the price line), 0 = another pool of the token (volume and count only), 2 = unknown (default; folded by the pre-0127 rule, i.e. eligible) (`M/0126:16-18`). The decision is **not made in SQL**: `st_indexer::candle_main_pool` (`crates/st-indexer/src/candle_main_pool.rs:453-609`, `MainPoolBook`, bounded `BOOK_CAP`) stamps it once per live fill "from the pool registry: a sticky main pool per mint with an explicit handoff at migration" (`M/0126:20-24`); gap-heal, catch-up and backfills write 2; rebuilds derive a main pool per (mint, hour) via `terminal::candle_history_source_sql` (`crates/st-indexer/src/terminal/mod.rs:1600-1608`).

Boot ordering of these versions: 0009 → 0024 → 0030 → 0031 → 0039 → 0101 → 0122 → (pins) → 0125 → 0127, every boot (`CH.rs:10077-10190`); the last MODIFY QUERY wins, so the live body is always 0127's with the rendered cutover/pin.

### 3.3.2 `pulse.candles_1m_mv` (0015) and `candles_1m_backfill_mv`

- 0015 `M/0015:59-82`: `TO pulse.candles_1m AS SELECT mint, toStartOfInterval(ts, 1 MINUTE) AS ts, argMinMergeState(open), max(high), min(low), argMaxMergeState(close), sum(vol_sol), sum(vol_token), sum(trades), sum(buys), sum(sells) FROM pulse.candles_1s GROUP BY mint, bucket`. Cascades **on candles_1s inserts only**; background merges of 1s parts do not re-trigger (`M/0015:21-22`). Unchanged since creation; inherits every 1s body change automatically.
- Backfill MV (Rust): `DROP` + `CREATE TABLE pulse.candles_1m_backfill_null AS pulse.trades ENGINE = Null` + `CREATE MATERIALIZED VIEW pulse.candles_1m_backfill_mv TO pulse.candles_1m AS <candle_fold_select_sql(Minute, ord, null)>` (`crates/st-indexer/src/candle_backfill.rs:360-376`); the fold body is the same open/high/low/close expression set as the live view (`crates/st-indexer/src/terminal/mod.rs:1642-1680`) so the 1m rung is rebuilt **directly from trades** (not via 1s) with `toStartOfMinute`. Ledger `candles_1m_backfill_ledger(day, state, rows, done_at)`; 0100 adds `seed_version`, `source_watermark` because the first seed (331 days, 2026-09-21/22) ran **without `FINAL`** and double-folded unmerged duplicates (`M/0100:5-14`).

### 3.3.3 `pulse.trade_rollup_5m_mv` (0013 / 0025 / 0032)

`TO pulse.trade_rollup_5m AS SELECT mint, toStartOfInterval(block_time, 5 MINUTE) AS bucket, sum(sol/1e9) vol_sol, sum(raw / 10^scale) vol_token, count(), countIf(side='buy'), countIf(side='sell'), max(slot) FROM pulse.trades GROUP BY mint, bucket` (`M/0013:57-70`). Scale: 0013 `if(dec=0,6,dec)`; 0025 same via MODIFY QUERY (`M/0025:14-26`); 0032 effdec with the five 9-decimal venues (`M/0032:8-21`). Gated `CH_WINDOW_MV`, never on prod or staging.

### 3.3.4 `pulse.trader_pnl_daily_mv` (0019)

`TO pulse.trader_pnl_daily AS SELECT mint, trader, toDate(block_time) AS day, sumIf(sol_amount_lamports, side='buy') buy_lamports, sumIf(…,'sell') sell_lamports, sumIf(token_amount_raw, …) buy/sell_tokens_raw, countIf buys/sells, min(toDateTime(block_time)) first_trade, max(...) last_trade FROM pulse.trades WHERE trader != '' AND block_time >= toDateTime('__TRADER_PNL_CUTOVER__','UTC') GROUP BY mint, trader, day` (`M/0019:90-107`). Cutover rendered as `<TRADER_PNL_CUTOVER> 00:00:00` (`CH.rs:7673-7678`); days before it are owned by the one-shot backfill (Null-table MV `trader_pnl_daily_backfill_mv`, identical body without the WHERE, `crates/st-indexer/src/trader_pnl_backfill.rs:253-274`), which reads the boundary back from the deployed MV DDL (`trader_pnl_backfill.rs:669-690`). No `MODIFY QUERY` repair file exists for this MV.

### 3.3.5 `pulse.mint_daily_mv` (0022 / 0027) and `mint_daily_backfill_mv`

Body (identical text in 0022 CREATE and 0027 MODIFY QUERY; 0022 was edited in place, 0027 exists only to repair already-created MVs): `SELECT mint, toDate(block_time) day, min(slot), max(slot), argMinState(signature, (ord)) first_sig, argMinState(block_time, (ord)) first_time, argMaxState(signature, (ord)) last_sig, toUInt64(count()) trades, countIf buys/sells, toUInt64(sum(sol_amount_lamports)) vol_lamports, toUInt64(sum(fee_leg(fee_lamports) + fee_leg(creator_fee_lamports))) fees_lamports FROM pulse.trades WHERE block_time >= '__MINT_DAILY_CUTOVER__' GROUP BY mint, day` where `ord` is 0039's packed key and `fee_leg(x) = multiIf(x > toUInt64(sol * if(venue='meteora_damm_v2', 0.55, 0.10)), toUInt64(sol*0.0030), x)` — a fee above 10 % (55 % for DAMM v2) of notional is treated as a base-unit mis-denomination and rewritten to 30 bps (`M/0022:208-245`, `M/0027:78-114`). Counter legs are explicitly **not replay-idempotent** (`M/0022:174-181`). Backfill MV: same body over `pulse.mint_daily_backfill_null` with `staging_ord_sql(deployed_ord_cutover)` (`crates/st-indexer/src/mint_daily_backfill.rs:352-390`).

### 3.3.6 `pulse.mint_price_summary_mv` (0038)

`TO pulse.mint_price_summary AS SELECT mint, max(high) ath_high, min(ts) first_ts, max(ts) last_ts FROM pulse.candles_1s GROUP BY mint` (`M/0038:150-159`). Fed by candles_1s inserts, so the summary survives the 1s TTL (`M/0038:57-58`). Step-2 backfill is manual (`M/0038:103`).

### 3.3.7 `pulse.trades_recent_mv` (0093 / 0113)

`TO pulse.trades_recent AS SELECT <explicit column list> FROM pulse.trades WHERE block_time >= now() - INTERVAL 3 DAY` (`M/0093:222-236`). 0113 `MODIFY QUERY` adds the nine quote columns (`M/0113:111-124`); boot applies that re-point only when `plan_trades_recent_repoint` says `Now` (the view lacks the quote leg and is older than the 4-day seed window, `TRADES_RECENT_SEED_DAYS`, `CH.rs:12167`, `10610-10660`). 0121/0124/0126 add columns to the copy but deliberately do **not** re-point the MV (`M/0126:41-46`), so `pre_price_sol/post_price_sol/ohlc_side_pool/tx_index/ohlc_main` stay at defaults in `trades_recent`.

### 3.3.8 `pulse.trades_ohlc` VIEW (0123 → 0128)

Plain view over `pulse.trades` projecting identity columns plus `price_sol`, `open_price`, `is_dust`, `ohlc_eligible` with the exact 0122/0127 expressions, `reject_reason = multiIf(NOT(isFinite(price) AND price>0),'unpriced', ohlc_side_pool=1,'side_pool', is_dust,'dust', [0128: ohlc_main=0,'not_main_pool',] NOT ohlc_eligible,'exec_disagree','')`, `price_source ∈ {'parser','reserves_and_legs','reserves'}`, and (0128) `ohlc_main` (`M/0123:39-…`, `M/0128:24-…`). Pinned to the MV text by `should_state_the_candle_decisions_the_view_folds` (`M/0123:9-10`). Warn-only at boot; no reader but humans.

### 3.3.9 0092 `trades_mint_ordered` — what it is

Not an MV or projection: a **hand-run rebuild** of `pulse.trades` into `pulse.trades_v2` with `ORDER BY (mint, slot, signature, event_index)` (still `ReplacingMergeTree(block_time)`, daily partitions, 60-day cold MOVE), copied one partition at a time with the writer guard, then `EXCHANGE TABLES` (`M/0092_trades_mint_ordered:193-281`). Sync after the swap: the three trades-reading MVs (`candles_1s_mv`, `mint_daily_mv`, `trader_pnl_daily_mv`) are bound to the table *name* so they keep folding (`:32-43`); the delta between last copy and swap goes via a scratch table + `ATTACH PARTITION FROM` which fires no MV (`:44-53`). Size implication: a full second copy of the largest table (147-172 GiB per 0036/0040 headers) for the duration of the copy plus 7 days of `trades_v2` retention; `drop trades_v2 after 09-26` on ft-1 per the remediation log. Boot behaviour changes only via `CH_TRADES_MINT_ORDERED` (drop `idx_mint`, bounded headroom probe, `CH.rs:8699`, `12128-12135`).

### 3.3.10 0036 / 0037 projections, 0028 repartition, 0040 hot TTL, 0021 cold retention, 0100, 0117

- **0036** `p_mint_slot (SELECT mint, slot ORDER BY (mint, slot))` on trades, requires `deduplicate_merge_projection_mode='rebuild'` first (Code 344 otherwise), materialised one partition at a time (`M/0036:170-200`). Never applied to prod; retired (`docs/architecture/clickhouse-tiering.md:528-536`).
- **0037** `p_by_creator (SELECT creator, mint, block_time ORDER BY (creator, mint))` on creates, one `MATERIALIZE PROJECTION` after 0028 (`M/0037:119-129`); live on prod on all 13 parts (`docs/architecture/clickhouse-query-catalogue.md:429`); because it lacks `venue`, venue-filtered reads fall back to the base table (`docs/architecture/st-indexerd.md:27308`).
- **0028** changed `pulse.graduations` / `pulse.creates` from `PARTITION BY toYYYYMMDD(block_time)` to `PARTITION BY tuple()`, keeping `ReplacingMergeTree(block_time) ORDER BY mint`, via `CREATE TABLE x_new AS x ENGINE=... PARTITION BY tuple() ... SETTINGS index_granularity=8192, max_suspicious_broken_parts=1000` → two full unfiltered `INSERT ... SELECT` copies → `OPTIMIZE FINAL` → row-count gate (`new >= old`) → `EXCHANGE TABLES` → catch-up `INSERT` from the old table → `DROP` (`M/0028:119-160`); scripted by `scripts/ch-repartition.sh` with the gate enforced. Applied on prod 2026-08-13/19 (`docs/architecture/clickhouse-query-catalogue.md:211`, `clickhouse-tiering.md:488`). Note 0001 still creates them daily-partitioned, so a fresh environment differs from prod.
- **0040** hot window 30 → 60 days on trades and transfers (`M/0040:39-53`), manual, with `materialize_ttl_after_modify=0`; must precede `CH_TRADES_HOT_DAYS=60` (prod leaves it at the code default 30).
- **0021** move-only TTLs (never DELETE, pinned by test `cold_retention_ddl_moves_to_cold_and_never_deletes`, `M/0021:12-13`): holder_snapshots 180 d on `ts`, cohorts/coverage 365 d on `updated_at`, exports 365 d on `exported_at`, all `SETTINGS materialize_ttl_after_modify=0` (`M/0021:111-134`). Gated `CH_COLD_RETENTION`; OFF on prod.
- **0100** adds `seed_version UInt32 DEFAULT 0`, `source_watermark Int64 DEFAULT 0` to `candles_1m_backfill_ledger` (`M/0100:54-56`); applied by the backfill's own DDL list, not by `ensure_schema` (`candle_backfill.rs:377-380`).
- **0117 replay_days**: `bots.replay_days` seal table, `ReplacingMergeTree(seal_version) PARTITION BY toYYYYMM(day) ORDER BY (day, provenance) TTL sealed_at + 400 DAY DELETE`, six CHECKs (`M/0117_replay_days:113-170`); lab-only, applied by `apply-lab-ddl.sh`, verified (not created) by st-labd (`crates/st-lab-schema/src/seal.rs:315-317`).

---

## 3.4 Duplicate number prefixes and ordering determinism

| Prefix | File A | File B | Boot-applied? | Ordering |
|---|---|---|---|---|
| 0087 | `0087_signals_frames_global_fees.sql` (lab, st-labd/`apply-lab-ddl.sh`) | `0087_txs_undecodable.sql` (boot, `CH.rs:7137`; header says it was renumbered from 0084 to avoid the earlier collision, `M/0087_txs:2-13`) | B only | independent targets |
| 0091 | `0091_exec_fee_inflated.sql` (boot, `CH.rs:7200`) | `0091_signals_frames_g2_tier2.sql` (lab) | A only | independent |
| 0092 | `0092_candidate_log_g2_provenance.sql` (lab) | `0092_trades_mint_ordered.sql` (hand-run record) | neither | independent |
| 0097 | `0097_signals_frames_producer_build.sql` (lab) | `0097_token_card_history_creator_scope.sql` (lab) | neither | `apply-lab-ddl.sh:66-67` lists them explicitly, frames first |
| 0117 | `0117_replay_days.sql` (lab) | `0117_transfers_source.sql` (boot, `CH.rs:7205`) | B only | independent |

Determinism: the boot path never globs the directory (each file is a named constant issued at a coded position, 3.1.3), and `apply-lab-ddl.sh` uses an explicit array, so both are deterministic regardless of prefixes. The two places that **do** glob lexically (`docker-entrypoint-initdb.d` mounts, `scripts/dev-sync-clickhouse.sh:59`) order by the suffix after the number, which happens to be harmless for these five pairs because each pair touches disjoint tables. `build.rs` sorts filenames before hashing (`schema_source.rs:169`). The `0087_txs_undecodable` header's claim that "the boot path applies them by lexical filename order" (`M/0087_txs:6-7`) is inaccurate for st-indexerd.

---

## 3.5 Risks and fragilities

RISK: **Every additive MV on `pulse.trades` folds duplicates twice.** `pulse.trades` is `ReplacingMergeTree(block_time)` (`M/0001:102`) but `candles_1s_mv`, `mint_daily_mv` and `trader_pnl_daily_mv` are insert triggers that see every inserted row before any merge collapses it; sums/counts inflate permanently and nothing un-folds a row (`M/0105:6-12`, `M/0022:174-181`). The only door is the writer's in-memory `retain_first_keys` (`M/0102:5-9`), so any replay/heal/backfill path that bypasses it (gap heal, catch-up, hand inserts) double-counts. Evidence it already happened: the 331-day 1m seed without `FINAL` (`M/0100:5-14`) and the 148 % mint_daily inflation noted in memory.

RISK: **Non-monotonic boot DDL.** `MODIFY QUERY` (0024/0025/0027/0030/0031/0032/0039/0101/0113/0122/0125/0127), `MODIFY TTL` (0016/0053/0094) and `MODIFY SETTING` are re-issued on every boot with no ledger, so an older image *reverts* newer MV bodies (`scripts/check-schema-not-behind.sh:7-24`: staging candle outage 2026-08-06/07). The guard runs only in `deploy-staging.yml` and only for branches cut after it landed.

RISK: **Warn-and-continue on columns the INSERT names.** 0012 `writer_epoch` is warn-only although the inserter names it (`CH.rs:9680-9690` admits "That has never fired only because the ALTER has never failed"); 0117 `transfers.source` is retry-then-warn while "transfers INSERTs name the column and will fail until a boot applies it" (`CH.rs:14460-14463`). A transient DDL failure leaves a healthy-looking process whose inserts all fail with UNKNOWN_IDENTIFIER.

RISK: **The migration registry test is a substring match.** `every_migration_is_registered_or_explicitly_manual` treats a file as wired in if its filename appears anywhere in `clickhouse.rs` text (`CH.rs:21826`), including doc comments; 0023/0084/0085/0088/0089 pass this way today and are applied only because a hand-maintained Rust constant mirrors them (`CH.rs:8740-8826`). A future file mentioned in a comment but never issued would pass the gate and "fail SILENTLY on the existing cluster" (the test's own words, `CH.rs:21841-21843`).

RISK: **Dev/docker applies hand-run and lab records verbatim.** `docker/docker-compose.yml:59` and `docker-compose.clickhouse.yml:34` mount the whole directory into `docker-entrypoint-initdb.d`; on a fresh container this runs 0050's `RENAME TABLE wt.*` (guarded only by `throwIf` on row counts, `M/0050:212-289`), 0051's `pulse_evm`, 0080-0083/0117 lab tables, 0092's `CREATE TABLE pulse.trades_v2` (no `IF NOT EXISTS`), and files carrying unrendered `__CANDLE_ORD_CUTOVER__`/`__MINT_DAILY_CUTOVER__`/`__TRADER_PNL_CUTOVER__`/`__CANDLE_TX_ORDER_FROM_SLOT__` placeholders (0019, 0022, 0027, 0039, 0101, 0122, 0125, 0127) which are invalid SQL; `dev-sync-clickhouse.sh:59-61` hides every error with `|| true`. Local schema therefore diverges from prod silently.

RISK: **Fresh-environment shape ≠ prod shape for the biggest tables.** 0001 still creates `creates`/`graduations` daily-partitioned (`M/0001:128,148`) while prod is `PARTITION BY tuple()` (0028), `pulse.trades` on a fresh env gets a 30-day **DELETE** TTL (`M/0001:105`) while prod has a 60-day cold MOVE (0006/0040, manual); `p_by_creator` only exists where 0037 was hand-run. A DR rebuild from migrations alone would delete trade history after 30 days.

RISK: **`CH_TRADES_HOT_DAYS` is not set on prod** (`PROD:625` lists it as a code default) so `cold_horizon_days()` = 30 (`CH.rs:1256-1260`) while the server TTL is 60 days (0040): readers that bound themselves to the "hot" window under-use 30 days of SSD-resident data; the inverse misconfiguration (env 60 before 0040) would "mint permanent cold parts" (`CH.rs:21681-21686`).

RISK: **Staging manifest `CH_TRADES_MINT_ORDERED=0` (`STG:602`) while the remediation log records the mint-first table live on ft-1/staging.** With the flag 0, every boot re-runs `ADD INDEX IF NOT EXISTS idx_mint` (`CH.rs:8689`) on a table whose primary key already leads with `mint` (documented as a gotcha at `docs/architecture/clickhouse-remediation-log-2026-09.md:114`) and the headroom probe reverts to an unbounded `SELECT max(slot) FROM pulse.trades` (`CH.rs:12128-12134`). Needs a DB check to confirm which layout staging actually has.

RISK: **0027's boundary guard exists for `mint_daily_mv` but not for `trader_pnl_daily_mv`.** `CREATE MATERIALIZED VIEW IF NOT EXISTS` no-ops on an existing view, so changing `TRADER_PNL_CUTOVER` (prod 2026-08-08, staging 2026-09-21) after first creation silently leaves the old literal baked in; boot does not compare env vs deployed for 0019 (`CH.rs:11650-11668`), only the one-shot backfill reads the baked value (`trader_pnl_backfill.rs:669-690`).

RISK: **`ReplacingMergeTree` without a version column** on `trades_unpriced` (`M/0046:169`), `txs_undecodable` (`M/0087_txs:129`), `programs_undecoded` (`M/0095:299`) and `creates_provisional` (`M/0112:68`): the surviving row per key is whichever is last in the merged part, so a replayed quarantine row or a re-observed window can overwrite a newer one arbitrarily.

RISK: **`pulse.dex_orders`, `fee_claims`, `token_boosts`, `ingest_pins`, `quote_price_log` are plain `MergeTree` with no dedup key**; idempotency depends entirely on `insert_deduplication_token` / the 1000-block dedup window (`M/0029:190-196`), so a re-poll older than 1000 inserts duplicates rows and every reader must dedup itself.

RISK: **Candle rung TTLs vs readers.** `candles_1s` is 30 days on prod and **7 days on staging** (`STG:461`) while `candles_1m` is 365 days; the 1m rung is fed only by 1s inserts, so a 1m rebuild must go back to `pulse.trades` (which it does, `candle_backfill.rs:360-376`) and any repair of 1s older than the TTL is impossible; `mint_price_summary.ath_high` keeps pre-0101 drained-pool wicks (`M/0101:6-12`: a 109,890 SOL wick) forever unless the manual 0038 backfill / `mint_price_summary_backfill.rs` is re-run.

RISK: **0016's `MODIFY TTL` is re-rendered from `CANDLES_1S_TTL_DAYS` on every boot** (`CH.rs:10300-10328`); a fat-fingered env on one pod rewrites the retention of the shared table (materialisation is deferred, but the next merge honours it), and the fingerprint then changes so the full DDL runs on the following takeover.

RISK: **`split_sql_statements` truncates at the first `--` on a line and splits on every `;`** (`CH.rs:split_sql_statements`, `crates/st-lab-schema/src/ddl.rs:65-77`); a string literal containing `--` or `;` in a boot file would be silently cut. None exists today in the boot set (only 0050's `throwIf` messages contain `;`, and 0050 is manual), but nothing tests for it.

RISK: **The fingerprint skip only checks objects the DDL names.** Shape hashing reads `create_table_query` for `(db,name)` pairs parsed from statements (`FP.rs:60-82`); indexes added by `ALTER ... ADD INDEX`, `MODIFY SETTING` values and projections are part of `create_table_query` (so covered), but tables touched only by reads/seeds (e.g. `candles_1m_backfill_ledger`, wt tables when `WT_SCHEMA` is off) are not, and a hand-run `EXCHANGE TABLES` (0092) that keeps the name and columns but changes ORDER BY *is* detected only because ORDER BY is in `create_table_query`. Any drift in a non-DDL object is invisible to the gate by design; documented but worth stating.

RISK: **`0113`'s `trades_recent_mv` re-point can be deferred indefinitely.** `TradesRecentRepoint::Defer` fires when the view is younger than the 4-day seed window or its age is unreadable (`CH.rs:10630-10650`); each subsequent boot re-evaluates, but a cluster that restarts more often than every 4 days never re-points and the copy's quote columns stay 0 while `CH_TRADES_RECENT_READ` could be switched on.

RISK: **No `ON CLUSTER` anywhere and no replication settings**; every table is single-node (`non_replicated_deduplication_window` throughout). Consistent with the topology, but 0051's header (`M/0051:19`) already notes engine names differ under the 2-replica fork, and no migration is prepared for it.

RISK: **`pulse.trades_ohlc` is `CREATE OR REPLACE VIEW`** (`M/0123:39`, `M/0128:24`): each boot replaces it in place (fine), but 0123 then 0128 are both issued every boot, so the view flips to the 0123 body and back to 0128 within the same ensure (`CH.rs:9741-9760`); a reader between the two statements sees the older definition.

RISK: **Duplicate ClickHouse prefixes are unguarded.** `scripts/check-migrations.sh:22` only scans `migrations/*.sql`; five CH prefixes already collide (3.4). Harmless today only because the boot path ignores filenames; the docker init path and any future glob-based loader would depend on suffix order.

---

# Section 4 — Candle pipeline


Repo: `/home/anand/TrenchersAI/st-wt-chaudit2` (solana-terminal @ 99a7270df). Frontend: `/home/anand/TrenchersAI/trenchers_fe`. All paths below are relative to those roots unless absolute. Read-only audit; nothing was run against a database.

---

## 4.1 Storage: which intervals exist as tables/MVs

Only TWO physical rungs exist. Every other interval is a read-time `toStartOfInterval` roll-up.

| Object | Engine / key | TTL | Fed by | Source |
|---|---|---|---|---|
| `pulse.candles_1s` | AggregatingMergeTree, `PARTITION BY toYYYYMMDD(ts)`, `ORDER BY (mint, ts)`; `open`/`close` are `AggregateFunction(argMin/argMax, Float64, Tuple(UInt64, Int32))`, `high`/`low`/`vol_*`/`trades`/`buys`/`sells` are `SimpleAggregateFunction` (max/min/sum) | 30 DAY DELETE, `ttl_only_drop_parts=1` (0016) | `pulse.candles_1s_mv` `FROM pulse.trades` | `migrations/clickhouse/0009_candles.sql:30-48`, `0016_candles_ttl_repair.sql:26-30` |
| `pulse.candles_1m` | same columns/engine, `ORDER BY (mint, ts)` | 30 → **365 DAY** (0053), `ttl_only_drop_parts=1` | `pulse.candles_1m_mv` cascades `FROM pulse.candles_1s` using `argMinMergeState`/`argMaxMergeState` (states, never finalized) | `0015_candles_1m.sql:35-82`, `0053_candles_1m_year_retention.sql:52-54` |
| `pulse.candle_day_trust` | ReplacingMergeTree(version) `ORDER BY (rung, day)`; cols `trusted`, `formula_version`, `source`, `source_watermark` | none | verifier / operator / repair | `0104_candle_day_trust.sql:55-87` |
| `pulse.candle_repair_queue` | ReplacingMergeTree(ver) `ORDER BY (day, mint)`, states `queued/done/failed` | day + 400 DAY | J4, break ledgers, verifier, operators | `0105_candle_repair_queue.sql:53-89` |
| `pulse.candle_repair_owner` | ReplacingMergeTree(at) `ORDER BY lane` (server-side leader fence) | none | repair worker | `0105:101-108` |
| `pulse.candles_1m_backfill_ledger` | ReplacingMergeTree(done_at) `ORDER BY day`; `day,state,rows,done_at` + 0100 `seed_version UInt32 DEFAULT 0`, `source_watermark Int64 DEFAULT 0` | none | 1m backfill (CREATE happens in the task, not at boot) | `crates/st-indexer/src/candle_backfill.rs:380-392`, `0100_candles_1m_ledger_seed_version.sql:54-56` |
| `pulse.trades.ohlc_side_pool` (0121), `pulse.trades.ohlc_main UInt8 DEFAULT 2` (0126) | columns on the trade row consumed by the MV | — | ingest | `0121_trades_pool_price.sql:70-75`, `0126_trades_ohlc_main.sql:48-52` |
| `pulse.trades_ohlc` (VIEW) | audit view projecting `price_sol`, `open_price`, `is_dust`, `ohlc_eligible`, `reject_reason` (`unpriced/side_pool/dust/not_main_pool/exec_disagree`) | — | — | `0128_trades_ohlc_audit_view_main_pool.sql:24-69` |

The 1s MV definition has been rewritten with `ALTER TABLE ... MODIFY QUERY` seven times, always forward-only (rows already materialized keep the old formula): 0024 (token_decimals scaling), 0030 (PumpSwap virtual quote), 0031 (effective decimals per venue), 0039 (deterministic `ord = (if(block_time >= CANDLE_ORD_CUTOVER, slot*2^30 + hash30(signature), slot), event_index)`), 0101 (10x exec-price guard + dust), 0122 (open = pre-fill price, close = post-fill price, `ohlc_eligible` rule), 0125 (`tx_index` in the low 30 bits from a pinned slot), 0127 (`AND ohlc_main != 0`). Current body: `0127_candle_mv_main_pool.sql:44-113`. The forward-only trap is stated explicitly at `0024:18-26`, `0030:10-13`, `0031:17-19`.

Boot re-applies 0101, 0122, 0125, 0127 in that order on every start with the two placeholders substituted (`crates/st-indexer/src/persistence/clickhouse.rs:21421-21424`, `:6399`, `:6433`, `:6463-6475`). `TERMINAL_CANDLE_MV` (default ON) gates provisioning of 0009/0015/0016 (`clickhouse.rs:8670-8679`). `CANDLES_1S_TTL_DAYS` (1..=3650, default 30) rewrites 0016's `MODIFY TTL` each boot (`clickhouse.rs:8645-8649`, `:10309-10330`); staging pins 7 (`k8s/staging/apps/st-indexerd.yaml:461`). `CH_MATERIALIZE_CANDLES_TTL=1` is a one-shot partition-scoped `MATERIALIZE TTL` (`clickhouse.rs:7865-7963`).

Formula identity constants (`crates/st-indexer/src/terminal/mod.rs`): `CANDLE_FORMULA_VERSION = 127` (:1449), `CANDLE_ORD_ONLY_MV_DEFINITIONS = [125]` (:1462), `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX = 1_794_096_000` = **2026-11-08 00:00 UTC** (:1479), `CANDLE_FORMULA_SEED_VERSION = 3` (:1496); backfill `SEED_VERSION = 3` (`candle_backfill.rs:161`). Ordering key: `CANDLE_ORD_HASH_BITS = 30`, `CANDLE_ORD_MAX_SLOT = 2^34-1` (~17.6 years) (`mod.rs:75-81`), `candle_ord_sql()` (:131-134), tx-order pin resolved at boot from `CANDLE_TX_ORDER_FROM_SLOT` (Auto = newest stored slot + `2 * PIN_HEADROOM_SLOTS`, `0/off` opts out; first pin wins forever) (`clickhouse.rs:6029-6120`). `CANDLE_ORD_CUTOVER` must be an exact UTC midnight, not in the past unless already baked into the live view, else fails closed to a never-sentinel (`clickhouse.rs:5897-5940`); prod & staging pin `2026-08-25 00:00:00` (`k8s/frankfurt/apps/st-indexerd.yaml:1101-1102`, `k8s/staging/apps/st-indexerd.yaml:643`).

Golden fixtures: `terminal/candle_price_golden.tsv` (77 lines) pins per-row `price_sol`/`open_price`/`is_dust`/`ohlc_eligible` as REAL ClickHouse computes them under 0127 (`mod.rs:1026`, `:2790`); `terminal/candle_fold_golden.tsv` (371 lines) pins a trade tape → 1s bars under 0122/0125/0127, reused by `rooms.rs:3421-3443,3571-3599`, `room_bars_tests.rs:1212-1214`, `registry/card_main_pool_tests.rs:5-18`; regenerated only by `scripts/check-candle-price-golden.py --write`.

## 4.2 Read path: `GET /terminal/{mint}/candles`

Route: `crates/st-indexer/src/http_server.rs:7002` → `handle_candles` (`:985-1180`). Not in st-api at all (st-api has no candle code; `crates/st-ws-server/src/resync.rs:270` proxies the same route over the WS socket, `WS_RESYNC_LANE` default ON, `:180-300`).

**Accepted resolutions** (`crates/st-indexer/src/terminal/candles.rs:77-118`): `1S 5S 15S 30S | 1 3 5 15 30 | 60 240 360 720 | 1D|D|1440` → `CandleResolution::{S1..D1}` (14 values, `ALL` at :96-111; `seconds()` :140-157). Unknown → 400.

**Window resolution** (`http_server.rs:882-945`): `to = min(to, now)`; default `from = to - 1000 buckets` (`DEFAULT_CANDLE_BARS = 1_000`, :711); `from` is clamped to `max(to - 2000 buckets, to - 32 days)` (`MAX_CANDLE_BARS = 2_000` `candles.rs:69`; `MAX_CANDLE_RETENTION_SPAN_SECS = 32*86_400` `http_server.rs:716`) then aligned DOWN to a bucket (UP only when the 32-day cap binds) (:947-963). `?limit=N` (count mode, 1..=2000, exclusive with `from`) (:857-863). `?pool=` narrows to one pool; `?unit=quote` selects the quote arm; `?warm=1` skips interest marking (:806-812).

**Rung choice** (`candles.rs:745-751`): with `TERMINAL_CANDLE_1M_READ` truthy (default OFF, :848-863; prod `1` at `k8s/frankfurt/apps/st-indexerd.yaml:1158-1159`, staging `1` at `k8s/staging/apps/st-indexerd.yaml:509`) every resolution `>= 60 s` reads `pulse.candles_1m`; `1S/5S/15S/30S` read `pulse.candles_1s`. With it off, everything reads `candles_1s`.

**SQL per arm** (all bind `(mint, from, to)` in this order, `bind_candles_query` :3171-3190):

* MV 1s arm (`build_candles_from_mv_sql_with` :617-656): `SELECT toUnixTimestamp(bucket), argMinMerge(open), max(high), min(low), argMaxMerge(close), sum(vol_sol), sum(vol_token), sum(trades), sum(buys), sum(sells) FROM (SELECT toStartOfInterval(ts, INTERVAL n) AS bucket, ... FROM pulse.candles_1s WHERE mint = ? AND ts >= ? AND ts < ?) GROUP BY bucket ORDER BY bucket ASC`. **No `FINAL`** (correct: `-Merge` combinators finalize partial states; the AggregatingMergeTree merge is associative).
* MV 1m arm (`build_candles_from_1m_sql_with` :664-699): identical over `pulse.candles_1m`. 4h/6h/12h/1D are therefore folded from 1m states at read time: a 1D bucket merges up to 1440 1m rows per day per mint.
* Raw arm (`build_candles_sql_with_pool` :298-372): from `pulse.trades WHERE mint = ? AND block_time in [from,to) [AND pool = ?] LIMIT 1 BY signature, event_index` then the shared expressions `CANDLE_PRICE_SOL_SQL` (post price), `CANDLE_OPEN_PRICE_SQL` (pre price), `CANDLE_DUST_COND_SQL`, `CANDLE_ELIGIBLE_SQL` (mint chart) / `CANDLE_ELIGIBLE_BASE_SQL` (per-pool chart: **no `ohlc_main` term**, :312-316), `argMinIf(open_price, ord, ohlc_eligible)`, `argMaxIf(price_sol, ord, ohlc_eligible)`, `max(if(eligible, greatest(open_price, price_sol), 0))`, `min(if(eligible, least(..), inf))` (`mod.rs:1266-1273`). **No `FINAL`**: dedup is `LIMIT 1 BY (signature, event_index)` (differs from the seed/repair identity, see 4.7).
* Quote arm (`build_quote_candles_sql` :427-478): `argMin/argMax(price_quote, ord)` where `price_quote = quote_amount_raw/10^quote_decimals / token_ui`, filtered `quote_mint = ? AND quote_usd > 0 AND sol_usd > 0`; **no dust, side-pool, main-pool or 10x guard** (execution price by design, :438-462).
* Carry-close lookup (`build_carry_close_sql` :770-800) for count-mode pages whose bars are all unpriced.
* MV-empty probe (`build_trades_exist_sql` :1433-1453): `SELECT 1 FROM pulse.trades WHERE mint = ? AND block_time in [raw_from, to) LIMIT 1`.

**Query guard** on every candle statement (`candle_query_guard_for` :1624-1637): interactive lane + `max_execution_time` = `TERMINAL_CANDLE_MAX_SECS` (default 5, clamp 1..30, :1500-1518), `max_rows_to_read` = `TERMINAL_CANDLE_MAX_ROWS_TO_READ` (default 20,000,000, max 40,000,000, :1520-1521), `max_bytes_to_read` = `TERMINAL_CANDLE_MAX_BYTES_TO_READ` (default 1 GiB, max 2 GiB, :1522-1523), `read_overflow_mode='throw'`, `max_result_rows = 2000`, `result_overflow_mode='throw'`.

**Routing / trust** (`fetch_candles_shaped_with_trust` :2213-2634, `plan_candle_route` :1249-1310):
1. Served-history floor: `mv_floor_days(rung)` = per-rung var `TERMINAL_CANDLE_MV_FLOOR_DAYS_1S/_1M`, legacy `TERMINAL_CANDLE_MV_FLOOR_DAYS` as fallback/lower bound, each clamped 1..=365, default **28** (:868-931, :986-1004). Prod sets none (28); staging sets legacy 5 (`k8s/staging/apps/st-indexerd.yaml:468`). `from` is clamped up to `now - floor` and aligned UP (`clamp_from_to_mv_floor` :1006-1029). A window entirely below the floor answers empty with `served_from = to` ("inverted-window", :2279-2300).
2. Global MV boundary: `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` must be `> 0`, `<= now`, exact UTC midnight (:1047-1062); prod and staging = **1787011200 = 2026-08-18** (`k8s/frankfurt/apps/st-indexerd.yaml:1039-1040`, staging `:476`). A read whose clamped `from` is before it goes to the RAW arm for the whole window (`candle_mv_range_is_trusted` :1065-1072). Unset ⇒ every read is a raw scan (the 2026-08-18 outage, comment at `candles.rs:1571-1580`).
3. Per-day trust (`TERMINAL_CANDLE_DAY_TRUST`, default ON, `candle_trust.rs:127-142`): only the **1m rung** may be extended (`trust_extends_rung` :1352-1354), back to `DEFAULT_MV_MAX_FLOOR_DAYS_1M = 365` (:933), across one contiguous run of explicitly trusted days walked newest-first from `to-1` (`trusted_run_start` :1312-1350). Days without a verdict are implicitly trusted only inside the legacy window and after the global boundary. An untrusted day clamps the read up to the day after it (`TrustedClamp`). Raw reads/probes never go deeper than the legacy window (`CandleRoute::raw_from`, :1142-1155). Trust-extended reads are `trust_vouched` → never memoized by the ring nor by the edge (:1156-1185).
4. MV read; if non-empty → serve (`mv-hit`). If empty → probe `pulse.trades` in `[raw_from, to)`; `probe=false` is negative-cached per `(mint, log2(span))` for `TERMINAL_CANDLE_PROBE_NEG_TTL_SECS` (default 10 s, clamp 1..60, `0` disables; cap 4096 entries, :1659-1750); `probe=true` falls to the raw arm; probe error keeps the empty. `TERMINAL_CANDLE_QT_ON_EMPTY=1` (default OFF, :1412-1417) skips the probe and always falls back.
5. Resource pressure (Code 241/307/159) on the MV arm narrows the window to span/2 then span/4 (`degrade_windows` :2851-2866, :2450-2510).
6. Raw arm: process-wide `CANDLE_RAW_CONCURRENCY = 2` permits (:1582), wait `CANDLE_RAW_WAIT_MS = 2_500` then **shed → empty read** (:1593-1608, :2563-2578). `?pool=` arm also takes a permit but skips the coalescer (:3255-3300). Count-mode deep steps refuse the raw arm (`RawArm::Refused`, `candles/page.rs:1-90`).

**Unpriced bars** (0122/0127): a bucket whose fills were all dust/side/other-pool/10x-disagreeing comes back with `high = 0`, open/close empty; `split_unpriced_bars` (:1937-1980) serves it flat at the previous priced close in the same read with `carried: true`, or DROPS it when nothing precedes it. The count path looks the carry price up via `fetch_carry_close` (:802-820, `page.rs:234-260`). The room does the same (`rooms.rs:536-548`).

**Count mode** (`candles/page.rs`): step 1 reads `[to - 1 day, to)` (`PAGE_FIRST_STEP_SECS = 86_400` :96), step 2 (MV-only) `[to - 7 days, step1)` (`PAGE_MAX_LOOKBACK_SECS = 7*86_400` :100); `exhausted` is proven only when a real answer covered down to the rung floor (`page_is_exhausted` :211-224); `?pool=` pages have no floor and never prove an end (:163-171).

**Response edge** (`http_server.rs:1096-1175`): `room_bars::finish_api_candles` bridges then guards every bar (shape rules `room_bars.rs:270-306`); `Cache-Control` from `candle_edge_policy` (:1715-1770): `TERMINAL_CANDLE_EDGE_CACHE` default ON (:1551-1582), `TERMINAL_CANDLE_EDGE_TTL_SECS` default 60, clamp 5..3600 (:1548, :1584-1600); `s-maxage = min(ttl, remaining of PYTH_MAX_STALENESS_SECS = 60 on the `sol_usd` quote)` (:1763; `oracle.rs:108`); never `immutable`; `no-store` for any window touching the live edge (`now - settle`), raw-armed, empty, narrowed, or trust-vouched; unaligned URLs get `no-store` + a canonical `Link`. Count pages are always `no-store` (:1284). `/terminal/{mint}/open` fetches candles with `fetch_candles_with_client` directly, bypassing the ring/coalescer (`http_server.rs:4232-4253`).

## 4.3 In-memory ring, hydration, coalescer

**Closed-candle ring** (`crates/st-indexer/src/terminal/candle_ring.rs`): a byte-capped memo of ClickHouse answers, never a fold. Key `(mint, res_secs)` one entry each (:652-677). Cap `TERMINAL_CANDLE_RING_MB` default **256** (:259), clamp ≤1024 MiB, `0` disables (:290-296); **prod pins 64** (`k8s/frankfurt/apps/st-indexerd.yaml:1054-1055`, comment says raise only after an RSS headroom number is recorded). Settle `TERMINAL_CANDLE_RING_SETTLE_SECS` default 90 s, clamp 5..3600 (:265, :302-306). Four fences: F1 only buckets closed > settle ago are stored/served (`settled_to` :523-525); F2 coverage is `served_from` not requested `from` (:875-879); F3 per-mint packed history word (2^18 atomic slots, :270, :335-380) armed by `HistoryWriteGuard::arm` across every settled-history insert (`persistence/clickhouse.rs:4451`, `:16496`) and across a repair batch (`candle_repair.rs:1753`); F4 arm must equal `preferred_candle_arm` (:894-899). Fill only for mints in the interest set (hot) (:853-858). Empty settled prefix memoized only on the raw arm (:907-909). Entry ≤ cap/8 (`MAX_ENTRY_FRACTION = 8`, :274); LRU eviction (:1050-1067); interest sweep drops cold mints (:1090-1110). Serve path `serve_candles_via_ring` (`http_server.rs:1373-1465`): full hit → zero queries; partial hit → tail query `[split, to)` then `splice_decision` (Refetch if history word moved or arm differs, TailOnly if tail narrowed, else Splice + extend entry, `candle_ring.rs:586-613`, `http_server.rs:1467-1500`); miss → fetch + fill.

**Boot hydration** (`terminal/ring_hydrate.rs`): `TERMINAL_CANDLE_RING_HYDRATE` default ON, only `0/false/no/off` disables (:183-201). Seeds up to `TERMINAL_MAX_ROOMS` mints (default 2000, clamp ≤4096; `prewarm.rs:23`, `ring_hydrate.rs:228-233`), 250 per board interleaved (:166), each with a 1500-bar 1s tail and (when 1m read is on) a 1500-bar 1m tail ending at the settled horizon (:141, :371-433), read on the background lane via `fetch_candles_mv_background` (MV rungs only, skipped unless `preferred_candle_arm == Mv`; `candles.rs:3300-3330`, `ring_hydrate.rs:617-660`); budget `TERMINAL_CANDLE_RING_HYDRATE_BUDGET_SECS` default 180 clamp 5..900 (:147, :208-212), concurrency `TERMINAL_CANDLE_RING_HYDRATE_CONCURRENCY` default 2 clamp 1..4 (:153, :216-220); seed set counts as "hot" for `SEED_TTL_SECS = 3600` (:161). Started at `bin/st-indexerd.rs:23055`.

**Singleflight coalescer** (`terminal/candle_coalesce.rs`): `TERMINAL_CANDLE_COALESCE` default ON (:138-153); key `(mint, SQL text, arm, from, to, history word)` (:159-170); `MAX_IN_FLIGHT_KEYS = 4096`, leak-guard TTL 1 s (:121-130); the raw-arm permit is taken inside the flight so a herd costs one permit (:3042-3080). Errors/sheds are never shared as answers.

## 4.4 Live (open/partial) candle, late trades, revisions

* The room folds every trade into an `OpenBar` at **all 14 resolutions** (`room_bars.rs:60-62`, `LiveBarBook::new` :413-433). `CandleBar::apply` (`rooms.rs:430-467`): open = the fill's PRE price (`bar_open_price`) of the chain-earliest eligible fill, close = POST price (`bar_price`) of the chain-latest, high/low span both; ordering uses `CandleChainOrder` (`terminal/mod.rs:212-279`): slots always compare; inside one slot only fills at/after the tx-order pin with a known `tx_index` compare; otherwise **arrival order** (the MV uses the signature hash there). Dust/other-pool fills add volume/counts only; dropped rows (`bar_volume=false`) touch nothing (:595-652).
* A fill for an already-closed bucket does NOT reopen it: `OpenBar::fold` drops it from bar building (`rooms.rs:632-641`) and `LiveBarBook::fold` queues a `bar_reset{from_ts}` (`room_bars.rs:490-520`), coalesced to one per `RESET_MIN_INTERVAL = 2 s` (:411).
* Frames (`rooms.rs:1097-1140`): legacy `bar` (closed 1s/1m, `seq`), `live_bars {epoch, bar_seq, bars[]}` (2026-09-29, every changed bar at every resolution, `closed` flag), `bar_reset {epoch, bar_seq, from_ts}`. Room tick `DEFAULT_COALESCE_MS = 250` (:1842), `ROOM_EGRESS_CAP = 8192` (:1854). `TERMINAL_ROOM_LIVE_BARS` default ON (`room_bars.rs:339-352`). Guard before the wire: finite/positive prices, `low <= open,close <= high`, `trades >= 1`, aligned `ts`, monotone buckets, no reopen of a closed bucket, carried bars flat at the last closed close (:270-306, :635-672); a bucket that started before the room existed is withheld (`COVERAGE_MARGIN_SECS = 5`, :69).
* Bridge: a priced bar whose open misses the previous close by > `BRIDGE_TOLERANCE_REL = 1e-3` opens AT the previous close (high/low widened), unless the main-pool `HandoffLedger` places a handoff in that bucket (`room_bars.rs:202-268`; ledger `candle_main_pool.rs:547-600`, ±15 s/2 s skew, RAM only). Applied identically to `/candles` rows (`http_server.rs:1105-1109`) and to live bars (`rooms.rs:552-566`).
* Revisions (`terminal/candle_revision.rs`): after a repair-lane INSERT is acknowledged (lanes where `store_rule::judged_upstream` is false: CatchUp, GapHeal, HistoryWalk, HistoryHeal, SevenDayBackfill, Redrive; not Live/PoolPoll/RestartReplay), `note_committed` sends one `CandleRevision{from_ts,to_ts}` per mint to the mint's live room only (`:83-150`; call sites `persistence/clickhouse.rs:4513`, `:16691`); the candle repair sends `note_rebuilt` for the whole day (`candle_repair.rs:1657`). `LiveBarBook::revise` holds every open bucket the repair reached, forgets the carried close, and queues `bar_reset` (`room_bars.rs:446-470`). No room ⇒ `no_room`, nothing else notifies the client; server caches are already invalidated by F3; the edge converges within `s-maxage`.

## 4.5 Env vars and constants (candle-relevant)

| Var | Default | Clamp / values | Effect | Source |
|---|---|---|---|---|
| `TERMINAL_CANDLE_MV` | ON | `0/false/no/off` off | provision MVs at boot + MV read eligibility | `candles.rs:1031-1045`, `clickhouse.rs:8670` |
| `TERMINAL_CANDLE_1M_READ` | OFF | truthy strings | ≥1m resolutions read `candles_1m` (prod/staging `1`) | `candles.rs:848-863` |
| `TERMINAL_CANDLE_MV_FLOOR_DAYS` | 28 | 1..=365 | legacy served floor / raw window | `candles.rs:868-931` |
| `TERMINAL_CANDLE_MV_FLOOR_DAYS_1S` / `_1M` | 28 (1m: 365 only across trusted days) | 1..=365 | per-rung floor | `candles.rs:933-1004` |
| `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` | unset ⇒ all raw | >0, ≤now, UTC midnight | global MV boundary (prod 2026-08-18) | `candles.rs:1047-1062` |
| `TERMINAL_CANDLE_QT_ON_EMPTY` | OFF | truthy | skip probe, always fall back on empty MV | `candles.rs:1412-1417` |
| `TERMINAL_CANDLE_MAX_SECS` | 5 | 1..30 | `max_execution_time` | `candles.rs:1500-1518` |
| `TERMINAL_CANDLE_MAX_ROWS_TO_READ` | 20,000,000 | 1..40,000,000 | `max_rows_to_read` | `candles.rs:1520-1541` |
| `TERMINAL_CANDLE_MAX_BYTES_TO_READ` | 1,073,741,824 | 1..2,147,483,648 | `max_bytes_to_read` | `candles.rs:1522-1554` |
| `TERMINAL_CANDLE_PROBE_NEG_TTL_SECS` | 10 | 1..60, 0 disables | MV-empty probe negative cache | `candles.rs:1664-1680` |
| `TERMINAL_CANDLE_COALESCE` | ON | `0/off/false/no` | singleflight | `candle_coalesce.rs:138-153` |
| `TERMINAL_CANDLE_RING_MB` | 256 (prod pinned 64) | ≤1024, 0 disables | ring cap | `candle_ring.rs:259,290-296` |
| `TERMINAL_CANDLE_RING_SETTLE_SECS` | 90 | 5..3600 | settle fence | `candle_ring.rs:265,302-306` |
| `TERMINAL_CANDLE_RING_HYDRATE` | ON | `0/false/no/off` | boot hydration | `ring_hydrate.rs:183-201` |
| `TERMINAL_CANDLE_RING_HYDRATE_BUDGET_SECS` | 180 | 5..900 | hydration wall budget | `ring_hydrate.rs:208-212` |
| `TERMINAL_CANDLE_RING_HYDRATE_CONCURRENCY` | 2 | 1..4 | hydration reads in flight | `ring_hydrate.rs:216-220` |
| `TERMINAL_MAX_ROOMS` | 2000 | ≤4096 (seed cap) | rooms / hydration seed | `prewarm.rs:23,61` |
| `TERMINAL_CANDLE_EDGE_CACHE` | ON | `0/false/no/off` | stamp Cache-Control | `http_server.rs:1551-1582` |
| `TERMINAL_CANDLE_EDGE_TTL_SECS` | 60 | 5..3600 | `s-maxage` cap | `http_server.rs:1548,1584-1600` |
| `TERMINAL_CANDLE_DAY_TRUST` | ON | opt-out | per-day trust routing | `candle_trust.rs:127-142` |
| `CANDLE_DAY_TRUST_VERIFY` | ON | opt-out | day verifier lane | `candle_trust.rs:144-150,1736-1780` |
| `CANDLE_REPAIR` | ON | opt-out | repair worker | `candle_repair.rs:293-303` |
| `CANDLE_1M_BACKFILL` | ON (prod/staging pin `1`) | opt-out | 1m history walk | `candle_backfill.rs:114-126` |
| `CANDLE_1M_BACKFILL_DAYS` | 365 | ≤365, junk/0 ⇒ 365 | walk depth (also clamped to live TTL) | `candle_backfill.rs:129-138` |
| `CANDLE_1M_BACKFILL_RESEED` | ON | opt-out | rebuild `done` days with older `seed_version` / moved watermark | `candle_backfill.rs:167-178` |
| `CANDLE_1M_BACKFILL_ADOPT` | ON | opt-out | adopt cascade-written settled days | `candle_backfill.rs:181-190` |
| `CANDLE_ORD_CUTOVER` | unset ⇒ never | exact UTC midnight, non-past or already live | 0039 packed ord gate | `clickhouse.rs:5897-5940` |
| `CANDLE_TX_ORDER_FROM_SLOT` | Auto (newest slot + 2×headroom) | slot, `0/off` | 0125 tx-order pin (first pin wins) | `clickhouse.rs:6029-6120` |
| `CANDLES_1S_TTL_DAYS` | 30 | 1..3650 | 0016 TTL rewrite (staging 7) | `clickhouse.rs:8645-8649,10309-10330` |
| `CH_MATERIALIZE_CANDLES_TTL` | unset | `1` one-shot | MATERIALIZE TTL on `candles_1s` | `clickhouse.rs:7865-7963` |
| `TERMINAL_ROOM_LIVE_BARS` | ON | `0/false` | `live_bars` frames | `room_bars.rs:339-352` |
| `WS_RESYNC_LANE` | ON | `0/false/off/no` | /candles over WS | `st-ws-server/src/resync.rs:180-200` |

Hard constants: `MAX_CANDLE_BARS 2000`, `DEFAULT_CANDLE_BARS 1000`, span cap 32 d, `CANDLE_RAW_CONCURRENCY 2` (compile-asserted 1..=4), `CANDLE_RAW_WAIT_MS 2500` (< 5 s), `PROBE_NEG_CACHE_MAX 4096`, `HYDRATE_BARS 1500`, `SEED_TTL_SECS 3600`, `SEED_PER_BOARD 250`, `MAX_IN_FLIGHT_KEYS 4096`, `IN_FLIGHT_TTL 1 s`, `INTEREST_TTL_SECS 600` (`interest.rs:19`), `DEFAULT_COALESCE_MS 250`, `RESET_MIN_INTERVAL 2 s`, `COVERAGE_MARGIN_SECS 5`, `BRIDGE_TOLERANCE_REL 1e-3`, `PYTH_MAX_STALENESS_SECS 60`, `CANDLE_TTL_DAYS 30` / `CANDLE_TTL_MARGIN_DAYS 1` / `CANDLE_BIRTH_SLACK_SECS 3600` (ATH summary horizon, `trade_backfill.rs:2634-2644`), `CANDLE_COVERAGE_SLACK_SECS 60` (`quote_scale_repair/graduate.rs:938`), J4 `J4_SAMPLES 50`, `J4_MIN_AGE 2h`, `J4_MAX_AGE 26h`, `FOLD_REL_TOLERANCE 1e-9` (`consistency_jobs.rs:282-315`).

## 4.6 Candle repair and trust

**Producers of `pulse.candle_repair_queue`** (`crates/st-indexer/src/candle_repair.rs`):
* J4 fold-parity mismatches, keyed `(mint, UTC day of the sampled hour)`, reason `fold_parity` (`consistency_jobs.rs:2073-2090`, `fold_repair_keys` :2145-2155). J4 compares counts/sums only, **never open/close** (:298-310).
* The worker's own 15-minute scan of `pulse.trade_key_breaks` (`fork_reinclusion`) and J7 `phantom_finalized` rows in `pulse.ingest_breaks`, 30-day lookback, 64 keys per ledger per scan (:2091-2110, :2330-2360).
* The day verifier's `verifier_extra_mint` keys (mints folded but with no trades; ≤5000 per day) (`candle_trust.rs:1214-1219`, :1334-1356).
* `enqueue_candle_repairs` / `_or_hold` (held map ≤100,000 keys, retried each pass) (:1918-2030). Reasons `operator`, `trade_delete`, `parser_quarantine` are defined (:154-157) but no in-tree lane other than J4 and the verifier calls the hook today (grep at :2073 and `candle_trust.rs:1334` only).
* Version stamping: producers write `now_ms * 1024` (`VER_PER_MS`, :1860-1871); the worker writes outcomes at `loaded ver + 1` and only takes keys stamped strictly before its load millisecond (`loadable_keys` :774-780, `outcome_rows` :2368).

**Worker** (`candle_repair::start` :2668-2708, `run_worker` :2460-2532): one task, default ON, never on `CH_READ_ONLY`, needs `CLICKHOUSE_URL`; claims `pulse.candle_repair_owner` only while holding the leader lock and mutates only after `REPAIR_STARTUP_QUIET = 360 s` (:207, :262-274); every DELETE/INSERT is fenced server-side with `(SELECT argMax(owner, at) ...) = '<me>'` (:231-233, :508-563). Cadence `BUSY_TICK 10 s` / `IDLE_TICK 60 s`, `LOAD_LIMIT 512` keys per pass, `BATCH_MINTS 32` per batch, one batch per pass, newest settled day first (:276-284, :629-651, :782-800). Refuses while the 1m backfill runs in-process (`may_mutate` :2359-2364) and while the day's Redis lease (`candle_backfill::day_lease_key`) is held or a tagged statement for the day is live in `system.processes` (:1289-1330, :1691-1705). Only days settled `REPAIR_SETTLE_SECS = 2 h` after midnight (:188, :424-431). `REPAIR_MAX_SECS 300` per statement, `STATEMENT_ATTEMPTS 3` with 0.5 s/2 s backoff, `REPAIR_RUNS 3`, `VERIFY_TRIES 4` × `VERIFY_WAIT 750 ms`, `MAX_ATTEMPTS 5` then `failed`, day backoff `60 s * 2^attempts` ≤ 3600 s (:162-184, :283-284, :753-770).

**What a repair does** (`repair_steps` :679-694, `leased_run` :1678-1825):
```
day still has a candles_1s partition:  DELETE 1m rows (mints, day) → DELETE 1s rows → INSERT 1s rebuilt   (candles_1m_mv cascades the 1m rows)
day aged out of 1s (30 d TTL):         DELETE 1m rows → INSERT 1m rebuilt straight from trades (Minute bucket)
day has no candles_1m partition:       refused "no_1m_partition"
```
DELETEs are lightweight (`DELETE FROM ... WHERE mint IN (...) AND ts in day AND <owner fence> SETTINGS lightweight_deletes_sync = 2`, :548-563). The INSERT body is `candle_fold_select_sql(bucket, deployed ord, history_source(dedup_source))` (:508-545): source = `pulse.trades FINAL` over the day and its two neighbour days, `ORDER BY slot ASC LIMIT 1 BY signature, event_index`, then filtered to the day (:449-470) with `do_not_merge_across_partitions_select_final = 1`, `use_skip_indexes_if_final = 1`, `max_insert_threads = 1`, a per-run `insert_deduplication_token` (:496-506, module doc :78-90), the ord read back off the DEPLOYED view (:1003, :1568-1572), and the main-pool history derivation for `ohlc_main = 2` rows (`terminal/mod.rs:1575-1640`). Verification (`verify_fenced` :1211-1278) brackets `raw_rows` (physical count, no FINAL) → deduplicated raw counts → folded 1m (and 1s) counts → raw again → raw_rows, under the process's `InsertFence`; agreement = exact equality of `trades/buys/sells` per mint (`compare_counts` :727-751). **Prices are not verified.** Trust: before the first DELETE of a day that trust governs (older than the 28-day window, `trust_governs_day` `candle_trust.rs:1458-1470`) the batch writes a `repair_withdrawn` untrusted verdict and waits `WITHDRAW_PROPAGATION = 180 + 20 + 10 = 210 s` (`candle_trust.rs:684-686`, :1484-1550), refreshes it every 30 min, aborts past 100 min (`candle_repair.rs:1330-1386`); after `Repaired` it restores `repair_verified` at `withdrawn.version + 1` under the day lease (:1640-1670; `candle_trust.rs:1608-1700`). Leadership loss mid-run leaves keys queued and the day lease running to TTL (40 min) (:1600-1640).

**Day trust** (`crates/st-indexer/src/candle_trust.rs`): snapshot refreshed every `REFRESH_EVERY 60 s`, unusable after `MAX_SNAPSHOT_AGE 180 s` ⇒ legacy rule (:79-87, :802-820). A verdict counts only if `formula_version == 127` (:225-260); 1m days the ledger marks `started` and days whose `pulse.trades` watermark moved read untrusted (:465-470). Verifier (`verify_pass` :1235-1440, `start_day_trust_verifier` :1736-1780): one day per pass, busy pause 30 s / idle 15 min; candidates are (a) CASCADE days at/after `max(TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX, CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX = 2026-11-08)` with no verdict under formula 127 (`cascade_floor_unix` :1080-1090, `next_day_to_verify` :1099-1131), and (b) ledger `done` days with `seed_version >= 3` judged before their `done_at` (:531-555). Judgement: per-mint deduplicated priced rows of `pulse.trades FINAL` for the day (`raw_day_counts_sql` :971-982, ≤600 s, `max_threads=1`) vs `sum(trades)` per mint in the rung; trusted iff folded trades ≥ 99 % and ≤ 102 % of raw and folded mints ≥ 99 % and **no single mint** folds < 99 % (`day_is_complete` :953-958, `short_mints` :1000-1010, `MIN_FOLD_PERCENT 99`, `MAX_FOLD_PERCENT 102` :108-117). Settled 2 h after day end (:102). The 1s rung gets verdicts too but the router never extends 1s by them.

## 4.7 1m candle backfill (`crates/st-indexer/src/candle_backfill.rs`)

* Trigger: spawned at boot (`bin/st-indexerd.rs:24194`), default ON, leader-only, one supervised worker retried with backoff 300 s → 3600 s (:2086-2230). Redis run lease `candle_backfill:run` + per-day lease `SET NX PX` (`DAY_LEASE_TTL = 1800 + 600 s`, heartbeat 60 s) — **fails closed without Redis** (:1128-1290, :1500-1560).
* Plan (`prepare_walk` :2362-2496, `plan_days` :677-745, `classify_day` :598-676): every `pulse.trades` day partition within `min(CANDLE_1M_BACKFILL_DAYS, live candles_1m TTL parsed from DDL, default assumption 30)` days (:2807-2832, :852); newest first; reasons `Gap` (no rows, no ledger, below the settled boundary), `Unfinished` (`started`), `StaleSeed` (`done` with `seed_version < 3`), `SourceMoved` (`done` at v3 but `max(max_block_number)` of the trades partition changed), `Adopted` (rows, no ledger row, older than both the oldest `candles_1s` partition and 30 days) (:748-772). Every reason but `Gap` does `ALTER TABLE pulse.candles_1m DROP PARTITION <day>` first (:521-525, :659-664).
* Source and shape (`day_insert_sql` :465-494): `INSERT INTO pulse.candles_1m_backfill_null (cols) SELECT cols FROM candle_history_source_sql((SELECT ... FROM pulse.trades FINAL WHERE toYYYYMMDD(block_time) = day))` through a Null table whose MV (`candle_fold_select_sql(Minute, deployed ord, null table)` → `pulse.candles_1m`) folds ~10 MiB blocks (`INSERT_BLOCK_BYTES`, :203; `staging_ddl` :359-392). Settings: background lane, `max_threads = 1`, `max_execution_time = DAY_INSERT_MAX_SECS = 1800` (the server hard-caps at 1800; the earlier 3600 made 3,678/3,678 attempts die `ExceptionBeforeStart`, 342 days `started`, 0 `done`; :205-225), `min_insert_block_size_bytes 10 MiB`, `do_not_merge_across_partitions_select_final = 1`; `DAY_PAUSE 2 s` (:230). The history source reads the day twice (row pass + per-(mint,hour,pool) contest).
* Writes 1m ONLY, never 1s (module doc :20-40); soundness rests on `argMinState` over a minute equalling the cascade's merged per-second states.
* Double-count avoidance: `started` written before any drop, `done` only after row count read back and the source watermark unchanged (`seed_leased_day` :1776-1916); a watermark move ⇒ `Raced`, day stays `started` and is retried once at the end of the walk (:1932-1968); waits for a foreign day-insert or a tagged repair statement in `system.processes` (:899-960); refuses to read a watermark while any `pulse.trades` INSERT is in flight (30 s of 200 ms polls, :1030-1064). Days the live cascade may still write are never dropped (adoption boundary; a late insert after `done` is folded again by the cascade without FINAL and only caught when the watermark moves, :748-772).
* Trust interplay: a day that trust governs gets `started` + the 210 s propagation wait before its partition is dropped (:1661-1672, :1810-1835); `candle_repair` refuses while `backfill_running()` (:238-256) or the day lease is held.

## 4.8 Main pool (`crates/st-indexer/src/candle_main_pool.rs`, migrations 0126-0128)

* Decided once per LIVE fill at the frame emit sites / writer choke point (`bin/st-indexerd.rs:208`, `:2612-2640`, and every `decide_at_card_door` site `:14382-16703`), stored as `pulse.trades.ohlc_main` (1 Main, 0 Other, 2 Unknown). Rule (`step` :294-378, `step_side` :380-414): sticky main per mint in a RAM `DashMap` (`BOOK_CAP 400_000` mints, pruned after `PRUNE_AGE_SLOTS 216_000` ≈ 1 day; :111-127, :453-545); classes Curve (`pool = ''`), Graduated (registry's migration pool), Market, Side (0121 proven side pool) (:442-450). First fill becomes main (a Market pool only provisionally: Unknown until it holds `CONFIRM_SLOTS 150` ≈ 1 min). Takeovers: Graduated over anything; Curve→first post-migration pool once the card migrated; a live curve over a Market pool; a Market pool ≥ `TAKEOVER_RATIO 2`× deeper (SOL-side reserves; DLMM/Whirlpool/CLMM rows carry no depth and can win only on silence); any pool after the main is silent `STALE_SLOTS 4_500` ≈ 30 min; a Side pool only after silence (`SideStale`), and the market takes the line back on its next fill (`SideYield`). A fill older than `since_slot` never flips the book (:325-333).
* Lanes that never ask the book write 2 (gap heal, catch-up, backfills; chain catch-up uses the read-only `replay_verdict` :799-810, gap heal `holds_line_at` :813-824). Book full ⇒ 2 (Side ⇒ 0). Restart ⇒ empty book, Market-only tokens provisional ~1 min.
* Main-pool change: only `HandoffLedger` (≤8 instants/mint, RAM, :547-600) records the takeover so the bridge does not paper over the discontinuity; **no history is recomputed** on a handoff. Old bars keep the old pool's line, new bars the new one. Rebuilds (repair, backfill) derive the main pool for `ohlc_main = 2` rows per `(mint, toStartOfHour(block_time))` by "stated Main first, then non-dust/non-side/non-Other SOL volume, then pool string", curve never competes, hours with one competing pool stay Unknown (`terminal/mod.rs:1575-1640`, Rust twin `history_verdicts` :975-1035, pinned together by the fold golden). Live rows (1/0) fold exactly as the view folded them; only pre-0126 rows can change, and only off the line.
* Per-pool `?pool=` chart folds with `CANDLE_ELIGIBLE_BASE_SQL` (no main term) and skips the handoff ledger (`candles.rs:312-316`, `http_server.rs:1105-1109`).

## 4.9 Frontend intervals and API mapping (`/home/anand/TrenchersAI/trenchers_fe`)

* Pulse/terminal chart ladder `TV_PULSE_RESOLUTIONS = ["1S","5S","15S","30S","1","3","5","15","30","60","240","360","720","1440"]` (`src/lib/tradingview/pulse-candles.ts:196-211`); day is spelled `1440` so TradingView files it under HOURS (:180-183). Backend accepts `1440` as `D1` (`candles.rs:114`).
* Mapping `tvResolutionToTerminalRes` (:219-244): passes the 13 sub-day strings through, `1H→60`, `4H→240`, `1440|1D|D→1440`, anything else → `"1"`. `terminalResSeconds` mirrors `CandleResolution::seconds` (:247-283).
* URL: `${PULSE_HTTP_URL}/terminal/${mint}/candles?res=&from=&to=[&warm=1][&unit=quote]` (`buildTerminalCandlesUrl` :297-311). Datafeed advertises `supported_resolutions: TV_PULSE_RESOLUTIONS`, `has_seconds`, `seconds_multipliers ["1","5","15","30"]`, `intraday_multipliers ["1","3","5","15","30","60","240","360","720","1440"]` (`src/lib/tradingview/trenchers-datafeed.ts:2938-2947`).
* Opening resolution `DEFAULT_TV_RESOLUTION = "1S"` (:194) adapted through `ADAPTIVE_RESOLUTION_LADDER = ["1S","15S","1","5"]` requiring `MIN_FIRST_PAINT_BARS = 300` (`src/lib/tradingview/adaptive-terminal-resolution.ts:56,115`); `CANON_HISTORY_BARS = 1500`, `MAX_SERVER_CANDLE_BUCKETS = 2000` (`pulse-candles.ts:689,716`). Bot-timeline hover ladder `["1S","5S","15S","30S","1","5","15","60","240","1440"]` (`src/lib/bot-timeline-hover-candles.ts:26-37`). Legacy Birdeye/OHLCV path `TV_SUPPORTED_RESOLUTIONS = ["1","5","15","60","240","1D"]` (`src/lib/tradingview/interval-map.ts:4-11`).
* Live behaviour: 2 s `/candles` resync poll (`POLL_MS_PULSE = 2_000`, `trenchers-datafeed.ts:1908`), client-side fold of `terminal_trade` WS frames into the forming bar (:4764-4768), `CANDLE_CACHE_TTL_MS = 30_000` for the live-head segment (`src/lib/tradingview/candle-window-hit.ts:30`), count mode (`exhausted`) used for scroll-back (:3424-3496), `stitchBarsContinuous` still rewrites `open := prev close` client-side (:1488, :3273, :5053; `pulse-candles.ts:437`). Room frames: only `bar`, `trades`, `stats`, `cohorts` are known (`src/lib/terminal-room.ts:84,340-360`, `src/lib/ws.ts:1085`); **no handler for `live_bars` or `bar_reset` exists anywhere in `src/`** (grep empty).

## 4.10 Risks

RISK: [Prod formula splice inside the served window] `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` is still 1787011200 (2026-08-18, `k8s/frankfurt/apps/st-indexerd.yaml:1039-1040`) although the manifest comment (:1030-1038) and `candles.rs:1047-1062` require it to ADVANCE on every `MODIFY QUERY`; 0101, 0122, 0125 and 0127 have landed since. Inside the 28-day legacy window every day is implicitly trusted (`trusted_run_start` `candles.rs:1332-1345`), so a 1S..30m chart today splices bars whose `open` is the post-fill price (pre-0122) with bars whose `open` is the pre-fill price (0122+) and bars with/without the main-pool term; only re-seeded 1m days carry one formula.

RISK: [Cascade days are unjudgeable until 2026-11-08] `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX = 1_794_096_000` (`terminal/mod.rs:1479`) gates `cascade_floor_unix` (`candle_trust.rs:1080-1090`), so no live-folded 1m day gets a verdict before Nov 8. Until then the 1m rung is extended past 28 days only by ledger `done` days at `seed_version >= 3`, and `SEED_VERSION` was just bumped to 3 (`candle_backfill.rs:161`), which marks the whole year `StaleSeed`; every previously trusted day flips untrusted while it is `started`. Net effect: 4H/6H/12H/1D charts in prod are limited to ~28 days (≤28 daily bars) until the year re-walk finishes, and a day aged 28..30 d is in no window at all (not legacy, not judged, not yet adoptable: `adopt_before` = min(oldest 1s partition, today-30) `candle_backfill.rs:748-772`).

RISK: [Year re-walk cost] Seed version 3 re-seeds ≤365 days: each day = DROP PARTITION + one `pulse.trades FINAL` read of a cold-storage partition (20-30M rows) executed TWICE per day (rows + the (mint,hour,pool) contest in `candle_history_source_sql`, `candle_backfill.rs:465-494`), up to 1800 s each at `max_threads=1`, plus a 210 s trust-propagation wait for every governed day (`:1810-1835`), plus a 2 s pause. That is on the order of days of continuous background load on the 2-CPU ClickHouse, and any day whose watermark moves during the insert is left `started` and rebuilt again.

RISK: [Watermark rule never settles on hot old days] `PlanReason::SourceMoved` rebuilds a `done` day whenever `max(max_block_number)` of its trades partition changes (`candle_backfill.rs:598-676`, `:1066-1070`). Gap heal / catch-up / redrive insert into old days routinely, so a day with recurring late inserts is re-dropped and re-seeded on every run, and while `started` it is untrusted (`candle_trust.rs:225-260`), so charts over it clamp repeatedly.

RISK: [Three dedup identities] The live cascade folds every insert block (no dedup, replays count twice; the verifier tolerates up to 102 % `MAX_FOLD_PERCENT` `candle_trust.rs:117`), the seed/repair use `pulse.trades FINAL` (key `(slot, signature, event_index)`: a fork re-inclusion counts twice, 0.0084 %/day `candle_backfill.rs:414-428`), and the raw chart arm uses `LIMIT 1 BY signature, event_index` without FINAL (`candles.rs:353-362`). The same window can therefore show three different volumes/trade counts depending on the arm, and a trusted day may carry up to 2 % inflated sums.

RISK: [Repair and J4 verify counts only] `compare_counts` (`candle_repair.rs:727-751`) and J4 (`consistency_jobs.rs:298-310`) compare `trades/buys/sells` (J4 also sums), never `open/close`, so a wrong price formula, a wrong `ord`, or a wrong main-pool derivation in a rebuilt day passes verification and earns `repair_verified` trust.

RISK: [1s rung never repaired for formula, never extended] `candles_1s` (30-day TTL) is never re-seeded (backfill writes 1m only, `candle_backfill.rs:20-40`), trust never extends it (`trust_extends_rung` `candles.rs:1352-1354`), and staging runs it at 7 days with a 5-day floor (`k8s/staging/apps/st-indexerd.yaml:461,468`). Sub-minute charts deeper than the floor answer empty by design (`candles.rs:2279-2300`) while the FE advertises `1S..30S` with no depth hint.

RISK: [Aug 18-23 hole] Prod `candles_1m` 20260818..20260823 fold 4.7-12.4 % of trades (`0104:15-20`, `candle_trust.rs:12-18`). Adoption only rebuilds days older than the oldest `candles_1s` partition AND 30 days, so until those days age past the 1s TTL they stay a `TrustedClamp` wall: any chart ending after Aug 24 that asks for earlier history is silently cut at Aug 24 (`served_from` moves; the FE records coverage from it, `http_server.rs:1077-1083`).

RISK: [FE ignores the authoritative live candle] The backend's `live_bars` / `bar_reset` frames (2026-09-29, `rooms.rs:1114-1140`, guard in `room_bars.rs`) have no consumer in `trenchers_fe/src` (only `bar`, `trades`, `stats`, `cohorts` are parsed: `terminal-room.ts:84,340-360`; unknown kinds are `room_unknown_kind`). The chart still folds `terminal_trade` frames in ARRIVAL order (`trenchers-datafeed.ts:4764-4768`) and resyncs every 2 s (:1908), so same-slot fills without a tx-order position open/close differently from the MV (`rooms.rs:430-467`, `terminal/mod.rs:212-279`) and get rewritten on the next poll (visible flicker); late-fill `bar_reset`s never reach the chart; and `stitchBarsContinuous` (:1488, :3273, :5053) re-bridges bars the backend already bridged (`bridge_series`), erasing the handoff discontinuities the `HandoffLedger` deliberately preserves.

RISK: [Quote chart has no guards] `?unit=quote` (`candles.rs:427-478`) prices bars by execution price with no dust rule, no side-pool/main-pool term, no 10x guard and no ring/MV/coalescer; the drained-pool wick class fixed by 0101 for SOL charts can reappear on quote charts, and every request is a raw `pulse.trades` scan under the 2-permit gate.

RISK: [Per-pool chart is uncached, unfloored, unbridged] `?pool=` always runs the raw arm (`http_server.rs:1050-1075`), skips the coalescer (`candles.rs:3255-3300`), has no served-history floor in count mode (`page.rs:163-171`), folds with `CANDLE_ELIGIBLE_BASE_SQL` (so a pool chart of the main pool can differ from the mint chart on the same bars), and skips the handoff ledger when bridging (`http_server.rs:1105-1109`). Up to 32 days of one mint's trades per request, possibly on the cold Blob volume.

RISK: [Trust-extended reads bypass every cache] A trust-vouched read is refused by the ring (`CandleRoute::preferred_arm` `candles.rs:1156-1170`) and by the edge (`candle_edge_policy` condition 7, `http_server.rs:1747-1752`) and its `to` is the live second, so every deep 1D/4H chart open re-reads up to 365 days of `candles_1m` (up to 2000 buckets × 1440 1m rows for 1D; bounded only by the 20M-row/1 GiB/5 s guard) with only the singleflight coalescer to absorb a herd.

RISK: [Ring cap vs hydration] Prod pins `TERMINAL_CANDLE_RING_MB=64` (`k8s/frankfurt/apps/st-indexerd.yaml:1054-1055`) while hydration plans up to `TERMINAL_MAX_ROOMS` (2000) × 2 rungs × 1500 bars × ~80 B ≈ 480 MiB (`ring_hydrate.rs:141,371-433`, `candle_ring.rs:278`), so the boot pass evicts itself (the comment at `candle_ring.rs:259-268` says this is exactly why the default moved to 256); the ring also only fills for hot mints, so hover prefetches and `/terminal/{mint}/open` (`http_server.rs:4251`, bypasses the ring entirely) never benefit.

RISK: [Main pool is RAM-only] `MainPoolBook` and `HandoffLedger` are process memory (`candle_main_pool.rs:453-545,547-600`); every restart writes `ohlc_main = 2` for ~1 minute per Market-only mint (`CONFIRM_SLOTS`), during which all pools draw the line again (the 0126 zig-zag), and pre-restart handoffs are forgotten so the bridge papers over real pool switches. The live rule (depth ×2, 30-min silence, migration events) and the history rule used by every rebuild (per-hour SOL volume, `terminal/mod.rs:1575-1608`) are different rules, so a repaired/re-seeded day of a multi-pool token can draw a different line than the live-folded day did, and a repair then "verifies" (counts unchanged).

RISK: [Verifier and repair load] Each verifier pass reads one whole day of `pulse.trades FINAL` per mint (`raw_day_counts_sql`, ≤600 s, `candle_trust.rs:971-982`) every 30 s while candidates exist, and each repair batch reads the day+neighbours with FINAL up to 3 runs × (3 statements + 4 × 6 verification reads) under 300 s deadlines (`candle_repair.rs:162-184`); combined with the year re-walk this is sustained background pressure on the same instance that serves interactive candle reads under a 5 s deadline.

RISK: [Ledger edge cases] Days claimed `started` beyond the walk horizon (20250910..20250920) are never retried (`candle_backfill.rs:686-700`); a `done`-at-v3 day whose 1m partition later disappears (TTL, manual drop) is skipped forever unless its trades watermark moves (`classify_day` :636-651: `done` + current version + unchanged watermark ⇒ `None` regardless of `has_rows`); adoption and gap seeding are both off whenever the `candles_1s` partition probe fails (:2456-2470).

RISK: [Raw-arm shed is silent] A shed raw scan or an inverted window returns an empty 200 with `count: 0` (`candles.rs:2563-2578`, `:2295-2300`, `http_server.rs:1062-1075` for `?pool=`); the FE treats empty as "no data" and records coverage, so under a chart storm users see blank history rather than an error, and only `st_indexer_candle_reads_total{outcome="shed"}` says why.

---

# Section 5 — Backfill / healing architecture


Source tree: `/home/anand/TrenchersAI/st-wt-chaudit2/crates/st-indexer/src` (worktree of solana-terminal origin/main @ 99a7270df). All `file.rs:LINE` cites below are relative to that directory unless prefixed; migrations are under `/home/anand/TrenchersAI/st-wt-chaudit2/migrations/clickhouse/`. Read-only audit; no cargo, no DB, no kubectl.

Daemon wiring for every job below is one contiguous block in `bin/st-indexerd.rs:23910-24810`; the only HTTP surfaces are `GET /backfill/status` (`http_server.rs:7024` → `seven_day_backfill::backfill_progress()` at :6618), `GET /debug/cohorts/{mint}` (:7018, reads `cohort_backfill::persisted_cohort_wallets` at :1961) and `POST /admin/recompute` (:7027, field-recompute reconciler, not a backfill). **No backfill/heal job is triggerable over HTTP**; all are boot/periodic/queue driven.

---

## 5.0 The shared substrate every job writes through (this is where the double-fold question is decided)

### 5.0.1 `pulse.trades` and its materialized views

| Object | Engine / key | Fires on | Cutover predicate | Cite |
|---|---|---|---|---|
| `pulse.trades` | `ReplacingMergeTree(block_time)`, `PARTITION BY toYYYYMMDD(block_time)`, `ORDER BY (slot, signature, event_index)`; 0092 re-keys to `(mint, slot, signature, event_index)`; TTL 30d (0006 makes it `TO VOLUME 'cold'`, never DELETE per 0022 header) | — | — | `0001_init.sql:102-105`, `0092_trades_mint_ordered.sql:242-244` |
| `trade_rollup_5m_mv` → `trade_rollup_5m` | AggregatingMergeTree `ORDER BY (mint,bucket)`, TTL 30d | every INSERT block | **none** | `0013_trade_rollup.sql:47-69` |
| `candles_1s_mv` → `candles_1s` → `candles_1m_mv` → `candles_1m` | AggregatingMergeTree `(mint,ts)`, TTL 30d (1m widened by 0053) | every INSERT block; cascade | `WHERE isFinite(price_sol) AND price_sol > 0` only | `0009_candles.sql:44-87`, `0015_candles_1m.sql:49-80`, `0024_candle_mv_token_decimals.sql:74-76` |
| `trader_pnl_daily_mv` → `trader_pnl_daily` | AggregatingMergeTree `(mint,trader,day)`, monthly parts, TTL 90d | every INSERT block | `WHERE trader != '' AND block_time >= toDateTime('__TRADER_PNL_CUTOVER__')` | `0019_trader_pnl_rollup.sql:78-106` |
| `mint_daily_mv` → `mint_daily` | AggregatingMergeTree `(mint,day)`, monthly parts, **no TTL** | every INSERT block | `WHERE block_time >= toDateTime64('__MINT_DAILY_CUTOVER__',3,'UTC')` | `0022_mint_daily_rollup.sql:187-244` |
| `trades_recent_mv` → `trades_recent` | ReplacingMergeTree(block_time) `(slot,signature,event_index)`, TTL 3d | every INSERT block | retention predicate `block_time >= now()-3 DAY` (not a cutover, :85-99) | `0093_trades_recent.sql:214-236` |

Cutover placeholders are substituted at boot from `CH_MINT_DAILY_CUTOVER` / `TRADER_PNL_CUTOVER` (`persistence/clickhouse.rs:7657-7785`), default **TOMORROW** on first creation (`0022:104-105`, `0019:31-33`); the deployed MV's stored DDL is the authority afterwards and an env drift is warned and ignored (`persistence/clickhouse.rs:11770-11801`, `mint_daily_backfill.rs:1156-1163`, `trader_pnl_backfill.rs:854`).

**Consequence (load-bearing for everything below):** `sum`/`count` legs in AggregatingMergeTree are additive and never reconciled against the ReplacingMergeTree collapse (`rollup_repair.rs:1-16`, `consistency_jobs.rs:27-33`, `history_heal.rs:20-32`). Any second INSERT of a `(slot,signature,event_index)` key that already exists **and** whose `block_time >= cutover` is folded a second time into `mint_daily`, `trader_pnl_daily`, `trade_rollup_5m`, and (if priced) `candles_1s→1m`, permanently. The ONLY defence is a pre-insert filter in the writer; nothing downstream un-folds.

### 5.0.2 The writer's two lanes and their four filters (`persistence/clickhouse.rs`)

Routing (`:18398-18420`): a `TradeRow` whose partition is `>= OLD_PARTITION_MIN_AGE_DAYS = 2` UTC day-boundaries old (`:1211`, `is_old_partition_ms` `:1653`) goes to the **old-partition lane**; everything newer goes to the **live lane**. Every producer lane (`WriteLane`: Live, PoolPoll, RestartReplay, CatchUp, GapHeal, HistoryWalk, HistoryHeal, SevenDayBackfill, Redrive, Untagged; `writer.rs:449-485`) is routed by row age only, not by producer.

| Filter | Lane | Scope | Probe | Polarity on probe failure | Cite |
|---|---|---|---|---|---|
| In-memory trade-key door | live | keys seen in this process' window; fork re-inclusion at another slot keeps first copy, ledgers both to `pulse.trade_key_breaks` | none | n/a | `:16027-16058` |
| Boot-band filter (ruling R12) | live, only rows inside the `from_slot` resume band | | 3 attempts × 5s, 250ms backoff | **FAIL CLOSED** (rows handed back, frontier regressed, healer replays) | `:2102-2160` |
| Committed-frontier filter | live, only rows with `slot <= flushed_max_slot` and not in boot band (`committed_probe_scope` `:2403-2406`) | `SELECT slot,signature,event_index … WHERE toYYYYMMDD(block_time)=P AND slot IN (…)` + `mint IN` bound when ≤64 mints (`:2350`) | 5s/probe, 12s wall, one retry | **FAIL OPEN**: insert unfiltered, `note_fail_open_cells` → rollup_repair ledger (`:16416-16480`) | flag `CH_LIVE_LANE_DEDUP` default ON (`:2329-2339`) |
| Old-lane preexisting filter (`split_preexisting`) | old-partition lane, sealed single-partition chunk | same SQL, `PREEXISTING_PROBE_SLOTS_PER_QUERY = 5_000` (`:1853`) | `OLD_PROBE_TIMEOUT` 5s (`:1604`), `PREEXISTING_FILTER_MAX_WALL` 15s (`:1863`), one immediate retry | **FAIL OPEN**: `Err(rows)` → inserted unfiltered, cells → `persist_fail_open_cells` (`:1927-1995`, `:4301-4303`) | `TradeRow::PREEXISTING_FILTER = true` (`:7412`), `TransferRow::PREEXISTING_FILTER = false` (`:7458`) |

Important facts the code states about these filters:

* The committed-frontier filter is **inert until this writer's first flush** (`flushed_max_slot == 0` → `"before_first_flush"`, `:16406-16410`) and never covers the live tail above the frontier (`:16396-16397`).
* Fail-open rationale is explicit: "a held loop stops live-queue draining and turns into live-row drops under backpressure, a worse outcome than a temporary double-fold" (`:1860-1863`); and "Failing CLOSED instead … is deliberately NOT done" (`:1962-1970`).
* Measured triggers quoted in code: "20260811 re-inflated from a clean re-seed to 102.16% within 2.5 hours of ordinary walk traffic" (`:1921-1923`); "With the clause the probe failed OPEN on every long chunk (ft-1 2026-09-20 …) and re-admitted exactly the double-fold it exists to end" (`:1950-1954`).
* Known limit (`:2073-2090`): the probe is keyed by the arriving rows' slots, so a fork copy stored at ANOTHER slot is not seen and the canonical copy is inserted as a second row.
* Every trades INSERT (both lanes) carries `insert_deduplication_token = "tb2:<hash-of-all-rows>:<n>"`, `deduplicate_blocks_in_dependent_materialized_views = 1`, deterministic `query_id`, `log_comment` per lane (`:7391-7433`). The token is content-derived over the exact batch (`:7381-7398`), so it protects **exact retries only**; a re-walk that emits the same rows in a different batch composition gets a different token and the MV-dedup setting does nothing.
* Old-lane sizing: `OLD_FLUSH_MIN_ROWS 25_000`, `OLD_FLUSH_MAX_ROWS 150_000`, `OLD_FLUSH_MAX_INSERT_ROWS 50_000`, `OLD_TOTAL_MAX_ROWS 400_000`, `OLD_MAX_TRACKED_PARTITIONS 64`, `OLD_FLUSH_MAX_AGE 300s` (hot) / `OLD_COLD_FLUSH_MAX_AGE 7_200s` past the cold horizon (`CH_TRADES_HOT_DAYS`, clamp 30..180, default 30; `:1271-1280`), `OLD_PARTS_GUARD_MAX 1_500` active parts, insert backoff 300s→6h, `OLD_INSERT_TIMEOUT 120s`, `OLD_SEALED_MAX_FAILS 10` then the chunk is shed to `pulse.shed_ranges` (0020) (`:1211-1632`). `OLD_LANE_DEFER_SATURATION 0.8` (`:3265`) is published as `OldPartsGate` so gap heal defers its block walk while any old partition is backed off (`:3232-3242`).
* After a committed old-lane chunk in a **pre-cutover** partition, the same NOVEL chunk is folded into `pulse.mint_daily` through the Null staging table with token `fold:<chunk token>` (`mint_daily_fold.rs:1-70`, `persistence/clickhouse.rs:3183-3225`); a fail-open chunk is **not** folded, its cells go to the repair ledger.

Net: the writer, not the jobs, decides duplication safety, and both steady-state filters are fail-open. Section 5.9 quantifies what that means per job.

---

## 5.1 Per-mint full-history trade backfill — `trade_backfill.rs` (20,167 lines) + `backfill.rs`, `history_venues.rs`, `retry_budget.rs`/`rate_window.rs`

* **Trigger.** Boot, **not deferred** (`bin/st-indexerd.rs:24700`, "stays in place"); a 30s sweep worker (`TradeBackfillConfig::default` cadence 30s, `trade_backfill.rs:486-497`). Enabled by `TRADE_BACKFILL_ENABLED` (default ON; only `0/false` disables, `:504-506`, `:11508`). Inert without `CLICKHOUSE_URL` + a ClickHouse writer + an RPC url (`:11536-11548`). Work intake: registry hooks `backfill::request_trade_backfill(mint)` (`backfill.rs:299`; callers `registry/mod.rs:10849,15856,15959`, `shed_redrive.rs:515`, `quarantine_replay.rs:734`, `seven_day_backfill.rs:2346`, `bin/st-indexerd.rs:28497`) plus the visible-window sweep (`VISIBLE_PER_COL 120`, `:155`) and the "legacy Redis SPOP intake" (`:11524-11528`). The deterministic served-page scheduler exists but is fused off: `DETERMINISTIC_SCHEDULER_WRITER_RESERVATION_READY: bool = false` (`:450`, `:577`); `TRADE_BACKFILL_DETERMINISTIC_SCHEDULER_ENABLED` is ignored until that constant flips.
* **Source of truth.** Helius `getSignaturesForAddress` pages (30/mint per sweep, `max_sig_pages`) and batched `getTransactionsForAddress` (`MAX_ADDRESS_TX_PAGE 1_000`, 10 credits/100 tx, `:258-270`; per-signature `getTransaction` for slices `< ADDRESS_TX_MIN_SLICE 10`); paced `MIN_INTERVAL 120ms`, `RPC_TIMEOUT 8s` (`:196-198`), via the shared `backfill::global_limiter` (`DEFAULT_HELIUS_RPS 140`, `backfill.rs:55`) and `meter_helius_rpc`. Throughput knobs are RAM-tiered: `tx_budget_per_sweep 60` (`TRADE_BACKFILL_TX_BUDGET`, ceiling `TX_BUDGET_AUTO_CEILING 96`), `max_inflight 3`, `max_sig_pages 30` (`:461-497`, `:361`). Decoding: pump.fun/PumpSwap extractors + `history_venues::run_hook` for Orca/DLMM/CLMM (`:8188`, `history_venues.rs:1-60`). Block-time SOL/USD from one lazy pool (`bin/st-indexerd.rs:24653-24656`). ClickHouse reads: `pulse.mint_daily` rollup (coverage/anchor probes via `ch_bounds`), raw `pulse.trades` fallbacks under `ch_mem_guard` (`DEFAULT_CH_QUERY_MEM_BYTES 2 GB`, `DEFAULT_CH_QUERY_MAX_SECS 60`, `:1342-1389`), persisted-key read-back (`PERSISTED_KEY_CHUNK 256`, 128 MiB, 5s, `:7895-7904`). ATH seed reads `pulse.mint_price_summary`/`candles_1s`/raw trades under a Redis-charged daily budget (`DEFAULT_ATH_RAW_BUDGET_PER_DAY 8_000`, `ATH_RAW_MAX_ROWS 50M`, `ATH_RAW_MAX_BYTES 2 GiB`, `:2921-3059`; fails closed until Redis connects, `bin/st-indexerd.rs:24221-24225`).
* **How it writes.** Never a direct INSERT: every decoded row is a `WriterEvent::Trade` with `lane = WriteLane::HistoryWalk` (17 sites, e.g. `:9166,9271`) sent through `ch_tx` with `WRITER_SEND_TIMEOUT 2s`; on channel refusal the whole signature batch is retained and retried after `SIGNATURE_RETRY_SECS 30` (`:9476-9486`), never dropped. Coverage is written as `WriterEvent::CoverageDurable` only after the persisted-key read-back confirms the rows landed (`:7860-7910`, `WRITER_FLUSH_TIMEOUT 30s`). Registry side effects: `set_cumulative_counters` raise-only rebuild, window re-prime, guarded price bootstrap (`:20-60`); **never** `handle_trade` (`:48-52`). Transfers derived from the same walk go out as `TransferSource::Genesis`.
* **Duplicate avoidance.** None in this module for the raw table: it relies on (a) the ReplacingMergeTree key (`:44-48`) and (b) the writer's filters (§5.0.2). Rows older than 2 days hit `split_preexisting` (fail-open, 15s wall); rows from the last 2 days hit the committed-frontier filter (fail-open, inert before first flush). The walk's own persisted-key probe is used to *confirm coverage*, not to filter inserts.
* **Guards.** `PENDING_WORK_CAP 2_048`, `COVERAGE_WORK_CAP 1_024`, `AWAITING_TRADE_ROWS_HIGH_WATERMARK 25_000` rows in flight (`:158-256`); `SETTLED_TTL_SECS 86_400`; rebuild/probe failure cooldowns 300s→6h / 300s→2h (`:221-240`); `MAX_SIG_FAILS 3`. No Redis lease; single instance implied by leader election. Old-lane deferral via `OldPartsGate` is the gap healer's, not this lane's.
* **Known problems in code.** "This does not close the race with a concurrent live row that is accepted but not yet committed. The full writer reservation protocol remains the activation blocker for that race" (`:75-77`). "`SPOP` has a known crash window between removal and in-memory ownership" (`:11525-11527`). Exec-fee inflation observer: "a non-identical block inflates the SUM/COUNT legs here" (`:4559`), "raise-only, so on a caught-up card … leaves any inflated" (`:4937`).
* **Metrics.** `record_ch_dedup_probe_failures`, `record_ch_raw_read`, `record_helius_credits`, `record_ath_seed/raw_read/ledger_failure`, `record_coverage_probe_backoff`, `record_trade_backfill_queue_evictions`, `set_trade_backfill_queue_state`, `record_exec_fee_rebuild_raised`, `note_history_rebuild`, `record_lane_enabled("trade_backfill")`.

### 5.1.1 History heal lane — `history_heal.rs` (513 lines), runs inside the trade-backfill worker
* **Trigger.** Extra lane of the same worker; one-shot per `HEAL_ID = "2026-07-usdq-damm"` (`:75`) gated by Redis keys `heal:<id>:{seeded,pending,cursor,done}` (`:44-58`); `HISTORY_HEAL_ENABLED=0` disables, `HEAL_MAX_MINTS`, `HEAL_TX_PER_SWEEP`, `HEAL_MINTS_INFLIGHT` (`:100-133`); `HEAL_MAX_CHUNKS_PER_TICK 1` (`:146`); lane off without Redis (`trade_backfill.rs:11296-11303`).
* **Writes.** `WriterEvent::Trade` with `lane = HistoryHeal` (`trade_backfill.rs:11410`).
* **Duplicate avoidance.** Signature-level gate `should_insert`/`mv_contributed` (`:207-221`): a decoded row is re-emitted iff **no** stored copy of its key has non-zero reserves (i.e. never contributed to the candle MV). Reads `existing_keys_sql` **without FINAL** on purpose (`:236-247`).
  * RISK: history_heal's gate reasons only about the candle MV (`history_heal.rs:20-32,207-213`): a zero-reserve placeholder key that already folded into `trade_rollup_5m`/`mint_daily`/`trader_pnl_daily` (none has a price filter) is re-emitted as a "shadow" row and would fold again there; in practice the writer's key-only old-lane probe drops any existing key (`persistence/clickhouse.rs:2073-2100`), so for partitions ≥2 days old the heal's intended shadow re-write can never land either — the two filters contradict each other and the heal silently no-ops on exactly the placeholder class it was built for.

### 5.1.2 Shed re-drive — `shed_redrive.rs` (drives ranges back through 5.1)
Boot, deferred; `ST_SHED_REDRIVE` default ON, cadence `ST_SHED_REDRIVE_CADENCE_SECS` default 1h (`:21`, `:359-370`); reads open `pulse.shed_ranges` rows (0020) for `trades` only (`:238`), resolves every mint in the range (`MAX_RANGE_MINTS 1_024`) and calls `request_trade_backfill` (`:515`); verifies with a `TradeFlush` barrier + recount but **never** marks `recovered = 1` (`:53-75`); release cooldown 21_600s, undrivable cooldown 86_400s (`:278-283`). Checks the sink exists before claiming (`:498-503`). Rows re-driven ride the HistoryWalk lane and its filters.

### 5.1.3 Chain catch-up — `chain_catchup.rs` (interaction only)
Per-visible-mint `getSignaturesForAddress{until: last_signature}` walk; **does** feed `registry.handle_trade` and writes `WriterEvent::Trade` with `lane = CatchUp` (`:15-19`, `:1094-1096`); env `CATCHUP_*` (14 knobs). Rows past the cold horizon are dropped and their mint enqueued to the trade backfill (`note_horizon_drop`, `shed_redrive.rs:15-20`). Its rows are subject to the same writer filters; being cursor-advanced "at SEND time", a refused row is a permanent hole (`persistence/clickhouse.rs:2318-2320`).

---

## 5.2 Global slot-gap healer — `gap_heal.rs` (12,339) + `gap_queue.rs` (2,548) + `deploy_audit.rs` + `restart_gap.rs`

* **Trigger.** Boot, deferred (`bin/st-indexerd.rs:24730-24768`); sweep every `GAP_HEAL_CADENCE_SECS` (default 30s); `GAP_HEAL_ENABLED` default ON; runs only with `CLICKHOUSE_URL` + writer + read client + a **paid** RPC url (`gap_heal_will_run`, `:7217-7225`). Env: `GAP_HEAL_SMALL_MAX_SLOTS 1_500`, `GAP_HEAL_BLOCK_BUDGET 40` blocks/sweep, `GAP_HEAL_MIN_GAP_SLOTS 30`, `GAP_HEAL_MAX_REGRESSION_SLOTS 50_000`, `GAP_HEAL_QUEUE` default ON, `GAP_HEAL_WALK_PROBE` default ON, `GAP_QUEUE_WALK_CONCURRENCY 4` (1..16), `GAP_QUEUE_WALK_BATCH 64`, `GAP_QUEUE_WALK_SLICE_SECS 20`, `GAP_QUEUE_REPLAY_MAX_AGE_SLOTS 150_000` (~16.7h) (`:224-330`, `gap_queue.rs:84-117`). Queue storage is `pulse.ingest_breaks` rows of kind gap_queue, `QUEUE_CAP 20_000`, chunks `HEAL_CHUNK_SLOTS` (≤1,500), retry 120s→30min, `SCAN_CHUNK_SLOTS 500_000`, `GAP_QUEUE_BACKFILL_SCAN=1` one-shot hole scan (`gap_queue.rs:1-70`). Producers: `fresh_gap`, `loss_floor`, `stream_reset`, `restart_gap`, `legacy_cursor`, `backfill_scan` (`gap_queue.rs:56-64`); targeted re-ingest queue `TARGETED_CAP 256`, width ≤ `COMMITTED_BAND_MAX_SLOTS 5_000` (`:3651`, `:3729-3760`, `persistence/clickhouse.rs:2535`) fed by J7 (`recount.rs:874`) and restart gaps (`restart_gap.rs:391`).
* **Source of truth.** Small/young ranges: secondary Yellowstone/LaserStream `from_slot` replay at `processed` commitment, `REPLAY_MAX 120s` (`:135`); older or thrice-failed ranges: Helius `getBlocks`/`getBlock` walk, `MIN_INTERVAL 120ms`, `RPC_TIMEOUT 8s`, `MAX_BLOCK_FAILS 3`, `HOLE_RETRY_MAX_SLOTS 5_000`, `LIVE_WALK_SLOT_WINDOW 650_000` (`:123-217`). Reads `pulse.watermark` row 1 (0003/0048) and `committed_trade_keys` from `pulse.trades`.
* **How it writes.** `WriterEvent::Trade` (`lane = GapHeal`) and `WriterEvent::Transfer` (`TransferSource::GapHeal`) only; "The registry is NEVER fed through `handle_trade`" (`:38-42`); counters via the raise-only rebuild (`REBUILD_BUDGET_PER_SWEEP 10`, `REBUILD_WALL_BUDGET 15s`, breaker after `REBUILD_FAIL_LIMIT 3`, `:138-193`). Watermark rows via `WriterEvent::Watermark` every `WATERMARK_INTERVAL 10s` (`:130`). Whole-slot atomic enqueue into the writer channel: a slot larger than remaining capacity is refused entirely "delivering it in parts would double-fold the candle MVs" (`:4974`, `:8055-8060`).
* **Duplicate avoidance.** Three replay lanes (`:3796-3810`): `Live` (send-as-you-go, no probe; used only by the legacy single-cursor small-gap path `replay_small_gap`, `:4627`), `ProbeFiltered` (ruling R12: buffered, diffed against `committed_trade_keys` for the band, novel-only, **fail CLOSED**; used by the queue's replay chunks `:6670` and targeted re-ingest `:4202`), `CountOnly` (J7). Block walk: `walk_probe` (`:5323-5345`) fetches committed keys for the batch (band ≤5,000 slots) and **fails CLOSED** ("NOT walking this batch … GAP_HEAL_WALK_PROBE=0 restores the unfiltered walk"); a failed targeted replay is requeued, never block-walked ("that lane inserts unfiltered, ruling R12", `:4235-4256`). Beyond that the rows still pass the writer's own fail-open filters.
* **Guards.** Watermark advances only by sub-threshold deltas, a completed heal bound, or when a hole is captured as a persisted cursor (`:63-77`); `max_regression_slots 50_000`; `OldPartsGate` defers the walk while any old partition is backed off (`persistence/clickhouse.rs:3232-3242`); `TOUCHED_CAP 4_096`, `PARK_CAP 64`, `REPLAY_PENDING_SLOTS_CAP 64`; force-heal band capped at the boot band ceiling (`:5645-5660`). `deploy_audit::discarded_slot_lo()` (`deploy_audit.rs`, used at `bin/st-indexerd.rs:9094,27064`) writes one `deploy_discard` `pulse.ingest_breaks` row per dying pod (~12k rows/rollover per runbook, `deploy_audit.rs:12-13`).
* **Known problems in code.** "replaying it would re-insert committed rows through the live lane ABOVE the ceiling, which is precisely where the R12 probe stops running. That is the double-fold, not a heal" (`:5654-5658`). "PumpSwap rows … below [the cutover] … differs from live's kept-position key when live dropped an earlier fill (a residual pre-cutover mismatch)" (`:52-60`). Queue rationale quotes F-044/F-058/F-059/F-068: row 1 sat 7.7M slots behind for weeks; 81 holes / 27,590 slots unhealed since 2026-08-28 (`gap_queue.rs:5-14`).
* **Metrics.** `record_heal_inserted`, `record_gap_walk_preexisting`, `record_gap_walk_probe_failure`, `record_gap_queue_{enqueued,refused,result,persist_failure,stream_jump}`, `set_gap_queue_depth`, `record_watermark_absorb_refused`, `record_watermark_loss_floor`, `record_restart_gap`, `record_gap_heal_rebuild_failures`, `set_gap_heal_rebuild_breaker_open`, `set_gap_heal_touched_mints`, `record_gap_heal_lossy_suppressed`, `record_gap_replay_block_time`.

---

## 5.3 Launch-cohort backfill — `cohort_backfill.rs` (8,870)
* **Trigger.** Boot (`bin/st-indexerd.rs:24524`), `SWEEP_INTERVAL 30s` (`:60`) over the visible window (`VISIBLE_PER_COL 120`); no enable flag, inert without `CLICKHOUSE_URL` or an RPC url (`:24-27`). Push intake via `backfill::request_backfill` (`backfill.rs:225`; channel cap 8,192, 4..32 workers, `:59-65`).
* **Reads.** `pulse.cohorts` (permanent row read FIRST), `pulse.creates`, `pulse.trades` (`min(slot)` anchor `:1787`, in-window buyers `:1014-1038`, bundle scan `BUNDLE_SCAN_MAX_SPAN_SLOTS 27_000`, `BUNDLE_SCAN_MAX_SECS 15`, backoff 1800s `:119-129`), `pulse.trades_unpriced`, `pulse.transfers` (`:1214`); RPC fallback `getSignaturesForAddress`/`getTransaction` (`MAX_SIG_PAGES 30`, `BUDGET_PER_SWEEP 40`, `ANCHOR_BUDGET_PER_SWEEP 5`, `MIN_INTERVAL 120ms`).
* **Writes.** Only `WriterEvent::Cohort` (9 sites) into `pulse.cohorts` (ReplacingMergeTree) via `ch_tx`; registry `refresh_cohorts`. **Never writes `pulse.trades`**, so no MV double-fold exposure; a re-anchor replaces the cohort row wholesale.
* **Guards.** Genesis-miss backoff 600s→86_400s, `GENESIS_MISS_MAX_ATTEMPTS 6`, memo caps 50_000/65_536/16_384 (`:1645-3386`), `CH_MISS_TTL 1_800s`. Reads carry `ch_mem_guard`.
* **Metrics.** `record_ch_raw_read`, `record_helius_credits`, `record_holder_snapshot_hydrate`. (Its raw-trades bundle scan is the dominant Blob read cost per the storage review; that is a cost finding for the read-path section, not a correctness defect here.)

## 5.4 Seven-day launchpad backfill — `seven_day_backfill.rs` (6,229)
* **Trigger.** One-shot at boot, deferred, only when `BACKFILL_7D=1` (`:883-898`); `BACKFILL_7D_DAYS 7`, `_MAX_PAGES 5000`, `_RPS 80`, `_CONCURRENCY 16`, `_SHARDS 1..16`, `_VERIFY`, `_TO_GENESIS`, `_PROGRAMS` allowlist; Redis cursors per program/shard (`kv_set` `:1876`, deleted on completion `:1169,1486,2140`); progress at `GET /backfill/status`.
* **Source.** Helius `getSignaturesForAddress` per launchpad program (pump.fun excluded) + `getTransaction` bursts, shared `global_limiter` + a dedicated limiter (`:60-77`).
* **Writes.** `WriterEvent::Create`, `Graduate`, and `Trade` with `lane = SevenDayBackfill` (`:2555-2557`, `:3147-3149`) **and** `registry.handle_trade` (`push_trade`, `:2528`), i.e. the SAME registry path as live. Discovered births also fan out to `request_backfill`/`request_trade_backfill` (`:2340-2346`).
* **Duplicate avoidance.** None in-module for ClickHouse ("ClickHouse write dedups on its ReplacingMergeTree key", `:1750`); the writer's filters apply (rows 0-2 days old → live lane committed filter; 2-7 days old → old lane). In-RAM counters are **not** deduplicated: "the raw DBC 7-day walk (and a gap replay) can each replay the SAME create tx's embedded dev-buy through `handle_trade`; ClickHouse dedups the row, but the in-RAM card counters do not, and the raise-only rebuild can't lower them" (`:2603-2612`; observed-only counter `backfill_devbuy_dupe`, `:2705-2708`).
* **Metrics.** None of its own (only the shared Helius meters via `backfill.rs`).

## 5.5 StonkFun one-off — `stonkfun_backfill.rs` (976); quote-asset gate — `quote_asset_backfill.rs` (978)
* **StonkFun.** Boot (`bin/st-indexerd.rs:24512`); two paged `getProgramAccountsV2` scans (`PAGE_LIMIT 5_000`, `MAX_PAGES 20`, `RPC_TIMEOUT 30s`, `:131-134`); seeds `handle_create_with_anchor(anchored=false)` only for mints ClickHouse has never recorded (create or card), probed in `DURABLE_CHUNK 1_000` with `CONFIRM_ATTEMPTS 6 × 20s`; runs once per Redis ledger `stonkfun_backfill:v2:done`; inert without RPC, with `ST_PAID_RPC=off`, or `STONKFUN_BACKFILL_ENABLED=0` (`bin/st-indexerd.rs:24499-24511`). Known damage quoted in header: v1 re-ran every boot and wrote 299,318 synthetic `pulse.token_card` rows for 110,782 mints on five boots; 48,254 StonkFun cards' latest version is the estimate, 22,817 of which had an anchored real birth in an older version (`:44-52`). Writes `pulse.creates`/`token_card` via the registry hooks; never `pulse.trades`. No TODO/FIXME markers.
* **Quote-asset backfill.** Not a job: a gate (`QUOTE_ASSET_BACKFILL_MODE` = `primary_pool` default | `skip`) applied by the trade backfill/catch-up so an adopted quote asset's walked fills are written only from its admitted primary pool; the walk HOLDS (no RPC) until `quote_leg::last_primary` answers; gap heal refuses the fill and records a lossy hole (`:1-45`). Pool-walk budget `DEFAULT_POOL_WALK_CREDITS_PER_DAY 30_000` (`:248`). Metric `inc_quote_asset_backfill`.

---

## 5.6 Transfers — `transfers_backfill.rs`, `transfers_live.rs`, `hot_transfers.rs`, `transfers.rs` (+ 0117/0118)

`pulse.transfers` = `ReplacingMergeTree(block_time)`, daily partitions, `ORDER BY (mint, slot, signature, event_index)`, TTL 30d DELETE (`0004_transfers_snapshots_links.sql:116-119`). **No materialized view hangs off it** (none in the MV inventory of §5.0.1), so re-inserts cost merge work and un-`FINAL` overcounts only, never a permanent fold. 0117 adds `source LowCardinality(String) DEFAULT ''` with values `gap_heal|genesis|hot_walk|stream_a|stream_t|backfill` (`0117_transfers_source.sql:20-24`, `writer.rs:1613-1629`); "The tag never changes which rows exist". The writer routes `TransferRow` by age like trades but with `PREEXISTING_FILTER = false` (`persistence/clickhouse.rs:7458`): no probe, dedup is the key alone.

* **`transfers_live`** — boot (`bin/st-indexerd.rs:26278`), `TRANSFER_STREAM_ENABLED`, extra LaserStream connection (Token/Token-2022 programs minus every venue stream A subscribes), plus the stream-A arm in the live handler (`:9834,13796`); `PENDING_ROWS_CAP 100_000`, `BLOCK_TIME_HOLD_SLOTS 300`, `STREAM_T_STALL 60s`, `COVERAGE_CAP 50_000` (`:162-182`). No RPC.
* **`hot_transfers`** — boot, deferred (`bin/st-indexerd.rs:24540-24546`), `HOT_TRANSFERS_ENABLED` default ON, `HOT_TRANSFERS_PAGES_PER_TICK 2` × `TICK 30s` × 10 credits = "at most 57,600 credits a day" (`:148-159`), `MAX_TX_PER_MINT_DEFAULT 1_000`, `SETTLE_LAG_SLOTS 150`, launch-era only for the hot set (120/col, 60 non-pump), `getTransactionsForAddress` on the mint; inert without a paid RPC.
* **`transfers_backfill`** — boot, deferred (`bin/st-indexerd.rs:24555-24561`); inert until an operator arms `TRANSFERS_BACKFILL_FROM/TO` (+ `_ENABLED`, `_SCOPE` dbc|traded, `_CREDITS_PER_HOUR` default 60_000 min 3_600, `_MAX_TX_PER_MINT 2_000`, `_MIN_TRADES 100`, `_REWALK_SECS 21_600`); `TICK 10s`, `CREDITS_PER_PAGE 10`, `MAX_PAGE_FAILURES 3`, `WORKLIST_BATCH 200`, `MAX_REFILLS_PER_TICK 5` (`:117-152`). Reads `pulse.creates` in `(create_slot, mint)` order; era = `[create, min(grad, create+27_000)]`; derivation is `transfers_live::derive_live` so keys match the other producers (`:26-37`). Cursor (`pulse.transfers_backfill_cursor`, keyed `lane = "<scope>:<from>:<to>"`) advances only over mints whose rows are **proven present by a key probe** (`VERIFY_BATCH 100`, `unproven`/`to_write` queues `:725-760`; `0118:16-21`), capped mints go to `pulse.transfers_backfill_capped` and are resumed before `done=1` (`0118:41-50`). Cost model in header: `dbc` scope ≈ 0.59M pages ≈ 5.9M credits (~$29) (`:45-56`).
* **Migration numbering.** Two files share prefix `0117`: `0117_transfers_source.sql` is boot-applied (warn-and-continue; `st_indexer_ch_schema_ok{migration="transfers_source"}`), `0117_replay_days.sql` is a **manual, lab-only** `bots.replay_days` DDL registered in the manual list (`persistence/clickhouse.rs:21799`) and never applied by st-indexerd (`0117_replay_days.sql:5-16`); it has no bearing on `pulse.transfers`. The runner is `include_str!` per file, not numeric-version ordered (`persistence/clickhouse.rs:5689-5753`), so the duplicate prefix cannot crash-loop; it is only a naming hazard for hand-applied DDL.
* **Metrics.** `record_helius_credits`, `record_lane_enabled`, `record_stream_bytes`, `set_stream_enabled`.

---

## 5.7 Rollup seeds and repair — `mint_daily_backfill.rs`, `mint_daily_fold.rs`, `rollup_repair.rs`, `trader_pnl_backfill.rs`, `mint_price_summary_backfill.rs`

### 5.7.1 `mint_daily_backfill.rs` (2,519) — one-shot seed of `pulse.mint_daily` for days < cutover
* **Trigger.** Boot, **not deferred** (`bin/st-indexerd.rs:24137`); `CH_MINT_DAILY_BACKFILL=1` + `CH_MINT_DAILY_MV=1` + `CLICKHOUSE_URL`; refuses on `CH_READ_ONLY`; refuses until the cutover day has begun (`:1164-1173`); the boundary is read back from the deployed MV DDL, env drift only warned (`:1150-1163`). `provision_staging_at_boot` provisions the Null staging pair whenever the MV is on (`bin/st-indexerd.rs:24145`).
* **Mechanism.** Per daily partition, NEWEST first: `INSERT INTO pulse.mint_daily_backfill_null SELECT … FROM trades FINAL WHERE toYYYYMMDD(block_time)={day}` (`:436`), single-threaded, `INSERT_BLOCK_BYTES 10 MiB`, `DAY_INSERT_MAX_SECS 1_800` (`:174-187`); the staging MV `pulse.mint_daily_backfill_mv` (same body as the live MV without the cutover WHERE, `:360`) folds it. Ledger `pulse.mint_daily_backfill_ledger` (`:390-407`), written only after `insert_produced_rows` proves rows exist. A ledger-less day with rows, or `CH_MINT_DAILY_REBUILD_DAYS` (≤ `REBUILD_DAYS_MAX 62`), is healed by `ALTER TABLE pulse.mint_daily DELETE WHERE day = …` with `mutations_sync` then re-insert (`:463`), ledger marker retracted first (`:494`). Parts guard `DEFAULT_MAX_PARTS 1000` per partition (`CH_MINT_DAILY_BACKFILL_MAX_PARTS`), `DRAIN_MAX_WAIT 30 min` polling 30s, `DEFAULT_PAUSE_SECS 30` between days, `MAX_CONSECUTIVE_DAY_FAILURES 5` (a failed day is skipped, not fatal) (`:159-195`). `backfill_running()` (`:218`) fences the write-time fold and rollup_repair.
* **Duplicates.** Reads `FINAL` so raw duplicates cannot double-count (`:26-30`); single-writer per time range by the cutover split. Metrics `record_backfill_abort`, `record_mint_daily_backlog`, `set_backfill_days_pending`.

### 5.7.2 `mint_daily_fold.rs` (813) — write-time fold of NOVEL pre-cutover old-lane chunks
Called from the old lane's committed arms (`persistence/clickhouse.rs:3183-3225`); active with `CH_MINT_DAILY_MV=1`, staging provisioned, not read-only, unless `CH_MINT_DAILY_WRITE_FOLD=0` (`:97-104`). Folds only the probe's NOVEL sealed chunk, token `fold:<chunk token>` + MV dedup setting, `FOLD_INSERT_ATTEMPTS 3`, `FOLD_INSERT_TIMEOUT 60s`; a fail-open chunk, a fold failure, `backfill_running`, or missing staging hands every `(mint, day)` cell to `rollup_repair::note_unfolded_cells` (`:40-70`). Auto-ledger of a brand-new unledgered day only if the day holds ≤ `AUTO_LEDGER_MAX_ROWS 1_000_000` physical rows and `sum(trades)` equals the `FINAL` count (`:73-84`, `:485-520`); fails closed in every direction. Why it exists (measured, `:14-21`): "ONE novel row in one old day sent EVERY mint's counter rebuild back to the raw `pulse.trades` scan"; "ft-1 2026-09-19: five times in five hours". Metric `record_mint_daily_auto_ledger`.

### 5.7.3 `rollup_repair.rs` (2,342) — per-(mint, day) verify-and-rewrite backstop (TRE-4220)
* **Trigger.** Boot (`bin/st-indexerd.rs:24163`, started after the day backfill on purpose); one worker, `WORKER_TICK 5s`, `CELLS_PER_PASS 32`; inputs: fail-open cells from both writer lanes, unfolded chunks, settled walks/heals, and `CH_MINT_DAILY_REPAIR_MINTS` at boot (≤ `OPERATOR_MINTS_MAX 512` × `OPERATOR_DAYS_PER_MINT_MAX 64`); rate `CH_MINT_DAILY_REPAIR_PER_HOUR` default 60 (max 10_000); mirror-only on a `CH_READ_ONLY` borrower (`BORROWER_REFRESH 60s`) (`:154-222`). Durable ledger = migration 0094.
* **Mechanism.** Snapshot-consistent verification bracketed by the `InsertFence` every trades insert holds (`:632-701`, `verify_fenced` `:1549`; taint `INSERT_TAINT_SECS 300` after any ambiguous insert; `VERIFY_MAX_SECS 30`). Rewrite = `DELETE FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) SETTINGS lightweight_deletes_sync = 2` (`:338-339`) then `INSERT INTO pulse.mint_daily SELECT <states> FROM (… FROM pulse.trades WHERE mint=? AND toYYYYMMDD(block_time)=? ORDER BY slot,signature,event_index LIMIT 1 BY signature,event_index)` with **no slot bound** (`:360-400`), `REPAIR_MAX_SECS 120`, `insert_deduplicate=1` + per-run token (`:1445-1456`), `REPAIR_RUNS 3`, post-verify `4 × 500ms`. A distrusted mint's rollup reads fall back to the raw scan until a verification agrees (`:24-40`).
* **Stated limits.** "An insert that straddles the DELETE..INSERT window can still be counted twice; that is what property 2 is for" (`:88-92`). Ledger `LEDGER_CAP 65_536` with an overflow metric (`record_rollup_repair_ledger_overflow`), `COOLDOWN_CAP 4_096`, `CELL_COOLDOWN_SECS 3_600`, `ROUTINE_MAX_ATTEMPTS 6`. It repairs **only `pulse.mint_daily`**; there is no equivalent for `trade_rollup_5m` or `trader_pnl_daily`, and candles are the candle-repair agent's domain.
* **Metrics.** `record_rollup_repair`, `record_rollup_distrust_fallback`, `record_rollup_shadow`, `set_rollup_repair_ledger_gauges`, `record_rollup_repair_ledger_overflow`.

### 5.7.4 `trader_pnl_backfill.rs` (1,755) — one-shot seed of `pulse.trader_pnl_daily`
Boot, deferred; `TRADER_PNL_BACKFILL=1` + `TRADER_PNL_MV=1` + `CLICKHOUSE_URL`; refuses before the cutover passes; identical Null-staging/ledger/`ALTER DELETE`/parts-guard pattern to 5.7.1 (`:1-70`; constants `:128-170`: `DAY_INSERT_MAX_SECS 1800`, `DEFAULT_MAX_PARTS 1000`, `REBUILD_DAYS_MAX 62`, `MAX_CONSECUTIVE_DAY_FAILURES 5`), oldest-first, `TRADER_PNL_REBUILD_DAYS` for rebuilds. `provision_ledger_at_boot` creates `pulse.trader_pnl_backfill_ledger` whenever the MV is on because a never-backfilled prod answered Code 60 on every classify probe (2026-09-20) (`bin/st-indexerd.rs:24146-24152`). **No write-time fold equivalent to 5.7.2 exists for this rollup**: a history writer landing a pre-cutover row after the seed leaves `trader_pnl_daily` short for that day with no repair path except a manual `TRADER_PNL_REBUILD_DAYS` boot.

### 5.7.5 `mint_price_summary_backfill.rs` (481)
Boot, deferred; `CH_MINT_PRICE_SUMMARY_BACKFILL=1`; direct `INSERT INTO pulse.mint_price_summary SELECT …` per `candles_1s` day partition, oldest first, `DAY_INSERT_MAX_SECS 1800`, 2 GB memory cap, `DAY_PAUSE 2s` (`:76-93`). No ledger, no staging: legs are max/min so re-folds are idempotent (`:10-16`). Also the documented repair after partition-level candle ops that bypass MVs (`:33-38`). Metrics `record_backfill_abort`, `set_backfill_days_pending`.

---

## 5.8 Consistency, replay and card repairs

### 5.8.1 Slot ledger + J1 slot audit — `slot_ledger.rs` (6,234)
`ST_SLOT_LEDGER` default ON (counting; `note_expected_row`/`note_dust_drop`/`note_ingest_source` hooks, 17+ call sites), `ST_SLOT_AUDIT` default ON (judging) (`bin/st-indexerd.rs:23910-23925`). Seals a slot `SEAL_LAG_SLOTS 64` after BlockMeta, flushes `WriterEvent::SlotExpected` every 5s into `pulse.slot_expected` (0043) (`:287-396`, `:2066`). J1 every `AUDIT_INTERVAL 300s` compares expected vs landed over a settled span ≤ `AUDIT_MAX_SPAN_SLOTS 4_000` (settle 300s, 256 MiB/30s query guard, `:420-464`) on the BACKGROUND lane and writes `pulse.ingest_breaks` rows for shortfalls (`MAX_SHORTFALL_SLOTS 4_096`, `REJUDGE_MAX_BREAKS 4_000`). **J1 records; it does not re-ingest** — the only callers of `enqueue_targeted_reingest` are J7 (`recount.rs:874`) and the restart gap (`restart_gap.rs:391`); `gap_queue::enqueue_all` is called only from inside gap_heal (`gap_heal.rs:7404`). Writes nothing to `pulse.trades`. Metrics: 14 `record_slot_*`/`record_ingest_*` counters + `set_slot_ledger_ring_gauges`.

### 5.8.2 J3/J4/J8 + phantom audit — `consistency_jobs.rs` (3,985)
`ST_CONSISTENCY_JOBS` list flag, default all ON (`bin/st-indexerd.rs:23927-23937`; `:1602`). J3 daily FINAL-parity duplicate band read straight from `pulse.trades`; J4 daily candle-fold parity (recompute OHLCV from deduped raw vs the rungs, `FOLD_REL_TOLERANCE 1e-9`, `:313`) — "the standing regression harness for the materialized-view double-fold class" (`:27-33`); J8 every 60s: watermark lag/age, heal cursor, 20 canary mints (`:845-857`); phantom audit hourly inside J8 (`ST_PHANTOM_AUDIT`, window 9_000-18_000 slots, 6h lookback, `:1118-1159`); break census every 300s. `DAILY_FIRST_DELAY 300s`, 256 MiB / 30s query guard. **Only write:** the live-edge anchor `WriterEvent::Watermark` (`:2259`) raising `pulse.watermark.last_slot` to the persist-frontier-clamped tip once a minute when the healer will not run (`gap_heal_disabled`, `:2205-2260`; `bin/st-indexerd.rs:23938-23949`). J4 measures candles only; **no standing parity job exists for `mint_daily`/`trade_rollup_5m`/`trader_pnl_daily`** apart from the rollup-repair verifications triggered by evidence. Metrics: `set_final_parity_band`, `set_candle_fold_parity`, `set_watermark_lag_slots/age_secs`, `set_heal_cursor_slot`, `set_canary_freshness`, `record_phantom_audit_window`, `record_consistency_job_{outcome,pass}`, `record_ingest_breaks_census*`, `record_slot_audit_missing_slots`.

### 5.8.3 J7 finalized recount + J6 coverage spot-check — `recount.rs` (1,563)
Boot, deferred; `ST_RECOUNT` default ON, needs `CLICKHOUSE_URL`; daily at `ST_RECOUNT_DAILY_HOUR_UTC` (5), `ST_RECOUNT_HOURS_PER_DAY` (1), sample lag 1..24h (`:115-126`). J7 replays one hour through gap_heal's `ReplayLane::CountOnly` (`gap_heal.rs:4590`; wall 1_800s; bands ≤ `BAND_MAX_SLOTS 20_000`, pad 64) and diffs per slot: `N > M` → `recount_delta` break + `enqueue_targeted_reingest` (ranges merged at gap 8, ≤ `REINGEST_MAX_SLOTS 1_500`, `:148-156`, `:874`) which drains through the fail-closed ProbeFiltered lane; a `(slot, signature)` the FINALIZED replay never delivered → `phantom_finalized` break in `pulse.ingest_breaks` (`:36-46`). J6 weekly (`SPOTCHECK_INTERVAL 7d`) walks 20 mints × 3 pages of `getSignaturesForAddress` against `pulse.coverage`, budget `ST_COVERAGE_SPOTCHECK_CREDITS 1_000`. Writes nothing to `pulse.trades`. Phantom rows are **only recorded**: "a ReplacingMergeTree cannot dedup a unique WRONG row … nothing removes today" (`:41-44`); the candle repair consumes `phantom_finalized` for the candle rungs (`bin/st-indexerd.rs:24198-24203`), nothing consumes it for the three trade rollups. Metrics: `record_recount_{pass,missing_rows,phantom_rows}`, `record_coverage_spotcheck_{pass,mint,credits}`.

### 5.8.4 Quarantine replay — `quarantine_replay.rs` (1,353)
Boot, deferred (`bin/st-indexerd.rs:24744-24748`); reads `pulse.trades_unpriced` (0114) for mints whose quote asset is priceable in the book TODAY and calls `backfill::request_trade_backfill` (`:734`); interval ≤ `MAX_INTERVAL_SECS 900`, `MAX_COOLING 4_000`, `MAX_MINTS_CEILING 1_000`, `RETENTION_HOURS 720`, `STARTUP_SINK_GRACE 120s` (`:62-409`). "It never inserts, updates or deletes a row" (`:33`). Its header states that a re-inserted quarantine row "computes `price_sol = 0`, … while still folding into `trade_rollup_5m`, `mint_daily` and `trader_pnl_daily`, which have no price filter" (`:9-13`) — the clearest statement in the tree that those three rollups fold unpriced/zero rows. Metric `inc_quarantine_replay`.

### 5.8.5 Unpriced re-price — `unpriced_reprice.rs` (1,879) + `bin/unpriced_reprice`
A **human-run tool**, not a daemon lane (`:1-3`). Reads `pulse.trades_unpriced FINAL` in `MINT_BATCH_ROWS 5_000` pages (`DEFAULT_MAX_ROWS 50_000`), prices each row at its own `block_time` from `pulse.quote_price_log` (0116) or the quote's own SOL fills in a 60s window (`:100-145`). Writes through `persistence::insert_trade_records` → `insert_trades_with_retry` (the live-lane insert with content token + MV dedup setting, **bypassing both the old-lane and committed-frontier probes**, `persistence/clickhouse.rs:17300-17322`), rows tagged `lane = HistoryHeal` (`:710`, `:940`); its own existence probe (`existing_keys_sql`, 1,000 keys/probe, keyed by signature not slot so fork copies are seen; `LIVE_INGEST_SLACK_SECS 900` decides which copies are "walk-shaped" and replaceable, `:1572-1600`) is the only duplicate guard. The quarantine row is re-stamped (`insert_unpriced_records`, ReplacingMergeTree, no version column), never deleted (`persistence/clickhouse.rs:17324-17345`). No metrics. "temporary" hits (3) are about the runbook's temporary tables, not defects.

### 5.8.6 ATH auto-repair — `ath_auto_repair.rs` (971)
Boot, deferred (`bin/st-indexerd.rs:24484-24490`). "IT REPORTS, IT NEVER CLEARS" (`:31-35`; `bin/st-indexerd.rs:24475-24479`): one pool sweep over the RPC url + the foreign-quote pre-flight, emits `set_ath_auto_repair_survey`/`inc_ath_auto_repair`. Writes nothing. The clearing route `POST /admin/recompute` is 404 until `INDEXER_ADMIN_TOKEN` is provisioned (`:14-20`).

### 5.8.7 Creator sentinel repair — `creator_repair.rs` (2,727)
Boot (`bin/st-indexerd.rs:24287`), `CREATOR_SENTINEL_REPAIR` (+`_BATCH`, `_WINDOW`). Rewrites `pulse.token_card` rows whose creator is the all-zero sentinel (`11111111111111111111111111111111`) by **reading the stored row back** and replacing only `creator`, because the table is `ReplacingMergeTree(ver)` replacing whole rows (`:33-47`); measured 123,334 sentinel cards of 1,089,192 (11.3%), 98,745 repairable from `pulse.creates` (`:20-31`). Writes a live-epoch `ver` (`ver > RESERVED_VER_MAX`, `:460-472`) so the repaired row outranks the poisoned one. Metrics `record_backfill_abort`, `set_backfill_days_pending`.

### 5.8.8 Token-card backfill — `token_card_backfill.rs` (4,619)
Boot, deferred (`bin/st-indexerd.rs:24252`); `TOKEN_CARD_BACKFILL` default ON, `_BATCH` (default 5_000, max 50_000), `_CREDITS` for Helius DAS (`DAS_BATCH 100`, 10 credits/call) (`:281-292`). Composes `pulse.creates` + RAM card + `wt.token_identity` + `pulse.graduations` (holder_book_meta deliberately excluded, `:44-48`) into `pulse.token_card` through the same `TokenCardRecord::full_image` constructor as the live writer. Idempotency/ordering: every backfilled row carries `RESERVED_EPOCH 0`, `ver` in `[1, CARD_VER_COUNTER_MAX]`, strictly below any live version (`:336-352`), so it can never outrank a live card; re-runnable and deletable by band. Headroom waits (`HEADROOM_WAIT_MAX 60s`), `LIVE_RESERVE_DIVISOR 4`, `MAX_CONSECUTIVE_UNIT_FAILURES 5`. Interaction: the sticky merge stage (`TOKEN_CARD_STICKY_MERGE`, `bin/st-indexerd.rs:23990-24000`) merges every live image with the latest durable row.

---

## 5.9 Cross-cutting analysis: who can re-insert into `pulse.trades` (or another MV source) and what catches it

**Writers of `pulse.trades` and the filter that actually stands between them and the MVs:**

| Producer (lane tag) | Rows are typically | Filter that applies | Fails | Repair signal if the filter fails |
|---|---|---|---|---|
| live handler / PoolPoll | live tail | in-memory key door only | n/a | none needed (novel by construction) |
| boot resume band (`RestartReplay`) | last minutes | boot-band probe | CLOSED | healer replays |
| `chain_catchup` (CatchUp) | 0-2 days → live lane; older → old lane | committed-frontier (≤ frontier) / old-lane probe | OPEN / OPEN | mint_daily cells → rollup_repair; nothing for candles/5m/pnl |
| `gap_heal` (GapHeal) queue replay + block walk | any age | R12 ProbeFiltered / walk_probe **then** writer probes | CLOSED, then OPEN | as above |
| `gap_heal` legacy small-gap (`GAP_HEAL_QUEUE=0`) | last ≤1,500 slots | `ReplayLane::Live` = none of its own; committed-frontier in writer | OPEN | as above |
| `trade_backfill` walk (HistoryWalk), shed re-drive, quarantine re-walk | mostly old (genesis) but also 0-2 days for young mints | old-lane probe / committed-frontier | OPEN / OPEN | as above |
| history heal (HistoryHeal) | old | sig-level `should_insert` + old-lane probe | OPEN | as above |
| `seven_day_backfill` (SevenDayBackfill) | 0-7 days | same two writer probes | OPEN | as above |
| `redrive.rs` (Redrive) | any | same | OPEN | as above |
| `unpriced_reprice` tool | any | its own signature-keyed probe, then **direct live insert bypassing both writer probes** | its probe errors abort the page | none |
| `candle_backfill.rs:5638`, `terminal/marks.rs:5236` | direct `INSERT INTO pulse.trades` SQL | (test fixtures / candle agent's scope) | — | — |

**Mechanism of the ft-1 148% `mint_daily` inflation, as the code itself explains it.** Every path above except the R12 lanes fails OPEN. When ClickHouse cannot answer a 5s primary-key probe twice inside a 15s (old lane) / 12s (live lane) wall — exactly the condition on a memory-capped, cold-volume-heavy instance under walk load — the whole sealed chunk (up to 50,000 rows, `OLD_FLUSH_MAX_INSERT_ROWS`) or live batch is inserted unfiltered, and `mint_daily_mv` (post-cutover days), `trade_rollup_5m_mv`, `candles_1s_mv`→`1m`, and `trader_pnl_daily_mv` fold every already-present key a second time. The writer's own comments record the two concrete occurrences: 102.16% within 2.5h of walk traffic on 20260811 (`persistence/clickhouse.rs:1921-1923`) and ft-1 2026-09-20 where the probe failed OPEN on *every* long chunk because of the SETTINGS-clause GET-ceiling bug (`:1950-1954`), which is the population that reads as 148%. Pre-cutover days additionally inflate through a different door: the write-time fold (5.7.2) only folds probe-NOVEL chunks, but a fail-open chunk is inserted into raw unfolded, so the raw day now exceeds the ledgered rollup (`drifted`) and the global gate closes for every mint (`mint_daily.rs:621-632`, `gate_block_reason` `:1234-1256`).

RISK lines:

RISK: Both steady-state writer dedup filters fail OPEN (`persistence/clickhouse.rs:1927-1995` old lane, 15s wall/5s probe/1 retry; `:16416-16480` live lane, 12s wall) and every non-R12 history producer (HistoryWalk, HistoryHeal, CatchUp, SevenDayBackfill, Redrive, legacy GapHeal small-gap) depends on them; one CH stall longer than ~10s during an old-lane flush inserts up to 50,000 already-present rows and folds them a second time into `mint_daily` (post-cutover), `trade_rollup_5m`, `candles_1s→1m` and `trader_pnl_daily`, permanently. Code-cited precedents: 102.16% in 2.5h (20260811), ft-1 2026-09-20 every long chunk.

RISK: The fail-open hand-off repairs only `pulse.mint_daily` (`rollup_repair::note_fail_open_cells`/`persist_fail_open_cells`, `persistence/clickhouse.rs:4301,16473`); `trade_rollup_5m`, `trader_pnl_daily` and the candle rungs receive no evidence from a fail-open insert. `trader_pnl_daily` and `trade_rollup_5m` have no verify/repair worker at all (only manual `TRADER_PNL_REBUILD_DAYS` ≤62 days, `trader_pnl_backfill.rs:170`; `trade_rollup_5m` has nothing) and no standing parity job (J4 covers candles only, `consistency_jobs.rs:12-16`).

RISK: The live-lane committed-frontier filter is inert until the writer's first flush after boot (`flushed_max_slot == 0` → `"before_first_flush"`, `persistence/clickhouse.rs:16406-16410`) and covers only `slot <= flushed_max_slot`; `trade_backfill` is deliberately NOT boot-deferred (`bin/st-indexerd.rs:24700`), so a walk that lands 0-2-day-old rows for a young mint before the first live flush (or any row above the frontier) reaches the MVs with no table verdict except the boot band.

RISK: `insert_deduplication_token` is a hash of the exact batch (`persistence/clickhouse.rs:7381-7398`), so `deduplicate_blocks_in_dependent_materialized_views=1` neutralises retries only; a re-walk that re-decodes the same keys into a differently-composed batch has a fresh token and the MVs fold it — the setting gives zero cross-lane protection, and the same is true of the fold token (`mint_daily_fold.rs:56-60`) and the repair token (`rollup_repair.rs:1450-1453`).

RISK: `gap_heal` legacy single-cursor small-gap replay (`GAP_HEAL_QUEUE=0`) uses `ReplayLane::Live` with no probe on the stated premise that "a gap is a hole" (`gap_heal.rs:3797-3802`, `:4627`); with `GAP_HEAL_MIN_GAP_SLOTS 30` and stream jitter, a partially-delivered range re-inserts committed rows through the live lane, guarded only by the fail-open committed filter; and the force-heal band comment admits the boundary: "which is precisely where the R12 probe stops running. That is the double-fold, not a heal" (`:5654-5658`).

RISK: `quarantine_replay.rs:33-36` asserts the trade backfill's insert path "is probe-filtered and fails closed"; it is not — the walk sends unfiltered `WriterEvent::Trade` rows (`trade_backfill.rs:9166`) and both writer filters fail open (`persistence/clickhouse.rs:1930`, `:16399`). A quarantine-triggered re-walk (up to `MAX_MINTS_CEILING 1_000` mints per pass) during a CH stall double-folds every already-priced fill of those mints.

RISK: `history_heal`'s per-signature gate (`history_heal.rs:207-221`) re-emits an existing key whose stored copy has zero reserves on the assumption only the candle MV is additive; `mint_daily`/`trade_rollup_5m`/`trader_pnl_daily` have no price filter (`quarantine_replay.rs:9-13`) and would fold the shadow row again — but the writer's key-only old-lane probe drops any existing key (`persistence/clickhouse.rs:2073-2100`), so the heal cannot land its intended correction either; the two filters contradict and the placeholder class stays unrepaired.

RISK: `seven_day_backfill` replays walked trades through `registry.handle_trade` (`seven_day_backfill.rs:2528`) as well as the writer; overlapping walks (anchor walks, raw DBC 7-day walk, a gap replay) double-apply the create-tx dev-buy to in-RAM counters, "ClickHouse dedups the row, but the in-RAM card counters do not, and the raise-only rebuild can't lower them" (`:2603-2612`) — observed-only (`backfill_devbuy_dupe`), unfixed.

RISK: `mint_daily_fold` auto-ledger is capped at `AUTO_LEDGER_MAX_ROWS 1_000_000` physical rows (`mint_daily_fold.rs:115`) and fails closed on any probe error; a heal into an unledgered pre-cutover day larger than that, or any fail-open chunk into a ledgered day, closes the all-or-nothing read gate for every mint (`mint_daily.rs:621-632`, `:1234-1256`) until an operator boots with `CH_MINT_DAILY_BACKFILL=1 CH_MINT_DAILY_REBUILD_DAYS=…` (≤62 days per boot) — the "five times in five hours" ft-1 2026-09-19 pattern (`mint_daily_fold.rs:14-21`).

RISK: `rollup_repair` rewrites a cell as lightweight `DELETE` + unbounded `INSERT SELECT` (`rollup_repair.rs:338-339`, `:374-400`) and relies on a fenced re-verification to catch a live insert straddling the window (`:88-92`); it is rate-limited to 60 cells/hour by default (`DEFAULT_REPAIRS_PER_HOUR`, `:164`) with a 65,536-cell ledger (`LEDGER_CAP`, `:182`): a single fail-open old-lane chunk of 50,000 rows across a wide mint set can enqueue thousands of cells, so distrusted mints fall back to the raw `pulse.trades` scan (the expensive shape 0022 was built to remove) for days, and ledger overflow (`record_rollup_repair_ledger_overflow`) silently drops evidence.

RISK: Phantom (processed-fork) rows detected by J7 (`recount.rs:36-46`, `phantom_finalized`) and fork re-inclusions ledgered by the key door (`persistence/clickhouse.rs:16042-16053`, 317 multi-slot pairs on prod 2026-09-19) are only ever consumed by the candle repair (`bin/st-indexerd.rs:24198-24203`); no lane removes the raw row or un-folds it from `mint_daily`/`trade_rollup_5m`/`trader_pnl_daily`, so every phantom is a permanent +1 in those rollups (~370/day per the redesign findings) and inflates any `count()` read of `pulse.trades` without `FINAL`.

RISK: With `GAP_HEAL_ENABLED=0` (the staging cost profile) J8 raises `pulse.watermark.last_slot` to the live tip every minute (`consistency_jobs.rs:2205-2260`, `bin/st-indexerd.rs:23938-23949`); nothing then records or heals holes on that environment, and J1/J3/J8 report `ok` against a moving anchor — the exact "five weeks of ok" failure the header describes (`consistency_jobs.rs:37-45`) now hidden instead of frozen.

RISK: `trade_backfill`'s deterministic scheduler is fused off by a compile-time constant (`DETERMINISTIC_SCHEDULER_WRITER_RESERVATION_READY = false`, `trade_backfill.rs:450,577`) and the module header concedes the legacy path "does not close the race with a concurrent live row that is accepted but not yet committed" (`:75-77`) while its Redis `SPOP` intake "has a known crash window between removal and in-memory ownership" (`:11525-11527`): a request popped and lost on a crash is never re-walked, and the walk/live overlap race is documented as open.

RISK: `unpriced_reprice` (human-run) inserts through `insert_trade_records` → `insert_trades_with_retry` (`persistence/clickhouse.rs:17300-17322`), bypassing the boot-band, committed-frontier and old-lane probes entirely; its only guard is its own 1,000-key existence probe (`unpriced_reprice.rs:1578-1600`), and an operator running it with the wrong `--until` (inside `LIVE_INGEST_SLACK_SECS 900` of live ingest) re-inserts live-priced keys that every MV folds again.

RISK: `pulse.transfers` has three-to-six producers (`gap_heal`, `genesis`, `hot_walk`, `stream_a`, `stream_t`, `backfill`) and `TransferRow::PREEXISTING_FILTER = false` (`persistence/clickhouse.rs:7458`): overlap is resolved by the ReplacingMergeTree key only, so any reader that counts without `FINAL`/`LIMIT 1 BY` (e.g. `cohort_backfill.rs:1214`) overcounts until merge; safe from MV double-fold only because no MV hangs off the table today — adding one would inherit every overlap unfiltered.

RISK: The StonkFun v1 backfill wrote 299,318 synthetic `pulse.token_card` rows at newer `ver` than the real cards on five boots; 48,254 cards' latest version is still the estimated birth and 22,817 of those had an anchored real birth in an older version (`stonkfun_backfill.rs:44-52`). v2 stops re-seeding (Redis `stonkfun_backfill:v2:done`) but nothing in scope rewrites those cards back to their anchored version.

RISK: `trader_pnl_backfill` has no write-time fold: any history writer landing a pre-cutover row after the 0019 seed leaves `trader_pnl_daily` short for that day (the `drifted` class), with no auto-ledger, no repair worker and no parity job; the only remedy is a manual `TRADER_PNL_BACKFILL=1 TRADER_PNL_REBUILD_DAYS=<≤62>` boot (`trader_pnl_backfill.rs:28-45`, `:170`).

---

# Section 6 — Env-flag inventory (prod)


Source of truth for "prod value": `/home/anand/TrenchersAI/st-wt-chaudit2/k8s/frankfurt/apps/st-indexerd.yaml` (1,382 lines) and `/home/anand/TrenchersAI/st-wt-chaudit2/k8s/frankfurt/apps/st-api.yaml` (462 lines), as committed. Code paths below are relative to `/home/anand/TrenchersAI/st-wt-chaudit2/crates/`. Read-only audit: no cluster access, so **live `kubectl set env` overrides (the manifest's own procedure for one-boot hooks) are invisible here** (see RISK list, 6.5).

## 6.1 Deployment facts (prod)

| | st-indexerd | st-api |
|---|---|---|
| replicas / scaling | 1, singleton (Redis leader lock, active-passive), NOT autoscaled | 1 floor; HPA `hpa.yaml` owns count (min 1, max 4) |
| strategy | `RollingUpdate` maxSurge 1 / maxUnavailable 0 (fix-01 PR 2a-flip; deploy workflow patches the FIRST Recreate->Rolling transition) | `RollingUpdate` maxUnavailable 0 / maxSurge 1 |
| node | `agentpool: dataarm8` (D8ps_v6 8 vCPU/32 GiB), toleration `workload=data:NoSchedule`, priorityClass `prod-critical` | `agentpool: apparm` (D4pls_v6), preferred anti-affinity, priorityClass `prod-default` |
| requests | cpu `3000m`, memory `13824Mi` (13.5 Gi) | cpu `500m`, memory `1Gi` |
| limits | cpu `7000m` (SIZES the runtime: floor(7)=7 -> 6 ingest + 1 read worker), memory `20Gi` (Burstable) | cpu `1`, memory `1792Mi` |
| termination grace | 60 s (drain CH writer + snapshot) | 120 s |
| ports | 8082 (main HTTP), 8092 (isolated health plane) | 8080, 9090 (metrics) |
| startup probe | `GET :8092/healthz/started` every 10 s, timeout 3, failureThreshold 60 (10 min) | `GET :8080/health/live` every 5 s, failureThreshold 30 (150 s) |
| readiness | `:8092/readyz` every 10 s, timeout 5, fail 3 | `:8080/health/live` every 10 s, timeout 5, fail 3 |
| liveness | `:8092/healthz/live` every 30 s, timeout 5, fail 3 (watchdog atomic, `INDEXER_LIVE_MAX_STALENESS_SECS` 120) | `:8080/health/live` every 30 s, fail 3 |
| args / command | none (image entrypoint) | none |
| env sources | `envFrom: secretRef trenchers-secrets` + 2 optional `secretKeyRef` from `st-indexerd-secrets` (`ST_IMAGE_STORE_SAS`, `INDEXER_ADMIN_TOKEN`) + ~95 inline `env` | `envFrom: secretRef trenchers-secrets` + 22 inline `env` |
| image / release | `st-indexerd:latest` + `SENTRY_RELEASE=__RELEASE__`, both sed-rendered to the commit SHA by `.github/workflows/deploy-frankfurt.yml` (ONE apply, no post-apply `set env`/`set image`) | same |
| overlays | NONE applied by the deploy: no kustomize anywhere under `k8s/`; `k8s/frankfurt/scale-readiness/2.1-indexer-large.yaml`, `2.4-indexer-standby.yaml`, `2.6-lease-election.yaml` are unapplied design drafts (2.4 still carries the dead `INDEXER_WORKER_THREADS` note) | none |

**Secret keys that behave like flags (values encrypted in `k8s/frankfurt/secrets/secrets.enc.yaml`, names visible).** Reach EVERY workload via `envFrom`: `CLICKHOUSE_URL`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, `CLICKHOUSE_DATABASE`, `CLICKHOUSE_DB`, `HELIUS_API_KEY`, `HELIUS_RPC_URL`, `HELIUS_RPC_MAX_RPS`, `HELIUS_SENDER_URL`, `HELIUS_LASERSTREAM_REGION`, `GRPC_X_TOKEN`, `HOLDER_SOURCE`, `HOLDER_BUDGET_PER_SWEEP`, `HOLDER_RECHECK_SECS`, `TOP10_RECOMPUTE_EVERY`, `CPMM_SOURCE`, `ST_ORACLE_SOURCE`, `ST_CHAINMETA_PUBLISH`, `ST_BOARD_PUBLISH`, `CONTENTION_BACKEND`, `BOTS_IN_API`, `RUST_LOG`, `WS_*`. Indexer-only secret `st-indexerd-secrets.enc.yaml` holds exactly one key: `ST_IMAGE_STORE_SAS` (`INDEXER_ADMIN_TOKEN` does NOT exist yet, as the manifest comment says; `optional: true` keeps the pod bootable).

Flag-parsing dialects used below (all trim; most lowercase):
- **opt-in** = only `1|true|yes|on` enables; absent/junk = OFF (`persistence::clickhouse::trader_pnl_flag_enabled`, `cold_flag_enabled`, `progress::enabled_from`, `damm_pool_origin::ProbeConfig::parse`).
- **opt-out** = only `0|false|no|off` disables; absent/junk = ON (`flag_enabled_default_on`, `unpriced::flag_on_unless_disabled`, `token_card::card_flag_disabled`, `insider_shape::flag_on_unless_disabled` which also accepts `disabled`).
- **parse_flag(default)** = `ch_bounds::parse_flag`: recognises both word lists, anything else = the stated default.
- **tri-state** = `recount.rs` style: unrecognised keeps the compiled default.

## 6.2 Table A: flags SET in the prod manifests

Legend for the st-api column: `—` = not set on st-api and st-api has no reader; `envFrom` = arrives from `trenchers-secrets` on both pods.

### A1. Connection / transport (all from `trenchers-secrets`, values hidden)

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `CLICKHOUSE_URL` | envFrom (secret) | envFrom (secret) | `st-indexer/src/persistence/clickhouse.rs:136` (`ClickHouseConfig::from_env`), `st-api/src/clickhouse_trades.rs:164` (`ChConfig::from_env`), also `st-indexer/src/candle_backfill.rs:5565`, `terminal/marks.rs:4735` | unset => CH entirely OFF (indexer: "dual-write disabled"; st-api: `ChConfig::shared()==None`) | indexer prepends `http://` when no scheme; st-api trims trailing `/` | HTTP endpoint of prod ClickHouse |
| `CLICKHOUSE_USER` / `CLICKHOUSE_PASSWORD` | envFrom | envFrom | `clickhouse.rs:158-159`; `clickhouse_trades.rs:169-170` | indexer `trenchers`/`trenchers_dev`; st-api empty strings | none | service credential; **st-api reads with the same writer-grade credential** except 3 `internal_ai` routes that use `ST_AI_CH_RO_USER` (default `st_ai_ro`) + `ST_AI_CH_RO_PASSWORD` (`clickhouse_trades.rs:148-157`) |
| `CLICKHOUSE_DATABASE` | envFrom | envFrom (unused) | `clickhouse.rs:161`; also in the cutover schema-gate env list `cutover/schema_gate.rs:57` | `pulse` | none | database name |
| `CLICKHOUSE_DB` | envFrom | envFrom | **no app reader**; consumed only by the ClickHouse StatefulSet (`k8s/frankfurt/data/clickhouse.yaml:1403`) | n/a | n/a | duplicate spelling riding the shared secret into every app pod |

### A2. Writer cadence / dedup (st-indexerd only)

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `CH_WRITER_MAX_BATCH_AGE_MS` | `5000` | — | `clickhouse.rs:165` (+ `mint_daily.rs:2478` re-reads it for the ZERO age floor) | 1000 | 50..=10000 | trade-writer flush timer; -60% parts/h on ft-1 |
| `CH_SMALL_TABLE_BATCHING` | `1` | — | `clickhouse.rs:168` | ON (opt-out) | bool | one shared age bound for the 14 low-volume inserters |
| `CH_SMALL_TABLE_MAX_BATCH_AGE_MS` | `5000` | — | `clickhouse.rs:171` | 5000 | 1000..=30000 | small-table flush cadence |
| `CH_SHED_LEDGER_HEARTBEAT_MS` | `20000` | — | `clickhouse.rs:180` | 20000 | 1000..=30000 (`SHED_LEDGER_HEARTBEAT_MAX_MS`) | `pulse.shed_ranges` in_flight heartbeat; must stay < 60 s stale horizon |
| `CH_LIVE_LANE_DEDUP` | `1` | — | `clickhouse.rs:2342` | ON (opt-out) | bool | live-lane pre-existence probe so replaying writers never double-fold `pulse.mint_daily` |
| `CH_OLD_LANE_DEDUP` | `1` | — | `clickhouse.rs:1847` | ON (opt-out) | bool | old-partition lane's own pre-existence probe |
| `CH_TRADES_RETENTION_FLOOR_DAYS` | `0` | — | `clickhouse.rs:1449` | 0 => derive from table's DELETE TTL (prod: none => no floor) | >0 forces a floor | refuse old-lane rows past the DELETE TTL |
| `CH_MINT_DAILY_WRITE_FOLD` | `1` | — | `mint_daily_fold.rs:140` | ON (opt-out); effective only with `CH_MINT_DAILY_MV=1` and not `CH_READ_ONLY` | bool | write-time fold of novel pre-cutover rows into the ledgered day |

### A3. Query budget / lanes (st-indexerd only)

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `CH_QUERY_MEM_BYTES` | `4000000000` | — | `trade_backfill.rs:1326` (shared `ch_mem_guard`), `mint_daily_backfill.rs:709`, `trader_pnl_backfill.rs:653` | 2,000,000,000 | 200,000,000..=16,000,000,000 | per-query `max_memory_usage`; **must stay <= the server constraint ceiling (4.5 GB, PR #1591) or every read is Code 452** |
| `CH_QUERY_LANES` | `1` | — | `trade_backfill.rs:1462` | ON (opt-out) | bool | emit interactive vs background lane settings (priority, threads, cache) |

### A4. Lifecycle bounds, shadow sampling, ZERO answers (st-indexerd only)

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `CH_BOUND_RAW_READS` | `1` | — | `ch_bounds.rs:526` | **OFF** (parse_flag false) | bool | master switch: lifecycle-bound every raw per-mint `pulse.trades` read; also gates the ATH survey pre-flight floor |
| `CH_BOUND_REBUILD` / `CH_BOUND_PROBES` / `CH_BOUND_ATH` / `CH_BOUND_COVERAGE` | `1` each | — | `ch_bounds.rs:489-492` (`BoundGroup::kill_env`), read in `group_kill_enabled` `ch_bounds.rs:552-561` | ON each | bool | per-shape kill switches under the master |
| `CH_BOUND_ZERO_CONFIRM` | `1` | — | `ch_bounds.rs:654` | ON | bool | floor the post-ZERO confirm read at the create (3.39 MiB vs ~829 MB) |
| `CH_ZERO_AUTHORITATIVE` | `0` | — | `mint_daily.rs:2438` | OFF | bool | serve rollup ZERO as authoritative (needs 14-day shadow proof) |
| `CH_ZERO_TRIP_PER_DAY` | `3` | — | `ch_bounds.rs:1033` | 3 | 0..=10000 | ZERO disagreements/day before the guard trips |
| `CH_SHADOW_SAMPLE_PERMILLE` | `10` | — | `ch_bounds.rs:962` | 10 | 0..=1000 | 1% of eligible reads shadow-checked |
| `CH_SHADOW_MAX_PER_DAY` | `200` | — | `ch_bounds.rs:969` | 200 | 0..=100000 | per-check daily cap on background comparison reads |
| `CH_SHADOW_VERIFY_POST_WRITE` | `1` | — | `ch_bounds.rs:547` | ON | bool | verify a rebuild that follows a writer against raw, unconditionally |
| `CH_ROLLUP_ERROR_NO_RAW` | `0` | — | `mint_daily.rs:2453` | OFF | bool | a rollup read ERROR refuses instead of falling back to raw |

### A5. Rollups, backfills, reconcilers

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `CH_MINT_DAILY_MV` | `1` | — | `clickhouse.rs:7708` (+`:7724`) | OFF (opt-in) | bool | provision the 0022 `(mint, day)` rollup + MV at boot |
| `CH_MINT_DAILY_READ` | `1` | — | `clickhouse.rs:7723` | OFF; AND-ed with `CH_MINT_DAILY_MV` | bool | serve coverage/counter reads from `pulse.mint_daily` (fails closed until the ledger covers every pre-cutover day) |
| `CH_MINT_DAILY_CUTOVER` | `2026-08-07` | — | `clickhouse.rs:7743`, `:7785` | TOMORROW when unset/junk | `YYYY-MM-DD` | backfill/live ownership boundary; baked into the MV DDL at first creation; boot guard refuses a pin that differs from the deployed MV |
| `CH_MINT_DAILY_BACKFILL` | `0` | — | `mint_daily_backfill.rs:200` | OFF | bool | ONE-SHOT seed of pre-cutover days (no completion guard; re-runs every boot while `1`) |
| `CH_MINT_DAILY_REPAIR_PER_HOUR` | `60` | — | `rollup_repair.rs:557` | 60 | <=10000 (0 disables) | per-cell rollup re-verify budget |
| `TRADER_PNL_MV` | `1` | — | `clickhouse.rs:7616` | OFF (opt-in) | bool | provision 0019 `(mint, trader, day)` rollup + MV |
| `TRADER_PNL_CUTOVER` | `2026-08-08` | — | `clickhouse.rs:7657` | TOMORROW | `YYYY-MM-DD` | 0019 boundary, baked at first creation |
| `TRADER_PNL_BACKFILL` | `0` | — | `trader_pnl_backfill.rs:175` | OFF | bool | ONE-SHOT 0019 seed |
| `CH_MINT_PRICE_SUMMARY_BACKFILL` | `0` | — | `mint_price_summary_backfill.rs:58` | OFF | bool | ONE-SHOT fold of every `candles_1s` day into `pulse.mint_price_summary` |
| `SEARCH_METRICS_ROLLUP` | `1` | — | `search_ch.rs:891` | ON (parse_flag true) | bool | search/card metrics from rollup + partition placement instead of 30-day raw scan |
| `TERMINAL_SEARCH_METRICS_MAX_SECS` | `5` | — | `search_ch.rs:878` | 5 | 1..=30 | that read's own `max_execution_time` |
| `DEV_RATIO_SWEEP_SECS` | `300` | — | `dev_ratio_reconciler.rs:129` (alias `DEV_RATIO_REFRESH_SECS` `:130`) | 300 | 30..=3600 | dev-ratio background sweep cadence |
| `PRO_TRADER_REFRESH_SECS` | `21600` | — | `pro_trader_reconciler.rs:91` | 600 | 300..=86400 | pro-trader classify cadence (each run = 28-day scan, ext. aggregation spill) |
| `CANDLE_1M_BACKFILL` | `1` | — | `candle_backfill.rs:115` | ON (opt-out, since #2690) | bool | leader-only, day-at-a-time seed of `pulse.candles_1m` from trades history; ledgered, resumable; re-walks on `SEED_VERSION` bump (now 3) |

### A6. Schema / table layout / slot pins

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `CH_TRADES_MINT_ORDERED` | `0` | — | `clickhouse.rs:12113` | OFF (parse_flag false) | bool | tell the code `pulse.trades` is the 0092 mint-first table (prod is still slot-first) |
| `CH_TRADES_RECENT` | `0` | — | `trades_recent.rs:77` | OFF | bool | boot-provision `pulse.trades_recent` + MV (0093) |
| `CH_TRADES_RECENT_SEED` | `0` | — | `trades_recent.rs:84` | OFF | bool | ONE-boot 3-day seed; inert without `CH_TRADES_RECENT` |
| `CH_TRADES_RECENT_READ` | `0` | — | `trades_recent.rs:91` | OFF | bool | route <=2.5-day slot-window readers to `trades_recent` |
| `CH_COLD_COMPACT` | `1` | — | `clickhouse.rs:8004`; call site `:11867` | OFF (opt-in) | bool | convergent boot-time `OPTIMIZE` of tiny cold parts (creates/graduations/trades); the 0021 TTL-stamping half ADDITIONALLY needs `CH_COLD_RETENTION=1` (unset in prod => stamping skipped, compaction runs) |
| `CANDLE_ORD_CUTOVER` | `2026-08-25 00:00:00` | — | `clickhouse.rs:5928` (`candle_ord_cutover`) | unset/invalid => far-future sentinel (old key everywhere) | exact UTC midnight, not past unless it equals the cutover already baked in the live MV | when candle `ord` switches to the packed deterministic key (0039) |
| `EVENT_INDEX_BAND_CUTOVER_SLOT` | `452000000` | — | const `venue.rs:339`, resolved by `resolve_slot_pin` via `clickhouse.rs:6014-6018` | none (no proposal => legacy bands stay) | must exceed newest stored slot + `PIN_HEADROOM_SLOTS` (1,500) at boot, else refused with a log line; pinned in `pulse.ingest_pins` forever after | first slot where LaunchLab/DAMM v1 rows get their own `event_index` bands |
| `PUMPSWAP_RAW_INDEX_FROM_SLOT` | `450826000` | — | const `venue.rs:517`, `clickhouse.rs:6022-6026` | none | same headroom rule; pin wins forever | first slot where PumpSwap fills are keyed by RAW position in every lane |

### A7. Candle / terminal read path

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` | `1787011200` (= 2026-08-18 00:00Z, exact midnight) | — | `terminal/candles.rs:1054` | None => `mv_blocked_untrusted` (every candle read falls to raw `pulse.trades`) | >0, <= now, `% 86400 == 0` | forward-only trust fence after the 0031 `MODIFY QUERY` |
| `TERMINAL_CANDLE_RING_MB` | `64` | — | `terminal/candle_ring.rs:311` | 256 (`DEFAULT_RING_CAP_MB`) | <=1024; `0` disables ring | closed-candle RAM ring byte cap |
| `TERMINAL_CANDLE_1M_READ` | `1` | — | `terminal/candles.rs:862` | OFF (opt-in) | bool | >=1m chart reads from `pulse.candles_1m` rung |
| `TERMINAL_ATH_SUMMARY_READ` | `1` | — | `trade_backfill.rs:2597` | ON (opt-out) | bool | lifetime-ATH seed from `pulse.mint_price_summary`; `0` = every seed is a budgeted raw miss |

### A8. Ingest healers / RPC-side writers of `pulse.*`

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `TRADE_BACKFILL_MAX_INFLIGHT` | `1` | — | `trade_backfill.rs:569` | RAM-tier (32 GiB host => 8; baseline 3) | none, verbatim | concurrent full-history counter rebuilds |
| `TRADE_BACKFILL_TX_BUDGET` | `60` | — | `trade_backfill.rs:566` | RAM-tier (96 at >=32 GiB; baseline 60) | none | `getTransaction` per sweep |
| `TRADE_BACKFILL_MAX_SIG_PAGES` | `30` | — | `trade_backfill.rs:568` | RAM-tier (96; baseline 30) | none | signature pages per walk |
| `HOT_TRANSFERS_PAGES_PER_TICK` | `2` | — | `hot_transfers.rs:225` | 2 | >0 | gTFA pages (10 credits each) per 30 s tick |
| `HOT_TRANSFERS_MAX_TX_PER_MINT` | `1000` | — | `hot_transfers.rs:239` | 1000 | >0 | per-mint-era transaction stop |
| `TRANSFERS_BACKFILL_FROM` / `_TO` | `2026-08-25 16:00:00` / `2026-09-27 17:00:00` | — | `transfers_backfill.rs:243`, `:248` | unset FROM => lane not armed; TO required with FROM | UTC time, TO > FROM | scoped per-mint launch-era repair of the `pulse.transfers` hole |
| `TRANSFERS_BACKFILL_SCOPE` | `traded` | — | `transfers_backfill.rs:263` | `dbc` | `dbc` or `traded` | `traded` = every DBC launch + every launch with >= `TRANSFERS_BACKFILL_MIN_TRADES` (100) trades |
| `TRANSFERS_BACKFILL_CREDITS_PER_HOUR` | `60000` | — | `transfers_backfill.rs:282` | 60,000 | >= 3,600 | Helius credit pacer for the lane |
| `BACKFILL_7D` / `BACKFILL_7D_PROGRAMS` / `BACKFILL_7D_TO_GENESIS` | `1` / `trench` / `trench` | — | `seven_day_backfill.rs:884`, `:898`, `:896` | OFF / all / none | `1|true|yes`; program allow-list | 7-day venue walker scoped to tren.ch, to genesis (one-shot from 2026-08-17, idempotent under the dedup key) |
| `GAP_QUEUE_BACKFILL_SCAN` / `GAP_QUEUE_BACKFILL_FROM` | `1` / `441617872` | — | `gap_queue.rs:1669`, `:1681` | OFF / required (>0) | `1|true|on|yes` | one-shot scan of whole-slot holes -> `gap_queue` rows; completion marker keyed on (from,to) makes later boots no-op |
| `ST_LAUNCHLAB_GRAD_DISCOVERY` | `on` | — | `chain_catchup.rs:3320` | OFF (opt-in `1|true|yes|on`) | bool | find CPMM routes for pre-#2831 LaunchLab graduates (paid RPC, paced) |
| `DAMM_POOL_ORIGIN_PROBE` | `1` | — | `damm_pool_origin.rs:741` (`ProbeConfig::parse`) | OFF (opt-in) | bool; companions `_MAX_CALLS_PER_MIN` 12 (<=600), `_DEADLINE_MS` 5000 | never adopt a DBC graduate as a native DAMM v2 birth |
| `ST_ATH_AUTO_REPAIR` | `0` | — | `ath_auto_repair.rs:148` | ON (opt-out) | bool | report-only ATH survey; pinned OFF 09-25 after its pre-flight read 1.2 TB |

### A9. Stream / resume / leader / holder / misc CH-adjacent

| flag | prod st-indexerd | prod st-api | read at | default | clamp / valid | meaning |
|---|---|---|---|---|---|---|
| `ST_RESUME_FROM_SLOT` | `0` (KILL SWITCH pinned 09-09) | — | `resume.rs:161` | **ON** (opt-out) | bool; `ST_RESUME_WINDOW_GUARD_SLOTS` 200,000 | resume the LaserStream subscription from the durable watermark |
| `ST_RESUME_FROM_FRONTIER` | `1` | — | `resume.rs:627` | OFF (opt-in) | bool; `_MAX_AGE_MS` 300,000 (30,000..=3,600,000), `_MARGIN_SLOTS` 150 (1..=1500) | crash resume from registry coverage + 1, guarded by live frontier + real chain head |
| `ST_STANDBY_SHADOW` | `1` | — | const `shadow.rs:65`, read `:76` | OFF (opt-in) | bool | standby shadows the stream (writes nothing); also turns on the leader's `indexer:progress` write |
| `ST_CUTOVER_2C` | `1` | — | const `cutover.rs:65`, read `:75` | OFF (opt-in) | bool; `ST_CUTOVER_STRAGGLER_SLOTS` 1 (<=8), `ST_CUTOVER_ACK_MS` 300 | make-before-break takeover at slot N+1; refused automatically when the deploy ships a CH migration (schema gate) |
| `ST_TEE_ENABLE` / `ST_TEE_BIND_ADDR` | `true` / `0.0.0.0:50052` | — | `bin/st-indexerd.rs:21530`, `:21534` | off / `0.0.0.0:50052` | exactly `true` or `1` (no trim/lowercase) | serve the firehose to staging's indexer |
| `WALLET_SOURCE` | `laserstream` | `laserstream` | `st-indexer/src/wallet_source.rs:61`; `st-api/src/wallet_tracker.rs:307` (+`wallet_stream.rs`) | `laserstream` | `atlas|off|else laserstream` | producer/consumer pair; MUST match on both pods (it does) |
| `HELIUS_PROJECT_ID` | `4f235853-...` | — | `helius_credit_monitor.rs:55` | none => monitor idle | non-empty | credit-balance tripwire (poll `CREDIT_POLL_SECS`, default 300, min 60) |
| `HOLDER_GPA_PAGINATED` | `1` | — | `holder_reconciler.rs:455` | ON (opt-out `0|false`) | bool | gPA v2 paginated (1 credit/page vs 10/call); redundant pin |
| `HOLDER_DURABLE_TRUST` | `shadow` | — | `holder_state_reader.rs:695` | OFF | `1|true|on|yes` = on; `shadow|observe|dry` = shadow; else off | durable holder book (`pulse.holder_state`) read trust; shadow = write + compare, serve nothing |
| `ST_CH_BURN_LEDGER_PROM_URL` | `http://monitoring-kube-prometheus-prometheus.monitoring.svc:9090` | — | const `ch_burn_ledger.rs:67`, read `:274` | none => PSI half off (query-burn half still runs: `ST_CH_BURN_LEDGER` default ON `:262`) | http(s) URL | hourly PSI history into `ops.resource_pressure_hourly` |
| `ST_BOARD_PAGES` | `1` | — | `http_server.rs:6781` | OFF | `1|true` | serve `/pulse/*` hydrates from the published board (last legacy read path) |

### A10. Secret-sourced tuning keys (in `trenchers-secrets`, reach BOTH pods, values not visible)

| key | reader | default in code | note |
|---|---|---|---|
| `HELIUS_RPC_MAX_RPS` | `st-indexer/src/backfill.rs:70` | 140 (`DEFAULT_HELIUS_RPS`) | backfill/tier-2 RPC pacer; st-api ignores it |
| `HELIUS_LASERSTREAM_REGION` | `laser.rs:299` | `fra` | normalised; unknown region warns at `bin/st-indexerd.rs:21197` |
| `HOLDER_SOURCE` | `holder_stream.rs:230` | `stream` | `rpc|shadow` explicit; demotes RPC holder lanes to a 600 s/8-mint audit |
| `HOLDER_BUDGET_PER_SWEEP` | `holder_reconciler.rs:275` | 120 | overridden to `HOLDER_AUDIT_BUDGET` (8) when `HOLDER_SOURCE=stream` -- the secret key is then INERT |
| `HOLDER_RECHECK_SECS` | `holder_reconciler.rs:267` | 120 | same: replaced by `HOLDER_AUDIT_SECS` (600) under `stream` -- INERT |
| `TOP10_RECOMPUTE_EVERY` | `holder_ledger.rs:143` | 4 | u16 > 0 |
| `CPMM_SOURCE` / `ST_ORACLE_SOURCE` | `bin/st-indexerd.rs:5764` / `:5757` | `stream` | `stream` else rpc |
| `ST_CHAINMETA_PUBLISH` | `bin/st-indexerd.rs:22566` | on | Redis publish; ignored without `REDIS_URL` |
| `ST_BOARD_PUBLISH` | **no reader for the exact name** (only `ST_BOARD_PUBLISH_TIMEOUT_MS`, `ST_BOARD_WINDOW_MS`, `ST_BOARD_KEEPALIVE_MS`, `ST_BOARD_SNAPSHOT_MS` at `board_publisher.rs:1971-1974`) | n/a | dead secret key at HEAD |
| `CONTENTION_BACKEND` | `st-botd/src/lib.rs:201` only | `in_memory` | botd-only knob riding into indexer/api |
| `BOTS_IN_API` | `st-api/src/main.rs:126` | false | st-api manifest ALSO pins `BOTS_IN_API=false` inline (env beats envFrom) -- correct belt-and-braces |

### A11. Other inline env in the two manifests (not ClickHouse; listed so nothing is "missing")

st-indexerd: `ALT_FLEET_HOT_SOL_RESERVE_LAMPORTS=25000000000` (`pool_book.rs:340`, default 25 x MIN_POOL_DEPTH), `ST_IMAGE_STORE_SAS` (secretKeyRef, optional; key exists), `INDEXER_ADMIN_TOKEN` (secretKeyRef, optional; key does NOT exist yet => admin route 404, `http_server.rs:7303`), `ST_IMAGE_STORE_PUT_BASE` (`image_push.rs:148`, lane arms only with both), `GLIBC_TUNABLES` (arena_max=8, mmap 1 MiB, trim 512 KiB; glibc, not app code), `IPFS_GATEWAYS` (`st-common/src/ipfs.rs:60`; same list as code default), `SENTRY_RELEASE` (rendered), `HELIUS_PROJECT_ID` (A9).

st-api: `BOTS_USER_SEQ=1`, `FEE_MIRROR_INTERVAL_MS=500`, `HELIUS_FEE_CACHE_TTL_MS=500`, `ST_CLIENT_TELEMETRY=1`, `BOTS_PER_USER_CHANNELS=1` (**no reader at HEAD**, deleted in st#1946; kept on purpose for rollback safety), `ST_API_BOT_EVENTS_CHANNEL=critical`, `GLIBC_TUNABLES` (arena_max=2), `KOL_SCAN_WARM_ENABLED=false`, `SENTRY_RELEASE`, `DEPOSIT_LEDGER_REPAIR=1` (`deposit_ledger.rs:1240`, opt-in ONE-SHOT), `ST__DATABASE__MAX_CONNECTIONS=18` / `MIN=6`, `TRACKED_TRADE_DB_WRITES=0` (`wallet_tracker.rs:205`, incident rollback), `BOTS_IN_API=false`, `WALLET_SOURCE=laserstream`, `ST_AI_SERVICE_URL`, `ST_CLIENT_SIGNING=1`, `ST_SHARED_ALT`, `MINT_GUARD_MAX_TRANSFER_FEE_BPS=400`, `TRADE_RATE_LIMIT_MAX=60`, `ST_TRADE_SUBMIT_BOUNDARY=1`. **st-api sets no ClickHouse tuning flag at all**; its CH surface is `CLICKHOUSE_URL/USER/PASSWORD` via envFrom plus `ST_AI_CH_RO_USER/PASSWORD`, with a hard-coded 150 s HTTP timeout (`clickhouse_trades.rs:133`).

## 6.3 Table B: read in code but NOT set in prod -> code default applies

Grouped by subsystem. "reader" is `crates/st-indexer/src/...` unless noted. All default-ON flags use the opt-out dialect unless stated.

### B1. Transport / writer (`persistence/clickhouse.rs`)
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `CH_READ_ONLY` | `:5139` | OFF (opt-in) | bool | suppress the writer, keep reads (borrowed-CH mode) |
| `CH_WRITER_BATCH_SIZE` | `:163` | 5000 | 100..=100000 | trade-writer rows per insert |
| `CH_SMALL_TABLE_BATCH_SIZE` | `:176` | inherits `CH_WRITER_BATCH_SIZE` | 100..=100000 | small-table row trigger (manifest keeps it commented out) |
| `CH_WRITER_RETRY_ATTEMPTS` / `CH_WRITER_RETRY_BASE_MS` | `:1135` / `:1138` | 3 / 1000 | 0..=10 / 100..=60000 | insert retry policy (4x backoff) |
| `CH_WRITER_EPOCH` | `:7342` | ON | bool | stamp leadership epoch on trade rows |
| `CH_BOOT_CHUNK_SLOTS` | `:13594` | 30,000 | 5000..=100000 | boot window-backfill chunk |
| `CH_INTERACTIVE_THREADS` | `trade_backfill.rs:1505` | 4 | 1..=8 | `max_threads` on the interactive lane |
| `CH_QUERY_MAX_SECS` | `trade_backfill.rs:1405` | 60 | 5..=600 | shared `max_execution_time` |
| `CH_ZERO_MIN_AGE_SECS` | `mint_daily.rs:2483` | derived: max(30, 2 x flush) => 30 s with prod's 5 s flush | >= floor, <= 86400 | age before a rollup ZERO is believed |
| `CH_SCHEMA_FINGERPRINT_SKIP` | `persistence/schema_fingerprint.rs:380` | ON | bool | takeover skips the DDL pass when the stored fingerprint matches |
| `CH_BOOST_WRITE` / `CH_DEX_WRITE` | `registry_dex_paid.rs:1006` / `:862` | (see file; paid-DEX write lanes) | bool | token_boosts / dex rows |

### B2. Schema & retention
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `CH_WINDOW_MV` | `clickhouse.rs:7603` | OFF (opt-in) | bool | 0013 per-mint 5m trade rollup MV |
| `CH_COLD_RETENTION` | `clickhouse.rs:7986` | OFF (opt-in) | bool | apply 0021 cold-tier move TTLs; also gates the stamping half of `CH_COLD_COMPACT` |
| `CH_TRADES_HOT_DAYS` | `clickhouse.rs:1279` | 30 | 30..=180 | cold horizon the old-partition lane assumes |
| `CH_TRADES_DEDUP_WINDOW` | `clickhouse.rs:11985` | 1000 | 0..=10000 (0 = leave tables) | `non_replicated_deduplication_window` on trades + MV targets |
| `CH_MATERIALIZE_CANDLES_TTL` | `clickhouse.rs:7865` | OFF | bool | ONE-boot `MATERIALIZE TTL` mutation loop on `candles_1s` |
| `CH_HOLDER_SCHEMA_REQUIRED` | `clickhouse.rs:14374` | OFF | bool | fail boot if the holder-book DDL is rejected (`HOLDER_SCHEMA_BOOT_ATTEMPTS` retries, `:26447`) |
| `WT_SCHEMA` | `clickhouse.rs:7704` (`st-wallet-tracking::schema_enabled_from`) | ON | bool | provision the `wt.*` wallet-tracking tables |
| `TERMINAL_CANDLE_MV` | `clickhouse.rs:8675` + `terminal/candles.rs:1037` | ON | bool | provision candle MV ladder and allow MV reads |
| `CANDLE_TX_ORDER_FROM_SLOT` | const `clickhouse.rs:6029`, parse `:6063` | AUTO: pin newest stored slot + 3,000 on first boot of the build | `0|off|false|no` opt-out, or explicit slot | 0125 tx-order candle pin (self-proposing) |
| `CH_MINT_DAILY_REBUILD_DAYS` / `TRADER_PNL_REBUILD_DAYS` | `mint_daily_backfill.rs:280` / `trader_pnl_backfill.rs:226` | empty | <=62 `YYYYMMDD` ids | destructive delete+reseed list; only with the matching `*_BACKFILL=1` |
| `CH_MINT_DAILY_BACKFILL_MAX_PARTS` / `_PAUSE_SECS`; `TRADER_PNL_BACKFILL_MAX_PARTS` / `_PAUSE_SECS` | `mint_daily_backfill.rs:241`,`:256`; `trader_pnl_backfill.rs:187`,`:202` | 1000 / 30 | 100..=2500 / <=600 | backfill parts guard + inter-day pause |
| `CH_MINT_DAILY_REPAIR_MINTS` | `rollup_repair.rs:2303` | empty | comma list | operator re-verify list (one boot) |
| `TRADER_PNL_ROLLUP_READ` | `pro_trader_reconciler.rs:410`, `terminal/traders.rs:264` | OFF (opt-in) | bool | classifier/terminal read the 0019 rollup (terminal arm hard-refuses: no decimal provenance) |
| `PRO_TRADER_ROLLUP` / `PRO_TRADER_ROUTER` | `pro_trader_reconciler.rs:418` / `:1054` | ON / router rule | opt-out | classifier's own rollup switch; active pro rule |

### B3. Candle / terminal read path
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `TERMINAL_CANDLE_MV_FLOOR_DAYS_1M` / `_1S` / legacy `TERMINAL_CANDLE_MV_FLOOR_DAYS` | `terminal/candles.rs:728-729`, `:872`, composed `:945-989` | 28 (`DEFAULT_MV_FLOOR_DAYS`) | 1..=365; rung var, legacy = fallback/lower bound | served-history floor per rung (**1m rung stays at 28 days despite the year seed; see RISK**) |
| `TERMINAL_CANDLE_COALESCE` | `terminal/candle_coalesce.rs:152` | ON | bool | coalesce identical in-flight candle queries |
| `TERMINAL_CANDLE_EDGE_CACHE` / `_EDGE_TTL_SECS` | `http_server.rs:1581` / `:1598` | ON / 60 | bool / 5..=3600 | settled-window `Cache-Control` |
| `TERMINAL_CANDLE_MAX_SECS` / `_MAX_ROWS_TO_READ` / `_MAX_BYTES_TO_READ` | `terminal/candles.rs:1501` / `:1535` / `:1548` | 5 / 20,000,000 / 1 GiB | 1..=30 / <=40M / <=2 GiB | chart read guard |
| `TERMINAL_CANDLE_PROBE_NEG_TTL_SECS` | `terminal/candles.rs:1674` | 10 | 1..=60; 0 disables | negative cache for MV-empty probes |
| `TERMINAL_CANDLE_QT_ON_EMPTY` | `terminal/candles.rs:1414` | OFF | bool | skip the probe, always query-time aggregate on empty MV |
| `TERMINAL_CANDLE_RING_HYDRATE` / `_BUDGET_SECS` / `_CONCURRENCY` | `terminal/ring_hydrate.rs:197` / `:715` / `:720` | ON / 180 / 2 | bool / 5..=900 / 1..=4 | boot hydration of the candle ring (manifest deliberately leaves it unset) |
| `TERMINAL_CANDLE_RING_SETTLE_SECS` | `terminal/candle_ring.rs:323` | 90 | 5..=3600 | bar settle margin |
| `TERMINAL_CANDLE_DAY_TRUST` / `CANDLE_DAY_TRUST_VERIFY` / `CANDLE_REPAIR` | `candle_trust.rs:138` / `:145` / `candle_repair.rs:295` | ON each | bool | per-day trust router, day verifier, repair worker |
| `CANDLE_1M_BACKFILL_DAYS` / `_RESEED` / `_ADOPT` | `candle_backfill.rs:130` / `:168` / `:182` | 365 / ON / ON | <=365 (>0) / bool / bool | seed depth; rebuild older `SEED_VERSION` days; adopt cascade-only days |
| `TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX` | `trade_backfill.rs:2624` | None => rolling 29-day horizon | >0, <= now | summary coverage stamp (manifest keeps it commented out) |
| `TERMINAL_ATH_RAW_BUDGET_PER_DAY` | `trade_backfill.rs:3127` | 8000 (rechecks get 1/4) | <=100000; 0 = no raw ATH read | Redis-charged daily raw-read budget |
| `TERMINAL_ADOPT_DORMANT` | `trade_backfill.rs:713` | ON | bool | cold-adopt dormant terminal-opened mints |
| `TERMINAL_TOKEN_CARD_READ` | `search_ch.rs:2235` | ON | bool | cold card from `pulse.token_card` |
| `TERMINAL_TRADER_AGG_MAX_SECS` / `_WINDOW_DAYS` / `_FULL_CONCURRENCY` | `terminal/traders.rs:230` / `:247` / `:951` | 8 / 7 / 2 | 1..=30 / 1..=90 / 1..=8 | top-traders read guard |
| `TERMINAL_TRADES_MAX_SECS` / `_WINDOW_HOURS` / `_TRADER_WINDOW_HOURS` | `terminal/trades.rs:1393` / `:381` / `:379` | 5 / 72 / (see file) | 1..=30 / 1..=720 | trade tape guard + windows |
| `TERMINAL_MARKS_ENABLED` / `_WINDOW_HOURS` / `_MAX_SECS`; `MARKS_SCAN_CONCURRENCY` / `MARKS_INLIST_MAX` / `MARKS_CACHE_MB` / `MARKS_DEX_APPROX_LAG_SECS`; `TERMINAL_MARKS_WALLETS_ENABLED` / `MARKS_WALLETS_MAX` / `MARKS_WALLETS_IP_INFLIGHT` | `terminal/marks.rs:253`, `:193`, `:204`, `:217`, `:232`, `:287`, `:301`, `:2583`, `:2525`, `:2537` | ON / 672 / 5 / 2 / 5000 / 32 / 86400 / ON / (file) / 2 | 1..=1440 / 1..=30 / 1..=4 / 1..=100000 / <=512 (0 off) / 60..=31536000 / 1..=16 | wallet-marks endpoint (CH reads) |
| `TERMINAL_MAX_ROOMS` / `TERMINAL_PREWARM_BUDGET` / `TERMINAL_PREWARM_PER_BOARD` / `TERMINAL_ROOM_LIVE_BARS` / `TERMINAL_ROOMS` | `terminal/prewarm.rs:61`,`:72`,`:73`; `room_bars.rs:341`; `bin/st-indexerd.rs:21281` | 2000 / 32 / 120 / ON / ON | <=4096 (seed cap) | terminal rooms |

### B4. Trade backfill / gap heal / catch-up / gap queue / quarantine / history heal / redrive / shed / recount / slot ledger (writers of `pulse.trades` & ledgers)
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `TRADE_BACKFILL_ENABLED` | `trade_backfill.rs:560` | ON (`1|true|yes` else default) | bool | master switch, INCIDENT control (deliberately unpinned) |
| `TRADE_BACKFILL_CADENCE_SECS` / `TRADE_BACKFILL_DETERMINISTIC_SCHEDULER_ENABLED` / `TRADE_BACKFILL_PROBE_BUDGET` | `:565` / `:561` / `:208` | 30 / OFF / 80 | - / bool / 10..=1000 | sweep cadence; new scheduler (also behind a readiness fuse); CH probes per sweep |
| `GAP_HEAL_ENABLED` | `gap_heal.rs:342` | ON | bool | INCIDENT control |
| `GAP_HEAL_CADENCE_SECS` / `_SMALL_MAX_SLOTS` / `_BLOCK_BUDGET` / `_MIN_GAP_SLOTS` / `_MAX_REGRESSION_SLOTS` / `_REBUILD_DEADLINE_FAIL_LIMIT` / `_WALK_PROBE` | `gap_heal.rs:343-360` | 30 / 1500 / 40 / 30 / 50000 / 10 / ON | - / - / - / - / >=1 / 1..=1000 / bool | healer knobs |
| `GAP_HEAL_QUEUE` | `gap_queue.rs:133` | ON | bool | durable gap queue vs single cursor |
| `GAP_QUEUE_WALK_CONCURRENCY` / `_WALK_BATCH` / `_WALK_SLICE_SECS` / `_REPLAY_MAX_AGE_SLOTS` / `GAP_QUEUE_BACKFILL_TO` / `_BACKFILL_MIN_RUN` | `gap_heal.rs:362-373`; `gap_queue.rs:1684`,`:1685` | 4 / 64 / 20 / 150,000 / 0 (=tip-3000) / 20 | 1..=16 / - / - / - / - / >0 | queue walk pacing; one-shot scan bounds |
| `CATCHUP_ENABLED` | `chain_catchup.rs:290` | ON | bool | INCIDENT control ("the one people miss") |
| `CATCHUP_CADENCE_SECS` / `_CHEAP_LAG_SLOTS` / `_STALE_SECS` / `_HEAVY_LAG_SLOTS` / `_HEAVY_MIN_TOKENS` / `_CHEAP_TX_BUDGET` / `_HEAVY_TX_BUDGET` / `_HEAVY_CAP_PER_HOUR` / `_COOLDOWN_SECS` / `_SCOPE_PER_COL` / `_SCOPE_WALKS_PER_SWEEP` / `_SCOPE_TX_BUDGET` / `_SCOPE_COOLDOWN_SECS` | `chain_catchup.rs:291-311` | 30 / 600 / 600 / 4000 / 25 / 10 / 120 / 1 / 900 / 600 / 8 / 8 / 7200 | none | catch-up healer budgets |
| `HISTORY_HEAL_ENABLED` / `HEAL_MAX_MINTS` / `HEAL_TX_PER_SWEEP` / `HEAL_MINTS_INFLIGHT` | `history_heal.rs:111` / `:100` / `:122` / (`:134`) | ON / 2000 / 40 / 2 | bool / >0 / >0 | full-range history heal (carved from the backfill tx budget) |
| `QUARANTINE_REPLAY_ENABLED` / `_MAX_MINTS` / `_LOOKBACK_HOURS` / `_COOLDOWN_SECS` / `_QUERY_TIMEOUT_SECS` / `_INTERVAL_SECS` | `quarantine_replay.rs:229` / `:243` / `:269` / `:326` / `:354` / `:424` | ON / 50 / 6 / 3600 / 30 / 300 | bool / <=1000 / <=720 / >0 / >0 / <=900 | re-nominate quarantined mints for a walk |
| `ST_REDRIVE_UNDECODABLE` / `ST_REDRIVE_REEMIT` | `redrive.rs:150` / `:169` | ON / ON | bool | undecodable-window triage lane and its `pulse.trades` re-emit |
| `ST_SHED_REDRIVE` / `_CADENCE_SECS` / `_RANGES_PER_TICK` / `_MAX_MINTS` / `_IN_FLIGHT_STALE_SECS` / `_VERIFY_DEADLINE_SECS` / `_HORIZON_MAX_MINTS` | `shed_redrive.rs:369-390` (const `:224`) | ON / 3600 / 1 / 64 / 60 / 21600 / 4096 | opt-out / >=60 / 1..=8 / 1..=512 / >=1 / >=1 / - | shed-ledger re-drive (auto repair of counted losses) |
| `ST_RECOUNT` / `_HOURS_PER_DAY` / `_DAILY_HOUR_UTC` / `ST_COVERAGE_SPOTCHECK_CREDITS` | `recount.rs:241-249` | ON (tri-state) / 1 / 5 / 1000 | 1..=23 / <=23 | daily coverage recount |
| `ST_SLOT_LEDGER` / `ST_SLOT_AUDIT` | `slot_ledger.rs:531` / (`:536`) | ON / ON | bool | slot ledger counting + J1 audit |
| `ST_RESUME_FROM_HANDOVER` | `handover.rs:127` | ON | bool | resume from a fresh handover record at deploy |
| `ST_RESUME_WINDOW_GUARD_SLOTS` / `ST_RESUME_FRONTIER_MAX_AGE_MS` / `ST_RESUME_FRONTIER_MARGIN_SLOTS` | `resume.rs:164` / `:631` / `:635` | 200,000 / 300,000 / 150 | >0 / 30000..=3600000 / 1..=1500 | resume guards |
| `ST_CUTOVER_STRAGGLER_SLOTS` / `ST_CUTOVER_ACK_MS` / `ST_CUTOVER_FAULT` / `ST_CUTOVER_HOLD_MAX_FRAMES` / `ST_CUTOVER_HOLD_MAX_BYTES` | `cutover.rs:95` / `:108` / `:186` / `cutover_hold.rs:88` / `:92` | 1 / 300 / none / 20,000 / 64 MiB | <=8 / >0 / test-only / >0 / >0 | 2c cutover tuning; `ST_CUTOVER_FAULT` injects failures (must stay unset in prod: it is) |
| `ST_STANDBY_PREBOOT` / `ST_STANDBY_TAIL_MS` | `bin/st-indexerd.rs:5713` / `:5727` | ON / 2000 | bool / 500..=60000 | standby pre-build + CH tail cadence |

### B5. Transfers / cohort / hot-transfers extras
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `TRANSFERS_BACKFILL_ENABLED` / `_MIN_TRADES` / `_MAX_TX_PER_MINT` / `_REWALK_SECS` | `transfers_backfill.rs:239` / `:269` / `:287` / `:293` | ON / 100 / 2000 / 21600 | opt-out / >=1 / >=100 / >=7200 | lane switch and per-mint bounds; held cursors are re-walked after `_REWALK_SECS` |
| `TRANSFERS_LIVE_STREAM_A` | `transfers_live.rs:207` | ON | bool | live transfer writer's stream-A arm |
| `HOT_TRANSFERS_ENABLED` | `hot_transfers.rs:205` | ON | bool (accepts `disabled`) | hot-token transfer lane switch |
| `COHORT_BACKFILL_ENABLED` / `COHORT_BUNDLE_SCAN_BOUNDED` / `COHORT_ENHANCED_TX` / `COHORT_WRITE_DRAIN_PER_SWEEP` / `COHORT_RESETTLE` | `cohort_backfill.rs:4666` / `:1110` / `:3170` / `:79` / `:3909` | ON / ON / OFF / 500 / OFF (`1` only) | `0|false` / `0|false` / `1|true` / >0 / `1` | cohort lane |
| `COHORT_SNIPER_SLOTS` / `COHORT_SNIPER_WINDOW_REDERIVE` / `COHORT_BUNDLE_MIN_TXS` / `COHORT_BUNDLE_COUNT_SIDES` / `COHORT_BUNDLE_COUNT_QUARANTINED` | `holder_ledger.rs:261` / `:336` / `:431` / `:460` / `:527` | 5 / ON / 4 / ON / ON | u8 != 0 / opt-out / >=2 / `0|false` / `0|false` | sniper/bundler derivation |
| `COHORT_EARLY_SLOTS` / `COHORT_MIN_CLUSTER` / `COHORT_MIN_HOLD_PCT` / `COHORT_UNIFORM_CV` | `cohort_debug.rs:159-162` | debug tool only | | not a daemon path |

### B6. Holder book (`pulse.holder_state` writer/reader) and RPC holder lanes
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `HOLDER_DURABLE_WRITE` / `_FLUSH_SECS` / `_HEARTBEAT_SECS` / `_PENDING_CAP` | `holder_stream.rs:2461` / `:2475` / `:2491` / `:2514` | ON / 30 / 300 / 200,000 | opt-out / >0 / >0 / >0 | durable book writer |
| `HOLDER_DURABLE_MAX_AGE_SECS` / `_BUDGET_SECS` / `_MAX_MINTS` / `_SAMPLE` | `holder_reconciler.rs:369` / `:375` / `:379` / `:388` | 900 / 5 / 256 / 32 | >0 | durable reader (only observes under `shadow`) |
| `HOLDER_HYDRATE` / `_MAX_AGE_SECS` / `_BUDGET_SECS` / `_MAX_OWNERS` / `_ARMING_MARGIN_SLOTS` | `holder_hydrate.rs:306` / `:339-351` | ON (`verify|tap|shadow` = verify; `0|false|off|no` = off) / 900 / 5 / 60,000 / 150 | >0 | hydrate books from the durable table instead of gPA |
| `HOLDER_SWEEP_SECS` / `HOLDER_RECHECK_LIVE_SECS` / `HOLDER_AUDIT_SECS` / `HOLDER_AUDIT_BUDGET` | `holder_reconciler.rs:253` / `:271` / `:298` / `:304` | 30 / 600 / 600 / 8 | >0 | reconciler cadence (audit values apply under `HOLDER_SOURCE=stream`) |
| `HOLDER_STREAM_MAX_MINTS` / `_MAX_HOLDERS` / `_COMPLETE_MAX_HOLDERS` / `_LEDGER_BUDGET_MB` / `_EXIT_GRACE_SECS` / `_REBOOTSTRAP_SECS` / `_REBOOTSTRAP_PER_SWEEP` | `holder_stream.rs:497` / `:508` / `:522` / `:804` / `:695` / `:583` / `:593` | 800 / 150,000 / 60,000 / 512 / 900 / 3600 / 4 | - / - / <=MAX_HOLDERS / >=64 floor / - / >=60 (0 off) / - | stream-B holder book limits |
| `HOLDER_SHADOW_MAX_MINTS` / `HOLDER_PARITY_QUIESCENCE_SECS` / `HOLDER_PARITY_TRUTH_SAMPLES` | `holder_stream.rs:534` / `:545` / `:556` | 150 / 30 / 3 | | shadow parity |
| `HOLDER_SNAPSHOT_STAMP_MARGIN_SLOTS` / `HOLDER_STAMP_AUTHORITY_MARGIN_SLOTS` / `HOLDER_TOMBSTONE_HORIZON_SLOTS` / `HOLDER_BOOK_SNAPSHOT_SECS` / `HOLDER_BOOK_SKIP_MINTS` / `HOLDER_ROW_DECIMALS_ENABLED` / `HOLDER_GPA_RESERVE_MB` / `HOLDER_LEDGER_MAX_MINTS` | `holder_stream.rs:355` / `holder_book.rs:442` / `holder_ledger.rs:1325` / `holder_book.rs:1246` / `holder_stream.rs:645` / `registry/mod.rs:27197` / `holder_reconciler.rs:442` / `bin/st-indexerd.rs:23666` | 30 / 150 / 9000 / 1800 / built-ins / ON / 64 / 20,000 | - / 30..=1200 / 300..=900000 / >0 / list / opt-out / - / >0 | book plumbing |

### B7. Stream / ingest / tee / leader / health / RPC
| flag | reader | default | clamp | meaning |
|---|---|---|---|---|
| `ST_INGEST_SOURCE` | `bin/st-indexerd.rs:26201` (+`:7089`, `holder_stream.rs:209`) | `helius` | `helius|tee|dynamic` | prod never sets `dynamic`; `tee` needs `ST_TEE_ENDPOINT` |
| `ST_TEE_ENDPOINT` / `ST_TEE_CONSUMER_ID` / `ST_TEE_SAMPLE_BPS` / `ST_TEE_CAPACITY` / `ST_TEE_OUTBOUND_CHANNEL` / `ST_TEE_MINIMAL_FILTERS` / `ST_TEE_REPORT_SECS` / `ST_TEE_WARMUP_SECS` / `ST_TEE_CLOCK_SYNC_SECS` | `bin/st-indexerd.rs:26322`,`:26327`,`:26333`; `tee/mod.rs:56`; `tee/server.rs:35`; `bin/tee_source.rs:49`; `bin/tee_sink.rs:48-50` | - / `st-indexerd` / 100% / 16,384 / 8,192 / - / 10 / 5 / 2 | >=1 | tee consumer/server knobs (prod is the SERVER; consumer knobs inert) |
| `ST_INGEST_QUEUE_CAP` / `ST_INGEST_WORKER_LANES` / `ST_INGEST_TX_ROUTING` | `laser.rs:2074` / `:2238` / `:2322` | 4096 / 4 / `on` | 64..=65536 / 1..=8 / `on|shadow|off` | sharded ingest pipeline |
| `HELIUS_LASERSTREAM_ENDPOINT` / `LASERSTREAM_FALLBACK_ENDPOINT` / `_API_KEY` / `_NAME` | `laser.rs:302` / `:819-821` | none | | endpoint override / secondary stream provider |
| `ST_PAID_RPC` | `backfill.rs:122`; `st-api/src/lib.rs:30` | ON | `off|0|false|no` | structural no-spend switch (prod ON by absence) |
| `BACKFILL_WORKERS` | `backfill.rs:83` | auto from parallelism, 4..=32 | | reconstruction workers |
| `LEADER_REFRESH_SECS` / `LEADER_REFRESH_TIMEOUT_SECS` / `LEADER_RETRY_MS` / `LEADER_RETRY_FAST_MS` / `LEADER_STANDBY_WARM_SECS` | `leader.rs:641` / `:646` / `:651` / `:671` / `:676` | 5 / 2 / 1000 / 100 / 60 | 1..=29 / >=1 / 200..=10000 / 20..=retry / >=1 | Redis leader lock cadence |
| `INDEXER_HEALTH_PLANE_PORT` / `INDEXER_LIVE_MAX_STALENESS_SECS` | `health_plane.rs:97` / `:110` | 8092 / 120 | >0 | probes target these |
| `CREDIT_POLL_SECS` | `helius_credit_monitor.rs:36` | 300 | >=60 | (note the unprefixed name) |
| `ST_LAUNCHLAB_GRAD_CPMM_WATCH` | `bin/st-indexerd.rs:28531` | ON | bool | graduate CPMM subscription |
| `ST_BOARD_BENCH_CARDS` | `board_publisher.rs:3860` | - | | bench only |

### B8. st-api (ClickHouse readers)
| flag | reader | default | meaning |
|---|---|---|---|
| `ST_AI_CH_RO_USER` / `ST_AI_CH_RO_PASSWORD` | `st-api/src/clickhouse_trades.rs:148-157` | `st_ai_ro` / none => role unavailable, callers refuse | RO market-store role for 3 `internal_ai` routes. `ST_AI_CH_RO_PASSWORD` is in `secrets.example.yaml` but **not in the visible key list of `secrets.enc.yaml`** (may be provisioned elsewhere; if absent those routes 503) |
| `WALLET_STREAM_ENABLED` / `_WS_URL` / `_RESUB_DEBOUNCE_MS` / `_PING_SECS` | `st-api/src/wallet_stream.rs:110-125` | ON / default WS / 3000 / 60 | inert under `WALLET_SOURCE=laserstream` |
| `KOL_SCAN_WARM_*`, `WT_RECONCILE_*`, `WT_PREWARM_*`, `WT_WARM_COOLDOWN_SECS` | `st-api/src/wallet_ledger/reconcile.rs:146-159`, `routes/kol*.rs` | see files | RPC-side; CH reads via `ChConfig::shared()` in `wallet_ledger/ch.rs`, `consistency_parity.rs`, `routes/internal_ai.rs` carry NO env-tunable deadline (150 s hard timeout, SQL-embedded `max_execution_time`) |

## 6.4 Cross-checks

- **Set in manifest but never read (dead):** st-api `BOTS_PER_USER_CHANNELS=1` (reader deleted in st#1946; kept intentionally for rollback). Secret keys with no reader: `ST_BOARD_PUBLISH` (only `ST_BOARD_PUBLISH_TIMEOUT_MS` etc. exist), `CLICKHOUSE_DB` (StatefulSet-only). Every inline st-indexerd env has a reader at HEAD.
- **Manifest name != code name (typos/aliases):** none found. Aliases that are both honoured: `DEV_RATIO_REFRESH_SECS` -> `DEV_RATIO_SWEEP_SECS`; legacy `TERMINAL_CANDLE_MV_FLOOR_DAYS` -> `_1M/_1S`. Odd-but-correct: the Helius credit poll is `CREDIT_POLL_SECS` (no prefix); `ST_TEE_ENABLE` accepts only the exact strings `true`/`1`.
- **Values vs clamps:** every pinned numeric is inside its clamp (`CH_QUERY_MEM_BYTES` 4e9 in 2e8..1.6e10; batch ages 5000 in range; heartbeat 20000 <= 30000; `PRO_TRADER_REFRESH_SECS` 21600 in 300..86400; `DEV_RATIO_SWEEP_SECS` 300 in 30..3600; `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` is an exact UTC midnight). `CANDLE_ORD_CUTOVER` is in the past but accepted because it equals the cutover already baked in the live MV (validator rule).
- **Flags set on st-api that only st-indexerd reads:** none inline. Via `envFrom`, indexer-only knobs (`HOLDER_*`, `HELIUS_RPC_MAX_RPS`, `CPMM_SOURCE`, `ST_ORACLE_SOURCE`, `ST_CHAINMETA_PUBLISH`, `HELIUS_LASERSTREAM_REGION`) and botd-only `CONTENTION_BACKEND` reach st-api/ws/botd harmlessly.
- **Flags set on st-indexerd that only st-api reads:** none.
- **Producer/consumer pairs:** `WALLET_SOURCE=laserstream` present on both (correct).
- **Defaults-ON in code but PINNED OFF in prod (kill switches):** `ST_RESUME_FROM_SLOT=0`, `ST_ATH_AUTO_REPAIR=0`. **Default-OFF in code but ON in prod as live experiments:** `ST_RESUME_FROM_FRONTIER`, `ST_STANDBY_SHADOW`, `ST_CUTOVER_2C`, `CH_BOUND_RAW_READS`.

## 6.5 Mismatches and oddities

RISK: `EVENT_INDEX_BAND_CUTOVER_SLOT=452000000` is a time-boxed pin (chosen 2026-09-28 at tip 451,107,195; must be > newest stored slot + 1,500 at the FIRST boot that carries it, `venue.rs:339`/`clickhouse.rs:6014`). If the prod deploy of this manifest lands after the tip passes ~451,998,500 the boot silently keeps the legacy bands (log line only) and the ~400 dropped fills/day continue; verify `st_indexer_event_index_band_cutover_slot != 0` after deploy or bump the value.

RISK: `PUMPSWAP_RAW_INDEX_FROM_SLOT=450826000` was chosen 2026-09-26 for a ~24 h deploy window (`clickhouse.rs:6022`). Either it was pinned in `pulse.ingest_pins` (then the manifest value is inert and stale) or the deploy was late and the proposal was REFUSED at boot (WARN) so PumpSwap raw-position keying never cut over; the manifest cannot tell which. Verify `st_indexer_pumpswap_raw_index_cutover_slot != 0`.

RISK: `TERMINAL_CANDLE_MV_FLOOR_DAYS_1M` is NOT set in prod, so the 1m rung's served-history floor is still the code default 28 days (`terminal/candles.rs:866-889`) even though `CANDLE_1M_BACKFILL=1` seeded a year of `candles_1m` on 2026-09-21. The manifest's own note ("AFTER the walk finishes, raise TERMINAL_CANDLE_MV_FLOOR_DAYS_1M") was never actioned: chart ranges starting >28 days back still fall through to raw per-mint `pulse.trades` scans, which is the exact read shape the year seed exists to remove.

RISK: `ST_RESUME_FROM_SLOT=0` is a kill switch pinned since 2026-09-09 against a code default of ON (`resume.rs:161`); the manifest's own removal condition ("planner falls back to the live edge on the provider error AND measures against the real chain head") has not been re-evaluated, so every deploy restart still joins the live edge and relies on gap-heal for the restart hole (`ST_RESUME_FROM_FRONTIER=1` covers crash resume only).

RISK: `ST_ATH_AUTO_REPAIR=0` (pinned 2026-09-25 because the pre-flight full-scanned `pulse.trades`) may now be stale: HEAD bounds that pre-flight under `CH_BOUND_RAW_READS` (`ath_auto_repair.rs:139-148`, `ch_bounds.rs:522-528` "also the switch for the ATH survey's pre-flight floor") and prod runs `CH_BOUND_RAW_READS=1`; the manifest condition "re-enable once the pre-flight reads a bounded source" appears met but the pin stands, so the report-only survey never runs.

RISK: `HOLDER_DURABLE_TRUST=shadow` has sat on the first rung since 2026-09-09 (`holder_state_reader.rs:695`); the durable holder book is written and compared but never served, so the two RPC lanes it exists to retire (gPAv2 ~185k + getTokenAccountsByOwner ~162k credits/day, per the manifest) keep running. The promotion criterion (verdicts dominated by agreement, breaker 0) is not tracked anywhere in git.

RISK: `TRANSFERS_BACKFILL_FROM/TO/SCOPE/CREDITS_PER_HOUR` is armed with a window that ENDED 2026-09-27 17:00Z and has no operator removal note; the lane keeps its cursor, re-walks held mints every `TRANSFERS_BACKFILL_REWALK_SECS` (default 6 h) and re-plans on every boot until the durable done marker (`st_indexer_transfers_backfill_done==1`), with a 60,000 credits/h ceiling (up to 1.44 M credits/day) that this audit cannot confirm has been reached.

RISK: `BACKFILL_7D=1` / `BACKFILL_7D_PROGRAMS=trench` / `BACKFILL_7D_TO_GENESIS=trench` is a 2026-08-17 one-shot still baked in (`seven_day_backfill.rs:884-898`); the walker re-arms on every boot (idempotent, coverage-deduped head probes) and the manifest itself says "Rollback = delete these three vars". It also depends on PR #1336's per-program allow-list staying intact, or the flag walks EVERY venue.

RISK: `GAP_QUEUE_BACKFILL_SCAN=1` / `GAP_QUEUE_BACKFILL_FROM=441617872` (fix-01 Step 4 one-shot, 2026-09-25) is still set; safe today because the completion marker is keyed on (from, to) (`gap_queue.rs:1638-1642`, `:1830`), but any future edit of FROM re-scans and re-queues from that slot, and `GAP_HEAL_QUEUE=0` is the only stop for the queue itself.

RISK: `CH_COLD_COMPACT=1` (since 2026-08-02) runs a boot-time `OPTIMIZE` pass over `pulse.creates`/`graduations`/`trades` on EVERY boot (convergent, `clickhouse.rs:11867`) and the manifest says to unset it once the "CONVERGED" line appears; it has never been unset. Its 0021 stamping half is silently skipped because `CH_COLD_RETENTION` is unset (documented split gating, `clickhouse.rs:11878`), so the manifest comment "Enable the rollup only once this pass is observed clean" describes a pass that is now only half of what was authorised.

RISK: st-api `DEPOSIT_LEDGER_REPAIR=1` is a ONE-SHOT from 2026-08-02 whose manifest comment says "REVERT THIS PR ONCE IT COMPLETES"; it is still baked in (`deposit_ledger.rs:1240`, opt-in), so every st-api boot re-runs the leader-locked re-verify scan (self-exits when nothing is unverified, 200 rows/5 s). Not ClickHouse, but the same "one-shot never removed" pattern.

RISK: st-api `TRACKED_TRADE_DB_WRITES=0` is an incident rollback (2026-09-17) pinned in the manifest with a warning alert (`TrackedTradePersistenceDisabled`) designed to fire continuously until it is deleted; re-arm ticket TRE-4492. Not ClickHouse; listed as a standing kill switch.

RISK: st-api `BOTS_PER_USER_CHANNELS=1` has no reader at HEAD (deleted in st#1946). Documented as deliberate rollback insurance, but it is a dead flag by the definition of this section and will look like config drift to anyone diffing manifests against code.

RISK: Behaviour-tuning flags live in the encrypted `trenchers-secrets` blob and reach every pod via `envFrom`: `HELIUS_RPC_MAX_RPS`, `HOLDER_SOURCE`, `HOLDER_BUDGET_PER_SWEEP`, `HOLDER_RECHECK_SECS`, `TOP10_RECOMPUTE_EVERY`, `CPMM_SOURCE`, `ST_ORACLE_SOURCE`, `ST_CHAINMETA_PUBLISH`, `HELIUS_LASERSTREAM_REGION`, `ST_BOARD_PUBLISH`, `CLICKHOUSE_DATABASE`/`CLICKHOUSE_DB`. Their values are invisible to git review, to the k8s drift check and to this audit; two of them (`HOLDER_BUDGET_PER_SWEEP`, `HOLDER_RECHECK_SECS`) are INERT under the prod default `HOLDER_SOURCE=stream` (`holder_reconciler.rs:289-306` replaces them with the audit values), and `ST_BOARD_PUBLISH` has no reader at all.

RISK: `ST_AI_CH_RO_PASSWORD` is required in `trenchers-secrets` by BOTH st-api (`clickhouse_trades.rs:148`, the RO role for 3 `internal_ai` market routes, no fallback) and the ClickHouse StatefulSet itself (`k8s/frankfurt/data/clickhouse.yaml:1306` `users.d` `from_env`, `:1415-1429` secretKeyRef with the comment "REQUIRED PRE-DEPLOY: the key must exist"), yet it is in `secrets.example.yaml` only and NOT in the key list of `k8s/frankfurt/secrets/secrets.enc.yaml`. Unless provisioned out-of-band, the `st_ai_ro` user cannot exist on the server and those routes refuse; every other st-api ClickHouse read runs under the same writer-grade `CLICKHOUSE_USER` the indexer uses.

RISK: The one-boot hooks the manifest tells operators to apply with `kubectl set env` (`CH_MINT_DAILY_REBUILD_DAYS`, `TRADER_PNL_REBUILD_DAYS`, `CH_MINT_DAILY_REPAIR_MINTS`, `CH_TRADES_RECENT_SEED`, `CH_MATERIALIZE_CANDLES_TTL`, `CH_MINT_DAILY_BACKFILL`, `TRADER_PNL_BACKFILL`, `CH_MINT_PRICE_SUMMARY_BACKFILL`) have NO completion guard: `set env` persists on the Deployment and each restart re-runs the whole (sometimes destructive) pass. Git shows them at `0`/unset, but the live Deployment env is not visible to a read-only git audit; the manifest's own note says the same and gives the `kubectl get deploy ... -o jsonpath` check.

RISK: `ST_STANDBY_SHADOW=1`, `ST_CUTOVER_2C=1` (2026-09-29) and `ST_RESUME_FROM_FRONTIER=1` (2026-09-25) are code-default-OFF features switched on in prod explicitly "to test it live", with rollback by `kubectl set env` rather than by the manifest; while they are on, prod is the soak environment for the cutover protocol (every failure path falls back to the handover, per the manifest) and a live `set env` rollback would itself be invisible drift until the manifest is edited.

RISK: `TERMINAL_CANDLE_RING_MB=64` is pinned at a quarter of the code default (256, `candle_ring.rs:263`) pending "the indexer pod's measured RSS headroom recorded as a NUMBER"; that number now exists in the same manifest (7-day peak 13.8 Gi against a 20 Gi limit, fix-01 PR 2a) but the pin was never revisited, so the closed-candle ring stays 4x smaller than the code intends and more chart reads go to ClickHouse.


---

# Top 15 ingestion findings (ranked by impact)

Ranking weighs: (a) does it corrupt data permanently, (b) is it on the prod steady-state path today, (c) blast radius (every mint vs a class), (d) whether any repair exists. Each item points to the section that holds the evidence.

1. **Every additive rollup double-folds any duplicate that reaches the INSERT, and the writer's defences are fail-open / inert-at-boot.** `candles_1s→1m`, `mint_daily`, `trader_pnl_daily` fold each inserted row and are never unfolded (§3.3, §5.0.1). The committed-frontier filter is inert until the writer's first flush (`CH:16404-16410`) and fails OPEN on a 12 s wall (`CH:16436-16470`); the old-lane probe fails OPEN on a 15 s wall (`CH:1927-1995`); the content-hashed `insert_deduplication_token` only protects byte-identical retries (`CH:7370-7395`), and even that only inside a 1000-block (~17 min) window (`CH:7529-7540`). Measured in the code's own comments: 102.16 % re-inflation in 2.5 h (`CH:1921-1923`); ft-1 829/1,230 young mints inflated, 679 by >50 % (`CH:2286-2296`); the 148 % `mint_daily` ft-1 event. Only `mint_daily` has a repair loop (item 9). §1 RISK 11-12, §2 RISK 1, §5 RISK 1-4.

2. **Processed-commitment phantoms are never removed.** Ingest is `Processed` (`laser.rs:1010`); no code path deletes from `pulse.trades`; fork re-inclusion is "first copy seen wins" with a 15-min/400k-key memory (`CH:16101-16125`, `CH:15479-15490`); J7 samples ~0.14 % of daily slots (`recount.rs:166-176, 403`); J1 ignores `landed > expected` by design (`slot_ledger.rs:155-157`); the only consumer of `phantom_finalized`/`fork_reinclusion` ledgers is the candle repair, so `mint_daily`/`trader_pnl_daily` keep every phantom (~370/day per the redesign findings). §2 RISK 2-3, §5 RISK 10.

3. **The live `pulse.trades` INSERT has no timeout, and a wedged writer causes double loss.** `insert_trades_with_retry` awaits bare (`CH:17243-17250`), the crate's timeouts default to `None`, and one task serves every table (`CH:18151-18190`). A hung-but-connected ClickHouse fills the 100k channel; live rows drop to the healer (`frontier.note_dropped`) while the healer's own replay rows are refused by the same full channel and "will not be retried by this lane" (`gap_heal.rs:4008-4016, 4770-4783`). Even a healthy server can hold the loop ~21 s of retries + 60 s of Code-202 saturation waits. §1 RISK 1, 7, 8.

4. **Graceful shutdown discards up to 100,000 accepted `WriterEvent`s silently.** `stop.changed()` is polled before `rx.recv()` in a `biased` select (`CH:18151-18157`); the `None` arm flushes only in-RAM batches and never drains `rx` (no `try_recv`/`close` in the file). No counter, no frontier note. Trades may be re-covered by the healer; creates/graduations/transfers/holder rows are gone. This happens on every deploy/cutover. §1 RISK 2.

5. **~20 small-table `Inserter`s lose data silently, hold idle streaming INSERTs with no timeout, and carry no dedup token.** The crate discards the buffer on a failed commit (`clickhouse-0.13.3/src/inserter.rs:256-262`); `*_inserted` is incremented at `write()` so `st_indexer_ch_rows_total{outcome="inserted"}` over-reports for creates, graduations, transfers, wallet_transfers, holder_*, wallet_links, dex_*, cohorts, watermark, slot_expected, token_card (`CH:18602-18662, 17716-17730`). A streaming INSERT is open from first row until commit (up to 30 s + any writer stall), inside ClickHouse's default 30 s `http_receive_timeout`. Plus 23 + 5 `let _ = try_send` producers with no accounting. §1 RISK 3-6.

6. **Prod candle trust is mis-pinned in both directions.** `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` is still 2026-08-18 although 0101/0122/0125/0127 have each rewritten the MV since and the manifest itself says to advance it (`st-indexerd.yaml:1028-1040`, `candles.rs:1047-1062`) → every sub-1m chart inside the 28-day window splices four formulas (post-fill open vs pre-fill open, with/without main-pool). Conversely `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX` = 2026-11-08 (`terminal/mod.rs:1479`) means no cascade 1m day can earn a verdict before then, and `SEED_VERSION` was bumped to 3 (`candle_backfill.rs:161`), marking the whole year `StaleSeed` → 4H/6H/12H/1D charts are limited to ~28 days until a year-long re-walk (each day = DROP PARTITION + two `pulse.trades FINAL` reads of a cold partition at `max_threads=1`, ≤1800 s) finishes; `TERMINAL_CANDLE_MV_FLOOR_DAYS_1M` was never raised after the year seed. §4 RISK 1-4, §6 RISK 3.

7. **The ReplacingMergeTree version column cannot pick a winner, and cold duplicates are permanent.** `block_time` is identical on every copy of a trade (`M/0001:101-103`), so among content-differing duplicates (lane-dependent `venue`, fee/quote/decimals columns; 1,992 such rows on one live day per `M/0092:156-165`) the survivor is arbitrary, and 45 readers use `LIMIT 1 BY signature, event_index` without an `ORDER BY`. Parts older than 60 days sit on the `prefer_not_to_merge` cold volume (`k8s/frankfurt/data/clickhouse.yaml:316`) where duplicates never collapse and no DELETE TTL applies on prod, so raw `count()` over cold partitions over-counts forever. §2 RISK 4-5.

8. **Shared `event_index` bands drop real legs, and the pins that fix it are time-boxed.** Pre-cutover LaunchLab (band 0) vs pump.fun and DAMM v1 (band 14,000) vs Raydium CPMM make two different trades share one key; the door drops the second (`kept=0`, `CH:16108-16112`), ~13k legs/day (`M/0102:15-24`). `EVENT_INDEX_BAND_CUTOVER_SLOT=452000000` and `PUMPSWAP_RAW_INDEX_FROM_SLOT=450826000` must exceed the newest stored slot + 1,500 at first boot or are silently refused (`venue.rs:339`, `CH:6014-6026`); the manifest cannot tell whether either pin landed. §2 RISK 9, §6 RISK 1-2.

9. **Only `mint_daily` has a repair loop; `trader_pnl_daily` has none; candle repair verifies counts only.** `rollup_repair` rewrites cells at 60/h with a 65,536-cell ledger and a documented straddle window (`rollup_repair.rs:88-92, 164, 182`); fail-open hand-off notes cells for `mint_daily` only (`CH:4301, 16473`). `trader_pnl_daily` has no write-time fold, no repair worker, no parity job — only a manual ≤62-day rebuild boot (`trader_pnl_backfill.rs:28-45, 170`). `candle_repair::compare_counts` and J4 compare `trades/buys/sells`, never open/close (`candle_repair.rs:727-751`, `consistency_jobs.rs:298-310`), so a wrong price/ord/main-pool derivation earns `repair_verified`. §5 RISK 2, 9, 17; §4 RISK 6.

10. **Boot DDL is non-monotonic, partly warn-and-continue on columns the INSERT names, and a fresh environment does not match prod.** No migrations ledger; `MODIFY QUERY`/`TTL`/`SETTING` re-issued every boot in hard-coded order (`CH.rs:9649-12030`) so an older image reverts newer MV bodies (staging outage 2026-08-06/07, `scripts/check-schema-not-behind.sh:7-24`). 0012 `writer_epoch` and 0117 `transfers.source` are warn-only although inserters name them (`CH.rs:9680-9690, 14460-14463`). The registry test accepts a filename mentioned in a comment (`CH.rs:21826`). A DR rebuild from migrations alone gives `pulse.trades` a 30-day DELETE TTL and daily-partitioned `creates`/`graduations` (0006/0040/0028 are hand-run). Docker/dev loaders run all 101 files verbatim including unrendered placeholders and `RENAME`s, errors hidden by `|| true`. §3 RISK 1-6.

11. **History producers advance cursors at send time and rely on the writer; their own docs disagree with the code.** `quarantine_replay.rs:33-36` claims a fail-closed re-walk; `trade_backfill.rs:9166` sends unfiltered. `history_heal`'s per-signature gate re-emits a key the old-lane probe will then drop, so the placeholder class it exists for is never repaired (`history_heal.rs:207-221` vs `CH:2073-2100`). `seven_day_backfill` double-applies create-tx dev-buys to in-RAM counters ("raise-only rebuild can't lower them", `seven_day_backfill.rs:2603-2612`). `trade_backfill`'s deterministic scheduler is fused off and its header concedes the live/walk race is open (`trade_backfill.rs:75-77, 450, 11525-11527`). The `unpriced_reprice` tool bypasses every probe (`CH:17300-17322`). §5 RISK 5-8, 12-13; §2 RISK 8.

12. **The boot-band filter fails CLOSED on the whole batch for up to 15 minutes.** While the band is open `BootBand::contains` is true for every slot (`resume.rs:975-981`, `BOOT_BAND_MAX_OPEN_MS` 15 min), and a 3×5 s probe failure drops the entire live batch including out-of-band rows (`CH:2185-2200`, `CH:16376-16396`). Related: the mint-first `committed_band_keys_sql` has no partition predicate and becomes an `idx_slot` scan that the 0092 runbook measured at Code 241/2 GiB for 100k slots (`CH:2579-2584`, `M/0093:36-42`) — a blocker to carry into the prod re-sort. §2 RISK 6, 13.

13. **Old-partition lane sheds are accounted but never repaired; `shed_ranges` and `trade_key_breaks` ledgers are best-effort.** RAM caps (400k rows, 150k/partition, 64 partitions) shed rows into a range+count ledger with no keys (`CH:1220-1242, 3600-3625`); `shed_redrive` never writes `recovered=1` (`shed_redrive.rs:45-60`); ledger writes have a 5 s timeout, DEBUG-level failure log, 3×250 ms at shutdown (`CH:3443-3470, 1629-1632`); `trade_key_breaks` has 10 s/no-retry/50k cap (`CH:15392-15462`). `pulse.transfers` old lane has no pre-existence filter so an ambiguous-then-shed chunk double-inserts (`CH:2905-2916, 3015`). `CH_TRADES_HOT_DAYS` (30) vs server MOVE TTL (60) is never cross-checked (`CH:1256-1280`). §1 RISK 9-10, 13; §2 RISK 10-11, 14.

14. **Stale one-shots and kill switches are baked into the prod manifest.** `ST_RESUME_FROM_SLOT=0` (since 09-09, removal condition never re-evaluated), `ST_ATH_AUTO_REPAIR=0` (its stated re-enable condition now appears met), `CH_COLD_COMPACT=1` (runs an OPTIMIZE pass every boot), `BACKFILL_7D=1` (2026-08-17 one-shot), `TRANSFERS_BACKFILL_FROM/TO` window that ended 2026-09-27, `GAP_QUEUE_BACKFILL_SCAN=1`, `TERMINAL_CANDLE_RING_MB=64` (vs ~480 MiB hydration plan), `HOLDER_DURABLE_TRUST=shadow` since 09-09; eight one-boot hooks are documented as `kubectl set env` with no completion guard; `ST_AI_CH_RO_PASSWORD` is required by st-api and the CH StatefulSet but absent from the encrypted secret key list; `CLICKHOUSE_PASSWORD` defaults to `trenchers_dev` when unset. §6 RISK 1-18, §1 RISK 14, §4 RISK 13.

15. **The frontend does not consume the authoritative live candle, and two chart arms are unguarded.** `live_bars`/`bar_reset` frames (2026-09-29) have no handler in `trenchers_fe/src`; the chart folds `terminal_trade` frames in arrival order and re-polls every 2 s, so same-slot fills flicker and late-fill resets never arrive; `stitchBarsContinuous` re-bridges bars the backend already bridged, erasing real pool-handoff discontinuities. `?unit=quote` has no dust/side-pool/10x guard and `?pool=` is uncached, unfloored and unbridged; a shed raw scan returns an empty 200 that the FE records as "no data". §4 RISK 9-11, 17.

**Not ranked but worth one line each:** `writer_epoch` fencing is forensic only (no reader filters on it, §2 RISK 12); `RestartReplay` lane is never stamped by a producer (§2 RISK 15); the idle `force_tick` never fires while non-trade events keep the channel non-empty (§1 RISK 15); `CANDLES_1S_TTL_DAYS` rewrites the shared table's TTL from any pod's env every boot (§3 RISK 13); `trades_ohlc` view flips 0123→0128 within one ensure (§3 RISK 18); staging with `GAP_HEAL_ENABLED=0` moves the watermark to the tip every minute and hides holes (§5 RISK 11); the StonkFun v1 backfill left 22,817 cards at an estimated birth over an anchored one (§5 RISK 15).
