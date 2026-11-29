# 02 — Provider ingestion (Helius LaserStream) — Phase 1A
Status: DRAFT · 2026-10-29 · stream 02 · Sources: backend `d0dc05d9a` (`/home/anand/TrenchersAI/st-wt-audit-main`), prod image `5a5c9f8a6` (indexerd), Prometheus baseline `increase(x[6d] offset 1d)` ≈ 2026-10-22 18:00Z..10-28 18:00Z (before the 17:40Z 10-29 incident), scrape interval 30 s. Raw data: `evidence/02-ingestion/`.

## Summary
- [Verified] One process (st-indexerd, 1 replica, leader-gated) owns every provider connection. Stream A (live firehose) is a single Yellowstone/LaserStream gRPC subscription at **processed** commitment, one `account_include` transactions filter (venue programs + tracked wallets + bot wallets + quote mints + CPMM pools), `vote=false, failed=false`, plus `blocks_meta`, a slots filter, and four small account filters (`laser.rs:1950-2075 @ d0dc05d9a`).
- [Verified] There is no acknowledgement or sequence protocol with the provider. Position is "last slot seen"; recovery on reconnect is either a `from_slot` replay (conditional, see PA-02-01) or a live-edge rejoin plus out-of-band healers (`gap_heal`, `chain_catchup`, `gap_queue`, `restart_gap`) that read RPC. Those healers are the real durability mechanism, and they spend RPC credits and write ClickHouse only.
- [Verified] Backpressure is lossless inside the process: a bounded per-lane queue (default 4096) awaits when full, which stalls the gRPC read loop (`laser.rs:2177-2193`, `~3405`). Saturation was 0 until 10-26 and then 5k-33k per 6 h on 10-27/28, and 73k in the 6 h to 18:01Z 10-29 (incident).
- [Verified] The fork/phantom finding F-001 (~370 phantom trades/day) is **fixed by a downstream gate, not by commitment**: stream A is still processed, the ClickHouse writer holds rows until a slots-only feed says the slot is confirmed (`confirmed_gate.rs`, `slot_status.rs`, `ST_SLOT_STATUS=1`). Live registry state, WS fan-out and bot signals are **not** behind the gate (PA-02-03).
- [Verified] Failover to a second Helius region (ams) exists, same key, stream A only. It has never fired in the window (`stream_provider_failovers_total` has no series; `provider_active=0`). Streams B, T, slot-status, gap_heal and the wallet tracker have no fallback (manifest comment `st-indexerd.yaml:283-297`).
- [Verified] Vendor guarantee text is self-contradictory on replay window (24 h vs 48 h) and on delivery semantics (exactly-once vs at-least-once). The code sizes its guard at 24 h (200,000 slots) (PA-02-06).
- [Verified] RPC credits dominate spend: 108.3 M of 130.0 M cycle credits (83%) are RPC; LaserStream gRPC is 19.4 M (15%) at 6.58 TB transferred (helius_usage, 18:01Z). The ingestion plane itself (gap_heal 0.02 M, chain_catchup 0.31 M per 6 d) is a rounding error. The burn is background jobs and st-api (PA-02-05).
- [Verified] Provider-lag vs parse-lag vs downstream-lag are distinguishable by metric (§9). Baseline p99: wire lag 66 ms, queue wait 87 ms, ingest lag 2.45 s.
- [Unknown] Whether the 4.7/s `blockmeta_frames_total` rate is per-lane double counting (expected ≈2.5/s).

## Scope and method
Read code at the pinned SHA, applied manifest + live Deployment env (read-only `kubectl get`), Prometheus/ClickHouse/Helius usage via MCP, vendor docs via WebFetch. Prior work reused, not redone: `architect/redesign/FINDINGS.md` Phase 1 (F-001..F-008 and later prod re-checks), `architect/laserstream-region-failover.md`, `solana-terminal docs/architecture/st-indexerd.md`. What changed since FINDINGS Phase 1 (2026-09-24): gate shipped (TRE-6086, st#3547), provider rotation + silence watchdog (2026-09-24), `from_slot` frontier resume, `gap_queue`, fork_watch slots filter. I did not re-trace the parser/registry (stream 03) or writer (stream 04). Window limitation: `prom_query_range` only supports "last N minutes ending now", so any range series includes the incident tail after 17:40Z; baselines use `offset 1d`.

## 1. Connections inventory
| Stream | Code | Purpose | Fallback |
|---|---|---|---|
| A | `laser.rs::supervise_laserstream` | live txs for all venues, blocks_meta, slot filter, Pyth/Clock/DBC/program-data accounts, tracked-wallet lane | yes: `helius-ams` (`LASERSTREAM_FALLBACK_*`) |
| B | `holder_stream.rs` | holder-book account/tx feed | none |
| T | `transfers_live.rs` | SPL transfers | none |
| slot-status | `slot_status.rs::start_slot_status_feed` | slots-only feed, own subscription, replay OFF | none |
| gap_heal replay | `gap_heal.rs` | one-shot secondary subscription with `from_slot` | none (falls back to RPC block walk) |
| tee | `tee.rs` | serve A to staging; non-blocking droppable tap | n/a |
| wallet tracker | `crates/st-wallet-tracker/src/service/source/laserstream.rs` | separate service; indexer stream A already carries tracked wallets (`WALLET_SOURCE=laserstream`) | not traced |
| labd feed | `crates/st-labd/src/feed/reader.rs` | reads tee/feed | not traced |
[Verified] for code existence; per-stream filters of B/T not traced (Unknown, §Unresolved).

## 2. Stream A subscription (what is asked for)
- [Verified] `build_stream_a_request` (`laser.rs:1950-2075`): `transactions["pump_fun_txns"] = {vote:false, failed:false, account_include: venue_account_include() + CPMM pools + tracked wallets + bot wallets + quote mints}`; ONE transactions filter by design ("a second transactions filter FiltersOverflow-kills the whole stream", `:1980-1990`). `commitment = Processed` default (`laser.rs:1079`; env `ST_PUMP_COMMITMENT` not set in manifest; boot log 2026-10-23 confirms Processed per FINDINGS F-001 prod check).
- [Verified] Not minimal: adds `blocks_meta`, optional `slots` (fork_watch, `filter_by_commitment=false, interslot_updates=true`), accounts: DBC pool (datasize filter), Pyth SOL/USD, program-data accounts, Clock sysvar (`laser.rs:2005-2075`).
- [Verified] Venues (`STREAM_A_VENUES`, `laser.rs:1102-1120`): pump_fun, pumpswap, raydium_launchpad, meteora_dbc, boop, sugar, send_launchpad, send_dex, trench, moonit, heaven, meteora_damm_v2, damm_v1, whirlpool, dlmm, raydium_clmm; `raydium_v4` default-off (est. +1.12 M credits/day).
- [Verified] The filter set is dynamic: full-replacement `SubscribeRequest` is written on the live connection (`FilterUpdate`, `run_stream_once` filter lane). A failed write is only counted (`st_indexer_stream_a_filter_write_failures_total`); the subscription then serves stale filters until the next change (code comment `laser.rs:4600-4620`). [Verified]
- [Verified] Because `account_include` matches any tx *touching* the account, naming tracked wallets and quote mints widens the stream to every tx they touch on any venue.
- Cost: 6.58 TB cycle-to-date transfer across all LaserStream; stream A was 471,116 MB/day on 2026-09-22 (code comment `laser.rs:~1160`). Not re-measured today. [Inferred] same order.

## 3. Receive, buffer, decode, acknowledge
```
socket -> SDK (decompress+protobuf decode) -> wire_lag.observe -> Arc -> tee tap -> RouterSink.route
   -> per-lane mpsc(cap 4096, ST_INGEST_QUEUE_CAP clamp 64..65536), 4 lanes (ST_INGEST_WORKER_LANES default 4, max 8)
   -> lane worker (sync handler: decode, parse, registry apply, writer try_send ...)
```
- [Verified] **No acknowledgement.** Server-streaming gRPC; the client never acks. "Received" = read from the SDK stream. `resume::note_seen_slot` records last-seen slot before the queue (`resume.rs:~294-327`), so a queue discarded at shutdown is still inside the resume band.
- [Verified] Routing: BlockMeta broadcast to all lanes; account updates pubkey-sticky; single-mint txs `hash(mint)`; multi-mint/no-mint txs pinned to lane 0 (`laser.rs:2431-2540`, `ingest_worker_lanes` doc `:2336-2344`). Ordering is therefore per-lane; there is no global order after the router. [Verified]
- [Verified] Backpressure: `try_send`, on Full increment `INGEST_QUEUE_SATURATED` then `await send` (blocks the socket loop), blocked time subtracted from recv-busy (`laser.rs:3399-3420`). Design comment: "NEVER drop ... Money-path updates are not shed here" (`:2170-2173`). Consequence: when a lane is slow the gRPC read stalls; the provider's per-connection buffer then governs loss. The failure documented in-code: 2026-08-27 "client could not keep up" (`laser.rs:~4710`). [Verified for the comment; provider-side buffer limit Unknown.]
- [Verified] Shutdown: bounded drain (`ST_SHUTDOWN_DRAIN_MS` default 3000, clamp 15000); a lost leader lease gets no drain (`laser.rs:2194-2330`).
- [Verified] Malformed/unparseable input: the SDK decodes protobuf; an `Err(e)` from the stream ends the run (`run_stream_once` `Some(Err(e)) => return Err(e)`). A tx that parses at gRPC level but is undecodable by our parsers is counted not dropped silently: unrecognised programs -> `pulse.programs_undecoded` (`undecoded.rs`), unparsed instruction on a known program -> `pulse.txs_undecodable` (`coverage.rs`), dust -> `ingest_dust_dropped_total` (8.09 M per 6 d), non-priceable -> `pulse.trades_unpriced` quarantine. Parser-level detail belongs to stream 03.

## 4. Reconnect, backoff, heartbeat, failover
- [Verified] SDK reconnect bounded to 6 attempts at 5 s (`ST_LASERSTREAM_MAX_RECONNECT_ATTEMPTS` default 6; SDK hard cap 240) so a dead provider ends a run the supervisor can count (`laser.rs:~640-660, 778-790`).
- [Verified] Silence watchdog (`ST_STREAM_SILENCE_TIMEOUT_MS` default 15 s, clamp 10 s..10 min; first-update grace 120 s). Armed only when the request carries `blocks_meta` (the heartbeat); in minimal-filter mode it is off (`laser.rs:~700-740`). Prod is not minimal. Counter `st_indexer_stream_silence_stops_total`: 0 in all 28 six-hour buckets of 10-22..10-29. [Verified]
- [Verified] Resubscribe backoff 1 s doubling to 30 s, reset after a run of >=120 s (`laser.rs:4784-4792`). Counter `st_indexer_stream_resubscribes_total`: 3 events in 7 d (10-23 ~00-06Z, 10-23 ~06-12Z, 10-28 ~12-18Z), each preceded by 0 in other buckets; `stream_reconnects_total` 5.0 in baseline 6 d (note: label family also counts B/T/slot-status).
- [Verified] Failover: 3 consecutive "unhealthy" runs (not delivered, <60 s, or ended with >=10 s silence) rotate to the next provider; a fallback run is capped at 15 min then primary is retried (`laser.rs:~440-540`, `run_cap`). Never fired in 7 d. Not exercised in prod therefore **untested in anger** (only unit tests of the pure state machine) [Verified]/[Inferred].
- [Verified] The SDK sends pings but the code does not detect a missing pong; the only liveness signal is data arrival (module doc `stream_supervision.rs:1-15`). BlockMeta every ~400 ms makes 15 s ≈ 37 blocks of silence.
- [Verified] Overlap semantics: primary and fallback are **never connected simultaneously** (idle fallback holds no connection, manifest `st-indexerd.yaml:283-285`), so "overlap/diverge" cannot occur at the same time; the switch is a resubscribe at either `from_slot` (if resume enabled) or live edge. Same key, same vendor, different region: a vendor-wide outage is not covered (comment `st-indexerd.yaml:289-291`). [Verified]

## 5. Replay and resume (the durability question)
- [Verified] Provider interface offers `from_slot`. Our usage: (a) boot/handover/frontier anchor, (b) mid-life resubscribe via `resume::plan_next` -> `plan_resume` (`resume.rs:260-285, 386-401`).
- [Verified] **Prod pins `ST_RESUME_FROM_SLOT=0`** (since 2026-09-09 after a 36-min zero-ingest wedge) and sets `ST_RESUME_FROM_FRONTIER=1` (live Deployment env, 18:00Z). Per `st-indexerd.rs:29810-29845`, `resume_cfg.enabled=true` only on boots with a fresh handover anchor or a valid frontier anchor. A boot with neither keeps `enabled=false`, and every mid-life resubscribe in that process then returns `LiveEdge(Disabled)` and skips the whole disconnected band (`resume.rs:261-263`). Observed: `resume_subscribes{from_slot}` 3.0 and `{disabled}` 0 in baseline; `frontier_resume{resumed_from_frontier}` 10.1, `frontier_stale` 1.0 in 7 d. [Verified] So replay on mid-life reconnect works in prod **only if** the boot was anchored — a conditional the manifest comment does not state (PA-02-01).
- [Verified] A refused anchor falls back to live edge after 2 consecutive abandons (`resume.rs:~470-520`); a live-edge rejoin calls `note_stream_loss()`, `stream_coverage::note_rejoin` (holder coverage hole) and relies on `restart_gap`/`gap_heal`.
- [Verified] Replay is not free of duplicates in our store: a replayed band overlaps rows already in ClickHouse, so a per-batch pre-existence probe ("boot band", R12) runs; without it additive MVs inflate permanently (`resume.rs:1-60`). Replayed frames re-deliver Pyth, CPMM pool and tracked-wallet frames; guards exist for each.
- Provider limit: see §10. Code guard `ST_RESUME_WINDOW_GUARD_SLOTS=200000` (~22 h).
- Vendor behaviour: replays older than ~20 min return finalized-only data (docs below). [Verified, vendor] Our gap_heal doc comment says provider retention is "minutes" and small-gap cap 1500 slots (`gap_heal.rs:1-20`), while `laser.rs:2113-2118` says ~24 h: internal docs disagree. [Verified]

## 6. Gap detection, gap_heal, chain_catchup (what they can and cannot recover)
- [Verified] **Detection signals** (no provider sequence numbers exist): (1) BlockMeta slot continuity on the socket (`blockmeta_slot_gaps_total` 7,003 per 6 d; chain skips ≈0.06-0.36% of slots so most are legitimate skips, ~1.3 M slots/6 d -> 0.5%: consistent), (2) durable watermark `pulse.watermark` id=1 and live frontier id=2 (`watermark_slots_behind` 205 now), (3) dual-entry slot ledger `pulse.slot_expected` vs committed vs landed (J1 audit -> `pulse.ingest_breaks`), (4) `restart_gap` recorder (first/last seen), (5) `gap_queue` for holes >= 20 empty slots (`gap_queue.rs`, backfill flag on).
- [Verified] **gap_heal.rs** (16.5 k lines): small gap <= 1500 slots (~10 min) via second Yellowstone `from_slot` at processed; larger gaps via paced `getBlocks/getBlock` walk over venue programs; cursor persisted in the watermark row, so resumable across restarts. Output is **ClickHouse-only** (`WriterEvent::Trade`), never the registry. So after a gap the live cards/candles in RAM stay behind until counter rebuild (raise-only, <= `REBUILD_BUDGET_PER_SWEEP`) or `chain_catchup`. [Verified]
- [Verified] **chain_catchup.rs**: per-mint `getSignaturesForAddress(until=last_signature)` walks; replays into the registry via `handle_trade` and into ClickHouse; stops at first signature it cannot fully apply (contiguity); no dedup beyond the anchor, so concurrent/overlapping use with replay is guarded only by the anchor discipline. Scope = visible set + bounded floor-free extras. Cannot see off-registry mints. [Verified]
- Cannot recover: (a) rows whose slot is skipped/forked (by design), (b) tx lists beyond RPC retention for the walk, (c) token births missed entirely for tokens never registered (counters rebuild only touched registry-known mints; "unknown mints are left to trade_backfill's own coverage probes") [Verified comment], (d) events only the stream carries (account-state updates such as Pyth, pool accounts at a past instant) [Inferred].
- Bounds/cost, measured baseline: `gap_heal` lane 20,142 credits/6 d; `chain_catchup` 314,872 credits/6 d; `damm_pool_origin` 17,138; `confirmed_gate_backup` 282; gap_queue enqueued 2,819 ranges/6 d; `ingest_breaks` 7 d: gap_queue 786 resolved (20,696 slots), restart_gap 36 resolved (5,814 slots), 3 `expected_lost` open (24 slots), 8 `slot_missing_rows` open, 1,829 `phantom_finalized` open, `pg_pulse_parity` 2 open (172,802 slots). [Verified, CH 17:40Z window]
- Unclosed breaks: F-008 (breaks never closed) is partially fixed — `restart_gap` and `gap_queue` have a `resolved` path; `phantom_finalized`, `recount_delta`, `slot_missing_rows` still show only `open` (PA-02-08).

## 7. Slot/fork tracking and dedup identity
- Commitment: processed (stream A) [Verified]. Vendor: "All processed messages are emitted in ascending slot order unless there is a fork. ... Geyser does not send explicit rollback notifications for forked-away updates."
- Fork handling is layered: `fork_watch.rs` (slots filter on stream A, `fork_orphan_slots_total` 1,123/6 d), `slot_status.rs` (independent slots-only subscription, bounded `WINDOW_SLOTS` tracker with `Confirmed / Abandoned(Dead|SkippedByFinalized|BypassedByConfirmed) / Pending / Unknown`), `confirmed_gate.rs` (writer holds rows per slot, drops abandoned, fail-open on Unknown/30 s cap, RPC backup `getBlocks` against **free public RPC**), `confirmed_gate_audit` (proves wrongly dropped slots canonical and re-ingests), `live_retract.rs`.
- [Verified] **F-001 status at `d0dc05d9a`: persisted phantom rows fixed.** FINDINGS prod re-check 2026-10-23 already records 0 phantom rows in 426 k slots and `phantom_skipped_slot_rows_total` = 0 over 10-17..10-23. The gate drops ≈2,425 rows/day. [Verified, cited]. **What is not fixed**: F-002's live path. The comment in `slot_status.rs` header says the gate covers the ClickHouse writer; `commit_card`, `fanout.send(PulseEvent::Trade)` and `update_signals` still apply at ingest without commitment (FINDINGS F-002; `live_retract.rs` exists, extent of retraction of cards/signals not verified here) (PA-02-03). The `phantom_finalized` break kind holds 1,829 open breaks/7 d, i.e. phantoms inside *delivered* slots, which is the J7 recount's view, not the gate's [Inferred].
- **Dedup identity** [Verified]: `pulse.trades` ReplacingMergeTree keyed `(slot, signature, event_index)` with `event_index` computed over all trade events in the tx and, for PumpSwap, raw position since cutover slot 450,826,000 (`PUMPSWAP_RAW_INDEX_FROM_SLOT`), band cutover 452,000,000 (`gap_heal.rs:30-50`, env). Dedup is **merge-time, not insert-time**: the live lane has no pre-existence filter and per-batch dedup tokens are content hashes (`resume.rs:25-35`), so a re-sent differently-batched row double-folds the additive MVs (`mint_daily`, candles), measured at 102.16 % inflation in 2.5 h (#1617). The in-RAM registry `handle_trade` has **no dedup of its own** (`chain_catchup.rs` header) — a duplicate delivery from the provider would double-count cards. Guard is the provider's claimed exactly-once plus our anchor discipline. Alerts firing at 17:50Z (`SettledDaysHoldDuplicateKeys`: 13 settled days hold duplicate keys) show duplicates exist in storage; source not attributed here (PA-02-04).

## 8. Restart: what is lost
- [Verified] On SIGTERM: drain <= 3 s (default), rest discarded; last-seen slot recorded; handover record in Redis (`handover.rs`) lets the new leader resume at coverage+1; `maxSurge 1` rolling update with leader/shadow handover (fix-01). Crash/OOM: frontier anchor (id=2 row, written every 10 s) if fresh and within window, else live edge + `restart_gap` + healer. Observed 7 d: `restart_gap_total` 68.5 events baseline (6 d) -> 36 resolved breaks / 5,814 slots in `ingest_breaks`; 1 `frontier_stale` (live-edge fallback).
- [Verified] In-memory-only and lost at crash: ingest queue contents (≤4096×lanes updates), unsealed ledger slots, un-flushed writer batches (the ~1 s batch), tee buffers (~200 MB), gate-held rows (<= 30 s cap).
- [Verified] No end-to-end sequence accounting from provider to Redis: the dual-entry ledger covers socket -> handler -> writer -> ClickHouse for *trades of venue txs* only; Redis publication, holder streams, transfers, account frames are not in it.

## 9. Observability: provider lag vs parse lag vs downstream lag
| Question | Metric (incremented where) |
|---|---|
| Provider wire lag | `st_indexer_stream_wire_lag_ms{provider}` histogram, observed first thing in `run_stream_once` (`stream_latency.rs`); `_skew_total`, `_missing_total` data-quality counters. p99 66 ms baseline |
| Provider-side stall | `st_indexer_stream_silence_stops_total` (watchdog stop), `stream_connected{stream}`, `stream_reconnects_total{stream}`, `stream_resubscribes_total`, `stream_provider_failovers_total`, `stream_provider_active` |
| Receive thread busy | `stream_recv_busy_seconds_total` (T14, blocked time excluded) |
| Our queue | `ingest_queue_depth{,_lane}`, `ingest_queue_saturated_total` (send_lane Full), `ingest_queue_wait_ms{lane}` histogram (p99 87 ms baseline) |
| Parse/handler | `ingest_handler_updates{,_lane}_total`, `ingest_handler_busy_seconds{,_lane}_total`, `ingest_slow_handler_total` (+overlap), `ingest_dust_dropped_total`, `ingest_parse_suspect_slots_total` |
| End-to-end ingest lag | `st_indexer_ingest_lag_ms` (block time -> handle), p99 2.45 s baseline (includes chain block-time granularity) |
| Completeness | `blockmeta_frames_total`, `blockmeta_slot_gaps_total`, `stream_late_frames_total`, `ingest_slot_*` ledger counters, `ingest_breaks*`, `watermark_slots_behind`, `live_frontier_slots_behind`, `restart_gap_*`, `gap_queue_*`, `slot_ledger_frontier_slot` |
| Fork | `fork_orphan_slots_total`, `slot_status_*`, `phantom_skipped_slot_rows_total`, `confirmed_gate_*` |
| Credits | `helius_credits_estimated_total{lane}`, `helius_credits_*` gauges from `helius_credit_monitor.rs` (getProjectUsage) |
[Verified] metric names from source grep and live scrape. **Gaps**: (1) no per-provider received/decoded/dropped table end-to-end for Redis/WS; (2) `stream_tx_frames_total` 248.4 M vs `ingest_handler_updates_total` 282.4 M (6 d) are different populations (updates include blockmeta/account/slot) so "received == handled" cannot be asserted from them (PA-02-07); (3) backlog while the read loop is blocked is invisible at the provider; only `queue_saturated` and `wire_lag` reveal it; (4) no provider-lag metric for B/T/slot-status equivalent to wire_lag [Inferred].

## 10. Provider guarantees (vendor text)
- https://www.helius.dev/docs/laserstream/delivery-guarantees.md: "LaserStream guarantees exactly-once delivery." / "deduplicating incoming data before forwarding it to your stream" / "All processed messages are emitted in ascending slot order unless there is a fork." / "there is a small chance that a processed slot may later be skipped or forked away." / "Geyser does not send explicit rollback notifications for forked-away updates." / "If your application disconnects, you can reconnect and resume from your last processed slot without missing any data." / replay "for up to 48 hours (~691,200 slots at current network speed)".
- https://www.helius.dev/docs/laserstream (overview): "Automatically backfill missed data from the last 48 hours by specifying a starting slot"; "Understand at-least-once delivery, ordering, and replay semantics."
- https://www.helius.dev/docs/laserstream/grpc: "Replay is currently limited to the last ~48 hours (~691,200 slots ...)" and "replays older than ~20 minutes return finalized-only data"; "The server will respond with a Pong message every 15 seconds."; "Including a `ping` field in your initial `SubscribeRequest` causes LaserStream to silently ignore all subscription filters."
- A web-search snippet of the same guarantees page showed "24 hours (~216,000 slots)", so the vendor's own pages disagree at the time of fetch (2026-10-29). Our code assumes 24 h (`resume.rs` DEFAULT_WINDOW_GUARD_SLOTS 200,000).
- Not stated by the vendor in fetched text: rate limits, max filter size beyond a ~10,000-account suggestion (cuckoo filter), behaviour on slow consumers, billing unit. Credits per byte derived by us at 11.90 credits/MB (`laser.rs` comment).
- Interpretation [Inferred]: "exactly-once" is a claim about the multi-node dedup layer, not about our resubscribe, where replay from a slot we partly handled necessarily redelivers. Replays older than 20 min being finalized-only means a replayed band lacks fork rows, which also makes replay safer than live for phantoms.

## 11. Tracked-wallet lane and wt_*
- [Verified] Stream A carries the tracked and bot wallets in its single `account_include` list (`WALLET_SOURCE=laserstream`; st-api's Atlas wallet stream shut down when set). `wt_lane.rs` (live fills -> `wt.fills`) is **ABSENT-MEANS-OFF** (`WT_LIVE_FILLS`) and the env is not present in the live Deployment (only list filtered by my keywords showed no `WT_`), so [Inferred] the live-fills arm is dark; the reconcile lane (st-api, RPC) is the source. The lane design: bounded non-blocking offer, shed ledger `wt.shed` for losses (never a silent drop).
- [Verified] RPC cost lanes: `wt_walk` 3.98 M credits/6 d (rate 0 in the last 16 h), `wt_parity` 15.9 k, `wt_finality` 0.5 k.

## 12. RPC credit burn (RpcCreditBurnRateCeiling)
- Alert: `sum(rate(helius_credits_estimated_total{namespace="trenchers"}[1h])) > 35` for 1 h (3 M/day) (`monitoring-alerts.yaml:1571-1579 @ d0dc05d9a`); its description says "Healthy prod is ~15/s (~1.3M/day)".
- [Verified] Measured: baseline 4.45 M credits/day (26.68 M / 6 d) estimated; now ~44/s. Top lanes (6 d): cohort_backfill 6.05 M, st-api 4.75 M, wt_walk 3.98 M, holder_book 2.67 M, transfers_backfill 2.45 M, insider_graph 1.46 M, alt_fleetd 1.16 M, st-botd 0.72 M. Current 1 h: st-api 39.5/s, cohort_backfill 6.6/s, holder_book 6.0/s, st-botd 2.9/s, insider_graph 2.6/s, alt_fleetd 2.2/s. st-api at 7-17/s over the previous 24 h and 39.5/s in the last hour: the spike is st-api, coincident with the incident [Inferred cause].
- [Verified] The estimated counter under-counts the invoice: Helius shows 108.3 M RPC credits over 14.5 cycle days (≈7.5 M/day, 47.6 M requests) vs 4.45 M/day estimated (~60%) (PA-02-05). Unmetered or mis-priced callers exist (candidates: st-ws, direct SDK calls, enhanced/DAS at different weights; Unknown).
- Net: ingestion-plane healers are <2% of RPC spend; the lever is st-api per-request RPC and the backfill/reconciler lanes (streams 03/04/10 own the fixes).
- Projection: cycle 65.0% used at 49.2% elapsed; `daysToExhaustion` 7.93; plan 200 M credits (helius_usage 18:01Z).

## 13. Behaviour under stress (summary)
| Event | Behaviour | Evidence |
|---|---|---|
| Throttle / auth error | stream ends with Err, backoff 1→30 s, 3 failures -> ams | `laser.rs:4784, 540-` ; no throttle-specific handling or metric [Unknown whether provider sends RESOURCE_EXHAUSTED] |
| Slow consumer | await on full lane stalls socket; provider may drop the connection; resubscribe loses band if resume disabled | `laser.rs:3405`; saturation 5k-73k/6 h on 10-27..29 |
| Network partition | silence watchdog 15 s (120 s before first update), restart run | §4 |
| Malformed message | SDK Err ends run; undecodable txs counted not dropped | §3 |
| Prolonged outage (hours) | both providers fail -> rotation wraps; reconnects forever at 30 s; on return live edge or `from_slot` if inside 200 k slots; `gap_heal` walks the rest via RPC at a paced budget; unbounded duration is resumable via the persisted cursor | `gap_heal.rs:1-60`, `resume.rs` |
| Vendor-wide outage | no second vendor; no ingest | manifest comment |

## 14. Ingestion-plane diagram
```mermaid
flowchart LR
  subgraph Helius[Helius LaserStream fra primary / ams fallback]
    P[(Yellowstone gRPC: tx+blocks_meta+slots+accounts)]
  end
  P -->|A: processed, one tx filter| RS[run_stream_once]
  P -.->|B holder / T transfers - not traced| BT[holder_stream / transfers_live]
  P -->|slots-only, replay off| SS[slot_status tracker]
  RS --> TEE[tee tap non-blocking]
  RS --> Q[(4 lane mpsc cap 4096, await on full)]
  Q --> H[lane handler: parse, registry apply]
  H --> W[ClickHouse writer]
  SS --> G[confirmed gate: hold, release, drop]
  G --> W
  H --> LIVE[card, fanout, signals - ungated]
  W --> CH[(pulse.trades ReplacingMergeTree)]
  RS -->|last_seen_slot| RES[resume plan_next]
  RES -.->|from_slot only if boot anchored| P
  CH --> LED[slot ledger / ingest_breaks]
  HEAL[gap_heal, gap_queue, restart_gap] -->|getBlocks RPC| W
  CATCH[chain_catchup] -->|getSignaturesForAddress| H
  CATCH --> W
  HEAL -.->|small gap from_slot| P
```
Legend: solid = verified in code; dashed = inferred or conditional/not fully traced.

## 15. Phase 1 ten-point checklist (stage: provider ingestion)
1. **Formats** [Verified]: Yellowstone protobuf `SubscribeUpdate` (Transaction, BlockMeta, Slot, Account) over gRPC/TLS; `Arc<SubscribeUpdate>` in-process.
2. **Identity/dedup** [Verified]: none in-process at ingest; provider claims exactly-once; storage key `(slot, signature, event_index)`; merge-time only; boot-band probe for replay. Gap: no insert-time dedup on the live lane (PA-02-04).
3. **Ordering** [Verified]: ascending slot at processed absent forks; per-lane after routing; lane 0 for multi-mint; no global order.
4. **Batching** [Verified]: per-update; tx batches formed in the writer (~1 s).
5. **Costs** [Verified]: 6.58 TB cycle-to-date, 19.4 M credits (15%); RPC 108.3 M (83%); ingestion healers ~0.34 M/6 d; fallback region costs 0 idle.
6. **Backpressure** [Verified]: bounded queue, awaiting; no shedding; saturation 73k in 6 h at incident; provider buffer limit Unknown.
7. **Failure/recovery** [Verified]: watchdog, bounded reconnect, failover (never fired), conditional `from_slot`, RPC healers; no vendor failover.
8. **Freshness** [Verified]: baseline p99 wire 66 ms, queue 87 ms, ingest lag 2.45 s; incident values excluded.
9. **Invariants** [Verified]: dual-entry slot ledger (expected_txs = expected_rows = committed = landed); watermark monotonic; confirmed-gate never guesses Unknown into Abandoned.
10. **Observability gaps**: see PA-02-07, -08, -09.

## Findings table
| ID | Sev | Status | One line | Evidence |
|---|---|---|---|---|
| PA-02-01 | P1 | Open | In prod `ST_RESUME_FROM_SLOT=0`; mid-life reconnects replay `from_slot` only if the boot got a handover/frontier anchor, otherwise they rejoin at the live edge and rely on RPC healers (loss of live cards/signals for the band) | `resume.rs:261`, `st-indexerd.rs:29810-29845`, live env 18:00Z, `resume_subscribes` baseline |
| PA-02-02 | P1 | Open | Live and fallback provider are the same vendor and key; no second vendor; failover never exercised in prod; B/T/slot-status/gap-heal have none | manifest `:283-297`, `stream_provider_failovers_total` empty |
| PA-02-03 | P1 | Open | F-001 fixed for ClickHouse via gate; processed-commitment phantoms still reach cards, WS fan-out, bot signals (extent of `live_retract` unverified) | FINDINGS F-001 10-23, F-002; `confirmed_gate.rs` |
| PA-02-04 | P1 | Open | No insert-time dedup on live lane; registry has none; duplicates exist in storage (13 settled days with duplicate keys alert) | `resume.rs:25-35`, `chain_catchup.rs` header, 17:50Z alert list |
| PA-02-05 | P1 | Open | RPC is 83% of cycle credits; the estimated lane counter explains only ~60% of invoiced RPC; top lanes cohort_backfill, st-api, wt_walk, holder_book, transfers_backfill; 7.9 days to exhaustion | helius_usage 18:01Z, evidence file |
| PA-02-06 | P2 | Open | Vendor docs conflict on replay window (24 h vs 48 h) and delivery semantic; code/docs internally disagree (gap_heal "minutes", laser.rs 24 h) | §10 URLs; `gap_heal.rs:1-20`, `laser.rs:2113` |
| PA-02-07 | P2 | Open | No single received -> decoded -> dropped reconciliation; `blockmeta_frames_total` 4.7/s unexplained | §9, evidence |
| PA-02-08 | P2 | Open | `phantom_finalized` (1,829), `recount_delta`, `slot_missing_rows`, `expected_lost` breaks have no close path; F-008 only fixed for restart_gap/gap_queue | CH `ingest_breaks` 7 d |
| PA-02-09 | P2 | Open | Backpressure stalls the single gRPC read; queue saturation 5k-73k/6 h since 10-27 with no provider-side loss signal | `laser.rs:3405`, prom |
| PA-02-10 | P2 | Open | Filter update write failure is counted but not self-healed; stale filters until next change | `laser.rs` `note_filter_update_write_failed` |
| PA-02-11 | P3 | Open | `account_include` with wallets and quote mints widens firehose silently; byte cost only visible after the fact | `laser.rs:1950-2000`, `LaserStreamBytesSpike` alert |
| PA-02-12 | P3 | Open | Ping/pong liveness not checked; only data arrival | `stream_supervision.rs:1-15` |

## Measurements not available (and the safe way to collect each)
- True 7 d range series for pre-incident: tool supports only "last N minutes"; use `prom_query` with `offset` for fixed windows (done) or Grafana export.
- Per-provider received vs decoded vs dropped: add exposition review of `daemon_metrics.rs`; no safe measurement now.
- Provider buffer/slow-consumer cutoff: ask Helius or load-test on staging only (needs approval).
- Streams B/T filters and bytes: read `holder_stream.rs`, `transfers_live.rs`; `st_indexer_stream_a_venue_bytes_total` by venue.
- Whether `blockmeta_frames_total` double counts: read `observe_blockmeta_at_socket` (`laser.rs:2980`) vs per-lane notes.
- Lane `st-api` credit root cause: `helius_credits_estimated_total{lane="st-api"}` vs st-api request logs (stream 10).

## Unresolved questions
1. Does a mid-life reconnect after a non-anchored boot ever happen in prod and what did it lose? (Resubscribe events on 10-23 and 10-28: check the `restart_gap`/`gap_queue` breaks for those slots.)
2. Is the 48 h or 24 h replay horizon real for our plan?
3. Extent of `live_retract.rs` for cards/signals on abandoned slots.
4. Which callers explain the ~40% of RPC credits not in `helius_credits_estimated_total`?
5. Is `WT_LIVE_FILLS` set in any env? Live Deployment list had no `WT_` entry.

## Reproducible commands/queries (read-only)
- `kubectl --context franktrench-production-admin -n trenchers get deploy st-indexerd -o json` (env, strategy, resources).
- `increase(st_indexer_stream_resubscribes_total{namespace="trenchers"}[6d] offset 1d)`; same for `stream_silence_stops_total`, `stream_provider_failovers_total`, `ingest_queue_saturated_total`, `restart_gap_total`, `gap_queue_enqueued_total`, `resume_subscribes_total`, `frontier_resume_total`.
- `histogram_quantile(0.99, sum by (le)(rate(st_indexer_stream_wire_lag_ms_bucket{namespace="trenchers"}[6d] offset 1d)))`; likewise `ingest_queue_wait_ms`, `ingest_lag_ms`.
- `topk(10, sum by (lane)(increase(helius_credits_estimated_total{namespace="trenchers"}[6d] offset 1d)))`.
- `SELECT kind,status,count(),sum(slot_to-slot_from+1) FROM pulse.ingest_breaks FINAL WHERE detected_at > now()-INTERVAL 7 DAY GROUP BY kind,status`.
- MCP `helius_usage`.
Line numbers marked `~` are approximate (read from sed windows); re-verify with `git -C st-wt-audit-main grep -n` before quoting.
