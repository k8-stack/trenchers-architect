# Q · `terminal_completeness` (future shape id `terminal_completeness`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **CACHE**: serve from memory) · **Catalogue rank:** 15 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** History completeness of a mint for the terminal status (`/status`, `/open`) and the WS status push: the newest `pulse.coverage` row of the mint.
- **Hashes:** 9357563112033748167
- **Caller:** st-indexer `terminal/completeness.rs:110-136` `build_coverage_sql`/`fetch_coverage` (new client per call) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** WS status push lane every 5 s, ≤ 32 open-room mints per tick (`terminal/resync.rs:108-109, :728-752`), plus `/status` and `/open` (`http_server.rs:4461`).
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Move out of ClickHouse for the hot path: the indexer is the only writer of `coverage`, so the latest row per mint can live in its memory.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT birth_slot, have_from, have_to, reached_birth FROM pulse.coverage WHERE mint = ? ORDER BY updated_at DESC LIMIT ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.coverage |
| calls/day | 228,949 |
| rows read / call | 55,390 |
| rows read / day | 12.68 G |
| bytes read / day | 696.6 GB (1.15 % of all SELECT bytes) |
| bytes read / call | 3.0 MB |
| result rows / call | 0.16 |
| rows read per row returned | 345,317 |
| calls returning no row | 84.0 % |
| p50 / p95 / p99 | 4 / 7 / 12 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id 6d95af08…, read 55,389 rows, 0 result rows; mint EtZ4…pump.
- Plan: PrimaryKey(mint) **7/8 parts, 7/309 granules** (7 × 8,192 = 57 k rows for ≤ 1 row).

## 3. Best possible

- **Verdict: CACHE.** The indexer writes `pulse.coverage` itself; the status lane re-reads its own write every 5 s (84 % of calls return no row). Serve from an in-RAM latest-coverage map → 0 ClickHouse reads; fallback after T#6: 7 parts → ≤ 3 × 512 = 1.5 k.
- **Expected rows/call after:** 0 (today 55.4 k); expected bytes/day after ≈ 0.0 GB (rows/call × 228,949 calls × today's 55 B/row) vs 696.6 GB today.
- **Blocking unit:** Q-C1 (coverage map in st-indexer RAM; owner: the coverage writer `WriterEvent::Coverage`).
- **Alternatives considered:** GRANULARITY alone: 57 k → ~1.5 k rows but still 229 k calls/day; the cache removes the calls.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 228,949 | | S6 |
| rows/call | 55,390 | | S6 |
| GB/day | 696.6 | | S6 |
| p95 ms | 7 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
