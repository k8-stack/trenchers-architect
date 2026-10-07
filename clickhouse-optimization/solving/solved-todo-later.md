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
| Issue 1 parts A, B, C (gate for trades, daily reconcile, exact card) | st#3216 | `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`, `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CARD_COUNTERS_EXACT` | | | |
| Issue 3: gate every table | st#3221 (on #3216) | `CH_CONFIRMED_GATE_ALL` | | | |
| Issue 3: steps 4a grace, 4b fast abandon, 4c RPC backup | branch `feat/confirm-latency` (on #3221), PR to open | `CH_CONFIRMED_GATE_FLUSH_GRACE_MS`, `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP` | | | |
| Issue 3: phantom observation (watch only) | st#3201 (needs rebase after #3216) | `ST_PHANTOM_OBSERVE` | | | |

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
| I3-M42 | Dashboard live | Grafana `phantom-observe` dashboard loads with data | all panels populated | after deploy | WAITING | |

### E. Deferred work (not built yet)

| ID | Work | Why deferred | Trigger to start | Status |
|---|---|---|---|---|
| I3-T01 | Step 5: hourly correction job (delete leaked rows, re-insert missing real copies, repair mint_daily / candles / ATH / PnL); re-ingest wrongly dropped non-trade rows | needs the gate live first so it corrects a small, known leak | gate live + I3-M15 shows the leak size | DEFERRED |
| I3-T02 | Step 6: history clean-up, one day at a time, before issue 1 part B certifies that day (G1) | needs step 5's code; part B keeps the lower-slot copy (the fake in 90 % of twins) | I3-T01 built | DEFERRED |
| I3-T03 | Step 7: live retraction on screens (tape, chart, card price / ATH, holders); group C snapshots | needs P2 and I3-M04 / I3-M40 numbers | P2 decided; gate live | DEFERRED |
| I3-T04 | Step 8: bots get retractions and a trigger rule | needs P1 | P1 decided | DEFERRED |
| I3-T05 | Rebase #3201 (observe) on #3216 + #3221 (conflicts in confirmed_gate.rs; duplicate `st_indexer_slot_status_*` statics with 4b) | wait for #3216 and #3221 to merge | both merged | DEFERRED |
| I3-T06 | Tell the issue 1 session: G1 (part B keeps the fake copy), and that G9 / G10 / feed watcher are fixed in #3221 | needs Anand's go | Anand says go | DEFERRED |
| I3-T07 | U4: why J7 flags ~97 % of audited slots as phantom (false alarm) | not blocking; J7 marked untrusted | any free slot | DEFERRED |
| I3-T08 | U5: phantom rows in `holder_state` (187 M rows, unboundable read) | measured indirectly once gated (I3-M15 kind=holder_state) | gate live | DEFERRED |
| I3-T09 | U7: `trader_pnl_daily` cell rewrite path for step 5 | needed only by step 5 | I3-T01 starts | DEFERRED |
| I3-T10 | U8: re-check slot verdict mapping before Alpenglow activates on mainnet | not active yet | Alpenglow mainnet date announced | DEFERRED |
| I3-T11 | Clean up worktrees and task-CI branches when PRs merge (`st-wt-phantom-*`, `st-wt-confirm-*`, `ci/*`) | still in use | PRs merged | DEFERRED |

### F. Product decisions still open

| ID | Decision | Recommendation | Blocks |
|---|---|---|---|
| P1 | Bots act on unconfirmed fills? | buys wait for confirmation (+~0.3 s); stop-loss exits stay instant, retraction logged | I3-T04 |
| P2 | How a removed trade looks to users | disappears silently (rare, ~20 slots a day) | I3-T03 |

---

## Other issues

Add a section per issue in the same shape (ship log rows, measurements I<n>-Mxx, deferred I<n>-Txx) when its fix ships. Issue files: `01-counters-exact-and-cheap.md` (TRE-6074), `02-global-fees-paid.md` (TRE-6078), `03-phantom-forked-trades.md` (TRE-6086).
