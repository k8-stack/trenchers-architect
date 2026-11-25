# Phase 4h: architecture alternatives

For each critical workload: the designs that could work, what each costs in ingestion, storage, reads and merges, and which one was chosen.

**Labels.** MEASURED = Solana production (Phases 1 to 3, wallet tracker audit) or the chain RPC. CODE = the Robinhood branch. ESTIMATE = arithmetic from row counts (04i). HYPOTHESIS = expected, not tested.

**Honest limit.** No alternative was benchmarked on Robinhood data. The choices rest on Solana measurements of the same mechanisms and on arithmetic. Each choice names the test that would overturn it.

---

## 1. Summary of choices

| # | Workload | Chosen | Main reason | Runner-up |
|---|---|---|---|---|
| W1 | Trade history | One table sorted by token, month partitions, closed months merged to one part | Every reader filters by token | Block-sorted table plus a token-sorted copy |
| W2 | Board and header | State written by the fold, with an active-set copy for the board | The board needs current values, not history | Aggregate views per token joined at read |
| W3 | Holders | Signed balance changes summed by the engine, every token | Durable, no read before write, no tracked set | Absolute balances written by the fold |
| W4 | Bars | 1-minute and 1-hour views; finer bars from trades | Sub-minute tables are the most expensive views measured on Solana | Bars computed and written by the fold |
| W5 | Recent blocks and reorganisations | Append-only rows a few blocks behind the head, plus a repair procedure | No cost on reads for an event never yet seen | Replacing tables with delete flags and FINAL |
| W6 | Raw data | Parquet archive, with a short hot tail in ClickHouse | The archive exists; raw has one reader | All raw in ClickHouse |
| W7 | Per-trader totals | Additive view keyed (token, trader, quote), no partition, lifetime | Sums need no state | Daily rollup with expiry |
| W8 | Search | Scan of two narrow columns | 1 million short strings is small | A copy sorted by lower-case symbol |

---

## 2. W1: trade history

Readers: tape, paging, sub-minute bars, creator marks, recount of one token. All filter by token (04e).

| | A. Token-sorted, month partitions (chosen) | B. Block-sorted table + token-sorted copy by view | C. Block-sorted table + token-sorted projection | D. Token-sorted, partitioned by a hash of the token |
|---|---|---|---|---|
| Sort key | `(token, block, log)` | `(block, log)` and `(token, block, log)` | `(block, log)`; projection `(token, block, log)` | `(token, block, log)` |
| Rows stored | 1x | 2x | 2x (inside the part) | 1x |
| Read by token | One granule per part that holds the token | Same, on the copy | Same, on the projection | Parts of one bucket only |
| Read by block range | Whole partition scan | Fast | Fast | Whole table scan |
| Insert cost | 1 part | 2 parts; a copy view cost 6 ms per insert on Solana (MEASURED) | 1 part, larger | One part per bucket touched: up to 16 parts per insert with 16 buckets |
| Merge cost | 1x | 2x | 2x | Lower per bucket |
| Reorg repair (delete by block) | Scan of the newest partition's `block_number` column | Cheap on the base, scan on the copy | Lightweight delete with projections needs a special setting on 24.8 and rebuilds them | Scan |
| Closed data | One part per month | One part per month, twice | Same | Never closes: every bucket stays active for good |
| Evidence | Token-sorted copy read 41 to 158 times fewer rows than the block-sorted table; block-range reads on it were 33 to 53 times worse; table 38.5% smaller (MEASURED, Phase 3) | Same measurement | Not measured | Not measured; rejected for the wallet tracker by its authors: "more parts per insert, no gain below about 1 billion rows" (DOC) |

**Choice: A.**

- Block-range reads of trades have no user (04e, section 3.1). The system's block-order needs are on the raw tables, which are block-sorted.
- B and C pay double storage and double merges for a read pattern nobody has. That is the Solana lesson read backwards: there the wrong order was the only one; the fix is not to keep both.
- D never lets data settle. A month partition becomes one part and stays that way.

**What would overturn it.** A product read that needs all trades in a block range (for example a chain-wide live feed read from the database rather than from the push). Then B.

**The known cost of A.** The reorg repair must find rows by block in a token-sorted table. It reads one column of the newest month. With trades sorted by token, a 30-day month of 100 million rows is roughly 100 to 200 MB of that column (ESTIMATE). That is acceptable for an event that has never been recorded.

---

## 3. W2: board and token header

Need: for about 300 tokens (board) or one token (header), the current price, counters, progress, graduation and holder figures, 2 to 4 seconds fresh.

| | A. State rows written by the fold (chosen) | B. Aggregate view per token, joined at read | C. Compute from trades at read (today) | D. Serve the board from the fold's memory only |
|---|---|---|---|---|
| What is stored | One current row per token, with the position it is valid for; a copy for active tokens | Sum, min, max, argMax states per token in an aggregating table | Nothing | Nothing durable |
| Board read | The active set (tens of thousands of rows) | The same, but merging states for every active token, then joins to holders and tokens | 7 days of all trades with FINAL, plus four other full scans: 7.7 million rows per call when measured (DOC) | A Redis key |
| Header read | One granule per part | Merge of one token's states | The token's whole history | Not available for inactive tokens |
| Ingest cost | One row per touched token per window | A view on every trade insert | None | None |
| Progress, stage, holder figures | In the row | Cannot be expressed as an aggregate of trades (holder figures come from transfers; progress from venue events) | Approximated | In memory |
| Restart | Read the active set once | Nothing to do | Nothing to do | Must rebuild memory from something: so a durable form is needed anyway |
| Correctness check | Recount one token from trades and compare | Same | It is the recount | None |

**Choice: A.**

- B looks attractive (no fold state) but only covers what is a pure aggregate of trades. Stage, progress and holder figures are not. It would end up as B plus a state table.
- C is the present design and the reason for this work.
- D is the right path for the live push and stays as such. It cannot be the only path: a restart needs a durable source, and inactive tokens need an answer.

**Why two tables in A.** `token_state` (all tokens, sorted by token) serves point reads. `token_board` (active tokens only) serves the list. One table cannot do both without growing the board read with every token ever launched (04f, `token_board`).

**What would overturn it.** If the active set is far larger than estimated (millions), the board read grows. Then narrow the board window from 7 days, or read only changed rows since the last poll.

---

## 4. W3: holders

Need: top 100 holders of any token; holder count, top-10 share and creator share for every token on the board.

| | A. Signed changes, summed by the engine (chosen) | B. Absolute balance per (token, holder), replacing | C. Memory ledger for a tracked set, snapshots of the top 100 (today) | D. Store every transfer, aggregate at read |
|---|---|---|---|---|
| Write needs to know the old balance | No | Yes: memory for every holder of every token, or a read before each write | Yes, in memory | No |
| Coverage | Every token | Every token, if memory allows | About 1,000 tokens (CODE) | Every token |
| Rows after merges | One per (token, holder) | One per (token, holder) | Up to 101 per tracked token | One per transfer: about 2 billion today (DOC) |
| Holders tab read | Sum over the token's rows; correct merged or not | Needs FINAL or argMax | Stored top 100 | Sum over every transfer of the token |
| Restart | Read one token's rows when it becomes active | Same | Replay every transfer from the launch block over RPC (CODE) | None |
| Reorg | Insert the opposite change | Write the old balance again (must be known) | Replay | Delete rows |
| Storage | 5 to 15 GB (ESTIMATE) | Similar | Small | About 90 GB for one reader (ESTIMATE: 2 billion rows at about 45 bytes) |
| Evidence | A per-trade guarded update on Solana succeeded for 0.5% of 4.5 million attempts a day: read-before-write does not hold up (MEASURED) | Same evidence, against | Indexer audit: "the most expensive persistence this loop does" | Solana raw archive: 597 GiB, one reader (MEASURED) |

**Choice: A**, with the holder FIGURES (count, top 10, creator share) kept in `token_state` by the fold from an in-memory ledger of the tokens active right now.

- The durable store never needs prior knowledge. That removes the tracked set, the catch-up, the snapshots and the wanted-set loop in one move.
- Memory is bounded by activity, and loading a token's ledger is one read of state (query K3), not a replay.

**What would overturn it.** If product needs "this wallet's transfers" or a transfer history view, D's table becomes a requirement and is added as an event table; A stays.

**Sub-choice: partitioning of `balances`.** None. A sum must meet in one partition. Splitting by a hash of the token (8 or 16 buckets) would lower merge sizes and the read floor, at one new part per bucket per insert. At 0.5 inserts a second that is 4 to 8 parts a second for a table expected to be 5 to 15 GB. Not worth it at this size. Revisit above about 1 billion rows.

---

## 5. W4: bars

Need: 14 resolutions from 1 second to 1 day, up to 2,000 bars per request, in quote units and (new) dollars.

| | A. Views for 1 m and 1 h; finer from trades (chosen) | B. Full ladder of views incl. 1 s (today, and Solana) | C. Bars computed and written by the fold | D. No stored bars; always from trades |
|---|---|---|---|---|
| Insert-time work | 2 views | 4 or more views. On Solana the four 1-second candle views take 8,119 of 10,171 seconds a day of view time (MEASURED) | None in the database | None |
| 1-second chart, 1,000 bars | 17 minutes of one token's trades | 1,000 stored rows | 1,000 stored rows | Same as A |
| 1-day chart, 2,000 bars | 48,000 hourly rows at most | 2.9 million 1-minute rows, or a higher rung | Stored | The token's whole history |
| Rebuild one token | INSERT SELECT from its trades | Same | The fold must replay | Nothing |
| Correct under any insert order | Yes (argMin and argMax by chain position) | Yes | Depends on the fold | Yes |
| Duplicate inserts | Would double sums: prevented by the insert token | Same. Today prevented by a memory set (CODE) | Replacing rows | No effect |
| Storage | 11 to 21 GB now (ESTIMATE) | More: the 1-second rung is the largest | Same as A | None |

**Choice: A.**

- The 1-second rung existed on Solana because trades there are sorted by slot, so "one token's last minutes" was expensive. With trades sorted by token it is a short range read. The reason for the table is gone.
- C moves bar logic into the fold and makes a rebuild a replay. Views keep the rule "everything derived from `trades` can be rebuilt from `trades` with SQL".
- D fails the long chart on a busy token.

**What would overturn it.** A token doing thousands of trades a second with users on 30-second charts of 2,000 bars (16.7 hours). Then add a 1-second or 10-second rung for that case only. Measure first.

---

## 6. W5: recent blocks and reorganisations

Facts: finality is 25 to 27 minutes behind the head (MEASURED). No reorganisation has ever been recorded; nothing measured them (CODE). The sequencer orders first come first served (DOC).

| | A. Append-only, written a few blocks behind the head; repair on reorg (chosen) | B. Replacing tables with a delete flag; tombstones; FINAL on reads | C. Database holds only finalized blocks; the last 27 minutes are served from memory |
|---|---|---|---|
| Normal read cost | None extra | Every read merges versions. On Solana this is where a tracker page's 173 ms of CPU goes (MEASURED) | Every read merges a database answer with a memory answer, in the API, which is a different process |
| Normal write cost | None extra | A version on every row; aggregates cannot subtract, so views double count unless every insert is exactly once anyway | None extra |
| Reorg handling | Stop, delete from the fork block, re-fold, rebuild the affected tokens' aggregates | Insert tombstones; aggregates still need a rebuild | Drop memory, re-read |
| Cost of a reorg | Minutes of stopped ingest; scan of the newest month's block column | Small for events; aggregates as in A | None |
| Complexity | One procedure, rarely run | Present in every query, always | Two sources in every read; 27 minutes of all data in memory, including bars and totals |
| Risk | The procedure is rarely exercised, so it can rot | Familiar pattern | A crash loses 27 minutes of serving state; the API cannot answer alone |

**Choice: A.**

- B does not avoid the repair: bars and totals are aggregates and cannot subtract a trade. So B pays the read cost always and still needs A's rebuild.
- C puts the newest 27 minutes, which are what a trading screen shows, outside the database.
- The repair in A must not rot. It is run on purpose in staging on a schedule (04j, test T3), and `reorg_log` records every real one.

**What would overturn it.** Measured reorganisations that are frequent (more than a few a day) or deep. Then raise `commit_depth`, and if that is not enough, B for the event tables.

---

## 7. W6: raw data

| | A. Parquet archive + hot tail in ClickHouse (chosen) | B. All raw in ClickHouse | C. No raw; re-fetch from the provider when needed |
|---|---|---|---|
| Storage in ClickHouse | 8 to 19 GB (ESTIMATE) | 100 to 150 GB (ESTIMATE; the handoff says 150 to 200 GB) | 0 |
| Re-decode the last few days | SQL on the tail | SQL | Provider calls |
| Re-decode old history | Read Parquet (slower, rare) | SQL | Provider calls; depends on the provider keeping history and on its limits |
| Depends on the provider for recovery | No | No | Yes. One key, free tier, 10-block cap today (CODE) |
| Extends the existing archive | Yes, by a batch export | Not needed | No |
| Evidence | | Solana raw archive: 597 GiB, one reader, 273 MB per page read (MEASURED) | |

**Choice: A.** The archive already exists and is validated. The only question was whether ClickHouse should hold a second full copy. It should not.

---

## 8. W7: per-trader totals

| | A. Additive view, lifetime, no partition (chosen) | B. Daily rollup with 90-day expiry + fallback to trades (today) | C. Position state per (token, trader) written by the fold |
|---|---|---|---|
| Top traders read | One row per trader | Up to 90 rows per trader, or the token's whole history beyond 90 days | One row per trader |
| Write | A view, no state | A view | The fold must hold or read every position: read before write |
| Profit method | Average cost from four sums, at read | Same | Any method, including exact lot matching |
| Evidence | | Two paths and a 90-day cliff (CODE) | Solana tracker: every correction re-reads the whole wallet (MEASURED) |

**Choice: A.** Average cost is what the product shows today and needs only sums. If exact lot matching is ever required, that is a wallet-ledger feature and belongs with the wallet page decision (04b, P2).

---

## 9. W8: search

| | A. Scan two narrow columns of `token_meta` (chosen) | B. A copy sorted by lower-case symbol | C. Token-gram bloom index |
|---|---|---|---|
| Read | About 1 million short strings, 20 to 30 MB uncompressed (ESTIMATE) | A key range for symbol prefixes; names still scan | Helps substring search, not prefix |
| Cost to keep | None | One more table and view | Index bytes on every part |
| Grows with | Tokens ever launched | Same, but the read does not | Same |

**Choice: A now, B when the token count passes about 5 million** or the search p95 passes its target. A is O(tokens) by design; that is stated, bounded, and has a named exit.

---

## 10. Alternatives for the whole architecture

| | Chosen | "Minimal change": keep the existing tables, add state | "Maximal": the unapplied Hood v2 design |
|---|---|---|---|
| Decoders | One fold | Two lanes with separate cursors and version schemes | Roles: ingest, fold, heal, enrich, audit |
| Event rows | Immutable | Versioned with delete flags | Versioned with tombstones |
| State | Written with its position | Added beside the old read paths | A `token_stats` table, not built |
| Reorg | Repair procedure | None today | Hash ring, block ledger, tombstones, "deep reorg" incident |
| Tables | 22 | About 20 plus new ones | About 30 |
| Risk | New code for the fold | Carries F5 to F14 of the audit forward | Large; none of it runs today |

The chosen design takes two ideas from the Hood v2 document (track the hash chain; treat `finalized` as the line below which a change is an incident) and leaves the rest.
