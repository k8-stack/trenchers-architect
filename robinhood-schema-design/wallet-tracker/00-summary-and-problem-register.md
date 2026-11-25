# Wallet tracker audit: summary and problem register

A complete audit of the wallet tracker: database, queries, application logic, ingestion and architecture. This file is the entry point. It states what is wrong, in order of size, and points to the evidence.

Audit date: 2026-11-23. Production was read-only throughout. Nothing was changed.

Labels: **MEASURED** (production), **VERIFIED** (source I read myself at commit `7541a10fc9`), **CODE** (traced by a helper agent and not re-read by me), **INFERRED**.

---

## 1. The files

| File | What it covers | Brief section |
|---|---|---|
| `00-summary-and-problem-register.md` | This file | |
| `01-architecture.md` | The whole system end to end, with data-flow and lifecycle diagrams | 2 |
| `02-schema-audit.md` | All 19 tables, all 311 columns, physical design, 15 schema problems | 3 |
| `03-sql-query-audit.md` | All 52 statements with real SQL, measurements and inefficiencies | 4 |
| `04-repeated-processing-and-incremental-state.md` | Why wallets are re-read; what can be incremental; count-before-read; read-before-write | 5, 8 |
| `05-raw-transaction-table.md` | The 597 GiB archive and five storage options | 6 |
| `06-read-floor.md` | The 30-part, 60,000-row floor, with execution plans | 7 |
| `07-concurrency-and-workers.md` | Workers, scheduling, duplicate processing, retries, backpressure | 9 |
| `evidence/` | Raw measurements, plans, counters, three code traces, build scripts | |

**The brief was cut off.** The text ends in section 9 after "Backpressure". Everything listed up to that point is covered. If there were further sections or a deliverables list, they were not received.

---

## 2. What is wrong, in one page

The wallet tracker reads 23.8 TB a day from ClickHouse, 58% of the server's reads and 66% of its query CPU. 0.44 TB of that is for a user request.

**The database design is mostly sound. The sort keys match the queries, there is no `SELECT *`, and there are no joins.** The cost comes from four things, in this order:

1. **The machinery that should keep summaries up to date almost never completes, so the system falls back to re-reading whole wallets.**
   In 6 days, of about 4.5 million summary writes, 22,571 were a successful per-trade update (0.5%). 4.05 million were invalidations of a summary that did not exist. For large wallets, 3.39 million catch-ups found no stored checkpoint to start from; 20 checkpoints were written in the same period. The in-memory state that drives per-trade updates is full with 31 of 10,771 wallets.

2. **Every correction costs a full pass over the wallet.**
   A late trade, a filled gap, a re-parsed transaction, a restart or a refused update all lead to the same response: read the wallet from its first transaction. There is no stored point to resume from before the change. 99,513 gap-fill jobs in 6 days each queued such a pass. 63% of the wallet page reads on one day repeated a page already read that day.

3. **Each of those reads pays a fixed floor set by the table layout.**
   The three large tables are capped at 16 GiB per part, so a 193 GiB table has about 30 parts and every wallet's key range is in all of them. A query returning one number reads 61,105 rows. On the raw archive the same floor costs 273 MB per 1,000 rows returned. The floor grows as the tables grow.

4. **Guards are implemented as reads.**
   ClickHouse has no conditional write, so the summary is read before it is written: 1.77 million reads a day. A count is run before each read as a memory guard: 174,000 pairs a day. A whole-wallet scan checks whether a cache is valid; the cache had 24 hits in 6 days.

Underneath these: a few wallets are enormous. Ten wallets hold 57.9% of all ledger rows. Five wallets caused 19.1 TB of reads in one day.

---

## 3. Validation of the starting observations

The brief gave these as starting points to be checked.

| Observation in the brief | Result | Evidence |
|---|---|---|
| About 23.8 TB a day | Confirmed: 23,843 GB a day across 52 statements | `evidence/wt_statements_6d.tsv` |
| 58% of bytes, 66% of CPU | Confirmed | Phase 2 |
| 23.36 TB background, 0.44 TB user | Confirmed: walker 18.26, writer 5.14, API 0.44 TB a day | `../evidence/phase2/reads_by_user_6d.tsv` |
| About 10,285 wallets with summaries | Confirmed for the day measured. 10,771 wallets are subscribed on the stream; `wallet_card` holds 18,040 rows | `evidence/prometheus_counters.md` |
| 2.6 million queries a day | Confirmed: 2,619,846 | `evidence/wt_statements_6d.tsv` |
| A count runs before each read | Confirmed and explained: it is a memory guard | `04` section 8 |
| The summary is read before every write | Confirmed and explained: it is a concurrency guard | `04` section 9 |
| 19.1 TB for five wallets on 2026-11-22 | Confirmed: 73,248 calls, 5 wallets | `../evidence/phase3/raw_tx_wallet_by_wallet_1122.tsv` |
| One wallet 7.2 TB in 34,340 calls | Confirmed. The paging cursor advanced on every call: it is one long walk, not a loop | Same |
| A 597 GiB table, 85.6% raw bodies | Confirmed: 597.1 GiB, `body` 511.1 GiB | `02` |
| A re-parse reads 1,000 rows and 273 MB per call | Confirmed: 998 rows returned, 273 MB | `03` section 5.1 |
| A floor of about 60,000 rows | Confirmed and explained | `06` |
| A wallet has rows in nearly every part | **Refined.** Its key range is in every part. Its rows may be in only a few. A wallet with rows in 3 parts was still read in 29 | `06` section 4 |
| Code changed on November 18 and 23 | Confirmed, and there were more: 10 production builds between 11-19 and 11-23 | Section 6 below |

One earlier finding of mine is corrected here: Phase 3 said each wallet page is read twice on average. The average is right and the shape is not. 73% of pages were read once that day, and 27% were read 2 to 6 or more times, hours apart.

---

## 4. Problem register

Ranked by measured size. "Size" is the daily read volume the problem touches, or the storage it occupies. The figures overlap and must not be added.

### Application and architecture

| ID | Problem | Size | Evidence | Detail |
|---|---|---|---|---|
| A1 | The per-trade update succeeds for 0.5% of summary writes; 90% are invalidations of a summary that does not exist | 4.5 M summary writes in 6 days, each with a guard read | Tracker's own counters | `04` §3.1 |
| A2 | Every correction (late trade, gap fill, re-parse, refusal) ends in a full pass over the wallet; no earlier checkpoint to resume from | about 7,300 GB a day | CODE; page and seed statements | `04` §6.4 |
| A3 | Large wallets loop on a missing checkpoint: 3.39 M catch-ups with none, 20 written | 15.2 M catch-up attempts in 6 days | Counters | `04` §3.2, §3.3 |
| A4 | The in-memory summary state is full with 31 wallets of 10,771 | all other wallets cannot be advanced per trade | Gauges | `04` §3.4 |
| A5 | 62% of in-memory seeds fail after reading the whole wallet | 680 GB a day | Counters | `04` §3.4 |
| A6 | More rebuilds are computed and withheld (37,445) than stored (27,094), because a USD rate was not final; the retry delays are shorter than the time a rate takes to settle | part of A2 | Counters; INFERRED cause | `07` §6 |
| A7 | The rebuild queue drops 89,627 requests at its limit of 1,024; a sweep rediscovers them later | part of A2 | Counters | `07` §7 |
| A8 | Gap fills are 93% of walker jobs (99,513 in 6 days), and each queues a rebuild | part of A2 | Counters | `07` §4.3 |
| A9 | 63% of wallet page reads repeat a page read earlier the same day | about 3,700 GB a day | MEASURED | `04` §7 |
| A10 | Two walker pods and two API pods can each process the same wallet; no wallet-level assignment for rebuilds and warm-ups | part of A9 | CODE | `07` §4 |
| A11 | Progress state for rebuilds, gap reconciliation and in-memory summaries is lost on every deploy; production deploys about twice a day | restart storms | CODE and MEASURED | `07` §5, §8 |
| A12 | The parser changed 13 times in 30 days; each change makes every wallet's stored rows stale and queues a full re-parse | 9,192 GB a day, in bursts | CODE and MEASURED | `05` §5 |
| A13 | A few wallets dominate: 10 wallets hold 57.9% of ledger rows; 697 exceed the in-memory limit | most of A2, A3, A12 | MEASURED | Phase 3 |

### Queries

| ID | Problem | Size | Evidence | Detail |
|---|---|---|---|---|
| Q1 | The re-parse reads 57 rows of the 4.6 KB body for each row returned | 9,192 GB a day | Plan and query log | `03` §5.1 |
| Q2 | The summary guard selects 43 columns, two of them JSON, to compare a position and a version | 4,207 GB a day | VERIFIED | `03` §5.2 |
| Q3 | The re-parse uses the full 46-column page read to learn which rows are stored | part of 5,949 GB a day | VERIFIED | `03` §5.3 |
| Q4 | `version_probe` scans a whole wallet for a cache with a 5% hit rate; 859 timeouts a day | 1,291 GB a day | VERIFIED and counters | `03` §5.4 |
| Q5 | A count pair before each read, per page, where the read is already row-limited | 1,108 GB a day | VERIFIED | `03` §5.5 |
| Q6 | `card_head_exists` asked 1.13 million times a day; one wallet 161,935 times in a day | 291 GB a day | MEASURED | `03` §5.7 |
| Q7 | `fold_page_bounds` collects every height of a wallet into one in-memory array; 324 memory failures a day, on the wallets that need it | 285 GB a day | MEASURED | `03` §5.8 |
| Q8 | 8 of 44 columns the fold selects from `wallet_tx` have no consumer | carried on 300,000 reads a day | CODE | `02` S9 |
| Q9 | Derived sets recomputed from logs: `armed_set` every 30 to 60 s by four pods; `wallet_created_mints` from every row of a wallet | small today | MEASURED | `03` §5.12, §5.13 |

### Schema and physical design

| ID | Problem | Size | Evidence | Detail |
|---|---|---|---|---|
| S1 | One block from every part on every wallet read; parts capped at 16 GiB; the floor grows with the table | multiplies almost every statement | Plans | `06`, `02` S1 |
| S2 | The archive uses the ledger's point-read layout though it is only ever range-read | 597 GiB; 184 GB a day of merges, the most of any table on the server | MEASURED | `05`, `02` S2 |
| S3 | One archived body per (wallet, transaction) | part of 597 GiB; share not measured | VERIFIED | `02` S3 |
| S4 | Signatures and addresses as text | 269.5 GiB of signatures, 29% of the database | MEASURED | `02` S4 |
| S5 | 32 columns are 128-bit and only ever hold 64-bit values | 49.5 GiB compressed, 311 GiB uncompressed | CODE and MEASURED sample | `02` S5 |
| S6 | 307 of 311 columns have no codec | 37 GiB in four key and time columns alone | MEASURED | `02` S6 |
| S7 | Small state tables written one row per event: `watermarks` 177,131 inserts a day for 161 rows; `wallet_card` 65,835 for 18,040 rows | 97 GB a day of merges on `wallet_card` and `pos_state` | MEASURED | `02` S7 |
| S8 | Large JSON in rows read by key at 8,192 rows per granule | 4,445 GB a day of reads | MEASURED | `02` S8 |
| S9 | 79 of 311 columns were read by no query in 6 days; 8 `legs` columns are never read by a fold | 8.3 GiB in `legs` | MEASURED and CODE | `02` S9 |
| S10 | No retention on any data table; the archive grows about 12.9 GB a day | 920.6 GiB on a disk with 745 GiB free | MEASURED | `02` S11 |
| S11 | `FINAL` on every read while old versions are never merged away | 173 ms of CPU per page read | MEASURED | `02` S12 |

### Ingestion

| ID | Problem | Size | Evidence | Detail |
|---|---|---|---|---|
| I1 | 1.08 million new parts a day on the server; the tracker's tables are the largest share: `wallet_tx` 88,395, `legs` 82,897, `wallet_card` 65,835, `pos_state` 64,756 inserts a day | 10,247 of 16,379 seconds of merge time on 2026-11-22 | MEASURED | `01` §3.4 |
| I2 | The `raw_tx` insert is the slowest the tracker makes: 98 ms average, 1.6 s at p99, 142 GB a day uncompressed | | MEASURED | `05` §3 |
| I3 | Writes to `raw_tx`, `watermarks`, `sol_usd_minute` and `copy_outbox` carry no deduplication token | relies on replace-by-key | MEASURED from insert settings | `01` §3.4 |
| I4 | One sequential insert task with an unbounded queue; the only backpressure is a 200,000-row cap that closes the stream | | CODE | `01` §3.4 |

---

## 5. Is it the database or the application?

| Layer | Share of the problem | Why |
|---|---|---|
| Application logic | Largest | A1 to A13. The reads are issued because the summary path fails and falls back |
| Physical table design | Second | S1, S2, S8. It sets the price of each read |
| Query text | Third | Q1 to Q7. Real, and smaller than the two above |
| Schema types and encodings | Storage more than reads | S4, S5, S6 |
| Sort keys | Not a problem here | Every wallet query uses the key |

A schema change alone would lower the price of each read. It would not lower the number of reads. Both are needed, and the number is the larger factor.

---

## 6. What changed across builds

Production ran 10 builds between 2026-11-19 and 11-23. The measured window (11-17 to 11-22) spans most of them. The code traced is commit `7541a10fc9`, which went live on 2026-11-23 at 10:17 UTC, after the window.

| Change | First build that carried it | Deployed | Measured effect |
|---|---|---|---|
| Existence check before the summary head read | `7acf4319de` or earlier | on or before 2026-11-19 | `card_heads` from 2.17 million to about 100,000 calls a day |
| `version_probe` 2-second limit | not identified | between 11-17 and 11-18 | From 6,802 to 126 GB a day (INFERRED cause) |
| Ask for a lost checkpoint once per process | `18b12b975f` | 2026-11-20 | `card_head_exists` from 2.06 to 1.1 million a day |
| Let the largest wallets start a re-parse | `18b12b975f` | 2026-11-20 | `raw_tx_wallet` from 1.3 to 19.1 TB a day |
| Record re-parses that end without an archive | `177228a90c` | 2026-11-21 18:32 UTC | 2.2 TB on the partial day 11-23 |
| Two-stage position read | `7541a10fc9` | 2026-11-23 10:17 UTC | `card_positions` from 19.8 to 2.2 GB an hour |
| Per-trade advance steps and the pending-floor table | `7541a10fc9` | 2026-11-23 10:17 UTC | First 3.3 hours: 22 advances written, 2,614 invalidations, 2,033 catch-ups with no checkpoint, 0 advanced |

The new build's first hours do not yet show the summary path working. Three hours right after a restart is too short to judge it.

---

## 7. What the team already knows and intends

From the code and the architecture document (CODE). This matters because several findings above are known trade-offs, not oversights.

| Topic | What the document says |
|---|---|
| The read floor | It is called "the 1.8M-row floor lesson", learned from the older day-partitioned table. The current design was sized for "10 to 50 parts times one granule" |
| The 16 GiB merge cap | Chosen to bound the free disk one merge can need, on a disk shared with market data. The stated cost: "more parts for FINAL to merge at read time on the biggest tables" |
| Wallet hash buckets | Rejected: "more parts per insert, no gain < ~1B legs". `legs` is now at 839 million rows |
| Retention | "no TTL on truth tables" |
| The target for summaries | One head row per wallet, moved on each trade, with no folding at read. Stated cost per trade: three bounded reads and one insert set |
| The count before a read | Added after whole-wallet reads of 3 to 4 GiB killed 2 GiB pods |

Six statements in comments or documents no longer match the code. They are listed in `01-architecture.md` section 5.

---

## 8. Directions the evidence supports

Not decisions. Each is a direction with the evidence behind it and what would have to hold for it to be safe. The detail and the trade-offs are in the file named.

| # | Direction | Addresses | What must hold | Where |
|---:|---|---|---|---|
| 1 | Make the incremental path complete before anything else: find why advances are refused, why seeds fail, and why checkpoints are withheld | A1, A3, A4, A5 | The counters have outcomes but few reasons. The first step is to label them | `04` §3 |
| 2 | Keep checkpoints so a correction replays from before the change, not from the first transaction | A2, A8, A9 | Cost basis depends on order, so the replay must start before the earliest affected row for each asset | `04` §6.4 |
| 3 | Hold a rebuild until its rates are final, in place of computing it and discarding it | A6 | A way to know when a minute's rate has settled | `07` §6 |
| 4 | Coordinate rebuilds and warm-ups per wallet across pods | A9, A10 | A claim that both walker pods and both API pods honour | `07` §4 |
| 5 | Guard a summary write with a key-and-version read, and remember "no summary" | Q2, Q6 | The writer must learn when the walker writes a summary | `04` §9.4 |
| 6 | Give the archive its own layout, retention and possibly its own store | S2, S3, S10, Q1, A12 | A decision on how far back a parser fix must reach | `05` §8 |
| 7 | Lower the floor: fewer parts per wallet, smaller granules on the state tables, or a per-part wallet filter | S1, S8 | Merge capacity and disk headroom; the server has 4 CPUs | `06` §10 |
| 8 | Bytes for signatures and addresses; integers as wide as the values; codecs | S4, S5, S6 | A rebuild of the tables; a per-chain decision on integer width | `02` §4 |
| 9 | Replace the per-page count and the whole-wallet probe with state the system already stores | Q4, Q5 | The stored counts must be current, or the guard must fail safe | `04` §8, §10 |
| 10 | Rewrite `fold_page_bounds` as a streaming read | Q7 | A test on a large wallet | `03` §5.8 |
| 11 | Treat very large wallets as their own design case | A13 | A threshold, and two paths that agree | `07` §10 |

Directions 1 to 5 are application changes. 6 to 8 are schema and storage. 9 and 10 are query changes.

**For the new chain,** the lesson is the order: design how wallet state is kept and corrected first, then the tables that make that cheap. The Solana tracker has a careful schema and a careful per-trade design, and still reads 23.8 TB a day, because corrections were handled by starting again.

---

## 9. How this audit was done, and its limits

- **Production measurements** are mine: `system.query_log`, `system.parts`, `system.columns`, `system.part_log`, `EXPLAIN`, and the tracker's own Prometheus counters.
- **Code tracing** was done by four helper agents across this audit and the earlier phases (statement inventory, logic and correctness, architecture and workers, column meanings). I re-read the source behind the conclusions the reports rely on; those are marked VERIFIED. The rest is marked CODE.
- **One of my own queries was too heavy.** A cardinality query over the whole 1.6-billion-row transaction table read 145.75 GiB in 175 seconds before it finished. I had stopped it on my side, but it kept running on the server. I replaced it with a read of a single part. It is recorded in `evidence/my_oversized_query_cost.txt`.
- **Not queried:** the tracker's Postgres database and Redis. Queue figures come from the tracker's exported metrics.
- **Not tested:** none of the alternative SQL or layouts was run. Every "possible approach" is untested.
- **Window:** 6 days of query log, during which the code changed several times. The new build has 3.3 hours of data.

---

## 10. Not determined

| Gap | Why it matters |
|---|---|
| Why per-trade advances are refused, why seeds fail, why checkpoints are withheld | These are the reasons behind A1, A3 and A5. The counters lack a reason label |
| Which trigger causes most repeat passes | Needed to choose between directions 2, 3 and 4 |
| The share of transactions archived for more than one wallet | Sizes direction 6 |
| How far back a parser fix must reach | Decides the archive's retention |
| The effect of the 2026-11-23 build | Needs a quiet week |
| Which stream provider is live | Affects how long an outage can be replayed |
| The remainder of the brief | The text was cut off in section 9 |
