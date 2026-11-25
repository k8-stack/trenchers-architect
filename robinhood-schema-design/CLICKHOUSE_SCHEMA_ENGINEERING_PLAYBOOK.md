# ClickHouse schema engineering playbook

What we learned about designing, testing and running ClickHouse schemas, from the Solana audit, the wallet tracker audit, and the design and full-history test of the Robinhood Chain schema.

| | |
|---|---|
| Written | 2026-11-24 |
| Owner | Anand |
| Brief | `06-BRIEF-clickhouse-schema-engineering-playbook.md` (verbatim, in this folder) |
| Scope | Knowledge only. This document designs nothing new and changes nothing. No production schema was changed and nothing was deployed to production at any point in the project |
| Source | Every number here was re-read from the phase documents and evidence files in this folder, not from earlier summaries. Section 21 lists the files |

**How to use it.**

| If you are | Read |
|---|---|
| Designing a new ClickHouse database | Sections 1, 6, 9, 16, 17, 19 |
| Fixing or redesigning the Solana database | Sections 1, 4, 5, 9, 18 |
| Working on the wallet tracker or a portfolio feature | Section 8, then 11 and 12 |
| Investigating an expensive query | Sections 4.5, 5, 9.4, 13 |
| Checking a number before you quote it | Section 14 and section 20 |

**The Robinhood schema is a case study.** It worked for that chain, that product and that data size. Section 6 says, for each decision, what would justify a different choice elsewhere.

---

## Table of contents

1. Executive summary
2. Evidence labels used in this document
3. History: what we investigated, in order
4. Solana database audit: what we found
5. Solana workload and root causes
6. Robinhood schema design: the reasoning
7. The nine product decisions and what each did to the schema
8. Wallet tracker deep dive
9. ClickHouse physical design
10. Product and query validation method
11. Ingestion and the write path
12. Correctness, reconciliation and failure handling
13. Benchmarking method
14. Robinhood results: the measurement reference
15. Capacity and operations
16. The decision framework: twelve questions
17. End-to-end workflow for a schema project
18. Anti-patterns and common mistakes
19. Checklists
20. Evidence gaps, unverified claims and open questions
21. Index of evidence files

---

## 1. Executive summary

### 1.1 The one-paragraph version

The Solana ClickHouse server reads 41.3 TB a day and 5.5 TB of that serves a user who is waiting. The rest is the system rebuilding state it already had, checking before it acts, and paying a fixed minimum on every key lookup. The trade table is sorted by block and read by token. For Robinhood Chain we designed from the product requirements, not from the old tables: one process reads the chain in order and writes current state together with the position it is valid for, large tables are sorted by the key they are read by, and part counts and granule sizes are chosen on purpose. Loaded with the whole chain on a test cluster, that schema holds 403.9 million trades in about 47.5 GiB and answers every user-facing read on the busiest token in under 100 ms. That result proves the read path and the historical correctness. It does not prove sustained live ingestion, deep reorganisation safety, or behaviour on the production ClickHouse version.

### 1.2 The lessons, ranked by how much they mattered

| # | Lesson | The evidence behind it | Label |
|---:|---|---|---|
| 1 | **Most read volume was not caused by the schema. It was caused by rebuilding state from history.** A schema can make a correct design possible. It cannot make the application stop re-reading | Solana: families that rebuild state read 22,010 GB a day (53% of bytes). Wallet tracker: the per-trade update succeeded for 0.5% of 4.5 million summary writes in 6 days | MEASURED |
| 2 | **Decide who owns each piece of state, and how it is corrected, before designing a table** | Solana: 13 facts in 5 to 12 stores each, disagreeing for 3.2% to 8.6% of 471 sampled tokens. Robinhood: one owner per fact, and stored token state equals a recount for 1,801,687 of 1,801,687 traded tokens | MEASURED, RECONCILED |
| 3 | **The minimum cost of a key lookup is parts times granule size.** It is separate from the sort key and it is set when the table is created | Solana: a count returning one number reads 61,105 rows, 173,928 times a day. Robinhood: a median token's newest trades read 512 rows in 1 part after closed months were merged | MEASURED |
| 4 | **Sort a table by the column its readers filter on** | Solana: 91.7% of bytes read from the block-sorted trade table were filtered by token. A token-sorted copy read 41 to 158 times fewer rows | MEASURED |
| 5 | **A read test that passes does not make a design good.** The write path, retries and merges have their own failures | Robinhood test T1: a retried insert was dropped from `trades` and counted twice in three view targets, until each target got its own de-duplication window | TESTED |
| 6 | **Measure with a query that must read rows.** A `count()` with only key filters is answered from the index and understates the read | Our own "1,100 times" claim came from this mistake. The validated range is 41 to 158 times | MEASURED (correction) |
| 7 | **Aggregating views are what make inserts expensive. A plain copy in another order is cheap** | Solana: four 1-second candle views take 8,119 of 10,171 seconds a day of view time. The token-sorted copy view takes 104 seconds a day, 6.0 ms an insert | MEASURED |
| 8 | **Do not copy a query into the new schema because it exists.** Check the requirement behind it | Robinhood: of 26 background jobs, 10 existed only to rebuild state or to work around a missing table. The 7-day window on the board counters was a performance fix, not a product rule | CODE |
| 9 | **Product decisions change the schema, and the schema should not depend on today's implementation of a feature** | Nine product decisions (section 7). Cohort labels are stored as results plus the rule that produced them, so a better detector needs no redesign | Decided by product owner |
| 10 | **Unknown is a stored value. It is never zero** | Solana: three venue types reported no reserve and stored zero. Robinhood: `liquidity_known`, `sniper_known`, `fee_known`, `ledger_ok` flags | CODE, design rule |
| 11 | **Store identifiers as bytes and give every column a codec, at creation** | Solana: signatures as text are about 605 GiB, 34% of the disk. 1,736 of 1,903 columns have no codec. Robinhood: 72.9 bytes a trade against 114.5 in the old table for the same trades | MEASURED |
| 12 | **Keep the raw input archive out of the tables that are queried** | Solana: `raw_tx` is 597 GiB, 85.6% one JSON column, one reader, 273 MB read per 1,000 rows returned | MEASURED |
| 13 | **A correction must be scoped.** A late event, a gap or a parser change must not mean "read everything again" | Wallet tracker: every refusal ends in a full pass over the wallet. 63% of page reads on one day repeated a page already read that day | MEASURED, CODE |
| 14 | **A guard implemented as a read is a workload.** ClickHouse has no conditional write | Wallet tracker: 1.77 million guard reads a day, 4,497 GB | MEASURED |
| 15 | **Estimates were wrong in both directions.** Count from the source before sizing | Tokens that get a page: estimate 0.3 to 1 million, measured 2.21 million. Bytes per trade estimate 95 to 110, measured 72.9. "Recent logs per day" from 2 sampled blocks was wrong | MEASURED against ESTIMATE |
| 16 | **The bottleneck of live ingestion was the RPC, not ClickHouse** | ClickHouse took 44 ms per 2-second window. The public RPC allowed 6.5 to 8.5 blocks a second against about 10 produced | MEASURED |
| 17 | **A backfill does not need running state for most tables** | Parallel load: about 2 hours wall clock against about 15 hours projected for the sequential replay, with equal results on the blocks compared | MEASURED, RECONCILED |

### 1.3 What worked, what failed, what is still uncertain

| Worked | Evidence |
|---|---|
| Token-first sort key with month partitions merged to one part when closed | Section 14.3 |
| State rows written by the ingesting process, carrying their position | Section 14.5 |
| Holder balances as signed changes summed by the engine | 181,137,296 rows from 1.97 billion transfers; holder counts match in 200 of 200 and 300 of 300 sampled tokens |
| No stored 1-second bars; sub-minute charts computed from token-sorted trades | 512 to 1,536 rows, 6 to 23 ms, including the busiest token |
| Insert tokens on fixed block windows for idempotent retries | Passes after the fix in section 12.3, including across a server restart |

| Failed or was corrected | Where |
|---|---|
| The "1,100 times" sort-key claim | Section 4.3 |
| The "82% repeated work" figure presented as a measurement | Section 5.5 |
| "Each wallet page is read twice" | Section 8.2 |
| De-duplication through materialized views as first designed | Section 12.3 |
| First live indexer build: 61 RPC calls per window | Section 11.6 |
| Several capacity estimates | Section 14.9 |
| A cardinality query of ours that read 145.75 GiB on production before it finished | Section 13.6 |

| Still uncertain | Why |
|---|---|
| Merge and part behaviour under days of live writes | Only hours were observed |
| Reorganisation repair at full size, and any deep reorganisation | Tested once on 28 million rows; no reorganisation has ever been recorded on the chain |
| The same schema on ClickHouse 24.8 | Every test ran on 25.3.8 |
| Liquidity for Flap, Uniswap v2, v3 and v4 markets | Validated for one Pons V2 curve only |
| 53,729 curve trades (0.16% of curve events) that could not be placed | Not investigated |
| Every wallet-tracker remedy in section 8 | None was built or tested |

---

## 2. Evidence labels used in this document

Every figure carries one of these. If a figure has no label in a table, the table's heading gives it.

| Label | Meaning | Example |
|---|---|---|
| **MEASURED** | Read by us from a running system: `system.query_log`, `system.parts`, `system.columns`, `system.part_log`, `EXPLAIN`, Prometheus counters, the chain RPC, or a query on the ft-1 test database | 61,105 rows read per call |
| **RECONCILED** | Two independent computations of the same thing were compared and agree | Token state against a recount from trades: 1,801,687 of 1,801,687 |
| **TESTED** | A behaviour was exercised on purpose and the outcome recorded, at the stated scale | Retried insert dropped in all four tables on ClickHouse 25.3.8 |
| **REHEARSAL** | Measured by the team in September 2026 on the testing cluster (200.7 million rows), read by us from their runbook, not re-run by us | Token-sorted table 38.5% smaller |
| **OCTOBER** | From the earlier ClickHouse optimization program, with its own dates. Not re-measured | Reads cut from 68.7 to about 10.5 TB a day |
| **CODE** | Read in source. VERIFIED means we re-read the source ourselves; plain CODE means a helper agent traced it | "ClickHouse has no compare-and-set" comment in `store/card_ch.rs:24` (VERIFIED) |
| **DOC** | Stated in a repo document or by the code's authors. Not checked by us | The old board read 7.7 million rows per call |
| **ESTIMATE** | Our arithmetic from other numbers. The formula is in the source file | 35 to 85 GB for three wallet-sorted copies |
| **INFERRED** | A conclusion that follows from measured facts but was not observed directly | Retry delays are shorter than the time a rate takes to settle |
| **RECOMMENDATION** | Advice. Not tested unless it says so | Everything in section 8.4 onward |
| **UNKNOWN** | We could not determine it. Section 20 lists these | Share of transactions archived for more than one wallet |

Three rules we held to, and that this document keeps:

1. An estimate never becomes a measurement by being repeated.
2. A test result is stated with its scale and its ClickHouse version.
3. When two sources disagree, both are shown with their dates. Examples: the wallet-count figures in section 8.1 and the "stores per fact" counts in section 4.10.

---

## 3. History: what we investigated, in order

### 3.1 The phases

| Phase | Dates | Question | Output | Environment |
|---|---|---|---|---|
| 1 | 2026-11-23 | What is in the Solana ClickHouse database and how is it laid out? | `01-solana-database-audit.md`, `01a` (every table and column) | Production, read-only sessions. System tables first |
| 2 | 2026-11-23 | How does the application read it? | `02-query-workload-analysis.md`, `02a` (196 query families) | Production `system.query_log`, 6 days (2026-11-17 to 11-22); code at commit `7541a10fc9` |
| 3 | 2026-11-23 | What is wrong, why, and what kind of fix does each problem need? | `03` to `03d` | Production; `EXPLAIN indexes = 1` on real statements; pod environment; deploy history |
| Wallet tracker audit | 2026-11-23 | Why does the wallet tracker read 23.8 TB a day? | `wallet-tracker/00` to `07` | Production; the tracker's own 246 Prometheus metrics; code traces |
| 4 | 2026-11-23 to 11-24 | What should the Robinhood Chain database be? | `04` and `04a` to `04k` | Robinhood branch `d45e154138`; the chain's public RPC; DDL and queries checked on the production parser without creating anything |
| 5 (start) | 2026-11-24 | Does the design hold on real data? | `05-ft1-test-results.md` | Testing cluster `staging`, namespace `ft-1`, ClickHouse 25.3.8, whole chain loaded from the Parquet archive |

### 3.2 How the work was done

| Practice | Why |
|---|---|
| Production was read-only throughout. System tables first, `EXPLAIN` before any data read | A heavy query on a 4-CPU server at its memory limit hurts users. One of ours did (section 13.6) |
| Helper agents traced the code; we re-read the source behind every claim a conclusion rests on, and marked it VERIFIED | A code trace is a claim until someone reads the line |
| Each phase re-checked the previous phase's key findings | Phase 3 found two of our own earlier figures wrong or overstated |
| The schema has one generator (`evidence/phase4/schema/build_schema.py`) that writes both the DDL and the document | The document and the DDL cannot drift |
| Every query is in one file (`evidence/phase4/queries/queries.py`) that feeds the type-checker, the document and the benchmark | Same reason |
| Product questions were asked one at a time and each answer logged with what it changed | `04k-product-decisions.md` |

### 3.3 Corrections we made to our own earlier work

These are kept because the method that found them is reusable.

| Earlier claim | Correction | How it was found |
|---|---|---|
| A token-sorted trade table reads 1,100 times fewer rows (Phase 1) | 41 to 158 times | Re-ran on 7 tokens with an aggregate that must read rows, and ran one for real: 7,257,111 rows against 172,092 |
| 82% of bytes are repeated work (Phase 2) | A classification, not a measurement. Measured floor 28.2% (byte-identical statements repeated the same day). Ceiling 96.3% of bytes in single-key families, or about 94% without one long archive walk | Two direct measurements on 2026-11-22 |
| The 19.1 TB day was the same pages read in a loop (Phase 2) | It was one long walk: 34,326 distinct cursors in 34,340 calls for the largest wallet | Extracted the cursor from all 73,248 calls |
| Each wallet page is read twice (Phase 3) | The average is two. The shape is: 73% of page statements ran once, 27% ran 2 to 6 or more times, hours apart | Grouped statements by run count |
| A wallet has rows in nearly every part (brief) | Its key range is in every part. Its rows may be in only a few. A wallet with rows in 3 parts was still read in 29 | Direct check on one small wallet |
| Finality is 14 to 16 minutes behind the head (repo design document) | 25 to 27 minutes | Three readings of the chain |
| 20 to 53 million logs a day recently (our Phase 4 estimate from 2 blocks) | About 8 to 10 million a day recently; the peak was about 70 million a day in early September | Counted from the whole archive |
| 0.3 to 1 million tokens will get a page (Phase 4 estimate) | 2,213,827 | Loaded the chain. The estimate had counted launchpad tokens only |
| A retried insert is dropped everywhere, through the views (Phase 4 hypothesis) | False as designed. True after a setting on each view target | Test T1 |
| The Pons curve reserve changes by "quote in minus fee" (comment in existing code) | It changes by quote in, minus fee, minus the fourth data field. Checked to 1 wei on one curve | Compared with the contract's own reserves |


---

## 4. Solana database audit: what we found

Source: `01-solana-database-audit.md`, `01a`, `03d-market-data-physical-layout-analysis.md`, `evidence/phase1/`, `evidence/phase3/`. All MEASURED on production between 2026-11-17 and 11-23 unless marked.

### 4.1 The server

| Fact | Value |
|---|---|
| ClickHouse version | 24.8.14.39, one node, no replication |
| CPU and memory | 4 CPUs, 24 GiB, memory at its limit |
| Disk in use | About 1,760 GiB across `pulse` (market data), `wallet_tracker` (920.6 GiB) and `wt` (older wallet ledger) |
| Columns | 1,903 in those three databases |
| New parts | About 1.08 million a day |
| Merge time | 16,379 seconds of wall time on 2026-11-22; 10,247 of them on wallet tracker tables |
| Reads | 41.3 TB and 3,648,355 queries a day; 111,481 CPU seconds a day in SELECTs |

### 4.2 `pulse.trades`: a table sorted for how data arrives

| Property | Value |
|---|---|
| Rows and size | 2.93 billion rows, 522.3 GiB |
| ORDER BY | `(slot, signature, event_index)`. A slot is Solana's block number |
| PARTITION BY | Day. 550 partitions |
| Parts | 1,828 active. 869 hold under 1,000 rows |
| Index granularity | 8,192 rows. A granule is the smallest unit ClickHouse can read |
| Skip indexes | Bloom filter on `mint` (the token), bloom filter on `trader` |
| Storage | 45.8 GiB local, 476.5 GiB on Blob. Parts on Blob are not merged again |
| Columns | 54. Only `block_time` has a codec |
| Inserts | 25.5 million rows a day in 17,362 inserts |
| Reads | 59,964 queries a day, 12.6 TB a day. 2.56 million rows read to return 1,126. p95 3.3 s, p99 15.1 s |

**How its readers actually filter** (all SELECTs on 2026-11-22):

| Filter | Queries | Share of bytes | Rows read per query | Rows returned |
|---|---:|---:|---:|---:|
| Token | 28,203 | 85.8% | 3,881,709 | 559 |
| Slot only | 2,857 | 6.0% | 1,081,489 | 10,823 |
| Token and trader | 2,283 | 5.9% | 1,767,306 | 123 |
| Trader | 175 | 0.9% | 2,152,832 | 333 |
| Signature | 8,577 | 0.8% | 85,009 | 9 |
| Time or other | 1,307 | 0.7% | 895,103 | 123 |

- 91.7% of the bytes filter by token (the first and third rows). The sort key starts with slot, so it cannot narrow them. The phase documents round this to 92%.
- Only 6.0% of bytes use the slot. Those are the indexer's own repair and ledger jobs.
- A signature is the second key column. A lookup by signature still reads 85,009 rows to return 9.
- The day partition is what narrows a read. Inside the days it must read, it reads almost everything. For the busiest token, the bloom filter on `mint` removed 5 of 3,141 granules in one day.

**The one real point in favour of the slot order:** rows arrive almost in key order, so inserts are cheap, and replaying a block rewrites the same keys. A design that sorts by token has to get replay safety another way (section 12).

**Principle.** A sort key chosen for the writer is paid for by every reader. Before choosing a key, list the readers and the column each one filters on, weighted by bytes.

### 4.3 The "1,100 times" claim and why `count()` misled us

| | |
|---|---|
| The claim (Phase 1) | A token-sorted copy reads 1,100 times fewer rows |
| How it was produced | `EXPLAIN` and a `count()` with only key-column filters on the token-sorted table |
| Why it was wrong | ClickHouse answers such a count from the primary index marks. It counts whole granules without reading them and reads only the edge granules. The plan says so: `ReadFromPreparedSource (Optimized trivial count)`. So the estimate for the token-sorted side was far too low |
| The corrected measurement | The same aggregate (a sum and a distinct count over 30 days) on both tables for 7 tokens, by `EXPLAIN ESTIMATE`, plus one real run |
| Result | 41 to 158 times |

| Token rank by 30-day trades | Rows the token has | Slot-sorted reads | Token-sorted reads | Ratio | Token-sorted rows read per real row |
|---:|---:|---:|---:|---:|---:|
| 1 | 10,418,423 | 696,213,176 | 10,577,174 | 66 | 1.0 |
| 10 | 709,718 | 137,796,300 | 872,979 | 158 | 1.2 |
| 100 | 203,824 | 39,001,598 | 372,924 | 105 | 1.8 |
| 1,000 | 45,026 | 8,594,165 | 208,945 | 41 | 4.6 |
| 10,000 | 8,409 | 7,257,111 | 173,871 | 42 | 20.7 |
| 100,000 | 943 | 17,615,308 | 168,106 | 105 | 178 |
| 300,000 | 165 | 6,671,301 | 164,316 | 41 | 996 |

The real run for rank 10,000: 7,257,111 rows in 1,399 ms on `trades`; 172,092 rows in 64 ms on the token-sorted copy; same answer.

**Rules that came out of this.**

1. To compare two layouts, use an aggregate that must read a column (`sum`, `uniq`, `max` of a non-key column). Never `count()` alone.
2. Confirm at least one `EXPLAIN ESTIMATE` figure with a real run and compare the answers.
3. Pick the test keys by rank across the whole size range. A ratio from one token is not a ratio.
4. Do not quote the old figure. The validated range is 41 to 158.

### 4.4 Token-sorted experiments: two independent measurements

**Ours, on production (above):** 41 to 158 times fewer rows.

**The team's rehearsal, 2026-09-19 (REHEARSAL).** The table was re-sorted to `(mint, slot, signature, event_index)` on the testing cluster with 200.7 million rows, and real query shapes replayed on both layouts.

| Query shape | Slot-sorted rows | Token-sorted rows | Times fewer | p95 before to after |
|---|---:|---:|---:|---|
| Coverage probe | 1.9 to 2.3 million | about 109,000 | 18 to 21 | 133 to 61 ms |
| Counters rebuild | 2.2 to 3.5 million | about 110,000 | 20 to 32 | 4,417 to 106 ms |
| All-time-high seed, old tokens | 33.5 million | 132,855 | 252 | 28,500 to 121 ms |
| Top traders | 2.1 to 2.6 million | about 109,000 | 19 to 24 | 432 to 119 ms |
| Tape, 72 hours | 333,000 to 491,000 | about 33,000 | 10 to 14 | 360 to 60 ms |
| Chart from raw trades | 217,000 to 2.9 million | 9,000 to 34,000 | 24 to 89 | 643 to 57 ms |
| Marks | 155,000 to 342,000 | about 9,000 | 19 to 36 | 230 to 54 ms |

The phase documents summarise the rehearsal as "14 to 250 times across 17 query shapes". The two measurements agree.

**What re-sorting cost in the rehearsal:**

| Reader | Before | After | Change |
|---|---:|---:|---|
| Block-range window for the ingest ledger | 223,099 rows, 99 ms | 7,348,266 rows, 2,068 ms | 33 times worse |
| Consistency count over a block window | 228,887 rows | 12,186,216 rows | 53 times worse |
| Restart catch-up over 100,000 slots | 6.65 million rows, 9.1 s | Fails at the 2 GiB memory cap | Broken without a fix |
| Newest block at boot | 129 rows | 202 million rows | Needs a bound |
| Reads by trader | 103.1 million rows, 22.0 s | 118.5 million rows, 10.5 s | About the same rows |

| Other rehearsal results | |
|---|---|
| Size | 32.7 GiB became 20.1 GiB: 38.5% smaller, from clustering by token plus ZSTD on `signature` and `trader` |
| A correctness difference | 171 events in one day map to two tokens. The old key collapsed them. The new key keeps both |
| State in production today | `CH_TRADES_MINT_ORDERED=0` and `CH_TRADES_RECENT=0`, verified on the running pod. The re-sort was designed and rehearsed and never switched on |

**Principles.**

- Changing a sort key moves cost between readers. Measure every reader, including the system's own jobs, not only the ones you want to help.
- A key change can change which rows count as duplicates. Check uniqueness under the new key.
- Token order does nothing for reads by trader. Each real access path needs its own answer.

### 4.5 Part-count amplification: the floor that sorting leaves behind

Look again at the table in 4.3. The token-sorted copy reads about 164,000 rows for a token with 165 trades. That is its floor.

**The mechanism.** A MergeTree table is a set of parts. Each part is sorted by the key and has a sparse index with one entry per granule. To find a key, ClickHouse must read at least one granule from every part whose key range includes that key. It cannot know the key is absent from a granule without reading it. So:

> **rows read >= parts whose key range includes the key x rows per granule, plus the key's own rows**

Evidence that this is structure and not a broken index (`EXPLAIN indexes = 1` on real statements, 20 families): **granules read equals parts read**.

| Lookup | Parts read | Granules read | Rows read | Rows returned |
|---|---:|---:|---:|---:|
| Wallet transaction count (`wallet_tx`) | 32 of 32 | 33 | 61,105 | 1 |
| Token completeness row | 5 | 5 | 36,644 | 0.3 |
| Coverage row | 7 | 7 | 41,072 | 0.6 |
| Token counters from the daily rollup | 12 to 14 | 12 to 16 | about 10,500 | 1 |
| Stored launch cohort (granule 256) | 13 | 15 | 4,725 | 1.4 |
| Token-sorted trades, a 165-trade token, 30 days | 168 | 168 | 164,316 | 165 |
| 1-second candles, same token | about 145 | about 145 | 1,050,425 | few |

**The floor per table, for the smallest and the busiest token:**

| Table | Partition | Granule | Parts read | Rows, smallest token | Rows, busiest token |
|---|---|---:|---:|---:|---:|
| `trades_marks` (30 days) | day | 1,024 | about 165 | 164,316 | 10,577,174 |
| `candles_1s` (30 days) | day | 8,192 | about 145 | 1,050,425 | 1,497,412 |
| `candles_1m` | month | 1,024 | about 53 | 53,908 | 136,493 |
| `trader_pnl_daily` | month | 1,024 | about 47 | 42,423 | 463,887 |
| `holder_state` | none | 8,192 | 12 | 97,495 | 1,267,264 |
| `mint_daily` | none | 1,024 | 14 | 10,906 | 10,902 |
| `transfers` | month, bloom filter on token | 2,048 | 1 to 6 | 2,048 | 2,259,884 |

- Half of all tokens have 18 trades or fewer in a month (1,678,951 tokens traded in 30 days; median 18). So for most keys the cost of a read is the floor and nothing else.
- `transfers` is the only table whose floor falls for a small key. It has a bloom filter on the token, built per granule, so parts that do not hold the token are skipped.
- That filter does not help a busy key, which is in every part.

**Why the part counts were what they were:** day partitions (30 days times about 5 parts); a 16 GiB merge cap on three wallet tracker tables; parts moved to the Blob tier before they were merged, and never merged again; default 8,192-row granules.

**Two re-layouts that prove the levers** (MEASURED against OCTOBER):

| Change | Before | After |
|---|---:|---:|
| `cohorts`: granule 8,192 to 256 | about 41,000 rows per lookup | 3,425 |
| `transfers`: day to month partitions, plus codecs and a bloom filter | 26.6 million rows per call | about 145,000 |

**Principle.** Treat part count and granule size as design inputs, chosen from the lookup pattern when the table is created. They cost a rebuild to change later. Section 9.3 has the full interaction.

### 4.6 Partition width against merge work

Fewer, larger parts lower the floor and raise merge work. `system.part_log`, 6 days:

| Table | Layout | Inserted GB/day | Merged GB/day | Merge work per inserted byte | Floor for a small key |
|---|---|---:|---:|---:|---:|
| `pulse.trades` | slot-sorted, day partitions | 5.9 | 30.0 | 5.1 | 6.7 million rows |
| `pulse.trades_marks` | token-sorted, day partitions | 2.7 | 14.5 | 5.4 | 164,000 |
| `wallet_tracker.wallet_tx` | wallet-sorted, one partition, 16 GiB cap | 7.1 | 133.2 | 18.8 | 61,000 |
| `wallet_tracker.raw_tx` | same | 22.3 | 184.2 | 8.3 | 59,000 |
| `wallet_tracker.legs` | same | 2.0 | 73.4 | 36.7 | |
| `pulse.transfers` | token-sorted, month partitions | 0.3 | 8.0 | 26.7 | 2,000 to 15,000 |
| `pulse.mint_daily` | token-sorted, no partition | 1.4 | 13.2 | 9.4 | 10,900 |
| `wallet_tracker.wallet_card` | 18,040 rows, one insert per event | 0.3 | 44.9 | 150 | 4,758 |

- **Sort order did not change merge cost.** `trades` and `trades_marks` hold the same rows in different orders with the same partitioning: 5.1 against 5.4.
- **Partition width did.** Day partitions merge about 5 times their inserted bytes. Month and unpartitioned tables merge 8 to 27 times, because new data keeps being merged into large old parts.
- **Many tiny inserts are the worst case.** 65,835 inserts a day into an 18,040-row table is 150 times.

**Principle.** The real variable is not "token first or block first". It is how many parts a key lookup touches, against how much merge work the server can afford.

### 4.7 Auxiliary tables and materialized-view write amplification

Every insert into `trades` runs 10 materialized views, and those feed 7 more: 17 views writing 15 tables (`system.query_views_log`, 2026-11-22).

| | Rows a day | Bytes written | New parts |
|---|---:|---:|---:|
| `trades` itself | 25.5 million | 5.9 GB | 17,362 |
| The 15 tables fed from it | 99.8 million | 10.4 GB | 287,076 |

So each trade row causes 3.9 more rows elsewhere, before any merge. One insert into `trades` takes 1,112 ms on average, and views are 10,171 of the 19,378 seconds a day.

| View | Seconds a day | ms per insert | Rows written a day |
|---|---:|---:|---:|
| Candles per quote asset, 1 second | 4,010 | 231.1 | 866,474 |
| USD candles, 1 second | 1,615 | 93.1 | 6,557,742 |
| SOL candles, 1 second | 1,584 | 91.3 | 6,557,742 |
| Per-pool candles, 1 second | 910 | 52.4 | 5,989,589 |
| First fill per token | 725 | 41.8 | 3,306,738 |
| Daily high per token | 434 | 25.0 | 2,918,083 |
| Daily counters | 125 | 7.2 | 2,919,278 |
| Per trader per token per day | 118 | 6.8 | 15,808,746 |
| Token-sorted copy of trades | 104 | 6.0 | 21,681,613 |
| The other 8 views | 546 | | |

- The four 1-second candle views are 8,119 seconds a day, 80% of view time.
- Copying every trade into a second sort order is the cheapest large view: 104 seconds a day for 21.7 million rows.
- Cost per insert does not follow rows written. The most expensive view writes the fewest rows.

**Why each auxiliary table existed** (from each table's own migration notes, CODE):

| Table | Reason given | Would a token-sorted base remove the reason? |
|---|---|---|
| `trades_marks` | A token-first slim copy for chart markers | Yes. It is the workaround itself |
| `mint_price_summary` | "so the lifetime ATH probe stops scanning every one of a mint's 1-second candles": 18,442 calls read 1,016 GiB in a day | Partly. A token's lifetime peak is still a scan of its history |
| `candles_1m_last_close` | A last-resort price | Yes for small tokens |
| `mint_first_fill` | Price of the first fill | Yes. First row of the token |
| `mint_daily` counters | Avoid counting a token's lifetime of trades | Partly. Still a scan for large tokens |
| `trader_pnl_daily` | Avoid summing a token's trades per trader | No. A real rollup |
| Candle tables | Bars from trades | No. A real rollup. Whether four families are needed is separate |

Count: 3 to 4 tables exist purely because of the base order, 3 are needed either way, and the rollups for bars and per-trader sums are real.

**Principles.**

- An auxiliary table added to avoid an expensive read is a symptom. Fix the read first, then see which tables still have a reason.
- "Fewer tables" is not the goal. Rollups are real. The goal is that each table has one writer, one rule, and a reader that needs it.
- Budget views by their measured cost per insert, and distinguish plain copies from aggregations.

### 4.8 Identifiers, types and codecs

| Finding | Number |
|---|---:|
| Columns with no codec (server default LZ4) | 1,736 of 1,903 |
| `String` columns | 284 |
| `FixedString` columns | 1 |
| `Nullable` columns | 8 |
| `LowCardinality` columns | 232 |
| `Enum8` columns | 18 |

**Signatures and addresses as text.** A Solana signature is 64 random bytes written as 88 base58 characters. An address is 32 bytes written as 44. Random text does not compress.

| Table | Column | Size | Share of the table | Ratio |
|---|---|---:|---:|---:|
| `pulse.trades` | `signature` | 238.6 GiB | 45.8% | 1.0 |
| `wallet_tracker.wallet_tx` | `signature` | 132.8 GiB | 68.9% | 1.0 |
| `pulse.trades` | `trader` | 93.0 GiB | 17.9% | 1.3 |
| `wallet_tracker.raw_tx` | `signature` | 77.6 GiB | 13.0% | 1.0 |
| `wallet_tracker.legs` | `signature` | 59.1 GiB | 55.1% | 1.2 |
| `pulse.trades_marks` | `signature` | 40.6 GiB | 75.7% | 1.4 |
| `pulse.holder_state` | `owner` | 20.1 GiB | 76.8% | 1.0 |

- Signatures alone are about 605 GiB, about 34% of 1,760 GiB.
- The same signature is stored in `trades`, `trades_marks`, `transfers` and three wallet tracker tables.
- As raw bytes a signature is 64 against 88: 27% smaller by arithmetic (ESTIMATE; not built).

**Where codecs were added, they worked:**

| Column | Without codec | Ratio | With codec | Ratio |
|---|---|---:|---|---:|
| `slot` | `transfers_v2` | 7.2 | `transfers` (Delta, ZSTD) | 26.1 |
| trader or owner | `trades` | 1.3 | `trades_marks` (ZSTD 3) | 3.9 |
| `mint` | `trades` (slot-sorted) | 5.7 | `trades_marks` (ZSTD 1, token-sorted) | 219.8 |
| trade counts | `candles_1s` | 5.2 | `candles_1m` (T64, ZSTD) | 14.5 |
| `amount_raw` | `transfers_v2` | 1.7 | `transfers` (T64, ZSTD) | 2.4 |

The `mint` row shows that **sort order is the strongest codec**. Sorted by token, the token column is one value for long runs: 219.8 against 5.7.

**Other type findings.**

| Finding | Evidence |
|---|---|
| Integers wider than any value | Wallet tracker: 32 columns are 128-bit and only ever hold 64-bit values. 49.5 GiB compressed, 311 GiB uncompressed. 0 of 5.8 million and 0 of 3.5 million sampled values exceed 64 bits |
| Aggregate states are heavy | In `candles_1s`, `open` and `close` are `argMin`/`argMax` states. They are 45% of the table and compress 1.4 times |
| Text arrays | `cohorts.bundlers` and `cohorts.insiders` are arrays of address text: 89% of that table |
| Signatures inside a rollup | `mint_daily.first_sig` and `last_sig` are 64% of that table |
| Time precision not used | `block_time` is millisecond type and always holds whole seconds: 0 of 5.8 million rows have a millisecond part |

**Principle.** Types, codecs and identifier encoding are nearly free when a table is created and need a rebuild later. Check value ranges before choosing a width. Section 9.5 and 9.6.

### 4.9 One-row-per-token lookups

Ten tables hold one row, or a few, per token. A token page reads several and joins them in the application.

| Table | Rows | Granule | Queries a day | Rows read per query | Rows returned |
|---|---:|---:|---:|---:|---:|
| `creates` | 6.8 M | 8,192 | 31,735 | 318,269 | 1,693 |
| `graduations` | 0.5 M | 8,192 | 22,792 | 215,200 | 834 |
| `mint_daily` | 18.4 M | 1,024 | 153,887 | 62,993 | 122 |
| `mint_price_summary` | 5.0 M | 256 | 125,383 | 43,591 | 4.9 |
| `coverage` | 3.8 M | 8,192 | 45,800 | 41,674 | 0.9 |
| `token_card` | 6.5 M | 1,024 | 133,047 | 41,289 | 342 |
| `token_completeness` | 5.2 M | 8,192 | 29,208 | 36,671 | 0.3 |
| `holder_book_meta` | 4.0 M | 8,192 | 17,959 | 51,450 | 0.6 |
| `cohorts` | 8.2 M | 256 | 41,598 | 3,425 | 1.4 |
| `pools` | 3.8 M | 8,192 | 2,139 | 8,051,339 | 1,096 |

- These are averages per query family, and some families fetch many tokens per call. The floor per single key is in section 4.5.
- `pools` takes 4.85 million rows a day into a 3.8-million-row table, so a reader sees more than one whole copy of the table. A read scans 8 million rows.
- `wallet_card` has about 18,000 rows and is read 1.77 million times a day for 4.5 TB.

**Principles.**

- A state table with one row per key needs small granules (256) and few parts.
- A table rewritten faster than it merges is read as several copies of itself.
- Ten single-fact tables per key mean ten lookups per screen. One state row per key means one.

### 4.10 Duplicated facts and inconsistent values

Source: `03b-data-ownership-and-duplication.md`, with a code trace of every writer.

| Fact | Stores (Phase 3, all stores) | Stores (Phase 2, places read from) | Owner a user is served from today |
|---|---:|---:|---|
| Latest price, last trade time | 9 | 5 | Memory card for a loaded token |
| All-time high | 7 | 6 | Memory, a maximum that only rises |
| Token creator | 11 | 5 | `creates` for the birth; the card for serving |
| Name and symbol | 7 | 3 | Memory when loaded; `token_card` when not |
| Volume, trade counts, fees | 8 | 5 | Memory |
| First trade, token birth | 10 | 8 | `creates` or the card |
| Holder count, balances | 8 | 6 | The in-memory holder ledger |
| Wallet summary | 12 or more | 4 | `wallet_tracker.wallet_card` |
| SOL/USD per minute | 9 | 2 | Postgres for history |

The two counts differ because Phase 2 counted the ClickHouse places a fact is read from, and Phase 3 counted every store including memory, Redis and Postgres. Both are stated; neither is wrong.

**The copies disagree.** Sample: every token that traded on 2026-11-22 whose hash falls in a 1-in-200 bucket: 471 tokens.

| Comparison | Compared | Disagree | Share |
|---|---:|---:|---:|
| Creator: `token_card` against `creates` | 443 | 15 | 3.4% |
| Creator in `token_card` is empty | 471 | 25 | 5.3% |
| Name: `token_card` against `creates` | 443 | 38 | 8.6% |
| All-time high: `mint_price_summary` against `mint_daily` (more than 0.1% apart) | 470 | 15 | 3.2% |
| All-time high: `candles_1m_day_high` against `mint_daily` | 470 | 0 | 0% |
| Last trade time, two stores (more than 60 s apart) | about 470 | 29 | 6.2% |

Limits of this sample: small, one day, active tokens only. It shows disagreement is real and common. It is not a rate for the whole database. A name difference is not always an error (a later enriched name against the name at birth).

**Why they disagree** (CODE):

| Cause | Example |
|---|---|
| Different rules per store, not lost writes | The creator has three derivations: earliest row, latest row, the card's value |
| A maximum cannot come down | One bad bar raised a token's all-time high for good: shown at 21 to 35 SOL against a true 0.0012 |
| A sum counts a repeated insert twice | Daily counters |
| "Latest row wins" lets a later, lesser event replace the real one | A repeated no-op migration event replaced the real graduation row for 523 tokens in 7 days |
| Zero used for "not reported" | Three venue types report no reserve and store zero. One case: 187.6 SOL shown against 511 lamports in the vault |
| Repair jobs exist and are switched off | `ST_ATH_AUTO_REPAIR=0`, `CREATOR_SENTINEL_REPAIR=0`, `HOLDER_HYDRATE=0`, verified on the running pod |

**What the copies cost in reads:** reconciling all-time-high stores reads 7,888 GB a day; a read of the stored card before every card write costs 265 GB a day; verify jobs 1,167 GB a day.

**Three groups of duplicates:**

| Group | Verdict |
|---|---|
| Copies added because reading trades by token was too expensive (latest price, all-time high, first trade, lifetime counts) | The reason weakens with a readable base table. It does not vanish for large tokens |
| Copies that answer a different question (bars per unit, the Holders tab book, per-trader sums) | Not duplication |
| Copies from pipelines that grew separately (identity in three stores, SOL/USD in four series, three wallet ledger generations, three creator definitions) | No latency or availability reason found. These disagree the most |

**Principles.**

- One owner and one rule per fact. A second copy is the same rows in another order or an aggregate of them, filled from the same insert.
- Running state must be correctable in both directions. A plain maximum or a plain sum is not.
- In 9 of 13 facts the live owner was the indexer's memory and ClickHouse was a second copy. **Decide the owner before the table.**

### 4.11 Large payloads inside tables that are read often

| Table | Column | Size per row | Effect |
|---|---|---:|---|
| `wallet_card` | Two JSON columns | about 2.3 KB | 6.63 MB read to return 0.2 rows, 634,324 times a day |
| `pos_state` | `report` JSON (15.5 of the table's 19.5 GiB) | about 3.4 KB | about 130 MB read to return 2.6 rows |
| `raw_tx` | `body` JSON (511.1 of 597.1 GiB, 85.6%) | about 4.6 KB | 273 MB per page of 1,000 rows |

- A granule of 8,192 rows of 3.4 KB JSON is about 28 MB. A point lookup reads whole granules.
- Two measured fixes show the direction: a key-only existence check reads 0.26 MB where the full head read took 6.63 MB (25 times), and splitting one statement into "keys first, then JSON for the rows needed" took `card_positions` from 19.8 to 2.2 GB an hour.

**Principle.** The floor is rows. Its price is bytes per row. Keep small, often-checked fields apart from large payloads, or at least read them in two steps.

### 4.12 Old tables and safe deprecation

| Item | Size | Evidence |
|---|---:|---|
| `transfers_v2` (old day-partitioned copy) | 50.9 GiB | No inserts and no reads in 6 days |
| `candles_1m_prev_day8192` | 7.5 GiB | Same |
| Two `_prev_g8192` copies | 0.8 GiB | Same |
| 12 empty objects in `wt`, 2 empty tables in `wallet_tracker` | 0 | Two of the empty tables are still queried (4 and 1,116 times a day) |

About 59 GiB looked safe to drop. **We did not drop anything.**

**How to deprecate a table safely** (RECOMMENDATION; the first four steps are what we did, the rest is the procedure we would follow):

1. Check `system.part_log` for inserts and `system.query_log` for reads over a window longer than any weekly or monthly job.
2. Search the code for the name, including views that write to it and views that read from it.
3. Check the flags on the running pods. A reader can be behind a flag that is off today.
4. Check for a materialized view that depends on it.
5. Rename or detach first and wait a full cycle, so the change is reversible.
6. Only then drop. Record the size freed and the date.

A table left over from a re-layout is a real cost: it is disk on a server whose merges need free space.

---

## 5. Solana workload and root causes

Source: `02-query-workload-analysis.md`, `02a` (all 196 families), `03-root-cause-analysis.md`, `03a`. MEASURED from `system.query_log`, 2026-11-17 to 11-22, per day, unless marked.

### 5.1 Who reads, and how much

| Lane | What it is | Families | Queries | TB read | Share of bytes | CPU seconds | Share of CPU |
|---|---|---:|---:|---:|---:|---:|---:|
| Wallet tracker | Its three services | 44 | 2,584,914 | 23.8 | 58% | 73,520 | 66% |
| Background | The indexer's and API's own jobs: repair, backfill, verify, seed | 68 | 692,321 | 11.6 | 28% | 27,766 | 25% |
| Interactive | A user is waiting | 34 | 367,155 | 5.5 | 13% | 9,328 | 8% |
| AI, writer, ops, untagged | | 50 | 3,965 | 0.4 | 1% | 867 | 1% |
| **Total** | | **196** | **3,648,355** | **41.3** | | **111,481** | |

| Database user | Who | Queries | TB read | p95 |
|---|---|---:|---:|---:|
| `wt_walker` | Wallet tracker history walker | 771,942 | 18.26 | 1,088 ms |
| `trenchers` | Indexer and API, all lanes | 1,199,078 | 17.37 | 142 ms |
| `wt_live` | Wallet tracker writer | 1,826,943 | 5.14 | 26 ms |
| `wt_api` | Wallet tracker user requests | 20,766 | 0.44 | 290 ms |

- **Concentration:** the top 5 families read 65% of the bytes, the top 10 read 79%, the top 20 read 88%, the top 40 read 97%.
- **Concurrency** (2026-11-22, from total query time): about 2.5 wallet tracker queries running at all times, 0.6 background, 0.08 interactive, on 4 CPUs.
- **53 families read `pulse.trades`**, 14.9 TB a day, almost all by token or trader.
- **Joins:** 6 SQL joins in the whole workload, none user-facing. The application joins: one query's result becomes the next query's `IN` list.

**The heaviest families:**

| # | Family | Lane | Queries | GB read | Rows read per query | Rows returned | Cause |
|---:|---|---|---:|---:|---:|---:|---|
| 1 | `wt:raw_tx_wallet` | wallet tracker | 33,632 | 9,192 | 57,066 | 998 | re-parse, wide column |
| 2 | `ath_seed` | background | 164,509 | 7,666 | 804,840 | 60 | sort key, rebuild |
| 3 | `wt:card_heads` | wallet tracker | 634,324 | 4,207 | 3,820 | 0.2 | guard read, wide column |
| 4 | `wt:fold_wallet_tx_page` | wallet tracker | 137,903 | 3,433 | 69,266 | 5,772 | rebuild, floor |
| 5 | `wt:fold_legs_page` | wallet tracker | 137,893 | 2,516 | 53,996 | 4,822 | rebuild, floor |
| 6 | `terminal_pools` | interactive | 1,242 | 2,035 | 9,843,545 | 6.7 | sort key |
| 7 | `wt:version_probe` | wallet tracker | 20,822 | 1,291 | 974,498 | 1 | probe |
| 8 | `top_traders_rollup` | interactive | 948 | 1,049 | 5,772,271 | 21,801 | as large as the question |
| 9 | `tape_page` | interactive | 2,896 | 753 | 1,591,227 | 138 | sort key |
| 10 | `wt:fold_page_tx_rows` | wallet tracker | 173,928 | 624 | 61,105 | 1 | count before read, floor |

Slowest by p95: `api_kol_day_chunk` 78.7 s, `pro_trader` 50.7 s (both read trades by trader; the trader bloom filter selected 3,352 of 3,352 granules).

**Principle.** Rank by bytes, by CPU, by p95 and by failures separately. The lists differ. The slowest queries here were under 1% of bytes.

### 5.2 Warm and cold token pages

| Request | Queries to ClickHouse | Tables |
|---|---|---|
| Token page, token loaded in memory | 0 | none |
| Token page, token not in memory ("cold") | 11 to 13, six in parallel | up to 11 tables |
| Trade tape, first page, loaded token | 0 | none |
| Boards, discover, trending, rankings | 0 on the request path (traced to the bottom in Phase 3) | none |

Two things follow.

1. A warm page costing nothing does not mean the feature is free. The boards depend on background jobs (window backfill, counters base, all-time-high seed, cohorts) that sit in the 11.6 TB background lane.
2. Because warm requests never touch ClickHouse, disagreements between stores (section 4.10) show only on cold paths and after a restart (INFERRED). That hides them.

**Principle.** Trace a feature's cost to the job that keeps its data right, not only to its request.

### 5.3 Why each read is as large as it is

"Amplification" is rows read divided by rows returned. Classes assigned to every family in Phase 3 (`evidence/phase3/family_root_causes.py`). A family can carry several classes, so shares add to more than 100%. **The assignment is our reading of the SQL and the code. The byte totals are measured.**

| Class | GB/day carrying it | Share | Meaning here |
|---|---:|---:|---|
| P: physical organization | 31,396 | 76% | Sort order does not match the filter, or the read pays the parts floor |
| A: application architecture | 22,010 | 53% | State rebuilt from history; guards done by reading |
| D: duplicate processing | 17,449 | 42% | The same check or read done again |
| L: data lifecycle | 9,192 | 22% | The raw archive re-read on each parser change |
| S: schema | 4,854 | 12% | Wide columns in hot rows; one fact in several tables |
| Q: query | 2,291 | 6% | The statement asks for more than it needs |
| Inherent | 1,745 | 4% | The read is as large as the question |

| Where the problem sits | Families | GB/day | Share |
|---|---:|---:|---:|
| Both ClickHouse layout and application | 18 | 24,928 | 60.3% |
| The application | 23 | 11,333 | 27.4% |
| The ClickHouse layout | 17 | 3,854 | 9.3% |
| Neither (inherent) | 5 | 697 | 1.7% |

"Both" is the largest group: the application asks too often **and** each ask costs too much.

**What drives CPU:** `FINAL` over many parts (173 ms per wallet page), decompressing wide columns (361 ms per archive page), and call count for cheap statements (1.13 million existence checks a day at 3 ms).

### 5.4 The four root causes

Each has: what happens, why it was built that way, how we found it, the evidence, and the principle.

#### Root cause 1: state is rebuilt from history

| | |
|---|---|
| What happens | A value that depends on history (a wallet's cost basis, a token's lifetime counters, its all-time high) is kept as running state. The live path updates it. Anything the live path did not see makes the state suspect, and the response is a full recompute from the first row |
| Why it was built this way | Correctness. Cost basis depends on order, so an inserted past trade changes later results. The code chose "detect and rebuild" over "patch", because a wrong patch is silent |
| How we found it | Query families whose rows read did not shrink with the size of the change; then the code path behind each; then the tracker's own outcome counters |
| Evidence | The per-trade path skips every row that is not from the live stream (VERIFIED, `events/task.rs:564-566`). Every refusal ends in a rebuild from the first transaction (CODE). The all-time high is seeded from a token's whole history at the end of every counter rebuild (VERIFIED). A restart runs 16 passes over the daily rollup. Production deployed 10 times in 5 days, and each deploy drops in-memory state |
| Size | 22,010 GB a day in families tagged A |
| Precedent for the fix | OCTOBER: keeping exact state cut `counters_rebuild` from 25.39 to 1.19 TB a day and `exec_fee` from 7.75 TB to 0 |
| **Principle** | **Store state with the position it is valid for, and give every kind of correction a bounded replay. "Detect and rebuild from zero" is a design, and it is the most expensive one** |

#### Root cause 2: part-count amplification during lookups

| | |
|---|---|
| What happens | Section 4.5: one granule from every part whose key range includes the key |
| Why | Day partitions, a 16 GiB merge cap, an unmerged cold tier, default granules |
| How we found it | "Rows read" for one-row lookups clustered at a few values per table. `EXPLAIN indexes = 1` then showed granules equal to parts |
| Evidence | Section 4.5 tables |
| Size | 76% of bytes together with root cause 3 |
| **Principle** | **rows read = parts x granule + own rows. Choose the two factors from the lookup pattern at creation. Wide columns set the price of each row** |

#### Root cause 3: sorting-key mismatch

| | |
|---|---|
| What happens | Section 4.2: the trade table is sorted by block and 91.7% of its read bytes filter by token |
| Why it stayed | A token-ordered table was designed and rehearsed, and is off in production, because block-range readers got 33 to 53 times worse and their helper table is also off |
| What grew around it | 15 tables fed by views, at least four of them named by their own notes as workarounds |
| Evidence | 53 families, 14.9 TB a day. Bloom filters remove nothing for busy keys: `terminal_pools` 3,275 of 3,275 granules, `chart_trades_exist` 1,802 of 1,802 |
| Size | 36% of bytes |
| **Principle** | **A skip index is not a sort order. Sort facts by the key they are read by, and give each other real access path its own representation, sized by measurement** |

#### Root cause 4: repeated processing and unnecessary reads

| Pattern | Calls/day | GB/day | Basis |
|---|---:|---:|---|
| Summary head read before every summary write | 1,765,864 | 4,497 | VERIFIED |
| Count before each wallet read | 347,843 | 1,108 | VERIFIED |
| Whole-wallet scan to ask "did anything change" | 20,822 | 1,291 | VERIFIED |
| Stored token card read before every card write | 89,517 | 265 | CODE |
| "Any trade in this window?" after every empty candle read | 32,362 | 255 | VERIFIED |
| Two families, same SQL, same table | 151,093 | 98 | CODE |
| Daily parity check: 5 statements run 283 times | 283 | 1,120 on 11-22 | MEASURED |

Three reasons recur in the code:

1. **No conditional write.** ClickHouse has no compare-and-set, so a guard has to read first.
2. **Memory guards.** Whole-wallet reads of 3 to 4 GiB once killed 2 GiB pods, so the code counts before it reads.
3. **No shared "has this changed" signal.** Each consumer probes for itself.

| | |
|---|---|
| Size | 17,449 GB a day in families tagged D |
| **Principle** | **Every guard is a query with a frequency. Before adding one, ask what it protects, how often it runs, and whether the process already knows the answer** |

**Two smaller causes:** the raw archive and its lifecycle (22% of bytes, in bursts; section 8.2), and wide columns in hot rows (12%; section 4.11).

**How the causes multiply** (all MEASURED):

| Case | Causes | Result |
|---|---|---|
| A wallet's transaction count, which the summary already stores | Asked 173,928 times a day (4) x 61,105 rows each (2) | 624 GB a day |
| A token's all-time high | Recomputed from history after every counter rebuild (1) x the token is not in the sort key: one statement selects 242 parts and 4,015 granules (3) | 7,666 GB a day |
| One page of the raw archive | Re-read after each parser change (lifecycle) x 59 parts (2) x 4.6 KB per row (wide column) | 273 MB per page, 9,192 GB a day |

Fixing one cause in each case helps. Fixing two changes the order of magnitude.

### 5.5 Repeated work against repeated reads

Phase 2 said "82% of the bytes are repeated work". That was a classification of families by reading their SQL. Phase 3 measured it two ways on 2026-11-22 (49.1 TB read that day):

| Measure | What it counts | Result | What it is |
|---|---|---:|---|
| Exact repeat | Bytes read by a statement whose exact text had already run that day | 13,867 GB, 28.2% | A floor. It misses repeats where a timestamp or a list changes |
| Same-key repeat | In families keyed by one wallet or token: bytes read by any call after the first for that key that day | 43,395 of 45,040 GB, 96.3% | A ceiling. It counts paging through a large wallet as a repeat, which it is not |
| Same-key repeat without the 19.1 TB archive walk | | 24,295 of 25,940 GB, about 94% | A tighter ceiling |

Exact repeats by lane: wallet tracker 29%, background 23%, **interactive 47%**. Nearly half of the user-facing bytes are the identical statement run again the same day.

**The distinction that matters:**

| | Repeated read | Repeated work |
|---|---|---|
| Definition | The same rows are read again | The same answer is computed again when nothing changed |
| Example that is fine | Paging through a 34-million-row wallet: every page is new rows | |
| Example that is waste | | A count that returns the number the summary already stores |
| How to tell | Compare cursors or key ranges | Compare the answer, or check whether the input changed between calls |

So the honest statement is: at least 28% and at most about 94% of the bytes are repeated work. **Quote the range, with the two definitions, never a single figure.**

### 5.6 The method that kept the measurements honest

| Practice | What it prevents | Where it bit us |
|---|---|---|
| Group queries into families by a stable name (a comment tag on the statement), then measure per family: calls, rows read, rows returned, bytes, CPU, memory, p50/p95/p99, failures, parts and granules | Chasing single slow queries | |
| Attribute by database user as well as by family | "The wallet tracker" hid three services with different behaviour | 0.44 of 23.8 TB was a user |
| Always record rows returned beside rows read | A big read that returns a big answer is honest | `top_traders_rollup` is 1,049 GB a day and inherent |
| Use `EXPLAIN indexes = 1` on the real statement to get parts and granules | Guessing at the cause | |
| Use an aggregate that must read rows; confirm one estimate with a real run | The 1,100 times error | Section 4.3 |
| Separate what is measured (bytes) from what is judged (the cause label) | Presenting a classification as a measurement | The 82% figure |
| Measure a claim two ways when it will drive a decision | A floor and a ceiling are more useful than one soft number | Section 5.5 |
| Map the code commit you read to the build that produced the measurements | Describing one build and measuring another | 10 deploys in 5 days; the traced commit went live after the measured window |
| Treat every number as a snapshot | One code change moved a query from 2.17 million to about 100,000 calls a day | 2026-11-18 |
| Read flags from the running pods, not from the manifest | A path can be built and switched off | `CH_TRADES_MINT_ORDERED=0` |
| On a billion-row table, read one part (`WHERE _part = '...'`) and run `EXPLAIN ESTIMATE` first | A heavy audit query | Section 13.6 |
| Addressable bytes are an upper bound and overlap. Never add them | Promising a total saving | `03a` |

### 5.7 The opportunity ranking (context for a Solana redesign)

From `03a-optimization-opportunity-matrix.md`. Addressable figures overlap and must not be added. None is a forecast.

| Rank | Opportunity | Addressable GB/day | Evidence for the size of the gain | Type |
|---:|---|---:|---|---|
| 1 | State that updates from a checkpoint | 16,900 | OCTOBER precedent | Architectural |
| 2 | Trades readable by token | 14,900 | 41 to 158 times (MEASURED), 14 to 250 (REHEARSAL) | Architectural, already built and off |
| 3 | Separate the raw archive from queried data | 9,200 | Strong on cause, none on a remedy | Architectural |
| 4 | Large blobs out of often-read rows | 4,400 | 25 times on one case | Both |
| 5 | Guard a write without a full read | 4,800 | The 11-18 change cut the full read 20 times | Quick win, then architectural |
| 6 | A cheap "has anything changed" | 3,200 | The data is stored and unused | Quick win |
| 7 | Stop repeating the same page read | up to 3,500 | Measured; trigger not ranked | Quick win |
| 8 | Part count and granule size for key lookups | 2,400 directly; multiplies 1 and 2 | 12 times and about 180 times on two re-layouts | Both |
| 9 to 15 | Per-token facts in one place; very large keys as their own case; candle families; bytes for identifiers; one identity store; a path for trader reads; fewer, larger inserts into small state tables | | See `03a` | |

What the ranking does not say: that application problems can be designed away in the schema. Items 1, 5, 6 and 7 are application behaviour.


---

## 6. Robinhood schema design: the reasoning

Source: `04-architecture-overview.md`, `04a` to `04k`, `05-ft1-test-results.md`, `evidence/phase4/`. Robinhood Chain is an EVM chain (chain id 4663) producing about 10 blocks a second.

Read this section as a worked example of the method. Each decision ends with what would justify choosing differently.

### 6.1 Why we started from requirements and not from the old schema

The existing Robinhood lane had a database (`pulse_evm`) and two running programs. We did not carry over any table or column because it existed.

| Reason | Evidence | Label |
|---|---|---|
| The existing code had the same disease as Solana, earlier | The board was one statement over 7 days of every token's trades, every token, and every stored holder row. Its authors measured 7.7 million rows per call and 10-second timeouts, and wrote that the fix is "per-token aggregates maintained at insert time". It was not built | DOC, CODE |
| Two overlapping schema sets existed, one of them never applied | The "Hood v2" tables are created by no deploy script and written by no code | VERIFIED |
| Tables encoded workarounds, not requirements | A holder snapshot table existed because balances were not stored; a "wanted tokens" loop existed because the ledger could not cover every token | CODE |
| A schema is cheap to change before the first row is loaded | The chain history (141.97 GB of Parquet) was in Blob storage and not yet loaded | DOC |

### 6.2 How we inspected the existing backend and indexer

| Step | What it produced |
|---|---|
| Line-by-line audit of the indexer | `evidence/phase4/robinhood-indexer-code-audit.md` (938 lines): every decoder, every writer, every boot read |
| Every API route with its SQL, and every frontend caller | `evidence/phase4/robinhood-api-and-product-audit.md` (1,492 lines) |
| Chain facts measured on the public RPC | `evidence/phase4/robinhood-chain-facts.md`: block rate, finality lag, log index behaviour, amount ranges |
| An inventory with a status per component | Used, Internal, Unused, Stub, Broken |

Findings that shaped the design (all CODE or VERIFIED unless marked):

| # | Finding | Consequence |
|---|---|---|
| 1 | Current state lived only in the indexer's memory and was recomputed from trade history on every request | State becomes a stored row |
| 2 | A token page asked for about 125 statements a minute per open tab (counted from poll intervals; INFERRED, never measured) | Reads must be point reads of state |
| 3 | No reorganisation handling. The function that would write a tombstone was called only from tests | A repair procedure and a hash chain |
| 4 | "Trader" meant three things | Two columns and one rule |
| 5 | Pool trades carried "decimals unknown", so the candle and trader views skipped them. Charts for a graduated token missed its pool trades (INFERRED) | No decimals on the trade row |
| 6 | Dollars were never stored. Both dollar columns were 0 on every row | The rate is fixed on the trade at write |
| 7 | Holder figures existed for about 1,000 tokens and were rebuilt by replaying transfers after every restart | Durable balances for every token |
| 8 | The graduation block was never written, and the trading path tested it | Lifecycle events are stored |
| 9 | Amounts above 2^128 were rejected and the trade lost | 256-bit amounts |
| 10 | Insert-once was a memory set re-seeded from storage at boot | Insert tokens on fixed windows |
| 11 | Finality was 25 to 27 minutes behind the head; the design document said 14 to 16 (MEASURED) | Rows cannot wait for finality |

**Lesson.** An audit of existing code produces requirements and a list of known failure modes. It does not produce the schema.

### 6.3 How we decided which features and queries needed to exist

Every use case was classified. The rule: a use case is kept only when a user, the trading path or recovery needs it. "It exists" is not a reason. Where the purpose was unclear, the question went to product.

| Class | Product use cases (29) | Background jobs (26) |
|---|---:|---:|
| Required as it is | 4 | 6 |
| Required, redesigned or new | 20 | 10 |
| Optional | 3 | 0 |
| Redundant or unnecessary | 2 | 10 |

Examples of each outcome:

| Existing thing | What we found | Outcome |
|---|---|---|
| Board counters cover the last 7 days | The window was added as a performance fix, not as a product rule | Asked product. Answer: lifetime counters plus a 24-hour volume |
| "Traders" (distinct traders over 7 days) on the board card | A stand-in for holders when the holder ledger was incomplete | Redundant once holders exist for every token |
| "Is this token's history loaded" route | Exists because history was partial | Unnecessary once the whole chain is loaded |
| Holder catch-up replay, holder snapshots, tombstones, the wanted-set loop | All exist because balances were not durable | Removed, replaced by one table |
| Per-trader filter on the tape | Supported by the route; no frontend caller | Asked product. Answer: keep the capability, do not add a table for it, benchmark it |
| Trade paging cursor | No caller | Kept: the cursor is a prefix of the sort key, so it is free |
| Sniper and insider labels | Worked for one launchpad, mislabelled routers | Asked product. Answer: keep, for every launchpad, independent of the detector |

**The two-sided rule.** A query may exist only because the old architecture was inefficient (the 7-day scan). A feature may be valuable even though its current implementation is poor (cohort labels). The process must check both, and it needs a product owner to answer the second kind.

**Then the access patterns were written down before any table** (`04e`): for every read, its leading filter, order, rows returned, how often, and how fresh.

| Leading filter | User-facing patterns (of 25) |
|---|---:|
| Token | 20 |
| Active set (the board) | 1 |
| Creator | 1 |
| Pool id | 1 |
| Text prefix (search) | 1 |
| Time only (current rates) | 1 |
| Block number | 0 |
| Wallet alone | 0 |

Frequencies came from the frontend code's poll intervals, because no production traffic exists for this chain. That is the right input for a design and the wrong input for a capacity promise.

### 6.4 Three separate things: registration, token-page eligibility, board eligibility

These were one tangled idea in the old code (a "tracked set"). Separating them was one of the most useful moves.

| Layer | Question | Where it lives | Can it delete data? |
|---|---|---|---|
| Storage of facts | Do we fold this token's transfers and trades? | `balances` folds every ERC-20 Transfer on the chain. `trades` holds every swap against a verified quote asset | No |
| Registration and page eligibility | Does this token get a page? | A row in `tokens`, written when a launch event or a first qualifying pool is seen. `asset_kind` says which page type | No. If an asset leaves the verified list, existing rows stay |
| Board eligibility | Is this token on the board right now? | A WHERE clause in the board statement (new: 24 hours after last activity; graduating and graduated: 7 days). `token_board` holds the widest window as a storage bound | Only the copy in `token_board` |

Why it matters:

- A token that qualifies late gets a complete page from its first block, because its transfers were folded all along. No catch-up job.
- Changing a board rule is an API change, not a migration.
- "Expiring from a board must not mean deleting the token or its historical data" (product owner, decision 4).

### 6.5 How we chose data ownership

Rules (from `04c`):

| Rule | Reason |
|---|---|
| One process ("the fold") reads the chain in order and is the only writer of chain-derived tables | The old code had two lanes with separate cursors and four version schemes; the pool lane's token rows always lost |
| One owner per fact. A derived copy is the same rows in another sort order or an aggregate of them, filled by a view from the owner's insert | Solana section 4.10 |
| Chain facts, RPC-derived facts and running state live in three tables with three owners (`tokens`, `token_meta`, `token_state`) | The old `tokens` row mixed them and needed a full read-back before every write |
| The API never writes market data | The old API steered the indexer through Redis |
| A derived copy is never written directly | Otherwise it can drift |

The most places one fact appears is three (a trade's amounts: the trade, a bar, a trader total), all filled by one insert. RECONCILED at full size: the trade count carried by `candles_1m`, `candles_1h` and `token_trader_stats` equals the row count of `trades`, 403,897,664.

Three kinds of fact, kept apart:

| Kind | Source | Rebuildable from the archive alone? | Tables |
|---|---|---|---|
| Event | A decoded log | Yes | `trades`, `token_events`, `tokens`, `pools`, `blocks` |
| State | The fold over events, in order | Yes | `token_state`, `balances`, `quote_prices_1m` |
| Enrichment | An RPC call or HTTP fetch | No: the answer depends on when it was asked | `token_meta` |

Keeping enrichment apart is what makes "delete everything derived and re-fold" safe: it cannot destroy anything that is not re-creatable.

### 6.6 Decision records

Each record has seven parts: the problem, the alternatives, the choice, why, the evidence, the trade-offs, and what would change it.

#### D-1. Sort key of the trade table

| | |
|---|---|
| Problem | The largest table. Every reader must be cheap, for a token with 7 trades and one with 7 million |
| Alternatives | A: token-sorted, month partitions. B: block-sorted plus a token-sorted copy by view. C: block-sorted plus a projection. D: token-sorted, partitioned by a hash of the token |
| Choice | A: `ORDER BY (token, block_number, log_index)`, `PARTITION BY toYYYYMM(block_time)`, granule 512, bloom filter on `token`, min-max on `block_time`, bloom filter on `trader` |
| Why | 20 of 25 read patterns filter by token and none by block. Chain order inside a token gives the tape and the bars their order for free. B and C pay double storage and merges for a read nobody has. D never lets data settle: every bucket stays active for good |
| Evidence | Solana: 41 to 158 times (MEASURED). ft-1 at full size: newest 100 trades of the busiest token read 13,839 rows in 12 ms after month merges (MEASURED) |
| Trade-offs | A read by block range scans a partition. The reorganisation repair must find rows by block in a token-sorted table. Reads by trader across tokens are not served |
| What would change it | A product read that needs all trades in a block range from the database. A chain where the system's own jobs read trades by block (on Solana they do: 6.0% of bytes, and they broke in the rehearsal). Then B, with a short block-sorted copy |

#### D-2. Current state is a stored row that carries its position

| | |
|---|---|
| Problem | The board and the header need current values for a token, 2 to 4 seconds fresh |
| Alternatives | A: state rows written by the fold. B: aggregate views per token, joined at read. C: compute from trades at read (the old way). D: serve only from the fold's memory |
| Choice | A: `token_state`, `ReplacingMergeTree(version)`, `ORDER BY token`, granule 256, no partition. Each row holds `as_of_block` and `as_of_log_index` |
| Why | B covers only what is a pure aggregate of trades; stage, bonding progress and holder figures are not. C is the reason for the project. D cannot survive a restart or answer for an inactive token |
| Evidence | Solana root cause 1. ft-1: header read 256 to 511 rows in 10 to 11 ms from 7 trades to 7 million; state equals a recount for 1,801,687 of 1,801,687 traded tokens (RECONCILED) |
| Trade-offs | The fold must hold the state of active tokens in memory and write a row per touched token per window. A replacing table must stay unpartitioned or old versions never collapse |
| What would change it | State that several independent writers must update. Then a store with conditional writes, or sums instead of rows (D-4) |

**The row is the checkpoint.** After a restart the fold applies an event to a token only if the event is later than the row's position. There is no "did I already count this" question to ask the database. This is the direct answer to the wallet tracker's guarded write.

#### D-3. A separate small table for the board

| | |
|---|---|
| Problem | The board is a list over active tokens. `token_state` holds every token ever seen (2.2 million) |
| Alternatives | A: a copy of state rows for active tokens. B: scan `token_state` with a filter. C: keep the list in the API and read only changed rows |
| Choice | A: `token_board`, filled by a plain copy view from `token_state`, TTL 7 days after last activity, read with `FINAL` |
| Why | One table cannot serve both a point read and a list without the list growing with every token ever launched |
| Evidence | ft-1 at full size: 38,453 rows, 16.6 MiB, 34 to 38 ms, 213 rows returned. Synthetic: 15,331 rows in 17 to 20 ms; 88,825 rows in 70 to 81 ms (MEASURED). The old statement read 7.7 million rows per call (DOC) |
| Trade-offs | It is the one table read with `FINAL`. It is the largest steady read in the design: once per 2 seconds, shared by all users. The TTL removing rows over days was not observed |
| What would change it | An active set in the millions. Then a shorter window, or option C |

#### D-4. Holder balances as signed changes, for every token

| | |
|---|---|
| Problem | Top 100 holders of any token; holder count, top-10 share and creator share for every board token |
| Alternatives | A: signed balance changes summed by the engine. B: absolute balance per (token, holder), replacing. C: a memory ledger for a tracked set with top-100 snapshots (the old way). D: store every transfer and aggregate at read |
| Choice | A: `balances`, `AggregatingMergeTree`, `SimpleAggregateFunction(sum, Int256)`, `ORDER BY (token, holder)`, no partition, bloom filter on `token` |
| Why | A change can be written without knowing the old balance: no read before write and no tracked set. `sum(delta) GROUP BY holder` is correct whether parts are merged or not, so no `FINAL`. A removed transfer is undone by inserting the opposite change |
| Evidence | Signed 256-bit sums survive merges (TESTED, T7: 1e60 minus (1e60 - 1) = 1). Full load: 181,137,296 rows, 4.31 GiB, from 1,965,319,051 transfers. Holder counts in `token_state` equal the count of positive balances for 200 of 200 and 300 of 300 sampled tokens once the designed exclusions are applied (RECONCILED). Top 100 holders of the busiest token: 575,488 rows, 54 ms (MEASURED) |
| Trade-offs | The top-holders read grows with the token's holder set. A token that changes balances without Transfer logs (a rebasing token) breaks the arithmetic; `ledger_ok = 0` then withholds its figures. No transfer history is stored |
| What would change it | A product need for "this wallet's transfers" or a transfer history view: then add a transfers event table and keep A. Above about 1 billion rows, revisit hash-bucket partitioning (ESTIMATE of the threshold, taken from the wallet tracker authors' own note) |

#### D-5. Bars at one minute and one hour only

| | |
|---|---|
| Problem | 14 chart resolutions from 1 second to 1 day, up to 2,000 bars per request, in quote units and dollars |
| Alternatives | A: views for 1 minute and 1 hour; finer bars from trades. B: a full ladder of views including 1 second. C: bars computed and written by the fold. D: no stored bars |
| Choice | A: `candles_1m` and `candles_1h`, `AggregatingMergeTree`, `ORDER BY (token, quote_token, bucket)` |
| Why | On Solana the 1-second rung existed because trades were sorted by block, so "one token's last minutes" was expensive. With trades sorted by token it is a short range read. C makes a rebuild a replay; views keep "everything derived from trades can be rebuilt from trades with SQL". D fails the long chart on a busy token |
| Evidence | Solana: four 1-second views are 80% of view time (MEASURED). ft-1 at full size: 1-minute chart 2,048 to 16,384 rows in 7 to 24 ms; hourly chart up to 23,902 rows in 8 ms (MEASURED) |
| Trade-offs | Sub-minute charts depend on the trade read staying cheap (D-6). Aggregate-state columns are heavy: 121.5 and 138.9 bytes a row measured |
| What would change it | A token doing thousands of trades a second with users on 30-second charts of 2,000 bars. Then add one stored rung for that case, after measuring |

#### D-6. Sub-minute bars are computed at read time

| | |
|---|---|
| Problem | Product kept all four sub-minute resolutions (1, 5, 15, 30 seconds) |
| Alternatives | Store a 1-second table; or compute from the token's own trades for the window asked |
| Choice | Compute from `trades`, using the min-max index on `block_time` to skip the rest of the token's range |
| Why | A stored representation must earn its write cost. Here the read is already cheap |
| Evidence | A 1,000-second window on the synthetic 20-million-trade token read 23,652 rows (47 of 39,082 granules) in 13 ms; on the real busiest token 1,536 rows in 6 ms (MEASURED). Worst case 2,000 bars of 30 seconds at 5 trades a second is about 300,000 rows (ESTIMATE) |
| Trade-offs | The cost grows with trades per second in the window, not with the token's lifetime. About 10 blocks share one timestamp on this chain, so a 1-second bar holds about 10 blocks; open and close stay exact because bars order by block and log position |
| What would change it | Measured slow sub-minute charts on a real busy token |

#### D-7. Per-trader totals are lifetime sums

| | |
|---|---|
| Problem | Top traders by realized profit; each holder's buys, sells and average cost |
| Alternatives | A: an additive view keyed (token, trader, quote), lifetime. B: a daily rollup with 90-day expiry plus a fallback to trades (the old way). C: position state per (token, trader) written by the fold |
| Choice | A: `token_trader_stats`. Realized profit is computed at read with the average-cost formula from four sums |
| Why | Sums need no state and no read before write. B had two paths and a 90-day cliff. C is a wallet ledger in disguise |
| Evidence | Full load: 82,593,476 rows, 5.16 GiB. Top traders of the busiest token (293,086 traders): 667,648 rows, 79 ms; the third busiest 95 ms (MEASURED) |
| Trade-offs | Average cost only. Exact lot matching is not possible from sums. The read grows with the number of traders of the token |
| What would change it | A requirement for lot-matched profit. That is a wallet-ledger feature (section 8) |

#### D-8. No extra copy for the per-trader tape filter

| | |
|---|---|
| Problem | "This token, this wallet" on a table sorted by token then chain order |
| Alternatives | A: filter the token's trades. B: add a bloom filter on `trader`. C: a second copy sorted (token, trader, block, log). D: cap and page |
| Choice | A plus B. No second copy |
| Why | A copy doubles the largest table (25 to 55 GB by ESTIMATE) for a filter with no frontend caller yet. The index costs 1.6% |
| Evidence | Test T11 on a synthetic 20-million-trade token. Light wallet: 20,000,490 rows and 393 MiB in 208 ms without the index; 362,496 rows and 22 MiB in 169 ms with it. Real busiest token at full size: 86,528 rows, 14 ms after merges (MEASURED) |
| Trade-offs | **No gain for a wallet that trades in every stretch of the token's history.** Creator marks for such a wallet on the 20-million-trade token read 19.9 million rows in about 750 ms with or without the index. Insert cost of the index was not measured separately |
| What would change it | Real usage showing this read is frequent and slow on busy tokens. Then C, on measured need |

#### D-9. Dollar value is fixed on the trade at write time

| | |
|---|---|
| Problem | 57 to 58 quote assets, not one. The old code computed dollars at read time from in-memory rates, so the same trade had a different dollar value depending on when it was read |
| Alternatives | Compute at read; store a rate per trade from an outside feed; store a rate per trade from this chain's own pools |
| Choice | `trades.usd_per_quote_raw` is the previous closed minute's rate for that quote asset, from `quote_prices_1m`. A minute's rate is the median of pool mid prices, anchored to USDG taken as 1.00. No swap in a minute: the previous rate is carried and marked. No rate: 0 with `usd_source = 'none'`, never guessed |
| Why | Dollar volume, dollar bars and dollar totals become sums of values that never change. A replay gives the same answer |
| Evidence | Full load: 403.5 of 403.9 million trades have a dollar value (MEASURED). A parallel and a sequential load agreed on every row; one column differed in the last floating-point digit on 146,555 rows until both paths used one expression (RECONCILED after fix) |
| Trade-offs | A rate from a thin pool can be manipulated, and the wrong value is then fixed into trades. An outside feed cannot be reproduced in a replay. Dollar correctness against an external price source was not validated |
| What would change it | A requirement to restate history at corrected rates: then store the quote amount (we do) and treat the rate as a rebuildable column |

#### D-10. Raw amounts, no decimals on the row

| | |
|---|---|
| Problem | Token decimals come from an RPC call that can lag by hours for a new token |
| Choice | Amounts are `UInt256` raw integers. Prices are `Float64` per raw unit. Decimals are applied once, at the API, from `token_meta` |
| Why | A trade is complete the moment it is decoded. Nothing waits for decimals and nothing is rewritten when they arrive |
| Evidence | Old code: rows with unknown decimals were skipped by the candle and trader views (CODE). 18% of 106 sampled transfer amounts were above 2^64 and none above 2^128 (MEASURED, small sample); the chain documents tokens that exceed 2^128 (DOC) |
| Trade-offs | A 256-bit column is 32 bytes before compression. On Solana 128-bit columns holding 64-bit values cost 311 GiB uncompressed. Width is a per-chain decision |
| What would change it | A chain whose amounts fit 64 bits |

#### D-11. Liquidity, market identity and missing values

| | |
|---|---|
| Problem | The header must show liquidity in dollars for every token, on a curve or in a pool, without a live chain read. Market types compute reserves differently |
| Choice | `token_state` holds the main market's identity (`liquidity_market`, `liquidity_market_kind`), two running reserves, the block of the last change, and `liquidity_known`. Liquidity-change events are stored in `token_events` so a recount of one token reads only that token's rows |
| The rule for the flag | `liquidity_known = 1` requires three things: the rule for this market kind is implemented, it has been validated against the chain, and every event since the market began was folded. Otherwise 0, and the API shows "unknown" |
| Evidence | Validated on **one** Pons V2 curve: reserve change per buy = quote in, minus fee, minus the fourth data field, matching the contract to 1 wei over 4 trades. Displayed liquidity matched a reference terminal as 2 x quote reserve including the curve's 1.68 ETH virtual reserve ($5,956.91 against $5.96K shown). The real ETH in the curve was $51.77 (MEASURED) |
| Trade-offs | Until a decoder and a validated rule exist for a market kind, its tokens show "unknown". That is honest and looks incomplete |
| What would change it | Nothing about the flag. The reserve rule per market kind changes as each is validated |

The general rule that came out of it: **unknown must never be displayed as zero**, and **a pool type is not "supported" until its reserve calculation has been validated**.

#### D-12. Trader attribution

| | |
|---|---|
| Problem | On a routed trade, the address in the event is often a router |
| Choice | Two columns on every trade. `trader` is the wallet the venue names as beneficiary, falling back to the transaction sender. `tx_from` is always the sender. Product reads `trader` |
| Why two columns | The rule can change, or a router list can grow, without re-decoding. Earlier trades are corrected from stored columns and the affected tokens' totals are rebuilt from `trades` |
| Evidence | Old code used three meanings under one name (CODE). On pools, the Swap event's `sender` matched the transaction sender in 0 of 30 samples (DOC) |
| Trade-offs | About 10% more bytes on the trade row (ESTIMATE). With bundlers and account abstraction neither address is always a person. The router list is part of the decoder version, so a replay gives the same answer |

#### D-13. Cohort labels as results, not rules

| | |
|---|---|
| Problem | Sniper, bundler and insider labels for every launchpad, with detectors that will change |
| Choice | `cohort_members`, one row per (token, cohort, wallet), with `detector`, `detector_version` and `is_member`. Counts and holdings per cohort, and a `_known` flag per cohort, are in `token_state`. A trade row carries no label; labels are matched at read time |
| Why | A new rule writes rows with a higher version; a better rule can withdraw a label; re-labelling never rewrites trades. Where a launch event names no creator, the insider cohort stays unknown, not 0% |
| Evidence | Design only. The detectors were not built or run. Size is an ESTIMATE (tens of millions of rows, under 2 GB) |
| What would change it | A detector whose output is per trade rather than per wallet |

#### D-14. Reorganisations by repair procedure, not by `FINAL`

| | |
|---|---|
| Problem | Finality is 25 to 27 minutes behind the head. A trading screen cannot wait. So recent rows could in principle be replaced |
| Alternatives | A: append-only rows written a few blocks behind the head, plus a repair. B: replacing tables with delete flags and `FINAL` on every read. C: the database holds only finalized blocks |
| Choice | A. `commit_depth` of 8 blocks. The fold checks each header's parent hash. On a mismatch it stops, raises a fork epoch, deletes from the fork block, re-folds, and rebuilds the affected tokens' aggregates. `reorg_log` records every one |
| Why | B pays on every read for an event never yet observed, and still needs A's rebuild because bars and totals are sums that cannot subtract. C puts the newest 27 minutes, which are what a trading screen shows, outside the database |
| Evidence | TESTED once (T3): tables identical before and after, 7 seconds, on 28 million rows. No reorganisation has ever been recorded on this chain (nothing was measuring) |
| Trade-offs | A procedure that is rarely run can rot. The repair scans one column of the newest month to find rows by block (ESTIMATE 100 to 200 MB at 100 million rows) |
| What would change it | Measured reorganisations more than a few a day, or deep ones. Then raise `commit_depth`; if that is not enough, B for the event tables |

#### D-15. Raw data stays in the archive

| | |
|---|---|
| Problem | Raw logs and transactions are needed to re-decode. They have one reader |
| Choice | The Parquet archive in Blob storage is the system of record. ClickHouse keeps only blocks not yet exported, partitioned by 1,000,000 blocks to match the archive's folders, dropped after a verified export |
| Evidence | Solana: 597 GiB, one reader (MEASURED). Archive sizes: logs 71.4 GB, transactions 61.2 GB, blocks 9.4 GB (MEASURED). The archive was read directly by ClickHouse for the backfill and for counts: one full read of 2.76 billion logs took about 14 minutes |
| Trade-offs | Re-decoding old history reads Parquet. The export job was designed and not built |
| What would change it | Frequent decoder changes that need full-history re-reads many times a week |

#### D-16. Fixed commit windows and insert tokens

| | |
|---|---|
| Problem | A crash between two inserts, then a retry, must not double-count the bars and totals |
| Choice | Fixed, aligned 20-block windows (about 2 seconds). Every INSERT carries `insert_deduplication_token = '<table>:<window start>:<fork epoch>'`. `non_replicated_deduplication_window = 10000` on every table that receives an insert, **including every materialized-view target**. `deduplicate_blocks_in_dependent_materialized_views = 1` |
| Why fixed and aligned | A window's contents depend only on the chain, never on when the process woke up. So a retry produces exactly the same rows |
| Evidence | TESTED on 25.3.8, section 12.3. As first designed it failed |
| What would change it | A replicated table uses a different setting name; behaviour on 24.8 is untested |

#### D-17. Part count, granules and skip indexes chosen on purpose

| Table | Partition | Granule | Skip index | Reason |
|---|---|---:|---|---|
| `trades` | month | 512 | bloom on token, min-max on time, bloom on trader | Tape and sub-minute reads of one token |
| `candles_1m` | month | 1,024 | bloom on token | Range reads of one token |
| `candles_1h` | year | 1,024 | bloom on token | Same, far fewer rows |
| `token_state`, `tokens`, `token_meta` | none | 256 | none | Point lookups |
| `balances`, `token_trader_stats` | none | 1,024 | bloom on token | Sums must meet in one partition |
| `token_board` | none | 8,192 | none | Whole-table read |
| `blocks`, raw tables | month; 1,000,000 blocks | 8,192 | none | Range reads only |

Evidence: before closed months were merged, `trades` had 51 parts and the busiest token's newest-trades read touched 48 of them (37,888 rows, 22 ms). After merging closed months to one part each (15 parts; 770 seconds for about 26 GiB), the same read touched 13 parts (13,839 rows, 12 ms). For a median token: 1 part, 512 rows, 5 ms (MEASURED).

What would change it: a table too large to merge a month into one part on the available disk; then weeks, or a merge cap with its read cost stated.

#### D-18. History is loaded by the same decoder, and most of it in parallel

| | |
|---|---|
| Problem | 120.6 million blocks of history. State depends on order |
| First plan | The fold in replay mode, one 1,000,000-block folder at a time, in block order. Rejected alternative: SQL decoders for history, because two decoders will disagree somewhere |
| What we learned | During a backfill almost nothing needs running state. `balances` is a sum. `trades` needs no order once every token, pool and rate is known. Bars and totals are views. Only the final `token_state` row matters |
| Final choice | Balances by plain SQL from Blob; a pre-pass for tokens, pools and rates; 6 stateless trade workers; 8 state builders at the end; a hand-over checkpoint |
| Evidence | Section 14.6. About 2 hours wall clock against about 15 hours projected. Equal to the sequential path on blocks 0 to 2,999,999, table by table (RECONCILED) |
| Trade-offs | A second code path that must be proven equal to the first. One floating-point difference was found by doing exactly that |
| What would change it | State whose intermediate values are needed (for example a per-block history of balances) |

#### D-19. Search is a scan of two narrow columns

| | |
|---|---|
| Choice | Scan lower-case symbol and name in `token_meta`. No search table |
| Evidence | Compute only, on synthetic tokens built in memory: 13 ms at 0.3 million, 33 to 35 ms at 1 million, 158 to 199 ms at 5 million (MEASURED; disk read not included). **The search statement was not benchmarked on the loaded database**: the harness did not bind its text parameter |
| What would change it | The registry is at 2.21 million tokens already, above the 1 million first planned for. The stated exit is a copy sorted by lower-case symbol at about 5 million tokens or when p95 passes its target |

### 6.7 Tables and representations we deliberately did not build

| Not built | Why | Saved (ESTIMATE unless marked) | Can it be added later without re-reading the chain? |
|---|---|---|---|
| A transfers table | No reader. Its effect is in `balances` | About 90 GB (2 billion rows at about 45 bytes) | From the archive |
| 1-second bars | D-5, D-6 | Larger than the 1-minute table | From `trades` |
| A second full copy of raw data in ClickHouse | D-15 | 100 to 150 GB | It is the archive |
| Wallet-sorted copies of trades, totals, balances | No wallet page in version 1 | 35 to 85 GB | Yes: each is one INSERT SELECT from an existing table |
| A token-plus-trader copy of trades | D-8 | 25 to 55 GB | Yes, from `trades` |
| Pool state and liquidity history tables | No pool pages | | From the archive |
| A `chain` column | One database per chain. A constant key column removes nothing (MEASURED on Solana) | | |
| Version, delete-flag and epoch columns on event rows | Events are immutable | | |
| Nullable columns | Unknown is a `_known` flag or a documented zero | | |

Rule: **every representation not built is listed with the source it can be rebuilt from.** That is what makes "not now" safe.

### 6.8 Launchpads and market types

| Fact | Consequence for the schema |
|---|---|
| Several launchpads. Some have a bonding curve, some launch straight into a pool. Some launch events name no creator | `launch_kind` (curve, pool, first_pool, listed). Bonding progress has a "none" value. Creator can be zero, and then insider is "unknown" |
| 57 to 58 verified quote assets, including 53 tokenized stocks. 44% of one launchpad's trades were in native ETH (DOC) | The quote asset is in the bar key. Raw amounts of different assets are never added. Dollar figures count every quote |
| A pool can have two verified sides (a stock against a stable asset) | `quote_assets.quote_priority` decides which side is the quote |
| Venues report fees differently: gross on buys and net on sells on one, gross on another | One rule: amounts are always gross, with `fee_raw` and `tax_raw` beside them and `fee_known` |
| Price must not show a tax spike | `price_raw` is after fees, chosen per venue. A buy paying a 97% snipe tax (DOC) would otherwise draw a spike 30 times the real price |

**The finding that changed the plan.** Counting events from the whole archive before the load showed 248,724,654 Uniswap v3-style swaps, nearly half of all swaps. The indexer had no v3 trade decoder. A full load without it would have missed about half the trades, and adding a venue later means folding the chain again. The decoders were added before the load.

Trades in the loaded database, by venue (MEASURED): Uniswap v4 195,876,446; Uniswap v3 156,812,895; Pons curve 34,533,787; Uniswap v2 15,185,733; Flap 1,488,803.

**Lesson.** Count events by type from the raw source before loading. It is cheap (minutes) and it finds missing decoders.

### 6.9 Storage efficiency and write amplification in the design

| Solana | Robinhood design | Result |
|---|---|---|
| 17 views on each trade insert, 3.9 extra rows per trade | 3 aggregate views from `trades` (two bar tables, trader totals) and 3 plain copy views | Not measured as time per insert. Live: ClickHouse took 44 ms per 2-second window for all tables (MEASURED) |
| Signatures as text, 34% of disk | `FixedString(32)` and `FixedString(20)` | 72.9 bytes per trade against 114.5 for the same 8.29 million trades in the old table (MEASURED), while holding more columns |
| 1,736 of 1,903 columns without a codec | A codec on every column | Whole chain in about 47.5 GiB |
| One insert per event into small state tables | One insert per table per 2-second window | 12 inserts per window by design |

The transaction hash is still 31.9 of the 72.9 bytes of a trade (44%, MEASURED). It was kept because every tape row links to an explorer.

---

## 7. The nine product decisions and what each did to the schema

Source: `04k-product-decisions.md`. Decided by Anand between 2026-11-23 and 11-24. Before the answers, none of these had a table in version 1.

| # | Question | Answer | What it changed in the schema | What it cost or saved |
|---:|---|---|---|---|
| 1 | Sniper, bundler, insider labels | Keep all three, for every launchpad. Independent of today's detection rules. Attribute to the real buyer wallet. Allow "unknown" | New table `cohort_members` (result plus detector name and version). Nine columns in `token_state`: for each cohort a `_known` flag, a count, and current holdings. One new statement | Tables 22 to 23. ESTIMATE under 2 GB |
| 2 | Wallet page, tracker, portfolio | Not in version 1 | Nothing. Confirms no wallet-sorted tables | Saved an estimated 35 to 85 GB and the matching merges |
| 3 | Who is the trader on a routed trade | The venue's named beneficiary, falling back to the transaction sender | No schema change (both columns already stored). A versioned router list in the decoder | |
| 4 | Board counters and eligibility | Lifetime counters plus a separate 24-hour volume. New tokens eligible 24 hours after last activity; graduating and graduated 7 days. Expiry deletes nothing. Validate the 24-hour volume cost | Two columns: `vol_hour`, `vol_usd_hourly` (24 hourly amounts in the row). Eligibility is a WHERE clause. `token_board` TTL is a storage bound only | 96 bytes a row before compression; no extra read |
| 5 | Per-trader filter on the tape | Keep the capability, on the token-sorted table, no extra copy in version 1. Benchmark normal and very busy tokens | No table. Test T11. Then a bloom filter on `trader` | Saved an estimated 25 to 55 GB. Index cost 1.6% |
| 6 | Sub-minute chart resolutions | Keep 1, 5, 15, 30 seconds | Nothing. Computed from `trades` | No stored table |
| 7 | Dollar chart | Same as the reference terminal: dollars and market cap by default, toggles to quote and price. Add an Early Buyers tab | No schema change. Two new statements. Early buyers is the start of a token's range in a token-sorted table | No extra storage |
| 8 | Pools and liquidity | As the reference terminal: no pool pages, liquidity in the header for every token | Liquidity columns in `token_state`; virtual-reserve facts in `token_meta`; liquidity event kinds in `token_events` | A decoder requirement for concentrated-liquidity pools |
| 9 | Which tokens get a page | A recognised launch, or a pool against a verified quote asset. Tokenized stocks as their own page type. No page for other ERC-20s. Eligibility separate from storage. Scale to 0.3 to 1 million | `tokens.asset_kind`; `launch_kind` gains `listed`; `quote_assets.asset_class` and `quote_priority` | Measured later: 2,213,827 tokens (1,168,252 pool-only, 1,045,522 launchpad, 53 tokenized stocks) |

### 7.1 What each decision taught about schema design

**Decision 1: store the result, not the rule.** The product requirement was "support these features independently of the current detection implementation". So the schema stores the outcome and which rule said so. The rules (a 20-block window, 4 buys in one block, token received from the creator) are not in the schema. A copied Solana rule would have meant something different here: blocks are 0.1 seconds against 0.4.

**Decision 2: a "no" is a design decision with a recorded exit.** Each later need is listed with the table it would be built from. Exact lot-matched profit is flagged as a separate design that must start from the wallet tracker audit.

**Decision 3: store the raw fact beside the derived one.** `tx_from` beside `trader` lets the attribution rule change without re-decoding.

**Decision 4: three designs for one number, costed.** The 24-hour volume:

| | A. Sum hourly bars per board token at read | B. One number in the row, rewritten each hour | C. 24 hourly amounts in the row, summed at read (chosen) |
|---|---|---|---|
| Extra read per board refresh | About 300 tokens x 6 parts x 1,024 rows = about 1.8 million rows every 2 seconds (ESTIMATE) | None | None |
| Extra writes | None | Every active token rewritten each hour even if nothing happened | None |
| Correct for a token that stopped trading | Yes | Only after the hourly rewrite | Yes, at every read |
| Row size | 0 | 8 bytes | 96 bytes before compression |

Validated: the formula on hand-made rows (MEASURED); compute of the whole board expression on synthetic rows, 10 to 19 ms at 20,000 rows, 25 to 41 ms at 100,000, 85 to 98 ms at 500,000 (MEASURED; includes generating the rows, so it overstates); the real table read with `FINAL` (MEASURED in test T6 and at full size). The definition was written down: the current hour so far plus the 23 full hours before it.

**Decision 5: a capability can be kept without a table.** "Do not remove the API capability just because the frontend currently has no caller", and do not build a copy until usage shows a need. The benchmark, not an opinion, decided on the bloom filter.

**Decision 6: a resolution is not a table.** Keeping four chart resolutions changed nothing in storage.

**Decision 7: a new feature can be free if the sort key already answers it.** "The first 100 distinct buyers of a token" is the start of that token's range. At full size: 115,840 rows, 13 ms on the busiest token after merges (MEASURED).

**Decision 8: a reference product defines the number.** "Liquidity in dollars" has several meanings. Comparing one token against the reference showed which: two-sided, including the virtual reserve. The owner's review added the rules now in D-11.

**Decision 9: eligibility is a column and a WHERE clause.** And the scale estimate was wrong by more than a factor of two, because pool-only tokens were not counted. The registry held anyway.

### 7.2 Decoder work the decisions created

These are not schema work, and none is done.

| Requirement | From | Until it is done |
|---|---|---|
| A liquidity-change decoder and a validated rule for Uniswap v4 and v3 pools. v2 reserve accounting must not be applied to them | Decision 8 | Liquidity shows as unknown for tokens in those pools |
| A versioned list of known router and forwarder addresses | Decision 3 | Trades through an unlisted router name the router as trader |
| Detectors for the three cohorts on every launchpad; a way to identify the creator where the launch event names none | Decision 1 | Cohorts show as unknown where they cannot be judged |
| Token names, symbols, decimals and images (the enrichment worker) | Decision 9 | Prices cannot be displayed in human units for tokens without decimals |

A trade decoder for Uniswap v3-style pools was also on this list and was built before the full load.

### 7.3 The general lesson

**Schema design must understand the product, and must not reproduce every existing query.**

| Question to ask of each existing query | If the answer is |
|---|---|
| Is there a user, a trading path or a recovery need behind it? | No: remove it |
| Is its shape (window, limit, grouping) a product rule or a performance workaround? | Workaround: ask product for the real rule |
| Is the feature valuable but badly implemented? | Keep the requirement, redesign the implementation |
| Does it depend on a rule that will change? | Store results and the rule's version, not the rule |
| Is it unclear? | Ask the product owner. Do not assume it stays, and do not build a table for it meanwhile |


---

## 8. Wallet tracker deep dive

Source: `wallet-tracker/00` to `07`, `03c-wallet-tracker-deep-dive.md`, `wallet-tracker/evidence/`. Audit date 2026-11-23. Production was read-only. Code at commit `7541a10fc9`.

**Read this first.** Sections 8.1 to 8.3 are findings: MEASURED, VERIFIED or CODE. Sections 8.4 to 8.8 are the lessons drawn from them. **None of the remedies was built or tested.** Every "should" from 8.4 on is a RECOMMENDATION.

### 8.1 What the system is, and how big

One program in three roles: a writer (1 pod) that follows a live transaction stream, a walker (2 pods) that loads history from a paid provider, re-parses and rebuilds, and an API (2 pods). ClickHouse holds the ledger, the raw archive and the summaries. Postgres holds the job queue. A wallet's profit and loss depends on the order of its trades, so it is computed by a "fold" over the wallet's ledger. Everything expensive is a fold, or a guard around one.

| Fact | Value | Label |
|---|---|---|
| Read volume | 23.8 TB a day: 58% of the server's bytes, 66% of its SELECT CPU | MEASURED |
| Split by service | Walker 18.26 TB, writer 5.14 TB, API (user requests) 0.44 TB | MEASURED |
| Queries | 2,584,914 a day in the Phase 2 lane count; 2,619,846 across the 52 statements of the dedicated audit | MEASURED (two counts, both kept) |
| Wallets | About 10,285 with a stored summary on the day measured; 10,771 subscribed on the live stream; `wallet_card` holds 18,040 rows | MEASURED (three different things) |
| Storage | 19 tables, 311 columns, 920.6 GiB. `raw_tx` 597.1 GiB, `wallet_tx` 192.9 GiB, `legs` 107.4 GiB | MEASURED |
| The tracker's own pods | Nearly idle: 0.07, 0.22 and 0.007 cores on average. The work is done inside ClickHouse | MEASURED |

Wallet size distribution in `wallet_tx` (MEASURED):

| | |
|---|---:|
| Wallets | 7,109 |
| Total rows | 1.60 billion |
| Median wallet | 18,295 rows |
| 90th percentile | 193,382 |
| 99th percentile | 1,429,403 |
| Largest | 190,134,843 |
| Wallets over the in-memory limit of 196,607 rows | 697 |
| Share of rows in the top 10 wallets | 57.9% |
| Share in the top 100 | 73.2% |

### 8.2 The findings

#### Finding 1: the sort key was not the problem

| Check | Result |
|---|---|
| Sort key of the three ledger tables | `(chain, wallet, height, signature)` |
| Do the filters match the key prefix? | Yes, in every statement: `chain`, `wallet`, then `height` |
| Is the index selective? | Yes: 44 of 786,138 granules for a page; 30 of 786,112 for a small wallet |
| `SELECT *`, joins | None |

So this schema does not have the market-data problem. **A correct sort key was necessary and nowhere near sufficient.**

#### Finding 2: the incremental path existed and almost never completed

The tracker's own counters, 6 days:

| Summary write | Outcome | Count | Share |
|---|---|---:|---:|
| Invalidate | The wallet has no summary | 4,049,420 | 90.3% |
| Invalidate | Written | 319,038 | 7.1% |
| Per-trade advance | Refused by the guard | 38,710 | 0.9% |
| Whole summary from a fold | Written | 27,860 | 0.6% |
| **Per-trade advance** | **Written** | **22,571** | **0.5%** |
| Whole summary from in-memory state | Written | 17,432 | 0.4% |

| Other outcomes, 6 days | Count |
|---|---:|
| Large-wallet catch-ups that found no stored checkpoint | 3,392,690 |
| Large-wallet catch-ups that advanced | 122 |
| Checkpoints ("lineages") written | 20 |
| In-memory seeds that failed after reading the wallet | 110,062 of 176,519 (62%) |
| Rebuilds dropped at a full queue of 1,024 | 89,627 |
| Rebuilds computed and then withheld because a USD rate was not final | 37,445 |
| Rebuilds stored | 27,094 |
| Wallets the in-memory state holds, of 10,771 | 31 (49,770 of a 50,000-position budget) |

The loop for a large wallet: it trades, the writer starts a catch-up, there is no checkpoint, the writer invalidates and asks the walker to build one, the walker's attempt is withheld or fails, and the next trade starts the same sequence.

**Why advances are refused, why seeds fail and why checkpoints are withheld is UNKNOWN.** The counters have outcomes and no reason labels.

#### Finding 3: every correction costs a full pass

VERIFIED: the per-trade path skips every row that is not from the live stream. History pages, gap fills and re-parsed rows are written by the walker and never reach the in-memory state. They are found later by a check, and the answer to a failed check is always a rebuild from the wallet's first transaction (CODE).

| New information | Seen by the per-trade path? | What happens to the summary |
|---|---|---|
| A live trade | Yes | Advanced by one trade, if the wallet's state is in memory |
| A history page | No | Rebuilt in full when the job ends |
| A filled gap | No | Rebuilt in full |
| A re-parsed transaction | No | Rebuilt in full |
| A late live trade, below the current head | Yes, and refused | State dropped; rebuilt |
| A restart or deploy | | In-memory state is lost; every wallet that trades is seeded again from its whole ledger |

What a correction really invalidates is narrower (CODE):

| Event | What is really affected |
|---|---|
| A row inserted at height H | The assets in that row, from H onward |
| A gap filled between H1 and H2 | The assets that moved in that range, from H1 onward |
| A parser change | Only rows the new parser reads differently |
| An unsettled rate at minute M | The USD figures from M onward. Native figures are unaffected |

The stored checkpoints are per wallet at one point in time. There is no checkpoint history to go back to. **That is the structural reason every correction costs a full pass.**

Scale: 99,513 gap-fill jobs finished in 6 days (93% of all walker jobs), each queuing a rebuild. An average rebuild takes 15.3 seconds. Production deployed about twice a day.

The same pages read again, 2026-11-22 (`fold_wallet_tx_page`, 224,125 calls):

| Times a page statement ran that day | Distinct statements | Calls | Typical gap |
|---:|---:|---:|---|
| 1 | 82,190 | 82,190 | |
| 2 | 8,260 | 16,520 | about 2.6 hours |
| 3 | 5,966 | 17,898 | about 5 hours |
| 4 | 5,095 | 20,380 | about 3.5 hours |
| 5 | 3,694 | 18,470 | about 3 hours |
| 6 or more | 7,423 | 44,538 and more | about 2 hours |

63% of calls repeated a page already read that day. 99.5% were the walker. The repeats are hours apart: the same wallet fully re-read several times a day. Which trigger causes most repeats is UNKNOWN; gap fills and withheld rebuilds are the two large counts.

#### Finding 4: the part and granule floor

| Table | Rows | Size | Parts | Granule | Merge cap | Partition key |
|---|---:|---:|---:|---:|---|---|
| `wallet_tx` | 1.60 B | 193 GiB | 28 to 33 (it moved during the audit) | 2,048 | 16 GiB | `chain` (one value) |
| `legs` | 839 M | 107 GiB | 23 | 2,048 | 16 GiB | `chain` |
| `raw_tx` | 934 M | 597 GiB | 59 to 61 | 1,024 | 16 GiB | `chain` |

| Statement | Calls/day | Rows read | Rows returned | Parts | Granules | MB | CPU |
|---|---:|---:|---:|---:|---:|---:|---:|
| Count of a wallet's rows | 173,928 | 61,105 | 1 | 29.6 | 33 | 3.59 | |
| A page of wallet rows (44 to 46 columns, `FINAL`) | 137,903 | 69,266 | 5,772 | 29.5 | 37 | 24.89 | 173 ms |
| A page of the raw archive (`FINAL`) | 33,632 | 57,066 | 998 | 58 | | 273 | 361 ms |
| "Does this wallet have a summary?" | 1,131,540 | 4,758 | 1 | 2 to 3 | 2 to 3 | 0.26 | 3 ms |

- The count is already executed as well as ClickHouse can on this layout: it counts whole granules from the index and reads only the edge granules. That is still about one granule in each of about 30 parts.
- A direct check on a wallet with 387 stored rows: its rows were in 3 parts, and the index selected 30 granules in 29 of 31 parts.
- **The floor grows with the table.** Parts are capped at 16 GiB, so the part count is the table size divided by 16 GiB. `raw_tx` gains a 16 GiB part about every day or two (INFERRED from two measured rates).
- The cap was a deliberate trade recorded in the team's design document: it bounds the free disk one merge can need on a disk shared with market data, at the stated cost of "more parts for FINAL to merge at read time". Hash buckets by wallet were rejected there as "more parts per insert, no gain < ~1B legs". `legs` is now at 839 million.
- `FINAL` over about 30 parts is where the 173 ms of CPU per page goes. Old versions in different large parts are never merged away: one small wallet had 129 distinct rows stored 387 times.

#### Finding 5: the raw payload

| Fact | Value |
|---|---|
| Table | `raw_tx`, 934 million rows, 597.1 GiB on disk, 3,985 GiB uncompressed |
| The `body` column | The whole normalized transaction as JSON, about 4.6 KB a row. 511.1 GiB (85.6% of the table), ZSTD(6), ratio 7.5. The Phase 3 reading of the same column was 523,363 MiB; both are in the sources |
| Why it is kept | "so a parser fix re-derives it for zero credits" (VERIFIED, code comment) |
| Readers | One statement, by the walker's re-parse job: 209,209 calls and 57.4 TB in 7 days |
| Stored once per | (wallet, transaction). A transaction touching two tracked wallets is stored twice. How common that is: UNKNOWN |
| Retention | None |
| Parser versions | 13 in 30 days, nine of them in 8 days |
| Read per day in the measured week | 10,783, 1,247, 1,292, 6,410, 16,321, 19,100 GB |
| Write cost | 20,799 inserts a day; 98 ms average, 1,581 ms at p99 (the slowest insert the tracker makes); 184 GB a day merged for 22 GB inserted, the largest merge load on the server |

**The 19.1 TB day (2026-11-22).** One statement, 73,248 calls, 5 wallets. The top three took 7,193, 6,638 and 4,823 GB. The largest wallet: 34,340 calls with 34,326 distinct cursors, about 20 hours. It was one long walk, not a loop. It followed a change that let the largest wallets start a re-parse, and came before a fix that stopped some runs from restarting at the beginning.

**Why one page costs 273 MB.** To return the next 1,000 rows in key order with `FINAL`, ClickHouse reads the first granule of each part's range: about 60 parts x 1,024 rows. Every row carries its 4.6 KB body. 57 rows of body are read for each row returned. The filter is right. The multiplier is the part count times a wide column.

So the read volume of this table is a function of two things: how often the parser changes, and how large the largest wallets are.

#### Finding 6: count before read

| | |
|---|---|
| What | A pair of `count()` statements (transactions and legs) before a read: 173,928 and 173,915 calls a day, 1,108 GB a day together |
| What it is for | A **memory guard**. Whole-wallet reads of 3 to 4 GiB once killed 2 GiB pods (CODE, design document). It is not an existence check, not pagination and not a duplicate guard |
| Is it needed? | For the in-memory seed: no. The read itself is capped, and the code calls the count "a cheap early refusal" (VERIFIED). For the paged fold: it runs per page, where the page statements already carry `max_result_rows = 2000000` with overflow mode `throw` |
| Alternatives the audit listed | Enforce the limit inside the read; ask once per wallet per pass, not once per page; a per-wallet row counter that every ledger writer updates (a new piece of state with its own consistency problem) |

A related probe, `version_probe`: a whole-wallet scan asking "did anything change", to protect a fold cache with 24 hits in 6 days (5% hit rate). 20,822 calls a day, 974,498 rows per call, 1,291 GB a day, 859 failures a day on its 2-second limit. Unlike a plain count it asks for `max(recorded_at)` and `sum(leg_count)`, so it cannot be answered from the index.

#### Finding 7: summary read before write

| | |
|---|---|
| What | Before any summary write: an existence check (1,131,540 calls a day), then a full head read of 43 columns, two of them JSON (634,324 calls a day). 4,497 GB a day together |
| What it is for | A **concurrency guard**, because ClickHouse has no compare-and-set (VERIFIED). The invariant: a summary is always the result of one exact prefix of the ledger, never a mix |
| Why it runs so often | Every summary write does it, including the 4.05 million invalidations of summaries that do not exist. There is no cache of the head in the writer |
| Measured effect of one cheap fix | A key-only existence check in front of the full read (2026-11-18): the full read fell from 2,174,876 to about 105,000 calls a day, 20 times. The number of questions did not fall; one wallet was asked 161,935 times in a day |

Summary writes are the one part of the system that is not idempotent: "read the head, check it, insert a newer version".

#### Finding 8: concurrency and lost progress

| Finding | Evidence |
|---|---|
| Nothing assigns a wallet to a worker for rebuilds and warm-ups. Two walker pods and two API pods can each process the same wallet | CODE |
| One finished job can cause up to three or four full reads of the wallet | CODE |
| Backpressure works by dropping work and rediscovering it later, which re-reads | 89,627 dropped rebuilds; CODE |
| Progress state for rebuilds, gap reconciliation and in-memory summaries is lost on every deploy | CODE; about 10 deploys in 5 days |
| The tracker rarely hits ClickHouse's limits: 0 per-user limit errors in the query log | MEASURED. The cost is not rejected queries. It is queries that run and are wasted |
| A hot wallet is cheap to ingest (inserts are batched once a second) and expensive to summarise | CODE; MEASURED counters |

#### Finding 9: schema-level waste

| Problem | Size |
|---|---|
| Signatures as 88-character text in three tables | 269.5 GiB, 29% of the database |
| 32 columns are 128-bit and hold only 64-bit values | 49.5 GiB compressed, 311 GiB uncompressed |
| 307 of 311 columns have no codec | 37 GiB in four key and time columns alone |
| Small state tables written one row per event: `watermarks` 177,131 inserts a day for 161 rows; `wallet_card` 65,835 for 18,040 rows | 97 GB a day of merges on `wallet_card` and `pos_state` |
| 79 of 311 columns read by no query in 6 days | 8.3 GiB in `legs` alone |
| No retention on any data table | The database is 920.6 GiB on a disk with 745 GiB free |

### 8.3 Is it the database or the application?

| Layer | Share of the problem | Why |
|---|---|---|
| Application logic | Largest | The reads are issued because the summary path fails and falls back |
| Physical table design | Second | It sets the price of each read |
| Query text | Third | Real, and smaller |
| Types and encodings | Storage more than reads | |
| Sort keys | Not a problem here | |

A schema change alone would lower the price of each read. It would not lower the number of reads. Both are needed, and the number is the larger factor.

**The lesson in one sentence:** the Solana tracker has a careful schema and a careful per-trade design, and still reads 23.8 TB a day, because corrections were handled by starting again. **Design how wallet state is kept and corrected first, then the tables that make that cheap.**

---

### 8.4 A. Wallet data ownership

RECOMMENDATION. Thirteen kinds of wallet data. They differ in who writes them, whether they change, how they are read and how long they must live. Storing two of them in one table, or giving all of them one physical recipe, is what the audit found.

| # | Kind | Changes? | Owner | Read pattern | Rebuildable from | Notes from our evidence |
|---:|---|---|---|---|---|---|
| 1 | Raw transaction archive | Never | The ingest process | Whole ranges, rarely, in bursts, by a background job. Minutes are acceptable | The provider (costs credits) | Solana kept it in a point-read layout: 273 MB per page. Store once per transaction, not per wallet. Give it its own layout, retention and possibly its own store |
| 2 | Normalized immutable events (a transaction's effect on a wallet, one row per asset movement) | Only when the parser changes | The decoder | By wallet in chain order; by wallet and asset | The archive (1) | Version the decoder. Keep these narrow: no payload, bytes for identifiers |
| 3 | Wallet activity (the feed a user scrolls) | Derived | A view or the same table as 2 | Newest N for a wallet | 2 | Often the same rows as 2 in the same order. Do not build a second table until a read needs another order |
| 4 | Wallet-token totals (bought, sold, counts, fees per wallet per token) | Additive | Engine-summed from 2 | By wallet; by (wallet, token); by token | 2 | Sums need no read before write. Robinhood's `token_trader_stats` is this, sorted by token |
| 5 | Current balances | Additive | Engine-summed signed changes | By (wallet, token); by wallet; by token | 2 or transfers | Robinhood's `balances`, sorted by token. Verified at 181 million rows |
| 6 | Transfers | Never | The decoder | By wallet or by token, as a history | The archive | An event table only if a screen reads individual transfers. Robinhood built none: about 90 GB for no reader (ESTIMATE) |
| 7 | Portfolio summary (the card: totals, win rate, last active) | With every event | **One** process | One point read per wallet, constantly | 4, 5, 8 to 10 | Small rows, small granules. No large JSON in the row that is checked |
| 8 | Cost basis | Order-dependent | The fold | With the position | 2, replayed in order | Weighted average is integer arithmetic and bounded. This is where order starts to matter |
| 9 | Lots (FIFO queue) | Order-dependent, unbounded | The fold | With the position | 2 | The Solana code stops at 512 rows. Decide a bound and what happens beyond it |
| 10 | Realized PnL | Order-dependent | The fold | With the summary and per position | 2 and prices | Depends on 8 or 9 and on historical USD rates |
| 11 | Unrealized PnL | Not stored | Computed at read | | Open positions and current prices | Storing it would mean rewriting every position on every price move |
| 12 | Historical portfolio snapshots | Append | A scheduled job or the fold | By wallet and time | The fold, replayed | Only if a product screen shows history. Decide the grain (the Solana tracker uses 15-minute buckets) |
| 13 | Checkpoints and replay metadata | Append | The fold | By wallet: newest at or before a position | The fold | The missing piece on Solana. Section 8.6 |

Ownership rules that follow from the findings:

| Rule | The finding behind it |
|---|---|
| One writer per summary. If two processes can write a wallet's summary, every write needs a guard read | Writer, walker and API all wrote summaries; 1.77 million guard reads a day |
| Everything that changes the ledger must be visible to whatever maintains the summary | The per-trade path skipped history, gap-fill and re-parsed rows |
| Order-independent facts (4, 5) are stored as sums. Order-dependent facts (8 to 10) are stored as state with a position | Sums need no guard. State needs a position and a checkpoint |
| The archive (1) and the ledger (2) are separate designs | Same engine, key, partition and merge cap on Solana, for opposite read patterns |
| Enrichment (token names, prices fetched from outside) is kept apart from chain-derived facts | It cannot be rebuilt from the chain |
| A large wallet is its own design case with a stated threshold | 10 wallets hold 57.9% of rows; 697 exceed the in-memory limit |

### 8.5 B. Wallet accounting semantics

RECOMMENDATION. These must be written down before any wallet PnL is implemented. On Solana the cost formula was written three times in the API, and average cost and FIFO coexisted (CODE). On Robinhood, "trader" had three meanings and gross and net were mixed (CODE). Each row below is a definition that changes numbers.

| Topic | What must be decided | What our evidence says |
|---|---|---|
| Buy and sell | Which asset movements are a trade, and from whose point of view | The Solana parser has ten classes: trade, token swap, transfer, airdrop, fee only, failed, conversion, liquidity, mint or burn, unknown. One parser version changed "an NFT sale is not a token trade" |
| Transfers in and out | Do they change cost basis? At what price? | A transfer in with unknown cost: the Solana parser has a rule "unknown-cost proceeds leave realized" |
| Mint and burn | Supply events or wallet events | Robinhood: holder figures exclude the zero address |
| Fees | In cost basis or separate; network fee, venue fee, creator tax, tips, rent | Robinhood stores amounts gross with `fee_raw` and `tax_raw` beside them and a `fee_known` flag |
| Bridge movements | A transfer, a trade, or nothing | Not examined in this project. UNKNOWN |
| Multi-hop swaps | One trade or several legs; which leg prices it | Solana: a "paired route" rule; a swap can be valued from a market trade, and a late market row then changes an old valuation with no ledger change |
| Router and beneficiary | Whose wallet is credited | Robinhood decision 3: the venue's named beneficiary, else the sender. Store both |
| Token decimals | Applied where and when | Robinhood: raw integers stored, decimals applied at the API. A late decimals value rewrites nothing |
| Historical USD valuation | Which rate, from which minute, fixed when | Robinhood: the previous closed minute's on-chain rate, fixed on the trade at write. Solana: four minute series with different rules; one repair once priced fills at the rate of the day it ran, 2% off |
| Missing prices | What to store and show | Never guess. Store "no rate" and show unknown. Solana withheld 37,445 rebuilds in 6 days because a rate was not final: decide whether native figures can be served while USD figures wait |
| Cost-basis method | Weighted average, FIFO, or both | Weighted average needs only bounded state. FIFO needs a lot queue that can grow without bound |
| Partial fills | One trade or several | Robinhood: one row per swap event |
| Airdrops and other non-trade movements | Cost zero, cost at market, or excluded | A product decision |
| Deferred settlement | A sell valued by a later fill | Solana: a "gasless sell" is valued by a fill up to 120 seconds later and can be unpaired |
| Liquidity-pool positions | Their cost | Solana: "its cost is in history that no stored row keeps" |
| Parser corrections | What a version change invalidates | Solana: every version bump marks every wallet's rows stale. 13 versions in 30 days |

**Do not assume every wallet feature needs full lot-matched accounting.**

| Feature | What it actually needs |
|---|---|
| A wallet's trades in a token; "top traders" of a token; buys, sells and average cost per holder | Additive totals per (token, wallet). No fold. Robinhood serves these from `token_trader_stats` |
| Current holdings | Summed balance changes |
| Average-cost realized profit | Four sums, computed at read |
| Win rate per position, exact realized profit with FIFO, tax lots | An ordered fold with state |
| A profit calendar | The fold plus time buckets |

Start from the cheapest representation that answers the screen. Add the fold only for the features that need order.

### 8.6 C. Checkpointing and resumability

RECOMMENDATION, built from the Solana gap and from what was TESTED on Robinhood for token state.

**Why it is essential.** Without a stored point to resume from, the cost of any correction is the size of the wallet, not the size of the correction. On Solana that was about 7,300 GB a day.

| Requirement | What it means | Evidence |
|---|---|---|
| Durable progress | The position a state reflects is stored with the state, not in memory | Solana: the rebuild queue, the gap reconciler's position, the in-memory wallet state and the fold cache are all lost on a deploy. Robinhood: the checkpoint and every state row survive a restart (TESTED) |
| State and checkpoint are one fact | Write the position in the same row as the state, or in the same insert | Robinhood `token_state.as_of_block` and `as_of_log_index`: "the row is the checkpoint". Solana writes positions first and the head last into the other of two slots, so a half write is invisible, and still needs a guard read |
| Bounded replay | Keep a history of checkpoints, so a correction at height H replays from the newest checkpoint at or before H, for the affected assets only | Solana keeps one checkpoint per wallet at one point in time. That is the gap |
| Late events | An event below the head triggers a replay from before it, not a rebuild from zero | Solana: refused, then a full rebuild |
| Gap filling | A filled range (H1, H2) replays from H1 for the assets that moved in it | 99,513 gap-fill jobs in 6 days each queued a full rebuild |
| Reorganisations | Either write only confirmed data (Solana writes after the slot is confirmed), or keep a repair that restores state from the last row before the fork | Robinhood: TESTED once on 28 million rows |
| Parser-version changes | Version the decoder. Know which rows the new version reads differently. Re-parse those, then replay from the earliest affected position | Solana re-parses every wallet in full |
| Restart recovery | A restart reads state. It does not replay history | Robinhood: two reads at boot, then one read per token on first use. Solana: every trading wallet is seeded again from its whole ledger |
| Idempotency | Applying the same event twice changes nothing. The position on the state row gives this for free: skip any event at or before it | Solana ledger writes are idempotent; summary writes are not |
| Full rebuild | Must stay possible, and be the exception. Run it on purpose on a schedule so it does not rot | Robinhood: recount of one token from its trades (the busiest: 20 million synthetic rows in 922 ms) |
| Hold work until it can succeed | Do not compute a result and discard it | 37,445 rebuilds computed and withheld |
| One owner per wallet at a time | A claim that every pod honours | Two walkers and two API pods could each process one wallet |
| Label every refusal with its reason | So the incremental path's failure can be diagnosed | The counters have outcomes and no reasons |

**The correctness limit.** Cost basis depends on order. A replay must start before the earliest affected row for each asset, and a wrong patch is silent. The Solana code lists ten cases it refuses to patch. That caution is right. The error is in what follows the refusal.

**What cannot be advanced from the previous state alone** (CODE): a transaction inserted below the head; a parser change; a liquidity-pool leg; a deferred-settlement sell; a swap valued from a market trade; an unsettled rate; a sum that must be reduced (the stored aggregates add but do not subtract). Each needs a bounded replay, not a patch.

**The rule to carry forward:** a wallet tracker must never reread years of history because a small correction occurred.

### 8.7 D. Wallet physical layout

RECOMMENDATION, with every number labelled.

**Why sorting by wallet is not sufficient.** The Solana tables were sorted by wallet and still paid:

| Cost | Cause | Number (MEASURED) |
|---|---|---|
| A floor on every read | About 30 parts x 2,048 rows, because of the 16 GiB merge cap in one partition | 61,105 rows to return one number |
| A floor that grows | Part count = table size / 16 GiB | |
| CPU per read | `FINAL` merging about 30 sorted streams of 44 to 46 columns | 173 ms per page |
| Bytes per row | 128-bit columns, text signatures, JSON in the row | 273 MB per archive page |
| Seven orders of magnitude of key size | Median 18,295 rows; largest 190 million | 10 wallets hold 57.9% of rows |

**The levers on the floor, each with its cost** (from `wallet-tracker/06-read-floor.md`; none was benchmarked on these tables):

| Lever | Effect | Cost | Evidence |
|---|---|---|---|
| Fewer parts (a larger merge cap, or merging settled ranges) | Linear | Merges rewrite more data and need more free disk. `wallet_tx` already merges 18.8 bytes per byte inserted | MEASURED ratio |
| Smaller granule | Linear: 2,048 to 256 is 8 times | A larger index in memory: 786,000 marks would become about 6.3 million (INFERRED) | `cohorts` 12 times on Solana |
| A per-part filter on the wallet (bloom) | Skips parts that do not hold the wallet. Large for small wallets, nothing for wallets present in every part | Index bytes and insert CPU | `transfers` on Solana; Robinhood `trades` at 13 and 51 parts |
| Keep wide columns out of the row that is read | The floor stays; its price falls | A second table or a second read | 25 times on the summary head |
| Partition by a hash bucket of the wallet | Each lookup touches only its bucket's parts | More parts per insert; data never settles. Rejected twice in this project on that ground, never measured | Not measured |
| Time partitions with closed ranges merged to one part | A wallet active in N months touches about N parts plus the open month | A wallet tracker reads whole histories, so a long-lived wallet still touches every month | Robinhood `trades`: 13 parts for a token active in every month |
| Fewer calls | Does not change the floor. Pays it less often | Application change | The larger factor on Solana |

**Representations compared.** Every additional one must be justified by measured query benefit against storage, write, merge and correction cost.

| Representation | Sort key | Serves | Does not serve | Cost evidence |
|---|---|---|---|---|
| Wallet history | (wallet, position) | A wallet's activity feed; a fold over one wallet | Anything by token | Solana `wallet_tx`: 193 GiB for 1.6 billion rows, 68.9% of it text signatures |
| Wallet-token lookups | (wallet, token) | "What does this wallet hold; its totals per token" | Top traders of a token | Robinhood ESTIMATE: copies of totals and balances sorted by wallet, part of the 35 to 85 GB for three copies |
| Token-wallet lookups | (token, wallet) | Holders tab; top traders; per-holder totals | A wallet across tokens | Robinhood MEASURED: `balances` 4.31 GiB, `token_trader_stats` 5.16 GiB at full chain |
| Trades by token, filtered by trader | (token, position) plus a bloom filter on trader | A wallet's trades in one token | A wallet across tokens; a wallet present in every granule of a busy token (about 750 ms on 20 million trades) | Robinhood MEASURED: index 1.6% of the table |
| Trades by (token, trader) | (token, trader, position) | The same, without the heavy-wallet weakness | Chain-order reads of a token | Doubles the trade table: 25 to 55 GB (ESTIMATE). Not built |
| Precomputed summary | wallet | The card | Anything that needs order or history | Cheap to store; the cost is keeping it correct (sections 8.2, 8.6) |
| A projection in place of a copy | | Same as a copy, maintained by the engine | | One production data point: `creates.p_by_creator` is 394 MiB on a 1.95 GiB table, about 20%. An OCTOBER note records a trader projection on trades as +155% bytes (not re-measured). Not tested in this project |

What a second copy costs at insert time (MEASURED on Solana): a plain copy view of every trade into another order is 6.0 ms per insert, 104 seconds a day. It also doubles merges for that data and must be included in every correction and every reorganisation repair.

**A layout for the archive, separately.** The archive is read as a whole range per wallet, rarely. The five options the audit compared (none tested):

| Option | Read cost of a re-parse | Write path | Consistency risk | New operational surface |
|---|---|---|---|---|
| A. As is | High and rising | Slowest insert, largest merges | None | None |
| B. A table shaped for range reads (few large parts) | Lower (not measured) | Larger merges | None | A one-time rebuild of 597 GiB on a disk with 745 GiB free |
| C. Split the wide body from the small columns | Unchanged: the reader needs the body for every row | Two inserts | Low | More tables. It answers a problem the table does not have |
| D. Object storage with an index | Sequential, no floor (not measured) | Batching in the live writer | Real: two stores with no shared transaction | Significant |
| E. Cold tier or expiry | The floor stays; reads become remote | Unchanged | None; expiry loses free re-parse | Merge before moving, or the floor is frozen at its worst |

What the evidence does not support: "object storage is better" as a starting assumption; splitting wide from narrow columns; deleting the archive.

**Large keys.** Decide a threshold and two paths that must agree. Test both against each other. On Solana the large-wallet path ran 15.2 million times in 6 days and advanced 122 times.

### 8.8 E. Wallet testing

RECOMMENDATION. The Robinhood method (sections 12 and 13) applied to wallets. Nothing here was run for wallets.

**Which wallets to benchmark.** Pick by rank of row count, not by convenience, the way tokens were picked in section 4.3.

| Class | How to pick | Solana reference size |
|---|---|---:|
| Median wallet | 50th percentile of row count | 18,295 rows |
| Heavy wallet | 90th and 99th percentile | 193,382 and 1,429,403 |
| Largest wallets | The top 10 by rows | Up to 190,134,843 |
| Long history | Oldest first transaction, with activity in every period: it is in every part | |
| Short and bursty | Many rows in a short time: it is in few parts | |
| A wallet at the in-memory threshold | Just below and just above | 196,607 rows |
| A synthetic wallet beyond the largest real one | To find where a design breaks | Robinhood used a synthetic 20-million-trade token for the same purpose |

**What to record for each read**, warm and cold: rows read, rows returned, bytes, parts selected, granules selected, time, CPU, memory. Then repeat after a merge to the steady-state part count. A result measured at one part count is a result for that part count.

**Reads to cover:** the summary point read; newest activity page; an old activity page; holdings; totals per token; one token's trades for the wallet; a full fold; a bounded replay from a checkpoint; the write-side guard, if one exists.

**How to prove balances, totals and PnL.**

| Value | Independent reconstruction | Pass condition |
|---|---|---|
| Balance of (wallet, token) | Sum the transfer events for that pair straight from the raw archive, by a query that shares no code with the writer | Equal for every pair in a sample, and for every pair of the test wallets |
| Against the chain | The contract's own `balanceOf` at a known block, for a sample | Equal, except for token kinds the design excludes (rebasing tokens), which must be flagged and not silently wrong |
| Totals per (wallet, token) | Recount from the trade events | Equal |
| Event counts | Rows in the ledger against rows decoded against the archive manifest | Equal per block range |
| Realized PnL | A reference implementation of the same accounting rules, run over the raw events in order, written separately from the production fold | Equal to the last unit for integer arithmetic. State the tolerance for anything in floating point |
| Incremental against full | Advance state event by event, and separately fold from zero | Identical. The Solana code tests this in memory; it was not proven on live ClickHouse (INFERRED) |
| Replay from a checkpoint against full | Insert a late event, replay from the checkpoint before it | Identical to a fold from zero |
| Two paths | The large-wallet path against the normal path on a wallet near the threshold | Identical |
| USD figures | The stored rate per trade against the rate table; a sample against an external price | State which is being proven. Robinhood proved internal consistency only |

**Failure tests** (the wallet versions of section 12.4): the same event delivered twice; a late event below the head; a gap filled; a parser version bump on a subset of rows; a restart in the middle of a summary write; two workers on one wallet; a rate that settles late. After each: state equals a fold from zero, and the rows read are proportional to the correction, not to the wallet.

**The pass condition that matters most:** after a small correction, rows read are bounded by the correction. That single measurement would have caught the Solana design.


---

## 9. ClickHouse physical design

For each topic: what it controls, why it matters, when it helps, when it hurts, what to measure, common mistakes, how to validate. Every claim is tied to something we measured or tested. Where we have no project evidence, the row says so. Those rows are general ClickHouse knowledge and must be checked against the documentation for the version in use.

Project facts used throughout: Solana production is ClickHouse 24.8.14.39, one node. The Robinhood tests ran on 25.3.8, one node.

### 9.1 The model to hold in your head

```
 insert  ->  one new PART per table per partition touched (sorted by ORDER BY, split into GRANULES)
 merges  ->  background: several parts of ONE partition become one larger part
 read    ->  partition pruning -> for each remaining part: primary index picks granules
             -> skip indexes drop granules -> read whole granules, only the columns asked for
```

| Term | Meaning |
|---|---|
| Part | One immutable, sorted chunk of a table, created by an insert or a merge |
| Granule | A run of `index_granularity` rows inside a part. The smallest unit that can be read |
| Mark | The index entry for a granule: the key value of its first row and where it starts in each column file |
| Primary index | One mark per granule, kept in memory. It is sparse: it knows where a key would be, not whether it is there |
| Skip index | A small summary per granule (or per N granules) of some column: a bloom filter, a min and max, a set. It can prove a granule does not match |
| Partition | A group of parts that share a partition key value. Parts never merge across partitions |

The one formula:

> **rows read = (parts that survive partition pruning and whose key range includes the key, minus parts a skip index rules out) x rows per granule + the key's own rows**
>
> **bytes read = rows read x bytes per row of the columns selected**

Everything in this section moves one of those factors, and most levers move a write-side cost in the other direction.

### 9.2 Engine selection

| Engine | What it does | We used it for | Evidence |
|---|---|---|---|
| `MergeTree` | Keeps rows as inserted | Immutable events: `trades`, `token_events`, `blocks`, raw tables, control logs | No `FINAL` on any read. Duplicate protection comes from the insert token |
| `ReplacingMergeTree(version)` | At merge time, keeps the row with the highest version per key | Current state and registry: `token_state`, `token_board`, `tokens`, `token_meta`, `pools`, `cohort_members` | A point read uses `ORDER BY version DESC LIMIT 1` and needs no `FINAL`. Only `token_board` (a list) is read with `FINAL`: 38,453 rows in 34 to 38 ms |
| `AggregatingMergeTree` with `SimpleAggregateFunction` | At merge time, combines rows of one key (sum, min, max) | `balances`, `token_trader_stats` | Reads use `sum(...) GROUP BY`, correct merged or not |
| `AggregatingMergeTree` with `AggregateFunction` states | Same, for functions that need state (`argMin`, `argMax`) | Bars: open and close by chain position | States are heavy: 45% of Solana `candles_1s` at ratio 1.4; 121.5 bytes a row on Robinhood `candles_1m` |

| | |
|---|---|
| What it controls | What a merge does with rows that share a sort key, and so what a reader must do to see one row per key |
| Why it matters | A replacing or aggregating engine defers work to merges. Until a merge happens, the reader sees several rows per key |
| When it helps | State with one writer; additive facts; bars |
| When it hurts | `FINAL` on a large table with many parts: Solana wallet pages spend 173 ms of CPU merging about 30 streams. Versions in different large parts that never merge: 129 distinct rows stored 387 times. A sum engine double-counts a repeated insert |
| What to measure | CPU per read with and without `FINAL`; rows per key before merges; whether old versions ever collapse at the steady-state part layout |
| Common mistakes | A replacing engine on event rows "for safety", which moves de-duplication to every read. Partitioning a replacing or summing table by time, so a key never meets itself. A plain maximum or sum for a value that needs correcting downward. Using the version column for six different meanings (found on Solana) |
| How to validate | Insert the same key in several parts and read without `FINAL` using the query the application will use. Run a merge and compare. For sums: insert negative and positive rows and merge (our test T7) |

### 9.3 ORDER BY, partitioning, granularity, parts and merges: one decision, not five

These interact. Decide them together, per table, from the lookup pattern.

| Choice | Lowers | Raises |
|---|---|---|
| Sort by the readers' filter column | Rows read (41 to 158 times on Solana) | Cost for any reader that filters on something else (block-range reads 33 to 53 times worse) |
| Wider partitions (month, or none) | Parts per key, so the read floor | Merge work per inserted byte (5 for day partitions; 8 to 27 for month or none) and the free disk a merge needs |
| Narrower partitions (day) | Merge work; cost of dropping old data | Parts per key: a token's 30-day read opened about 165 parts |
| Merging a closed partition to one part | The floor for every key in that partition | One large rewrite (770 seconds for about 26 GiB on Robinhood) |
| A merge cap (maximum part size) | Free disk a merge needs | Part count grows with the table for ever (Solana: size / 16 GiB) |
| Smaller granules | Rows per granule, so the floor | Index memory, in proportion |
| A bloom filter on the leading key | Parts read for keys that are in few parts | Index bytes and insert CPU; nothing for keys present in every part |
| Larger, fewer inserts | New parts, so merge work and the transient part count | Freshness of polled reads; rows lost if the buffer is not durable |
| Fewer materialized views | Parts per insert and insert time | Work moved to read time or to the application |

#### ORDER BY and the primary key

| | |
|---|---|
| What it controls | The physical order of rows in every part, which granules a filter can skip, and how well columns compress |
| Why it matters | It is the largest single lever on read cost, and it cannot be changed without rebuilding the table |
| When it helps | The leading column is what readers filter on by equality. Following columns give the order readers want (chain order inside a token gave the tape, the bars and the early-buyers list for free) |
| When it hurts | Any reader whose filter is not a key prefix. A second key column is not a prefix: a signature lookup on a (slot, signature) key read 85,009 rows to return 9 |
| What to measure | Per reader: share of bytes by filter column (section 4.2). Rows read against rows returned. `EXPLAIN indexes = 1` granules selected against total |
| Common mistakes | Sorting by arrival order. Trusting a skip index to stand in for a sort order (it removed 5 of 3,141 granules for a busy token). Putting a constant column first (`chain` with one value). Ending the key with a random identifier when the processing order is something else (Solana: key ends in `signature`, the fold re-sorts by `tx_index`) |
| How to validate | List every reader with its filter, weighted by bytes. Benchmark each on the candidate key across the key-size range, including the system's own jobs |

A side effect worth designing for: the leading key column compresses to almost nothing (ratio 219.8 for the token column when sorted by token, against 5.7).

#### Partitioning

| | |
|---|---|
| What it controls | Which parts can merge with each other, what can be dropped or moved as a unit, and coarse pruning by the partition expression |
| Why it matters | It sets the steady-state part count per key and the merge work |
| When it helps | Dropping whole ranges (raw data per 1,000,000 blocks matched the archive's folders, so "export, verify, drop" is one partition operation). Bounding what a repair has to touch (the newest month). Letting closed ranges settle into one part |
| When it hurts | Day partitions on a table read by key over long ranges. A partition key with one value removes nothing. Time partitions on a replacing or summing table: one row per partition per key for ever |
| What to measure | Parts per partition in steady state; parts a typical key's read selects; merged bytes per inserted byte from `system.part_log` |
| Common mistakes | Letting day partitions do the job of a sort key. Using a TTL to drop data whose safety depends on something else: we drop raw partitions only after a verified export, because "a TTL cannot know whether the export succeeded" |
| How to validate | Load a realistic span, wait for merges, then count parts selected per read for small and large keys |

#### Index granularity

| | |
|---|---|
| What it controls | Rows per granule: the minimum read per part and the size of the primary index |
| When it helps | Point lookups and short ranges. We used 256 for one-row-per-key state, 512 for trades, 1,024 for bars, balances and totals |
| When it hurts | Tables that are only range-scanned (we kept 8,192 on `blocks` and the raw tables), or billions of rows where the index must fit in memory |
| What to measure | Rows read per point lookup; marks per table. ESTIMATE from our model: 32 bytes per mark for `trades`, so 16 to 32 MB at 0.25 to 0.5 billion rows and about 320 MB at 5 billion |
| Common mistakes | Leaving the default on a state table with large JSON rows: a granule of 8,192 rows of 3.4 KB is about 28 MB |
| How to validate | Solana: `cohorts` from 8,192 to 256 took a lookup from about 41,000 rows to 3,425. Robinhood: header state read 256 to 511 rows |

#### Parts and marks

| | |
|---|---|
| What they control | The other factor of the floor |
| What to measure | `system.parts`: active parts per table and per partition, rows per part, parts under 1,000 rows. `system.query_log`: `SelectedParts`, `SelectedMarks`. The test "granules read equals parts read" tells you a read is paying the floor |
| Common mistakes | Benchmarking right after a bulk load and calling it steady state, or right after `OPTIMIZE FINAL` and calling it production. We report both: 51 parts and 15 parts |
| How to validate | Record parts selected with every benchmark figure |

#### Insert batching

| | |
|---|---|
| What it controls | New parts created, so merge work and the transient part count; freshness |
| Why it matters | Solana creates about 1.08 million parts a day. `wallet_card` merges 150 times its inserted bytes |
| When it helps | One insert per table per time window. Robinhood live: 12 inserts per 2-second window; ClickHouse took 44 ms per window. Backfill: windows of 100,000 blocks |
| When it hurts | Batching delays durability. A cursor batched for a second can be a second stale |
| What to measure | Inserts and rows per insert per table per day; new parts per day; insert p50, p95, p99 |
| Common mistakes | One insert per event into a table that holds one row per key (177,131 inserts a day for 161 rows). An unbounded queue in front of the insert task |
| How to validate | Run at peak write rate for days and watch active parts and merge backlog. **We did not do this** (section 20) |

#### Merge behaviour

| | |
|---|---|
| What it controls | How fast small parts become few large ones, and what that costs in CPU, I/O and free disk |
| Why it matters | Reads improve only as fast as merges happen. A merge writes the new part before dropping the old ones |
| What to measure | Merged bytes per inserted byte per table; merge seconds per day; longest merge; free disk against the largest part |
| Common mistakes | A cap on part size chosen when the table was small. Moving parts to a cold tier before they are merged: 869 parts under 1,000 rows on Solana's Blob tier, never merged again |
| What we do not know | Collapsing tables (`balances`, `token_state`) should merge more cheaply than the measured ratios, because many rows become one. HYPOTHESIS, not measured |
| How to validate | `system.part_log` over at least a week of realistic writes |

### 9.4 Skip indexes

| | |
|---|---|
| What they control | Whether a granule (or a part's whole key range) can be ruled out without reading it |
| When they help | A bloom filter on the **leading key**, per granule, lets a part that does not hold the key be skipped. Solana `transfers`: 2,048 rows for a small token. Robinhood `trades`: 512 rows in 1 part of 13 for real tokens. A min-max index on a column that rises along the key (time inside a token): a 1,000-second window read 47 of 39,082 granules. A bloom filter on a second column (`trader`): 20.0 million rows down to 362,496 for a light wallet |
| When they do not help | A key present in every granule: the trader filter did nothing for a wallet with 1% of a token's trades. A busy key on a table sorted by something else |
| What to measure | Granules selected with and without the index, for a small key, a large key and a heavy second-column value. Index size (26 MiB on a 1.64 GiB table, 1.6%) |
| Common mistakes | Treating a skip index as a substitute for the sort key. Adding one without testing the case it cannot help |
| Not measured by us | The insert cost of the indexes |
| How to validate | Run each read with the index ignored and with it used, and compare |

### 9.5 Data types

| Topic | Rule we used | Evidence | When it would be wrong |
|---|---|---|---|
| Addresses and hashes | `FixedString(20)` and `FixedString(32)`. Text only at the API edge | 605 GiB of text signatures on Solana. 72.9 against 114.5 bytes per trade | Never for fixed-length identifiers. Every reader and writer must encode and decode |
| Amounts | The chain's own width as raw integers: `UInt256`, and `Int256` for signed changes | Old code rejected values above 2^128 and lost the trade. 18% of a small sample exceeded 2^64 | A chain whose amounts fit 64 bits. Solana's 128-bit columns holding 64-bit values are 311 GiB uncompressed |
| Decimal precision | No `Decimal` type. Raw integer amounts, `Float64` price per raw unit (about 15 significant digits), token decimals applied once at the API | A late decimals value rewrites nothing | Money sums that must be exact in display units: sum the raw integers, not the floats. Our parallel and sequential loads differed in the last float digit until both used one expression |
| Nullable and unknown | No `Nullable`. Unknown is a `_known` flag or a documented zero. Absent topics are zero bytes plus a count column | A `Nullable` column is a second file and a branch on each read. Solana uses 8 in 1,903 columns | When zero is a legal value and there is no flag: then you have stored a lie. The flag is not optional |
| `LowCardinality` | For a slug with a few dozen values (`launchpad`, about 63) | Solana has 232 `LowCardinality(String)` columns and 18 `Enum8` | No project measurement compares the two. `Enum8` for a closed set the decoder owns; `LowCardinality(String)` when values arrive from outside |
| Time | `DateTime` (seconds) where the source has seconds | Solana stores millisecond types that always hold whole seconds | A source with real sub-second time |
| Counters | The narrowest width the value range allows | `UInt64` used uniformly on Solana with no range check (INFERRED) | |

How to validate types: before choosing a width, read the real range. On a billion-row table do it on **one part** (`WHERE _part = '...'`). Our whole-table cardinality query is the cautionary tale in section 13.6.

### 9.6 Compression codecs

| | |
|---|---|
| What it controls | Bytes on disk and bytes decompressed per granule read |
| Rules we used | `Delta` or `DoubleDelta` plus ZSTD for values that rise along the sort key (block number, time). `T64` plus ZSTD for small integers. ZSTD(1) for addresses. No compression for a column of random bytes in random order (the transaction hash), because it cannot compress and the attempt costs CPU |
| Evidence | Section 4.8: 7.2 to 26.1, 5.2 to 14.5, 1.7 to 2.4. And sort order beats any codec: 5.7 to 219.8 |
| When it hurts | Delta coding on a column that jumps (heights across wallets inside one part gain less than on a time-sorted table). High ZSTD levels on a column read by every query: Solana's archive body at ZSTD(6) costs 361 ms of CPU per page |
| What to measure | `system.columns`: compressed and uncompressed bytes per column, and each column's share of the table |
| Common mistakes | Leaving the server default everywhere (1,736 of 1,903 columns). Reading only the compressed size: a read processes the uncompressed width |
| How to validate | Load real data and read `system.columns`. Our estimate of bytes per trade was 95 to 110; measured 72.9 |

### 9.7 Wide and narrow tables, and large payloads

| | |
|---|---|
| What it controls | Bytes per row read, and how many lookups a screen needs |
| Wide is right when | Every reader of the key wants most of the columns: one `token_state` row replaced the 11-table cold read |
| Narrow is right when | A large payload sits beside small fields that are checked constantly. Split, or read in two steps |
| Evidence | 6.63 MB to return 0.2 rows from two JSON columns; 0.26 MB for the key-only check. `card_positions` 19.8 to 2.2 GB an hour after "keys first, then payload" |
| The counter-example | Splitting the archive body from its small columns would help nobody: its one reader needs the body for every row. **Split by reader, not by column size** |
| Common mistakes | Selecting 43 columns to compare a position and a version. Carrying 8 columns with no consumer on 300,000 reads a day |
| How to validate | `system.query_log` column usage: 79 of 311 wallet tracker columns were read by no query in 6 days |

### 9.8 TTL and retention

| | |
|---|---|
| What it controls | When rows or column values are removed, at merge time |
| What we used | A row TTL on `token_board` as a storage bound (7 days after last activity). A column TTL that clears block hashes after 90 days (TESTED, T8: a 200-day-old hash was zeroed, a 1-day-old one kept). 30 and 14 days on control logs |
| What we refused | A TTL on raw data whose deletion depends on a verified export |
| Common mistakes | No retention rule at all on an input archive: Solana's grows about 12.9 GB a day. Using a TTL as a product rule: board eligibility is a WHERE clause; the TTL only bounds storage |
| Not observed | The `token_board` TTL removing rows over days |
| How to validate | Insert old and new rows, force a merge, read |

### 9.9 Materialized views

| | |
|---|---|
| What they control | Extra tables filled by the server on each insert into a source table |
| When they help | A second sort order of the same rows (6.0 ms per insert on Solana). Additive rollups that every reader needs (bars, per-trader totals) |
| When they hurt | Aggregations with heavy state at fine grain: four 1-second candle views are 80% of view time. Each view also makes one more part per insert and one more table to merge |
| The trap we hit | **A materialized-view target is its own table for insert de-duplication.** A retried insert was dropped from the source and counted twice in three targets until each target had its own `non_replicated_deduplication_window` (TESTED on 25.3.8) |
| Other traps | A view is created with the schema, before any data. The old Robinhood code created views by a manual pass with the indexer stopped. Views chained on views (Solana: 10 views feeding 7 more) multiply the fan-out |
| What to measure | `system.query_views_log`: seconds per day and per insert, rows written, per view. Rows written elsewhere per source row (3.9 on Solana) |
| How to validate | The retry test in section 12.3. A recount: the aggregate's totals against the source's row count |
| Rule | Everything a view derives must be rebuildable from its source with one `INSERT SELECT`, scoped to a key or a range |

### 9.10 Projections

| | |
|---|---|
| Status | **Not tested in this project.** Considered as alternative C for the trade table and not chosen |
| What we know | One projection exists in Solana production: `creates.p_by_creator`, 394 MiB on a 1.95 GiB table (about 20%). An OCTOBER design note records a trader projection on trades as +155% bytes; not re-measured |
| The concern we recorded | Lightweight deletes on a table with projections need a specific setting on 24.8 and rebuild the projection (from our design notes; not tested) |
| Guidance | Treat a projection as a second copy stored inside the part: same storage and merge cost as a copy, different operational behaviour. Benchmark it against a plain copy view before choosing, and test the delete and repair path with it |

### 9.11 Replication

| | |
|---|---|
| Status | **No project evidence.** Both servers are single-node and unreplicated. Solana production has no backups (recorded in the earlier program) |
| What changes with replication, to be verified in the documentation | The de-duplication setting we rely on is the non-replicated one; replicated tables have their own window setting and semantics. Every result in section 12.3 must be re-run on a replicated table before it is trusted there |
| Guidance | If a schema will ever run replicated, run the retry, restart and view-target tests on a replicated test cluster first |

### 9.12 Object storage and tiered storage

| | |
|---|---|
| Evidence | Solana `trades`: 476.5 of 522.3 GiB on a Blob tier in 1,713 parts. Parts moved there are not merged again: 869 parts under 1,000 rows. So the read floor is frozen at its worst for cold data |
| Used on Robinhood | Not as a ClickHouse disk. The raw archive is Parquet in Blob, read directly by ClickHouse for the backfill (181 million balance rows from 1.97 billion transfers in 11.4 minutes on a 16 vCPU node) and for counting |
| Rule | Merge data to its final shape **before** it moves to a cold tier |
| Trade-off for an archive in object storage (not tested) | Removes the part floor for sequential reads; adds a second store with no shared transaction to the write path |

### 9.13 Query settings and memory limits

| Setting or behaviour | What we saw | Lesson |
|---|---|---|
| A memory cap on a reader | A restart catch-up failed at a 2 GiB cap after a re-sort (REHEARSAL). Whole-wallet reads of 3 to 4 GiB killed 2 GiB pods (CODE) | A layout change can turn a bounded read into an unbounded one. Test the system's own readers |
| `max_execution_time` | A 60-second default killed our archive counts; we set it to 0 for those statements only. A 2-second limit made a probe fail 859 times a day | A limit is a failure mode. Know which statements carry which limit |
| `max_result_rows` with overflow mode `throw` | Already on the wallet page statements | A read can enforce its own bound. A count before it is then an optimisation, not a safety need |
| A read-only session | Cannot carry a statement's own `SETTINGS` clause, and cannot kill a query | Plan audit queries for it |
| A query outlives its client | A query we stopped locally kept running on the server: 145.75 GiB in 175 seconds | On production, estimate first and read one part |
| `FINAL` | 173 ms of CPU per page over about 30 parts | Its cost is proportional to parts and columns |
| Per-user limits | The tracker's own limiter kept it under ClickHouse's per-user limits: 0 rejections | The absence of rejected queries says nothing about wasted ones |
| Version | Solana 24.8, tests 25.3 | A behaviour tested on one version is tested on that version |

---

## 10. Product and query validation method

How to decide what the schema must serve. This is the method of sections 6.2 to 6.4, stated so it can be reused.

### 10.1 Inventory, from both ends

| From the product | From the system |
|---|---|
| Every screen and every element on it | Every route and its SQL |
| Every poll interval and push channel | Every background job, loop and timer |
| What the user needs to see, and how fresh | Every boot read and every retry path |
| A reference product, if one defines "correct" | Every table, with its writers and readers |

Record for each read: leading filter, order, rows returned, how often, how fresh, who needs it.

### 10.2 Classify every use case

Required as it is; required, redesign; optional; redundant; unnecessary; uncertain. "Uncertain" goes to the product owner and gets **no table** until answered.

### 10.3 Find the requirement behind the query

| Symptom in the existing query | The likely truth | Our example |
|---|---|---|
| A fixed time window on a counter | A performance bound | 7-day board counters |
| A stand-in metric | The real metric was not available | Distinct traders in place of holders |
| A status or "is it loaded" read | Data was incomplete | Chart history status |
| A read of a whole history to return one row | The requirement is a running total | The header reading a token's whole trade history |
| A read before a write | A missing owner or a missing conditional write | Token card; wallet summary |
| A count before a read | A memory guard | Wallet page count |
| A loop between two services | State that one of them should own | The wanted-token set |

### 10.4 Ask product, one question at a time

Each question we asked had: the context, why it matters to the design, the options with their costs, and what we would assume meanwhile. Each answer was logged verbatim with what it changed. Nine questions settled the scope of 23 tables.

Two things product owners added that engineers had not: "unknown must never be displayed as zero", and "do not claim a pool type is supported until its reserve calculation is validated".

### 10.5 Validate the answers against a reference

Where a number has several meanings (liquidity, market cap, bonding percent), compare a real case against the reference product before storing a definition. One token settled four figures and overturned a comment in the code. One token is also the limit of that validation.

### 10.6 Write the access patterns before the tables

The physical design is derived from the table of read patterns, not the other way round. If a pattern has no table that serves it by a key prefix, either it needs a representation or it is not a requirement.

---

## 11. Ingestion and the write path

A fast read path does not prove the design. This section covers what to design and what to measure on the write side, and what our tests did and did not show.

### 11.1 The shape we used

```
 source (RPC, or Parquet archive)
   -> read a FIXED, ALIGNED window of blocks, in order
   -> check the hash chain
   -> decode every selected log in block and log order
   -> price (previous closed minute)
   -> update state in memory
   -> one INSERT per table, each with its insert token
   -> ingest_log rows -> checkpoint row
 live screen updates go from memory to Redis. They are never read back from the database.
```

| Property | Why |
|---|---|
| One ordered pass decodes everything | A launch is always seen before its trades. The old code dropped a trade on an unknown curve after 3 cycles |
| The window is fixed and aligned | A retry writes exactly the same rows |
| State carries its position | A replay cannot count an event twice |
| Sums for balances and totals | No read before write |
| The checkpoint is append-only | No read-modify-write of a cursor |
| The live push and the durable write are separate paths | The push follows the head for latency; the write follows a few blocks behind |

### 11.2 What to design, and what to measure for each

| Topic | Design question | Measure | Our evidence |
|---|---|---|---|
| Event ingestion | Is there one ordered decoder? What is the unit of commit? | Events per second in and out; rows per table per window | 20-block windows; 12 inserts per window |
| Historical backfill | Which tables need order and which do not? | Rows per second; wall time per phase; where the time goes | Section 14.6 |
| Live catch-up | Can the system close a gap faster than the chain produces? | Blocks per second processed against produced; lag over time | 6.5 to 8.5 against about 10: it could not, on the public RPC |
| Batch sizes | Rows per insert per table | Parts created per day; insert latency | Live: 44 ms per window for all tables. Backfill: 100,000-block windows |
| Concurrent writers | Can two writers produce the same key? Do workers write disjoint ranges? | Duplicate keys; failed workers | 6 trade workers on disjoint folders, 0 failures of 120; 8 state builders |
| Insert latency | p50, p95, p99 per table | `system.query_log` for inserts | Solana: 98 ms average and 1,581 ms p99 for the archive insert; 1,112 ms average for a trades insert with 17 views |
| Write amplification | Rows written elsewhere per source row; views per insert | `system.query_views_log` | Solana 3.9. Robinhood: not measured per view |
| Dependent materialized views | Does a retry reach them? Can each be rebuilt from its source? | The retry test | Section 12.3 |
| Retries | What is resent, and is it byte-identical? | Rows after a forced retry | TESTED |
| Partial insert failures | What state is the system in after a crash between table A and table B? | Kill between inserts; restart; compare | The insert token and `ingest_log` cover it by design. TESTED for a retry and across a server restart. **A kill between two specific inserts was not tested as its own case** |
| Duplicate events | From two sources, or twice from one | Count per key | Solana: replace by key plus a token |
| Idempotency | Is every write safe to repeat? | Same | Solana: ledger yes, summaries no |
| Reorg corrections | How are rows from a replaced block removed, and aggregates repaired? | The repair test | TESTED once, small |
| State updates | Row per touched key per window | State rows per window | ESTIMATE 20 to a few hundred |
| Merge pressure | Active parts, merged bytes, merge seconds | `system.parts`, `system.part_log` | **Not measured under days of live load** |
| Checkpoint progression | Lag in blocks and seconds; gaps | The checkpoint table | 8 to 9 blocks behind the head; commit a median 2.1 s after the block's own timestamp |
| Recovery after restart | What is read at boot; how long | Boot reads; time to first commit | Resumed from the checkpoint with the registry reloaded. The full registry is about 6.7 GiB in the process |

### 11.3 Write amplification: count it

For each source row, count: rows written to other tables, parts created, views run, and later merge bytes. Solana's numbers (3.9 rows, 17 views, 287,076 extra parts a day) were invisible until counted. For a new design, write this as a table before building:

| Per commit window | Robinhood design |
|---|---|
| Inserts issued | 12 |
| Tables that receive a part (views included) | About 15 |
| New parts per day | About 650,000 across all tables, 43,200 per table (ESTIMATE) |
| The lever if merges cannot keep up | Widen the window from 20 to 50 blocks: 2.5 times fewer parts, 3 seconds more staleness on polled reads |

### 11.4 Proving the system sustains chain throughput

Loading a historical dataset successfully is not this proof. A backfill uses huge batches, no state round trips and a big machine. Live ingestion uses small batches for ever, on the serving machine, with merges competing with reads.

| To prove | Test | Did we run it? |
|---|---|---|
| Steady state at the chain's peak rate | Replay the busiest day (early September: about 70 million logs a day against 8 to 10 million recently) through the live path at real time or faster, for days | **No.** Only hours of live running near the head, in a quiet period |
| Parts stay bounded | Active parts per table over time | No |
| Merges keep up | Merged bytes against inserted bytes; merge backlog | No |
| Reads stay fast while writing | The read benchmark during the write test | No. Reads were measured with the indexer stopped or idle |
| Catch-up after downtime | Stop for an hour, restart, measure blocks per second | Partly: started and stopped on purpose; the limit was the RPC |
| The peak single block | The largest block seen had 482 transactions | No |

**Design for the peak, not the recent average.** Our first estimate of recent activity (20 to 53 million logs a day) was taken from 2 blocks. The measured figure is 8 to 10 million: wrong by 2 to 5 times.

### 11.5 Tell an RPC or archive bottleneck from a ClickHouse bottleneck

Measure each stage's time separately, per window.

| Symptom | RPC or source | ClickHouse |
|---|---|---|
| Time per window | In fetch | In insert |
| Rate-limit responses | Present (HTTP 429) | None |
| ClickHouse insert time | Low | High, rising with parts |
| Node CPU during the load | Low | High |
| Adding parallel workers | Does not help past the provider's limit | Helps until merges or disk saturate |

Our measurements:

| Run | Finding |
|---|---|
| First live build | 61 RPC calls per 20-block window. About 16 s of RPC time per window. 1.1 blocks a second against about 10 produced. **The data was correct**; the source was the limit |
| Fixed build | 21 calls per window, batching and fetch-ahead. Caught up to the head: RPC 141 ms typical and 6.8 s at p95; ClickHouse 44 ms per window; indexer 15 MiB of memory and 0.005 of a core |
| With a socket as the "new block" signal | 521 headers in the first minute; commit a median 2.1 s after the block's timestamp |
| Catch-up from the archive's end | 6.5 to 8.5 blocks a second, 78 rate-limit responses in 150 seconds. The 1.6 million block gap did not close |
| Public endpoint | Limits by method call, somewhere between 32 and 100 calls a second |
| Sequential replay | In 5 minutes of `system.query_log`: 20,462 single-token balance reads (75 s) and 7,135 single-token state reads (80 s), against about 12 s for all inserts. **The fold's own per-key reads were the bottleneck, not the inserts** |
| Parallel backfill pre-pass | 49 of the first 95 minutes. It read one folder at a time and the node sat at 7% CPU: a serial read, not a ClickHouse limit |

Two lessons:

1. **The catch-up problem was RPC throughput. It was not a schema problem,** and it should not be read as one.
2. **Our own new code repeated the Solana pattern in the replay**: one round trip per key. `system.query_log` found it in five minutes. Check your own ingest path for per-key reads the same way.

### 11.6 Backfill design

| Question per table | If yes |
|---|---|
| Is it a sum, or otherwise independent of order? | Load by SQL straight from the source, in parallel |
| Does it need only lookups (registry, prices) that can be built first? | A pre-pass, then stateless parallel workers |
| Is it a view of another table? | It fills as its source lands |
| Does only the final value matter? | Build once at the end |
| Does it need intermediate ordered state? | Sequential |

Then: prove the fast path equal to the slow path on a range before trusting it; verify each unit against an independent scan before publishing it; write a hand-over checkpoint with the real block hash so the live process starts exactly where the load ended.

Faults our load found, all of the kind only a real run finds: the archive's last folder is shorter and named differently; a signed and unsigned type mixed in the "where did we stop" query; a float differing in the last digit between two paths; a 6 GiB worker limit against a registry that needs about 6.7 GiB.


---

## 12. Correctness, reconciliation and failure handling

### 12.1 Six different things that all get called "it works"

| Claim | What it means | How it is proven | It does not imply |
|---|---|---|---|
| Data was inserted | The INSERT returned success | Rows are present | That it was inserted once |
| Data was de-duplicated | A repeated insert changed nothing, in every table it reaches | The retry test, checking the source **and every view target** | That derived tables agree with the source |
| Derived tables were updated | Bars, totals and copies reflect every source row once | Totals in the derived table against the source's row count | That state is right |
| State matches source events | The stored current value equals a recount from the events | An independent recount per key | That the events themselves are right or complete |
| The indexer is caught up | The checkpoint is within the commit depth of the chain head | Head block minus checkpoint block, over time | That what it wrote is correct |
| Data is final | The block is at or below the chain's finalized block | Compare stored hashes with the chain at `finalized` | Anything about blocks above it |

On Robinhood Chain the last two are far apart: the indexer commits about 2 seconds behind the head, and finality is 25 to 27 minutes behind. Everything in between is correct as far as the sequencer has said, and still subject to replacement. No replacement has ever been recorded, and nothing was measuring.

A test of ours passed the first claim and failed the second (section 12.3). That is why they are listed apart.

### 12.2 Independent reconciliation

"Independent" means computed by a path that shares no code with the writer: plain SQL over the source events, the chain's own contract state, or a second implementation.

| What | Independent computation | What we actually did | Result | What it did not cover |
|---|---|---|---|---|
| Trade counts | Rows decoded by the workers against rows stored; logs loaded against the archive manifest | Both | 403,897,664 on both sides (RECONCILED). Rows loaded equal the manifest in all three trial folders | An independent decode of the same logs by different code. Workers and writer share the decoder |
| Events by type | A count by event signature over the whole archive | Done before the load | Found 248.7 million v3-style swaps with no decoder | |
| Token state | Recount trades, buys, dollar volume and last trade block per token from `trades` | Every token that traded | 1,801,687 of 1,801,687 match (RECONCILED). Earlier: 80 of 80 (live run), 5,827 of 5,827 (trial) | Fields that are not aggregates of trades: bonding progress, liquidity, supply, cohort figures. Tokens that never traded (412,140 of 2,213,827) have nothing to compare |
| Bars | Sum of trade counts in the bar tables against `trades` | Full size | 403,897,664 in `candles_1m` and `candles_1h` (RECONCILED) | Open, high, low, close values against an independent computation |
| Trader aggregates | Sum of trade counts in `token_trader_stats` against `trades` | Full size | 403,897,664 (RECONCILED) | Realized profit against a reference; per-trader sums for a sample |
| Holder data | Balances per folder against an independent scan of the transfers; holder count in state against the count of positive balances | Each folder verified before publishing; 200 and 300 sampled tokens | Equal: 200 of 200 and 300 of 300 with the designed exclusions; 172 of 200 without them | Balances against the contract's own `balanceOf`. Rebasing and other non-standard tokens |
| Two load paths | Parallel against sequential, table by table | Blocks 0 to 2,999,999 | All tables equal after one float fix (RECONCILED) | The full parallel run against the sequential reference (blocks 0 to 15,999,999): **not run** |
| Wallet balances | | Not applicable: no wallet tables in version 1 | | See section 8.8 |
| Cohort labels | Re-derive members from trades with a reference rule | **Nothing.** Detectors are not built | | Everything |
| Liquidity | The contract's own reserves at a block; a reference product's displayed figure | One Pons V2 curve, 4 trades | Matches to 1 wei; matches the reference figure | Flap, v2, v3, v4; a graduated token; a non-ETH quote |
| USD valuation | Stored rate per trade against the rate table; a sample against an outside price | Internal only: 403.5 of 403.9 million trades have a rate; both load paths agree | Internally consistent | Agreement with any external price source |
| Unplaced events | Events the decoder saw and could not attribute | Counted | 53,729 curve trades (0.16% of 34.59 million curve events) | Why. Not investigated |

**What makes a reconciliation useful:** it runs on every key or a stated sample, the comparison is exact (or the tolerance is stated), mismatches are counted and kept, and it is scoped so it can run continuously at a low rate. The design includes a sampler that recounts one token at a time.

**The check that found a real bug:** a first quick comparison of holder counts matched 172 of 200. The difference was the designed exclusions (zero address, pool manager, the token's own curve, hook contracts). A mismatch is either a bug or an undocumented rule. Both are worth finding.

### 12.3 The de-duplication test in full

The whole retry model rested on this, and the design as written failed it.

| Step | `trades` | `candles_1m` | `candles_1h` | `token_trader_stats` |
|---|---:|---:|---:|---:|
| A window written once | 3 | 3 | 3 | 3 |
| The same window again, same insert token: **as designed** | 3 | **6** | **6** | **6** |
| The same step after the fix | 3 | 3 | 3 | 3 |

| | |
|---|---|
| Cause | `non_replicated_deduplication_window` was set on `trades` only. The source insert was dropped. The views still ran, and their target tables had no window of their own, so they accepted the rows again |
| Fix | The same setting on every view target |
| Re-tested | The retry is dropped in all four tables. A different token with byte-identical rows is kept (so the token decides, not the data hash). The same window with a new fork epoch is accepted (so a repair can rewrite it). A ClickHouse restart between the two inserts changes nothing (14, 14, 14, 14) |
| Scope | ClickHouse 25.3.8, non-replicated tables. **Not tested on 24.8. Not tested on replicated tables** |
| Second guard kept | `ingest_log`: after a restart the fold can read which tables were already written for the one window in doubt |
| Third guard | The position on each state row |

**Lesson.** Idempotency has to be proven at the last table a row reaches, not the first.

### 12.4 Failure tests: what to run, and what ours proved

| Failure | The test | Ours | What ours proved | What it did not |
|---|---|---|---|---|
| Retry of an insert | Same rows, same token, twice | T1, T2 | Section 12.3 | Other versions; replication |
| Partial failure | Kill between two inserts of one window; restart | T1b covers a server restart between two identical inserts | A restart does not lose the token window | A process kill between specific inserts, as its own case |
| Duplicate delivery | The same event from two sources | Not applicable: one ordered source | | |
| Process crash and restart | Kill the indexer mid-window | Observed: it resumed from the checkpoint with the registry reloaded | Resumption works | Crash at each step of the window, on purpose |
| Late events | An event arriving below the current position | Not applicable to the fold (it reads blocks in order). Critical for a wallet tracker | | |
| Missing ranges | A gap in blocks | Blocks contiguous: 36,200 of 36,200 in the live run. The manifest check in the load | Contiguity was verified | Detection and repair of a gap injected on purpose |
| Parser or decoder change | Re-decode a block range for one venue; rebuild its tokens' aggregates | **Not run.** The procedure is designed (`04c` section 7) | | Everything |
| Small reorganisation | Delete from a fork block, re-fold, rebuild aggregates, compare with a clean load | T3 | `trades`, both bar tables and trader totals identical before and after; 7 seconds; 28 million rows | Full size; state rows; balances; a real fork from the chain |
| Deep reorganisation | Thousands of blocks, up to the unfinalized range (about 16,000) | **Not run** | | Everything. The repair is bounded by design; that bound is untested |
| Materialized-view consistency | Totals in targets against the source | Full size | Equal | Per-key values |
| Signed sums through merges | Positive and negative 256-bit values | T7 | 1e60 minus (1e60 - 1) = 1; +500 - 500 = 0; 4 rows merge to 2 | |

### 12.5 Reorganisations as a design matter

| Principle | Reason |
|---|---|
| Know the chain's finality before choosing a commit depth | The design document's figure was half the measured one |
| Decide: wait for finality, pay on every read, or repair | Section 6.6, D-14 |
| Aggregates cannot subtract | A replacing engine does not save you from rebuilding bars and totals |
| Store every input a recount needs in the keyed tables | Liquidity events were added to `token_events` for exactly this: otherwise a pool's reserves could be rebuilt only from the raw archive |
| A stopped indexer is visible. A wrong chart is not | If the repair cannot finish, stop and leave it for an operator |
| A change at or below `finalized` is not a reorganisation. It is an incident | Stop writing and page |
| Record every mismatch | So commit depth is set from data. Today's 8 blocks is a guess |
| Exercise the repair on a schedule | A procedure that never runs rots |

---

## 13. Benchmarking method

### 13.1 Data

| Rule | What we did | What went wrong when we did not |
|---|---|---|
| Use real data at full size | The whole chain: 120.6 million blocks | The first benchmark set had 8.29 million trades from 11 days; its busiest real token had 6,333 trades |
| Add a synthetic worst case beyond the largest real key | One token with 20,000,000 trades, 199,220 traders, one wallet with 1% of trades | It found the heavy-wallet case no real token in the small set had |
| Say what the data is good for | The converted old data had the old trader rule and no real dollar rate: "good for read and size measurements, not for product correctness" | |
| Know the distribution | Trades per token: median 7, p90 208, p99 3,161, p99.9 32,103, largest 7,029,246 | |

### 13.2 Keys

Benchmark each read at the median, the 99th percentile, the 99.9th percentile and the largest key, plus the synthetic one. On Solana, 7 tokens by rank from 1 to 300,000. A ratio or a latency from one key describes that key.

For reads with a second dimension, vary it too: a light wallet (about 100 trades) and a heavy wallet (200,000 trades, 1%) on the same token gave opposite results for the same index.

### 13.3 What to record

| Record | Why |
|---|---|
| Rows read and rows returned | Amplification |
| Bytes read | The price of the rows |
| Parts selected and granules selected | Whether the read is paying the floor |
| Wall time, CPU time, memory | |
| Warm and cold, separately | On the 4 vCPU node the busiest token's header was 249 ms cold and 12 to 13 ms warm; newest trades 627 ms cold and 12 ms warm |
| The table's part count at the time | 51 parts and 15 parts gave 22 ms and 12 ms for the same read |
| Machine and limits | Reads were first measured on a 16 vCPU node, then re-checked on the original 4 vCPU node with 3 CPU and 8 GiB limits: warm reads were the same |
| ClickHouse version | 25.3.8 |
| The exact statement | From one file that also feeds the document |

### 13.4 Measure the right thing

| Trap | What happened | Rule |
|---|---|---|
| `count()` answered from the index | The 1,100 times claim | Use an aggregate that must read rows |
| `EXPLAIN ESTIMATE` taken as truth | Same | Confirm one estimate with a real run |
| A microbenchmark that includes its own setup | Our board and search compute tests include generating the rows, so they overstate compute and include no disk read | Say what the number contains |
| A harness that silently skips a statement | The search statement's text parameter was not bound; the statement failed in the harness and was not benchmarked on the loaded database | Check that every statement ran, and report the ones that did not |
| A harness too heavy for the target machine | Our harness failed on the small node's memory limits and was replaced by direct queries | Size the harness for the machine |
| Benchmark right after a bulk load | 51 parts in 7 month partitions | Report before and after the designed merges |
| Reads measured with no writes running | All of ours | State it. Section 11.4 |
| A test on scratch data called a product result | The first set of trades had old semantics | Label the data |

### 13.5 Compare with the estimate, in writing

| Quantity | Estimated in the design | Measured |
|---|---|---|
| Bytes per trade | 95 to 110 | 72.9 |
| Bytes per 1-minute bar | about 110 | 121.5 |
| Bytes per hourly bar | about 110 | 138.9 |
| Bytes per trader-total row | about 70 | 61.6 |
| Trades per 1-minute bar | 3 to 5 | 10.1 (11 days of September data); 7.0 at full chain (403,897,664 / 57,798,400) |
| Hourly bars per 1-minute bar | 0.2 | 0.34 (September set); 0.17 at full chain |
| Trades per (token, trader) pair | 2 to 3 | 4.7 (September set); 4.9 at full chain |
| Trades in history | 0.25 to 0.5 billion | 403.9 million |
| Holder pairs | 100 to 400 million | 181.1 million |
| Tokens with a page | 0.3 to 1 million | 2.21 million |
| Whole database | 60 to 130 GB | about 47.5 GiB (before `token_state`, no raw tail loaded) |
| Board read | 20,000 to 100,000 rows | 38,453 rows |
| Header state read | 1,300 to 2,600 rows | 256 to 511 |
| Newest trades read | 3,000 to 6,000 rows | 512 for a median token after merges; 13,839 for the busiest |
| Top traders read | traders plus 8,000 to 15,000 | 667,648 rows for 293,086 traders |
| Another team's estimate for decoded history | 350 to 500 GB | |

The full-chain ratios in this table are our division of the measured row counts.

Estimates were off in both directions and by up to a factor of four. Keeping this table is how the next estimate gets better.

### 13.6 Do no harm while measuring

One of our own audit queries was too heavy. A cardinality query over the whole 1.6-billion-row wallet transaction table read 145.75 GiB in 175 seconds on production. We had stopped it locally; it kept running on the server, and a read-only session cannot kill a query.

| Rule | |
|---|---|
| System tables first | `system.parts`, `system.columns`, `system.query_log`, `system.part_log` answer most questions without touching data |
| `EXPLAIN ESTIMATE` before any data read on a large table | |
| For value ranges and cardinality, read one part | `WHERE _part = '<name>'` |
| Never benchmark on production | Use a test cluster with the full dataset |
| Record your own mistakes in the evidence | `wallet-tracker/evidence/my_oversized_query_cost.txt` |

---

## 14. Robinhood results: the measurement reference

Source: `05-ft1-test-results.md` and `evidence/phase4/`. **Context for every number in this section unless a row says otherwise:** testing cluster `staging`, namespace `ft-1`, ClickHouse 25.3.8, single node, 2026-11-24, warm reads, indexer idle, database `robinhood` holding blocks 0 to 120,626,215. Reads in 14.3 were taken on a 16 vCPU node; 14.4 repeats some on the original 4 vCPU node.

### 14.1 What was loaded

| Table | Rows | Size | Label |
|---|---:|---:|---|
| `trades` | 403,897,664 | 27.97 GiB | MEASURED |
| `candles_1m` | 57,798,400 | 7.61 GiB | MEASURED |
| `token_trader_stats` | 82,593,476 | 5.16 GiB | MEASURED |
| `balances` | 181,137,296 | 4.31 GiB | MEASURED |
| `candles_1h` | 9,608,188 | 1.70 GiB | MEASURED |
| `token_events` | 2,731,928 | 242 MiB | MEASURED |
| `pools` | 1,772,838 | 214 MiB | MEASURED |
| `tokens` | 2,213,827 | 203 MiB | MEASURED |
| `quote_prices_1m` | 3,119,091 | 26 MiB | MEASURED |
| `token_state` | 2,213,827 (one per token) | not recorded | MEASURED rows |
| Total | | about 47.5 GiB before `token_state` | MEASURED |

Not loaded: the raw hot tail (`raw_logs`, `raw_transactions`), `token_meta`, `cohort_members`. Their sizes are still ESTIMATES.

| The chain in this schema | Value |
|---|---|
| Trades by venue | Uniswap v4 195,876,446; Uniswap v3 156,812,895; Pons curve 34,533,787; Uniswap v2 15,185,733; Flap 1,488,803 |
| Tokens | 1,168,252 pool-only; 1,045,522 launchpad; 53 tokenized stocks |
| Trades per token | Median 7; p90 208; p99 3,161; p99.9 32,103; largest 7,029,246 |
| Busiest token | 7,029,246 trades (about 7.03 million), 293,086 traders |
| Trades with a dollar value | 403.5 of 403.9 million |
| Board at the archive's end | 38,453 rows in `token_board`; 12,334 eligible (8,075 new, 13 graduating, 4,246 graduated) |

| The source archive | Rows | Size |
|---|---:|---:|
| Logs | 2,761,249,919 | 71.4 GB |
| Transactions | 1,228,551,712 | 61.2 GB |
| Blocks | 120,626,216 | 9.4 GB |
| ERC-20 Transfer events | 1,965,319,051, from 2,526,458 tokens and 21.4 million wallets | |
| Logs per 1,000,000 blocks (about 1.2 days) | Median 20.4 million; p90 44.2 million; peak 86.0 million (blocks 54 to 55 million); last ten folders 8.8 to 12.5 million | |

So about 142 GB of Parquet became about 47.5 GiB of query-ready tables. The two are different things: the archive holds every selected log and transaction; the tables hold decoded trades, balances and aggregates and no raw rows.

### 14.2 Correctness results

| Check | Result | Label |
|---|---|---|
| `token_state` against a recount from `trades`, every token that traded | 1,801,687 of 1,801,687 match on trades, buys, dollar volume and last trade block | RECONCILED |
| `token_state` rows | 2,213,827, one per token | MEASURED |
| Trade count carried by `trades`, `candles_1m`, `candles_1h` and `token_trader_stats` | 403,897,664 in each | RECONCILED |
| Trades stored against trades the workers decoded | Equal | RECONCILED |
| Holder count against positive balances | 200 of 200 and 300 of 300 sampled tokens | RECONCILED on samples |
| Parallel against sequential load, blocks 0 to 2,999,999 | Equal in every table | RECONCILED |
| Not placed | 53,729 curve trades, 0.16% | MEASURED, unexplained |

**On the phrase "403,897,664 rows across the four tables":** `trades` has that many rows. The other three tables have fewer rows (57.8 million, 9.6 million and 82.6 million) because they are aggregates. What is equal is the number of trades each one accounts for.

### 14.3 Read results at full size, before closed months were merged

`trades` had 51 parts in 7 month partitions; `candles_1m` had 37. This is the unmerged case.

| Read | Median token (7 trades) | p99 (3,204 trades) | p99.9 (31,882 trades) | Busiest (7,029,246 trades) |
|---|---|---|---|---|
| Header state | 256 rows, 10 ms | 256 rows, 10 ms | 256 rows, 11 ms | 511 rows, 10 ms |
| Header windows (1 minute to 24 hours) | 3,072 rows, 8 ms | 1,024 rows, 32 ms | 3,072 rows, 7 ms | 7,168 rows, 8 ms |
| Newest 100 trades | 1,024 rows, 6 ms | 2,560 rows, 7 ms | 14,336 rows, 12 ms | 37,888 rows, 22 ms (48 parts) |
| Per-trader tape | 512 rows, 6 ms | 512 rows, 5 ms | 18,944 rows, 10 ms | 125,894 rows, 19 ms |
| Chart, 1-minute bars, 7 days | 2,048 rows, 7 ms | 2,048 rows, 24 ms | 4,096 rows, 7 ms | 16,384 rows, 9 ms |
| Chart, hourly bars | 2,048 rows, 6 ms | 2,048 rows, 22 ms | 15,738 rows, 8 ms | 23,902 rows, 8 ms |
| Sub-minute chart, 1,000 seconds | 512 rows, 6 ms | 512 rows, 23 ms | 512 rows, 6 ms | 1,536 rows, 6 ms |
| Top 100 holders | 1,024 rows, 4 ms | 2,048 rows, 16 ms | 15,360 rows, 5 ms | 575,488 rows, 54 ms |
| Top traders | 2,048 rows, 8 ms | 4,096 rows, 26 ms | 19,456 rows, 10 ms | 667,648 rows, 79 ms |
| Early buyers | 1,024 rows, 6 ms | 5,632 rows, 8 ms | 25,514 rows, 11 ms | 233,336 rows, 23 ms |
| Creator marks, 7 days | 512 rows, 6 ms | 0 rows, 5 ms | 5,632 rows, 7 ms | 411,058 rows, 32 ms |

| Board | Value |
|---|---|
| Rows read | 38,453 (the whole `token_board`) |
| Bytes | 16.6 MiB |
| Time | 34 to 38 ms; 51 to 56 ms of CPU |
| Rows returned | 213 |
| The previous implementation | About 7.7 million rows per call (DOC: the old code's authors' own measurement; not re-measured by us; that cluster was stopped) |

Reading: every user-facing read is under 100 ms on the largest token. The slowest is top traders, 79 ms here and 95 ms on the third busiest token. A token's size barely changes the header, the charts and the tape. Reads that list a token's whole holder or trader set grow with that set.

### 14.4 After merging closed months, and on the small node

One merge of the months before November: 770 seconds for about 26 GiB. `trades` 51 parts to 15; `candles_1m` 37 to 12.

| Read on the busiest token | Before | After |
|---|---|---|
| Newest 100 trades | 37,888 rows, 48 parts, 22 ms | 13,839 rows, 13 parts, 12 ms |
| Early buyers | 233,336 rows, 23 ms | 115,840 rows, 13 ms |
| Per-trader tape | 125,894 rows, 19 ms | 86,528 rows, 14 ms |
| Median token, newest trades | 1,024 rows, 2 parts, 6 ms | 512 rows, 1 part, 5 ms |

The 13 parts the busiest token still touches are the accepted floor for a token that trades in every month.

| Busiest token, original 4 vCPU node (3 CPU, 8 GiB limits) | First run (cold) | Second and third run |
|---|---|---|
| Header state | 249 ms | 12 to 13 ms |
| Newest 100 trades | 627 ms | 12 ms |
| Top 100 holders | 383 ms | 41 to 48 ms |
| Top traders | 513 ms | 48 to 57 ms |

The large node was needed for the load, not for serving reads.

### 14.5 Earlier, smaller tests (context: 8.29 million real trades plus one synthetic token; `trades` had 13 parts)

| Result | Value |
|---|---|
| Real tokens (median 8 trades, p99 793, busiest 6,333) | 512 to 5,632 rows, 3 to 30 ms for every read; the newest-trades read selected 1 part of 13 |
| Synthetic 20-million-trade token: newest trades | 2,688 rows, 13 ms |
| Same: sub-minute chart, 1,000 seconds | 23,652 rows (47 of 39,082 granules), 13 ms |
| Same: top traders, 199,220 traders | 599,136 rows, 123 MiB, 161 ms |
| Same: full recount (audit only) | 20,000,490 rows, 1.5 GiB, 922 ms |
| Board, synthetic active set of about 15,000 | 15,331 rows, 3.1 MiB, 17 to 20 ms |
| Board, about 72,000 active (89,000 rows with unmerged versions) | 88,825 rows, 18.4 MiB, 70 to 81 ms |
| Bytes per trade | 72.9 (576 MiB for 8,292,024 rows) against 114.5 in the old table for the same trades (907 MiB for 8,309,413 rows): 36% smaller |
| Transaction hash share of a trade | 31.9 of 72.9 bytes, 44% |
| Reorganisation repair | Identical tables before and after; 7 seconds; 28 million rows |

**The per-trader concern that remains** (synthetic 20-million-trade token):

| Read | Without a trader index | With a bloom filter on `trader` |
|---|---|---|
| Per-trader tape, light wallet (about 100 trades) | 20,000,490 rows, 393 MiB, 208 ms | 362,496 rows, 22 MiB, 169 ms |
| Per-trader tape, heavy wallet (200,000 trades) | 86,656 rows, 17 ms (stops after 200 rows) | same |
| Creator marks over 10 days, light wallet | 20,000,490 rows, 465 MiB, 318 ms | 362,496 rows, 16 MiB, 119 ms |
| Creator marks, heavy wallet | 20,000,490 rows, 2.2 GiB, 754 ms | 19,884,477 rows, 2.2 GiB, 763 ms |

The index is 26 MiB on a 1.64 GiB table. It cuts bytes 18 times for a normal wallet and does nothing for a wallet present throughout a huge token's history. That case has no cheap fix short of a second copy, deferred until real usage shows a need.

**Search:** compute only, on synthetic tokens, on the production server with 4 threads: 13 ms at 0.3 million tokens, 33 to 35 ms at 1 million, 158 to 199 ms at 5 million. It grows linearly with the token count. The registry now holds 2.21 million. The statement was not benchmarked on the loaded database.

**Liquidity:** validated on one Pons V2 curve, 4 trades, ETH quote, before graduation. Nothing else.

### 14.6 Load timings

| Path | Result | Label |
|---|---|---|
| Sequential replay | 16 of 121 folders in about 1 hour 45 minutes, then stopped. 27 s for the first folder, 5 to 10 minutes per folder by folder 10. About 90,000 raw rows a second. Projected total about 15 hours | MEASURED rate; ESTIMATE total |
| Parallel: balances by SQL, 4 folders at a time | 11.4 minutes | MEASURED |
| Parallel: tokens and pools pre-pass | 24 minutes | MEASURED |
| Parallel: dollar rates pre-pass | 25 minutes | MEASURED |
| Parallel: trades, 6 workers | About 32 minutes, 0 worker failures of 120 | MEASURED |
| Parallel: last, shorter folder | About 3 minutes | MEASURED |
| Parallel: two state input tables, then 8 state builders | 7 minutes, then 5 to 7.5 minutes each | MEASURED |
| Parallel, everything except token state | About 1 hour 35 minutes | MEASURED |
| Parallel, wall clock including token state | About 2 hours (10:21 to 12:23 UTC) | MEASURED |

Machine for the load: one 16 vCPU, 64 GiB node, ClickHouse limits 12 CPU and 48 GiB. The serving machine is 4 vCPU.

### 14.7 Live indexer results

| Result | Value |
|---|---|
| At the chain head, fixed build | 8 to 9 blocks behind (the 8-block depth plus one); RPC 141 ms typical, 6.8 s p95; ClickHouse 44 ms per window; commit a median 2.1 s after the block's timestamp |
| Indexer resources at the head | 15 MiB of memory, 0.005 of a core (first run, small registry). With the full registry the process holds about 6.7 GiB |
| First run data checks | Blocks contiguous 36,200 of 36,200; state against a recount 80 of 80 tokens; 8,613 trades in all four tables |
| Catch-up from the archive's end | 6.5 to 8.5 blocks a second against about 10 produced. Stopped at block 120,632,459 with a gap of about 1.6 million blocks |
| Duration observed | Hours |

### 14.8 Limitations that must travel with these numbers

| Limitation | Consequence |
|---|---|
| **Every test ran on ClickHouse 25.3.8. Production is 24.8.14.39** | None of this proves compatibility or equal behaviour on 24.8. The de-duplication behaviour in particular must be re-tested there. The DDL was only parsed by the 24.8 parser, never executed on it |
| **Historical correctness is not sustained live ingestion** | Merge load, part counts and read latency under days of live writes at peak rate are unmeasured |
| **One small reorganisation test is not deep-reorganisation safety** | 28 million rows, synthetic fork, event and aggregate tables only |
| **The catch-up shortfall was RPC throughput** | It is not evidence about the schema in either direction |
| **Holder-pair and wallet-storage figures began as estimates** | Holder pairs are now measured (181.1 million). The 35 to 85 GB for wallet-sorted copies and 25 to 55 GB for a token-plus-trader copy are still ESTIMATES |
| **Market-type coverage is partial** | Liquidity is validated for one Pons V2 curve. Flap and v2 rules are written and unvalidated. v3 and v4 are not written. Cohort detectors do not exist |
| Reads were measured with no concurrent writes and one client | No concurrency, no p95 or p99 under load |
| Query frequencies come from frontend code, not traffic | No production traffic exists for this chain |
| The old board's 7.7 million rows is the authors' figure | Not re-measured |
| 53,729 curve trades are not placed | 0.16% of curve events missing from `trades` for an unknown reason |
| The last commits of the load code were not confirmed by a test run | The coding agent ran out of context after pushing them. They compile and produced the loaded data |
| Sizes of unloaded tables are estimates | `token_meta`, `cohort_members`, the raw tail |
| The search statement was not run on real data | Only its compute was measured |
| Small samples behind some chain facts | Log-index contiguity from 4 blocks; amount ranges from 106 transfers; finality from 3 readings |

### 14.9 The verdict, with its boundary

| Question | Answer | Proven by | Not proven |
|---|---|---|---|
| Does the schema hold the whole chain? | Yes, in about 47.5 GiB | The load | Growth over a year |
| Are reads fast at full size? | Yes: under 100 ms on the busiest token, 4 to 12 ms on a typical one | Sections 14.3, 14.4 | Under concurrent load and live writes |
| Is the board cheap? | Yes: 38,453 rows, 34 to 38 ms | Section 14.3 | With the TTL acting over days |
| Is stored state right? | For the trade-derived fields, yes | Section 14.2 | Liquidity, cohorts, progress |
| Is a retry safe? | Yes on 25.3.8, after one DDL fix | Section 12.3 | 24.8; replication |
| Can a reorganisation be repaired? | Yes at 28 million rows | Section 12.4 | Full size; deep; real |
| Can history be loaded quickly? | Yes, about 2 hours | Section 14.6 | |
| Does live ingestion keep up? | At the head, yes, in a quiet period, for hours | Section 14.7 | At peak; for days; catch-up without a paid RPC |

---

## 15. Capacity and operations

### 15.1 Building a capacity model

| Step | Rule | Our experience |
|---|---|---|
| 1 | Count from the source before estimating. One aggregate over the archive | It replaced four wide estimates and found a missing decoder |
| 2 | Bytes per row from a real sample load, not from column arithmetic | 72.9 measured against 95 to 110 estimated |
| 3 | Model reads with the floor formula, per statement | It predicted the right order for most reads and was pessimistic where a bloom filter worked |
| 4 | Model merges from measured ratios of a similar layout | 5 for day partitions, 8 to 27 for month or none. Not measured on the new schema |
| 5 | Model new parts per day from inserts per window and tables per insert | About 650,000 a day (ESTIMATE) |
| 6 | State every figure's label and keep the estimate-against-measured table | Section 13.5 |
| 7 | Size for the peak period | The chain peaked in September at about 7 to 10 times recent activity (86.0 million logs per folder against 8.8 to 12.5 million) |
| 8 | Size the load machine and the serving machine separately | 16 vCPU for 2 hours; 4 vCPU to serve |

Growth figures for Robinhood (ESTIMATE, from the design model; not re-derived after the load): 85 to 300 GB a year at then-assumed activity. Treat as unvalidated.

### 15.2 What to monitor

| Signal | Source | Why |
|---|---|---|
| Checkpoint lag in blocks and seconds | The checkpoint table against the chain head | "Caught up" |
| Rows written per table per window | `ingest_log` | Silent stalls; a table that stopped receiving |
| Active parts per table and per partition | `system.parts` | The read floor and merge health |
| Merged bytes against inserted bytes; merge seconds | `system.part_log` | Merge pressure |
| Insert latency per table; view time per insert | `system.query_log`, `system.query_views_log` | Write amplification |
| Per query family: calls, rows read, rows returned, bytes, CPU, p95, failures | `system.query_log` grouped by a statement tag | Regressions and new repeated work |
| Bytes read by database user and by lane | Same | Who is reading |
| A sampled recount of state against events | A low-rate job | Drift |
| Reorganisation log rows and depth | `reorg_log` | Sets commit depth from data |
| RPC time, rate-limit responses, calls per window | The indexer | Source bottlenecks |
| Free disk against the largest part | `system.disks`, `system.parts` | A merge needs room for its output |
| Outcome **and reason** on every refusal and fallback path | Application metrics | The wallet tracker's counters had outcomes only |
| Queue age, not only queue depth | Application metrics | The tracker exports depth; time in queue is not exported |

Tag every statement with a stable family name. Without that, 3.6 million queries a day cannot be grouped.

### 15.3 Operating notes

| Note | Evidence |
|---|---|
| A deploy is a restart. Whatever is only in memory is rebuilt after every one | About two production deploys a day; restart storms in the tracker |
| Merge data before it moves to a cold tier | 869 tiny parts frozen on Blob |
| A disk grown online cannot be shrunk | The test disk went from 64 to 256 GiB |
| A node pool that is not autoscaled must be scaled by hand | Test cluster |
| A repair job that is switched off is not a repair | Three found off in production |
| Comments and documents drift from the code | Six stale statements in the tracker; two files describing the trade table as token-first when production is not |
| Flags decide what runs | Read them on the running pods |
| Keep migration numbering per database | Colliding migration numbers on the Robinhood branch |

---

## 16. The decision framework: twelve questions

Use this for every schema decision: a new table, a new sort key, a new view, a new index, a copy, a column. It applies to a new database and to a change in an existing one.

| # | Question | What a good answer looks like | The failure it prevents |
|---:|---|---|---|
| 1 | What product requirement does this support? | A named screen, trading path or recovery need, confirmed by the product owner where unclear | Tables for features nobody has |
| 2 | Which actual query or write pattern needs it? | The statement, its leading filter, order, limit and columns | A design for an imagined read |
| 3 | How often does it run? | Calls per day, per user action or per timer, from logs or from the client code, labelled as such | A cheap query run 1.13 million times a day |
| 4 | What is its data cardinality? | Rows per key at the median, p99, p99.9 and maximum; number of keys; skew | One design for seven orders of magnitude |
| 5 | What does it read and write? | Rows and bytes read, rows returned, parts and granules; rows, parts and views per insert | Amplification nobody counted |
| 6 | What are its p50, p95, p99 and worst-case costs? | Measured on the median and the largest key, warm and cold, at the steady-state part count | An average that hides the heavy key |
| 7 | What are the alternative designs? | At least two, each with ingestion, storage, read and merge cost | The first idea |
| 8 | What extra storage and write amplification does it create? | Bytes, rows per source row, ms per insert | 3.9 extra rows per trade |
| 9 | How does it affect merges and parts? | Parts per key in steady state; merged bytes per inserted byte; free disk needed | A floor that grows with the table |
| 10 | How does it behave under retries, late events and reorganisations? | A named mechanism per case, and a test | Double-counted aggregates |
| 11 | How can it be independently reconciled? | A query that recomputes it from source events for one key | State nobody can check |
| 12 | What evidence would make us reject this design? | A stated threshold and the test that would show it | A decision that cannot be revisited |

### 16.1 Worked example: "should we add a copy of trades sorted by (token, trader)?"

| # | Answer from our evidence |
|---:|---|
| 1 | A per-trader filter on the tape and creator marks on the chart. The filter has no frontend caller yet; product asked to keep the capability |
| 2 | `WHERE token = ? AND trader = ?` in chain order, up to 200 rows; marks over a time window |
| 3 | Unknown for the filter (no caller). Marks load with each chart |
| 4 | Median token 7 trades; largest 7.03 million; a wallet can hold 1% of a token's trades |
| 5 | Without a copy, at full size: 512 to 125,894 rows on real tokens |
| 6 | 5 to 19 ms on real tokens. Synthetic 20 million trades: 169 ms for a light wallet with a bloom filter; about 750 ms for a heavy wallet's marks |
| 7 | (a) filter the token's trades; (b) add a bloom filter on trader; (c) a second copy; (d) cap and page |
| 8 | (c) doubles the largest table: 25 to 55 GB (ESTIMATE). (b) is 1.6% |
| 9 | (c) doubles merges for trades and adds a part per insert |
| 10 | (c) is one more table in every reorganisation repair |
| 11 | Row count against `trades` |
| 12 | Reject (b)-only if real usage shows frequent slow reads for heavy wallets on busy tokens |

Decision: (b). The copy was not built. This is what "every additional representation must be justified by measured benefit" looks like in practice.

### 16.2 Using it on an existing database

Start from questions 3, 5 and 9 for the heaviest families (the top 40 read 97% of Solana's bytes). Then for each: is the cost in how often (application), in how much per call (layout), or both? 60.3% of Solana's bytes were both. Fix the frequency first where it is the larger factor, because a cheaper read that is still unnecessary remains waste.

---

## 17. End-to-end workflow for a schema project

Eighteen phases. For each: the evidence it must gather and what it must produce. "Ours" points to the file where this project did it.

| # | Phase | Evidence required | Output | Ours |
|---:|---|---|---|---|
| 1 | Product and requirements discovery | Screens, features, freshness needs, a reference product, the owner's answers | A list of use cases with an owner for each open question | `04b` section 2, `04k` |
| 2 | Existing codebase and data-flow audit | Every writer, reader, loop, boot read and retry path, with file and line; verified where a conclusion depends on it | A component inventory with status, a data-flow diagram, a findings list | `04a`, `wallet-tracker/01`, the two line-by-line audits |
| 3 | Query and workload inventory | Query families with calls, rows read and returned, bytes, CPU, memory, p95, failures, by lane and user. Or, with no traffic: statements and poll intervals from code, labelled | A ranked family list; a feature-to-query map; the access-pattern table | `02`, `02a`, `04e` |
| 4 | Existing schema and storage audit | Every table and column: engine, keys, partitions, parts, granule, codecs, sizes, insert and read rates | An inventory and a list of layout problems with sizes | `01`, `01a`, `wallet-tracker/02` |
| 5 | Root-cause analysis | `EXPLAIN` on real statements; causes classified per family; earlier findings re-checked | Root causes ranked by bytes, each with its kind of fix; a corrections list | `03`, `03a` to `03d` |
| 6 | Logical data model | Entities, identities, exact definitions of every ambiguous term, value ranges | Definitions that make one stored value mean one thing | `04d` |
| 7 | Data ownership and lifecycle | For each fact: owner, writer, copies and why; restart, replay, correction and retention behaviour | An ownership table; the write path; the repair procedures | `04c`, `03b` |
| 8 | Physical schema alternatives | For each critical workload: at least two designs with ingestion, storage, read and merge cost, and what would overturn the choice | Choices with reasons and exit conditions | `04h`, `03d` |
| 9 | DDL and query prototype | One generator for DDL and document; every statement type-checked; the DDL executed on a scratch server | DDL, statements, and a test list | `04f`, `04g`, `evidence/phase4/schema`, `queries`, `validation` |
| 10 | Full-history benchmark | Real data at full size plus a synthetic worst case; reads at median, p99, p99.9 and largest key, with rows, bytes, parts, time, warm and cold | A read table and a comparison with the estimates | `05` sections 4, 15, 16 |
| 11 | Write-path benchmark | Insert latency, parts per day, view cost, at peak rate, for days, with reads running | Sustained-throughput evidence | **Not done.** Only `05` section 10 (hours) |
| 12 | Merge and part-count validation | Active parts and merged bytes over time; reads before and after designed merges | Steady-state part counts and the floor per table | Partly: `05` section 16 (one manual merge) |
| 13 | Retry, reorganisation and recovery validation | Forced retries, restarts, a repair at realistic size, a decoder change | A pass or fail per failure mode, with scale and version | Partly: T1, T1b, T2, T3 at small scale |
| 14 | Independent reconciliation | Recounts from source events for every derived table; two load paths compared; a reference for domain values | A reconciliation table with coverage stated | `05` sections 12 and 14; `evidence/phase4/full-load` |
| 15 | Capacity and cost model | Counts from the source; bytes per row from a sample; merge ratios; peak rates | Size now, growth, machine sizes, with labels | `04i` (estimates), `05` section 9 (counts) |
| 16 | Operational monitoring | The signals in section 15.2, with a statement tag on every query | Dashboards and alerts | **Not done** |
| 17 | Migration and rollback planning | Order of cut-over; dual-read or shadow comparison; what is kept for rollback and how long; the API switch | A runbook | **Not done.** The API still reads the old tables |
| 18 | Production-readiness approval | Every open item in section 20 closed or accepted in writing by the owner; tests re-run on the production version | A go or no-go | **Not done** |

Rules for the workflow:

1. Do not propose a schema before phases 1 to 5 are done.
2. Stop after each phase and let the owner read it.
3. Re-check the previous phase's key numbers in the next phase.
4. Phases 10 to 14 need a real server with full data. Parsing DDL is not testing it.
5. A phase that was not done is written down as not done.

---

## 18. Anti-patterns and common mistakes

Each has the instance we saw.

### 18.1 Schema and layout

| Anti-pattern | Instance | Cost |
|---|---|---|
| Sort key chosen for the writer | Trades sorted by slot, read by token | 41 to 158 times more rows |
| A skip index used in place of a sort order | Bloom filter on token on a slot-sorted table | 5 of 3,141 granules removed |
| Day partitions on a table read by key | `trades_marks`, `candles_1s` | 164,316 and 1,050,425 rows for a tiny token |
| A constant column leading the key or the partition | `chain` | Removes nothing |
| A part-size cap chosen when the table was small | 16 GiB on three tables | A floor that grows with the table |
| Default granules on point-lookup tables | 8,192 on state tables | 41,000 rows where 3,425 would do |
| Identifiers as text | Signatures and addresses | 605 GiB |
| No codecs | 1,736 of 1,903 columns | |
| Integers wider than any value | 128-bit for 64-bit amounts | 311 GiB uncompressed |
| Payloads in rows that are checked constantly | JSON in the summary head | 6.63 MB to return 0.2 rows |
| The archive in the ledger's layout | `raw_tx` | 273 MB per page |
| Zero for "unknown" | Reserves not reported stored as 0 | Wrong numbers on screen |
| A maximum or sum that cannot be corrected | All-time high; daily counters | A permanent wrong value; double counts |
| Replacing engine plus `FINAL` on large event tables | Wallet ledger | 173 ms of CPU per page |
| Moving parts to a cold tier before merging | Blob tier | 869 tiny parts for ever |
| One fact in many stores with different rules | Creator in 11 stores, three derivations | 3.4% disagreement on a sample |
| Many "one row per key" tables | Ten per token | 11 to 13 queries for a cold page |
| Leftover tables from a re-layout | About 59 GiB | Disk on a server that needs merge room |

### 18.2 Application and write path

| Anti-pattern | Instance | Cost |
|---|---|---|
| Detect and rebuild from zero | Every wallet correction | About 7,300 GB a day |
| State only in memory | Wallet state, holder ledger, registries | Rebuilt after about two deploys a day |
| A guard implemented as a read | Head read before every write | 1.77 million reads a day |
| A count before a read that is already bounded | Per page | 1,108 GB a day |
| A whole-key scan to validate a small cache | `version_probe` for 24 hits in 6 days | 1,291 GB a day |
| Computing a result and discarding it | Rebuilds withheld for an unsettled rate | 37,445 in 6 days |
| Backpressure by drop and rediscover | Rebuild queue | 89,627 drops |
| No ownership of a key across workers | Two pods per wallet | Duplicate passes |
| One insert per event into a one-row-per-key table | `watermarks`, `wallet_card` | 150 bytes merged per byte inserted |
| Aggregating views at fine grain on the hottest insert | Four 1-second candle views | 80% of view time |
| A view target without its own de-duplication window | Our first DDL | Double-counted retries |
| Two decoders for history and live | The SQL-decoder plan we rejected | They will disagree |
| One round trip per key in the ingest loop | Our own sequential replay | More than half the wall time |
| Counters with outcomes and no reasons | The tracker's refusals | The main failure cannot be diagnosed |
| A repair job left switched off | Three in production | Disagreeing stores stay disagreeing |

### 18.3 Method

| Mistake | Instance |
|---|---|
| Measuring a layout with `count()` | The 1,100 times claim |
| A classification reported as a measurement | The 82% figure |
| An average reported without its shape | "Each page is read twice" |
| A ratio from one key | |
| An estimate from a tiny sample | Daily logs from 2 blocks |
| An estimate repeated until it sounds measured | Guarded against by the label rule |
| Reading code at one commit and measuring another build | 10 deploys in the window |
| Trusting comments, documents or manifests | Stale in at least eight places |
| Benchmarking at the wrong part count | 51 parts against 15 |
| A harness that drops a statement silently | Search |
| Declaring a market type "supported" from written code | Liquidity for five market kinds, one validated |
| A heavy audit query on production | 145.75 GiB |
| Adding addressable savings together | They overlap |
| Copying a rule from another chain | "4 buys in one block" with blocks four times shorter |
| Treating a source bottleneck as a database result | The catch-up rate |

---

## 19. Checklists

### 19.1 Before designing

- [ ] Every screen, route, job and timer is inventoried, with a status.
- [ ] Every use case is classified. Uncertain ones are with the product owner, and have no table.
- [ ] Every ambiguous term has one written definition (trader, price, amount, dollar value, holder, liquidity).
- [ ] Every read has: leading filter, order, rows returned, frequency, freshness.
- [ ] Row counts and event types were counted from the source, not estimated.
- [ ] Key-size distribution is known: median, p99, p99.9, maximum.
- [ ] The chain's finality, block rate and reorganisation history are measured, or stated as unknown.
- [ ] Existing-system findings were re-checked by a second method.

### 19.2 Per table

- [ ] One writer. At least one named reader.
- [ ] The fact it holds has one owner; if this is a copy, it is filled from the owner's insert.
- [ ] The sort key's prefix is its readers' filter.
- [ ] Partitioning was chosen for part count, merge cost and drop unit, with all three stated.
- [ ] Granule size was chosen from the lookup pattern.
- [ ] Expected parts per key in steady state is written down.
- [ ] Engine: plain for events; replacing for one-writer state; summing for additive facts. No time partition on a replacing or summing table.
- [ ] Identifiers are bytes. Every column has a codec. Widths match measured value ranges.
- [ ] No Nullable. Every "unknown" has a flag.
- [ ] Large payloads are apart from fields that are checked often.
- [ ] Retention is stated, even if "for good".
- [ ] It can be rebuilt from a named source by a scoped statement.
- [ ] If it receives inserts from a view, it has its own de-duplication window.

### 19.3 Per materialized view or extra representation

- [ ] The read it serves is measured without it.
- [ ] Its cost is counted: rows per source row, ms per insert, parts per insert, bytes, merges.
- [ ] It is in the reorganisation repair and in every correction procedure.
- [ ] A recount query proves it equals its source.
- [ ] The evidence that would remove it is stated.

### 19.4 Write path

- [ ] The commit unit is fixed and aligned, so a retry writes identical rows.
- [ ] Every insert carries a token; the retry test passes at every table the insert reaches.
- [ ] State carries its position. No read before write anywhere.
- [ ] The checkpoint is append-only.
- [ ] A restart reads state, not history. Boot reads are listed and timed.
- [ ] Per-stage timing separates source time from database time.
- [ ] The ingest loop has no per-key round trip (checked in `system.query_log`).
- [ ] Sustained peak-rate ingestion was run for days with reads running.
- [ ] Parts and merge backlog stayed bounded during that run.

### 19.5 Correctness

- [ ] The six claims of section 12.1 are each proven separately.
- [ ] Every derived table has a reconciliation against source events, with its coverage stated.
- [ ] A second load path, if one exists, is proven equal to the first.
- [ ] Domain values (reserves, prices) are validated against the chain or a reference for **each** market type before that type is called supported.
- [ ] Retry, restart, crash, gap, decoder change, small and deep reorganisation each have a test, a scale and a version.
- [ ] Unplaced or rejected events are counted and explained.

### 19.6 Wallet or portfolio features

- [ ] The accounting rules in section 8.5 are written and agreed.
- [ ] Each feature is mapped to the cheapest representation that answers it. A fold is used only where order matters.
- [ ] One writer per wallet's summary.
- [ ] A checkpoint history exists, and every correction type has a bounded replay.
- [ ] After a small correction, rows read are bounded by the correction. Measured.
- [ ] Median, p90, p99, largest and synthetic wallets are benchmarked, warm and cold, at steady-state part count.
- [ ] Balances, totals and PnL are proven against an independent reconstruction.
- [ ] The archive has its own layout and retention.
- [ ] Large wallets have a stated threshold, and both paths agree on a wallet near it.
- [ ] Every refusal and fallback is counted with its reason.

### 19.7 Before quoting a number

- [ ] It has a label (section 2).
- [ ] Its scale, date and ClickHouse version are known.
- [ ] If it is a ratio or latency, the key and the part count are known.
- [ ] If it is an estimate, it is called one.
- [ ] If it came from someone else's measurement, it says so.

### 19.8 Before production

- [ ] Tests re-run on the production ClickHouse version.
- [ ] Monitoring from section 15.2 exists.
- [ ] A migration and rollback runbook exists.
- [ ] Every item in section 20 is closed or accepted in writing.

---

## 20. Evidence gaps, unverified claims and open questions

Stated plainly, so nobody has to rediscover what we do not know.

### 20.1 Robinhood schema: not measured or not proven

| # | Gap | What would close it |
|---:|---|---|
| 1 | Merge load, part counts and read latency under days of live writes at peak rate | Replay the September peak through the live path for several days with the read benchmark running |
| 2 | Behaviour on ClickHouse 24.8 (de-duplication through views, lightweight deletes, TTL) | Re-run T1 to T11 on a 24.8 server, or decide the database runs on a newer version |
| 3 | Behaviour on replicated tables | Re-run the retry tests on a replicated cluster |
| 4 | Reorganisation repair at full size; any deep reorganisation; repair of state rows and balances | Run T3 on the full database with a fork injected at several depths |
| 5 | Real reorganisation depth and frequency on the chain | A month of `reorg_log` |
| 6 | A source that can sustain catch-up | A paid RPC plan or a bulk download of the gap |
| 7 | 53,729 unplaced curve trades | Find which curve contracts they belong to |
| 8 | Liquidity for Flap, Uniswap v2, v3 and v4; a graduated token; non-ETH quotes | Decoders, then the chain and reference comparison per market kind |
| 9 | Cohort detection on any launchpad | Build the detectors; reconcile against a reference rule |
| 10 | Token names, decimals and images at 2.21 million tokens | Run the enrichment worker; measure calls and time |
| 11 | Search on the loaded database | Bind the parameter and run it |
| 12 | Open, high, low, close values and realized-profit values against an independent computation | A per-key recompute on a sample |
| 13 | Dollar values against an external price source | A sample comparison |
| 14 | Full parallel load against the sequential reference (blocks 0 to 15,999,999) | Run the comparison script; expect a stated difference in dollar columns from one pricing change |
| 15 | Insert cost of the three skip indexes; per-view insert time | `system.query_views_log` during a live run |
| 16 | The `token_board` TTL acting over days | Observe it |
| 17 | Concurrent reads; p95 and p99 under load | A load test |
| 18 | The last commits of the load code confirmed by their test suite | Run CI on the branch |
| 19 | The API reads the old tables; no screen shows the new data | The API switch |
| 20 | Whether the collapsing tables merge more cheaply than the Solana ratios | `system.part_log` in a live run |

### 20.2 Solana and the wallet tracker: not determined

| # | Gap |
|---:|---|
| 1 | Why per-trade advances are refused, why 62% of in-memory seeds fail, why checkpoints are withheld. The counters lack reason labels |
| 2 | Which trigger causes most repeat passes over a wallet |
| 3 | The share of transactions archived for more than one wallet |
| 4 | How far back a parser fix must reach (decides archive retention) |
| 5 | The effect of the 2026-11-23 tracker build. Only 3.3 hours were observed: 22 advances written, 2,033 missing-checkpoint catch-ups, 0 advanced |
| 6 | Disagreement rates between duplicated facts for the whole database. Only a 471-token, one-day sample |
| 7 | Whether those disagreements are visible to users |
| 8 | Any alternative layout or query for the wallet tracker. **None was run** |
| 9 | Per-second query concurrency. Only an average from total query time |
| 10 | The tracker's Postgres and Redis contents. Read from code only |
| 11 | Flags that could be set through a shared secret. Values were not read |
| 12 | How a per-part wallet filter behaves on a 193 GiB table. Seen only on a 44 GiB table |
| 13 | The distribution of "parts that really hold the wallet". Measured for one wallet |
| 14 | The wallet tracker audit brief was cut off in its section 9. Anything after "Backpressure" was not received |

### 20.3 Claims in this document that rest on someone else's measurement

| Claim | Source | Status |
|---|---|---|
| The old Robinhood board read 7.7 million rows per call | The code's authors, in the repo | Not re-measured; that cluster was stopped |
| The September rehearsal figures (14 to 250 times, 38.5% smaller, 33 to 53 times worse) | The team's runbook | Not re-run. Our production measurement agrees on the read side |
| October program figures | `architect/clickhouse-optimization/` | Not re-measured |
| A trader projection on trades costs +155% bytes | An October design note | Not re-measured |
| Chain documentation facts (sequencer ordering, tokens above 2^128, 97% snipe tax, 0 of 30 Swap senders matching) | Repo documents | Not re-checked |
| Solana production has no backups | The earlier program's notes | Not re-checked in this project |

### 20.4 Guidance in this document that has no project evidence

Sections 9.10 (projections), 9.11 (replication), parts of 9.12 (object storage as a ClickHouse disk for the archive), the `Enum8` against `LowCardinality` choice in 9.5, and every remedy in sections 8.4 to 8.8. They are reasoned from what we measured elsewhere. Test before relying on them.

### 20.5 Decisions that remain open

| Decision | Depends on |
|---|---|
| Where the Robinhood ClickHouse runs, and on which version | Gap 2 |
| `commit_depth` | Gap 5 |
| Whether to add a (token, trader) copy | Real usage |
| When to move search to a sorted copy | Gap 11 and the token count |
| Whether an outside price feed may be used when no on-chain rate exists | Reproducibility in a replay |
| For Solana: whether to switch on the token-ordered trade table that is already built | Its block-range helper table and an 8-hour change window |
| For the wallet tracker: checkpoint history, archive layout, a store with conditional writes for the summary head | Gaps 1 to 4 of 20.2 |

---

## 21. Index of evidence files

All paths are relative to `architect/robinhood-schema-design/`.

### 21.1 Phase documents

| File | Content |
|---|---|
| `00-BRIEF.md` | The original program brief |
| `MOTIVE.md` | Why the project exists |
| `01-solana-database-audit.md`, `01a-table-and-column-inventory.md` | Phase 1: tables, columns, layout |
| `02-query-workload-analysis.md`, `02a-query-family-inventory.md` | Phase 2: 196 query families |
| `03-root-cause-analysis.md` | Phase 3: root causes and corrections |
| `03a-optimization-opportunity-matrix.md` | 15 opportunities ranked |
| `03b-data-ownership-and-duplication.md` | 13 duplicated facts |
| `03c-wallet-tracker-deep-dive.md` | First wallet tracker analysis |
| `03d-market-data-physical-layout-analysis.md` | Sort order, floor, merges, view costs |
| `wallet-tracker/00` to `07` | The dedicated wallet tracker audit |
| `04-architecture-overview.md` | Phase 4 in one page |
| `04a` | Audit of the existing Robinhood code |
| `04b` | Use-case validation |
| `04c` | Ownership, write path, reorganisations, history load |
| `04d` | Logical model and definitions |
| `04e` | Access patterns |
| `04f` | Every table and column with reasons (generated) |
| `04g` | Every statement (generated) |
| `04h` | Alternatives for 8 workloads |
| `04i` | Capacity model (estimates) |
| `04j` | Decisions, risks, tests, open questions |
| `04k` | The nine product decisions |
| `05-ft1-test-results.md` | Everything measured on the test cluster |
| `06-BRIEF-clickhouse-schema-engineering-playbook.md` | The brief for this document |

### 21.2 Raw evidence

| Path | Content |
|---|---|
| `evidence/phase1/` | `tables.tsv`, `columns.tsv`, `parts.tsv`, `ddl.tsv`, `trades_filter_mix.tsv`, `inserts_6d.tsv`, `merges_6d.tsv`, `explain_mint.txt` |
| `evidence/phase2/` | `families_6d.tsv`, `reads_by_user_6d.tsv`, code query inventories, recovered October research, SQL samples |
| `evidence/phase3/` | `explain_estimate_mints_v2.tsv` and `validate_real_read.tsv` (the corrected sort-key measurement), `exact_repeat_1122.tsv`, `repeat_by_entity_1122.tsv`, `mv_cost_1122.tsv`, `merge_cost_6d.tsv`, `duplicate_fact_consistency_sample.txt`, `prod_env_flags.tsv`, `deploy_history.txt`, `raw_tx_wallet_by_wallet_1122.tsv`, `wallet_size_distribution.tsv`, `trades_resort_runbook_excerpt.md`, code traces |
| `wallet-tracker/evidence/` | `explain_plans_representative.md`, `prometheus_counters.md`, `wt_statements_6d.tsv`, `page_repeat_breakdown_1122.tsv`, `wt_column_usage_6d.tsv`, `wt_tables_now.tsv`, `my_oversized_query_cost.txt`, code traces |
| `evidence/phase4/schema/build_schema.py` | The single source of the schema |
| `evidence/phase4/ddl/robinhood_v1.sql` | The DDL |
| `evidence/phase4/queries/queries.py` | The 32 statements |
| `evidence/phase4/validation/` | Parser and type checks; the board and search microbenchmarks |
| `evidence/phase4/ft1-tests/` | T1 to T11 scripts and outputs; `bench_reads_baseline.tsv`, `bench_reads_with_trader_bloom.tsv`, `bench_reads_full_chain.tsv`, `bench_reads_full_chain_after_merge.tsv`, `board_full_chain.txt`, `small_node_recheck.txt` |
| `evidence/phase4/archive/` | `manifest_summary.txt`, `topic_counts.tsv`, `transfer_counts.tsv` |
| `evidence/phase4/full-load/` | Load logs, `compare_parallel_vs_sequential_0_3M_with_state.txt`, `full_load_verification.txt` |
| `evidence/phase4/liquidity-check/` | `check.py`, the accounting check and its output |
| `evidence/phase4/robinhood-indexer-code-audit.md`, `robinhood-api-and-product-audit.md`, `robinhood-chain-facts.md` | The three audits |

### 21.3 Outside this folder

| Item | Where |
|---|---|
| The new indexer and load scripts | `solana-terminal`, branch `feat/hood-fold`, pull request 4895 into `robinhood`. Open, not merged. Documents `06` to `08` under `docs/architecture/robinhood-v3/` on that branch |
| The earlier optimization program | `architect/clickhouse-optimization/` (`CONTEXT.md` is its handover) |
| The test databases | Testing cluster `staging`, namespace `ft-1`: `robinhood` (full chain), `robinhood_seq`, `rh_par`, `rh_trial`, `rh_bench`, `rh_test`, `robinhood_live1`, `robinhood_run1`. The cluster was stopped on 2026-11-24 at 13:20 UTC. The databases are on a persistent 256 GiB disk and should return when the cluster and the `ft1evm` node are started; that was not verified after the stop |

---

*End of playbook. When a number here is updated by a new measurement, change it in section 14 or in the section that owns it, keep the old value in the estimate-against-measured table, and update the label.*
