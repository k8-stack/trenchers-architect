# 04 — Indexer outputs: derived state, ClickHouse writers, Redis publishers, jobs, HTTP

Status: DRAFT · 2026-10-29 · Stream 04 (platform audit, Phase 1B outputs) · Sources: backend `st-wt-audit-main` @ `d0dc05d9a` (prod runs `5a5c9f8a6`, 5 commits behind; none touches the files cited here unless stated), live read-only telemetry. Telemetry windows are stated on every number. The incident window starts 2026-10-29 17:40Z; baselines below use windows that end before it unless marked.

Raw outputs: `evidence/04-indexer-outputs/` (file names in brackets, e.g. `[ch-insert-queries-24h.txt]`).

## Summary

- **The indexer's output side is healthy at its own boundary and expensive behind it.** The ClickHouse writer queue peaked at 3.8 % of its 100,000 capacity in 7 d; one flush error in 7 d; zero dedup-probe failures; zero abandoned events; the durable write log (WAL) held 1 record, ≤ 1 s old [Verified, `prom-ch-writer-7d.txt`]. Event-to-ClickHouse-visible latency is p50 4.1 s, p99 10 s (7 d) because the trade writer batches for 5 s on purpose [Verified].
- **Write amplification sits inside ClickHouse, not in the indexer.** One `pulse.trades` flush (~1,000 rows, every ~4.6 s) fires 16 materialized views, mints ~17 new parts and writes ~4.8 MV rows per trade row (24 h, 10-28 12:00Z to 10-29 12:00Z) [Verified, `ch-insert-queries-24h.txt`]. About 22.8 k new parts/hour across `pulse.*` at 10-29 10:00Z–11:00Z, 58 % of them from the trades flush.
- **Both firing integrity alerts are old data, not a live writer fault.** `SettledDaysHoldDuplicateKeys` = 13 settled `pulse.trades` days 2026-07-31..08-13 frozen on the cold volume (never merge). A 1-hour sample on 08-05 has 31.3 % excess rows; the same sample on 10-27 has 0 [Verified]. `RollupDriftFromMintDaily` on prod = `candles_1m` on 2026-10-10 only (71.6 % of `mint_daily`), the known K1 repair loss from `architect/candles/`, still not restored. The `trader_pnl_daily` half of the alert is **staging**, not prod [Verified].
- **A second, silent candles_1m shortfall is growing.** Since 10-12, `candles_1m` holds 92.7–96.5 % of `mint_daily`'s trades (10-28: 92.7 %), down from 100.0 % on 10-08/10-09/10-11. The J9 floor is 90 %. In a 1-hour sample 8.2 % of trades are side-pool, which the main candle view excludes [Inferred cause]. J9 will page on a legitimate state within days (PA-04-03).
- **A live bug stops the holder backfill lane from ever reading its candidates:** a missing space in `holder_walk/lanes.rs:490` makes ClickHouse reject the query every 5 min (PA-04-01).
- **The Redis side is a single fat channel plus per-room binary frames plus a bot stream:** `signals:trades` 239 frames/s (XADD + PUBLISH), `room:events` ~2 k frames/s at ws-server (mean 804 B), `board:pulse` 9.7 ticks/s, `pulse:events` unmeasured at source. 2,000 pre-warm rooms (plus 29 viewed) fold every trade of their mint; 14 bar resolutions per room.
- **Postgres is almost absent from the indexer** (leader epoch row, config and identity reads). No hot-path Postgres write exists (PA-04-12).
- **Biggest unmeasured items:** per-channel Redis bytes (exec denied by the permission classifier; no indexer-side counter), CPU per derived structure, and the source of Redis `hset` at 5.2 k/s.

## Scope and method

In scope: everything `st-indexerd` produces after parse and fold: in-memory derived state, the ClickHouse writer path, Redis publishers, Postgres writes, background jobs, HTTP endpoints. Out of scope (other streams): Helius ingestion (02), registry and task model, memory and restart (03), Redis server audit (06), ClickHouse/PG schema audit (07), WS and frontend (08), bots (09), API consumers (10).

Method: read the choke point (`send_trade_and_stamp_with_pool_mode`), the writer (`persistence/clickhouse.rs`, `ch_wal.rs`), the bridges (`fanout/*.rs`), the rooms (`terminal/*.rs`), then measured with `prom_query`, `ch_query` on `system.query_log`, `system.query_views_log`, `system.part_log`, `system.tables`, `logs_query`, and `kubectl get` (env only; secrets filtered, `[indexerd-live-env.txt]`). `kubectl exec redis-cli` was **denied by the permission classifier** and was not retried. No Rust was compiled.

Reused prior work (cited, not redone): `architect/clickhouse-optimization/workload-map.md` (reads per family, 2026-09/10), `architect/candles/REPORT.md` + `HANDOVER.md` (K1..K8, 10-18 measurements), `docs/architecture/st-indexerd.md`, `terminal.md`, `terminal-rooms.md`. What changed since: see "Changes since prior packages" below.

Prod config in force [Verified, `kubectl get deploy st-indexerd`, 2026-10-29 ~18:00Z, image `5a5c9f8a6`, requests 3 CPU / 13.8 GiB, limits 7 CPU / 20 GiB]: `CH_WRITER_MAX_BATCH_AGE_MS=5000`, `CH_SMALL_TABLE_BATCHING=1`, `CH_SMALL_TABLE_MAX_BATCH_AGE_MS=5000`, `CH_SHED_LEDGER_HEARTBEAT_MS=20000`, `CH_LIVE_LANE_DEDUP=1`, `CH_MINT_DAILY_WRITE_FOLD=1`, `CH_DURABLE_LOG_DIR=/var/lib/st-indexerd/chlog`, `CH_DURABLE_LOG_MAX_BYTES=51539607552` (48 GiB), `HOLDER_DURABLE_TRUST=off`, `HOLDER_HYDRATE=0`, `COHORT_REDERIVE=off`, `COHORT_SCAN_MARKS=on`, `CANDLE_1M_BACKFILL=1`, `ST_RESUME_FROM_FRONTIER=1`, `ST_BOARD_PAGES=1`, `ST_DATA_QUALITY=on`, `CH_QUERY_MEM_BYTES=4000000000`. `CH_WRITER_BATCH_SIZE` is not set, so the default 5,000 rows applies (`clickhouse.rs:945`).

## 1. The fill: one trade, every structure it touches

The single choke point for every live venue is `send_trade_and_stamp_with_pool_mode` (`bin/st-indexerd.rs:281-577` @ d0dc05d9a) [Verified]. For one landed (`lands = true`), non-side-pool trade it does, in order:

| # | Step | Where | Notes |
|---|---|---|---|
| 1 | Settle block time | `trade_block_time::settle` (`st-indexerd.rs:297`) | |
| 2 | Stamp trade-time SOL/USD | `sol_usd_history::stamp_trade_time_rate_cached` (`:308`) | cache lookup, no I/O on the hot path |
| 3 | Stamp canonical pool price | `canonical_price::stamp_pool_price` (`:324`) | the one number candles will fold |
| 4 | Router attribution, network fee, tx index, fee legs, global fees | `:340-446` | |
| 5 | Trade-leg bound verdict (`lands`) | `trade_leg_bound::refusing_class` | refused rows are quarantined, not inserted |
| 6 | Main-pool verdict | `candle_main_pool::decide_live` (`:455-475`) | |
| 7 | Pro-trader note | `pro_trader_reconciler::note_axiom_trader` (`:509`) | drained every 30 s |
| 8 | Own-fill stamp offer | `own_fill_stamp::offer_from_record` (`:512`) | only the user's own fills |
| 9 | Card ATH raise + live-retract note | `room_feed::raise_card_ath_from_record` (`:521`) | |
| 10 | Pin card price/header | `room_feed::pin_card_price_from_record` (`:538`) | |
| 11 | Feed Token Room(s) | `room_feed::feed_rooms_from_record` (`:545`); pool rooms (`:548`); trader book (`:553`) | gated, see 2 |
| 12 | Memory-first candle input | `memory_tail::prepare` (`:577`), `commit()` only if the channel accepted | |
| 13 | **Writer channel** | `ch.try_send(WriterEvent::Trade(rec))` (`:570`) | non-blocking; drop = frontier regresses |
| 14 | Retract/published note, decode-funnel counters | `live_retract::note_published_key` | |

The registry card update (counters, price, phase, signals fold, pulse event) happens earlier, in `registry/mod.rs::handle_trade_with_curve_source` (`:17026`), and the parse stage (03) precedes both [Verified from call structure; `handle_trade` body not re-traced here]. The registry's in-process `broadcast` channels then feed the Redis bridges (section 5).

### 1.1 Structures one fill is folded into (work amplification)

| Structure | Kind | Per-fill work | Gate | Evidence |
|---|---|---|---|---|
| Registry card (price, counters, ATH, phase, supply facts) | RAM | O(1) per trade | all mints in registry | `registry/mod.rs:17026` |
| Exact-counters overlay (BASE + COMMITTED + OVERLAY) | RAM | O(1) + a committed-row event later | cards with exact store on | `registry/exact_counters.rs:1-30` |
| Card ATH on candle basis | RAM | O(1) | landed rows | `room_feed.rs:312` |
| Signals frame (every trade, seq-stamped) | RAM + Redis | one `StampedSignalsEvent` | only if a subscriber exists (`handle_trade_skips_signal_fold_without_subscribers`, `registry/mod.rs:66241`) | `fanout/signals_bridge.rs` |
| `pulse:events` Trade/PriceUpdate | RAM + Redis | keyframe/delta decision per mint | always | `fanout/redis_bridge.rs:75` |
| Board state (new / final_stretch / migrated, 60 cards each) | RAM | 250 ms coalesced diff | rows on the board only | `board_publisher.rs:1-45` |
| Token Room fold: trades tape, stats, holders, 14 live-bar resolutions, marks patch | RAM | per-room, per-resolution open bar | mint viewed OR has a warm room (`room_feed.rs:975-985`) | `room_bars.rs:60` |
| Pool rooms (side pools) | RAM | per pool | pool-live flag | `room_feed.rs:844-880` |
| Trader book (lifetime per-wallet aggregate) | RAM | per fill if the book is open for the mint | read tokens only | `trader_book.rs:1-30` |
| Memory-first candle tail | RAM | candle verdict again, short window | landed rows | `memory_tail.rs:1-45` |
| Live-retract ledger | RAM | one key | all published rows | `live_retract` (called `:586`) |
| Slot ledger / persist frontier | RAM | one counter | all rows | `note_live_trade_send` (`:2632`) |
| Wallet index / own fill / wallet-tx publish | RAM + Redis | per tracked wallet | wallet match | `fanout/wallet_index.rs` |
| `pulse.trades` row | ClickHouse | one row, ~185 B on disk | landed | section 3 |
| 16 ClickHouse MVs fed by that insert | ClickHouse | ~4.8 MV rows per trade | always | section 3.3 |

The candle OHLC verdict (`candle_verdict`) is evaluated at least four times for one fill: in the room feed, in `memory_tail`, in the ClickHouse candle views, and again in the repair/backfill lanes that rebuild the same rows [Verified for room_feed and memory_tail (`memory_tail.rs:23-30` says it re-uses the room's fold and `candle_verdict`); ClickHouse MV by migration `0009_candles.sql` and `0136_candles_quote.sql`]. The design comments are explicit that this is deliberate (live bar and stored bar must agree by construction). The cost is two implementations kept in lock-step by golden tests (`terminal/candle_fold_golden.tsv`, `candle_price_golden.tsv`), not duplicated I/O.

## 2. Derived state computed in memory

### 2.1 Candles and live bars

- **Stored candles are not folded in the indexer at all.** `pulse.candles_1s`, `candles_usd_1s`, `candles_q_1s`, `pool_candles_1s` and their 1 m cascades are ClickHouse materialized views on `pulse.trades` (section 3.3). The indexer only stamps the inputs (price, trade-time SOL/USD, `ohlc_main`, side-pool flag) [Verified, `canonical_price`, `st-indexerd.rs:324`].
- **Live bars (rooms).** Each room folds an open bar at 14 resolutions `[1,5,15,30,60,180,300,900,1800,3600,14400,21600,43200,86400]` seconds (`room_bars.rs:60-62`) and emits `live_bars` once per coalesce tick (`room_bars.rs:1-30`). Guard rules (`ohlcv_violation`) refuse malformed bars and send `bar_reset`. Open/close follow arrival order, ClickHouse follows `(slot, signature hash, event_index)` order, so the two can differ for same-bucket trades; `candle_revision` repairs by reloading (`candle_ring.rs:30-45`, `room_feed.rs:1139-1250`) [Verified from comments].
- **Memory-first tail.** `memory_tail` keeps each landed row's candle input per mint for a short window so `/candles` can serve the seconds before the batch is flushed; the memory bar wins a bucket only when it has at least as many trades (`memory_tail.rs:1-45`).
- **Closed-candle ring.** `TERMINAL_CANDLE_RING_MB=64`: a byte-capped memo of settled ClickHouse bars; measured ring hit 35 % (136 entries, 5.4 MB of 64 MB) on 10-18 (`architect/candles/REPORT.md` P5) [prior, not re-measured].
- **USD leg.** The USD candle rung prices each row at the trade-time rate stamped at `st-indexerd.rs:308`; a row stamped with `sol_usd = 0` yields a USD bucket with trades and no price (candles K3: 14,042 trades on 10-18 after the 17:12Z stall) [prior, K3 still open per `HANDOVER.md`].
- **Rooms in RAM:** `rt_rooms_active_by_class` = `prewarm 2000`, `viewed 29`; `rt_rooms_cap 2000` (prod, 2026-10-29 ~18:00Z) [Verified]. Pre-warm keeps the top 120 rows of each of 5 Discover boards plus the visible set warm (`terminal/prewarm.rs:20-40`), so roughly 2,000 mints fold every trade although 29 are being viewed (PA-04-06).

### 2.2 Holders and transfers

- Holders come from a separate **token-account stream**, not from trades (`holder_stream.rs`, `holder_ledger.rs`, `holder_book.rs`). The ledger keeps cohort membership and owner balances in RAM; the durable image goes to `pulse.holder_state` (per owner), `holder_book_meta`, `holder_snapshots`, and `registry:ledger` in Redis (hourly full rewrite, dirty books every 20 ticks: `snapshot.rs:56-70`) [Verified].
- `pulse.holder_state` is the highest-volume non-trade table: **423 rows/s (7 d mean)**, 25.5 M rows/day, 3.2 GiB/day written, 345 M rows / 18.75 GiB stored. Reads of it: **1,865 queries/day, 21.6 GiB** (10-28 12:00Z to 10-29 12:00Z). With `HOLDER_DURABLE_TRUST=off` and `HOLDER_HYDRATE=0` the stored rows are not trusted or used to hydrate [Verified env]; their only consumers are the verification and read-back lanes (PA-04-05).
- Transfers: `transfers_live.rs` writes `pulse.transfers` at 46.6 rows/s (7 d), 0.24 inserts/s, ~250 rows/insert; reads are mostly job-driven (cohort backfill, consistency jobs: ~13 GiB in 10-29 00:00Z–12:00Z) [Verified].

### 2.3 Buy/sell/lifetime counters

`registry/exact_counters.rs` (8,156 lines): card counters = `BASE` (lifetime sums of `mint_daily` read once at an exact cut) + `COMMITTED` (rows the CH writer committed after the cut, folded by the same MV) + `OVERLAY` (live, not yet durable, keyed by `(signature, event_index)`); an abandoned slot removes its overlay fills (`exact_counters.rs:1-30`) [Verified]. The reconcile lane (`counters_reconcile`) is a post-write audit: `shape=counters_reconcile` 920 queries / 48.5 GiB in 10-29 00:00Z–12:00Z, avg 133 MB memory per query [Verified]. A per-mint history too large for the per-query budget fails and backs off exponentially: live log 2026-10-29T17:58:01Z "counter rebuild persistently failing ... fails=3 next_retry_secs=1200" [Verified; incident window].

### 2.4 ATH

Card ATH is raised on the candle basis at the choke point (`room_feed::raise_card_ath_from_record`, `st-indexerd.rs:521`). The seed and repair lanes read ClickHouse: `mint_daily.high` (view `mint_daily_high_mv`, migration 0174), `candles_1m_day_high`, `candles_1m_last_close`, and a one-time fold (`ath_high_fold.rs`). The candles package measured the ATH lanes at 10.95 TB/day on 10-18; issue 7 moved the lane to `candles_1m` on 10-28 11:18Z (memory index). In the 10-29 steady window no ATH shape is among the top 16 readers [Verified, `ch-select-by-shape-steady-12h.txt`]. An ATH read still times out in the incident window ("ATH lane mint_daily read failed ... Timeout exceeded: elapsed 5.14 s", 17:58:19Z) [Verified, incident].

### 2.5 Trader PnL, cohorts, KOL

- **Trader PnL:** ClickHouse MV `trader_pnl_daily_mv` (14.7 M MV rows/24 h) plus an in-RAM per-token **trader book** (`terminal/trader_book.rs`) joined to ClickHouse at a proven seam (`trader_rollup::read_seed`). Reads: `trader_pnl_daily` 258 queries/day, 110 GiB; `trader_pnl_check` 1,276 queries, 80 GiB (24 h). Prod drift gauge `st_indexer_integrity_rollup_drift_days{rollup=trader_pnl_daily}` = 0 [Verified].
- **Cohorts:** `pulse.cohorts` is written 8.3 rows/s (7 d, 123 rows/insert). Cohort scans (`cohort_backfill`, `cohort_birth`) read `trades_marks`/`trades_unpriced`/`transfers`. On 10-28 12:00Z–22:59Z the **one-off `cohort_rederive` job** read 5.55 TiB in 213,542 queries (430–585 GiB/h); it is zero from 10-29 00:00Z and `COHORT_REDERIVE=off` now [Verified, `ch-select-by-shape-24h.txt`]. Steady cohort_backfill is ~0.36 TiB/day-equivalent.
- **KOL identity** (`kol_identity.rs`): a read-only Postgres pool load, 10 s read timeout (`:186`), not a writer [Verified].

### 2.6 Bot signals, board pages, pulse events

- `signals_bridge.rs` publishes every stamped signals frame on `signals:trades` and mirrors it with XADD into `signals:frames` (capped, maxlen 30,000) inside the same leader-fenced Lua script as the PUBLISH (`signals_bridge.rs:1-60`, `live_fence.rs`). Measured **238.8 mirrored frames/s** (6 h to 10-29 ~18:00Z) [Verified]. At that rate 30,000 entries retain ~125 s [derived].
- `live_fence.rs` (1,685 lines) is the leader-fenced publish layer: every publish is Lua-guarded (`GET <lock> == instance_id` then `PUBLISH`), so a stale leader cannot publish (`board_publisher.rs:25-35`). Board: 9.63 ticks/s, 9.73 successful publishes/s, zero ambiguous/fenced/io/timeout (6 h) [Verified].
- `data_quality.rs` (3,188 lines) attaches a per-frame verdict at publish time (`ST_DATA_QUALITY=on`).

## 3. The ClickHouse writer path

### 3.1 Structure

One dedicated writer task drains a bounded `mpsc<WriterEvent>` (capacity 100,000, `clickhouse.rs:162`; 31 `WriterEvent` variants, `st-indexer-core/src/writer.rs:152`). It batches per table and inserts with the `clickhouse` crate's `Inserter` over HTTP (`clickhouse.rs:1-58`). Trades are the firehose; creates, graduations and ~20 small tables share the same task [Verified].

| Knob | Value | Source |
|---|---|---|
| Channel capacity | 100,000 events | `clickhouse.rs:162` |
| Trade batch rows | 5,000 (default; env unset), clamp 100..100,000 | `clickhouse.rs:945-950` |
| Trade batch age | **5,000 ms** (env) – default 1,000 ms | `clickhouse.rs:957`, env |
| Small-table batch age / rows | 5,000 ms / = trade rows | `clickhouse.rs:1027-1044`, env |
| Shed-ledger heartbeat | 20 s | env |
| INSERT settings | `max_insert_threads=1`, `max_insert_block_size=100000` | `clickhouse.rs:5565` |
| Retry | 3 retries, 1 s / 4 s / 16 s (~21 s total) per batch, then WAL head-of-line retry | `clickhouse.rs:1194-1218`, `ch_wal.rs:1-40` |
| Block idempotence | content-derived `insert_deduplication_token` + `deduplicate_blocks_in_dependent_materialized_views=1` | `clickhouse.rs:39-48, 9507-9515` |
| WAL | local checksummed fsynced log on the pod PVC, 48 GiB cap, stuck rule 1,800 s | `ch_wal.rs:48-80` |

Measured batch shape (trades): 784 parts/hour at 10-29 10:00Z–11:00Z = one flush per 4.6 s, 873 rows per part [Verified, `part_log`]; 18,796 trades inserts in 24 h, ~973 rows per insert (derived: 18.3 M rows / 18,796). Age-bound, not size-bound: the 5,000-row cap is never reached at 134–330 rows/s (7 d, 6 h-step range, `prom-trades-rows-7d.txt`).

Note on a metric discrepancy: `st_indexer_ch_inserts_total{table="trades"}` = 0.40/s (7 d) while `query_log` and `part_log` show 0.22/s. The counter probably counts both inserter commits and another path; not resolved [Unknown].

### 3.2 Tables written directly by the indexer (24 h, 10-28 12:00Z to 10-29 12:00Z)

[Verified, `ch-insert-queries-24h.txt` and `prom-ch-writer-7d.txt`]. `written_rows` in `query_log` includes MV output.

| Table | Rows/s (7 d) | Inserts/day | Rows/insert | Avg / p99 ms | Parts/h (10-29 10–11Z) |
|---|---:|---:|---:|---|---:|
| trades (+16 MV targets) | 284.8 | 18,796 | ~973 trades (5,632 incl. MV rows) | 668 / 1,118 | 784 each |
| holder_state | 422.9 | 18,151 | 1,406 | 3 / 24 | 690 |
| transfers | 46.6 | 17,019 | 250 | 3 / 14 | 707 |
| trades_unpriced | 16.5 | 16,831 | 77 | 4 / 11 | 719 |
| pools | – | 17,507 | 286 | 3 / 11 | 721 |
| slot_expected | 9.0 | 16,715 | 24 | – | 695 |
| cohorts | 8.3 | 10,982 | 123 | 4 / 35 | 357 |
| holder_book_meta | 4.7 | 19,198 | 17 | – | 696 |
| token_card | 4.3 | 16,659 | 12 | 3 / 14 | 694 |
| quote_price_log | – | 16,830 | 39 | 2 / 12 | 704 |
| token_completeness | – | 26,878 | 4 | 1 / 10 | 1,163 |
| creates / fee_claims / dex_checked / coverage | 0.77 / 0.71 / 0.57 / 0.54 | 15,225 / 9,134 / 12,731 / 10,981 | 3 / 4 / 2 / 2 | 1–3 | 606 / 327 / 527 / 445 |
| watermark | 0.085 | – | 1 | – | 402 |

Small tables still create ~9.5 k parts/hour (42 % of ~22.8 k) at 1–12 rows per part for ten of them. TRE-4218 batching (5 s) is on, yet `token_completeness` 1,163 parts/h at 4 rows, `creates` 606 at 3, `dex_checked` 527 at 2, `coverage` 445 at 3, `watermark` 402 at 1 show the batching does not reach every writer [Verified, `part_log`; the cause (a separate insert path) was not traced → PA-04-04].

Failure accounting (7 d to ~18:00Z): `st_indexer_ch_flush_errors_total` +1.0; `dedup_probe_failures_total` +0; `writer_abandoned_events_total` +0; `channel_fill_ratio` max 0.038 over all prod pods; WAL unacked records max 1, oldest unacked ≤ 1 s, WAL size 760 KB [Verified].

### 3.3 What one trades flush triggers (the materialized-view fan-out)

`system.tables.dependencies_table` for `pulse.trades` lists nine direct views; four candle tables each cascade to a 1 m view, and two more 1 m views hang off the same insert [Verified, 2026-10-29 ~18:00Z]:

```
pulse.trades --> trades_marks_mv, mint_daily_mv, mint_daily_gfee_mv, mint_daily_high_mv,
                 trader_pnl_daily_mv, candles_1s_mv, candles_usd_1s_mv, candles_q_1s_mv,
                 pool_candles_1s_mv
candles_1s --> candles_1m_mv, mint_price_summary_mv ; candles_usd_1s --> candles_usd_1m_mv
candles_q_1s --> candles_q_1m_mv ; pool_candles_1s --> pool_candles_1m_mv
(+ candles_1m_day_high_mv, candles_1m_last_close_mv, fired in the same insert; source table not resolved)
```

Rows written by each view (24 h, 10-28 12:00Z to 10-29 12:00Z, `query_views_log`, 18,796 invocations): trades_marks 19.8 M (5.13 GiB), trader_pnl_daily 14.7 M (2.90 GiB), candles_1s 6.76 M, candles_usd_1s 6.76 M, pool_candles_1s 6.38 M, candles_1m 3.69 M, candles_usd_1m 3.69 M, pool_candles_1m 3.53 M, day_high 3.45 M, last_close 3.44 M, mint_daily 3.33 M, gfee 3.33 M, price_summary 3.27 M, mint_daily_high 3.27 M, candles_q_1s 1.06 M, candles_q_1m 0.77 M. Total 87.5 M MV rows against ~18.3 M trade rows = **~4.8 MV rows per trade** [derived]. Cost per view per invocation: candles_q_1s 139 ms, candles_usd_1s 59 ms, candles_1s 56 ms, pool_candles_1s 34 ms, mint_daily_high 20 ms, the rest ≤ 5 ms. The whole trades insert averages 668 ms, p99 1.1 s [Verified].

Parts: `mint_daily` gets three parts per flush (2,352 parts/h, 153 rows each; mint_daily_mv + gfee + high), the others one each; ~17 parts per trades flush, 13.3 k parts/h from this path [derived from `part_log`].

On disk (2026-10-29 ~18:00Z, `system.tables`): trades 2.351 B rows / 404.8 GiB (185 B/row); trades_marks 621 M / 48.5 GiB; trader_pnl_daily 370 M / 33.4 GiB; candles_1s 264 M / 17.2 GiB; candles_1m 105 M / 5.8 GiB; mint_daily 16.2 M / 2.7 GiB.

### 3.4 Ordering, dedup and idempotency

1. **Within a table:** one writer task, so order of events in the channel = order of insert, except that each table has its own buffer and flush clock; `TradeFlush` and `*Durable` events are explicit barriers (`slot_gate.rs:26-45`, `clickhouse.rs` ack events) [Verified].
2. **Across tables:** no transaction. A trade row, its MV rows and its `trades_marks` row commit together in one insert; `trades_unpriced`, `token_card`, `holder_state` etc. are independent inserts and can land before or after.
3. **Dedup layers on the trades lane**, in the order they run: (a) boot-band existence probe while a `from_slot` replay band is armed (`clickhouse.rs:21976-22050`, fail-closed, ruling R12); (b) committed-frontier probe for any row at or below the last flushed slot (`:22062`, `CH_LIVE_LANE_DEDUP=1`, fail-open, counts the cells it distrusts into the rollup repair ledger); (c) block-level `insert_deduplication_token`; (d) ReplacingMergeTree key `(slot, signature, event_index)` at merge time; (e) the WAL replay filter for adopted logs [Verified, comments and code]. Because additive MVs fold the second copy of a re-inserted key, (a), (b), (c) exist to stop it before it reaches the MVs.
4. **Failure of one batch:** after ~21 s of retries the WAL keeps retrying the same record head-of-line with capped 30 s backoff; deterministic rejections go to `quarantine/` and the persist frontier regresses to the batch's minimum slot so gap heal replays from the chain (`clickhouse.rs:22082-22130`, `ch_wal.rs:1-35`) [Verified]. The room fed from a lost batch is reloaded (`candle_revision::note_lost_batch_scoped`).

### 3.5 Backpressure when ClickHouse is slow

- Live hot path: `ch.try_send` (non-blocking). A full channel returns an error, `note_live_trade_send` holds the persist frontier and revises the room, and the gap healer replays from chain (`st-indexerd.rs:570, 2632`; `clickhouse.rs:11-22`) [Verified]. The ingest loop is never stalled by a slow ClickHouse.
- Off-hot-path producers (`chain_catchup`) block up to 2 s and then drop with a counter (`clickhouse.rs:15-22`) [Verified].
- Measured: the channel never exceeded 3.8 % in 7 d, so this path has not been exercised in the baseline. It is **untested under a sustained ClickHouse stall** [Unknown]. The incident window (from 17:40Z) shows ClickHouse timeouts on interactive and background reads (8 s top-traders, 5 s ATH) but `PersistTradeFailed` evidence was not pulled for this stream (that is 12/13's accounting).

### 3.6 What is lost on a crash between fold and flush

- **Rows in the writer's in-RAM batch** (up to the 5 s age bound, ≈ 1,000 trade rows at 200 rows/s) and rows still in the channel are not in the WAL: the WAL records each INSERT payload when the writer sends it (`ch_wal.rs:1-35`). Recovery is the persist frontier: `ST_RESUME_FROM_FRONTIER=1` makes the successor resume the stream from the last CH-committed slot and the boot-band filter drops rows the old pod already stored [Verified from comments and env; end-to-end restart not re-run here, owned by 03].
- **Records in the WAL** are adopted by the next leader before its first insert (`ch_wal::adopt_due`, called at `clickhouse.rs:21960`), trades and transfers through an existence filter, fold records never (their cells go to rollup repair) [Verified].
- **RAM-only derived state is lost**: rooms (including the live bar and tape), memory tail, the trader book, the exact-counter overlay, the live-retract ledger, signals/pulse sequence counters, `OPEN` bars. Cards are restored from `registry:snapshot` in Redis (written every 1 s for dirty cards, full anti-entropy pass hourly: `snapshot.rs:56-100`) [Verified]. Memory index records that restarts distrust cards and trigger lifetime scans (issue 1, 10-27); that is the mechanism behind the `cohort`/`counters` read bursts, not re-measured here.
- The crash window for **small tables** is ≤ 5 s plus the ack-barrier rule (`CoverageDurable`, `TokenCardDurable`, `HolderStateDurable`): their producers keep work pending until the writer force-commits (`slot_gate.rs:36-45`).

### 3.7 Insert-path capacity (not measured under load)

At the baseline the trades insert path runs 0.22 inserts/s × 0.67 s = ~15 % duty of one serialized stream [derived]. ClickHouse merge pressure is the more likely ceiling than writer CPU: 22.8 k new parts/hour is 6.3 parts/s, and 120 frozen cold partitions exist (3.7). No controlled benchmark was run; see Measurements not available.

### 3.8 Duplicate-key and rollup alerts: writer paths that could cause them

`SettledDaysHoldDuplicateKeys` (`consistency-alerts.yaml:546`, `expr: max by (namespace, table)(st_indexer_integrity_duplicate_days) > 0`, `for: 0s`, critical) and `RollupDriftFromMintDaily` (`:563`) are produced by pass J9 (`history_integrity.rs:570 run_j9`, every ~6 h: log lines 06:00/06:02Z and 12:09/12:11Z on 10-29).

**Duplicate keys [Verified live]:** `duplicate_days{table=trades}` = 13; `worst_excess_ppm` = 584,998 (58.5 %); `frozen_partitions` = 120; days `20260813 … 20260731` (Loki 2026-10-29T12:09:14Z). transfers and wallet_transfers 0. Direct sample: 2026-08-05 04:00–05:00Z has 934,996 physical vs 711,946 distinct `(signature, event_index)` rows (31.3 % excess); 2026-10-27 04:00–05:00Z has 699,191 vs 699,191 (0 excess) [`j9-alerts.txt`].

Mechanism [Verified from `docs/runbooks/data-integrity-dedup-repair.md`, migrations 0018/0021/0022]: a key written twice merges away on the hot volume; on the cold blob volume `prefer_not_to_merge = 1`, so partitions that were evicted before they merged hold their duplicates forever, and every additive MV that folded the second copy stays inflated. The runbook measured trades 08-01..08-11 at 1.10–1.63 rows per key on 2026-10-05; the alert now names 07-31..08-13. The repair (`scripts/data-integrity-dedup-repair.sh`, owner-run) has not been run, or the days would clear [Inferred; nothing in the metrics shows a run].

Writer paths that produced the duplicates, ranked by code evidence:
1. **Replays without an existence filter** before 2026-09-03 (the boot-band filter, commit `f172861c0`) and 2026-09-19 (committed-frontier filter; its symbol first appears in history at merge `c6e628e6e`): reconnect replay, `chain_catchup` racing live, restart replay, gap heal and the seven-day backfill all re-inserted keys that were already stored. All 13 days predate both dates [Verified by git dates].
2. **Fail-open path today:** if the committed-frontier probe cannot answer, the batch is inserted unfiltered and every rollup cell it names goes to the repair ledger (`clickhouse.rs:22082-22130`). Probe failures in the last 7 d = 0 [Verified], so this path has not produced duplicates in the baseline week.
3. **Writers outside the live lane** (`candle_repair`, `trader_pnl` rebuild, `transfers_backfill`, `seven_day_backfill`, `cohort_*` jobs) insert through the same function but are tagged by origin; their dedup rule is the ledger plus token, not the live-lane probe. The `candle_backfill` lane (`CANDLE_1M_BACKFILL=1`) inserted 23.6 M rows into `candles_1m` + 3 targets in one 68.7 s statement during the 24 h window (`ch-insert-queries-24h.txt`) [Verified]; whether it re-folded any already-correct day was not checked [Unknown].

**Rollup drift [Verified live]:** `rollup_drift_days{rollup=candles_1m}` = 1, `worst_ppm` 283,848 for day 20261010 (Loki 12:11:57Z). The `ALERTS` series shows 3 firing instances of this alert: prod candles_1m, **staging** candles_1m (18 days) and **staging** trader_pnl_daily (41 days); prod trader_pnl_daily = 0. The 10-10 gap is candles K1: the repair DELETEd 1,429 mints' candles, the re-insert hit the 3.73 GiB memory limit five times, nothing restores it (`architect/candles/REPORT.md` K1; 5.26 M of 18.54 M trades missing; `ch_query` today: `candles_1m` 13,275,646 vs `mint_daily` 18,537,460 = 0.7162) [Verified, still unrestored 19 days later].

**New: a gradual shortfall since 10-12 [Verified numbers, Inferred cause].** Ratio `candles_1m trades / mint_daily trades` by day: 10-08 1.0002, 10-09 1.0004, 10-10 0.7162, 10-11 1.0000, 10-12 0.9634, 10-13 0.9445, … 10-26 0.9423, 10-27 0.9292, 10-28 0.9270. In the hour 2026-10-28 10:00–11:00Z, `pulse.trades` has 548,945 rows with `ohlc_side_pool=0` and 49,039 (8.2 %) with `=1`. `ST_STORE_SIDE_POOL_TRADES=1` and `CANDLES_POOL_SCHEMA=1` are set and the main candle view excludes side-pool rows, which `mint_daily` counts. If the side-pool share is the whole gap, the J9 hole floor (`CANDLE_HOLE_RATIO_PPM = 900,000`, `history_integrity.rs:122`) will trip when side-pool share passes 10 % even though nothing is lost. The test needs the MV definition read against `ohlc_side_pool` for one day [Hypothesis → named evidence: `SELECT countIf(ohlc_side_pool=1)` per day vs `mint_daily − candles_1m`].

## 4. Persistence plane (diagram)

```mermaid
flowchart LR
  subgraph HOT["st-indexerd hot path (one leader pod)"]
    PARSE["parse + registry fold<br/>registry/mod.rs:17026"] --> CHOKE["send_trade_and_stamp_with_pool_mode<br/>st-indexerd.rs:281"]
    CHOKE -->|"try_send (non-blocking)"| CH_Q[("mpsc WriterEvent<br/>cap 100,000<br/>peak fill 3.8 %/7d")]
    CHOKE --> MT["memory_tail / rooms / trader_book<br/>(RAM only)"]
    OTH["holder_stream, transfers_live, cohorts,<br/>token_card, coverage, slot ledger"] -->|"WriterEvent"| CH_Q
  end
  CH_Q --> WR["writer task<br/>batch 5000 rows or 5 s<br/>clickhouse.rs:945-1044"]
  WR --> FILT["boot-band probe, committed-frontier probe<br/>:21976, :22062"]
  FILT --> WAL[("ch_wal on PVC<br/>48 GiB cap, fsync<br/>ch_wal.rs")]
  WAL --> INS["INSERT + dedup token<br/>avg 668 ms, p99 1.1 s"]
  INS --> TR[("pulse.trades<br/>2.35 B rows, 405 GiB")]
  TR -->|"9 direct MVs"| MV["16 MV targets<br/>candles 1s/1m x4 families, marks,<br/>pnl, mint_daily x3, price_summary,<br/>day_high, last_close"]
  WR -->|"small-table inserters"| SMALL[("holder_state 423 r/s, transfers 47 r/s,<br/>trades_unpriced, cohorts, token_card, ...")]
  WR -.->|"on terminal failure: frontier regresses"| FR["PersistFrontier"]
  FR -.->|"replay from chain"| HEAL["gap_heal / chain_catchup / resume"]
  HEAL -->|"same channel, 2 s block max"| CH_Q
  SNAP["registry snapshot task 1 s<br/>dirty cards; hourly full"] --> RED[("Redis registry:snapshot,<br/>registry:ledger")]
  JOBS["background jobs (section 7)"] -->|"INSERT / SELECT"| TR
```

Legend: solid = verified connection (code read and/or metric); dashed = verified in code but not exercised in the baseline (no terminal failure in 7 d), so behaviour under load is inferred. Numbers are 7 d or 24 h baselines ending before 17:40Z 2026-10-29.

## 5. The Redis bridge: publication plane

### 5.1 Channels the indexer publishes

| Channel / key | Producer | Format | Batch | Rate (measured) | Source |
|---|---|---|---|---|---|
| `pulse:events` | `fanout/redis_bridge.rs` | `<mint>\|<JSON>`; full `Trade` keyframe (~3.4 kB, per code comment) every 10 s per mint, else `PriceUpdate` delta; 16,384-event broadcast buffer | pipeline up to 128 | not measured at source; see below | `redis_bridge.rs:64, 70, 75`; `broadcast.rs:37` |
| `room:events` | `fanout/room_bridge.rs` | `<mint>\|<msgpack RoomFrame + pub_ms>` | up to 256 per round trip | ws-server `ws_room_frames_total` ~1,990 frames/s, mean 804 B (24 h); whether this counts frames received from Redis or frames sent to sockets was not checked | `room_bridge.rs:48, 80-90`; `ws_room_frames_total` (direction unchecked) |
| `board:pulse` | `board_publisher.rs` | ticks (net diffs, 250 ms coalesce, ≤ 180 cards) and snapshots every 10 s | 1 per tick | 9.6 ticks/s; 9.7 publishes/s ok, 0 failed | `board_publisher.rs:1-45` |
| `signals:trades` + `signals:frames` stream | `fanout/signals_bridge.rs` | JSON + stamps + data-quality verdict; XADD maxlen 30,000 in the same Lua script | batched loop shared with pulse | 238.8 mirrored frames/s | `signals_bridge.rs:1-77` |
| `price:updates` (SOL/USD) | `oracle.rs` | `{mint, price_usd, expires_at_ms}` on ≥ 1 bp move or 30 s heartbeat; also `price:SOL_USD` key | 1 | ≤ 0.5/s by 2 s tick cap | `oracle.rs:1770-1800` |
| `registry:snapshot`, `registry:ledger`, `registry:meta` | `persistence/snapshot.rs` | HSET fields = gzipped JSON per mint, chunks of 2,000 fields, 10 ms pacing | dirty cards each 1 s; full pass hourly; ledger every 20 s dirty / hourly full | not measured | `snapshot.rs:44-100` |
| `bots:candidates`, wallet streams | `wallet_index.rs`, `own_fill_stamp.rs` | per tracked-wallet fills | per fill | not measured | `fanout/*` |

Redis server totals for context (all clients, not only the indexer; 24 h to 10-29 ~17:30Z, `[prom-redis-24h.txt]`): PUBLISH 3,726/s, HSET 5,161/s, GET 816/s, EVALSHA 800/s, XADD 256/s; net in 27.2 MB/s, out 13.3 MB/s. XADD 256/s vs signals 239/s means the signals stream is ~93 % of all XADDs [Inferred]. PUBLISH minus signals (239), room (~1,990) and board (~10) leaves ~1,490/s for `pulse:events` plus other services [Inferred]. The 5.2 k HSET/s is **not** the indexer: its only HSET callers are the snapshot (per-second dirty cards, chunked) and the ledger; the source of 5 k/s is not attributed here [Unknown] (candidates: ws-server viewer-key presence, `rt_room_viewer_keys`; settle with `CLIENT LIST` + `SLOWLOG GET` by a stream with exec rights).

### 5.2 Drop and hand-back behaviour

- **Leader fencing:** every publish is fused with a server-side `GET lock == instance_id` check (Lua). `FencedOut` makes the bridge exit without publishing the rest; `LockVacant` drops the batch, keeps running, and the keyframer is told the ATH was not delivered (`redis_bridge.rs:936-960`) [Verified].
- **Broadcast lag:** the bridge drains `tokio::broadcast` greedily; `Lagged(n)` is counted under `other` and the bridge emits a **global resync** control frame so every browser reconciles once (`redis_bridge.rs:652-672, 757-775`). Measured: **5.14 M `lagged` drops in 7 d** (2.94 M `room_stats` at the produced hop; 2.20 M `other` at the published hop); 10-26 18:14Z to 10-27 18:14Z alone 3.09 M (the OOM-flood day); the other days 2.5 k–0.70 M; last 24 h 246 k published-hop drops = 2.9 events/s [Verified, `rt-events-dropped-7d.txt`]. Each lag event costs every connected client a resync; this is consistent with the firing `PulseLossForceRefreshStorm` alert [Inferred; alert body not read].
- **Quality floor:** 6.0 M frames dropped by the data-quality gate in 7 d (`pulse_trade` 2.99 M, `pulse_metadata` 2.52 M, `pulse_migrated` 0.49 M). Intended, but it is 1.2× the lag count and runs after the frame was built [Verified].
- **Room feed gate:** 12.87 M `room_trades` refused at ingest as `not_viewed` in 7 d (mint neither viewed nor warm). 2.1 trades/s on average are dropped before any room fold [derived: 12.87 M / 604,800 s]; the rooms that exist (2,000 pre-warm + 29 viewed) take everything for their mints.
- **Room burst drops:** `rt_room_burst_dropped_rows_total` = 0 in 7 d [Verified].
- **Redis publish failures (board):** zero ambiguous/fenced/io/timeout in 6 h [Verified]. For the other bridges the outcome counters were not queried [Unknown].
- **No durable replay for `pulse:events` or `room:events`:** pub/sub keeps nothing for an absent subscriber. Only `signals:frames` has a capped stream (30,000 entries ≈ 125 s at 239/s) so st-labd can fetch missed `seq`s [Verified, `signals_bridge.rs:36-55`].

### 5.3 Payload sizes

Measured: room frames mean 804 B at ws-server (24 h), i.e. ~1.6 MB/s if the counter is per Redis frame [derived: 1,990 × 804; direction unchecked]. Comment-only: full pulse `Trade` keyframe ~3.4 kB (96 % static), the reason deltas exist (`redis_bridge.rs:56-62`) [not measured; the sizes of delta frames and of signals frames are not exported].

### 5.4 Publication-plane diagram

```mermaid
flowchart LR
  REG["registry card update<br/>handle_trade_with_curve_source"] -->|"broadcast 16,384"| PB["pulse bridge<br/>batch<=128, keyframer"]
  REG -->|"signals broadcast (if subscribers)"| SB["signals bridge<br/>seq stamps + data_quality"]
  CHOKE["send_trade_and_stamp"] --> RF["room_feed gate<br/>viewed or warm room"]
  RF --> RM["RoomManager actors<br/>2,029 rooms; 14 bar resolutions"]
  RM -->|"coalesced egress"| RB["room bridge<br/>batch<=256, msgpack"]
  BP["board_publisher<br/>250 ms window"] --> LF
  PB --> LF["live_fence: Lua GET lock then PUBLISH"]
  SB --> LF
  RB --> LF
  LF --> R1[("pulse:events")]
  LF --> R2[("room:events ~2.0 k frames/s")]
  LF --> R3[("board:pulse 9.7/s")]
  LF --> R4[("signals:trades 239/s + XADD stream")]
  ORC["oracle mirror 2 s tick"] --> R5[("price:updates")]
  R1 --> WS["st-ws-server"]
  R2 --> WS
  R3 --> WS
  R4 --> BOT["st-botd / st-labd"]
  R5 --> WS
  PB -.->|"Lagged: global resync frame"| R1
```

Legend: solid = verified in code and by a metric (rates labelled); dashed = verified in code, measured as drop counts but not traced to a consumer effect.

## 6. Postgres writes from the indexer

[Verified by `grep` of `crates/st-indexer/src` for `sqlx::query`/`INSERT INTO`/`UPDATE ... SET` outside `pulse.*`, @ d0dc05d9a; not a runtime trace.]

| Use | Site | Direction | Rate | Notes |
|---|---|---|---|---|
| Leader epoch (`PgLeaderEpochRepo`, `ST_LEADER_EPOCH_PG` default on) | `leader.rs:309-330`, `st-db/src/repo_leader_epoch.rs`, daemon pool `st-indexerd.rs:6906-6930` | write on acquisition | per leader change | durable fencing term, replaces a resettable Redis counter |
| `runtime_config` ingest source | `st-indexerd.rs:6747` (1-connection pool, 10 s poll) | read | 0.1/s | `ST_INGEST_SOURCE=dynamic` is staging-only |
| History venue hook SOL/USD minute | `st-indexerd.rs:6799-6830` (pool of 2) | read | on history walk | |
| KOL identity map | `kol_identity.rs:199-223` | read, 10 s timeout | periodic | |
| `pf_oracle` upsert | `oracle.rs:1157` | write | **unreferenced**: `start_oracle(` has no call site in `st-indexer/src` outside `oracle.rs`; the daemon uses `start_oracle_to_registry_onchain` (`st-indexerd.rs:26166`) | dead path, P3 |

No hot-path Postgres write exists [Verified]. The pre-ClickHouse `pf_trades`/`pf_holders` writer is gone from the indexer (`persistence/mod.rs:1-9` comment is stale). Evidence of Postgres load from other streams (the incident's `StApiErrors` pool timeout) is not from the indexer. The pooler hotfix in the memory index concerns gate-stats upserts from st-botd.

## 7. Background jobs and their cost

### 7.1 ClickHouse read cost by origin (shape tag)

Total, 24 h to 10-29 12:00Z: **1,553,088 SELECTs, 16.14 TiB read; background lane 1,303,499 SELECTs / 10.49 TiB (65 % of bytes, 84 % of queries); interactive 5.64 TiB**; untagged 14.5 GiB [Verified, `ch-select-by-shape-24h.txt`]. The workload map measured 68.7 TB/day on its window; this 24 h window is not like-for-like (different days, and 5.55 TiB of the present total is the one-off `cohort_rederive` run), but the order of magnitude has fallen 4× [Inferred comparison].

Steady window 10-29 00:00Z–12:00Z (no cohort_rederive), × 2 for a day: tape_page 6.5 TiB (interactive; 1,751 queries, 1.9 GiB each), candle_backfill 4.2 TiB (2,871 queries; `CANDLE_1M_BACKFILL=1`), candle_repair 1.0, search_mint_in 0.48, top_traders 0.43, cohort_backfill 0.36, terminal_pools 0.33, coverage_lookup 0.22, quote_price_pool 0.21, holder_meta 0.17, token_card_lookup 0.12, candle_trust 0.12, stonkfun_backfill 0.11, counters_reconcile 0.09, graduations_lookup 0.09 [Verified, `ch-select-by-shape-steady-12h.txt`].

### 7.2 Jobs

| Job | Cadence / trigger | Cost evidence | Contends with hot path? | Source |
|---|---|---|---|---|
| `mc_reconciler` | 600 s full pass (`MC_RECONCILE_SECS`), 15 s in-RAM stash pass | steady-state ~0 RPC/pass; ≤ 8 new mints per pass resolved by RPC; no CH read | RAM scan of card store (full pass); negligible | `mc_reconciler.rs:1-60, 83, 168` |
| Registry snapshot | 1 s dirty; hourly full | Redis writes, chunked 2,000 fields with 10 ms pacing | holds no registry lock beyond `snapshot_iter` [Inferred] | `snapshot.rs:56-100` |
| J9 integrity | ~6 h | `consistency_jobs` 5,592 queries / 63 GiB per day | CH reads only | `history_integrity.rs:570` |
| `candle_repair` | idle tick 60 s, busy tick 10 s, statement cap 300 s | 7,651 queries / 516 GiB per day; 10 repair batches wrote 0.5–2.3 M rows each, 22–30 s for the `trades`-reading statements | competes for CH insert/merge and query slots | `candle_repair.rs:306, 429-430` |
| `candle_backfill` / `candle_quote_backfill` | `CANDLE_1M_BACKFILL=1`; day cap 1,800 s | 2.11 TiB in 12 h; one 23.6 M-row insert took 68.7 s | yes, CH | `candle_quote_backfill.rs:59` |
| `candle_trust` | 60 s refresh | 4,927 queries / 115 GiB per day | CH reads | `candle_trust.rs:81` |
| `counters_reconcile` | chunked, 110 s per chunk | 1,864 queries / 106 GiB per day, avg 133 MB RAM per query; large histories fail and back off 1,200 s | CH reads | `counters_reconcile.rs:296-308` |
| `cohort_backfill` / `cohort_birth` | per new/returning card | 159 k queries / 460 GiB (24 h); steady ~0.36 TiB/day | CH reads on `trades_unpriced`, `transfers`, `trades_marks` | `cohort_backfill.rs` |
| `cohort_rederive` | one-off, off now | 5.55 TiB, 213,542 queries, 10-28 12:00Z–22:59Z; this job "took clickhouse-0 down (2026-10-16)" per its own comment | CH memory (job cap `JOB_QUERY_MEM_BYTES`) | `cohort_rederive.rs:1236-1256` |
| `holder_reconciler` | 30 s sweep | `holder_meta` 111,910 queries / 219 GiB per day | CH | `holder_reconciler.rs:64` |
| `holder_walk` backfill lane | 5 min | **query is invalid SQL, never returns** | none (it fails) | `holder_walk/lanes.rs:482-515` |
| `gap_heal`, `chain_catchup`, `seven_day_backfill`, `trade_backfill` | continuous / triggered | write through the same writer channel with 2 s bounded send; RPC (Helius) metered separately in stream 02 | share the 100 k channel and the writer task with live | `gap_heal.rs:127-172`, `clickhouse.rs:15-22` |
| `kol_identity` | periodic | Postgres read, 10 s timeout | none | `kol_identity.rs:186` |
| `pro_trader_reconciler` | 30 s drain; 6 h refresh (`PRO_TRADER_REFRESH_SECS=21600`) | CH read of `trader_pnl_daily` | CH | `st-indexerd.rs:509`, env |

### 7.3 Contention with the hot path

- **Not CPU:** pod CPU averaged 2.98 cores, max 4.25 over 6 h (limit 7), CFS throttling 0.003 % [Verified, `prom-trades-rows-7d.txt`].
- **Memory is closer to the line:** working-set max 17.35 GB of the 20 Gi limit (86.8 %); `IndexerCgroupUsageHigh` is firing (`>85 %`). Rooms, trader books, memory tail, and the registry share that budget (03 owns the accounting).
- **Shared ClickHouse:** hot-path inserts (0.22/s, 668 ms avg) share `clickhouse-0` with 1.55 M selects per day. In the incident window reads already time out (8 s top-traders, 5 s ATH, 17:47Z–17:58Z). The writer's insert path is not slowed in that sample (`ch_flush_errors` +1 in 7 d) [Verified for the baseline, not for the incident].
- **Shared writer task and channel:** `gap_heal`, `chain_catchup` and history backfills use the same 100 k channel; a replay burst competes with live rows for the same single consumer. Not exercised in the baseline (max fill 3.8 %).

## 8. HTTP read endpoints served by the indexer

Routes are in `http_server.rs:10991-11062` (20,867-line file) [Verified]: `/pulse/new|final_stretch|migrated`, `/discover/{top,trending,early,surging,dex_screener}`, `/search`, `/pulse/token/{mint}[/quality|/pools]`, `POST /pulse/tokens`, `/terminal/{mint}/{candles,trades,marks,snapshot,holders,top-traders,holders/window,traders/window,dev-tokens,status,first-candle,open}`, `POST /terminal/candles/mini`, `POST /terminal/{mint}/marks/wallets`, `/debug/*`, `/img/{mint}`, `/healthz`, `/backfill/status`, `POST /admin/recompute` (404 unless a token is set).

Callers [Verified for ws-server, Inferred for st-api]: `st-ws-server` resync (`resync.rs:77`, default `http://st-indexerd`) and search lane (`search_lane.rs:73`); `st-api` proxies `/pulse/*` and terminal reads (`st-api/src/routes/tokens.rs:9`). Full consumer map is stream 10.

Measured (24 h to 10-29 ~17:30Z, `st_indexer_terminal_http_requests_total`): trades 0.665 req/s, candles 0.535, snapshot 0.233, token 0.145, tokens_batch 0.034, top_traders 0.024, holders 0.0096, pools 0.0068, status 0.0021, dev_tokens 0.0020, open 0.0005, search 0.0001. **Total ≈ 1.65 req/s.** p99: holders 10.1 s, pools 9.6 s, dev_tokens 2.4 s, top_traders 2.2 s, open 1.8 s, trades 1.7 s, token 0.41 s, candles 0.34 s, search 0.09 s, status 0.05 s. The HTTP plane is tiny in volume. Its cost is the ClickHouse read behind the slow routes: `tape_page` 1.9 GiB per query and `terminal_pools` 0.43 GiB per query in the steady window. `/terminal/{mint}/candles` is the cheapest well-measured read (p99 0.34 s) because of the ring and memory tail. The workload map attributes most tape and chart reads to our own rooms and canary (§3G/3H) [prior; not re-attributed here].

## 9. Work amplification (consolidated)

| # | Amplification | Factor | Evidence | Verdict |
|---|---|---|---|---|
| A1 | Trade row → ClickHouse MV rows | 1 → 4.8 rows, 17 parts per flush | `query_views_log` 24 h | design cost of "candles in MVs"; 9 direct MVs + 7 cascades |
| A2 | Parts per hour | ~22.8 k (13.3 k trades path, ~9.5 k small tables) | `part_log` 10-29 10–11Z | small tables 42 % of parts at 1–12 rows each |
| A3 | Same OHLC verdict implemented in room, memory tail, MV, repair lanes | ≥ 4 copies | `memory_tail.rs`, `room_feed.rs`, `0009/0136` migrations | by design; golden tests keep them aligned |
| A4 | Pre-warm rooms fold every trade of 2,000 mints | 2,000 rooms for 29 viewed | `rt_rooms_active_by_class` | RAM and CPU per fill; cost not measured |
| A5 | 14 live-bar resolutions per room | 14 open bars per room per fill | `room_bars.rs:60` | each fill updates 14 bars per room [Inferred from `LIVE_BAR_RESOLUTIONS`; per-fill cost not measured] |
| A6 | Signals frame per trade, with XADD into a 30,000-entry stream | 239/s PUBLISH + 239/s XADD | `st_indexer_signals_stream_mirrored_total` | stream is for st-labd backfill only |
| A7 | `holder_state` rows | 423/s written for a trust-off table read 1,865 times/day | 7 d + 24 h | PA-04-05 |
| A8 | Cohort scans re-read launches already stored | 5.55 TiB one-off + 0.36 TiB/day | shape counters | PA-04-07 |
| A9 | Repeated CH lookups of card facts | `token_card_lookup` 162,570/day, `graduations_lookup` 78,296, `creates_lookup` 31,835, `coverage_lookup` 97,881, `mint_daily_counters` 160,042, `holder_meta` 111,910 | `ch-select-by-shape-24h.txt` | ~640 k point lookups/day of data the indexer wrote itself (`workload-map` §5 cause "state lost on restart"); still present |
| A10 | Event drops after the work was done | 6.0 M frames to `quality_floor`, 12.9 M to `not_viewed`, 5.1 M `lagged` in 7 d | `rt-events-dropped-7d.txt` | quality gate runs after the frame is built |

## 10. Ten-point Phase 1 checklist per output

Points: (1) formats, (2) identity and dedup, (3) ordering and concurrency, (4) batching, (5) cost, (6) backpressure and retry, (7) failure and recovery, (8) freshness, (9) invariants, (10) observability gaps.

### 10.1 `pulse.trades` + 16 MV targets

1. RowBinary over HTTP; ~185 B/row on disk; 16 MV targets. [Verified]
2. Key `(slot, signature, event_index)`; four dedup layers (3.4). [Verified]
3. One writer task; per-table buffers; barrier events. [Verified]
4. 5,000 rows or 5 s; observed ~973 rows / 4.6 s. [Verified]
5. 0.67 s avg per insert; 4.8 MV rows per trade; 17 parts per flush. [Verified]
6. Non-blocking `try_send`; 3 retries then WAL head-of-line; frontier regress on loss. [Verified]
7. Crash loses ≤ 5 s of buffered rows; frontier resume replays; WAL adopted. [Verified in code; restart not re-run]
8. p50 4.1 s, p99 10 s event→CH-visible (7 d). [Verified]
9. No duplicate key above the frontier; rollups equal `mint_daily` on closed days. Violated on 13 old days and 10-10. [Verified]
10. Missing: per-MV failure counter (an MV error fails the whole insert), bytes per insert, WAL replay duration, rows/s by `WriteLane`.

### 10.2 Small tables (holder_state, transfers, trades_unpriced, cohorts, token_card, ...)

1. RowBinary; 1–1,406 rows/insert. 2. Natural keys, ReplacingMergeTree, content tokens. 3. Same writer task; independent clocks; ack barriers for coverage, token_card, holder_state. 4. 5 s / 5,000 rows (TRE-4218). 5. 2–4 ms per insert, but ~9.5 k parts/hour. 6. Same retry and WAL. 7. ≤ 5 s loss unless barrier-acked. 8. Within 5 s. 9. Holder image rows must claim nothing until walk-stamped (`holder_durable.rs:40-60`). 10. No per-table lag metric; five tables are not batched (PA-04-04).

### 10.3 `pulse:events`

1. `<mint>|<JSON>`, keyframe (~3.4 kB) vs delta. 2. No event id; `seq` lives in the frame. 3. Single bridge task; mint order preserved by broadcast order. 4. Pipelined up to 128. 5. JSON serialization per event; not profiled. 6. Broadcast 16,384; `Lagged` drops and sends a global resync. 7. No replay; a missed event is gone; a resync is the recovery. 8. Publish lag p99 390 ms (7 d, which hop unknown). 9. Epoch fencing; tick-gap detection lives at consumers. 10. Missing: bytes and counts per kind at source.

### 10.4 `room:events`

1. `<mint>|<msgpack+pub_ms>`. 2. Room `epoch`+`seq` per mint. 3. One `RoomManager` egress, one bridge. 4. Up to 256. 5. msgpack; 804 B avg at ws. 6. Per-room burst cap (0 drops in 7 d); egress lag drops `room_stats`. 7. Room is RAM only; a restart re-seeds from CH (`room_seed_reads`). 8. First publish seconds metric exists (`rt_room_first_publish_seconds`). 9. Bars guarded by `ohlcv_violation`. 10. No per-frame-kind bytes at the indexer.

### 10.5 `signals:trades` and `signals:frames`

1. JSON + stamps + data_quality; XADD id = `<seq>-0`. 2. `seq` per frame. 3. Same Lua as publish. 4. Shared batched loop. 5. 239/s; PUBLISH and XADD. 6. `XADD` rejection never fails the publish (counted, `st_indexer_signals_stream_rejected_total`). 7. 125 s stream retention. 8. `botd_signals_frame_age_ms` measures at consumer (09 owns it). 9. A frame is judged with current side facts at publish time. 10. Dropped-by-quality counted; no end-to-end seq-gap counter at the source.

### 10.6 `board:pulse`

1. Tick/snapshot per `board_contract`. 2. `(epoch, tick)`. 3. Advances only after an acknowledged publish. 4. 250 ms window. 5. 9.7/s. 6. Failed publish folds into the next diff. 7. Snapshot at epoch start, on ready, every 10 s. 8. Keepalive after 1 s silence. 9. `snapshot(N) = state(N)`. 10. Good (`board_obs`, shadow mismatch counters).

### 10.7 Registry snapshot (`registry:snapshot`, `registry:ledger`)

1. Gzipped JSON per mint. 2. Field = mint. 3. Leader-fenced `hset_multiple_fenced`. 4. 2,000-field chunks, 10 ms pacing. 5. Not measured. 6. Fence rejection counter exists (`snapshot_fence_rejections_total`). 7. Hydrate by HSCAN; hourly anti-entropy; hydrate-clean flag gates orphan sweeps. 8. 1 s. 9. Every `TokenStateSnapshot` field mutation bumps `last_updated` (audit of 38 write sites, `snapshot.rs:90-100`) except `mint_facts_at`. 10. Missing: hash size and per-pass duration (needs Redis access).

### 10.8 HTTP reads

1. JSON. 2. n/a. 3. axum; per-route histograms with `observe_terminal_request`. 4. Batch routes (`/pulse/tokens`, `/terminal/candles/mini`) with body limits. 5. 1.65 req/s total. 6. IP limits and permits on `tokens_batch` (`st_indexer_tokens_batch_*`). 7. Stateless. 8. p99 per route (section 8). 9. `/candles` serves memory bar only when it has ≥ trades than CH. 10. No client attribution (st-api vs ws-server vs canary) on the route counters.

### 10.9 Postgres

1. SQL via sqlx. 2. Epoch row. 3. Single-connection pools. 4. n/a. 5. Negligible. 6. 5 s acquire timeout. 7. Leader falls back to the Redis epoch counter if `DATABASE_URL` is unset. 8–9. Epoch monotonic. 10. No metric for epoch writes.

### 10.10 Background-job writes (repair, backfill, rebuild)

1. Same insert function; origin lane tag `shape=…`. 2. Ledger + token; repair rewrites. 3. Concurrent with live. 4. Chunks of 195 k–230 k rows. 5. 22–30 s per `trades`-reading statement. 6. Memory-limit failure (Code 241) leaves K1-style holes if DELETE precedes INSERT. 7. Queue marks `failed` at 5 attempts. 8. n/a. 9. Parity SQL per day. 10. `failed` > 0 is not alerted (candles K1/K8).

## 11. Changes since prior packages

| Prior statement | Source | Now | Evidence |
|---|---|---|---|
| ClickHouse read volume 68.7 TB/day, 83 % "FIX UPSTREAM" | `workload-map.md` §1 | 16.1 TiB in the 24 h to 10-29 12:00Z (steady 12 h window: ~14 TiB/day equivalent, dominated by tape_page 6.5 and candle_backfill 4.2). Windows differ; trend is down | `ch-select-by-shape-*.txt` |
| 10-10 candles lost for 1,429 mints (K1) | `candles/REPORT.md` K1 | unchanged: 0.7162 of `mint_daily`, 19 days later | `j9-alerts.txt` |
| Writer batches at 200 ms → 1 s → 5 s | `clickhouse.rs:957`, env | prod runs 5 s; freshness p50 4.1 s | `prom-trades-rows-7d.txt` |
| Holder reads feed lanes with no consumer (96 %) | `workload-map.md` §3I | holder_state still written at 423 rows/s; reads 1,865/day | `ch-insert-queries-24h.txt` |
| Cohort rescans (5.2 TB/day) | `workload-map.md` §3F | cohort_backfill steady 0.36 TiB/day; one-off `cohort_rederive` 5.55 TiB on 10-28, now off | `ch-select-by-shape-24h.txt` |
| ATH lanes 10.95 TB/day | `candles/REPORT.md` P10 | not in the top 16 readers after issue-7 step 1 (10-28 11:18Z) | `ch-select-by-shape-steady-12h.txt` |
| `RollupDriftFromMintDaily` = `candles_1m` and `trader_pnl_daily` | this audit's README | prod = `candles_1m` only; `trader_pnl_daily` and the second `candles_1m` instance are **staging** | `j9-alerts.txt` |

## 12. Writer event inventory and what each event costs

The 31 `WriterEvent` variants (`st-indexer-core/src/writer.rs:152`) classify by `slot_gate.rs:15-45` into four classes, and the class decides how a cutover or a drain treats them [Verified]:

| Class | Variants | Behaviour at a slot gate | Table(s) |
|---|---|---|---|
| Slot rows (one stream frame) | `Trade`, `Create`, `Graduate`, `FeeClaim`, `UnpricedTrade`, `Transfer`, `WalletTransfer` | refused above the ceiling / at or below the floor | `trades` (+16 MVs), `creates`, `graduations`, `fee_claims`, `trades_unpriced`, `transfers`, `wallet_transfers` |
| Slot batch | `SlotExpected(Vec)` | filtered record by record | `slot_expected` (9.0 rows/s) |
| State rows (not one frame's) | `Cohort`, `Coverage`, `CoverageDurable`, `Watermark`, `HolderSnapshot`, `WalletLink`, `DexOrder`, `DexChecked`, `TokenBoost`, `HolderBookMeta`, `HolderState`, `HolderStateDurable`, `UndecodableWindow`, `UndecodedPrograms`, `TokenCard`, `TokenCardDurable`, `QuotePriceLog` | never refused by the ceiling; refused only under a held floor | `cohorts`, `coverage`, `watermark`, `holder_snapshots`, `wallet_links`, `dex_orders`, `dex_checked`, `token_boosts`, `holder_book_meta`, `holder_state`, `programs_undecoded`, `token_card`, `quote_price_log` |
| Control | `TradeFlush`, `MintTradesPending`, `LaneMark`, `SetCeiling`, `SetFloor`, `Mark` | never refused | none |

Three events carry an acknowledgement channel (`CoverageDurable`, `TokenCardDurable`, `HolderStateDurable`): the producer holds its work pending until the writer force-commits and answers `Some(true)`; a refused event is answered `Some(false)` at once (`slot_gate.rs:36-45`). These barriers are why the small-table batch age (5 s) is a producer-visible latency, not only a part-count knob.

Quarantine paths in the same task: a trade the leg bound refuses is written as `implausible_quote` to the quarantine instead of `pulse.trades` (documented on `LiveTradeSend`, `st-indexerd.rs` after line 577); an undecodable window and undecoded programs go to `programs_undecoded` (1,439 inserts/day, 253 rows each).

## 13. Leader fence on every publish

All live bridges publish through `live_fence.rs`: one `EVALSHA` per batch reads the leader lock and publishes the whole batch in a single atomic script, so a replaced leader cannot land a batch after takeover (`live_fence.rs:1-45`) [Verified]. The cost is one `GET` per batch, not per frame. Three verdicts: `FencedOut` (terminal), `LockVacant` (batch dropped, loop continues, e.g. a Redis restart; Redis AOF is off per the comment), `Published(n)`. Consequences for this audit:

- 800 EVALSHA/s on the Redis server (24 h) is consistent with batched fenced publishes: `signals` + `room` + `pulse` + `board` batches [Inferred; the split per bridge is unmeasured].
- A Redis restart with AOF off turns every in-flight batch into `LockVacant` drops until the leader re-acquires; the bridges survive, the data is lost, and the browsers need a resync. This is the mechanism behind PA-04-08 on restart days [Inferred].
- The durable writers use the same fence (`HSET_FENCE_LUA` for the snapshot; `CHAINMETA_FENCE_LUA`; `PUBLISH_FENCE_LUA` for the board).

## 14. What each output scales with

| Output | Scales with | Measured slope / headroom | Limiting resource |
|---|---|---|---|
| `pulse.trades` + MVs | landed trade rows/s (134–330/s at 6 h grain over 7 d) | 0.67 s per ~1,000-row insert, 17 parts per flush; merge pressure not measured | ClickHouse merges and hot-disk, not the writer |
| `holder_state` | token-account update frames/s across all tracked mints | 423 rows/s average | ClickHouse parts (690/h) and disk (+3.2 GiB/day) |
| Signals + XADD | trade rate × subscriber presence | 239/s; stream 30,000 entries | Redis memory and single-threaded main loop |
| `room:events` | rooms × trade rate of each room's mint × resolutions | ~2,000 frames/s for 2,029 rooms | Redis fan-out CPU and indexer RAM |
| `pulse:events` | trade rate (keyframe 10 s + deltas) | not measured at source | broadcast buffer 16,384 (lag drops) |
| Board | board churn, bounded to 180 cards, 250 ms | 9.7 ticks/s, bounded | negligible |
| Registry snapshot | dirty cards/s + hourly full pass over the registry | not measured | Redis query buffer (history of the 341 k-pair MULTI incident in the module header) |
| HTTP | users (via st-api / ws-server) | 1.65 req/s | ClickHouse reads |
| Background jobs | number of distrusted cards after a restart and of un-backfilled days | 10.5 TiB/24 h background reads | ClickHouse query slots and memory |

Two multipliers are decided outside the output code: the **room cap** (2,000 pre-warm; viewed rooms are admitted on top, up to `DEFAULT_MAX_VIEWED_ROOMS = 5,000`, `rooms.rs:2089`) and the **token set** the registry holds (03). Doubling trade rate roughly doubles the trades flush size but not its frequency (age-bound at 5 s), so ClickHouse insert count stays flat while rows per insert grow; the 5,000-row cap would bind only above ~1,000 rows/s at a 5 s age [derived]. Neither the 5,000-row batch ceiling nor the 100 k channel was approached in the baseline.

Multi-chain note for streams 11 and 15 [Inferred]: the trade row key `(slot, signature, event_index)`, the persist frontier (slot-based), the slot ledger, `candle_main_pool` and the bridge fencing are Solana-shaped. Every table here would need a chain discriminator and a per-chain frontier. The Robinhood EVM lane in the memory index (`robinhood-evm-lane-ft1.md`) runs outside this writer; nothing in this stream measured it.

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-04-01 | P1 | Verified, live | `holder-backfill` candidate query is syntactically invalid (`OFFSET {offset}{}` with a guard that starts `SETTINGS`, no space); ClickHouse rejects it every 5 min; the backfill lane never obtains candidates. Unit test passes because it checks only `contains("LIMIT 50 OFFSET 0")` | `holder_walk/lanes.rs:482-494`, `trade_backfill.rs:1742-1749`, test `:1153-1161` @ d0dc05d9a; Loki 17:46Z–18:01Z; introduced 0219aa00a (2026-10-12, in deployed image); `holder-backfill-syntax-error.txt` |
| PA-04-02 | P1 | Verified | `SettledDaysHoldDuplicateKeys`: 13 `pulse.trades` days (07-31..08-13), 58.5 % worst excess, 120 frozen partitions on the cold volume that never merge. Old data: 08-05 sample 31.3 % excess, 10-27 sample 0. Owner-run repair not applied; every additive MV that folded the copy stays inflated. No evidence of a new live-lane duplicate in 7 d (0 probe failures) | `consistency-alerts.yaml:546`, `history_integrity.rs:92`, `data-integrity-dedup-repair.md`, `j9-alerts.txt` |
| PA-04-03 | P2 | Verified numbers, Inferred cause | `candles_1m` holds 92.7–96.5 % of `mint_daily` trades every day since 10-12 (trend down: 0.9292 on 10-27, 0.9270 on 10-28); side-pool rows (8.2 % in a sample hour) are in `mint_daily` but not the main candle view. J9's hole floor is 90 %, so a legitimate side-pool share above 10 % pages `RollupDriftFromMintDaily` as a data hole | `history_integrity.rs:122, 427-465`, `j9-alerts.txt` |
| PA-04-04 | P3 | Verified | Small-table batching (TRE-4218) does not reach five tables: `token_completeness` 1,163 parts/h at 4 rows, `creates` 606 at 3, `dex_checked` 527 at 2, `coverage` 445 at 3, `watermark` 402 at 1. Small tables produce ~9.5 k of ~22.8 k parts/hour | `part_log` 10-29 10:00–11:00Z; `clickhouse.rs:1011-1044` |
| PA-04-05 | P2 | Verified rates, Inferred consumers | `holder_state` is the largest non-trade write: 423 rows/s, 25.5 M rows and 3.2 GiB per day, 345 M rows stored, for 1,865 reads/day, while `HOLDER_DURABLE_TRUST=off` and `HOLDER_HYDRATE=0` | `ch-insert-queries-24h.txt`, `indexerd-live-env.txt`, `holder_durable.rs:1-60` |
| PA-04-06 | P2 | Verified counts, Hypothesis cost | 2,000 pre-warm rooms (cap) plus 29 viewed rooms fold every trade of their mints, each room at 14 bar resolutions. Per-fill CPU and per-room bytes were not measured | `rt_rooms_active_by_class`, `prewarm.rs:20-40`, `room_bars.rs:60`, `room_feed.rs:975-985` |
| PA-04-07 | P2 | Verified | 65 % of ClickHouse read bytes (10.5 of 16.1 TiB/24 h) come from the indexer's own background lane; the largest steady items are `candle_backfill` (~4.2 TiB/day-eq) and `tape_page` interactive (6.5 TiB/day-eq, 1.9 GiB per query); `cohort_rederive` cost 5.55 TiB in 11 h on 10-28 and is off | `ch-select-by-shape-*.txt` |
| PA-04-08 | P2 | Verified | The pulse and room broadcast receivers lag every day (5.14 M events dropped in 7 d; 3.09 M on 10-26/27; 0.25 M in the last 24 h = 2.9/s). Each lag sends a global resync to every browser. Broadcast buffer is 16,384 | `redis_bridge.rs:652-672, 757-775`, `broadcast.rs:37`, `rt-events-dropped-7d.txt` |
| PA-04-09 | P2 | Verified (code), Unknown (behaviour) | Crash between fold and flush loses ≤ 5 s of buffered trade rows (≈ 1,000 at 200 rows/s) plus all RAM-only derived state (rooms, memory tail, trader books, counter overlay, live-retract). Recovery rests on the persist frontier + `ST_RESUME_FROM_FRONTIER` + boot-band filter. Backpressure with a stalled ClickHouse was never exercised (fill ≤ 3.8 %) | `ch_wal.rs:1-35`, `clickhouse.rs:11-22, 21960-22050`, env |
| PA-04-10 | P2 | Verified | Output-side observability gaps: no per-channel Redis bytes/counts at the source; Redis HSET 5.2 k/s unattributed; no per-MV failure counter; the `inserts_total{table=trades}` counter (0.40/s) disagrees with `part_log` (0.22/s) | `prom-redis-24h.txt`, `prom-ch-writer-7d.txt` |
| PA-04-11 | P1 | Verified, prior finding | Candles K1 still open: 10-10 `candles_1m` has 13,275,646 trades vs 18,537,460 in `mint_daily` (5.26 M missing, 1,429 mints). This is the only prod instance of `RollupDriftFromMintDaily` | `candles/REPORT.md` K1; `j9-alerts.txt` |
| PA-04-12 | P3 | Verified | Postgres is nearly absent from the indexer. `pf_oracle` upsert (`oracle.rs:1157`) has no call site; `persistence/mod.rs:1-9` still describes a dual write that no longer exists | grep @ d0dc05d9a |
| PA-04-13 | P2 | Verified | One trades flush writes ~4.8 MV rows per trade and mints ~17 parts (13.3 k parts/h, 3.7/s); `candles_q_1s_mv` costs 139 ms and `candles_usd_1s_mv` 59 ms per invocation, of 668 ms for the whole insert | `query_views_log`, `part_log` |
| PA-04-14 | P3 | Verified | 6.0 M frames in 7 d are built and then dropped by the data-quality floor at publish time (`pulse_trade` 2.99 M, `pulse_metadata` 2.52 M) | `rt-events-dropped-7d.txt` |
| PA-04-15 | P3 | Verified | `signals:frames` XADD (239/s, 30,000 entries ≈ 125 s) is the only replayable stream; `pulse:events` and `room:events` have none | `signals_bridge.rs:36-77` |
| PA-04-16 | P2 | Verified | `tape_page` reads 1.9 GiB per query (1,751 queries, 3.27 TiB in 12 h), p50 not measured; the workload map already attributes 97 % of tape reads to our own rooms and canary | `ch-select-by-shape-steady-12h.txt`, `workload-map.md` §3H |
| PA-04-17 | P3 | Verified | `IndexerCgroupUsageHigh` is firing: working set max 17.35 GB of 20 Gi (86.8 %) over 6 h on a 6 h-old pod | `prom-trades-rows-7d.txt` (03 owns the cause) |

## Measurements not available (and the safe way to collect each)

| Gap | Why | Safe collection |
|---|---|---|
| Redis per-channel bytes/s and counts, `registry:snapshot` size, `PUBSUB NUMSUB`, HSET source | `kubectl exec redis-cli` was denied by the permission classifier; the Redis exporter gives only command totals | A stream with approval: `INFO commandstats`, `PUBSUB NUMSUB pulse:events room:events board:pulse signals:trades price:updates`, `MEMORY USAGE registry:snapshot`, `CLIENT LIST` (bounded), `SLOWLOG GET 50` |
| Per-fill CPU of each derived structure (rooms, memory tail, trader book, card) | no histogram per stage; perf profiler not run | read-only: `perf`-free approach is the existing `pipeline_bench.rs`; a prod measurement needs an approved profile window |
| Writer behaviour with ClickHouse stalled or the channel near full | never occurred in the baseline | staging or `pipeline_bench` run, separately approved (not run here) |
| `pulse:events` bytes/s and per-kind counts at source | counters absent | add a counter (code change, out of scope) or sum `redis_net_*` with channel split from an approved `MONITOR`-free sample |
| Which hop `st_indexer_publish_lag_ms` p99 (390 ms) covers | metric help not read | read `metrics_realtime` registration |
| Source of `inserts_total{table=trades}` 0.40/s vs 0.22/s | not traced | `rg "record_ch_insert" crates/st-common` |
| Whether the cold-volume duplicate days were ever repaired partially | runbook state unknown | `ch_query`: per-day `count()` vs `uniqExact` samples for 07-31..08-13 (bounded to one hour each) |
| `candles_1m` vs side-pool share per day | one hour sampled | `ch_query`: per-day `countIf(ohlc_side_pool=1)` on `trades_marks` or `mint_daily` equivalents |
| Incident-window behaviour of the writer (PersistTradeFailed ×62) | out of baseline; owned by 12/13 | `logs_query` `PersistTradeFailed` since 17:40Z, then `ch_query` on `system.query_log` exceptions |

## Unresolved questions

1. Why does the HSET rate on Redis reach 5.2 k/s when the indexer's HSET callers are the snapshot (dirty cards per second) and the ledger? Who else writes hashes at that rate?
2. Is the `candles_1m` / `mint_daily` gap exactly the side-pool trades (and does J9 therefore need to compare on the main-pool arm)? One day of per-pool counts settles it.
3. Does a small-table path (`token_completeness`, `creates`, `dex_checked`, `coverage`, `watermark`) bypass the TRE-4218 batching, or is the cadence set elsewhere?
4. Which broadcast receiver (`room_stats` produced hop, `other` published hop) lags, and what is its steady slack? 16,384 events at ~240 events/s is 68 s of buffer in theory; a 3 s stall should not lag it, so the lag appears to come from bursts, not stalls [Hypothesis, needs queue-depth telemetry].
5. Is `candle_backfill` (4.2 TiB/day-equivalent, `CANDLE_1M_BACKFILL=1`) finite? Both windows show 2.11 TiB, which suggests one pass that already completed; confirm with its progress marker.
6. Was the 5.55 TiB `cohort_rederive` run completed (mode `on` then `off`) or aborted (resource ceiling, `stops_the_job`)? Its job log decides.
7. What reads `holder_state` at all under `TRUST=off`: only `holder_book_read` and verification lanes?

## Reproducible commands/queries (read-only)

Prometheus (`prom_query`, instant; `offset 30m` keeps the incident out):

```
sum by (table) (rate(st_indexer_ch_rows_total[7d] offset 30m))              # rows/s per table, 7 d
sum by (table) (rate(st_indexer_ch_inserts_total[7d] offset 30m))           # inserts/s per table
max_over_time(st_indexer_ch_writer_channel_fill_ratio[7d])                  # writer queue fill, expect < 0.05
topk(14, sum by (hop,event_type,reason) (increase(rt_events_dropped_total{job="st-indexerd-metrics"}[7d] offset 30m)))
rate(st_indexer_signals_stream_mirrored_total{pod="<live pod>"}[6h])        # ~240/s
sum by (route) (rate(st_indexer_terminal_http_requests_total[24h] offset 30m))
st_indexer_integrity_duplicate_days ; st_indexer_integrity_rollup_drift_days
sum by (cmd) (rate(redis_commands_total{cmd=~"publish|hset|xadd"}[24h] offset 30m))
```

ClickHouse (`ch_query`; window 2026-10-28 12:00Z–2026-10-29 12:00Z; expect the shapes in `evidence/`):

```sql
SELECT arrayStringConcat(tables,',') t, count() n, sum(written_rows) r, round(sum(written_rows)/count()) rpi
FROM system.query_log WHERE event_time >= toDateTime('2026-10-28 12:00:00') AND event_time < toDateTime('2026-10-29 12:00:00')
  AND type='QueryFinish' AND query_kind='Insert' AND current_database='pulse' GROUP BY t ORDER BY r DESC LIMIT 30;
SELECT view_name, count(), sum(written_rows) FROM system.query_views_log
WHERE event_time >= toDateTime('2026-10-28 12:00:00') AND event_time < toDateTime('2026-10-29 12:00:00') AND view_target LIKE 'pulse.%' GROUP BY view_name ORDER BY 3 DESC;
SELECT table, count() parts, sum(rows) nrows FROM system.part_log          -- keep to a 1 h window; 24 h returned a proxy EOF
WHERE event_time >= toDateTime('2026-10-29 10:00:00') AND event_time < toDateTime('2026-10-29 11:00:00') AND database='pulse' AND event_type='NewPart' GROUP BY table ORDER BY parts DESC;
SELECT log_comment, count(), formatReadableSize(sum(read_bytes)) FROM system.query_log
WHERE event_time >= toDateTime('2026-10-29 00:00:00') AND event_time < toDateTime('2026-10-29 12:00:00') AND type='QueryFinish' AND query_kind='Select' AND current_database='pulse' GROUP BY log_comment ORDER BY sum(read_bytes) DESC LIMIT 16;
SELECT dependencies_table FROM system.tables WHERE database='pulse' AND name='trades';
-- duplicate sample (one hour):
SELECT toDate(block_time) d, count() physical, uniqExact(signature,event_index) distinct_keys FROM pulse.trades
WHERE block_time >= toDateTime64('2026-08-05 04:00:00',3,'UTC') AND block_time < toDateTime64('2026-08-05 05:00:00',3,'UTC') GROUP BY d;  -- expect 934996 / 711946
-- candle vs mint_daily parity: see rollup_drift_sql, history_integrity.rs:427
```

Code anchors to re-verify: `rg -n "OFFSET \{offset\}\{\}" crates/st-indexer/src/holder_walk/lanes.rs` (expect line 490); `rg -n "fn render_settings_clause" crates/st-indexer/src/trade_backfill.rs` (expect `format!("SETTINGS {body}")`, no leading space).

Loki: `{namespace="trenchers", app="st-indexerd"} |~ "J9: (settled days|rollup disagrees)"` and `... |= "holder-backfill: candidate read failed"`.

kubectl (read): `kubectl --context franktrench-production-admin -n trenchers get deploy st-indexerd -o json` then print `.spec.template.spec.containers[0].env` names and non-secret values only (secrets filtered out of `indexerd-live-env.txt`).
