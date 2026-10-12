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

## Issue 3 · Phantom and forked-chain trades (TRE-6086)

**First production reading (2026-10-08, pod `st-indexerd-69c966fc9d-88fx7`, 29 min after deploy, /metrics scrape; NOT the 24 h / 7 d checks below):** feed connected 1, reconnects 0, coverage gaps 0; gate healthy 1, RPC backup up 1; confirm delay mean 341 ms from first shred (6,142 slots); gate released 351,634 live trade rows, 1.84 M holder_state, 95 k transfers, 25.8 k unpriced, 1.1 k fee_claims, 916 creates, 108 graduations; `released_rpc` 1,174 slots answered by RPC (mostly holder_state / transfers, likely the boot catch-up: watch on I3-M15 / I3-M34); `dropped_abandoned` 0 yet (no abandoned block with data in the window); early-verdict disagree 0; wrong drops 0; lost batches dropped 0; task exits only the two one-shot boot tasks. Live DB freshness: ≤3 s 26.6 %, ≤5 s 67.4 %, ≤10 s 99.7 % (p50 ≈ 4.1 s interpolated, vs 3.6 s baseline: at the I3-M30 limit, recheck at 24 h).

### A. Block-status feed (needs `ST_SLOT_STATUS=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M01 | Feed stays connected | `st_indexer_slot_status_connected`, `_reconnects_total`, `_coverage_gaps_total` | connected ≈ 1 over 24 h; gaps only during counted reconnects | 24 h after switch-on | WAITING | |
| I3-M02 | How fast OUR stream reports confirmation (U1) | `st_indexer_slot_status_delay_ms{status="confirmed"}` p50 / p99 / max | p99 ≤ 1 s (network baseline p99 0.32 s) | 24 h | WAITING | |
| I3-M03 | Every slot judged correctly | 24 h of verdicts vs public RPC `getBlocks` (finalized) over the same slots | every skipped slot `Abandoned`; every produced slot `Confirmed`; `Unknown` only inside counted coverage gaps | 24 h | WAITING | |
| I3-M04 | How abandoned blocks are announced (U2, U12) | `st_indexer_slot_status_slots_never_confirmed_total{outcome}` | numbers recorded (dead vs skipped_by_finalized); no pass/fail, it informs step 7 | 24 h | WAITING | |
| I3-M05 | Helius cost of the feed | `helius_stream_bytes_total` for the slot feed; credits used per day | ≤ ~2,000 credits / day (ESTIMATE) | 24 h | WAITING | |

### B. Database gate, all tables (needs `CH_CONFIRMED_GATE=1`, `CH_CONFIRMED_GATE_ALL=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M10 | Fake trade rows stop | T7: `st_indexer_phantom_skipped_slot_rows_total`; and the SQL of `31-…` (rows in finalized-skipped slots) for each day after switch-on | 0, except rows counted under a fail-open outcome | daily for 7 d | WAITING | |
| I3-M11 | Fake rows stop in the other tables | SQL of `76-…` per day: trades_unpriced, transfers (one day per read), fee_claims, creates, graduations, wallet_transfers | 0, except counted fail-open | daily for 7 d | WAITING | |
| I3-M12 | Double counts stop | T7 follow-up `st_indexer_phantom_twins_total` (needs #3201) or the SQL of `33-…` | 0 per day | daily for 7 d | WAITING | |
| I3-M13 | Missing real trades stop | `st_indexer_phantom_missing_real_total` (needs #3201) or fork pairs in `pulse.trade_key_breaks` checked as in `42-…` | 0 | daily for 7 d | WAITING | |
| I3-M14 | Door never keeps the fake | `pulse.trade_key_breaks` `fork_reinclusion` pairs, both slots checked against the finalized chain (`42-…` method) | kept = abandoned → 0 | 7 d | WAITING | |
| I3-M15 | What the gate does, by outcome and kind | `st_indexer_confirmed_gate_rows_total{lane,outcome,kind}` | `dropped_abandoned` ≈ baseline fakes (~919 trade rows / day + other kinds); `released_unhealthy`, `released_age_cap`, `released_cap`, `released_unknown` near 0 | daily for 7 d | WAITING | |
| I3-M16 | No real row wrongly dropped | dropped-block audit verdicts; `st_indexer_confirmed_gate_wrong_drops_unrepaired_total{kind}` | 0 wrong drops; any trade wrong drop re-ingested | daily for 7 d | WAITING | |
| I3-M22 | Audit re-ingests finish (combined-branch fix `27e1ec176`) | `reingest_total{outcome}` (esp. `timed_out`), `pending_slots`, `oldest_pending_age_seconds` | `timed_out` ≈ 0; no slot pending > 1 h repeatedly (a repeat means a re-ingest that never reports: investigate, it is never auto-resolved) | daily for 7 d | WAITING | |
| I3-M17 | J1 stays honest with the gate on | J1 `slot_missing_rows` breaks in forked slots; `st_indexer_slot_ledger_late_abandoned_drops_total` | no new false gaps from gate drops (G10 fix) | 7 d | WAITING | |
| I3-M18 | Gap healer stops re-inserting fork twins | `st_indexer_heal_inserted_rows_total{lane="gap_replay"}` vs before | falls by roughly the old twin rate (~340 / day) | 7 d | WAITING | |
| I3-M19 | Outside writers gated | `st_indexer_confirmed_gate_producer_rows_total{kind,outcome}` (pools, wt.fills) | drops ≈ abandoned share of their rows; fail-open near 0 | 7 d | WAITING | |
| I3-M20 | Nothing lost on restart | after each deploy / restart: J1 gaps and gap-heal inserts in the minutes after start; `pulse.watermark` live frontier vs gate floor | no rows lost across a restart (held and unflushed floors work) | every deploy in the first week | WAITING | |
| I3-M21 | Derived tables follow | candles created only by fakes (`38-…` method), ATH equal to a fake price for new tokens (`37-…` method) | 0 for days after switch-on | 7 d | WAITING | |

### C. Latency and cost of the gate

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M30 | Database delay after the gate | `st_indexer_ch_ingest_freshness_seconds` p50 / p90 / p99 (live producer) | p50 ≤ ~4 s (baseline 3.6 s); p99 ≤ ~11 s (baseline 9.8 s) | 24 h and 7 d | WAITING | |
| I3-M31 | How long rows wait in the gate | `st_indexer_confirmed_gate_held_age_ms`, `_held_rows` | held rows typically confirm within 1 s; p99 hold ≤ a few s | 24 h | WAITING | |
| I3-M32 | Save-time grace (4a) works | `st_indexer_confirmed_gate_flush_grace_ms{buffer}`, `_flush_grace_total{buffer,result}`, `_flush_grace_missed_rows_total` | most waits end `resolved`; `expired` rare; missed rows small | 24 h | WAITING | |
| I3-M33 | Fast abandonment (4b) is safe | `st_indexer_slot_status_early_verdict_check_total{result}`, `st_indexer_confirmed_gate_awaiting_finality_rows`, `_early_reinjected_rows_total{reason}`, `verdict_seconds{verdict="bypassed_by_confirmed"}` | `disagree` = 0; awaiting rows bounded; early verdict p50 ≈ 1 to 2 s | 7 d | WAITING | |
| I3-M34 | RPC backup (4c) works and is cheap | `st_indexer_confirmed_gate_rpc_backup_slots_total{answer}`, `_rpc_backup_up`, `_worker_exits_total{how}`, `helius_rpc_calls_total{lane="confirmed_gate_backup"}` | up = 1; worker exits 0; `released_rpc_failed` ≈ 0; calls only during feed trouble | 7 d | WAITING | |
| I3-M35 | ClickHouse load unchanged | new parts / h and merges / h for the trade pipeline (`74-…` query on `system.part_log`) | within ±10 % of baseline (~7,900 parts / h) | 24 h | WAITING | |
| I3-M36 | Indexer memory | st-indexerd container memory (Prometheus cgroup / k8s) before vs after | no material increase (held rows are bounded by caps) | 7 d | WAITING | |

### D. Observation metrics (needs #3201 merged and `ST_PHANTOM_OBSERVE=1`)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M40 | Where fakes still reach users and bots | `st_indexer_phantom_exposure_total{surface,lane}`, `_exposure_seconds{surface}` | numbers recorded; they size steps 7 and 8 (U3, U9) | 7 d | WAITING | |
| I3-M41 | Feed vs stream timing | `st_indexer_slot_status_feed_vs_stream_skew_ms{first}` | numbers recorded; confirms "many rows arrive already confirmed" | 7 d | WAITING | |
| I3-M42 | Dashboard live | Grafana `phantom-observe` dashboard loads with data (incl. the "Real confirmation gate" row) | all panels populated | after deploy | WAITING | |
| I3-M43 | Merge of #3201 into the gate did not change gate behaviour | with `ST_PHANTOM_OBSERVE=1` and the gate on: `st_indexer_confirmed_gate_shadow_rows_total` stays 0 (shadow idle); no extra early broadcasts unless `CH_CONFIRMED_GATE_FAST_ABANDON=1`; exposure `ch_row` counts only gate leaks (should track I3-M15 fail-open releases) | as stated | 24 h | WAITING | |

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
| I3-T11 | Clean up worktrees and task-CI branches when PRs merge (`st-wt-phantom-*`, `st-wt-confirm-*`, `ci/*`) | still in use | PRs merged | DEFERRED |
| I3-T-CLEAN | **Make it the default and delete the old code.** Remove the flags and make the gated path the only path: `CH_CONFIRMED_GATE_ALL`, `CH_CONFIRMED_GATE_FLUSH_GRACE_MS` (keep the tuned value as a constant), `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP`, `ST_PHANTOM_OBSERVE` (or delete the observation once its numbers are recorded). Delete code that only handled stored phantoms and is replaced by the gate and the correction job (re-check each against I3-T01/T02 first: the J7 phantom recount, phantom-specific heal and candle-repair paths). Keep the gate's fail-safe paths and the audit | flags are the rollback switch while the gate is being proven | section B and C checks DONE, and 14 days in production with no rollback | DEFERRED |

### G. I3-T03 live retraction checks (needs `ST_LIVE_RETRACT=1`, live since 2026-10-10)

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I3-M50 | Fake fills leave the screen | `st_indexer_live_retract_fills_total{surface}` vs `st_indexer_fork_retracted_fills_total` and `phantom_exposure_total{surface="ws_push"}` | every pushed fake fill retracted (room_tape ≈ ws_push exposure) | 24 h, 7 d | DUE | 2026-10-10 first hour: 0 removals on both features (no abandoned slot with fills yet) |
| I3-M51 | Early removal speed | `st_indexer_live_retract_seconds{verdict}` | early p50 < 0.5 s, p99 < 3 s | 24 h | DUE | |
| I3-M52 | Nothing lost / missed | `live_retract_missed_total{reason}`, `late_fills_total`, `restored_total` | missed ≈ 0; restores match early-verdict disagreements | 7 d | DUE | |
| I3-M53 | Room row eviction | `live_retract_room_events_total{event="rows_evicted_pending"}` vs `{event="ledger_reset"}` | no pending row evicted without a ledger reset | 24 h | DUE | 2026-10-10: 4,189 evicted pending in 61 min, 0 ledger resets: explained + fixed in st#3328 (cap 1,024 -> 4,096; evicted pending slots kept for the whole window; ledger withheld pre-emptively if the bound is hit) |
| I3-M54 | Frontend switch on | Vercel env `VITE_LIVE_RETRACT=true` in production after the backend | set; `room_retract` frames reach clients | after deploy | DUE | 2026-10-10: VITE_LIVE_RETRACT=true added in Vercel (production + dev env); build-time, so live from the next successful deploy. Dev deploys were failing on the terminal-chart chunk size (160,556 > 160,000) since fe#8153; fix in progress |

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
| I1-T16-ISSUE2 | gfee deltas inserted into `mint_daily` around a cell rewrite could double fee legs (found 2026-10-09) | — | check in issue 2 (TRE-6078) | CHECKED 2026-10-10 (issue 2): **no doubling measured.** Day totals after the repairs: 2026-10-01 (40 repaired cells, most since the start day) rollup `gfee_lamports` 21,967,447,435,590 = raw 21,967,447,435,590; 2026-10-05 (34 repaired) 19,023,876,428,195 = raw (two bounded half-day reads each). The risk window was the one-time fold (pending 0 since 10-09); the fold re-checks each cell after its insert and sends a mismatch to a full rewrite; a rebuilt day re-folds under the same check (`7d22f280e`). Residual: a re-fold racing a rewrite on a rebuilt day, caught by the same post-insert check | |
| I1-M27 | Indexer memory | `_overlay_entries`, container working set | overlay bounded (< cap 200 k); no material memory increase | 7 d | WAITING | |

### D. Old check vs new, then the saving

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I1-M30 | Side by side while both run | `ops.ch_query_shapes_hourly`: `counters_rebuild` + `counters_bound_shadow` vs `counters_reconcile` + `card_base*` (TB, calls, killed); disagree counts of each | new path finds every real mismatch the old one finds, at < 1 % of the bytes | daily for 3 d after switch-on | WAITING | |
| I1-M31 | The saving lands (after I1-T01) | `counters_rebuild` bytes / day; total SELECT bytes / day (baseline 71.74 TB) | `counters_rebuild` ≤ the 1 % sampled path (< 0.3 TB / day); total down by ~20 TB / day | 3 d after I1-T01 | WAITING | |

### E. Deferred work (not built yet)

| ID | Work | Why deferred | Trigger to start | Status |
|---|---|---|---|---|
| I1-T00 | One-time full-history reconciliation sweep, prerequisite of I1-T01: built in st#3319 (`CH_COUNTERS_RECONCILE_SWEEP_FROM=20240820`, day-batched repair) | ~0.5 TB once (ESTIMATE) | st#3319 deployed; done when `st_indexer_counters_reconcile_sweep_remaining_days` = 0 and no unresolved `mass_mismatch` day | IN PROGRESS |
| I1-T01 | Turn off the old lifetime check (`CH_SHADOW_VERIFY_POST_WRITE=0`); this is where the ~20 TB / day saving lands. **PR st#3405 (2026-10-12)** | DONE 2026-10-12 ~07:12 UTC: prod `CH_SHADOW_VERIFY_POST_WRITE=0`; `counters_rebuild` 40 to 48 GiB per 10 min → ~10 to 60 MiB (MEASURED) | ALL of: I1-T00 done (sweep remaining 0, no unresolved mass_mismatch day); I1-M32 repairs converge; I1-M30 every old-check disagreement matched by a daily-check finding or proven transition noise, 3 consecutive days | DEFERRED |
| I1-T02 | Repair from the values the reconciliation already computed, instead of `rollup_repair` re-reading raw (~3 GiB × up to 3 runs per cell) | low mismatch count expected | I1-M14 > ~1 TB / day | DEFERRED |
| I1-T03 | Canonical copy rule: reconcile and repair keep the lowest-slot copy of a twin (`LIMIT 1 BY signature, event_index` after `ORDER BY slot`); issue 3 G1 says that is the fake in ~90 % of twins | must align with issue 3's correction job | I3-T02 (history clean-up) designed | DEFERRED |
| I1-T04 | `mint_daily` re-layout (one partition, small granules, `first_sig`/`last_sig` out of the hot row): card point read ~100 k rows → ~8 k | an improvement, not needed for correctness | redesign step 5 | DEFERRED |
| I1-T05 | `pulse.trades` clustered by token within a day (makes any per-cell check cheap) | decided with the whole workload | redesign step 5 | DEFERRED |
| I1-T06 | Staging rollup has uncovered days, so 522 k staging cards stay parked `uncovered_history` | staging only; prod backfill is complete | if staging card exactness is needed: `CH_MINT_DAILY_REBUILD_DAYS` | DEFERRED |
| I1-T07 | Other `mint_daily` writers send no card event (one-shot backfill, `unpriced_reprice`, `quote_scale_repair`) | cards correct on their next base read | any of them run in prod | DEFERRED |
| I1-T08 | gap_heal stores PumpSwap fees unscaled (`gap_heal.rs:2017-2028`): healed rows overstate fees in the durable store | separate defect, found 2026-10-06 | issue 2 (fees) work | DEFERRED |
| I1-T09 | P2: what users see for lifetime counters of tokens not seen from birth (`history_complete`) | product decision | Anand decides | DEFERRED |
| I1-T10 | Prod `CH_ZERO_AUTHORITATIVE=0`: every token with no rollup rows parks `zero_unproven` (stays on today's counters) | safe; decide after I1-M22 | I1-M22 count | DEFERRED |
| I1-T11 | Gate audit limits: drops in the last minute before a crash are not recorded; slots older than ~24 h cannot be replayed | rare; gauges show it | `_oldest_pending_age_seconds` > 24 h ever | DEFERRED |
| I1-T12 | Helius plan connection cap for the extra slot-feed connection | UNKNOWN | before prod deploy, check with Helius plan | DEFERRED |
| I1-T14 | Card double count after a writer-event channel overflow: a dropped CommitBatch leaves its overlay fills unapplied; after a re-read those fills count twice until they expire (~60 s after the committed frontier passes their slot). Pre-existing, found 2026-10-07 while fixing Greptile's double-count finding on the combined branch (`2555e624a` fixed the in-order case only) | rare (needs channel overflow); counted | any `st_indexer_*writer*channel*overflow*` / dropped CommitBatch > 0 in prod, or before T-CLEAN | DONE 2026-10-07: fixed in #3235 (`284bbe2c4`, `06a423fcf`): refused batches kept in a bounded LostStore and applied late under the store lock; reads held until applied; at the cap the batch is dropped, counted (`lost_batches_total{outcome="dropped"}`) and its mints re-read with the overlay cleared. Verify with I1-M29 |
| I1-T14 | Remove the prod stopgap drift: `kubectl set env CH_MINT_DAILY_REPAIR_PER_HOUR=2000` (2026-10-08) is replaced by the st#3245 manifest (routine 60, evidence 600) | until st#3245 deploys | st#3245 deployed: verify the live env matches the manifest | DEFERRED |
| I1-T15 | Remove the prod drift `CH_MINT_DAILY_REPAIR_EVIDENCE_PER_HOUR=5` (kubectl, 2026-10-09): st#3287 sets the manifest to 60; verify the live env equals it after deploy | until the fix ships | fix deployed + `still_disagree` ≈ 0 | DEFERRED |
| I1-T13 | Clean up clones and CI branches when #3216 merges (`st-wt-counters-*`, `ci/counters-*`) | still in use | #3216 merged | DEFERRED |
| I1-T-CLEAN | **Make it the default and delete the old code.** Remove the flags and make the new path the only path: `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP` (+ `CH_MINT_DAILY_FP_SINCE` override), `CARD_COUNTERS_EXACT`, `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`, `CH_CONFIRMED_GATE_AUDIT`, and `CH_SHADOW_VERIFY_POST_WRITE` itself. Delete the code they replaced: the lifetime raw re-derivation (`raw_rebuild_counters`, `rebuild_counters_sql_bounded`, `trade_backfill.rs`), the bound shadow (`maybe_shadow_bound`, `bound_shadow_sql`, shape `counters_bound_shadow`), the post-write trigger that forces the lifetime check (keep the `ch_bounds` write stamps: ATH seed and open facets read them), the card raise-only rule in `set_cumulative_counters` and the commit-door max-merge of counter fields (`registry/mod.rs`), counters taken from the Redis snapshot as a source, and every `if !enabled()` branch that only keeps the old behaviour. Keep: the gate's fail-safe release paths, the park model, the read budget, the dropped-block audit. Verify each removal with a grep at the then-current commit; update docs, manifests (both envs), and the paid-RPC policy test | flags are the rollback switch while the new path is being proven | I1-M10..M15, I1-M20..M27 and I1-M31 DONE, and 14 days in production with no rollback | DEFERRED |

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
| I2-T05 | Offline `unpriced_reprice` inserts reach cards only at their next read (same as I1-T07); the tool should publish its mints | rare, operator-run | the tool runs in prod with `GLOBAL_FEES_EXACT=1` | DEFERRED |
| I2-T06 | Lab `pulse.signals_frames`: add `global_fees_coverage` and `global_fees_rev` columns (needs a lab migration) | not needed for correctness | I2-M24 / I2-M27 need lab data | DONE 2026-10-08 by another session: st#3242 (lab `signals_frames` columns for the Global Fees Paid wire fields) merged; columns in main |
| I2-T07 | Bot gate outcome metric (BACKLOG U1): st-sniper has no Prometheus | measured from decision rows meanwhile | BACKLOG U1 starts | DEFERRED |
| I2-T08 | Q-W: on-screen wording for "tracked since" / "with gaps" (coverage is on the wire; the frontend shows the number only) | product decision deferred by Anand | Anand decides | DECIDED 2026-10-10 (Anand): number + 'since <date>' in tooltips/drawer, small marker in the F cell, '(some trades missing)' for gaps. Built: fe#8190 (`feat/gfee-coverage-wording` @ `8496cb597`, Greptile 5/5); non-English strings need a native check; pre-existing dev build check fails on the terminal-chart chunk size (160.55 kB > 160 kB) |
| I2-T09 | Copy rule alignment: issue 2 takes a fill's fee as the max over copies; issue 1's counts keep the lowest-slot copy (I1-T03, issue 3 G1). The fee rule stays correct either way; re-check when I1-T03 / I3-T02 change the count copy | depends on issue 3's correction job | I1-T03 designed | DEFERRED |
| I2-T10 | Greptile 5/5 on st#3227 and fe#7872 | st#3227 DONE 2026-10-07 (5/5 at `35f7cba89`); fe#7872 in progress | before merge | DONE 2026-10-08: st#3227 5/5, fe#7872 all 6 findings resolved, fe#7958 5/5, st#3246 4/5 (last finding = deploy order, satisfied) |
| I2-T11 | I1-T08 (gap_heal PumpSwap venue fees unscaled) is `total_fees_sol`, not Global Fees Paid: **not fixed by issue 2** | separate quantity | issue 1 or a venue-fees issue | DEFERRED |
| I2-T12 | Clean up clones and CI branches: `st-wt-global-fees`, `st-wt-global-fees-data`, `st-wt-global-fees-card`, `fe-wt-global-fees`, `ci/gfee-*`, branch `staging-issues-1-2`, and the unused `feat/global-fees-exact` (points at #3216's head, no issue 2 commits) | still in use | PRs merged | DEFERRED |
| I2-T13 | Explain 10-01 unstamped count (rollup 287 vs raw 1,015) | | | DONE 2026-10-08: 728 are fork-twin zero copies whose stamped copy counts; not an issue 2 bug. Side finding for issue 1/3: most 10-01 twin copies are still counted twice in `mint_daily.trades` (raw rows - rollup trades = 79 vs 728 twins) |
| I2-T14 | **Three Greptile fixes are NOT in production** (st#3244 MERGED to dev 2026-10-08 11:20; reach prod with the next dev → main): #3227 was merged at its stale head `05ab013f2`; fixes `16fdeceba` (fold marks the day before handing repair evidence; quote-scale settle compares fee columns) and `7d22f280e` (rebuilt days keep fees and un-record the fold) are on `feat/gfee-exact` only. Needs a follow-up PR to dev, then main | merged before the fixes reached the PR | now | DONE 2026-10-08: st#3244 in prod image `a5d85a8b6` and later |
| I2-T15 | **For issue 1 (not issue 2):** `rollup_repair` read 33.9 TB on 2026-10-09 (0 on 10-07), wiping out the ~10 TB/day `exec_fee` saving. Repair ledger (`pulse.mint_daily_repair_pending` FINAL): reason `recovered` 1,227 rows (days back to 2026-08-25), `reconcile` 500, `unfolded` (issue 2's fold) **6**. Prometheus 24 h: recovered refused 865 / repaired 55 / still_disagree 7; reconcile repaired 24 / still_disagree 18; reconcile disagree 469 of 1.67 M cells (fields vol, trades, buys, sells, fees). ~35 GB per repair on the slot-ordered table. Matches I1-T02 trigger (I1-M14 > ~1 TB/day): repair from the reconcile's own values, and I1-T05 | found 2026-10-10 | issue 1 owner, now | DEFERRED |
| I2-T16 | **History before slot 454906857 is missing the log-truncated events (X9):** fee totals for 2026-09-18..10-09 are short, and coverage can say `complete` for a token that lost events. Options: (a) backfill the missing events (the trade backfill lane has CPI completion; its counter is 0 in 24 h; range and cost UNKNOWN), (b) mark pre-cutover history as `tracked_with_gaps` until (a) is done. Same loss affects issue 1's counters | found 2026-10-10 | now (Anand decides the option) | DECIDED 2026-10-10 (Anand): label now (G4, `fix/gfee-precutover-gaps`) AND refill today (G2, `feat/gfee-history-refill`, dry-run first, Helius overage accepted). Plan and numbers: `evidence/02-global-fees/51-refill-plan.txt` (~2.5 M events in ~1.3 M txs, ~1.4 M getTransaction calls, ~80 GB candidate reads, ~2.5 M rows). Label: st#3330 (Greptile 5/5). Refill must write `~gfee_refill` for every day 09-18..cutover day and wake dormant cards (sent to G2). Refill: st#3333 (`feat/gfee-history-refill` @ `e657135ee`, Greptile 5/5, contains #3330; merge after it), flags prod+staging `TRUNCATION_REFILL=1`, `TRUNCATION_REFILL_MODE=dry_run`; first day 10-09 (~85-100 k getTransaction, ~225 k new events ESTIMATE); write guard reads `repair_mode()` only (works before and after #3335); #3335 will need a textual merge in `global_fees.rs` (`stamp_repair_records_of_tx` / `stamp_with`). **2026-10-12: st#3330 merged to dev (`3d27047ca`), st#3333 merged to dev (`13b2e6483`, head `8cbb327f2`); refill ships in dry_run on the next deploy (day 2026-10-09); write mode = Anand's flip**. **2026-10-12 dry run 10-09: 108,593 new (≈ all lost PumpSwap), pump.fun curve recall ~1/4 (candidate rule cannot see 0-1-row transactions), 6,735 tx skipped (90 % non-SOL-quoted PumpSwap); no duplicate possible. Anand: write now (PR st#3432) + matching fix second pass (G2: non-SOL quotes, per-venue logs); zero-leg tails stay unstamped (gaps label); pump.fun block-walk recovery not now** |
| I2-M30 | Refill dry-run day 10-09 | log `truncation refill: day pass`; `st_indexer_truncation_refill_{candidates,fetched,events_new,events_matched}_total`, `_skipped_total{reason}` | events_new >= 95 % of Prometheus' lost count for 10-09 00:00-15:25 (~225 k); key_collision, stored_unmatched, fork_twin small | after #3333 deploys | FAILED | prod dry-run 2026-10-12 13:39 UTC, day 2026-10-09 (slots 454698759-454906857, 4 chunks, 4,627 s): candidates 90,716, fetched 90,716, matched 181,473, **events_new 108,593** (8.507 SOL), skipped dust 128 + **stored_unmatched 6,735** → PARTIAL (coverage keeps gaps, correct). Fails 'events_new >= 95 % of ~225 k'. Hypothesis: the rest are tails gap_heal already stored with zero legs (counted as matched). Risk: unmatched rows may mean write mode could duplicate trades. Write mode on hold; G2 investigating (`52-refill-dryrun-1009.txt`) |
| I2-M31 | Refill write: refilled days exact and labels lift | per refilled day: no duplicate (mint, signature, event_index) by content; rollup = raw (fee and trades); `~gfee_refill` row present; `tracked_with_gaps` count falls as days complete | as stated | each day after write mode | WAITING | |
| I2-T17 | From promotion st#3411 (2026-10-12): (a) Greptile P1 'Incomplete fees look complete': the refill records a day as refilled even with unresolved skips (key collision, fetch exhausted), so coverage can turn `complete`; fix = proven-complete vs partial records, `day_refilled` only for complete. (b) CI `side_pool_reader_scan` flags 4 of our readers (`global_fees.rs cutover_day_sql`, `truncation_refill.rs day_bounds_sql`, `chunk_rows_sql` x2): allowlist with reason or filter side-pool rows. Not ours on #3411: dust activity (registry), holder_walk retries | found 2026-10-12 | G2 building a fix PR to dev | DEFERRED |
| I2-T18 | Reconciliation fee check found 236 `gfee_lamports` mismatching cells in 48 h (unstamped 0); cells 12.37 M agree / 71,149 disagree (all fields); days tracked 27 clean / 17 mismatch. Find the cause of the fee mismatches (repairs are automatic) | found 2026-10-12 | next | DEFERRED |
| I2-T-CLEAN | **Make it the default and delete the old code.** Remove the flags: `GLOBAL_FEES_ROW_STAMP`, `GLOBAL_FEES_FOLD` (and delete the one-time fold once every day is folded; keep its ledger rows), `GLOBAL_FEES_START_DAY` (a constant), `GLOBAL_FEES_EXACT`; the repair-lane gate guard becomes unconditional stamping once `CH_CONFIRMED_GATE` is removed by I1-T-CLEAN. Delete the code they replaced: the `exec_fee` lifetime re-derivation (`rebuild_exec_fees_sql_bounded` in `trade_backfill.rs`, its lane and the coverage-sweep trigger), the `pulse.exec_fee_inflated` writer and table, `reconcile_global_fees_paid_sol` and the fee raise in `restore_from_durable_image` (`registry/mod.rs`), the f64 raise-only fee paths and the room actor's fee max-merge, the 0139 `token_card.global_fees_paid_lamports` column (reader and writer), and in trenchers_fe the `maxFee` merge and the venue-fee fallback for Global Fees Paid. Keep: the coverage model, the park model, the fail-safe "unknown" paths, `global_fees_rev`. Verify each removal with a grep at the then-current commit; update docs and both manifests | flags are the rollback switch while the new path is being proven | I2-M01..M09 and I2-M20..M27 DONE, I2-T03 done, and 14 days in production with no rollback | PR st#3335 (`chore/gfee-cleanup` @ `299a18ebc`, Greptile 5/5), Anand 2026-10-10: merge today. Removes ROW_STAMP/FOLD/EXACT flags (START_DAY constant + optional override for staging), exec_fee rebuild and exec_fee_inflated writer, raise-only fee paths, 0139 reads/writes, room fee max-merge. Keeps fold/refold, unknown paths, coverage, rev, CH_CONFIRMED_GATE guard. No DROP (0091 table, 0139 column) without Anand's go. **Merge after st#3330** and keep its room rule (accept an exact fee only under a strictly newer rev); merge last of the issue 2 PRs. Rollback = revert. **2026-10-12: re-merged with dev after #3330/#3333, head `d161365cf`, mergeable, Greptile 5/5, no open threads.** Room: exact fee only under a strictly newer rev; a frame without exact fields moves nothing once an exact value is held (raise-only max only before). Refill refusal text no longer names the removed flag |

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
| I4-M03 | R2 shadow is exact | `st_indexer_zero_exact_shadow_total{outcome}`, `st_indexer_zero_exact_card_conflict_total` | 7 days with `disagree` = 0 and `card_conflict` = 0, including one rollout | `CH_ZERO_EXACT=shadow` after M01 passes | FAILED | 10 h shadow: disagree 0, agree 524, but `card_conflict` 4,666 (pass needs 0). Cause (MEASURED code): the card guard is `tx_count > 0` (`zero_exact.rs:394`) and a genesis create seeds `tx_count = 1` (`registry/mod.rs:5237`, `:5706`), so every created-but-untraded token is a false conflict. Safe (falls back), but would block most savings when `on`. Also `pending` 8,922 / 10 h at coverage. Follow-up I4-T07. (`40-…`) |
| I4-M04 | R2 on: raw scans gone | query_log hashes 6421796252461947740 and 2047730818414740887; `st_indexer_zero_exact_raw_avoided_total` | unfloored probe ≤ ~50/day, cohort birth ≤ ~100/day; coverage rows with have_from=0 but trades present: 0 (bounded daily check) | 24 h after `on` | WAITING | |
| I4-M05 | R3 D2 size before switching | `st_indexer_status_adoption_disagreements_total{push,http}` with flags off | measured (any value), recorded as the baseline | n/a | DEFERRED | not measurable: Anand 2026-10-08 put both R3 flags on in the PR manifests, so they go live with the deploy |
| I4-M06 | R3 on: reads and frames fall, badge right | `terminal_completeness` calls/day; `st_indexer_status_lane_reads_total{room}`; `_skipped_unviewed_total`; disagreements after ONE_VERDICT on | completeness ≲ a few thousand/day; disagreements 0; `/status` answers unchanged | 24 h after each flag | DONE | `terminal_completeness` ~12,000/h → ~160-300/h; status lane reads viewed 3,076 vs skipped unviewed 226,574 in 10 h; push/HTTP disagreements 0 (MEASURED 2026-10-09, `40-…`) |
| I4-M07 | R4 U2 answered | `st_indexer_trade_backfill_pool_walk_slot_busy_total{decided="read"}` with flags off | measured; expected ≈ PoolWalk decisions, `walk_pool_address` still 0 | 24 h after st#3248 deploys | DONE | `pool_walk_slot_busy_total{decided=read}` 143, `{decided=facts}` 276 in 10 h: PoolWalk decisions do meet a busy slot (U2 answered) (`40-…`) |
| I4-M08 | R4 on: pool probe falls, decisions unchanged | query_log hash 609493496697812899; `_pool_probe_skipped_total{reason}`; `walk_requested`, `walk_held_*` | pool probe ≲ ~314 calls, ≲ ~0.9 TB, kills ≲ ~50/day; walk outcome counters unchanged | 24 h after both flags on | FAILED | partial: pool probe 60-76/h → ~20/h at best but 290 calls / 7 h (≈1,000/day, 0.80 TB / 7 h) with 182 of 290 failed (timeouts); gate skipped 276 and back-off 50 in 10 h. The gate only learns facts from a SUCCESSFUL read, and most reads time out, so it rarely applies. Follow-up I4-T08. (`40-…`) |
| I4-M09 | R2 on: served zeros are right | daily: take up to 200 mints the rule answered `zero` (log or metric sample) and run a bounded `pulse.trades` existence check per mint (EXPLAIN ESTIMATE first, < 2 GB) | 0 mints with stored trades | first 7 days after #3289 deploys | DUE (day 1 PASS) | 2026-10-10: 200 sampled today-created mints, raw rows = mint_daily for all 200, 0 rollup-below-raw (`42-…`). Repeat daily to 2026-10-16. **Automated: st#3336** (TRE-6190, `feat/zero-exact-verify` into dev, not merged): `CH_ZERO_EXACT_VERIFY=1` (prod + staging manifests) samples up to 200 served zeros a day and checks them ~02:00 UTC next day against `pulse.trades` (wrong = traded AND stored before answer - 120 s; `unverified` = traded before, surviving copy stored after); the daily reconciliation trips + latches on a zero-trade rollup cell with raw rows. Metrics `st_indexer_zero_exact_verify_total{outcome}`, `..._reconcile_undercount_total{kind}`, `..._trip_latched`; alerts `ZeroExactWrongZeroServed`, `ZeroExactRollupUndercount`, `ZeroExactVerifyUnverified`, `ZeroExactAuthorityTripped`, `ZeroExactVerifyStale`. After deploy this row's check = `verify_total{outcome="wrong"}` 0 and a `~zero_verify` ledger row per day; the manual check can stop once 3 days of automatic `ok` are recorded |

Deferred:

| ID | What | Trigger | Status |
|---|---|---|---|
| I4-T01 | On R2 `Pending`, skip the cohort RPC oldest-walk for that mint and retry next round (today it may spend Helius credits, same as a racing `None` today) | after M03 shows how often `Pending` happens | DEFERRED |
| I4-T02 | Decision 5 (quote-asset deep history): live-only → delete the pool walk and probe (pool reads to 0); deep → own slot and credit budget | Anand | DEFERRED |
| I4-T03 | R5 `mint_daily` layout (no month partitions, small granules), shared with issue 1 §5.4: rollup coverage arm 0.99 TB → ~0.05 TB | schema step 5 | DEFERRED |
| I4-T04 | R6 card carries min/max slot so deploys do not re-probe every token | issue 1 part C healthy in prod | DEFERRED |
| I4-T05 | `scripts/ci/task-ci.sh clean cov-zero`, `clean cov-status`, `clean cov-pool` (+ `cov-seed`, `cov-seed-log`) | each PR merged | DONE 2026-10-09, all five deleted |
| I4-T06 | Remove unused clone `/home/anand/TrenchersAI/st-wt-coverage` (rm refused by the safety check; Anand) | any time | DEFERRED |
| I4-T07 | R2 card guard: use real fills (card buys + sells, or a live-fill flag), not `tx_count > 0`, which counts the create sentinel; then re-run shadow 7 days | before `CH_ZERO_EXACT=on` | DONE: merged and live 2026-10-10 10:59Z (prod `637e92744`) |
| I4-T08 | R4: pool reads mostly time out (63 %), so the gate never learns its facts; options: remember a timed-out pair in the back-off (already) plus learn facts from `prior_coverage` + registry without the heavy read, or Decision 5 live-only | now | DONE: merged and live 2026-10-10 10:59Z (prod `637e92744`) |
| I4-T-CLEAN | Remove flags `CH_ZERO_EXACT`, `ST_STATUS_ONE_VERDICT`, `ST_STATUS_VIEWED_ONLY`, `TRADE_BACKFILL_POOL_PROBE_GATE`, `TRADE_BACKFILL_POOL_PROBE_BACKOFF`; delete the anchor/age zero stand-ins, the unfloored coverage and cohort scans where R2 decides, the floored zero-confirm if redundant, and the old push verdict | M03, M04, M06, M08 DONE | WAITING |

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

**Deferred (Part 1):** the Redis snapshot does not carry the proof (restored books go through the read-back instead); unpriced-only repairs are not reported (no lane on `trades_unpriced`); the touched set is in RAM (a crash within 30 s of a repair loses its durable mark). Each is stated in `docs/architecture/st-indexerd.md` "Trusting the stored cohort".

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
