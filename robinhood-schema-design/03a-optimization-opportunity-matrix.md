# Phase 3a: optimization opportunity matrix

The ten opportunities from Phase 2, each evaluated on its own, plus five that Phase 3 found. Ranked. None of these is an architecture decision.

Labels: **MEASURED** (production, 2026-11-17 to 11-22, per day), **REHEARSAL** (the team's September test of token-ordered trades on the testing cluster), **OCTOBER** (the earlier program's before and after numbers), **CODE**, **INFERRED**.

---

## How to read the numbers

- **Addressable bytes** is the measured daily read volume of the query families the opportunity touches. It is an upper bound on what the opportunity can remove, not a prediction.
- The opportunities overlap. One family is often touched by two or three of them. **The addressable figures must not be added together.**
- **Expected reduction** is given only where a measurement supports it: a ratio measured on production, in the rehearsal, or a before and after from October. Where there is none, it says "not measured".
- Total reads today: 41.3 TB a day. Total SELECT CPU: 111,481 seconds a day. Disk: 1,760 GiB.

---

## 1. Ranking

Ranked by addressable bytes, then by how strong the evidence is. "Type" separates what can be done on the existing system from what is a design choice for the new chain.

| Rank | Opportunity | Addressable GB/day | Addressable CPU s/day | Evidence for the size of the gain | Complexity | Correctness risk | Type |
|---:|---|---:|---:|---|---|---|---|
| 1 | O7. State that updates from a checkpoint | 16,900 | 64,500 | Strong: October cut counters from 25.4 to 1.2 TB a day this way | High | High | Architectural |
| 2 | O1. Trades readable by token | 14,900 | 25,000 | Strong: 41 to 158 times (production), 14 to 250 times (rehearsal) | Medium | Medium | Architectural, already designed |
| 3 | O11. Separate the raw archive from queried data | 9,200 | 12,100 | Strong on cause, none on a remedy | Medium | Low | Architectural |
| 4 | O5. Large blobs out of often-read rows | 4,400 (without the archive) | 6,500 | Strong: 25 times measured on one case | Low to medium | Low | Both |
| 5 | O13. Guard a write without a full read | 4,800 | 11,800 | Strong: the 11-18 change cut the full read 20 times | Low to medium | Medium | Quick win, then architectural |
| 6 | O6. A cheap "has anything changed" | 3,200 | 11,500 | Medium: the data is already stored, unused | Low to medium | Medium | Quick win |
| 7 | O15. Stop running the same page read twice | up to 3,500 | up to 21,000 | Medium: measured, cause not found | Low | Low | Quick win |
| 8 | O4. Part count and granule size for key lookups | 2,400 directly; multiplies O1, O7 | 14,700 | Strong: 12 times and 180 times measured on two re-layouts | Low at creation, high later | Low | Both |
| 9 | O3. Per-token running facts in one place | 9,700 (mostly inside O1 and O7) | 23,800 | Medium | High | High | Architectural |
| 10 | O9. Very large wallets and tokens as their own case | inside O7 and O11 | | Strong on concentration | Medium | Medium | Architectural |
| 11 | O8. How many candle families | 370 reads; 8,100 s/day of insert time | | Strong on cost, needs product input | Medium | Low | Architectural |
| 12 | O12. Hashes and addresses as bytes, stored once | storage: about 605 GiB is signatures | | Medium: 27% by arithmetic, 1.36 times measured for ZSTD | Low at creation | Low | Architectural |
| 13 | O10. One identity store | 600 | 3,200 | Medium | Medium | Medium | Architectural |
| 14 | O2. A path for reads by trader | 250, but the slowest queries | 700 | Weak on size, clear on need | Medium | Low | Architectural |
| 15 | O14. Fewer, larger inserts into small state tables | merge load: 45 GB/day for an 8 MB table | | Strong on cost | Low | Low | Quick win |

---

## 2. Quick wins and architectural improvements

**Quick wins on the existing Solana system.** These need no schema redesign. They are listed because they show the direction, not because this project implements them.

| Opportunity | What it would touch | Why it is quick |
|---|---|---|
| O15 | The duplicated wallet page read | It is the same statement twice. Finding the caller is the work |
| O13, first step | Read only key and version columns for the guard | The 11-18 change already did this for one path |
| O6 | Use the counts the summary already stores | The fields exist and are not used for this |
| O14 | Batch inserts into `wallet_card` and similar | 65,835 inserts a day into 18,000 rows |
| O1 | Switch on the token-ordered table that is already built | Designed, rehearsed and flagged off. It needs its 8-hour change window and the helper table for block-range readers |

**Architectural improvements for the new chain.** These are choices that are cheap before the first row is loaded and expensive after: O7, O1, O11, O4, O3, O9, O8, O12, O10, O2.

---

## 3. The ten Phase 2 opportunities, one by one

### O1. Organise trades for reads by token

| | |
|---|---|
| Supporting evidence | 53 families read `pulse.trades`, 14.9 TB a day. 92% of those bytes filter by token (MEASURED) |
| Root cause | The table is sorted `(slot, signature, event_index)`. A bloom filter stands in for a sort order and removes nothing for busy tokens |
| Proposed direction | A trade table whose leading sort column is the token |
| Expected reduction in reads | 41 to 158 times per token read (MEASURED on 7 tokens). 14 to 250 times across 17 query shapes (REHEARSAL). After the switch in the rehearsal, deadline failures on these shapes went to zero |
| Expected CPU reduction | Not measured directly. The families touched use about 25,000 CPU seconds a day. In the rehearsal, p95 latency on the heaviest shape fell from 28.5 s to 121 ms |
| Storage impact | 38.5% smaller (REHEARSAL). Modelled for production then: 248 to about 155 GiB |
| Ingestion impact | Merge work per inserted byte is the same in both orders: 5.1 against 5.4 (MEASURED on `trades` and `trades_marks`) |
| What gets worse | Block-range reads 33 to 53 times worse; restart catch-up over 100,000 slots failed at the memory cap (REHEARSAL). They need a second, short, block-ordered copy |
| Engineering complexity | Medium. The table, the migration, the runbook and the routing code exist. For a new chain it is a creation-time choice |
| Correctness risk | Medium. The rehearsal found 171 events in one day that map to two tokens. The old key collapsed them; the new key keeps both |
| Dependencies | O4 (the floor remains after re-sorting), O2 (trader reads are not helped) |
| Confidence | High |

### O2. Plan separately for reads by trader

| | |
|---|---|
| Supporting evidence | `api_kol_day_chunk` p95 78.7 s; `pro_trader` p95 50.7 s. The trader bloom filter selects 3,352 of 3,352 granules (MEASURED) |
| Root cause | No table is sorted by trader. A day has 628,257 traders with a median of 2 trades, and one with 1.05 million |
| Proposed direction | Decide where trader-keyed reads live: a trader-sorted representation of trades, or the wallet ledger |
| Expected reduction in reads | Not measured. No trader-sorted table exists to compare with. Token order does not help: 103.1 against 118.5 million rows (REHEARSAL) |
| Expected CPU reduction | Not measured. About 700 CPU seconds a day today |
| Storage impact | A slim second copy costs storage. The existing slim token-sorted copy is 53.8 GiB for 30 days, and 75.7% of it is signatures |
| Ingestion impact | A plain copy view costs 6 ms per insert (MEASURED) |
| Engineering complexity | Medium |
| Correctness risk | Low for a copy. Two representations must agree |
| Dependencies | O12 (a copy without the signature column is much smaller); the wallet ledger design |
| Confidence | High that the need is real. Low on the size of the gain |

### O3. Keep per-token running facts in one place

| | |
|---|---|
| Supporting evidence | All-time high in 7 stores, first trade in 10, latest price in 9. A cold token page runs 11 to 13 statements over up to 11 tables (CODE). The stores disagree for 3 to 9% of sampled tokens (MEASURED) |
| Root cause | Each fact was saved separately as a workaround for an expensive read, each with its own rule |
| Proposed direction | One per-token state with one rule per fact, that can be corrected |
| Expected reduction in reads | Not measured as a whole. The families that reconcile these stores read about 9,700 GB a day, most of it `ath_seed`, which O1 and O7 also address |
| Expected CPU reduction | Not measured. About 23,800 CPU seconds a day in those families |
| Storage impact | Small. These tables total about 13 GiB |
| Ingestion impact | Fewer views on each trade insert. The views that feed these facts cost about 1,500 seconds a day (MEASURED) |
| Engineering complexity | High. Today the live owner is the indexer's memory |
| Correctness risk | High. A maximum cannot come down and a sum double-counts on replay. A single state must handle both |
| Dependencies | O7; the decision on who owns token state |
| Confidence | Medium |

### O4. Size granules and limit parts for point lookups

| | |
|---|---|
| Supporting evidence | In every key lookup measured, granules read equals parts read. Rows read is parts times granule size (MEASURED, 20 families) |
| Root cause | Default 8,192-row granules, day partitions, capped part sizes, and an unmerged cold tier |
| Proposed direction | Choose part count and granule size from the lookup pattern, at table creation |
| Expected reduction in reads | `cohorts` at 256 rows per granule: 41,000 to 3,425 rows per lookup, 12 times (MEASURED). `transfers` moved from day to month partitions: 26.6 million to 145,000 rows per call, about 180 times (MEASURED against OCTOBER) |
| Expected CPU reduction | Not measured |
| Storage impact | A larger index in memory with smaller granules |
| Ingestion impact | Wider partitions merge 8 to 27 times the inserted bytes, against 5 for day partitions (MEASURED) |
| Engineering complexity | Low when a table is created. High afterwards: each October re-layout was a rebuild and a swap |
| Correctness risk | Low |
| Dependencies | The server's merge capacity (4 CPUs, 16,379 seconds of merges a day now) |
| Confidence | High |

### O5. Keep large blobs out of rows that are read often

| | |
|---|---|
| Supporting evidence | `wallet_card`: 6.6 MB read to return 0.2 rows. `pos_state.report`: about 130 MB for 2.6 rows. `raw_tx.body`: 273 MB per page (MEASURED) |
| Root cause | JSON columns of 2 to 5 KB in tables whose rows are checked constantly, at 8,192 rows per granule |
| Proposed direction | Small, often-checked fields apart from large payloads |
| Expected reduction in reads | The key-only check reads 0.26 MB where the full head read took 6.6 MB: 25 times (MEASURED after the 11-18 change) |
| Expected CPU reduction | Not measured. The affected families use about 6,500 CPU seconds a day |
| Storage impact | None to small |
| Ingestion impact | None |
| Engineering complexity | Low to medium |
| Correctness risk | Low |
| Dependencies | O13 |
| Confidence | High |

### O6. Make "has anything changed" cheap

| | |
|---|---|
| Supporting evidence | `version_probe` reads 974,498 rows to return one row, and fails 859 times a day on its 2-second limit. The count pair reads 61,105 rows for one number, 173,928 times a day. `chart_trades_exist` reads 148,704 rows and returns nothing, 32,362 times a day (MEASURED) |
| Root cause | No stored per-key version or count that every writer maintains |
| Proposed direction | A small maintained version or count per key |
| Expected reduction in reads | Not measured. Addressable: 3,200 GB a day |
| Expected CPU reduction | Not measured. About 11,500 CPU seconds a day |
| Storage impact | Negligible |
| Ingestion impact | Each writer of the ledger must update it |
| Engineering complexity | Low to medium |
| Correctness risk | Medium. The counts exist as memory guards; an under-count is unsafe. A version that a writer forgets to bump gives a stale answer |
| Dependencies | O7, O13 |
| Confidence | Medium |

### O7. Design state so it updates from the last checkpoint, not from history

| | |
|---|---|
| Supporting evidence | Wallet rebuilds and seeds read about 7,300 GB a day. The all-time-high seed and its floor check read 7,888. Verification jobs read 1,826. A restart runs 16 full scans of the daily rollup. Every refusal of the per-trade step ends in a rebuild from the first transaction (CODE) |
| Root cause | State is detected as stale and then recomputed in full. There is no replay from a point before the change |
| Proposed direction | Checkpointed state with a correction path that replays a bounded range |
| Expected reduction in reads | By precedent, not prediction: October cut `counters_rebuild` from 25.39 to 1.19 TB a day and `exec_fee` from 7.75 TB to 0 by keeping exact state (OCTOBER) |
| Expected CPU reduction | Not measured. The families use about 64,500 CPU seconds a day, 58% of all SELECT CPU |
| Storage impact | Checkpoints add rows. The wallet tracker's checkpoint and position tables are 17 GiB today |
| Ingestion impact | More small writes per event. Today the summary tables already take 130,000 inserts a day |
| Engineering complexity | High |
| Correctness risk | High. Cost basis depends on order. The code lists ten cases it refuses to patch (`03c` section 4.2). A wrong patch is silent |
| Dependencies | O13 (a safe conditional write), O9 (large wallets) |
| Confidence | High on the cause. Medium on how much is safely achievable |

### O8. Decide how many candle tables are needed

| | |
|---|---|
| Supporting evidence | 8 candle tables in 4 families, plus 6 staging tables. The four 1-second candle views take 8,119 of 10,171 seconds a day of view time. One of them takes 231 ms per insert to write 866,474 rows a day (MEASURED) |
| Root cause | The same bars kept in four price units or groupings, each folded at insert time |
| Proposed direction | Establish which units and groupings the chart must offer, and which can be derived at read time |
| Expected reduction in reads | Small. Chart reads are 373 GB a day and are honest reads |
| Expected CPU reduction | On the insert side: up to 8,119 seconds a day, of about 19,400 spent inserting trades |
| Storage impact | The USD, quote and pool families are 38.5 GiB |
| Ingestion impact | The largest of any opportunity. Each trade insert takes 1,112 ms today |
| Engineering complexity | Medium |
| Correctness risk | Low |
| Dependencies | Product input |
| Confidence | High on the cost. Unknown on what can be dropped |

### O9. Treat very large wallets and very large tokens as their own case

| | |
|---|---|
| Supporting evidence | 10 wallets hold 57.9% of ledger rows; the largest has 190 million. 5 wallets read 19.1 TB in one day. 697 wallets exceed the in-memory limit. One token has 10.4 million trades in 30 days while the median has 18 (MEASURED) |
| Root cause | One design for a size range of seven orders of magnitude |
| Proposed direction | An explicit path for keys above a size threshold |
| Expected reduction in reads | Not measured |
| Expected CPU reduction | Not measured |
| Storage impact | None |
| Ingestion impact | None |
| Engineering complexity | Medium. The wallet tracker already has a separate large-wallet mode |
| Correctness risk | Medium. Two paths must give the same answers |
| Dependencies | O7, O11 |
| Confidence | High on the concentration |

### O10. Keep identity in one store

| | |
|---|---|
| Supporting evidence | Name and image in 3 ClickHouse stores. Names differ for 8.6% of sampled tokens. 11.3% of cards once carried a placeholder creator. A read before every card write costs 265 GB a day (MEASURED and CODE) |
| Root cause | Three pipelines filled three stores |
| Proposed direction | One identity record per token with one rule per field |
| Expected reduction in reads | Not measured. Addressable: about 600 GB a day |
| Expected CPU reduction | Not measured. About 3,200 CPU seconds a day |
| Storage impact | Small |
| Ingestion impact | Fewer writes |
| Engineering complexity | Medium |
| Correctness risk | Medium. The card is also the durable copy of in-memory state |
| Dependencies | O3 |
| Confidence | Medium |

---

## 4. Five opportunities found in Phase 3

### O11. Separate the raw archive from queried data

| | |
|---|---|
| Supporting evidence | `raw_tx`: 597 GiB, 34% of the disk. One reader, the re-parse job: 9,192 GB a day on average and 19,100 on a burst day. The largest merge load on the server: 184 GB a day. 13 parser versions in 30 days (MEASURED and CODE) |
| Root cause | The input archive shares a table design with the ledger, though it is written once and read rarely, as a range |
| Proposed direction | Give the archive its own layout, retention and possibly its own store |
| Expected reduction in reads | Not measured. Each page reads 57 rows of body per row returned because of the part count. A layout with few parts per wallet would bring that toward 1 |
| Expected CPU reduction | Not measured. 12,140 CPU seconds a day today |
| Storage impact | Up to 597 GiB moved or expired. A transaction touching two tracked wallets is stored twice |
| Ingestion impact | 22.3 GB a day inserted, 184 GB a day merged |
| Engineering complexity | Medium |
| Correctness risk | Low for layout. Deleting inputs removes the ability to re-parse them for free |
| Dependencies | A retention decision |
| Confidence | High on the cause |

### O12. Store hashes and addresses as bytes, and each one once

| | |
|---|---|
| Supporting evidence | Signatures are about 605 GiB across 7 tables, 34% of the disk, at a compression ratio of 1.0. A signature is 64 bytes written as 88 characters (MEASURED, Phase 1) |
| Root cause | Base58 text in `String` columns, repeated in every table that mentions a transaction |
| Proposed direction | Fixed-width byte columns, and a short reference where a table only needs to point at a transaction |
| Expected reduction in storage | 27% on those columns by arithmetic (64 against 88). ZSTD on the text form gave 1.36 times in the rehearsal (REHEARSAL) |
| Read impact | Smaller rows to scan. Not measured |
| Ingestion impact | None |
| Engineering complexity | Low at creation. High to retrofit |
| Correctness risk | Low |
| Note for the new chain | The `pulse_evm` schema on the `robinhood` branch stores hashes and addresses as hex text: 66 characters for a 32-byte hash, 42 for a 20-byte address |
| Confidence | High |

### O13. Guard a write without a full read

| | |
|---|---|
| Supporting evidence | 1.77 million guard reads a day, 4,497 GB. The store has no compare-and-set, and the code says so (VERIFIED) |
| Root cause | A conditional update done as "read, check in process, insert" |
| Proposed direction | First: read only key and version. Then: a store or pattern with an atomic conditional write for the small head |
| Expected reduction in reads | The key-only step is measured: the full head read fell 20 times after the 11-18 change, and each key-only check is 25 times smaller |
| Expected CPU reduction | Not measured. About 11,800 CPU seconds a day in these families |
| Storage impact | None |
| Ingestion impact | None |
| Engineering complexity | Low for the first step. Medium to high for a different store |
| Correctness risk | Medium. The guard protects "a summary is one exact prefix of the ledger" |
| Dependencies | O5, O7 |
| Confidence | High |

### O14. Fewer, larger inserts into small state tables

| | |
|---|---|
| Supporting evidence | `wallet_card`: 65,835 inserts a day into an 18,000-row table, 44.9 GB a day merged for 0.3 GB inserted, 150 times. `pools`: 4.85 million rows a day into a 3.8-million-row table. About 1.08 million new parts a day across the server (MEASURED) |
| Root cause | One insert per event into tables that hold one row per key |
| Proposed direction | Batch state writes, or keep fast-changing state outside a merge-tree table |
| Expected reduction | Not measured |
| Engineering complexity | Low |
| Correctness risk | Low to medium. Batching delays durability |
| Confidence | High on the cost |

### O15. Stop running the same wallet page read twice

| | |
|---|---|
| Supporting evidence | On 2026-11-22, `fold_wallet_tx_page` ran 224,125 times with 112,628 distinct statements. Its legs partner and the count pair show the same pattern (MEASURED) |
| Root cause | Not found. Two walker replicas run, and a re-parse page also re-reads the stored rows for its range |
| Proposed direction | Find the caller, then decide |
| Expected reduction | Up to half of the 7,057 GB a day these four statements read, if the second read is avoidable. Not established that it is |
| Engineering complexity | Low |
| Correctness risk | Low |
| Confidence | Medium |

---

## 5. Dependencies between the opportunities

```
O7 (state from checkpoint) ─┬─ needs ─ O13 (safe conditional write)
                            ├─ needs ─ O9  (large keys handled separately)
                            └─ enables ─ O3 (per-token facts in one place) ─ enables ─ O10 (one identity store)

O1 (trades by token) ─┬─ leaves the floor ─ O4 (parts and granules)
                      ├─ needs a second path for block ranges
                      └─ does not help ─ O2 (reads by trader)

O11 (archive apart) ── shares the cause of ── O5 (blobs out of hot rows)

O12 (bytes, stored once) ── makes cheaper ── O2 and any second copy
O6 (cheap change signal) ── is a special case of ── O7
```

---

## 6. What the ranking does and does not say

- **It says** the largest gains are in how state is kept and corrected (O7), then in the trade table's order (O1), then in the archive (O11).
- **It says** layout choices (O4, O12) are nearly free now and costly later.
- **It does not say** how many bytes will be saved in total. The addressable figures overlap, and no figure here is a forecast.
- **It does not say** that the application problems can be designed away in the schema. O7, O13, O6 and O15 are application behaviour. A schema can make them possible. It cannot make them happen.
