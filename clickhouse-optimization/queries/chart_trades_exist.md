# Q · `chart_trades_exist` (future shape id `chart_trades_exist`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **REMOVE**: remove) · **Catalogue rank:** 32 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** After an empty MV candle read, asks raw trades whether the window has any trade at all (to tell 'no trades' from 'MV not populated').
- **Hashes:** 9136628122401711069
- **Caller:** st-indexer `terminal/candles.rs:3341` `probe_trades_exist` (`SELECT 1 FROM pulse.trades WHERE mint = ? AND block_time range LIMIT 1`) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** after every empty MV candle read (neg-cache 10 s / 4,096).
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Remove.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT ? FROM pulse.trades WHERE mint = ? AND block_time >= fromUnixTimestamp(?) AND block_time < fromUnixTimestamp(?) LIMIT ? SETTINGS …
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 6,924 |
| rows read / call | 312,383 |
| rows read / day | 2.16 G |
| bytes read / day | 114.7 GB (0.19 % of all SELECT bytes) |
| bytes read / call | 16.6 MB |
| result rows / call | 0 |
| rows read per row returned | 63,615,944 |
| calls returning no row | 99.5 % |
| p50 / p95 / p99 | 5 / 60 / 129 ms |
| kills / exceptions | 0 |
| hashes active on 09-30 | 1 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: no EXPLAIN (outside the top 25 by bytes); 6,924 calls, 312 k rows/call, 99.5 % return no row.

## 3. Best possible

- **Verdict: REMOVE.** 99.5 % of 6,924 calls return no row: the probe re-asks raw trades whether a window the exact MV says is empty has trades. The MV fold is verified exact (candles_1m == candles_1s 9,724/9,724; final doc B.4); an empty MV window is an empty window. 0 rows after.
- **Expected rows/call after:** 0 (today 312.4 k); expected bytes/day after ≈ 0.0 GB (rows/call × 6,924 calls × today's 53 B/row) vs 114.7 GB today.
- **Blocking unit:** Q-R1a (shipped with it).
- **Alternatives considered:** Keep with a longer negative cache: still a raw read for a question the MV answers.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 6,924 | | S6 |
| rows/call | 312,383 | | S6 |
| GB/day | 114.7 | | S6 |
| p95 ms | 60 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
