# Wallet tracker audit 07: concurrency and worker behaviour

How many workers there are, how wallets are assigned, where the same wallet is processed twice, and what happens under load.

The brief's section 9 was cut off after "Backpressure". This document covers the items that were listed: worker count, scheduling, wallet assignment, duplicate scheduling, concurrent processing of one wallet, query concurrency, retries, queue backlogs, worker crashes, processing time per wallet, hot-wallet behaviour and backpressure.

Labels: **MEASURED** (production; counters from Prometheus over 2026-11-17 to 11-22, `evidence/prometheus_counters.md`), **CODE** (commit `7541a10fc9`, traced by a helper agent; file and line in `evidence/architecture-and-workers-code-trace.md`), **VERIFIED**, **INFERRED**.

---

## 1. The answer in short

1. **Five pods, about 30 background loops.** One writer, two walkers, two API pods. Limits are set per pod, not for the fleet.
2. **Nothing assigns a wallet to a worker.** History jobs are safe: one active job per wallet, claimed with a database lock. Rebuilds and warm-ups are not: two pods can do the same wallet at the same time.
3. **One finished job fans out to up to four full reads of the wallet.** The walker that finished it rebuilds, the other walker may rebuild it too after a sweep, and both API pods warm a fold.
4. **Gap fills drive the walker.** 99,513 gap-fill jobs finished in 6 days, 93% of all jobs. Each one queues a rebuild.
5. **The rebuild queue overflows constantly.** 89,627 rebuild requests were dropped at a full queue of 1,024, against 27,094 rebuilds that succeeded.
6. **Almost all progress state is in memory and lost on restart.** Production restarted the tracker 10 times in 5 days through deploys.
7. **The tracker rarely hits ClickHouse's limits.** Its own limiters keep it under them. The cost is not rejected queries. It is queries that run and are wasted.
8. **A wallet that trades thousands of times an hour is cheap to ingest and expensive to summarise.** Inserts are batched once a second. The summary path is what cannot keep up.

---

## 2. Worker count and task model

CODE for limits, MEASURED for use.

| Role | Pods | Concurrent units per pod | Limit toward ClickHouse per pod | Peak queries seen at once |
|---|---:|---|---|---:|
| Writer | 1 | 1 pipeline loop; 1 insert task; 1 events task; 2 seeds at a time; 4 summary writers; up to 64 large-wallet runs per 30 s tick | 8 permits; server limit 11 | 8 |
| Walker | 2 | 2 job workers, each with 4 provider lanes; 2 rebuild folds; request drain one at a time | Governor level 1 or 2, plus 2 small-read permits; server limit 10 for both pods together | 9 |
| API | 2 | Request-driven; one fold per wallet per pod; 2 warm-ups | 12 permits; server limit 56 | 27 |

Thread counts follow the CPU limits (INFERRED): writer 2, walker 1, API 1.

The pods themselves are nearly idle on CPU (0.07, 0.22 and 0.007 cores on average). The walker's memory peaked at 1.67 GiB of 2 GiB, the API's at 2.91 of 4 GiB, the writer's at 2.12 of 3 GiB.

---

## 3. How wallets are scheduled

There is no central scheduler. Wallets are picked by events and by independent loops (CODE).

| Loop | Runs in | Every | Batch | Order | What it starts |
|---|---|---|---|---|---|
| Per-trade path | writer | each confirmed trade | 1 | arrival | Advance, seed, catch-up or invalidate |
| Large-wallet tick | writer | 30 s | 64 runs, 8 count checks | oldest first | Catch-up; count check every 15 minutes per wallet |
| Whole-wallet check | writer | 5 min | 1 wallet | any in-memory wallet | A full read to compare with the in-memory state |
| Arm intake | each walker | 30 s | 500 checks | new wallets first | History jobs |
| KOL feeder | each walker | 60 s | 500 jobs | file order; each wallet every 6 hours | History jobs |
| Follow-up | each walker | 60 s | 20 jobs | most recently visited | History jobs |
| Gap reconciler | each walker | 60 s | 50 jobs | by back-off due time | Gap-fill jobs |
| Re-parse sweep | each walker | 30 s busy, 600 s idle | 2 in flight | most recently visited | Re-parse jobs |
| Rebuild lane | each walker | each finished job | queue 1,024, 2 at a time | first in, first out | A full pass over the wallet |
| Rebuild sweep | each walker | at start; then after a queue overflow, at most every 5 min | pages of 256 over 24 hours | newest finished job first | Rebuilds |
| Request drain | each walker | 30 s | 4 | by due time | Rebuilds asked for by the writer or the API |
| Card seed sweep | each walker | 30 s tick, one pass per 15 min | 256 wallets per read, 4 asks | armed wallets in pages | Rebuild requests for wallets with no summary |
| Fold warm-up | each API pod | each "job done" notification | 2 | arrival | A fold |
| Cold read ask | each API pod | a read with no usable summary | once per wallet per 10 min | | A rebuild request |

**Timed ClickHouse reads by design** (CODE), against what ran (MEASURED):

| Loop | Statement | Designed rate | Measured per day |
|---|---|---|---:|
| Governor probe | `governor_probe` | every 5 s per walker pod: 34,560 | 33,411 |
| Epoch watch | `epoch_check` | every 10 s: 8,640 | 8,637 |
| Intake, KOL feeder, follow-up, coverage | `armed_set` | up to 11,520 from the walkers | 6,078 |
| Gap reconciler | `gap_log_after` | every 60 s per pod: 2,880 | 2,396 |
| Size guard | `size_guard_parts`, `size_guard_disks` | every 300 s per pod: 576 | 578 each |

The timed loops behave as designed and are small. Together they are under 20 GB a day. The volume is in the event-driven paths.

---

## 4. Wallet assignment, and where one wallet is processed twice

### 4.1 What protects a wallet (CODE)

| Mechanism | What it guarantees |
|---|---|
| A unique index: one active job per wallet | Never two history, gap-fill or re-parse jobs for one wallet, across all pods |
| `FOR UPDATE SKIP LOCKED` on the job claim | Two workers never take the same job |
| The same lock with a 30-minute lease on durable rebuild requests | Two walker pods never serve the same durable request at once |
| A Postgres advisory lock | Two API pods do not both warm one wallet, for background triggers only |
| A writer epoch in ClickHouse, checked every 10 s | Never two writers |
| One fold in flight per wallet per process | No duplicate fold inside one pod |
| Version numbers and fence rows on summaries | The newer summary wins; a racing one is refused |

### 4.2 What does not (CODE)

| # | Case | Result |
|---:|---|---|
| 1 | Two walker pods rebuild the same wallet. The rebuild lane after a job, the sweep at start and the sweep after an overflow are per pod, with no claim across pods | Two full passes. The two summaries can collide, and the read then refuses that head |
| 2 | Inside one walker, the rebuild lane and the request drain are separate entry points. The large-wallet lineage build has no "one in flight" rule | Two full passes of a large wallet |
| 3 | The API folds while the walker rebuilds. The API's warm-up listener is on by default | An extra full pass. The API cannot store its result |
| 4 | Both API pods warm the same wallet when a person asked for the walk. A retry after "fold pending" can reach the other pod | Two folds, two caches |
| 5 | A slow pod's job is requeued as stale after 300 s and claimed by the other pod | Both write the same pages |
| 6 | One finished job triggers both a rebuild in the walker and a notification to every API pod | Up to three passes from one event |
| 7 | The writer's live rows and the walker's history rows for the same range | Both written; the version decides |
| 8 | A re-parse and live writes | No lock. A page that finds a newer parser's rows stops the run |

### 4.3 What production shows

MEASURED on 2026-11-22 for the page read (`04` section 7): 27% of distinct page statements ran 2 to 6 or more times that day, hours apart. 99.5% of the calls were the walker. So the dominant repeat is the walker passing over the same wallet several times a day, not the API.

The code trace offers six candidate triggers and could not rank them. The counters narrow it:

| Candidate | Supporting count, 6 days |
|---|---:|
| A rebuild after every finished gap-fill job | 99,513 gap-fill jobs |
| A rebuild retried because its USD was not final | 37,445 withheld |
| A lineage build that ends as "rebuild needed", after which the same rebuild folds again | 3,852 |
| A failed rebuild retried once | 538 errors |
| Sweeps re-queuing wallets after an overflow or a restart | 89,627 overflows; 10 deploys in 5 days |

Gap fills and withheld rebuilds are the two large numbers.

---

## 5. Cursors and what survives a restart

CODE.

| State | Where it is kept | Survives a restart? |
|---|---|---|
| Stream position per lane | ClickHouse `watermarks`, written at most once a second | Yes. Resumes 64 slots earlier |
| Armed wallets | ClickHouse `armed_log`; shared Postgres | Yes |
| History progress | Postgres `coverage_span`, every 10 pages | Yes. Up to 10 pages are fetched again |
| Job state | Postgres `walk_job` | Yes. Stale jobs requeue after 300 s |
| Re-parse progress | Postgres, every 20 pages | Yes, unless a newer span makes the checkpoint stale. Then it starts again from the beginning |
| Durable rebuild requests | Postgres | Yes |
| Stored summary head | ClickHouse `wallet_card` | Yes |
| **In-memory wallet state** | writer memory | **No** |
| **Large-wallet book** | writer memory | **No** |
| **Rebuild queue and its back-offs** | each walker's memory | **No** |
| **Gap reconciler's position in `gap_log`** | each walker's memory | **No.** After a restart it re-reads the whole log from the start, up to 100,000 rows per minute |
| **Intake recheck times, card seed back-offs** | each walker's memory | **No.** Every armed wallet is checked again |
| **Fold cache** | each API pod's memory | **No** |
| **Signature guard, 48 hours** | writer memory | **No** |

**Is there a cursor that says "this summary reflects the ledger up to X"?** Yes: the summary head stores the height, index and signature it was folded to, and its transaction count. It is exact for what was applied. It is not trusted when the fold version changed, when it is marked stale, when a newer or foreign row sits above it, when its USD is not final, or when the count below it no longer matches the ledger.

**MEASURED:** production deployed 10 times between 2026-11-19 and 11-23, about twice a day. Each deploy empties every "No" row above. The writer is replaced, not rolled, so there is a gap with no stream consumer and the in-memory state starts empty.

---

## 6. Retries

CODE.

| Retry | Policy | Full re-read of the wallet? |
|---|---|---|
| Insert batch | Same rows, 250 ms doubling to 30 s | No |
| Provider request | 3 times, 500 ms doubling | No |
| Walk past its 240 s deadline | Requeued, resumes from spans | No |
| Gap fill | 60 s doubling to 6 h; 10 attempts, then daily | Its own range only. Then a rebuild |
| Re-parse | Requeued up to 4 runs; the sweep waits 6 hours | Yes when its checkpoint is stale |
| Rebuild, failed | Once more | **Yes** |
| Rebuild, USD not final | 30, 60, 120 s | **Yes, each time** |
| Durable rebuild request | 1 min doubling to 1 h; parked 24 h after 3 over-memory refusals | **Yes** |
| In-memory seed | Not for 60 s after a failure; 1 hour after eviction | **Yes** |
| Large-wallet run | 3 tries when the head moves; read errors back off to 300 s | No |
| API to ClickHouse | None | No |
| `st-api` to the tracker | None on reads | No |

**MEASURED consequence:** 37,445 rebuilds in 6 days finished and were withheld because a USD rate was not final. Each is retried up to three times within about 3.5 minutes. A rate takes time to settle. The retry delays are shorter than that (INFERRED from the counts: 37,445 withheld against 27,094 stored).

---

## 7. Queue backlogs and backpressure

| Condition | What the code does (CODE) | What production shows (MEASURED, 6 days) |
|---|---|---|
| Job queue grows | Jobs wait in Postgres, ordered by priority | Up to 10,451 queued and 141 running at the highest point |
| Daily provider budget reached | Jobs wait until the next UTC day | Up to 120 waiting |
| Rebuild queue full (1,024) | The request is dropped and counted; a sweep re-queues later | **89,627 dropped** |
| Summary write queue full (4 x 4,096) | The write is dropped, an invalidation is owed | Not separated in the counters |
| In-memory state over its budget | Least recently used wallets are evicted, and not re-seeded for 1 hour | The budget holds 31 wallets |
| No memory for a fold | Refused for 10 minutes; parked 24 hours after 3 refusals | 1,262 lineage builds had no room; 2,443 rebuilds refused |
| ClickHouse slow | The writer resends; at 200,000 buffered rows it stops and both lanes close | 2 stream reconnects in 3.3 hours on the new build |
| The tracker's own query limit reached | The caller waits, then fails | 2,215 walker queries and 43 API queries refused by the tracker's limiter |
| ClickHouse's per-user limit reached | A retryable error | 0 in the query log |
| Server load high | The governor lowers the walker to one query at a time, or pauses it | Governor at level 2 on both pods at the time of reading |

The oldest durable rebuild request was about 10.7 days old when read (INFERRED from a gauge summed over two pods).

**Reading this:** backpressure exists at every stage, and most of it works by dropping work and redoing it later. A dropped rebuild is not lost. It is rediscovered by a sweep, which reads again.

---

## 8. Crashes and restarts

| Role | Restarts in 7 days (MEASURED) | What a restart triggers (CODE) |
|---|---:|---|
| Writer | 1 unplanned, plus about 10 deploys | Epoch claim, cursors and armed set read, stream resume. Then every wallet that trades is seeded again from its whole ledger, 2 at a time |
| Walker | 0 unplanned, plus about 10 deploys | Each pod: a rebuild sweep over jobs finished in the last 24 hours; a re-read of all of `gap_log`; a first intake over every armed wallet; a first card seed pass; the first re-parse pass after 60 s |
| API | 3 unplanned across two pods, plus about 10 deploys | Rate book reload. Every first read folds cold. Notifications sent while it was down are lost |

No out-of-memory kill was seen in the 7 days. Memory peaks were within limits.

---

## 9. Processing time per wallet

| Measure | Value | Basis |
|---|---|---|
| Average rebuild | 15.3 s | MEASURED |
| A page read | 167 ms median, 1.3 s at p95 | MEASURED |
| A re-parse page of 1,000 rows | 363 ms median, 3.2 s at p95, 12 s at p99 | MEASURED |
| A wallet with 34 million archived rows, re-parsed | 34,340 pages in about 20 hours on 2026-11-22 | MEASURED |
| Fold deadline for a user request | 1.8 s, then "pending" | CODE |
| Walk run deadline | 240 s | CODE |
| Rebuild request deadline | 20 minutes, lease 30 minutes | CODE |

The tracker exports about 246 metrics, including durations for walks, rebuilds, folds and each ClickHouse statement. Queue age exists for durable rebuild requests and open gaps. It does not exist for the job queue: depth is exported, time in queue is not.

---

## 10. Hot wallets

A wallet that trades thousands of times an hour, such as a bot (CODE).

| Stage | Cost |
|---|---|
| Stream and parse | Per transaction, in memory |
| Insert | Batched: at most one ledger insert a second, whatever the rate |
| Archive | One raw row per transaction, 4.6 KB |
| Per-trade summary | One event per confirmed trade, through a queue of 4,096. If full, the event is dropped |
| Summary writes | Consecutive advances of one wallet are merged, up to 64 per turn |
| Above 196,607 stored rows | The wallet moves to large-wallet mode. At most 1,024 wallets can be in it |
| Each trade in large-wallet mode | A head read, a count, a tail read of at most 4,096 rows, up to 256 position rows, one write |
| A late trade, a tail above 4,096 rows, or a failed count check | A full rebuild by the walker |

MEASURED: 697 wallets are above the 196,607-row line. 87 are above one million rows. Ten wallets hold 57.9% of all ledger rows. In 6 days the large-wallet path ran 15.2 million times (11.8 million of them merged into a run already in flight), found no lineage 3.39 million times, and advanced 122 times.

So ingestion scales with trade rate at almost no cost per trade. The summary for these wallets does not currently advance at all.

---

## 11. Findings

| # | Finding | Kind | Evidence |
|---:|---|---|---|
| 1 | No wallet-level assignment for rebuilds and warm-ups; two pods can process one wallet | Architecture | CODE, section 4.2 |
| 2 | One finished job can cause up to three or four full reads of the wallet | Architecture | CODE |
| 3 | 99,513 gap-fill jobs in 6 days each queue a rebuild | Application | MEASURED |
| 4 | The rebuild queue drops 3.3 requests for each rebuild that succeeds | Capacity, application | MEASURED |
| 5 | 37,445 rebuilds completed and were withheld; the retry delay is shorter than the time a rate needs to settle | Application | MEASURED; INFERRED cause |
| 6 | Progress state for rebuilds, gap reconciliation, intake and in-memory summaries is lost on every deploy, about twice a day | Architecture | CODE and MEASURED |
| 7 | Limits are per pod. Adding a pod adds load without adding coordination | Architecture | CODE |
| 8 | The in-memory summary state holds 31 of 10,771 wallets | Capacity | MEASURED |
| 9 | Large wallets: 3.39 million catch-ups with no lineage against 20 lineages written | Application | MEASURED |
| 10 | Backpressure works by dropping and rediscovering, which re-reads | Architecture | CODE and MEASURED |

---

## 12. Not determined

| Gap | Note |
|---|---|
| The rest of the brief's section 9 | The text was cut off after "Backpressure" |
| Which trigger causes most repeat passes | Counters give outcomes, not triggers |
| Unplanned restart causes | Three API restarts and one writer restart in 7 days; reasons not retrieved |
| Whether the Postgres job queue is itself a bottleneck | Postgres was not queried |
| Time a job spends queued | Not exported as a metric |
| How many wallets are in large-wallet mode right now | Not exported |
