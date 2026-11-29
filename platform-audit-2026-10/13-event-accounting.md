# 13 — Event accounting and data-loss observability

Status: DRAFT · 2026-10-29/30 · stream 13 (brief Phase 8) · Sources: backend `d0dc05d9a` (metric definitions and increment sites; prod
runs `5a5c9f8a6`, the five commits between touch only botd and k8s probes, per docs 03 and 08), prod Prometheus `franktrench-production`
and ClickHouse `pulse.*` / `system.part_log` / `system.query_log` via the `trenchers-ops` MCP, window W1 = 2026-10-26 17:30Z to
2026-10-29 17:30Z (72 h, 259,200 s), instant queries `@ 1793295000`. Raw tables and every query: `evidence/13-accounting/`.
Wave-1 inputs: docs 02, 03, 04, 05, 06, 08, 09; `architect/redesign/TELEMETRY.md`, `architect/clickhouse-optimization/TELEMETRY.md`.
The `trenchers-ops-ro` MCP failed to connect (401); `trenchers-ops` worked. Nothing was compiled, run or written outside this folder.

## Summary

1. **The trade-row path closes to within 0.3% at the commit end and to within 0.2% at the receive end.** Five independent counts of
   rows committed to `pulse.trades` in W1 span 61,326,753 to 61,510,345 (+0.30%): slot-ledger `committed_rows`, funnel `stored`, app
   `inserted`, the `part_log` NewPart rows and the table itself. Provider frames (113,387,799), lane-routed txs (113,571,874, +0.16%) and
   the slot ledger's `expected_txs` (113,291,325, −0.09%) also agree. Everything between those two ends is where accounting breaks. [Verified]
2. **Known row loss is tiny; the truly unknown is large.** The only id-level loss accounting (`pulse.ingest_breaks`) records about
   974 rows lost in W1 (1.6e-5 of rows) and the writer dropped 5,114 rows, all inside the 10-27 OOM flood. But the parse-to-persist leg
   cannot be closed: of 82.08 M parsed fills, 4.98 M are labelled dust, 4.12 M went to `trades_unpriced`, and **about 18.7 M PumpSwap fills
   (45% of PumpSwap parses, 23% of all parses) have no recorded reason** (PA-13-03). Confidence that those are filters rather than losses:
   moderate, because stored PumpSwap volume matches the ledger and no row-level shortfall shows up, but nothing proves it. [Inferred]
3. **The funnel's "−16% stage disagreement" (doc 05 PA-05-06) is fully resolved and is a metric bug, not a loss.** `writer_sent` is not
   counted for side-pool rows (early return at `st-indexerd.rs:463` before `:582`) and not for the RPC pool-poll lane (direct send at
   `st-indexerd.rs:33909`). Per venue, stored minus sent = 6.03 M side-pool + 3.91 M pool-poll = 9.93 M, the observed gap, within 0.1%. The
   pool-poll band is **9.42 M rows = 15.3% of `pulse.trades` in W1** (`event_index >= 14000`), invisible to every stream-side counter (PA-13-02). [Verified]
4. **Delivery is balanced where it is measured and unmeasured where it matters.** Indexer `produced` equals `published` within 0.01% for
   the room plane (room_bar, room_stats, room_trades, room_cohorts). Published to ws `ws_received` reproduces the average ws pod count
   (2.194) within 0.6% to 3.4% for every event type. Signals: indexer mirrored 51.63 M, botd dispatched plus dropped 51.44 M (−0.35%).
   Bot facts: persisted → published → received agrees within 0.3% per writer. But there is no `persisted` hop in the realtime ledger, no exact
   browser-applied counter (4.8% sampled), no producer-side command counter, no per-channel publish counter, and no chain label anywhere in Prometheus. [Verified]
5. **Five of the six wave-1 disagreements are explained; one is not.** Resolved: writer_sent vs stored (PA-13-02), `bot_events_publish_total`
   2.02× (one event counted on two channels), bot facts 33% (three side-effect writers), venue bytes 1.28× (by design), `query_log written_rows`
   25.6× (MV output). Not resolved: `holder_state` app 79.16 M vs `part_log` 86.22 M (+8.9%); both app-side counters agree with each other, the
   extra rows appear only on 10-27 00:00–12:00Z and later days, and the cause is open (PA-13-04).
6. **The minimum observability contract (Part 7) is five counters per stage plus an id envelope.** `ev_in`, `ev_out`, `ev_rejected{reason}`,
   `ev_dup`, `ev_inflight`, with labels `chain, adapter, stage, class`, one invariant per stage (in = out + rejected + dup + in-flight), a
   `(chain, stream, epoch, seq)` envelope on every delivered frame class, per-slot dual-entry ledgers generalised to every plane, and a 1 in
   10,000 hash-sampled trace written to Loki or ClickHouse because Tempo is not usable (doc 01). Written to be adopted verbatim by doc 17.

## Scope and method

Questions answered: brief Phase 8 items 1 to 6 for the events that exist today (Solana, one chain, one provider). Method: take each
counter named in docs 02 to 09 and TELEMETRY.md, read its definition and increment site at `d0dc05d9a`, decide what unit and population it
counts, then query it over W1 and only subtract counters that count the same identity. Where two counters looked incompatible I read the
increment code to find out why. New measurements made by this stream: slot-ledger totals, `ingest_breaks` by kind, the `event_index` band
split, the per-venue funnel and dust, the `ws_server` pod multiplicity, the decomposition of `bot_events_publish_total`, `bot_trade_facts_*` by
writer, the browser sample count, label cardinality and the lane breakdown of committed rows.

Rules used: **Subtract only identical populations.** A comparison is compatible only if (a) both sides count the same identity (tx, fill,
row, frame, fact), (b) both sides cover the same window and the same process set (all pods summed, `increase()` per counter), and (c) the
unit conversion between them is exact or measured. Anything else is a ratio, not a residual.

What this document does not claim: no exact count of events lost on the wire between provider and browser exists anywhere in the system. The
ledger below gives bounds, not a conservation proof.

## 1. Event classes, identity and unit conversion

### 1.1 The classes

| Class | Example | What makes two the same (identity) | Where the id lives | Exists end to end? |
|---|---|---|---|---|
| E0 Provider tx frame | one `SubscribeUpdate::Transaction` from LaserStream | `(chain=solana, signature)`; slot is part of the observation (a forked tx can repeat with another slot) | `laser.rs` frame; counted `laser.rs:3081` | no sequence from the provider; slot only (doc 02 §3) |
| E0b Block meta / slot | `BlockMeta` frame | `slot` | `laser.rs` router broadcast to all lanes | yes: slot continuity detects gaps (doc 02 §6) |
| E1 Decoded instruction event (fill) | one parsed pump.fun / PumpSwap / DAMM / DLMM trade | `(slot, signature, event_index)`; PumpSwap raw index since slot 450,826,000, band cutover 452,000,000, pool-poll rows `event_index = 14,000 + n` | `pulse.trades` ORDER BY key; `event_index` computed in parse | yes up to ClickHouse; lost after (no id in Redis frames except `signals` `seq`) |
| E2a Trade (business) | row in `pulse.trades` | same as E1 | ClickHouse | yes |
| E2b Create / migrate | `pulse.creates`, `pulse.graduations` | create: `mint` once; migrate: `(mint, pool)` [Inferred, not traced] | CH | partial |
| E2c Transfer | `pulse.transfers` | `(slot, signature, instruction index)` [Unknown, stream 04 did not state it] | CH | unknown |
| E2d Holder delta | `pulse.holder_state` | `(mint, owner)`, version `ver`; state, not an event (ReplacingMergeTree by `ver`) | CH | no event id; row count is a flush artefact |
| E3a Candle bucket | bar `(mint or pool, resolution, bucket_start)` | key above; live bar adds `(epoch, bar_seq)` | `rooms.rs`, CH `candles_*` | partial (live only) |
| E3b Card update | registry card mutation | none (counters max-merged, price last-commit-wins) | RAM / `registry:snapshot` | no |
| E3c Board page | board snapshot / tick | `(epoch, tick)` strict chain | `board_publisher.rs`, `pulse_relay.rs` | yes, best in system |
| E4a Pulse frame (`pulse:events`) | `Trade` keyframe or `PriceUpdate` delta | `(epoch, seq)` on card events; `mint` | `redis_bridge.rs` | gap detector exists in FE but is not subscribed (doc 08 §1.4) |
| E4b Room frame (`room:events`) | `trades`, `stats`, `cohorts`, `bar` | `(mint, seq)` for room kinds, `(epoch, bar_seq)` for bars, `holder_seq`, `window_seq` | `rooms.rs`, relay tracker `redis_bridge.rs:1592-1668` | partial: `marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, `status`/`refresh` carry none |
| E4c Per-user bot event | `bots:events:{user}` fact | `(user, useq)` from a Lua script | `user_seq.rs` | server yes, client accepts gaps silently (doc 08 PA-08-02) |
| E5a Signal | `signals:trades` frame | dense `seq` stamped by the indexer; per-bot dedup on `FrameKey` (slot, leg, last signature) | `signals_bridge.rs`, `last_price.rs:422 observe_seq` | seq gap clears the price board; no count of gaps |
| E5b Command | `botcmd:{region}` entry | stream entry id; per-bot `last_applied_seq` (publisher wall-clock micros); manual buys `client_attempt_id` | doc 09 §3 | no producer-side count |
| E5c Fill | bot trade | `(bot_id, mint, side, slot)` unique index; tx signature in `bot_tx_attempts` best-effort | Postgres | persist is three auto-commits (doc 09 PA-09-04) |

### 1.2 Unit conversion, measured (W1)

One provider frame becomes zero or more fills; one fill becomes one row and several derived events. Rates per frame use 113,387,799 frames.

| From | To | Measured ratio | Source (W1 values) |
|---|---|---|---|
| frame | routed tx | 1.0016 | 113,571,874 / 113,387,799 |
| routed tx classes | single-mint / multi-mint / no-mint | 77.1% / 18.9% / 4.0% | `ingest_tx_route_total{class}` |
| frame | parsed fill | 0.724 | 82,084,810 |
| frame | registry-admitted fill | 0.569 | 64,484,015 |
| frame | row sent through the live choke point | 0.454 | 51,490,306 (`writer_sent`) |
| frame | row in `pulse.trades` | 0.542 | 61,509,286 (incl. side-pool 6.07 M and pool-poll 9.42 M) |
| frame | stored via stream only (`event_index < 14000`) | 0.459 | 52,085,488 |
| stored row | `signals` frame mirrored | 0.840 | 51,626,789 / 61,509,286 |
| stored row | `room_trades` published | 0.900 | 55,344,479 |
| stored row | `room_bar` published | 1.449 | 89,157,702 |
| stored row | `room_stats` published | 1.253 | 77,043,063 |
| stored row | `room_cohorts` published | 0.607 | 37,335,072 |
| stored row | `pulse_trade` produced | 1.462 | 89,925,637 (identity unknown, PA-13-05) |
| stored row | `terminal_trade` published | 0.204 | 12,578,593 |
| published event | ws `ws_received` | m = 2.194 (average ws pods up) | observed 2.198 to 2.270 by type |
| `ws_received` | `ws_sent` | 0.138 overall | 168.26 M / 1,225.18 M (per-session interest filter; not loss) |
| persisted bot row | facts published | 1.00 | 93,061 / 93,040 (opened) |
| fact | side-effect receipts | 3 (notifications, gamification, PostHog) | `bot_trade_facts_received_total{writer}` |

These ratios are not constants. They move with the market (one pump.fun curve fill is one event, a router tx can be several) and with the registry
state (a card that is not carded produces a fill that is not folded). They are the unit-conversion factors a reader needs; they are not
invariants an alert can use.

## 2. Boundary inventory: what exists, what does not

Scrape interval is 30 s for every job in the baseline (doc 05 §Scope; per-service ServiceMonitors for st-api and st-ws were not re-read, so
for those two the interval is [Inferred] 30 s). All counters are in-process and **reset on restart**; Prometheus holds the history, `increase()`
compensates for resets (Part 5.3). "Survives restart" below means: does the quantity survive as a durable record, not the Prometheus series.

### 2.1 Received

| Item | Metric, labels | Incremented at | Scope | Durable? |
|---|---|---|---|---|
| Stream-A tx frames | `st_indexer_stream_tx_frames_total` (no labels) | `laser.rs:3081` (`observe_late_frame_at_socket`), exposed as a hand-written text gauge-of-atomic at `daemon_metrics.rs:2104-2110` | process-wide, Stream A only; no provider label; B, T, slot-status have none | no; Prometheus only |
| Late frames | `stream_late_frames_total` | `laser.rs:3081+` | W1 1,943 (0.0017%) | no |
| Blockmeta frames | `st_indexer_blockmeta_frames_total` | router | W1 1,211,480, i.e. 4.67/s against about 2.5 slots/s: per-lane double counting or two streams, [Unknown] (doc 02) | no |
| Handler updates | `ingest_handler_updates_total`, `_lane_total{lane}` | `daemon_metrics.rs:2006` | all update kinds (tx, account, blockmeta ×lanes): 130.5 M, **not** comparable with frames | no |
| Slot ledger `expected_txs` | `pulse.slot_expected.expected_txs` | `slot_ledger.rs` (socket lane) | per sealed slot, `chain` column present | **yes**, ClickHouse |

Provider side: no acknowledgement and no sequence protocol (doc 02 §3). Gap detection is by BlockMeta slot continuity
(`blockmeta_slot_gaps_total` 3,207 in W1, mostly legitimate chain skips) and the slot ledger.

### 2.2 Parsed, rejected-with-reason, deduplicated

| Boundary | Metric, labels | Incremented at | Compatible with | Note |
|---|---|---|---|---|
| Parsed fills | `st_indexer_decode_funnel_total{venue,stage=parsed}` | `st-indexerd.rs:12620-15680`, one site per venue arm | fills of the same venue | 15 venue labels, bounded |
| Parser hit/miss | `st_indexer_parser_calls_total{parser,matched}` | `parser_calls.note` | calls, not fills; 3.8% apart from parsed | |
| Rejected: dust | `st_indexer_ingest_dust_dropped_total{venue}` | `slot_ledger.rs:1948 note_dust_drop`, `store_rule.rs:120` | fills | reason is single and implicit (dust) |
| Rejected: trade-leg bound | `decode_funnel{stage=writer_refused}` | `st-indexerd.rs:548` | fills | W1: 2 |
| Rejected: quarantine | `ch_rows_total{table=trades_unpriced}`, row table `pulse.trades_unpriced` | writer | rows | 4,115,204 |
| Rejected: failed tx | `st_indexer_failed_tx_skipped_total` | listed by `prom_discover`; not read | | stream filters `failed=false` at the provider |
| Rejected: registry-side | none unified. Scattered: `skipped_quotes`, `damm_dbc_auth_skips`, `native_birth_refused`, `pending_pumpswap` TTL expiry, `card_first_price_skipped_total` | various | | **no `rejected{venue,reason}` counter** |
| Deduplicated: writer | `ch_rows_total{outcome=dedup_boot_band|dedup_committed|dedup_preexisting|dedup_in_batch}`; funnel `writer_deduped` | `clickhouse.rs:22240-22265` | rows | W1: 6,354 + 583 + 108 + 2 |
| Deduplicated: registry | `card_counters_duplicates_suppressed_total` | exact-counter overlay | counter updates | 24,142 in 7 d; the registry has no signature dedup itself (doc 03 PA-03-14) |

### 2.3 Processed, persisted

| Boundary | Metric | Incremented at | Semantics (read from code) | Compatible with |
|---|---|---|---|---|
| Registry applied | `decode_funnel{stage=registry}`; `st_indexer_registry_fills_total{path,source}` | `st-indexerd.rs:3418` (pumpswap) and per venue arm; registry fills curve+pumpswap live W1 60,756,303 | counts the fill at hand-off to `handle_trade`; **not** emitted for side-pool fills | fills of main-pool path only |
| Writer accepted | `decode_funnel{stage=writer_sent}` / `writer_send_failed` | `st-indexerd.rs:582-584` | after `ch.try_send`; **skipped by the side-pool early return (`:463`) and by pool-poll (`:33909`)** | only live, non-side-pool rows |
| Writer inserted | `st_indexer_ch_rows_total{table,outcome=inserted}` | `clickhouse.rs:25897/25915` (`stats.*_inserted += 1`) then delta-synced `clickhouse.rs:588-640` | counted when the row is **accepted into the Inserter buffer**, not when committed | rows buffered by this process (WAL-adopted records not counted, [Hypothesis]) |
| Writer committed | `st_indexer_ch_insert_rows_{sum,count}{table}` and `ch_inserts_total{table,outcome}` | `note_table_commit_by` `clickhouse.rs:22555` | rows per committed INSERT | rows of the same table |
| Stored (funnel) | `decode_funnel{stage=stored}` | `clickhouse.rs:22576`, lanes Live and PoolPoll only | at commit | includes pool-poll rows that never passed `writer_sent` |
| Committed by producer | `st_indexer_ch_ingest_freshness_seconds_count{producer}` | `clickhouse.rs:22557-22563` | one observation per committed row: live 61,344,446; gap_heal 8,393; catch_up 27; seven_day_backfill 0 | rows, exact lane split |
| Slot ledger | `pulse.slot_expected.{expected_rows,committed_rows}`, `pulse.ingest_breaks{kind,status,expected,landed}` | `slot_ledger.rs` (handler and writer ack) | per slot, dual-entry | rows of `pulse.trades` |
| ClickHouse side | `system.part_log` NewPart rows per table | CH | ground truth for what CH accepted | rows |
| WAL / durability | `ch_wal` counters; `quarantine/` rejects regress the persist frontier | `ch_wal.rs` | pending | not queried by this stream |

Small tables (`holder_state`, `transfers`, `cohorts`, `token_card` …) have `inserted` and `insert_rows` counters but **no slot ledger and no
ids**; their reconciliation is by part_log only (Part 3, L9).

### 2.4 Published, consumed, delivered, applied, acknowledged

| Boundary | Metric, labels | Incremented at | Notes |
|---|---|---|---|
| Produced (inside the process) | `rt_events_total{hop=produced,event_type}` | `metrics_realtime.rs:701` (record fn), per-bridge callers | 4 hop labels only: `produced, published, ws_received, ws_sent` (`metrics_realtime.rs:135`); no `persisted`, no `acked` |
| Published to Redis | `rt_events_total{hop=published}`; board: `st_indexer_board_redis_publish_total`; signals: `st_indexer_signals_stream_mirrored_total` (`redis_bridge.rs:1241`); bots: `bot_events_publish_total{service,channel,outcome}` (`metrics_rev5.rs:669`), `botd_events_published_total{result}` (`metrics.rs:1164`) | various | **no per-channel counter**: `rt` counts by `event_type`, not by Redis channel; PUBLISH return value (subscriber count) is not recorded |
| Known drops | `rt_events_dropped_total{hop,event_type,reason}` (`metrics_realtime.rs:504`): reasons `egress_full, encode_failed, fenced, lagged, lock_vacant, mailbox_full, not_viewed, publish_failed, quality_floor, room_evicted, conflated, unknown_mint, boot_band_replay, ceiling` | `redis_bridge.rs:652-672` etc. | `lagged` at the pulse bridge is recorded under `event_type=other` (type unknown) |
| Transform | `rt_events_transformed_total{from,to}` | pulse bridge | `pulse_trade → price_update` 72,506,916 |
| Consumed by ws | `rt_events_total{hop=ws_received,job=st-ws-server}`; `ws_room_frames_total{verdict}` (`metrics_rev5.rs:1115`, `redis_bridge.rs:1668`) | ws redis bridge | per pod; sum over pods = published × pods subscribed |
| Delivered to socket | `rt_events_total{hop=ws_sent}`; `ws_frames_dropped_total{class,path}` (`metrics.rs:3703`); `ws_frames_conflated_total` (`metrics.rs:3718`); `ws_egress_bytes_total` | ws manager | `ws_sent` counts frames put into the session channel, after interest filtering; there is no "intended recipients" count |
| Gap seen at relay | `ws_room_seq_gap_total` (`metrics_rev5.rs:1133`) | relay tracker | 0 in W1, but 35% of frames are `unsequenced` (Part 3, L8) |
| Applied by browser | `rt_client_latency_seconds{hop=client_received|client_applied|client_rendered}`, `rt_client_reports_total{outcome}` | client reports (sampled) | W1 samples: received 1.41 M, applied 8.11 M, rendered 2.57 M vs ws_sent total 168.3 M: **a sample, not a count** |
| Consumed by botd | `signals_dispatched_total` (`metrics.rs:2217`), `signals_dispatcher_dropped_total` (`metrics.rs:3054`), `botd_control_applied_total{outcome,action}`, `bot_last_price_board_cleared_total{reason}` | `botd` dispatcher | dropped has no reason label in W1 (single series) |
| Acknowledged | `botcmd`: XACK after apply (Ok or Err; doc 09 §3). `signals:trades`, `pulse:events`, `room:events`, `bots:events:*`: Pub/Sub, **no ack**. `signals:frames` stream: capped 30,000, not consumed by botd. Provider: none. ClickHouse: HTTP success + `insert_deduplication_token` | – | `botd_control_pending_entries` gauge |

### 2.5 Compatibility verdicts for adjacent pairs

| Pair | Same identity | Same window | Same unit | Subtractable? |
|---|---|---|---|---|
| frames vs routed txs | tx | yes | tx | **yes** (+0.16%) |
| frames vs slot-ledger `expected_txs` | tx | sealed slots only | tx | yes, with the sealed-slot caveat (−0.09%) |
| frames vs handler updates | tx vs {tx, account, blockmeta×lanes} | yes | no | **no** (PA-02-07 resolved: 130.5 M ≈ 113.6 M tx + 4× 1.21 M blockmeta + ≈12 M account updates) [Inferred] |
| frames vs parsed | tx vs fill | yes | no | **no** (ratio only) |
| parsed vs registry | fill | yes | fill | yes only after removing dust and side-pool (Part 3, L3) |
| registry vs writer_sent | fill | yes | fill | **no for PumpSwap** (9.6 M gap without reason); yes elsewhere |
| writer_sent vs stored | fill vs row | yes | row | **no** until side-pool and pool-poll are added (then yes) |
| stored vs `inserted` vs `part_log` vs `committed_rows` | row | yes | row | yes (within 0.3%) |
| `inserted` vs `part_log` for `holder_state` | row | yes | row | formally yes, **observed +8.9%** (PA-13-04) |
| `query_log.written_rows` vs table rows | row incl. MV targets | yes | no | **no** |
| indexer `published` vs ws `ws_received` | frame | yes | frame × pods | yes after dividing by pod multiplicity m |
| `ws_received` vs `ws_sent` | frame | yes | frame, filtered | no (filter, not loss) |
| `ws_sent` vs browser samples | frame | yes | sampled | **no** |
| signals mirrored vs dispatched+dropped | frame | yes | frame | **yes** (−0.35%) |
| `bot_events_publish_total` vs `botd_events_published_total` | event on a channel vs event | yes | per channel vs per event | no (2.02×, resolved) |
| `bot_trade_rows` vs `facts_published` vs `facts_received` | fact | yes | received is per writer (×3) | yes after ÷3 |

## 3. The 72 h ledger (compatible pairs only)

Values are `increase(x[72h] @ 1793295000)` unless stated; `evidence/13-accounting/ledger-trades.tsv` and `ledger-delivery.tsv` hold the full
rows. "Confidence" is on the residual itself, not on the underlying counters.

```mermaid
flowchart LR
  P["provider frames L0\n113.39 M"] --> R["lane-routed L1\n113.57 M"]
  P --> SL["slot ledger txs L1b\n113.29 M"]
  R --> PA["parsed fills L2\n82.08 M"]
  PA -->|dust 4.98 M| X1((intentional))
  PA -->|"unlabelled 18.7 M PumpSwap"| X2((unexplained))
  PA --> RG["registry L3\n64.48 M"]
  RG --> WS["writer_sent L4\n51.49 M"]
  WS --> CH["pulse.trades rows L5\n61.51 M"]
  SP["side-pool 6.03 M (bypass)"] --> CH
  PP["pool-poll RPC 3.91 M (bypass)"] --> CH
  CH --> SG["signals mirrored D1\n51.63 M"]
  CH --> PB["pulse/room/board published"]
  PB --> WR["ws_received ÷ 2.194 pods"]
  WR --> WSN["ws_sent (interest-filtered)"]
  WSN -.->|"sampled only"| BR["browser applied"]
  SG --> BT["botd dispatched+dropped D2\n51.44 M"]
```

Legend: solid = counted and compared in this document; circles = classified residuals; dashed = no exact counter exists.

### L0 → L1: provider frames to lane-routed txs [Verified]

| | Value | Δ |
|---|---|---|
| frames `st_indexer_stream_tx_frames_total` | 113,387,799 | – |
| routed `ingest_tx_route_total` (single 87,540,396 + multi 21,439,538 + no_mint 4,591,940) | 113,571,874 | +0.16% |
| slot-ledger `expected_txs` (1,203,516 sealed slots) | 113,291,325 | −0.09% |
| late frames | 1,943 | 0.0017% |

Residual ±0.16%. Class: measurement skew (the three counters are read at different moments and `increase()` extrapolates), not loss.
The slot ledger omits half-joined slots after a rejoin by design (`slot_ledger.rs` header), so −0.09% is the lower-bound of what sealed slots saw.
**Provider omission cannot be observed here**: nothing compares what the provider should have sent with what arrived except slot continuity and the
ledger, which both start from what arrived. Confidence: high that no *socket-to-lane* loss exists; **none** about provider omissions.

### L2 → L5: parse to ClickHouse, per venue [Verified numbers, Inferred mechanism]

Per-venue funnel (`funnel-by-venue.tsv`). Totals: parsed 82,084,810; dust 4,983,302; registry 64,484,015; writer_sent 51,490,306; stored 61,415,907.

| Leg | Value | Share | Class | Confidence |
|---|---|---|---|---|
| parsed − dust − registry | 12,617,493 | 15.4% of parsed | mixed: side-pool fills never reach the registry stage (≈6.0 M, derived below) and 6.6 M with no reason | residual of 6.6 M: low |
| registry − writer_sent | 12,993,709 | | side-pool and pool-poll bypass is *not* in registry; PumpSwap alone loses 9.6 M here (32.39 M → 22.78 M) | **unexplained** for PumpSwap |
| stored − writer_sent | 9,925,601 | 16.2% of stored | **metric bypass**: side-pool 6.03 M (DLMM 2.78 M, Whirlpool 1.69 M, CLMM 1.18 M, DAMM v2 0.21 M, CPMM 0.09 M, DAMM v1 0.05 M, v4 0.03 M) + pool-poll 3.91 M (funnel venue `other`); CH confirms 6,065,060 side-pool rows and 9,423,798 rows with `event_index ≥ 14000` | high (reproduced within 0.1%) |
| parsed − stored over parsed venues | 24.57 M | 29.9% of parsed | dust 4.98 M, unpriced 4.12 M, rest unlabelled: PumpSwap 18.7 M, DAMM v2 0.12 M after dust, others < 0.1 M each | |
| writer dropped | 5,114 | 0.008% | persistence/processing failure, all 10-27 flood | high |
| writer dedup | 7,047 | 0.011% | intentional (boot band, committed, pre-existing) | high |
| writer refused | 2 | – | intentional | high |
| `send_failed` | 0 | – | – | high |

How the 9.93 M decomposes, row by row: stored 61,415,907 = writer_sent 51,490,306 (84.0%) + side-pool bypass ≈ 6.03 M (9.8%) + pool-poll `other` 3.91 M
(6.4%); the arithmetic closes within 0.02% (61,415,907 − 51,490,306 − 6,033,800 − 3,912,470 = −20,669). CH independently: `event_index < 14000`
52,085,488 vs `writer_sent` 51,490,306 (+1.2%; the 595 k difference is 264 k side-pool in that band, 8.4 k heal rows and 0.32 M unexplained).

PumpSwap is the one venue where the unlabelled loss is large. Its stored volume equals `writer_sent` (22,773,087 vs 22,777,816, −0.02%), so *after*
the registry the leg is clean; the 18.7 M disappears between `parsed` and `writer_sent`: 41.49 M → 32.39 M at the registry (not admitted, no reason)
and 32.39 M → 22.78 M between registry and the writer (registry stage is counted before the card door at `st-indexerd.rs:3418`; fills can be parked
in `pending_pumpswap` with a 120 s TTL, doc 03 §5.2). **Class: unexplained.** It is more likely intentional filtering (PumpSwap parses every pool, the platform
cards only registered ones) than loss, because the row-level ledger shows no matching shortfall (L5), but that is an inference.

### L5: the commit end [Verified]

| Count | Value | vs `part_log` |
|---|---|---|
| slot-ledger `committed_rows` | 61,326,753 | −0.30% |
| ingest-freshness count by producer (live 61,344,446 + gap_heal 8,393 + catch_up 27) | 61,352,866 | −0.26% |
| funnel `stored` | 61,415,907 | −0.15% |
| `inserted` | 61,495,603 | −0.02% |
| `part_log` NewPart rows | 61,510,345 | – |
| table rows by `block_time` in W1 | 61,509,286 | 0.00% |

Residual 0.30% spread: window-edge timing (the ledger is keyed by `flushed_at`, the table by `block_time`) plus lost last scrapes. Duplicates in the
table: none in a one-hour sample (753,487 rows, 753,487 unique keys, 2026-10-28 12:00Z) [Verified]; 13 settled days from July/August hold
duplicates (doc 04), outside W1. Confidence: high for "what CH holds equals what the app committed".

### L6: row-level loss, the dual-entry ledger [Verified, semantics Inferred from `slot_ledger.rs` header]

Over W1: 1,203,516 sealed slots. `expected_rows` 57,486,896; `committed_rows` 61,326,753. In slots where committed < expected: 68,904 rows over
1,832 slots (0.12% of expected). Breaks recorded in W1 (`pulse.ingest_breaks`, latest state per break):

| kind | status | breaks | slots | expected | landed | meaning |
|---|---|---|---|---|---|---|
| gap_queue | resolved | 558 | 13,011 | 0 | 998 | gaps healed from chain |
| restart_gap | resolved | 26 | 5,418 | 0 | 68 | restart gaps healed |
| expected_lost | **open** | 2 | 19 | 932 | 0 | **932 rows lost, not recovered** |
| slot_missing_rows | written_off | 7 | 7 | 313 | 276 | 37 rows written off |
| recount_delta | open | 5 | 5 | 197 | 192 | 5 rows |
| phantom_finalized | open | 803 | 803 | 31,103 | 37,744 | landed exceeds expected by 6,641 rows (phantoms or extras in delivered slots) |

Known unrecovered loss: 932 + 37 + 5 = **974 rows = 1.6e-5 of the 61.5 M committed** (≈ 325 rows/day). Healed rows (lane counters): 8,420 (gap_heal 8,393
+ catch_up 27), against 1,066 recorded in the break table; the two populations differ (the break table only records breaks the audit opened), [Inferred].
Also: the ledger's own invariant (`committed ≈ expected`) is violated *upward* by 3,908,761 rows in W1 (6.8%): slots in which the writer committed more
than the handler claimed to send. This is the same 3.9 M as the pool-poll band, because pool-poll and side-pool commits have no `expected` entry,
[Hypothesis; settle by adding the lane to the ledger]. So the ledger today proves "no more than ≈70 k short rows per 72 h" but cannot *also* prove
"no extras", and a +6.8% structural offset hides −6.8% of true loss from any alert built on `committed − expected`.

Open ledger debt, now: `gap_queue` 16,937, `slot_missing_rows` 141,777, `phantom_finalized` 11,287, `recount_delta` 4,532, `restart_gap` 96, `pg_pulse_parity` 49
(`st_indexer_ingest_breaks{kind}` at 17:30Z). They never close on visible time scales (doc 03 PA-03-18), so "open count" is a stock, not a rate.

### L7: indexer to Redis (publication), by event type [Verified]

Counted as `produced − published − quality_floor − transformed` per type (`rt_events_total`, `rt_events_dropped_total`, `rt_events_transformed_total`).

| Event type | produced | published | known drops | transformed | residual | Class |
|---|---|---|---|---|---|---|
| room_bar | 89,157,702 | 89,159,772 | 0 | 0 | +2,070 | balanced |
| room_stats | 77,043,063 | 77,043,053 | lagged 1,880,519 at hop `produced` | 0 | 10 | balanced; the `lagged` drop is booked at the `produced` hop but produced still equals published: semantics unclear (PA-13-06) |
| room_trades | 55,344,479 | 55,344,471 | not_viewed 5,501,945 and room_evicted 3,926 at hop `ingest` (before produced) | 0 | 8 | balanced |
| room_cohorts | 37,335,072 | 37,335,065 | 0 | 0 | 7 | balanced |
| terminal_trade | 12,578,593 | 12,569,086 | 0 | 0 | 9,507 (0.08%) | small, unexplained |
| discover_top | 5,064,327 | 5,061,110 | 0 | 0 | 3,217 (0.06%) | small |
| pulse_metadata | 27,861,366 | 26,674,915 | quality_floor 1,124,970 | 0 | 61,481 (0.22%) | intentional filter, small residual |
| pulse_new | 166,906 | 160,914 | quality_floor 5,851 | 0 | 141 | ok |
| pulse_migrated | 7,376,239 | 6,403,307 | quality_floor 240,694 | 0 | **732,238 (9.9%)** | unexplained or lagged |
| **pulse_trade** | 89,925,637 | 7,998,718 (keyframes) | quality_floor 1,516,104 | 72,506,916 → price_update | **7,903,899 (8.8%)** | only 1,810,593 `lagged{event_type=other}` is a candidate; **6.09 M (6.8%) unexplained** |
| price_update | 72,525,027 | 72,525,009 | 0 | – | 18 | balanced (the transform replacement is also counted at `produced`) |

Total candidate for broadcast `Lagged` loss: `lagged` 1.81 M (other, published hop) + 1.88 M (room_stats, produced hop) = 3.69 M in W1, versus 5.14 M
over 7 d (doc 04), 3.09 M of that on 10-26 18:14Z to 10-27 18:14Z (the flood day). Every `Lagged` event triggers a global resync frame to every client
(doc 04 §5.2). Confidence: the room plane is balanced to 1e-6 and the residuals of 0.06% to 0.2% are plausible measurement skew; the pulse_trade
and pulse_migrated residuals are real until someone explains them.

`pulse_trade produced` is 1.48× the live registry fills (60,756,303) and 1.75× `writer_sent`, so the identity of a `pulse_trade` event is not "one fill".
It cannot be a leg of the fill ledger until its identity is defined (PA-13-05).

### L8: Redis to ws-server to socket [Verified / Inferred]

Pod multiplicity m = `sum(sum_over_time(up{job="st-ws-server-metrics"}[72h])) × 30 / 259200` = **2.194** (28 distinct ws pods in 72 h overlap at rollouts).
`ws_received / published` per type: room_bar 2.208, room_stats 2.232, room_trades 2.231, room_cohorts 2.235, terminal_trade 2.213, pulse_metadata 2.223,
pulse_migrated 2.211, price_update 2.235, pulse_trade 2.198, pulse_new 2.258, pulse_evict 2.270. Spread vs m: +0.2% to +3.5%. Residual:
**no loss detectable at the 3% level between Redis and ws memory**. Confidence: moderate (m is an average; Pub/Sub has no per-message evidence).

`ws_room_frames_total` (all verdicts) 576,013,011 = m × 262.5 M room-class frames published, consistent. Sequenced `ok` 374,354,576 ÷ 2.22 = 168.6 M vs room
`trades+stats+cohorts` published 169.7 M. **`unsequenced` 201,626,749 ÷ 2.22 = 90.8 M vs `room_bar` 89.2 M + status/refresh 0.08 M: +1.7%.** So the
"35% unsequenced" of doc 05 PA-05-13 is almost entirely `room_bar` frames, which carry `(epoch, bar_seq)` and not the room `seq` the relay tracker
(`redis_bridge.rs:1592-1668`) looks for. It is a missing tracker, not a missing sequence. `ws_room_seq_gap_total` = 0 and `gap` = 0 therefore means "no
gap in `trades/stats/cohorts`", and says nothing about bars. [Inferred, two numbers agreeing to 1.7%]

Between `ws_received` and `ws_sent`: 1,225.18 M in, 168.26 M out (13.7%). Not loss; per-session interest. Conflated 2,022,136 (intentional coalescing, equals the
`rt_events_dropped{reason=conflated}` sum). Dropped `ws_frames_dropped_total` 0 in W1, 10,558 structural evictions in the 7 d window (one burst, doc 08).
Nothing in the system counts *intended* recipients, so the `ws_sent` leg cannot separate "filtered" from "lost for this session".

### L9: derived and small tables [Verified]

| Table | App `inserted` | `part_log` | Δ | Note |
|---|---|---|---|---|
| trades | 61,495,603 | 61,510,345 | +0.02% | ok |
| trades_unpriced | 4,115,204 | 4,117,432 | +0.05% | ok |
| transfers | 12,806,252 | 12,863,704 | +0.45% | ok |
| cohorts | 2,087,837 | 2,082,272 | −0.27% | ok |
| holder_state | 79,156,528 (`insert_rows_sum` 78,647,635) | 86,216,880 | **+8.9% more in CH** | PA-13-04 |

`holder_state` by window, app counter vs `part_log`: 10-26 17:30Z–10-27 00:00Z 7,642,818 vs 7,595,966 (+0.6% app); 10-27 00:00–12:00Z 13,834,054 vs
16,607,709 (**−16.7%**); 10-27 12:00–24:00Z 15,770,386 vs 15,703,377 (+0.4%); 10-28 whole day ≈ −9.3%; 10-29 00:00–17:30Z 18,029,909 vs 19,983,089 (**−9.8%**).
All `part_log` rows for the table come from the one ClickHouse user and 54,425 INSERTs (matching the app flush count), maximum 117,013 rows in one INSERT. The gap
therefore is not another client. It is not a restart artefact either (10-27 12:00–24:00Z holds four restarts and agrees). Hypotheses [Hypothesis]: (a) rows
re-inserted by `ch_wal::adopt_due` after a leader change are committed but not counted in `holder_state_inserted`; (b) the image-row inserter and the 0034-row
inserter (`clickhouse.rs:25878` vs `25893`) are counted in one stat but committed in a different number of parts. Cheapest check: add a `committed_rows`
outcome beside `inserted` (a one-line change in `note_table_commit_by`) and compare per day.

### L10: signals and bot facts [Verified]

| Leg | Value | Δ |
|---|---|---|
| signals mirrored by the indexer (`st_indexer_signals_stream_mirrored_total`) | 51,626,789 | +0.26% vs `writer_sent` 51,490,306 |
| `signals_stream_rejected_total` | 148 | 0.0003% |
| botd `signals_dispatched_total` 28,213,143 + `signals_dispatcher_dropped_total` 23,230,411 | 51,443,554 | **−0.35%** (183,235 frames) vs mirrored |
| of which dropped by design (engine cannot run the venue; `BOT_LAUNCHPADS_ENABLED=pump.fun`) | 23,230,411 | 45.2% of what reaches botd |

Residual −0.35%: Pub/Sub loss, subscription reconnects (`bot_last_price_board_cleared_total{reason=reconnect}`) and the botd restarts (22 pods in 7 d), plus the two
counters being scraped on different pods. Class: messaging loss, bounded. Confidence: moderate; the dispatcher drop label has one series so the by-design drops cannot be
told from `Lagged` drops inside botd (`Lagged(n)` is logged, not counted, doc 09 §2.1). 45% of the signal firehose crosses Redis and is discarded by design.

Bot facts (paper and live): rows `bot_trade_rows_total` opened 93,061, closed 92,348, tier 15,298; published 93,040 / 92,242 / 15,298 (−0.02% / −0.11% / 0.00%);
received per writer 92,950 / 92,944 / 92,950 opened, 92,257 closed, 15,342 tier. **Doc 05's "33.3%" is `received ÷ published` with three writers in the numerator**
(601,644 ÷ 3 = 200,548 against 200,580 published, −0.02%). Persist failures: buy 198, sell 67 (0.21% / 0.07% of rows). Commands applied: 6,169 ok, 36 err, 0 expired;
the producer side has no counter, so issued − applied is not computable (PA-13-10).

### L11: browser [Unknown]

`client_applied` samples: 8,105,061 (W1) against 168,263,432 `ws_sent`: 4.8%. `rt_client_reports_total`: 31,870 accepted, 91 `rejected_rate`, 1 `rejected_schema`.
The canary checks a REST diff of a window per token for 10 tokens (7 d: 8,399,713 rows checked, 2,834 missing = 0.034%; 3.9% of checks truncated; doc 08 §3.2). That
is the only end-to-end loss estimate in the system and it excludes Cloudflare, deflate, the second ws pod and every unsequenced class. **There is no measurement of frames
lost between `ws_sent` and the browser's store.**

### Ledger summary

| Leg | Quantity | Residual | Confidence |
|---|---|---|---|
| frames → lanes | 113.39 M → 113.57 M | +0.16% | high |
| lanes → parse | tx → fills | ratio only | – |
| parse → ClickHouse | 82.08 M fills → 61.5 M rows | 18.7 M PumpSwap unlabelled, 4.98 M dust, 4.12 M unpriced | low for PumpSwap |
| commit end | five counts | 0.30% | high |
| row loss recorded | ledger | 974 rows (1.6e-5), plus 5,114 dropped in the flood | high that these are lower bounds |
| ledger invariant | committed − expected | +3.91 M (+6.8%) structural | explains nothing about loss; needs the lane |
| produce → publish (room plane) | 259 M | ≤ 0.002% | high |
| produce → publish (pulse plane) | pulse_trade, pulse_migrated | 7.9 M + 0.73 M | low |
| publish → ws memory | per type | ±3% around m | moderate |
| signals → botd | 51.63 M | −0.35% | moderate |
| facts persist → publish → receive | ≈ 200 k | ≤ 0.3% | high |
| socket → browser | – | unmeasured | none |

## 4. Residual classification

| Residual | Size (W1) | Class | Evidence | Cheapest instrument that would settle it |
|---|---|---|---|---|
| Dust at parse | 4,983,302 fills | intentionally filtered | `ingest_dust_dropped_total{venue}` | none needed |
| Trade-leg bound refusals | 2 | intentionally filtered | funnel `writer_refused` | none |
| Unpriced quarantine | 4,115,204 | intentionally filtered (kept in a table) | `trades_unpriced` | none |
| Quality-floor drops (pulse frames) | 2,887,756 (pulse_trade 1,516,104; metadata 1,124,970; migrated 240,694; new 5,851; final_stretch 138) | intentionally filtered | `rt_events_dropped{reason=quality_floor}` | none |
| `not_viewed` at room ingest | 5,501,945 | intentionally filtered | `rt_events_dropped{hop=ingest}` | none |
| Price update replacing trade | 72,506,916 | expected coalescing (transform) | `rt_events_transformed_total` | none |
| WS conflation | 2,022,136 | expected coalescing | `ws_frames_conflated_total` | none |
| Side-pool rows not in `writer_sent` | ≈ 6.03 M | metric definition bug (not loss) | `st-indexerd.rs:463` vs `:582`; per-venue funnel; CH `ohlc_side_pool` 6,065,060 | count `WriterSent` in the early return (one line) |
| Pool-poll rows not in `writer_sent` | ≈ 3.91 M | metric definition bug; also an unaccounted RPC-fed source | `st-indexerd.rs:33909`; CH `event_index ≥ 14000` | `ev_in{adapter=rpc_poll}` plus lane label on `inserted` |
| Provider omission | **unknown** | provider omission | no counter compares provider truth with arrival | periodic RPC block-sample reconciliation (Part 6.3) |
| Parse → registry, no reason | ≈ 6.6 M after dust and side-pool | unexplained (likely filter) | per-venue funnel | `rejected{venue,reason}` at each early `continue` in the venue arms |
| PumpSwap registry → writer | 9.6 M | unexplained | funnel; pending_pumpswap TTL 120 s | same, plus 1 in 10,000 tx decision-path log |
| Writer `dropped` | 5,114 | persistence failure (OOM flood) | `ch_rows_total{outcome=dropped}` | exists |
| Known unrecovered rows | 974 | processing / persistence failure | `ingest_breaks` | exists; breaks never close (PA-03-18) |
| Broadcast `Lagged` | 3.69 M events | messaging loss | `rt_events_dropped{reason=lagged}` | per-type attribution (type is `other`) |
| pulse_trade produced − published − transformed − filtered | 6.09 M (6.8%) | unexplained | L7 | per-fill `produced` identity: label `source`, count once per fill |
| pulse_migrated | 0.73 M (9.9%) | unexplained | L7 | same |
| holder_state | +7.5 M rows in CH over the app | unexplained (CH has more than the app counted) | L9 | `committed_rows` outcome by lane |
| Signals (indexer → botd) | 183,235 frames (0.35%) | messaging loss | L10 | botd counter of `observe_seq` gaps and `Lagged(n)` |
| Signals dropped by design | 23,230,411 | intentionally filtered at the wrong end | `signals_dispatcher_dropped_total` | `reason` label; filter at the indexer |
| Pub/Sub generally | unknown | messaging loss | no replay (doc 06) | per-channel publish counter + subscriber count from PUBLISH reply |
| Browser | unknown | browser drop | sampled only | exact `client_frames_applied` counter reported per minute |
| Bot commands | unknown | processing / messaging loss | no producer counter | `botcmd_issued_total{action}` at st-api |
| Persist-failed bot fills | 265 (198 buy, 67 sell) in W1 (extrapolated) | persistence failure | `bot_trade_persist_failed_total` | exists; no reconciler (doc 09 PA-09-04) |

## 5. Blind spots

### 5.1 Cardinality [Verified]

Prod series for the `st-*-metrics` jobs: 59,077 (17:20Z). Largest families: `wt_ch_query_seconds_bucket` 4,488; `http_request_duration_seconds_bucket` 4,368;
`wt_pg_query_seconds_bucket` 3,876; `rt_client_latency_seconds_bucket` 3,263; `wt_stage_seconds_bucket` 2,704; `st_indexer_ch_query_duration_seconds_bucket` 1,696.
**No metric carries a per-mint, per-user, per-bot or per-wallet label**: a query for `mint`, `user_id`, `bot_id`, `user`, `wallet` labels returned only
`rt_canary_token_info{mint}` (10 series). **No metric carries a `chain` label** (`count by (__name__)({chain=~".+"})` returns nothing); the ClickHouse tables do
(`slot_expected.chain`, `ingest_breaks.chain`). Consequences:

- Cost today is bounded and small, which is correct for hot counters; it also means "which token lost events" is unanswerable from Prometheus. That belongs to the
  slot ledger (per slot) and to sampled traces, not to labels.
- `pod` is a target label, so every rollout multiplies series (111 series per counter across 45 d; 1,443 for `st_stream_a_venue_bytes_total` across prod and staging
  with the filter off). Every query must `sum` over pods.
- Adding `chain` multiplies each family by the number of chains (2 to 3) and is affordable: the 400 largest families are histograms by bucket, not the counters this document
  proposes (about 15 counters × 12 stages × 3 chains × 5 classes < 3,000 series).

### 5.2 Scrape interval versus bursts [Verified]

The scrape interval is 30 s; the process works at sub-second scale. Direct evidence in W1: `ingest_queue_saturated_total` rose by **58,853** events while
`max_over_time(ingest_queue_depth_lane)` over the same 72 h is exactly 4,096 (the cap), a value a 30 s gauge samples only when it is caught full. The counter saw
what the gauge cannot. Other consequences: `st_indexer_board_*` window overruns (p99 163 ms, max 793 ms, doc 03) are visible only through histograms; peak
rates reported as "max 872 frames/s" are 5-minute rates (per-second peak unknown). Rule: every loss or saturation signal must be a counter or a histogram, never a gauge.

### 5.3 Counter resets, 17 indexerd pods in 72 h [Verified]

All indexer counters reset at each pod start (17 pods, 16 starts in W1, 6 in the 10-27 flood). `increase()`/`rate()` detect a reset (value decreases) and add
the post-reset value, so totals are right, with two systematic errors:

1. **Lost tail.** Each terminating pod's last interval (up to 30 s) is never scraped. Bound per restart ≤ 30 s × 437/s = 13,100 frames; over 16 restarts ≤ 210 k
   (0.19%) in the worst case, mean half of that. This is the same sign for every counter, so ratios between two counters of the same pod barely move; it matters for
   comparisons across planes with different pods (indexer vs ws vs botd). The 0.30% commit-end spread is of this order.
2. **First-sample rule.** A series born in the window contributes nothing for its first increment (`increase()` extrapolates from the first sample). For common events this
   is invisible; for rare events (persist failures 265, `expired` commands 0, `applied_err` 36) it undercounts by up to one event per pod: doc 09 measured a per-pod
   counter of 264 buy persist failures since 12:10Z against 1,452 extrapolated for seven days. Rare-event counters must be read per pod or pre-initialised at 0 at boot
   (the writer does this on purpose for `ch_rows`, "zero deltas are still recorded", `clickhouse.rs:577-583`).

Also: `st_indexer_stream_tx_frames_total` is a hand-written line from an atomic (`daemon_metrics.rs:2104`); it follows counter rules in practice but is not registered in the
metrics registry, so any registry-level tooling will not see it. Sub-second state that is *not* a counter (room `seq`, `useq`, signal `seq`, tracker watermarks) restarts from a new
base at each restart and cannot be compared across a restart without the epoch (Part 6).

### 5.4 Process-wide versus handler-scoped counters [Verified]

| Counter | Scope | Trap |
|---|---|---|
| `stream_tx_frames_total` | whole process, Stream A | not per provider, not per lane; B, T, slot-status absent |
| `ingest_handler_updates_total` | all update kinds, includes BlockMeta broadcast to all lanes | 130.5 M vs 113.4 M frames |
| `parser_calls_total` | per parser invocation | 17 per tx; 3.8% apart from `parsed` |
| `decode_funnel` | live fills only, three different increment sites per stage | `writer_sent` and `stored` do not cover the same set of rows |
| `ch_rows_total{inserted}` | writer buffer accept, all lanes | not commit; not WAL-adopted rows |
| `rt_events_total` | per hop and event type, summed across pods | `ws_received` is multiplied by pods; `produced` for `pulse_trade` has no fill identity |
| `bot_events_publish_total` | per publish decision, includes `skipped_no_subscriber` | one event counted on `per_user` and again on `aggregate` |
| `bot_trade_facts_received_total` | per side-effect writer | ×3 |
| `signals_dispatcher_dropped_total` | single series, no reason | by-design and lag drops merge |

### 5.5 The five wave-1 disagreements, resolved or explained

| # | Disagreement (doc 05 §5) | Resolution | Label |
|---|---|---|---|
| 1 | `writer_sent` 51.49 M vs `stored` 61.42 M (−16%) | **Resolved.** Side-pool rows return before the `WriterSent` count (`st-indexerd.rs:463` vs `:582`; ≈ 6.03 M) and the pool-poll lane writes directly (`:33909`; ≈ 3.91 M) while `stored` counts Live and PoolPoll lanes (`clickhouse.rs:22572`; the comment there that PoolPoll "passed `send_trade_and_stamp`" is wrong). Reproduced by venue to 0.02%. | Verified |
| 2 | `holder_state` app 79.16 M vs `part_log` 86.22 M (+8.9%) | **Not resolved.** Shown not to be a second writer (one user, flush counts equal), not a unit mismatch, and not a `insert_rows_sum` artefact (78.65 M agrees with `inserted`). Time profile in L9: gaps on 10-27 00:00–12:00Z, 10-28 and 10-29 only. | Unknown |
| 3 | `query_log.written_rows` for `pulse.trades` 1.572 B vs 61.5 M (25.6×) | **Resolved as unit.** `written_rows` is per query and includes materialized-view target rows (16 MVs, ≈ 4.8 MV rows per trade row, doc 04 §3.3), and `arrayJoin(tables)` assigns the whole query to every table it touched. 1.572 B / 61.5 M = 25.6 is therefore a write-amplification figure, not a loss signal. Per-table row counts must come from `part_log`. | Verified |
| 4 | `bot_events_publish_total` 510.6 M vs `botd_events_published_total` 253.1 M (2.02×) | **Resolved.** Series sum: botd `per_user` ok 253,051,995 + botd `aggregate` `skipped_no_subscriber` 253,051,742 (the same events, counted a second time on a channel nobody reads) + botd `critical` 2,139,275 + st-api 3 × 787,107 (`aggregate`, `critical`, `per_user`) = 510.6 M. Use `botd_events_published_total` or `rt_events_total{job=st-botd}`. | Verified |
| 5 | `st_stream_a_venue_bytes_total` 1.217 TB / `venue_tx_total` 145.1 M vs frames 113.4 M (1.28×) | **Explained, by design.** The venue counters add the tx once per venue it touches (`metrics.rs:8105`); 31.7 M extra venue-touches. Multi-mint txs are 21.4 M of routed txs (18.9%), so the order of magnitude is right; the exact multiplicity was not traced. There is no non-overlapping per-frame byte counter. | Inferred |
| 6 | Bot facts `received` 601,644 vs `published` 200,580 (33.3%) | **Resolved.** Received is counted per side-effect writer (3); ÷ 3 = 200,548 (−0.02%). | Verified |
| 7 | ws `ws_received` 1.90× published | **Resolved.** m = 2.194 average ws pods up; ratios 2.20 to 2.27 per type. | Verified |
| 8 | `unsequenced` 35% (PA-05-13) | **Resolved as a missing tracker**: ≈ `room_bar` frames. | Inferred |

## 6. Stable ids, sequence numbers, gap and duplicate detection

### 6.1 Which ids exist, where they are lost

| Id | Born | Survives to | Lost at | Gap detection | Duplicate detection |
|---|---|---|---|---|---|
| `slot` | provider | stored row, ledger, `signals` frame (stamps) | Redis `pulse`/`room` frames carry no slot | BlockMeta slot continuity; ledger | – |
| `signature` | provider | row key, `signals` `FrameKey`, bot `tx_attempts` | not in `pulse`/`room` frames except the trade row payload | none by id | writer key set 15 min (`RecentTradeKeys`, 400 k), CH ReplacingMergeTree at merge, not insert |
| `event_index` | parse | row key | pump.fun / PumpSwap banding changes at slots 450,826,000 and 452,000,000; pool-poll offsets +14,000 | – | key |
| `seq` (signals) | indexer | botd | restarts with the indexer; dense per leader | `observe_seq` clears the board; **not counted** | `FrameKey` dedup, 256 entries per bot |
| `seq` (room) | room actor | browser | per room, resets with the room (PA-08-15: tracker ignores `epoch`) | relay `ws_room_seq_gap_total`, FE `RoomSeqTracker` | equal `seq` is `stale` (ignored) |
| `(epoch, bar_seq)` | room actor | browser chart | – | FE chart; **no relay counter** | `bar_seq` equal ignored |
| `(epoch, tick)` | board publisher | browser worker | – | strict chain, `resume` ≤ 1/s | – |
| `useq` | Lua script in Redis | ws, browser | Redis restart resets `rt:useq:{user}` (counter in memory/AOF-off, doc 06) | server ring 256, `user_resync`; client accepts gaps | a backwards number means resync |
| stream entry id | Redis `botcmd` | consumer group | – | `XPENDING` gauge | `HandledManualBuys` RAM 4,096 keys |
| `chain` | – | only CH `slot_expected`, `ingest_breaks` | every Redis key, channel and Prometheus label | – | – |

### 6.2 Per class: can gaps and duplicates be detected?

| Class | Gap | Duplicate | Exact? |
|---|---|---|---|
| E0 frame | no (provider has no sequence); slots only | not at the frame; at the row | no |
| E1/E2a fill → row | yes per slot (dual-entry ledger) | yes at commit (key set, token); not in the registry, which folds duplicates once more | yes at row level for trades only |
| E2d holder, transfers, cohorts, token_card | counts only | merge-time | no |
| E3a live bar | yes in the browser | – | partial |
| E3c board page | yes | – | yes |
| E4a pulse card events | detector exists, not subscribed | – | no |
| E4b room frames | yes for `seq` kinds; none for marks/dev_tokens/callout/terminal_trade/status | `dup` verdict (2,564 in W1) | partial |
| E4c user facts | server yes, client no | – | partial |
| E5a signals | counts holes on the price board only | per-bot 256-entry window | no |
| E5b commands | none produced-side | `HandledManualBuys` (RAM) | no |
| E5c fills | none | unique index `(bot_id, mint, side, slot)` | partial |

### 6.3 Where exact tracking is too expensive, and what to do instead

Exact per-event ledgers for fills are affordable because the slot ledger already does them per slot: 1.2 M ledger rows in 72 h, 4 numbers each. The
expensive ones are per-frame (E4) and per-recipient (E4 × sessions) records.

Modeled cost, to be treated as an estimate: `pulse.trades` is 2.351 B rows at 433.7 GB compressed (doc 05), 184 B/row. A per-fill stage ledger of
`(chain, slot, signature, event_index, stage_bitmap)` is about 40 to 60 B/row compressed, i.e. 25% to 30% of the trade table or about 1 GB/day at 20.5 M rows/day
[modeled, not measured]; rejected at hot-path cost: one CH insert per stage per row. Use the aggregate instead.

Proposed hierarchy, cheapest first:

1. **Per-slot dual-entry ledger for every stream-fed plane** (extend `slot_expected` to `slot_stage{chain, slot, stage, n_in, n_out, n_rejected}`). Cost: one row per slot per
   stage, ≈ 1.2 M rows × stages in 72 h, a few tens of MB/day. Gives gap detection per slot for tx, fills, rows, signals, room frames, which is exactly what
   `PA-13-15` shows works.
2. **Aggregate reconciliation job** (hourly, read-only): for a random sample of 1 in 1,000 slots, fetch the block via RPC (`getBlock`, venue programs only), count txs
   that touch the subscribed account set, compare with ledger `expected_txs`. This is the only way to see provider omission. Cost: sampling 1 in 20,000 slots is 60 `getBlock` calls per hour. The credit price per call is not in this audit [Unknown]; at an assumed 100 credits per call that is about 6 k credits/h, 0.14 M/day, +1.6% on the 8.8 M credits/day used today [modeled]. Sampling 1 in 1,000 would be 20x that and is not proposed.
3. **Periodic consistency checks** (daily, ClickHouse only, free): `pulse.trades` per slot vs ledger `committed_rows`; duplicate key probe on yesterday's partition
   (`count() − uniqExact(slot, signature, event_index)`, proven cheap on a one-hour sample at 1.1 s); `part_log` rows vs `inserted` vs `committed_rows` per table per day.
4. **Sampled tracing**: a deterministic sample `hash(chain, signature) % 10,000 == 0` (≈ 11 k frames per 72 h, 0.01%) records one structured line per stage with the same
   trace id derived from the hash (so every service independently selects the same events without coordination). Where it goes: **Tempo is not an option today** (OOM
   crash loop, doc 01). Spans that exist in Tempo today: [Unknown], not queried because Tempo is down; client telemetry has no trace id. Target Loki lines
   `ev_trace{chain,stage}` or a ClickHouse `ops.ev_trace` table (11 k events × ≈ 8 stages × ≈ 150 B ≈ 13 MB/72 h) and a daily job that lists traces missing a stage.
   This replaces the per-event ledger for E4 (frames) and E5.
5. **End-to-end canary** for the delivery planes: the existing `st-rt-canary` (10 tokens, REST diff) extended to the unsequenced classes and to a second ws pod, plus a real
   browser probe (headless) over Cloudflare with deflate. Only this closes the browser blind spot.

## 7. Minimum viable observability contract

Adoptable verbatim by doc 17. Terms: a **stage** is a process step that takes events in and sends events out. A **plane** is a stream of events sharing an identity
(trade, transfer, create, holder, signal, delivery frame, command). A **chain adapter** is the code that turns provider frames into plane events for one chain.

### 7.1 Naming and labels (all counters are `u64`, monotonic, exported with a `0` at boot for every label set)

Labels (closed sets, validated at registration; no free text; no mint, user, wallet, signature):

| Label | Values | Cardinality bound |
|---|---|---|
| `chain` | `solana`, `robinhood_evm`, … | ≤ 8 |
| `adapter` | `laserstream_a`, `laserstream_b`, `rpc_poll`, `rpc_heal`, `ws_logs`, … | ≤ 16 |
| `plane` | `tx`, `fill`, `create`, `migrate`, `transfer`, `holder`, `candle`, `card`, `board`, `signal`, `frame_pulse`, `frame_room`, `frame_user`, `command`, `bot_fill`, `fact` | ≤ 20 |
| `stage` | `receive`, `route`, `parse`, `registry`, `write`, `commit`, `publish`, `consume`, `deliver`, `apply`, `ack` | ≤ 12 |
| `reason` | closed set per stage (Part 7.3) | ≤ 24 per stage |
| `lane` | `live`, `heal`, `backfill`, `replay`, `poll`, `shadow` | ≤ 8 |

### 7.2 Counters every stage must expose

| Name | Meaning | Unit |
|---|---|---|
| `ev_in_total{chain,adapter,plane,stage,lane}` | events (of `plane` identity) entering the stage | events |
| `ev_out_total{chain,adapter,plane,stage,lane}` | events handed to the next stage (counted at hand-off, after `try_send` success) | events |
| `ev_rejected_total{chain,adapter,plane,stage,lane,reason}` | events intentionally not forwarded | events |
| `ev_dup_total{chain,adapter,plane,stage,lane,where}` | duplicates recognised and suppressed; `where ∈ {batch, window, store}` | events |
| `ev_lost_total{chain,adapter,plane,stage,lane,reason}` | events the stage *knows* it lost (queue full, send failed, lag, persist failed) | events |
| `ev_inflight{chain,plane,stage}` | gauge: events accepted but not yet out (queue depth, batch rows, WAL records) | events |
| `ev_unit_ratio_info` (docs only) | the declared conversion `1 in → k out` for the stage, a static gauge for dashboards | – |

**Invariant, checked by a recording rule per (chain, plane, stage):**
`increase(ev_in) = increase(ev_out) + increase(ev_rejected) + increase(ev_dup) + increase(ev_lost) + Δ(ev_inflight)` within a stated tolerance. A stage that cannot satisfy it
is, by definition, not accounted for. Unit changes (frame → fill) happen **only** at declared conversion stages (`parse`, `publish` fan-out) whose `ev_out` is counted in the new
unit with `plane` set to the new plane; the ratio is reported but never subtracted.

Rules that fix today's defects:

1. `ev_out` increments at the *same code point* for every lane. No early return may skip it (PA-13-02). A code-level test asserts one increment per `try_send` success.
2. `commit` is counted when the store acknowledges, from the store's own reply (CH `written_rows` per INSERT response, Postgres `rows_affected`), not at buffer accept (PA-13-04).
3. Every `reason` is a closed enum registered at boot; an unlabelled `continue` between two stages is forbidden by review. Dust, side-pool, foreign quote, unknown pool, parked,
   pending-expired, trade-leg-refused, quality-floor, not-viewed, conflated, stale, fenced are reasons.
4. Counting at fan-out uses the recipient count: `ev_out_total{stage=publish}` counts messages; `ev_fanout_recipients_total{plane}` counts the sum of PUBLISH replies (subscribers
   reached), recorded from the Redis reply, so `ws_sent` can be compared with *intended* recipients.
5. Counters are registered in the registry (not hand-written text) and pre-initialised at 0 for every label set at boot.

### 7.3 Reason sets (starting point)

- `parse`: `not_target_program`, `failed_tx`, `undecodable_instruction`, `malformed_log`, `dust`.
- `registry`: `unknown_pool`, `foreign_quote`, `side_pool`, `not_carded`, `parked`, `parked_expired`, `birth_refused`, `native_adoption_refused`, `leg_bound_refused`.
- `write`: `quarantined_unpriced`, `retention_floor`, `shed_historical`, `dedup_boot_band`, `dedup_committed`, `dedup_in_batch`.
- `publish`: `quality_floor`, `not_viewed`, `fenced`, `lock_vacant`, `conflated`, `transform`.
- `deliver`: `no_interest`, `capability_gated`, `conflated`, `backlog_evict`, `slow_kick`.
- `apply`: `stale_seq`, `gap_resync`, `schema_reject`.

### 7.4 Histograms

| Name | Buckets | Purpose |
|---|---|---|
| `ev_stage_latency_seconds{chain,plane,stage}` | 1 ms … 60 s | time in stage (queue wait + service); already present for lanes (`ingest_queue_wait_ms`), writer (`ch_ingest_freshness_seconds`) and ws (`rt_ws_queue_wait_seconds`) |
| `ev_e2e_latency_seconds{chain,plane,from,to}` | 10 ms … 120 s | chain/block time → stage; `from ∈ {block, ingest, commit, publish}` |
| `ev_batch_events{chain,plane,stage}` | 1 … 100,000 | batch size per commit, to detect flush-shape changes |

### 7.5 Ids and envelopes

1. Every event class carries `(chain, block_ref, tx_id, event_index)`. `block_ref` is slot (Solana) or block number plus hash (EVM). `event_index` is defined per chain adapter in
   one registry with a version, so cutovers like slots 450,826,000 / 452,000,000 are data, not folklore.
2. Every delivered frame (pulse, room, board, user, signals) carries the envelope `(chain, stream, epoch, seq)` with `seq` dense per `(stream, epoch)`. `stream` names the unit
   (`room:{mint}`, `board`, `bar:{mint,res}`, `user:{id}`, `signals`). `epoch` changes on every process start or room recreate (fixes PA-08-15). The classes lacking a counter today
   (`marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, `status`/`refresh`, `bar`) join the same scheme.
3. Every consumer counts holes it can see (`ev_lost_total{reason=seq_gap}`) and the relay counts them *per stream class*, including `bar`.
4. Per-slot (or per-block) dual-entry ledger for every plane with a stream feed: `ledger_block{chain, plane, block_ref, n_in, n_out, n_rejected, n_lost}` written at seal time.
5. Producer-side command counter and consumer-side apply counter with the same `action` label; commands carry `(issuer, command_id)`.

### 7.6 Requirements on a chain adapter

Each adapter must, on top of 7.1 to 7.5:

- Expose `adapter_connected{chain,adapter}`, `adapter_last_block{chain,adapter}`, `adapter_reconnects_total`, `adapter_replay_requests_total{kind}`.
- Expose `adapter_expected_blocks_total` and `adapter_received_blocks_total` so a gap rate is `1 − received/expected` per chain (Solana: BlockMeta; EVM: block headers).
- Publish the *provider's own claim* of what it should have sent when the provider has one (sequence, cursor, block range, filter-match counts) and the adapter's receipt of it.
- Declare its own **unit conversion** (frames per tx, events per tx) and **identity** (what makes two events equal) in code and expose them as info gauges.
- Provide an `rpc_sample_reconcile` job (Part 6.3, item 2) that proves completeness against an independent source at 1 in N blocks.
- Tag every row it writes with `chain` and `adapter` and `lane`, and fail closed on an unknown chain (today no Redis key, channel or metric label carries a chain; doc 06 PA-06-09).

### 7.7 Alerts the contract enables (not currently possible)

| Alert | Expression sketch | Replaces |
|---|---|---|
| Stage conservation | `abs(Δin − Δout − Δrejected − Δdup − Δlost − Δinflight) / Δin > 0.1%` for 30 min | nothing today |
| Unlabelled loss | stage `ev_rejected{reason="other"} / ev_in > 0.5%` | |
| Seq holes by class | `ev_lost_total{reason="seq_gap"}` per class | `RealtimeRoomFramesUnsequenced` (a symptom) |
| Delivery coverage | `ev_out{stage=deliver} / ev_fanout_recipients{stage=publish}` per plane | none |
| Command conservation | issued vs applied per action | none |
| Ledger offset | `|committed − expected| / expected` per lane | the current +6.8% offset hides drift |

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-13-01 | P1 | Open | No event identity crosses the Redis boundary (no slot, signature or `chain` in `pulse`/`room` frames or in any Prometheus label); accounting beyond ClickHouse is by aggregate counters only | Part 1.1, 5.1, 6.1; `count({chain=~".+"})` = 0 |
| PA-13-02 | P1 | Open | 15.3% of `pulse.trades` (9.42 M of 61.5 M rows in W1) bypasses `writer_sent`: side-pool early return (6.03 M) and the RPC pool-poll lane (3.91 M, `event_index ≥ 14000`); the funnel's −16% is this | `st-indexerd.rs:463` vs `:582`, `:33909`; `clickhouse.rs:22572`; CH split; per-venue funnel |
| PA-13-03 | P2 | Open | The parse-to-persist leg cannot be closed: ≈ 18.7 M PumpSwap fills (45% of PumpSwap parses) and ≈ 6.6 M other fills have no recorded reason; no unified `rejected{venue,reason}` | `funnel-by-venue.tsv` |
| PA-13-04 | P2 | Open | `ch_rows_total{inserted}` counts at Inserter buffer accept, not commit; `holder_state` has +7.5 M (+8.9%) more rows in CH than the app counted, from 10-27 00:00Z, cause open | `clickhouse.rs:25897`, `:588-640`; L9; `part_log` |
| PA-13-05 | P2 | Open | `rt_events_total{pulse_trade,produced}` = 1.48× live registry fills and 1.75× `writer_sent`; its identity is undefined, so the pulse plane cannot be a ledger leg; 6.09 M (6.8%) of pulse_trade and 0.73 M (9.9%) of pulse_migrated unaccounted | L7 |
| PA-13-06 | P2 | Open | Broadcast `Lagged` drops are booked under `event_type=other` at the published hop (1.81 M) and under `room_stats` at the produced hop (1.88 M) without reducing `produced`; lag cannot be attributed to a type and each one forces a global client resync | `rt_events_dropped_total`; `redis_bridge.rs:652-672`; doc 04 §5.2 |
| PA-13-07 | P2 | Open | The relay tracker reads only the room `seq`; `room_bar` frames (`bar_seq`) are the 35% "unsequenced"; `ws_room_seq_gap_total` = 0 is silent on bars and on five other classes | L8; `redis_bridge.rs:1592-1668`; doc 08 §1.4 |
| PA-13-08 | P1 | Open | No per-channel publish counter and no subscriber count from PUBLISH replies; Pub/Sub has no replay; loss before the ws pod and before botd is measurable only as a 3% / 0.35% residual | doc 06; Part 2.4 |
| PA-13-09 | P3 | Open | Metric definitions that mislead: `bot_events_publish_total` counts the same event on two channels (2.02×), `bot_trade_facts_received_total` is per writer (×3), `signals_dispatcher_dropped_total` has no reason, `ingest_handler_updates_total` mixes kinds | Part 5.4, 5.5 |
| PA-13-10 | P1 | Open | No producer-side counter for `botcmd` commands; issued vs applied (6,205 applied in W1) cannot be computed; ACK follows apply Ok or Err | doc 09 §3; `botd_control_applied_total` |
| PA-13-11 | P2 | Open | 45% of `signals:trades` frames (23.2 M in W1) cross Redis and are dropped at botd by design (`engine_cannot_execute`); no reason label | L10 |
| PA-13-12 | P2 | Open | The browser leg is unmeasured: 4.8% sampled `client_applied`, no exact applied counter; the canary covers 10 tokens, REST diff only | L11; doc 08 PA-08-13/14 |
| PA-13-13 | P2 | Open | The realtime ledger has four hops and no `persisted` or `acked`; live frames are published before the CH commit, and nothing links a frame to its row | `metrics_realtime.rs:135`; doc 08 §3.1 hop 3 |
| PA-13-14 | P3 | Open | Counter resets and 30 s scrapes bound but do not remove error: ≤ 0.19% lost tails over 16 restarts; rare-event counters undercount by ≈ one event per new pod; `stream_tx_frames_total` is hand-exposed | Part 5.3 |
| PA-13-15 | P2 | Open | The slot ledger is the only id-level loss accounting, covers trades only, and has a structural +6.8% (3.91 M) committed-over-expected offset that masks true shortfall; 974 rows known lost (1.6e-5); breaks never close | L6; `pulse.slot_expected`, `ingest_breaks`; PA-03-18 |
| PA-13-16 | P3 | Open | Gauges miss sub-scrape saturation (counter +58,853 vs gauge max 4,096 equals the cap); peak rates are 5-minute rates | Part 5.2 |
| PA-13-17 | P3 | Open | No provider-omission measurement exists; nothing compares provider truth with arrival; ledger starts from what arrived | L0→L1 |
| PA-13-18 | P3 | Open | Cardinality is safe (59,077 series, no mint/user/wallet labels) but pod churn multiplies series; moving per-entity questions to ledger/traces, not labels | Part 5.1 |
| PA-13-19 | P1 | Proposed | Adopt the contract in Part 7 (5 counters per stage, closed reasons, `chain`/`adapter`/`lane` labels, `(chain, stream, epoch, seq)` envelope, per-block ledger, RPC sample reconcile, hash-sampled traces) as the baseline for every stage in doc 17 | Part 7 |

## Measurements not available (and the safe way to collect each)

| Missing | Why | Safe collection |
|---|---|---|
| Provider omissions | no truth source in the system | read-only RPC `getBlock` on a 1-in-20,000 slot sample, compare with `slot_expected.expected_txs`; needs RPC budget approval |
| Why PumpSwap loses 18.7 M fills | no reason labels | read-only: sample 1 in 10,000 parses with a debug log in a **future** build; today: `chain_catchup`/RPC replay of 50 known slots and diff against the table |
| `holder_state` +7.5 M | no committed counter by lane | `ch_query`: `part_log` rows for `holder_state` per hour joined with `st_indexer_ch_insert_rows_sum`; check hours around leader changes against `ch_wal` adoption logs (`logs_query`) |
| Pulse-frame identity | `produced` has no fill identity | read `fanout/redis_bridge.rs` produce sites (`rt_events_total::inc` callers) for `pulse_trade`; count callers per fill |
| Per-channel publish rate/bytes | no counter; `SUBSCRIBE` not allowed in this program | `CLIENT LIST` `tot-net-out` per subscriber sampled 3× at 60 s (doc 05 table) |
| Browser applied count | sampled | PostHog read-only query if `pulse_frame`-type events exist (not queried by this stream) |
| Tempo spans in use | Tempo OOM loop (doc 01) | none; assume none in use |
| Per-second burst profile | 30 s scrapes | one-off: `ingest_queue_wait_ms` and `slow_handler_total` histograms; or a 1-s `/metrics` poll against the pod for 10 min (read-only `kubectl exec curl`) |
| `blockmeta_frames_total` 4.67/s vs 2.5 slots/s | per-lane or two streams | read `laser.rs` increment sites; doc 02 already lists it as Unknown |
| Transfer event identity (E2c) | not stated in docs 02–04 | read `transfers_live.rs` key construction |

## Unresolved questions

1. What are the 18.7 M PumpSwap parsed fills that are neither stored nor dust (PA-13-03)? Is that an intended filter?
2. Why does `holder_state` in ClickHouse hold 7.5 M more rows than the writer counted, and why from 10-27 00:00Z (PA-13-04)?
3. What is a `pulse_trade` `produced` event, if not one fill (PA-13-05)?
4. How much of 3.9 M "committed over expected" is the pool-poll lane and how much is something else? (L6)
5. How many events does the provider omit? There is no instrument today.
6. Does anything consume `signals:frames` for completeness checks, or is `labd` the only reader (doc 09 §2.1)?
7. What is the relay's behaviour for `bar` frames when `bar_seq` skips (the FE chart detects it; the relay does not count it)?
8. Which counters are exposed by `st-api` and `st-ws-server` at what interval (ServiceMonitor intervals were not re-read)?

## Reproducible commands/queries (read-only, with window and expected shape of output)

All via the `trenchers-ops` MCP; full list with values in `evidence/13-accounting/queries.md`.

```
# Commit-end agreement (expect five numbers within 0.3% of 61.4 M)
prom_query: sum(increase(st_indexer_ch_rows_total{namespace="trenchers",table="trades",outcome="inserted"}[72h] @ 1793295000))
ch_query:   SELECT sum(rows) FROM system.part_log WHERE event_type='NewPart' AND database='pulse' AND table='trades'
            AND event_time >= '2026-10-26 17:30:00' AND event_time < '2026-10-29 17:30:00'
ch_query:   SELECT sum(expected_txs), sum(expected_rows), sum(committed_rows), count() FROM pulse.slot_expected WHERE flushed_at in W1

# The funnel bypass (expect side-pool ~6.07 M and event_index>=14000 ~9.42 M)
ch_query:   SELECT ohlc_side_pool, count() FROM pulse.trades WHERE block_time in W1 GROUP BY 1
ch_query:   SELECT event_index >= 14000, count() FROM pulse.trades WHERE block_time in W1 GROUP BY 1
prom_query: sum by (venue,stage) (increase(st_indexer_decode_funnel_total{stage=~"parsed|registry|writer_sent|stored"}[72h] @ 1793295000))

# ws multiplicity (expect about 2.19)
prom_query: sum(sum_over_time(up{namespace="trenchers",job="st-ws-server-metrics"}[72h] @ 1793295000)) * 30 / 259200

# Bot-event double counting (expect botd per_user and botd aggregate/skipped_no_subscriber both ~253 M)
prom_query: sum by (service,channel,outcome) (increase(bot_events_publish_total{namespace="trenchers"}[72h] @ 1793295000))

# Known loss (expect expected_lost open with expected>0 and landed=0)
ch_query:   per-break latest state from pulse.ingest_breaks grouped by kind,status (evidence/13-accounting/queries.md)

# Label audit (expect only rt_canary_token_info for mint; nothing for chain)
prom_query: count by (__name__) ({namespace="trenchers",mint=~".+"})
prom_query: count by (__name__) ({namespace="trenchers",chain=~".+"})
```
