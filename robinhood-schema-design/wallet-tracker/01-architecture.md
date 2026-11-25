# Wallet tracker audit 01: the architecture, end to end

How a transaction becomes a wallet summary on a screen, traced through the code. Description only.

Labels: **CODE** (commit `7541a10fc9`, traced by a helper agent; file and line for every statement are in `evidence/architecture-and-workers-code-trace.md`), **VERIFIED** (source I read myself), **MEASURED** (production), **INFERRED**.

Short paths used below: `S/` is `crates/st-wallet-tracker/src/service/`.

---

## 1. The system in one page

- **One program, three roles.** `st-wallet-tracker` runs as a writer (1 pod), a walker (2 pods) and an API (2 pods). The role is chosen by `WT_ROLE`.
- **Two ways data comes in.** A live stream of transactions for the wallets being watched, and a history loader that fetches a wallet's past from a paid provider.
- **Three kinds of storage.** ClickHouse holds the ledger, the raw archive and the wallet summaries. Its own Postgres holds the job queue, coverage records and rebuild requests. Redis carries control messages, prices and a few short-lived keys.
- **One core idea.** A wallet's profit and loss depends on the order of its trades, so it is computed by a "fold" over the wallet's whole ledger. Everything expensive in this system is a fold, or a guard around one.

**The pods (MEASURED on 2026-11-23):**

| Role | Pods | CPU limit | Memory limit | Peak memory, 7 days | Average CPU, 7 days | Restarts, 7 days |
|---|---:|---:|---:|---:|---:|---:|
| Writer | 1 | 2 | 3 GiB | 2.12 GiB | 0.07 cores | 1 |
| API | 2 | 1 | 4 GiB | 2.91 GiB | 0.007 cores | 3 across two pods |
| Walker | 2 | 1 | 2 GiB | 1.67 GiB | 0.22 cores | 0 |
| ClickHouse (shared with everything else) | 1 | 4 | 24 GiB | at the limit | 1.91 cores | 0 |

The tracker's own pods use almost no CPU. The work is done inside ClickHouse.

---

## 2. Data flow

From the helper agent's trace, checked against the measurements.

```
                     st-api (2 pods)                         st-copytrade        other services
   user ------------> add tracker / import                    copy_targets        privy_wallets, bot_wallets
   user paste/scan --> prewarm                                     |                    |
                         |      | INSERT tracked_wallets           |                    |
                         |      +--> shared Postgres <-------------+--------------------+
                         |  PUBLISH wallets:control {add}                   | (read-only, every 30 s)
                         |         |                                        |
                         |         v                                        v
                         |  +----------------------- WRITER (1 pod) --------------------------------+
                         |  | membership: control message + Postgres read -> debounce 2 s           |
                         |  |   -> subscribe request (full replace) -> armed_log rows               |
                         |  | live stream, lanes W1 (tracked) and W2 (own and bot wallets)          |
                         |  |   frames -> prune -> parse (PARSER 13) -> wait until CONFIRMED        |
                         |  |   -> batch (1 s or 10,000 rows) -> one insert task                    |
                         |  | events task: in-memory state, per-trade summary update, checks        |
                         |  |   -> summary writes (4 queues of 4,096)                               |
                         |  |   -> rebuild requests -> Postgres                                     |
                         |  +----+----------------------+-------------------------+-----------------+
                         |       |                      |                         |
                         |       v                      v                         v
                         |  ClickHouse wallet_tracker   Redis                   Postgres (own)
                         |  wallet_tx legs raw_tx       prices, control,        walk_job, coverage_span,
                         |  wallet_card pos_state ...   registry:snapshot       wallet_rebuild_request ...
                         |       ^   ^   ^                                        |
                         |       |   |   |                                        | claim: SKIP LOCKED
                         |       |   |   |                                        v
                         |       |   |   |        +--------------------- WALKER (2 pods) ------------------+
                         |       |   |   +--------| history pages from the provider -> raw_tx, ledger       |
                         |       |   +------------| re-parse from raw_tx (no provider cost)                 |
                         |       +----------------| rebuild: paged fold or checkpoint lineage -> summaries  |
                         |                        | loops: intake 30 s, heal 60 s, KOL 60 s, follow-up 60 s,|
                         |                        |        re-parse sweep 30 s, card seed 30 s, drain 30 s  |
                         |                        +----------------------------+----------------------------+
                         |                                                     | job done -> notify
                         |                                                     v
                         |  +------------------------- API (2 pods) -------------------------------+
                         +->| /v1/wallets/{a}/pnl, positions, calendar, activity, coverage ...     |
   user <- scan card <-- st-api cache (Redis 45 s / 300 s) <-- 2.5 s -- stored summary (ClickHouse)|
                            | else fold cache (256 MB per pod) or a paged fold                     |
                            | prices: Redis registry:snapshot -> ClickHouse candles -> Jupiter     |
                            +----------------------------------------------------------------------+
```

---

## 3. The thirteen lifecycle questions

### 3.1 Where wallet tracking begins, and how wallets are registered (CODE)

A wallet is tracked in two separate senses: it is **armed** on the live stream, and it is **walked** for history.

| Trigger | Who handles it | What is written | Effect |
|---|---|---|---|
| A user adds a tracker | `st-api` | A row in shared Postgres `tracked_wallets`; a Redis message on `wallets:control` | The writer arms the wallet |
| The same add | `st-api`, in the background | A prewarm call to the tracker, which queues a history job in the tracker's Postgres | The walker loads history |
| Bulk import (up to 500 per user) | `st-api` | Same, once per wallet | Same |
| A copy-trade leader | `st-copytrade` | A row in `copy_targets`; a control message | Armed on lane W1 |
| The platform's own and bot wallets | other services | Rows in `privy_wallets` and `bot_wallets` | Armed on lane W2, including failed transactions |
| A pinned list | Files compiled into the program: 283 KOL wallets and 5,188 pinned wallets | nothing | Always armed on W1 |
| A user pastes or opens a wallet | `st-api` | A prewarm call | History job only |

**MEASURED now:** 6,348 wallets subscribed on W1 and 4,423 on W2, 10,771 in total. 5,188 of them are the pinned list.

**How the writer learns of a new wallet.** Two paths into one state machine:

1. Fast: the writer listens on the Redis channel `wallets:control`. A message is delivered at most once.
2. Healing: the writer reads the membership tables in shared Postgres every 30 seconds.

A change is debounced for 2 seconds, then one subscribe request replaces the whole wallet list on the stream. On success an `armed_log` row is written.

### 3.2 How transactions are consumed (CODE)

**Live stream.**

| Item | Value |
|---|---|
| Provider | A gRPC transaction stream: Helius LaserStream, or a Yellowstone-compatible provider when its secrets are set. Which one is live depends on secret values and was not determined |
| Lanes | W1: tracked wallets, successful transactions. W2: own and bot wallets, failed transactions too, plus the SOL/USD price account |
| Commitment | Frames arrive at "processed" and are held in memory. A frame is written only when its slot is confirmed. A dead slot drops it and nothing was stored |
| Bounds | 1,500 pending slots, 64 MiB. On overflow both lanes close and replay |
| Reconnect | From the last seen slot minus 64, backing off 1 s to 30 s |
| Gap | If the provider cannot replay far enough, a gap row is written to `gap_log` and the walker fills it later |

**History.**

| Item | Value |
|---|---|
| Provider call | `getTransactionsForAddress` on a paid RPC, up to 1,000 transactions per page |
| Paging | A descending head lane, then up to 4 slot-window lanes in parallel |
| Progress | A `coverage_span` row in Postgres every 10 pages per lane |
| Budget | Credits per day in Postgres. Production: 1,000,000 a day for walks, unlimited for gap fills |

**Job kinds in the queue** (Postgres `walk_job`), with priority:

| Kind | Queued by | Priority |
|---|---|---:|
| `tail` | a user is waiting on a prewarm | 45 |
| `initial`, `tail` | the KOL feeder | 40 |
| `initial`, `arm_bridge` | prewarm of a new wallet | 30 |
| `heal` | the gap reconciler | 25 |
| `arm_bridge` | arm intake, tracked wallets | 20 |
| `arm_bridge` | arm intake, own and bot wallets | 10 |
| `tail`, `initial` | follow-up of recently visited wallets | 5 |
| `rederive` | the re-parse sweep | 1 |

**MEASURED, jobs finished in 6 days:** heal 99,513, tail 3,451, re-parse 2,733, arm bridge 827, initial 67. **Gap fills are 93% of all jobs.**

### 3.3 How transactions are parsed (CODE)

1. **Normalize.** Stream frames and history items both become one structure, `SvmTx`.
2. **Find the wallets.** The armed wallets that appear in the transaction's accounts or token owners.
3. **Prune.** A transaction that only references the wallet is dropped.
4. **Decompose**, once per (transaction, wallet) pair: one `wallet_tx` row and one `legs` row per asset that moved. This is the parser, at version 13.
5. **Classify.** One of ten classes: trade, token swap, transfer, airdrop, fee only, failed, conversion, liquidity, mint or burn, unknown.
6. **Value.** Ledger rows are stored in native units. USD is applied when a summary is computed, from a ladder of SOL/USD sources and token price sources.
7. **Quarantine.** A pair that fails a consistency check is written to `quarantine`, not to the ledger.

Where prices come from at fold time:

| Need | Source, in order |
|---|---|
| SOL/USD for a minute | The tracker's own price bars in ClickHouse, then shared Postgres minutes, then hours, then a live value |
| Live SOL/USD | Redis `price:SOL_USD`, read every 5 seconds |
| Token prices | Redis hash `registry:snapshot` written by the indexer, then ClickHouse candles in `pulse`, then the Jupiter price API |
| The other side of a paired swap | ClickHouse `pulse.trades`, by slot and signature |

### 3.4 How parsed events are written to ClickHouse (CODE, with MEASURED rates)

| Tables | Flush rule | Inserts/day | Rows/day | Rows per insert |
|---|---|---:|---:|---:|
| `legs` then `wallet_tx` | every 1 s or 10,000 rows | 82,897 and 88,395 | 12.4 M and 52.3 M | 149 and 592 |
| `raw_tx` | every 5 s | 20,799 | 18.8 M | 904 |
| `slot_log` | every 5 s | 17,001 | 0.8 M | 47 |
| `watermarks` (stream cursors) | at most once a second per lane | 177,131 | 177,131 | 1 |
| `pos_state` | per summary write | 64,756 | 12.7 M | 197 |
| `wallet_card` | per summary write | 65,835 | 65,835 | 1 |
| `wallet_bucket` | per summary write | 3,181 | 9.8 M | 3,088 |

- Inserts are synchronous. No asynchronous insert is used anywhere.
- Most tables carry a deduplication token (a hash of the rows), so a resent batch is dropped by the server. `raw_tx`, `watermarks`, `sol_usd_minute` and `copy_outbox` do not (MEASURED from the insert settings).
- One task performs every insert in order. Its queue has no bound. The only backpressure is a cap of 200,000 buffered rows, at which the writer stops promoting frames and both lanes close.
- A failed batch is resent with the same rows after 250 ms, doubling to 30 s.

### 3.5 How historical transactions are processed (CODE)

- The walker claims a job from Postgres with `FOR UPDATE SKIP LOCKED`, ordered by priority, then fewest credits spent, then age.
- A unique index allows one active job per wallet across all pods.
- Each pod runs 2 workers. Each walk runs up to 4 lanes. So at most 16 provider requests in flight across both pods.
- A job has a 240-second run deadline. If it does not finish it goes back to the queue and resumes from its coverage spans.
- Pages go through the same parser as the live stream and are written to `raw_tx`, `wallet_tx` and `legs`.
- When a job ends, two things happen: the pod queues a rebuild of the wallet's summary, and it sends a Postgres notification that every API pod receives.

### 3.6 How wallet summaries are calculated (CODE)

Four ways:

| Way | Who | When | What it reads |
|---|---|---|---|
| **Full fold** | API, walker | The wallet fits in memory | The whole wallet: `wallet_tx` and `legs` |
| **Paged fold** | API, walker | The wallet is too large for memory | The wallet in pages of 20,000 transactions: bounds, then a count pair and a page pair per page |
| **Per-trade advance** | writer | A live trade on a wallet whose state is in memory | The summary head, then one small write |
| **Checkpoint catch-up** | writer | A live trade on a wallet too large for memory | The head, a count, a tail of at most 4,096 rows, the touched positions |

The first two start from the wallet's first transaction. The last two start from stored state.

### 3.7 How existing summaries are read (CODE)

The API accepts a stored summary only if all of these hold: a head exists, no row of its lineage is newer than the head, no row from another lineage sits above it, it is not fenced off, it has the current fold version, it is not marked stale, and its USD values are final or the caller accepts partial ones.

If any fails, the API folds.

### 3.8 How new information is incorporated

Depends on who saw it (VERIFIED, `S/events/task.rs:564-566`: the per-trade path skips every row that is not from the live stream):

| New information | Seen by the per-trade path? | What happens to the summary |
|---|---|---|
| A live trade | Yes | Advanced by one trade, if the wallet's state is in memory |
| A history page | No | Rebuilt in full when the job ends |
| A filled gap | No | Rebuilt in full when the job ends |
| A re-parsed transaction | No | Rebuilt in full when the job ends |
| A late live trade (below the current head) | Yes, and refused | In-memory state dropped; rebuilt |

### 3.9 How summaries are updated (VERIFIED)

A summary write is: read the head, check it in the process, insert a newer version. ClickHouse has no compare-and-set, and the code says so (`S/store/card_ch.rs:24`). The version number settles races between processes.

A whole-summary rewrite writes all positions under a new base into the other of two slots, then the head last, so a half-finished write is invisible.

### 3.10 How retries are handled (CODE)

| What | Policy | Can it trigger a full re-read of a wallet? |
|---|---|---|
| A failed insert batch | Same rows, 250 ms doubling to 30 s | No |
| A provider request | 3 retries, 500 ms doubling | No |
| A walk that runs out of time | Back to the queue, resumes from spans | No |
| A gap fill | Wait doubles from 60 s to 6 h; 10 attempts, then once a day | Only its own range. But each finished attempt triggers a rebuild |
| A re-parse | Requeued, fails at its fourth run; the sweep waits 6 hours | **Yes**, when no valid checkpoint exists |
| A rebuild | Once more on failure; three more times at 30, 60, 120 s when its USD is not final | **Yes**, every retry is a full pass for a large wallet |
| An in-memory seed | Not retried for 60 s; an evicted wallet waits 1 hour | **Yes**, a seed reads the whole wallet |
| `st-api` to the tracker | None on reads | No |

### 3.11 How duplicate events are handled (CODE)

| Duplicate | Handling |
|---|---|
| The same batch sent twice | Dropped by the insert deduplication token |
| The same transaction from the stream twice | Ledger rows replace by key. The in-memory state remembers the last 64 keys. A second filter remembers 65,536 (wallet, signature) pairs |
| The same transaction from stream and from history | Both write the same key. The higher version wins, and a newer parser always wins |
| One signature at two heights within 48 hours | Quarantined. A guard keeps 3,000,000 signatures in memory |

### 3.12 How wallet information is served (CODE)

- The tracker API listens on port 8086. Only `st-api` and `st-botd` call it. The frontend never does.
- `st-api` waits 2.5 seconds. The tracker folds for at most 1.8 seconds, then answers "fold pending, retry in 1 second" and keeps folding in the background.
- `st-api` caches a scan card in Redis: 45 seconds fresh, 300 seconds stored.
- One scan asks for the PnL and up to 8 pages of activity.

**Production switches** (VERIFIED on the running pods): reads from the tracker are on, the stored summary path is on, strict mode is off. With strict mode off, the Monitor tab, Live Trades and the tracked-wallet list do not call the tracker.

### 3.13 Every component

**Services and roles:** writer, walker, API (above); `st-api` as the only caller for users; `st-botd` for copy trading; `st-copytrade` and other services as sources of wallets; the indexer as the source of prices in Redis.

**Background loops** (CODE; interval in brackets):

| Role | Loops |
|---|---|
| Writer | pipeline (250 ms tick), membership read (30 s), control listener, insert task, epoch watch (10 s), events task (1 s; large-wallet tick 30 s; one whole-wallet check per 5 min), 4 summary writers, memory watchdog (1 s), shadow checks (hourly) |
| Walker, per pod | 2 workers, intake (30 s), upkeep (60 s), gap reconciler (60 s), span audit (600 s), governor probe (5 s), KOL feeder (60 s), follow-up (60 s), re-parse sweep (30 s), rebuild lane (2 at a time), rebuild sweep (at start, then after an overflow), request drain (30 s), card seed sweep (30 s) |
| API, per pod | HTTP server, rate refresher (60 s), fold warm-up listener, read-ask writer |

**Queues and what happens when they fill** (CODE):

| Queue | Capacity | When full |
|---|---:|---|
| Stream to pipeline | 64 MiB | The lane closes and resubscribes |
| Pipeline to insert task | unbounded; 200,000-row cap on buffered rows | Promotion stops, lanes close, replay |
| Events to the per-trade path | 4,096 | The event is dropped and counted |
| Summary writers | 4 x 4,096 | The write is dropped; an invalidation is owed and retried every 5 s |
| Rebuild lane | 1,024 wallets | The request is skipped and counted; a sweep re-queues later |
| Rebuild requests | 1,024 | Dropped |
| Job queue | Postgres, unbounded | Grows |

**ClickHouse tables:** 19 in `wallet_tracker` (see `02-schema-audit.md`), plus reads of `pulse.trades`, `pulse.candles_1m`, `pulse.candles_1m_last_close`, `pulse.candles_1m_day_high` and `pulse.creates`. There are no materialized views and no projections in `wallet_tracker` (MEASURED).

**Postgres, own database:** `walk_job`, `gap`, `coverage_span`, `budget_day`, `wallet_visit`, `wallet_derivation`, `wallet_rebuild_request`, `wallet_card_seed`, and a few more.

**Postgres, shared, read-only:** `tracked_wallets`, `copy_targets`, `privy_wallets`, `bot_wallets`, `sol_usd_minute`, `sol_usd_hourly`.

**Redis:**

| Key or channel | Written by | Read by |
|---|---|---|
| `wallets:control` | `st-api`, `st-copytrade` | writer |
| `registry:snapshot` | indexer | tracker, for token prices |
| `price:SOL_USD`, `price:updates` | indexer | all three roles |
| `wt:fill:{chain}:{wallet}` | API | API, 120 s |
| `copyfills:{region}`, `copy:armed:{region}` | writer, when copy emit is on | `st-botd` |
| `trackers:scanw:*` and similar | `st-api` | `st-api` |

**External providers:** the transaction stream; the paid history RPC; a standard RPC for finality checks; the Jupiter price API. The SOL/USD price arrives on the stream, not by HTTP.

**In-memory state and caches** (CODE):

| Name | Where | Size | Lost on restart |
|---|---|---|---|
| Per-wallet working state ("hot book") | writer | 50,000 positions in production | yes |
| Large-wallet book | writer | 8,192 wallets, of which at most 1,024 in large-wallet mode | yes |
| Signature guard | writer | 3,000,000 signatures, 48 h | yes |
| Fold cache | each API pod | 256 MB | yes |
| Rate book | each role | about 69 days of minutes | yes |
| Rebuild queue and back-off maps | each walker pod | in memory | yes |

---

## 4. The life of one wallet

Every loop that can touch a wallet, from the helper agent's trace.

```
 ADDED (user add, import, copy leader, bot wallet, pinned list)
   |
   +-> shared Postgres row ----------- writer membership read (30 s) ----+
   +-> Redis control message --------- writer listener (fast) ----------+
   |                                                                     v
   |                                              debounce 2 s -> subscribe -> armed_log row
   +-> prewarm -> history job (priority 30) ----------------------------+
   |                                                                     v
   |   walker intake (30 s) also queues a job ----------------> job queue (one active job per wallet)
   |   KOL feeder (60 s), follow-up (60 s)                              |
   |                                                                     v
   |                              walker worker: pages from the provider, 240 s deadline
   |                              -> raw_tx + wallet_tx + legs
   |                              -> job done -> notify every API pod  +  queue a rebuild on this pod
   |                                              |                            |
   |                              API pods warm a fold                walker rebuild: full pass over the wallet
   |                                                                           |
   |   LIVE: frame -> held -> confirmed -> batch -> ledger rows (1 s) ---------+
   |           -> in-memory state advance (wallets up to 196,607 rows)         |
   |              or large-wallet catch-up                                     v
   |           -> summary write                                         wallet_card head
   |   refusal (late trade, long tail, count mismatch) -> rebuild request -> walker drain (30 s)
   |   count check per large wallet (every 15 min)        card seed sweep (30 s tick)
   |   gap reconciler (60 s) -> heal job -> done -> rebuild again
   |   re-parse sweep (30 s) on a parser change -> re-parse job -> done -> rebuild again
   |   rebuild sweep (pod start; then after a queue overflow)
   v
 SERVED: st-api scan -> tracker /pnl (2.5 s) -> stored summary | fold cache | fold (1.8 s) | "pending"
          -> st-api Redis cache 45 s fresh, 300 s stored
```

The picture has six separate loops that end in "rebuild again". That is the subject of `04-processing-and-incremental-state.md`.

---

## 5. Where the code and its own documentation disagree

Found by the helper agent (CODE). Listed so nobody relies on the stale text.

| Statement in a comment or doc | What the code does |
|---|---|
| The parser version is 7 | It is 13 |
| A re-parse above 196,607 rows reads the wallet whole | It reads bounded page ranges |
| The API warm-up listener is off while the walker rebuilds | It is on by default |
| The Monitor reads the fold cache only | It reads stored summary heads |
| The API pins the FIFO method | The default is weighted average, and the variable is not set |
| Postgres `wallet_card` and `pos_state` | Still created by a migration, no longer used |

---

## 6. Not determined

| Gap | Note |
|---|---|
| Which stream provider is live | Depends on secret values |
| Flags that could be set through the shared secret or a config map | Values were not read |
| How the frontend retries | Its code was not traced in this audit |
| Real thread counts in each pod | Inferred from CPU limits |
