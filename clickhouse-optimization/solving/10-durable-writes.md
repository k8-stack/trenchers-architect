# Issue 10 · No ClickHouse write is ever lost: a durable write log in front of every insert
**Linear:** [TRE-7388](https://linear.app/trenchersai/issue/TRE-7388) (filed 2026-10-20). Related: TRE-6190 (issue 4, fold proof / zero guard), TRE-6074 (issue 1).

**Status (2026-10-20):** PHASE 2a LIVE IN PRODUCTION WITH THE FLAG OFF. st#3597 merged to dev 10-18 and in prod image `ff3b8dc23` (PVC mounted, `CH_DURABLE_LOG=0`, `st_indexer_ch_log_enabled` 0). Follow-up st#3622 merged to dev 10-20 06:18Z, NOT yet in prod or staging (next promotion). Staging runs the log ON against the production tee (0 anomalies, fsync p99 17 ms). Production enable = Anand's go (§13, checklist §14). Approved 2026-10-17 as option A ("option A (local durable disk log) for each and every insert into ClickHouse; make it really really reliable and memory-optimized; no memory leak anywhere, in ClickHouse or on disk"). Code: crate `st-chlog` + `st-indexer/src/ch_wal.rs`; clone `~/TrenchersAI/st-wt-durable-writes`.
**Owner:** Anand · **Opened:** 2026-10-17
**This file is self-contained.** Evidence: `evidence/10-durable-writes/` (start at `00-INDEX.md`).

**Labels:**
- **MEASURED:** a production number with its query (evidence file named), or code at `origin/dev` `b8b7c54d9` with file:line (`ch.rs` = `crates/st-indexer/src/persistence/clickhouse.rs`).
- **INFERRED:** follows from measured facts or code, not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** the chosen design.
- **UNKNOWN:** not established; §12 says how to settle it.

---

## 1. The problem in plain words

st-indexerd writes about 60 ClickHouse tables. Every row it writes lives only in RAM until ClickHouse says "OK". Today a row is lost when:

1. **The insert keeps failing.** Trades get 3 retries (1 s, 4 s, 16 s), then the batch is thrown away and the gap healer re-fetches the slots from the chain (`ch.rs:20564`). The other tables get one try: a failed commit of the shared small-table inserter throws the rows away and only bumps `flush_errors` (`ch.rs:21847-21870`, "everything else is re-derivable").
2. **The process stops.** A deploy, a crash, an OOM kill or a lost leadership drops whatever is in the batch buffers and the channel. On 2026-10-16 the pod that lost leadership at 19:00Z exited with `trades_dropped=5224, flush_errors=763` (issue 1 §11).
3. **ClickHouse is down or slow for a while.** The writer stalls on its retries, the 100k channel fills, and live producers drop rows (counted, healed later).

The gap healer only repairs trades and transfers, from the chain, minutes to hours later. It cannot repair the small tables. It re-inserts rows under a NEW dedup token, so when a lost batch had in fact landed (the server applied it, but the client saw an error), the additive views can count it twice. 10-16 showed the opposite failure too: a retried insert landed without its view folds (fold-proof RCA, TRE-6190).

**Goal:** every insert payload is written to a local, checksummed, fsynced append-only log BEFORE it is sent. It leaves the log only after ClickHouse acknowledged it (and, once issue TRE-6190's fold proof is merged, after its views are known folded). A restart, a crash, a leadership change or an outage of hours replays the log in order with the original dedup token, exactly once. The gap healer becomes the last resort (disk full, corrupt segment, deterministic rejection), always counted.

---

## 2. Live metrics (MEASURED)

### 2.1 Write volume, 24 h to 2026-10-17 ~13:00Z (`11-partlog-newparts-24h.tsv`, `10-insert-rates-24h.tsv`, `12-row-sizes.tsv`)

| Table (client-sent rows) | rows/s | parts/day | p50 rows/insert | uncompressed B/row | ~GB/day |
|---|---:|---:|---:|---:|---:|
| pulse.holder_state | 393 | 16,255 | 148 | 127 | 4.3 |
| pulse.trades | 220 | 20,472 | 971 | 338 | 6.4 |
| pulse.pools (outside writer) | 60 | 17,320 | 292 | 162 | 0.9 |
| pulse.transfers | 50 | 17,251 | 87 | 257 | 1.1 |
| pulse.trades_unpriced | 11.7 | 17,500 | 50 | 255 | 0.26 |
| pulse.holder_book (outside writer) | 11.1 | 361 | 213 | 106 | 0.1 |
| pulse.quote_price_log | 7.4 | 17,001 | 15 | 104 | 0.07 |
| pulse.cohorts | 1.7 | 11,553 | 6 | ~16,000 in flight (2.31 GiB/day written) | 2.3 |
| every other client table (~45) | < 5 each | | | | < 0.6 total |
| **Total client payload** | **~780 rows/s** | **~3.2 inserts/s** | | | **~15.5 GB/day (~180 KB/s)** |

- Peak minute (7 days, client tables): p99 186k rows/min, p99.9 348k, p99.99 472k (~8k rows/s, ~1 MB/s). The 9.5M rows/min outliers are server-side `INSERT ... SELECT` repairs (candle repair), which send no client payload.
- View rows ride on trades: trader_pnl_daily 188/s, candles_1m 130/s, candles_usd_1s 105/s, candles_1s 105/s, mint_daily 84/s (`11-…`). They are produced by ClickHouse, not sent.
- Insert latency p50/p99: trades (with views) 522/1,210 ms; small tables 1-3/5-39 ms (`17-insert-latency-24h.tsv`).

### 2.2 Losses (`13-insert-failures-daily.tsv`, `14-prometheus-loss-memory.md`)

| Window (24 h ending) | trades rows dropped | trades_unpriced dropped | flush errors | ClickHouse restarts |
|---|---:|---:|---:|---:|
| 10-07 | 23 | | | |
| 10-08 | 100 | | | |
| 10-09 | | 73 | 4 | |
| 10-13 | 7 | | | |
| 10-15 | 103 | | | |
| 10-17 (10-16 incident) | **34,217** | **2,827** | **1,420** | **17 (OOM)** |

- Every other table shows 0 dropped rows. INFERRED: that is because their loss is not counted per row. A failed small-table commit adds 1 to `flush_errors` and drops all buffered rows (`ch.rs:21847-21870`), and there is no per-table row-drop series for them. Of the 1,420 flush errors on 10-16, an unknown share were small-table commits (U1).
- `st_indexer_quote_price_log_lost_total` 2,688 in 30 d.
- `system.query_log` insert exceptions (server side): 10-11: 15, 10-15: 10, 10-16: 16, all code 241 (MEMORY_LIMIT_EXCEEDED). Refused connections and timeouts never reach the server log; Prometheus is the client-side record. Retention: query_log ~7 d, Prometheus ~10 d.

### 2.3 Resources

- st-indexerd memory: limit 20 GiB. Working set now 14.9 GiB; **7-day max per pod 19.59 GiB**. Headroom at peak ~0.4 GiB. The log must add near-zero RAM, and the page cache of its writes must not stay charged to the pod (cgroup v2 counts active file pages in `working_set`).
- Writer channel fill ratio 7-day max 0.093.
- Node: `aks-dataarm8-40553639-vmss000005` (Standard_D8ps_v6, zone "0" = non-zonal), the ONLY node of pool dataarm8. Deployment: replicas 1, RollingUpdate maxSurge 1 / maxUnavailable 0, no volumes today.
- Storage classes: `managed-csi-premium` / `managed-premium` (Azure Premium SSD, LRS, WaitForFirstConsumer, expandable). ClickHouse and Redis already use `managed-premium`.
- **fsync cost (MEASURED on ft-1, Premium SSD P6 64 GiB, `15-fio-premium-disk-fsync.txt`):** fdatasync after every write: 4k 229/s, 64k 178/s (11 MB/s), 256k 137/s (35 MB/s), 1 MiB 89/s (91 MB/s); sync latency min 4.3 ms, mean 5.3 ms, max 17.6 ms; sequential direct write 163 MB/s.
- ESTIMATE: fsync per insert record at the peak rate (~20 records/s) uses ~10% of one P6's fsync capacity; average ~2%. Bandwidth at the p99.99 minute (~1 MB/s) is ~1% of P6.

### 2.4 Dedup windows and engines (`16-tables-engines-windows.tsv`)

`non_replicated_deduplication_window = 1000` today on: trades, transfers, holder_state, token_card, fee_claims, dex_orders, token_boosts, candles_1s, candles_1m, mint_daily, trader_pnl_daily, and the wt tables. **No window** on the view targets candles_q_1s/1m, candles_usd_1s/1m, mint_price_summary (the root-cause branch adds them), nor on the append-only MergeTree tables quote_price_log, holder_book, trade_key_breaks, ingest_pins, venue_reconciler_price_events. Every other table is ReplacingMergeTree (latest-wins by its version column, or by insert order where it has none: axiom_users, creates_provisional, programs_undecoded, trades_unpriced, txs_undecodable).

---

## 3. How it works today (MEASURED, code)

### 3.1 Shape

- Producers send `WriterEvent`s into one bounded `mpsc` (capacity 100k, `ClickHouseConfig.channel_capacity`). Live hot path uses `try_send` (drop and count when full); off-path producers block up to 2 s (`ch.rs:15-24`).
- One writer task (`writer_loop`, `ch.rs:21381`) owns every buffer:
  - **trades:** `TradeBatchState` (`ch.rs:18765`): rows in RAM, sealed every `max_batch_age` (5 s) or `batch_size`, inserted by `insert_trades_with_retry` (`ch.rs:21240`) with a content-derived `insert_deduplication_token` + `deduplicate_blocks_in_dependent_materialized_views=1`. After `RetryPolicy` (3 retries, 1/4/16 s; `ch.rs:1127-1158`) plus a saturation wall for code 202, `record_batch_loss` (`ch.rs:20619-20635`) counts the rows, regresses the persist frontier and lets the gap healer replay from the chain.
  - **old-partition lane** (trades and transfers for old day partitions): per-partition sealed chunks in RAM with their own token (`insert_old_batch`, `ch.rs:3478`), then a `mint_daily` fold through the Null staging table (`mint_daily_fold::insert_fold`, `mint_daily_fold.rs:347`).
  - **small tables (~15):** the `clickhouse` crate's streaming `Inserter` (`ch.rs:21778-21789`): rows stream into an open HTTP request; `force_commit` ends it every 5 s. No token, no retry; failure drops the rows (`ch.rs:21847-21870`).
  - **retained buffers:** fee_claims (`FEE_CLAIMS_RETAIN_MAX = 4096`), token_boosts; failed pool withdrawals keep up to `MAX_TRADE_BATCH_ROWS = 100,000` trade rows (`ch.rs:20601-20617`).
- About 30 insert paths run outside the writer task in st-indexerd (pool_topology, wt_lane, holder_book, identity, reconcilers, repairs, ledgers) plus other binaries (reprice tool, st-api wallet ledger). Full list: `evidence/10-durable-writes/01-insert-inventory.md`.

### 3.2 Leadership and handover (MEASURED, code and docs)

- Only the Redis lock holder writes. A deploy starts the new pod as a read-only standby with a HELD writer (accepts no row, `start_held_from_env`, `ch.rs:5923`); it is released in place at cutover (`SetFloor`), while the old leader drains below `SetCeiling`. Overlap is bounded by `terminationGracePeriodSeconds` (60 s).
- The successor's stream resumes from the handover slot / durable watermark, and every trade row in the **boot band** (watermark W to last seen slot L, then live) is probed against ClickHouse and dropped if already present, failing CLOSED (`split_preexisting_boot_band`, `ch.rs:2344`; `resume.rs` doc, ruling R12: "no replay of a possibly-committed slot range may re-insert through the live lane unfiltered").

### 3.3 Why a token replay is exact, and when it is not

A same-token re-insert of the SAME block is a no-op on every table and view target that keeps `non_replicated_deduplication_window > 0`, and only while fewer than 1,000 newer blocks reached that table (or target) since the first attempt. A different token (healer, re-batched rows) is not deduplicated: ReplacingMergeTree collapses the raw duplicates at merge, but the additive views (`mint_daily`, candles, trader_pnl_daily) fold twice forever. The fold-proof branch adds the missing windows and proves view folding (§9).

---

## 4. Invariants (PROPOSED, each one tested)

- **I1 Durable before sent.** No byte of an insert payload reaches ClickHouse before its log record is fsynced. The record holds the exact table, column list, settings (with the dedup token) and RowBinary body.
- **I2 Removed only when done.** A record is acked only after ClickHouse acknowledged it AND the caller's done-condition held (today: the success path of the batch; with TRE-6190 merged: fold proven, or handed to repair). A segment file is deleted only when every record in it is acked.
- **I3 Same bytes, same token.** A replay sends the record's stored body with its stored token. Never re-batched.
- **I4 Window-safe order.** Within one process, a family's records are sent strictly in log order, head-of-line: no newer insert of the same family is sent while an older one is unacked. So between an ambiguous attempt and its replay, no other block of ours reaches those targets, and the 1,000-block window cannot expire. Family = tables that share view targets (trades + the mint_daily fold staging); every other table is its own family.
- **I5 One owner per log.** A log directory is written and replayed only by the process holding its `flock`. A crashed or exited process's directory is adopted by the next leader writer, which replays it BEFORE its own first insert (or, if it appears later, before its next insert).
- **I6 Adopted trades are filtered.** Trade records from an adopted log replay with a server-side existence filter (R12 polarity: rows already present are dropped), because the successor's stream may have re-delivered them.
- **I7 Bounded RAM.** No unbounded queue on the write path. The log holds no payload in RAM after the record is durable; replay streams from disk in 256 KiB chunks; the per-record index holds a few dozen bytes per unacked record; written pages are dropped from the page cache after fsync (`posix_fadvise(DONTNEED)`).
- **I8 Bounded disk.** Total log bytes ≤ `CH_DURABLE_LOG_MAX_BYTES`; acked segments deleted at once; nothing grows after acknowledgement.
- **I9 Never silent.** Every way a record leaves the log has an outcome counter: `acked`, `replayed`, `replay_filtered_rows`, `quarantined{reason}`, `refused_full`, `torn_tail`, `corrupt_skipped`. Disk full and corruption fall back to today's chain re-fetch, counted.

---

## 5. Options (within Anand's option A)

| Option | Where the log sits | Exactly-once on replay | Absorbs a long outage | Change size | Verdict |
|---|---|---|---|---|---|
| A1 event journal in front of the writer channel | every `WriterEvent` journaled; writer reads the journal | NO by itself: a restart re-batches, so tokens differ from any attempt that landed (needs A2 anyway) | yes, until disk full | very large: ~30 record types need serde, control events (flush barriers, acks, oneshots) cannot be journaled and their order vs data must be kept | phase 3 candidate, on top of A2 |
| **A2 insert-statement log under the writer** | the payload of each INSERT, logged when the batch is sealed and its token minted | YES: same body, same token, head-of-line order | partly: sealed batches yes; the channel (100k) still overflows to the healer during a long outage | medium: one wrapper per insert site, retry policy, boot/adoption replay | **CHOSEN** |
| A3 intercept HTTP under the `clickhouse` crate | tee every request body | yes | as A2 | impossible cleanly: `HttpClient` is sealed in clickhouse 0.13.3 (`http_client.rs`), only hyper connectors plug in (TCP bytes, chunked, lz4) | rejected |

A2 fixes all three 10-16 loss mechanisms that were measured (batch lost after retries, exit with rows in RAM, small-table commit failure). The channel overflow during multi-hour outages (not seen in 10 days: fill max 0.093) keeps today's counted fallback in phase 2 and is phase 3 (§10).

---

## 6. Chosen design (PROPOSED)

### 6.1 Files

```
/var/lib/st-indexerd/chlog/                 PVC mount (managed-csi-premium)
  <instance>/                               one dir per writer process: <pod>-<boot unix ms>
    LOCK                                    flock(LOCK_EX) held for the process lifetime
    seg-0000000000000001.log                append-only, rotated at 64 MiB or 60 s
    seg-0000000000000002.log
  quarantine/<instance>-<seq>.rec           dead-letter copies, never auto-replayed
```

### 6.2 Record format (little-endian)

```
[magic "CHWL" u32][version u8][kind u8][flags u16]
[seq u64][header_len u32][header_crc u32]
[header: table, family, columns, settings (k=v list, includes insert_deduplication_token),
         rows u32, min_slot u64, max_slot u64, partitions, created_ms i64, instance]
[body chunks: (len u32, bytes)*, len=0 terminates]
[trailer: body_len u64][body_crc u32][end magic "LWHC" u32]
kind 1 = INSERT, kind 2 = ACK (seq list)
```
- Header and body have separate CRCs, so a corrupt body still tells us the table, token, slot range and row count (exact accounting and a targeted heal).
- A record is valid only with both CRCs and the end magic. Recovery scans forward; a bad record at the tail of the newest segment is a torn write (truncate, count `torn_tail`); a bad record followed by valid ones is corruption (resync on the next magic, count `corrupt_skipped` with the header's table and rows when the header is intact).
- Checksum: CRC-32 (IEEE) via `crc32fast` (already in the lockfile, SIMD-accelerated on arm64). It detects every burst error up to 32 bits and random corruption with probability 1 - 2^-32 per record.

### 6.3 Appends and fsync (group commit)

- One blocking appender thread owns the active segment. Callers serialize the rows (RowBinary) on their own task into a pooled buffer, hand it over a bounded channel (capacity 64 records; a full channel = backpressure on the writer, never a drop), and await durability.
- The thread writes every queued record, then one `fdatasync`, then wakes all waiters (natural group commit: everything that arrived during the previous fsync rides the next one). No artificial delay: at ~3.2 records/s an extra delay buys nothing (MEASURED fsync 4.3-5.3 ms).
- After fsync: `posix_fadvise(fd, start, len, POSIX_FADV_DONTNEED)` on the written range, so the pages leave the page cache (I7).
- ACK records are appended without their own fsync; they ride the next fsync or a 1 s timer. Losing an ACK in a crash only replays a record whose token ClickHouse still remembers (it was acked a moment ago, far inside the window): a no-op.
- Rotation: new segment at 64 MiB or after 60 s with an active record. A segment is deleted (unlink + directory fsync) when every INSERT in it is acked.

### 6.4 The writer integration

- `CH_DURABLE_LOG=1` makes every insert site call `log.append(table, columns, settings, rows)` right after the batch is sealed and its token minted, before the first attempt. The send itself is unchanged (the crate's typed insert, from the rows the writer already holds), so the live path stays byte-for-byte what it is today. The log only adds the durable copy and the replay.
- **Retry policy with the log on:** a transient failure (connection refused or reset, timeout, 202, 241, 209, 210, 159, 1000-series network) is retried with the SAME token forever, capped backoff 30 s, head-of-line, until the record acks or the process stops. A deterministic rejection (252 TOO_MANY_PARTS, 16 NO_SUCH_COLUMN, 27/26 parse, 53 type mismatch, 60 UNKNOWN_TABLE, 117 INCORRECT_DATA, 241 repeated more than 30 min on one record) moves the record to `quarantine/` (counted, alerted) and the batch takes today's loss path (frontier regress, gap healer). The 2026-07 parts-bomb (252 forever, ingest down 34 h) can therefore not wedge the writer.
- **Small tables:** each `Inserter<T>` becomes a `LoggedInserter<T>` with the same `write` / `commit` / `force_commit` / `end` / `pending` API. With the log off it IS the crate inserter. With it on, rows are buffered as RowBinary (bounded by the existing `small_table_batch_size` and the 5 s cadence); a commit appends the body (fsync), then sends it raw under the content token `st-indexer:<table>:<sha256(body)>` with the same retry rule as trades (transient: retry in place; deterministic or stuck: quarantine and return the error, so the callers' existing failure handling runs; stopping: return a `parked` error). A failure no longer drops rows. A refused append (disk full) degrades to one unlogged attempt, today's behaviour, counted.
- **Shutdown and lost leadership:** the final flush still runs. With the log on, any record that did not ack stays on disk and the directory lock is released at process exit; the next leader adopts it. The batch is counted `parked_for_successor`, not `dropped`. The handover slot is unchanged (still CH-committed only): the successor's stream re-delivers those slots inside its boot band, and the filtered adoption (I6) and the boot-band probe make either arrival order exact (§7 row 5).

### 6.5 Replay

- **At writer start (leader only):** take the own directory lock; list sibling directories; every one whose lock can be taken is an orphan; replay orphans oldest first, record by record, in log order; then delete the orphan directory. Only then does the writer read its channel. The boot pass is bounded (120 s) so a backlog or a rejected record cannot hold the boot past its startup probe; the rest resumes before the next trades insert (`adopt_due`, at most every 5 s), which also picks up a directory that appears later (an old leader exiting after the cutover, a held writer released in place). Replaying a record twice is exact (filtered or token-deduplicated).
- **Streaming:** a record's body is read in 256 KiB chunks and streamed as the HTTP request body (`INSERT INTO t (cols) FORMAT RowBinary`, settings as URL parameters), so a 34 MB record never sits in RAM. Rate limit: at most 1 record in flight, at most `CH_DURABLE_LOG_REPLAY_ROWS_PER_S` (default 200,000 rows/s, ~70 MB/s), so a backlog never becomes a parts storm (each record is one already-batched block, so replay adds exactly as many parts as the original inserts would have).
- **Per table class:**

| Class | Tables | Replay | Why exact |
|---|---|---|---|
| T trades family, own process | trades, mint_daily fold staging | original token | I4 head-of-line keeps the window |
| T trades, adopted | trades | `INSERT INTO trades (cols) SELECT cols FROM input('<structure>') WHERE (slot, signature, event_index) NOT IN (SELECT … FROM trades WHERE toYYYYMMDD(block_time) IN (<partitions>) AND slot IN (<record slots>))`, token `<orig>:adopt` | rows already stored (landed earlier, or re-delivered by the successor) are dropped server-side; absent rows never landed anywhere, so they fold once (R12 polarity) |
| F fold, adopted | mint_daily fold staging | NEVER re-sent (changed in review): its (mint, day) cells go to the rollup repair durably (`rollup_repair::persist_unfolded_cells`) | whether the dead writer's attempt landed, and whether the day backfill or the repair touched the cells since, cannot be known; a rewrite from raw is exact in any order |
| R latest-wins state | holder_state, token_card, coverage, creates, graduations, cohorts, pools, wallet_transfers, transfers, … (ReplacingMergeTree with a version) | original token | a duplicate collapses on the key; an older version never beats a newer one |
| O insert-order RMT (no version) | trades_unpriced, axiom_users, creates_provisional, programs_undecoded, txs_undecodable | original token | duplicates are byte-identical rows on the same key; replay precedes newer writes by I4/I5 |
| A append-only MergeTree | dex_orders (window 1000 today), quote_price_log (no window) logged in 2a; fee_claims, token_boosts, trade_key_breaks, holder_book, ingest_pins, venue_reconciler_price_events not logged until 2b | original token; with the log on the boot ALTER adds `non_replicated_deduplication_window` to quote_price_log (`ch_wal::window_tables`) | token + window = exact; I4 keeps the window |
| S server-side INSERT SELECT | candle/rollup rebuilds, repairs, backfills, ops.* hourly rollups | not logged: no client payload; each job keeps its own ledger/queue and re-runs | the source is ClickHouse itself (§3.4 of the inventory) |

### 6.6 Bounds, backpressure, disk full

- `CH_DURABLE_LOG_MAX_BYTES` default 48 GiB on a 64 GiB volume. ESTIMATE: at ~180 KB/s average and ~1 MB/s peak, 48 GiB is ~74 h of average traffic or ~13 h at the p99.99 rate with ClickHouse fully down.
- Above 80%: alert `ClickHouseWriteLogFilling`. At the limit, or on ENOSPC/EIO: `append` returns `Refused`, the caller takes today's path (bounded retries, then loss to the gap healer), counted `refused_full` per table. Never silent, never blocking forever.
- Age: alert when the oldest unacked record is older than 10 min (`ClickHouseWriteLogStuck`).

### 6.7 Metrics and alerts

| Series | Type | Meaning |
|---|---|---|
| `st_indexer_ch_log_records_total{table,outcome}` | counter | appended, acked, replayed, replay_filtered, quarantined, refused_full, torn_tail, corrupt_skipped, fold_to_repair, parked |
| `st_indexer_ch_log_rows_total{table,outcome}` | counter | the same in rows |
| `st_indexer_ch_log_bytes` | gauge | bytes on disk (own + adopted) |
| `st_indexer_ch_log_unacked_records` | gauge | records not yet acked |
| `st_indexer_ch_log_oldest_unacked_seconds` | gauge | age of the oldest unacked record |
| `st_indexer_ch_log_replay_backlog_bytes` | gauge | bytes still to replay |
| `st_indexer_ch_log_fsync_seconds` | histogram | group-commit fsync latency |
| `st_indexer_ch_log_enabled` | gauge | 1 when the log is on |

Alerts (promtool-tested): `ClickHouseWriteLogStuck` (oldest unacked > 10 min, warning; > 30 min, critical), `ClickHouseWriteLogFilling` (> 80% of max), `ClickHouseWriteLogRefused` (any refused_full), `ClickHouseWriteLogCorrupt` (any corrupt_skipped or quarantined), `ClickHouseWriteLogFsyncSlow` (p99 > 100 ms for 10 min).

### 6.8 Kubernetes

- PVC `st-indexerd-chlog`, 64 GiB, `managed-csi-premium`, ReadWriteOnce, mounted at `/var/lib/st-indexerd/chlog`. RWO is per NODE: the surge pod of a rolling update lands on the same single dataarm8 node and mounts it too (the per-instance directories and `flock` keep them apart).
- If dataarm8 ever has two nodes, a surge pod on the other node cannot attach the disk and stays Pending; `maxUnavailable: 0` keeps the old pod running, so the rollout stalls safely (alert on Pending > 10 min). PROPOSED follow-up then: required pod affinity to the running st-indexerd.
- Node loss: the Azure disk (LRS, non-zonal) detaches and attaches to the replacement node; the pod reschedules and adopts its predecessor's directory.
- Production manifest: PVC (64 GiB) + mount + `CH_DURABLE_LOG=0`. Staging: PVC (16 GiB) + mount + `CH_DURABLE_LOG=1`: staging ingests the production tee (`ST_INGEST_SOURCE=tee`), so it exercises the log with real write traffic and zero Helius spend.

### 6.9 What the review rounds changed (2026-10-17/18, MEASURED in code)

The local Greptile loop and the hosted review found 30+ real defects before the PR settled; each is fixed with a test where testable. The ones that change behaviour:

| Finding | Fix |
|---|---|
| prefix bytes (flags, seq) outside every CRC (caught by the every-bit-flip test) | header CRC covers prefix bytes 0..20 |
| acks lost on sweep / unordered directory removal could replay finished inserts | oldest-first sweep that stops at a failed delete and keeps pending ACKs; finished directory renamed out of discovery (fsynced) before deletion; adopter ACK file `adopted-acks.log` |
| a failed fold could replay on top of a repair rewrite; folds near the horizon could replay late | adopted folds are never re-sent (repair only); a failed fold is retired durably (copy, ack, fsync) |
| old-lane chunk acked before its fold step / repair intent only in RAM | `AckOnDrop` in `fold_committed_chunk`; repair cells persisted durably before the ack, else the record stays |
| replay bypassed the rollup insert fence; adoption ran after the batch's existence checks | adopted trades replays hold the keyed fence (taint on ambiguity); adoption runs at the top of the trades flush |
| holder versions: a dead writer's counter ran ahead of the boot seed | the holder version counter is raised above an adopted holder record's `ver` before it lands |
| exact card counters missed adopted trades | every adopted trades record re-reads its mints' counters |
| process-wide stop flag could park another writer's inserts | per-writer task-local stop flag |
| leadership-fenced cohort re-derivation would retry past its fence | that inserter stays unlogged |
| quarantine copy failure deleted the original; failed segment sync blocked every later append | copies via temp + rename; originals kept on failure; failed sync removes or skips the file |
| transient schema reads, stalled connections, code-free 4xx | retried, client-side bounded by the remaining budget, classified with the HTTP status |
| boot adoption scans and walks ignored the 120 s budget | the boot deadline bounds every scan and walk (`scan_until` / `walk_until`) |
| holder version seed could trail an orphan's `ver` at boot | a pre-pass raises the holder counter from orphan records before the writer starts |
| adopted trades replay could race a pool-day candle rebuild | the replay runs under `candle_pool::with_replay_withdrawal` for every day in the record; a withdrawal that cannot be taken stops the pass (record kept) |
| a filtered replay reused one `:adopt` token across passes with different row sets (rows could dedup away) | token `<orig>:adopt:<sha256(filtered body)>` |
| replay left cached charts and seeded ATHs stale | `HistoryWriteGuard` held across the replay; on commit `ch_bounds::note_mints_committed_now` and a `write_log_replay` candle revision per mint |
| an unsynced tail in a sealed (non-newest) segment, or a torn adoption-ACK tail, would read as corruption after a crash | sealed segment fsynced before the next opens (poisons on failure); torn ACK tail cut once per process before appending |
| per-process byte budget blind to quarantine and exited writers' directories | `ClickHouseWriteLogVolumeFilling` on kubelet volume stats (>70%) |
| test mock hand-rolled HTTP | `testkit` on `wiremock` |
| pool-day lease released after an ambiguous replay | `send_with_policy` returns (step, ambiguous); only a clean first-attempt commit releases the lease (pure `withdrawal_outcome`, tested) |
| replay commit skipped live commit-arm effects | `note_replayed_trades_committed` mirrors them (ATH stamp, candle revision, cohort proof drop) and lists the ones deliberately not applied; creates/graduations replays re-seed `dev_ratio_state`; creates replays release unanchored-cohort holds |
| WAL "done" must be #3595's fold proof (merged into dev 10-18) | live ticket acked only after `settle_success` proves or the cells are handed off; adopted trades replays run the same proof (lane `write_log_replay`), and hand off when a pass stops after the block may have landed |
| boot pass could wait unboundedly on fold proof / lease | the boot pass stops at the first trades record; the writer's first `adopt_due` replays it |

---

## 7. The design against every failure case

| # | Case | What happens (log ON) | Rows lost | Double-count risk | Memory / disk |
|---|---|---|---|---|---|
| 1 | Insert fails transiently (241, 202, timeout, refused) | same record retried with its token, head-of-line, backoff ≤ 30 s, until ack | 0 | none: same token, window kept (I4) | RAM: the batch the writer already held; disk: the record |
| 2 | Insert fails deterministically (252, schema) | record to quarantine (alert), batch takes today's loss path (healer) | 0 in the log (copy kept), rows re-fetched by healer | as today | bounded |
| 3 | Restart / deploy, ClickHouse healthy | final flush acks normally; anything unacked stays; successor adopts and replays before its first insert | 0 | none: adopted trades filtered (I6), others token/latest-wins | streaming replay |
| 4 | Crash (OOM, SIGKILL) mid-append | torn tail truncated, counted; a torn record was never sent (I1), its rows are re-delivered by the boot band / healer | 0 durable rows; the torn batch is re-fetched | none | |
| 5 | Leadership lost (10-16 case) | old writer stops sending; unacked + final records stay; lock released at exit; new leader adopts | 0 (was 5,224) | none: filtered trades replay + boot-band probe make either arrival order exact | |
| 6 | Overlap cutover (SetCeiling / SetFloor) | each process owns its own directory; the old one drains its log normally; leftovers adopted after its exit | 0 | none (I5, I6) | |
| 7 | Node lost | disk reattaches to the new node, pod adopts the directory | 0 | none | |
| 8 | ClickHouse down for hours | writer holds the head record, retries; sealed batches are on disk; the 100k channel fills and the live hot path drops (counted, healed) as today | channel overflow only (phase 3 removes it) | none | RAM unchanged (channel bound); disk grows ≤ cap |
| 9 | ClickHouse slow | head-of-line + 1 in flight per family; replay rate-limited; batches stay batched (no small-part storm) | 0 | none | bounded |
| 10 | Disk full / ENOSPC / EIO | append refused, counted, alert; caller uses today's path (bounded retries, healer) | as today, counted | as today | log stops growing |
| 11 | Corrupt segment (bad CRC mid-file) | record skipped, counted (`corrupt_skipped`) with table / rows / slot range from the intact header, error log, alert `ClickHouseWriteLogCorrupt`. Its rows sit above the dead writer's durable watermark, so the successor's resume boot band (or the gap healer) re-fetches them from the chain | 0 for trades/transfers within the resume window; small-table rows of that one record are lost, counted | none | |
| 12 | Poison record (always rejected) | as row 2 | | | |
| 13 | Old binary without the flag starts after a log-on binary (rollback) | the old binary ignores the directory; the next log-on start adopts it: filtered trades replay, token replay for the rest, folds to the repair | 0 | none | disk kept until a log-on binary runs (alert on bytes) |
| 14 | Fold proof says "not folded" (TRE-6190 merged) | record stays unacked while it re-drives; handed to repair = done, acked | 0 | none | |

---

## 8. Per-table replay proof (from `evidence/10-durable-writes/01-insert-inventory.md`, writer task = phase 2a)

| Inventory rows | Table(s) | Engine / window (prod) | Class | Why a replay is exact |
|---|---|---|---|---|
| A1, A2 | pulse.trades (+ every MV) | RMT, window 1000; MV targets windowed except the 5 the root-cause branch adds | KeyFiltered (adopted), token (own retries) | adopted: rows already stored are dropped by the boot-band probe shape, only never-landed rows are sent; own retries: same block, same token, head-of-line |
| A12, A13 | pulse.transfers | RMT keyed (mint, slot, signature, event_index), window 1000, cold volume never merges | KeyFiltered | as trades, mint-scoped probe (a cold-volume duplicate would be permanent) |
| A3 | mint_daily fold staging (Null -> mint_daily) | target AMT, window 1000 | FoldWithinHorizon | token inside 600 s; older: cells to `rollup_repair::note_unfolded_cells`; a fold that failed its attempts is quarantined (the caller already handed its cells to the repair) |
| A4-A11, A14-A18, A22-A24, A26-A28 | creates(+provisional), graduations, cohorts, coverage, watermark, wallet_transfers, holder_book_meta, holder_state, holder_snapshots, wallet_links, dex_checked, txs_undecodable, programs_undecoded, trades_unpriced, slot_expected, token_card | ReplacingMergeTree (version or insert order) | Token (content token) | a duplicate collapses on the key; a replay precedes this writer's newer rows of the table (head-of-line) |
| A21 | dex_orders | MergeTree, window 1000 | Token | content token inside the window (today it already dedups identical blocks by hash) |
| A25 | quote_price_log | MergeTree, NO window | Token + boot ALTER adds window 1000 when the log is on | token inside the window |
| A19, A20, A29, A30 | fee_claims, token_boosts (retained buffers), shed_ranges, trade_key_breaks | MergeTree / RMT | NOT LOGGED in phase 2a | pre-log behaviour (2b) |
| B, C, D | outside the writer task | various | NOT LOGGED in phase 2a | phase 2b (`ch_wal::log_rows` + `Ticket::ack` are the API) |

## 9. Composition with the two branches in flight (MEASURED 2026-10-17)

- `fix/rollup-views-no-silent-skip` (root cause, `crate::fold_proof`): adds dedup windows to the five view targets, proves each trades insert folded every view (same-instance probe before/after), re-drives the same block under the same token within `CH_FOLD_REDRIVE_SECS` (≤ 600 s), and hands what it cannot prove to repair. The log's ack for a trades record is placed AFTER that settle step (the writer acks on its final success return), so "done" = CH ack + fold proven or handed off. The log never acks a record the fold proof is still re-driving. Its re-drives are the log's retries (same token, same block).
- `feat/zero-guard-selfheal` (per-mint distrust after ambiguous inserts): unchanged semantics. A record retried by the log is still an ambiguous outcome for its fences (taint, distrust); the log changes WHEN a batch lands, not how its ambiguity is reported.
- Both edit `insert_trades_with_retry` / `insert_old_batch`. To keep merges small, the log integration touches `RetryPolicy` (budget), the call sites' seal point (append) and the success return (ack), not the bodies of those loops.

---

## 10. Phased plan

| Phase | Content | State |
|---|---|---|
| 1 | Research, measurement, design (this file) | DONE 2026-10-17 |
| 2a | `st-chlog` crate (segments, CRC, group commit, rotation, bounds, torn tail, corrupt skip, flock ownership, orphan adoption, streaming reader, RowBinary serializer + splitter, raw HTTP sender, retry policy) and `ch_wal` glue: trades (live + old lane + fold), transfers, every small-table inserter; boot adoption (120 s budget, rest via `adopt_due`); metrics, alerts + promtool tests, PVC + mounts (prod OFF, staging ON), docs, unit tests, ft-1 end to end | BUILT 2026-10-17; st#3597 in prod with the flag OFF (image `ff3b8dc23`, 10-20); follow-up st#3622 in dev 10-20, next promotion; enable = §14 |
| 2b | Outside-writer st-indexerd paths (pool_topology, wt_lane, holder_book, identity_ch, reconcilers' small ledgers) through the same `DurableInsert` API; reprice tool | next PR |
| 3 | Spool mode: when the head record is stuck, the writer keeps sealing batches into the log (deferred success bookkeeping) instead of stalling, so the channel never overflows during a multi-hour outage. MEASURED need (ft-1 run 1): an 8-minute outage at a 25% sample = 25,034 rows that never reached a sealed batch (about 100k at 100%); today and in phase 2a they depend on the gap healer | design next (needs Anand's go) |

---

## 11. Experiments

- E1 (DONE): fsync latency on Premium SSD (§2.3).
- E2 (unit, DONE): torn tail at every byte offset, every single bit flip of a record, truncation at every offset, rotation and prefix deletion, replay order, ack-after-crash, byte-budget refusal, flock exclusion, quarantine copy, RowBinary parity with the `clickhouse` crate, adoption against a mock server, a boot pass interrupted by its budget. **Finding:** the bit-flip test caught prefix bytes (flags, seq, kind) outside every CRC in the first draft: a flipped seq could have turned an acknowledged record into an unacknowledged one (or the reverse). The header CRC now covers the prefix.
- E3 (ft-1 end to end, DONE 2026-10-17, `evidence/10-durable-writes/20-ft1-e2e.md`): production tee at 25% per-mint sample, RPC off (no healer, so only the log acts). Run 1: ClickHouse down 7 min, st-indexerd deleted during the outage (graceful), ClickHouse back. Run 2: same with st-indexerd SIGKILLed during the outage. MEASURED: the held record and the parked final flush survived both, were adopted and replayed at the next boot (9 records in 2 s; 1 record in 43 ms), directories deleted; `appended == acked` afterwards, 0 bytes held. Exactly once: pulse.trades rows = distinct keys over the window and the whole day (197,120); candles_1s, candles_usd_1s, candles_q_1s, pool_candles_1s, mint_daily and trader_pnl_daily recomputed from deduplicated raw with each view's own SELECT match the stored values with ZERO mismatched keys (largest: trader_pnl_daily 44,612 keys, mint_daily 181,456 trades). Memory: 1.3-1.6 GiB, flat through the outage; page cache from the log under 2 MiB; log directory under 300 KiB. Completeness vs production: equal to the normal ft-1 baseline outside the outage; during the outage nothing reached a sealed batch (phase-3 limit below).

---

## 12. Unknowns

- U1: SETTLED 2026-10-20 (MEASURED, Loki, `evidence/10-durable-writes/21-recheck-2026-10-20.md`). Of the 1,420 flush errors on 10-16: **401 (28%) were small-table commits** that dropped their rows uncounted (19 tables; holder_state 37, holder_book_meta 35, cohorts 33, creates / quote_price_log / trades_unpriced / transfers 32 each, ...; all `network error: client error (Connect)` while ClickHouse restarted); 955 (67%) were pool withdrawals with rows retained (no loss); 12 were trades batches lost after retries (the counted 34,217 rows); 18 fee_claims flushes retained. ESTIMATE of the uncounted rows (failed commits x table rate x 5 s cadence, §2.1 rates): ~90k rows, about 80% holder_state (~73k), transfers ~8k, trades_unpriced ~1.9k, quote_price_log ~1.2k. Phase 2a closes every one of these (each small-table commit is logged and retried under its token).
- U2: SETTLED 2026-10-20 (MEASURED, kubectl + Prometheus). Staging has a live feed with zero Helius: `ST_INGEST_SOURCE=tee`, `ST_TEE_SAMPLE_BPS=2500`, `ST_PAID_RPC=off`. The log has run ON there since 10-18: 24 h appended 8,172 = acked 8,172, 1 adopted record replayed at the 10-20 boot, every failure outcome 0, `unacked` max 1, `oldest_unacked` max 4 s, `log_bytes` max 215 KB. Volume is ~3% of production's record rate, so staging proves correctness and steady state, not production fsync load.
- U3: SETTLED within the measurement limits, final number at enable (MEASURED). The production PV is `Premium_LRS` 64 GiB = P6, the same SKU and size as E1 on ft-1 (sync p50 ~4.6 ms, mean 5.3 ms, max 17.6 ms). Staging (Premium_LRS 16 GiB, P3), real log traffic 24 h: fsync p50 4.2 ms, p99 17.0 ms, p99.9 19.9 ms. ESTIMATE at production rates: ~3.2 records/s average, ~20/s peak, group-committed, i.e. 2-10% of a P6's measured 178-229 fsync/s. Confirm on enable with `st_indexer_ch_log_fsync_seconds` (§14 gate: p99 < 50 ms).

---

## 13. Production enable runbook (needs Anand's go)

1. Merge the PR into dev, promote to main as usual (flag OFF; the PVC is created and mounted, nothing writes to it).
2. Check: pod Running with the volume mounted; `st_indexer_ch_log_enabled == 0`; no change in insert latency.
3. Manifest PR: `CH_DURABLE_LOG=1`. On rollout check, within 10 min: `st_indexer_ch_log_records_total{outcome="appended"}` rising, `unacked_records` ≤ ~20, `oldest_unacked_seconds` < 10, `st_indexer_ch_log_bytes` flat (< 2 segments), fsync p99 < 50 ms, st-indexerd working set unchanged (±100 MiB).
4. Next deploy: confirm `replayed` / `replay_filtered` counts at boot and `adopted_dirs` = 1, then 0 bytes after replay.
5. Rollback: `CH_DURABLE_LOG=0` (the directory is kept; the next log-on start adopts it).

---

## 14. Live re-check and production enable checklist (2026-10-20, `evidence/10-durable-writes/21-recheck-2026-10-20.md`)

### 14.1 State (MEASURED)

- Prod st-indexerd `ff3b8dc23` (= main), pod started 06:04Z; `CH_DURABLE_LOG=0`; PVC `st-indexerd-chlog` 64Gi Premium_LRS (P6) mounted, 2.1 MB used (only `lost+found`); `st_indexer_ch_log_enabled` 0; the 12 `ClickHouseWriteLog*` alerts are loaded.
- st#3597 + the dev TRE-7310 WAL fixes are in that image. **st#3622 is not** (merged to dev 06:18Z, 14 min after the roll). Staging (`3af5b505a`) does not have #3622 either.
- 10-17 to 10-20: 0 failed st-indexerd inserts server-side (query_log), 0 rows dropped, 0 flush errors, 0 ClickHouse restarts. The only losses: catch-up rows refused as too old (79, not an insert failure) and the channel events abandoned at each deploy (2 trades + 17-63 other events per deploy, 5 deploys; phase 3).
- 10-16 numbers unchanged against Prometheus: 34,217 trades, 2,827 trades_unpriced, 1,420 flush errors, 17 ClickHouse OOM restarts; Loki adds 401 small-table commits lost uncounted (U1).

### 14.2 Go / no-go for `CH_DURABLE_LOG=1` (§13 step 3)

| # | Precondition | Now | Go? |
|---|---|---|---|
| P1 | st#3597 in the prod image, flag off, PVC mounted | yes (`ff3b8dc23`) | GO |
| P2 | st#3622 in the prod image (boot pass defers trades to the writer; without it an adopted trades record can wait on the fold proof / pool lease inside the 120 s boot pass) | NO: in dev only | **NO-GO until the next dev -> main promotion** (UPDATE 10-20 ~11:15Z: prod `a9494336b` since 09:28Z contains #3622: GO) |
| P3 | Staging has run the #3622 code with the log on for >= 24 h, 0 failure outcomes, and one restart adopted cleanly | staging runs the pre-#3622 code: 24 h clean, 1 replay | wait for the staging roll of dev (UPDATE 10-20 ~11:15Z: staging `eabf8b3ed` has #3622 since 09:49Z; ~1.5 h on it, 4,946 appended = acked, 1 replay, every failure outcome 0; 24 h across 6 staging pods: 111,495 appended = acked, fsync p99 17 ms, oldest unacked max 4 s) |
| P4 | Alerts loaded | 12 rules loaded | GO |
| P5 | Disk class and fsync budget | P6, E1 + staging p99 17 ms | GO |
| P6 | Memory headroom (limit 20 GiB) | now 14.3 GiB, 7-day max 19.31 GiB (10-16 pod); log adds < 2 MiB page cache (E3) | GO |
| P7 | ClickHouse healthy at the moment of the flip | 0 restarts since 10-17, uptime 83 h | GO (re-check on the day) |
| P8 | No other st-indexerd change in the same roll | the flip is a manifest-only PR | rule for the day |

### 14.3 What to watch

First 10 minutes after the flip (each must hold, else roll back):

| Signal | Expected |
|---|---|
| `st_indexer_ch_log_enabled` | 1 |
| `st_indexer_ch_log_records_total{outcome="appended"}` | rising ~3 records/s |
| `acked` | tracks `appended` (difference = `unacked_records` <= ~20) |
| `st_indexer_ch_log_oldest_unacked_seconds` | < 10 s (trades records stay up to ~1-2 s for insert + fold proof) |
| `st_indexer_ch_log_bytes` | flat, under 2 segments (< 128 MiB; idle near 0) |
| fsync p99 | < 50 ms |
| every `quarantined_*`, `refused_*`, `corrupt_skipped`, `torn_tail`, `poisoned`, `open_failed` | 0 |
| insert latency p50/p99 trades | within today's 522 / 1,210 ms (+ ~5 ms fsync) |
| st-indexerd working set | unchanged +-100 MiB vs the hour before |
| `st_indexer_ch_rows_total` committed per table | unchanged rates; dropped 0 |

After the next deploy (the first handover with the log on): old pod logs "parked" counts if any; new pod `replayed` / `replay_filtered` / `replay_skipped_present` match the parked records; `foreign_live_dirs` back to 0 after the old pod exits; `log_bytes` 0 after replay; no `ClickHouseWriteLogForeignLive` / `ReplayStalled`; trades rows = distinct keys over the handover window (bounded read, EXPLAIN ESTIMATE first); zero-guard and fold-proof alerts quiet.

24 h and 7 days: `appended == acked` + `replayed` at quiet points, 0 quarantine, fsync p99 stable, memory 7-day max not above the pre-enable 7-day max.

### 14.4 Rollback

Manifest `CH_DURABLE_LOG=0` (one-line PR, Anand's hand step). The directory stays on the PVC; the old path takes over at once; the next log-on start adopts what is left (§7 row 13). Unacked records left on disk with the flag off are visible in `ClickHouseWriteLogVolumeFilling` (kubelet stats). No ClickHouse change to undo (the `quote_price_log` window ALTER only adds a dedup window).

### 14.5 Phase 2b and phase 3: what is left, with sizes

- **Phase 2b (outside-writer st-indexerd paths, client payload).** ~20 paths in inventory section B (B1, B2, B5-B14, B15a, B22 ledger, B23, B25, B27-B30). Volume: pools ~60 rows/s (0.9 GB/day), holder_book ~11 rows/s (0.1 GB/day), the rest < 1 row/s each. MEASURED 10-16 failures on these: 202 refusals on token_completeness (12), holder_book (3), pools (1), ingest_breaks (1), wt.token_identity (1); most of these paths re-derive on their next pass (SAFE re-derivable), the UNSAFE appends are holder_book (partial snapshot), ingest_pins, trade_key_breaks, venue_reconciler_price_events. Server-side INSERT SELECT paths (B4, B15b-B21, B24, B26, B31-B33) stay unlogged by design. ESTIMATE: one PR of the same size class as the small-table `LoggedInserter` work (API exists: `ch_wal::log_rows` + `Ticket::ack`). Order: AFTER the 2a enable has a clean week, because it only adds sites to a mechanism the enable proves.
- **Phase 3 (spool mode).** Closes the two losses 2a leaves: channel overflow during a ClickHouse outage (ft-1: 25,034 rows in 8 min at a 25% sample, ~100k at 100%, ESTIMATE) and channel events abandoned at each deploy (2 trades + 17-63 other events per deploy, MEASURED 10-17..10-20). Not seen in production since 10-16 (channel fill max 0.093). Needs a design pass (deferred success bookkeeping while the head record is stuck) and Anand's go. Order: after 2a is on and 2b is in, since spool mode writes every sealed batch through the same log.

## 2026-10-20: switch-on PR

Anand: "switch on, open PR to dev". PR **st#3689** sets `CH_DURABLE_LOG=1` in the prod manifest (staging already 1). PVC `st-indexerd-chlog` 64Gi Bound and mounted in prod (MEASURED). Not re-tested on ft-1 after #3622 / TRE-7310 (owner chose to proceed). Post-deploy checks: runbook step 2 in docs/architecture/st-chlog.md.

### 14.6 Enable PR st#3689 (2026-10-20, opened by another session as k8-stack, head `f0d5fa34e`, into dev)

Manifest `CH_DURABLE_LOG` "0" -> "1" in `k8s/frankfurt/apps/st-indexerd.yaml` plus `docs/architecture/st-chlog.md`; body says owner decision (Anand, 2026-10-20). Review (MEASURED, gh/kubectl/Prometheus ~11:15Z): diff correct and minimal; P2 now met; staging soak on #3622 code ~1.5 h (not 24 h); goes live only with the next dev -> main promotion, which today also carries 6 st-indexer files of cohort/holder work (TRE-6288), so the flip will not be alone in its roll (P8). Nits: manifest comment still says "Issue 9 (Linear pending)" (should be issue 10, TRE-7388); title cites TRE-6190 not TRE-7388. Checks at review time: Greptile review in progress (gate red until it finishes), `kubectl diff` red (cluster drift, as on other PRs), promtool running.

## 15. Build of the remaining parts (Anand 2026-10-20: "lets build this remaining part end to end and it should be turned on with no flag production lets go")

| Step | Content | Branch / worktree | State |
|---|---|---|---|
| S1 | Phase 2b: every client-payload insert outside the writer task through the log; no new flag | `feat/chlog-outside-writer`; follow-up `fix/chlog-2b-followup` (`.wt/p2b-fu`) | st#3698 MERGED dev 2026-10-21 10:36Z (`dcfb46502`) before tests/Greptile finished. Hosted Greptile on `122f2115b`: 1 valid finding (thread 4335674168: the adoption gate ignored a log still locked by a live predecessor, so a successor could send ordered `axiom_users` / append-only rows before that log replayed). Test suite never completed on any commit with #3698's final code (dev run cancelled). Follow-up PR st#3756 (head `4a006e763`) fixes it: ORDERED_WRITER marker in a log dir; gate waits only on live marked dirs (2nd Greptile P1: age order != leadership order, idle standby would block); bounded because a stepped-down leader hard-exits (leader.rs:511); its CI is the first full test run of #3698's code. #3756 MERGED dev 2026-10-21 14:06Z by k8-stack (merge `ee120425b`, head `4ab945cc5`) with that run RED (MEASURED, run 39596138381): 3 test failures. (a) `a_held_writer_accepts_nothing` and `a_stopping_writer_takes_every_queued_event_before_its_final_flush` overflow the 2 MiB test-thread stack in the debug test build; fixed test-only by st#3769 (shri-prakhar, merged dev 14:28Z, runs them on a 32 MiB thread; no production code change). Release build and spawned tasks are not exercised by these tests: S4 staging run is the production-shaped check (INFERRED). (b) `st-chlog recover::tests::should_remove_deletes_the_directory` (test from 10-17, logic unchanged by #3756): ran 1.79 s, the closed log still held its LOCK after the 30 ms sleep, so find_orphans skipped it; a timing flake, and skipping a still-locked dir is the correct behaviour (INFERRED). Greptile 5/5 gate was also red (1 unresolved thread). Full st-chlog + st-indexer run on dev `25fe04c17` started 2026-10-21 (task-ci topic `chlog-dev`). DO NOT promote dev to main until that run is green |
| S2 | Phase 3: spool mode (writer keeps sealing into the log while the head record is stuck; deferred success bookkeeping; shutdown drains the channel into the log); ft-1 outage + SIGKILL + deploy-roll tests | `feat/chlog-spool`, `st-wt-durable-writes/.wt/p3` | PR st#3702 MERGED into dev by Anand (10-21); was head `eb57bbed7` (includes dev `b06a589ae`), all CI green except known cluster-drift `kubectl diff`, Greptile 5/5 gate pass, 0 open threads (MEASURED 10-21). Unit-tested only; e2e in S4. Design: relay between producer channel and writer (4,096 feed); spools `WriterEvent`s to fsynced `EventSpool` records when the writer stalls 2 s or channel 10% full; writer unchanged; `PersistFrontier::spool_floor`; shutdown drains channel; new alert `ClickHouseWriteLogSpooling`. Rollback to pre-phase-3 image only when `st_indexer_ch_log_spool_records == 0` (else records counted corrupt_skipped). Staging procedure: scratchpad `staging-procedure.md` (copy into evidence at S4) |
| S3 | Remove `CH_DURABLE_LOG`: log always on in the daemon (`LogSettings::daemon()`, defaults dir `/var/lib/st-indexerd/chlog`, 48 GiB); obsolete env ignored with WARN; bins/tests no log by construction; open failure keeps running unlogged + critical OpenFailed (decision: refusing to start would stop ingest and lose more); new critical alert `ClickHouseWriteLogOff` (leader 10 min with log never open, not OpenFailed; labels verified joinable on prod 10-21); rollback to a pre-S3 image needs `CH_DURABLE_LOG=1` re-added | `feat/chlog-always-on`, `.wt/s3` | st#3758 MERGED dev 2026-10-21 14:05Z; in prod image `515ee6e1d` (10-23 08:16Z), log on with no flag (MEASURED: enabled 1, no `CH_DURABLE_LOG` env) |
| S4 | End to end on STAGING: dev now holds 2a + 2b + 3, so staging runs dev (`dcfb46502` or later) with the log on; tests per scratchpad staging-procedure.md: ClickHouse outage 9 min, SIGKILL during it, deploy roll; exactly-once proof, completeness vs prod (25% tee), memory | needs staging on `dcfb46502`+ | NOT RUN: 2026-10-23 the auto-mode classifier denied stopping staging ClickHouse; needs Anand's explicit go. Production has since covered the deploy-roll case (5 handovers, 0 abandoned, 0 duplicate trades; see S5); the ClickHouse-outage and SIGKILL-during-outage cases are unit-tested only |
| S5 | Close-out: production status in st-chlog.md, st-chlog lock-timing test flake fixed; branches, worktrees and task-ci topics deleted | `chore/chlog-close` (`.wt/s3`) | DONE: st#3859 merged 2026-10-23 13:01Z (`22ea8b761`); verified 10-24 on dev, main, prod image `b0aa816e5`, staging image `bd4ef8c51`; branch + worktree deleted. MEASURED prod 10-21 14:00Z..10-23 12:30Z: appended 547,963, acked 538,776, difference = `wt.token_identity` quarantines before #3827 (9,192), all other tables 0 refused/corrupt/torn; 5 handovers drained=0 queued=0; trades 08:00-08:40Z 10-23: 387,177 rows = 387,177 keys, no per-minute dip; log bytes 0, spool 0, fsync p99 18 ms, mem 7-day max 19.3 GiB |

Order to production (Anand's hand steps): #3689 enable (MERGED dev 10-20 11:04Z, k8-stack) -> S1 and S2 merges -> S3 merge -> promotion. Each step = one PR to dev; none merged by us.

## 10-22 production check: everything live, one defect found and fixed (PR st#3827)

- **Live (MEASURED 10-22):** #3597, #3622, #3689, #3698, #3702, #3756, #3758 and #3769 are all in the production image `689fc5e17` (promotion #3792). The log volume is mounted and 2 % full. #3694 (TRE-6190 lane check) is live too.
- **Defect (MEASURED):** every `wt.token_identity` insert through the log has failed since 10-21 14:25Z, the #3698 deploy:
  - error `ATTEMPT_TO_READ_AFTER_EOF`;
  - 5,615 failed inserts in `query_log` against 2 successes;
  - 4,627 batches quarantined.
- **Other tables (MEASURED):** 50 other logged tables, 0 errors. The one logged writer that hasn't written yet, `pulse.creator_launch_history`, matches the live schema.
- **Cause:** the logged row sends `supply_raw` as `u128`, per the repo DDL 0050. Production's table predates 0050, which refuses a non-empty table, so the live column is `UInt64` and the key is `ORDER BY mint`.
- **Effect:** DAS identity answers are not cached, so DAS is asked again. No displayed data is wrong.
- **Fix, st#3827:** read the live type once and send a `UInt128` or `UInt64` row; anything else goes as a JSON insert. Pre-push Greptile 5/5. Awaiting CI and merge.
- **Lesson:** `assert_logged_columns` checks the repo DDL, not the live table. Production `wt` has not converged with the repo DDL (0050 was never applied).
