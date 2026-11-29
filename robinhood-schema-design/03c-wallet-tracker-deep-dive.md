# Phase 3c: wallet tracker deep dive

> **Refined on 2026-11-23 by the dedicated wallet tracker audit** (`wallet-tracker/`). Two points below are superseded. (1) Section 8 says each page is read twice on average. The average is right, the shape is not: 73% of page statements ran once and 27% ran 2 to 6 or more times, hours apart. (2) The audit adds the tracker's own counters, which show the per-trade update succeeding for 0.5% of summary writes. See `wallet-tracker/00-summary-and-problem-register.md`.

Why the wallet tracker reads 23.8 TB a day, what in its design causes that, and what could and could not safely change. Investigation only. Nothing here is a decision.

Labels: **MEASURED** (production; the 6 days 2026-11-17 to 11-22, or the date given), **CODE** (commit `7541a10fc9`; file and line are in `evidence/phase3/wallet-tracker-logic-and-correctness.md`), **VERIFIED** (code I read myself to check a helper agent's claim), **INFERRED**.

---

## 1. The answer in short

1. **The workload is the tracker re-deriving state it already had.** 98% of its 23.8 TB a day is its own writer and walker. 0.44 TB is a user request.
2. **The stored summary exists, but almost every event that the writer did not see itself throws it away.** A late transaction, a filled gap, a re-parsed transaction, a restart, or memory pressure all end in the same place: read the whole wallet again from the first transaction.
3. **There is no "update from where I left off" path for those cases.** The code detects that the stored state is out of date. It never patches it. Every refusal becomes a rebuild from the beginning (CODE).
4. **Three smaller patterns sit on top.** A count before every read (a memory guard), a read of the summary before every write of it (because ClickHouse has no compare-and-set), and a whole-wallet scan to ask "did anything change".
5. **The table layout sets a floor of about 60,000 rows on every one of those reads.** The parts are capped at 16 GiB by a table setting, so a 193 GiB table has about 30 parts, and a wallet's rows are in all of them. The floor grows as the table grows.
6. **The raw transaction archive has exactly one reader: the re-parse job.** It read 57.4 TB in 7 days. Its `body` column is 85.6% of a 597 GiB table.
7. **A few very large wallets dominate everything.** 10 wallets hold 57.9% of all ledger rows. The largest has 190 million rows.
8. **The team is already moving to per-trade updates.** Five changes shipped on 2026-11-23, after the measured window. They are tested in memory, not yet measured in production.

---

## 2. Validation of the Phase 2 findings

| Phase 2 claim | Check | Result |
|---|---|---|
| The wallet tracker reads 23.8 TB a day | Recounted by database user | Confirmed: `wt_walker` 18.26, `wt_live` 5.14, `wt_api` 0.44 TB a day |
| On 2026-11-22 one query read 19.1 TB for 5 wallets | Re-extracted the wallet and the paging cursor from every call | Confirmed: 73,248 calls, 5 wallets, 19,100 GB. The top three took 7,193, 6,638 and 4,823 GB |
| Those calls are the same pages read again | Counted distinct cursors | **Not the case.** 34,326 distinct cursors in 34,340 calls for the largest wallet. Each page is read once. It is one very long walk, not a loop |
| The raw body is 85.6% of the table | `system.columns` | Confirmed: 523,363 MiB of 596.89 GiB |
| The floor is about 60,000 rows per call | `EXPLAIN indexes = 1` on the real statements, and part inspection | Confirmed and explained in section 6 |
| About 10,285 wallets have a summary and get millions of queries | Recounted | Confirmed, with a correction: most summary reads were for wallets that have **no** summary (section 3.1) |
| The same statement is issued twice | Counted byte-identical statements on 2026-11-22 | New finding: `fold_wallet_tx_page` ran 224,125 times with 112,628 distinct texts. On average every page statement ran twice |

---

## 3. A. Why wallets with summaries are still read millions of times

### 3.1 The five loops (CODE, VERIFIED for the first two)

| Loop | Service | What starts it | What it reads |
|---|---|---|---|
| 1. Per-trade summary write | writer | Every confirmed transaction of a tracked wallet | The summary head, before writing it |
| 2. Catch-up for large wallets | writer | Every transaction of a wallet too large to hold in memory; a 30-second tick; a 15-minute check | Head, a count of the tail, the tail, touched positions |
| 3. In-memory state seed | writer | First transaction after a restart, an eviction or a dropped state; and one wallet every 5 minutes as a check | A count, then the whole wallet up to 196,607 rows |
| 4. Rebuild and re-parse | walker | A history walk or gap fill finishes; a parser change; a rebuild request | The whole ledger, page by page; and the raw archive |
| 5. Fold for a request | API | A PnL request the stored summary cannot answer | A whole-wallet scan to check for change, then the whole wallet |

### 3.2 What each heavy query is for

| Query | GB/day | Is it rebuilding state that is already stored? | Why the stored state is not used (CODE) |
|---|---:|---|---|
| `raw_tx_wallet` | 9,192 | It re-reads inputs, not state | A parser change means the stored outputs may be wrong. Only the inputs can fix them |
| `card_heads`, `card_head_exists` | 4,497 | No. It is the guard before a write | No compare-and-set in ClickHouse, and no cache of the head in the process |
| `fold_wallet_tx_page`, `fold_legs_page` | 5,949 | Yes | A rebuild has no way to start from the previous result. It starts from the first transaction |
| `version_probe` | 1,291 | It scans history to learn if anything changed | It validates an in-memory cache in one API process |
| The count pair | 1,108 | It counts history | It is a memory guard for the read that follows |
| `fold_wallet_tx_capped`, `fold_legs_capped` | 680 | Yes | The in-memory state is lost on restart and eviction |
| `fold_wallet_tx`, `fold_legs` | 417 | Yes | The summary has unknown parts, or no calendar buckets for a large wallet |
| `fold_page_bounds` | 285 | It scans heights to plan pages | A paged fold has no resume point |

### 3.3 Most head reads were for wallets with no summary

A code comment, checked against the source (VERIFIED, `store/card_ch.rs:365-371`): most single-summary reads are for wallets that have no summary, about 2.1 million a day. They come from wallets too large for the in-memory path. Every transaction of such a wallet starts a catch-up, which reads the head, finds nothing, and asks the walker for a rebuild.

MEASURED effect of the fix that shipped on 2026-11-18 (a cheap existence check in front of the full read):

| | 11-17 | 11-18 | 11-19 | 11-22 |
|---|---:|---:|---:|---:|
| `card_heads` calls | 2,174,876 | 1,227,109 | 105,074 | 158,874 |
| `card_head_exists` calls | 0 | 1,061,953 | 2,057,330 | 1,085,568 |

The expensive read fell 20 times. The number of questions did not fall. On 2026-11-22 one wallet was asked "do you have a summary" 161,935 times.

### 3.4 The ledger sees things the in-memory state does not

VERIFIED (`events/task.rs:564-566`): the writer's per-trade path skips every row that did not come from the live stream. History loads, gap fills and re-parsed rows are written by the walker and never reach the in-memory state.

So the stored summary is advanced only for live trades. Everything else is found later by a check, and the answer to a failed check is always a rebuild.

---

## 4. B. What can be maintained incrementally, and what cannot

### 4.1 What is already advanced per trade (CODE)

The per-trade update exists and is tested against a full fold for both cost methods.

| Value | Stored in | Advanced per trade today? | Can it be advanced from the previous state plus the new transaction alone? |
|---|---|---|---|
| Native balance | summary head, JSON | yes | Yes |
| Transaction counts | summary head | yes | Yes. A late transaction changes the count below the head and must be detected |
| Holdings and positions | `pos_state`, `pos_ckpt` | yes, touched assets only | Yes, if the position row exists and is current |
| Realized PnL | positions and summary | yes | Yes, with the exceptions in 4.2 |
| Unrealized PnL | not stored | computed at read from held positions and current prices | Not applicable |
| Win and loss counts | summary, buckets | yes | Yes |
| Calendar (15-minute buckets) | `wallet_bucket` | yes, when the head has buckets | Yes. Large wallets have no buckets, so their calendar is always folded |
| Cost basis, weighted average | position rows | yes | Yes. Integer arithmetic, exact |
| Cost basis, FIFO | position rows (a queue of lots) | supported, but only the default method is advanced in production (INFERRED) | Yes, but the state is not bounded in size. The code refuses past 512 rows |
| Last active | summary head | yes | Yes |
| Tokens created by the wallet | on ledger rows | **no**. Read from the whole wallet per request | It would be a set per wallet. A re-parse can change it |
| Fees, rent, rate-source counts | summary, JSON | yes | Yes, except when a sum must be taken back out |

### 4.2 Where incremental update is refused today (CODE)

The per-trade step refuses, and asks for a rebuild, when it meets any of these:

| Case | Why it cannot be done from the previous state alone |
|---|---|
| A transaction that arrives late, below the current head | Cost basis depends on order. A trade inserted in the past changes every later result for that asset |
| A history load or gap fill | Same. And the writer never sees these rows |
| A parser change | Old rows change meaning. Every stored checkpoint is marked stale |
| A repeated signature at a different position | Evidence of a conflict |
| A liquidity-pool leg | Its cost lives in wallet history that no stored row keeps |
| A gasless sell (intent hand-off) | It is valued by a fill that arrives up to 120 seconds later, and a rival hand-off can unpair it |
| A swap valued from a market trade | The valuation reads `pulse.trades`. A late market row changes an old valuation without any ledger row changing |
| An unsettled SOL/USD rate | The USD value is not final yet. The step waits up to 600 seconds, then rebuilds |
| More than 512 history rows or 256 assets touched in one step | A bound chosen to keep one step small |
| A sum that would have to be taken back out | The stored aggregates can add but not subtract |

Two conclusions follow, both from the code:

1. **Most wallet values can be maintained incrementally, and already are for live trades.** The brief's caution is right for a specific list of cases, not in general.
2. **The cost is in what happens after a refusal.** Every case above leads to the same response: rebuild from the first transaction. There is no rebuild from "the last good state before the changed point" (CODE; the helper agent could not find one and marks its absence as INFERRED from the module that builds lineages).

### 4.3 Corrections, duplicates and reprocessing (CODE)

| Event | What the system does |
|---|---|
| The same transaction delivered twice | Ledger rows replace by identity. Inserts carry a deduplication token. The in-memory state remembers the last 64 keys |
| A transaction arrives late | In-memory state is dropped and re-seeded from the whole wallet. A large wallet is invalidated and queued for rebuild |
| A block is abandoned | Not expected after a write. Rows are written only once a slot is confirmed |
| A parser change | A sweep queues a re-parse for every affected wallet. Rows are rewritten at a higher version, dropped rows are tombstoned, then the summary is rebuilt |
| A gap is filled | The walker writes the rows. The job ends, and the wallet is rebuilt in full |
| Two writers at once | A writer epoch with a random tiebreak. The loser stops |
| Writer and walker both write a summary | The version number decides |

**Versioning.** Ledger rows carry a version made of the parser version and a sequence, so a newer parser always wins. The summary carries a 212-bit version built from the fold version, the position in the ledger, the transaction count and a write counter. It is stored as two 128-bit halves because the client cannot send a 256-bit integer.

**Idempotency.** Ledger writes are idempotent by key and by token. Summary writes are not: they are "read the head, check it, insert a newer version".

---

## 5. C. The raw transaction archive

### 5.1 Facts

| Question | Answer | Basis |
|---|---|---|
| What is in `body`? | The whole normalized transaction as JSON: account keys, balance changes, decoded events and calls. Not the original RPC payload | VERIFIED (`writer.rs:505-519`) |
| How large is it? | 523 GiB compressed at ZSTD(6), ratio 7.5. About 4.6 KB per row uncompressed | MEASURED |
| How many rows? | 934 million, 18.8 million added a day | MEASURED |
| Who reads it? | One query, `raw_tx_wallet`, by the walker. 209,209 calls and 57.4 TB in 7 days. Two ad-hoc ops reads besides | MEASURED (`evidence/phase3/raw_tx_readers_7d.tsv`) |
| What for? | To re-parse stored transactions after a parser change, without paying the RPC provider again | VERIFIED (code comment: "so a parser fix re-derives it for zero credits") |
| Does the reader need the whole body? | Yes. The re-parse runs the full decomposition on it | CODE |
| Is one transaction stored once? | No. Once per tracked wallet it touches. A transaction with two tracked wallets is stored twice with the same body | VERIFIED |
| Is there a retention rule? | No TTL | CODE |
| How often does the parser change? | 13 versions between 2026-10-10 and 2026-11-09. Nine of them in the 8 days from 10-20 to 10-27 | CODE (git history) |

### 5.2 Why one page costs 273 MB

MEASURED per call: 57,066 rows read, 998 returned, 273 MB.

- The statement asks for 1,000 rows of one wallet from a height onward, in order, with `FINAL`.
- The table has about 59 parts. The wallet has rows in all of them.
- To return the next 1,000 rows in order, ClickHouse opens every part and reads at least one granule of 1,024 rows from each: 59 times 1,024 is about 60,000 rows.
- Every one of those rows carries a 4.6 KB body. 60,000 times 4.6 KB is about 275 MB.

So for each row returned, 57 rows of body are read. The cause is the part count multiplied by a wide column, not the filter.

### 5.3 What the measured burst was

`raw_tx_wallet` went from 1.2 TB on 11-18 to 19.1 TB on 11-22. From the commit history and the deploy record (`evidence/phase3/wt_commit_deploy_map.txt`):

- A change deployed on 2026-11-20 let the largest wallets start their re-parse (before it, they were stopped by a timeout).
- A fix deployed on 2026-11-21 18:32 UTC stopped re-parse jobs from restarting at the beginning when they ended without recording a result. Its commit message counts 62 jobs in 24 hours, of which 40 ended that way.
- On 2026-11-23 (partial day) the query was back to 2.2 TB for 3 wallets.

So the 19.1 TB day was a real first pass over a few very large wallets plus some repeated starts. It is a recurring cost: it comes back with every parser change.

### 5.4 Different needs, same table

The archive and the ledger have different jobs, and today they share one storage design:

| | Ledger (`wallet_tx`, `legs`) | Archive (`raw_tx`) |
|---|---|---|
| Read by | Every fold, every page, every count | The re-parse only |
| Read how often | 800,000 times a day | In bursts, after a parser change |
| Row size | Small, typed columns | 4.6 KB JSON |
| Needs fast point access | Yes | No. It is read as a range, start to end |
| Needs to be kept | As long as the wallet is tracked | As long as a re-parse may be needed |

This is the evidence for treating retention and layout of the two separately. Whether to do so is a Phase 4 question.

---

## 6. D. The part and granule floor

### 6.1 What was measured

`EXPLAIN indexes = 1` on the real production statements (`evidence/phase3/explain_wt_statements.tsv`):

| Statement | Table | Parts selected | Granules selected | Total granules |
|---|---|---:|---:|---:|
| `fold_wallet_tx_page` | `wallet_tx` | 31 of 31 | 44 | 786,138 |
| `fold_legs_page` | `legs` | 24 of 25 | 56 | 412,470 |
| `fold_page_tx_rows` (whole wallet) | `wallet_tx` | 32 of 32 | 15,913 | 786,139 |
| `version_probe` (a large wallet) | `wallet_tx` | 33 of 33 | 15,914 | 786,140 |
| `raw_tx_wallet` | `raw_tx` | 59 of 59 | 60,444 | 913,449 |
| `card_heads` | `wallet_card` | 3 of 7 | 3 | 10 |
| `card_positions` | `pos_state` | 14 of 14 | 24 | 12,689 |

The index is selective: 44 of 786,138 granules. But it selects at least one granule in every part.

A direct check on one small wallet: its rows were in 3 parts, and the index still selected 30 granules in 29 of 31 parts. The sparse index cannot rule out a part when the wallet's key falls inside that part's range.

### 6.2 Why there are 30 parts

| Fact | Value | Basis |
|---|---|---|
| Table setting on `wallet_tx` and `raw_tx` | `max_bytes_to_merge_at_max_space_in_pool = 17179869184` (16 GiB) | MEASURED, table DDL |
| Server default for that setting | 150 GiB | MEASURED |
| `wallet_tx` size and parts | 193 GiB, 33 parts, the largest 17.0 GiB | MEASURED |
| `raw_tx` size and parts | 597 GiB, 60 parts, 42 of them between 10 and 100 million rows | MEASURED |
| Partitioning | By `chain`: one partition | MEASURED |

A merge never produces a part above 16 GiB. So the part count is roughly the table size divided by 16 GiB, and it grows as the table grows. Each part holds a time slice of inserts, sorted by wallet inside. A wallet that has been active over the table's life is in every part.

**So the floor is not fixed. It rises with data volume.** At today's sizes it is about 61,000 rows on `wallet_tx` (30 parts times 2,048) and about 60,000 on `raw_tx` (59 times 1,024).

### 6.3 What the cap protects, and what it costs

MEASURED over 6 days:

| Table | Inserted GB/day | Merged GB/day | Merge work per inserted byte |
|---|---:|---:|---:|
| `raw_tx` | 22.3 | 184.2 | 8.3 |
| `wallet_tx` | 7.1 | 133.2 | 18.8 |
| `legs` | 2.0 | 73.4 | 36.7 |
| `pos_state` | 6.5 | 52.4 | 8.1 |
| `wallet_card` | 0.3 | 44.9 | 150 |

Without a cap, merges would rewrite ever-larger parts. With it, reads touch ever more parts. On 2026-11-22, wallet tracker tables took 10,247 of the server's 16,379 seconds of merge time.

### 6.4 Is it layout, ingestion, or query design?

| Cause | Verdict | Evidence |
|---|---|---|
| Table layout | Yes. One partition, parts capped at 16 GiB, and a key that spreads each wallet over all parts | Sections 6.1 and 6.2 |
| Ingestion fragmentation | Partly. 88,395 new parts a day on `wallet_tx` at 591 rows each. They merge, so they are not the steady-state cause, but they drive the merge load | MEASURED, Phase 1 |
| Query design | Partly. `FINAL` on every read forces a merge across all parts. Asking for a count costs the same floor as asking for the rows | MEASURED |
| Wide columns | They multiply the floor. 60,000 rows is cheap for a count and 273 MB for the archive | MEASURED |

It is a combination. The layout sets the floor, wide columns set its price, and the application pays it millions of times a day.

### 6.5 How wallets are distributed (MEASURED)

| | |
|---|---:|
| Wallets in `wallet_tx` | 7,109 |
| Total rows | 1.60 billion |
| Median wallet | 18,295 rows |
| 90th percentile | 193,382 rows |
| 99th percentile | 1,429,403 rows |
| Largest wallet | 190,134,843 rows |
| Wallets over the in-memory limit of 196,607 rows | 697 |
| Wallets over 1 million rows | 87 |
| Share of rows in the top 10 wallets | 57.9% |
| Share of rows in the top 100 wallets | 73.2% |

Half the table is ten wallets. Any design has to treat them as their own case.

---

## 7. E. Count-before-read and read-before-write

### 7.1 Count before read

**What it is for (CODE, VERIFIED for the seed path).** It is a memory guard, not a freshness check. Whole-wallet reads of 3 to 4 GiB killed 2 GiB pods (recorded in the architecture doc and in memory notes on the manifests). Each count feeds one decision:

| Reader | Decision |
|---|---|
| In-memory seed | Over 196,607 rows: do not read, switch to the large-wallet path |
| Large-wallet catch-up | Tail over 4,096 rows: refuse and rebuild |
| Paged fold | Does this page fit in memory |
| Re-parse page | Is this range too large to load |
| 15-minute check | Does the ledger's count below the head match the head's count |

**What it costs (MEASURED).** 173,928 pairs a day, 1,108 GB a day, each reading the 61,000-row floor to return one number.

**What is already in hand (CODE).** The summary head stores the transaction count. Whole summaries also store row counts and the newest write time. A wallet already marked as "large" never counts again. The writer inserted the stream rows itself, in the same process.

**Could it be replaced?**

| Alternative | Correctness | Note |
|---|---|---|
| Use the count stored on the head for "is this wallet too large" | Safe as an upper-bound guard only if the head is current. It does not know rows above the head | The decision is a memory guard, so an over-estimate is safe and an under-estimate is not |
| Enforce the limit inside the read | Already done for the seed: the read is capped, and the code says the count is only "a cheap early refusal" | VERIFIED (`events/task.rs:1407-1410`). So for the seed path the count is an optimisation, not a safety need |
| Keep a per-wallet row count as maintained state | Exact only if every writer of the ledger updates it, including the walker | Nothing on the ledger side keeps one today (CODE) |

### 7.2 Read before write

**What it protects (CODE).** The invariant in the code is: a summary is always the result of one exact prefix of the ledger, never a mix. An update is applied only if the stored head stands exactly where the writer last left it.

Without the read, these become possible:

1. Adding a trade to a summary the walker has already rebuilt with that trade in it.
2. Writing over an invalidation.
3. Writing after a half-finished write, where positions landed and the head did not.

**Why it is a read.** VERIFIED (`store/card_ch.rs:24`): "ClickHouse has no compare-and-set." The guard runs in the process, and the version number settles races between processes.

**What it costs (MEASURED).** 4,497 GB a day and 1.77 million calls. The full head read is 6.6 MB per call because it selects two JSON columns.

**Could it be replaced?**

| Alternative | Correctness | Note |
|---|---|---|
| Cache the head in the one process that owns the wallet | Safe only if no other process writes that wallet's summary. Today the walker and the API also write | One shard owns a wallet's writes inside the writer (CODE), but not across services |
| A version check without reading the wide columns | Safe. The guard needs the key and the version, not the JSON | The existence check added on 11-18 is a step in this direction |
| A store with atomic conditional writes for the head | Removes the read. Moves the head out of ClickHouse | A storage architecture question for Phase 4 |
| Idempotent, order-independent writes | Not possible for cost basis, which depends on order | Section 4.2 |

### 7.3 Probe before fold

`version_probe` scans a wallet's rows to decide whether a cached fold is still valid (VERIFIED, `api/pnl.rs:1168`). It read 974,498 rows per call on average, and 859 calls a day failed on its 2-second limit.

The same answer, "has this wallet's ledger changed", is what the head's stored counts and newest-write time describe. The code does not use them for this (CODE).

---

## 8. The repeated statement

MEASURED on 2026-11-22: the page read ran 224,125 times with 112,628 distinct statement texts, and its legs partner 224,113 times with 112,758. The count pair ran 263,356 times with 106,065 texts.

So on average each page of each wallet was read twice in the day with the identical statement. The code path that does this was not pinned down. Two walker replicas run in production. A re-parse page also reads the stored rows for the same range to compare and tombstone (CODE). Either would produce it. **Not determined.**

---

## 9. What changed around the measured window

From the commit history, matched to the production deploy record.

| Change | Deployed | Effect seen |
|---|---|---|
| Cheap existence check before the head read | on or before 2026-11-19 | `card_heads` fell 20 times (MEASURED) |
| Ask for a lost lineage once per process | 2026-11-20 | `card_head_exists` fell from 2.06 to 1.1 million a day (MEASURED) |
| Let the largest wallets re-parse past a probe timeout | 2026-11-20 | `raw_tx_wallet` rose from 1.3 to 19.1 TB a day (MEASURED) |
| Record re-parses that end without an archive | 2026-11-21 18:32 UTC | 2.2 TB on the partial day 11-23 (MEASURED) |
| Two-stage position read | 2026-11-23 10:12 UTC | After the window. Not measured |
| Per-trade advance steps S1 to S5, pending-floor table | 2026-11-23 10:12 UTC | After the window. Not measured |

Production was deployed 10 times between 2026-11-19 and 11-23. The code traced in Phase 2 (`7541a10fc9`) went live on 11-23 at 10:12 UTC, after the measured window. So the measurements describe the builds of 11-17 to 11-22, and the code description is one build later. The differences that matter are in the table above.

**The team's stated target (CODE, architecture doc):** one head row per wallet, moved on each trade, with no folding at read. Stated cost per trade: three bounded reads and one insert set. The helper agent notes that most of the 11-23 changes add reads before they remove any, and that they are parity-tested on in-memory tables, not on live ClickHouse. That is INFERRED and unmeasured.

---

## 10. Root causes, in order

| # | Root cause | Kind | Evidence | Bytes it explains |
|---:|---|---|---|---:|
| 1 | Any change the writer did not see leads to a rebuild from the first transaction. There is no resume from a checkpoint before the change | Application architecture | CODE; rebuild and seed families | about 7.3 TB a day |
| 2 | The archive of inputs is re-read in full after each parser change, through a layout that reads 57 rows of body per row returned | Data lifecycle, physical organization | MEASURED | 9.2 TB a day, in bursts |
| 3 | The summary is guarded by a read because the store has no conditional write, and the guard read selected wide JSON columns | Application architecture, schema | VERIFIED | 4.5 TB a day, falling |
| 4 | Parts capped at 16 GiB in one partition, so every wallet read touches every part, and the floor grows with the table | Physical organization | MEASURED | It multiplies causes 1, 3 and 5 |
| 5 | Counts and probes that scan the ledger to return one number | Query, duplicate processing | VERIFIED | 2.7 TB a day |
| 6 | State held only in memory, lost on restart and eviction, with a 50,000-position budget | Application architecture | CODE; 10 deploys in 5 days | part of cause 1 |
| 7 | A few wallets with tens of millions of rows share one design with ordinary wallets | Schema, application | MEASURED | most of causes 1 and 2 |

---

## 11. Not determined

| Gap | What would close it |
|---|---|
| Which code path issues each page read twice | Read the walker's re-parse and rebuild paths side by side with one wallet's query log |
| How many of the 8,877 wallets asked "do you have a summary" really have one, or are on the large-wallet path | A join of the query log against `wallet_card` |
| The effect of the 11-23 changes | Re-measure after a quiet week |
| The split of `version_probe` calls between its callers | The callers are not distinguishable in the query log |
| Whether any caller asks for the FIFO method | Not found in the API code |
| Whether a flag set through the shared secret overrides a manifest value | The secret was not read |
