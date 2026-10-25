# Metric-backed open findings: 63 issues in 13 batches

**Created 2026-10-23.** Source: `../FINDINGS.md` (rows + "Linear tracking"), `../TELEMETRY.md` (catalogue + measurement
map), Linear (assignee Sahil Gill, read 2026-10-23). Of the 191 program tickets, 142 are open; **63 of those have a metric
that is live in prod** (T-id in the catalogue with status LIVE, or an `existing` series). Those 63 are the ones a session
can solve with a before/after number. The other 79 open tickets (metric only proposed, SQL-query-only, check-only, or
nothing) are NOT in this plan.

**One session = one batch = 5 issues, worked in parallel (one agent per issue).** Each batch mixes code areas so its five
fixes do not touch the same files. Prompt: `PROMPT-BATCH-TEMPLATE.md` + the batch table below. Rendered prompts:
`PROMPT-BATCH-NN.md`.

**Claim protocol** (also in every prompt): a session owns an issue only after it has (1) found no claim on the Linear issue, in this file, as a worktree `st-wt-<tre-id>` or as an open PR titled with the TRE id, and (2) written its claim in Linear (comment + In Progress), in this file (`[~] <session id> <UTC>`, committed), and only then created the worktree. A row held by another session is skipped, never taken over.

**Status column** is this plan's ledger (Linear stays the source of truth). Keys: `[ ]` not started · `[~]` in progress
(session id + PR) · `[A]` handed to Anand (already solved / not solvable / needs decision) · `[x]` Anand marked Done.

**"CH program" column** = caveat 1: a ClickHouse redesign issue (`../../clickhouse-optimization/solving/`) that may already
have fixed this in prod. The session MUST re-measure before deciding; if the metric already reads clean, it is "already
solved": comment the evidence, assign to Anand, do not build.

## Batch 01
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-099 pump.fun/PumpSwap trades lost on log-truncated txs (~70k-164k/day) | TRE-5372 | S2 | T46 `st_indexer_log_truncated_events_total{venue,channel}`, `st_indexer_log_truncated_lossy_txs_total` | issue 2 X9: st#3155 `emit_cpi` recovery live since 10-09 (cutover slot 454906857); `TRUNCATION_REFILL=0` permanent (Anand 10-16) | [A] 9c49bbbb 2026-10-23 14:10Z ALREADY SOLVED (st#3155 live from slot 454906857; 24 h lost 48,089 pf + 20,015 ps = recovered live, mismatch 0); pre-cutover history stays tracked_with_gaps by decision; assigned to Anand |
| 2 | F-001 ~370 phantom trades/day stored from skipped slots | TRE-5274 | S1 | T7 `st_indexer_phantom_skipped_slot_rows_total` | issue 3 (TRE-6086): confirmation gate on every table live since 10-08; T7 0 rows after the gate (I3-M10) | [A] 9c49bbbb 2026-10-24 09:50Z ALREADY SOLVED (confirmation gate TRE-6086: T7 0/day x 7 days; 1,548 skipped slots / 25.1 h → 0 stored rows); pre-10-08 history = issue 3 ph5 / issue 12; assigned to Anand |
| 3 | F-194 `/internal/ai/market/guardrails` 503 on every probe: `ST_AI_CH_RO_PASSWORD` unset on prod st-api | TRE-5819 | S2 | existing `http_requests_total{path="/internal/ai/market/guardrails",status="503"}` | none (secret = hand step for Anand) | [A] 9c49bbbb 2026-10-23 14:15Z NOT SOLVABLE (secret set 10-13, but prod CH has no st_ai_ro user: 272.4 x 503/24 h, auth failed 516); hand steps on TRE-5819; assigned to Anand |
| 4 | F-182 ClickHouse local disk fills in ~40-50 days; only alert at 15 % free | TRE-5796 | S3 | existing `kubelet_volume_stats_available_bytes{pvc="clickhouse-data-clickhouse-0"}` (predict_linear) | CH program: prod `default` disk 56.6 GiB free on 10-21 (was 176.6 on 10-12), issue 11 blocked on it; TRE-7075 OOM done | [A] 9c49bbbb 2026-10-23 15:15Z PR st#3872 open → dev (ClickHouseDiskFull14d, T78, Greptile 5/5); URGENT: 66.58 GiB free, full ≈ 11-01..11-04, PersistentVolumeAlmostFull firing since 10-22; disk levers (PVC expand, cache drop, TTLs) = Anand decisions; assigned to Anand |
| 5 | F-061 silent-but-open LaserStream never resubscribed (stream B still alert-only) | TRE-5334 | S2 | T19 (`HeliusStreamASilent`/`BSilent` alerts), `helius_stream_bytes_total{stream}` | none | [A] 9c49bbbb 2026-10-23 14:20Z SOLVED AS FILED (DoD met on 1fbc17121; 14 d: 0 silence stops, 0 silent-but-open stalls A/B/T); B watchdog residual = open st#3845 (recommend take it); assigned to Anand |

## Batch 02
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-039 registry has no signature dedup: duplicate delivery double-counts card, users, bots | TRE-5312 | S2 | T9 `st_indexer_trade_duplicate_lane_pairs_total{scope,kept_lane,dropped_lane}` | issue 1 exact card suppresses duplicate live fills on the CARD (`duplicates_suppressed_total`, ~321/14 h); users/bots path unchanged | [A] 46c1c024 2026-10-23T14:15Z design handed to Anand (slot-aware dedup B recommended, C alt); T9 live>live 0/24 h, latent; no PR |
| 2 | F-045 live misses real trades (~0.04 % residual; ~3 % PumpSwap on 10-03) | TRE-5318 | S2 | T17 `st_indexer_heal_inserted_rows_total{lane,size_bucket}` | issue 3 gate changes what is stored; F-216/217 (TRE-5810/5812) closed 10-12 by Sahil | [A] 46c1c024 2026-10-23T14:15Z ALREADY SOLVED (J7 0 missing in 2/2 h, 0.0003 % on current pod; st#3214 + st#3401); no PR |
| 3 | F-016 stream A re-subscribed every ~2-7 s (filter flaps) | TRE-5289 | S2 | T5 BlockMeta gaps, T11 `st_indexer_stream_filter_writes_total{stream}` | none | [A] 46c1c024 2026-10-23T14:12Z design handed to Anand (A re-rank ≤1/30 s recommended, B cap 1024, C retain demand); a 1,067/h now; no PR |
| 4 | F-082 X API 402 for 30+ days; alert routes to GlitchTip only | TRE-5355 | S3 | existing `x_api_breaker_open{lane}`, `ALERTS{alertname="XApiBreakerOpen"}` | none (billing + routing; likely Anand decision) | [A] 46c1c024 2026-10-23T14:10Z routing already solved (st#3257), 402 = Anand billing decision, no PR |
| 5 | F-188 promtail dropped 1,414 lines/24 h; Loki at 71 % of 1Gi | TRE-5808 | S4 | existing `promtail_dropped_entries_total`, Loki container memory | none | [~] 46c1c024 2026-10-23T14:20Z PR st#3871 open → dev (loki max_line_size_truncate); apply = Anand helm step; assigned to Anand; Greptile 5/5 |

## Batch 03
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-040 duplicate trade keys reach the writer (~36/h residual, live/live ~13/h unexplained) | TRE-5313 | S2 | T9 lane pairs, `st_indexer_trade_duplicate_keys_total` | band cutover (pin 452000000) fixed the bulk; issue 3 gate | [A] 9d5c4b54 2026-10-23 14:13Z explained: live/live 0/24 h, drops = gap_heal fork re-inclusions; residual defects routed to issue 3 + F-039; no PR |
| 2 | F-047 chain catch-up exhausts its budget every sweep; overdue set never empties | TRE-5320 | S3 | T24 `st_indexer_catchup_overdue_cards{set}`, sweep budget counters | none | [A] 9d5c4b54 2026-10-23 14:08Z design cap met, overdue bounded; accept / budget / cooldown decision to Anand, no PR |
| 3 | F-010 no LaserStream failover provider in prod | TRE-5283 | S2 | existing `st_indexer_stream_provider_active` | none (config + Helius spend: likely Anand decision) | [A] 9d5c4b54 2026-10-23 14:07Z not solvable: manifest + secret + spend decision, no PR |
| 4 | F-180 alert rules reference metrics that do not exist | TRE-5791 | S3 | T54 metric-exists check (PROPOSED) + `ALERTS` vs scraped names | none | [A] 9d5c4b54 2026-10-23 16:00Z PR st#3882 MERGED dev 10-24 13:12Z (otelcol rename + T54 check); (c) already solved; ANTHROPIC_BUDGET_USD + lazy-at-zero to Anand; hosted Greptile 5/5 on a772144ece 16:1xZ, one P2 thread fixed + replied, open for Anand |
| 5 | F-184 transfers backfill writes into old partitions frozen on Blob, never merged | TRE-5800 | S4 | existing `ClickHouseAsyncMetrics_MaxPartCountForPartition`, `system.parts` on `blob` | issue 6 DONE (receipts); **issue 9 owns the fix**: `tables/transfers-rebuild-plan.md` (month partitions, merge before cold). Do NOT build a competing fix | [A] 9d5c4b54 2026-10-23 14:10Z not fixed, growing (565 parts); issue 9 owns the fix; options to Anand, no PR |

## Batch 04
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-041 writer dedup window lost on restart; heal replays can double-fold MVs | TRE-5314 | S3 | T13 `st_indexer_heal_rows_unjudged_total`, `heal_rows_already_in_table_total`, `ch_dedup_probe_failures_total` | issue 10 durable write log (TRE-7388) replays with the original dedup token; issue 1 daily reconcile repairs `mint_daily` | [A] 39c472f5 2026-10-23 14:22Z already solved in effect (band + probe + issue 10 + issue 1; residual OQ-S32); assigned to Anand |
| 2 | F-048 gap-heal counter-rebuild breaker flapping | TRE-5321 | S3 | T24 `st_indexer_gap_heal_rebuild_breaker_open`, rebuild failures | issue 1 (TRE-6074) turned the lifetime re-check OFF 10-12 and deleted it 10-16; re-measure first | [A] 39c472f5 2026-10-23 14:15Z already solved (0 opens/24h; TRE-6074 deleted the lifetime read); assigned to Anand |
| 3 | F-063 venue-flatline alert cannot fire when every venue is silent | TRE-5336 | S3 | T19 alerts + T5 BlockMeta continuity | none | [A] st#3876 merged to dev 2026-10-24 13:08:50Z (6f1b43d96, merged by Anand) (HeliusStreamABlockMetaOnly, T78); dry-run `kubectl diff --server-side` of the dev manifest vs prod 2026-10-24 13:10Z adds only that rule (41 lines); applied to prod by Anand ~13:20Z (generation 110); rules API 13:25:09Z health ok, inactive, 0 fires; F-063 FIXED; promotion rides st#3906; OQ-S35 follow-up PR st#3919 → dev opened 2026-10-24 (StIndexerdStalled `pager: call`), merged 2026-10-25 02:56Z (c07338d61), apply pending |
| 4 | F-005 live bot trades: ~5 % still record no trigger | TRE-5278 | S3 | T8 `bot_trades.trigger_slot/trigger_signature` fill rate | none | [A] 39c472f5 2026-10-23 14:55Z done for frame-driven legs (588/588 signal buys, all frame-path sells); heartbeat exits 2.1 % = product decision OQ-S34; assigned to Anand |
| 5 | F-032 staging loses tee frames (channel_full drops at the source) | TRE-5305 | S2 | T10 `tee_frames_dropped_total{consumer,reason}`, `tee_sink_seq_gap_frames_total` | none | [A] 39c472f5 2026-10-23 14:22Z already solved (st#3429 sampling; channel_full 0 for 11 d; OQ-S31); assigned to Anand |

## Batch 05
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-046 live vs heal dust rules: historic healed hours still carry extra dust (cleanup never run) | TRE-5319 | S2 | T17, T23 `store_rule_refused_total` | store rule live; cleanup doc `docs/architecture/dust-cleanup-2026-09.md`; issue 1 reconcile repairs counts | [ ] |
| 2 | F-122 re-adopted cards come back with counters/volume/ATH at zero | TRE-5393 | S3 | T49 `readopted_card_outcome`, `history_rebuild` | issue 1 exact card (card = `mint_daily` base read + deltas) LIVE 10-08; issue 7 ATH column; re-measure T49 first | [ ] |
| 3 | F-022 every tx runs all 17 parsers; 96 % find nothing | TRE-5295 | S4 | T6 `st_indexer_parser_calls_total{outcome}` | none | [ ] |
| 4 | F-033 tee sink gap/restart counters have no alert | TRE-5306 | S3 | T10 sink metrics (emit from staging) | none | [ ] |
| 5 | F-029 1.75 M pre-fix rows with USDC/USDT as the token still in `pulse.trades` (cleanup decision) | TRE-5302 | S2 | T28 `st_indexer_trade_mint_is_quote_total` (0 since fix) | data cleanup = Anand decision; issue 1 reconcile would re-check touched cells | [ ] |

## Batch 06
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-078 gap-queue read-back vs cached dust refusal (fix in prod, unproven) | TRE-5351 | S3 | T22 gap-queue results, T23 refusals | none | [ ] |
| 2 | F-126 multi-writer card fields resolve last-commit-wins (~54k stale-price commits/15 h from "other") | TRE-5397 | S3 | T50 `commit_stale_price{writer}` | issue 1 exact card changed counters/fees/ATH merge; price group unchanged | [ ] |
| 3 | F-071 old mints' full-history reads cannot finish | TRE-5344 | S3 | T30 `st_indexer_history_rebuild_total{lane,outcome}` | issue 1 replaced the lifetime read with daily reconcile + exact card; `counters_rebuild` residual ~1-2 TB/day reopened 10-20; re-measure first | [ ] |
| 4 | F-021 lane 0 hotspot | TRE-5294 | S4 | T2 `st_indexer_ingest_handler_busy_seconds_lane_total{lane}`, queue depth per lane | none | [ ] |
| 5 | F-034 tee has no replay: every reconnect is a permanent hole in staging | TRE-5307 | S2 | T15 `tee_sink_connects_total`, `tee_sink_seq_gap_frames_total` | none | [ ] |

## Batch 07
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-100 indexer at ~90 % of memory limit with cards at cap; cause unattributed | TRE-5373 | S3 | T47 `st_indexer_registry_side_map_entries{map}`, window tracker gauges, `st_indexer_memory_current_bytes` | issue 3 noted memory steps on holder walks (I3-M36); F-230 trackers = ~20 % | [ ] |
| 2 | F-072 rollup disagrees with raw for ~2-3.6 % of mints | TRE-5345 | S3 | T31 (`st_indexer_rollup_shadow_total`), issue 1 `counters_reconcile_cells_total{outcome}` | issue 1 daily reconcile + repair LIVE: 80,556 cells repaired, 0 pending (10-18); re-measure first | [ ] |
| 3 | F-020 cross-lane reorder (~700 out-of-order fills/day) | TRE-5293 | S3 | T3 `st_indexer_registry_out_of_order_fills_total{path,source,route}` | none | [ ] |
| 4 | F-035 tee sampler forwards router txs whole (dormant at 100 %) | TRE-5308 | S2 | T35 `tee_sampler_forwarded_total{kind}` | staging now samples 25 % (`ST_TEE_SAMPLE_BPS=2500`, 10-12): NO LONGER dormant | [ ] |
| 5 | F-019 `pulse.trades.venue` is a brand, not a program | TRE-5292 | S3 | T25 funnel `venue` label | none (schema/semantics; may be a decision) | [ ] |

## Batch 08
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-095 parked PumpSwap fills vs standby join point C (card divergence 99-123/180 at cutovers) | TRE-5368 | S4 | T38 `st_indexer_cutover_card_divergence`, `shadow_fallback_delta_rows` | none | [ ] |
| 2 | F-073 requeued touched mint re-stamped "written recently" every sweep | TRE-5346 | S4 | T30 requeue count | issue 1 deleted the post-write lifetime check; the stamp may now be inert; re-measure | [ ] |
| 3 | F-023 recurring ~500 ms runtime stalls | TRE-5296 | S3 | T4, T16 `st_indexer_runtime_tick_overshoot_total` | none | [ ] |
| 4 | F-038 both tee sinks disconnected at the same instant with no prod restart | TRE-5311 | S3 | T15 `tee_sink_disconnects_total{reason}` | none | [ ] |
| 5 | F-081 decode-drift monitor excludes every DEX venue | TRE-5354 | S3 | T25 `decode_funnel_total{venue,stage}` | none (decoder-drift plan in FINDINGS.md, "we will come later") | [ ] |

## Batch 09
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-113 shadow keys trades without the leader's slot pins (fix in prod, divergence unexplained) | TRE-5386 | S4 | T38 card divergence | none | [ ] |
| 2 | F-077 reconciler verdict vs migration race (fix in prod, counter 0 for 14 d) | TRE-5350 | S3 | T32 `st_indexer_venue_verdict_superseded_total` | none | [ ] |
| 3 | F-025 protobuf decode on one recv task per stream | TRE-5298 | S4 | T14 `st_indexer_stream_recv_busy_seconds_total{stream}` | none | [ ] |
| 4 | F-049 staging indexer instability (cause never found) | TRE-5322 | S3 | existing `kube_pod_container_status_restarts_total{namespace="staging"}` + T15 | staging OOM fixed by tee 25 % sample (st#3429, 10-12) | [ ] |
| 5 | F-084 program-upgrade watcher covers 10 of 18 programs; critical alert routes to null | TRE-5357 | S2 | T44 `st_indexer_program_deployed_slot{venue}`, `program_upgrades_total` | venue-idl-watch program (TRE-6346, TRE-7531/7532) covers pump/Meteora/Raydium CLMM since 10-21: check overlap first | [ ] |

## Batch 10
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-112 canary finds rows a new subscriber never receives (610/24 h) | TRE-5385 | S3 | T48, `rt_canary_tape_rows_total{missing}` | none (realtime; architect/ws owns live-terminal work) | [ ] |
| 2 | F-058 historic holes "healed" by backfill_scan lack ~90-95 % of PumpSwap fills (see F-229) | TRE-5331 | S2 | T20, T22 gap-queue results; F-229 query | F-229 (TRE-5778) is In Review by Sahil: coordinate, do not duplicate | [ ] |
| 3 | F-027 `trades.ingest_time` is batch-insert time | TRE-5300 | S3 | T1 queue wait + delivery lag | issue 11 uses `ingest_time` as its increment frontier (step 2c, st#3803): any change here breaks it. Likely "not solvable as filed" | [ ] |
| 4 | F-050 tee "one subscription" premise still in the module doc | TRE-5323 | S4 | existing `helius_stream_bytes_total{stream}` (3 concurrent) | none | [ ] |
| 5 | F-085 assumed-width decimals (`venue_model`) ~1.7 % of live rows; brand-keyed fallback table | TRE-5358 | S3 | T43 `st_indexer_trade_decimals_source_total{venue,source}` | issue 11 §14.2: 834 of 28,425 tokens on 08-20 mix decimals; needs per-row normalisation (R-A) | [ ] |

## Batch 11
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-120 old pod's cutover outcome counters never reach Prometheus | TRE-5391 | S3 | T36 `st_indexer_handover_freeze_ms`, cutover phase timings | none | [ ] |
| 2 | F-067 ~48k healer rows still misdated (09-24 partition holds 09-23 slots) | TRE-5340 | S2 | T22, T23 `st_indexer_gap_replay_block_time_total{source}` | issue 1 reconcile day 20260924 may already have repaired cells; `candle_repair` rewrites per day: check before re-dating | [ ] |
| 3 | F-037 board publisher busy-spin on dropped shutdown sender | TRE-5310 | S3 | T16 `st_indexer_board_publisher_refused_term_total` | none | [ ] |
| 4 | F-064 tee consumer keepalive (fix in prod, unproven) | TRE-5337 | S3 | T15 `tee_sink_connects_total{outcome}` | none | [ ] |
| 5 | F-091 pump.fun v1 graduations stored `target_dex=raydium` (all on PumpSwap) | TRE-5364 | S4 | T41 graduation correction counter | kept deliberately in code (`wire_target_dex`); likely a decision | [ ] |

## Batch 12
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-006 J7 phantom recount blind to skipped slots (and flags ~280/300 slots falsely) | TRE-5279 | S3 | T7, `st_indexer_recount_phantom_rows_total` | issue 3 U4 + issue 12 §13.1: J7 false flags feed ~1 TB/day of no-op candle rebuilds; issue 12 D0 proposes removing the J7 source. Coordinate | [ ] |
| 2 | F-057 handover band refused CPMM card edges (fix in prod, unproven) | TRE-5330 | S3 | T25 `raydium_cpmm` parsed vs registry across a deploy | issue 10 handovers (5 clean 10-21..23) | [ ] |
| 3 | F-014 staging and ft-1 depend on the prod tee | TRE-5287 | S3 | T15 `tee_sink_connects_total{source}` | none (environment design: likely Anand decision) | [ ] |
| 4 | F-051 Helius credits over pace (RPC is the spender) | TRE-5324 | S4 | T34 `helius_rpc_requests_billed_total`, `helius_credits_*` | issues 6, 14 cut credits; `wt_walk` 2.5 M/day is the big lane (issue 14 U4) | [ ] |
| 5 | F-030 whole-DEX firehoses mostly discarded (~29 % of Helius bill) | TRE-5303 | S4 | existing `st_stream_a_venue_bytes_total` vs T25 parsed | none (product decision) | [ ] |

## Batch 13
| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-007 J1 slot audit reports forked slots as missing rows | TRE-5280 | S3 | T26 `st_indexer_slot_audit_missing_slots_total{chain_verdict}` | issue 3 gate + slot-status feed give the verdict per slot | [ ] |
| 2 | F-008 `ingest_breaks` rows never closed (phantom_finalized, recount_delta, parity 100 % open) | TRE-5281 | S3 | T27 `st_indexer_ingest_breaks{kind,status}` | issue 12 D0 (J7 source) | [ ] |
| 3 | F-043 the 09-22 deploy hole: PumpSwap fills still missing (762 vs ~8,000) | TRE-5316 | S2 | T12, T18; F-229 query | same as F-058/F-229 (Sahil In Review) | [ ] |

## Log
| Date | Batch | Change |
|---|---|---|
| 2026-10-23 | all | Plan created; 63 issues; nothing started |
| 2026-10-23 | 01 | session 9c49bbbb claimed all five rows at 2026-10-23 13:55Z; re-measuring on prod image 1fbc17121 |
| 2026-10-23 | 02 | session 46c1c024 claimed all five rows at 2026-10-23 13:53Z; re-measuring on prod image 1fbc17121 |
| 2026-10-23 | 02 | 14:10Z 46c1c024 TRE-5355/F-082: routing ALREADY SOLVED (st#3257 live 10-09, receiver slack-thread-bridge → #alert-and-monitering, verified on live Alertmanager); 402 still open ≥ 58 d on 3 prod pods, NOT SOLVABLE (X billing / retire = Anand); no PR; → [A] |
| 2026-10-23 | 02 | 14:12Z 46c1c024 TRE-5289/F-016: re-measured on 1fbc17121, stream a 1,067 writes/h (worse than 517 on 10-03); trigger = saturated quote-mint set (priced→removed→expired→re-wanted, rewant_priced 15.7k/h); fix needs a design decision (A re-rank ≤1/30 s recommended, B cap 1024, C retain demand); nothing built; → [A] |
| 2026-10-23 | 02 | 14:15Z 46c1c024 TRE-5312/F-039: NOT SOLVABLE (design): T9 live>live 0/24 h on 1fbc17121; issue-1 overlay Duplicate = 1,014/24 h but INFERRED fork re-inclusions (same key, different slot; tracks live retractions); emit paths registry/mod.rs:16455,16692,25374 + update_signals still unconditional; slot-aware dedup options B/C handed to Anand; no PR; → [A] |
| 2026-10-23 | 02 | 14:15Z 46c1c024 TRE-5318/F-045: ALREADY SOLVED on prod 1fbc17121: J7 recount 0 missing rows in 2/2 hours, current pod 0.0003 %, PumpSwap gap fully counted by T70; residual = F-216/F-217 fixed by st#3214 + st#3401; no PR; T17 gap_replay deploy-boundary over-count noted (U-17); → [A] |
| 2026-10-23 | 02 | 14:20Z 46c1c024 TRE-5808/F-188: PR open st#3871 → dev (loki max_line_size_truncate; cause = Loki 400 on 268-888KB staging st-indexerd lines, whole promtail batch dropped as ingester_error); baseline 24h 0 / 7d 108 vs 1,414 on 10-03; apply = Anand helm step; assigned to Anand; hosted Greptile 5/5 no findings; lint job red = pre-existing cargo fmt on dev 4ba124d98; worktree kept until merge |
| 2026-10-23 | 04 | session 39c472f5 claimed all five rows at 2026-10-23 13:54Z; re-measuring on prod image 1fbc17121 |
| 2026-10-23 | 03 | session 9d5c4b54 claimed all five rows at 2026-10-23 13:58Z; re-measuring on prod image 1fbc17121 |
| 2026-10-23 | 01 | TRE-5372 / F-099 re-measured on 1fbc17121 at 13:59Z: already solved by st#3155 (recovered{lane="live"} = cpi − log to the unit, 48,089 pf + 20,015 ps / 24 h, mismatch 0, 12 days ±7); no PR; T77 added for the st#3155 counters; DoD bullet 3 (lossy_txs ~0) unmeasurable as written, replaced by recovered = cpi − log; assigned to Anand |
| 2026-10-23 | 03 | TRE-5283 F-010 [A] 9d5c4b54 14:07Z: not solvable by agent (manifest + secret + spend decision); evidence + hand steps in Linear; assigned Anand; no PR; worktree removed |
| 2026-10-23 | 01 | TRE-5819 / F-194 re-measured 272.4 x 503/24 h (was 642.7); `ST_AI_CH_RO_PASSWORD` now present on st-api (SOPS e400fab8e 10-13), but prod ClickHouse has no st_ai_ro user / st_ai_sql profile / env / mount (clickhouse.yaml never applied) so the probe fails auth (516) and still 503s. Not solvable in batch: hand steps on the issue (SQL role via a new script modelled on wt-ch-users.sh, staging first, no restart; PR on Anand's go). No PR; assigned to Anand |
| 2026-10-23 | 03 | TRE-5320 F-047 [A] 9d5c4b54 14:08Z: re-measured 7 d on 1fbc17121; fix in prod, scope lane at its 8-call cap by design, overdue bounded (~190 steady, 793 boot), alert never fired; no PR; A/B/C decision comment posted; assigned Anand; worktree removed |
| 2026-10-23 | 01 | TRE-5334 / F-061 re-measured on 1fbc17121 at 14:00Z: already solved as filed + design handed over: DoD met (watchdog 15 s on by default, enabled a/b/t=1, 5 rules ok); 14 d silence stops 0, silent-but-open stalls 0 on A/B/T (one 10-18 Helius suspension, error-ended, alerted); B watchdog arrives in open st#3845 (recommend take it, fix 2 rule texts + T19 labels on landing); no PR; assigned to Anand |
| 2026-10-23 | 03 | TRE-5800 F-184 [A] 9d5c4b54 14:10Z: not solvable here (issue 9 owns the fix, transfers-rebuild-plan.md); re-measured 565 parts on 20260825 (357 on 10-03), MaxPartCountForPartition 565, backfill still adds ~100 cold parts/day until ~11-03; Linear comment + options posted, assigned Anand; nothing built, worktree removed |
| 2026-10-23 | 04 | TRE-5321 (F-048) already solved: 0 breaker opens/24h on 1fbc17121 (was 39 -> 9), deadline cuts 60/day; evidence on Linear, assigned to Anand; no PR |
| 2026-10-23 | 04 | TRE-5314 (F-041) already solved in effect on 1fbc17121: 0 non-live unjudged over 5 boots, 0 dup keys, mint_daily = raw in both restart windows; residual OQ-S32; assigned to Anand; no PR |
| 2026-10-23 | 04 | TRE-5305 (F-032) already solved by st#3429 (staging tee 25 % sample, 10-12): prod channel_full 0 for 11 d; sink gap series blind under sampling (OQ-S31); assigned to Anand; no PR |
| 2026-10-23 | 03 | TRE-5313 F-040 [A] 9d5c4b54 14:13Z: explained, no PR: 24 h live/live 0, all drops gap_heal fork re-inclusions of one 10-22 gate-release event; collisions 0/30 d; routed door-rule + 97 phantoms (slots 460001452-455) to issue 3, redelivery WS/bot side to TRE-5312; assigned Anand; worktree removed |
| 2026-10-23 | 04 | TRE-5278 (F-005) done for frame-driven legs on botd 1fbc17121 (data = pre-cutover prod to 10-22 10:22Z): every frame-driven live leg stamped; NULLs are manual/write-off/timer/heartbeat paths; chain join 0 skipped of 1,197 trigger slots; heartbeat stamping is Anand's decision (OQ-S34); assigned to Anand; no PR |
| 2026-10-23 | 04 | TRE-5336 (F-063) fix built: PR st#3876 → dev adds HeliusStreamABlockMetaOnly (per-pod BlockMeta-but-no-venue-tx pager, 3 m; 7 d prod backtest 0 fires); promtool green; hosted Greptile check passed (score 5/5 per agent, not re-read via API); lint red on dev-wide rustfmt drift; merge, promotion, manifest apply and after-number are Anand's; assigned to Anand. Batch 04 done: 4 handed as solved/decision, 1 PR open |
| 2026-10-24 | 04 | TRE-5336 (F-063) PR st#3876 merged to dev 13:08:50Z (6f1b43d96) by Anand; branch + worktree `st-wt-tre-5336` removed; dev manifest dry-run vs prod adds only HeliusStreamABlockMetaOnly; apply + after-number pending (session's `kubectl apply` and `gh pr merge` both refused by the permission classifier). Hand steps done this turn: abandoned `st-wt-ch-backoff` worktree + `origin/ci/ch-gapheal-backoff` deleted (archive refs kept), Supabase MCP repointed to `izmdbcomwvzkbkydiyxi` with the new-org token. OQ-S35 PR st#3919 → dev opened 13:3xZ (StIndexerdStalled `pager: call`, Greptile pre-push 5/5). Linear writes (Done x3, OQ-S34 decision, merge comment) blocked: Linear MCP needs re-auth. |
| 2026-10-24 | 04 | TRE-5336 (F-063) manifest applied to prod by Anand ~13:20Z (server-side, generation 109 → 110); rules API 13:25:09Z: HeliusStreamABlockMetaOnly health ok, inactive, 0 fires, expression empty; inputs per 3m 851 BlockMeta frames / 122,575 venue tx. F-063 FIXED. OQ-S35 PR st#3919 → dev (Greptile Review check passed, review required). |
| 2026-10-24 | 04 | Linear closed 13:27Z by Anand (MCP re-authenticated): TRE-5321, TRE-5314, TRE-5305 Done (already solved), TRE-5278 Done (OQ-S34 decided: keep heartbeat exits unstamped), TRE-5336 Done (merged, applied, after-number). Batch 04 fully closed; only st#3919 (OQ-S35) remains open for code-owner review. |
| 2026-10-25 | 04 | OQ-S35 PR st#3919 merged to dev 02:56:22Z (c07338d61) by Anand; branch `anand/oq-s35-stindexerdstalled-pager-call` + worktree `st-wt-oq-s35` removed. Left: apply `k8s/frankfurt/monitoring/loki-alerts.yaml` on the next deploy (Anand), then confirm the live `loki-alert-rules` ConfigMap carries `pager: call` on StIndexerdStalled. Nothing else open in batch 04. |
| 2026-10-23 | 01 | TRE-5796 / F-182 re-measured 14:01Z: 66.58 GiB free (13.2 %), -7.9 GiB/day, full ≈ 11-01..11-04; PersistentVolumeAlmostFull firing since 10-22 09:21Z. PR st#3872 → dev (ClickHouseDiskFull14d, T78, Greptile 5/5, promtool green; Rust checks red from dev's 0179 duplicate, st#3868). Levers for Anand in Linear: PVC P20→P30 (+500 GiB), cache drop 45 GiB, system.* truncate 22.5 GiB, no-TTL tables 97 GiB; assigned to Anand |
| 2026-10-23 | 03 | TRE-5791 F-180 [A] 9d5c4b54 16:00Z: PR st#3882 → dev (otelcol rename + union + promtool test + T54 check in ci.yml); (c) already solved; (b) ANTHROPIC_BUDGET_USD + lazy-at-zero design handed to Anand; hosted Greptile score pending at handback; worktree st-wt-tre-5791 kept until merge |
| 2026-10-23 | 03 | TRE-5791 st#3882: hosted Greptile 4/5 (P2 block comments in declaration scan) -> fixed a772144ece, re-review 5/5 at 16:1xZ; thread replied, left open; PR checks queued; batch 03 complete: 5/5 rows [A] |
| 2026-10-23 | 03 | TRE-5791 st#3882 16:50Z: all completed checks green, 4 Rust test shards still running, greptile 5/5 gate blocked only by the 1 open (fixed + replied) thread; Anand resolves + refreshes the gate, then merges. Batch 03 closed by session 9d5c4b54 |
| 2026-10-24 | 01 | TRE-5274 / F-001 already solved by the confirmation gate (TRE-6086, live 10-08): T7 0/day x 7 days; getBlocks 426,001 slots → 1,548 skipped → 0 stored rows; gate first door at clickhouse.rs:24021 (1fbc17121); residual = pre-10-08 history (issue 3 ph5 / issue 12) + counted fail-open released_cap 84,385 trade rows / 7 d at writer boot (I3-T01); no PR; assigned to Anand. Batch 01 complete: 5/5 handed to Anand |
| 2026-10-24 | 03 | TRE-5791 st#3882 merged into dev f0fc782e4e 13:12Z by Anand; not in main yet, prod PrometheusRule still carries old otelcol names; worktree st-wt-tre-5791 removed |
| 2026-10-25 | 03 | Anand took the defaults: TRE-5313 Done (explained), TRE-5320 Done (option A accept), TRE-5800 Done (wait for CH issue 9); TRE-5283 option A → PR st#3943 (ams fallback region on the same key, manifest only); TRE-5791 hand step (b) → PR for ANTHROPIC_BUDGET_USD=500 on st-ai (TRE-5791 already Done by Anand on merge of st#3882) |
| 2026-10-25 | 03 | TRE-5791 hand step (b): PR st#3944 → dev, ANTHROPIC_BUDGET_USD=500 on st-ai (pre-push local Greptile 5/5); TRE-5283 PR st#3943 (pre-push local Greptile 5/5); both await hosted Greptile + checks, then merge into dev; promotion dev→main carries 96 other commits and is left to Anand |
| 2026-10-25 | 03 | st#3943 (633113ee708b, Greptile P1 on the replay bound fixed + replied) and st#3944 (b92f887a895d): hosted Greptile 5/5, gate passed, test guard + build green at 07:55Z; both BLOCKED on the dev ruleset code-owner review (h-wal / shri-prakhar), so merge is not ours; promotion dev→main (96 commits) also Anand |
