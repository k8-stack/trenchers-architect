# Data engineering rules: ClickHouse, indexers, schemas and queries

**Read this before you add or change a table, a query, a materialized view, a migration, an indexer writer or a backfill.** These rules come from three rebuilds (Robinhood chain 4663, BNB chain 56, Base chain 8453) and from the audit of the Solana production ClickHouse. Every rule exists because breaking it cost us an incident, a rebuild or a wrong number on screen.

| Field | Value |
|---|---|
| Status | IN FORCE. Applies to every chain, every service that writes or reads ClickHouse |
| Last updated | 2026-11-27 |
| Sources | `robinhood-schema-design/` (playbook, audits, reviews 1 to 3, RESULTS.md, MASTER-TRACKER.md), `bnb-schema-design/FINAL_REPORT.md`, `base-schema-design/FINAL_REPORT.md`, Solana audits `robinhood-schema-design/01..03*.md` |
| Deep reference | `robinhood-schema-design/CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` (21 sections, the long form of sections 2 to 5 here) |

How to read it: **MUST** and **NEVER** are hard rules; break one only with a written decision from Anand. **SHOULD** is the default; depart from it only with a measurement that says why.

---

## 1. The ten rules that matter most

1. **Design the table from the queries, never the queries from the table.** List every read first: what it filters on, what it sorts by, how many rows match, how often it runs, how fast it must be.
2. **The sort key leads with what reads filter on.** A read costs about (parts holding the key) x (rows per granule) + its own rows. A wrong first key column turns a point read into a table scan.
3. **One owner per fact.** Each fact is written by one writer into one table. Every extra copy (a wallet-sorted copy, a second trader table, another view) multiplies writes and drifts. Add one only when a benchmark proves the read gain is worth the write and disk cost.
4. **Every insert is idempotent.** It carries an `insert_deduplication_token` that is stable across restarts, retries and window-size changes, and every table it reaches (materialized-view targets included) has a deduplication window.
5. **Unknown is never zero.** A missing price, decimal, liquidity, trader, cohort, holder count or balance is stored and shown as unknown, pending or not tracked, with a `*_known` flag. A 0 must mean a real zero.
6. **Keep the raw data.** Blocks, transactions with full calldata, and every log, so the product tables can be rebuilt with a fixed decoder without downloading the chain again.
7. **Correctness is proven on purpose.** Crash mid-window, retry, restart with another window size, reorg, ambiguous commit: each has a test. A normal run proves nothing.
8. **Measure, do not assume.** Every important query is benchmarked for rows read, bytes, marks, parts and memory, on the median, 99th percentile and busiest key. "It returned fast" is not a measurement.
9. **The real-ClickHouse CI job gates every merge.** A green compile-only build is not a pass. Never weaken or delete a test to get green.
10. **Evidence before "done".** A query result, a CI run URL or a file path. "Should work" is not evidence.

---

## 2. Designing a table

### 2.1 Start from the workload

Before any DDL, write a table like this for every read the product makes. Robinhood's is `04e-query-access-patterns.md`; copy that shape.

| Read | Filter columns | Sort | Matching rows (median / p99 / max) | Calls per minute | Latency need | Caller |
|---|---|---|---|---|---|---|

- MUST include background jobs and the trading path, not only screens.
- MUST note which reads are latency-sensitive (token page, board, trading) and which can be slow (backfill, reports).
- SHOULD measure from real data: the Solana audit found 41.3 TB read a day by 196 query families, most of it by a handful of families nobody had listed.

### 2.2 Choose the engine for what the rows are

| Rows are | Engine | Rule |
|---|---|---|
| Events that never change (trades, raw logs, blocks, token events) | `MergeTree` | Duplicates are prevented by insert tokens, not by the engine |
| State with a newest version (token state, metadata, pools) | `ReplacingMergeTree(version)` | Every row carries `version` (or `as_of_block`, `as_of_log_index`). Readers pick the newest with `argMax` or `FINAL` on SMALL tables only |
| Sums that only grow (balances, trader totals, candles) | `AggregatingMergeTree` / `SummingMergeTree` | A duplicated insert is a permanent wrong sum. These need dedup tokens more than any other table |

NEVER use `ReplacingMergeTree` to clean up a writer that inserts twice. Fix the writer.

### 2.3 Sort key, partition, granularity

- The sort key MUST start with the column most reads filter on (token for token pages, block number for raw tables). Put low-cardinality columns before high ones only when reads filter on them.
- MUST keep the key usable by the reads as they are written. Robinhood lost hours to `ORDER BY assumeNotNull(block_number)` while every read filtered on plain `block_number`: ClickHouse could not use the key and read 7 times too much. Key on the column itself (`allow_nullable_key = 1` if needed) and check with `EXPLAIN indexes = 1`.
- Partitions MUST be few and large (month or 10 million blocks for event tables). Too many partitions means too many parts, and every read pays per part.
- SHOULD partition raw tables so a backfill folder maps to whole partitions (Robinhood: 1,000,000 blocks).
- NEVER partition by a high-cardinality value (token, wallet).
- Keep `index_granularity` at the default unless a benchmark says otherwise.

### 2.4 Types and codecs

| Value | Type | Never |
|---|---|---|
| Address | `FixedString(20)` | `String` with hex text |
| Hash, topic | `FixedString(32)` | hex `String` |
| Token amount (raw, on-chain) | `UInt256` (or `Int256` for signed deltas) | `Float64`, `Decimal`; amounts reach 78 digits |
| Block number, log index | `UInt64`, `UInt32` | Nullable when the value always exists |
| Price, USD value (display) | `Float64` is allowed (display only) | Money that drives execution, fees or balances |
| Missing value | A separate `*_known UInt8` flag, or `Nullable` with a stated meaning | A magic 0 |

- Raw amounts are the truth: store gross, net, fee and tax as integers that satisfy `gross = net + fee + tax`.
- SHOULD apply codecs per column (`T64`, `Delta`, `ZSTD(1)`) and measure the disk saving; do not copy codecs blindly.

### 2.5 Materialized views

- Views fire on every insert into the source, from the moment they exist. An insert that is retried fires them again, so the view target MUST deduplicate (`deduplicate_blocks_in_dependent_materialized_views = 1` plus a dedup window on the target).
- MUST NOT create a view while an old writer that double-inserts is still running; populate history in a pause, one day at a time, from deduplicated source rows (Robinhood migrate.sh, 0059 to 0064).
- A view MUST NOT be the only copy of a fact that cannot be rebuilt.
- Every new view needs a read it serves, measured. Views nobody reads are pure write cost.
- A view does not see deletes. If the source can be corrected (reorg), the correction path MUST also fix the view target (FIX16 did this for `robinhood_raw`).

### 2.6 Separation between chains

- Each chain MUST have its own databases (`robinhood`, `robinhood_raw`, `bnb`, `bnb_raw`, `base`, `base_raw`), its own checkpoints and its own Redis channel prefix (`robinhood:pulse:events`, `bnbv3:`).
- A writer MUST refuse to start when the node's `eth_chainId` is not its chain (BNB B01).
- Shared code is fine; shared tables, checkpoints or event identities are not.
- Heavy work for one chain (a backfill, a decode) MUST NOT run on the node or ClickHouse that serves another chain's live lane. Give it its own node or server.

---

## 3. Writing queries

- MUST filter on the sort key prefix. If a read cannot, it needs a different table or a projection, proven by a benchmark.
- NEVER `FINAL` on a large table in a user-facing read; read the newest version with `argMax(..., version)` grouped by key, or read a small state table.
- NEVER join two large tables on a hot path. Read keys first, then rows by key (`WHERE token IN (...)`).
- Every query that can touch history MUST be bounded: by block range, time range or key list, and by `LIMIT`.
- Background and check queries MUST stay within the server's per-query memory (2 GB on the small test node): slice by block range or token range. A full-table `uniqExact` over 400 million rows fails on a small node; ten 10-million-block slices do not.
- A read the product depends on MUST NOT go through a route that still reads an old database (Robinhood `/board` returned 502 because it had no switch to the new schema).
- When a value can be unknown, the read MUST pass the unknown through (null, `unit: raw`, `trail_known: false`), never turn it into 0, and never answer 503 for "not known yet" when a degraded answer is possible.

### 3.1 How to benchmark a query

| Measure | From |
|---|---|
| Rows read, bytes read, marks, parts | `system.query_log` (`read_rows`, `read_bytes`, `ProfileEvents['SelectedMarks']`, `['SelectedParts']`) |
| Time | warm AND cold, several runs |
| Memory | `memory_usage` |
| Keys | median token, 99th percentile, 99.9th percentile, busiest token |
| Plan | `EXPLAIN indexes = 1` shows whether the key is used |

- NEVER treat `SELECT count()` as proof of a scan: ClickHouse answers it from metadata.
- Record every benchmark in the chain's `benchmarks/` with the date and the data size.
- Robinhood targets on a 4 vCPU server: token-page reads 4 to 30 ms, board under 50 ms, busiest-token top traders about 100 ms.

---

## 4. Writing data (the indexer side)

### 4.1 Windows, tokens, checkpoints

- Write in fixed windows (Robinhood: 20 blocks) and commit a window only after all its tables are written.
- The insert token MUST name the table, the window start, the window END and the fork epoch (`trades:<start>-<end>:<epoch>`). Without the end, a half-written window folded again with another size duplicates rows (review 3, R3-1).
- Every table MUST have `non_replicated_deduplication_window` large enough to cover a restart (Robinhood 1,000 to 10,000; Base 100,000).
- The checkpoint MUST carry the real block hash, and the first header after a restart MUST be checked against it.
- A window "in doubt" after a crash (written but not in `ingest_log`) MUST be settled before folding the next one: same tokens make it a no-op; a different end MUST stop with a clear error.
- Switching an indexer image that changes token formats: stop gracefully first, with the checkpoint equal to the last `ingest_log` window.

### 4.2 One writer per database

- Exactly one writer per database, enforced by a lease row in `checkpoints`. A second writer exits at start.
- Exactly one publisher per live channel. Never run an old and a new indexer that both publish.

### 4.3 RPC use

- Every RPC client MUST have a client-side rate limit (`ST_EVM_RPC_MAX_RPS`); a batch of N calls counts as N.
- "request limit reached", 429 and similar answers MUST be treated as throttling with back-off, not as fatal.
- Batch size MUST NOT exceed the provider's per-second cap.
- Know the provider's limits before relying on it (measured): the public Robinhood RPC throttles hard; one QuickNode plan allowed 15 requests a second, refused a 20-block all-logs `eth_getLogs` (HTTP 413), had a DAILY cap, and could not hold a second socket subscription. A paid Dwellir node did 1,780 blocks a minute with 0 throttling.
- Rate caps add up per provider key across pods (indexer + metadata worker).
- Batch independent contract calls through Multicall3 (the metadata worker went from about 6 days to hours for 1.8 million tokens).

### 4.4 Decoding

- One trader rule for every venue: the named beneficiary unless it is a known router, then the transaction sender. Keep a versioned router list; classify every unknown relay the logs warn about. Never show a router as a trader.
- Accept a launch or factory only from a verified emitter. Before allowing a new factory, prove with `eth_getCode` that its contracts run the same code (Z02b refused 10 of 11 look-alike factories).
- Prices come from verified quote assets and a per-minute USD book, with one hop through a quote token's own USD price. Highs come only from real markets (BNB: BTCB high was $468,331 from a bad pool before the fix).
- Quote-quote pools give prices, not trades (BNB: 25% of v2/v3 swaps).
- Bump `DECODER_VERSION` and the router-list or selection version whenever output changes, and record what a rebuild will change.
- Every decoder change has a unit test with real log samples (fixtures).

### 4.5 Reorgs

- Keep the last blocks' hashes; detect a parent-hash mismatch; repair by replacing the affected range in every table, including views and raw copies.
- Report reorgs in a log table; test the repair path even if no reorg has been seen yet.

### 4.6 Health and operations

- Liveness MUST only mean "the process is alive" (`/livez`). A liveness probe that fails while the indexer is behind the head kills a healthy indexer in a loop (Robinhood: 27 restarts in 3 hours).
- Readiness may mean "near the head".
- A dependency the indexer cannot reach at start (ClickHouse, RPC) SHOULD be retried with back-off, not crash-looped (BNB FAIL-06).
- Alerts MUST fire on a missing metric too (`absent()`), so a dead process does not look healthy.

---

## 5. Raw archive, backfill and rebuild

- Raw data MUST include: block number, hash, parent hash, timestamp; every transaction with hash, index, from, to, value, status and FULL calldata; every log with address, topics, data and log index. The first Robinhood archive had no calldata and only selected logs, and historic pool names could not be repaired from it (F03).
- Keep raw data inside ClickHouse (`<chain>_raw`) while decoders are still changing, so rebuilds read local disk (decision D11). Move it to Blob once, when the decoding is proven. Blob stays the permanent copy.
- Raw-table columns MUST keep the archive's exact names and types, so a rebuild reads Blob or ClickHouse the same way.
- Live raw rows MUST land in the raw database too (Robinhood migration 0012 views), or a later rebuild has a hole.
- The backfill is parallel by folder: balances by SQL, registry, prices, trades by many workers, state last. Robinhood rebuilt 406 million trades in about 45 minutes on a 32 vCPU node.
- Every folder is verified: trades stored = trades decoded, rows loaded = manifest rows.
- Every backfill script MUST stop on any failed step. Robinhood's run script once piped output into `sed`, hid the error code, and wrote 0 tokens of state.
- Before a big load: check free disk for BOTH the old and the new copy. Drop an old copy only after the new one is verified row for row.
- Disk speed is usually the limit, not CPU. Check the disk tier (a Standard SSD capped Robinhood at 100 MB/s).
- Hand-over to live: write the checkpoint at the archive's last block with its real hash; live starts at the next block; check no gap and no duplicate across the seam.
- Folders of a second archive need not sit on million boundaries; the scripts MUST take the merged folder list from every manifest and refuse gaps or overlaps.

---

### 5.1 Lessons from the 2026-11-28 rebuild
- After merging `dev` (or any base) into a lane, refresh `Cargo.lock` (`cargo metadata`, no compile) before building images: image builds use `--locked` and refuse a stale lock file, while test CI does not, so the tests stay green and the image fails.
- Never copy a run script from an older rebuild without re-reading every path, namespace and placeholder in it. Three steps of one rebuild failed on a stale scratch path, a missing `HOOD_NS`, and a placeholder inside single quotes that was never expanded (`$END` reached the job as text).
- A check suite that takes its snapshot from the live writer must handle "no live rows yet" (right after a rebuild): fall back to the checkpoint, never report every token as skipped and call it a pass.
- Feature switches that take a value (an address) must refuse a boolean-looking value at start with a clear message, and the manifest must carry the real value (`ST_EVM_ENRICH_MULTICALL` needs the Multicall3 address, checked with `eth_getCode`).

## 6. Migrations

- Every migration is `IF NOT EXISTS` / idempotent and safe to re-run.
- A migration with a heavy back-fill runs once, guarded (Robinhood 0007).
- Check number collisions across branches before merging (BNB had to rename six Postgres migrations, MIG-01). The design doc and the code MUST use the same numbers.
- A migration that changes what a view or a reader sees MUST ship with the reader change and a test.
- NEVER apply a migration to a shared or production server from an agent session; the owner applies it after review.

---

## 7. Proving it works

After every rebuild and before any release, run the reconciliation suite (`scripts/hood/reconcile.sh`) or its chain equivalent. Each check prints PASS or FAIL with numbers:

| Check | Pass when |
|---|---|
| Trades stored vs decoded | Equal |
| Duplicate (block, log index) keys | 0 |
| Bars, hourly bars, trader totals vs trades | Equal |
| Token state vs an independent recount from trades | Equal for every token, or a large random sample |
| Holder counts vs positive balances | Equal minus the designed exclusions (curve, pool contracts) |
| Launchpad tokens with a launch event | All |
| Known router as trader | 0 |
| Unknown-but-nonzero values | 0 |
| Blocks after the hand-over | Contiguous, each once |
| Raw database vs live raw tables | Equal for the live range |
| Old database vs new on the overlap | Every key present; every difference explained by a written rule |

Failure tests that MUST pass before a lane is trusted: hard kill and resume, RPC outage, Redis outage, ClickHouse refusing writes, restart with a changed window size, a reorg (simulated if none seen).

---

## 8. Process

- One task, one focused session, one brief (goal, files it may touch, tests, acceptance). Two sessions MUST NOT edit the same file at once.
- Every finding a session reports goes into the chain's open-items tracker the same hour.
- At least one independent review per major phase; the reviewer reads code, SQL and evidence, not the author's summary. Three Robinhood reviews each found real bugs after green builds.
- Record every decision with its reason in `decisions.json` and the tracker. Reversible engineering choices: decide, record, continue. Ask Anand before deleting data, touching production, spending money, or accepting a correctness limitation.
- Never print, log or commit a secret (RPC URLs with keys, SAS tokens). Pass them on stdin. A key pasted in chat is rotated after testing.
- Never `pkill -f <text>` from a command that contains the same text; it kills your own shell. Kill by PID.

---

## 9. Checklist for a new table or query (copy into the PR)

- [ ] The reads it serves are listed with filter, sort, row counts, frequency and latency need
- [ ] Sort key starts with what those reads filter on; checked with `EXPLAIN indexes = 1`
- [ ] Partitioning gives few, large partitions
- [ ] Engine matches the row kind (event, state, sum)
- [ ] Types: addresses and hashes fixed binary, amounts `UInt256`, unknown has a flag
- [ ] Inserts carry a stable dedup token naming start, end and epoch; the table and every view target have a dedup window
- [ ] Not a copy of a fact another table owns, or a benchmark justifies the copy
- [ ] Views: target deduplicates, corrections reach it, history populated without double counting
- [ ] Benchmarked on median, p99 and busiest keys: rows, bytes, marks, parts, memory, warm and cold
- [ ] Unknown values pass through the reader as unknown, never 0
- [ ] Real-ClickHouse test added; CI gate green on the exact commit
- [ ] Migration idempotent, number checked for collisions
- [ ] Rebuild impact written down (what changes, how many rows)
- [ ] Doc updated in `docs/architecture/<chain>-v3/`
