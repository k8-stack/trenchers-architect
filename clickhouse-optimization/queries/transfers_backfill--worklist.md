# Q · `transfers_backfill_worklist` (future shape id `transfers_backfill`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **FIX-CALLER**: a caller bug) · **Catalogue rank:** 7 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** The transfers backfill's worklist: launchpad creates inside the backfill window (`TRANSFERS_BACKFILL_FROM/TO`), paged 200 at a time in `(slot, mint)` order by a keyset cursor, `FINAL` for the latest version.
- **Hashes:** 1791188618526584210 (≤ 09-30 14:06:42), 4006092265760427333 (09-30 14:06 →)
- **Caller:** st-indexer `transfers_backfill.rs:306-322` `worklist_sql` (keyset page `(slot, mint) > (?, ?) ORDER BY slot, mint LIMIT 200`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** transfers backfill tick 10 s, ≤ 5 refills/tick (`transfers_backfill.rs:117, :140`), window `TRANSFERS_BACKFILL_FROM/TO` 2026-08-25 16:00 → 09-27 17:00 (prod manifest).
- **Lane / user:** background (priority 10) / `trenchers`.
- **First decision:** Keep the backfill (until its window is done); fix the paging.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT mint, slot, venue FROM pulse.creates FINAL WHERE block_time >= fromUnixTimestamp64Milli(toInt64(?)) AND block_time < fromUnixTimestamp64Milli(toInt64(?)) AND (slot, mint) > (toUInt64(?), ?) ORDER BY slot, mint LIMIT ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.creates FINAL |
| calls/day | 5,448 |
| rows read / call | 4,172,866 |
| rows read / day | 22.73 G |
| bytes read / day | 1,581.5 GB (2.62 % of all SELECT bytes) |
| bytes read / call | 290.3 MB |
| result rows / call | 200 |
| rows read per row returned | 20,864 |
| calls returning no row | 0.0 % |
| p50 / p95 / p99 | 682 / 1014 / 1561 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 2 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 9c581777…, read 4,201,121 rows, 200 result rows: `SELECT mint, slot, venue FROM pulse.creates FINAL WHERE block_time >= … AND block_time < … AND (slot, mint) > (441837068, '5WmM…') ORDER BY slot, mint LIMIT 200`.
- Plan: PrimaryKey(mint): condition true, **12/12 parts, 526/526 granules** (the whole table, 4.3 M rows) for every 200-row page.

## 3. Best possible

- **Verdict: FIX-CALLER.** Every 200-row page re-reads the whole table FINAL (EXPLAIN 526/526 granules, 4.2 M rows): keyset pagination on a non-key column. A pass over ~1 M creates = ~5,000 pages = 21 G rows; read once per pass = 4.2 M (≈ 840 rows/page amortised) or ≤ 2 granules/page with the `p_by_slot` projection (≤ 16 k).
- **Expected rows/call after:** 16.0 k (today 4.17 M); expected bytes/day after ≈ 6.1 GB (rows/call × 5,448 calls × today's 70 B/row) vs 1,581.5 GB today.
- **Blocking unit:** Q-F1 (page from a once-per-pass worklist or `creates.p_by_slot`).
- **Alternatives considered:** KEY via `creates.p_by_slot` (final doc C2 KEEP): page reads ≤ 2 granules. In-memory worklist per pass: one 4.2 M-row read per pass. Either is ≥ 260x cheaper per page; the in-memory list needs no DDL.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 5,448 | | S6 |
| rows/call | 4,172,866 | | S6 |
| GB/day | 1,581.5 | | S6 |
| p95 ms | 1014 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
