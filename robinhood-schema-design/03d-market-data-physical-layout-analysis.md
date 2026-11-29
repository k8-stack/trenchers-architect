# Phase 3d: physical layout of market data

How `pulse.trades` and the tables around it should be organised on disk, judged by measurement. This is an analysis of alternatives. It is not the new-chain schema.

Labels: **MEASURED** (production, 2026-11-23, unless a date is given), **REHEARSAL** (the team's own September test of a token-ordered trades table on the testing cluster, recorded in the code repo), **CODE**, **INFERRED**.

---

## 1. The answer in short

1. **The trade table is read in four different ways.** By token (92% of the bytes), by block range (6%), by trader (under 1% of today's bytes, but the slowest queries), and by transaction signature (under 1%). No single sort order serves all four.
2. **Sorting by token is worth about 40 to 160 times on production data, and 14 to 250 times in the team's own rehearsal.** That is measured twice, independently.
3. **Sorting is only half of the read cost. The other half is the "one block per part" floor.** A token with 165 trades still costs about 165,000 rows on the token-sorted copy, because the copy has 165 parts. This floor is the same on every table measured.
4. **The floor is set by partitioning and granule size, and the trade-off is against merge work.** Day partitions merge cheaply (5 times the inserted bytes) and read badly. Month or no partitions read well and merge 19 to 27 times the inserted bytes.
5. **A token-ordered trades table already exists in the code and is switched off in production.** It ran on the testing cluster from 2026-09-19. It made token reads 14 to 250 times cheaper, made the table 38.5% smaller, and made block-range reads 30 to 50 times more expensive.
6. **A second copy in another order is cheap to write.** The existing token-ordered 30-day copy costs 6 ms per insert. The expensive insert-time work is the candle views, not the copy.
7. **Most auxiliary tables exist because of the base table's order.** Their own migration notes say so. A few are real rollups that would still be needed.

---

## 2. How the trade table is actually read

MEASURED, all SELECTs on `pulse.trades` on 2026-11-22 (Phase 1, `evidence/phase1/trades_filter_mix.tsv`).

| Access pattern | Share of bytes | Queries | Rows read per query | Who (from Phase 2) |
|---|---:|---:|---:|---|
| By token | 85.8% | 28,203 | 3,881,709 | all-time-high seed, tape, pools tab, coverage, counters, chart fallback, AI tools |
| By token and trader | 5.9% | 2,283 | 1,767,306 | marks for a wallet, cost basis |
| By block (`slot`) range only | 6.0% | 2,857 | 1,081,489 | the indexer's ledger, gap repair, restart catch-up |
| By trader | 0.9% | 175 | 2,152,832 | KOL leaderboard, pro-trader job |
| By signature | 0.8% | 8,577 | 85,009 | wallet tracker price lookups, parity checks |
| By time or other | 0.7% | 1,307 | 895,103 | whole-day folds |

Two size facts that matter for any layout (MEASURED, `evidence/phase3/`):

| Entity | Count | Median size | Largest | Concentration |
|---|---:|---:|---:|---|
| Tokens traded in 30 days | 1,678,951 | 18 trades | 2.16 million trades | top 1,000 tokens hold 17.7% of trades |
| Traders in one day | 628,257 | 2 trades | 1.05 million trades | top 1,000 traders hold 31.1% of trades |

Half of all tokens have 18 trades or fewer in a month. So for most tokens the cost of a read is not the token's data. It is whatever minimum the table forces.

---

## 3. What sorting by token buys: two independent measurements

### 3.1 Production, 2026-11-23

Seven tokens picked by rank of 30-day trade count. Same question on both tables: a sum and a distinct count over the token's last 30 days. `EXPLAIN ESTIMATE`, plus one real run to confirm.

| Token rank | Rows the token has | Slot-sorted `trades` reads | Token-sorted `trades_marks` reads | Ratio | Token-sorted rows read per real row |
|---:|---:|---:|---:|---:|---:|
| 1 | 10,418,423 | 696,213,176 | 10,577,174 | 66 | 1.0 |
| 10 | 709,718 | 137,796,300 | 872,979 | 158 | 1.2 |
| 100 | 203,824 | 39,001,598 | 372,924 | 105 | 1.8 |
| 1,000 | 45,026 | 8,594,165 | 208,945 | 41 | 4.6 |
| 10,000 | 8,409 | 7,257,111 | 173,871 | 42 | 20.7 |
| 100,000 | 943 | 17,615,308 | 168,106 | 105 | 178 |
| 300,000 | 165 | 6,671,301 | 164,316 | 41 | 996 |

Confirmed by running it: rank 10,000 read 7,257,111 rows in 1,399 ms on `trades` and 172,092 rows in 64 ms on `trades_marks`, with the same answer.

Reading this:

- The slot-sorted table never reads under about 6.7 million rows for 30 days, however small the token. That is the bloom filter's false-positive floor.
- The token-sorted copy never reads under about 164,000 rows. That is its own floor: about 165 parts times 1,024 rows.
- An earlier version of this comparison said 1,100 times. It used `count()`, which ClickHouse answers from the index. The corrected range is 41 to 158.

### 3.2 The team's rehearsal, 2026-09-19 (REHEARSAL)

The repo holds a migration (`0092_trades_mint_ordered.sql`) and a runbook (`docs/architecture/clickhouse-trades-resort-runbook.md`). The table was re-sorted to `(mint, slot, signature, event_index)` on the testing cluster with 200.7 million rows, and real query shapes were replayed against both layouts.

| Query shape | Rows read, slot-sorted | Rows read, token-sorted | Times fewer | p95, before to after |
|---|---:|---:|---:|---|
| Coverage probe | 1.9 to 2.3 million | about 109,000 | 18 to 21 | 133 to 61 ms |
| Counters rebuild | 2.2 to 3.5 million | about 110,000 | 20 to 32 | 4,417 to 106 ms (week-old tokens) |
| All-time-high seed, old tokens | 33.5 million | 132,855 | 252 | 28,500 to 121 ms |
| Top traders | 2.1 to 2.6 million | about 109,000 | 19 to 24 | 432 to 119 ms |
| Tape, 72 hours | 333,000 to 491,000 | about 33,000 | 10 to 14 | 360 to 60 ms |
| Chart from raw trades | 217,000 to 2.9 million | 9,000 to 34,000 | 24 to 89 | 643 to 57 ms |
| Marks | 155,000 to 342,000 | about 9,000 | 19 to 36 | 230 to 54 ms |

On live traffic after the switch, with query bounds also in place, token reads fell 17 to 166 times and the deadline failures went to zero.

**What it cost in the rehearsal (REHEARSAL):**

| Reader | Before | After | Change |
|---|---:|---:|---|
| Block-range window for the ingest ledger | 223,099 rows, 99 ms | 7,348,266 rows, 2,068 ms | 33 times worse |
| Consistency count over a block window | 228,887 rows | 12,186,216 rows | 53 times worse |
| Restart catch-up over 100,000 slots | 6.65 million rows, 9.1 s | fails at the 2 GiB memory cap | broken without a fix |
| Newest block at boot | 129 rows | 202 million rows | needs a bound |
| Reads by trader | 103.1 million rows, 22.0 s | 118.5 million rows, 10.5 s | about the same rows, faster |

The team's answer to the block-range regressions was a second small table: `trades_recent`, slot-ordered, 3 days of data. It is in the code and switched off in production (`CH_TRADES_RECENT=0`, verified on the running pod).

**Size (REHEARSAL):** 32.7 GiB became 20.1 GiB, 38.5% smaller, from clustering by token plus ZSTD on `signature` and `trader`.

**State today (MEASURED on the running pod):** `CH_TRADES_MINT_ORDERED=0`. Production `pulse.trades` is still slot-sorted. The re-sort was rehearsed and never run on production.

---

## 4. The floor: one block from every part

This is the second root cause, and it is separate from the sort order.

A sparse index cannot rule a part out when the key being looked up falls inside that part's key range. So ClickHouse reads at least one granule from every part that might hold the key. The minimum read is: **parts that could hold the key, times rows per granule.**

MEASURED, the same seven tokens, on every token-keyed table. Rows read for one token, whole table unless noted:

| Table | Partition | Granule | Parts read | Rows read, smallest token | Rows read, busiest token |
|---|---|---:|---:|---:|---:|
| `trades_marks` (30 days) | day | 1,024 | about 165 | 164,316 | 10,577,174 |
| `candles_1s` (30 days) | day | 8,192 | about 145 | 1,050,425 | 1,497,412 |
| `candles_1m` | month | 1,024 | about 53 | 53,908 | 136,493 |
| `trader_pnl_daily` | month | 1,024 | about 47 | 42,423 | 463,887 |
| `holder_state` | none | 8,192 | 12 | 97,495 | 1,267,264 |
| `mint_daily` | none | 1,024 | 14 | 10,906 | 10,902 |
| `transfers` | month, plus a bloom filter on token | 2,048 | 1 to 6 | 2,048 | 2,259,884 |

Reading this:

- For a small token, every table reads its floor and nothing else. `candles_1s` costs over a million rows for a token with a handful of bars.
- `transfers` is the only table where the floor falls with the token's size. It has a bloom filter per part on the token, so parts that do not hold the token are skipped. It reads 2,048 rows for the smallest token.
- `mint_daily` shows the best case without a filter: 14 parts times 1,024.

The same floor explains the "40,000 to 320,000 rows to return one row" lookups from Phase 1 and the wallet tracker's 60,000-row floor (`03c-wallet-tracker-deep-dive.md`).

---

## 5. The trade-off: partitions and merges

Fewer, larger parts lower the floor. They also make merges rewrite more data. MEASURED over 6 days from `system.part_log`:

| Table | Layout | Inserted GB/day | Merged GB/day | Merge work per inserted byte | Floor for a small key |
|---|---|---:|---:|---:|---:|
| `pulse.trades` | slot-sorted, day partitions | 5.9 | 30.0 | 5.1 | 6.7 million rows |
| `pulse.trades_marks` | token-sorted, day partitions | 2.7 | 14.5 | 5.4 | 164,000 rows |
| `wallet_tracker.wallet_tx` | wallet-sorted, no time partition, parts capped at 16 GiB | 7.1 | 133.2 | 18.8 | 61,000 rows |
| `wallet_tracker.raw_tx` | wallet-sorted, no time partition, parts capped at 16 GiB | 22.3 | 184.2 | 8.3 | 59,000 rows |
| `pulse.transfers` | token-sorted, month partitions | 0.3 | 8.0 | 26.7 | 2,000 to 15,000 rows |
| `pulse.mint_daily` | token-sorted, no partition | 1.4 | 13.2 | 9.4 | 10,900 rows |
| `wallet_tracker.wallet_card` | wallet-sorted, no partition, 18,000 rows | 0.3 | 44.9 | 150 | 4,758 rows |

Reading this:

- **Sort order did not change merge cost.** `trades` and `trades_marks` hold the same rows in different orders with the same day partitions, and both merge about 5 times their inserted bytes.
- **Partition width did.** Day partitions merge 5 times. Month and unpartitioned tables merge 8 to 27 times, because new data keeps being merged into large old parts.
- **Many tiny inserts are the worst case.** `wallet_card` takes 65,835 inserts a day into an 18,000-row table and merges 150 times what it inserts.

So the real design variable is not "token-first or slot-first". It is how many parts a key lookup must touch, against how much merge work the server can afford. The server has 4 CPUs. Merges took 16,379 seconds of wall time on 2026-11-22, and 10,247 of those were wallet tracker tables.

---

## 6. The alternatives, each with what is known

### A. One trade table sorted by token

| | |
|---|---|
| Serves | 92% of today's read bytes |
| Read saving | 41 to 158 times (MEASURED), 14 to 250 times (REHEARSAL) |
| Storage | 38.5% smaller (REHEARSAL) |
| Insert cost | About the same. The insert sorts one block either way |
| Merge cost | Unchanged at the same partitioning (MEASURED, 5.1 against 5.4) |
| Gets worse | Block-range reads 33 to 53 times worse, and restart catch-up breaks without a fix (REHEARSAL) |
| Does not help | Reads by trader: about the same rows as today (REHEARSAL) |
| Leaves | The parts floor. A small token still reads one granule per part |

### B. Token-sorted, plus a short slot-sorted copy for the indexer

This is what the team designed (`trades_recent`, 3 days, slot-ordered).

| | |
|---|---|
| Serves | Token reads from the main table, block-range reads from the short copy |
| Extra storage | About 3 days of trades. At today's 5.9 GB a day inserted that is about 18 GB before compression gains |
| Extra insert cost | One more view per insert. The comparable existing view costs 6 ms per insert (MEASURED, section 7) |
| Risk | Two tables must agree. The rehearsal found 171 events in one day that map to two tokens, which the old key collapsed and the new key keeps (REHEARSAL) |

### C. A trader-sorted representation

Today no table is sorted by trader. Trader reads use a bloom filter that removes nothing for busy traders (MEASURED: `api_kol_day_chunk` selects 3,352 of 3,352 granules).

| | |
|---|---|
| Who needs it | KOL leaderboard (p95 78.7 s), pro-trader job (p95 50.7 s), cost basis, and the wallet tracker's price lookups |
| Volume today | Small in bytes (under 1% of `trades` reads), large in latency |
| Options | A second copy of selected columns sorted by trader; or a projection; or serve these from the wallet-sorted ledger the wallet tracker already keeps |
| Storage of a slim copy | The existing slim token-sorted copy is 53.8 GiB for 30 days with 20 columns, and 75.7% of that is the signature column |
| Known data point on projections | An October design note records a trader projection on trades as +155% bytes (OCTOBER, not re-measured). The one projection in production, `creates.p_by_creator`, is 394 MiB on a 1.95 GiB table, about 20% |
| Open question | Whether trader reads belong in market data at all, or in the wallet ledger. That is a Phase 4 decision |

### D. Fewer, larger partitions on token-keyed tables

| | |
|---|---|
| Read effect | The floor falls with the part count. `mint_daily` with 14 parts reads 10,900 rows where `trades_marks` with 165 parts reads 164,000 (MEASURED) |
| Merge effect | 8 to 27 times the inserted bytes, against 5 times for day partitions (MEASURED) |
| Retention effect | Dropping old data by partition gets coarser |
| Cold tier | Parts moved to Blob are not merged again. `trades` has 869 parts under 1,000 rows there (MEASURED, Phase 1) |

### E. Smaller granules

| | |
|---|---|
| Read effect | The floor is linear in granule size. Re-layouts from 8,192 to 256 cut `cohorts` lookups from about 41,000 rows to 3,425 (MEASURED) |
| Cost | A larger index in memory. `pulse.trades` at 8,192 has 377,000 granules. At 1,024 it would have about 3 million (INFERRED from row count) |

### F. A per-part filter on the key

| | |
|---|---|
| Evidence | `transfers` has a bloom filter on token at granularity 1 and month partitions. It reads 2,048 rows for a small token where every other table reads its full floor (MEASURED) |
| Limit | It does not help busy keys, which are in every part. On slot-sorted `trades` the same kind of filter removed 5 of 3,141 granules for a busy token (MEASURED, Phase 1) |
| Where it fits | As an addition to a token-sorted table, to skip parts that do not hold a small token. Not as a replacement for sorting |

### G. Keeping the current layout and adding more auxiliary tables

This is what has happened so far.

| | |
|---|---|
| Cost today | 15 tables fed from `trades`, 99.8 million rows a day against 25.5 million into `trades` (MEASURED, Phase 1) |
| Result | The same fact in 5 to 12 stores, with repair jobs because they disagree (`03b-data-ownership-and-duplication.md`) |

---

## 7. What a second physical copy really costs at insert time

MEASURED on 2026-11-22 from `system.query_views_log`: every insert into `trades` runs 17 views. One insert takes 1,112 ms on average.

| View | Target | Seconds per day | ms per insert | Rows written per day |
|---|---|---:|---:|---:|
| `candles_q_1s_mv` | candles per quote asset, 1 s | 4,010 | 231.1 | 866,474 |
| `candles_usd_1s_mv` | USD candles, 1 s | 1,615 | 93.1 | 6,557,742 |
| `candles_1s_mv` | SOL candles, 1 s | 1,584 | 91.3 | 6,557,742 |
| `pool_candles_1s_mv` | per-pool candles, 1 s | 910 | 52.4 | 5,989,589 |
| `mint_first_fill_mv` | first fill per token | 725 | 41.8 | 3,306,738 |
| `mint_daily_high_mv` | daily high per token | 434 | 25.0 | 2,918,083 |
| `mint_daily_mv` | daily counters | 125 | 7.2 | 2,919,278 |
| `trader_pnl_daily_mv` | per trader per token per day | 118 | 6.8 | 15,808,746 |
| `trades_marks_mv` | token-sorted copy of trades | 104 | 6.0 | 21,681,613 |
| the other 8 views | | 546 | | |
| **All views** | | **10,171** | | |
| **All `trades` inserts, total time** | | **19,378** | 1,112 | |

Reading this:

- **Copying every trade row into a second order costs 104 seconds a day.** It is the cheapest of the large views.
- **Four candle views cost 8,119 seconds a day**, 80% of all view time. The quote-asset view alone costs 231 ms per insert to write 866,000 rows a day.
- So "more physical representations" is not what makes ingestion expensive here. Aggregating views are.

---

## 8. Do the auxiliary tables compensate for the base table's order?

From each table's own migration notes (CODE, collected in `evidence/phase3/data-ownership-code-trace.md`) and the measurements above.

| Table | Why it was added, in the migration's words | Would a token-sorted base remove the reason? |
|---|---|---|
| `trades_marks` | A token-first slim copy for chart markers | Yes. It is the workaround itself |
| `mint_price_summary` | "so the lifetime ATH probe stops scanning every one of a mint's 1-second candles": 18,442 calls read 1,016 GiB in a day | Partly. The probe gets cheaper, but a token's lifetime peak is still a scan of its history. A maintained value is still needed |
| `mint_daily.high` | To stop 50-million-row reads for the all-time high | Same answer |
| `candles_1m_last_close` | A last-resort price when nothing else has one | Yes for small tokens. The last row of a token-sorted table is one seek |
| `mint_first_fill` | The executed price of the first fill | Yes. First row of the token |
| `mint_daily` counters | To avoid counting a token's lifetime of trades | Partly. Cheap for small tokens, still a scan for large ones |
| `trader_pnl_daily` | To avoid summing a token's trades per trader | No. This is a real rollup. Top Traders still reads 5.8 million rows per query from it |
| Candle tables | Bars from trades | No. Bars are a real rollup. Whether four families are needed is a separate question |
| `coverage`, `token_completeness` | Bookkeeping about history | No. Not about the base table's order |

So the honest count is: 3 to 4 tables exist purely because of the base order, 3 are needed either way but would be cheaper to maintain and verify, and the rollups for bars and per-trader sums are real.

---

## 9. What is established, and what is still open

**Established by measurement**

1. Token order makes token reads 41 to 250 times cheaper and the table about 38% smaller.
2. Token order makes block-range reads 33 to 53 times worse, so the indexer's own readers need another path.
3. Token order does nothing for trader reads.
4. The parts floor is a second, independent cost. It is set by part count and granule size.
5. Wider partitions lower the floor and multiply merge work by 2 to 5.
6. A plain second copy is cheap at insert time. Aggregating views are not.

**Open for Phase 4**

| Question | What is missing |
|---|---|
| What is the right part count and granule size for a token-sorted trade table on the new chain | A benchmark at Robinhood Chain volume: 1.23 billion transactions and 2.76 billion logs to date |
| Where trader reads should live | A decision on whether the wallet ledger or market data owns them |
| Whether one token-sorted table plus a per-part filter beats day partitions | Not tested anywhere. `transfers` suggests it, on a much smaller table |
| How many candle families are needed | Product input on which units and groupings the chart must offer |
| How merges behave with 4 CPUs under the new layout | The current server is at its limit. The rehearsal ran on 2 cores with 200 million rows |

One difference on Robinhood Chain is already known: the `pulse_evm` schema on the `robinhood` branch sorts trades by `(chain, token, block_number, tx_hash, log_index)`. So alternative A is where that design starts. The floor (sections 4 and 5) and the trader question (alternative C) are the parts it has not yet addressed.
