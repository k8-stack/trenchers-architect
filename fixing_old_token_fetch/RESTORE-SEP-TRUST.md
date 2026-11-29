# Restoring candle trust for 27 to 30 September 2026

Status: **EXECUTED and verified on production, 2026-11-22 20:00 UTC
(2026-11-23 01:30 IST), on explicit approval ("go run the four restoration
statements").**

## Result

- Pre-flight passed immediately before the writes: four days untrusted under
  formula 192, watermarks unchanged, no repair pending.
- Four rows appended at 20:00:16, :18, :20 and :22 UTC. Exact statements:
  `evidence/restore-sep-trust-executed-2026-11-22T2000Z.sql`.
- After: all four days read `trusted = 1`, formula 192, source `operator`,
  watermark equal to the day's current one. Untrusted 1m days in the last
  365: **0** (was 4).
- On the public API, dead test token WOTF, hourly candles:

| Request | Before | After |
|---|---|---|
| Window 20 Sep to 1 Oct | 0 bars, `from` clamped to 1 Oct | 48 bars, 20 Sep 03:00 to 28 Sep 05:00 |
| Count mode ending 30 Sep | `count: 0, exhausted: true` | the 28 Sep bar, `exhausted: false`, pages on to 23 Sep |
| Window anchored to now (`from=0`) | 0 bars | 0 bars (unchanged, expected: this needs the anchor and the frontend change) |

Nothing else was written. No repair was queued and no day was re-seeded.

Correction (2026-11-23): this file says below that the verifier's earlier
rows stay in the table as an audit trail. They do not: `candle_day_trust`
keeps only the newest verdict per day once its parts merge. The record of
what was written is the evidence file above.

Follow-up (2026-11-23 04:45 UTC): a late insert into 30 Sep voided that day's
operator verdict; the verifier, now running the fix from st#4825, judged it
again as trusted. 27 to 29 Sep still rest on the operator verdicts.

The rest of this file is the procedure as prepared, kept for the record.

Prepared 2026-11-23. Production writes in this file: four `INSERT`s, one per day.

## Why it is safe to say these days are complete

- The verifier marked them untrusted on 2026-11-17 because 13 mints read
  "folded fewer trades than raw".
- Every one of the 150 "missing" trades (77 day/mint keys) is a second stored
  copy of a trade the candles already hold, left by a fork re-inclusion.
  For every key, rows in `trades FINAL` = the verifier's raw number, and
  distinct `(signature, event_index)` = the folded number.
- Counted the way the repair counts (one row per trade), all four days have
  **zero short mints** against the current candles. Measured read-only on
  production with the exact SQL of PR st#4825:

| Day | Mints compared | Short mints, old count | Short mints, one row per trade |
|---|---|---|---|
| 20260927 | 86,970 | 1 | 0 |
| 20260928 | 85,517 | 8 | 0 |
| 20260929 | 86,855 | 1 | 0 |
| 20260930 | 93,345 | 3 | 0 |

So "this day is complete and not inflated" is a true claim.

## Current state (read 2026-11-23)

| Day | Newest verdict | Formula | Source | Verdict watermark | Current watermark |
|---|---|---|---|---|---|
| 20260927 | untrusted | 192 | verifier | 22675295 | 22675295 |
| 20260928 | untrusted | 192 | verifier | 22499591 | 22499591 |
| 20260929 | untrusted | 192 | verifier | 22436089 | 22436089 |
| 20260930 | untrusted | 192 | verifier | 22661422 | 22661422 |

Also checked: no repair-queue key for these days is in a state other than
`done`; the 1m backfill ledger is `done` for all four; no mutation is pending
on `candles_1m`; the newest verifier verdict is under formula 192.

## Procedure

### Step 1. Pre-flight (read-only). Stop if any line differs.

```sql
-- expect 4 rows: trusted = 0, fv = 192, watermark_unchanged = 1
SELECT t.day, t.trusted, t.fv, t.src, t.wm AS verdict_watermark, p.wm AS current_watermark,
       t.wm = p.wm AS watermark_unchanged
FROM (SELECT day, argMax(trusted, version) trusted, argMax(formula_version, version) fv,
             argMax(source, version) src, argMax(source_watermark, version) wm
      FROM pulse.candle_day_trust
      WHERE rung = '1m' AND day BETWEEN 20260927 AND 20260930 GROUP BY day) t
LEFT JOIN (SELECT toUInt32(partition_id) day, toInt64(max(max_block_number)) wm
           FROM system.parts
           WHERE database = 'pulse' AND table = 'trades' AND active
             AND partition_id IN ('20260927','20260928','20260929','20260930')
           GROUP BY day) p ON p.day = t.day
ORDER BY t.day;

-- expect 192
SELECT argMax(formula_version, version) FROM pulse.candle_day_trust
WHERE rung = '1m' AND source = 'verifier';

-- expect 0
SELECT count() FROM (SELECT day, mint, argMax(state, ver) st FROM pulse.candle_repair_queue
                     WHERE day BETWEEN 20260927 AND 20260930 GROUP BY day, mint HAVING st != 'done');
```

If a watermark moved, a trade was inserted into that day since the audit:
re-run `evidence/short-mint-read.sh` for that day before going on.

### Step 2. The four writes (PRODUCTION, needs approval)

One statement per day. The watermark is read inside the statement, so it is
the day's value at the moment of the write.

```sql
INSERT INTO pulse.candle_day_trust
    (rung, day, trusted, formula_version, source, detail, version, source_watermark)
SELECT '1m', 20260927, 1, 192, 'operator',
       'TRE-10801 anand: complete. verifier short_mints=1 was 17 second copies of fork re-inclusions (rows FINAL 17885557 vs 17885540 folded); one row per (signature,event_index): short_mints=0 of 86970 mints. evidence: architect/fixing_old_token_fetch',
       toUInt64(toUnixTimestamp64Milli(now64(3))),
       (SELECT toInt64(max(max_block_number)) FROM system.parts
        WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '20260927');

INSERT INTO pulse.candle_day_trust
    (rung, day, trusted, formula_version, source, detail, version, source_watermark)
SELECT '1m', 20260928, 1, 192, 'operator',
       'TRE-10801 anand: complete. verifier short_mints=8 was 98 second copies of fork re-inclusions (rows FINAL 20165071 vs 20164973 folded); one row per (signature,event_index): short_mints=0 of 85517 mints. evidence: architect/fixing_old_token_fetch',
       toUInt64(toUnixTimestamp64Milli(now64(3))),
       (SELECT toInt64(max(max_block_number)) FROM system.parts
        WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '20260928');

INSERT INTO pulse.candle_day_trust
    (rung, day, trusted, formula_version, source, detail, version, source_watermark)
SELECT '1m', 20260929, 1, 192, 'operator',
       'TRE-10801 anand: complete. verifier short_mints=1 was 6 second copies of fork re-inclusions (rows FINAL 18134998 vs 18134992 folded); one row per (signature,event_index): short_mints=0 of 86855 mints. evidence: architect/fixing_old_token_fetch',
       toUInt64(toUnixTimestamp64Milli(now64(3))),
       (SELECT toInt64(max(max_block_number)) FROM system.parts
        WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '20260929');

INSERT INTO pulse.candle_day_trust
    (rung, day, trusted, formula_version, source, detail, version, source_watermark)
SELECT '1m', 20260930, 1, 192, 'operator',
       'TRE-10801 anand: complete. verifier short_mints=3 was 29 second copies of fork re-inclusions (rows FINAL 20404196 vs 20404167 folded); one row per (signature,event_index): short_mints=0 of 93345 mints. evidence: architect/fixing_old_token_fetch',
       toUInt64(toUnixTimestamp64Milli(now64(3))),
       (SELECT toInt64(max(max_block_number)) FROM system.parts
        WHERE database = 'pulse' AND table = 'trades' AND active AND partition_id = '20260930');
```

### Step 3. Verify (read-only), about 60 to 90 s after the writes

```sql
-- expect 4 rows: trusted = 1, fv = 192, src = operator, watermark_unchanged = 1  (Step 1's first query)
-- expect 0: no untrusted 1m day in the last 365
SELECT count() FROM (SELECT day, argMax(trusted, version) AS t, argMax(formula_version, version) AS fv
                     FROM pulse.candle_day_trust
                     WHERE rung = '1m' AND day >= toYYYYMMDD(today() - 365) GROUP BY day)
WHERE t = 0 OR fv != 192;
```

Then the user-visible proof, on the public API (dead test token WOTF,
last bar 28 Sep):

- `GET /terminal/2EmpacsA5czi6MKS9QKkbkoAAZdbyN5KQktcqzpEpump/candles?res=60&from=1789862400&to=1790812800`
  (20 Sep to 1 Oct). Today: 0 bars, `from` clamped to 1 Oct. Expected: bars
  for 20 to 28 Sep.
- Count mode paging back from now no longer returns `exhausted: true` at
  1 Oct for that token.

## Properties

- **Scope.** Four rows appended to `pulse.candle_day_trust`. No candle, trade,
  queue or ledger row is touched. No repair is queued and no day is re-seeded.
- **Idempotent.** The table is `ReplacingMergeTree(version)` read with
  `argMax(..., version)`. Running a statement twice adds a newer row that
  says the same thing.
- **Reversible.** To undo one day, append an untrusting row with a later
  version (same statement with `trusted = 0`).
- **Auditable.** The verifier's untrusted row of 2026-11-17 stays in the
  table; the operator row carries who, why and the counts in `detail`.
- **Will the verifier overwrite it?** No. A day with a verdict under the
  current formula, an unchanged watermark and a version newer than its seed
  is not judged again (`current_verdicts`, `next_day_to_verify`), and an
  `operator` source counts as a verdict. This holds with today's production
  build; it does not depend on PR st#4825 being deployed.

## What can undo it later

- A new insert into one of these four `trades` partitions moves the
  watermark, the verdict reads untrusted at once and the verifier judges the
  day again. With the old verifier it would go short again; with st#4825 it
  passes.
- A candle formula bump (version above 192) makes every verdict stale and
  the days are judged again when re-seeded. Same dependence on st#4825.

So the restoration is safe now, and st#4825 is what makes it durable.

## Who runs it

Run by this session on 2026-11-22 20:00 UTC after an explicit go-ahead.
