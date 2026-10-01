# Q · `terminal_marks` (future shape id `terminal_marks`)

**Opened:** 2026-10-01 · **Done:** — · **Verdict:** OPEN (catalogue verdict **BOUND**: add a bound) · **Catalogue rank:** 14 of 49 by bytes
**Evidence:** `queries/CATALOGUE.md` (SQL S1-S10, run 2026-10-01 11:44-12:30 UTC); numbers below are the UTC day 2026-09-30 unless dated otherwise.

## 1. What it is

- **Question:** Chart marks: the trades of the dev (creator), KOL and tracked wallets inside a chart window, per bucket, as aggregates (`count`, buys) and as a top-N list per bucket and kind. Six hashes = three trader-list variants × {aggregate, list}.
- **Hashes:** 296781294273466048, 15698282723967061476 (creator + lists: agg / list), 8780282388546297646, 566562728274620874 (KOL list only: agg / list; 96 % zero rows), 7791099215206535251, 4647615219723036125 (single trader)
- **Caller:** st-indexer `terminal/marks.rs:896-907` `marks_inner_sql` (`marks_query` `:2035` on the shape branch) (`solana-terminal` `origin/main` `d159c9f12`).
- **Trigger:** HTTP `GET /terminal/{mint}/marks` per chart window (2,000 s windows seen).
- **Lane / user:** interactive (priority 1) / `trenchers`.
- **First decision:** Keep; bound the read by slot.

## 2. Current state (production, 2026-09-30)

Representative normalised SQL (first ~600 characters; `…` = elided settings or expressions):

```sql
SELECT bucket_ts, kind, ts, side_is_buy, trader, sol_amount, sig FROM (SELECT intDiv(toInt64(toUnixTimestamp(toDateTime(block_time))), ?) * ? AS bucket_ts, toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, toUInt8(side = ?) AS side_is_buy, trader, sol_amount_lamports / ? AS sol_amount, signature AS sig, arrayJoin(arrayConcat(if(trader = creator, [?], emptyArrayString()), if(trader IN (?..), [?], emptyArrayString()), if(trader IN (?..), [?], emptyArrayString()))) AS kind FROM ( SELECT block_time, side, trader, sol_amount_lamports, signature, creator, event_index FROM pulse.trades WHERE mint = ? AND block_time >= fromUnixTimestamp(?) AND block_time < fromUnixTimestamp(?) AND side IN (?..) LIMIT ? BY signature, event_index )) ORDER BY sol_amount DESC, ts DESC, sig ASC LIMIT ? BY bucket_ts, kind SETTINGS …  (the aggregate variants end in `GROUP BY bucket_ts, kind` with `count()`/`count
```

| measure | value |
|---|---|
| tables | pulse.trades |
| calls/day | 9,980 |
| rows read / call | 619,659 |
| rows read / day | 6.18 G |
| bytes read / day | 749.5 GB (1.24 % of all SELECT bytes) |
| bytes read / call | 75.1 MB |
| result rows / call | 3.69 |
| rows read per row returned | 168,022 |
| calls returning no row | 75.2 % |
| p50 / p95 / p99 | 32 / 66 / 161 ms |
| kills / exceptions | 30 Code 158/307 |
| hashes active on 09-30 | 6 |

**EXPLAIN indexes = 1** (run 2026-10-01 11:50-12:25 UTC on the current part layout):

- Instance: query_id e92f8c46… (hash 296781294273466048), read 600,413 rows, 14 result rows; mint 3b5f…pump, `block_time` window 2,000 s on 09-30, `side IN ('buy','sell')`.
- Plan: MinMax 1/1,676 parts (09-30 is now one merged part), 1,444 granules → Partition 1/1 → PrimaryKey: condition true → idx_mint **1,116/1,444 granules** (9.1 M rows on today's layout vs 600 k when the window's part was small).

## 3. Best possible

- **Verdict: BOUND.** Predicate is `mint` + `block_time` only, and `block_time` is not in the slot-first key: inside the day partition nothing prunes except the bloom (EXPLAIN on the now-merged 09-30 partition: 1,116 of 1,444 granules = 9.1 M rows for a 2,000 s window; 600 k when the part was small). A slot range for the window (2,000 s ≈ 5,000 slots × ~84 rows/slot) caps it at ~420 k regardless of merges; mint-first → ~10-80 k. No slot↔time helper exists in st-indexer today (grep).
- **Expected rows/call after:** 420.0 k (today 619.7 k); expected bytes/day after ≈ 508.4 GB (rows/call × 9,980 calls × today's 121 B/row) vs 749.5 GB today.
- **Blocking unit:** Q-B1 (slot bound from a slot clock) → T#16.
- **Alternatives considered:** KEY alone: 1-3 granules/part after T#16, but until then a fully merged day partition makes the read grow to 9.1 M rows (EXPLAIN); the bound protects now.

## 4. The change

_To be written by the unit that implements the verdict (code/DDL, parity check, flag, rollback)._

## 5. Measured after (production, dated)

| Measure | Before (2026-09-30) | After | Source |
|---|---|---|---|
| calls/day | 9,980 | | S6 |
| rows/call | 619,659 | | S6 |
| GB/day | 749.5 | | S6 |
| p95 ms | 66 | | S6 |
| Code 159/day | 0 | | S6 |

## 6. Verdict

_OPEN._

## 7. Final document update

_None yet (the catalogue line in the changelog covers Stage Q)._
