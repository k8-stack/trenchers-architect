# P4 · Baseline scoreboard

**Opened:** 2026-10-01 · **Done:** 2026-10-01 · **Verdict:** DONE-WITH-LIMIT (per-family rows keyed by normalized hash / table / regex until P2 ships; re-run 5-7 by shape id after P2)
**Evidence folder:** `evidence/2026-10-01-P4-baseline/` (`results.md`); query contract `evidence/scoreboard.sql`

## 1. What it is
The fixed measurement every later unit is judged against: the 18 scoreboard metrics of `00-plan.md` §5 plus four extras (active parts, MaxPartCountForPartition, MemoryTracking peak, three ClickHouse error counters), each with one SQL or PromQL statement in `evidence/scoreboard.sql` that is reused verbatim (only the window line changes). Read-only; nothing on prod changed.

## 2. Current state (production, 2026-10-01 08:56-09:02 UTC)
Baseline window = last complete UTC day **2026-09-30** (D); comparison = trailing 24 h to 10-01 ~08:57 (T); Prometheus loss/refusal metrics also over 7 d.

| # | Metric | D (09-30) | T (trailing 24 h) |
|---|---|---|---|
| 1 | SELECT bytes finished + killed | 44.88 + 15.53 TB (killed 25.7 %) | 55.88 + 15.26 TB |
| 2 | rows read per row returned (finished) | 9,175 (11,516 incl. killed) | 6,386 |
| 3 | SELECT p50 / p95 / p99 | 6 / 63 / 786 ms | 7 / 80 / 917 ms |
| 4 | Code-159 kills | 2,829 | 2,795 |
| 5 | counter family rows/call | 8.86 M (20,064 calls; h1980… 8.77 M, p50 73.5 k, 13.2 % killed) | 8.88 M |
| 6 | point lookup rows/call | coverage 55 k, creates 80 k, holder_book_meta 62 k, graduations 36 k, mint_daily 185 k | 49 k / 77 k / 65 k / 38 k / 201 k |
| 7 | chart rows/call 1 s / 1 m / 1 h / 1 d | 21 k / 46 k / 688 k / 666 k | 15 k / 52 k / 712 k / 659 k |
| 8 | new parts (pulse) | 358,558 | 352,145 |
| 9 | merge write bytes | 184.5 GB | 177.2 GB |
| 10 | mutations + lightweight deletes | 5,999 + 222 | 5,727 + 528 |
| 11 | Azure GETs / bytes from SELECTs | 1.07 M / 2.31 TB (killed 77 % of GETs, 87 % of bytes) | 1.06 M / 2.45 TB |
| 12 | disk busy avg / p95 (sdb) | 57.9 % / 82.2 % | 67.2 % / 87.5 % |
| 13 | trades on disk | 286.69 GiB, 1.775 G rows, 173.4 B/row, 1,672 parts (P20 148.25 GiB / Blob 138.44 GiB) | point in time |
| 14 | writer rows dropped / 7 d (prod) | **28** (`dropped_catchup_too_old`); 0 `dropped`/`send_dropped` | — |
| 15 | forked rows visible (partition 20260930) | 270 signatures in 2 slots | — |
| 16 | duplicate keys (partition 20260930) | 271 on (signature, event_index); 0 on the full key | — |
| 17 | rollup answers refused | 44.5 % | 42.4 % (7 d 41.4 %) |
| 18 | backup age | no series (none) | — |
| X | active parts / MaxPartCountForPartition / MemoryTracking peak | 5,318 / 330 (transfers 20260825, Blob) / 9.73 GB (49 % of cap) | |
| X | TIMEOUT_EXCEEDED / READONLY / CANNOT_PARSE increases | 2,830 / 5,080 / 744 | 2,794 / 1,828 / 289 |

Conditions (full table in `results.md`): D contains the last 14.6 h of the candles_1m re-seed (248 days, finished 14:39:40) and the Code-164 storm (ended 14:06:42); lightweight DELETEs started at 14:00 on 09-30 (22-28/h) and rose to 42-48/h from 05:00 on 10-01; prod indexer rollouts at 09-30 14:04:29 (19.6 s ingest gap) and 10-01 05:05:30 (582.8 s ingest gap, followed by the boot schema ladder incl. 10 `MODIFY QUERY` on `candles_1s_mv`); no container restarts; ClickHouse up since 08-26.

## 3. Best possible
Targets are the §5 target column; this unit only fixes the measurement. The measurement itself is at its best when every family is keyed by a stable shape id (P2), so that a text change in the code cannot split a family into new hashes and silently change rows/call. Until then metric 5 is a text match plus two hashes, metric 6 is first-table + LIMIT-1 regex, metric 7 is a regex on `toStartOfInterval`.

## 4. The change
None on prod. Files: `evidence/scoreboard.sql` (contract), `evidence/2026-10-01-P4-baseline/results.md` (raw values), `00-plan.md` §5 baseline column, `LEDGER.md` row.

Corrections to the 09-30 baseline that this unit made:
- **Writer drops: 5.70 M / 7 d was staging, not prod.** `st_indexer_ch_rows_total{outcome="dropped"}` = 5,699,419 (trades) + 708,929 (trades_unpriced) with `namespace="staging"`; prod (`namespace="trenchers"`) = 0 for `dropped`/`send_dropped`/`enqueue_dropped`/`dropped_catchup` on every day 09-21..10-01. Same for `ch_flush_errors_total` (14,781 staging, 0 prod). `ingest_queue_saturated_total` 438,684 IS prod (09-26..09-30, 0 in the last 24 h). The prod loss paths that no counter sees (channel abandoned on stop, F-162; uncounted `try_send`, F-156) are unaffected by this correction. Queue unit 10's justification must be re-stated without the 5.70 M.
- Phantom rows on 09-30 = 270 (the old 79-131/day came from earlier days); recount per day before using as a trend.
- Point lookups: the lowest family now reads 36 k rows/call (graduations), not 8.5 k.

## 5. Measured after
Not applicable (measurement unit). Re-run rule: every unit that moves a metric re-runs the matching statement from `scoreboard.sql` on the last complete UTC day after its change and writes the value into the §5 "Now" column with the date.

## 6. Verdict
**DONE-WITH-LIMIT.** All 18 metrics measured on prod for 09-30 and the trailing 24 h; nothing UNKNOWN (metric 15 was bounded to one partition, 10.2 s, so it ran). Limits: (1) metrics 5-7 are keyed by normalized hash / first table / regex until P2 ships; re-run 5-7 by shape id after P2 and record both keyings once to prove continuity; (2) 09-30 is not a steady-state day (re-seed tail, Code-164 storm, lightweight-DELETE regime starting mid-day); the first clean day after the re-seed is 10-01 and should be captured with the same file on 10-02 as a second baseline row; (3) metric 2 is denominator-sensitive (result rows swing 52-145 M/day with bulk exports), so it is read next to rows read and 5-7.

## 7. Final document update
`final-production-clickhouse.md` not edited by this unit (read-only measurement agent; the 5.70 M figure there in §1/§2/§E/§F is corrected in this card and should be replaced by the owner when the doc is next edited). `00-plan.md` §5 baseline column filled; LEDGER row set.


**Note 2026-10-02 (from P4a):** metric 14 counted only `dropped*` outcomes (28 rows / 7 d). A second loss path, `heal_enqueue_refused` (replay rows the writer refused and nothing retries), was 18,114 rows over the same 7 days. P4a publishes it as `clickhouse:scoreboard:writer_rows_heal_refused:increase7d`; the headline stays comparable, and unit 10 (writer safety) must move both to 0. Metric 17 is now defined as `state="unavailable"` (a trusted zero is not a refusal); on 09-30 both definitions give 44.5 %.
