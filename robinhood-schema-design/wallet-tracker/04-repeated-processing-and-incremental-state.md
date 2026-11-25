# Wallet tracker audit 04: repeated processing, incremental state, and the guard reads

Why about 10,000 wallets cause 2.6 million queries a day, what the count-before-read and read-before-write patterns are for, and what could be processed incrementally.

Labels: **MEASURED** (production; 6 days 2026-11-17 to 11-22 unless a date is given; counters are from Prometheus, `evidence/prometheus_counters.md`), **VERIFIED** (source I read at commit `7541a10fc9`), **CODE** (traced by a helper agent), **INFERRED**.

---

## 1. The answer in short

1. **The incremental path exists and almost never completes.** In 6 days the writer attempted about 4.5 million summary writes. 22,571 of them were a successful per-trade update. That is 0.5%.
2. **90% of summary writes are an invalidation of a summary that does not exist.** 4,049,420 of them.
3. **Large wallets fall into a loop.** Their catch-up needs a stored checkpoint ("lineage"). In 6 days a lineage was written 20 times, and the catch-up found none 3,392,690 times. It succeeded 122 times.
4. **The in-memory state holds 31 wallets.** Its budget is 50,000 positions and 31 wallets use 49,770 of them. The other 10,740 subscribed wallets cannot be advanced per trade.
5. **Rebuilds are dropped more often than they succeed.** 89,627 skipped because the queue was full, 37,445 completed and then withheld because a USD rate was not final, 27,094 succeeded.
6. **Every refusal ends in a full pass over the wallet.** There is no path that replays from a point before the change.
7. **The count before a read is a memory guard, and the read before a write is a concurrency guard.** Both exist for sound reasons. Both have cheaper forms that keep the guarantee.
8. **Most wallet values can be maintained incrementally, and a specific list cannot.** The list is in section 6.

---

## 2. How often is each wallet touched?

MEASURED on 2026-11-22, from the wallet named in each statement.

| Statement | Calls | Distinct wallets | Calls per wallet | Median per wallet | Most for one wallet |
|---|---:|---:|---:|---:|---:|
| `card_head_exists` | 1,085,568 | 8,877 | 122 | 7 | 161,935 |
| `fold_page_tx_rows` | 263,356 | 8,215 | 32 | 3 | 34,351 |
| `fold_wallet_tx_page` | 224,125 | 2,959 | 76 | 15 | 34,338 |
| `card_heads` | 158,874 | 8,461 | 19 | 5 | 4,648 |
| `raw_tx_wallet` | 73,248 | 5 | 14,650 | 13,934 | 34,340 |
| `card_position_vers` | 40,372 | 8,410 | 4.8 | 4 | 284 |
| `version_probe` | 26,556 | 7,987 | 3.3 | 3 | 74 |
| `fold_wallet_tx` | 12,469 | 5,100 | 2.4 | 2 | 74 |
| `fold_wallet_tx_capped` | 6,346 | 1,309 | 4.8 | 3 | 18 |

Reading this:

- The medians are small: 3 to 15 touches a day for a typical wallet. The averages are large because a few wallets are touched tens of thousands of times.
- About 8,900 wallets are asked "do you have a summary" at least once a day, a typical one 7 times, and one of them 161,935 times.

So "millions of queries for 10,000 wallets" is mostly "hundreds of thousands of queries for a few dozen wallets", plus a low steady rate for the rest.

---

## 3. What the writer's own counters say

These are the tracker's own Prometheus counters for the same 6 days. They show what each attempt ended as.

### 3.1 Summary writes

| Kind | Outcome | 6 days | Share |
|---|---|---:|---:|
| invalidate | the wallet has no summary | 4,049,420 | 90.3% |
| invalidate | written | 319,038 | 7.1% |
| per-trade advance | refused by the guard | 38,710 | 0.9% |
| whole summary from a fold | written | 27,860 | 0.6% |
| per-trade advance | **written** | **22,571** | **0.5%** |
| whole summary from in-memory state | written | 17,432 | 0.4% |
| per-trade advance | missed | 3,828 | 0.1% |
| other | | 3,606 | 0.1% |

- 97.4% of summary writes are invalidations.
- A per-trade advance succeeds 3,762 times a day across about 10,000 wallets.
- More advances are refused by the guard (38,710) than succeed (22,571).

### 3.2 Catch-ups for large wallets

| Outcome | 6 days |
|---|---:|
| coalesced into a run already in flight | 11,799,028 |
| no lineage to start from | 3,392,690 |
| waited for a rate | 1,078 |
| **advanced** | **122** |

### 3.3 Building the lineage those catch-ups need

| Outcome | 6 days |
|---|---:|
| withheld | 21,653 |
| ended as "rebuild needed" | 3,852 |
| error | 2,333 |
| no room in memory | 1,262 |
| **written** | **20** |

The chain is: a large wallet trades, the writer starts a catch-up, there is no lineage, the writer invalidates and asks the walker to build one, the walker's attempt is withheld or fails, and the next trade starts the same sequence. 20 lineages were written in 6 days against 3.39 million catch-ups that needed one.

### 3.4 In-memory state seeds

| Outcome | 6 days |
|---|---:|
| failed | 110,062 |
| ready | 56,215 |
| too big | 10,242 |

62% of seeds fail. Each seed is a count, then a read of the whole wallet.

**The in-memory state now (2026-11-23 13:35 UTC, new build):** 31 wallets, 49,770 positions, against a budget of 50,000 positions. The budget is full with 31 wallets.

### 3.5 Rebuilds

| Outcome | Reason | 6 days |
|---|---|---:|
| skipped | the queue of 1,024 was full | 89,627 |
| withheld | USD not final | 37,445 |
| **ok** | | **27,094** |
| skipped | USD not final | 4,466 |
| skipped | coalesced | 2,537 |
| refused | | 2,443 |
| error | | 538 |

- 37,445 rebuilds read the wallet and computed a summary that was then not stored. That is more than the 27,094 that were stored.
- The rebuild request queue held a request about 10.7 days old at the time of reading (INFERRED from the summed gauge, if two pods report it).
- An average rebuild takes 15.3 seconds.

### 3.6 The API's fold cache

| Outcome | 6 days |
|---|---:|
| eviction | 2,513 |
| miss | 429 |
| hit | 24 |

The cache hit rate is 5%. The cache is checked by `version_probe`, which read 1,291 GB a day to protect it.

---

## 4. The processing lifecycle

```
                        a confirmed live trade for wallet W
                                      |
                 is W in large-wallet mode?  (more than 196,607 stored rows; at most 1,024 wallets)
                    | yes                                         | no
                    v                                             v
         catch-up: read head (exists? then full)        is W's state in memory?
                    |                                    | yes              | no
        lineage stored?                                  v                  v
          | no (3.39 M)   | yes                 apply one trade       is there room and is a seed allowed?
          v               v                      |        |             | no                    | yes
   invalidate      count the tail,          accepted   refused          v                       v
   ask walker      read the tail,              |     (late, LP,     "unavailable":         SEED: count W,
   for a rebuild   read positions,             v      intent ...)   invalidate             read ALL of W
                   advance (122)        read head (guard)   |           (4.05 M no-card)    (fails 62%)
                                        write advance       v
                                        (22,571)      drop state, invalidate, re-seed

   walker, separately, for W:
     history job done / gap fill done / re-parse done / rebuild request / pod start sweep
                                      |
                                      v
                      REBUILD = one full pass over W
                      (bounds, then per page: count pair + page pair)
                      -> ok (27,094) | withheld, USD not final (37,445) | queue full (89,627)

   API, separately, for W, on a user request:
     stored summary acceptable?  -- yes --> serve
                   | no
                   v
     version probe (scan W) -> cached fold valid? (24 hits) -- no --> FOLD = full pass over W
```

Every arrow that ends in SEED, REBUILD or FOLD reads the wallet from its first transaction.

---

## 5. The brief's questions about processing

| Question | Answer | Basis |
|---|---|---|
| How are wallets scheduled? | By events, not by a timetable: each live trade, each finished job, each user request. Plus sweeps on timers. See `07-concurrency-and-workers.md` | CODE |
| How often is each wallet processed? | Typically 3 to 15 statements a day. A few wallets tens of thousands | MEASURED, section 2 |
| Can the same wallet be processed concurrently? | Yes, in several ways. Two walker pods can rebuild the same wallet; the API can fold while the walker rebuilds; both API pods warm the same wallet | CODE; `07` section 4 |
| Do several workers process overlapping wallets? | Yes for rebuilds and warm-ups. No for history jobs, which have one active job per wallet | CODE |
| Does processing start from the beginning of history? | Yes for a seed, a rebuild, a fold and a re-parse. No for a per-trade advance and a catch-up | CODE |
| Is the last processed transaction tracked? | Yes. The summary head stores the height, the index in the block, the signature and the transaction count it reflects | CODE |
| Is that cursor reliable? | It is exact for what the writer applied. It does not know about rows written below it later by the walker. That is why it is checked and often discarded | VERIFIED |
| Does the system reprocess already processed records? | Yes. 63% of the wallet page reads on 2026-11-22 were repeats of a page already read that day | MEASURED, section 7 |
| Do retries trigger a full reconstruction? | Yes for rebuild retries, re-parse restarts without a checkpoint, and seed retries | CODE |
| Is polling too frequent? | The timed loops are modest. The volume comes from event-driven repeats, not from timers | CODE and MEASURED |

---

## 6. Incremental processing: what is safe and what is not

The brief's proposal is: read only new events, apply them to existing state, update the summary, advance a cursor.

**That is what the per-trade advance already does.** The question is why it succeeds 0.5% of the time. The reasons are in sections 3 and 4, and none of them is that the arithmetic is impossible.

### 6.1 Which values can be advanced from the previous state plus one new transaction (CODE)

| Value | Safe to advance per trade? | Condition |
|---|---|---|
| Native balance | Yes | |
| Transaction counts | Yes | A later insert below the head changes the count and must be detected |
| Holdings and open positions | Yes | The position row must exist and be current |
| Realized PnL, weighted average cost | Yes | Integer arithmetic, exact. Tested against a full fold |
| Realized PnL, FIFO | Yes | The lot queue is state and can grow without bound. The code stops at 512 rows |
| Win and loss counts | Yes | Needs the touched position's history rows |
| Fees, rent, tips | Yes | |
| Last active | Yes | A maximum |
| 15-minute calendar buckets | Yes | Only when the summary has buckets. Large wallets have none today |
| Unrealized PnL | Not stored | Computed at read time from open positions and current prices |
| Tokens created by the wallet | Not maintained today | Read from the whole wallet per request |

### 6.2 What cannot be advanced from the previous state alone (CODE)

| Case | Why |
|---|---|
| A transaction inserted below the current head (late arrival, history load, gap fill) | Cost basis depends on order. Everything after the insert point changes for that asset |
| A parser change | Old rows change meaning |
| A liquidity-pool leg | Its cost is in history that no stored row keeps |
| A gasless sell | Valued by a fill up to 120 seconds later, and can be unpaired by a rival |
| A swap valued from a market trade | A late market row changes an old valuation with no ledger change |
| An unsettled USD rate | The value is not final |
| A sum that must be reduced | The stored aggregates add but do not subtract |

### 6.3 The correctness requirements the brief lists

| Requirement | How the code meets it today | Is that sufficient for incremental processing? |
|---|---|---|
| Duplicate events | Deduplication token on inserts; replace by key; the last 64 keys remembered in memory | Yes for the ledger. The summary relies on the in-memory window, which is lost on restart |
| Out-of-order events | Refused. The state is dropped and rebuilt | Correct, and it is the main source of rebuilds |
| Reorganizations | Rows are written only after confirmation, so no retraction is expected | Yes |
| Corrections | A re-parse rewrites rows at a higher version, then the summary is rebuilt in full | Correct, at full cost |
| Failed processing | Retried; a failed summary write owes an invalidation | Yes |
| Partial writes | Positions first, head last, in the other slot, so a half write is invisible | Yes |
| Retry behaviour | Section 3.10 of `01-architecture.md` | Three retry kinds restart from the beginning |
| Idempotency | Ledger: yes. Summary: no, it is read-check-insert | The summary write is the part that is not idempotent |
| Concurrent workers | Version numbers and fence rows settle races; no lock | Correctness yes; duplicated work yes |
| Backfills | Invisible to the per-trade path; detected by count checks; answered by a rebuild | Correct, at full cost |

### 6.4 The gap between "refuse" and "rebuild from zero"

Every refusal in 6.2 has the same response today: rebuild from the first transaction (CODE).

What a refusal actually invalidates is narrower:

| Event | What is really affected |
|---|---|
| A row inserted at height H | The assets in that row, from H onward |
| A gap filled between H1 and H2 | The assets that moved in that range, from H1 onward |
| A parser change | Potentially everything, but only for rows the new parser reads differently |
| An unsettled rate at minute M | The USD figures from M onward. Native figures are unaffected |

The stored checkpoints are per wallet at one point in time. There is no checkpoint history to go back to. That is the structural reason every correction costs a full pass.

This is an observation, not a design. It is the single most valuable thing for the new chain to get right.

---

## 7. The same pages read again

MEASURED on 2026-11-22 for `fold_wallet_tx_page`.

| How many times a page statement ran that day | Distinct statements | Calls | Typical gap between runs |
|---:|---:|---:|---|
| 1 | 82,190 | 82,190 | |
| 2 | 8,260 | 16,520 | about 2.6 hours |
| 3 | 5,966 | 17,898 | about 5 hours |
| 4 | 5,095 | 20,380 | about 3.5 hours |
| 5 | 3,694 | 18,470 | about 3 hours |
| 6 or more | 7,423 | 44,538 and more | about 2 hours |

- 73% of the distinct page statements ran once. 27% ran 2 to 6 or more times.
- The repeats are 63% of all calls: about 142,000 of 224,125.
- 99.5% of the calls are the walker. The API made 1,208.
- The repeats are hours apart, not seconds. So this is not a double read inside one job. It is the same wallet being fully re-read several times a day.

This corrects an earlier reading. The Phase 3 report said "each page is read twice on average". The average is 2, but the shape is: most pages once, a quarter of them many times.

The triggers for a repeat pass, from the code trace (CODE, not separated by measurement):

| Trigger | Evidence |
|---|---|
| A gap-fill job ends for the wallet | 99,513 gap-fill jobs finished in 6 days, each queuing a rebuild |
| A rebuild whose USD was not final is retried at 30, 60 and 120 seconds | 37,445 withheld |
| A lineage attempt ends as "rebuild needed", and the same rebuild then folds again | 3,852 |
| A failed rebuild is retried once | 538 errors |
| Each walker pod re-queues stale wallets at start and after a queue overflow | 10 deploys in 5 days; 89,627 overflows |

---

## 8. Count before read

### 8.1 What it is

Two statements, always issued together (VERIFIED, `S/store/ch_queries.rs:366-392`):

```sql
SELECT count() AS n_rows FROM wallet_tracker.wallet_tx
WHERE chain = {chain} AND wallet = {wallet} AND height >= {from} AND height < {to} LIMIT 1

SELECT count() AS n_rows FROM wallet_tracker.legs
WHERE chain = {chain} AND wallet = {wallet} AND height >= {from} AND height < {to} LIMIT 1
```

MEASURED: 173,928 and 173,915 calls a day, 1,108 GB a day together, 61,105 and 47,555 rows read to return one number each.

### 8.2 What it is for

It is a **memory guard**. The code comment says so: "asked before it is. No `FINAL`: a row not merged yet only makes the count too high, the safe direction for a memory check."

Whole-wallet reads of 3 to 4 GiB once killed 2 GiB pods (CODE, from the architecture doc). The count feeds one decision each time:

| Caller | Decision |
|---|---|
| In-memory seed | More than 196,607 rows: do not read; use large-wallet mode |
| Large-wallet catch-up | Tail above 4,096 rows: refuse and rebuild |
| Paged fold | Does this page fit in the memory budget |
| Re-parse page | Is this range too large to load |
| 15-minute check | Does the ledger's count below the head equal the head's count |

It is **not** an existence check, **not** for pagination, and **not** a duplicate guard.

### 8.3 Whether it is needed in each case

| Case | Is the count the only safe way? | Basis |
|---|---|---|
| Seed | No. The read itself is capped, and the code says the count is "a cheap early refusal" | VERIFIED (`S/events/task.rs:1407-1410`) |
| Seed for a wallet already known to be large | Not issued. A marked wallet "costs one map lookup, no row count" | CODE |
| Paged fold | The bounds statement already returned every 20,000th height. A page of 20,000 transactions has a known transaction count. The legs count is the unknown | INFERRED from the bounds SQL |
| Catch-up tail | The writer inserted the live rows itself, in the same process, and could count them. It does not know rows the walker wrote | INFERRED |
| 15-minute check | This one is the purpose itself: compare a stored count with a ledger count | CODE |

### 8.4 Alternatives and what each must preserve

| Alternative | Keeps the guarantee? | Cost |
|---|---|---|
| Enforce the limit inside the read (`LIMIT`, `max_result_rows` with throw) | Yes for memory safety. The page statements already carry `max_result_rows = 2000000` with overflow mode `throw` | A read that overflows is wasted work, where a count would have refused early |
| Use the counts stored on the summary head (`ledger_txs`, and on whole summaries `ledger_rows` and `ledger_legs`) | Only as a lower bound. Rows above the head are unknown, so an under-estimate is possible, which is the unsafe direction | None |
| Keep a per-wallet row counter that every ledger writer updates | Yes, if the writer and the walker both update it | A new piece of state with its own consistency problem |
| Ask once per wallet per pass, not once per page | Yes. The bounds statement could return counts with the heights | A change to one statement |

---

## 9. Read before write

### 9.1 What it is

Before any summary write (VERIFIED, `S/store/card_ch.rs:1112-1132`):

```sql
-- 1. since 2026-11-18
SELECT count() AS n FROM wallet_tracker.wallet_card
WHERE chain = {chain} AND wallet = {wallet} AND method = {method}

-- 2. only if it exists
SELECT chain, wallet, method, fold_version, height, tx_index, signature, ledger_txs, ...,
       aggregates_known, aggregates, ckpt_known, ckpt        -- 43 columns, two of them JSON
FROM wallet_tracker.wallet_card FINAL
WHERE chain = {chain} AND wallet IN {wallets} AND ({method} = '' OR method = {method})
```

MEASURED per day: 1,131,540 and 634,324 calls; 291 and 4,207 GB.

### 9.2 What it is for

It is a **concurrency guard**, because ClickHouse has no compare-and-set (VERIFIED, `S/store/card_ch.rs:24`).

The invariant it protects (CODE): a summary is always the result of one exact prefix of the ledger, never a mix. An advance is applied only to a head that stands exactly where the writer last left it.

Without the read:

1. A trade could be added to a summary the walker has already rebuilt with that trade in it.
2. A write could land on top of an invalidation.
3. A write could follow a half-finished write.

### 9.3 Why it runs so often

- Every summary write does it, including the 4.05 million invalidations of summaries that do not exist.
- There is no cache of the head in the writer (CODE: none found).
- A large-wallet catch-up reads the head three times.

### 9.4 Alternatives and what each must preserve

| Alternative | Keeps the invariant? | Note |
|---|---|---|
| Read only the key and version columns for the guard | Yes. The guard compares position and version. It does not need the JSON | The 2026-11-18 change did this for the "does it exist" half. The full read still selects 43 columns |
| Remember "this wallet has no summary" in the writer | Yes, if the memory is cleared when the walker writes one. The walker's write would have to be visible to the writer | 4.05 million of the calls are this case |
| Cache the head in the one process that writes it | Only if no other process writes that wallet's summary. Today the walker also writes whole summaries | Would need a single writer per wallet, or a notification |
| A store with atomic conditional update for the small head | Yes, and removes the read | The head would leave ClickHouse. A storage decision |
| Order-independent, idempotent writes | Not possible for cost basis | Section 6.2 |
| A version check done by the server at insert | ClickHouse does not offer it for a replacing table | Not available |

---

## 10. Probe before fold

```sql
SELECT count() AS n_rows, toUnixTimestamp64Milli(max(recorded_at)) AS max_recorded_at_ms, sum(leg_count) AS n_legs
FROM wallet_tracker.wallet_tx WHERE chain = {chain} AND wallet = {wallet}
```

MEASURED: 20,822 calls a day, 1,291 GB a day, 974,498 rows read per call, 859 failures a day on its 2-second limit.

- **Purpose** (VERIFIED, `S/api/pnl.rs:1168`): decide whether a cached fold in this API process is still valid, and size the memory the next fold will need.
- **What it protects:** a cache with a 5% hit rate (24 hits in 6 days).
- **Why it reads so much:** unlike a plain `count()`, it asks for `max(recorded_at)` and `sum(leg_count)`, so ClickHouse must read those columns for every row of the wallet. It cannot answer from the index.
- **What is already stored:** whole summaries carry the row count and the newest write time of the ledger they reflect (CODE).

---

## 11. Summary of findings

| # | Finding | Kind | Evidence |
|---:|---|---|---|
| 1 | The per-trade update succeeds for 0.5% of summary writes | Application | Counters, 3.1 |
| 2 | 4.05 million invalidations of summaries that do not exist, each with a guard read | Application | Counters, 3.1 |
| 3 | Large wallets loop on a missing lineage: 3.39 million misses, 20 lineages written | Application | Counters, 3.2 and 3.3 |
| 4 | The in-memory state is full at 31 wallets | Application, capacity | Gauges, 3.4 |
| 5 | 62% of in-memory seeds fail after reading the wallet | Application | Counters, 3.4 |
| 6 | More rebuilds are computed and withheld (37,445) than stored (27,094); 89,627 are dropped at a full queue | Application | Counters, 3.5 |
| 7 | 63% of wallet page reads repeat a page already read that day | Duplicate processing | Section 7 |
| 8 | Every correction costs a full pass because there is no earlier checkpoint to return to | Architecture | Section 6.4 |
| 9 | The count pair is a memory guard issued per page, where the page statements already carry a row limit | Query | Section 8 |
| 10 | The head guard selects 43 columns to compare a position and a version | Query, schema | Section 9 |
| 11 | The version probe reads the whole wallet to protect a cache with a 5% hit rate | Query, application | Section 10 |

---

## 12. Not determined

| Gap | Note |
|---|---|
| Which trigger causes most repeat passes | The counters give totals per outcome, not per trigger |
| Why 62% of seeds fail | The counter has no reason label |
| Why lineage builds are withheld 21,653 times | Likely the same "USD not final" rule as rebuilds (INFERRED) |
| How many of the wallets asked "do you have a summary" are in large-wallet mode | Not labelled |
| The effect of the changes deployed on 2026-11-23 | Only 3.3 hours of data: 22 advances written, 2,033 missing-lineage catch-ups, 0 advanced |
