# Telemetry Ledger: Redesign Measurements

**Started:** 2026-09-24 (Anand: "we can not just guess things, instead we can add things so that we get
solid proof"). Rule amendment recorded in `00-plan.md` §6 rule 1.
**Companion of:** `FINDINGS.md`. A finding says what we suspect; this file says what we added to find out,
and what the numbers turned out to be.

---

## Why this file exists

Several findings are INFERRED or UNKNOWN only because nothing measures them. Rather than guess, we add
measurement, ship it, and come back to real numbers. When we return months later, this file answers:
*what did we add, why, is it live, and what did it say?*

## Rules for every metric added here

1. **Measurement only.** No behaviour change. Hot path: relaxed atomics or a pre-registered histogram
   observe, nothing that allocates, locks or blocks per frame. Logs are rate-limited.
2. **Present at zero from boot.** An absent series reads the same as "never happened" (the mistake that cost
   the last session a day), so every label combination we care about is rendered from startup.
3. **Bounded labels.** Label values come from closed sets (lane 0–7, a fixed reason list, a consumer id).
   Never a mint, signature or wallet as a label; those go in rate-limited logs.
4. **One reason per metric.** Each row names the finding it settles. A metric nobody reads gets deleted.
5. **Record the results.** When a metric has run in prod, write the numbers in "Results" with the query and
   the date. The finding's status in `FINDINGS.md` is then updated from those numbers.
6. **This file is updated in the SAME TURN as any telemetry work** (Anand, 2026-09-29; `00-plan.md` §6 rule 6): proposed,
   built, changed in review, PR opened, merged, deployed, or read in prod. Exact metric names and label sets as the code
   emits them (correct the row when it drifts). Every row names the F-IDs it serves; a metric for a question that is not yet a
   finding names the phase-doc open unknown it settles.

## Status lifecycle

`PROPOSED` → `IN PR` (branch, PR link) → `ON DEV/STAGING` → `LIVE IN PROD` (image SHA, date) → `ANSWERED`
(the finding it serves has been re-labelled from the data) or `RETIRED` (removed, with why).

---

## Catalogue

> **PROD PROMOTION 2026-09-26 10:27Z** (dev→main #2778 = `d7ed6bd4b`; st-indexerd pod up 10:37:52Z). Verified in that
> commit's history: #2698, #2706, #2712, #2714, #2737, #2738, #2743, #2753 (T25), #2755, #2756 (T26-T35), #2766, #2768.
> Every row below that says "MERGED to dev ... not in prod" is **IN PROD since 10:37:52Z** (rows keep their original
> text as history). First prod reading, T25 funnel, 20 min spanning the restart: parsed 74,781 · registry 53,558 ·
> writer_sent 37,601 · stored 37,172 · deduped / refused / send_failed 0.


| ID | Metric(s) | Question it answers | Finding | Status |
|---|---|---|---|---|
| T1 | `st_indexer_ingest_queue_wait_ms{lane}` (histogram, ms; from dev's **#2698**, stamped per broadcast copy, observed at the worker dequeue and in the shutdown drain; replaces #2706's `st_indexer_ingest_queue_dwell_seconds{lane}`, dropped in the dev sync 2026-09-25 as a duplicate), `st_indexer_blockmeta_delivery_lag_seconds` (histogram, #2706) | How much of ingest lag is our queues vs Helius delivering the block late? | F-024 | Queue wait MERGED to dev (#2698). Delivery lag IN PR #2706, synced with dev 2026-09-25 (`b15516bac`), CI + Greptile re-running · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T2 | `st_indexer_ingest_handler_busy_seconds_lane_total{lane}`, `st_indexer_ingest_handler_updates_lane_total{lane}` | Real per-lane utilisation and headroom; is lane 0 the hotspot? | F-021 | IN PR #2706 (batch 1, with #2707 folded in). Hosted Greptile 5/5, task CI green, 2026-09-25 |
| T3 | `st_indexer_registry_fills_total{path,source}`, `st_indexer_registry_out_of_order_fills_total{path,source,route}` + sampled WARN for live ones | Do a token's fills get applied out of slot order (cross-lane reorder), how often, from which route? | F-020 | IN PR #2706 (was #2707). `source` = `live`, `non_live` or `band_unknown` (review of #2706: a lane apply inside an open `from_slot` boot band with `ST__SOLANA__GRPC_MINIMAL_FILTERS` on, where no BlockMeta can close the band early and replayed and fresh fills cannot be told apart; no deployed manifest runs that mode, so it should read 0) · **Result 2026-09-30** (pod `…vvljl`, `0450a8009`, 6.65h): `sum by (path,source,route) (st_indexer_registry_out_of_order_fills_total{namespace="trenchers"})` → live: curve multi_mint 24, single_mint 1; pumpswap multi_mint 34, single_mint 2 (61 of 6,846,930 live fills, ~9/h; 95% multi_mint); non_live 5 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T4 | `st_indexer_ingest_slow_handler_total{lane}` + rate-limited WARN with lane, update kind, signature, elapsed | What causes the ~500ms runtime stalls? | F-023 | IN PR #2706 (batch 1, with #2707 folded in). Hosted Greptile 5/5, task CI green, 2026-09-25 |
| T5 | `st_indexer_blockmeta_slot_gaps_total`, `st_indexer_blockmeta_frames_total`, `st_indexer_blockmeta_ms_since_filter_write{kind=frame|gap}` | Does a full-replacement filter swap drop frames? | F-016, F-017 | IN PR #2706 (batch 1, with #2707 folded in). Hosted Greptile 5/5, task CI green, 2026-09-25 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T6 | `st_indexer_parser_calls_total{parser,outcome=matched\|empty}` (17 parsers: the handler runs 17, not 13) | How much work does "every tx through every parser" waste? | F-022 | MERGED to dev via #2737 (2026-09-25; not in prod) · 2026-09-28 IN PROD: 1h rate, 17 parsers x ~1,248 tx/s, `empty` 20,511/s vs `matched` 702/s (96.7% empty); per parser `empty` ~1,248/s except pump_fun 1,168, damm_v2 1,165, pump_swap 796 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T7 | `st_indexer_phantom_skipped_slot_rows` (gauge, -1 = none yet), `st_indexer_phantom_skipped_slot_rows_total`, `st_indexer_phantom_audit_{slots,skipped_slots}_total`, `st_indexer_phantom_audit_windows_total{outcome=ok\|rpc_failed\|ch_failed}` (hourly audit in J8: `getBlocks` vs stored slots) | How many stored trades sit in slots the chain skipped, per day? | F-001, F-006 | MERGED to dev via #2737 (2026-09-25; not in prod); rows counted as DISTINCT (slot, signature, event_index), the table's replacement key, in #2743 (was count(), inflated by unmerged ReplacingMergeTree copies) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **audit became a 5-min repair in st#3145 (2026-10-06, `consistency_jobs.rs:1157`): 9,000-slot first window, settle 3,000 slots, deletes phantom rows and rebuilds candles/mint_daily/PnL (`ST_PHANTOM_REPAIR` default ON; series `st_indexer_phantom_repair_{rows_deleted,failed,canonical_restored}_total`, `_repair_owed`, `st_indexer_phantom_twins_total`, `_missing_real_total`, `_transfer_rows_total`); the "hourly" wording in §T7 is stale; prod 2026-10-23 (`1fbc17121`): 0 rows / 7 d** |
| T8 | `bot_trades.trigger_slot` / `trigger_signature` (nullable, migration `20260925730001`), stamped live and paper | Did a phantom or duplicate trade ever move real money? | F-005 | MERGED to dev via #2738 (2026-09-25; not in prod); #2743: a retried sell records the frame that FIRST fired the exit (`ExitAttemptTally::first_trigger`), not its landing frame, and a Hold clears it so a later exit names its own frame; time-based exits checked on a frame carry that frame's slot · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **re-read 2026-10-23 (botd `1fbc17121`, pre-cutover prod data to 10-22 10:22Z)**: frame-driven legs 100 % stamped; NULL = manual/write_off/timer/heartbeat paths per the T8 table (OQ-S33/S34) |
| T9 | `st_indexer_trade_duplicate_lane_pairs_total{scope,kept_lane,dropped_lane}` + WARN sample (ix, slot, sig, mint) at most 1/min | What are the ~1,000 duplicate keys/hour: redeliveries or collisions, and from which venue? | F-040, F-039 | IN PR #2706 (batch 1, with #2707 folded in). Hosted Greptile 5/5, task CI green, 2026-09-25 · **Result 2026-09-30** (pod `…vvljl`, 6.65h): only `within_batch live>live` = 244 (~37/h). **Its stated meaning is wrong (F-154):** 3 of 3 sampled `live>live` keys were two DIFFERENT fills sharing a key across venue bands (F-153), not one fill applied twice. Re-read after slot 452,000,000 (band cutover): a residual `live>live` then is the real F-039 signal · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **Result 2026-10-23 (`1fbc17121`, batch 02): live>live 0 / committed>live 0 in 24 h; F-039 still open in code (design on TRE-5312)** · **Read 2026-10-23 14:00Z (`1fbc17121`, batch 03)**: 24 h live>live 0, committed>live 0, committed>gap_heal 2,542, live>gap_heal 458; 7 d live>live 106 == fork re-inclusions within_batch 106 (one 10-22 event). Reading rule confirmed: `live>live` since the gate (10-08) = fork re-inclusions let through by a fail-open gate release, except real stream redeliveries (10-13 19Z: 84, matched by `st_indexer_card_counters_duplicates_suppressed_total` 4,124 and `st_indexer_stream_late_frames_total` 13,310); read it next to `st_indexer_trade_fork_reinclusions_total{scope}` and `st_indexer_trade_key_door_fork_total{kept}` (3,108 undecided / 0 canonical / 0 abandoned in 7 d) |
| T10 | `tee_frames_dropped_total{consumer,reason}` (server), `tee_sink_seq_gap_frames_total{source}`, `tee_sink_source_restarts_total{source}` (sink) | How many frames does each tee consumer lose, and where? | F-031, F-032, F-033 | IN PR #2706 (batch 1, with #2707 folded in). Hosted Greptile 5/5, task CI green, 2026-09-25 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **re-read 2026-10-23 (`1fbc17121`)**: source channel_full 0 on all prod pods since 10-12 13:15Z (F-032 DONE); staging sink gaps 0 but STRUCTURALLY 0 for a sampled sink (`client.rs:264`, OQ-S31); Prometheus scrapes staging (`__tmp_keep_staging="1"`) |
| T11 | `st_indexer_stream_filter_writes_total{stream,outcome}` | How often do we re-subscribe (full replacement), per stream? | F-016 | IN PR #2706 (batch 1, with #2707 folded in). Hosted Greptile 5/5, task CI green, 2026-09-25 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T12 | `st_indexer_boot_phase_ms{phase=standby\|standby_preboot\|leader_boot\|takeover_delta\|total_to_live}`, `st_indexer_handover_gap_slots`, `st_indexer_handover_pause_ms`, `st_indexer_handover_total{outcome=written\|write_failed\|released\|release_failed\|resumed_from_handover\|stale\|absent\|disabled\|commitment_unsupported\|coverage_unknown}` | How long does each deploy black out, and how many slots does each restart skip? | F-011, F-012, F-043 | MERGED to dev via #2712 (2026-09-25; Phase A, #2708/#2709/#2710 folded in); not in prod yet. `standby_preboot` = the standby's durable registry build before takeover; `takeover_delta` = the ClickHouse replay run at takeover. `commitment_unsupported` = usable record but `ST_PUMP_COMMITMENT` is not `processed`; `coverage_unknown` = the takeover read failed 3 times, the leader joined the live edge and handed the gap to the healer. Pass (ft-1 rollout): `handover_gap_slots` 0 or a handful, `handover_pause_ms` a few thousand, `resumed_from_handover` +1, `coverage_unknown` 0 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T13 | `st_indexer_heal_rows_already_in_table_total{lane,filter=boot_band\|committed\|old_partition}` (rows the writer's existing table probes found already present, by producer lane) + `st_indexer_heal_rows_unjudged_total{lane,reason=before_first_flush\|probe_failed\|filter_off}` (rows that went in with no verdict) | Do post-restart heal replays re-insert rows and double-fold the MVs? T9 cannot see this: the window is empty after a restart | F-041 | MERGED to dev via #2737 (2026-09-25; not in prod) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **read 2026-10-23 batch 04 (`1fbc17121`, 5 boots): non-live unjudged 0, F-041 DONE** |
| T14 | `st_indexer_stream_recv_busy_seconds_total{stream=a\|b}` (receive-task time per item: tee tap + route + queue hand-off; EXCLUDES the SDK's decode and full-queue waits) | How close is the one receive task per stream to saturation? | F-025 | MERGED to dev via #2737 (2026-09-25; not in prod) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T15 | `tee_sink_connects_total{source,outcome=connected\|connect_failed\|subscribe_failed\|stream_error\|stream_closed}` and server-side `tee_sink_disconnects_total{consumer,cause=client_gone\|channel_closed\|shutdown\|refused_standby}` | How often do consumers reconnect, and why did both drop at once on 09-23 14:45:20? Also catches ft-1's hard-coded IP going stale | F-034, F-038, F-013 | MERGED to dev via #2737 (2026-09-25; not in prod) |
| T16 | `st_indexer_board_loop_iterations_total{wake=interval\|shutdown_signal\|shutdown_sender_dropped}` (the existing `st_indexer_board_windows_total` already counts every pass, spins included) + `st_indexer_tokio_runtime_{workers,alive_tasks,global_queue_depth}{runtime}`, `st_indexer_tokio_worker_{busy_seconds,park}_total{runtime,worker}` (stable tokio 1.52 only) | Does the board publisher busy-spin in prod; what else stalls the runtime? | F-037, F-023 | MERGED to dev via #2737 (2026-09-25; not in prod) |
| T17 | `st_indexer_heal_inserted_rows_total{lane,size_bucket}` (rows a healer inserts that live never wrote, by SOL-size bucket) | How much does live lose per hour (real trades vs dust policy), continuously instead of one J7 hour a day? | F-045, F-046, F-009 | MERGED to dev via #2724 (2026-09-25; not in prod) (was #2717): `{lane=gap_replay\|block_walk\|j7_recount\|restart_gap\|targeted_other, size_bucket=lt_0.0001\|0.0001_0.0005\|0.0005_0.001\|0.001_0.01\|ge_0.01}`, counted at writer hand-off, and ONLY for rows the store rule stores (a healer's dust row, refused at the writer by #2718, is never counted); `j7_recount` = live loss per recounted hour · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **read 2026-10-23 (batch 02, `1fbc17121`): counts at HAND-OFF, before the writer's boot-band probe (`persistence/clickhouse.rs:2363-2430`), so after a deploy the `gap_replay` lane carries every retried attempt of the deploy-boundary force-heal (3 × ~37k rows per boot) that the writer drops as present. Read `T17 − T13{lane="gap_heal",filter="boot_band"}` or the gap queue's `landed_new` log field; `j7_recount` is the clean per-hour series. F-045 ALREADY SOLVED on this reading** |
| T18 | `st_indexer_watermark_slots_behind` (live head minus `pulse.watermark.last_slot`, NOT its `updated_at`) + `st_indexer_restart_gap_slots` break row per boot | Is the durable watermark moving, and is every restart hole recorded? | F-044, F-043 | MERGED to dev via #2724 (2026-09-25; not in prod) (was #2717): `st_indexer_watermark_slots_behind` (-1 until read), `st_indexer_restart_gap_slots` (-1 unknown), `st_indexer_restart_gap_total{outcome=recorded\|zero_width\|unknown_prev\|no_stream\|write_failed\|enqueue_refused\|healed\|heal_incomplete\|heal_unconfirmed}` (`heal_unconfirmed` = the drain finished but the read-back of the range did not hold the rows it inserted, so the row stays open), `_open_slots`, `_unhealed_rows`, alert IndexerRestartGapUnhealed (`for: 0s`, the metric only counts rows already open 30 min) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T19 | `st_indexer_stream_silence_stops_total` (stream-A silence watchdog ended a run; from **#2697**, already in dev, replaces #2713's `st_indexer_stream_idle_resubscribes_total`), `st_indexer_stream_enabled{stream=a\|b}` (1 = this process runs the stream, 0 = configured off; set at boot) + alerts `IndexerStreamSilenceStopped` (warning: watchdog acted in 15m), `HeliusStreamASilent` / `HeliusStreamBSilent` (one stream flat 3m while the other flows) and `HeliusStreamANeverDelivered` / `HeliusStreamBNeverDelivered` (enabled on the same pod for the whole 3m, no byte series at all, and no live byte series in the window) | How often does Helius stall silently, does a resubscribe recover it, and is a stream that never delivered since boot caught? | Q-5, F-061 | Silence counter MERGED to dev (#2697). Gauge + alerts MERGED to dev via #2713 (2026-09-25; not in prod) (baseline: 1 stall of ~50s in 14 days, 09-23 14:59Z; the 15s watchdog would have ended it) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **re-read 2026-10-23 (`1fbc17121`)**: on by default (15 s); stops 0 in 14 d; st#3845 (open) relabels `st_indexer_stream_silence_stops_total` to `{stream}` and adds `st_indexer_stream_connected{stream}`, `st_indexer_stream_reconnects_total{stream}` |
| T20 | `st_indexer_live_frontier_slots_behind`, `st_indexer_live_frontier_writes_total{outcome}`, `st_indexer_watermark_absorb_refused_total{cursor}`, `st_indexer_watermark_loss_floor_total{outcome=regressed\|clamped\|at_or_above_watermark\|queued\|deferred}` | Does the live frontier move; how often does the absorb miss; are live loss floors stepped over? | F-044, F-058..F-060 | MERGED to dev via #2724 (2026-09-25; not in prod) (was #2715). `deferred` = the gap queue was full, the floor went back to the persist frontier to retry (should read 0). Expect absorb_refused{cursor="open"} ≈ 60/10m while the cursor is open; chain 2.73 slots/s; cursor ~1.2 slots/s · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T21 | `st_indexer_frontier_resume_total{outcome}`, `st_indexer_frontier_resume_anchor_age_slots`, `st_indexer_resume_subscribes_total{outcome="refused"}`, `helius_rpc_calls_total{lane="resume_head"}` | Did a boot without a fresh handover resume from the live frontier, and if not why; was an anchor refused? | F-012 | MERGED to dev via #2724 (2026-09-25; not in prod) (was #2719). Pass (ft-1 forced crash, flag on): resumed_from_frontier +1, restart_gap_slots ≈ margin (150) + lag, row resolved ≤30m, refused_fell_back 0 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T22 | `st_indexer_gap_queue_{ranges,slots}{lane,age}`, `_oldest_age_seconds`, `_enqueued_total{source}`, `_results_total{lane,outcome}`, `st_indexer_gap_walk_{preexisting_rows,probe_failures}_total`, `st_indexer_gap_replay_block_time_total{source}` | Does the gap queue drain; how often do fresh gaps (F-060) and stream resets (F-068) occur; would the walk have double-inserted; are replayed rows dated right? | F-044, F-058, F-059, F-067, F-068 | MERGED to dev via #2724 (2026-09-25; not in prod) (was #2720); also `st_indexer_gap_queue_persist_failures_total` and `st_indexer_gap_queue_refused_total` (should both read 0; a refused stream-reset hole is written as a durable open row instead). Pass: queue slots drain to 0 within ~8h of the backfill; oldest age <12h; failed ≈0; `wall_clock` = 0; watermark_slots_behind <100. Result so far: hole scan 0.74s per 500k slots on prod; **added in #2755**: `st_indexer_gap_queue_stream_jumps_total` (live frames > 30 slots past the highest seen on the same connection; each queues the skipped range; should read ~0); **#2779** adds the `GAP_QUEUE_WALK_CONCURRENCY` knob (no new series); read the walk rate from `helius_rpc_calls_total{lane="gap_heal"}` and `st_indexer_gap_queue_results_total{lane="walk"}`; **#2782** adds `st_indexer_gap_queue_results_total{outcome="parked"}` (a walk chunk whose rows sit in the writer's old-partition lane, re-checked each sweep instead of failed; F-090) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T23 | `st_indexer_store_rule_refused_total{lane,reason}` (`lane` = the producer write lane; `reason` = `dust`\|`side_pool`\|`live_refused`), every cell at 0 from writer boot | How many rows do the healers and backfills try to store that live refuses, per lane and why? | F-046, F-067 | MERGED to dev via #2718 (2026-09-25); not in prod yet. Expect `gap_heal` and `catch_up` `dust` to dominate (26.4M late dust rows 08-07..09-24) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T24 | `st_indexer_catchup_{overdue_cards,stale_cards}{set}`, `st_indexer_catchup_{walks,rpc_calls}_total{set}`, `st_indexer_catchup_sweeps_total{budget}`, `st_indexer_gap_heal_rebuild_failures_total{kind=refused\|deadline}`, `st_indexer_gap_heal_rebuilds_skipped_total{reason=breaker\|budget\|deadline}` (emitted by prod, listed 2026-10-23), `st_indexer_gap_heal_touched_mints` | Do the healers keep up: how many cards are owed a catch-up walk the budget did not reach, and do counter rebuilds fail? | F-047, F-048 | MERGED to dev via #2724 (2026-09-25; not in prod) (was #2716). Pass: `overdue_cards` trends to 0 after a burst; `rebuild_failures` rare · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **read 2026-10-23 (`1fbc17121`, 7 d)**: scope budget spent to the cap every sweep (23.0k calls/day), overdue scope p50 192 / 2 h-min max 276 < 400, alert never fired; pass condition "trends to 0" not met by design, see F-047 · **re-read 2026-10-23 (`1fbc17121`): F-048 pass** (0 opens/24h) |
| T25 | `st_indexer_decode_funnel_total{venue,stage}`: `venue` = the DECODING program (18 closed values incl. `other`), `stage` = `parsed` \| `registry` \| `writer_sent` \| `writer_send_failed` \| `writer_refused` \| `stored` (live + pool-poll lanes); every cell at 0 from boot | Per venue: how many live fills were parsed, handed to the registry, sent to the writer, refused, lost at the channel, and committed to `pulse.trades`? `parsed - registry` = dropped before the registry (reasons in the dust / venue_fill_refused / pumpswap_deferred families) | F-018, F-081, F-019, F-030, F-057 | **MERGED to dev** 2026-09-26 06:08Z ([st#2753](https://github.com/TrenchersAI/solana-terminal/pull/2753), merge `7c3415cc9`; Greptile 5/5, task CI green). Staging with the next dev deploy; not in prod until the dev→main promotion |
| T26 | `st_indexer_slot_audit_missing_slots_total{chain_verdict=skipped\|confirmed\|unknown}` | Of the slots J1 calls "missing", how many were skipped by the chain (correctly empty) vs real holes? | F-007 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T27 | `st_indexer_ingest_breaks{state=open\|healed\|abandoned}` gauge, `st_indexer_ingest_breaks_oldest_open_age_seconds` | Does anything ever close an ingest break, and how old is the oldest open one? | F-008 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T28 | `st_indexer_trade_mint_is_quote_total{venue}` (closed venue set, at `send_trade_and_stamp`) | How often does a stored trade carry a quote mint (USDC/WSOL/USDT/USD1) as its token? | F-029 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod · 2026-09-28: IN PROD; ~20k/day passed until #2804 reached prod 2026-09-27 16:48Z, 0 since · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T29 | `st_indexer_pumpswap_canonical_pool_refused_total` | Is any PumpSwap fill still refused as "secondary" on the pool its migration named canonical? | F-066 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod |
| T30 | `st_indexer_history_rebuild_total{outcome=done\|deadline\|failed}` (**as emitted in prod 2026-09-29**; this row said `timeout\|blob_scan` until then; corrected), ~~`st_indexer_history_rebuild_seconds`~~ (no `_seconds` histogram was built; verified absent at `200010ba4`, 2026-10-03; retired F-135) | How many full-history rebuilds finish, and how many time out on Blob-tier partitions? | F-071, F-073 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T31 | `st_indexer_rollup_shadow_total{check="rollup_vs_raw",outcome}` (EXISTING, already live in prod; no code needed) | Of sampled mints, how many rollups disagree with raw trades right now? | F-072 | LIVE IN PROD. Result 2026-09-25, 24h: 7,422 agree / **105 disagree (1.4%)** / 114 error (`sum by (check, outcome) (increase(st_indexer_rollup_shadow_total{namespace="trenchers"}[24h]))`) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T32 | `st_indexer_venue_verdict_superseded_total` | How often would a stale venue verdict have overwritten a migration? | F-077 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod · **IN PROD (`200010ba4`); no non-zero series over 14d to 2026-10-03** |
| T33 | `txs_undecodable` in `CH_WRITER_TABLES` (gives `st_indexer_ch_last_insert_timestamp_seconds{table="txs_undecodable"}`), `st_indexer_undecodable_buffered_rows` gauge | Is the decode-drift quarantine landing, or buffered in memory? | F-083 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod The F-083 FIX (force flush) is [st#2768](https://github.com/TrenchersAI/solana-terminal/pull/2768); T33 is its verification. · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T34 | `helius_rpc_requests_billed_total` (Helius admin API, already polled by `helius_credit_monitor`) | How many billed RPC requests does no lane meter (billed minus `sum(helius_rpc_calls_total)`)? | F-051 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod |
| T35 | `tee_sampler_forwarded_total{kind=mint\|router_whole}` | Does the tee sampler forward router txs whole (the partial-card risk)? | F-035 | **MERGED to dev** 2026-09-26 06:10Z ([st#2756](https://github.com/TrenchersAI/solana-terminal/pull/2756), merge `c1997a43d`; Greptile 5/5). Merged before its task CI reported: it broke dev clippy (`forward_for_mints` dead code); fix [st#2766](https://github.com/TrenchersAI/solana-terminal/pull/2766) merged 06:24Z; its task CI (run 36223000951, batch 3 + fix) GREEN: fmt, clippy -D warnings, tests. Not in prod |
| T36 | `st_indexer_cutover_total{outcome}`, `st_indexer_cutover_phase_ms{phase}`, `st_indexer_cutover_consumer_pause_ms`, `st_indexer_cutover_slot`, `st_indexer_cutover_rows_dropped_total{side}`; `last_publish_ms` in the handover record on today's path too | How long do consumers really wait on a deploy (old last publish → new first publish), and which cutover step costs it? | F-092, fix-01 PR 2c | Cutover series: **IN PR #2862** (2c-4, `feat/pr2c-4-cutover`, 2026-09-28, not merged): `st_indexer_cutover_enabled`, `st_indexer_cutover_total{outcome=transferred|aborted_no_standby|aborted_no_ack|aborted_barrier|aborted_redis|aborted_schema|old_died|new_died}` (old pod counts transferred/aborted_*/new_died, new pod old_died; aborted_schema reserved 0, F-110), `st_indexer_cutover_phase_ms{phase=ack|barrier|writer_mark|bridge_flush|transfer|wake|held_apply|first_publish}` (-1 = not reached; old: first five, new: last three), `st_indexer_cutover_slot` (N), `st_indexer_cutover_late_frames_total{side=old|new}` (T37's cutover half), `st_indexer_cutover_gate_skipped_total`, `st_indexer_cutover_card_divergence` (T38, -1 = not measured). `st_indexer_cutover_consumer_pause_ms` NOT built: the consumer freeze reuses `st_indexer_handover_freeze_ms` (the cutover stands for a handover at N stamped at the transfer). Why: which step costs the freeze, and does every deploy end `transferred`. Read (ft-1 step 3): `increase(st_indexer_cutover_total[1h])` by outcome per deploy; new pod `handover_freeze_ms` (expect ~3-6 s until F-106, target < 1 s), `phase_ms{phase="barrier"}` ~400-500 at K=1; `late_frames_total{side="new"}` ~0; `card_divergence` small; `rows_dropped_total{side="new_floor"}` = late Shadow replays only. Results: none yet. Freeze part **IN PR #2790** (2c-0, `feat/pr2c-0-measure`): `last_publish_ms` in the handover record (serde default, both directions compatible; stamped per DATA batch in `LivePublishFence`; pulse `resync` control frames and the board publisher excluded; old pod logs `publish_after_record_ms` for batches in the 1-RTT window before the release) + `st_indexer_handover_freeze_ms` = new leader's first live data publish completed after its first stream frame reached the socket (stamped at the publish, no arming window) − `last_publish_ms` (-1 unknown); log line gains `freeze_ms`. Read: the gauge on the new leader after a deploy; `freeze_ms - pause_ms` = the old drain the pause missed. **2c-5b ([#2892](https://github.com/TrenchersAI/solana-terminal/pull/2892), 2026-09-29, not merged):** `aborted_schema` is now COUNTED (the F-110 gate: standby schema identity in its beat must equal the leader's, else not offered). ALERTED (`k8s/frankfurt/monitoring/st-indexerd-cutover-alerts.yaml`, prod only, promtool-tested): `IndexerCutoverNotTransferred` (`increase(st_indexer_cutover_total{outcome!="transferred"}[15m]) > 0`, per outcome, warning), `IndexerCutoverFreezeSlow` (`handover_freeze_ms > 1000` on a pod with `cutover_phase_ms{phase="wake"} >= 0`, changed in 30m, warning) and `IndexerCutoverFreezeWorseThanHandover` (> 10000, critical, no pager), `IndexerCutoverLateFramesHigh` (`late_frames_total{side="new"}` > 100 in 30m). **F-120:** the OLD pod's counters/phases are almost never scraped before it exits (proof: `handover_total{outcome=~"released\|written"}` max 0 on all 5 old pods over 3 days), so the old pod's outcome is alerted from its log line (Loki `IndexerCutoverNotTransferredLog`, `IndexerCutoverNewLeaderDiedLog`) and old-side phases are read from logs. Dashboard: st-indexerd "Planned cutover" row. Results: none yet (flags off everywhere) **2c-5a rows, IN PR [#2894](https://github.com/TrenchersAI/solana-terminal/pull/2894)** (`feat/pr2c-5a-prelock`, 2026-09-29, not merged; F-106): `st_indexer_cutover_phase_ms{phase="post_transfer_boot"}` (new pod: adopted lock to the go-live), `st_indexer_cutover_post_transfer_step_ms{step=schema|fanout|writer|cpmm_watch|wallets|rest}` (the same span per step, -1 = not reached), `st_indexer_cutover_prep_ready` (1 = the standby built every part of the leader frame path before the lock), `st_indexer_cutover_prep_part{part=schema|holder_seed|redis|postgres|wallets|program_watch}`, `st_indexer_cutover_prep_schema_passes_total{outcome=ready|ddl_pending|failed|not_configured}`, and a new label pair `st_indexer_schema_ensure_total{outcome="skipped_fingerprint",reason="prelock"}` (st-common). All from boot. Why: prove the post-transfer path is only flip/floor/adopt/drain (design §5) and find the step that is not. Read (ft-1 step 3, new pod, per deploy): `prep_ready` 1 before the SIGTERM; `post_transfer_boot` tens of ms (the old path was seconds: T12 `leader_boot` 3.9 s on 09-27); the largest `post_transfer_step_ms` names the next lever (expect `cpmm_watch` or `rest`); `wake + post_transfer_boot + held_apply` plus the old pod's barrier ≈ `handover_freeze_ms`, target < 1,000. `prep_schema_passes_total{outcome="ddl_pending"}` > 0 = this binary carries DDL (that cutover runs the ensure after the lock; 2c-5b refuses it). Results: none yet. **F-168 rows, MERGED to dev via [#2981](https://github.com/TrenchersAI/solana-terminal/pull/2981)** (2026-10-01 15:45Z; review fixes `99658d637` pending a follow-up PR): new part label `st_indexer_cutover_prep_part{part="http_tls"}` (1 = the prep armed the shared native-tls connector, so post-transfer HTTP client builds skip the CA-bundle load) and the log line `http tls: one shared native-tls connector armed ... arm_ms=` (the one-time cost moved pre-lock). **First prod cutover result (2026-10-01 15:07:46Z, `6f9d02d15`):** `post_transfer_boot` 1,668 ms (schema 0, fanout 221, writer 532, cpmm_watch 213, wallets 687, rest 12), wake 2, held_apply 5 (1,529 held frames), first_publish 120, `handover_freeze_ms` 1,823, `handover_pause_ms` 1,678, `prep_ready` 0 (`program_watch` 0). Read with the boot-log timestamps: ~12 reqwest client builds at 70-150 ms each plus the post-lock program-watch seed (~190 ms) = most of it (F-168). **Expected after #2981:** fanout ~70-80 (the boot-seed card scan, F-169), writer ~20-30, cpmm_watch ~40-70, wallets ~60-100, rest ~12 → `post_transfer_boot` ~200-300 ms, `handover_freeze_ms` ~0.5-0.7 s; `prep_ready` 1 with `program_watch` 1 and `http_tls` 1 at the transfer; the new pod logs `venue baselines re-read after the go-live` (in dev @50624c908: 10 s after the boot; with `99658d637`: right after the first accepted filter write carrying programdata). **F-169 rows, IN PR [#2992](https://github.com/TrenchersAI/solana-terminal/pull/2992)** (`fix/f169-cpmm-watch-prelock`, 2026-10-01, CI green run 36905605327, not merged): no new series. New log lines: prep `cutover prep: CPMM watch set read at the ack (applied at the transfer) rows= skipped=` (standby, at each ack), new leader `cutover: CPMM watch set re-read after the transfer; rows persisted after the ack read applied added= rearmed=` (after the go-live); the boot-seed `quote boot seed restored seed="last_primaries"` now lands after the first live publish on a cutover. **Result of 2026-10-01 18:00:27Z (`531be67ba`):** post_transfer_boot 283 (schema 0, fanout 73, writer 0, cpmm_watch 204, wallets 4, rest 1), first_publish 137, `handover_freeze_ms` 463, pause 301, `held_frames=0` at the go-live (no frame above N arrived between the ack 26.692 and the go-live 27.381; slot advanced 27.385, first publish 27.517: that freeze was bounded by N+1 arrival). 16:01Z: 915 held frames, first_publish 336 after the go-live. Read with the logs: fanout = the boot-seed card scan (F-169); cpmm_watch = the boot task parked at the hydrate await behind the paired re-price registry walk (F-171: hydrate done 1.4 / 9 ms after `paired re-price lane started` on both cutovers). **Expected after #2992:** fanout ~3-5, cpmm_watch ~1-5, `post_transfer_boot` ~10-20; freeze ~0.2-0.3 s when frames above N are held at the go-live, never below N+1 arrival when not. Read on the next cutover: `post_transfer_step_ms`, `first_publish`, `held_frames` in `LIVE IN PLACE`, and the two new log lines (`added` normally 0). |
| T37 | `st_indexer_stream_late_frames_total{distance=0\|1\|2\|3_8\|gt8}` (socket: tx frames below the highest BlockMeta slot already seen), `st_indexer_cutover_late_frames_total{side}` | How often does a tx frame arrive after a later slot's BlockMeta, i.e. what straggler margin K must the slot-N cutover wait? | fix-01 PR 2c | Socket histogram **IN PR #2790** (2c-0): counts tx frames **at or below** the highest BlockMeta slot seen on the connection (distance 0 = after its own slot's BlockMeta; reset on every resubscribe), plus denominator `st_indexer_stream_tx_frames_total` and `st_indexer_stream_late_frame_max_distance_slots` (largest distance since start, resolves the `gt8` tail); also `st_indexer_lane_blockmeta_slot{lane}` (LaneBarrier as a gauge). `cutover_late_frames_total{side}` still PROPOSED (2c-4). Read after 24 h in prod: `sum by (distance)(increase(st_indexer_stream_late_frames_total[24h])) / scalar(increase(st_indexer_stream_tx_frames_total[24h]))`; K = 1 + largest distance whose tail share > 1e-4 (use the max-distance gauge when that is `gt8`), K = 0 only if all buckets 0 |
| T38 | `st_indexer_shadow_state` (0 off, 1 joining, 2 shadowing, 3 broken), `st_indexer_shadow_slot{kind=joined_from\|applied\|horizon\|released\|committed}`, `st_indexer_shadow_applied_lag_slots`, `st_indexer_shadow_held_{frames,bytes}`, `st_indexer_shadow_joins_total`, `st_indexer_shadow_broken_total{reason=reconnect\|hold_bound\|lagging\|failed}`, `st_indexer_shadow_heartbeat_total{outcome=published\|leading\|error}`, `st_indexer_shadow_reconcile_rows_total` (F-095 closed), `st_indexer_shadow_fallback_delta_rows` (-1 = no shadow took over), `st_indexer_shadow_parked_fills_discarded_total`, boot phase `st_indexer_boot_phase_ms{phase="shadow_teardown"}`; still PROPOSED: `st_indexer_cutover_card_divergence` (2c-4, needs N); two-pod working set at overlap (cAdvisor, no code) | Is the shadow standby healthy and bounded, how many rows did it miss (F-095) and did the fallback close, how far does its registry differ from the leader's at N, and what do two ingesting pods cost (risk #6, F-104)? | fix-01 PR 2c, F-095, F-104 | **IN PR [st#2853](https://github.com/TrenchersAI/solana-terminal/pull/2853)** (2c-3, `feat/pr2c-3-join`, base `feat/pr2c-2-shadow`, 2026-09-28; Greptile 5/5 + task CI green on `ce2bd1daf`, not merged): plain atomics in `shadow.rs` / `pending_fills.rs` rendered by `daemon_metrics`, all from boot at their off values. Only move with `ST_STANDBY_SHADOW=1`. Read on ft-1 step 2 (1 h shadow, no deploy): state 2 steady; `applied_lag_slots` <= 5 (Ready rule); `held_frames` ~300-800 (1-2 slots), never near 20,000; `broken_total` flat; `heartbeat_total{outcome="published"}` ~4/s; `reconcile_rows_total` small and flat after the first ~2 min (the parked-fill backlog at join; read every 15 s over the whole 1,500-slot key window); `st_indexer_cutover_rows_dropped_total{side="new_floor"}` = 0 (the held writer refused nothing = no ungated site); `st_indexer_shadow_suppressed_total` (T45) moving. At a deploy: `fallback_delta_rows` small; boot phase `shadow_teardown` ms. Pair with `container_memory_working_set_bytes` on both pods and the leader's T1 lag / resubscribes (F-104). **Alerted (2c-5b, #2892):** `IndexerShadowBroken` (`shadow_state == 3` on a non-leader, 1m, warning), `IndexerShadowNotJoining` (`shadow_state == 1` on a Ready non-leader, 2m, warning) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T39 | `st_indexer_lane_barrier_slot` (P), `st_indexer_progress_slot{kind=applied\|committed}`, `st_indexer_progress_last_published_ms`, `st_indexer_progress_publish_total{outcome=published\|fenced_out\|lock_vacant\|error}`, `st_indexer_writer_slot_gate_armed{bound=ceiling\|floor}`, `st_indexer_cutover_rows_dropped_total{side=old_ceiling\|new_floor}` (the T36 series, built with the gate), `st_indexer_lane_marks_dropped_total` | Do P (lane barrier) and C (durably committed through) advance steadily and close together, does the fenced `indexer:progress` write succeed on the leader only, and does the 2c writer gate stay open (and refuse nothing) until 2c-4 arms it? | fix-01 PR 2c (design §2.1, §3.3) | **IN PR #2844** (2c-1, `feat/pr2c-1-barrier`, 2026-09-28): plain atomics rendered by `daemon_metrics`, all from boot. The `indexer:progress` Redis write is OFF by default (`ST_INDEXER_PROGRESS=1` enables); the P/C gauges sample either way, so `publish_total` stays 0 until enabled. Why: 2c-3's standby joins at C and holds above P, and 2c-4 waits on P >= N + K, so both must be seen moving in prod before anything depends on them. Read (leader): `st_indexer_progress_slot{kind="applied"} - st_indexer_progress_slot{kind="committed"}` = slots applied but not yet durable (expect ~1-2, flush cadence 200 ms); `rate(st_indexer_progress_publish_total{outcome="published"}[5m])` ~2.5-5/s on the leader, 0 on a standby; any `fenced_out` outside a deploy = a bug; `time()*1000 - st_indexer_progress_last_published_ms` < 2000. Inert check: `st_indexer_writer_slot_gate_armed` = 0 and `st_indexer_cutover_rows_dropped_total` flat at 0 until 2c-4; `st_indexer_lane_marks_dropped_total` ~0 (a full writer channel). **Alerted (2c-5b, #2892):** `IndexerProgressPublishFailing` (`increase(progress_publish_total{outcome=~"fenced_out\|error"}[5m]) > 0` for 5m, warning) |
| T40 | `st_indexer_graduations_total{launchpad,target_dex,pool=named\|missing}` (first move into Migrated, counted after the commit lands); `st_indexer_graduate_first_trade_delay_seconds{launchpad}` (histogram, commit door: how SOON graduates trade again); **`st_indexer_graduate_outcome_total{launchpad,outcome=traded_1h\|dark_1h\|dark_1h_revised\|untracked}`** (each graduate judged exactly once, bounded set independent of card eviction) | Per launchpad: what share of graduates go dark? **`(dark_1h - dark_1h_revised) / (traded_1h + dark_1h)`** (judged by block time; a heal within 24h that proves a dark verdict wrong counts `dark_1h_revised`; read over a window of ≥25h or cumulative, since a revision lags its verdict by up to 24h). (Dividing the first two counters is wrong: they count different events of one graduate that can fall in different windows; Greptile on #2845.) | F-096 | IN PR [st#2845](https://github.com/TrenchersAI/solana-terminal/pull/2845) (2026-09-28; Greptile round 1 0/5 → cohort-exact T40c added; round 2 4/5 → graduation decided at the commit door under the entry guard, late first trade settles `dark_1h`; round 3 0/5 (build broke: hook in the wrong commit helper) → graduation counted only for a `handle_migration` event's commit (`migrations_in_flight`), natives and invented migrations excluded, event pool used, 15-min heal grace on the sweep; round 4 3/5 → per-call thread-local migration marker, dark verdicts revisable for 24h instead of the grace; round 5 **5/5** with 2 P2 threads → sweep settle-then-revise ordering, dark share read over ≥25h windows; round 6 **5/5, 0 open threads, task CI green** (head `a2260faea`, 2026-09-28 08:50Z); only a code-owner approval stands between it and merge). Proves dev fix #2831 once promoted · **LIVE IN PROD since 2026-09-29 17:58Z** (merged #2845 2026-09-28 15:17Z). First 12h (to 07:00Z 09-30), `graduate_outcome_total`: stonkfun traded 46 / dark 0 (F-096 fix works); pump.fun 573 / 0; meteora_dbc 1,086 / 202 (15.7% dark, likely genuine low interest, watch); bags 3 / 1; jupiter_studio 1 / 1 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T41 | `st_indexer_graduation_target_verdict_total{from,to,outcome=confirmed\|corrected}` (venue reconciler, migrated cards, landed commits only; confirmed once per card) | How often is a graduation's recorded destination wrong, and from what to what? | F-091 | IN PR [st#2845](https://github.com/TrenchersAI/solana-terminal/pull/2845) (2026-09-28) · LIVE IN PROD since 2026-09-29 17:58Z (merged #2845); first 12h (to 2026-09-30 07:00Z): confirmed damm_v2 65, pumpswap 41; **corrected damm_v2 → pumpswap 55** (DBC graduates whose market is PumpSwap), none → dlmm 2, none → raydium_clmm 2; no pump.fun v1 `raydium` correction seen yet |
| T42 | `st_indexer_trade_mc_denominator_total{venue,source=resolved\|mayhem_floor\|constant\|none,mayhem}` (per priced trade, curve + PumpSwap paths) | What share of trades price their market cap with a guessed supply? | F-087 | IN PR [st#2845](https://github.com/TrenchersAI/solana-terminal/pull/2845) (2026-09-28). Proves dev fix #2830 (`mayhem_floor` should replace `constant` for mayhem=true) · LIVE IN PROD since 2026-09-29 17:58Z (merged #2845); first 12h, pump.fun venue: mayhem=true → `mayhem_floor` 475,258, `resolved` 64,426, **`constant` 0** (F-087 fix #2830 verified); mayhem=false → `constant` 3,605,230 (correct 1B), `resolved` 321,885 · Reading 2026-09-29 ~19:15Z (pod `…twgkd`, 1h): `sum by (venue,source,mayhem) (increase(st_indexer_trade_mc_denominator_total{namespace="trenchers",venue="pump.fun"}[1h]))` → mayhem=true: `mayhem_floor` 4,462, `resolved` 64,599, **`constant` 0**; mayhem=false: `resolved` 337,196, `constant` 149,019 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T43 | `st_indexer_trade_rows_decimals_source_total{venue,lane,source}` (after each `pulse.trades` batch commit, every lane) | How many stored rows carry measured vs assumed vs unknown decimals, and which lane writes the unknowns? | F-085 | IN PR [st#2845](https://github.com/TrenchersAI/solana-terminal/pull/2845) (2026-09-28) · LIVE IN PROD since 2026-09-29 17:58Z (merged #2845); first 12h: live `mint_account` 5,198,583, `program_invariant` 1,893,222, `venue_model` 251,578 (3.4%), `unknown` 42; gap_heal `unknown` 471. The `unknown` sentinel fell from ~1.7% of rows (F-085, 7d to 09-26) to <0.01% |
| T44 | `st_indexer_decoded_program_upgrade_watched{program}` (0/1, boot) | Which decoded programs does the upgrade watcher cover? (10 of 18 today) | F-084 | IN PR [st#2845](https://github.com/TrenchersAI/solana-terminal/pull/2845) (2026-09-28) · LIVE IN PROD since 2026-09-29 17:58Z (merged #2845); static: 10 of 18 decoded programs watched (DEX venues 0), as designed to report |
| T45 | `st_indexer_shadow_suppressed_total{site=writer\|trade\|pulse\|signals\|launch\|wallet_pub\|lane_mark\|quote_price_log\|holder_meta\|unrouted_quarantine\|holder_tx_feed\|transfers\|dbc_curve_mirror\|slot_ledger}`, `st_indexer_shadow_trade_keys_pending`, `st_indexer_shadow_trade_keys_dropped_total` | Does a shadow standby (2c-3 on) really emit nothing shared, per output site, and is its trade-key hand-off to `DurableReplay` complete? | fix-01 PR 2c (design §3.2, risk 1), F-097 | **IN PR #2846** (2c-2, `feat/pr2c-2-shadow`, 2026-09-28; Greptile 5/5 + task CI green on `06f57b1a7`, not merged): plain atomics in `output_mode.rs` rendered by `daemon_metrics`, from boot. Why: 2c's first safety risk is an ungated output site in Shadow; this counts every output a Shadow call suppressed, so ft-1 step 2 (a standby shadowing for 1 h) can show it is shadowing AND that nothing leaked (paired with 0 CH rows / 0 Redis publishes from that pod). All 0 in 2c-2 (nothing stamps Shadow before 2c-3). Read: on a shadowing standby `sum by (site)(rate(st_indexer_shadow_suppressed_total[5m]))` > 0 for writer/trade/pulse; on the leader all flat at 0 (any increase on a leader = a bug); `st_indexer_shadow_trade_keys_pending` bounded (drained every standby tail); `st_indexer_shadow_trade_keys_dropped_total` > 0 = the standby must not be offered for cutover. **Alerted (2c-5b, #2892):** `IndexerShadowTradeKeysDropped` (`increase(shadow_trade_keys_dropped_total[15m]) > 0`, warning) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T46 | `st_indexer_log_truncated_events_total{venue,channel=log\|cpi}`, `st_indexer_log_truncated_lossy_txs_total{venue}` (live lane, only on transactions with `Log truncated`; `cpi` = `emit_cpi!` trade-event copies in inner instructions, `CpiTradeEvents::of`) | How many pump.fun / PumpSwap TRADES does log truncation actually lose? (`cpi - log`) | F-099 | IN PR [st#2849](https://github.com/TrenchersAI/solana-terminal/pull/2849) (2026-09-28). Round 1: task CI green (3 new tests pass), Greptile 3/5, one thread (a reverted CPI copy could read as a loss) → measured on SUCCEEDED transactions only (`meta.err.is_none()`; a failed CPI aborts the whole Solana transaction, and stream A subscribes `failed: false`); round 2 **5/5, 0 open threads, task CI green** (2026-09-28 12:35Z); awaiting code-owner approval · **LIVE IN PROD since 2026-09-29 17:58Z** (merged #2849 2026-09-28 15:18Z). First 12h: pump_fun cpi 75,622 / log 45,225 (**30,396 lost**, 9,644 lossy tx); pumpswap cpi 49,699 / log 45,032 (**4,667 lost**, 4,188 lossy tx); ≈70k trades/day. ANSWERED: F-099 raised to S2 · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** · **prod check 2026-10-23 (`1fbc17121`): cause fixed by st#3155; `log`/`cpi`/`lossy_txs` are tallied before recovery so they keep measuring the log channel's loss (24 h: 48,089 pf + 20,015 ps); zero loss is read from T77 `recovered{lane="live"} = cpi − log`, mismatch 0; prod now also emits `venue="launchlab"`** |
| T47 | `st_indexer_registry_side_map_entries{map}` (gauge, closed set: `windows`, `signals`, `holders`, `bc_pda_cache`, `pumpswap_pools`, `pumpswap_pool_orientation`, `pumpswap_pool_quote`, `canonical_ps_pool_cache`, `proven_pumpswap_pools`, `closed_mints`, `uncarded_fill_slots`, `birth_pools`, `paired_by_quote`, `estimated_launch_creators`), `st_indexer_window_tracker_points` and `st_indexer_window_tracker_capacity_points` (sum of `VecDeque` len / capacity over `windows`), `st_indexer_column_entries{column=new\|final_stretch\|migrated}`; sampled on the existing 5s counts-cache tick (off the hot path) | Which in-RAM structure grows while the card count is flat at its cap; is it tracker CAPACITY (never shrunk) or live points; how close is the unevictable paged set to `CARD_STORE_MAX`? | F-100, F-124, F-125 | **MERGED to dev 2026-09-29 19:47Z** ([st#2903](https://github.com/TrenchersAI/solana-terminal/pull/2903)); **LIVE IN PROD since 2026-09-29 20:42Z** (image `955303912`, pod `st-indexerd-76d995cf98-rrbsn`). First reading ~20:55Z (pod ~13 min old): `windows` 69,656 trackers, `window_tracker_points` 14,648,693, `window_tracker_capacity_points` 21,087,108 (capacity/points 1.44; ×32 B ≈ 675 MB capacity), `bc_pda_cache` 601,148, `pumpswap_pools` 31,638, `pumpswap_pool_orientation` 30,674, `uncarded_fill_slots` 24,813, `holders` 20,276, `signals` 3,308, columns new 321,882 / final_stretch 290 / migrated 44,152. Re-read after ≥ 24h to attribute F-100. Cadence: side maps + columns every 5s on the ingest-health tick (`len()` only, no walk); tracker points/capacity sums every 60s on that tick's `DQ_SAMPLE_EVERY_TICKS` gate (walks ~600k trackers, `windows` shard guards only, never `by_mint`). 19 series, all at 0 from boot. Task CI green (run 36591674634). **Greptile gate not yet 5/5** (review-autopilot owns the loop) · **Gap found 2026-09-29:** prod `0bd5c35d0` added a seventh never-evicted map, `cpmm_graduation_pools` (F-124), which is not in the PR's closed `map` label set · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T48 | `ws_subscribe_to_first_frame_seconds{event_type,activity}` (histogram, from the server accepting a room subscribe to the first frame of that kind sent on it), `ws_subscribe_room_activity_total{activity=producing|quiet}` (the room's state at subscribe time), `ws_subscribe_outcome_total{outcome=first_frame|ended_silent|ended_hidden,activity}` (rows the tape owed a new subscriber vs rows it could actually serve) | When a client subscribes to a mint, how long until it gets its first frame, was the room live yet, and how many already-indexed trades does that client never receive? | F-112 | **MERGED to dev 2026-09-29 06:37Z + LIVE IN PROD** ([st#2876](https://github.com/TrenchersAI/solana-terminal/pull/2876)) (2026-09-28; **Greptile 5/5, 0 open threads**, task CI green on `ece468b64` — fmt, clippy -D warnings, 894 tests 0 failed, 10 T48 tests confirmed executed; awaiting code-owner approval). Review rounds hardened it: first frames count only when they ENTER the outbound channel (`SendOutcome.queued`), a parked frame is credited by the drain that sends it and never if it parked before the current subscribe, activity is stamped only by DATA frames (`room_status`/`room_refresh` do not make a room `producing`), the outcome's `activity` asks whether the room published DURING the subscription (not at subscribe), and a hidden tab settles `ended_hidden` unless it also missed a frame while visible. Built as `ws_subscribe_*` (the crate prefix is `ws_`, not `st_ws_`), and BOTH families carry `activity` so `{outcome="ended_silent",activity="producing"}` isolates a real delivery fault from a quiet token. Why: the rt-canary proves rows are lost ONLY in the first ~15-45 s after a subscribe (F-112), but the canary can only see it for its own 4 rotating mints. These three make the same loss visible for every real user's token-page open, and separate the two candidate causes - room not live yet (`state=warming|absent`) vs live room that does not backfill (`state=live` with `result=gap`). Read: p99 of the histogram, and `gap / (served + gap)` per event_type | **RESULT 2026-10-02 (prod, cumulative): F-112 cause 1 CONFIRMED, cause 2 REFUTED.** Time to first `room_bar` (the candle frame) after an accepted subscribe: room already live **p50 0.22 s**, room `quiet` at subscribe **p50 22.5 s / p99 44.7 s** — the canary's 15-45 s band, reproduced on real user traffic. `ws_subscribe_outcome_total`: `{producing,ended_silent}` = **0** of 371 (no live room ever withheld everything from a subscriber), `{quiet,ended_silent}` = 13, `{producing,ended_hidden}` = 38. So the opening gap is the room NOT BEING LIVE when the user arrives, not a live room failing to deliver. CAVEAT: `producing` is stamped by ANY data frame, so the `{producing}` p99 of 120 s (top bucket, saturated) can be a room emitting trades but no fresh bar — not necessarily a fault; needs a per-kind activity stamp to separate. **24 h window 2026-10-02:** `{room_bar}` p50 producing 0.26 s / quiet 9.4 s; outcomes producing/first_frame 813, producing/ended_silent **0**, producing/ended_hidden 63, quiet/ended_silent 26. These are gates G1-G3 of `live-terminal-reliability-plan.md`; W4.2 (per-kind activity stamp) PROPOSED so G3 reads as a fault rate.
| T49 | ws: third `activity` value **`never`** on T48 (this pod never saw a frame for the mint since boot; the `room_last_frame_ms` map already knows) · indexer: `rt_viewer_open_total{room=existing\|created\|refused}` at `open_viewed_room` and `rt_viewer_room_first_publish_seconds` (viewer-created room → its first published frame) | Of the cold opens, how many had NO room vs an idle room, and how long does a room created for a viewer stay empty? | F-112, G1 | **PROPOSED** (G1.0, `w1-g1-design.md`, 2026-10-02). Why: `quiet` conflates idle tokens (benign) with no-room opens (F1b) and created-at-open rooms; the fix differs per population, so the split must be measured before anything is built |
| T49 | `st_indexer_readopted_card_outcome_total{lane,outcome=repaired_1h\|still_thin_1h\|evicted_before_1h\|live_only_1h\|untracked}` (lane = `readopted` entries of `DECISION_LANES`: `pumpswap`), `st_indexer_readopted_history_rebuild_total{outcome=requested\|done\|deadline\|failed\|not_requested}` | still_thin_1h | evicted_before_1h}` (each re-adopted card judged once, 1h after adoption: `repaired` = counters raised by any rebuild; `still_thin` = `tx_count` still below 10; lanes closed set), `st_indexer_readopted_history_rebuild_total{outcome=requested | done | deadline | failed | not_requested}` | How many re-adopted cards get their market history back, and how fast; does the ClickHouse rebuild ever run for them? | F-122 | **IN PR [st#2915](https://github.com/TrenchersAI/solana-terminal/pull/2915)** (2026-09-30, `feat/t49-t51-registry-telemetry` `4f53dc779`; task CI green run 36630374666, 11 new tests ran; GREPTILE_SKIP=1, review-autopilot owns Greptile). Each PumpSwap re-adoption enters a pending set (cap 20k, over cap = `untracked`), judged once ≥ 1h later on the 60s card-quality gate: no card or a different card (`detected_at` changed) = `evicted_before_1h`; a `set_cumulative_counters` raise since adoption = `repaired_1h`; else `tx_count` < 10 = `still_thin_1h`; else `live_only_1h` (added so outcomes partition). Rebuild series: `requested` = rebuild run started for a pending mint (per run); `done\|deadline\|failed` = that run's end (T30 meanings); `not_requested` = judged with no run in its hour. All 0 from boot. · 2026-09-29: Greptile round 1 (2×P1 T49 early-settle `not_requested` + rebuild/verdict race, 1×P2 T51 poisoned-lock partial census) fixed by review-autopilot `628a4d9fa` (reviewed: raise marked under the card's entry guard, judge reads the card and takes the entry under the same shard guard, early settle via `settle(&prev, None)`, census returns `None` and the daemon keeps the last gauges); **Greptile 5/5, 0 unresolved; task CI green on `628a4d9fa` (run 36638486584: fmt + clippy, tests)**; PR labelled `autopilot-off` (owned by the redesign session) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T50 | `st_indexer_commit_stale_price_total{writer=recompute\|window_flush\|metadata\|supply\|reconciler\|trade\|other}` | window_flush | metadata | supply | reconciler | other}` (at `commit_card_inner`: the stored card's anchor was AHEAD of the clone (`keep_anchor`) and the price group was NOT kept, so the clone's older price landed beside the newer anchor) | Does the clone-mutate-commit race rewind a card's price/reserves in prod, how often, and from which writer? | F-126 | **IN PR [st#2915](https://github.com/TrenchersAI/solana-terminal/pull/2915)** (2026-09-30, same PR/CI). Counted in `commit_card_inner` under the entry guard: `keep_anchor && !keep_price_group && stored.price_sol != clone.price_sol`. Writer from a thread-local `WriterScope` set at the top of each writer (trade = `handle_trade`, `handle_pumpswap_trade_counted`; recompute = `recompute_all_cards`, `recompute_fields`; window_flush = `flush_window_vols`, `decay_quiet_windows`; metadata = `handle_metadata`; supply = `set_dex_real_supply`; reconciler = `set_active_dex*`, `handle_reconciled_*`, `restamp_holders_live`; other = unscoped). Known edge: a CREATE rebuild over an anchored stored card with price 0 (or another source) also matches: a card gaining a price, not a rewind. · 2026-09-29: Greptile round 1 (2×P1 T49 early-settle `not_requested` + rebuild/verdict race, 1×P2 T51 poisoned-lock partial census) fixed by review-autopilot `628a4d9fa` (reviewed: raise marked under the card's entry guard, judge reads the card and takes the entry under the same shard guard, early settle via `settle(&prev, None)`, census returns `None` and the daemon keeps the last gauges); **Greptile 5/5, 0 unresolved; task CI green on `628a4d9fa` (run 36638486584: fmt + clippy, tests)**; PR labelled `autopilot-off` (owned by the redesign session) · **LIVE IN PROD, read 2026-10-03 (prod re-verification, `200010ba4`)** |
| T51 | `st_indexer_column_index_entries{column=new\|final_stretch\|migrated,state=ok\|stale_key\|wrong_phase\|missing_card}` (gauge), `st_indexer_column_distinct_mints{column}` (gauge) | wrong_phase\ | missing_card\ | stale_key}` (gauge; a slow walk every 5 min of each column index: `ok` = card present, in that column's phase, and its current sort value equals the key; `stale_key` = right phase, key ≠ current value; `wrong_phase`; `missing_card`), plus `st_indexer_column_distinct_mints{column}` | How many column entries are ghosts, per column, and does the count grow with pod age? | F-145 | **IN PR [st#2915](https://github.com/TrenchersAI/solana-terminal/pull/2915)** (2026-09-30, same PR/CI). Census every 5 min (60th ingest-health tick) on `spawn_blocking`, one walk in flight; chunks of 4,096 `(key, mint)` copied under the index read guard, guard dropped before any `by_mint` read. `stale_key` compares `created_at` s / `bonding_curve_pct` / `migrated_at` s (a Migrated card with no `migrated_at` = `stale_key`). Distinct mints by 64-bit hash. 0 until the first census ~5 min after boot. A sample: an entry moved between chunks can be double-counted or missed. · 2026-09-29: Greptile round 1 (2×P1 T49 early-settle `not_requested` + rebuild/verdict race, 1×P2 T51 poisoned-lock partial census) fixed by review-autopilot `628a4d9fa` (reviewed: raise marked under the card's entry guard, judge reads the card and takes the entry under the same shard guard, early settle via `settle(&prev, None)`, census returns `None` and the daemon keeps the last gauges); **Greptile 5/5, 0 unresolved; task CI green on `628a4d9fa` (run 36638486584: fmt + clippy, tests)**; PR labelled `autopilot-off` (owned by the redesign session) |
| T52 | `st_indexer_writer_channel_depth` (gauge, sampled each writer tick: rows waiting in the bounded producer → ClickHouse-writer channel, capacity 100,000), `st_indexer_writer_send_dropped_total{event=trade\|create\|graduate\|other,producer=live\|seven_day_backfill\|other}` (a `try_send` that returned `Full`/`Closed` at any of the 28 sites that discard it today) | Is the writer channel ever full, and which rows does it silently drop? | F-156 | **PROPOSED** 2026-09-30 (Phase 4; not built) |
| T53 | `st_indexer_trade_block_time_source_total{source=event_clock\|slot_clock\|estimate\|wall_clock\|unguarded}` (every live trade row handed to the writer, by how its `block_time` was known: the venue event's own chain clock (PumpSwap, pump.fun curve); the slot's exact time from the per-slot clock store (Clock sysvar frame, a pump event of the slot, or BlockMeta); the interpolated estimate because no exact source had reached the store; `minimal_filters` wall clock; outside the live tx guard), `st_indexer_slot_clock_checks_total{verdict=match\|mismatch\|no_clock}` (per BlockMeta: the Clock sysvar time recorded for that slot vs its block time), `st_indexer_trade_block_time_estimate_slots_total{estimate=early\|exact\|late}` (slots where a row went out on the estimate, judged at BlockMeta; `early` = the F-176 defect still reaching rows), `st_indexer_slot_clock_frames_total` | Does the Clock sysvar frame reach us before a slot's trades (no wait needed), does it equal the block time, and how many rows still go out on an estimate? | F-176 | IN PR [st#3037](https://github.com/TrenchersAI/solana-terminal/pull/3037) → dev (redesigned 2026-10-03: Clock-sysvar slot clock, NO hold; the earlier hold-time metrics `_hold_seconds` / `_held_rows` / `estimate_total` were removed before merge). Acceptance in prod: `estimate` ≈ 0, `mismatch` = 0, `no_clock` ≈ 0, and the TRE-5771 two-lane query reads `other_early = 0` |
| T74 | ClickHouse `query_log` attribution for the counter-rebuild timeouts: `SELECT extract(query, 'mint = \'([1-9A-HJ-NP-Za-km-z]+)\'') AS mint, count() FROM system.query_log WHERE exception_code = 159 AND event_time > now() - INTERVAL 1 DAY GROUP BY mint`, joined to the F-147 stale-counter mint list; plus `log_queries=1` / `log_comment` on the writer session that produced the 9,134 `CANNOT_PARSE_INPUT_ASSERTION_FAILED` errors (OQ-S3) | Which mints never get their counters rebuilt, and which session writes unparsable SQL | F-179, F-147, OQ-S3 | PROPOSED 2026-10-03 · **ANSWERED for OQ-S3 (round 2):** writer = `candle_backfill.rs:2024` ledger INSERT, benign (F-219); the per-mint attribution half for F-179/F-147 stays PROPOSED |
| T54 | Render every lazily-registered alert metric at zero from boot (TELEMETRY rule 2): `helius_rpc_429_total`, `bot_buy_blocking_ungrounded_fallback_total`, `st_api_order_fact_steps_total`; CI check that every metric named in `monitoring-alerts.yaml` exists in `/metrics` of the service that owns it | Which alert rules are inert because their series never exists | F-180, OQ-S4 | PROPOSED 2026-10-03 (check + code) · **BUILT 2026-10-23 st#3882 → MERGED dev f0fc782e4e 2026-10-24 13:12Z (not yet in main; prod rules still old names at 13:3xZ)**: check = `scripts/ci/alert-metrics-exist.py` in ci.yml python job (snapshot `scripts/ci/prometheus-names.prod.txt` 6,884 names 14:01Z + recording-rule names + crates/ literals + `scripts/ci/alert-metrics-known-absent.txt`); first reading on the dev rule file BEFORE the rename: FAIL 4 (`otelcol_exporter_sent_spans_total`, `otelcol_receiver_accepted_spans_total`, `otelcol_receiver_refused_spans_total`, `__name__=~otelcol_exporter_(send\|enqueue)_failed_spans_total`), LAZY 18, KNOWN 5; AFTER: FAIL 0, LAZY 18, KNOWN 5. Lazy-at-zero part NOT built (design note on TRE-5791: 18 names across st-common/st-solana callers, st-botd, st-api, st-api/mcp, st-labd, st-support) |
| T55 | check: Helius plan terms (hard cap vs overage, overage price) recorded in `architect/`; `helius_credits_used` vs `helius_credits_limit` already live | Does ingest stop at 100% or does the bill grow | F-178, OQ-S5 | PROPOSED 2026-10-03 (hand step: Helius account) |
| T56 | check: Tempo `TRACE_TOO_LARGE` log line already names the trace id; look it up (TraceQL `{ }` by id) to find the producing service/span name; then `otelcol` `span` limits per trace | Which producer emits 100 MB+ traces | F-181, OQ-S6 | PROPOSED 2026-10-03 |
| T57 | check: read-only job comparing live `redis-cli CONFIG GET maxmemory` with `k8s/frankfurt/data/redis.yaml` args (and the same for the other excluded StatefulSets in `k8s-drift-check.yml`), reported in the drift gate | Does the live config match what a restart will load | F-177, F-186 | PROPOSED 2026-10-03 |
| T58 | `bot_facts_emitted_total{type}` incremented at the engine BEFORE the broadcast send (`crates/st-botd/src/events.rs`, next to the `event_tx` send), compared with `bot_events_by_type_total{type}` (post-lag); plus `ws_user_resync_total` per connection | Are facts (trade opened/closed, error) among the ~26 M/day dropped events, or only ticks | F-189, OQ-S1 | PROPOSED 2026-10-03 |
| T59 | `reason` label on `/bots/{id}/start` 4xx refusals (`st_api_bot_start_refused_total{reason}`), or the 422 body in the audit row | Why 4 of 5 bot starts are refused | OQ-S2 | PROPOSED 2026-10-03 · **narrowed (round 2):** the 422s are fully explained by `bots_create_rejected_total{reason="start_incomplete_config"}` (existing); only the 19/day 400s lack a reason split |
| T60 | `privy_wallet_mapping_miss_total{pod}` next to `lookup()` (`crates/st-signing/src/privy.rs:1035`), and a `stage=wallet_lookup` on the `trade:fail` PostHog event for this path | Per-pod map misses vs pod start; whether a DB fallback would have saved the trade | F-192 | PROPOSED 2026-10-03 |
| T61 | Tuner runner logs the provider 400 body (rate-limited) and exports `bot_tuners_due_unrun` (gauge: enabled & `trades_since_last_run >= trades_per_run` & no run in 24 h); alert on it > 0 for 6 h | Why tuner turns fail `bad_request`; how many due reviews never run | F-193 | PROPOSED 2026-10-03 |
| T62 | check: for 5 PumpSwap pools with `virtual_sol_reserves = 0` on every row, `getTransaction` of one sell each; compare `quote_amount_out` to `S·ΔT/(T+ΔT)` vs `(S+V)·ΔT/(T+ΔT)` (V from the pool account's tail) | Are the 232 all-zero-V pools really V-less, or low by V/S everywhere | OQ-S9, F-196 | PROPOSED 2026-10-03 · **ANSWERED (round 2): RETIRED** — 3/3 all-zero-V pools reproduce the chain with plain constant product; pool account V = 0. No metric needed |
| T63 | st-botd `tx-cost resolver: attempts settled` log line's `charged_lamports` (expect > 0) and a counter `bot_tx_cost_settled_total{outcome=charged|free|none_past_cutoff}` | Why landed-failed attempts settle at cost 0 | F-203 | PROPOSED 2026-10-03 · **ANSWERED (round 2): RETIRED** — cause is sign loss at `client.rs:929` (`.abs()`) vs `< 0` at `tx_cost_resolver.rs:71`; Loki shows `charged_lamports=0` on 100/100 settle lines. Fix is code, not measurement |
| T64 | query: per-user paper pool (`PAPER_POOL_TERMS_SQL`, `repo_bots.rs:1909-1918`) vs seed + credits + Σ pnl − Σ fees; count of bots with `allocated_lamports < 0` | Is the paper pool inflated by negative allocations | OQ-S12 | PROPOSED 2026-10-03 |
| T65 | `st_indexer_active_mints_without_card{bucket=lt20|ge20}` (hourly: mints with a trade in 24 h and no `token_card` row, split by trades/7 d ≥ 20) | How many traded tokens have no card | F-213, F-132 | PROPOSED 2026-10-03 |
| T66 | `holder_snapshot_dev_gt_top10_total{source}` (rate of snapshots with dev% > top10%) | Is dev% the LP share on DAMM v2 natives | OQ-S13, F-212 | PROPOSED 2026-10-03 |
| T67 | sum-vs-supply invariant on `holder_book_meta.complete = 1` books: `holder_book_sum_over_supply_total{band=1.01|1.10|1.50}` + demote-to-incomplete counter | How many complete books are impossible | F-211, F-123 | PROPOSED 2026-10-03 |
| T68 | `holder_snapshot_served_age_seconds` (histogram, age of the row `newest_row_sql` serves) and `holder_snapshot_served_stale_total{source}` (> 24 h) | How stale is the holder data users see | F-210 | PROPOSED 2026-10-03 · **mechanism corrected (round 2):** the first snapshot is right at write time; what is missing is any refresh afterwards, so the served-age histogram is the right measurement |
| T69 | `st_indexer_candle_bridged_total{surface, cause=basis_change|gap|unvetted_v}` (label the existing counter by cause) | Why 3% of adjacent 1m opens are rewritten | F-199, F-196 | PROPOSED 2026-10-03 |
| T70 | `st_indexer_pumpswap_fill_not_applied_total{reason=unrouted|cardless|empty_reserve|stale_dust|dust|commit_refused|stale_price_commit}` on every NOT_APPLIED / `counted: false` exit of `handle_pumpswap_trade_outcome` (`registry/mod.rs:18306-18951`), plus `decode_funnel_total{venue="pumpswap", ordinal=1|2|3plus}` per fill ordinal within a transaction | Which exit drops the 3rd+ bundle fill and the ~3% of real single fills; splits the 5.9 M/day Registry → Stored gap | F-216, F-217, F-045, OQ-S17 | **LIVE IN PROD** via st#3401 (merged dev 2026-10-12, main 2026-10-13 st#3449); label set as emitted: `reason=unrouted|cardless|empty_reserve|stale_dust|dust|commit_refused` (no `stale_price_commit`, no `ordinal` label); first prod reading 2026-10-23 in Results (batch 02) |
| T71 | `st_indexer_pumpswap_deferred_route_check_total{outcome=hit|miss}` inside `park(|| mint_for_pool(pool).is_some(), …)` and a WARN sample (pool, mint, age) when a parked pool becomes routed without a replay; `deferred_dropped_total{reason="pool_cap"}` per pool bucket | Why 1.09 M parked fills produced 7 replays | F-218 | PROPOSED 2026-10-03 |
| T72 | check: FE label of the `portfolio_snapshots` series (`src/components/portfolio/*`) vs what `value_positions` sums; `portfolio_snapshot_zero_total{reason=no_positions|unpriced}` | Is the $0 snapshot series shown as 'portfolio value' to SOL-only holders | OQ-S23 | PROPOSED 2026-10-03 |
| T73 | `rakeback_claims_inflight_age_seconds` (gauge: oldest pending/sent claim) + alert > 10 min; `rakeback_float_lamports` vs max claimable (alert float < max) | Stuck claims and float depletion before users hit them | F-220, F-221 | PROPOSED 2026-10-03 |
| T75 | `st_indexer_window_decay_due_cards` (gauge: due-set size), `st_indexer_window_decay_oldest_due_age_seconds` (gauge), `st_indexer_window_decay_repaints_total`, and `st_indexer_served_window_stale_total{window=5m|1h}` (served card whose newest trade is older than the window yet the window is non-zero) | Is the decay sweep starved; how long do idle cards serve frozen windows | F-226, F-155 | PROPOSED 2026-10-03 |
| T76 | `st_indexer_card_counter_invariant_violations_total{kind=tx_ne_buys_plus_sells|counted_gt_displayed|window_gt_lifetime}` at the card commit door | Where displayed lifetime counters lose increments | F-228, F-127 | PROPOSED 2026-10-03 |
| T77 | `st_indexer_truncated_trades_recovered_total{venue=pump_fun\|pumpswap,lane=live\|gap_heal\|chain_catchup\|trade_backfill\|truncation_refill}`, `st_indexer_truncated_recovery_mismatch_total{venue,lane}` (same label set), gauge `st_indexer_truncation_recovery_from_slot` (defined `crates/st-indexer-parsers/src/parsers/cpi_recovery.rs:731-760`, `st-common/src/metrics.rs:11047`) | How many log-cut pump.fun / PumpSwap trades the `emit_cpi!` recovery put back, per lane, and how many transactions it refused to complete (log events did not align with the CPI copies, or a short JSON instruction walk). For `lane="live"`, T46 `cpi − log − recovered` should stay ~0 | F-099 | Built by CH program issue 2 X9, PR [st#3155](https://github.com/TrenchersAI/solana-terminal/pull/3155) (merged 2026-10-08 22:35Z, Greptile 5/5), live from cutover slot 454906857 (~2026-10-09 15:20Z). Not previously in this ledger; recorded 2026-10-23 by batch 01 (session 9c49bbbb) · **LIVE IN PROD, read 2026-10-23 (`1fbc17121`)** |
| T78 | alert `ClickHouseDiskFull14d` (`k8s/frankfurt/monitoring/monitoring-alerts.yaml`, group `trenchers.clickhouse`): `(kubelet_volume_stats_available_bytes{namespace="trenchers",persistentvolumeclaim=~"clickhouse-data-.*"} / clamp_min(-deriv(kubelet_volume_stats_available_bytes{...}[7d])*86400, 1)) < 14 and (available/capacity < 0.35)`, for 1h, severity warning, namespace trenchers; value = days to full | Will the ClickHouse data PVC be full within 14 days at its 7-day slope (while already under 35 % free)? | F-182 | PR [st#3872](https://github.com/TrenchersAI/solana-terminal/pull/3872) open → dev 2026-10-23 (Greptile 5/5, promtool green); unit test `k8s/frankfurt/monitoring/tests/clickhouse_disk_forecast_alerts_test.yaml`; live expr value 8.44 d at 14:05Z, so it fires on apply. Prod apply of the PrometheusRule is a hand step (reconcile, never raw-apply) |
| T78 | alert `HeliusStreamABlockMetaOnly` (trenchers.pager.symptoms; critical, tier app, pager call, for 0s; per pod: `increase(st_indexer_blockmeta_frames_total[3m]) > 0` and `st_indexer_blockmeta_frames_total offset 3m > 0` and `sum(increase(st_stream_a_venue_tx_total[3m])) == 0`, zero fallback only while the pod has no venue sample in the window). No new series: reads T5 `st_indexer_blockmeta_frames_total` and `st_stream_a_venue_tx_total{venue}` | Does stream A carry BlockMeta while not one venue transaction arrives (bad filter write / provider serving BlockMeta alone), within ~3m? | F-063, F-016 | LIVE in prod 2026-10-24 ~13:20Z (hand apply, generation 110; rules API 13:25Z health ok, inactive, 0 fires); merged to dev 13:08:50Z via [st#3876](https://github.com/TrenchersAI/solana-terminal/pull/3876) (6f1b43d96; promtool green; hosted Greptile check passed, agent read 5/5; lint red on dev-wide rustfmt drift); manifest apply to prod by hand. Prod backtest 7d, 22 pods, 20,079 eligible 30s steps: 0 fires; 24h minima per 3m: 222 BlockMeta frames vs 17,557 venue tx |

---

## Batch 1: source-layer telemetry

**Branch:** `feat/source-telemetry` off `origin/dev` (`ec2dc8c55`, 2026-09-24), commit `19b5d4b79`.
**PR:** [st#2706](https://github.com/TrenchersAI/solana-terminal/pull/2706) (into `dev`, awaiting Greptile + code-owner review) · CI green (run 35974350482) · **Compiled by:** task CI topic `source-telemetry` (`scripts/ci/task-ci.sh status source-telemetry`;
`clean source-telemetry` after merge) · **Deployed:** _not yet_ (dev → staging soak → main → prod is Anand's call)

Contents: T1, T2, T4, T5, T9, T10, T11. 8 files, +713 lines, measurement only.

### As built

| ID | Where in code (solana-terminal, branch above) | Design notes |
|---|---|---|
| T1 | Queue wait: dev's `stream_latency::QueueWaitRecorder` (#2698), `LaneItem.enqueued` stamped per copy in `RouterSink::deliver`, observed at worker dequeue and in `drain_backlog`. `observe_blockmeta_at_socket` (#2706) for block delivery lag | Delivery lag uses 1s-resolution `block_time`: never read it below ~1s |
| T2 | `laser.rs`: `note_handler_call` feeds per-lane atomics; rendered in `daemon_metrics.rs` | Global busy/updates kept for existing dashboards |
| T4 | `laser.rs`: `SLOW_HANDLER` = 50ms, `UpdateProbe` captured before the handler takes the update (no allocation), WARN at most 1/s | Log has lane, kind, slot, signature |
| T5 | `laser.rs`: `observe_blockmeta_at_socket` in socket order; `LAST_SOCKET_BLOCKMETA_SLOT` reset on every (re)subscribe; `note_filter_update_written` stamps the last write | Designed as "ms since last filter write" histograms, not a window label: with a write every ~2s a window label would put almost every frame in one bucket |
| T9 | `persistence/clickhouse.rs`: `duplicate_lane_pairs` (same rule as `retain_first_keys`, unit-tested to drop the same rows), recorded after the ack next to `record_trade_batch_duplicate_keys`; sampled WARN at most 1/min | `live`>`live` is the pair that means users/bots saw a fill twice · **Result 2026-09-30** (pod `…vvljl`, 6.65h): only `within_batch live>live` = 244 (~37/h). **Its stated meaning is wrong (F-154):** 3 of 3 sampled `live>live` keys were two DIFFERENT fills sharing a key across venue bands (F-153), not one fill applied twice. Re-read after slot 452,000,000 (band cutover): a residual `live>live` then is the real F-039 signal · **Read 2026-10-23 14:00Z (`1fbc17121`, batch 03)**: 24 h live>live 0, committed>live 0, committed>gap_heal 2,542, live>gap_heal 458; 7 d live>live 106 == fork re-inclusions within_batch 106 (one 10-22 event). Reading rule confirmed: `live>live` since the gate (10-08) = fork re-inclusions let through by a fail-open gate release, except real stream redeliveries (10-13 19Z: 84, matched by `st_indexer_card_counters_duplicates_suppressed_total` 4,124 and `st_indexer_stream_late_frames_total` 13,310); read it next to `st_indexer_trade_fork_reinclusions_total{scope}` and `st_indexer_trade_key_door_fork_total{kept}` (3,108 undecided / 0 canonical / 0 abandoned in 7 d) |
| T10 | `tee/server.rs`: `channel_full` (previously silent) and `lagged`; `tee/client.rs`: gap frames + source restarts, labelled by endpoint | Prometheus does scrape staging (kube-prometheus, staging series carry `__tmp_keep_staging="1"`; corrected 2026-10-23). For a SAMPLED sink (`;sample_bps<10000`) the client suppresses forward-jump counting (`client.rs:264`, `&& !sampled`) because the server's `seq` is source-wide, so `tee_sink_seq_gap_frames_total` reads 0 regardless of loss; the source-side `tee_frames_dropped_total{consumer}` is the complete loss reading (server has exactly two drop paths, `server.rs:198` channel_full and `:202` lagged). `tee_sink_source_restarts_total` still counts seq resets under sampling (OQ-S31) |
| T11 | `laser.rs` select loop success arm + `note_filter_update_write_failed`; `holder_stream.rs` stream B | Failure path reuses the existing hook, so the source-scan test still holds |

Tests added: `should_count_only_the_slots_strictly_between_consecutive_block_metas`,
`should_probe_kind_and_slot_before_the_handler_takes_the_update` (laser.rs),
`should_classify_each_dropped_duplicate_by_kept_and_dropped_lane` (clickhouse.rs).

## T3: registry fill order (own PR, built 2026-09-24)

**Branch:** `feat/registry-order-telemetry` off `origin/dev` (`ec2dc8c55`), commit `8ac00efd8`, 4 files, +233.
**PR:** [st#2707](https://github.com/TrenchersAI/solana-terminal/pull/2707) into `dev` (awaiting Greptile + code-owner review) · CI green (run 35975640640) · task CI topic `registry-order-telemetry` (clean after merge).

**As built.** The registry already runs a slot-order check on both fill paths (curve: `newer`; PumpSwap:
`reprice_ok`). `note_fill_order` (`registry/mod.rs`, next to `update_with_trade`) is called with that verdict and
the card's slot BEFORE the fill; it never changes the verdict. The lane worker sets a thread-local
`(lane, route)` around its synchronous handler call (`laser::enter_apply_context`, cleared by a Drop guard), so
the registry knows whether a live lane applied the fill and how the router classified the carrying tx; healers read
as `non_live`. Fill counters are pre-resolved handles (one atomic add per fill). Test:
`should_expose_the_lane_apply_context_only_inside_the_call`, `should_count_an_out_of_order_fill_without_changing_the_verdict`.

**Reading it:**
```promql
# live out-of-order rate per path and route (per 1M live fills)
1e6 * sum by (path, route) (increase(st_indexer_registry_out_of_order_fills_total{namespace="trenchers",source="live"}[24h]))
  / ignoring(route) group_left sum by (path) (increase(st_indexer_registry_fills_total{namespace="trenchers",source="live"}[24h]))
```
- ~0 live → the hole is theoretical; F-020 can close.
- nonzero and mostly `multi_mint` → the router's lane-0 pinning causes it; check user-visible effect (tape frame
  order, bot signals) in Phases 3/5.
- nonzero `single_mint` → something other than the router reorders (deferral queue, catch-up racing live).

## Batch 2: source-layer telemetry (T6, T7, T13, T14, T15, T16)

**Branch:** `feat/source-telemetry-2`, stacked on `feat/source-telemetry` (st#2706), 2026-09-25.
**PR:** [st#2737](https://github.com/TrenchersAI/solana-terminal/pull/2737) (base `feat/source-telemetry`; retargets to `dev`
when #2706 merges) · **Compiled by:** task CI topic `telemetry-batch-2` (`scripts/ci/task-ci.sh status telemetry-batch-2`;
`clean telemetry-batch-2` after merge) · **Deployed:** _not yet_ (dev → staging soak → main → prod is Anand's call)

Measurement only. Every family below is at zero from boot (daemon boot block, leader AND standby) unless marked
"first use". Doc sections: `docs/architecture/st-indexerd.md` "Source-layer telemetry, batch 2" and
`docs/architecture/st-common.md` "Source-layer telemetry, batch 2".

### As built

| ID | Metric(s) as built | Where (branch above) | Per-frame cost | At zero from boot? |
|---|---|---|---|---|
| T6 | `st_indexer_parser_calls_total{parser,outcome=matched\|empty}`, 17 parsers | `st-indexerd.rs` `make_stream_a_handler`, one `parser_calls.note(..)` after each parser call; handles in `st_common::metrics::ParserCallCounters`, resolved once per handler instance | one atomic add per parser call (17 per tx) | yes |
| T7 | `st_indexer_phantom_skipped_slot_rows` (gauge, -1 = no window yet), `st_indexer_phantom_skipped_slot_rows_total`, `st_indexer_phantom_audit_skipped_slots_total`, `st_indexer_phantom_audit_slots_total`, `st_indexer_phantom_audit_windows_total{outcome=ok\|rpc_failed\|ch_failed}` + INFO `phantom audit: stored trades in slots the chain skipped (T7)` (≤1/min) | `consistency_jobs.rs` `PhantomAudit::maybe_run`, inside J8's minute loop (no new task), leader only; flag `ST_PHANTOM_AUDIT` (default ON) | none on the hot path; hourly: 1 `getBlocks` call (2 at most when catching up) (`helius_rpc_calls_total{lane="phantom_audit"}`) + 1 bounded CH read | yes |
| T13 | `st_indexer_heal_rows_already_in_table_total{lane,filter=boot_band\|committed\|old_partition}`, `st_indexer_heal_rows_unjudged_total{lane,reason=before_first_flush\|probe_failed\|filter_off}`; `lane` = the 10 `WriteLane` labels | `persistence/clickhouse.rs`: `note_rows_already_in_table` in the three existing probes; unjudged tallied in `TradeBatchState::flush` (recorded only when the insert commits) and at the old-partition lane's seal | none per frame; one pass over the batch per flush | yes (all 10 × 3 + 10 × 3 cells) |
| T14 | `st_indexer_stream_recv_busy_seconds_total{stream=a\|b}` | `laser.rs` `run_stream_once` (only behind the live `RouterSink`), blocked time taken out in `RouterSink::send_lane`; `holder_stream.rs` stream-B connection task | two `Instant::now()` + two relaxed atomics per frame | yes (static atomics) |
| T15 | `tee_sink_connects_total{source,outcome=connected\|connect_failed\|subscribe_failed\|stream_error\|stream_closed}`, `tee_sink_disconnects_total{consumer,cause=client_gone\|channel_closed\|shutdown\|refused_standby}` | `tee/client.rs` reconnect loop; `tee/server.rs` drain task end (+ a stopping flag `serve` sets when its shutdown future resolves) | none per frame (per connection / disconnect) | first use: per endpoint when a tee client starts; per consumer when it subscribes |
| T16 | `st_indexer_board_loop_iterations_total{wake=interval\|shutdown_signal\|shutdown_sender_dropped}`; `st_indexer_tokio_runtime_{workers,alive_tasks,global_queue_depth}{runtime=ingest\|read\|board}`, `st_indexer_tokio_worker_{busy_seconds,park}_total{runtime,worker}`; the `event loop lag` WARN now carries `global_queue_depth` and `alive_tasks` | `board_publisher.rs` `run_loop` select; `daemon_metrics.rs` `render_runtime_metrics` at scrape time from handles registered in `runtime.rs` | one atomic add per board loop pass; runtime metrics cost nothing between scrapes | wakes: yes. Runtime series: first use per runtime (`ingest` at process start; `read`, `board` when built) |

Tests added: `should_label_every_parser_in_handler_order`, `should_count_a_parser_call_in_exactly_one_outcome_cell`,
`should_move_the_phantom_gauge_only_on_a_judged_window` (st-common); `should_place_the_phantom_window_below_the_settled_tip`,
`should_judge_skipped_slots_only_up_to_the_newest_returned_block`,
`should_bound_the_phantom_count_to_recent_partitions_and_the_skipped_slots`, `should_arm_the_phantom_audit_by_default`
(consistency_jobs); `should_count_rows_already_in_table_by_producer_lane`, `should_index_every_write_lane_by_its_position`
(clickhouse); `should_take_queue_backpressure_out_of_the_recv_busy_time`, `should_measure_recv_busy_only_behind_the_router`
(laser); `should_count_a_consumer_that_hung_up_as_client_gone` (tee server);
`should_render_the_stable_runtime_metrics_per_registered_runtime` (daemon_metrics).

### T6 · parser calls (F-022)

**Why we built it.** The stream-A handler runs all 17 venue parsers on every delivered transaction, and parsers do
not early-exit when their program is absent (F-022). Handler busy was 0.36 cores for 652 frames/s on 09-24, but
nothing says how much of that is parsers finding nothing. Without the split, a program-id → parser dispatch is a guess.

**How to read it.**
```promql
# share of calls that found nothing, per parser (24h)
sum by (parser) (increase(st_indexer_parser_calls_total{namespace="trenchers",outcome="empty"}[24h]))
  / sum by (parser) (increase(st_indexer_parser_calls_total{namespace="trenchers"}[24h]))
# calls per second, all parsers (≈ 17 × txs/s)
sum(rate(st_indexer_parser_calls_total{namespace="trenchers"}[1h]))
```
- `empty`/total **above 90%** for most parsers → the dispatch fix pays; F-022 moves to "worth fixing", with the
  parsers ranked by wasted calls.
- **below 50%** for the big parsers → most txs touch most venues (router txs); the dispatch saves little, F-022 drops.
- Pair it with T2 (`st_indexer_ingest_handler_busy_seconds_lane_total`): calls tell how often, not how long.

**What it does NOT measure.** Time per parser call (a cheap `empty` and an expensive one count the same). Whether a
`matched` parser misread another venue's tx. `pump_fun` = its trade-event log scan plus the create/migrate
instruction pass (the instruction pass is program-id gated already); `pump_swap` = its event log scan.

**Where and at what cost.** `st-indexerd.rs` `make_stream_a_handler`; per tx: 17 array-indexed atomic adds.

### T7 · phantoms in skipped slots (F-001, F-006)

**Why we built it.** F-001 counted ~370 stored trades/day in slots the chain later skipped, by hand, once. J7's
`fold_phantoms` only judges slots a finalized replay delivered, so it can never see a skipped slot (F-006), and the
module doc gates the slot-status purge on a phantom rate J7 cannot measure. This audit gives the rate continuously.

**How to read it.**
```promql
# phantom rows per day, and the chain's skip rate over the same windows
increase(st_indexer_phantom_skipped_slot_rows_total{namespace="trenchers"}[24h])
increase(st_indexer_phantom_audit_skipped_slots_total{namespace="trenchers"}[24h])
  / increase(st_indexer_phantom_audit_slots_total{namespace="trenchers"}[24h])
# coverage: judged windows vs failures (expect ~24 ok per day)
sum by (outcome) (increase(st_indexer_phantom_audit_windows_total{namespace="trenchers"}[24h]))
```
- Healthy windows: `ok` ≈ 24/day, `rpc_failed`/`ch_failed` ≈ 0, audited slots ≈ 216k/day, skip rate ≈ 0.06%.
- **Phantom rows/day ≈ 370** confirms F-001 as a standing rate; **> 0 on most days** means the slot-status purge
  (or a `confirmed` subscription) is justified by the gate `recount.rs` names; **≈ 0 for a week** means the 09-24
  sample was a bad day and F-001 drops to S3.
- The INFO sample (slot, rows, first signature) lets one window be checked by hand against a public RPC.

**What it does NOT measure.** Phantoms in slots the chain DID produce (a tx dropped from a produced block: that is
J7's `phantom_finalized`). Rows older than 6 hours at audit time (the `block_time` bound). Slots after the newest block
the RPC returned (not judged yet). Windows more than 18,000 slots back after a long miss (skipped, not replayed). It
counts physical rows (`count()`), so a not-yet-merged duplicate counts twice.

**Where and at what cost.** `consistency_jobs.rs` `PhantomAudit::maybe_run`, called from J8's minute loop, due
hourly, first run 5 min after boot, leader only, off with `ST_PHANTOM_AUDIT=0`, without a paid RPC url, or when J8 is
disarmed. Per hour: 1 `getBlocks` (10,000-slot chunks, 2 at most on a catch-up window, `finalized`, 8s timeout each; an
answer with any non-integer entry is refused as `rpc_failed`), metered as
`lane="phantom_audit"`, and one read of `slot IN (<skipped>)` (a handful of slots) bounded to the last 6 hours, on the
background lane, routed like J3 (`pulse.trades_recent` when that read path is on, else `pulse.trades`; shape
`phantom_audit` in `st_indexer_trades_recent_reads_total`), 10s server / 12s client budget. So one pass holds J8's
minute loop at most ~28s (typically under a second), once an hour (review of the PR: a tradeoff against spawning a new task).

### T13 · heal rows already in the table (F-041)

**Why we built it.** `RecentTradeKeys` (the writer's 15-minute dedup window) is empty after every restart, so a healer
replaying pre-restart slots can re-insert rows the table holds, and the additive MVs fold them twice (F-041, ft-1's
148% `mint_daily`). What was found while building it: on dev the writer already probes the table in three places
(R12 boot band, TRE-4220 committed frontier, #1617 old-partition lane), so the question splits in two: how many
re-delivered rows do those probes catch, per producer lane, and how many reach the insert with no verdict at all.

**How to read it.**
```promql
# re-delivered rows the probes caught, by producer lane and filter (24h)
sort_desc(sum by (lane, filter) (increase(st_indexer_heal_rows_already_in_table_total{namespace="trenchers"}[24h])))
# rows that went in unjudged (can still double-fold), non-live lanes
sort_desc(sum by (lane, reason) (increase(st_indexer_heal_rows_unjudged_total{namespace="trenchers",lane!="live"}[24h])))
```
- `already_in_table` large for `catch_up`/`gap_heal`/`redrive` after a deploy and ~0 in steady state → F-041's
  mechanism is real but the filters hold it; F-041 closes if `unjudged` is ~0.
- `unjudged{reason="before_first_flush",lane!="live"}` nonzero after each restart → the first post-restart batch is
  the remaining hole (fix: arm the committed filter from the boot watermark instead of the first flush).
- `unjudged{reason="probe_failed"}` nonzero → matches `st_indexer_ch_dedup_probe_failures_total`; those cells go to the
  repair ledger already.
- `filter_off` must read 0 unless `CH_LIVE_LANE_DEDUP` / `CH_OLD_LANE_DEDUP` are off.

**What it does NOT measure.** In-batch copies of a NOVEL key (both new to the table: that is T9's
`st_indexer_trade_duplicate_lane_pairs_total`). Whether an unjudged row really was in the table (no probe answered,
by definition). Lanes that filter upstream (the R12 band, the gap walk's own probe) read ~0 in `committed` by design.
`before_first_flush` counts every row outside the boot band in the batches before the first flush, the live tail
included, so read it with `lane!="live"`. Unjudged rows are counted only once they commit (live batch after its insert;
old-partition lane in `fold_committed_chunk`), so a shed chunk is never counted.

**Where and at what cost.** `persistence/clickhouse.rs`: `note_rows_already_in_table` (inside
`split_preexisting`, `split_preexisting_boot_band_with`, `split_preexisting_committed_with`, only when the probe
answered and found keys) and the unjudged tallies in `TradeBatchState::flush` / the old-lane seal. No new query; one
pass over the batch per flush, label lookups at most once per lane per flush.

### T14 · stream recv busy time (F-025)

**Why we built it.** Each stream has ONE receive task, the one stage of stream A that cannot spread across lanes
(F-025). It is "fine at ~5 MB/s" by inference only; nothing measured how close it runs to one core.

**How to read it.**
```promql
# fraction of one core each receive task spends between socket reads
rate(st_indexer_stream_recv_busy_seconds_total{namespace="trenchers"}[5m])
max_over_time(rate(st_indexer_stream_recv_busy_seconds_total{namespace="trenchers",stream="a"}[1m])[24h:1m])
```
- **< 0.2** (p99 of 1-minute rates) → the loop's own work is far from saturation; F-025 stays S4. But this metric
  excludes decode, so a low value does NOT clear the task: decode needs its own measure (below).
- **> 0.5** sustained → the receive task itself is a bottleneck candidate; look at T1 queue wait and T5 gaps in the same
  windows.

**What it does NOT measure.** The SDK's decompress and protobuf decode: they happen inside `stream.next()` before the
item is returned, so they are invisible here. **If this reads low, decode time needs a separate measure** (for example
a CPU profile of the recv thread, or wall time around `stream.next()` minus socket wait, which needs SDK changes).
Time awaiting a full lane queue (backpressure) is excluded on purpose (`st_indexer_ingest_queue_saturated_total`
counts those waits). Inline sinks (replay, gap heal, bench) are not measured: their `deliver` is the whole handler.

**Where and at what cost.** `laser.rs` `run_stream_once` (the `Some(Ok(update))` arm, gated by
`UpdateSink::measures_recv_busy`, true only for `RouterSink`), blocked time accumulated in `RouterSink::send_lane`'s
`Full` arm; `holder_stream.rs` around `on_stream_b_update` (its hand-off is `try_send`, never blocks). Per frame: two
`Instant::now()` and two relaxed atomics.

### T15 · tee reconnects (F-034, F-038, F-013)

> **Correction 2026-09-26 (F-093, #2793):** the flag that splits `cause=shutdown` from `client_gone` was process-global; it is now per server. Prod readings were not affected (one tee server per process); only tests could mislabel.

**Why we built it.** Every tee reconnect is a permanent hole (the tee has no replay, F-034): 15 cycles/day for staging
and 3 for ft-1 on 09-23, known only from Loki. On 09-23 14:45:20 both consumers dropped at once with no source restart
(F-038, cause unknown), and ft-1's endpoint is a hard-coded prod pod IP that goes stale on every prod rollout (F-013),
which today shows up only as silence.

**How to read it.**
```promql
# consumer side (ft-1 / staging, where scraped): attempts by outcome
sum by (source, outcome) (increase(tee_sink_connects_total[24h]))
# source side (prod): why each consumer's stream ended
sum by (consumer, cause) (increase(tee_sink_disconnects_total{namespace="trenchers"}[24h]))
```
- `connect_failed` climbing on ft-1 with `connected` flat → F-013 fired (stale pod IP); patch the cm (see memory).
- `stream_error`/`stream_closed` on the sink side vs `client_gone` on the source side at the same minute → the
  consumer (or the network between) hung up; `channel_closed`/`shutdown` → the source stopped.
- Both consumers' `client_gone` in the same second with no source restart → F-038 is network/LB, not our server.
- Healthy: a few `connected` per day per consumer (deploys only), `connect_failed` 0 outside prod rollouts.

**What it does NOT measure.** Frames lost per reconnect (T10's `tee_sink_seq_gap_frames_total` /
`tee_sink_source_restarts_total`). A consumer whose stream stalls without closing. Lagged consumers are not a cause:
`Lagged` drops frames (`tee_frames_dropped_total{reason="lagged"}`) and the drain continues. `refused_standby` is
counted where a standby refuses a sink (fix-01 Phase A, st#2712, now on dev). `client_gone` is detected on the next
frame the drain tries to send (unchanged behaviour), so it lags the hang-up by one frame interval: immediate on prod's
busy stream A, possibly long on a quiet source. Staging and ft-1 have no
Prometheus scrape today: the consumer-side series render on `/metrics` for when they do.

**Where and at what cost.** `tee/client.rs` `run_tee_client` (handles resolved once per client);
`tee/server.rs` drain task (handles resolved once per subscription) and `serve` (sets `TEE_SERVER_STOPPING` when its
shutdown future resolves). No per-frame cost.

### T16 · board spin and runtime stalls (F-037, F-023)

**Why we built it.** F-037: when the board publisher's shutdown watch sender is dropped, `changed()` returns `Err` at
once on every poll and the loop runs with no wait (staging's crashed container logged the refusal WARN every ~2µs).
F-023: ~500ms `event loop lag` WARNs every 10–90 min, cause unknown; the synchronous handler on the ingest threads is
one candidate. Neither had a metric.

**How to read it.**
```promql
# F-037: any sender-dropped wake is the spin (healthy: 0; interval ≈ 1/window)
sum by (wake) (rate(st_indexer_board_loop_iterations_total{namespace="trenchers"}[5m]))
# F-023: per-worker saturation of the ingest runtime, and its injection queue
rate(st_indexer_tokio_worker_busy_seconds_total{namespace="trenchers",runtime="ingest"}[1m])
max_over_time(st_indexer_tokio_runtime_global_queue_depth{namespace="trenchers",runtime="ingest"}[1h])
rate(st_indexer_tokio_worker_park_total{namespace="trenchers",runtime="ingest"}[1m])
```
- `wake="shutdown_sender_dropped"` > 0 → F-037 confirmed in that environment (the spin fix is a follow-up, NOT in
  this PR). 0 in prod for a week with `interval` steady → F-037 is a crash-path-only defect, S4.
- Around a lag WARN (it now logs `global_queue_depth` and `alive_tasks`): every ingest worker's busy rate ≈ 1 with park
  counts flat and a non-draining global queue → runtime saturation (F-023 cause = CPU work on ingest workers; T4 names
  the handler calls). One worker at 1 and the rest idle → one task blocking a worker (a sync section).
  Workers idle during the lag → not the runtime (look at the node: CPU throttling / PSI).

**What it does NOT measure.** Per-task poll times, steal counts, blocking-pool depth (unstable in tokio 1.52, not
enabled). The existing `st_indexer_board_windows_total` counts every pass, spins included: `wake="interval"` is the
real window count. Runtime metrics are sampled only at scrape time (30s), so a 500ms stall is seen through counters
(busy/park deltas), not the gauges.

**Where and at what cost.** `board_publisher.rs` `run_loop` (one atomic add per pass); `runtime.rs`
`register_runtime_for_metrics` (called where each runtime is built) and `daemon_metrics.rs` `render_runtime_metrics`
(scrape time only, no task spawned).

## T8: bot trigger provenance (own PR, built 2026-09-25)

**Branch:** `feat/bot-trigger-provenance` off `origin/dev`. **PR:** [st#2738](https://github.com/TrenchersAI/solana-terminal/pull/2738)
into `dev` · task CI topic `bot-trigger-provenance` (clean after merge) · **Deployed:** _not yet_.

**As built.** Migration `20260925730001_bot_trades_trigger_provenance.sql`: `bot_trades` gains nullable
`trigger_slot BIGINT` and `trigger_signature TEXT` (`ADD COLUMN IF NOT EXISTS`, `lock_timeout 2s`, no default, no
index, no backfill). `st-sniper` `bot_engine.rs`: a borrowed `TriggerRef` is passed into `try_buy` / `try_sell` and
turned into owned columns only when a leg lands (`RecordedBuy` / `RecordedSell` → `BotTradeRow`, written by
`PgBotTradesRepo::insert` / `try_insert`). Live and paper take the same path, so both are stamped.

| Decision path | `trigger_slot` | `trigger_signature` |
|---|---|---|
| signals frame (`handle_signals_event`, buys and frame-driven exits) | the frame's slot | the card's `state.last_signature`, only when `state.last_slot` = the frame's slot; else NULL |
| legacy `PumpTrade` input (`handle_pump_trade`) | the event's slot; NULL in a process running the `PAPER_MODE_FAKE_EVENTS` simulator (wall clock as slot) | NULL (dropped before the bot task) |
| manual buy/close, heartbeat re-eval exits, write-offs | NULL | NULL |

Prod 2026-10-23 (batch 04, 7 d to the 10-22 10:22Z freeze): this row is confirmed in prod. Heartbeat re-eval exits are 17/855 live sells (stop_loss 9, exit_tier 6, exit_tier_final 1, dev_dump 1) plus the heartbeat-only timers stale_profit 30, dead_token 9, max_hold_time 1; `PoolState` has no last-frame slot, so stamping them needs new state (OQ-S34, product decision on TRE-5278).
| every row written before the migration | NULL | NULL |

**Why we built it.** F-005: `bot_trades.slot` is not the trigger (a buy's is its dedup key, a sell's a synthetic
`sell_epoch`), so whether a phantom trade (F-001: ~370/day in skipped slots) ever moved a bot's money cannot be
determined from stored data today. With the trigger recorded, it is a join.

**How to read it.** After T7 has run (its INFO lines and the `getBlocks` window give the skipped slots), or with a
skipped-slot list from `getBlocks`:
```sql
-- skipped_slots(slot BIGINT) loaded from a finalized getBlocks range (or T7's windows)
SELECT t.created_at, t.bot_id, b.paper_mode, t.side, t.mint,
       t.trigger_slot, t.trigger_signature, t.sol_amount, t.pnl_lamports
  FROM bot_trades t
  JOIN bots b          ON b.id = t.bot_id
  JOIN skipped_slots s ON s.slot = t.trigger_slot
 WHERE t.trigger_slot IS NOT NULL
   AND t.created_at >= now() - interval '7 days'
 ORDER BY t.created_at;
```
(Same query as `docs/architecture/st-db.md` "Bot trigger provenance"; `b.paper_mode = false` rows moved real money.) **Zero live legs over a week** of skipped slots → phantoms never moved real money; F-005
closes and F-001's severity is about display only. **Any live leg** → F-001 is a money bug (S1 stays, bot-side
guard needed).

**What it does NOT measure.** A signature carried by the frame itself: `SignalsTradeLeg` has none, so it is read off
the card snapshot. The registry advances `last_signature` at `>=` on every counted fill and builds the frame right
after applying that fill, so a matched-slot signature is the triggering fill's; a frame whose card anchor sits at a
newer slot (an out-of-order fill) records NULL.
Adding `signature` to the signals frame (st-indexer, st-common, st-lab-schema) is a follow-up if the per-slot answer
is not enough. Manual, heartbeat and write-off legs have no chain trigger by design. Nothing is backfilled.

**Where and at what cost.** `st-sniper/src/bot_engine.rs` (`TriggerRef`, `try_buy`, `try_sell`),
`st-db/src/repo_bots.rs` (two INSERTs bind two more columns). No allocation on the decision path; the signature is
cloned once per landed leg. Tests: `should_take_the_trigger_signature_only_from_the_frames_own_slot`,
`should_stamp_the_signals_trigger_on_live_and_paper_buys`, `should_stamp_the_signals_trigger_on_a_frame_driven_sell`
(st-sniper); `st-db/tests/bot_trades_trigger_provenance.rs` (DB, `#[ignore]`, run by a new `ci.yml` step): columns
nullable with no default, both writers persist exactly, unstamped = NULL, existing reads get `None`, JSON unchanged.

### How to read each one once live (queries)

```promql
# T1  our queue vs Helius block delivery
histogram_quantile(0.99, sum by (le, lane) (rate(st_indexer_ingest_queue_wait_ms_bucket{namespace="trenchers"}[1h])))   # ms
histogram_quantile(0.99, sum by (le) (rate(st_indexer_blockmeta_delivery_lag_seconds_bucket{namespace="trenchers"}[1h])))

# T2  per-lane utilisation (1.0 = one core fully busy)
rate(st_indexer_ingest_handler_busy_seconds_lane_total{namespace="trenchers"}[1h])
# T11 filter writes per stream
sum by (stream, outcome) (increase(st_indexer_stream_filter_writes_total{namespace="trenchers"}[1h]))

# T4  slow handler calls per lane
increase(st_indexer_ingest_slow_handler_total{namespace="trenchers"}[24h])

# T5  missing slots per 1k BlockMeta frames (compare with the chain's own skip rate, ~0.6 per 1k on 2026-09-24)
1000 * increase(st_indexer_blockmeta_slot_gaps_total{namespace="trenchers"}[24h])
  / increase(st_indexer_blockmeta_frames_total{namespace="trenchers"}[24h])
# T5  do gaps cluster right after a filter write? compare the two distributions
histogram_quantile(0.5, sum by (le, kind) (rate(st_indexer_blockmeta_ms_since_filter_write_bucket{namespace="trenchers"}[24h])))

# T9  whose copies the dropped duplicates are (live/live = registry applied the fill twice)
sort_desc(sum by (scope, kept_lane, dropped_lane) (increase(st_indexer_trade_duplicate_lane_pairs_total{namespace="trenchers"}[24h])))

# T10 tee loss, source side (prod) and sink side (where scraped)
sum by (consumer, reason) (increase(tee_frames_dropped_total{namespace="trenchers"}[24h]))
sum by (source) (increase(tee_sink_seq_gap_frames_total[24h]))
sum(increase(tee_frames_dropped_total{namespace="trenchers",consumer="staging-indexer"}[7d]))  # F-032 post-fix check, expected 0; the sink gap series is blind while staging is sampled (OQ-S31)

```

Remember: always filter `namespace="trenchers"`, and confirm a suspicious `increase()` with an instant query
(it lies across pod restarts).

---

## Results

Each entry: date, image SHA, query, numbers, which finding changed and to what.

**First prod deploy of fix-01: 2026-09-25 13:11:37Z, image `3dfa8fa62`, pod `st-indexerd-5d4cb4458d-659rn`.** It was the
expected one-time `Recreate`: the old pod (old code) wrote no handover record and did not release the lock, so the new pod
waited out the 30s lease.

| Date | Metric | Result | Finding updated |
|---|---|---|---|
| 2026-09-25 | T12 `st_indexer_boot_phase_ms` | standby 46,037 / standby_preboot 12,023 / leader_boot 6,503 / takeover_delta 23 / total_to_live 52,541 ms. Timeline: SIGTERM 13:11:37.6 → new pod contending 13:11:49 → lock 13:12:06.6 (lease expiry) → live 13:12:37 | F-043/F-053: first deploy still ~60s |
| 2026-09-25 | T12 `st_indexer_handover_total`, `_gap_slots`, `_pause_ms` | `outcome="absent"` 1; gap/pause -1 (no record from the old code, as expected) | none yet: the next deploy is the real test |
| 2026-09-25 | T18 `st_indexer_restart_gap_slots` / `_total` | **235 slots** recorded (`recorded` 1), healed 40s after live (`targeted re-ingest ... inserted=20250`), then `heal_unconfirmed` 1 (F-080). The 09-22 deploy was 256 slots, unrecorded and never healed | F-043: hole now recorded and healed |
| 2026-09-25 | T18 `st_indexer_watermark_slots_behind` | **96** (was ~7.68M slots, frozen since 09-09) | F-044: watermark moving |
| 2026-09-25 | T20 `st_indexer_live_frontier_slots_behind` / `_writes_total` | 23-24 slots; `ok` every 10s; `absorb_refused{cursor="none"}` 16 in ~6 min (F-079) | F-044, F-079 |
| 2026-09-25 | T21 `st_indexer_frontier_resume_total` | `absent` 1 (no row-2 frontier before this code) | F-012: untested until a crash |
| 2026-09-25 | T22 gap queue | scan: 112 ranges / 28,406 slots (`backfill_scan`, matches the ~27.6k estimate); legacy cursor conversion: 465 ranges / 587,789 slots (`legacy_cursor`, mostly-present slots for partial repair); `fresh_gap` every 30s (F-079) | F-058 |
| 2026-09-25 | T19 `st_indexer_stream_enabled`, `_silence_stops_total` | a=1, b=1; stops 0 | F-061 |
| 2026-09-25 | T23 `st_indexer_store_rule_refused_total` | gap_heal: dust 61,660, side_pool 13,231, live_refused 6,928 in the first ~8 min (inflated by F-079's replay) | F-046 |
| 2026-09-25 | Rollup check (no metric) | `candles_1s` trades = raw `pulse.trades` rows, every minute 12:50-13:19 (ratio 1.000); no duplicate keys in the healed span | F-079: no damage |
| 2026-09-25 | Memory | 7.1 GB working set (limit 13.5Gi) | Phase A sizing |
| 2026-09-25 | **T12 second deploy: first real rolling handover** (13:53Z, `kubectl set env ST_ATH_AUTO_REPAIR=0`, pod `st-indexerd-879d695b8-cnqsq`) | `handover_total{outcome="resumed_from_handover"}` 1; **`st_indexer_handover_gap_slots` 0**; **`st_indexer_restart_gap_slots` 0** (zero-width row, `first_stream_slot` = handover slot + 1); **`st_indexer_handover_pause_ms` 7,346** (old leader SIGTERM 13:54:07.69 → handover recorded 13:54:10.89 after a 3.2s drain → lock taken 13:54:11.22, 0.34s later → replay of H+1); leader_boot 6,947 ms, takeover_delta 88 ms, standby_preboot 13,207 ms; whole rollout 61s with the old leader serving throughout | **F-043 / F-053: FIXED for deploys** (0 slots lost, ~7s publish pause, vs 256 slots / 66.9s unhealed on 09-22) |
| 2026-09-26 | **T12 third deploy** (main `d7ed6bd4b`, 10:38Z, pod `st-indexerd-77d4f88b57-qt6j2`, a normal CI deploy) | `resumed_from_handover`; **handover gap 0 slots, restart gap 0 (zero-width row)**; **pause 8,328 ms** (SIGTERM 10:38:53.40 → drain 0.75s → handover recorded 10:38:54.15 → lock 10:38:55.04 → first frame 10:39:02.5); leader_boot 7,372 ms, standby_preboot 18,663 ms, takeover_delta 68 ms; old writer `dropped=0 flush_errors=0` | F-043/F-053 hold on a normal deploy |
| 2026-09-26 | T20 `st_indexer_watermark_absorb_refused_total` | **276/h on the old build → 0** on the new pod | F-079 fixed |
| 2026-09-26 | T22 fresh-gap replays | old build: 2,543 `fresh_gap` ranges / 270,477 slots since 09-25 (the whole stream); new pod: 3 in ~13 sweeps, 42-44 slots each (~3%) | F-079 fixed, residual F-088 |
| 2026-09-26 | T22 walk lane | `results_total{lane="walk"}` 0 over 21h and 0 on the new pod; walk queue 617,109 slots; `gap_heal` RPC 0.03-0.05/s | F-089 |
| 2026-09-26 | T22 `st_indexer_gap_queue_stream_jumps_total` | 0 | none |
| 2026-09-26 | T22 walk lane, 20 min after takeover | walk started once the reloaded replay rows drained: 10 walk chunks healed (0 failed); walk queue 617,109 → 616,504 slots (~3,000 slots/h ⇒ ~8.5 days for the backlog); `gap_heal` RPC 0.03 → 0.87/s; ClickHouse query time 1.0 → 2.3 s/s; fresh gaps still 7 in ~14 min (~25% of sweeps, 36-41 slots) | F-089 throughput confirmed, F-088 confirmed |
| 2026-09-26 | **T12 fourth deploy, first with PR 2b-2** (main `357fbdb32`, 11:47Z, pod `st-indexerd-84db8bd9d9-sl82w`) | `resumed_from_handover`; **gap 0 slots, restart gap 0**; **pause 5,813 ms** (was 8,328). New phases: **`lock_wait` 144 ms** (was ~890), **`schema_ensure` 2,900 ms** (was 1,870: slower this time, still the biggest step), `takeover_delta` 517 ms (was 68), `deferred_lanes` 53 ms after the first frame (23 lanes), `leader_boot` 5,574. Log: ACQUIRED 11:47:56.212 → schema ensured 11:47:59.113 → boot complete 59.631 → writer running 01.056 → subscription 01.787 → first frame 01.888. The writer's second ensure is gone | F-043/F-053 hold; pause 8.3s → 5.8s; next levers: schema ensure (2.9s), handler-side setup between boot complete and subscribe (~2.2s) |
| 2026-09-26 | T22 after #2779 (first ~5 min) | `fresh_gap` enqueued **0** (was ~1 sweep in 4), `absorb_refused` 0, stream jumps 0; walk lane now RUNS every sweep but **9 failed / 1 healed**: `writer barrier for N rows not confirmed durable` on backfill-scan holes from 09-23/24, whose rows sit in the writer's old-partition lane (`OLD_PARTITION_MIN_AGE_DAYS` 2, flush at 25k rows or 300s) when the one-shot barrier is asked; `gap_heal` RPC 2.18/s; ClickHouse 8.5 s/s during the post-boot burst of deferred lanes (pro-trader classify 232s, dev-ratio, trade-history reads) | F-088 fixed; walk vs old-partition lane under watch |
| 2026-09-26 | **T12 fifth deploy** (main `4d3171852`, promotion #2786 with #2782 + #2784, 13:34Z, pod `st-indexerd-8f7554b69-phh2v`) | gap 0, restart gap 0; **pause 7,610 ms** (lock_wait 96, schema_ensure 2,874, **takeover_delta 2,169** (was 517; the standby's pre-built state lagged more this time), deferred_lanes 112, leader_boot 7,411) | pause varies 5.8-7.6s with the takeover delta; schema_ensure ~2.9s is steady |
| 2026-09-26 | T22 walk lane after #2782/#2784 (first 3 min) | walk `failed` **0** (was 33 in 17 min), `parked` 3, healed 0 yet (old lane flushes at 300s); `gap_heal` RPC 2.8/s | F-090 parking works; confirmation pending |
| 2026-09-26 | T22 walk lane after #2782/#2784 (~10 min) | walk **healed 4 / failed 0 / parked 23**; the ranges that failed repeatedly under the old build now resolve (449378090..186: 853 inserted; 448372723..785: 226; 448530966..1054: 515); healed ranges have **no duplicate keys** (2019/2019, 2108/2108, 2609/2609); walk queue 614,908 → 614,136 slots; `gap_heal` RPC 3.6/s; ClickHouse 5.3 s/s (post-boot) | F-090 fixed |
| 2026-09-26 | T20 `st_indexer_watermark_slots_behind` / `live_frontier_slots_behind` | 25 / 5 | F-044 |
| _not yet live_ | T6 `st_indexer_parser_calls_total` | _empty/total per parser, 24h_ | F-022 |
| _not yet live_ | T7 `st_indexer_phantom_skipped_slot_rows_total` | _phantom rows/day, skip rate, windows ok/failed_ | F-001, F-006 |
| _not yet live_ | T8 `bot_trades.trigger_slot` | _live / paper legs triggered in skipped slots, 7d_ | F-005 · read 2026-10-23: 0 live legs in skipped slots (1,197/1,259 slots covered, OQ-S33) |
| _not yet live_ | T13 `st_indexer_heal_rows_{already_in_table,unjudged}_total` | _per lane after a deploy and in steady state_ | F-041 |
| _not yet live_ | T14 `st_indexer_stream_recv_busy_seconds_total` | _p99 1-min rate, stream a / b_ | F-025 |
| _not yet live_ | T15 `tee_sink_{connects,disconnects}_total` | _reconnects/day per consumer, by outcome / cause_ | F-034, F-038, F-013 |
| _not yet live_ | T16 `st_indexer_board_loop_iterations_total`, `st_indexer_tokio_*` | _sender-dropped wakes; ingest worker busy around lag WARNs_ | F-037, F-023 |

---

### Phase 4 readings 2026-09-30 (pod `st-indexerd-6c7c7f4898-vvljl`, `0450a8009`, up 2026-09-29 23:13Z, read ~07:00Z)

| Metric | Query | Result | Finding |
|---|---|---|---|
| T13 | `sum by (lane, filter) (st_indexer_heal_rows_already_in_table_total{namespace="trenchers"})`; `sum by (lane, reason) (st_indexer_heal_rows_unjudged_total{namespace="trenchers"}) > 0` | already_in_table: catch_up/boot_band 123, catch_up/old_partition 43, all other cells 0; **unjudged: no non-zero cell** (incl. `before_first_flush`) | F-041: filters held on this pod |
| T25 | `sum by (stage) (st_indexer_decode_funnel_total{namespace="trenchers", stage=~"writer_.*\|stored"})` | writer_sent 5,942,014 · stored 5,941,404 · writer_send_failed 0 · writer_refused 0 · writer_deduped 0 | F-156: live channel never full on this pod |
| (existing) | `st_indexer_ch_inserts_total{outcome="failed"}`, `st_indexer_ch_flush_errors_total`, `st_indexer_ch_dedup_probe_failures_total`, `st_indexer_ch_old_lane_dropped_total`, `st_indexer_trade_key_breaks_lost_total` | all 0; `st_indexer_trade_key_collisions_total` 270 (F-153 band collisions) | F-041, F-153 |

### Results 2026-10-23 batch 02 prod check (`1fbc17121`, pod `st-indexerd-c4b764d49-8gqbb` up 12:39Z; fixing-linear-50 batch 02, session 46c1c024)
| Metric | Query / reading (UTC 13:57-14:07) | Result | Finding |
|---|---|---|---|
| T9 | `sort_desc(sum by (scope,kept_lane,dropped_lane) (increase(st_indexer_trade_duplicate_lane_pairs_total{namespace="trenchers"}[24h])))`, 24 h over 5 pods | committed>gap_heal 2,541, live>gap_heal 458, live>live 0, committed>live 0; Loki samples all committed>gap_heal. Read with CH issue 1's `st_indexer_card_counters_duplicates_suppressed_total{source}` (not a T-metric; sources backfill/chain_catchup/deferred_drain/durable_replay/held_drain/live/pool_poll): live 1,014, chain_catchup 1, others 0, only in fork-retraction hours (orphan slots 24, `live_retract_fills_total{surface="book"}` 1,673, `trade_fork_reinclusions_total` 2,504). INFERRED: overlay "duplicates" are canonical fork re-inclusions, not redeliveries; T9 live>live stays the same-block redelivery signal (0 today) | F-039, F-040 |
| T17 | `sum by (lane,size_bucket) (increase(st_indexer_heal_inserted_rows_total{namespace="trenchers"}[24h]))`, 4 restarts in window | real-size: gap_replay 62,424 (ge_0.01 48,561, 0.001_0.01 13,863), block_walk 4,720, restart_gap 3,032, j7_recount 7, targeted_other 0; dust buckets 0; vs 20,137,369 live rows (`decode_funnel_total{stage="stored"}`) = 0.35 % at hand-off; T13 `gap_heal/boot_band` dropped 62,638 of them; gap queue `landed_new` 2,740 (2,133 in the 08:16Z deploy band). Current pod `…8gqbb` (1.3 h): 4 rows / 1,240,168 = 0.0003 %. J7 Loki: `missing_rows=3` (hour 10-21 22:00Z) and `=6` (hour 10-23 01:00Z), re-ingests `handed=0` → 0 lost | F-045 ALREADY SOLVED, F-046, F-009 |
| T70 | `sum by (reason) (increase(st_indexer_pumpswap_fill_not_applied_total{namespace="trenchers"}[24h]))` | dust 6,764,954 · cardless 34,097 · stale_dust 240 · commit_refused 0 · unrouted 0 · empty_reserve 0 (= 6,799,291 vs funnel registry − stored 6,792,034) | F-217, F-216, F-045: the Registry → Stored gap is fully counted |
| T11 | `sum by (stream,outcome) (increase(st_indexer_stream_filter_writes_total{namespace="trenchers"}[1h]))` 13:58Z | a 1,067/h (24h 19,722 over 5 pods), b 1,354/h, failed 0; quote set pinned at cap (`quote_price_subscribed_assets` 256, `quote_price_wanted_assets` 473-913); `quote_price_demand_kick_total{cause="rewant_priced"}` 15,770/h | F-016 NOT_DONE, worse |
| T5 | BlockMeta gaps vs frames, ms since filter write, 24 h | 1,453 gaps / 406,332 frames (5 pods); ≤500 ms after a write: gaps 37/466 (7.9 %) vs frames 46,642/406,332 (11.5 %) | F-017 unchanged |
| — | `x_api_breaker_open{lane}` 13:57Z | 1 on all 3 prod series; `min_over_time(max by (lane)(…)[7d:1h])` = 1 both lanes; `ALERTS{alertname="XApiBreakerOpen"}` firing 3 prod + 2 staging, live receivers `ops-webhook, glitchtip-bridge, slack-thread-bridge` | F-082 routing solved, 402 open |
| — | F-188 `sum by (reason) (increase(promtail_dropped_entries_total[24h]))` 13:57Z (Loki 3.6.7) | 24h = 0, 7d = 108 (`ingester_error`, promtail-mgss7, staging node); Loki push 400 per day 2/3/2/13/2 on 10-06/07/09/10/20; `loki_discarded_samples_total{reason="line_too_long"}` same days; Loki mem 749 MiB (73.1 % of 1Gi), 30d max 987.5 MiB (96.4 %), OOM kills 3 lifetime (last 10-04T07:35Z) | F-188, fix st#3871 open |

### Results 2026-10-23 batch 03 prod check (`1fbc17121`, pod `st-indexerd-c4b764d49-8gqbb` up 12:39Z; fixing-linear-50 batch 03, session 9d5c4b54)

| Series | Reading | Finding |
|---|---|---|
| T24 catch-up, 7 d all pods | sweeps exhausted 2,873-2,879/day, left 0-1; walks scope 4.02/sweep (1.99 calls/walk) / visible 4.6 (2.24); calls/day scope 22,972-23,038 (= 8 x sweeps) / visible 28,863-30,361; overdue scope p50 192 p90 298 max 793 (boot) mean 212, 0 in 0.05%; overdue visible p50 7 max 54; stale scope mean 665, visible 70; alert 2 h-min max 276, never fired | F-047 |
| T54 first run (dev 4ba124d98 rules vs prod `__name__` snapshot 14:01Z) | 1,117 refs in 788 rules; FAIL 4 before st#3882 / 0 after; LAZY 18: `ai_budget_usd`, `bot_buy_blocking_ungrounded_fallback_total`, `bot_facts_appended_total`, `helius_rpc_429_total`, `labd_module_panics_total`, `mcp_approvals_total`, `mcp_gate_rejections_total`, `st_api_facts_{oldest_pending_age_seconds,oldest_undelivered_age_seconds,processed_total,trimmed_undelivered,trimmed_unprocessed_total}`, `st_indexer_candle_parity{,_failures_total,_last_success_unixtime,_started_unixtime}`, `st_indexer_candle_repair_publish_pending`, `support_notify_errors_total`; KNOWN 5 `clickhouse_backup_*`. Live rules (48 PrometheusRules): 1,439 refs, 72 refs / 32 rules absent | F-180 |
| T9 + fork counters | duplicate keys ~3,000/24 h, 100 % gap_heal lane, 100 % fork re-inclusions of one 10-22 event; live>live 0/24 h; collisions 0/30 d | F-040 EXPLAINED; F-039 dependency (10-13 burst) |
| `ClickHouseAsyncMetrics_MaxPartCountForPartition` | 565 (10-23 14:00Z; 357 on 10-03; +~10/day), `system.parts` transfers/20260825 on blob 565 parts / 1.32 GiB; table 3,437 parts, 3,410 on blob | F-184 |
| `st_indexer_stream_provider_active{namespace="trenchers"}` | 0 at 14:00Z; `max_over_time[30d]` = 0 on every pod. `st_indexer_stream_provider_failovers_total` ABSENT (lazy, not materialised at boot: gap). `helius_stream_bytes_total` streams today: a, b, t, wt_w1, wt_w2 (+ recount, replay in 24 h); stream a 377 GB/day (7 d avg) | F-010 |

### Results 2026-10-23 batch 01 prod check (`1fbc17121`, pod `st-indexerd-c4b764d49-8gqbb` up 12:39Z; fixing-linear-50 batch 01, session 9c49bbbb)

Read-only re-measurement of the five batch 01 findings (F-099, F-001, F-194, F-182, F-061) on prod before deciding already-solved / not-solvable / build. Rows are appended per issue as each agent reports.

| T-ID | Metric | Reading | Finding(s) |
|---|---|---|---|
| T46 | `st_indexer_log_truncated_events_total{venue,channel}` 24h to 13:59Z | pump_fun cpi 123,229 vs log 75,140 (48,089 lost by the log channel); pumpswap cpi 145,155 vs log 125,140 (20,015 lost); launchlab cpi 1,113 vs log 988 (125 lost, not recovered) | F-099 |
| T46 | `st_indexer_log_truncated_lossy_txs_total{venue}`, `st_indexer_log_truncated_total{venue}` 24h | lossy txs pump_fun 24,530, pumpswap 16,633, launchlab 125; truncated txs pump_fun 38,372, pumpswap 29,139, launchlab 295, boop 0 (tallied before recovery; not a loss count any more) | F-099 |
| T77 | `st_indexer_truncated_trades_recovered_total{venue,lane}` 24h / 1h | live pump_fun 48,089 / 3,001, pumpswap 20,015 / 751 = T46 cpi − log to the unit; gap_heal 151 / 113; chain_catchup 80 / 0; trade_backfill 0; truncation_refill 0 (OFF since 10-16). Per day 10-11..10-23: lost − recovered within ±7 both venues | F-099 |
| T77 | `st_indexer_truncated_recovery_mismatch_total{venue,lane}` 24h and 14d; `st_indexer_truncation_recovery_from_slot` | 0 on every venue x lane in both windows; cutover gauge 454906857. Live loss on F-099 = 0 | F-099 |
| — | `http_requests_total{path="/internal/ai/market/guardrails",status="503"}` 24h | 272.4 (2026-10-23 14:00Z, prod `1fbc17121`; 10-03 baseline 642.7; every hit now `st_ai_ro: Authentication failed`, CH user absent; secret key present on st-api since 10-13) | F-194 |
| T19 | `st_indexer_stream_enabled{stream}`, `st_indexer_stream_silence_stops_total` | a=1, b=1, t=1 on `…8gqbb`; stops 0 on all 38 pods in 14 d (10-09 14:00Z-10-23 14:00Z); zero-byte 30 s samples a=27 b=17 t=17, all at pod starts (37) except 10-18 17:12-17:21Z Helius "Project is suspended" (error-ended, 13 resubscribes); B reconnect cost: +733 bootstraps, +1,560 gPAv2 in 15 min | F-061 |
| — | Prometheus rules API: IndexerStreamSilenceStopped, HeliusStreamA/BSilent, HeliusStreamA/BNeverDelivered | all loaded, health ok, inactive; fired 14 d: HeliusStreamSilent 10-18 17:14:39-17:20:39Z (+pending 10-22 10:27Z, 10-23 08:22Z deploys), HeliusStreamASilent 1 eval 10-18 17:21:09Z, B/NeverDelivered/SilenceStopped never; HeliusStreamBSilent route tier app, no pager → Slack | F-061, F-062, F-065 |
| — | `kubelet_volume_stats_available_bytes{namespace="trenchers",persistentvolumeclaim="clickhouse-data-clickhouse-0"}` (prod, 2026-10-23 14:01Z) | 66.58 GiB free of 503.65 GiB (13.2 %); used +5.44 GiB/day over 7 d, +8.87 over 14 d; deriv(available[7d]) -7.91 GiB/day; predict_linear 14 d = -56.4 GiB; fill ≈ 2026-11-01 (8.4 d) .. 11-04 (12.2 d); `PersistentVolumeAlmostFull` firing since 10-22 09:21Z; Blob cache 45.0 GiB, no-TTL tables 97 GiB, system.* logs 24.7 GiB | F-182 |
| T7 | phantom rows in skipped slots, per day (`increase(...[1d])` at 14:00Z, 10-17..10-23; prod `1fbc17121`, read 2026-10-23 13:59Z) | 0, 0, 0, 0, 0, 0, 0 · audit ok windows 257/258/257/256/262/259/257 per day, rpc_failed 2 / 7 d, ch_failed 0 · audited 2.94 M slots / 7 d, 3,723 skipped · repair/twins counters 0 | F-001, F-006 |
| T7 | one-off `getBlocks` (finalized) vs `pulse.trades`, slots 460,033,738..460,459,738 (25.1 h, 2026-10-22 12:22Z → 10-23 13:27Z) | 1,548 skipped slots of 426,001 (0.36 %); stored rows in them 0 (0 slots, 0 mints, 0 keys), read 2026-10-24 09:18Z/09:44Z; same bounds without the IN: 21.1 M rows | F-001 |
| — | `st_indexer_confirmed_gate_rows_total{kind="trade"}` 7 d to 2026-10-23 14:00Z | dropped_abandoned 16,978 · released 140.1 M · released_rpc 1.20 M · passthrough_final 211,870 · released_cap 84,385 · released_rpc_failed 563 (both in two writer-boot bursts) · unhealthy/age_cap/unknown/shutdown 0; `phantom_exposure_total{surface="ch_row"}` 0, `wrong_drops_total` 0 | F-001, F-002 |

### Results 2026-10-03 prod re-verification sweep

Read-only, 2026-10-03 ~09:15-09:30Z, prod `200010ba4`; live indexer pod `st-indexerd-7b946786cb-xnq7j` (up 2026-10-02 17:42:46Z, so "~15.6h" = since that start) unless named. Verdicts per finding: FINDINGS.md "Prod re-verification 2026-10-03". "—" = no catalogue T-ID (existing metric, ClickHouse query or config read).

| T-ID | Metric | Reading | Finding(s) |
|---|---|---|---|
| T12 | `st_indexer_handover_total` (`max_over_time` 14d), `st_indexer_handover_gap_slots`, `st_indexer_handover_pause_ms` | `resumed_from_handover`=1 on 16 pods (09-25..10-02); `absent`=1 on `…659rn` (09-25 first fix-01 boot) and `…twgkd` (09-29 crash); gap_slots max 0 on all 16 handover pods (-1 on the 2 others); pause_ms 96 on pod `…xnq7j` | F-011, F-053, F-055, F-070 |
| T12 | `st_indexer_handover_freeze_ms` | 656 / 463 / 335 / 164 / 387 ms on the 5 cutovers 10-01 16:01Z..10-02 17:45Z (387 on pod `…xnq7j`) | F-092, F-106 |
| T21 | `st_indexer_frontier_resume_total{outcome}` | `resumed_from_frontier`=1 on `…twgkd` (09-29 18:01Z crash), the only crash since 09-25 | F-012, OQ-S30 |
| — | ClickHouse `pulse.ingest_breaks FINAL` kind=`restart_gap`, 14d | 18 rows, all `resolved`; 16 "(handover) ... 0 slots uncovered" (09-25 13:54..10-02 17:45); 450362445..450362679 (235 slots, 09-25) healed by the walk lane 1,722 inserted / 7,112 present; 451715857..451716008 (152 slots, 09-29 crash) healed by targeted re-ingest 38 / 9,144 | F-011, F-012, F-043, F-053, F-080 |
| T22 | ClickHouse `pulse.ingest_breaks FINAL` kind=`gap_queue` by source/status | backfill_scan resolved 112 / 28,406 slots; fresh_gap 2,677 / 279,318; loss_floor 28 / 1,762; stream_reset 7 / 1,447; slot_audit 4,487 / 14,564; legacy_cursor resolved 7,553 / 77,861, written_off 358 / 528,347, open 1 / 1,500 | F-058, F-059, F-068, F-075, F-089 |
| — | ClickHouse `pulse.trades` by window/`ix_name`, 09-22 hole 449378063..449378317 and 09-09 hole 445616991..445622650 | 09-22: 5,537 rows in 255/255 slots (21.7/slot vs 44.3 / 52.6); PumpSwap 762 vs 8,093 / 8,367; 36 of 43 busy PumpSwap mints 0 rows. 09-09: PumpSwap 3.7/slot vs 82.4 / 61.4 | F-229, F-043, F-058 |
| T18 | `st_indexer_watermark_slots_behind`, `st_indexer_watermark_lag_slots`, `pulse.watermark FINAL` | 35 / 33 on pod `…xnq7j`; row 1 last_slot 452,891,302 (09:20:35Z), row 2 452,891,283 (09:20:29Z) | F-044 |
| T17 | `sum by (lane,size_bucket) (st_indexer_heal_inserted_rows_total)`, pod `…xnq7j` ~15.6h | gap_replay ge_0.01 432, 0.001_0.01 252; j7_recount ge_0.01 275; block_walk ge_0.01 250; restart_gap 0; dust buckets (lt_0.0001, 0.0001_0.0005) 0 on every lane. 24h healed: gap_replay 1,629, block_walk 580, j7_recount 291 | F-045, F-046, F-009 |
| T23 | `sum by (lane,reason) (st_indexer_store_rule_refused_total)` | gap_heal dust 8,685 / live_refused 3,907 / side_pool 1,421; catch_up dust 686 (pod `…xnq7j`, ~15.6h) | F-046, F-078 |
| T24 | catch-up (`catchup_sweeps_total`, `catchup_walks_total`, `catchup_overdue_cards`, `catchup_stale_cards`) | sweeps budget=exhausted 1,867 / left 0; walks scope 7,722 (4.1/sweep, was 0.13) / visible 7,915; overdue scope 250 / visible 16 (4d range scope 36-446, visible 0-38); stale scope 1,163 / visible 144 (pod `…xnq7j`, ~15.6h) | F-047 |
| T24 | `st_indexer_gap_heal_rebuild_breaker_open`, `st_indexer_gap_heal_rebuild_failures_total` | 9 opens/24h (was 39); open 12.1% of 24h (was 16.3%); failures deadline 1,582 / refused 0 (~15.6h) | F-048 |
| T24 | `st_indexer_gap_heal_rebuild_breaker_open`, `st_indexer_gap_heal_rebuild_failures_total{kind}`, `st_indexer_gap_heal_rebuilds_skipped_total{reason}` | **2026-10-23 14:08Z (`1fbc17121`)**: 0 opens/24h (was 39 → 9); open 0.0% of 24h (was 16.3% → 12.1%); failures deadline 60 / refused 0 per 24h (was 1,582 / 0 in 15.6h); skipped breaker 0 / budget 183 / deadline 358 per 24h; 7d: 19 opens in two CH-overload episodes (10-16, 10-20/21), 0 since 10-21 01:52Z | F-048: FIXED |
| T20 | `st_indexer_watermark_loss_floor_total{outcome}`, `st_indexer_watermark_absorb_refused_total{cursor}` | loss_floor queued 3, all other outcomes 0; absorb_refused none 7 / open 0 (pod `…xnq7j`, ~15.6h; was 276/h); per pod 0-0.8/h over 4d | F-059, F-060, F-076, F-079 |
| T22 | `st_indexer_gap_replay_block_time_total{source}` | block_meta 2,653,489 · interpolated 0 · wall_clock 0 | F-067 |
| T22 | `st_indexer_gap_queue_enqueued_total{source}`, `_slots{lane,age}`, `_oldest_age_seconds`, `_results_total{lane,outcome}` | fresh_gap 5 (~15.6h; each 15-53 slots, landed_new 1-39); walk slots gt_24h 835 (all else 0); oldest age 314,135 s; walk healed 2 / parked 8 / failed 5, replay healed 12 / failed 7; IndexerGapQueueWalkStarved firing | F-088, F-089, F-090 |
| T32 | `st_indexer_venue_verdict_superseded_total` (`max_over_time` 14d) | no non-zero series | F-077 |
| — | `st_indexer_stream_resubscribes_total` (8d, per-pod max) | 23 resubscribes across 6 pods | F-068 |
| T19 | `st_indexer_stream_silence_stops_total` | 1 in 14d (pod `…7m87k`, IndexerStreamSilenceStopped 2026-09-28 21:19:38-21:33:38Z) | F-061 |
| — | Prometheus rules API: HeliusStreamASilent, HeliusStreamBSilent, StIndexerdVenueFeedFlatlined | A/B silent rules loaded, health ok, not fired; VenueFeedFlatlined third clause unchanged | F-062, F-063, F-065 |
| — (**2026-10-23**, prod `1fbc17121`) | Prometheus rules API; T5 `st_indexer_blockmeta_frames_total`, `st_stream_a_venue_tx_total` | StIndexerdVenueFeedFlatlined third clause unchanged; A/B silent + never-delivered rules health ok, byte-keyed; BlockMeta 4.77/s, venue tx 160,914 per 3m over 12 venue labels; candidate rule T78 7d backtest: 1 takeover false positive (10-16 19:01:30Z) before guards, 0 after | F-063 |
| T28 | `st_indexer_trade_mint_is_quote_total`; ClickHouse count of USDC/USDT-mint rows | 0 on the live pod; 1,752,210 rows 08-01..09-27 16:49:58, 0 since 09-28 | F-029 |
| T33 | ClickHouse `pulse.txs_undecodable` windows/day | ~2,900/day 09-27..10-02; newest window 16 s old at 09:19Z | F-083 |
| — | ClickHouse `quote_trust='outside'` share (24h) | stonkfun 15,335 / 301,147 (5.1%), raydium_launchpad 1,117 / 80,941 (1.4%), bonk 620 / 5,837 (10.6%) | F-086 |
| T42 | `st_indexer_trade_mc_denominator_total{mayhem="true"}` | constant 0 · mayhem_floor 98,945 · resolved 755,616 (pod `…xnq7j` since 10-02 17:42Z) | F-087 |
| T40 | graduations with post-graduation trades; `dark_1h` | v1 pump.fun 280/280 (161,397 trades); stonkfun 282/282, raydium_launchpad 85/88, bonk 6/6; dark_1h 0 for the three LaunchLab-family launchpads | F-066, F-096, F-091 |
| T49 | `st_indexer_readopted_card_outcome_total`, `st_indexer_readopted_history_rebuild_total` (first reading) | pumpswap repaired_1h 474 · still_thin_1h 1,718 · evicted_before_1h 380 · live_only_1h 68; rebuild not_requested 2,162 · requested 615 · done 602 · deadline 3 · failed 10 | F-122 |
| T38 | `st_indexer_cutover_card_divergence`, `shadow_fallback_delta_rows`, `shadow_reconcile_rows_total` | divergence 99/115/119/123/121/107 of 180 on 6 cutovers 10-01..02; fallback delta 35/25/27/9 on 4 fallbacks; reconcile 0 | F-095, F-113, OQ-S29 |
| T45 | `st_indexer_shadow_suppressed_total{site}` (4d max) | transfers 12,337 · slot_ledger 4,027 · trade 4,027 · pulse 4,239 · writer 1,459 · lane_mark 236 · launch 21 · dbc_curve_mirror 1; others 0 | F-097 |
| — | `shadow_parked_fills_discarded_total`; `shadow_broken_total` | discarded 291/355/147/300 on the 4 fallbacks 09-29..10-01; broken 0 over 10 shadow joins | F-103, F-104 |
| T36 | `st_indexer_cutover_phase_ms{phase="held_apply"}`; `st_indexer_cutover_total` | held_apply 9/3/41/48/66/5 ms on 6 cutovers; cutover_total max 0 on all 12 pods (old side unobservable), old-side phase_ms -1 | F-117, F-120 |
| T7 | phantom rows in skipped slots (24h, per-pod delta) | 790 + 246 on the two pods that ran | F-001, F-006 |
| T8 | `bot_trades.trigger_slot` (7d) | live buys 1,149/1,157, live sells 1,205/1,444 carry it | F-005 |
| T8 (**2026-10-23**, data to 10-22 10:22Z, pre-cutover prod `bynujapzlohulagszxoe`) | `bot_trades.trigger_slot` (7d live) | buys 588/662 (588/588 signal; 74 NULL = manual), sells 704/855 (151 NULL, all frame-less paths); chain getBlocks: 0/1,197 live trigger slots skipped, 62 unchecked (OQ-S33) | F-005: DONE for frame-driven legs |
| T26 | `st_indexer_slot_audit_missing_slots_total{chain_verdict}` 24h | skipped 9 vs produced 50 | F-007 |
| T27 | ClickHouse `pulse.ingest_breaks` by kind/status | slot_missing_rows 141,760 open / 3,980 resolved / 3,795 written_off; phantom_finalized 4,337 open; recount_delta 1,351 open | F-008 |
| — | J7 `recount_delta` replay vs landed (10-02) | 209,058 / 208,109 (~99.5%, was 67%) | F-009 |
| T11 | `st_indexer_stream_filter_writes_total{stream,outcome}` | a 517/h, b 1,210/h, failed 0 | F-016 |
| T5 | BlockMeta gaps vs frames, ms since filter write | 97 gaps / 209,609 frames (~15h); ≤500 ms after a write: gaps 1/24 vs frames 17,214/209,608 | F-017 |
| T11 | `st_indexer_stream_filter_writes_total{stream,outcome}` · **2026-10-23 13:58Z, `1fbc17121`** | a 1,067/h (24h 19,722 over 5 pods), b 1,354/h, failed 0; quote set pinned at cap (`quote_price_subscribed_assets` 256, `quote_price_wanted_assets` 473-913); `quote_price_demand_kick_total{cause="rewant_priced"}` 15,770/h | F-016 |
| T5 | BlockMeta gaps vs frames, ms since filter write · **2026-10-23, `1fbc17121`** | 1,453 gaps / 406,332 frames (24h, 5 pods); ≤500 ms after a write: gaps 37/466 (7.9 %) vs frames 46,642/406,332 (11.5 %) | F-017 |
| T3 | live out-of-order fills (24h rate) | multi_mint ~393/day, single_mint ~303/day | F-020 |
| T2 | per-lane queue depth (24h max) | lane0 614; lanes 1-3 31 / 23 / 20 | F-021 |
| T6 | `st_indexer_parser_calls_total{outcome}` (1h) | empty 8,946/s vs matched 353/s (96.2% empty) | F-022 |
| T1 | ingest lag / BlockMeta delivery lag / queue wait, p99 1h | 2,478 ms / 1.81 s / 34.5 ms | F-024 |
| T14 | `st_indexer_stream_recv_busy_seconds_total` | a 0.0044 s/s, b 0.0011 s/s | F-025 |
| — | deliveries vs stored (24h) | deliveries pumpswap 37.7M, dlmm 12.6M, damm_v2 7.3M, whirlpool 3.19M; whirlpool stored 302,452/day (was ~9k) | F-030 |
| T10 | `tee_frames_dropped_total{reason="channel_full"}`, `tee_sink_seq_gap_frames_total` (7d per-pod max) | source channel_full up to 457,632 per prod pod (staging-indexer); staging sink seq gaps up to 47,910 per pod; no `tee_*` alert rule | F-031, F-032, F-033 |
| T10 | `tee_frames_dropped_total{consumer="staging-indexer"}`, `tee_sink_seq_gap_frames_total{namespace="staging"}`, `tee_sampler_decisions_total` (**2026-10-23 14:00Z**, prod `1fbc17121` pod `…8gqbb`, staging `60fc27790` pod `…dhttj`) | channel_full 0 and lagged 0, 24 h and 7 d per-pod max on 24 prod pods; daily channel_full 10-09/10/11 = 3.10 M / 3.62 M / 4.83 M (5.3 / 6.5 / 10.5 % of tapped), 0 every day since 10-13; staging seq gaps tracked the source daily within 0.1 % (10-09 3,104,801 vs 3,101,740) then 0 (structurally, sampled); forwarded 244.6/s of 705.3/s tapped; staging rx 1.70 MB/s (~7 KB/frame); source restarts 1 to 6/day | F-031, F-032 (DONE), F-033, F-034 |
| T9 | `st_indexer_trade_duplicate_lane_pairs_total` | ~36/h (435 in 12h); live/live within_batch 202, live/committed 71, gap_heal/committed 260 | F-040, F-039 |
| T13 | `st_indexer_heal_rows_unjudged_total`, dedup probe failures | heal lanes 0; live/before_first_flush 1,291; probe failures 0 | F-041 |
| T31 | `st_indexer_rollup_shadow_total{check="rollup_vs_raw"}` 15h | agree 7,611 / disagree 283 (3.6%) / error 200 | F-072 |
| — | `x_api_breaker_open` | 1 on all 3 prod series (2 st-api, 1 indexer) | F-082 |
| — | `x_api_breaker_open{lane}` (2026-10-23 13:57Z, prod `1fbc17121`) | 1 on all 3 prod series (st-api ×2 `api_x_tracker`, indexer ×1 `indexer_x_stats`); `min_over_time(max by (lane)(…)[7d:1h])` = 1 both lanes, 18 d retention window all 1; `ALERTS{alertname="XApiBreakerOpen"}` firing 3 prod + 2 staging, live receivers `ops-webhook, glitchtip-bridge, slack-thread-bridge` | F-082 |
| T46 | `st_indexer_log_truncated_events_total{venue,channel}` 15h to 09:18Z | pump_fun cpi 75,572 vs log 44,991 (30,581 lost); pumpswap cpi 313,433 vs log 179,588 (133,845 lost), ~29x the 09-30 PumpSwap reading | F-099 |
| T47 | `st_indexer_window_tracker_points`, `_capacity_points`, `st_indexer_memory_current_bytes` (09:25Z, pod `…xnq7j`, 15.7h) | points 20,866,105 · capacity 42,875,840 (ratio 2.05); points flat 20.87-21.08M from 21:25Z while capacity 29.8M → 42.9M and memory 15.12 → 17.19 GB; every pod starts at ~1.44 | F-230, F-100 |
| T47 | `st_indexer_registry_side_map_entries{map}`, `st_indexer_column_entries{column}` | bc_pda_cache 653,287, pumpswap_pools 41,572, orientation 38,800, canonical 16,325, proven 14,340, closed_mints 2, windows 116,068; columns new 355,249 / final_stretch 12,948 (13,063 at 09:29Z, from 1,315 at 19:29Z) / migrated 49,411 | F-124, F-125, F-145 |
| — | `st_indexer_card_evictions_total{reason}`, `st_indexer_cgroup_usage_ratio`, card count | emergency 4, budget 47,137, cold 67; cgroup 0.8006; cards 600,019 | F-100 |
| — | `rt_canary_tape_rows` 24h | checked 1,077,945 / missing 610 (0.057%) | F-112 |
| T50 | `st_indexer_commit_stale_price_total{writer}` | other 53,843 · trade 35 · metadata 3 · reconciler 1 · others 0 | F-126 |
| — | `st_indexer_holder_durable_count_divergence_total` | agree 1,202 · within_10pct 24,242 · diverged 13,194 (34%) | F-123 |
| — | `st_indexer_holder_durable_count_divergence_total`, `st_indexer_holder_durable_verdicts_total{reason}`, `st_indexer_lane_enabled{lane="holder_durable_observe"}` (2026-10-26) | Go flat / 0 when `HOLDER_DURABLE_TRUST=off` (st#3950, TRE-7174 phase 2; ran off on prod 10:10-11:24Z, then reset to shadow by promotion st#3994). Last 7 d of verdicts to 10-25: trusted 57,068 · not_complete 27,498 · epoch_mismatch 5,211 · read_failed 965 · no_meta 704 · partial_book 632. Re-armed only under TRE-8130 | F-123, F-211 |
| T30 | `st_indexer_history_rebuild_total{lane="trade_backfill"}` | done 21,119 · deadline 1,594 · failed 535 (8.4% unfinished, ~3,250/day); only these three outcomes exist | F-147, F-179 |
| — | `st_indexer_supply_drift_total{direction,magnitude}` | 3,354 in 15.7h: burn 3,253 (2,249 ≤ 1.0001x), mint 102, unclassified 0 | 03-state U-3 |
| — | snapshot flush failures / fence rejections (`max_over_time` 7d) | only pod `…7m87k` (states 9, cpmm_watch 1, fence 1; Redis OOM 09-28 02:40Z); 0 on all 16 later pods; redis-0 used/maxmemory 0.852 | 03-state U-2, F-148 |
| — | kubectl: st-indexerd requests and node allocation | requests 3 CPU / 13824Mi, limit 7 / 20Gi; node …vmss000005 at 47% CPU / 55% memory requested | F-052 |

### Phase 4 re-check 2026-10-03 (pod `st-indexerd-7dd66499b7-cw9c7`, `9708c2e71`, up 12:49Z, read ~14:00Z)

| Metric | Query | Result | Finding |
|---|---|---|---|
| T13 | `sum by (lane, reason) (st_indexer_heal_rows_unjudged_total{namespace="trenchers"}) > 0`; same for `already_in_table` | unjudged: only `live/before_first_flush` 945 (the live tail, read with `lane!="live"`); already_in_table catch_up/committed 12, catch_up/old_partition 31 | F-041: filters still hold |
| T25 | `sum by (stage) (st_indexer_decode_funnel_total{namespace="trenchers", stage=~"writer_send_failed\|writer_sent\|stored"})` | writer_sent 1,032,472 · stored 1,032,079 · writer_send_failed 0 | F-156: not observed |
| T9 / collisions | `sum by (scope,kept_lane,dropped_lane) (st_indexer_trade_duplicate_lane_pairs_total{namespace="trenchers"})`; `st_indexer_trade_key_collisions_total` | both pair series 0; collisions series absent (never incremented) | F-153 fixed from the cutover; U-13 (F-039) first post-cutover reading 0 in ~1.2 h |
| (existing) | `st_indexer_ch_inserts_total{outcome="failed"}`, `st_indexer_ch_dedup_probe_failures_total` | 0 failed of 10,070 committed; 0 | — |
| T52 | — | **still PROPOSED** (not in code at `9708c2e71`) | F-156 |

## Baselines captured BEFORE the telemetry (for comparison)

Measured 2026-09-23/24 with what already existed, so the new numbers have something to be compared against:

| Quantity | Value | Source |
|---|---|---|
| Stream A full-replacement filter writes | 178 in 356s (every 2.0s, ~43k/day) | Loki count of `LaserStream filter update written` |
| Frames through handlers | 652/s | `rate(st_indexer_ingest_handler_updates_total[1h])` |
| Handler busy, all lanes | 0.36 cores | `rate(st_indexer_ingest_handler_busy_seconds_total[1h])` |
| Queue depth max 24h per lane | 291 / 29 / 25 / 43 | `max_over_time(st_indexer_ingest_queue_depth_lane[24h])` |
| Ingest lag p50 / p99 / p99.9 | 1.4s / 11.5s / 54s | `st_indexer_ingest_lag_ms` histogram, 1h |
| Duplicate keys at the writer | within 34,200 / across 372 (~34h) | `st_indexer_trade_duplicate_keys_total` |
| Staging tee loss | total_gap 121,568 (09-23) | staging Loki `tee: SEQ GAP` |
| Prod tee `sink lagged` WARNs | 0 in 24h | prod Loki |
| Skipped slots / phantom rows | 134 slots (0.06%) / 370 rows in 24h | public RPC `getBlocks` + `pulse.trades` |

---


### Results 2026-10-23 batch 04 prod check (`1fbc17121`, pod `st-indexerd-c4b764d49-8gqbb` up 12:39Z, read 13:59-14:08Z; fixing-linear-50 batch 04, session 39c472f5)

| Series | Reading | Finding |
|---|---|---|
| T13 `sum by (lane, reason) (st_indexer_heal_rows_unjudged_total{namespace="trenchers",pod="st-indexerd-c4b764d49-8gqbb"})`; `increase[24h]` all pods | this pod: all 30 cells 0 (incl. `live/before_first_flush`); 24 h over 5 boots: every non-live cell 0, `live/before_first_flush` 1,653 (`...549tf` 701, `...8v9h4` 933; live tail above the band) | F-041 DONE |
| T13 `sum by (lane, filter) (st_indexer_heal_rows_already_in_table_total{namespace="trenchers"})` | this pod catch_up/committed 3, seven_day_backfill/boot_band 1; 24 h gap_heal/boot_band 62,638 (`...7qtp9`), catch_up/committed 86, catch_up/boot_band 3 | F-041 |
| `st_indexer_ch_dedup_probe_failures_total`; `st_indexer_gap_walk_preexisting_rows_total`; `st_indexer_gap_walk_probe_failures_total` | 0 on all 5 pods; 4,193-104,774 per pod; 0 | F-041 |
| `st_indexer_ch_inserts_total{outcome}` (this pod); `st_indexer_trades_fold_proof_total{lane="live"}` | committed 11,699 / failed 0; proven 1,096 / unproven 0 | F-041 |
| ClickHouse `count() - uniqExact(slot, signature, event_index)` per `pulse.trades` partition | 20261021 0 (22,055,447 rows), 20261022 0 (20,884,124), 20261023 0 (10,233,391) | F-041 |
| ClickHouse `mint_daily` vs canonical raw (`LIMIT 1 BY mint, signature, event_index`, `ohlc_side_pool=0`), top-40 mints in restart windows | 10-23 12:37-12:44Z day 20261023: 40/40 agree, 461,401 = 461,401, vol mismatch 0; 10-22 19:28-19:46Z + 21:34-21:42Z day 20261022: 40/40, 938,812 = 938,812, vol 0 | F-041 |
| `system.query_log` INSERT INTO `pulse.trades` 12:20-13:30Z | all from writer with token: live, restart_replay 29,822 rows/2 inserts, mixed live:1604+restart_replay:339, gap_heal 2 (old lane); 0 errors, 0 token-less; `DuplicatedInsertedBlocks` 0 in 3.16 d uptime | F-041, F-163 |
| `st_indexer_ch_log_records_total{outcome,table}` (issue 10, this pod) | trades appended 1,110 = acked 1,110; replayed shed_ranges 1 (10 rows); `st_indexer_ch_log_unacked_records` 0, `_replay_backlog_bytes` 0, `_enabled` 1; 24 h: wt.token_identity quarantined_deterministic 3,222 (st#3827 not yet in prod image) | F-041 (issue 10 TRE-7388) |
| `st_indexer_counters_reconcile_cells_total{outcome}` 24 h; `_mismatch_fields_total{field}` | agree 3,481,733 / disagree 2,529; fields fees 2,327, vol 1,087, trades 42, buys 50, sells 42, fp 42; ledger 20261022 `reconcile:mismatch` 41 cells all agree with raw now | F-041 (issue 1 TRE-6074) |
| T24 `st_indexer_gap_heal_rebuild_breaker_open` (see also the T24 results row above) | 0 opens/24h, open 0.0 %, deadline 60 / refused 0 per 24h | F-048 FIXED |
| T10 (see the T10 results row above) | prod channel_full 0 for staging since 10-12 13:15Z | F-032 DONE |
| T5 + rules API (F-063): see the dated rules-API row above; T78 backtest 0 fires over 7d/22 pods | st#3876 merged to dev 2026-10-24 13:08:50Z; applied to prod ~13:20Z; rules API 13:25:09Z health ok, inactive, 0 fires, expression empty; 851 BlockMeta frames / 122,575 venue tx per 3m | F-063 FIXED |
| T8 `bot_trades.trigger_slot` / `trigger_signature`, live, 7 d to 10-22 10:22Z (pre-cutover prod; Supabase MCP points there) | signal buys 588/588, manual buys 74 NULL; sells 704/855, 151 NULL all frame-less (manual 83, write_off 11, stale_profit 30, dead_token 9, max_hold 1, heartbeat re-arm 17); chain join 0 skipped of 1,197 | F-005 DONE for frame-driven legs |

## Finding → measurement map (every finding, 2026-09-25)

Anand, 2026-09-25: "we need metrics in every finding so that we can play with numbers instead of assuming". Every
finding in `FINDINGS.md` is listed with how it is (or will be) measured. **kind**: `T<n>` = a catalogue metric above;
`existing` = a series already live in prod that nobody had linked; `NEW T<n>` = proposed below; `query` = answered by
joining metrics/tables we have; `check` = cannot be a runtime metric (code, config or CI), so the named check replaces it;
`n/a` = retracted or resolved.

| Finding | Sev | kind | Measured by |
|---|---|---|---|
| F-001 | S1 | T7 | catalogue · FIXED (TRE-6086 confirmation gate), re-verified 2026-10-23: 0 rows / 7 d, 1,548 skipped slots → 0 stored rows |
| F-002 | S1 | query | T7 (phantom rows stored) joined to T8 (`bot_trades.trigger_signature`) and to candles/daily MVs by signature: how many phantom rows reached a bot or an aggregate |
| F-003 | S1 | query | T8 `trigger_slot` joined to T7 skipped slots: every bot position opened on a slot the chain skipped |
| F-004 | S2 | query | T8 exits within 10s of a T7 phantom row vs baseline |
| F-005 | S3 | T8 | catalogue; DONE for frame-driven legs 2026-10-23 (batch 04), heartbeat exits = OQ-S34 |
| F-006 | S3 | T7 | catalogue |
| F-007 | S3 | NEW T26 | `st_indexer_slot_audit_missing_slots_total{chain_verdict=skipped|confirmed|unknown}`: J1 "missing" slots split by the T7 `getBlocks` verdict |
| F-008 | S3 | T27 | built (`st_indexer_ingest_breaks{kind,status}`); baseline by hand 2026-09-25: 126,555 `slot_missing_rows` + 2,893 `phantom_finalized` + 545 `recount_delta` + 32 + 13 + 1 rows, ALL `open`, oldest 2026-09-09 |
| F-009 | S2 | T17 | catalogue |
| F-010 | S2 | existing | `st_indexer_stream_provider_active` (index of the live provider; one provider configured = no failover). Config, not a rate |
| F-011 | S2 | T12 | catalogue |
| F-012 | S2 | T12, T21 | catalogue |
| F-013 | S2 | T15 | catalogue |
| F-014 | S3 | T15 | `tee_sink_connects_total{source}` on staging/ft-1 against prod indexer restarts |
| F-015 | S4 | check | not a runtime metric: CI/policy check that `svc/st-indexerd` is not `type: LoadBalancer` with a public IP |
| F-016 | S2 | T5, T11 | catalogue |
| F-017 | S2 | T5 | catalogue |
| F-018 | S2 | T25 | catalogue |
| F-019 | S3 | T25 | funnel `venue` label is the decoding program; `pulse.trades.venue` stays the brand |
| F-020 | S3 | T3 | catalogue |
| F-021 | S4 | T2 | catalogue |
| F-022 | S4 | T6 | catalogue |
| F-023 | S3 | T4, T16 | catalogue |
| F-024 | S3 | T1 | catalogue |
| F-025 | S4 | T14 | catalogue |
| F-026 | S4 | check | doc hygiene, no metric |
| F-027 | S3 | T1 | latency comes from T1 queue wait + delivery lag; `ingest_time` is not usable |
| F-028 | S3 | check | daily DB check: `bot_trades` paper rows whose `slot` is not a plausible slot (outside chain slot range) |
| F-029 | S2 | NEW T28 | `st_indexer_trade_mint_is_quote_total{venue}` at `send_trade_and_stamp`: a row whose mint is a quote mint (WSOL/USDC/USDT/USD1) |
| F-030 | S4 | existing + T25 | `st_stream_a_venue_bytes_total` (bytes paid per venue) vs T25 `parsed` (fills that came out of them) |
| F-031 | S3 | T10 | catalogue |
| F-032 | S2 | T10 | catalogue; DONE 2026-10-23 (batch 04); sink series blind under sampling, OQ-S31 |
| F-033 | S3 | T10 | catalogue |
| F-034 | S2 | T15 | catalogue |
| F-035 | S2 | NEW T35 | `tee_sampler_forwarded_total{kind=mint|router_whole}` on the tee server |
| F-036 | S4 | check | unit test: the tee allowlist, `ROUTER_QUOTE_SKIP` and the quote-price seed list must be equal (one source of truth) |
| F-037 | S3 | T16 | catalogue |
| F-038 | S3 | T15 | catalogue |
| F-039 | S2 | T9 | catalogue |
| F-040 | S2 | T9 | catalogue |
| F-041 | S3 | T13 | catalogue; DONE 2026-10-23 (batch 04) |
| F-042 | S4 | check | unit test: every write path builds `event_index` from `EVENT_INDEX_BANDS`, no literal offsets (source scan) |
| F-043 | S2 | T12, T18 | catalogue |
| F-044 | S2 | T18, T20, T22 | catalogue |
| F-045 | S2 | T17 | catalogue |
| F-046 | S2 | T17, T23 | catalogue |
| F-047 | S3 | T24 | catalogue |
| F-048 | S3 | T24 | catalogue |
| F-049 | S3 | existing + T15 | `kube_pod_container_status_restarts_total{namespace="staging",container="st-indexerd"}` + T15 tee reconnects |
| F-050 | S4 | existing | answered (F-050); `helius_stream_bytes_total{stream}` shows 3 concurrent subscriptions |
| F-051 | S4 | NEW T34 | `helius_rpc_requests_billed_total` (from the Helius admin API the credit monitor already polls) next to `sum(helius_rpc_calls_total)`; the difference is unmetered calls (~1.75M/day on 09-25) |
| F-052 | S4 | existing | `container_cpu_usage_seconds_total` / `container_memory_working_set_bytes` vs `kube_pod_container_resource_requests` |
| F-053 | S2 | existing + T12 | `kube_pod_start_time` count per week + T12 `handover_gap_slots` per restart |
| F-054 | — | n/a | retracted |
| F-055 | S3 | T12 | `st_indexer_handover_total{outcome}` |
| F-056 | S4 | check | CI flake tracking, no runtime metric |
| F-057 | S3 | T25 | `raydium_cpmm` `parsed` vs `registry` across a deploy window |
| F-058 | S2 | T20, T22 | catalogue |
| F-059 | S2 | T22 | catalogue |
| F-060 | S4 | T20, T22 | catalogue |
| F-061 | S2 | T19 | catalogue |
| F-062 | S2 | T19 | per-stream silence alerts |
| F-063 | S3 | T19, T78 | per-stream silence alerts · **corrected 2026-10-03:** the per-stream alerts (HeliusStreamA/BSilent) key on `helius_stream_bytes_total`, which keeps flowing when BlockMeta arrives without transactions, so they do NOT cover F-063; needs a T5-based "BlockMeta but no transactions" rule · **2026-10-23: built as T78 `HeliusStreamABlockMetaOnly`, st#3876 merged to dev 2026-10-24 13:08:50Z, applied to prod ~13:20Z, rule health ok 13:25Z, 0 fires; F-063 FIXED** |
| F-064 | S3 | T15 | `tee_sink_connects_total{outcome}` |
| F-065 | S3 | T19 | `HeliusStreamBSilent` |
| F-066 | S1 | NEW T29 | `st_indexer_pumpswap_canonical_pool_refused_total`: a PumpSwap fill refused as secondary on the pool the migration named canonical (should be 0 after #2714) |
| F-067 | S2 | T22, T23 | catalogue |
| F-068 | S2 | T22 | catalogue |
| F-069 | S3 | existing | `st_indexer_pumpswap_deferred_{parked,replayed,promoted,dropped,hint_retries}_total` |
| F-070 | S4 | T12 | fixed; T12 itself |
| F-071 | S3 | NEW T30 | ~~`st_indexer_history_rebuild_total{outcome=done|timeout|blob_scan}` + `_seconds` histogram~~ → `st_indexer_history_rebuild_total{lane=trade_backfill,outcome=done|deadline|failed}` (no histogram; corrected 2026-10-03, retired F-135) |
| F-072 | S3 | NEW T31 | `st_indexer_rollup_parity_checked_total` / `_mismatch_total`: sampled mints, rollup vs raw |
| F-073 | S4 | T30 | requeue count per mint in the history-rebuild counter |
| F-074 | S4 | n/a | build conflict, resolved |
| F-075 | S4 | T22 | `st_indexer_gap_walk_preexisting_rows_total` |
| F-076 | S2 | T20 | `st_indexer_watermark_loss_floor_total{outcome}` |
| F-077 | S3 | NEW T32 | `st_indexer_venue_verdict_superseded_total`: a reconciler verdict dropped because a migration landed after it was read |
| F-078 | S3 | T22 + T23 | gap-queue results vs store-rule refusals |
| F-082 | S3 | existing | `x_api_breaker_open{lane}` (works); routing fixed 10-09 (st#3257: `tier: app` → `slack-thread-bridge` → `#alert-and-monitering`); remaining defect is the X plan 402 (billing decision) |
| F-083 | S3 | T33 | add `txs_undecodable` to `CH_WRITER_TABLES` so `st_indexer_ch_last_insert_timestamp_seconds{table="txs_undecodable"}` and `st_indexer_ch_inserts_total` exist; + `st_indexer_undecodable_buffered_rows` gauge |
| F-081 | S3 | T25 | catalogue |
| F-084 | S2 | existing + T44 | `program_watch` upgrade edge exists for the 10 launchpads only; proposed: same series for every decoded program (decoder-drift plan layer 1) + a delivering alert route. NOT built |
| F-085 | S3 | T43 (+ SQL) | `countIf(token_decimals = 0) / count()` per venue per day on `pulse.trades` (1.7% on 2026-09-26); proposed `st_indexer_trade_decimals_source_total{venue,source}` at the writer. NOT built |
| F-086 | S4 | check (SQL) | since the 10:37Z prod deploy, per-row `quote_trust`: `countIf(quote_trust = 'outside') / countIf(quote_mint != '')` per venue per day (26/110 in the first hour). No new metric needed |
| F-087 | S3 | T42 (+ SQL) | now: mayhem mints (last 24h, `trades.is_mayhem = 1`) joined to `token_card FINAL` by `supply_resolved` (5,220 unresolved = 1B fallback on 2026-09-26); proposed gauge `st_indexer_mc_denominator_fallback_cards{venue,mayhem}`. NOT built |
| F-096 | S2 | T40 (+ SQL) | now: graduations 4d→1d ago joined to trades with `pool != ''` at/after graduation, by graduation venue (LaunchLab 2.3% on 2026-09-26); proposed `st_indexer_graduate_dark_total{venue,target_dex}` = graduates with no destination pool known N minutes after migrating. NOT built |
| F-091 | S4 | T41 (+ SQL) | `pulse.graduations` joined to `pulse.pools` on mint: share of rows whose `target_dex` has no pool of that venue (pump.fun v1 100% on 2026-09-26) |
| F-099 | S2 | T46 + T77 (LIVE; fixed by st#3155 from slot 454906857) | `st_indexer_truncated_trades_recovered_total{lane="live"}` must equal T46 `cpi − log` and `st_indexer_truncated_recovery_mismatch_total` must be 0 (2026-10-23: 48,089 pf + 20,015 ps / 24 h, mismatch 0); `lossy_txs` keeps counting the log channel and never reads ~0. Pre-cutover history `tracked_with_gaps` by decision (TRUNCATION_REFILL=0) |
| F-176 | S2 | query | ClickHouse two-lane split per slot: `countIf(maxIf(block_time, ix_name NOT LIKE 'pumpswap%') < minIf(block_time, ix_name LIKE 'pumpswap%'))` over slots holding both lanes (2026-10-03: 797/2,991 = 26.6% early, 1 late, 0 ≥2 s); plus a 25-slot public-RPC `getBlockTime` spot check (21/25 equal, 4 early on PRESSURE). Target after the fix: 0 early, 25/25 |
| F-177 | S2 | NEW T57 | live CONFIG vs manifest check for the excluded StatefulSets; `redis_memory_used_bytes / redis_memory_max_bytes` already live (85.2% on 2026-10-03) |
| F-178 | S2 | existing + T55 | `helius_credits_used` 259.97 M / `helius_credits_limit` 200 M, `helius_credits_remaining` 0 (2026-10-03 08:34Z); cap behaviour = T55 |
| F-179 | S2 | query + NEW T74 | `system.query_log` `exception_code = 159` by day and client (1,000-2,400/day); per-mint attribution = T74 |
| F-180 | S3 | T54 MERGED dev st#3882 | metric-exists CI check (merged dev 10-24, awaits promotion) + lazy counters rendered at zero (design note) |
| F-181 | S3 | existing + T56 | `increase(kube_pod_container_status_restarts_total{pod="tempo-0"}[7d])` = 57; `otelcol_exporter_send_failed_spans{exporter="otlp/tempo"}`; producer = T56 |
| F-182 | S3 | existing + T78 | `predict_linear(kubelet_volume_stats_available_bytes{namespace="trenchers",persistentvolumeclaim="clickhouse-data-clickhouse-0"}[7d], 14*86400)`; 5.0-6.2 GB/day on 2026-10-03; 2026-10-23: 66.58 GiB free, -7.91 GiB/day (deriv 7d), 8.4 d to full; alert T78 `ClickHouseDiskFull14d` (st#3872) |
| F-183 | S4 | query | `system.part_log` `event_type='MutatePart' AND table='txs_undecodable'` per day (144,162 / 45.25 GiB on 2026-10-03) |
| F-184 | S4 | existing | `ClickHouseAsyncMetrics_MaxPartCountForPartition` (357) and `system.parts` per partition on `disk_name='blob'` |
| F-185 | S4 | query | `system.parts WHERE table='candles_1s' AND delete_ttl_info_max < now() AND active` |
| F-186 | S3 | check | `gh run list -w k8s-drift-check.yml` success rate (3 of 25 on 2026-10-03) and the `EXCLUDE_BASENAMES` list |
| F-187 | S4 | check | ops MCP `ops_overview` returns no ENOTFOUND |
| F-188 | S4 | existing | `sum by (reason) (increase(promtail_dropped_entries_total[24h]))` (1,414 on 2026-10-03; 0 on 2026-10-23, 7d = 108 all `ingester_error`); the reason is promtail's generic label for any non-429 4xx; the real cause shows in `loki_request_duration_seconds_count{route="loki_api_v1_push",status_code="400"}` and `loki_discarded_samples_total{reason}`; after st#3871 truncations appear in `loki_mutated_samples_total{reason="line_too_long",truncated="true"}` |
| F-189 | S2 | existing + NEW T58 | `botd_events_lagged_total` (26.34 M/24 h), `ws_useq_anomaly_total{kind="burned"}`, `ws_user_resync_total` (442k/24 h), `http_requests_total{path="/portfolio/holdings"}` (1.13 M/24 h); facts-dropped = T58 |
| F-190 | S2 | query | `bot_trade_failures` reason=insufficient_balance side=sell paper=true per bot per day (71,311/7 d); `bot_trades` with `token_amount = 0` |
| F-191 | S2 | query | `bot_trade_failures` reason=insufficient_balance side=buy paper=false per bot per day joined to `bots.run_state='running'` and `observed_at` age |
| F-192 | S1 | query + NEW T60 | `trade_audit` `error_detail LIKE 'record not found: privy_wallet_mapping%'` per day (103 on 09-26); per-pod misses = T60 |
| F-193 | S2 | query + NEW T61 | `bot_tuners` due-but-unrun count (96 of 162 on 2026-10-03); `ALERTS{alertname=~"Tuner.*"}`; provider 400 body = T61 |
| F-194 | S2 | existing | `increase(http_requests_total{path="/internal/ai/market/guardrails",status="503"}[24h])` (642.7 on 2026-10-03; 272.4 on 2026-10-23, every hit `st_ai_ro: Authentication failed`); 0 after the `st_ai_ro` SQL role exists on prod ClickHouse (secret already set 10-13) |
| F-195 | S4 | query | PostHog `trade:fail` by `reason` vs `trade:execute` per 7 d; `/trade/swap/prepare` 400 share (14.5%) |
| F-196 | S1 | query + NEW T62/T69 | same-pool window query: PumpSwap rows with `virtual_sol_reserves = 0` between V-carrying neighbours per 2 h (62 on 2026-10-03), `post/next_pre` quantiles; 0 after the fix |
| F-197 | S2 | query | `mint_price_summary.max(ath_high)` vs `candles_1m.max(high)` per active mint (66 above / 719 below / 12 sentinel on 2026-10-03) |
| F-198 | S2 | check | per-bucket `sol_usd` served with candles; `quote_price_log` range over the chart window (7.3% over 30 d) |
| F-199 | S3 | existing + NEW T69 | `st_indexer_candle_bridged_total{surface}` / `st_indexer_candle_reads_total` (1.25 on 2026-10-03); cause label = T69 |
| F-200 | S3 | query | closing sells 7 d: `count(position_pnl > 0 AND pnl <= 0)` / `count(position_pnl > 0)` per mode (12.3% live, 17.9% paper on 2026-10-03); 0 after the fix |
| F-201 | S3 | query | `/bots/{id}/stats` win rate vs round-trip recount per bot (TRE-3437) |
| F-202 | S2 | check + query | `pg_constraint` delete rules on `bots` children; orphan `bot_notifications` count (179 on 2026-10-03) |
| F-203 | S4 | query + NEW T63 | `bot_tx_attempts` resolved with `cost_lamports = 0` whose chain payer delta < 0 (10/10 on one wallet); T63 |
| F-204 | S3 | query | open `bot_positions` whose mint has 0 `mint_daily` trades in 7 d (276 on 2026-10-03), split live/paper/archived |
| F-205 | S3 | query | `SELECT lower(email), count(*) FROM users GROUP BY 1 HAVING count(*) > 1` (7 on 2026-10-03) |
| F-206 | S4 | query | `bot_notifications` with `bot_id` not in `bots` per 100k (806 on 2026-10-03; 627 nil UUID) |
| F-207 | S4 | query | `count(*) FROM bot_engine_heartbeat` (247 on 2026-10-03) |
| F-208 | S2 | query | `token_card` versions per active mint: latest nameless once named (1,175), `identity_src = 'unknown'` (4,050), `created_at` drift > 1 d (2,952), graduates with `creator = ''` while `creates.creator != ''` (4,339), launchpad flips (384); all on 2026-10-03 |
| F-209 | S2 | query | active pump.fun cards with `creator != creates.creator` (2,384 on 2026-10-03); 0 after the repair |
| F-210 | S1 | query + NEW T68 | active mints whose newest `holder_snapshots` row is `source = 'largest'` with `top_balances[1] = 793,100,000,000,000` (1,129 on 2026-10-03); served age = T68 |
| F-211 | S2 | query + NEW T67 | 200-mint sample: `sum(balance_raw) > supply × 1.01` on complete books (76/200 on 2026-10-03; **14/200 on 2026-10-26**, owners vs `holders_est` off > 10 % on 136/200); invariant = T67 |
| F-231 | S3 | existing `helius_credits_estimated_total{lane,method}` + `helius_rpc_calls_total` | 7 d mean to 2026-10-26: lane `holder_book` 491,108 credits/day (gPA 335,538 + getSlot 155,558 calls/day); `holder_reconciler` `getTokenAccountsByOwner` 167 calls/day; all lanes 4,119,072/day |
| F-212 | S3 | query + NEW T66 | card/book supply ratio in [900, 1100] (128 on 2026-10-03); dev% > top10% rate = T66 |
| F-213 | S2 | query + NEW T65 | traded mints without a card per 24 h (1,098 on 2026-10-03; 48 with ≥ 20 trades/7 d) |
| F-214 | S4 | check | sample of resolved cards vs `getAccountInfo` supply (13/24 differ on 2026-10-03); card vs book supply > 1% (28.6% of pump.fun graduates) |
| F-215 | S3 | query | `graduated = 1` cards without a `graduations` row (4,517 pump.fun + natives) and the reverse (35 stonkfun, 45 DAMM v2 natives) on 2026-10-03 |
| F-216 | S2 | query + NEW T70 | `max(event_index)` and rows/sig distribution over PumpSwap sigs per slot range (max 2, ≥ 3 rows on 1 of 1,029,624 on 2026-10-03); chain `getTransaction` of multi-Sell bundles; T70 reasons |
| F-217 | S2 | existing + NEW T70 | `decode_funnel_total{venue="pumpswap"}` registry − stored (5.9 M/day) minus dust counters; 3-block chain diff of known-pool non-dust fills (2/68 absent on 2026-10-03) |
| F-218 | S2 | existing + NEW T71 | `st_indexer_pumpswap_deferred_replayed_total` / `deferred_parked_by_scope_total` (7 / 1,091,174 on 2026-10-03); `deferred_dropped_total{reason}` |
| F-219 | S4 | query | `system.errors` `CANNOT_PARSE_INPUT_ASSERTION_FAILED` count stops growing after the ledger INSERT emits a literal (9,134 on 2026-10-03) |
| F-220 | S2 | query + NEW T73 | `rakeback_claims WHERE status IN ('pending','sent') AND signature IS NULL AND created_at < now() - 10 min` (1 on 2026-10-03) |
| F-221 | S2 | query + NEW T73 | `rakeback_claims` failed with `insufficient balance%` / `insufficient funds for rent` per day (45 + 38 lifetime); payer `getBalance` vs max claimable |
| F-222 | S3 | check | 12-row sample of `wallet_deposits.delta_lamports` vs chain pre/post delta (6/6 withdrawals off by 5,000; 1 sign error) |
| F-223 | S3 | query | `user_positions` with `total_bought_tokens = 0 AND total_sold_tokens > 0` (30 pairs, 6.132 SOL on 2026-10-03) |
| F-224 | S3 | query | `user_positions WHERE mint = 'So111…'` (4 open on 2026-10-03); `trades WHERE token_mint = 'So111…'` (19) |
| F-225 | S3 | check | `trades.price_usd` NULL share (86% of buys on 2026-10-03); realized USD recomputed at fill rate vs served |
| F-226 | S1 | query + NEW T75 | board cards' served 5m counts vs `pulse.trades` over `(T0−300, T0]` (16 of 225 over by > 10% on 2026-10-03); sweep gauges = T75; **2026-10-03 13:20:16Z re-run: 15 of 221 over** (`fixing-linear-50/f226/board_check.sh` + `compare.py`) |
| F-227 | S3 | query | per mint: served 5m buys/sells/volume vs ClickHouse legs and gross volume; share of signatures with both a `pumpswap_buy` and a `pumpswap_sell` (3,227 of 3,445 on PEXRA) |
| F-228 | S3 | query + NEW T76 | board cards violating `tx == buys + sells + 1` (5 of 225 on 2026-10-03); counted tally above displayed; T76 |

Coverage: F-001..F-091 minus retracted/unused, every one with a measurement or a named check, EXCEPT F-088 and F-089 (Phase 4, added by another session 2026-09-26; not yet mapped here).

### Results 2026-09-27 prod deploy `ce0df48df` (#2788 + #2790)

| Metric | Before (09-26) | After |
|---|---|---|
| `st_indexer_handover_pause_ms` | 7,610 | **4,076** |
| `st_indexer_handover_gap_slots` | 0 | 0 |
| `boot_phase_ms{schema_ensure}` | 2,874 | **1,158** (full DDL, `ran/no_record`) |
| `boot_phase_ms{takeover_delta}` | 2,169 | **101** |
| `boot_phase_ms{leader_boot}` | 7,411 | 3,865 |
| `boot_phase_ms{holder_seed_wait}` | n/a | 0 (seed 1,170 ms overlapped) |
| `st_indexer_handover_freeze_ms` (T36) | n/a | -1 (old pod lacked `last_publish_ms`; real from next deploy) |
| T37 late frames (first ~6 min) | n/a | 4 of 222,180, all `distance=0`; max distance 0 |
| `st_indexer_lane_blockmeta_slot` skew | n/a | 0 |

### T37 result → K (prod, 13.9 h after the 09-27 16:50Z deploy, read 2026-09-28 06:41Z)

| distance | late frames | share of 39,218,080 tx frames |
|---|---|---|
| 0 | 281 (steady, ~2-20 per 10 min) | 7.2e-6 |
| 1 | 0 | 0 |
| 2 | 0 | 0 |
| 3_8 | 865, ONE burst 2026-09-27 ~22:07Z (max distance 6) | 2.2e-5 |
| gt8 | 0 | 0 |

All late frames together are 2.9e-5 of the stream, under the 1e-4 (p99.99) bar, so by §4.3 `K = max(1, p99.99) = 1`
(not 0: distance-0 stragglers exist, ~20/h, and K=0 would send each one through the healer). The single 3-8 burst is not
covered by K=1; a cutover landing inside such a burst (one ~2 min event in 14 h) sends its stragglers to the healer
(healed, never doubled). Local stall at the same minute (slow-handler WARNs on all 4 lanes, a bootstrap snapshot dropped
by the memory guard); T37 counts at the socket in stream order, so the lateness itself is the provider's delivery order.
**Decision: `ST_CUTOVER_STRAGGLER_SLOTS` default stays 1** (design default); re-read at 24 h+ before 2c-4 is flipped on.
Freeze floor at K=1 per design §5: ~0.55-0.75 s.

### Results 2026-09-29 20:44Z prod deploy `955303912` (today's path; F-146 fix + 2c-5a in the new pod)

| Metric | 17:58Z deploy | 20:44Z deploy |
|---|---|---|
| `handover_pause_ms` | -1 (no record, F-146) | **3,267** |
| `handover_freeze_ms` (T36, first real reading) | -1 | **3,614** |
| `handover_gap_slots` | -1 (152 healed) | **0** |
| `boot_phase_ms{schema_ensure}` | 1,483 (`ran/ddl_changed`) | **74** (`skipped_fingerprint`) |
| `boot_phase_ms{leader_boot}` | 4,586 | 2,972 |
| old pod drain | 6.6 s | 2 s |
| `progress_publish_total{published}` | n/a | 115 in first ~40 s |

### Results 2026-10-01 15:07Z: first real cutover (`6f9d02d15`)

| Metric | Value |
|---|---|
| outcome | transferred (LIVE IN PLACE) |
| `handover_freeze_ms` | **1,823** |
| `handover_pause_ms` | 1,678 |
| `cutover_phase_ms{wake}` | 2 |
| `cutover_phase_ms{post_transfer_boot}` | **1,668** (F-168) |
| `cutover_post_transfer_step_ms` | wallets 687, writer 532, fanout 221, cpmm_watch 213, rest 12, schema 0 |
| `cutover_phase_ms{held_apply}` | 5 (1,529 held frames) |
| `cutover_phase_ms{first_publish}` | 120 |
| `cutover_card_divergence` | 99 of 180 |
| prep parts at transfer | schema, holder_seed, redis, postgres, wallets = 1; program_watch = 0 |
| SQL proof (N±300 slots) | 22,575/22,575 and 20,003/20,003 rows/keys |

### Results 2026-10-01 16:01Z: second cutover, F-168 live (`ce850fbeb`)

| Metric | 15:07Z (before F-168) | 16:01Z (F-168) |
|---|---|---|
| outcome | transferred | transferred |
| `handover_freeze_ms` | 1,823 | **656** |
| `handover_pause_ms` | 1,678 | **289** |
| `post_transfer_boot` | 1,668 | **277** |
| steps (fanout / writer / cpmm_watch / wallets) | 221 / 532 / 213 / 687 | 78 / 1 / 185 / 10 |
| prep_ready | false | true |
| held frames | 1,529 | 915 |
| gap slots | 0 | 0 |
| duplicate keys N±300 | 0 | 0 |
| card divergence | 99/180 | 115/180 |

### Results 2026-10-01 18:00Z: third cutover (`531be67ba`)

| Metric | Value |
|---|---|
| `handover_freeze_ms` | **463** |
| `handover_pause_ms` | 301 |
| `post_transfer_boot` | 283 (fanout 73, writer 0, cpmm_watch 204, wallets 4, rest 1) |
| held frames | 0 (held_from 0) |
| gap / duplicates | 0 / 0 |
| card divergence | 119/180 |

### Results 2026-10-01 19:22Z: fourth cutover, F-169 live (`42b02ff1b`)

| Metric | Value |
|---|---|
| `handover_freeze_ms` | **335** |
| `handover_pause_ms` | 203 |
| `post_transfer_boot` | **19** (fanout 3, writer 1, cpmm_watch 4, wallets 8, rest 1) |
| held frames | 178 |
| CPMM after-transfer re-read | added 0 |
| gap / duplicates | 0 / 0 |
| card divergence | 123/180 |

Trend: 1,823 → 656 → 463 → **335 ms**.

