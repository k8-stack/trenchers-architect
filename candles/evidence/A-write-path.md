# Lane A: candle WRITE path (trade ingest to stored candles)

Backend commit read: `97913ebbf` (prod image). Paths are under `crates/st-indexer/src/` unless named.
`ch.rs` = `persistence/clickhouse.rs`. SQL and outputs: `A-sql-mv-defs.txt`, `A-sql-insert-delay.txt`, `A-sql-quality.txt`, `A-sql-repair.txt` (this folder).
Labels: MEASURED (prod read), CONFIRMED-CODE, INFERRED, ESTIMATE, UNKNOWN.

## 1. The chain, hop by hop

| # | Hop | Where | Notes |
|---|---|---|---|
| 1 | LaserStream gRPC at PROCESSED; stream-A router; per-lane workers | `laser.rs` (lane marks `send_lane_mark` :3270-3279, `note_single_handler_progress` :3230) | CONFIRMED-CODE |
| 2 | Slot clock: Clock sysvar frame recorded per slot BEFORE lanes see the slot; pump/PumpSwap event clock; BlockMeta | `trade_block_time.rs` (commit `31f78f95d`, F-176 fix, is an ancestor of `97913ebbf`) | CONFIRMED-CODE |
| 3 | Venue decode, price fields (pre/post pool price, reserves, decimals) | `st-indexer-parsers/src/parsers/*`, PumpSwap V vet `pump_swap.rs:601-631` | CONFIRMED-CODE |
| 4 | Store rule (dust, side pools, quarantine) | `store_rule.rs` header; live judged upstream, other lanes at writer admission | CONFIRMED-CODE |
| 5 | `WriterEvent::Trade` into one bounded mpsc (100k); hot path `try_send`, drop counted and fed to `note_dropped` | `ch.rs:15-24` | CONFIRMED-CODE |
| 6 | Writer loop: slot gate, then CONFIRMATION GATE (holds every row kind with a slot until CONFIRMED; abandoned dropped; bypassed-by-confirmed kept until finality) | `ch.rs:22005-22036`, `:23098-23124`; `confirmed_gate.rs:159-163` (sweep 150 ms, stall 10 s, max hold 30 s, 200k rows); `confirmed_gate_early.rs:77-78` (20k rows, 60 s) | CONFIRMED-CODE; prod `ST_SLOT_STATUS=1` (`k8s/frankfurt/apps/st-indexerd.yaml:860-861`) |
| 7 | Trade key door (15 min recent keys, fork pins), live vs old-partition lane routing | `ch.rs:19261-19400`, `:20560-20600` | CONFIRMED-CODE |
| 8 | Trade batch flush: 5,000 rows or 5 s age (prod `CH_WRITER_MAX_BATCH_AGE_MS=5000`, yaml :580-581), 1 s grace for young held slots; content dedup token, `non_replicated_deduplication_window=1000` | `ch.rs:862-902`, `:20233` (`flush`), `confirmed_gate_grace.rs:52` | CONFIRMED-CODE, MEASURED (trades parts every ~5 s, 0.7-2.2k rows) |
| 9 | Fold proof per INSERT (same-instance pre/post probe; re-drive same token up to 120 s; else hand off to `candle_repair_queue` reason `fold_unproven`) | `fold_proof.rs` header, consts :88-103 | CONFIRMED-CODE; prod `async_load_databases = 1` still (MEASURED) |
| 10 | ClickHouse: `pulse.trades` ReplacingMergeTree(block_time) ORDER BY (slot, signature, event_index), PARTITION BY day | system.tables | MEASURED |
| 11 | MV `candles_1s_mv` (trades -> candles_1s), `candles_usd_1s_mv` (trades -> candles_usd_1s, only `block_time >= 2026-10-06`), `candles_q_1s_mv`; `candles_1m_mv` reads INSERTS INTO candles_1s (cascade), not trades | `A-sql-mv-defs.txt` | MEASURED |
| 12 | Frontier: `PersistFrontier` -> `committed_through` (C) at each durable trade flush | `ch.rs:5425-5482`, `:5718-5793` | CONFIRMED-CODE |
| 13 | `complete_to` = proven block time of C, minus 1 s, monotone | `terminal/complete_to.rs:229-433` | CONFIRMED-CODE |
| 14 | Corrections: candle revisions (`bar_reset`) after repair-lane commits and lost live batches | `terminal/candle_revision.rs` header | CONFIRMED-CODE |
| 15 | Rewrites: candle repair (lightweight DELETE + re-insert, cascade), quote/USD owner backfill (drop day + insert), 1m backfill | `candle_repair.rs:15-110`, `candle_quote_backfill.rs` header | CONFIRMED-CODE |
| 16 | Live bar book: room folds `RoomTrade` (bar_price = post pool price, bar_open_price = pre price, from the same candle verdict) per arrival; late fill -> `bar_reset` | `terminal/rooms.rs:892-940`, `terminal/room_bars.rs:1379-1430` | CONFIRMED-CODE |

## 2. Candle formula (MEASURED, deployed view text)

* Bucket: `toStartOfSecond(block_time)`. Source rows: `pulse.trades WHERE is_wash_dust = 0 AND ohlc_side_pool = 0`, then `WHERE isFinite(price_sol) AND price_sol > 0` (an unpriceable row adds no volume or count).
* open = `argMinIf(open_price, ord, ohlc_eligible)`; close = `argMaxIf(price_sol, ord, ohlc_eligible)`; high/low include both pre and post price.
* ord = `(slot * 2^30 + tx_index, event_index)` for block_time >= 2026-08-25 and slot >= 451719008 with a known tx_index; else `cityHash64(signature)` low 30 bits; before 2026-08-25 just `(slot, event_index)`. So older history (and any row with an unknown tx_index) orders inside a slot by hash, not chain order.
* open_price: stored `pre_price_sol`, else pump.fun virtual reserves, else post price. price_sol: stored `post_price_sol`, else PumpSwap reserve math, else virtual or real reserve ratio.
* Decimals fallback: `token_decimals = 0 AND known = 0` -> 9 for boop/daos_fun/printr/moonit/heaven, else 6 (F-085 table is still in the view).
* Eligibility: not dust (pool < 0.1 SOL for AMMs), not side pool, exec price within 10x of pool price, notional < 1e9, `ohlc_main != 0` (main pool decided at write time).
* Volumes: `vol_sol`, `vol_token` count every row in scope (eligible or not); `_off` columns carry the ineligible part.
* USD rung: `rate = trades.sol_usd` per row; a row with `sol_usd = 0` keeps volume but no USD price. MEASURED 0 such rows 16:00-16:30Z 10-19.
* Targets: candles_1s/1m/usd/q all AggregatingMergeTree with `non_replicated_deduplication_window = 1000` (MEASURED); the windows on usd/q/price summary were added after the 10-16 double fold (fold_proof.rs header).

## 3. complete_to: why ~40 s, not 6-7 s

MEASURED (E2-metrics.txt, other lane): `st_indexer_candle_complete_to_lag_seconds` 24 h p10 20 s, p50 41 s, p90 44 s, p99 536 s, max 1,159 s; hourly p50 37-44 s every hour of 10-17..10-19 except 10-17 22-23Z (19-22 s).

How the value is built (CONFIRMED-CODE):

1. `complete_to = proven_time_at(C) - 1` (`complete_to.rs:277-280`, `:398-433`), monotone via `fetch_max`.
2. C (`committed_through`, `ch.rs:5777-5793`) = stored C, lowered to `pending_floor - 1`.
3. Stored C moves only at a durable trade flush (every 5 s in prod) or when the live batch is empty at a lane mark: `through = min(lane_mark_min, pending_floor - 1)` (`ch.rs:5756-5767`).
4. `pending_floor` = min of the confirmation gate floor (held rows, released-not-reinjected rows, AND the awaiting-finality set; `confirmed_gate.rs:688-697`) and the UNFLUSHED floor: the lowest slot of any gated-kind row sitting in a NON-trade buffer (creates, creates_provisional, graduations, transfers, wallet_transfers, holder_state, trades_unpriced, fee_claims) until that buffer drains (`ch.rs:21367-21420`, `:22986-23001`). Both exist only with the gate on (prod since issue 3, 10-16/17).

So since the gate, complete_to waits for every non-trade table buffer, not just trades. Candles need only `pulse.trades`.

The biggest floor found (MEASURED, `A-sql-insert-delay.txt`):

* `pulse.trades` rows land 0-5 s after block time (p50 3 s, p99 5 s, 8 snapshots). So trades are not the lag.
* `pulse.holder_state` gets a new part in nearly every 5 s window (58 parts in 5 min, 120,837 rows, with ~24k-row bursts every 30 s = `DEFAULT_DURABLE_FLUSH_SECS = 30`, `holder_stream.rs:2946`, not overridden in the prod yaml). Its rows carry slots ~60-75 s old when they are inserted (ESTIMATE from slot distance at 0.4 s/slot: oldest 67-76 s, newest 59-71 s, three parts).
* Each holder row written does `note_unflushed!("holder_state", row.slot)` (`ch.rs:23970`). So, while holder rows sit in the buffer, C cannot pass a slot ~60+ s old. It only advances at trade flushes that fall in the gap between a small-table drain and the next holder write.
* fee_claims rows wait 5-10 s at insert (alternating retained-buffer flush, `ch.rs:22869-22916`); transfers up to ~20 slots. These add a few seconds.

Lag budget (INFERRED): about 1.5 s ingest + up to 5 s trade-flush sawtooth + 1 s skew + up to 5 s small-table buffering is about 10-12 s, which matches the p10. The extra ~30 s at the median is best explained by the holder_state floor (strongly suspected), with the gate's awaiting-finality set (~8-15 s per forked slot that has rows) as a smaller second cause. The p99/max (536-1,159 s) are boot holds: `BOOT_HOLD_MAX_SECS = 600` + `BOOT_PENDING_MAX_SECS = 300` (`complete_to.rs:106-109`), at the deploy hours.

What would settle it: (a) Prometheus `st_indexer_candle_complete_to_lag_seconds` for 10-08..10-14 (before the gate) vs after; (b) `st_indexer_confirmed_gate_held_age_ms` and the early-set gauge against the lag; (c) on ft-1, run with `HOLDER_DURABLE_WRITE=0` or a 5 s holder flush and watch the lag.

## 4. Issues

See the final report for the full table (also kept below in short form).

| ID | Problem | Evidence | Risk | Confidence |
|---|---|---|---|---|
| A1 | complete_to waits on non-trade buffers (holder_state ~60 s old slots) | §3 | stale (bars provisional ~40 s; seeds poll ~40x) | strongly suspected |
| A2 | Gate awaiting-finality set holds C below every forked slot with rows until finality | `confirmed_gate.rs:688-697`, `confirmed_gate_early.rs` | stale | confirmed code, size unmeasured |
| A3 | Repairs still use lightweight DELETE on all six candle rungs (F-167) | system.mutations 16/table/day, part_log MutatePart today: 1m 11,415, 1s 3,594, usd_1s 2,107 | slow, parts | confirmed |
| A4 | `candle_repair_queue`: 2,866 phantom_finalized + 234 fork_reinclusion + 128 formula failed at 5 attempts | `A-sql-repair.txt` | wrong (left unrepaired) | confirmed |
| A5 | USD and quote rungs start 2026-10-04; USD view floor 2026-10-06; `candles_q_days` empty (owner backfill never ran) | system.parts, table rows | missing (USD history) | confirmed |
| A6 | Candle trust and 1m backfill ledgers end 2026-09-27 | `A-sql-repair.txt` | trust gate | confirmed |
| A7 | Fork re-inclusion: same (signature, event_index) at two slots is two `pulse.trades` keys and folds twice unless the key door (15 min) catches it | `candle_repair.rs:52-60`, 2,519 done repairs | wrong (double count) | confirmed (repairs exist), current rate unknown |
| A8 | MVs never un-fold: any trade deleted later (phantom) or reinserted in a new block stays in candles until a repair | `candle_repair.rs:6-11` | wrong | confirmed |
| A9 | Pre-2026-08-25 history (and hash-order rows) orders within a slot by signature hash | view text | wrong open/close in multi-tx slots | confirmed; 0 hash rows in live scope today |
| A10 | F-085 fallback still in view; 0.86% of in-scope rows are `venue_model` width 6 (raydium_launchpad, stonkfun, bonk) | `A-sql-quality.txt` | wrong if width is not 6 | confirmed |
| A11 | Live bar vs stored: room folds at PROCESSED in arrival order; phantom slots are folded live then retracted; bridge rewrites opens >0.1% gap (F-199) | `rooms.rs:892`, `room_bars.rs:260-322` | wrong/flicker | confirmed code |
| A12 | `async_load_databases = 1` still on the server; fold proof is the only guard | system.server_settings | missing folds | confirmed |
| A13 | Old candles_1s partitions kept past TTL (first partition 20260825, TTL 30 d) | system.parts | storage | confirmed (F-185 still open) |

## 5. Prior findings

| ID | Status at `97913ebbf` | Evidence |
|---|---|---|
| F-002 phantoms | CHANGED: confirmation gate in prod drops abandoned-slot rows before `pulse.trades`; live room still folds at processed and retracts | `confirmed_gate.rs`, yaml :860 |
| F-067 heal now() stamp | code fix in prod (from 10-03 check); historic rows not re-dated (not re-checked) | prior |
| F-085 decimals fallback | STILL OPEN (partial): fallback in view; 0.86% venue_model rows | MEASURED |
| F-165 trust ledgers | CHANGED: ledgers now end 09-27 (were 08-26); still stale | MEASURED |
| F-167 lightweight deletes | STILL OPEN, rate lower: 16 DELETEs per rung per day (batched 256 mints), not every minute | MEASURED |
| F-176 previous-slot block time | FIXED: 0 of 8,289 two-lane slots early (16:00-16:30Z) | MEASURED |
| F-185 expired 1s part | STILL OPEN: candles_1s first partition 20260825 | MEASURED |
| F-196 PumpSwap V | FIXED in code (fill-implied `v_matches_fill` OR legacy band); old rows not repriced (UNKNOWN) | `pump_swap.rs:560-631` |
| F-197 ATH summary | STILL OPEN by design (summary is max over inserts, never retracted) | `candle_repair.rs`, prior |
| F-198 one SOL/USD rate | write side now has per-row `sol_usd` and USD rungs from 10-04; read side not checked here | MEASURED |
| F-199 bridge | STILL OPEN: `BRIDGE_TOLERANCE_REL = 1e-3`, now exempts main-pool handoffs | `room_bars.rs:260-285` |
| F-219 ledger VALUES | not re-checked | |
| F-229 backfill-scan PumpSwap holes | not re-checked (historic) | |
