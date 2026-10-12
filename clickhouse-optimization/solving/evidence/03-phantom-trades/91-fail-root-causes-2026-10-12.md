# Issue 3 (TRE-6086): root causes of the failed prod checks, 2026-10-12

Follows `90-prod-checks-2026-10-12.md`. Run 2026-10-12 14:40 to 15:00 UTC. READ-ONLY.

- Code: `st-wt-issue3-clean` at prod main `a61c7c660` (read only, paths below are `crates/st-indexer/src/...`).
- Prometheus via trenchers-ops (franktrench-production). ClickHouse via `clickhouse-client --readonly 1` on clickhouse-0, EXPLAIN ESTIMATE first, every read bounded (max 13.7 M rows).
- Labels: MEASURED, INFERRED, ESTIMATE, UNKNOWN.

## Summary

| Check | Root cause | Correctness risk | Smallest fix |
|---|---|---|---|
| M15 / M03 `released_unknown` | holder bootstrap rows written with `slot = 0`; the gate passes slot-0 non-trade rows as `released_unknown` by design | None found | Count slot-0 rows under their own outcome; fix the check rule |
| M30 freshness | The check query had no `namespace` filter and summed the STAGING st-indexerd with prod. Prod is healthy | None | Re-run with `namespace="trenchers"`; pin it in the check text |
| M34 RPC backup | Fires on blind verdicts at admission. Old-slot non-trade rows (no lane, so never `FinalSource`) hit `OutOfWindow`. A large fresh-transfer share is not yet explained | None (drops need finalized proof) | Add a `reason` label to the asks; let finalized-source non-trade rows take the final-source pass |
| M36 OOM | Not the gate (bounded, small). Staircase memory from large one-off allocations, likely the big holder walks | n/a | Separate memory ticket |

---

## 1. M15 / M03: why the gate says "unknown"

### Code path
- With `CH_CONFIRMED_GATE_RPC_BACKUP=1` and the backup up (`rpc_backup_up` min 1 over 4 d, MEASURED in file 90), every `Unknown(CoverageGap)`, `Unknown(OutOfWindow)`, unhealthy or age-cap act is replaced by an RPC ask (`confirmed_gate.rs:1019-1028`, `confirmed_gate_rpc.rs:226-244`). Those rows end as `released_rpc` or `released_rpc_failed`, never `released_unknown` (INFERRED from code).
- The only paths left that count `released_unknown` (MEASURED by grep):
  - `confirmed_gate.rs:1006-1008`: a non-trade row with `slot == 0` passes as `ReleasedUnknown`, BEFORE the RPC hook.
  - `confirmed_gate_early.rs:182`: `Reinject::Unjudged`. `early_reinjected_rows_total{unjudged}` = 0 in 4 d (file 90), so not this.
- So the 1.41 M rows are holder_state rows with `slot = 0` (INFERRED from code, confirmed by data below).

### Writer and slots
- holder_state reaches the writer from two places only (MEASURED by grep): the durable delta flush (`holder_stream.rs:3897-3928`, slot = the stream frame's slot, never 0) and the stream bootstrap walk (`holder_stream.rs:5436-5455`, `bootstrap_rows(..., snapshot_slot, ...)`).
- `snapshot_slot` is 0 whenever the walk is not authoritative or is truncated: `holder_book.rs:404-409` (`snapshot_apply_plan` returns `(0, false)`). gPAv2 carries no envelope slot (`holder_book.rs:243-250`), so a walk that hits the 60-page cap (`MAX_PAGES` 60 x 5,000, `holder_book.rs:52-54`), fails a later page, or gets no pre-fetch `getSlot` stamps 0.
- The resumable walk (`holder_walk.rs`) writes holder_state straight to ClickHouse, not through the writer gate (`holder_walk.rs:1353-1366`), so it is not counted here.

### Data
`pulse.holder_state`, `slot = 0` survivors in the four active parts covering 10-11 03:43 .. 10-12 14:40 (19.6 M rows read, MEASURED):

| mint | source | rows | ingest_time |
|---|---|---|---|
| MEFNBXixkEbait3xn9bkm8WsJzXtVsaJEn4c8Sam21u | bootstrap | 98,002 | 10-12 07:30:01 |
| JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN | bootstrap | 85,877 | 10-12 10:10:09 |
| 2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo | bootstrap | 35,575 | 10-11 19:50:58 |
| XsoCS1TfEyfFhfvj8EtZ528L3CaKBDBRqRapnBbDF2W | bootstrap | 25,317 | 10-11 19:08:50 |
| JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN | bootstrap | 24 | 10-12 05:05:53 |
| CkfupRrGy3ZQ2e7uArt555sj4qykaBQBh6QVJcPwapi | bootstrap | 7 | 10-11 19:07:04 |

`released_unknown{kind="holder_state"}` per 5 min, non-zero only (MEASURED): 10-11 19:08 13,048; 19:13 28,172; 19:53 158,407; 10-12 04:23 1,264; 05:03 190,941; 05:08 286,417; 07:28 101,932; 07:33 326,743; 10:13 286,387.

Every burst matches one of these big-book bootstraps to the minute (MEASURED). Survivor counts are lower than burst counts because holder_state is a ReplacingMergeTree and a later walk of the same mint replaces the earlier one (INFERRED). `pulse.holder_state` part_log shows the extra insert volume at the same times (05:00-05:10: +800 k rows, parts up to 100,010 rows, MEASURED).

- Not slot 0 sentinel from the stream, not old slots, not verdict eviction (INFERRED: those would be `released_rpc`).
- Why it started 10-11 19:08: no holder code or manifest change in the 10-11 14:21 deploy (`87faad225..241ec2a2a`, MEASURED by git diff). Most likely viewers opened big tokens (JUP, MEFN) so the stream lane armed and walked them (INFERRED). UNKNOWN which trigger.

### Correctness
- The rows are a gPAv2 balance snapshot, not a fork-dependent event. The request sets no commitment (`holder_book.rs:256-272`), so the RPC default (finalized) applies (INFERRED). A finalized read cannot carry an abandoned fork's balance. No fake row (INFERRED).
- No real row is lost: the gate passes them.
- Separate, NOT a gate issue: a truncated walk is persisted as a partial book under a new epoch. That is holder-book behaviour (owned by the holder lane, `holder_stream.rs:5418-5435`).

### Smallest fix
1. Gate: count a slot-0 non-trade row under its own outcome, e.g. `passthrough_unslotted` (one enum value and label at `confirmed_gate.rs:1006-1008`, plus the label list at 1789/1843). No behaviour change.
2. Check rule I3-M03/M15: "Unknown only inside counted coverage gaps" applies to slotted rows; slot-0 rows are counted apart.
Optional, larger: stamp truncated walks with the pre-fetch getSlot lower bound in a separate column so the gate can judge them. Not needed for correctness.

---

## 2. M30: database freshness

### Root cause: the measurement, not production
The file 90 queries (`st_indexer_ch_ingest_freshness_seconds_bucket{producer="live"}`) had no namespace filter. The production Prometheus also scrapes the STAGING st-indexerd (namespace `staging`, pods `st-indexerd-74df98666f-*`, `-969d6cbc7-*`). For 10-12 09:00-10:00 the sum was 1,282,580 observations: prod pod `d4bb6cccc-xr9r4` 704,431 and staging pod `74df98666f-64d72` 578,149 (MEASURED). Staging has had the same volume all week (MEASURED, 3 h windows 10-07..10-12).

Production only (`namespace="trenchers"`, MEASURED):

| Metric | Value |
|---|---|
| Share > 10 s, 24 h | 0.15 % (baseline 0.2 %) |
| Share > 10 s, every 6 h window 10-05..10-12 | 0 to 0.6 % |
| p50, 24 h | 3.96 s |
| p50, 10-02..10-05 (offset 7 d) | 3.58 s |
| p50 per 6 h | 3.5 to 3.7 s before 10-08, 3.7 to 3.8 s 10-08..10-10, 3.9 to 4.2 s since 10-10 |
| p99, 24 h | 9.85 s (inside the 5 to 10 s bucket, rough) |
| `ingest_lag` > 10 s, 24 h | prod 0.09 %, staging 16.2 % |
| `event_loop_lag` max, 24 h | prod 0.51 s, staging 23.4 s |

Cross-check in ClickHouse: `pulse.trades`, block_time 10-12 09:00-10:00, `ingest_time - block_time` (ingest_time is `MATERIALIZED now64(3)`): < 3 s 281,275; 3-5 s 247,656; 5-10 s 116,179; 10-30 s 843; >= 120 s 27. Share > 10 s = 0.13 % (MEASURED). Raw rows inserted that hour (part_log) = 646,001, equal to the table count, so the 1.28 M observations could not all be prod rows (MEASURED).

So the "regression starting 10-08 20:57" is staging. Prod p50 is +0.2 to +0.4 s over baseline (MEASURED). That size fits the gate waiting for confirmation plus the save-time grace (grace p50 139 ms, p99 1.1 s, file 90) (INFERRED). It is not proven to be the gate.

### The 10-08 20:57 deploy
- Deploy run "Deploy · production (Frankfurt)", workflow_dispatch 20:46:57 to 21:06:17, head `a5d85a8b6` (MEASURED, `gh run list`). Previous prod image `d40111e62`.
- It changed: exact-zero rule in shadow (`CH_ZERO_EXACT=shadow`, `MintTradesPending` writer event, `WriterGate::holds_mint`), `GLOBAL_FEES_EXACT=1`, exact counters / gfee card, status lane (`ST_STATUS_ONE_VERDICT`, `ST_STATUS_VIEWED_ONLY`), mint_daily MV seed, trade backfill probe gate (MEASURED, `git diff d40111e62..a5d85a8b6`). No gate flag changed; all gate flags were already in `d40111e62` (MEASURED, `git log -S`).
- Because prod freshness did not regress, this deploy needs no rollback for M30.

### Also affected
Any check in file 90 that read a metric without `namespace="trenchers"` may include staging. Gate, RPC-backup and slot-status series exist only in prod (MEASURED), so M15, M16, M31-M34 are prod-only. M36 used `max`, so it reads the prod pod (prod 19.59 GiB vs staging 9.97 GiB, MEASURED).

---

## 3. M34: why the RPC backup fires with a healthy feed

### Trigger in code
- A row's act is "blind" when it is `released_unhealthy`, `released_age_cap`, `released_unknown` (CoverageGap) or `passthrough_final` (OutOfWindow) (`confirmed_gate_rpc.rs:234-244`). At admission, the hook asks the backup for any blind act unless the row is a final-source lane at or below the finalized watermark (`confirmed_gate_rpc.rs:226-231`, `confirmed_gate.rs:1019-1028`). Held slots do the same at each sweep (`confirmed_gate.rs:1139-1142`, `confirmed_gate_rpc.rs:571-660`).
- `OutOfWindow` = slot older than `WINDOW_SLOTS` = 8,192 slots, about 55 min (`slot_status.rs:136`, `slot_status.rs:835-837`).
- Non-trade rows carry no lane, so they are always `LaneClass::Gated` (`confirmed_gate.rs:876-880`). A transfer read from a finalized RPC source (backfill, gap heal, hot walk) older than 55 min can never take the final-source pass and always asks RPC.
- The service batches wanted slots into at most `MAX_RANGES_PER_ROUND` ranges every 2 s, two `getBlocks` per range (`confirmed_gate_rpc.rs` header). Flat demand gives a flat call rate.

### Metrics
- 24 h, prod (MEASURED): `getBlocks` 13,941; slots answered 73,646, all `listed`.
- `released_rpc` rows by kind and lane, 24 h: transfer 473,729; holder_state 45,116; trade gap_heal 42,031; trade live 4,182; unpriced 208; create 16; fee_claim 5; graduate 5 (MEASURED).
- Per hour (12 h): transfer flat at 19,160 to 26,053 every hour; trade and holder_state 0 to 500 except bursts after pod starts (12:57 trade 20,177 + holder 29,553; 13:57 trade 11,197 + holder 17,018) (MEASURED).
- Transfer outcomes 24 h: released 5,603,277; released_rpc 482,908 (7.9 %); dropped 79 (MEASURED).
- So the steady load is transfer rows. The pod-start bursts are restart replay / gap heal / holder deltas whose slots predate the new tracker's coverage (`CoverageGap`) (INFERRED).

### Which transfer rows
- Old-partition transfer inserts (part_log, MEASURED): 19 k to 29 k rows/h until 10-12 07:00 (`source=backfill`, partitions 2026-09-21/22, 191 k rows / 22.6 k slots in 24 h; `gap_heal` 2026-08-25 4.7 k), then about 0 from 08:00.
- Same-day old rows, 10-12 00:00-12:00 (MEASURED): hot_walk 36,745 rows aged 13 s to 55 min plus 2,282 over 55 min; gap_heal 8,776 over 55 min. stream_t 2,455,875 rows all under 13 s; stream_a 31,429 under 13 s.
- But `released_rpc` transfers stayed at 19 k to 26 k/h after 08:00, when old-partition inserts were about 0 (MEASURED). So the steady part is NOT only old rows. By elimination most of it is fresh stream_t rows (INFERRED). By the code path above, a fresh row (under 13 s, above the finalized watermark, inside the window) should read `Pending` or `Confirmed`, not blind. Held-age gauge max 3.6 s rules out long holds. Which verdict makes about 8 % of fresh transfer rows blind is UNKNOWN. Unhealthy windows are ruled out: live trades would be hit about 10x more, and they are at 0.013 % (MEASURED ratio 4,182 / 33 M).

### Correctness
None. `listed` releases a canonical slot; a drop needs FINALIZED absence (`confirmed_gate_rpc.rs:257-262`). Answers 24 h: listed only, failed 0 (MEASURED). Cost only: about 14 k `getBlocks`/day, plus up to one 2 s round of hold on the affected rows.

### Smallest fix
1. Instrument first (one label): add `reason` (unhealthy, age_cap, coverage_gap, out_of_window) and `kind` to the ask counter where `rpc.admit` / `rpc.sweep` start a wait. That settles the fresh-transfer question in one day.
2. Then: give non-trade rows from finalized-RPC producers (trade_backfill `TransferSource::Genesis`, hot_walk, gap_heal block walk) a final-source class, so that at or below the finalized watermark they pass like `FinalSource` trades (`confirmed_gate.rs:876-880`, `lane_class` at 324). Do not exempt stream rows: their RPC check is the point.

---

## 4. M36: OOMKill at 19.6 of 20 GiB

- Gate memory is bounded and small: held rows max 16,544 (cap 200,000, `confirmed_gate.rs:164`), awaiting-finality cap 20,000 rows (`confirmed_gate_early.rs:77`), RPC answers cap 65,536 entries (`confirmed_gate_rpc.rs:94`), verdict cache pruned at 2 x 8,192 slots (`confirmed_gate.rs:1362-1369`) (MEASURED code, MEASURED held max from file 90).
- Prod memory 10-12 (15 min steps, MEASURED): flat 19.2 to 19.3 GiB 02:51-06:36, 19.46-19.5 at 06:51-07:06, then new pod. New pod staircase: 13.3 (07:21) -> 15.5 -> 17.0 (08:06) -> 18.7 (09:06) flat to 12:06. Jumps of 1.4 to 1.5 GiB that never come back down.
- Those step times sit next to the big-book holder walks (07:30 MEFN, 98 k owners; 09:00 hour 787 k bootstrap rows) (INFERRED). A 300 k-account walk held in RAM, plus its rows, plus glibc arena retention, fits the "steps that never return" shape seen before (memory note `st-api-glibc-retention-ratchet`) (INFERRED).
- A slot-0 holder batch passes the gate after one regroup into a `HashMap` (`confirmed_gate.rs:933-945`). That is a transient copy, not retention (INFERRED). The gate is not a plausible main cause. UNKNOWN which allocation steps.

---

## 5. Removing the rollback flags

Flags: `CH_CONFIRMED_GATE_ALL`, `CH_CONFIRMED_GATE_FLUSH_GRACE_MS`, `CH_CONFIRMED_GATE_FAST_ABANDON`, `CH_CONFIRMED_GATE_RPC_BACKUP`, `ST_PHANTOM_OBSERVE`, `ST_LIVE_RETRACT`.

- None of the three failures is a gate correctness defect. M15 is a counting label, M30 is a measurement error, M34 is cost (INFERRED from the above).
- Correctness evidence stands from file 90: 0 wrong drops, 0 fakes stored after the gate, 0 fork reinclusions, early verdict disagree 0 (MEASURED there).
- So once the M15 label fix ships and the check queries are pinned to `namespace="trenchers"`, removing ALL, FLUSH_GRACE, FAST_ABANDON, PHANTOM_OBSERVE and LIVE_RETRACT as rollback switches is safe on this evidence (INFERRED).
- Keep `CH_CONFIRMED_GATE_RPC_BACKUP` switchable until the M34 `reason` label has run a day and the fresh-transfer share is explained. It is the only flag tied to an open UNKNOWN, and it is also the cost lever. Turning it off is today's blind release, so it is safe to keep as a switch.
- Re-run M30 (and any other Prometheus check that lacks a namespace filter) on prod only before signing off.
