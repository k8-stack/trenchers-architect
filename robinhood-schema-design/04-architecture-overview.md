# Phase 4: first-principles database architecture for Robinhood Chain

The overview. Read this first, then the file each section points to.

**Status.** Design only. Nothing was created in any database. Production was touched only by read-only sessions.

**Date.** 2026-11-23. Robinhood code at `d45e154138` (`robinhood` branch). Chain facts read from the public RPC the same day.

---

## 1. The answer in short

1. **The existing Robinhood backend has the same disease as Solana, earlier.** It keeps current state only in the indexer's memory and recomputes it from trade history on every request. The board reads 7.7 million rows per call (the authors' own measurement) and they wrote down the cure themselves: per-token values maintained at insert time. It was never built.
2. **The new design has one idea at its centre.** One process reads the chain in order, keeps the running state, and writes it down together with the position it is valid for. Reads then fetch current values. They do not rebuild them.
3. **23 tables, 6 views, in five layers:** raw, registry, events, state, and query representations. Each table has one writer and at least one named reader.
4. **The large tables are sorted by token**, because 20 of 25 user-facing read patterns filter by token and none filters by block.
5. **Estimated size is 60 to 130 GB after loading the whole chain**, against the handoff's 350 to 500 GB. Most of the saving is things not stored: a transfers table, 1-second bars, a second copy of raw data.
6. **Nothing about this design's own speed is measured.** I could not run a scratch ClickHouse in this session. The DDL parses on the production parser, and all 32 queries and 6 view bodies type-check and run on empty inputs. Fourteen tests must pass before anything is built (04j section 4).
7. **All nine product questions are answered** (`04k-product-decisions.md`, 2026-11-24). In version 1: cohort labels for every launchpad, lifetime counters plus a 24-hour volume, a dollar and market-cap chart, an early buyers tab, liquidity for every token, tokenized stocks as their own page type. Not in version 1: a wallet page, pool pages. The answers created four pieces of decoder work, listed in `04j` section 6.1b.

---

## 2. What was audited and what it showed

Source: 04a, with two line-by-line audits and a chain fact sheet in `evidence/phase4/`.

| Finding | Evidence |
|---|---|
| Two binaries run: a writer and a reader. A larger "v2" design exists only as documents and stubs | Verified in code |
| The board is one statement over 7 days of every token's trades, every token, and every holder row | SQL quoted in the audit; 7.7 M rows per call measured by the authors |
| A token page asks for about 125 statements a minute per open tab | Counted from the code's poll intervals |
| No reorganisation handling at all | Verified: the tombstone function is called only from tests |
| "Trader" has three meanings; pool trades are left out of bars and trader totals | Code |
| Dollars are never stored; every stored dollar column is 0 | Verified |
| Holder figures cover about 1,000 tokens and are rebuilt by replaying transfers after every restart | Code |
| The graduation block is never written, and the trading path tests it | Verified at six writer sites and the reader |
| Finality is 25 to 27 minutes behind the head, not the 14 to 16 the old design assumed | Measured on the chain |

---

## 3. What was kept, changed and dropped

Source: 04b. 29 product use cases (28 from the code, 1 added by product) and 26 background jobs were each classified.

| | Product use cases | Background jobs |
|---|---|---|
| Required as it is | 4 | 6 |
| Required, redesigned or new | 20 | 10 |
| Optional | 3 | 0 |
| Redundant or unnecessary | 2 | 10 |
| Uncertain: needs product | 0 | 0 |

Dropped outright: the 7-day trade scan behind the board, holder catch-up and snapshots, the "wanted tokens" loop between API and indexer, the second-class trades table, the 1-second bar table, the 90-day trader rollup, backward backfill, and four routes or options nobody calls.

---

## 4. The architecture

```
   chain (RPC)                                 Parquet archive in Azure Blob (history; extended by export)
       |                                                ^                     |
       v                                                |                     v  one-time load, same code
  +------------------------- the fold: one process, in block order ------------------------+
  |  20-block window:  fetch -> check hash chain -> decode -> price -> update state -> write |
  +----+--------------+---------------+----------------+----------------+---------------------+
       v              v               v                v                v
    RAW            REGISTRY        EVENTS            STATE           CONTROL
    blocks         tokens          trades            token_state     checkpoints
    raw_logs       pools           token_events      balances        ingest_log
    raw_transactions               quote_prices_1m   cohort_members  reorg_log, archive_exports
                      |               |                |
                      v               v                v          (views inside the database)
                tokens_by_creator   candles_1m       token_board
                pools_by_token      candles_1h
                                    token_trader_stats

   enrichment worker (RPC calls, images) -> token_meta
   live screen updates: fold memory -> Redis -> websocket   (never read back from the database)
```

| Layer | What it holds | Changes? | Tables |
|---|---|---|---|
| Raw | Blocks; logs and transactions not yet exported to the archive | Never | `blocks`, `raw_logs`, `raw_transactions` |
| Registry | What a token or pool is | Written once | `tokens`, `token_meta`, `pools`, `quote_assets` |
| Events | What happened | Never | `trades`, `token_events`, `quote_prices_1m` |
| State | What is true now | With every event | `token_state`, `balances`, `cohort_members` |
| Query representations | The same facts in the order or grouping a screen needs | Follow their source | `token_board`, `candles_1m`, `candles_1h`, `token_trader_stats`, `tokens_by_creator`, `pools_by_token` |
| Control | Where the fold is, what it wrote, what it repaired | Append only | `checkpoints`, `ingest_log`, `reorg_log`, `archive_exports` |

---

## 5. How each Solana lesson is applied

| Solana finding (measured, Phases 1 to 3) | Applied here as |
|---|---|
| State is rebuilt from history. Of 41.3 TB read a day, 5.5 TB served users | `token_state` and `balances` are written by the fold; each state row carries its position |
| `trades` is sorted by slot; 92% of bytes read from it were filtered by token; a token-sorted copy read 41 to 158 times fewer rows | `trades`, bars, balances and trader totals are sorted by token first |
| The read floor is parts times granule: 30 parts x 2,048 rows to return one number | Month partitions merged to one part when the month closes; granule 256 to 1,024; a bloom filter on the leading key |
| Day partitions merge about 5 bytes per byte inserted; month and unpartitioned 8 to 27 | Raw tables in short partitions; the collapsing tables are unpartitioned because their keys must meet |
| Four 1-second candle views take 80% of view time; a plain copy view costs 6 ms an insert | Two aggregate views (1 minute, 1 hour); three plain copy views; no 1-second table |
| 13 facts in 5 to 12 stores disagreed 3 to 9% of the time | One owner per fact; copies are filled by views from the same insert |
| Signatures as text are 34% of the disk; 1,736 of 1,903 columns have no codec | Hashes and addresses as fixed bytes; a codec on every column |
| A guarded per-trade update succeeded for 0.5% of 4.5 million tries a day | No read-before-write anywhere: sums for balances and totals, positions on state rows |
| Every correction re-reads the whole wallet | Every correction is scoped to one token or one block range |
| The raw archive is 597 GiB with one reader | Raw data stays in Parquet; ClickHouse keeps a few days |

---

## 6. Expected effect

All figures for the new design are estimates (04i). Figures for today are from the code or the authors' own notes.

| Read | Today | Proposed |
|---|---|---|
| Board | 7.7 million rows per call, growing with trades | 20,000 to 100,000 rows, following active tokens only |
| Token header | The token's whole trade history | About 1,300 to 2,600 rows |
| Newest trades | The token's trades with FINAL | About 3,000 to 6,000 rows |
| Top traders | 7 to 9 statements over the history or 90 days | One statement over the token's trader rows |
| A creator's launches | Every token on the chain, three times | The creator's rows |
| Holder figures | About 1,000 tokens | Every token |
| Statements per open tab per minute | About 125 | About 59 |
| Restart | 19 kinds of read, then a replay of transfers per tracked token | Two reads, then one read per token on first use |

---

## 7. What is not known

| Unknown | Why | Who can settle it |
|---|---|---|
| Measured performance of this schema | No scratch database was available to me | Permission to run a local ClickHouse or start the testing cluster |
| Number of trades and of (token, holder) pairs | No access to the archive | One aggregate over the archive |
| Reorganisation depth and frequency | Never recorded by anyone | The new `reorg_log`, after a month |
| Which RPC plan the live system will use | Outside the repo. The present key allows 10 blocks per call | The team |

---

## 8. The files

| File | What it answers |
|---|---|
| `04a-existing-robinhood-codebase-audit.md` | What does the existing code do, and what is wrong with it? |
| `04b-usecase-validation-and-scope.md` | Which of it is a real requirement? |
| `04c-data-ownership-and-lifecycle.md` | Who owns each fact? How do writes, restarts, reorganisations and the history load work? |
| `04d-logical-data-model.md` | What are the entities and the exact meaning of trader, price, dollar value, holder? |
| `04e-query-access-patterns.md` | What does every read filter on, and how often? |
| `04f-clickhouse-physical-schema.md` | Every table and column, with the reason for each physical choice |
| `04g-query-design-and-mapping.md` | The SQL for every feature and what it is expected to read |
| `04h-architecture-alternatives.md` | What else could work for each critical workload, and why it was not chosen |
| `04i-capacity-and-performance-model.md` | How big, how many writes, how much merging, how much reading |
| `04j-design-decisions-and-open-questions.md` | Decisions, risks, tests before building, open questions |
| `04k-product-decisions.md` | The product answers, one by one, and what each changed |

Evidence, in `evidence/phase4/`:

| Path | Content |
|---|---|
| `robinhood-indexer-code-audit.md` | Line-by-line audit of the indexer (938 lines) |
| `robinhood-api-and-product-audit.md` | Every API route with its SQL, every frontend caller (1,492 lines) |
| `robinhood-chain-facts.md`, `rpc-samples/` | Chain measurements and the raw RPC answers |
| `schema/build_schema.py` | The one source of the schema: generates the DDL and 04f |
| `ddl/robinhood_v1.sql` | The DDL. Never executed |
| `queries/queries.py` | The 32 statements: feeds the checker and 04g |
| `validation/` | The three checks and their outputs |

---

## 9. What I recommend next

In this order. None of it is started.

| # | Step | Needs |
|---|---|---|
| 1 | Answers to the nine product questions: DONE 2026-11-24 (`04k`) | |
| 2 | Count trades, transfers and holder pairs from the archive | Archive credentials |
| 3 | Run tests T1 to T10 on a scratch ClickHouse with two or three archive folders | Permission for a scratch server |
| 4 | Decide the RPC source for the live fold | Team |
| 5 | Phase 5: write the fold and load the history | After 1 to 4 |
