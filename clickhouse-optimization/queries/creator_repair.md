# Q · `creator_repair_walk` (future shape id `creator_repair`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **FIX-CALLER**: a caller bug) · **Catalogue rank:** 29 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The creator-sentinel repair walks every `token_card` mint in pages of 2,000 (DISTINCT walk), then reads the birth creator from `creates` for the page's damaged mints.
- **Hashes:** 16256084089101632651 (`SELECT DISTINCT mint FROM pulse.token_card WHERE chain = ? AND mint > ? ORDER BY mint LIMIT 2000`), 7753978572175885343 (per-page creates/token_card join)
- **Caller:** st-indexer `creator_repair.rs:494` (walk) and `:586` (page), `start_creator_sentinel_repair` (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** sentinel sweep started at boot (first page 09-30 14:06:58, 2 min after the 14:04 rollout), one 2,000-mint page every ~5 s.
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep the repair; fix the walk (and make it resumable instead of restarting at every boot).

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT DISTINCT mint FROM pulse.token_card WHERE chain = ? AND mint > ? ORDER BY mint ASC LIMIT ?   |   SELECT mint, argMin(creator, block_time) AS birth_creator FROM pulse.creates WHERE mint > ? AND mint <= ? AND mint IN (SELECT mint FROM ( SELECT mint, creator FROM pulse.token_card WHERE chain = ? AND mint > ? AND mint <= ? ORDER BY mint ASC, ver DESC LIMIT ? BY chain, mint ) WHERE creator = ?) GROUP BY mint
```

| measure | value |
|---|---|
| tables | pulse.token_card, pulse.creates |
| calls/day | 4,812 |
| rows read / call | 585,903 |
| rows read / day | 2.82 G |
| bytes read / day | 153.4 GB (0.25 % of all SELECT bytes) |
| bytes read / call | 31.9 MB |
| result rows / call | 999.51 |
| rows read per row returned | 586 |
| calls returning no row | 46.0 % |
| p50 / p95 / p99 | 40 / 388 / 869 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 2 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: instances 09-30 14:06:58 / 14:07:03 / 14:07:08 (hash 16256084089101632651): `SELECT DISTINCT mint FROM pulse.token_card WHERE chain = 'solana' AND mint > '<cursor>' ORDER BY mint ASC LIMIT 2000` read 1,772,843 / 1,772,858 / 1,772,886 rows for 2,000 rows each.
- Plan: not run (the read_rows of consecutive pages are constant at ~1.77 M = every row after the cursor, which is the DISTINCT-cannot-stop-early signature).

## 3. Best possible

- **Verdict: FIX-CALLER.** `DISTINCT … ORDER BY mint LIMIT 2000` cannot stop early: every page reads everything after the cursor (1.77 M rows for 2,000 rows). `GROUP BY mint` with `optimize_aggregation_in_order`/read-in-order, or an explicit upper bound `mint <= <cursor + 2,000th key>`, reads ~2-4 granules × 1,024 per part ≈ 4 k.
- **Expected rows/call after:** 4.0 k (today 585.9 k); expected bytes/day after ≈ 1.0 GB (rows/call × 4,812 calls × today's 54 B/row) vs 153.4 GB today.
- **Blocking unit:** Q-F1 (DISTINCT catalogue walk).
- **Alternatives considered:** Keep DISTINCT and add an upper bound `mint <= <key 2,000 rows ahead>` (needs the key, which is what the walk computes); `GROUP BY mint ORDER BY mint LIMIT 2000` with `optimize_aggregation_in_order = 1` stops after the first 2,000 groups in key order.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 4,812 | | S6 |
| rows/call | 585,903 | | S6 |
| GB/day | 153.4 | | S6 |
| p95 ms | 388 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
