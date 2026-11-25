# Wallet tracker audit 05: the 597 GiB raw transaction table

What `wallet_tracker.raw_tx` holds, who uses it, what it costs, and the storage options with their trade-offs. Nothing here is a decision.

Labels: **MEASURED** (production, 2026-11-23 or the 6 days 2026-11-17 to 11-22), **VERIFIED** (source I read at commit `7541a10fc9`), **CODE** (traced by a helper agent), **INFERRED**.

---

## 1. The answer in short

1. **The table is an archive of inputs, not data that anything queries for answers.** Its only reader is the job that re-parses stored transactions after a parser change.
2. **The body is the whole normalized transaction as JSON.** About 4.6 KB per row before compression, 523 GiB after. It is 85.6% of the table and 34% of the whole ClickHouse disk.
3. **It is kept so a parser fix costs no provider credits.** That is the stated reason in the code.
4. **It is written once per tracked wallet that a transaction touches**, so the same body can be stored several times.
5. **It is the most expensive table on the server to maintain.** 184 GB merged a day for 22 GB inserted, the largest merge load of any table.
6. **Its reads are bursts tied to parser changes.** 13 parser versions in 30 days. 9.2 TB a day on average in the measured week, 19.1 TB on the worst day, 1.2 TB on a quiet one.
7. **The expensive part of each read is the layout, not the size of the payload.** 57 rows of body are read for each row returned.
8. **No option is free.** Each alternative below trades read cost, storage, consistency or operations against the others.

---

## 2. The ten questions

| # | Question | Answer | Basis |
|---:|---|---|---|
| 1 | What exactly is in the body? | The normalized transaction (`SvmTx`) serialized as JSON: account keys, lamport and token balance changes, decoded events and calls. Not the provider's original payload | VERIFIED (`writer.rs:505-519`: `serde_json::to_string(item.tx)`) |
| 2 | Why is the complete payload kept? | "so a parser fix re-derives it for zero credits". Fetching history again from the provider costs credits | VERIFIED (comment on `raw_record`) |
| 3 | Which services consume it? | The walker only. One statement, `raw_tx_wallet` | MEASURED: 209,209 calls and 57.4 TB in 7 days, all by user `wt_walker`. Two ad-hoc ops reads besides |
| 4 | Which jobs parse it? | The re-parse job ("rederive"): queued per wallet by a sweep when the parser version is newer than the wallet's stored rows, or by a user opening a stale wallet | CODE |
| 5 | How often is it accessed? | In bursts. Per day in the measured week: 10,783, 1,247, 1,292, 6,410, 16,321, 19,100 GB | MEASURED |
| 6 | Which fields are extracted? | The whole body is fed through the same decomposition the live path uses. It produces the `wallet_tx` row and the `legs` rows. The raw row's `block_time` is also used, because a live body carries no time | CODE |
| 7 | Are the extracted fields stored elsewhere? | Yes. `wallet_tx` and `legs` are exactly the extracted form | CODE |
| 8 | Why must the re-parse read the raw payload? | A parser change means the stored extraction may be wrong. Only the input can produce a corrected one | CODE |
| 9 | Can parsed data be kept separately? | It already is. The question is the other way round: whether the input needs to live in the same kind of table as the output | Section 5 |
| 10 | What retention applies? | None. No TTL. Rows are kept for as long as the table exists | MEASURED (table DDL) |

---

## 3. The table as it is

| Property | Value |
|---|---|
| Engine | `ReplacingMergeTree(norm_version)` |
| Partition | `chain` (one partition) |
| Sort key | `(chain, wallet, height, signature)` |
| Granule | 1,024 rows |
| Merge cap | 16 GiB per part |
| Rows | 934 million |
| Size | 597 GiB on disk, 3,985 GiB uncompressed (ratio 6.7) |
| Parts | 61, most between 10 and 17 GiB |
| TTL | none |

**Columns (MEASURED):**

| Column | Type | Codec | Size | Share | Ratio |
|---|---|---|---:|---:|---:|
| `body` | String | ZSTD(6) | 511.1 GiB | 85.6% | 7.5 |
| `signature` | String | default | 77.6 GiB | 13.0% | 1.0 |
| `height` | UInt64 | default | 2.6 GiB | 0.4% | 2.7 |
| `block_time` | DateTime64(3) | default | 2.5 GiB | 0.4% | 2.7 |
| `tx_index` | UInt32 | default | 2.5 GiB | 0.4% | 1.4 |
| `recorded_at` | DateTime64(3) | default | 0.4 GiB | 0.1% | 17.1 |
| `wallet` | String | default | 0.2 GiB | 0.0% | 201.4 |
| `chain`, `norm_version`, `source` | small | default | under 0.03 GiB | 0.0% | 70 to 220 |

Two things stand out besides the body:

- The signature is 77.6 GiB and does not compress. It is stored as 88 characters of text.
- `recorded_at` is written and, in the measured 6 days, never selected by any statement (MEASURED, `evidence/wt_column_usage_6d.tsv`).

**Writes (MEASURED, per day):**

| | |
|---|---:|
| Inserts | 20,799 |
| Rows | 18.8 million |
| Rows per insert | 904 |
| Uncompressed bytes written | 142 GB |
| Insert time, average / p95 / p99 | 98 ms / 666 ms / 1,581 ms |
| Insert CPU | 1,116 s |
| Bytes merged | 184 GB |
| Merge time | 9,265 s |

The insert into `raw_tx` is the slowest insert the tracker makes: 98 ms on average against 5 to 11 ms for the ledger tables. It carries 142 of the tracker's 233 GB a day of uncompressed insert volume.

---

## 4. What one read costs, and why

MEASURED per call of `raw_tx_wallet`: 57,066 rows read, 998 returned, 273 MB, 361 ms of CPU, 287 MB of memory.

The statement:

```sql
SELECT chain, wallet, height, signature, tx_index, block_time, source, norm_version, body
FROM wallet_tracker.raw_tx FINAL
WHERE chain = {chain} AND wallet = {wallet} AND height >= {lo} AND height <= {hi}
ORDER BY height, signature LIMIT {limit}
SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2,
         max_block_size = 128, max_execution_time = 60
```

| Step | What happens | Cost |
|---|---|---|
| Index | The wallet's range from the cursor onward is located in all 60 parts | none |
| Read | To return the next 1,000 rows in key order with `FINAL`, the first granule of each part's range is read | 60 x 1,024 rows |
| Column | Every one of those rows carries its body | about 4.6 KB each, 273 MB |
| Decompress | ZSTD(6) | 361 ms of CPU |

So a page of 1,000 rows pays for 57,000. The filter is right and the index works. The multiplier is the part count. Detail: `06-read-floor.md`.

The cursor does advance: on 2026-11-22 the largest wallet had 34,326 distinct cursors in 34,340 calls. Pages are not re-read within a run.

---

## 5. Why the bursts happen

CODE (git history of the parser version) and MEASURED (deploy record).

| Parser version | Date | Change |
|---:|---|---|
| 1 | 2026-10-10 | first version |
| 2 | 10-11 | parity fixes |
| 3 | 10-14 | a sell with a dust third leg is a trade |
| 4 to 6 | 10-20 | Jupiter fee legs; counterparty on stable and wSOL transfers; tokens a wallet created |
| 7 | 10-21 | paired-route and fills rules |
| 8 | 10-22 | unknown-cost proceeds leave realized |
| 9 | 10-23 | an NFT sale is not a token trade |
| 10 to 12 | 10-25 to 10-27 | DLMM liquidity legs |
| 13 | 11-09 | older transfer rows get their sender |

- Every version bump marks every wallet's stored rows as written by an older parser.
- A sweep then queues one re-parse per stale wallet, 2 at a time, most recently visited wallets first.
- For a wallet with 30 million archived rows that is 30,000 pages of 273 MB.

The 19.1 TB day followed a change deployed on 2026-11-20 that let the largest wallets start (a size probe had been timing out and stopping them), and came before a fix deployed on 2026-11-21 18:32 UTC that stopped some runs from restarting at the beginning.

**So the read volume of this table is a function of two things: how often the parser changes, and how large the largest wallets are.**

---

## 6. Is the body duplicated?

| Kind of duplication | Finding | Basis |
|---|---|---|
| Same transaction, several tracked wallets | One row per (wallet, transaction), each with the full body | VERIFIED (`writer.rs:505-519`; sort key includes `wallet`) |
| How common that is | Not measured. It would need a scan of the 77.6 GiB signature column | Not determined |
| Body against the ledger | The ledger is derived from the body. The body is the only copy of the input | CODE |
| Body against market data | A trade in the body also appears, decoded differently, as a row in `pulse.trades` | CODE |

---

## 7. Should these four things be separated?

The brief names four kinds of data. Today's placement:

| Kind | Where it is today | Read pattern | Size |
|---|---|---|---:|
| Immutable raw payload | `raw_tx.body` | Range scan per wallet, rarely, in bursts | 511 GiB |
| Parsed transaction information | `wallet_tx` | Point and range reads per wallet, constantly | 193 GiB |
| Wallet-specific events | `legs` | Same, always together with `wallet_tx` | 107 GiB |
| Wallet aggregate state | `wallet_card`, `pos_state`, `pos_ckpt`, `wallet_bucket` | Point reads and many small writes | 26 GiB |

They are already four sets of tables. What they share is one physical recipe: the same engine, one partition, a 16 GiB merge cap, the same wallet-first key. That recipe was chosen for point reads by wallet. The archive is never read that way.

| Property | What the ledger needs | What the archive needs |
|---|---|---|
| Lookup by wallet and height | Fast, constant | Not needed |
| Read pattern | Small ranges, often | The whole wallet, start to end, rarely |
| Merge behaviour | Few parts per wallet | Irrelevant if it is read as a whole range per wallet |
| Dedup of versions | Needed (`FINAL`) | One version per transaction would do (INFERRED: `norm_version` has taken the value 1 for real bodies and 0 for refused items) |
| Retention | While the wallet is tracked | While a re-parse may be needed |
| Latency | Milliseconds | Minutes are acceptable: it is a background job |

---

## 8. The storage options

Five options. For each: what changes, and what it does to reads, writes, storage, consistency, retrieval and operations. Numbers are measured where they exist. Where they do not, the cell says so.

### Option A. Keep everything as it is

| Aspect | Effect |
|---|---|
| Read | 273 MB per 1,000 rows. Grows with the part count, which grows with the table |
| Write | 98 ms per insert, 184 GB a day of merges |
| Storage | 597 GiB now, about 12.9 GB a day more |
| Consistency | Body and ledger are written by the same writer in the same pass |
| Retrieval | By wallet and height range. Works today |
| Operations | Nothing new. The table is 34% of the disk and the disk has 745 GiB free |

### Option B. Same ClickHouse, a table laid out for the archive's real read pattern

For example: fewer and larger parts for this table, so a wallet's range is in few parts; or a key and partitioning chosen for sequential reads.

| Aspect | Effect |
|---|---|
| Read | The 57-to-1 multiplier falls toward the number of parts a wallet's range touches. With 5 parts instead of 60, about 5 rows of body per row returned. Not measured |
| Write | Larger merges. Today the cap keeps each merge under 16 GiB. Without it a merge can rewrite hundreds of GiB of JSON |
| Storage | Unchanged |
| Consistency | Unchanged |
| Retrieval | Unchanged |
| Operations | A rebuild of a 597 GiB table on a server with 745 GiB free |

### Option C. Split the wide body from the small columns, both in ClickHouse

A narrow table with the keys and small fields, and a body table keyed the same way.

| Aspect | Effect |
|---|---|
| Read | No gain for the re-parse: it needs the body for every row. Gain only for readers that want the small columns, and there are none today |
| Write | Two inserts where there was one |
| Storage | Slightly more: keys stored twice. The signature alone is 77.6 GiB |
| Consistency | Two tables that must stay in step |
| Retrieval | A join by key, or two reads |
| Operations | More tables |

This option answers a problem the table does not have. The wide column hurts because every reader needs it across many parts, not because some readers do not need it.

### Option D. Raw payloads in object storage, ClickHouse keeps an index

For example one object per wallet per height range, with a small ClickHouse or Postgres table mapping wallet and height range to object.

| Aspect | Effect |
|---|---|
| Read | A re-parse of a wallet becomes a sequential read of that wallet's objects. No part floor, no `FINAL`. Throughput is then set by the object store and the network. Not measured |
| Write | The writer must batch rows into objects. A live transaction is one small record; objects of one record each would be millions of tiny objects a day (18.8 million rows a day). Batching means either delay or a buffer that can be lost |
| Storage | Blob is cheaper per GiB than the server's disk, and frees up to 597 GiB of it. Compression depends on how records are grouped: grouping one wallet's bodies together compresses well |
| Consistency | Two stores with no shared transaction. A ledger row can exist without its body or the reverse. Today the dedup token and the replacing key give idempotent retries in one system |
| Retrieval | Listing and fetching objects by wallet. A lookup of one transaction needs the index |
| Operations | A second storage system in the write path of the live writer. Lifecycle rules, credentials, and a failure mode where the writer can ingest but cannot archive |

The existing ClickHouse already has a Blob-backed cold tier, used by `pulse.trades`. That is a version of this option with ClickHouse still in charge (Option E).

### Option E. A hybrid: ClickHouse table on a cold tier, or time-based expiry

Keep the table in ClickHouse but move old parts to the Blob tier, or expire bodies that can no longer be needed.

| Aspect | Effect |
|---|---|
| Read | Reads of cold parts come from Blob through a cache. The part floor stays, and each granule read becomes a remote read. On `pulse.trades` the cold tier holds 869 parts under 1,000 rows that are never merged again (MEASURED, Phase 1) |
| Write | Unchanged |
| Storage | Local disk freed. Blob holds the rest |
| Consistency | Unchanged: still one system |
| Retrieval | Unchanged |
| Operations | Parts must be merged before they move, or the floor is frozen at its worst |
| Expiry variant | A TTL would delete bodies after a period. That removes the ability to re-parse older history for free. Whether that is acceptable depends on how far back parser fixes need to reach, which is a product question |

### The options side by side

| | Read cost of a re-parse | Write path | Disk freed | Consistency risk | New operational surface |
|---|---|---|---|---|---|
| A. As is | High, and rising | Slowest insert, largest merges | none | none | none |
| B. Archive-shaped table | Lower (not measured) | Larger merges | none | none | A one-time rebuild |
| C. Split wide from narrow | Unchanged | Two inserts | none (slightly worse) | Low | More tables |
| D. Object storage | Sequential, no floor (not measured) | Batching in the live writer | up to 597 GiB | Real: two stores | Significant |
| E. Cold tier or expiry | Floor stays; remote reads | Unchanged | most of it | none; expiry loses re-parse | Merge-before-move discipline |

---

## 9. What the evidence supports, and what it does not

**It supports:**

- Treating the archive as its own design problem. Its read pattern, latency need and retention are all different from the ledger's.
- Looking first at the part count. 57 of every 58 rows of body read are overhead from the layout.
- Asking how long bodies need to be kept. There is no rule today, and the table grows about 12.9 GB a day.
- Asking whether a transaction needs to be archived once per wallet.

**It does not support:**

- "Object storage is better" as a starting assumption. It removes the floor and adds a second system to the live write path.
- Splitting wide from narrow columns. No reader wants the narrow columns alone.
- Deleting the archive. It is what makes a parser fix free, and the parser changed 13 times in 30 days.

---

## 10. Not determined

| Gap | Note |
|---|---|
| How many transactions are stored for more than one wallet | Needs a scan of the signature column |
| How far back a parser fix needs to reach | A product and correctness question |
| The real throughput of a re-parse from object storage | Not tested |
| Whether `norm_version` has ever taken a value other than 0 and 1 | From code only |
| How much of the body the decomposition really reads | The agent's column audit covers which fields of the structure are used |
