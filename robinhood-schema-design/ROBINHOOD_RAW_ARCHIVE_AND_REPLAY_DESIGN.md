# Robinhood Chain: raw archive and replay design

How raw chain data should be kept in Blob Storage, how the live indexer decodes and writes, how history is replayed, and how a replay is kept from duplicating or corrupting data.

| | |
|---|---|
| Date | 2026-11-24 |
| Status | Design proposal. Nothing is built. Every "will" below means "is proposed to" |
| Evidence | `evidence/phase6/raw-archive-provenance-and-infra.md` (the existing archive, measured), `evidence/phase6/evm-fold-code-audit.md` (the indexer), `05-ft1-test-results.md` (measurements) |
| Decisions that need the owner | Section 2 lists four. The rest follows from them |

**Labels.** MEASURED, VERIFIED (I read the source), CODE (a helper agent read it), INFERRED, ESTIMATE, UNKNOWN, and PROPOSED for design choices. No performance number in this document is invented: where none exists it says UNKNOWN and names the test.

---

## 1. The answer in short

1. **Keep three raw datasets per block range, in Parquet: blocks, transactions and logs.** Widen them compared with today's archive: every log (not a selection), full calldata, and real receipt fields.
2. **Write raw rows to ClickHouse in the same commit as the decoded rows, then export sealed, finalized 10,000-block segments to Blob.** A raw partition is dropped only after its segments are verified in Blob. This is the recommended durability model. A stricter one (Blob before every commit) is described with its cost.
3. **Segments are immutable and named by block range.** A re-export of the same range produces the same object name, so a duplicate write is refused by the store and then verified by hash.
4. **The existing archive stays as version 1.** It covers blocks 0 to 120,626,215 with a narrower content. The new layout is version 2 and starts where version 1 ends. A reader handles both.
5. **Replay is the same decoder reading segments instead of the RPC.** Three replay modes are needed; one exists.
6. **Idempotency rests on four mechanisms, not on ClickHouse keys:** fixed windows with insert tokens, state rows that carry their position, sums for additive facts, and scoped delete-then-rewrite for corrections. Two gaps in the current implementation of the first must be closed.
7. **Protect the existing archive now.** It has no delete protection and its producer tool is not in any repo. This is the most urgent item in the whole plan and needs no code.

---

## 2. Decisions for the owner

| # | Decision | Recommended | Why it is yours |
|---:|---|---|---|
| 1 | Must a window's raw data be in Blob **before** the window is committed, or within a bounded time after? | After, within about 45 minutes (section 5) | It trades a small exposure window against a second system in the 2-second write path |
| 2 | Archive every log and full calldata, or keep a selection? | Everything | Storage cost against the ability to add a decoder later. The size is UNKNOWN until sampled (section 4.3) |
| 3 | Which RPC provider and plan | A paid plan that serves full blocks, unfiltered logs for 20 blocks and block receipts without throttling | Cost. The public endpoint throttles receipts and cannot sustain catch-up (MEASURED) |
| 4 | Where the archive lives and who owns it | A dedicated storage account with delete protection, and the producer scripts committed to a repo | Today's account is unprotected, in a resource group another project deletes wholesale |

---

## 3. What exists today

| Fact | Detail | Label |
|---|---|---|
| The old indexer keeps no raw data | Decoded rows only | CODE |
| The new indexer fetches full blocks and **every log** of each window | One unfiltered `eth_getLogs` per 20 blocks, plus 20 full blocks | VERIFIED |
| It keeps a selection of logs and drops the rest | 3 contracts plus a topic list | VERIFIED |
| It stores no calldata | Only the 4-byte selector | VERIFIED |
| Receipts are off by default | `gas_used` 0, `status` 1, created contract zero: placeholders | VERIFIED |
| It writes nothing to Blob; no export exists | | CODE |
| Raw rows in ClickHouse are never dropped in live mode | | CODE |
| The existing archive | Blocks 0 to 120,626,215; Parquet, zstd; all transactions with real receipt fields, no calldata; a selection of logs; blocks with 6 fields | MEASURED |
| How it was made | Envio HyperSync, by scripts that are not in any repo | DOC |
| How it is read | ClickHouse `azureBlobStorage(...)` with a read-only token, 1,000,000-block folder at a time | VERIFIED on 25.3.8 |
| Its protection | LRS; no soft delete, versioning, immutability or lifecycle policy | MEASURED |

One point that shapes the design: **the indexer already receives everything a complete raw archive needs, except receipts.** Keeping all logs and calldata costs no extra RPC calls. Only receipts cost 20 more calls per window.

---

## 4. Which raw representation to store

### 4.1 Options

| | A. The complete RPC responses as JSON | B. Typed columnar tables: blocks, transactions, logs (recommended) | C. Only what today's decoders read |
|---|---|---|---|
| What is stored | The node's JSON for each block, its receipts and its logs | The same facts, one row per block, per transaction, per log, with typed columns | Selected logs, sender, block time |
| Completeness | Everything the node said, including fields nobody has thought of | Every field we list. A field we do not list is lost | Minimal |
| Size | Largest. Hex text, repeated keys. UNKNOWN factor; hex alone doubles binary fields | Smallest for the same content. The existing archive is 25.8 bytes per log and 49.8 per transaction without calldata (MEASURED) | Smallest |
| Readable by ClickHouse directly | Slowly, with JSON parsing | Yes. This is how the whole history was loaded and counted: one full read of 2.76 billion logs in about 14 minutes (MEASURED) | Yes |
| Replay with a new decoder for a new venue | Yes | Yes, if all logs are kept | **No** |
| Matches the existing archive | No | Yes: same three datasets | Partly |
| Risk | Cost and slow scans | A missed field | Rediscovering Solana's "we kept only the output" problem in reverse |

**Choice: B, with the column list of section 4.2.** A's one advantage, fields nobody thought of, is covered by listing every field the node returns for a block header, a transaction and a receipt today, and by recording the schema version in every segment so a field can be added later for new segments.

### 4.2 Content of each dataset (version 2)

Compared with version 1. "New" means the existing archive does not have it.

| Dataset | Columns | Notes |
|---|---|---|
| `blocks` | number, hash, parent hash, timestamp, gas used, gas limit (new), base fee, L1 block number (new), transaction count (new), **total log count** (new) | The total log count lets a reader prove a segment holds every log |
| `transactions` | block number, index, hash, from, to, value, nonce, gas limit, type, **input** (new: full calldata), max fee and priority fee (new), and from the receipt: gas used, cumulative gas used (new), effective gas price, status, created contract, L1 fee fields where the node returns them (new), plus **`receipt_known`** (new) | `receipt_known = 0` when receipts were not fetched. Then the receipt columns are zero and mean "unknown", never "success" |
| `logs` | block number, log index, transaction index, transaction hash, address, topic count, topic 0 to 3, data | **Every log**, not a selection |

Not stored, with the reason:

| Not stored | Reason | What it prevents |
|---|---|---|
| Call traces and internal ETH transfers | The public endpoint does not serve them. One provider's free plan served `debug_traceBlockByNumber` (MEASURED once). No current feature reads them | A funder-based insider rule. If product wants it, traces become a fourth dataset; nothing else changes |
| Results of contract calls (decimals, names, reserves at a block) | They are not part of a block. They are enrichment, kept in `token_meta` | They cannot be replayed from the archive. This is why enrichment has its own table and owner |
| Signature fields, access lists | No reader | Re-verifying signatures |

### 4.3 What this costs in storage: not known yet

| Quantity | Value | Label |
|---|---|---|
| Version 1 logs (the selection) | 71.4 GB for 2.76 billion rows | MEASURED |
| Version 1 transactions, no calldata | 61.2 GB for 1.23 billion rows | MEASURED |
| Ratio of all logs to selected logs | UNKNOWN | |
| Calldata bytes per transaction | UNKNOWN | |
| Recent selected logs | About 8 to 10 million a day, against a September peak near 70 million | MEASURED |

**Test required before committing to "everything":** fetch 10,000 recent blocks and 10,000 blocks from the September peak (the indexer's own fetch code does this), and measure total logs against selected logs and the compressed size of calldata. Half a day of work. The live test database also holds the answer for the blocks it indexed: `sum(log_count)` in `blocks` against `count()` in `raw_logs`.

If the result is that everything is, say, several times the selection, the fallback is: all logs and receipts, calldata only for transactions that emitted a selected log. That is a product-of-evidence decision, not one to make now.

---

## 5. Where raw data becomes durable

This is the central trade-off.

### 5.1 Options

| | A. ClickHouse first, export after (recommended) | B. Blob first, per window | C. Blob only, no raw tables in ClickHouse |
|---|---|---|---|
| What happens per 2-second window | Raw rows are inserted into `blocks`, `raw_transactions`, `raw_logs` with the same insert tokens as the decoded rows. A separate job exports sealed segments | The window's raw data is appended to an open segment object in Blob. Only when Blob acknowledges it does the ClickHouse commit start | As B, and the three raw tables are removed |
| When is raw data durable in Blob | When its segment is sealed, finalized and exported: about 17 minutes for 10,000 blocks plus the 25 to 27 minutes the chain takes to finalize (MEASURED), so about 45 minutes | Before the window is committed | Before the window is committed |
| Where it lives before that | On the ClickHouse disk. On the test cluster that is an Azure managed disk | Blob | Blob |
| New dependency in the live write path | None | One Blob request per window. If Blob is slow or down, ingestion stops, or the guarantee is broken | Same |
| Blob requests per day | About 260 objects (87 segments, 3 datasets) | 43,200 appends, then the same 260 sealed objects | Same as B |
| Small objects | None | None if appends go to one open object per segment. Azure append blobs allow up to 50,000 appended blocks per blob; a 10,000-block segment needs 500 | Same |
| Idempotent retry | Insert tokens (TESTED) | An append can be made conditional on the blob's current length, so a repeated append is refused. Not tested by us | Same |
| SQL re-decode of recent blocks | Yes, from the hot tail | Yes, from the hot tail | No: every re-decode reads Blob |
| Storage duplicated | Raw rows exist in ClickHouse until exported, then only in Blob | Raw rows exist in both for the hot tail | No duplication |
| Work to build | Smallest: the raw tables and tokens exist; add the exporter | A Blob writer in the indexer, an open-segment format, recovery of a half-written segment | Largest: also a segment reader for the replay path |
| Blob write latency from the cluster | Does not matter | UNKNOWN. Must be measured; it is added to every commit | Same |

### 5.2 Recommendation and its reasoning

**A.** Three reasons, each from evidence:

1. **The exposure it leaves is recoverable.** If the ClickHouse volume is lost inside the 45-minute window, the missing blocks can be fetched again from the chain. The node serves old blocks: the archive's own validation compared 20 random historical blocks with the public RPC and they matched (DOC), and the indexer re-reads history from it in catch-up (MEASURED).
2. **It adds no dependency to the 2-second path.** ClickHouse takes 44 ms per window today (MEASURED). Blob latency from this cluster is UNKNOWN.
3. **It is the smallest change.** The raw tables, the 1,000,000-block partitions that match the archive's folders, and the insert tokens already exist (VERIFIED).

What A must then guarantee, as hard rules:

| Rule | Mechanism |
|---|---|
| A raw partition is never dropped before every segment in it is in Blob and verified | The drop is done by the export job only, after it reads the segment back and compares row counts and a hash. No TTL on raw tables |
| Export lag is visible | A metric: newest finalized block minus newest exported block. Alert when it exceeds 3 segments |
| A window is "processed" when its checkpoint row is written. It is "archived" when its segment is in the manifest | Two separate watermarks, both queryable |
| The ClickHouse disk can hold the hot tail at peak | Size it for the September peak plus a margin; see section 13 |

**When to choose B instead:** if the owner requires that no committed window can ever exist without its raw data in Blob, for example because the node may stop serving old blocks, or because ClickHouse runs on storage that is not durable. B is feasible. It needs the Blob latency measurement first.

C is not recommended now: it removes SQL access to recent raw data, which is the fastest way to fix a decoder bug for the last few days.

---

## 6. Blob layout

### 6.1 Paths

```
<container>/robinhood/
  v1/...                                   the existing archive, unchanged, blocks 0 to 120,626,215
  v2/
    meta.json                              chain id, schema version, first block, segment size, "selection": "all"
    raw/blocks/<folder>/<seg>.parquet
    raw/transactions/<folder>/<seg>.parquet
    raw/logs/<folder>/<seg>.parquet
    segments/<folder>/<seg>.json           one small file per segment: the commit record
    manifest/<folder>.json                 written when a folder is complete
```

- `<folder>` is the 1,000,000-block range, 10 digits, end-exclusive, as in version 1: `0121000000-0122000000`.
- `<seg>` is the 10,000-block range inside it: `0121230000-0121240000`.

### 6.2 Why these units

| Choice | Alternatives | Reason |
|---|---|---|
| Block-range files | One object per transaction; one object per block | 10 blocks a second means 864,000 block objects or about 9 million transaction objects a day. Version 1 holds 2.76 billion logs in 6,417 files |
| 10,000-block segments (about 17 minutes) | 1,000 blocks (1.7 minutes, 870 objects a day per dataset); 100,000 blocks (2.9 hours, 9 a day) | 10,000 gives about 87 segments a day per dataset, which is close to version 1's file count per folder (5 to 177), and bounds the export lag. At recent activity a logs segment is about 100,000 selected rows; with all logs it is larger by the UNKNOWN factor of section 4.3 |
| 1,000,000-block folders | Folders by date | Matches version 1, matches the ClickHouse raw partitions, and a folder is one partition drop |
| No compaction step | Write small files, merge later | Segments are already the final size. A compaction job is one more thing that can lose data |

### 6.3 File format

| Property | Choice | Alternatives and trade-off |
|---|---|---|
| Format | Parquet | JSON lines: simpler to write, several times larger, slow to scan. Avro: row-oriented, no column pruning, and ClickHouse reads Parquet faster. Parquet is what version 1 uses and what every reader we have already handles |
| Compression | zstd | The same as version 1. A higher level costs export CPU for a one-time write; test level 3 against level 9 on one segment and record size and time |
| Row groups | About 100,000 rows each | Version 1 has one row group per file, up to 540,000 rows, so a reader cannot skip inside a file. Smaller groups let a block-range read skip most of a file |
| Sort order | By block number, then index within the block | Replay reads in chain order |
| Types | Fixed-length bytes for hashes and addresses; unsigned integers for numbers; 32 fixed bytes for values | Version 1 uses variable-length big-endian bytes for numbers, which every reader has to reverse. Typed columns remove that step. A reader that handles both versions needs a small adapter per version |
| Large values | Calldata is a variable-length binary column. One very large transaction makes one large value; Parquet handles it. No special path | |

### 6.4 The segment record and the manifest

`segments/<folder>/<seg>.json` is written **last**, after the three Parquet files. A segment exists only if its record exists.

| Field | Purpose |
|---|---|
| First and last block, first block's parent hash, last block's hash | Proves the chain of segments is continuous: each segment's parent hash equals the previous segment's last hash |
| Rows, bytes and sha256 per dataset | Verification after upload and at any later time |
| Sum of `log_count` from blocks, and rows in logs | Proves every log is present |
| Schema version, indexer build, selection version | Tells a replay which adapter to use |
| `receipt_known` share | Says whether receipt fields can be trusted for this segment |
| Finalized-at block | Shows the segment was exported after finality |

`manifest/<folder>.json` lists the folder's segments once all 100 exist. It is the same idea as version 1's manifest, per folder, so it never needs rewriting.

### 6.5 Finding data

| Looking for | How |
|---|---|
| A block number | Arithmetic: folder and segment follow from the number |
| A block range | The same, for each end |
| A transaction hash | Not from Blob. Ask ClickHouse: `trades` carries the hash for trades; the hot tail carries it for recent transactions; for anything else ask the node for the transaction's block, then use arithmetic |
| A contract's or a topic's logs across history | A scan through ClickHouse's Blob table function, folder by folder. It is a bulk operation, not a lookup |
| Which chain | The first path element |

**No transaction-hash index table is proposed.** It would hold over 1.2 billion rows for a lookup no current feature performs. If one is ever needed it can be built from the archive.

---

## 7. The export job

| Step | Action | Failure behaviour |
|---:|---|---|
| 1 | Pick the oldest segment whose last block is at or below the chain's `finalized` block and that has no segment record | Nothing to do: sleep |
| 2 | Check the hot tail holds every block of the segment exactly once, and that the hash chain inside it is continuous and joins the previous segment's last hash | Stop and alert. Never export a gap |
| 3 | Write the three Parquet files | Retry. The object name is fixed by the block range |
| 4 | Read each file back, compare row counts and a hash with the source rows | On a mismatch, delete the object and retry; after 3 failures stop and alert |
| 5 | Write the segment record | Retry |
| 6 | Insert a row into `archive_exports` | Retry; the table is replacing by key |
| 7 | When all 100 segments of a folder have records, write the folder manifest, then drop the folder's raw partitions if the folder is older than the hot-tail retention | The drop is the only destructive step and happens last |

### 7.1 How the files are written: two options

| | Through ClickHouse | From the indexer in Rust |
|---|---|---|
| How | `INSERT INTO FUNCTION azureBlobStorage(...) SELECT ... FROM raw_logs WHERE block_number BETWEEN ...` | A Parquet writer library plus HTTP uploads |
| Existing precedent | The read side is proven. A similar export for S3 exists in the Solana code and was never switched on (CODE) | Single-object uploads with a token exist for images (CODE). No multi-part upload code exists |
| New dependencies | None | A Parquet library in the build |
| Risk | Whether the write side works with a token on this ClickHouse version is UNTESTED | Build time and a second implementation of the column types |
| Recommended | **Yes, after one test INSERT into a scratch container** | Fallback if the test fails |

### 7.2 Duplicate archival writes

| Case | Protection |
|---|---|
| The job is restarted mid-segment | The segment has no record, so it is exported again. Object names are the same |
| An object already exists | Create the object only if it does not exist. If it exists, compare its hash with the source: equal means the earlier run succeeded, so continue; different means stop and alert. Never overwrite silently |
| Two export jobs at once | The job takes a lease first (section 10.4). Even without it, both would write identical bytes |
| A segment is exported, then a reorganisation changes it | Cannot happen by construction: only finalized blocks are exported. A change at or below `finalized` is an incident, not a reorganisation |

### 7.3 Hot-tail retention

Keep the newest 2 to 4 folders (about 2.4 to 4.8 days) in ClickHouse after export, so a decoder fix for recent days is a SQL re-read. Older folders live only in Blob.

---

## 8. Durability, lifecycle and cost

### 8.1 Protect what exists (no code, do first)

| Action | Why |
|---|---|
| Put a resource lock on the storage account, or move the archive to an account in its own resource group | The current group is one an earlier cleanup deleted with a single command |
| Turn on blob soft delete and versioning, or a time-based immutability policy on the container | Today a deleted or overwritten blob is gone |
| Get the producer scripts (`selection.py`, `downloader.py`, `manifest.py`, `validate.py`) into a repo | They are the only definition of how version 1 was made and how to extend it |
| Decide redundancy | LRS keeps three copies in one datacentre. A second copy in another region is the alternative. The archive can be rebuilt from the chain only while a provider serves history |

These are infrastructure changes. None was made. They need the owner's go-ahead.

### 8.2 Lifecycle

| Data | Tier | Reason |
|---|---|---|
| The newest months of version 2 | Hot | Replays of recent ranges |
| Older folders | Cool, by a lifecycle rule on age | Read rarely, in bulk. Cool storage charges for reads, so a full rebuild costs more than from Hot; state that when choosing the age |
| Version 1 | Leave Hot until the decision on redundancy; it is 142 GB | Small |

### 8.3 Cost

No price is quoted here. The handoff document states about $2.50 a month for version 1's 142 GB (DOC, not checked). Version 2's growth is UNKNOWN until the sampling test in section 4.3; at the selection's density it would be on the order of 0.3 GB per 1,000,000 blocks for logs at recent activity (MEASURED for the last ten folders: 0.25 to 0.34 GB), and larger by the unknown all-logs factor.

---

## 9. Real-time decoding and ingestion

### 9.1 The pipeline

```
 1. fetch window [k*20, k*20+19] when its last block is 8 behind the head
      full blocks, all logs; receipts when the provider allows
 2. check the hash chain against the hashes held above `finalized`
 3. build raw rows (all logs, full transactions)
 4. decode selected logs in (block, log index) order
      registry events first (launches, pools), then trades, transfers
 5. price: stamp each trade with the previous closed minute's rate
 6. update state in memory
 7. commit: raw tables, registry, rates, events, trades, balances, state,
            ingest_log, checkpoint       (each with its insert token)
 8. publish live frames for the window (after commit), from memory
```

Steps 1, 2 (partly), 4 to 7 exist. Step 3 exists for a selection. Step 8 does not exist.

### 9.2 Decoding

| Topic | Today | Proposed |
|---|---|---|
| Decoder structure | One dispatch function over topic and emitter; venue decoders reused from the old crate | Keep |
| Launchpads | Pons V2 and Flap have launch decoders. The others appear only as pools | Add launch decoders in the order product needs them. The ABI modules for Doppler, Long.xyz and others already exist in `st-evm-core` (CODE) |
| Pool creation and swaps | Uniswap v2, v3, v4. Only the canonical factories are trusted | Keep. Port pool naming from the creating transaction (`classify_v4_launch`), which needs that transaction's log emitters. With all logs in the window, they are already in memory |
| Sender against trader | Pons: the event's recipient. Flap: the venue's word, or the sender if that word is a known router. Pools: the sender | One rule for every venue: the beneficiary unless it is a known router, then the sender. A versioned router list |
| Unknown events | A selected log no decoder recognises stays in `raw_logs` and produces nothing. Only some cases are counted. A non-selected log is dropped | With every log kept, nothing is lost. Add a counter per (emitter, topic) for selected-but-undecoded logs, exported as a metric, so an unhandled event is visible the day it appears |
| Unplaced trades | A curve trade whose launch is unknown is counted and not written | Unchanged in storage: its log is in the raw data. Add the count to `ingest_log` so it is durable, and investigate the 53,729 from the full load |
| Versions | None | Three compiled constants: selection version, decoder version, router-list version. Written into `ingest_log` for every window and into every segment record. A replay records the versions it ran with |
| Backward compatibility | n/a | A decoder change never rewrites history by itself. History changes only through a named correction run (section 10.3) |

### 9.3 Reliability

| Concern | Today | Proposed |
|---|---|---|
| Block ordering | Windows are committed strictly in order. Up to 4 windows are fetched ahead while behind | Keep |
| Transaction and event ordering | Logs are processed in (block, log index) order. Log index is block-wide on this chain (MEASURED on a small sample) | Keep. Assert it: a non-increasing log index in a block is an error |
| Logs and blocks from different forks | Not checked: logs carry no block hash in the comparison | Compare each log's block hash with the fetched header's hash. One comparison per log |
| Duplicate processing | Insert tokens; state position | Section 10 |
| Retry | Any error reloads the whole registry and retries the window every 2 seconds, without limit | Keep "throw the in-memory state away" (it is the safe choice), but reload only the tokens of the failed window, back off, and after N failures halt and alert |
| Partial insert failure | Covered by tokens on 10 tables. Not covered on 5; launch events can be lost | Section 10.2 |
| RPC failures and rate limits | 4 attempts with back-off inside the client; a shared gate on a 429 | Keep. Add a metric for 429s and for time spent waiting |
| Restart | Reads the checkpoint, the registry (two full scans), the active set | Stream the registry read instead of building every row in memory first; the full registry needs about 6.7 GiB today (MEASURED) against a 3 GiB pod limit |
| Backpressure | Sequential commits; no queue to overflow | Keep |
| Lag | Logged per window; `/healthz` fails above 600 blocks | Export as metrics: blocks behind, seconds behind, per-stage time |
| Reorganisations | Detect and halt | Section 11 |

---

## 10. Idempotency

ClickHouse does not enforce uniqueness. A sort key is not a unique key: two inserts of the same row give two rows in a plain table, and in a replacing table give two rows until a merge. So duplicates are prevented by design, not by the engine.

### 10.1 The four mechanisms

| Mechanism | What it guarantees | Where it applies | Status |
|---|---|---|---|
| **Fixed, aligned windows** | A retry of a window produces byte-identical inserts, because the window's content depends only on the chain | Every live write | Exists (VERIFIED) |
| **Insert token per table per window** (`<table>:<window start>:<fork epoch>`), with a de-duplication window on the table and on every view target | The server drops a repeated insert, in the table and in the views it feeds | Event and additive tables: `trades`, `token_events`, `balances`, raw tables, bars, trader totals | Exists on 10 tables (TESTED on 25.3.8). **Missing on 5** |
| **State position** (`as_of_block`, `as_of_log_index` on each state row) | An event at or before a token's stored position is not applied again | `token_state` | Exists (VERIFIED) |
| **Additive facts as sums** | Balances and totals need no previous value, so there is no read-before-write to race | `balances`, `token_trader_stats`, bars | Exists |

### 10.2 Gaps to close

| Gap | Effect | Fix |
|---|---|---|
| No de-duplication window on `ingest_log` | A retried window doubles its rows; the load scripts compare trade counts against it | Add the setting. Also add it to `tokens`, `pools`, `token_state`, `quote_prices_1m` and `reorg_log` so the rule "every written table has it" has no exceptions |
| Launch and pool-created events lost on a retry | `tokens` is written before `token_events`. After a crash between them the reloaded registry already holds the token, so the decoder skips the event | Decide "is this a new token" from the token's launch position, not from registry membership: if the stored launch block and log index equal the event's, emit the event again. The insert token on `token_events` then drops it if it was already written |
| The `ingest_log` guard from the design is not implemented | The system relies on tokens and state position alone | Implement it: after a restart read the rows of the one window in doubt. It also replaces today's full-column scan of `balances` at every reboot |
| The fork epoch never changes | Windows re-written after a repair would be dropped as duplicates | Part of the repair (section 11) |
| Replay and backfill use different tokens from live | Overlapping ranges would double `trades` and its views | Section 10.4 |

### 10.3 Corrections: delete, then rewrite, scoped

An insert token stops a duplicate. It cannot fix a wrong row. A correction is therefore an explicit run:

| Step | Action |
|---:|---|
| 1 | Take the writer lease. The live indexer pauses |
| 2 | Name the scope: a block range, and optionally one venue |
| 3 | Delete the scope's rows from `trades` and `token_events` |
| 4 | Collect the affected tokens. Delete their bar buckets from the first affected minute and hour, and their trader-total rows |
| 5 | Re-decode the scope from the hot tail or from Blob, with a new run id in the insert tokens (`<table>:fix:<run id>:<window>`) |
| 6 | Refill the affected tokens' bars and trader totals by `INSERT SELECT` from `trades` |
| 7 | Rebuild `token_state` for the affected tokens with the state builder that the backfill already uses |
| 8 | Balances are not touched unless transfer decoding changed. If it did: insert the opposite of the old deltas, then the new ones |
| 9 | Write a row describing the run (scope, versions before and after, rows removed and added). Release the lease |

Every step is bounded by the affected tokens. Nothing reads a whole table. This is the procedure the design described and the code does not have (CODE). The reorganisation repair is the same procedure with the scope "from the fork block".

### 10.4 One writer at a time

| Today | Proposed |
|---|---|
| Scripts check that the live Deployment has zero replicas before a replay or backfill starts. The binary itself checks nothing | A lease the binary takes before writing: a Kubernetes Lease object per database, held by the live indexer and required by every replay, correction and export mode. A mode that cannot get it refuses to start |

---

## 11. Reorganisations

| Topic | Today | Proposed |
|---|---|---|
| Detection | Parent hash of each block against the previous hash; one re-read on a mismatch | Keep. Hold the hashes of every block above `finalized` (about 16,000) in memory, loaded from `blocks` at boot, so the true fork block can be found by walking back |
| Finality | Not checked | Twice a minute compare the stored hash at `safe` and at `finalized` with the chain. A mismatch at or below `finalized` is an incident: halt and page |
| Response | Write a `reorg_log` row (depth always 1) and halt. On Kubernetes the liveness probe then restarts the pod, which halts again and writes another row | Run the scoped correction of section 10.3 from the fork block, with the fork epoch raised by one so re-written windows are accepted. Record the real depth and the rows removed. Halt only if the repair fails, and make a halt not fail the liveness probe |
| Archive | n/a | Not affected: only finalized blocks are exported |
| Evidence | Tested once on 28 million rows by hand-written SQL: tables identical before and after, 7 seconds | Must be re-tested through the code path, at full size, for depths of 1, 20 and several thousand blocks |

No reorganisation has ever been recorded on this chain, and nothing was measuring. The first month of `reorg_log` rows with real depths decides whether the 8-block commit depth is right.

---

## 12. Historical backfill and replay

### 12.1 The three modes

| Mode | Use | Reads | Writes | Exists? |
|---|---|---|---|---|
| **Full rebuild** | A new database from scratch: first load, or a decoder change that touches most of history | Blob, version 1 and version 2 | A fresh database | Yes for version 1 (the parallel backfill, about 2 hours for the chain, MEASURED). Needs a version 2 reader |
| **Range or venue correction** | A decoder fix, a new router address, a new venue with history | Hot tail or Blob | The live database, by the procedure of section 10.3 | **No** |
| **Single block or transaction** | Debugging: "what does the decoder produce for this transaction" | Hot tail, Blob or the RPC | Nothing: it prints rows | **No** |

### 12.2 Full rebuild without touching live

Rebuild into a second database, then switch.

| Step | Action |
|---:|---|
| 1 | Create `robinhood_<n>` with the current schema |
| 2 | Run the parallel backfill into it from Blob, up to the newest exported segment |
| 3 | Start a second indexer instance on it, from the hand-over checkpoint. It catches up through the hot tail of the live database or the RPC |
| 4 | When it is within the commit depth of the live indexer, compare the two databases on a recent range (the compare script exists) |
| 5 | Point the API at the new database. Stop the old indexer. Keep the old database for a rollback period, then drop it |

Cost: a second copy of the derived tables for the duration, about 47.5 GiB at today's size (MEASURED), and a second indexer. No risk to live state, because the two never write the same tables.

### 12.3 Why live and backfill cannot share one database while both run

| Table | Problem if both write it |
|---|---|
| `trades` and its views | Different insert tokens for the same rows; an overlapping range doubles them |
| `token_state` | The backfill builds state once at the end, as of the hand-over block. A live indexer that started earlier computed its state from an empty start, so its counters are wrong, and its rows have a higher version and win |
| `checkpoints` | Both would move the same lane |

So the rule is: **a database has one live writer, and history is complete in it before that writer starts.** The first load already followed this. The second-database switch keeps it true for every later rebuild.

### 12.4 Preventing gaps and duplicates at the hand-over

| Item | Rule |
|---|---|
| The hand-over block H | The backfill writes blocks below H. Live starts at H. H is the first block after the newest archived segment |
| The checkpoint at H minus 1 | Written by the backfill's finishing step **with the real block hash**. The sequential replay writes a zero hash, which halts live; fix it or remove that path |
| Window alignment | Live's first window may be short so that later windows are aligned (exists, VERIFIED) |
| Verification | Blocks contiguous across H; trade count below H equals the backfill's count; state at H equals a recount |

### 12.5 Is the existing archive sufficient?

| Purpose | Sufficient? |
|---|---|
| Rebuilding everything the current decoders produce, for blocks 0 to 120,626,215 | Yes. That is what was loaded and verified |
| The same for blocks after 120,626,215 | No. Nothing covers them. The gap was 1,655,282 blocks on 2026-11-24 and grows about 824,000 a day |
| A decoder for a contract or event outside the selection, for any past block | No |
| A decoder that needs calldata, for any past block | No |
| Launch decoders for the 49 archived launchpad contracts | Yes: every event of those contracts is in the archive |
| Liquidity decoding for v2, v3, v4 | Yes: mint, burn, sync and every pool-manager event are in the selection |

### 12.6 Closing the gap, and widening the past

| Option | For | Against |
|---|---|---|
| The operator extends version 1 with the same tool (`downloader.py --from --to`) | The whole chain was downloaded and uploaded in under 2 hours (INFERRED from file timestamps). The tool is running today for other chains | The tool, its token and its plan are outside our control and outside the repo |
| The live indexer catches up over the RPC | No other party needed | 6.5 to 8.5 blocks a second on the public endpoint against about 10 produced, with the full registry loaded (MEASURED). An earlier run with a small registry reached about 17 to 21 (MEASURED, different conditions). It needs a paid endpoint to be sure |
| A one-time download with the wide content (all logs, calldata) for the whole past | Makes history as complete as version 2 | Size and cost are UNKNOWN; depends on the provider |

Recommended: ask the operator to extend version 1 to the present with the existing selection now, because the gap grows every day. Decide on a wide re-download of the past after the sampling test of section 4.3 says how large "everything" is.

---

## 13. Performance: what is measured and what is not

| Stage | Value | Label |
|---|---|---|
| RPC time per 20-block window, public endpoint | 141 ms typical, 6.8 s at p95 | MEASURED |
| RPC calls per window | 21 without receipts, 41 with | VERIFIED |
| Public endpoint throttle | Per method call; between 32 and 100 calls a second | MEASURED |
| Throughput with receipts on, public endpoint | 13.9 blocks a second with 18 of 45 requests throttled | MEASURED once |
| Decode and fold time per live window | Not separated in the results we kept | UNKNOWN; the indexer logs it per window |
| ClickHouse insert time per window | 44 ms for all tables | MEASURED, quiet period |
| Live lag at the head | 8 to 9 blocks; commit a median 2.1 s after the block's timestamp | MEASURED, hours only |
| Catch-up | 6.5 to 8.5 blocks a second | MEASURED |
| Sequential replay | About 90,000 raw rows a second; more than half the time was one read per token | MEASURED |
| Parallel backfill | About 2 hours for the chain on 16 vCPU | MEASURED |
| Loading one archive folder into raw tables | 6.2 million rows in 17 s | MEASURED |
| Reading the archive from ClickHouse | One pass over 2.76 billion logs in about 14 minutes | MEASURED |
| Raw rows in ClickHouse | About 26 bytes per selected log, 44 per transaction without calldata | MEASURED on one early folder |
| Derived tables | About 47.5 GiB for the chain | MEASURED |
| Indexer memory | 15 MiB with a small registry; about 6.7 GiB with the full registry | MEASURED |
| **Blob write latency and export throughput** | | **UNKNOWN. Not built** |
| **Size of all logs and calldata** | | **UNKNOWN. Section 4.3** |
| **Merge pressure and part counts under days of live writes** | | **UNKNOWN** |
| **Reads while writing** | | **UNKNOWN** |
| **Anything at the September peak rate through the live path** | | **UNKNOWN** |

Estimates, labelled as such: about 650,000 new parts a day across all tables at 20-block windows (ESTIMATE from the design model); hot-tail size for 4 folders of selected logs and transactions at recent activity of roughly 2 to 3 GB, and several times that at the September peak or with all logs (ESTIMATE from the measured bytes per row and row counts per folder).

---

## 14. Tests this design requires before it is built on

| # | Test | Settles |
|---:|---|---|
| 1 | Sample 10,000 recent and 10,000 peak blocks: all logs against selected, calldata size | Decision 2; storage sizing |
| 2 | One `INSERT INTO FUNCTION azureBlobStorage` of a segment into a scratch container, then read it back | Whether ClickHouse can be the export writer |
| 3 | Blob write and read-back latency from the cluster for a segment-sized object | Export job timing; whether option B is even viable |
| 4 | Create-if-absent behaviour on a repeated export | Idempotent archival |
| 5 | Receipts through a paid endpoint at 10 blocks a second for an hour | Decision 3 |
| 6 | Retry of a window with a kill between each pair of inserts, asserting every table including `token_events` and `ingest_log` | Section 10.2 |
| 7 | A correction run for one venue over 1,000,000 blocks on the test database, then a full compare against a clean load | Section 10.3 |
| 8 | Reorganisation repair through the code at depths 1, 20 and 5,000 on the full database | Section 11 |
| 9 | Second-database rebuild and switch on the test cluster | Section 12.2 |
| 10 | Spot-check 50 status-0 transactions from the archive against the RPC | Whether archive receipt fields can be trusted |

---

## 15. Owner decisions recorded after this design was written

| Date | Decision | Effect on this document |
|---|---|---|
| 2026-11-24 | Archive everything: all logs, full calldata, and the transaction and block metadata needed for future decoding and pool identification. Historic recovery is a separate workstream | Confirms section 4. The fallback in 4.3 is not used |
| 2026-11-25 | Raw data goes to ClickHouse first. A **daily** job exports each finished 1,000,000-block folder (about 1.2 days) once it is finalized, verifies it, and only then may the ClickHouse copy be dropped | Replaces the 10,000-block segments of sections 5.1, 6.1, 6.2 and 7. Exposure before Blob is up to about a day and a half, not 45 minutes. A lost disk in that window needs a paid RPC to re-fetch |

## 16. The live path (owner decisions of 2026-11-25, after study S01)

Source: `review/S01-realtime-architecture-solana-and-robinhood.md`. This replaces step 8 of section 9.1 ("publish live frames for the window, after commit"), which was wrong.

| Rule | Detail |
|---|---|
| Two separate paths | The live push follows the chain head. The durable write follows a few blocks behind. Neither waits for the other |
| Source of live events | The QuickNode WebSocket **log** subscription (and new heads). Rows in ClickHouse still come only from the ordered HTTP fetch |
| When a frame is sent | In the same step as the socket read. No timer, no batching, no settle sleep, no polling in the live path |
| Never waits for ClickHouse | The live task has no dependency on the writer |
| Trader not yet known | The trade frame is sent at once with the trader marked `pending`. The transaction is fetched in the background and a trader-update frame follows. A router is never shown as the trader |
| Card rate limit | 0 initially. Measure load before adding any limit |
| Holders and cohorts | Pushed after the ClickHouse commit in the first version. No second holder ledger in memory |
| Correction | After each committed window the live task reconciles: sent but not committed is taken back; committed but not sent is sent then. A removed log or a hash mismatch takes frames back |
| Order | Frames keep chain order per token; a monotonic sequence and a restart-visible epoch |
| Done means measured | End-to-end latency, reliability over a long run, and recovery after reconnect, restart and a replaced block must be measured on the test cluster before this is called complete |

How Solana does it, for reference (CODE, from S01): a `processed` stream frame is folded into the in-memory token card and sent in one synchronous step; the ClickHouse row is handed to a writer channel afterwards; an abandoned slot is taken back with a `trades_retracted` frame.
