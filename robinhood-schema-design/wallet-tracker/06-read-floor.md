# Wallet tracker audit 06: the 30-part, 60,000-row read floor

Why a query that returns one value reads about 60,000 rows, shown with the real execution plans.

Labels: **MEASURED** (production, 2026-11-23, or the 6 days 2026-11-17 to 11-22), **CODE**, **INFERRED**. Full plans: `evidence/explain_plans_representative.md`.

---

## 1. The answer in short

1. **The primary index is selective and the filter matches the sort key.** The plan narrows 785,946 granules to a handful. This is not a missing-index problem.
2. **The floor is one granule per part, in every part.** A wallet's key falls inside the key range of every part, so no part can be skipped.
3. **There are about 30 parts because the table caps a part at 16 GiB.** The cap is a setting on the table. The part count is the table size divided by 16 GiB, so it grows as data grows.
4. **Partitioning does not help.** The only partition key is `chain`, which has one value.
5. **More merging would help reads and is exactly what the cap prevents.**
6. **`count()` is the cheapest possible case and still pays the floor.** ClickHouse counts the inside of a range from the index and reads only the edge granules. That is still one or two granules in each of 28 to 33 parts.
7. **Wide columns turn the floor from cheap to expensive.** The same 60,000 rows cost 3.5 MB for a count and 273 MB when the raw body is selected.

---

## 2. The tables involved

MEASURED on 2026-11-23.

| Table | Rows | Size | Parts | Largest part | Granule | Merge cap on the table | Partition key |
|---|---:|---:|---:|---:|---:|---|---|
| `wallet_tx` | 1.60 B | 193 GiB | 28 | 17.0 GiB | 2,048 | 16 GiB | `chain` |
| `legs` | 839 M | 107 GiB | 23 | 11.4 GiB | 2,048 | 16 GiB | `chain` |
| `raw_tx` | 934 M | 597 GiB | 61 | 17.0 GiB | 1,024 | 16 GiB | `chain` |
| `pos_state` | 39.9 M | 19.5 GiB | 13 | 11.6 GiB | 8,192 | none | none |
| `wallet_bucket` | 64.7 M | 6.8 GiB | 10 | 2.5 GiB | 8,192 | none | none |
| `wallet_card` | 18,040 | 11 MiB | 5 | 0.01 GiB | 8,192 | none | none |

Sort key of the three ledger tables: `(chain, wallet, height, signature)`, with `asset` added on `legs`.

---

## 3. A count that returns one number

**Statement** (`fold_page_tx_rows`, real text, wallet masked):

```sql
SELECT count() AS n_rows
FROM wallet_tracker.wallet_tx
WHERE chain = 'solana' AND wallet = '<wallet>'
  AND height >= 0 AND height < 18446744073709551615
LIMIT 1
```

**Plan:**

```
ReadFromMergeTree (wallet_tracker.wallet_tx)
Indexes:
  Partition    Condition: chain in ['solana','solana']     Parts: 28/28   Granules: 785946/785946
  PrimaryKey   Keys: chain, wallet, height
               Condition: wallet in [..] and height in [0, +Inf) ...
                                                           Parts: 28/28   Granules: 78574/785946
ReadFromPreparedSource (Optimized trivial count)
```

**What the plan says, line by line:**

| Plan line | Meaning |
|---|---|
| `Partition ... Parts: 28/28` | The partition key removes nothing. Every part is in the one partition |
| `PrimaryKey ... Parts: 28/28` | The wallet is found in every part. No part is ruled out |
| `Granules: 78574/785946` | For this (large) wallet the key range covers 78,574 granules |
| `Optimized trivial count` | ClickHouse does not read those granules. It counts whole granules from the index marks and reads only the granules at the two ends of the range in each part |

**What production measured for this statement (6 days):**

| Calls/day | Rows read per call | Rows returned | Parts per call | Granules read per call | MB per call | p50 | p95 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 173,928 | 61,105 | 1 | 29.6 | 33 | 3.59 | 24 ms | 1,250 ms |

33 granules times 2,048 rows is 67,584. That matches 61,105 rows read. The cost is about one edge granule per part.

So the statement is already executed as well as ClickHouse can execute it on this layout. The 61,105 rows are the layout, not the query.

---

## 4. A small wallet, checked directly

One wallet with 387 stored rows (MEASURED):

| Check | Result |
|---|---|
| Parts that really hold its rows | 3 |
| Parts the index selected | 29 of 31 |
| Granules the index selected | 30 of 786,112 |

The wallet has rows in 3 parts. The index still selects a granule in 29. A sparse index holds one key per granule. It can tell that a wallet's key lies between two marks. It cannot tell that the wallet is absent from the granule between them without reading it.

This is why the floor does not shrink for small wallets.

---

## 5. A page of wallet rows

**Statement** (`fold_wallet_tx_page`): 44 columns, `FROM wallet_tracker.wallet_tx FINAL`, filtered by `chain`, `wallet` and a height range.

**Plan:**

```
PrimaryKey   Keys: chain, wallet, height
             Parts: 31/31   Granules: 44/786138
```

| Measured (6 days) | Value |
|---|---:|
| Calls/day | 137,903 |
| Rows read per call | 69,266 |
| Rows returned per call | 5,772 |
| Parts per call | 29.5 |
| Granules per call | 37 |
| MB per call | 24.89 |
| CPU per call | 173 ms |

- 37 granules for 30 parts: again close to one per part.
- 12 rows are read for each row returned.
- `FINAL` means the 30 streams are merged by key to drop older versions. That merge is where the 173 ms of CPU goes.
- It reads 46 columns of every one of those 69,266 rows.

---

## 6. The raw archive page

**Statement** (`raw_tx_wallet`): selects `body`, `FINAL`, `ORDER BY height, signature LIMIT 1000`.

**Plan:**

```
Limit
  Sorting (Sorting for ORDER BY)
    Filter
      ReadFromMergeTree (wallet_tracker.raw_tx)
      PrimaryKey   Parts: 60/60   Granules: 8751/913488
```

| Measured (6 days) | Value |
|---|---:|
| Calls/day | 33,632 |
| Rows read per call | 57,066 |
| Rows returned per call | 998 |
| Parts per call | 58 |
| MB per call | 273 |
| CPU per call | 361 ms |
| Memory per call | 287 MB |

- The key range from the cursor to the end of the wallet covers 8,751 granules.
- To produce the next 1,000 rows in order across 60 parts, ClickHouse reads the first granule of each part's range: 60 times 1,024 is about 61,000 rows.
- Each row carries about 4.6 KB of body. 57,066 rows is about 270 MB.

Same floor. The column is what makes it expensive.

---

## 7. A summary lookup

**Statement** (`card_head_exists`): `count()` on `wallet_card` by `chain`, `wallet`, `method`.

**Plan:** `PrimaryKey  Parts: 3/4  Granules: 3/7`

| Measured (6 days) | Value |
|---|---:|
| Calls/day | 1,131,540 |
| Rows read per call | 4,758 |
| Rows returned | 1 |
| MB per call | 0.26 |

`wallet_card` has 18,040 rows in 7 granules of 8,192. Reading 3 granules means reading up to a quarter of the table to answer "does this wallet have a row".

The full head read (`card_heads`) selects 43 columns including two JSON columns: 3,820 rows and 6.63 MB per call.

---

## 8. Each question from the brief

| Question | Answer | Evidence |
|---|---|---|
| Is the primary index selective? | Yes | 44 of 786,138 granules for a page; 30 of 786,112 for a small wallet |
| How many granules are read? | About one per part: 33 for a count, 37 for a page | `system.query_log`, `SelectedMarks` |
| Are marks being skipped? | Yes, all but about one per part | Same |
| Is the wallet spread across parts? | Its **key range** is in every part. Its **rows** may be in only a few | Section 4 |
| Does partitioning contribute? | It neither helps nor hurts. One partition | `Partition ... Parts: 28/28` |
| Would merges help? | Yes. Fewer parts is a lower floor. The table's own setting stops merges at 16 GiB | Table DDL: `max_bytes_to_merge_at_max_space_in_pool = 17179869184` |
| Is the sort key sufficient? | Yes for locating a wallet | Plans |
| Do filters match the sort-key prefix? | Yes: `chain`, `wallet`, then `height` | Plans |
| Does the query read columns it does not need? | The count does not. The page reads 46 columns. The head read selects JSON to make a version check | Sections 5 and 7 |

---

## 9. Why the part count is what it is

MEASURED (`evidence/wt_tables_now.tsv`, `evidence/wt_part_log_1122.tsv`, Phase 3 merge figures).

| Fact | `wallet_tx` | `raw_tx` |
|---|---:|---:|
| Inserts per day | 88,395 | 20,799 |
| Rows per insert | 591 | 904 |
| Merges per day | 50,279 | 8,602 |
| Bytes merged per byte inserted | 18.8 | 8.3 |
| Merges over 10 million rows on 2026-11-22 | 6 | 0 |
| Longest merge on 2026-11-22 | 215 s | 131 s |
| Parts above 10 GiB | most | most |

- New data arrives as tens of thousands of small parts a day. They merge up quickly. So small parts are not the steady-state cause.
- Merging stops at the 16 GiB cap. The table settles at "size divided by 16 GiB" parts.
- At today's growth (`wallet_tx` 7.1 GB a day inserted, `raw_tx` 22.3 GB a day), `raw_tx` gains a new 16 GiB part about every day or two. **The floor on `raw_tx` rises by about 1,024 rows, and 4.7 MB of body, with each one** (INFERRED from the two measured rates).

The server's general merge limit is 150 GiB. The 16 GiB cap is specific to these three tables. It is not in the DDL files: the schema applier adds it (CODE). The design doc gives the reason: a merge writes its new part before dropping the old ones, so the cap is "the most free disk one merge can ask for", on a disk the tracker shares with the market data. It also states the price: "The cost is more parts for FINAL to merge at read time on the biggest tables." So the floor is a known and accepted trade, made when the tables were small.

The same doc records where the design came from. The older `wt.fills` table was partitioned by day and read about 1.8 million rows per fold. The replacement was sized as "10 to 50 parts times one granule", 20,000 to 100,000 rows plus the wallet's own. Production today is inside that range. Hash buckets by wallet were considered and rejected: "more parts per insert, no gain < ~1B legs". `legs` now holds 839 million rows.

---

## 10. What sets the floor, and what each lever costs

The floor is: **parts whose key range includes the wallet, times rows per granule, times bytes per row read.**

| Lever | Effect on the floor | Cost | Evidence |
|---|---|---|---|
| Fewer parts (larger merge cap, or merge to one part per wallet range) | Linear. 30 parts to 5 parts is 6 times less | Merges rewrite more data. `wallet_tx` already merges 18.8 bytes per byte inserted | MEASURED |
| Smaller granule | Linear. 2,048 to 256 is 8 times less | A larger index in memory: `wallet_tx` has 786,000 marks now and would have about 6.3 million | INFERRED from row counts |
| A per-part filter on wallet (bloom or set index) | Skips parts that do not hold the wallet. Large for small wallets, nothing for wallets present in every part | Index size and insert CPU | MEASURED on `pulse.transfers`: 2,048 rows for a small token where other tables read their full floor |
| Keep wide columns out of the row that is read | The floor stays, its price falls. 273 MB to a few MB | A second table or a different store | Section 6 against section 3 |
| Fewer calls | Does not change the floor. Pays it less often | Application change | `04-processing-and-incremental-state.md` |
| Partition by a wallet bucket (for example a hash of the wallet) | Each lookup touches only its bucket's parts | More partitions, more parts in total, slower merges overall | Not measured here |

None of these is recommended in this document. The point is that the floor is a product of three numbers, each has its own lever, and each lever has a cost that was measured where possible.

---

## 11. Not determined

| Gap | Note |
|---|---|
| How a per-part wallet filter would behave on a 193 GiB table | Only observed on a 44 GiB table in another database |
| The distribution of "parts that really hold the wallet" across all wallets | Measured for one small wallet only. A full measurement needs a scan of the wallet column per part |
