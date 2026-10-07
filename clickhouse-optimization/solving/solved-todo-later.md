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
| **Combined: issue 1 (#3216) + issue 3 (#3221, 4a/4b/4c, #3201) + dev, ONE PR to dev** (Anand 2026-10-07). Branch `feat/issue1-3-combined` @ `21f24220b`; task CI green (run 37612623020); Greptile vs dev in progress; PR to open. Route: dev first, then main | to open | all flags below; frankfurt: every one `1` (grace `1000`, `CH_SHADOW_VERIFY_POST_WRITE` stays `1`); staging: every Helius-dependent flag `0` | | | |
| Issue 1 parts A, B, C (gate for trades, daily reconcile, exact card) | st#3216 (superseded by the combined PR) | `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`, `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CARD_COUNTERS_EXACT` | | | |
| Issue 3: gate every table | st#3221 (on #3216; superseded by the combined PR) | `CH_CONFIRMED_GATE_ALL` | | | |
| Issue 3: steps 4a grace, 4b fast abandon, 4c RPC backup | branch `feat/confirm-latency` (on #3221; Greptile rounds 1-2 fixed; in the combined PR) | `CH_CONFIRMED_GATE_FLUSH_GRACE_MS`, `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP` | | | |
| Issue 3: phantom observation (watch only) | st#3201 (merged into the combined branch `c7f655af4`; superseded by the combined PR) | `ST_PHANTOM_OBSERVE` | | | |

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
| I3-T01 | Step 5: hourly correction job (delete leaked rows, re-insert missing real copies, repair mint_daily / candles / ATH / PnL); re-ingest wrongly dropped non-trade rows | needs the gate live first so it corrects a small, known leak | gate live + I3-M15 shows the leak size | DEFERRED |
| I3-T02 | Step 6: history clean-up, one day at a time, before issue 1 part B certifies that day (G1) | needs step 5's code; part B keeps the lower-slot copy (the fake in 90 % of twins) | I3-T01 built | DEFERRED |
| I3-T03 | Step 7: live retraction on screens (tape, chart, card price / ATH, holders); group C snapshots | needs P2 and I3-M04 / I3-M40 numbers | P2 decided; gate live | DEFERRED |
| I3-T04 | Step 8: bots get retractions and a trigger rule | needs P1 | P1 decided | DEFERRED |
| I3-T05 | Rebase #3201 (observe) on #3216 + #3221 (conflicts in confirmed_gate.rs; duplicate `st_indexer_slot_status_*` statics with 4b) | | | DONE 2026-10-07: merged into `feat/issue1-3-combined` (`c7f655af4`); shared O1 series defined once (4b's); exposure resolves on the final verdict only; shadow gate idle while the gate is on |
| I3-T06 | Tell the issue 1 session: G1 (part B keeps the fake copy), that G9 / G10 / feed watcher are fixed, and that the combined PR supersedes #3216 (further issue 1 fixes go to `feat/issue1-3-combined`) | needs Anand's go | Anand says go | DEFERRED |
| I3-T07 | U4: why J7 flags ~97 % of audited slots as phantom (false alarm) | not blocking; J7 marked untrusted | any free slot | DEFERRED |
| I3-T08 | U5: phantom rows in `holder_state` (187 M rows, unboundable read) | measured indirectly once gated (I3-M15 kind=holder_state) | gate live | DEFERRED |
| I3-T09 | U7: `trader_pnl_daily` cell rewrite path for step 5 | needed only by step 5 | I3-T01 starts | DEFERRED |
| I3-T10 | U8: re-check slot verdict mapping before Alpenglow activates on mainnet | not active yet | Alpenglow mainnet date announced | DEFERRED |
| I3-T11 | Clean up worktrees and task-CI branches when PRs merge (`st-wt-phantom-*`, `st-wt-confirm-*`, `ci/*`) | still in use | PRs merged | DEFERRED |
| I3-T-CLEAN | **Make it the default and delete the old code.** Remove the flags and make the gated path the only path: `CH_CONFIRMED_GATE_ALL`, `CH_CONFIRMED_GATE_FLUSH_GRACE_MS` (keep the tuned value as a constant), `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP`, `ST_PHANTOM_OBSERVE` (or delete the observation once its numbers are recorded). Delete code that only handled stored phantoms and is replaced by the gate and the correction job (re-check each against I3-T01/T02 first: the J7 phantom recount, phantom-specific heal and candle-repair paths). Keep the gate's fail-safe paths and the audit | flags are the rollback switch while the gate is being proven | section B and C checks DONE, and 14 days in production with no rollback | DEFERRED |

### F. Product decisions still open

| ID | Decision | Recommendation | Blocks |
|---|---|---|---|
| P1 | Bots act on unconfirmed fills? | buys wait for confirmation (+~0.3 s); stop-loss exits stay instant, retraction logged | I3-T04 |
| P2 | How a removed trade looks to users | disappears silently (rare, ~20 slots a day) | I3-T03 |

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
| I1-M14 | Repair cost of what reconcile finds | query_log shape `rollup_repair` bytes / day vs pre-switch-on | recorded; if > ~1 TB / day, start I1-T02 | daily for 7 d | WAITING | |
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
| I1-M27 | Indexer memory | `_overlay_entries`, container working set | overlay bounded (< cap 200 k); no material memory increase | 7 d | WAITING | |

### D. Old check vs new, then the saving

| ID | What to check | How | Pass when | When | Status | Result |
|---|---|---|---|---|---|---|
| I1-M30 | Side by side while both run | `ops.ch_query_shapes_hourly`: `counters_rebuild` + `counters_bound_shadow` vs `counters_reconcile` + `card_base*` (TB, calls, killed); disagree counts of each | new path finds every real mismatch the old one finds, at < 1 % of the bytes | daily for 3 d after switch-on | WAITING | |
| I1-M31 | The saving lands (after I1-T01) | `counters_rebuild` bytes / day; total SELECT bytes / day (baseline 71.74 TB) | `counters_rebuild` ≤ the 1 % sampled path (< 0.3 TB / day); total down by ~20 TB / day | 3 d after I1-T01 | WAITING | |

### E. Deferred work (not built yet)

| ID | Work | Why deferred | Trigger to start | Status |
|---|---|---|---|---|
| I1-T01 | Turn off the old lifetime check (`CH_SHADOW_VERIFY_POST_WRITE=0`); this is where the ~23 TB / day saving lands | kept on for comparison by owner decision | I1-M30 shows parity for 3 days | DEFERRED |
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
| I1-T14 | Card double count after a writer-event channel overflow: a dropped CommitBatch leaves its overlay fills unapplied; after a re-read those fills count twice until they expire (~60 s after the committed frontier passes their slot). Pre-existing, found 2026-10-07 while fixing Greptile's double-count finding on the combined branch (`2555e624a` fixed the in-order case only) | rare (needs channel overflow); counted | any `st_indexer_*writer*channel*overflow*` / dropped CommitBatch > 0 in prod, or before T-CLEAN | DEFERRED |
| I1-T13 | Clean up clones and CI branches when #3216 merges (`st-wt-counters-*`, `ci/counters-*`) | still in use | #3216 merged | DEFERRED |
| I1-T-CLEAN | **Make it the default and delete the old code.** Remove the flags and make the new path the only path: `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP` (+ `CH_MINT_DAILY_FP_SINCE` override), `CARD_COUNTERS_EXACT`, `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`, `CH_CONFIRMED_GATE_AUDIT`, and `CH_SHADOW_VERIFY_POST_WRITE` itself. Delete the code they replaced: the lifetime raw re-derivation (`raw_rebuild_counters`, `rebuild_counters_sql_bounded`, `trade_backfill.rs`), the bound shadow (`maybe_shadow_bound`, `bound_shadow_sql`, shape `counters_bound_shadow`), the post-write trigger that forces the lifetime check (keep the `ch_bounds` write stamps: ATH seed and open facets read them), the card raise-only rule in `set_cumulative_counters` and the commit-door max-merge of counter fields (`registry/mod.rs`), counters taken from the Redis snapshot as a source, and every `if !enabled()` branch that only keeps the old behaviour. Keep: the gate's fail-safe release paths, the park model, the read budget, the dropped-block audit. Verify each removal with a grep at the then-current commit; update docs, manifests (both envs), and the paid-RPC policy test | flags are the rollback switch while the new path is being proven | I1-M10..M15, I1-M20..M27 and I1-M31 DONE, and 14 days in production with no rollback | DEFERRED |

### F. Product decisions

| ID | Decision | Status |
|---|---|---|
| P4 | Lifetime volume gross or net | DECIDED 2026-10-06: gross |
| P2 | Counters for tokens not seen from birth | open (I1-T09) |
| — | Production rollout | DECIDED 2026-10-07: all parts on in production; path dev first then main; gate only with the dropped-block audit |

---

## Other issues

Add a section per issue in the same shape (ship log rows, measurements I<n>-Mxx, deferred I<n>-Txx, and always a final `I<n>-T-CLEAN` item: flags to remove, dead code to delete, and the checks that must pass first) when its fix ships. Issue files: `01-counters-exact-and-cheap.md` (TRE-6074), `02-global-fees-paid.md` (TRE-6078), `03-phantom-forked-trades.md` (TRE-6086).
