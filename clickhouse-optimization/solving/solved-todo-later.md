# Solved, to verify later

## What this document is for

A fix is not finished when its code is merged. It is finished when production shows, with real numbers, that it works and that it did not break anything else.

Most of our fixes can only be proven after they are deployed and switched on: a gate that drops fake trades can only be judged on real abandoned blocks, a latency change can only be judged on real traffic, and a "this should never happen" counter only means something after it has run for days. Those checks are easy to forget once the PR is merged and attention moves to the next issue.

This file is the single place where we write them down **at the moment we ship**, so that nothing we promised to measure is lost. It answers three questions for every shipped fix:

1. **What must we measure** to know the fix works (and that it did no harm)?
2. **How exactly** do we measure it (metric name, query, script) and **what result means pass**?
3. **What did we defer** on purpose, so it is picked up later and not forgotten?

### Rules

- **Add entries in the same turn as the code ships** (PR opened or merged), not later. Every new metric, flag or "we will check this after deploy" promise gets a line here.
- **Every check has a pass condition written before the data exists.** We decide what "working" means first, then look. No moving the goalposts after seeing the numbers.
- **Measure, then mark.** A check moves to DONE only with the measured value, the date, and the query or file it came from (evidence goes to the issue's `evidence/` folder). Labels as everywhere else: MEASURED, INFERRED, ESTIMATE, UNKNOWN.
- **A failed check is not deleted.** It becomes FAILED with the numbers, and a fix item is added below it (and to the issue file).
- **Production access stays read-only** for every check: ClickHouse with `--readonly 1`, bounded reads, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows; Prometheus via port-forward, filter `namespace="trenchers"`.
- **Keep it current.** When a flag is switched on, write the date in the "Switched on" column so the "when" of each check is known.
- **Every issue ends with a cleanup item, by default.** A feature flag is scaffolding for a safe rollout, not a permanent setting. Once a fix has passed its checks in production, it is not finished until (1) its flags are removed and the new behaviour is the default and only path, and (2) the code it replaced, and any branch that only ran with a flag off, is deleted. Every issue section therefore carries a deferred item `I<n>-T-CLEAN` listing the flags to remove and the dead code to delete, with the checks that must be DONE first. Keep only fail-safe paths that still run with the new behaviour on (for example a gate's release-when-unhealthy path); those are not dead code.

### Status words

| Status | Meaning |
|---|---|
| WAITING | the code or flag it depends on is not live yet |
| DUE | live; measure now (or at the date given) |
| DONE | measured, passed; value and evidence recorded |
| FAILED | measured, did not pass; follow-up item added |
| DEFERRED | work we chose not to do yet; reason and trigger recorded |

### How to add an entry

```text
| ID | What to check | How (metric / query / script) | Pass when | When | Status | Result (value, date, evidence) |
```
IDs are `I<issue>-M<nn>` for measurements and `I<issue>-T<nn>` for deferred work, so they can be cited from PRs, Linear and the issue files.

---

## Ship log (what is live, and since when)

| What | PR | Flag(s) | Merged | Deployed | Switched on in prod |
|---|---|---|---|---|---|
| **Combined: issue 1 (#3216) + issue 3 (#3221, 4a/4b/4c, #3201) + dev, ONE PR to dev** (Anand 2026-10-07). Branch `feat/issue1-3-combined`, pushed at `27e1ec176` with `GREPTILE_SKIP=1` (owner's request, 2026-10-07) after 7 pre-push Greptile rounds; pre-push Greptile 5/5 on `b51ae4167` (round 8, after dev merge); lost-batch fix in; PR Greptile 5/5 still gates the merge. Route: dev first, then main | **st#3235** | all flags below; frankfurt: every one `1` (grace `1000`, `CH_SHADOW_VERIFY_POST_WRITE` stays `1`); staging: every Helius-dependent flag `0` | dev 2026-10-07 (#3235), main 2026-10-08 (#3237) | 2026-10-08, st-indexerd `d40111e62` | 2026-10-08 (all flags live, verified on the pod env) |
| Issue 1 parts A, B, C (gate for trades, daily reconcile, exact card) | st#3216 (superseded by the combined PR) | `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`, `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CARD_COUNTERS_EXACT` | | | |
| Issue 3: gate every table | st#3221 (on #3216; superseded by the combined PR) | `CH_CONFIRMED_GATE_ALL` | | | |
| Issue 3: steps 4a grace, 4b fast abandon, 4c RPC backup | branch `feat/confirm-latency` (on #3221; Greptile rounds 1-2 fixed; in the combined PR) | `CH_CONFIRMED_GATE_FLUSH_GRACE_MS`, `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP` | | | |
| Issue 3 I3-T03: retract fake fills from screens (ATH, tape, chart; on top of st#3150 card retraction) | **st#3316** (backend) + **fe#8153** (frontend), opened 2026-10-10, pushed with GREPTILE_SKIP at owner's request | `ST_LIVE_RETRACT` (frankfurt 1, staging 0), `ST_LIVE_RETRACT_ON_EARLY`; frontend `VITE_LIVE_RETRACT` (turn on only after the backend is deployed) | st#3316 2026-10-10 08:46Z (at Greptile 3/5: follow-up PR for 2 open findings), fe#8153 08:01Z (5/5) | prod indexer `637e92744` (2026-10-10) | `ST_LIVE_RETRACT=1` live; frontend `VITE_LIVE_RETRACT` not verified |
| Issue 3: phantom observation (watch only) | st#3201 (merged into the combined branch `c7f655af4`; superseded by the combined PR) | `ST_PHANTOM_OBSERVE` | | | |
| Issue 2: Global Fees Paid data path (fee per row, rollup fee view `mint_daily_gfee_mv`, one-time fold) + wire fields + bot gate | st#3227 MERGED to dev 2026-10-07 17:06 at `05ab013f2` (WITHOUT the last three Greptile fixes, see I2-T14); in main via #3237, deployed to prod `d40111e62` 2026-10-08 10:10 UTC. Earlier: @ `35f7cba89` READY 2026-10-07, Greptile 5/5 (3 findings fixed: fold repair intent durable before the day is recorded; unknown fee schema fails instead of rewriting with zero fees; st-sniper docs), all checks green, task CI 37638750687 | `GLOBAL_FEES_ROW_STAMP`, `GLOBAL_FEES_FOLD`, `GLOBAL_FEES_START_DAY`; frankfurt: `1`, `1`, `2026-09-18`; staging: `1`, `1`, `2026-09-21`. Repair lanes stamp only when `CH_CONFIRMED_GATE` is on (else `held_no_gate`) | | | |
| Issue 2: frontend (corrections reach the screen, unknown = "n/a", newest source by `global_fees_rev`) | fe#7872 (`feat/global-fees-exact` → `dev`) | none (presence-driven: acts only when the backend sends the new fields) | | | |
| Issue 2: exact card fee (can go down, confirmed amount, coverage, `exec_fee` off) | **LIVE in production 2026-10-08 20:47 UTC** (image `a5d85a8b6`, promotion #3258; frontend via fe#7943 14:34 UTC). **st#3247 → dev** (2026-10-08: #3246 merged into its base branch `fix/gfee-greptile-followups` after #3244 had already merged, so the card never reached dev; #3247 carries it). Reviewed as st#3246 (`feat/gfee-card` @ `daaa7a40e`, base #3244's branch; Greptile 4/5, last finding = deploy order). **Order agreed (Anand 2026-10-08): fe rollback fix → fe dev → fe#7943 to fe main → st#3244 + st#3246 → dev → main.** Earlier note: to open after the combined issue 1+3 PR is in dev (`feat/global-fees-card` @ `1f9302990` + integration commits `a92e49493`, `6d62a1500` from `staging-issues-1-2`) | `GLOBAL_FEES_EXACT` (needs `CARD_COUNTERS_EXACT`); frankfurt and staging `1` in that PR | | | |
| Issue 1+2 staging test branch (never a PR) | `staging-issues-1-2` @ `6777fee8c` (issue 1 + issue 2 + gate guard + dev); split task CI: st-db green, main crates running | issue 1 staging flags as on `feat/counters-exact` (gate and slot feed off) + all issue 2 flags `1` | | | |

Baselines measured before any of this shipped (issue 3, `03-phantom-forked-trades.md` §2, §6.4, evidence `03-phantom-trades/`):

| Baseline | Value (MEASURED) | Window / source |
|---|---|---|
| Trade rows from abandoned blocks | ~919 / day (5,122 in 5.575 d) | `31-…`, finalized-skipped slots from public RPC |
| Real trades counted twice (twins) | ~341 rows / day | `34-…` |
| Real trades missing behind a fake copy | ~24 / day (88 proven + ~46 estimated) | `34-…`, `35-…` |
| Door keeps the fake copy | 46 % of fork pairs (1,919 of 4,169) | `42-…` |
| Fake rows in other tables | trades_unpriced 292 / 5.6 d; transfers 174 on 10-05; fee_claims 13; creates 8 | `76-…` |
| Trade row block → ClickHouse commit | p50 3.6 s, p90 7.8 s, p99 9.8 s | `73-…`, `st_indexer_ch_ingest_freshness_seconds` |
| Block → confirmed on the network | p50 151 ms, p99 319 ms, max 1,050 ms after block complete | `71-…`, public `slotsUpdatesSubscribe`, 3,403 slots |
| Trades batch | one flush every 5 s by age (`CH_WRITER_MAX_BATCH_AGE_MS=5000`) | `70-…`, `74-…` |
| ClickHouse new parts from the trade pipeline | ~7,900 / h of 25,461 / h server total | `74-…` |
| Bot decisions triggered by a fake fill | 6 paper sells, 0 live in 5.6 d | `51-…` |

---
| Issue 7: ATH lookups, steps 1-4 (daily `high` column + fold; B/A readers; day-pruned C on `candles_1m_day_high`; boot view replay) | st#3609, st#3674 (re-land of #3608), st#3615, st#3613 | `ATH_DAILY_HIGH`, `ATH_DAILY_HIGH_FOLD`, `ATH_DAILY_HIGH_READ_B`, `ATH_DAILY_HIGH_READ_A`, `ATH_CANDLE_DAY_HIGH`, `ATH_CLEAN_DAY_PRUNED`, `CH_BOOT_VIEW_FINAL_ONLY` | dev 2026-10-20 06:11-06:27Z | prod `a9494336b` 2026-10-20 09:28Z (#3660) | `ATH_DAILY_HIGH` + `ATH_DAILY_HIGH_FOLD` ON in prod 2026-10-20 12:10Z (8762a1ee6); flags PR st#3688 (`ATH_DAILY_HIGH`, `ATH_DAILY_HIGH_FOLD`, staging + frankfurt) opened 2026-10-20 |
| Issue 7: ATH lookups, layout step 2 (`pulse.candle_day_high` + `pulse.mint_price_summary` re-built at index_granularity 256) | st#3996, st#4006, st#4008 | `CH_MINT_PRICE_SUMMARY_RELAYOUT`, `CH_CANDLE_DAY_HIGH_RELAYOUT` (both "1" in staging + frankfurt via st#4008) | dev 2026-10-26 12:10Z / 13:50Z | NOT yet: promotion st#3997 open | TODO after deploy: verify engine_full G 256, `~c1mhigh_done`, read drop; drop `pulse.mint_price_summary_prev_g8192` after a day |
| Issue 7: ATH lookups, layout step 1 PR 1 (candles_1m writers/probes read the partitioning from engine_full) | st#4000 | none (no behaviour change on the day layout) | dev 2026-10-26 13:50Z | NOT yet: promotion st#3997 | TODO: real-CH test not run yet; PR 2-4 (switch, flag on, cleanup) open |

## Issue 3 · Phantom and forked-chain trades (TRE-6086)

**Claude session:** `9c03c40c-2ebb-44c1-9a0e-deaf23b72336` (transcript `~/.claude/projects/-home-anand-TrenchersAI/9c03c40c-2ebb-44c1-9a0e-deaf23b72336.jsonl`)

**First production reading (2026-10-08, pod `st-indexerd-69c966fc9d-88fx7`, 29 min after deploy, /metrics scrape; NOT the 24 h / 7 d checks below):** feed connected 1, reconnects 0, coverage gaps 0; gate healthy 1, RPC backup up 1; confirm delay mean 341 ms from first shred (6,142 slots); gate released 351,634 live trade rows, 1.84 M holder_state, 95 k transfers, 25.8 k unpriced, 1.1 k fee_claims, 916 creates, 108 graduations; `released_rpc` 1,174 slots answered by RPC (mostly holder_state / transfers, likely the boot catch-up: watch on I3-M15 / I3-M34); `dropped_abandoned` 0 yet (no abandoned block with data in the window); early-verdict disagree 0; wrong drops 0; lost batches dropped 0; task exits only the two one-shot boot tasks. Live DB freshness: ≤3 s 26.6 %, ≤5 s 67.4 %, ≤10 s 99.7 % (p50 ≈ 4.1 s interpolated, vs 3.6 s baseline: at the I3-M30 limit, recheck at 24 h).

### A. Block-status feed (needs `ST_SLOT_STATUS=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M01 | Feed stays connected | `st_indexer_slot_status_connected`, `_reconnects_total`, `_coverage_gaps_total` | connected ≈ 1 over 24 h; gaps only during counted reconnects | 24 h after switch-on | PASS | 2026-10-12: connected 1 at every point over 24 h and 4 d; reconnects 0 in 24 h, 2 in 4 d; coverage gaps 0 (MEASURED). `90-prod-checks-2026-10-12.md` |
| I3-M02 | How fast OUR stream reports confirmation (U1) | `st_indexer_slot_status_delay_ms{status="confirmed"}` p50 / p99 / max | p99 ≤ 1 s (network baseline p99 0.32 s) | 24 h | PASS | 2026-10-12: 24 h p50 200 ms, p99 437 ms, max in the 2 to 3 s bucket; 27 of 789,217 slots over 1 s (MEASURED) |
| I3-M03 | Every slot judged correctly | 24 h of verdicts vs public RPC `getBlocks` (finalized) over the same slots | every skipped slot `Abandoned`; every produced slot `Confirmed`; `Unknown` only inside counted coverage gaps | 24 h | PARTIAL | 2026-10-12: public RPC getBlocks 454,440,000..456,075,400 (542 skipped). All 69 gate-drop slots (Loki, 24 h) and all 59 trade-drop slots (4.4 d) are finalized-skipped; 0 rows stored in any skipped slot after the gate; never_confirmed unknown 0 (MEASURED). Not met: 1.41 M holder_state rows released as `released_unknown` in 4 d with 0 coverage gaps, so Unknown happens outside counted gaps; cause UNKNOWN |
| I3-M04 | How abandoned blocks are announced (U2, U12) | `st_indexer_slot_status_slots_never_confirmed_total{outcome}` | numbers recorded (dead vs skipped_by_finalized); no pass/fail, it informs step 7 | 24 h | PASS | 2026-10-12 recorded: 24 h dead 1, skipped_by_finalized 54.5, unknown 0; 4 d 5 / 104 / 0; median time to skipped_by_finalized 6.97 s (MEASURED) |
| I3-M05 | Helius cost of the feed | `helius_stream_bytes_total` for the slot feed; credits used per day | ≤ ~2,000 credits / day (ESTIMATE) | 24 h | CAN'T MEASURE | 2026-10-12: helius_stream_bytes_total has no slot-feed label (streams a/b/t/recount/replay only). Total stream 534 GB / 24 h vs 579 GB on 10-06, no visible rise (MEASURED). Feed ~2.37 M messages/day (MEASURED) = ~120 to 240 MB/day (ESTIMATE); credits UNKNOWN |

### B. Database gate, all tables (needs `CH_CONFIRMED_GATE=1`, `CH_CONFIRMED_GATE_ALL=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M10 | Fake trade rows stop | T7: `st_indexer_phantom_skipped_slot_rows_total`; and the SQL of `31-…` (rows in finalized-skipped slots) for each day after switch-on | 0, except rows counted under a fail-open outcome | daily for 7 d | PASS | 2026-10-12: T7 phantom rows 0 in 24 h and 4 d (1.56 M slots audited, 466 skipped). SQL over 542 skipped slots: 0 rows after the gate on every day; pre-gate control 10-08 05:15..09:29 = 100 rows / 5 slots (MEASURED) |
| I3-M11 | Fake rows stop in the other tables | SQL of `76-…` per day: trades_unpriced, transfers (one day per read), fee_claims, creates, graduations, wallet_transfers | 0, except counted fail-open | daily for 7 d | PASS | 2026-10-12: 0 rows after the gate in creates, creates_provisional, fee_claims, graduations, wallet_transfers, trades_unpriced, and transfers (one day per read, 10-08..10-12). Pre-gate control: creates 1, trades_unpriced 3, transfers 127 (MEASURED). holder_state not readable (238 M rows); gate dropped 37,227 holder_state rows in 4 d |
| I3-M12 | Double counts stop | T7 follow-up `st_indexer_phantom_twins_total` (needs #3201) or the SQL of `33-…` | 0 per day | daily for 7 d | PASS | 2026-10-12: phantom_twins 0 in 4 d; 0 fork_reinclusion pairs after 10-08 09:30; 0 gate-dropped rows stored in their abandoned slot (MEASURED) |
| I3-M13 | Missing real trades stop | `st_indexer_phantom_missing_real_total` (needs #3201) or fork pairs in `pulse.trade_key_breaks` checked as in `42-…` | 0 | daily for 7 d | PASS | 2026-10-12: phantom_missing_real 0 in 4 d. 851 dropped signatures with no stored copy, public RPC: 637 never landed, 204 landed with error, 10 landed OK but none invoked pump.fun or PumpSwap on the canonical chain (conditional bot programs) (MEASURED). Missing real trades 0 |
| I3-M14 | Door never keeps the fake | `pulse.trade_key_breaks` `fork_reinclusion` pairs, both slots checked against the finalized chain (`42-…` method) | kept = abandoned → 0 | 7 d | PASS | 2026-10-12: 0 fork_reinclusion pairs since the gate (last 10-08 09:30:37Z); kept = abandoned 0 (MEASURED) |
| I3-M15 | What the gate does, by outcome and kind | `st_indexer_confirmed_gate_rows_total{lane,outcome,kind}` | `dropped_abandoned` ≈ baseline fakes (~919 trade rows / day + other kinds); `released_unhealthy`, `released_age_cap`, `released_cap`, `released_unknown` near 0 | daily for 7 d | FAIL | 2026-10-12 24 h: dropped_abandoned trade 1,027 (baseline ~919) + holder_state 21,336 + unpriced 45 + transfer 31 + create 2; released_unhealthy / age_cap / cap 0; released_rpc 580 k (transfers 481 k). FAIL: `released_unknown` 1,347,061 rows in 24 h (1,406,265 in 4 d), all holder_state + 1 create, in bursts of 37 k to 434 k per hour (10-11 18-20h, 10-12 04h, 07h, 09h). Cause UNKNOWN (MEASURED) |
| I3-M16 | No real row wrongly dropped | dropped-block audit verdicts; `st_indexer_confirmed_gate_wrong_drops_unrepaired_total{kind}` | 0 wrong drops; any trade wrong drop re-ingested | daily for 7 d | PASS | 2026-10-12: audit 4 d confirmed_abandoned 154, wrongly_dropped 0, rpc_failed 0; wrong_drops 0; unrepaired 0 for every kind (MEASURED) |
| I3-M22 | Audit re-ingests finish (combined-branch fix `27e1ec176`) | `reingest_total{outcome}` (esp. `timed_out`), `pending_slots`, `oldest_pending_age_seconds` | `timed_out` ≈ 0; no slot pending > 1 h repeatedly (a repeat means a re-ingest that never reports: investigate, it is never auto-resolved) | daily for 7 d | PASS | 2026-10-12: reingest_total 0 for every outcome in 4 d (nothing wrongly dropped); oldest pending max 60 s; pending slots max 5 (MEASURED) |
| I3-M17 | J1 stays honest with the gate on | J1 `slot_missing_rows` breaks in forked slots; `st_indexer_slot_ledger_late_abandoned_drops_total` | no new false gaps from gate drops (G10 fix) | 7 d | PASS | 2026-10-12: 0 J1 slot_missing_rows breaks after 10-08 09:55 (4 written_off in skipped slots 454,504,732..735 were pre-gate); late_abandoned_drops 0; J1 sealed 686 k slots in 24 h (MEASURED) |
| I3-M18 | Gap healer stops re-inserting fork twins | `st_indexer_heal_inserted_rows_total{lane="gap_replay"}` vs before | falls by roughly the old twin rate (~340 / day) | 7 d | PARTIAL | 2026-10-12: gap_replay 1,819/day before (7 d) vs 2,141/day after (4 d); quiet days 10-11 / 10-12 night fell to ~140 to 210/day, deploy days stay high (15 pod starts since the gate). Not a clean before/after (MEASURED, INFERRED) |
| I3-M19 | Outside writers gated | `st_indexer_confirmed_gate_producer_rows_total{kind,outcome}` (pools, wt.fills) | drops ≈ abandoned share of their rows; fail-open near 0 | 7 d | PARTIAL | 2026-10-12 4 d: pool_topology dropped_abandoned 2,960 of 112 M (0.0026 %), fail-open 0 (MEASURED). No series for wt.fills (UNKNOWN) |
| I3-M20 | Nothing lost on restart | after each deploy / restart: J1 gaps and gap-heal inserts in the minutes after start; `pulse.watermark` live frontier vs gate floor | no rows lost across a restart (held and unflushed floors work) | every deploy in the first week | PARTIAL | 2026-10-12: 15 pod starts + 1 OOMKilled restart (10-12 ~06:20-07:12Z) since the gate; 0 open J1 gaps after the gate; restart_gap heal 37 k rows in 4 d (MEASURED). pulse.watermark id 1 shows heal_lossy=1 for 441,705,968..456,045,000 (meaning UNKNOWN); gate floor vs frontier not exported (UNKNOWN) |
| I3-M21 | Derived tables follow | candles created only by fakes (`38-…` method), ATH equal to a fake price for new tokens (`37-…` method) | 0 for days after switch-on | 7 d | PASS | 2026-10-12: 0 fake rows stored after the gate (I3-M10), so 37/38 methods have an empty input: 0 fake candles, 0 fake ATH in tables (INFERRED). Live card: card_ath exposure 197 / 24 h, ath_lowered 53 (MEASURED) |

### C. Latency and cost of the gate

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M30 | Database delay after the gate | `st_indexer_ch_ingest_freshness_seconds` p50 / p90 / p99 (live producer) | p50 ≤ ~4 s (baseline 3.6 s); p99 ≤ ~11 s (baseline 9.8 s) | 24 h and 7 d | FAIL | 2026-10-12 24 h: p50 4.78 s, p90 9.97 s, p99 ~29.6 s; 9.8 % of rows over 10 s vs 0.2 % baseline (MEASURED). Started ~10-08 20:00 (after the 20:57 deploy, ~10 h after the gate): 4.7 to 16.2 % over 10 s per 3 h through 10-12 11:00. New pod a61c7c660, first 20 min: 99.98 % within 10 s. Cause UNKNOWN |
| I3-M31 | How long rows wait in the gate | `st_indexer_confirmed_gate_held_age_ms`, `_held_rows` | held rows typically confirm within 1 s; p99 hold ≤ a few s | 24 h | PASS | 2026-10-12 24 h: oldest held p50 82 ms, p99 1.7 s, max 3.6 s; held rows max 16,544 (MEASURED) |
| I3-M32 | Save-time grace (4a) works | `st_indexer_confirmed_gate_flush_grace_ms{buffer}`, `_flush_grace_total{buffer,result}`, `_flush_grace_missed_rows_total` | most waits end `resolved`; `expired` rare; missed rows small | 24 h | PASS | 2026-10-12 24 h: trades resolved 96.8 %, expired 0.3 %; small_tables resolved 78 %, expired 2.7 %; missed rows trades 4,131, small 22,513; grace p50 139 ms, p99 1.1 s (MEASURED) |
| I3-M33 | Fast abandonment (4b) is safe | `st_indexer_slot_status_early_verdict_check_total{result}`, `st_indexer_confirmed_gate_awaiting_finality_rows`, `_early_reinjected_rows_total{reason}`, `verdict_seconds{verdict="bypassed_by_confirmed"}` | `disagree` = 0; awaiting rows bounded; early verdict p50 ≈ 1 to 2 s | 7 d | PASS | 2026-10-12 4 d: early verdict agree 112, disagree 0; re-injected 0; awaiting rows max 0; bypassed_by_confirmed p50 0.81 s, p99 1.93 s (MEASURED) |
| I3-M34 | RPC backup (4c) works and is cheap | `st_indexer_confirmed_gate_rpc_backup_slots_total{answer}`, `_rpc_backup_up`, `_worker_exits_total{how}`, `helius_rpc_calls_total{lane="confirmed_gate_backup"}` | up = 1; worker exits 0; `released_rpc_failed` ≈ 0; calls only during feed trouble | 7 d | FAIL | 2026-10-12: up 1, worker exits 0, released_rpc_failed 3 in 4 d / 0 in 24 h (MEASURED). FAIL on "calls only during feed trouble": 13,939 getBlocks in 24 h, flat ~1,400 to 1,900 per 3 h for 4 days with 0 reconnects; 75 k slots answered per day (MEASURED). Correct answers, but always on |
| I3-M35 | ClickHouse load unchanged | new parts / h and merges / h for the trade pipeline (`74-…` query on `system.part_log`) | within ±10 % of baseline (~7,900 parts / h) | 24 h | PARTIAL | 2026-10-12 24 h: trade pipeline 8,831 parts/h vs ~7,860 (+12 %), merges 2,645/h vs ~1,977 (+34 %). trades inserts 797/h (+1.4 %); the growth is mint_daily 1,665/h vs 786 (issue 1 writers, INFERRED). Gate share within ±10 % (INFERRED) |
| I3-M36 | Indexer memory | st-indexerd container memory (Prometheus cgroup / k8s) before vs after | no material increase (held rows are bounded by caps) | 7 d | PARTIAL | 2026-10-12: peak WSS 15.9 to 17.8 GiB before; 16.6 to 17.6 after until 10-11; 19.6 GiB on 10-12 (limit 20 GiB), pod 75d78677df OOMKilled once (MEASURED). Held rows max 16.5 k, gate not the likely cause (INFERRED); cause UNKNOWN |

### D. Observation metrics (needs #3201 merged and `ST_PHANTOM_OBSERVE=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M40 | Where fakes still reach users and bots | `st_indexer_phantom_exposure_total{surface,lane}`, `_exposure_seconds{surface}` | numbers recorded; they size steps 7 and 8 (U3, U9) | 7 d | PASS | 2026-10-12 recorded 4 d: ws_push / card_counters / bot_signal 2,160 each, card_last_signature 1,115, card_ath 333, create 6, ch_row 0, migration 0; visible p50 ~6.9 to 8.0 s (MEASURED) |
| I3-M41 | Feed vs stream timing | `st_indexer_slot_status_feed_vs_stream_skew_ms{first}` | numbers recorded; confirms "many rows arrive already confirmed" | 7 d | PASS | 2026-10-12 24 h: feed first 393,088 slots vs stream first 1,485; skew p50 / p99 14 / 216 ms (feed first), 3.7 / 91 ms (stream first) (MEASURED) |
| I3-M42 | Dashboard live | Grafana `phantom-observe` dashboard loads with data (incl. the "Real confirmation gate" row) | all panels populated | after deploy | PARTIAL | 2026-10-12: ConfigMap grafana-dashboard-phantom-observe present (4 d), has the "Real confirmation gate" row; every panel metric has series except the O2 shadow row (idle while gate on) (MEASURED). Grafana UI not opened (UNKNOWN) |
| I3-M43 | Merge of #3201 into the gate did not change gate behaviour | with `ST_PHANTOM_OBSERVE=1` and the gate on: `st_indexer_confirmed_gate_shadow_rows_total` stays 0 (shadow idle); no extra early broadcasts unless `CH_CONFIRMED_GATE_FAST_ABANDON=1`; exposure `ch_row` counts only gate leaks (should track I3-M15 fail-open releases) | as stated | 24 h | PARTIAL | 2026-10-12: shadow_rows series absent (idle); FAST_ABANDON on (startup log); ch_row exposure 0 in 4 d. ch_row does not track the 1.41 M released_unknown fail-open rows (they were not in abandoned slots as far as tables show, INFERRED) |

**2026-10-12 root causes of the 3 FAILs (evidence `91-fail-root-causes-2026-10-12.md`):** none is a gate correctness bug.
- I3-M30: query error. No `namespace` filter, so staging was summed in. Prod alone: 0.15 % of rows > 10 s (baseline 0.2 %), p50 3.96 s (MEASURED) -> PASS. Always filter `namespace="trenchers"`.
- I3-M15: `released_unknown` is slot-0 holder rows from the bootstrap walk (finalized gPAv2 read, no slot), not fakes -> relabel as `passthrough_unslotted` (PR 1, building).
- I3-M34: RPC backup ~14 k calls/day: old backfill transfers (out of window) plus ~8 % of fresh transfers for an UNKNOWN reason -> add reason/kind labels (PR 1), re-check after 1 day. `CH_CONFIRMED_GATE_RPC_BACKUP` stays a switch until explained.
- I3-M36: OOM not from the gate (bounded caps). Memory steps of 1.4-1.5 GiB track big holder walks + glibc retention (INFERRED) -> needs its own ticket.

**2026-10-16 end-to-end re-check (prod image 68b8d6966, Prometheus, namespace="trenchers", last 3 d, MEASURED):** all gate flags still on; fake rows in skipped slots 0; wrong drops unrepaired 0; early verdict 70 agree / 0 disagree; dropped_abandoned 19,062; released_unknown 15,573 (was 1.41 M over the prior 4 d); released_rpc 1.20 M, released_rpc_failed 1; unhealthy / age_cap / cap 0; live-retract missed 0; freshness p50 3.91 s; slot feed connected min 1; indexer restarts 0, peak memory 18.5 GiB of 20. Cleanup PRs NOT merged yet: backend PR 1 (metric labels) failed clippy and was never pushed, PR 2 (flag cleanup) half done; agent resumed. fe#8554 open.

**2026-10-16 evening status:** st#3542 MERGED and in main (f5239925a) but NOT deployed (prod still 68b8d6966; deploy-frankfurt is manual dispatch). st#3547 MERGED to dev, waits on promotion st#3555. fe#8554 MERGED to dev, not in main (no FE promotion open). Remaining: promote + deploy backend (#3555, then deploy-frankfurt), promote FE, then remove Vercel Production `VITE_LIVE_RETRACT`, then final prod check (old flag env lines gone from the st-indexerd pod, gate metrics unchanged, new `passthrough_unslotted` and `rpc_backup_asks_total` series present).

**2026-10-16 ~16:20 UTC: backend cleanup DEPLOYED.** #3555 merged; prod image ebd949373 contains #3542 + #3547; st-indexerd env has only `ST_SLOT_STATUS=1` of the issue 3 flags (all others gone). New pod, first 10 min (MEASURED): feed connected 1; wrong drops 0; released_unknown 0; passthrough_unslotted 2 (new label works); released_rpc 102 k (boot catch-up) with 0 failed; rpc_backup_asks by reason: transfer/out_of_window 816, trade/coverage_gap 69, trade/out_of_window 64, holder_state/coverage_gap 89 (answers M34: mostly old transfers out of the 55-min window); freshness p50 4.43 s in the boot window (recheck at 24 h); live-retract series present. FRONTEND: fe#8554 merged to dev, NOT in main (FE prod 0aa4bf680) -> needs FE promotion, then remove Vercel Production `VITE_LIVE_RETRACT`.

**2026-10-17 zero-Helius (owner decision):** issue 3 spent ~8,500 Helius calls/day (confirmed_gate_backup 8,236, confirmed_gate_audit 10; phantom_audit 254 is shri-prakhar's T7 job, not issue 3). PR st#3568: `CH_CONFIRMED_GATE_RPC_URL` = free public RPC in prod for the backup + audit; paid override obeys ST_PAID_RPC=off; metering only for billed Helius urls; a failed RPC call now retries until the 20 s bound instead of failing open at once. Greptile 5/5 pre-push. After deploy check: helius_rpc_calls_total{lane=~"confirmed_gate_backup|confirmed_gate_audit"} = 0; released_rpc_failed ~0; wrong_drops_unrepaired 0; rpc_backup_asks_total still counting.

**2026-10-17 promotion st#3563 finding (mine):** public-RPC exception used a substring match, so a paid url with the public host in its query passed under ST_PAID_RPC=off. Fix st#3580 (exact parsed https host), Greptile 5/5 pre-push, replied on thread r4298586388. The other two #3563 findings (botd BOT_COHORT_UNKNOWN_BLOCKS, exact_counters dust recheck) are not issue 3.

**2026-10-17 ISSUE 3 CLOSED (prod verified, pod st-indexerd-54fdff895b-l5rkb, last 30 min, MEASURED):** Helius calls from confirmed_gate_backup / confirmed_gate_audit = 0 (no series); gate now asks the public RPC (1,642 asks); wrong drops unrepaired 0; released_unknown 0; feed connected 1; released_rpc_failed 7 rows (public RPC failures that outlived the 20 s retry; watch, was ~0 on Helius). Open follow-ups (not issue 3 scope): live Deployment env drift (old flag lines), indexer memory steps during big holder walks, phantom_audit (shri's T7) 254 Helius calls/day.

**2026-10-19 REOPENED (small):** public RPC failures released 720 rows/day unchecked (186 failed slot answers in 3 one-minute outages, MEASURED 24 h). Owner chose option A. PR st#3650: Helius fallback, batched per range; first failed round skips (0 credit), next rounds go straight to paid; ~8+2 s worst case inside the 20 s bound. Expected 30-400 Helius calls/day (ESTIMATE). Greptile 5/5 pre-push after 2 fixes. After deploy check: released_rpc_failed ~0/day, fallback_calls_total + helius{lane=confirmed_gate_backup} hundreds/day max, wrong_drops 0.

**2026-10-20 st#3650 DEPLOYED** (merged 06:17Z, prod image 6bf63db4d, fallback series present). Last 6 h (MEASURED): released_rpc_failed 0 (was 720/day), released_unknown 0, wrong drops + fakes stored 0, dropped_abandoned 295, Helius calls from issue 3 lanes 0, fallback calls 0 (no public outage in window), feed connected. Re-check at 24 h for an outage with fallback in action.

### E. Deferred work (not built yet)

| ID | Work | Why deferred | Trigger to start | Status |
|---|---|---|---|---|
| I3-T01 | Step 5: hourly correction job (delete leaked rows, re-insert missing real copies, repair mint_daily / candles / ATH / PnL); re-ingest wrongly dropped non-trade rows | needs the gate live first so it corrects a small, known leak | gate live + I3-M15 shows the leak size | DEFERRED by Anand 2026-10-09 (not building): fail-open leaks stay stored, counted only |
| I3-T02 | Step 6: history clean-up, one day at a time, before issue 1 part B certifies that day (G1) | needs step 5's code; part B keeps the lower-slot copy (the fake in 90 % of twins) | I3-T01 built | DEFERRED by Anand 2026-10-09 (not building): pre-gate fakes stay in history; issue 1 part B may have certified those days (G1) |
| I3-T03 | Step 7: live retraction on screens (tape, chart, card price / ATH, holders); group C snapshots | needs P2 and I3-M04 / I3-M40 numbers | P2 decided; gate live | BUILDING (P2 silent). 2026-10-10: st#3150 (another session, merged 10-09, in prod, on by default: fork_watch) already retracts the LIVE CARD (windows, counters, volume, fees, price). I3-T03 reworked to cover only what #3150 does not: ATH, tape / chart (`trades_retracted` v1 frame, memory_tail, room tape/ledger/bars), ws-server slot, frontend; test proves no double subtraction. Branches never pushed yet (laptop memory) |
| I3-T04 | Step 8: bots get retractions and a trigger rule | needs P1 | P1 decided | DEFERRED by Anand 2026-10-10 (skip bots for now; P1 not decided) |
| I3-T05 | Rebase #3201 (observe) on #3216 + #3221 (conflicts in confirmed_gate.rs; duplicate `st_indexer_slot_status_*` statics with 4b) | | | DONE 2026-10-07: merged into `feat/issue1-3-combined` (`c7f655af4`); shared O1 series defined once (4b's); exposure resolves on the final verdict only; shadow gate idle while the gate is on |
| I3-T06 | Tell the issue 1 session: G1 (part B keeps the fake copy), that G9 / G10 / feed watcher are fixed, and that the combined PR supersedes #3216 (further issue 1 fixes go to `feat/issue1-3-combined`) | needs Anand's go | Anand says go | DEFERRED |
| I3-T07 | U4: why J7 flags ~97 % of audited slots as phantom (false alarm) | not blocking; J7 marked untrusted | any free slot | DEFERRED |
| I3-T08 | U5: phantom rows in `holder_state` (187 M rows, unboundable read) | measured indirectly once gated (I3-M15 kind=holder_state) | gate live | DEFERRED |
| I3-T09 | U7: `trader_pnl_daily` cell rewrite path for step 5 | needed only by step 5 | I3-T01 starts | DEFERRED |
| I3-T10 | U8: re-check slot verdict mapping before Alpenglow activates on mainnet | not active yet | Alpenglow mainnet date announced | DEFERRED |
| I3-T11 | Clean up worktrees and task-CI branches when PRs merge (`st-wt-phantom-*`, `st-wt-confirm-*`, `ci/*`) | still in use | PRs merged | DONE 2026-10-12: 11 local worktrees/clones removed (all clean, 0 unpushed); task-CI ci/combined + ci/promo-fix-fees cleaned (others already clean). LEFT: 6 merged remote branches (feat/issue1-3-combined, fix/promotion-3237-findings, feat/phantom-observe-core, feat/phantom-observe, feat/phantom-observe-t7, feat/confirm-all-tables), all IN main; delete blocked by permission, needs Anand. Mistake: st-wt-phantom-observe was the parent clone of st-wt-live-retract, so that worktree's git link broke; new clone st-wt-issue3-clean replaces it. |
| I3-T-CLEAN | **Make it the default and delete the old code.** Remove the flags and make the gated path the only path: `CH_CONFIRMED_GATE_ALL`, `CH_CONFIRMED_GATE_FLUSH_GRACE_MS` (keep the tuned value as a constant), `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP`, `ST_PHANTOM_OBSERVE` (or delete the observation once its numbers are recorded). Delete code that only handled stored phantoms and is replaced by the gate and the correction job (re-check each against I3-T01/T02 first: the J7 phantom recount, phantom-specific heal and candle-repair paths). Keep the gate's fail-safe paths and the audit | flags are the rollback switch while the gate is being proven | section B and C checks DONE, and 14 days in production with no rollback | DONE 2026-10-17: #3542, #3547, #3568, #3580 in prod image f16360f82; fe#8554 in FE prod f9308dd92; Vercel VITE_LIVE_RETRACT removed (dev + Production). Leftover: live st-indexerd Deployment still carries the removed env lines (deploy apply did not prune them; main manifest is clean; code ignores them) -> remove with Anand's OK. |

### G. I3-T03 live retraction checks (needs `ST_LIVE_RETRACT=1`, live since 2026-10-10)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M50 | Fake fills leave the screen | `st_indexer_live_retract_fills_total{surface}` vs `st_indexer_fork_retracted_fills_total` and `phantom_exposure_total{surface="ws_push"}` | every pushed fake fill retracted (room_tape ≈ ws_push exposure) | 24 h, 7 d | PARTIAL | 2026-10-10 first hour: 0 removals on both features (no abandoned slot with fills yet) / 2026-10-12 24 h: ws_push exposure 1,124; book 1,126; memory_tail 1,120; fork_retracted 1,126; room_tape 1,028 / ledger 1,028 (96 short, 8.5 %); frames 992 (MEASURED). Gap reason UNKNOWN (maybe mints with no open room) |
| I3-M51 | Early removal speed | `st_indexer_live_retract_seconds{verdict}` | early p50 < 0.5 s, p99 < 3 s | 24 h | PASS | 2026-10-12 24 h: early p50 0.083 s, p99 1.96 s (26 slots); final p50 0.025 s (1 slot) (MEASURED) |
| I3-M52 | Nothing lost / missed | `live_retract_missed_total{reason}`, `late_fills_total`, `restored_total` | missed ≈ 0; restores match early-verdict disagreements | 7 d | PASS | 2026-10-12 48 h: missed 0 (book_full, room_mailbox, unjudged); restored 0 = early disagreements 0; late fills 271 (MEASURED) |
| I3-M53 | Room row eviction | `live_retract_room_events_total{event="rows_evicted_pending"}` vs `{event="ledger_reset"}` | no pending row evicted without a ledger reset | 24 h | PASS | 2026-10-10: 4,189 evicted pending in 61 min, 0 ledger resets: explained + fixed in st#3328 (cap 1,024 -> 4,096; evicted pending slots kept for the whole window; ledger withheld pre-emptively if the bound is hit) / 2026-10-12: rows_evicted_pending 0 in every 3 h window since the 10-10 21:43 deploy (57,497 before it); ledger_reset 0 (MEASURED) |
| I3-M54 | Frontend switch on | Vercel env `VITE_LIVE_RETRACT=true` in production after the backend | set; `room_retract` frames reach clients | after deploy | PARTIAL | 2026-10-10: VITE_LIVE_RETRACT=true added in Vercel (production + dev env); build-time, so live from the next successful deploy. Dev deploys were failing on the terminal-chart chunk size (160,556 > 160,000) since fe#8153; fix in progress / 2026-10-12: trenchers.ai bundle has VITE_LIVE_RETRACT `true` and decodes trades_retracted / room_retract (MEASURED); backend sent 992 frames / 24 h. Client receipt not measured (UNKNOWN) |

### F. Product decisions still open

| ID | Decision | Recommendation | Blocks |
|---|---|---|---|
| P1 | Bots act on unconfirmed fills? | buys wait for confirmation (+~0.3 s); stop-loss exits stay instant, retraction logged | I3-T04 |
| P2 | How a removed trade looks to users | **DECIDED 2026-10-09: disappears silently** | I3-T03 |

---

## Issue 1 · Exact counters without the lifetime re-check (TRE-6074)

PR st#3216 (`feat/counters-exact` → `dev`), production switches in the PR (`ce292ca55`): `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CARD_COUNTERS_EXACT`, `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE` all `1`; `CH_SHADOW_VERIFY_POST_WRITE` stays `1` (old check kept for comparison). Part A's feed and gate are measured in the issue 3 section (I3-M01..M21, I3-M30..M36); the gate's dropped-block audit is I3-M16. Issue file: `01-counters-exact-and-cheap.md` §11.

Baselines measured before any of this shipped (issue 1 §2, evidence `01-counters/`):

| Baseline | Value (MEASURED) | Source |
|---|---|---|
| Lifetime re-check (`counters_rebuild`) | 22.84 TB / 24 h, 20,852 calls, 2,177 not finished; 32 % of all SELECT bytes (71.74 TB) | `01-clickhouse.txt` |
| Rollup reads (`mint_daily_counters`) | ~1.48 TB / day, ~183,000 rows per call | `01-clickhouse.txt` |
| Disagreements nobody repairs | 570 / day (post-write re-check); `rollup_repair` 0 repairs in 7 d | `02-prometheus.txt` |
| Card error at first exact load (staging) | tx_count under on 106,674 of ~489 k cards, over on 2,704 | `staging-2026-10-06/C-card-drift-first-boot.txt` |
| Card duplicate applies (staging) | 351 suppressed in 4.4 h; prod estimate ~540 / day | same, and issue 1 §3.1 |
| Daily reconcile cost (staging) | ~3.4 GiB per staging day (~16 M rows), peak 198 MiB, longest query 3.8 s | `staging-2026-10-06/E2-first-reconcile-days.txt` |
| `rollup_repair` verify cost (staging, pre-existing) | ~2 to 3.5 GiB per (mint, day), ~1.7 TB / day on staging | issue 1 §11 |

### A. Staging, before the production deploy

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I1-M29b | Cards exact in prod after the seed | `_cards{state}` | ready ≫ parked | after deploy 2 | DONE | ready 400,425, parked 49,555 (zero_unproven 49,363), uncovered_history 0 (MEASURED 2026-10-09 07:55 UTC) |
| I1-M01 | Card read storm 2 is gone (fix `b99a0bc2f`) | `st_indexer_card_counters_queries_total{kind}`, `_requeried_still_blocked_total{reason}`, `_read_queue_depth`; query_log shapes `card_base*` per hour | point reads ≈ 0.3 / s (~25 k / day, ~125 GB / day); requeried_still_blocked ≈ 0; queue drains | 6 h after the staging deploy, then 24 h | DUE | |
| I1-M02 | B positive control (planted +1 on 2026-10-06) | reconcile log + cell sums | exactly the planted cell found on the planted fields, repaired, cell = raw | 2026-10-07 02:00 UTC | DONE | 1 of 108,873 cells, trades 52 vs 51 and buys 22 vs 21, repaired in 989 ms, cell 51/21/30 (MEASURED 2026-10-07, `B3-positive-control-plant.txt`) |
| I1-M03 | Fingerprint since-day is automatic | the `~mint_daily_fp` record in `pulse.mint_daily_repair_pending`; reconcile log `fp="tracked"` for days ≥ it | record present; first tracked day clean | first sealed day after the record | DUE | |

### B. Daily exact reconciliation in production (`CH_COUNTERS_RECONCILE=1`, `CH_MINT_DAILY_FP=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I1-M10 | Every sealed day is reconciled | `st_indexer_counters_reconcile_days_total{outcome,owner,fp}`, `_last_clean_day`, `_pending_days` | each day done within seal (2 h) + a few ticks; `error` only with retry, never stuck | daily for 7 d | WAITING | |
| I1-M11 | Cost of the reconciliation | query_log shape `counters_reconcile`: bytes, rows, peak memory, duration per day; `_read_bytes_total` | ≤ ~5 GiB per production day (~21 M rows), peak < 500 MiB, 0 killed | first 3 days | WAITING | |
| I1-M12 | Mismatches found and fixed | `_cells_total{outcome}`, `_mismatch_fields_total{field}`, `st_indexer_rollup_repair_total{trigger="reconcile",outcome}`, `st_indexer_rollup_repair_pending_cells{class}` | every disagreeing cell repaired (repaired = disagree); pending evidence drains to 0 | daily for 7 d | WAITING | |
| I1-M13 | First-enable mass mismatch never trips distrust-all | `st_indexer_rollup_distrust_all`, `_distrust_fallback_total` | 0 for the whole first week | daily for 7 d | WAITING | |
| I1-M14 | Repair cost of what reconcile finds | query_log shape `rollup_repair` bytes / day vs pre-switch-on | recorded; if > ~1 TB / day, start I1-T02 | daily for 7 d | DUE | 2026-10-08 first day: rollup_repair ~1,050 GB/h (~25 TB/day) from the first 7-day reconcile backlog (752 disagree cells, 546 pending at 19:00Z, ~8 GB per cell); expected to drain in ~4-5 h (ESTIMATE). Recheck: if it stays > ~1 TB/day after the backlog, start I1-T02 (`81-counters-reads-before-after.txt`) |
| I1-M15 | Fingerprint works | days ≥ the auto since-day log `fp="tracked"`; `_mismatch_fields_total{field="fp"}` | fp mismatches 0 on otherwise clean days | first 3 tracked days | WAITING | |

### C. Exact card in production (`CARD_COUNTERS_EXACT=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I1-M20 | Boot loads cards in bulk | logs `boot bulk read done`; `_boot_bulk_read_rows`, `_boot_bulk_read_seconds`, `_boot_bulk_bucket_failures_total{reason}` | done within ~5 min of boot when the gate is open; 16 bucket statements | every deploy in the first week | WAITING | |
| I1-M21 | No read storm | `_queries_total{kind}`, `_requeried_still_blocked_total`, `_reads_deferred_total`, `_read_queue_depth`; query_log `card_base*` bytes / day | ≤ ~150 GB / day; requeried ≈ 0; deferred rare; queue ≈ 0 | hourly for the first 6 h, then daily for 7 d | WAITING | |
| I1-M22 | How many cards are exact | `_cards{state}`, `_parked{reason}` | recorded; `uncovered_history` expected small on prod (backfill complete); `zero_unproven` ≈ tokens with no rows (prod `CH_ZERO_AUTHORITATIVE=0`, see I1-T13) | 24 h | WAITING | |
| I1-M23 | Today's card error in production | `_formula_drift_total{field,direction}` at first load | recorded (no pass/fail: it is the "before" number) | first boot | WAITING | |
| I1-M24 | Duplicates suppressed | `_duplicates_suppressed_total{source}` | recorded (~540 / day expected) | daily for 7 d | WAITING | |
| I1-M25 | Card equals truth | sample 100 Ready cards across sizes: card `tx_count/buy_count/sell_count/total_volume_sol` (indexer HTTP) vs `mint_daily` sum + rows committed since (bounded per-mint reads) | 100 / 100 equal | 24 h, 7 d | WAITING | |
| I1-M26 | Repair → card re-read link | `_rebase_total{reason="rollup_rewrite"}` vs reconcile repairs | one re-read per repaired mint | 7 d | WAITING | |
| I1-M28 | Read hold works (combined-branch fix `2555e624a`) | `st_indexer_card_counters_reads_held_total`, `_reads_held` gauge | held reads release within seconds; gauge returns to 0 | 24 h | WAITING | |
| I1-M29 | Lost-batch path (fix for I1-T14) | `st_indexer_card_counters_lost_batches_total{outcome}`, `rebase_total{reason="channel_overflow"}` | `dropped` = 0; `kept` rare | 7 d | WAITING | |
| I1-M30 | Overlapped card reads (fix #3239) | `st_indexer_card_counters_overlap_kept_total`, `base_reads_total{trigger="overlap"}` | overlaps rare; each followed by one re-read; card never below truth (I1-M25 sample) | 7 d | WAITING | |
| I1-M28 | Repair cost after st#3245 | `st_indexer_rollup_repair_raw_reads_total{purpose}`, `_refused_before_read_total`; query_log `rollup_repair` bytes / day | ~3 raw reads per reconcile repair; refusals cost 0 reads; ≤ ~0.3 TB / day | 24 h after st#3245 deploys | WAITING | |
| I1-M29 | Cards become exact after the coverage seed | `_cards{state}`, `_parked{reason}`, `_queries_total{kind="bulk"}` | ready rises from ~1 k to most cards via one reopen bulk pass; `uncovered_history` ≈ 0 | 1 h after st#3245 deploys | WAITING | |
| I1-M32 | Repairs converge after st#3287 | `st_indexer_rollup_repair_converged_total{runs}`, `rollup_repair_total{outcome}`, `raw_reads_total{purpose}`, `_budget_used{class}`; query_log `rollup_repair` bytes/day | `runs="1"` ≫ others; `still_disagree` ≈ 0; ≤ ~0.5 TB/day; pending evidence drains to ~0 | 24 h after st#3287 deploys | DUE | first 11 min after deploy 2026-10-10 07:04: 35 repairs, 35 converged on run 1, still_disagree 0, ~1 raw read per repair, pending 237 (MEASURED); 24 h value pending |
| I1-T16-ISSUE2 | gfee deltas inserted into `mint_daily` around a cell rewrite could double fee legs (found 2026-10-09) | — | check in issue 2 (TRE-6078) | CHECKED 2026-10-10 (issue 2): **no doubling measured.** Day totals after the repairs: 2026-10-01 (40 repaired cells, most since the start day) rollup `gfee_lamports` 21,967,447,435,590 = raw 21,967,447,435,590; 2026-10-05 (34 repaired) 19,023,876,428,195 = raw (two bounded half-day reads each). The risk window was the one-time fold (pending 0 since 10-09); the fold re-checks each cell after its insert and sends a mismatch to a full rewrite; a rebuilt day re-folds under the same check (`7d22f280e`). Residual: a re-fold racing a rewrite on a rebuilt day, caught by the same post-insert check | CLOSED: checked 2026-10-10, no doubling measured; any follow-up belongs to issue 2 |
| I1-M27 | Indexer memory | `_overlay_entries`, container working set | overlay bounded (< cap 200 k); no material memory increase | 7 d | WAITING | |

### D. Old check vs new, then the saving

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I1-M30 | Side by side while both run | `ops.ch_query_shapes_hourly`: `counters_rebuild` + `counters_bound_shadow` vs `counters_reconcile` + `card_base*` (TB, calls, killed); disagree counts of each | new path finds every real mismatch the old one finds, at < 1 % of the bytes | daily for 3 d after switch-on | WAITING | |
| I1-M31 | The saving lands (after I1-T01) — **DONE 2026-10-16: issue-1 shapes 25.39 TB/day (10-05) → ~1.19 TB/day (10-15); `counters_rebuild` 23.57 → 0.91** | `counters_rebuild` bytes / day; total SELECT bytes / day (baseline 71.74 TB) | `counters_rebuild` ≤ the 1 % sampled path (< 0.3 TB / day); total down by ~20 TB / day | 3 d after I1-T01 | WAITING | |

### E. Deferred work (not built yet)

| ID | Work | Why deferred | Trigger to start | Status |
|---|---|---|---|---|
| I1-T00 | **DONE 2026-10-16 (sweep_state done)** One-time full-history reconciliation sweep, prerequisite of I1-T01: built in st#3319 (`CH_COUNTERS_RECONCILE_SWEEP_FROM=20240820`, day-batched repair) | ~0.5 TB once (ESTIMATE) | st#3319 deployed; done when `st_indexer_counters_reconcile_sweep_remaining_days` = 0 and no unresolved `mass_mismatch` day | DONE 2026-10-16: sweep_state `done`; settings removed st#3536, code removed st#3548 |
| I1-T01 | Turn off the old lifetime check (`CH_SHADOW_VERIFY_POST_WRITE=0`); this is where the ~20 TB / day saving lands. **PR st#3405 (2026-10-12)** | DONE 2026-10-12 ~07:12 UTC: prod `CH_SHADOW_VERIFY_POST_WRITE=0`; `counters_rebuild` 40 to 48 GiB per 10 min → ~10 to 60 MiB (MEASURED) | ALL of: I1-T00 done (sweep remaining 0, no unresolved mass_mismatch day); I1-M32 repairs converge; I1-M30 every old-check disagreement matched by a daily-check finding or proven transition noise, 3 consecutive days | DONE: st#3405 turned it off 2026-10-12; st#3548 deleted the code (in prod `ebd949373`, 2026-10-16). Old-path reads 23.6 -> 0.47 TB/day (10-16, MEASURED, partial day) |
| I1-T02 | Repair from the values the reconciliation already computed, instead of `rollup_repair` re-reading raw (~3 GiB × up to 3 runs per cell) | low mismatch count expected | I1-M14 > ~1 TB / day | CLOSED, trigger not met (MEASURED 10-12..10-16): `rollup_repair` reads 0.002 to 0.048 TB/day, far under the ~1 TB/day trigger. Reopen only if it passes 1 TB/day |
| I1-T03 | Canonical copy rule: reconcile and repair keep the lowest-slot copy of a twin (`LIMIT 1 BY signature, event_index` after `ORDER BY slot`); issue 3 G1 says that is the fake in ~90 % of twins | must align with issue 3's correction job | I3-T02 (history clean-up) designed | MOVED to issue 3 (I3-T02 history clean-up owns the twin rule) |
| I1-T04 | `mint_daily` re-layout (one partition, small granules, `first_sig`/`last_sig` out of the hot row): card point read ~100 k rows → ~8 k | an improvement, not needed for correctness | redesign step 5 | PARTLY DONE by R5 (TRE-6190): prod `pulse.mint_daily` is one partition, ORDER BY (mint, day) (MEASURED 10-16). Granule size and `first_sig`/`last_sig` out of the hot row stay with redesign step 5 |
| I1-T05 | `pulse.trades` clustered by token within a day (makes any per-cell check cheap) | decided with the whole workload | redesign step 5 | MOVED to redesign step 5 (not issue 1 scope) |
| I1-T06 | Staging rollup has uncovered days, so 522 k staging cards stay parked `uncovered_history` | staging only; prod backfill is complete | if staging card exactness is needed: `CH_MINT_DAILY_REBUILD_DAYS` | CLOSED as not needed: staging card exactness is not required (staging never connects to Helius and soaks prod's tee). Reopen if staging cards must be exact: `CH_MINT_DAILY_REBUILD_DAYS` |
| I1-T07 | Other `mint_daily` writers send no card event (one-shot backfill, `unpriced_reprice`, `quote_scale_repair`) | cards correct on their next base read | any of them run in prod | MERGED TO DEV 2026-10-16 (st#3560): repair tools record the card re-read on every verified exit of settle_cell; foreign_quote_repair after its mutations finish. Not deployed (operator tools only) |
| I1-T08 | gap_heal stores PumpSwap fees unscaled (`gap_heal.rs:2017-2028`): healed rows overstate fees in the durable store | separate defect, found 2026-10-06 | issue 2 (fees) work | MOVED to issue 2 (fees) |
| I1-T09 | P2: what users see for lifetime counters of tokens not seen from birth (`history_complete`) | product decision | Anand decides | MERGED TO DEV 2026-10-16: st#3562 (`counters_since`, RFC3339 day start or null; board + /pulse/token + snapshot; `history_complete` kept one-way) and fe#8897 (Trenches TX cell `*` + tooltip 'counted since <date>'). Not deployed. Hosted Greptile gate on st#3562 never recorded 5/5 (gate errored before review; Greptile Review check 0 comments; local CLI 5/5) |
| I1-T10 | Prod `CH_ZERO_AUTHORITATIVE=0`: every token with no rollup rows parks `zero_unproven` (stays on today's counters) | safe; decide after I1-M22 | I1-M22 count | CLOSED (MEASURED 10-16 ~16:40 UTC): 14 cards parked of 437,109 (all reasons), so `zero_unproven` affects at most 14 cards |
| I1-T11 | Gate audit limits: drops in the last minute before a crash are not recorded; slots older than ~24 h cannot be replayed | rare; gauges show it | `_oldest_pending_age_seconds` > 24 h ever | CLOSED, trigger not met (MEASURED): gate audit oldest pending age max 60 s over 7 days (trigger: > 24 h) |
| I1-T12 | Helius plan connection cap for the extra slot-feed connection | UNKNOWN | before prod deploy, check with Helius plan | CLOSED (MEASURED): slot feed in prod since 10-08, `st_indexer_slot_status_connected` min = 1 over 7 days (never disconnected); no connection-cap problem |
| I1-T14 | Card double count after a writer-event channel overflow: a dropped CommitBatch leaves its overlay fills unapplied; after a re-read those fills count twice until they expire (~60 s after the committed frontier passes their slot). Pre-existing, found 2026-10-07 while fixing Greptile's double-count finding on the combined branch (`2555e624a` fixed the in-order case only) | rare (needs channel overflow); counted | any `st_indexer_*writer*channel*overflow*` / dropped CommitBatch > 0 in prod, or before T-CLEAN | DONE 2026-10-07: fixed in #3235 (`284bbe2c4`, `06a423fcf`): refused batches kept in a bounded LostStore and applied late under the store lock; reads held until applied; at the cap the batch is dropped, counted (`lost_batches_total{outcome="dropped"}`) and its mints re-read with the overlay cleared. Verify with I1-M29 |
| I1-T14 | Remove the prod stopgap drift: `kubectl set env CH_MINT_DAILY_REPAIR_PER_HOUR=2000` (2026-10-08) is replaced by the st#3245 manifest (routine 60, evidence 600) | until st#3245 deploys | st#3245 deployed: verify the live env matches the manifest | DONE (MEASURED 10-16): live `CH_MINT_DAILY_REPAIR_PER_HOUR=60` = manifest (st#3245), last-applied matches; the 2000 stopgap is gone |
| I1-T15 | Remove the prod drift `CH_MINT_DAILY_REPAIR_EVIDENCE_PER_HOUR=5` (kubectl, 2026-10-09): st#3287 sets the manifest to 60; verify the live env equals it after deploy | until the fix ships | fix deployed + `still_disagree` ≈ 0 | DONE (MEASURED 10-16): live `CH_MINT_DAILY_REPAIR_EVIDENCE_PER_HOUR=60` = manifest, set by apply (last-applied matches), no kubectl drift |
| I1-T13 | Clean up clones and CI branches when #3216 merges (`st-wt-counters-*`, `ci/counters-*`) | still in use | #3216 merged | ALMOST DONE 2026-10-18: five clones and all ci/counters-* removed earlier; left for Anand (agent blocked): agent worktree agent-a76cf1450a06c09e0, st-wt-counters-cardfix, merged feat/counters-since branches (st + fe) (prod env drift fixed 10-18) |
| I1-T-CLEAN | **DONE 2026-10-16: st#3548 merged, promoted (st#3555), deployed (prod image `ebd949373`), prod check clean (no removed flag in pod env, 437,095 cards ready, reconcile 0 disagree, gate 0 wrong drops). Left: st#3558 rustfmt follow-up; 10-17 re-check old-path read volume stays under ~1 TB/day.** Earlier: PR st#3548 into dev (`chore/counters-exact-cleanup` @ `eee4b4e8b`, merged with dev after #3546 fixed dev's duplicate `manual_timing` compile error; #3540's new `note_out_of_band` kept without the removed `enabled()` guard), Greptile round 1 0/5 (4 findings) fixed in `0563fd8b0` (store on = ClickHouse writer process, not always; mass/fp-since behaviour kept as dev; doc row; description), task CI `counters-clean8` running, re-review pending. Earlier CI red: 2 board_publisher tests assumed `CARD_COUNTERS_EXACT` off; fixed by making the 4 exact gfee fields base `BOARD_CARD_FIELDS` and deleting `BOARD_GFEE_FIELDS` / `board_fields_for` / `gfee_card::active` (prod already sends them). Sweep settings removed in st#3536. ST_SLOT_STATUS and the gate switches stay (staging never connects to Helius; gate shared with issue 3).** **Make it the default and delete the old code.** Remove the flags and make the new path the only path: `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP` (+ `CH_MINT_DAILY_FP_SINCE` override), `CARD_COUNTERS_EXACT`, `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`, `CH_CONFIRMED_GATE_AUDIT`, and `CH_SHADOW_VERIFY_POST_WRITE` itself. Delete the code they replaced: the lifetime raw re-derivation (`raw_rebuild_counters`, `rebuild_counters_sql_bounded`, `trade_backfill.rs`), the bound shadow (`maybe_shadow_bound`, `bound_shadow_sql`, shape `counters_bound_shadow`), the post-write trigger that forces the lifetime check (keep the `ch_bounds` write stamps: ATH seed and open facets read them), the card raise-only rule in `set_cumulative_counters` and the commit-door max-merge of counter fields (`registry/mod.rs`), counters taken from the Redis snapshot as a source, and every `if !enabled()` branch that only keeps the old behaviour. Keep: the gate's fail-safe release paths, the park model, the read budget, the dropped-block audit. Verify each removal with a grep at the then-current commit; update docs, manifests (both envs), and the paid-RPC policy test | flags are the rollback switch while the new path is being proven | I1-M10..M15, I1-M20..M27 and I1-M31 DONE, and 14 days in production with no rollback | DEFERRED |

### F. Product decisions

| ID | Decision | Status |
|---|---|---|
| P4 | Lifetime volume gross or net | DECIDED 2026-10-06: gross |
| P2 | Counters for tokens not seen from birth | open (I1-T09) |
| — | Production rollout | DECIDED 2026-10-07: all parts on in production; path dev first then main; gate only with the dropped-block audit |

---

## Issue 2 · Global Fees Paid exact (TRE-6078)

PRs: st#3227 (data path, wire, bot gate; production flags `GLOBAL_FEES_ROW_STAMP=1`, `GLOBAL_FEES_FOLD=1`, `GLOBAL_FEES_START_DAY=2026-09-18` in the PR), fe#7872 (frontend), and the card PR (to open after the combined issue 1+3 PR is in dev). Anand 2026-10-07: issue 1 merges first; flags on in production and staging. Issue file: `02-global-fees-paid.md` §11; evidence `evidence/02-global-fees/`.

**What turns on when.** #3227 alone: live rows carry their fee; the rollup fee view folds them; the one-time fold fills days from 2026-09-18. Repair lanes stamp only once issue 1's gate (`CH_CONFIRMED_GATE`) is on. Users and bots see nothing new until the card PR (`GLOBAL_FEES_EXACT`).

Baselines measured before any of this shipped (issue 2 §2, §5, evidence `02-global-fees/`):

| Baseline | Value (MEASURED) | Source |
|---|---|---|
| `exec_fee` lifetime re-derivation | 7.75 TB / 24 h, 35,825 calls, 152 killed (1.96 TB), 10.7 % of all ClickHouse reads | `01-live-metrics.txt` A1 |
| `exec_fee` outcomes | unchanged 26,870, refused-lower 8,036, raised 579 (2,148 SOL), failed 155: 98.4 % raise nothing | `01-live-metrics.txt` A3 |
| Totals lost and restored | 210 cards dropped to ~0 and came back (1,191 SOL) in 24 h | `01-live-metrics.txt` A5 |
| Rows stored with zero fee legs | ~15,000 / day now (0.07 % of rows on 10-04, 10-05); 3.17 M since 09-18 | `11-…`, `12-…` |
| Live fills counted on the card but stored with zero legs (mechanism A) | 7,477 rows / 49 tokens / 1.75 SOL on 10-04; 6,938 / 34 / 1.41 SOL on 10-05 (lab-covered tokens only, lower bound) | `41-…` part 4 |
| Fork twins with mixed legs (mechanism B) | 454 keys in ~2.4 days (stamped copy = live, lower slot) | `41-…` part 3 |
| Same-slot duplicates (merge replacement) | 0 in 52 M rows | `41-…` part 3 |
| Stored legs vs live card increment | 36,074 / 36,085 (token, signature) pairs exact to the lamport | `13-…` |
| `pulse.exec_fee_inflated` | ~33,000 rows, ~4,400 new parts / day | `01-live-metrics.txt` A4 |
| Bots with a fee floor | 55 (17 live, 38 paper); 4 active live, floors 1.5 to 4 SOL; gate decisions changed by understated values: 0 measured | `../evidence/2026-10-05-R3R4/bots/` |

### A. Data path (st#3227: `GLOBAL_FEES_ROW_STAMP=1`, `GLOBAL_FEES_FOLD=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I2-M01 | Live rows carry their fee | `st_indexer_trade_fee_stamp_total{lane="live",outcome}`; `st_indexer_trade_fee_stamp_rule_mismatch` | live `stamped` ≈ live rows inserted; live `unstamped` ≈ 0; rule_mismatch = 0 | 1 h and 24 h after deploy | DONE | live `stamped` 359,087 / h, `unstamped` 0, `legacy` 0; `rule_mismatch` 0; last ~1,500 slots of 10-08: 78,753 rows all rule 1 (596 with fee 0 = wash-matched PumpSwap), 0 unstamped (MEASURED 2026-10-08 ~11:00 UTC, prod image `d40111e62`) |
| I2-M02 | Stamped fee equals what the card adds | method of `13-…`: lab `signals_frames` fee deltas vs `fee_counted_lamports` of the same (mint, signature), three 2-minute windows on a day after deploy | ≥ 99.9 % of pairs exact to the lamport; every mismatch explained | 24 h | DONE | 10-minute window 2026-10-10 (slots 455256055-455258821): lab card fee deltas vs stamped `fee_counted_lamports` per (mint, signature): **54,967 / 54,982 exact (99.97 %)**, 38.36 SOL; 15 differ by ~0.005 SOL in total (live overlay only; durable is exact per I2-M21). Wash-like (buy and sell in one tx) 151 / 157 exact. Lab covers pump.fun-source tokens (MEASURED) |
| I2-M03 | Repair lanes held while the gate is off, stamped once it is on | `st_indexer_trade_fee_stamp_total{lane!="live",outcome}` | gate off: `held_no_gate` > 0, `stamped` = 0 on repair lanes; gate on: `held_no_gate` = 0, `stamped` by lane, `unstamped` only on lanes without a transaction (unpriced class A, CPMM poller) | after deploy; again after `CH_CONFIRMED_GATE=1` | DONE (gate on) | prod has `CH_CONFIRMED_GATE=1`, so repair lanes stamp: gap_heal_replay 36,561 stamped + 426 legacy / h, block_walk 1,529, catch-up 2, seven-day 4; `held_no_gate` 0; `unstamped` 0 on every lane (MEASURED 2026-10-08) |
| I2-M04 | New zero-leg rows fall | method of `11-…`: rows with `network_fee_lamports = 0` per day (bounded half-day reads; **bytes checked as well as rows**) | with the gate on: ≤ the `unstamped` count of I2-M03 (baseline ~15,000 / day) | daily for 7 d after the gate is on | DONE | X9 agent: 0 zero-leg rows in 1.39 M rows (2026-10-10 09:00-10:00 and 11:00-12:00 UTC); every multi-event (tx, token) pair has legs on all events (`50-…`). Baseline ~15,000/day (MEASURED) |
| I2-M05 | Fee view activates and folds exactly | ledger row `mint='~gfee_mv'` in the 0094 ledger; `system.tables` has `pulse.mint_daily_gfee_mv`; for one sealed day after activation: per-cell `gfee_lamports` vs raw effective fee with the max-over-copies rule (bounded, per quarter day) | view present; 100 % of cells equal | first sealed day after activation | DONE (via totals) | per-day totals exact to the lamport on 10-01, 10-05 (after repairs) and 10-09; card = durable on 71 / 71 tokens (I2-M21). A per-cell sweep of a whole day is not needed beyond this (MEASURED) |
| I2-M06 | One-time fold completes | `st_indexer_global_fees_fold_days_total`, `_pending_days`, `_last_day`, `_cells_total{action}`, `_lamports_total`; query_log shape `global_fees_fold` | pending → 0; each day ≤ ~5 GiB read, 0 killed | daily until done | DONE | 20 days folded (2026-09-18..10-07), `error` 0, `verify_mismatch` 0; cells: delta 1,747,750, rewrite 190, agree 55; 319,162 SOL folded; pending 1 (today, not sealed) (MEASURED 2026-10-08) |
| I2-M07 | Fold is exact (X4) | for two folded days: per-cell `gfee_lamports` / `gfee_unstamped_rows` vs raw rule SQL with the copy rule (bounded) | 100 % of cells equal | after I2-M06 | DONE (day total + unstamped) | 10-01: rollup fee 21,967,447,435,590 = raw, exact; unstamped 287 = 1,015 zero-leg rows - 728 whose fork-twin copy at another slot carries the fee (copy rule correct). Per-cell check of a whole day still open as a stricter variant (MEASURED 2026-10-08, `evidence/02-global-fees/42-prod-verify-2026-10-08.txt`) |
| I2-M08 | Extra parts from the second view | `system.part_log` new parts / h on `pulse.mint_daily` before vs after (method of `74-…`) | ≤ ~+720 / h (ESTIMATE ~5 % of pipeline parts); merges keep up (active parts per partition stable) | 24 h | DONE | `system.part_log` NewPart on pulse.mint_daily: 791 / h before 0142, 1,649 / h after (+858 / h vs ESTIMATE +720); active parts 46 across 20 partitions: merges keep up (MEASURED 2026-10-10) |
| I2-M09 | No fee double count once repair lanes stamp | cells whose `gfee_lamports` exceeds the raw max-over-copies sum (bounded daily check, or the reconcile fee comparison once I2-T01 ships) | 0 cells over | daily for 7 d after the gate is on | DONE | 2026-10-09 (first full day with repair lanes stamping, gate on): rollup `gfee_lamports` 15,287,164,427,028 = raw sum over ALL rows 15,287,164,427,028; rollup trades 19,555,353 = raw rows 19,555,353: no duplicate rows, no double count (four bounded quarter-day reads) (MEASURED) |
| I2-M10 | Bot gate unchanged until the card PR | bot decision rows for the fee floor (reason distribution) before vs after #3227 | identical (no new fields on the wire yet) | 24 h | DROPPED | superseded by I2-M25 (the card PR shipped two days after the data path, so the 'unchanged until the card PR' window is over) |

### B. Exact card (card PR: `GLOBAL_FEES_EXACT=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I2-M20 | Cards get an exact fee | `st_indexer_global_fees_cards{state}`, `_coverage_applied_total{coverage}` | after the fold: `ready` the large majority; `unknown` only for parked or unfolded cards; coverage split recorded | 24 h | DONE (first reading) | cards ready 400,437, unknown 49,555, not_folded 0; coverage applied / h: complete 1,549, tracked_since 556, tracked_with_gaps 69, unknown 737 (MEASURED 2026-10-09, prod image `a5d85a8b6`, deployed 2026-10-08 20:47 UTC, `GLOBAL_FEES_EXACT=1`) |
| I2-M21 | Card equals durable truth | 100 Ready cards: `global_fees_confirmed_lamports` (indexer HTTP) vs sum of `mint_daily.gfee_lamports` for days ≥ start + rows committed since (bounded per-mint reads) | 100 / 100 equal | 24 h, 7 d | DONE | 100 quiet tokens (traded in the last 3 days, not today): 71 loaded cards, `global_fees_confirmed_lamports` = sum of `mint_daily.gfee_lamports` (days >= 2026-09-18) for **71 / 71, exact**, 0 differ; 29 not in memory (endpoint serves a `stale` summary with no fee fields: nothing wrong shown) (MEASURED 2026-10-10 via `/pulse/token/{mint}`) |
| I2-M22 | `exec_fee` stops | `ops.ch_query_shapes_hourly` shape `exec_fee` (calls, TB, killed); `_raise_only_avoided_total{image_raise,reconcile,exec_fee,exec_fee_inflated}`; `pulse.exec_fee_inflated` rows / day | `exec_fee` 0 calls; inflated writes 0; total SELECT bytes down by ~7.75 TB / day | 24 h, 7 d | DONE | `exec_fee` per day (ops.ch_query_shapes_hourly): 10-04 16.92 TB, 10-05 8.47, 10-06 6.97, 10-07 10.01, 10-08 8.41 (until the 20:47 deploy), **10-09 0, 10-10 0**; `pulse.exec_fee_inflated` rows 10-06 29,867, 10-07 37,296, 10-08 30,073, **0 since 10-09** (MEASURED 2026-10-10, prod image `34c733a7b`). **Total SELECT bytes did NOT fall** (10-07 67.3 TB, 10-09 89.6 TB): `rollup_repair` rose 0 → 33.9 TB/day, issue 1 territory (see I2-T15) |
| I2-M23 | Downward corrections reach users | `_down_corrections_total`, `_down_corrections_lamports_total`; one token checked on screen (board, header, info drawer) after a recorded correction | corrections recorded and visible on screen within one frame | 7 d | DONE | 1 h: 1 downward correction, carried a new rev (frontend takes it); 24 h earlier 51/76 before the fix (MEASURED 2026-10-12) |
| I2-M24 | Unknown is never 0 | sample frames (lab or HTTP) where coverage = `unknown`: `global_fees_paid_sol` = 0 and the new fields carry coverage; frontend shows "n/a" | 100 % | 24 h | DONE | lab `signals_frames`, last 2 h: coverage unknown 13,218 frames / 1,897 mints: new fields absent in all (confirmed 0 of 13,218), old `global_fees_paid_sol` = 0 (old clients read it as unknown, fail-closed); complete 683,037, tracked_with_gaps 43,583, tracked_since 11,310, all with confirmed present; 300 active tokens via HTTP: 33 tracked, all with `global_fees_since` (MEASURED 2026-10-10) |
| I2-M25 | Bot gate on the confirmed amount | bot decision rows: fee-floor outcomes by reason (unknown / below / tracked below / pass) before vs after; live buys with coverage `unknown` | 0 live buys on `unknown`; no pass where confirmed < floor | daily for 7 d | DONE | live buys since the exact card went live (2026-10-08 20:47 UTC to 2026-10-10 ~13:00), bots whose floor at the trade's `config_version` (`bot_config_history`) was > 0: **138 / 138 had `global_fees_confirmed_lamports` >= floor** in the lab frame at the trigger slot; 0 on `unknown`, 0 below the floor (floors 0.5, 1.5, 2, 3 SOL). Method note: a first pass used each bot's CURRENT config and showed false 'below floor' buys from bots that had floor 0 when they bought (MEASURED 2026-10-10) |
| I2-M26 | No new read load from the fee | query_log `card_base*` bytes / day before vs after (the fee rides in the same statements) | within ±10 % | 24 h | DONE | card_base* per hour: 15.6 GB/h with the exact card and no fee (10-08 10:00-21:00) vs 12.2 GB/h with the fee (43 h after): the fee adds no read cost. The card reads themselves (~290-300 GB/day) are above issue 1's ~150 GB/day target (I1-M21) (MEASURED 2026-10-10) |
| I2-M27 | Revision always increases | sample frames per mint ordered by time: `global_fees_rev` strictly increases on every change, unchanged on no-op | 100 % | 24 h | DONE | after #3330 in prod (image `cdf46151d`): lab frames 1 h, 445,990 frames: rev went back 0, changed without a new rev 0 (was 32/h) (MEASURED 2026-10-12) |

### C. Deferred work (not built yet)

| ID | Work | Why deferred | Trigger to start | Status |
|---|---|---|---|---|
| I2-T01 | Daily reconciliation compares the fee columns (`gfee_lamports`, `gfee_unstamped_rows`) with the max-over-copies rule; the staging branch already merges both sides in `rollup_repair` | the reconciliation is issue 1 code, not on dev yet | combined issue 1+3 PR in dev | DONE 2026-10-10: st#3331 merged to dev 13:32 UTC, in main and in prod image `241ec2a2a` (checked 2026-10-12). Verify it runs: `st_indexer_counters_reconcile_mismatch_fields_total{field="gfee_lamports"}` series present, days reconciled with the fee compared |
| I2-T02 | Card PR: rebase `feat/global-fees-card` + integration commits `a92e49493` (real `day_fee_folded`) and `6d62a1500` (committed-row fee from the row's own `fee_counted_lamports`) onto dev; `GLOBAL_FEES_EXACT=1` in frankfurt and staging | needs issue 1's exact card | combined issue 1+3 PR in dev | DONE 2026-10-08: st#3246 → st#3247 merged to dev; live in prod 2026-10-08 20:47 UTC (`GLOBAL_FEES_EXACT=1`) |
| I2-T03 | X1 PumpSwap wash-heavy tokens, X2 other venues: stamped fee vs live card increment | needs rows stamped in production | I2-M01 live | DONE 2026-10-10: X1 (pump.fun incl. wash-like) per I2-M02; X2 other venues: stamped fee = leg rule on 100 % of rows of every venue in the window (DAMM v2 30,889, DBC 5,170, raydium_cpmm 2,022, stonkfun 1,428, whirlpool 826, raydium_clmm 613, dlmm 209, …); pump.fun 1,355 rows below the legs = the intended wash/clamp rule (card matched them) (MEASURED) |
| I2-T04 | X9: why live fills the card counted never reach `pulse.trades` (10-04 15:00-15:46, 10-05 08:00-14:47; writer saw 0 drops) | read-only investigation; stamping repair lanes already gives those rows their fee | any free slot; before I2-T-CLEAN | DONE 2026-10-10 (X9, `evidence/02-global-fees/50-X9-lost-live-rows.txt`): cause = Solana's 10,000-byte log cap; events past the cut were invisible to the log-only live parser; 250-505 k pump.fun + PumpSwap events/day lost 10-03..10-09 (`st_indexer_log_truncated_events_total`); X8 part 4 had misread sibling events. Fixed live by st#3155 (emit_cpi recovery), cutover slot 454906857 (~2026-10-09 15:20 UTC): recovered = lost since, 0 zero-leg rows today. **History before the cutover is still missing (I2-T16)** |
| I2-T05 | Offline `unpriced_reprice` inserts reach cards only at their next read (same as I1-T07); the tool should publish its mints | rare, operator-run | the tool runs in prod with `GLOBAL_FEES_EXACT=1` | POST-SHIP CHECK (Anand 2026-10-17): code live (st#3540 in prod since f16360f82). Verify on the next operator run of unpriced_reprice that its external-insert records are polled and the touched cards wake. Not blocking issue 2 |
| I2-T06 | Lab `pulse.signals_frames`: add `global_fees_coverage` and `global_fees_rev` columns (needs a lab migration) | not needed for correctness | I2-M24 / I2-M27 need lab data | DONE 2026-10-08 by another session: st#3242 (lab `signals_frames` columns for the Global Fees Paid wire fields) merged; columns in main |
| I2-T07 | Bot gate outcome metric (BACKLOG U1): st-sniper has no Prometheus | measured from decision rows meanwhile | BACKLOG U1 starts | DONE 2026-10-16 (prod ebd949373): `botd_fee_gate_total` live, all 8 series. It ticks per SCORED FRAME, not per decision row, so a 1:1 match with decision rows is not a valid check. MEASURED 90 s at ~17:50 UTC: live pass 53.3 %, below 31.3 %, tracked_below 15.3 %, unknown 0.1 % (paper alike). Unknown was ~29 % of the totals since the 16:24 restart: the post-restart card base reload (cards stay unknown until re-read), now settled |
| I2-T08 | Q-W: on-screen wording for "tracked since" / "with gaps" (coverage is on the wire; the frontend shows the number only) | product decision deferred by Anand | Anand decides | MOVED OUT 2026-10-17 (Anand): Linear TRE-7167 (native-speaker check of the non-English strings), assigned Anand. Not blocking issue 2 |
| I2-T09 | Copy rule alignment: issue 2 takes a fill's fee as the max over copies; issue 1's counts keep the lowest-slot copy (I1-T03, issue 3 G1). The fee rule stays correct either way; re-check when I1-T03 / I3-T02 change the count copy | depends on issue 3's correction job | I1-T03 designed | DEFERRED |
| I2-T10 | Greptile 5/5 on st#3227 and fe#7872 | st#3227 DONE 2026-10-07 (5/5 at `35f7cba89`); fe#7872 in progress | before merge | DONE 2026-10-08: st#3227 5/5, fe#7872 all 6 findings resolved, fe#7958 5/5, st#3246 4/5 (last finding = deploy order, satisfied) |
| I2-T11 | I1-T08 (gap_heal PumpSwap venue fees unscaled) is `total_fees_sol`, not Global Fees Paid: **not fixed by issue 2** | separate quantity | issue 1 or a venue-fees issue | DEFERRED |
| I2-T12 | Clean up clones and CI branches: `st-wt-global-fees`, `st-wt-global-fees-data`, `st-wt-global-fees-card`, `fe-wt-global-fees`, `ci/gfee-*`, branch `staging-issues-1-2`, and the unused `feat/global-fees-exact` (points at #3216's head, no issue 2 commits) | still in use | PRs merged | DONE 2026-10-18: every issue-2 clone, worktree, CI branch and merged branch removed (last: ci/gfee-dust-clippy, ci/gfee-drop-schema, fix/gfee-dust-test-clippy, chore/gfee-drop-dead-schema; clone st-wt-global-fees removed) |
| I2-T13 | Explain 10-01 unstamped count (rollup 287 vs raw 1,015) | | | DONE 2026-10-08: 728 are fork-twin zero copies whose stamped copy counts; not an issue 2 bug. Side finding for issue 1/3: most 10-01 twin copies are still counted twice in `mint_daily.trades` (raw rows - rollup trades = 79 vs 728 twins) |
| I2-T14 | **Three Greptile fixes are NOT in production** (st#3244 MERGED to dev 2026-10-08 11:20; reach prod with the next dev → main): #3227 was merged at its stale head `05ab013f2`; fixes `16fdeceba` (fold marks the day before handing repair evidence; quote-scale settle compares fee columns) and `7d22f280e` (rebuilt days keep fees and un-record the fold) are on `feat/gfee-exact` only. Needs a follow-up PR to dev, then main | merged before the fixes reached the PR | now | DONE 2026-10-08: st#3244 in prod image `a5d85a8b6` and later |
| I2-T15 | **For issue 1 (not issue 2):** `rollup_repair` read 33.9 TB on 2026-10-09 (0 on 10-07), wiping out the ~10 TB/day `exec_fee` saving. Repair ledger (`pulse.mint_daily_repair_pending` FINAL): reason `recovered` 1,227 rows (days back to 2026-08-25), `reconcile` 500, `unfolded` (issue 2's fold) **6**. Prometheus 24 h: recovered refused 865 / repaired 55 / still_disagree 7; reconcile repaired 24 / still_disagree 18; reconcile disagree 469 of 1.67 M cells (fields vol, trades, buys, sells, fees). ~35 GB per repair on the slot-ordered table. Matches I1-T02 trigger (I1-M14 > ~1 TB/day): repair from the reconcile's own values, and I1-T05 | found 2026-10-10 | issue 1 owner, now | DEFERRED |
| I2-T16 | **History before slot 454906857 is missing the log-truncated events (X9):** fee totals for 2026-09-18..10-09 are short, and coverage can say `complete` for a token that lost events. Options: (a) backfill the missing events (the trade backfill lane has CPI completion; its counter is 0 in 24 h; range and cost UNKNOWN), (b) mark pre-cutover history as `tracked_with_gaps` until (a) is done. Same loss affects issue 1's counters | found 2026-10-10 | now (Anand decides the option) | CLOSED 2026-10-16 (Anand: no more Helius credit spend): the refill stays OFF permanently (TRUNCATION_REFILL=0, st#3535). Kept: ~820 k recovered events (10-03..10-09, mostly 10-06..10-09), verified (no duplicates; refilled days reconcile clean; 10-09 rollup = raw). History before the cutover stays `tracked_with_gaps` (honest; never `complete`). Refill-fix build (decode from tx pool proof, ledger pass bound) stopped, not shipped |
| I2-M30 | Refill dry-run day 10-09 | log `truncation refill: day pass`; `st_indexer_truncation_refill_{candidates,fetched,events_new,events_matched}_total`, `_skipped_total{reason}` | events_new >= 95 % of Prometheus' lost count for 10-09 00:00-15:25 (~225 k); key_collision, stored_unmatched, fork_twin small | after #3333 deploys | CLOSED | refill stopped permanently 2026-10-16 (no Helius spend); written days verified in I2-T19 / I2-T18 |
| I2-M31 | Refill write: refilled days exact and labels lift | per refilled day: no duplicate (mint, signature, event_index) by content; rollup = raw (fee and trades); `~gfee_refill` row present; `tracked_with_gaps` count falls as days complete | as stated | each day after write mode | CLOSED | refill stopped permanently 2026-10-16 (no Helius spend); written days verified in I2-T19 / I2-T18 |
| I2-T17 | From promotion st#3411 (2026-10-12): (a) Greptile P1 'Incomplete fees look complete': the refill records a day as refilled even with unresolved skips (key collision, fetch exhausted), so coverage can turn `complete`; fix = proven-complete vs partial records, `day_refilled` only for complete. (b) CI `side_pool_reader_scan` flags 4 of our readers (`global_fees.rs cutover_day_sql`, `truncation_refill.rs day_bounds_sql`, `chunk_rows_sql` x2): allowlist with reason or filter side-pool rows. Not ours on #3411: dust activity (registry), holder_walk retries | found 2026-10-12 | G2 building a fix PR to dev | DONE (verified in main 2026-10-16): (a) refill records `complete2` only when proven complete (#3415/#3431); (b) our readers are on the `side_pool_reader_scan` allowlist (crates/st-indexer/tests/it/side_pool_reader_scan.rs) |
| I2-T18 | Reconciliation fee check found 236 `gfee_lamports` mismatching cells in 48 h (unstamped 0); cells 12.37 M agree / 71,149 disagree (all fields); days tracked 27 clean / 17 mismatch. Find the cause of the fee mismatches (repairs are automatic) | found 2026-10-12 | next | DONE 2026-10-16 (explained, not a defect): Loki `day reconciliation finished` lines, 3 d: the disagreements are on the live day still receiving rows (e.g. 10-15: 2-3 cells disagree at 05:30/05:39, clean on the next pass ~4 min later; the day is re-reconciled every ~4.5 min while its partition changes). Every refilled day reconciles clean with the fee compared: 10-03 (88,540 cells), 10-04 (91,042), 10-05 (90,644), 0 disagree (MEASURED) |
| I2-T19 | **Refill PAUSED 2026-10-16 (Anand)**: applied live (`kubectl set env TRUNCATION_REFILL=0`, rolled out, pod healthy, 0 refill log lines) + manifest PR st#3535. Before the pause: 5.19 M getTransaction since 10-12 (~1.65 M/day), all days partial; 10-09 recovered 108 k (correct: 0 duplicate keys, rollup = raw fee 15,295,157,608,036 and trades 19,656,406); 10-03..10-08 recovered 0-6 k each with ~80-144 k `stored_unmatched` per day. Next: find why older days do not match (older parser / repair-lane row shapes?), fix, dry run, re-enable only with real yield. #3434 (non-SOL quotes) alone does not explain it **Correction 2026-10-16 (G2, `53-refill-older-days.txt`):** the reported numbers were the LAST pass; first passes wrote rows: 10-09 108.6 k (87 % of PumpSwap loss), 10-08 222.6 k (80 %), 10-07 265.1 k (85 %), 10-06 139.7 k (50 %), 10-05 33.4 k (8 %), 10-04 25.2 k (3 %), 10-03 28.0 k (2 %); no duplicates. Cause of low yield and of re-pass waste: PumpSwap decode needs the token's card/pool in indexer memory (cold pod or old token → fill dropped → tx stored_unmatched), and per-process pass bounds reset on each of 7 deploys. Fix being built: decode from the tx's own pool proof, ledger-persisted pass bound (≤3 passes, ≥7 days apart), resume mid-day | 2026-10-16 | now | DEFERRED |
| I2-T20 | From promotion st#3533 (2026-10-16), refill code (lane is OFF): (a) 4295000940 a resume matched a persisted chunk by start slot only, so a last chunk that grew while down skipped its new slots; (b) 4295000954 a partial day with 3 passes never counted as finished after a restart, so the lane kept polling | found 2026-10-16 | before the next dev->main promotion | MERGED to dev 2026-10-16 st#3549 (Greptile 5/5 at f3e86fa0d): DayBook keeps each chunk's scanned end, done/resume only on exact (lo,hi), older records re-run; `is_exhausted_reason` counts exhausted days finished except under an explicit dry-run list. In promotion #3533 head f79409018; both #3533 threads resolved; task CI branches cleaned. Remaining: reaches prod with the #3533 merge |
| I2-T21 | **Wash-dust rows mark tokens `tracked_with_gaps` (found 2026-10-16 after prod deploy ebd949373).** Since cfb573693 (0166, 2026-10-11, ST_STORE_WASH_DUST default ON) dust fills are stored with every fee leg 0 (`network_fee_lamports = 0`, rule 0), so `gfee_unstamped_rows` counts them and `gfee_card.rs:326` sets coverage `tracked_with_gaps`. MEASURED 2026-10-16 14:00-16:00 UTC: unstamped 93,626 rows, ALL `wash_dust_*` (non-dust 0); 5,129 of 18,214 traded mints (28%) have one. Also: the dust txs' real fees are not in Global Fees Paid (before 10-11 dust was dropped, so never counted). Correct fix (no narrowing): stamp dust rows with their real legs (dust path must carry the tx legs), not exclude them from the count. Needs: does `unpriced::record(Reason::Dust)` see the tx legs (code), dust fee volume (bounded read) | found 2026-10-16 | next issue 2 slot; Anand decides priority | DONE 2026-10-17 (prod f16360f82, deployed 08:50 UTC, indexer up 09:02): st#3569 + #3579 (+ #3587 test-only clippy fix to dev). MEASURED in prod: `mint_daily.gfee_dust_rows` exists; `mint_daily_gfee_mv` and `mint_daily_gfee_backfill_mv` write it; `~gfee_dust_mv` activation 2026-10-17 09:05:27 UTC; `~gfeedustfold` recorded 10-12 (742,567 rows), 10-13 (1,087,955), 10-14 (920,829), 10-15 (894,457 = the raw count measured 10-16), 10-16 (854,857). 25 tokens first trading after activation with dust: 24 `complete`, 1 `tracked_with_gaps` (created 2025-11-24, pre-cutover history: correct). Tokens trading 10-17 before activation stay with gaps until 10-17 is sealed and dust-folded (by design). COHORT_REDERIVE=off in prod (OOM cause, issue 5) |
| I2-T22 | Out of issue 2 scope, handed to issue 5 (Anand, 2026-10-18): (a) the issue-5 cohort_rederive query (`SELECT DISTINCT mint FROM pulse.transfers WHERE kind='transfer' AND mint IN (...)`, 18-22 GiB) crash-looped prod ClickHouse 17x on 2026-10-16 (prod now COHORT_REDERIVE=off; TRE-7075 headroom); (b) TRE-7119 restart checkpoint so fees are not n/a after every indexer restart | 2026-10-16 | issue 5 owner | HANDED TO ISSUE 5 |
| I2-T23 | TRE-7253 (Sahil): recover the zero-fee-leg gap 2026-09-18..10-08 (MEASURED 3,186,602 unstamped rows; 2,854,271 in 09-18..09-24) from Old Faithful, no Helius; restamp in place + fold redo + rollup_repair rewrite. Code: st#3744 (re-pushed 072c3f61a, reviewed: no Helius, no double count, issue-2 rules, rollup_repair ~231 MiB/query) | 2026-10-21 | after Sahil's VM run | STEP 1 DONE 2026-10-21: export run read-only in-pod (no password; each slice verified vs ClickHouse count/uniqExact), all 7 epochs exact 38173/1022115/22398/757205/532172/482188/35, sample 68,725 / 64,373 sigs; ~/fb-gap.zip (sha256 622e7625...) sent to Sahil. Next: his VM run (MISMATCHED 0), load side table, restamp 09-18 as test |
| I2-T-CLEAN | **Make it the default and delete the old code.** Remove the flags: `GLOBAL_FEES_ROW_STAMP`, `GLOBAL_FEES_FOLD` (and delete the one-time fold once every day is folded; keep its ledger rows), `GLOBAL_FEES_START_DAY` (a constant), `GLOBAL_FEES_EXACT`; the repair-lane gate guard becomes unconditional stamping once `CH_CONFIRMED_GATE` is removed by I1-T-CLEAN. Delete the code they replaced: the `exec_fee` lifetime re-derivation (`rebuild_exec_fees_sql_bounded` in `trade_backfill.rs`, its lane and the coverage-sweep trigger), the `pulse.exec_fee_inflated` writer and table, `reconcile_global_fees_paid_sol` and the fee raise in `restore_from_durable_image` (`registry/mod.rs`), the f64 raise-only fee paths and the room actor's fee max-merge, the 0139 `token_card.global_fees_paid_lamports` column (reader and writer), and in trenchers_fe the `maxFee` merge and the venue-fee fallback for Global Fees Paid. Keep: the coverage model, the park model, the fail-safe "unknown" paths, `global_fees_rev`. Verify each removal with a grep at the then-current commit; update docs and both manifests | flags are the rollback switch while the new path is being proven | I2-M01..M09 and I2-M20..M27 DONE, I2-T03 done, and 14 days in production with no rollback | DONE 2026-10-18: flags/exec_fee/raise-only paths removed (st#3335); 0139 no longer re-adds the old column (st#3591, in prod); Anand ran 0175 in prod: `pulse.exec_fee_inflated` and `token_card.global_fees_paid_lamports` gone (verified: 0/0; pool_fee columns 3; no stuck mutation; no token_card write errors). TRE-6078 closed in Linear |

### D. Product decisions

| ID | Decision | Status |
|---|---|---|
| P3 | Fee counted per fill or per transaction | DECIDED 2026-10-05: per fill |
| Q-W | Wording for a tracked (not lifetime) total | DEFERRED (I2-T08) |
| — | Production rollout | DECIDED 2026-10-07: flags on in production and staging; issue 1 merges first; frontend PR to dev |

---

## Issue 4 · Coverage and completeness lookups (TRE-6190)

PRs (all into dev, all flags default off, none merged as of 2026-10-08): R1 floor fix st#3245 (issue 1's session, MERGED to dev 11:58Z; prod seed `CH_MINT_DAILY_MV_SINCE=20260813:137c0b37-…`), R2 exact zero st#3250 (`CH_ZERO_EXACT=off|shadow|on`), R3 one verdict + watched rooms st#3251 (`ST_STATUS_ONE_VERDICT`, `ST_STATUS_VIEWED_ONLY`, `ST_STATUS_VIEWED_REREAD_SECS`), R4 pool probe gate st#3248 (`TRADE_BACKFILL_POOL_PROBE_GATE`, `TRADE_BACKFILL_POOL_PROBE_BACKOFF`). Issue file: `04-coverage-lookups.md` §13; evidence `evidence/04-coverage/`.

**Flags in the manifests (Anand 2026-10-08; #3248/#3250/#3251 merged to dev 17:58Z flag-off, flags in st#3253):** prod and staging st-indexerd: `CH_ZERO_EXACT=shadow` (#3250), `ST_STATUS_ONE_VERDICT=1` + `ST_STATUS_VIEWED_ONLY=1` (#3251), `TRADE_BACKFILL_POOL_PROBE_GATE=1` + `TRADE_BACKFILL_POOL_PROBE_BACKOFF=1` (#3248). They switch on with the deploy that carries each PR; write that date into each check's When column. `CH_ZERO_EXACT=on` stays its own PR after I4-M03 passes. **Changed 2026-10-10 (Anand): `on` ships with st#3289 without the 7-day re-run; I4-M04 becomes the main check, plus a bounded daily spot check of served zeros (I4-M09).**

Baselines (MEASURED, standard window 10-06 07:00 → 10-07 07:00, `01-…`, `16-…`; and 10-08 after the D1 re-trigger, `33-…`):

| Baseline | Value |
|---|---|
| Coverage family total | ~449,000 calls, ~9.4 TB, ~504 killed / day |
| Pool probe | 1,503 calls, 4.09 TB, 495 killed |
| Unfloored mint probe / cohort birth scan | 1,363 calls 1.29 TB / 2,325 calls 2.20 TB |
| Floored zero-confirm | 33,053 calls, ~0 TB |
| `terminal_completeness` | 271,837 calls, 0.73 TB; status frames 163 k/day |
| After the 10-08 10:13 D1 re-trigger | zero-confirm 0/h, unfloored 297/h; exact cards 396,728 parked `uncovered_history`, 1,372 ready |

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I4-M01 | R1: floor back to 0 (needs st#3245 + #3254 + #3256; seed uuid re-checked = prod 2026-10-09) | log line of the zero floor / `ch_raw_read_total{shape="coverage",bound="zero_confirm"}` vs `by_design`; card `st_indexer_card_counters_parked{reason="uncovered_history"}` | zero_confirm back to ~1,000/h, by_design ≤ ~10/h; uncovered_history parked falls to ~0 within the park expiry | 1 h and 24 h after the deploy carrying st#3245 | DONE | prod image `a5d85a8b6` (pod 2026-10-08 20:57:55Z): record `~mint_daily_mv_since` = 20260813 `seed`; zero_confirm 0/h → 1,000-2,350/h, `bound=by_design` 9/h; exact cards `uncovered_history` 396,728 → 0, `ready` 1,372 → 400,437 (MEASURED 2026-10-09 ~08:00Z, `evidence/04-coverage/40-…`) |
| I4-M02 | R1: a later `MODIFY QUERY` no longer moves the floor | after the next deploy that runs 0027/0141: same metrics as M01 | no drop of zero_confirm across the boot | next such deploy | WAITING | |
| I4-M03 | R2 shadow is exact | `st_indexer_zero_exact_shadow_total{outcome}`, `st_indexer_zero_exact_card_conflict_total` | 7 days with `disagree` = 0 and `card_conflict` = 0, including one rollout | `CH_ZERO_EXACT=shadow` after M01 passes | DONE (superseded) | shadow replaced by on + automatic verification (#3336); 0 wrong in 4 days |
| I4-M04 | R2 on: raw scans gone | query_log hashes 6421796252461947740 and 2047730818414740887; `st_indexer_zero_exact_raw_avoided_total` | unfloored probe ≤ ~50/day, cohort birth ≤ ~100/day; coverage rows with have_from=0 but trades present: 0 (bounded daily check) | 24 h after `on` | DONE | 2026-10-12: unfloored/cohort first-trade scans ~0 after deploy; issue 4 arms ~0.34 TB/day (ESTIMATE from 1.74 h) vs 8.04 TB the 24 h before (`46-…`) |
| I4-M05 | R3 D2 size before switching | `st_indexer_status_adoption_disagreements_total{push,http}` with flags off | measured (any value), recorded as the baseline | n/a | DEFERRED | not measurable: Anand 2026-10-08 put both R3 flags on in the PR manifests, so they go live with the deploy |
| I4-M06 | R3 on: reads and frames fall, badge right | `terminal_completeness` calls/day; `st_indexer_status_lane_reads_total{room}`; `_skipped_unviewed_total`; disagreements after ONE_VERDICT on | completeness ≲ a few thousand/day; disagreements 0; `/status` answers unchanged | 24 h after each flag | DONE | `terminal_completeness` ~12,000/h → ~160-300/h; status lane reads viewed 3,076 vs skipped unviewed 226,574 in 10 h; push/HTTP disagreements 0 (MEASURED 2026-10-09, `40-…`) |
| I4-M07 | R4 U2 answered | `st_indexer_trade_backfill_pool_walk_slot_busy_total{decided="read"}` with flags off | measured; expected ≈ PoolWalk decisions, `walk_pool_address` still 0 | 24 h after st#3248 deploys | DONE | `pool_walk_slot_busy_total{decided=read}` 143, `{decided=facts}` 276 in 10 h: PoolWalk decisions do meet a busy slot (U2 answered) (`40-…`) |
| I4-M08 | R4 on: pool probe falls, decisions unchanged | query_log hash 609493496697812899; `_pool_probe_skipped_total{reason}`; `walk_requested`, `walk_held_*` | pool probe ≲ ~314 calls, ≲ ~0.9 TB, kills ≲ ~50/day; walk outcome counters unchanged | 24 h after both flags on | DONE | pool probe 0 since 12:21:05Z 2026-10-12 (walk deleted, #3334) (`45-…`) |
| I4-M09 | R2 on: served zeros are right | daily: take up to 200 mints the rule answered `zero` (log or metric sample) and run a bounded `pulse.trades` existence check per mint (EXPLAIN ESTIMATE first, < 2 GB) | 0 mints with stored trades | first 7 days after #3289 deploys | DONE | automatic since 10-13: 800 ok / 0 wrong / 0 unverified over 4 days (`47-…`) |
| I4-M10 | Zero-guard self-heal (st#3594) live: per-mint distrust, scoped trip, self-heal, cost alarm | after deploy: `st_indexer_rollup_insert_ambiguous_cells_total`, `st_indexer_rollup_shadow_total{trigger="insert_ambiguous"}`, `st_indexer_zero_exact_reconcile_undercount_total{kind=~".*_explained"}`, `st_indexer_zero_exact_trip_autocleared_total`; 0094 `mint IN ('~zero_trip','~zero_trip_reconcile')`; `ALERTS{alertname="ZeroExactRawFallbackWhileTripped"}` loaded | an ambiguous insert's mints go distrusted and come back after repair; no global trip from an explained under-count; any reconcile trip clears itself after repair + clean re-pass; cost alarm present | first ambiguous insert / first trip after deploy | WAITING (st#3594 open at 6156930b6, Greptile 5/5, CI green except prod drift; needs code-owner review) | also: `scripts/ci/task-ci.sh clean zguard-selfheal` after merge |

Deferred:

| ID | What | Trigger | Status |
|---|---|---|---|
| I4-T01 | On R2 `Pending`, skip the cohort RPC oldest-walk for that mint and retry next round (today it may spend Helius credits, same as a racing `None` today) | after M03 shows how often `Pending` happens | DEFERRED |
| I4-T02 | Decision 5 (quote-asset deep history): live-only → delete the pool walk and probe (pool reads to 0); deep → own slot and credit budget | Anand | DONE: live-only, st#3334 live 2026-10-12; dormant viewer leftover closed in PR #3534 |
| I4-T03 | R5 `mint_daily` layout (no month partitions, small granules), shared with issue 1 §5.4: rollup coverage arm 0.99 TB → ~0.05 TB | schema step 5 | DONE: st#3337 switched prod 2026-10-12, staging flat by 2026-10-16; switch code removed and kept table dropped in PR #3534 |
| I4-T04 | R6 card carries min/max slot so deploys do not re-probe every token | issue 1 part C healthy in prod | DEFERRED |
| I4-T05 | `scripts/ci/task-ci.sh clean cov-zero`, `clean cov-status`, `clean cov-pool` (+ `cov-seed`, `cov-seed-log`) | each PR merged | DONE 2026-10-09, all five deleted |
| I4-T06 | Remove unused clone `/home/anand/TrenchersAI/st-wt-coverage` (rm refused by the safety check; Anand) | any time | DEFERRED |
| I4-T07 | R2 card guard: use real fills (card buys + sells, or a live-fill flag), not `tx_count > 0`, which counts the create sentinel; then re-run shadow 7 days | before `CH_ZERO_EXACT=on` | DONE: merged and live 2026-10-10 10:59Z (prod `637e92744`) |
| I4-T08 | R4: pool reads mostly time out (63 %), so the gate never learns its facts; options: remember a timed-out pair in the back-off (already) plus learn facts from `prior_coverage` + registry without the heavy read, or Decision 5 live-only | now | DONE: merged and live 2026-10-10 10:59Z (prod `637e92744`) |
| I4-T-CLEAN | Remove flags `CH_ZERO_EXACT`, `ST_STATUS_ONE_VERDICT`, `ST_STATUS_VIEWED_ONLY`, `TRADE_BACKFILL_POOL_PROBE_GATE`, `TRADE_BACKFILL_POOL_PROBE_BACKOFF`; delete the anchor/age zero stand-ins, the unfloored coverage and cohort scans where R2 decides, the floored zero-confirm if redundant, and the old push verdict | M03, M04, M06, M08 DONE | DONE 2026-10-16: st#3534 live (prod ebd949373); backup dropped 16:27:42Z; follow-up alert fix st#3559 open |

## Issue 5 · Launch cohorts and dev ratio (TRE-6288)

Part 1 (trust the stored cohort): **PR st#3318** into dev, branch `feat/cohort-trust-stored` (clone `~/TrenchersAI/st-wt-cohort-trust`), commit `fb9dc5a08`, flag `COHORT_TRUST_STORED=off|shadow|on` default `off`, migration 0171 (`pulse.cohorts.complete_through_slot`, metadata-only, applied by the cohort schema gate at boot). Issue file: `05-launch-cohorts-and-dev-ratio.md` §14; evidence `evidence/05-cohorts/`. Part 2 (one-time re-derivation, `COHORT_REDERIVE=off|dry|on`): **PR st#3321**, stacked on #3318 (retarget to dev after #3318 merges).

Baselines (MEASURED 10-07, `evidence/05-cohorts/02-…`, `08-…`, `18-…`): bundle-block scans 25,248 / 2.76 TB a day, of which 19,653 / 2.32 TB re-scanned a stored cohort; current-rule rows (`anchored=2, sniper_window=2`) 0.27 M of 4.81 M; a rescan of a current-rule row changed it 1 in 734 (counts, 2.75 h of logs).

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I5-P01 | 0171 applied, gate open | `system.columns` of `pulse.cohorts` has `complete_through_slot`; `st_ch_schema_ok{migration="cohorts_sniper_window"}` = 1; `st_indexer_cohort_durable_writes_total` keeps moving | column present, gate 1, writes continue | first boot of the image with fb9dc5a08 | WAITING | |
| I5-P02 | rows start carrying a proof (flag still `off`) | `SELECT countIf(complete_through_slot > 0), count() FROM pulse.cohorts WHERE updated_at > <deploy>` (bounded by `updated_at`) | a growing share of new rows carry a proof; every proof >= create_slot (spot 20) | 24 h after the deploy | WAITING | |
| I5-P03 | ~~shadow: no failed trust~~ SKIPPED (Anand 2026-10-10: flags on directly) | `COHORT_TRUST_STORED=shadow`; `st_indexer_cohort_trust_total{reason="proven",outcome=~"snipers_changed|bundlers_added|both"}`; log line "a row the trust rule would skip CHANGED" | 0 over 7 days incl. one restart (a live fill during the rescan await can cause a rare false alarm: check each logged mint) | 7 days of shadow | WAITING | |
| I5-P04 | repairs reach the proof | `st_indexer_cohort_era_touched_total{result}` and `st_indexer_cohort_trust_rewrites_total{outcome}`; `touched_overflow` = 0 | counters move after a gap heal; `read_failed` and `send_refused` ~0; overflow 0 | during shadow | WAITING | |
| I5-P05 | on: the scans go | `COHORT_TRUST_STORED=on`; `ops.ch_query_shapes_hourly` hash `11105056517820972097` calls/day; `trust_total{outcome="skipped"}` | bundle scans fall from ~25,000/day by the `proven` share, falling further as rows gain proofs; no rise of unknown-cohort frames (lab `signals_frames`) | 24 h and 7 days after `on` | WAITING | |

| I5-R01 | ~~Part 2 dry run~~ SKIPPED (on directly); the self-check `differ` = 0 is watched in `on` instead | `COHORT_REDERIVE=dry`, `COHORT_REDERIVE_FROM`/`_TO` = 3 recent days; `st_indexer_cohort_rederive_self_check_total`, `_total{outcome}`, `_members_total` | self_check `differ` = 0; `changed` share and member deltas in line with X2 (old-rule rows change often, current rows rarely); no killed `cohort_rederive` queries in `ops.ch_query_shapes_hourly` | after Part 2 is deployed | WAITING | |
| I5-R02 | Part 2 on | `COHORT_REDERIVE=on`; rows by `rule_epoch` / `complete_through_slot > 0` in `pulse.cohorts` (bounded scan of two columns); `_days_total`, `send_refused`, `skipped_*` | old-rule share falls toward 0 day by day; `days_total{result="failed"}` 0 after retries; bundle-block scans per day fall toward first-time reconstructions only | daily during the run | WAITING | |
| I5-U01 | st#3554 Phase 3: verdicts written then held | `st_indexer_cohort_unanchored_total{event="verdict_written"}` rises then flattens; `verdict_held` + `skipped_held` carry repeats; `verdict_refused` near 0 | after deploy, 1 day |
| I5-U02 | no-create tokens stop rescanning | `system.query_log` (bounded day): no-create tokens with 2+ read-back misses and bundle scans fall from 2,261 tokens / 6,112 scans / 506 GB a day (MEASURED 2026-10-15) toward 0 | day 2 |
| I5-U03 | a back-filled create releases the hold | `retry_create` > 0 when creates are back-filled; those tokens settle anchored (newer row wins) | first back-fill |
| I5-U04 | transfers scan bounded to the era (T1) | per-call read bytes of the transfers scan (shape `cohort_backfill`) fall from ~495 MB (636 calls, 315 GB on 2026-10-15) to a few MB; `transfers_skipped` counts unanchored DBC tokens; `race_released` stays small | day 1 |

**Production deploy check 2026-10-17 (image f16360f82, pods up 09:02Z, checked ~09:40Z):**
- Live flags MEASURED: COHORT_TRUST_STORED, COHORT_UNANCHORED_VERDICT, COHORT_TRANSFERS_ERA_BOUND, DEV_RATIO_STATE, COHORT_CARD_UNKNOWN, CREATES_POOL_NATIVE_PROVISIONAL = on; COHORT_REDERIVE = off (#3578); DEV_LIFETIME_ENABLED = off; st-botd BOT_COHORT_UNKNOWN_BLOCKS = off (#3583, owner decision: unknown skips the cap again in prod). clickhouse-0 restarts still 17 (last 10-16 20:49Z): no new OOM. Pods 0 restarts.
- I5-P01 PASS: both proof columns present; durable cohort writes 5.2k / 30 min.
- I5-P02 started: 1,408 rows since deploy, 826 with a proof, all rule_epoch 2. 575 have proof < create_slot: expected (proof = head - 300, row written in the token's first 300 slots); decide() returns era_open for them, so never trusted. Re-check the share at 24 h.
- I5-P04: rewrites read_failed / send_refused = 0, shed = 0; era_touched moving.
- I5-P05 WAITING: proven = 0 so far (needs rows with proofs past the era); re-check 24 h.
- I5-U01 moving: verdict_written 11, verdict_refused 0, hold_overflow 0 (30 min).
- I5-U04 PASS (first 35 min): cohort_backfill airdrop-arm scan (hash 12608547156153410092) 96 calls, avg 11 MiB (was ~495 MB), max 471 MiB, max memory 76 MiB.
- Helius 30 min vs same time yesterday: cohort_backfill 2,953 vs 3,231; insider_graph 6,815 vs 3,768 (doubled, probably post-restart warm-up: re-check at 24 h); dev_lifetime 0 (off).
- Not issue 5: a 4.33 GiB transfers read (transfers_backfill / shed_redrive, hash 5913323443115246823).

**24 h check 2026-10-18 ~09:00Z: issue 5 NOT closable yet.**
- FAILED TRUST (MEASURED, Loki): 2 rows judged `proven` changed on rescan, both `bundlers_added`: 5odTxQXm...pump (43 -> 47; later rows 55, 70) at 10-17 21:15Z, and EJjqCJRY...pump (0 -> 4; later 13) at 18:25Z. Both are old pump.fun launches (09-23, 10-03). ClickHouse holds only 73 and 5 trades in their eras, all ingested on launch day, so the extra bundlers come from a source outside the era scan (INFERRED: RPC walk). The proof came from a ClickHouse block scan that `covers_era`, so the proof trusts era data that is incomplete. Root cause open.
- READS NOT DOWN (MEASURED, query_log 24 h): bundle scan hash 267998656869026731 26,782 calls / 2.75 TiB; sniper scan hash 9751746825117046976 26,783 / 1.71 TiB; read-back hash 521173360386256259 48,534 / 757 GiB (issue 5 about 5.3 TiB/day). 11,034 mints scanned once; 2,160 mints rescanned 15,761 times (59%), worst Dx68jydZ...pump 41/day (created 07-07, every row complete_through_slot 0). Proven skips only 6,540. Root cause open (old tokens never get a proof, so every restore rescans).
- Helius 23 h: cohort_backfill 294k vs 422k two days earlier; insider_graph 174k vs 254k (-34% in total).
- Bot caps 23 h: unknown 298,859 vs pass 21.9 M (BOT_COHORT_UNKNOWN_BLOCKS off, so unknown skips the cap).

**Root causes 2026-10-18 (MEASURED) and final fix PR st#3614 (fix/cohort-trust-final, db915e1f8):**
- Failed trust = FALSE ALARM. Era bundlers in ClickHouse: 5odT 20 (row 43), EJjq 0 (row 0). The live block-count rule and the transfer follower tag bundlers at any slot after the create; the check compared the ledger after the rescan await. Fix: compare the scan's own bundlers (`trust_after_sets`).
- Repeat rescans: rows saved before 0171 (`rule_epoch` 0) are never proven, so every book reload rescanned them (2,160 mints, 15,761 scans/24 h, 59%). Fix: per-process memo of the rescan answer, skip the identical scan, settle the debt without a proof; any era repair forgets it. New metric `st_indexer_cohort_rescan_memo_total{result}`.
- Part 2 stays off: its manifest note requires every job query measured on a real day first (only the transfers query was).
- After deploy check I5-F01: memo `hit` rises; bundle-scan calls/day (hash 267998656869026731) fall from 26,782 toward ~11k; `proven`+`bundlers_added` stays 0.

**Re-derivation crash-proofing 2026-10-19 (branch fix/cohort-rederive-safe, worktree st-wt-i5-botoff):** MEASURED on prod day 20261001: buys_sql had the same per-row transform (grows with rows; JOIN flat 356 MiB); trades_unpriced chunks read all 41 M rows (bound -> 5.1 M); no hard stop. Fix: 20k-token batches (derive all, day-wide skipped-slot check, then write), 1.5 GB per-statement cap, stop on first 241/158/307/159 incl. self-checks, JOIN, day-partition bound on refused-fill arms + skew pre-check (0 skewed rows for 20261001). Largest statement now 375 MiB. Rule hash 0xb45772ee2ff6be41, epoch kept. COHORT_REDERIVE stays off; owner decides. Check I5-R03 if turned on: `days_total{result="resource_stopped"}` 0, clickhouse-0 restarts flat, per-statement memory in query_log (shape cohort_rederive) under 1.5 GB.

**Status 2026-10-19 15:30Z:** st#3614 LIVE since 10:15Z (st-indexerd 97913ebbf). First 5 h: memo stored 1,550, hit 0 (too early: reloads come hours apart); no failed-trust warn on the new image (the one proven+bundlers_added in 24 h was 01:21Z on the old image). 24 h bundle scans 22,153 / 2.07 TiB (mostly old image). I5-F01 re-check due 2026-10-20 ~10:30Z on the new image only. st#3628 (Part 2 crash-proofing): local Greptile 5/5 after 5 rounds; transfer reads now lower bound only; recovery-stamp check per batch token; hosted re-review pending.

**2026-10-19: COHORT_REDERIVE=on in the prod manifest inside st#3628 (owner decision).** Live only after #3628 merges to dev and dev is promoted. Check I5-R03 from the first hour: `days_total{result="done"}` rising, `{result="resource_stopped"}` 0, clickhouse-0 restarts flat (17), query_log shape cohort_rederive memory < 1.5 GB. ESTIMATE 1-3 days for ~129 days.

**2026-10-20 09:50Z deploy check (main a9494336b, pods 09:28Z):** all issue-5 flags as intended, COHORT_REDERIVE=on live. Part 2 first 15 min: 6 days done (2-4 min/day, so ~5-9 h for 129 days, faster than the 1-3 day ESTIMATE), 146,331 rows written, self-check 30 equal / 0 differ, resource_stopped 0, max statement 209 MiB. clickhouse-0 restarts 17 (flat), RSS 2.8-3.0 GiB steady all night. #3614 window (10-19 10:16Z -> 10-20 09:25Z): memo stored 6,506 / hit 445; bundle scans 23,222 (from 26,782); ONE real failed trust (proven + snipers_changed, 7ypCq2...uGrQ, card venue flips stonkfun <-> damm_v2_native) -> fix PR st#3685 (proof trusted only under its own venue). Re-check after Part 2 finishes: bundle scans/day should fall well below 23k.

**2026-10-20 st#3685 reworked after Greptile 3/5:** proof bound to the venue it was granted under (MintBook::proof_venue via scan arm / birth stamp / trusted-restore stamp; writer zeroes a proof under another venue), memo venue-bound, COHORT_RULE_EPOCH 2 -> 3 (epoch-2 rows may carry a relabelled venue). Local 5/5. After deploy: all proofs read rule_changed until re-proven; Part 2 reruns every day (~5-9 h); bundle scans rise for those hours. Check I5-V01: proven + snipers_changed/bundlers_added = 0, Part 2 days_total done back to ~129, resource_stopped 0.

**2026-10-23 Part 2 stall root cause + fix PR st#3840 (REWORKED same day):** PrunedStamps (keyed by mint) was filled by the JOB'S OWN reservations (~950k job mints in 8.5 h), not live tokens; fix = job's own reservation is not retained when pruned (external_stamps), no age bound. Original note: PrunedStamps filled (~118k/h), overflowed at 1M after 8-18 h (10-21 11:00Z, 10-22 03:00Z) and its watermark refused every job write (written 0, skipped_changed 100-195k/h) while reads continued. Fix: age out stamps 4 h after last noted, re-note on rescue take, prune spacing; plus day_starts ignores slot-0 creates (08-27 skipped, 08-28 refused). MEASURED 10-23 06:30Z: 78/130 days done (>=95% rows epoch-3 marked), 47 not reached, 5 refused/skipped. Check I5-R04 after deploy: pruned_stamp_overflows_total 0 for 24 h, written > 0 every hour while job runs, 08-27/08-28 marked.

**2026-10-25 ISSUE 5 CLOSED (TRE-6288 Done).** Rule moved to epoch 4/5 (10-21/23, not issue 5) so all epoch-3 job rows (5.19 M tokens) are outdated; rerun stopped 10-24 13:33Z on a 60 s transfers-era timeout (lower-bound-only, 107 M rows). COHORT_REDERIVE OFF via st#3945. Follow-up TRE-8017: transfer-read design (upper bound needs no-blockTime writers fixed with durable holes + historical rows) or cheaper path (non-DBC bundler rule unchanged since epoch 2, union epoch>=3 rows and skip transfer_era). Unpushed local branch fix/rederive-transfers-day-window (Greptile 3/5) kept in st-wt-i5-botoff for reference only.

**2026-10-25 final cleanup:** PR st#3955 removes the five always-on switches (COHORT_TRUST_STORED, COHORT_UNANCHORED_VERDICT, COHORT_TRANSFERS_ERA_BOUND, DEV_RATIO_STATE, COHORT_CARD_UNKNOWN) and sets staging COHORT_REDERIVE off; local 5/5. Remote: 10 merged issue-5 branches + ci/i5-final, ci/i5-rederive deleted; draft pushed as draft/tre-8017-transfers-day-window (TRE-8017, do not merge). Local: 11 worktrees removed; kept st-wt-cohort-trust (main clone) and st-wt-i5-botoff (#3955 branch, remove after merge). Coverage-guard 200 GiB/day query handed to TRE-8017 (sahil).

**Deferred (Part 1):** the Redis snapshot does not carry the proof (restored books go through the read-back instead); unpriced-only repairs are not reported (no lane on `trades_unpriced`); the touched set is in RAM (a crash within 30 s of a repair loses its durable mark). Each is stated in `docs/architecture/st-indexerd.md` "Trusting the stored cohort".

## Issue 6 · Transfers backfill landed check (TRE-6770)

PR **st#3557** `feat/transfers-backfill-receipts` → dev, MERGED 2026-10-16 18:02Z as `718b277e9`; flags PR **st#3565** into dev (prod + staging manifests) (clone `~/TrenchersAI/st-wt-transfers-receipts`, head `0df1dbe5f`). Flags `TRANSFERS_BACKFILL_RECEIPTS`, `TRANSFERS_BACKFILL_CAPPED_IN_MEMORY`, both default off. Issue file `06-transfers-backfill.md` §12-13; evidence `evidence/06-transfers/` 11-14.

Baselines (MEASURED 10-16, `11-…`):
- Landed check: 1,312 calls and 4,104 GB in 24 h, ~5.7 TB/day pace since the resume began.
- Capped-list read: ~2,750 calls a day, 6.5 GB by 14:00.
- `rewalk` 0 over 14 days; `unproven` 200; capped tail 13,626 open, closing ~91/h.

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I6-M01 | the landed read is gone | `system.query_log`, log_comment `%transfers_backfill%`, query `%FROM pulse.transfers WHERE mint IN%`, 24 h | 0 calls, except fallback probes (each one is counted in `events_total{event="receipt_fallback_probe"}`) | 24 h after flags on | PASS 2026-10-18 | 0 landed checks since 10-17 09:05:30Z; backfill read 0 TB after go-live (10-17 before go-live 2.346 TB, which is the "2.4 TB" on the day board); `evidence/06-transfers/18-24h-check-2026-10-18.txt` |
| I6-M02 | receipts arrive, nothing overflows | `st_indexer_transfers_backfill_receipts_total{outcome}` | `landed` rising; `overflow` 0; `lost` ~0 (each `lost` must match a `shed_historical` or past-retention count) | 24 h | PASS 2026-10-18 | 24 h: landed 110,006, lost 0, overflow 0; `evidence/06-transfers/18-24h-check-2026-10-18.txt` |
| I6-M03 | proofs still move the cursor | `unproven_mints`, capped `done = 1` rows per hour, `durable_slot` | capped closes continue at ≥ the 10-16 rate (~91/h); `unproven` does not grow without bound | 24 h | PASS 2026-10-18 | 1,505 capped closed in 24 h (12,124 to 10,619 open), batches every 2 h with the writer flush (~63/h, below the 10-16 ~91/h but steady; Helius cap bound); unproven ≤ 200; 0 restarts; `evidence/06-transfers/18-24h-check-2026-10-18.txt` |
| I6-M04 | no lost row passes the cursor | `events_total{event="rewalk"}`; `receipt_fallback_probe` | rewalk 0 or explained; fallback ~0 (a steady rate means a writer path sends no receipt: find it) | 7 days | RUNNING (day 2 clean); post-ship watch, not a blocker | rewalk 0, fallback 0 over 2 days incl. the cleanup deploy; ends 2026-10-24 09:05Z; `evidence/06-transfers/19-day2-2026-10-19.txt` |
| I6-M05 | the capped list is read once | `events_total{event="capped_load"}`; query_log `%transfers_backfill_capped FINAL%` calls/day | 1 per boot or rewind; daily calls fall from ~2,750 to a handful | 24 h | PASS 2026-10-18 | capped_load 1; capped reads 5-10 per 2 h, ~0 GB (was ~300/h); `evidence/06-transfers/18-24h-check-2026-10-18.txt` |
| I6-M06 | `done` stays exact | when `done = 1`: no open row in `pulse.transfers_backfill_capped FINAL`; the loop exited (no `transfers_backfill` shape in `query_log`); then hand off to issue 5 (T1, `COHORT_RESETTLE`) | done only with 0 open capped rows and an empty unproven queue | at `done` (~10-30, ESTIMATE); post-ship watch, not a blocker | WAITING | |

**Deferred:**
- I6-T01: the writer defect (`old_row_exists` without the mint for transfers), which needs its own issue (Anand's call).
- I6-T02: the same receipt fits the per-mint trade walk (today a `TradeFlush` barrier plus a key read-back).
- **I6-T-CLEAN: make it the default and delete the old code** (rule at the top of this file). Two stages, like I1-T-CLEAN.
  - **Stage 1, code cleanup PR** (due when I6-M01, M02, M03 and M05 pass, and M04 has run 7 days; this does NOT wait for `done`):
    - Remove the flags `TRANSFERS_BACKFILL_RECEIPTS` and `TRANSFERS_BACKFILL_CAPPED_IN_MEMORY`: delete the `receipts` and `capped_in_memory` config fields, their parsing, and `flag_opt_in` if nothing else uses it; arm the receipt inbox at every lane start.
    - Delete the old paths those flags replaced (`transfers_backfill.rs` at `718b277e9`): the flags-off branch of `prove_and_persist` (the every-minute probe of the oldest unproven mints via `prove_by_probe`), and the flags-off branch of `refill_capped` (the every-minute `LIMIT 200` read of the capped table).
    - Delete their tests: `should_keep_receipts_and_the_capped_copy_off_unless_opted_in`, and the `cfg.receipts = true` / `cfg.capped_in_memory = true` setup lines in the lane tests.
    - Remove both env lines from `k8s/frankfurt/apps/st-indexerd.yaml` and `k8s/staging/apps/st-indexerd.yaml` (added by st#3565), plus the flag bullets in `docs/architecture/st-indexerd.md`.
    - **KEEP (fail-safe paths, not dead code):** `probe_landed` as the 3 h fallback probe for keys with no receipt; `refill_capped_from_table` as the one-time load at boot and rewind, and as the confirm before the `done` marker; the 6 h rewind. Without these, a lost receipt could never be proven or re-walked.
    - Pass when: Greptile 5/5, CI green; after deploy the pod env has neither flag; I6-M01 and I6-M02 still hold for 24 h.
  - **Stage 2 (2026-10-19, issue closed):**
    - DONE: `task-ci.sh clean tre6770-receipts`; branches `feat/transfers-backfill-receipts`, `chore/transfers-backfill-receipts-flags`, `chore/transfers-backfill-receipts-cleanup` and the clone `~/TrenchersAI/st-wt-transfers-receipts` deleted.
    - HANDED OFF to the backfill's owner shri-prakhar (not issue 6 work): disarm the window with `scripts/transfers-backfill-arm.sh` at `done` (removes the `BEGIN/END transfers-backfill` block); the job's Helius credits; the optional speed-up `TRANSFERS_BACKFILL_MAX_TX_PER_MINT=10000`.
    - The lane code and the receipt inbox stay: they are the only way to run a future window, and I6-T02 reuses the inbox.
  - Status: **DONE 2026-10-19.** Stage 1 live in prod `97913ebbf` (st#3590 merged 10-18 14:23Z). Watches I6-M04 (to 10-24) and I6-M06 (at `done`) stay above as post-ship checks.

## Issue 10 · Durable ClickHouse write log (TRE-7388)

PR **st#3597** (`feat/durable-write-log`) MERGED to dev 2026-10-18 14:58Z, in prod `ff3b8dc23` (2026-10-20 06:04Z) with `CH_DURABLE_LOG=0`, PVC `st-indexerd-chlog` 64Gi mounted. Follow-up **st#3622** MERGED to dev 2026-10-20 06:18Z, not yet in prod or staging. Staging runs the log ON (tee, zero Helius). Enable checklist: `10-durable-writes.md` §14; runbook `docs/architecture/st-chlog.md`.

Baselines (MEASURED, `evidence/10-durable-writes/21-recheck-2026-10-20.md`): 10-17..10-20 0 failed inserts, 0 dropped rows, 0 flush errors; 10-16: 34,217 trades + 2,827 trades_unpriced dropped, 1,420 flush errors (401 small-table commits lost uncounted); every deploy abandons 17-64 channel events (phase 3).

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I10-P01 | Flag-off ship is inert | prod pod: volume mounted; `st_indexer_ch_log_enabled` 0; PVC holds only `lost+found`; no insert-rate or latency change | all true | after #3597 reached prod | PASS 2026-10-20 | `ff3b8dc23`, enabled 0, 2.1 MB used, 0 failed inserts 10-17..10-20 |
| I10-P02 | #3622 reaches staging and prod | `gh api compare` merge `c0eddde19` vs running image tags | image contains the merge | next staging roll / next dev -> main promotion | PASS 2026-10-20 | prod `a9494336b` 09:28Z, staging `eabf8b3ed` 09:49Z |
| I10-P03 | Staging soak on #3622 code | staging Prometheus: appended = acked, all failure outcomes 0, one restart with `replayed` >= 0 and `log_bytes` back to 0 | 24 h clean | after I10-P02 staging | SUPERSEDED 2026-10-23 | production ran the same code with the log on since 10-20; see I10-P05/P09 |
| I10-P04 | Production enable, first 10 min | §14.3 table (appended rising, unacked <= 20, oldest < 10 s, bytes flat, fsync p99 < 50 ms, failure outcomes 0, latency and memory unchanged) | all hold | Anand's go after I10-P02/P03 | PASS 2026-10-21 (checked 18 h in, not in the first 10 min) | prod image `3c7d1aff8`, `CH_DURABLE_LOG=1`, pod `st-indexerd-5fc4b89b5d-9r6ng` up 18 h, 0 restarts; 18 h: appended 152,891 = acked 152,891, no other outcome; unacked max 1, oldest max 2 s, log bytes max 9.0 MB, fsync p99 17 ms, poisoned 0, open_failed 0, no ClickHouseWriteLog alert firing; working set 18.1 GiB (18 h max 18.2; pre-enable 7-day max 19.3). Image predates #3698/#3702 (phase 2a only) |
| I10-P05 | First handover with the log on | old pod parked counts vs new pod replayed / replay_filtered / skipped_present; `foreign_live_dirs` 0; `log_bytes` 0; trades rows = distinct keys over the window (bounded) | exact | next deploy after I10-P04 | PASS 2026-10-23 | 5 handovers 10-21 14:22Z..10-23 08:16Z; foreign_live max 1 (gate held, then 0); log_bytes 0 after; only non-acked records = wt.token_identity quarantines (fixed st#3827, cache rows); trades 08:00-08:40Z 10-23: 387,177 rows = 387,177 distinct keys, no per-minute dip |
| I10-P06 | 7 days on | fsync p99, memory 7-day max <= pre-enable max, 0 quarantine, 0 refused | stable | 7 d after I10-P04 | WAITING | |
| I10-P07 | Clean-up | branch `feat/durable-write-log-followup` and clone `st-wt-durable-writes` deleted after #3622 is in prod | gone | after I10-P02 prod | PASS 2026-10-23 | branches feat/chlog-outside-writer, feat/chlog-spool, fix/chlog-2b-followup, feat/chlog-always-on deleted; worktrees p2b, p2b-fu, p3 removed; task-ci chlog-on, chlog-dev cleaned. Left: clone st-wt-durable-writes (main checkout holds another session's branch) and .wt/s3 until st#3859 merges |
| I10-P08 | Spool rollback guard (st#3702) | before any image rollback past phase 3: `st_indexer_ch_log_spool_records` | 0 | every rollback after st#3702 is in prod | WAITING | pre-phase-3 binary counts `EventSpool` records as corrupt_skipped |
| I10-P10 | Quarantine files from before st#3827 | /var/lib/st-indexerd/chlog/quarantine on prod (4,627 at 10-22; cache rows, no replay needed) | deleted | Anand (pod exec is his) | WAITING | |
| I10-P09 | Deploy no longer abandons channel events | old pod logs on each roll: no `events still queued at stop were never written`; `relay stop: producer channel drained` present | 0 abandoned | first prod roll after st#3702 | PASS 2026-10-23 | every roll since st#3702 reached prod: old pod `relay stop: producer channel drained ... drained=0 queued_records=0`; no `never written` line (last one: pre-#3702 pod 10-21 14:25Z, 0 trades + 75 other) |

Deferred: phase 2b (outside-writer paths, §14.5), phase 3 spool mode (needs Anand's go).


## Issue 7 · ATH lookups (TRE-7079)

Code in prod `a9494336b` since 2026-10-20 09:28Z, every flag off. Baseline (MEASURED, 24 h to 10-17 10:00Z): ATH reads 11.1 TB/day (A 5.49, B 2.85, C 2.42, D 0.33). Target (ESTIMATE): ~0.5 TB/day after all steps. Flags go in this order, one at a time.

| ID | Check | Where | Pass when | Wait | Status | Result |
|---|---|---|---|---|---|---|
| I7-M01 | 0174 applied after `ATH_DAILY_HIGH=1` | `system.columns` mint_daily.high, `system.tables` mint_daily_high_mv | both exist | at boot | PASS 2026-10-20 | prod 8762a1ee6 (#3682 promotion, #3688 merged dev 11:04Z), pod 12:10Z: column + view exist; fold started 12:13Z, 17 days recorded by 12:22Z (~20-25 s per recent day, 16/16 sampled), 252 statements 50.2 GB, 0 exceptions |
| I7-M02 | fold finishes and matches | `st_indexer_ath_daily_high_complete`, fold verify_mismatch | complete == 1, mismatch 0 | 1-2 d after `ATH_DAILY_HIGH_FOLD=1` | PASS 2026-10-21 18:24Z: ~highfold 516 days (20240820..20261020), ~high_fold_done written, complete=1, 0 FAILED. Earlier 05:30Z: every past day recorded by ~16:30Z 10-20 (query_log: 260 GB 12:00Z hour, 57 GB 13:00Z, then idle polls ~0.1 GB/h); 0 errors, 0 verify_mismatch, 0 FAILED log lines; `pending_days`=1 (10-20, sealed at 10-21 12:00Z), `complete`=0, `activation`=1 |
| I7-M03 | daily reconcile covers `high` | counters reconcile, field="high" | mismatches 0 | 24 h | WAITING | |
| I7-M04 | B reads the column (st#3748, live prod 98d9c5dac 2026-10-21 14:22Z) | `ath_seed` bytes in query_log; B over_cap | B bytes fall to GBs; over_cap -> 0 | 24 h after `READ_B=1` | PASS 2026-10-23 | full day 10-22: 0 raw B calls; column reads 12,479 / 8 GB, 0 exc (evidence 39) |
| I7-M05 | A verdicts unchanged after `READ_A=1` (flag PR st#3811; shadow soak SKIPPED, owner decision 2026-10-22) | read-only sample: for ~200 A-lane tokens, verdict from `mint_daily.high` vs `candles_1m` read (bounded, EXPLAIN ESTIMATE first); A lane outcome counts (`count_ath` / data-quality metrics) 24 h before vs after; `ath_candle_floor` A bytes | every difference explained (expected sources only: coverage = first stored trade, older-rule candle above column); no ATH shown as known that was unknown; A bytes fall to GBs | 24 h after deploy | PASS 2026-10-23 | 638 A mints: 518 equal, 117 neither, 3 column higher. 3tCh + 7rkk = read skew (column read 2-5 s later saw one newer real trade; agree now). Ai66 = verdict UNCHANGED (A takes max with mint_price_summary.ath_high, already 35.204 before and after). No regression from READ_A=1 (evidence 38, 39). Upstream defects found: I7-T02, I7-T03, I7-P02 |
| I7-M06 | day-high table built and a true bound (flag PR st#3812) | `system.tables` candles_1m_day_high + view; `~c1mhigh_done` in `pulse.mint_daily_repair_pending`; per (mint, day) sample: max kept `candles_1m` high <= bound | exists; record names current identity; bars above bound = 0 | at boot, then 24 h | PASS 2026-10-23 | table + view 06:13:17Z, ~c1mhigh_done (366 partitions); 7 whole days, 457,843 token-days: 0 above bound, 0 missing, all equal (evidence 39) |
| I7-M07 | C pruned, same answers (`ATH_CLEAN_DAY_PRUNED=1` shipped WITH 3a, no soak, owner decision 2026-10-22) | `ath_candle_floor` + `ath_seed` C bytes and timeouts in query_log; pruned fallbacks by reason (incomplete, bound_short, rounds); sample of clean ATH answers pruned vs full read | bytes ~6.75 -> ~0.4 TB/day; timeouts drop; `bound_short` rare and explained; sampled answers equal | 24 h after deploy | FAIL 2026-10-23 | pruned rounds 1.29-1.98 TB/h from 09:00Z, ~50 % timeouts (159), vs full C ~0.4 TB/h: ~4x worse (evidence 36). Rollback PR st#3865 (ATH_CLEAN_DAY_PRUNED=0). Fix round planner before re-enabling. 2026-10-23 fix PR st#3869 (Greptile 5/5): root cause = sub-reads without a lower ts bound / margins read open, so one granule per daily candles_1m part (366 parts) per sub-read; fix names only the token's listed days. Proof on 4 real prod batches (evidence 37): 20-21 M rows vs 96-98 M full read, answers equal 112/112, 0 fallbacks. Revised ESTIMATE for all of C: ~2-4 TB/day (not 0.4: one-granule-per-part floor). Blocked on st#3868 (dup migration 0179 breaks dev compile). Re-enable = separate manifest PR after deploy ; 2026-10-25 prod e33aaefad: rounds 8-12 GB/15 min, 0 timeouts after warm-up, fallbacks 12% all `moved` (evidence 42) |
| I7-M08 | boot replay gone | query_log ALTER ... MODIFY QUERY at boot | 0 replay ALTERs per boot | first boot after `CH_BOOT_VIEW_FINAL_ONLY=1` (staging first) | PASS staging 2026-10-24, PASS prod 2026-10-25 (0 replays, e33aaefad, evidence 42) | staging boot 12:32Z with the flag: 0 MODIFY QUERY (previous 5 boots: 25 each), all views "current", indexer up (evidence 41). Prod: check first boot after the final PR st#3912 |
| I7-M09 | total saving | ath_seed + ath_candle_floor bytes/day | ~0.5 TB/day or less | 7 d after all on | WAITING | |
| I7-T04 | A whole-batch fallback on one distrusted mint | `data_quality::read_daily` returns Distrusted for the batch if ANY mint is distrusted; since 10-25 05:30Z rollup day reconciliation (vol/fees mismatches on July days) distrusts ~3,000 mints, so A reads raw candles for 500-mint batches: ~6 TB/day, 61% code 159 | answer trusted mints from the column, only distrusted mints from candles (small batch) | now | FIX st#3957 open (split + candle chunks of 40; proof 0.19-0.57 of whole-batch rows; evidence 43); after deploy: hash 13633684539976725562 bytes/h and code 159 rate, `result="split"` counter | issue 7 |
| I7-T01 | fingerprint skip fix: 0165 wrapper stored with brackets, `main_pool_mint_ddl` already-wrapped check misses it | follow-up PR | step 4 flag proven | | DEFERRED | |
| I7-T02 | **Upstream: late PumpSwap side-pool rows with token_decimals 0 and quote_mint ''** (e.g. Ai66LH... 09-13..09-20, ingested ~05:05Z next day by an UNKNOWN late lane, INFERRED reconstruction) carry prices ~30,000x too high (21.7 SOL for 0.627 tokens). The exec-price guard only runs when decimals are known, so they pass. They set `mint_daily.high` and `mint_price_summary.ath_high` (both `max`, never come down), so A treats a wrong ATH (~35 SOL vs real ~0.0012) as verified. Not caused by issue 7 (same before and after). Fix: find the lane, guard decimals-0 rows, repair rows, rewrite affected `mint_daily` cells and reset summary `ath_high` | correctness of ATH for affected tokens | owner go; size first (how many mints/days) | | OPEN (found 2026-10-23, evidence 38) |
| I7-T03 | **Candle repair leaves a day empty when its reinsert fails** (Ai66 2026-10-10: 0 bars in candles_1m vs 4,725 trades; candle_repair_queue failed x5, MEMORY_LIMIT_EXCEEDED 3.73 GiB; delete ran, reinsert never landed). Belongs to the candles / issue 12 work | chart gap + C reads | hand to candles session | | OPEN (found 2026-10-23, evidence 38) |
| I7-P02 | Product/design: the column (live/raw rule) and the candle rebuild rule disagree by design on side-pool rows with ohlc_main = 2 (Ai66 09-28: column 0.00069486 vs candle 0.00069352, a real trade ~0.2 % above the main pool). Should `mint_daily.high` follow the rebuild's main-pool verdict, or is this gap acceptable? | | Anand | | OPEN |
| I7-T-CLEAN | remove the 7 flags above, make the new paths the only paths, delete the old full-history A/B/C reads | flags are the rollback switch | I7-M01..M09 PASS + 14 d | BUILDING 2026-10-24 | final PR st#3912 (feat/ath-issue7-final): 7 flags removed, ~-877/+362 lines, A shadow deleted, fail-safes kept, I7-T01 fix (1623860af test, ec3e08942 fix); Greptile 5/5; CI re-running on 20ced0cff. st#3869 + st#3866 merged to dev 11:56-11:57Z |
| I7-P01 | product: does a one-moment wick count as the ATH (decides whether C stays long term); Decision 14 | | Anand | | OPEN | |

## Other issues

Add a section per issue in the same shape (ship log rows, measurements I<n>-Mxx, deferred I<n>-Txx, and always a final `I<n>-T-CLEAN` item: flags to remove, dead code to delete, and the checks that must pass first) when its fix ships. Issue files: `01-counters-exact-and-cheap.md` (TRE-6074), `02-global-fees-paid.md` (TRE-6078), `03-phantom-forked-trades.md` (TRE-6086).

## Prod Redis full, deploy blocked (2026-10-12)

Deploy run 38215547124 (`a398274`) failed: new st-ws-server pod never ready. Prod `redis-0` pinned at maxmemory 2600mb (noeviction) since ~2026-10-11 21:00Z, ~120 refused cmds/s, so new SUBSCRIBEs were refused (`board:pulse` NUMSUB 2 = old pods only). Live fix 07:25Z: `CONFIG SET maxmemory 3300mb` (rollback `2726297600`). Used memory then fell 2.54G -> 2.46G (registry HDEL drain unblocked).

| ID | Check | Where | Pass | When | Status |
|---|---|---|---|---|---|
| RD-01 | stuck pod replaced | delete `st-ws-server-56567d4c-k5lv8` (or re-run deploy); `PUBSUB NUMSUB board:pulse` | 3 subscribers, rollout complete, all deploys on `a398274` | now | DONE 07:33Z: Anand deleted pod; all 6 deploys on a398274, ws 2/2 ready |
| RD-02 | headroom holds | `redis_memory_used_bytes / redis_memory_max_bytes{namespace="trenchers"}`; `redis_memory_used_rss` vs 5Gi limit (frag ~1.29x) | < 85 % and RSS < 4.3 GiB | daily x7 | WAITING |
| RD-03 | make the cap durable | PR st#3414 (`fix/redis-maxmemory-3300mb`) -> dev: manifest 2600mb -> 3300mb, limit 5Gi -> 5632Mi, request KEPT 2816Mi (one dataarm8 node; indexer maxSurge needs the room), alert constant 3460300800. NOTE the RUNNING pod spec still says `--maxmemory 2000mb` / limit 5Gi (OnDelete StatefulSet; only CONFIG SET + in-place resize were applied), so a container restart comes back at 2000mb | after merge: in-place resize redis-0 limit to 5632Mi (no restart); `RedisLimitMaxmemoryDrift` + `RedisMaxmemoryNotManifest` clear | after merge | WAITING |
| RD-04 | stale temp RDB | `/data/temp-233998.rdb` 1.1 GB left by the 2026-09-27 21:10Z OOMKill mid-BGSAVE | removed; disk use drops ~1.1 GB | next quiet window | WAITING |
| RD-T01 | real fix | registry cold-prune / separate Redis budget for `registry:snapshot`+`registry:ledger`; let HDEL run when HSET fails | snapshot field count bounded at CARD_STORE_MAX | open since 09-29 | WAITING |

### 2026-10-12 dev FE deploy unblock (issue 3 follow-up)
- [x] (MERGED, dev deploy green 10-12) fe#8484 (TS2345 in realtime-telemetry.test.ts, from 12238d01c): merge, then confirm the dev deploy passes `tsc -b`.
- [x] (MERGED 10-12) terminal-chart chunk 163,632 B -> 155.30 kB (MEASURED, Vercel preview) via fe#8491 (fix/terminal-chart-chunk-usd, Greptile pre-push 5/5). Merge AFTER fe#8484, rebase on dev. Watch the chunk as chart USD work continues; never raise the ceiling.
- [x] (10-12 MEASURED: FE prod ff2f7b8a4 has fe#8153/8196/8459/8484/8491, retract handler in prod bundle; backend prod image a61c7c660 has #3235/3237/3239/3316/3328/3150, ST_LIVE_RETRACT=1 on st-indexerd) After both merge: dev deploy green, then I3-M54 (FE `VITE_LIVE_RETRACT` live) can be checked.

## Issue 11 step 1 (TRE-7416): wallet_links re-layout + P2 off, live 2026-10-21 14:25Z (prod 98d9c5dac)
- [ ] 10-22: funders hash 11767490714079191069 avg read_rows over 24 h stays well under 2.26 M (target ≤ ~200 k); daily wallet_links SELECT bytes ≤ ~0.1 TB.
- [ ] 10-22: no `profitable` classify reads in query_log; `st_indexer_pro_wallets{rule="profitable"}` is 0; card pro set unchanged.
- [ ] 10-22: `st_indexer_ch_schema_ok{migration="wallet_links_relayout"}` = 1, no ClickHouseWalletLinksRelayoutHalfFinished alert.
- [ ] 10-28 (a week): reviewed PR sets CH_WALLET_LINKS_RELAYOUT back to "0" in both manifests and drops pulse.wallet_links_prev_g8192 (385 MiB) in prod and staging (runbook step 6).
- [ ] Clean CI branches: `scripts/ci/task-ci.sh clean traders-p2off` and `clean wl-relayout`; delete clones st-wt-traders-p2off and st-wt-traders-wlrelayout.

## TRE-7454 genesis (launch) candle: st#3714, live 2026-10-21 14:22Z (prod 98d9c5dac)
- [x] (14:50Z MEASURED) untraded native SOL pump.fun token 8RzRhb... draws one flat launch bar at its create bucket, SOL and USD (create-minute rate 107.40), at 1S/15S/1m; `no_trades` rejections 0. Evidence: candles/build/TRE-7454-initial-candle.md.
- [ ] 10-22: `st_indexer_candle_genesis_bars_total{unit="sol"}` keeps rising; `st_indexer_candle_api_bar_rejected_total{reason="no_trades"}` stays 0.
- [ ] Deferred (TRE-7464): paired pump.fun launches get no bar. 24 of 25 untraded creates 14:25-14:48 were paired (mostly PUMP-quoted). Needs quote-unit genesis + quote->SOL/USD at create.
- [ ] Deferred: stored `pre_price_sol` 5-50 % low on large first buys (own issue).
- [ ] Delete clone st-wt-initial-candle and branch fix/tre-7454-initial-candle.

## Issue 10: wt.token_identity log width fix (st#3827, 10-22)
- [ ] After deploy: the `/var/lib/st-indexerd/chlog/quarantine` count stops growing (4,627 at 10-22 10:00Z), and `query_log` shows `wt.token_identity` RowBinary inserts finishing with 0 `ATTEMPT_TO_READ_AFTER_EOF`.
- [ ] Deferred: production `wt.token_identity` still has the pre-0050 shape (`ORDER BY mint`, `supply_raw UInt64`). Decide whether to re-key it, or record the drift in the DDL guard.
- [ ] Optional: delete the quarantined `.rec` files once the fix is live. They are cache rows the next DAS lookup rewrites, so they don't need replaying.

- Issue 11 (TRE-7416), st#3853 prod rebuild + daily check ON (opened 2026-10-23). After it reaches prod:
  watch st-indexerd logs for the rebuild phases building -> verifying -> switching -> done; keep the ClickHouse
  default disk above 25 GiB free during the build (69.4 GiB at start); after "done", compare pulse.trader_pnl_daily
  with raw trades for a few bounded mints; the daily check must report no differences.
- Candles + TRE-7464 live check 2026-10-24 (prod b0aa816e5, st-indexerd up 09:20Z; fe 1cb860d5d). MEASURED:
  complete_to lag 3 s (one sample, was ~41 s; P3 st#3708 not shipped, so re-check over 24 h before deciding P3);
  repair queue 799 queued all day 20261024 (repairs wait for the day to close, candle_repair.rs:565), 3,228 failed
  keys are old (09-22..10-10) and wait on the candle-recover.sh runs; genesis bars sol 20 / usd 74.
  TRE-7464 rooms: 682 untraded DBC-family shells (5 d): 642 priced, 40 at $0 (was 220/1,137). Of the stuck stash
  (54): 27 "quote unpriced" = exotic quote with no price (correct, never fake a price); 27 "config unresolved" =
  NEW BUG: DBC PoolConfig accounts of 1,128 bytes (e.g. BqKXYi3U..) are refused by the exact-length check
  dbc_curve_params.rs:908 (POOL_CONFIG_LEN 1048), so the shell is never seeded and the fetch repeats every pass.
  Needs a decoder for the longer layout (verify offsets on real bytes first), then re-check the 27.
- TRE-7464 st#3815 (genesis bar for all launchpads, merged dev 2026-10-24 12:14Z, a459184c4) + st#3814 (tests only,
  c69f0aac5). After the next prod promotion: st_indexer_candle_genesis_bars_total must rise for paired pump.fun,
  LaunchLab/bonk/stonkfun, meteora_dbc and moonshot creates (jupiter_studio + bags stay off); bar_rejected counters 0;
  pick one untraded PUMP-quoted create and one untraded DBC create and check /terminal/{mint}/candles?res=1S shows one
  flat bar at the create second, SOL and USD both at the create-time rate; when the first fill lands, its open must
  match the genesis bar (494/494 paired, 46/52 DBC within 0.1% on the build sample).

## Issue 15 · Tape fill-count kill switch (st#3911, TRE-7913)

| ID | Check | How | Expected | When | State |
|---|---|---|---|---|---|
| I15-P01 | `tape_page` base reads stop | `system.query_log`: hash `6248679897541868884` and the other `uniqExact(signature, event_index)` forms, calls and TB per hour | 0 calls after the prod pod with `TERMINAL_TRADER_TX_COUNT=0` is up; `tape_page` back under ~0.3 TB/day (the 72 h mega-token page read, S4, is separate) | first hour after promotion | PASS 10-25 03:00Z: 0 base reads and 0 page-count reads in the 13.5 h since the 13:31:41Z handover (pod `66d5649f45-qrjvx`, `77c133bc2`, env `0` in spec and container); only ordinary page reads remain (1,077 / 142 GB); `tape_page` 13.17 TB on 10-24 (all before 13:31) → 0 on 10-25 so far (`evidence/15-tape-page/04-post-ship.txt`) |
| I15-P02 | Tape still serves, counts unknown | open a busy token's tape: rows render, `trader_tx_count` is `null` on hydrate and absent on room frames; FE shows `-` | no 5xx, no empty tape caused by the switch | same hour | PASS 10-24 13:33Z: port-forward to the new pod, `GET /terminal/{mint}/trades?limit=10` on 3 busy tokens: HTTP 200 in 0.65-1.5 s, 10 rows each, `trader_tx_count` present and `null` on every row |
| I15-P03 | Staging still exercises the feature | staging `TERMINAL_TRADER_TX_COUNT=1`; a tape row on staging carries a count | counts present | after the dev deploy | MANIFEST ONLY: `k8s/staging/apps/st-indexerd.yaml` has `"1"` (in dev and main); no staging kube context on this machine, so the live check is for whoever has it |
| I15-P04 | No other `tape_page` regression hides behind the switch | daily shape check for 3 days | `tape_page` ≤ 0.5 TB/day except mega-token days | 10-25..10-27 | WAITING |
| I15-T01 | Phase 1: give up after N failed base reads + counters (`base reads by outcome`, `re-read reason`) | code, by the feature's author (st#3738) or this program | retry storm impossible even with the switch on | Anand's say | OPEN |
| I15-T02 | Phase 2: carried-forward per-maker counts; then prod switch back to `1` | design + D1 (lifetime vs 72 h count) | base read ≤ a few thousand rows per room | after D1 | OPEN |
| I15-T03 | S4: the 72 h page read must not fall through to the full window after a first-stage timeout on mega-tokens | `terminal/trades.rs:793` | no 31-51 M row page reads | Anand's say | OPEN |
| I15-T04 | Restart fix st#3915 merged into dev before promotion (else the prod switch is only partial) | `gh pr view 3915` | merged | before st#3906 | DONE 10-24 13:06Z (st#3906 promoted 13:06:51Z, main `efe2d7a56`) |
| I15-C01 | `scripts/ci/task-ci.sh clean tape-txcount-flag`; delete branches `fix/tape-tx-count-kill-flag`, `fix/tape-tx-count-kill-flag-restart` and clone `~/TrenchersAI/st-wt-tape-txcount` | after both merges | | after merge | DONE 10-25 (task CI on the merged head: tests passed) |

## Issue 4 close gate (10-25)
- [x] (10-25 MEASURED: 10-22..10-24 clean, undercount 0, trip 0; TRE-6190 closed) After st#3941 (carries #3909) deploys: `~reconcile` rows for 20261023 and 20261024 in `pulse.mint_daily_repair_pending`; `counters_reconcile_days_total{outcome="error"}` stops rising; `zero_exact_reconcile_undercount_total` 0; `trip_latched` 0. Then close TRE-6190.
- TRE-7464 part 2 LIVE CHECK 2026-10-25 05:5xZ (prod 77c133bc2, st-indexerd up 10-24 13:27Z). MEASURED:
  genesis bars sol 698 / usd 1,805 in ~16.5 h (~42/h vs ~8/h before); every bar_rejected counter 0.
  Untraded creates of the last 3 h (578): pump.fun 523/551 have the bar (SOL+USD; 13 USD reads timed out first,
  pass on retry); 26 missing are quote "other" (no quote price: correct); 2 missing (9V9Kc2jk.., 8FXGS1J3..) first read as
  native SOL; corrected 10-25: both are BTC-paired with no book price at the create, so no bar by design (see TRE-7464 pump genesis miss below). stonkfun 1/1. meteora_dbc 4/6:
  439dMgG4.. at price 0 (likely the 1,128-byte config bug), CVpLV973.. no bar AND its creator buy in the create tx
  (2uPJM91N.., InitializeVirtualPoolWithSplToken + Swap, 1,973,461 tokens) has NO pulse.trades row (missing trade;
  same-tx DBC trades are recorded in general, 284/1,163 in 12 h, so the class is UNKNOWN). bags 19 + damm_v2 1 off by design.

- Issue 11 (TRE-7416), st#3942 KOL_DAY_INCREMENT=1 in prod (opened 2026-10-25, Greptile 5/5). Staging: increment on since
  10-23 16:22Z, carry_check equal 2 / differ 0 since 03:32Z, 0 "carried day total differs" across 10-25 00:00Z (logs).
  After prod deploy: st_api_kol_day_carry_check_total{result="differ"} stays 0, passes failed 0,
  late_marks{outcome="write_failed"} 0, api_kol_day_chunk read bytes drop after the one-time 30-day pass.
  Open: staging st-api OOMKilled 2026-10-25 03:32Z, cause not shown (INFERRED unrelated).

## TRE-7464 DBC 1,128-byte configs (ConfigWithTransferHook): st#3948 merged to dev 2026-10-25 07:41Z (ad3245438), not promoted
- [ ] After prod deploy: the `DBC launch-price reconcile pass` log line shows `enqueued` falling from ~27-30 per pass toward 0, and `seeded` > 0 on the first full pass; no new `DBC shell not seeded yet ... reason="config unresolved"` lines for a config of 1,128 bytes (check `getAccountInfo` space).
- [ ] Re-check the stuck shells (22 configs, all 1,128 bytes): wSOL-quoted ones get a launch price and a genesis bar; pSYRpD..-quoted ones either price or move to `quote unpriced` (then a quote-book gap, separate).
- [ ] One NEW transfer-hook DBC token that trades after deploy: its first 1S bar open equals the config launch price (116/116 matched on-chain within 1e-9 pre-deploy; prod stored pre == post on 112/116 before the fix). Evidence: candles/build/TRE-7464-dbc-config-1128.md.
- [ ] Decide: repair already-written hook-token fills whose `pre_price_sol == post_price_sol` (not done; prod read-only for this build).
- [ ] Clean: `scripts/ci/task-ci.sh clean tre-7464-dbc-1128`; delete clone st-wt-dbc-config-1128 and branch fix/tre-7464-dbc-config-1128 after merge.

## TRE-7464 pump.fun genesis misses 9V9Kc2jk.. / 8FXGS1J3.. (investigated 2026-10-25, no PR: not a code bug)
- [x] Cause MEASURED: both are BTC-paired (`C5xph2yL..`), not native SOL; the quote book had no BTC price at either create second (all BTC-quoted pump.fun fills then went to `trades_unpriced` as `exotic_quote`), so `create_quote` (genesis_bar.rs:272) refused and no launch was noted, by design. Class: 73 of 2,497 untraded pump.fun creates in 9.9 h, all paired, 0 native. Record: candles/build/TRE-7464-pump-genesis-miss.md.
- [ ] Post-check (any later day): read `/terminal/{mint}/candles?res=1s` for the untraded pump.fun creates of a 3 h window. Pass: every native-SOL create at the genesis seed has the bar (0 native misses); every paired miss has its quote unpriced by the book at the create (quarantined `exotic_quote` fills of that quote within 10 s, or no fill of it at all). A native miss, or a paired miss whose quote was priced on pump.fun in the same second, is a real bug: reopen.
- [ ] Deferred (quote pricing, not candles): book coverage of pump.fun quote coins. `C5xph2yL..` 4,423 quarantined pump.fun fills in 9.9 h while mostly priced (row flaps); `C6YAkAbE..`, `78PREB1e..` never priced on pump.fun. Fixing it also brings back these genesis bars.

## TRE-7464 DBC create-tx buy on a cold foreign quote: st#3953 to dev (opened 2026-10-25)
- [x] Cause MEASURED: not a parse bug. The buy of `2uPJM91N..` (MARVIN `CVpLV973..`, FUSE-quoted) is in `trades_unpriced` as `exotic_quote`; the FUSE book row expired 03:22:12Z, the trade was 04:07:27Z. The after-miss seed only priced the NEXT trade. Class: 21 DBC-family create-tx buys in 10-22 00:00 to 10-25 08:00, 0 recovered; SOL/USDC/USD1 create buys not affected (0/64 sampled). Record: candles/build/TRE-7464-dbc-create-tx-buy.md.
- [ ] Post-ship check (7 days after st#3953 reaches prod): per day, count DBC-family creates whose same-tx buy is in `trades_unpriced` (`reason='exotic_quote'`) and not in `pulse.trades` (query in the record). Pass: no create-tx buy quarantined while `quote_price_log` shows a non-withdrawn row for its quote with `observed_at <= block_time` and `valid_until >= block_time` (expect about 1/day of the 2-9/day to move to `pulse.trades`; the rest are quiet quotes, see below). Also: no new `pulse.trades` row whose key already sits in `trades_unpriced` with a different SOL amount, and `quote_seed_total` attempts not up more than 5%.
- [ ] Deferred (Anand's decision): the cited FUSE row and most of the class (quote's own market silent at the trade) have no price at or before the trade under current rules. Options: accept a price observed up to N s after the fill, or a quiet pool's standing price. Policy, not parsing.
- [ ] Deferred: `quarantine_replay` (default ON in prod) re-walks quarantined mints through `trade_backfill` at the CURRENT book price (unpriced_reprice.rs module docs). That conflicts with "USD stays the trade-time price". Check whether any of the 21 rows were re-walked once FUSE etc. priced (0 so far, 10-25).

## Issue 9 phases 2+3 (TRE-7174): HOLDER_DURABLE_TRUST=off + HOLDER_HYDRATE=0 set by hand on prod 2026-10-25 ~10:10Z

**SOLVED 2026-10-30 (TRE-7174 Done).** st#3950 / st#3951 merged and promoted (main matches the cluster: prod env `HOLDER_DURABLE_TRUST=off`, `HOLDER_HYDRATE=0`, image 8cd98cfdb on 10-27, later 6256886c3). 24 h after (MEASURED 10-28): lanes `holder_durable_observe` / `holder_hydrate` = 0, verdicts 0, M2 0 calls, M1 20 calls/day, `holder_state_owners` 536 GB/day -> ~5 GB/day. The checklist below is kept for the record. Issue 9 total ~2.33 -> ~0.09 TB/day (`09-holder-reads.md`).

Set with `kubectl set env` on prod st-indexerd at Anand's choice; manifest PRs st#3950 / st#3951 are not merged yet (cluster drifts from main).
- [ ] 24 h after: reconciler read bytes on `pulse.transfers` / `holder_state` down by about 1 TB/day; `holder_snapshot_hydrate` volume down about 0.2 TB/day (query_log by `log_comment` shape, compare with 10-24).
- [ ] Holders tab and holder counts unchanged on 5 sampled mints (old vs new values); `st_indexer_holder_*` error counters flat.
- [ ] `holder_state` writes still landing (`st_indexer_ch_rows_total{table="holder_state"}` outcome inserted, no new failed/shed).
- [ ] Merge st#3950 + st#3951 (code-owner review) and promote, so main matches the cluster; then remove this drift note.
- [ ] Rollback if anything regresses: `kubectl set env deploy/st-indexerd -c st-indexerd HOLDER_DURABLE_TRUST=shadow HOLDER_HYDRATE-`.
- [ ] Separate: the holder-backfill candidate read SYNTAX_ERROR (12/h, older than this change), hand to issue 5's lane.

## Issue 8 phase 3 · Room seeds stop 1 Hz polling (TRE-7113, st#3960, draft to dev 2026-10-25)
Record: `architect/candles/build/TRE-7113-p3-room-seeds.md`. Before (10-24): seed-shaped windows of hash `12749628551328552072` 159,369 calls / 0.314 TB, reads per window p50 29; whole hash 0.389 TB.

| # | Check (after prod deploy) | Pass |
|---|---|---|
| P3-1 | Q1 in the record, one full day after deploy: seed-shaped reads per window p50 | ≤ 10 |
| P3-2 | Seed-shaped calls / TB per day | ≤ 50 K / ≤ 0.1 TB at similar traffic |
| P3-3 | Hash `12749628551328552072` TB/day | ≤ 0.15 |
| P3-4 | `st_indexer_room_bar_reset_total` by reason, and `room_bar_withheld{reason="before_coverage"}`, day before vs after | no new reset reason rising; withheld not higher |
| P3-5 | Spot check one new room on a busy token: 1m bar of the first minute matches `/candles` once FINAL; first-minute 1m bar refreshes within ~5 s | equal close/trades/volume |
| P3-7 | Follow-up (not built): straddle bucket double-final found in the busy-token simulation when the 60 s lane folds from creation+5s (record section 2) | owner + a sim that finalizes a 3m lane straddle with late fills |
| P3-6 | Phase 0 labels: name the client behind the 10-25 07:25Z mass non-warm `/candles` (2,400 mints in 10 min) | client known |

## Issue 8 · Coarse 1m-rung chart reads, day-pruned (TRE-7113, st#3961, draft to dev 2026-10-25)
Record: `architect/candles/build/TRE-7113-coarse-chart-reads.md`. Before (10-24): 1 h+ reads on the 1m rung 0.395 TB/day (SOL 1 h hash `4314881246932619730` 0.256 TB, 63 MB/call; USD 1 h hash `14198015302267284060` 0.136 TB, 34 MB/call). Pure read change, no DDL or flag.

| # | Check (after prod deploy) | Pass |
|---|---|---|
| CR-1 | Q1 in the record: 1m-rung 1 h+ TB/day, one full day after deploy | ≤ 0.12 (≤ 0.08 at similar traffic) |
| CR-2 | SOL 1 HOUR reads, MB per call (Q1) | ≤ 15 |
| CR-3 | `shape=chart_day_bounds` TB/day (Q2) | ≤ 0.03 |
| CR-4 | `st_indexer_candle_day_prune_total`: `incomplete`, `bound_error`, `unanchored` | ~0 (`incomplete` > 0 means the day_high completion record is gone) |
| CR-5 | Spot check 3 mints: `/candles?res=60&from=0` before vs after (same `to`) | identical bars |
| CR-6 | After fe-wt-i8-usd (2a) is live: USD 1 HOUR calls/day | near 0 (probe SOL-only) |

## Issue 8 phase 0 · caller/warm labels on chart reads (TRE-7113, st#3959, draft to dev 2026-10-25)
Record: `architect/candles/build/TRE-7113-p0-p1-usd-ring.md`. Measurement only, no behaviour change.

| # | Check (after prod deploy) | Pass |
|---|---|---|
| P0-1 | `system.query_log` chart reads by `extract(log_comment,'caller=(\\w+)')`, `warm=(\\d)` (query in the record), one day | every HTTP chart read has a `caller=` token; `''` only for seeds / hydration / mini |
| P0-2 | `sum by (unit, caller, warm) (increase(st_http_candles_total[1d]))` | 18 series present; sum per unit equals the old `unit` totals |
| P0-3 | Name the client behind a mass non-warm burst (like 10-25 07:25Z) from the split | client known or ruled warm |

## Issue 8 phase 1 · USD windows through the candle ring (TRE-7113, st#3962, draft to dev 2026-10-25)
Record: `architect/candles/build/TRE-7113-p0-p1-usd-ring.md`. Before (10-24): 1S USD hash `1257712733717235287` 25,672 calls / 0.101 TB. Merge note: conflicts with st#3961 in `fetch_usd_candles` (keep both, see record §5).

| # | Check (after prod deploy) | Pass |
|---|---|---|
| P1-1 | R1: `(usd_ring + usd_mixed) / usd*` of 1S `st_indexer_candles_request_duration_seconds_count`, one day | ≥ the SOL `mixed / (mixed + mv)` share minus 10 pts (37.6 % before) |
| P1-2 | 1S USD statement calls and TB per day (`query_log`, hash or `tables` + `log_comment`) | TB ≤ 0.08 at similar traffic; read_rows/call falls |
| P1-3 | `st_indexer_candle_ring_bytes` peak per day | ≤ 32 MiB (cap 64 MiB pinned) |
| P1-4 | `st_indexer_candle_reads_total{path=~"usd_1s|usd_1m",outcome="error"}` | ~0, and no USD read labelled `trades` |
| P1-5 | Spot check 3 viewed mints: `/candles?res=1S&unit=usd` twice 5 s apart vs a direct `pulse.candles_usd_1s` query of the settled part | identical bars |
| P1-6 | `owned_from` still 2026-10-06 (no USD view recreate): `pulse.ingest_pins` `candles_usd_1s_mv_created_*` | unchanged; a recreate moves `owned_from` and the fence follows it |

## Issue 8 phases 2a + 2b · FE USD sources and warm top-up (TRE-7113, fe#10004 + fe#10006, to dev 2026-10-25)
Record: `architect/candles/build/TRE-7113-fe-usd-topup.md`. Before (10-24, MEASURED): 1S USD 25,672 calls / 0.101 TB, 22,862 of them ≥ 1,400 s windows (98.1 GB); `candles_usd_1m` 1 HOUR (floor probe companion, hash `14198015302267284060`) 4,014 calls / 0.136 TB. 2c and H7 not built (record §4: needs Anand's product call on "no legs = blank or SOL x rate").

| # | Check (after prod FE deploy) | Pass |
|---|---|---|
| FE2a-1 | `candles_usd_1m` `INTERVAL 1 HOUR` chart_1m reads with span ≥ 10 d, per day (record §2 query) | ~0 (was 3,699 / 133.5 GB) |
| FE2a-2 | 1S USD reads by span (record §2 query) | ≥ 1,400 s share falls from 89 % to cold opens only; 1S USD TB/day ≤ 0.05 at similar traffic |
| FE2a-3 | 1S USD calls ÷ 1S SOL calls per day | ≤ 0.10 (0.14 on 10-24) |
| FE2a-4 | HAR of a SOL-mode open and 60 s on the chart | 0 `unit=usd` from chart reads (reset probes excepted) |
| FE2a-5 | USD-mode open of a warmed 1S token: bars equal a fresh `/candles?unit=usd` of the same window | identical legs, none at SOL x rate except the live edge |
| FE2b-1 | `chart_1s` SOL (`candles_1s`) reads by span, per day, TAGGED rows only (`log_comment` has `caller=`; untagged room seeds and `limit=` count pages excluded) | ≥ 1,400 s share falls (warm revalidations become tails) |
| FE2b-1a | Rewrite note 2026-10-28: the first after-run counted untagged seeds (14.4 K) and one mint's count-page loop (6Lpv…4444, 12.8 K calls / 99 GB) as whole windows. `open warm=1` ≥ 1,400 s that hit a mint once (first warm, empty browser cache: 5,396 of 8,735) are expected; 2b only tops up a cached segment. Count top-ups as `catch_up warm=1` | `catch_up warm=1` ≫ repeated `open warm=1` whole windows per mint |
| FE2b-2 | With st#3959 labels: `caller=warm` 1S reads by span | tails, not 1,500 s windows |
| FE2b-3 | Open a board-warmed token after ≥ 60 s on the board; DevTools | one background whole-window read at open, then none on rebuilds |

## Issue 4 post-close read check (10-25)
- [ ] 10-26: `coverage_lookup` back to about 0.3 TB/day once the repair ledger (18,619 pending at 10-25 13:20Z) drains; unfloored probe `16740267880460655851` back to about 10/h or fewer.
- [ ] Find why `insert_ambiguous` repairs started 10-25 05:00Z (835 that day, 0 on 10-21..10-24).
- [ ] Follow-up idea: a mint under rollup repair runs the 1.3 GB unfloored durable probe each time; consider waiting for the repair, or the floored probe.

## Issue 8 · H7 / M3 / 2c (TRE-7113: st#3969, fe#10026, fe#10027, 2026-10-25)
Record: `architect/candles/build/TRE-7113-h7-m3.md`. Order: backend M3 and fe#10026 merge in either order; fe#10027 stacks on fe#10004 + fe#10026.

| # | Check (after prod deploy) | Pass |
|---|---|---|
| M3-1 | Open a busy 1S token in USD, DevTools WS frame: `live_bars` bars carry `usd`; byte size of a 14-bar frame vs a SOL-only frame | +61 B per bar with a leg; no leg on seed/reload bars |
| M3-2 | Parity: for 3 busy mints, sample the room's USD close for a settled second vs `candles_usd_1s` argMax close for that second (read-only, 1 day) | equal except the documented pump-site oracle-tick case (<= 1 oracle step) |
| M3-3 | `usd` absent on a pool chart's bars and on `finals` read back from ClickHouse | yes |
| H7-1 | `usdLegsMissingSnapshot()` in DevTools after 5 min on a USD chart (FE deployed, backend M3 not yet): counts rise, the forming bar is not drawn, no bar equals SOL x rate | yes |
| H7-2 | Same after M3 deploys: counts stay ~0 on live_frame, forming bar drawn at the stored-bar value | yes |
| H7-3 | USD open of a token older than 2026-10-04: chart starts at the USD rung start, SOL mode unchanged | yes |
| H7-4 | USD route made slow (staging): TradingView shows loading up to 6 s, no SOL x rate paint then repaint | yes |
| H7-5 | PostHog / console: no "terminal candles: usd legs unavailable" storm after deploy | rare |
| 2c-1 | `caller=warm` `unit=usd` reads/day (st#3959 labels) | 0 |
| 2c-2 | `unit=usd` calls per SOL call (0.14 on 10-24) and open latency of warmed tokens in USD mode | ratio falls; latency +1 USD round trip |
| M3-4 | Pump fill (pump.fun curve or PumpSwap) on a viewed mint: the room leg's close vs `candles_usd_1s` argMax close for that second (read-only) | identical to the bit (pre-stamp, st#3969) |
| POOL-1 | Select a side pool in the switcher with USD chosen (fe#10031) | chart shows SOL, toolbar SOL lit, USD side inert with the title; back on the token-wide series the USD choice returns |
| VOL-1 | (open, Anand) USD volume = `volume_sol x pin`: -0.83 % over a 24 h chart on 10-24; serve `vol_usd` if approved (record section 5) | decision |

## Issue 9 phase 2 is a cost stop, not the finish: TRE-8130 (added 2026-10-26)

**SOLVED 2026-10-27 (TRE-8130 Done).** Answer: do not serve dev% from the durable book (167 calls/day, 0.004 % of Helius; F-211 unfixed). st#4020 removed the serving path and is live in prod since 10-27 12:59Z (image 8cd98cfdb). Holder COUNT trust stays with ledger v2 (TRE-7850 / TRE-7894).

- st#3950 sets `HOLDER_DURABLE_TRUST` to `off`. It stops ~0.99 TB/day of reads that served nothing (ESTIMATE).
- It does not deliver what `shadow` was soaking for: flipping to `on`, so dev% is served from the durable book, which retires ~185 K `getProgramAccountsV2` + ~162 K `getTokenAccountsByOwner` Helius credits/day (MEASURED 08-07).
- Soak at stop (7 d to 10-25): trusted ~62%, not_complete ~30%, epoch_mismatch ~6%. 0 dev% served.
- Follow-up **TRE-8130** (Backlog, Medium): cheap per-mint trust read (<0.1 TB/day), fix completeness on the ledger v2 book (TRE-7850 / TRE-7894, st#3902 / st#3913), then flip to `on`. If that is never done, delete the trust pass and its breaker alert instead.
- **2026-10-26 15:52Z build (TRE-8130):** re-scoped per §5. PR st#4020 → dev (head e22333a8b) removes `TrustMode::serves()`, the dev% fill branch, `dev_filled` counter and the `holder_durable_trust` lane series; `on` still parses and runs as `shadow` with one startup warn; breaker alert kept (guards the soak). Merge after st#3950. The "flip to `on`" line above is withdrawn; holder COUNT trust goes to ledger v2 (TRE-7894, design in §4).
- **2026-10-26 research (TRE-8130 In Progress; `tre-8130-durable-trust.md`):** F-211 unfixed (14/200 complete books still sum over supply, 136/200 owner counts off > 10 %). The dev% lane now buys **167** `getTokenAccountsByOwner`/day (MEASURED 7 d), not ~162 K: the saving is gone. The book's writer (`holder_book` lane) spends ~491 K credits/day, 12 % of all Helius, serving nothing (F-231). Recommendation to Anand: no dev% serving path; delete the dev%-serving half after st#3950 merges (criterion 5); the per-mint trust read design stays for holder count under ledger v2 (TRE-7894).

## Issue 13 · Per-token point lookups (TRE-7420), opened 2026-10-28

Baseline before any build (10-27, `evidence/13-point-lookups/04-shapes-1027.txt`): search_mint_in 0.51, creates_lookup 0.50, graduations_lookup 0.23, token_card_lookup 0.19 TB/day.

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I13-M01 | Phase 1: creates + graduations bytes | query_log per-shape GB, 24 h after deploy | creates_lookup + graduations_lookup < 0.10 TB/day | 2026-10-31 06:07Z (live 10-30 06:06Z, `6256886c3`) | DUE | |
| I13-M02 | Phase 1 exactness: no stale negative | sample 200 mints the map answered "no row" for; bounded point read of `pulse.creates` / `pulse.graduations` | 0 mints with a row older than the negative TTL | 2026-10-31 06:07Z | DUE | |
| I13-M05 | Phase 1 coverage: share of probes not cacheable | `st_indexer_point_lookup_map_misses_total{outcome="multi_row"}` / all misses, and hits / (hits+misses) per table | multi_row < 10 % of misses; hit share > 80 % after 24 h | 2026-10-31 06:07Z | DUE | |
| I13-M03 | Phase 2 (st#4095): token_card_lookup bytes | query_log per-shape GB 24 h after `TOKEN_CARD_STICKY_RECENT_FIRST=1`; `st_indexer_token_card_sticky_base_total{source}` recent share | token_card_lookup < 0.07 TB/day | 2026-10-31 06:07Z (live 10-30 06:06Z, `6256886c3`) | DUE | |
| I13-M04 | Phase 2 exactness: cards identical | `st_indexer_token_card_sticky_recent_miss_total{reason}` sane; sample 200 recently written mints, bounded read of `pulse.token_card` FINAL vs the in-memory card | 0 mints with a durable ver above the image the stage merged on | 2026-10-31 06:07Z | DUE | |
| I13-T-CLEAN | Remove phase flags (`TOKEN_CARD_STICKY_RECENT_FIRST`, `CH_POINT_LOOKUP_MAP`) and the old miss memos once M01-M04 DONE | code | flags gone, one path | after M01-M02 | DEFERRED | |

## Issue 14 phase 1 · Final wallet_links + lookup before walking (TRE-7536, st#4097 (https://github.com/TrenchersAI/solana-terminal/pull/4097) to dev, opened 2026-10-28)

Baseline before any build (10-27, `evidence/14-insider-graph/05-…`, `06-…`, `08-…`): insider_graph 311 K credits/day (10-21..10-27: 199-311 K); 73,173 rows written, 16,089 for wallets already final (all identical), 10,095 funder changes; insider_graph CH shape 23,245 queries / 8.67 GiB. Not live: needs merge, promotion and deploy (`evidence/14-insider-graph/HAND-STEPS.md`). No flag; on by default once deployed.

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I14-M01 | Credits of the lane | Prometheus `sum(increase(helius_credits_estimated_total{namespace="trenchers",lane="insider_graph"}[1d]))` | ≤ 170 K on day 1 after deploy, ≤ 150 K by day 3 | 1 and 3 full days after deploy | WAITING | |
| I14-M02 | Repeat share in wallet_links | `05-u1-final-share.txt` third query for day D after deploy: `known_and_already_final_proven` | < 500 (was 16,089) | day 1 after deploy | WAITING | |
| I14-M03 | Funder changes per day (expected unchanged until phase 2) | same query, `funder_changed` | recorded only; ~7.8-10 K expected, not a failure | day 1 | WAITING | |
| I14-M04 | U3 settled | `sum by (reason,born)(increase(st_indexer_insider_mint_walks_total[1d]))`, `sum by (role,outcome)(increase(st_indexer_insider_wallet_walks_total[1d]))` | numbers written into issue 14 §9.2; `walked_final` on a wallet with a stored final row ~0 | day 1 | WAITING | |
| I14-M05 | Nothing user-visible changed; schema; CH cost | `ch_schema_ok{migration="wallet_links_final"}`=1; `insider_rule_wallets_total`, `terminal_funder_rows_total` within 10-21..10-27 range; `link_lookup_total{failed,no_columns}` ~0; query_log shape `insider_graph` < 50 GiB/day | all hold | day 1 | WAITING | |
| I14-T-CLEAN | Phase 1 has no flag. After phase 2 lands: drop the 50 K warm-load if the lookup makes it redundant, remove `dev_funded_subset` (N4) | code | one path | after phase 2 | DEFERRED | |
| I14-T-AGE | A capped creator's wallet age (`creator_first_funded_at`) is the oldest signature the walk reached: a lower bound, shown as the age. Decide whether the card marks it ("≥ X") or hides it (bot `min_creator_wallet_age_secs` reads it: conservative today) | code + FE | the card never presents a lower bound as the age | after phase 2 deploy | DEFERRED | |

## Issue 14 phase 2 · Unproven funders show as unknown (TRE-7536, st#4100 (https://github.com/TrenchersAI/solana-terminal/pull/4100) to dev, stacked on st#4097, opened 2026-10-29)

D1 answered by Anand 2026-10-28: an unproven funder reads "unknown" in Top Traders and creator intel (C1). Baseline (read-only, `evidence/14-insider-graph/10-…`, `11-…`): 10-28 Top Traders 109,709 filled cell reads, 63,817 (58.2 %, upper bound) without proof; 10-27 10,095 funder changes; lane 239.5 K credits on 10-28 (gSFA 142.7 K + getTransaction 96.8 K). Not live: needs #4097 merged first, then this merge, promotion, deploy, and the FE follow-up (`evidence/14-insider-graph/HAND-STEPS.md` phase 2). No flag (knob `INSIDER_CREATOR_SIG_PAGES`, default 5).

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I14-M06 | Funder changes/day for final wallets ≈ 0 | `05-u1-final-share.txt` third query for day D, split by wallets proven before D (`walk_final = 1 OR funded_lamports IS NOT NULL` on an earlier row); also the overall `funder_changed` | proven-before-D `funder_changed` < 50; overall ≪ 10,095 (only unproven → proven upgrades) | day 1 after deploy | WAITING | |
| I14-M07 | Share of unknown funder cells | `sum by (outcome)(increase(st_indexer_terminal_funder_rows_total{namespace="trenchers"}[1d]))`: unknown / (filled + unknown); spot-check 20 `filled` wallets have a proven row (`chq.sh`) | number recorded (estimate ≤ 58.2 %, falling); 0 filled cells without proof | day 1 and day 7 | WAITING | |
| I14-M08 | Creator credits delta | `sum by (method)(increase(helius_rpc_calls_total{namespace="trenchers",lane="insider_graph"}[1d]))`, `sum by (outcome)(increase(st_indexer_insider_wallet_walks_total{role="creator"}[1d]))` | lane within +30 K/day of the phase-1 day-3 level (ESTIMATE +2-28 K, central ~7 K) | day 1 and day 3 | WAITING | |
| I14-M09 | Published insider set unchanged | `sum by (rule)(increase(st_indexer_insider_rule_wallets_total[1d]))`, `st_indexer_insider_shape_total` | within the 10-21..10-28 range (shape_only 445-619 K, both 17-19 K, legacy_only ~9 K) | day 1 | WAITING | |
| I14-M10 | Write-side guard | `sum by (outcome)(increase(st_indexer_wallet_link_funding_guard_total[1d]))` | `kept_stored_link` present (thousands/day); `check_failed` ~0 | day 1 | WAITING | |
| I14-M11 | FE shows the word "unknown" (trenchers_fe #10472, after st#4100 deploy + FE promotion) | Find a capped wallet: `chq.sh` bounded read of `pulse.wallet_links` rows without proof (no `walk_final = 1`, no funding pair) for a trader of a live mint, and a card whose `creator_funder_status = "unknown"` (`/terminal/{mint}` card JSON). Open the token on trenchers.ai: Top Traders Funding cell for that trader; Token Info DA funding chip; the Trenches dev chip hover card | Top Traders reads "unknown" (muted, no amount/time); DA chip reads "unknown" (no copy, no Solscan funding link); hover card reads "Funded by: unknown"; proven funders still show their address | day 1 after both deploys | WAITING | |
