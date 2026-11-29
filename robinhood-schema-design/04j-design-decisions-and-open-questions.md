# Phase 4j: design decisions, risks and open questions

What was decided and why, what could be wrong, what must be tested before anything is built, and what needs an answer from someone else.

---

## 1. Decisions

Each decision has the evidence it rests on and the document that explains it.

| # | Decision | Rests on | Label of the evidence | Detail |
|---|---|---|---|---|
| D1 | Start from the requirements, not from `pulse_evm`. No table or column is carried over because it exists | Brief rules 5 and 6; two overlapping dead schema sets, one never applied | CODE | 04a |
| D2 | One database per chain, no `chain` column | A constant key column removes nothing | MEASURED (Solana tracker) | 04f section 1 |
| D3 | One process (the fold) decodes every selected log in block order and is the only writer of chain-derived tables | Two lanes with separate cursors and four version schemes today; trades dropped when their launch is unknown | CODE | 04c |
| D4 | Large tables are sorted by token first | 20 of 25 user-facing read patterns filter by token; none by block | Audit; Solana 41 to 158 times fewer rows on a token-sorted copy (MEASURED) | 04e, 04h W1 |
| D5 | Event rows are immutable: no version, no delete flag, no FINAL | FINAL is where Solana tracker page reads spend their CPU | MEASURED | 04h W5 |
| D6 | Current state is written by the fold, each row with the position it is valid for | State rebuilt from history is root cause 1 on Solana; the board reads 7.7 M rows per call here | MEASURED; DOC | 04h W2 |
| D7 | The board reads a separate small table of active tokens | A list read over a token-sorted table would grow with tokens ever launched | Design | 04f `token_board` |
| D8 | Holder balances are stored as signed changes for every token; no transfers table | Memory-only ledger for about 1,000 tokens today; read-before-write failed on Solana | CODE; MEASURED | 04h W3 |
| D9 | Bars are stored at 1 minute and 1 hour only; finer bars come from trades | 1-second views are 80% of view time on Solana | MEASURED | 04h W4 |
| D10 | Amounts are raw 256-bit integers; prices are stored per raw unit; decimals are applied in the API | Rows with unknown decimals are left out of bars and totals today; values above 2^128 are rejected | CODE | 04d, 04f section 1 |
| D11 | A trade's dollar rate is fixed at write time from this chain's own pools, previous closed minute | Dollars are computed at read time today and are 0 in every stored row | CODE | 04d 4.4 |
| D12 | Every trade stores both `trader` and `tx_from`; amounts are always gross with fee and tax beside | Three meanings of trader; gross and net mixed | CODE | 04d 4.1, 4.2 |
| D13 | Rows are written a few blocks behind the head; a reorganisation is repaired by a procedure | Finality is 25 to 27 minutes; no reorganisation has been recorded | MEASURED; CODE | 04c 3 and 6 |
| D14 | Writes are grouped in fixed 20-block windows with an insert token per table per window | Insert-once is a memory set re-seeded from storage today | CODE | 04c 5 |
| D15 | Raw data stays in the Parquet archive; ClickHouse keeps only blocks not yet exported | Solana raw archive: 597 GiB, one reader | MEASURED | 04h W6 |
| D16 | History is loaded by the fold in replay mode, not by SQL decoders | State depends on order; two decoders would diverge | Design | 04c 8 |
| D17 | Chain facts, RPC-derived facts and running state live in three tables with three owners | Today one `tokens` row mixes them and needs a read-back before every write | CODE | 04c 4 |
| D18 | Month partitions, closed months merged to one part, small granules on lookup tables, a bloom filter on the leading key | The read floor is parts times granule | MEASURED (61,105 rows to return one number, 173,928 times a day) | 04f section 1 |
| D19 | No table is built for a feature without a confirmed requirement: wallet page, pool pages, transfer history. (Cohort labels were confirmed on 2026-11-23 and are in version 1: D21) | Brief rule 4 | | 04b |
| D20 | Per-trader totals are lifetime sums; realized profit is computed at read with the present average-cost formula | 90-day rollup with a fallback today | CODE | 04h W7 |
| D21 | Cohort labels (sniper, bundler, insider) are stored as membership rows that record the result and the rule that produced it, for every launchpad. Whether a cohort could be judged is stored per token | Product decision 1 | Anand, 2026-11-23 | 04k, 04f `cohort_members` |

---

## 2. Rejected alternatives

Full comparison in 04h. One line each:

| Rejected | Because |
|---|---|
| Block-sorted trades with a token-sorted copy or projection | Double storage and merges for a read nobody has |
| Hash-bucket partitions on token | More parts per insert; data never settles |
| Aggregate views per token joined at read for the board | Stage, progress and holder figures are not aggregates of trades |
| Serving the board only from the fold's memory | A restart and inactive tokens need a durable source |
| Absolute balances per (token, holder) | Needs the old balance at every write |
| A transfers table | No reader |
| A full candle ladder with 1-second bars | Most expensive view measured; not needed with token-sorted trades |
| Bars written by the fold | A rebuild would be a replay |
| Replacing tables with delete flags and FINAL | Pays on every read, and aggregates still need the rebuild |
| Database holds only finalized blocks | The newest 27 minutes are what a trading screen shows |
| All raw data in ClickHouse | A second full copy with one reader |
| SQL decoders for the history load | Cannot produce ordered state; a second decoder |
| Carrying the unapplied "Hood v2" design | None of it runs; about 30 tables |

---

## 3. What the design leaves room for

Nothing here is built. Each can be added without changing existing tables, and without the chain, because the source rows are kept.

| Future need | How it is added | Source |
|---|---|---|
| A wallet's trades across tokens | A copy of `trades` sorted `(trader, block_number, log_index)`, filled by a view, back-filled by INSERT SELECT | `trades` |
| A wallet's totals per token | A copy of `token_trader_stats` sorted `(trader, token)`, back-filled by INSERT SELECT | `token_trader_stats` |
| A wallet's token balances | A copy of `balances` sorted `(holder, token)`, back-filled by INSERT SELECT of the sums | `balances` |
| Exact (lot-matched) profit per wallet | A wallet ledger. This is the Solana wallet tracker's problem; read its audit first (`wallet-tracker/`) | `trades` |
| A new cohort kind, or a better detector | A new enum value or a higher `detector_version` in `cohort_members`. No table change | Fold |
| Transfer history | An event table sorted by token, filled from the archive | Archive |
| Pool pages, liquidity history | Decode ModifyLiquidity, Mint, Burn into a pool events table | Archive (all PoolManager events are there) |
| A second EVM chain | A second database with the same DDL | |

---

## 4. Tests required before implementation

**Status 2026-11-24:** T1, T2, T3, T4, T6, T7, T8, T9 and T11 were run on ft-1 (ClickHouse 25.3) and pass, T1 only after a schema fix. Results: `05-ft1-test-results.md`. T5 and T10 wait for the new indexer and decoders. T14 is done for one token. T12 is done for one Pons V2 curve and, on 2026-11-24 (task T06d), for Uniswap v2 pairs. T13 was run on 2026-11-24 (task T06d): the tracking validates, the display definition is open.

Each test names what it would settle.

| # | Test | Settles | If it fails |
|---|---|---|---|
| T1 | Insert the same window twice with the same token, with `deduplicate_blocks_in_dependent_materialized_views = 1`; check `trades`, both candle tables and `token_trader_stats` | The whole idempotency model (04c 5.2) | Use the `ingest_log` guard as the primary mechanism and write the views' targets from the fold in the same window |
| T2 | Insert two different windows whose view output is byte-identical (for example the same single trade pattern); check neither is dropped | That the token, not the data hash, decides | Same as T1 |
| T3 | Run the reorg repair of 04g 5.1 on loaded data: lightweight deletes on `trades`, bar deletes, rebuild, compare with a clean load | The repair works and how long it takes | Fall back to alternative B of W5 for event tables |
| T4 | EXPLAIN and run TP1 and C3 with and without the bloom and min-max indexes, for a small and a large token | Two HYPOTHESES in 04f | Drop the index that does not help; the floor is then parts x granule without the skip |
| T5 | Run the fold for one chain day at 20-block windows; watch active parts per table and merge bytes | Section 4.2 and 5 of 04i | Widen the window to 50 blocks |
| T6 | `token_board`: TTL on a replacing table, read with FINAL, 100,000 rows, once per 2 seconds, including the 24-element hourly volume array | Board read cost (the compute part is already measured: 25 to 41 ms at 100,000 synthetic rows) | Read changed rows only and keep the list in the API |
| T7 | Sum of `Int256` through `SimpleAggregateFunction(sum, Int256)` across merges, with negative rows | `balances` arithmetic | Use two unsigned columns (in and out) and subtract at read |
| T8 | The column TTL on `blocks.hash` | A storage saving only | Remove the TTL |
| T9 | Create every table and view from `evidence/phase4/ddl/robinhood_v1.sql` | That the DDL executes, not only parses | Fix the statement |
| T10 | Load two archive folders through the fold and compare `token_state` with a recount from `trades` for every token | The fold's correctness | Fix the fold |
| T12 | Reserve accounting against the chain: for sample tokens of each market kind, compare `token_state` reserves with the contract's own figures at several blocks, across a graduation | Whether `liquidity_known` may be 1 for that kind. Done for 1 Pons V2 curve (matches to 1 wei). **Done for Uniswap v2 (2026-11-24, task T06d):** the last `Sync` equals the pair's `getReserves()` exactly on 6 pairs of the canonical factory, 33 sampled blocks, mints and burns included, 0 mismatches (`evidence/phase4/liquidity-check/pool_check_v2.txt`), so `liquidity_known` is 1 for a v2 pair from its first Sync on. Not done: Flap portal, more Pons curves, a sample across a graduation | Leave that kind as unknown |
| T13 | Define and validate a liquidity rule for v4 and v3 pools | Requirement R-V4LIQ. **Run 2026-11-24 (task T06d).** Rule: take the pool's in-range liquidity, price and tick from each Swap; a v3 Mint or Burn or a v4 ModifyLiquidity changes the liquidity when its range holds the tick; the two reserves are the pool's virtual reserves at that price. The three tracked figures equal the contract's exactly: 6 v3 pools, 29 sampled blocks, 24 of them after an in-range liquidity change; 6 v4 pools, 30 sampled blocks, 21 after an in-range change; 0 mismatches (`pool_check_v3.txt`, `pool_check_v4.txt`). What is NOT settled: virtual reserves are not the tokens a pool holds (on the 6 v3 pools they were 0.0003 to 191 times the pool's token balances), so whether this is the liquidity to show is the owner's choice | Liquidity stays unknown for those pools (`liquidity_known = 0`), which is the state today |
| T14 | Compare displayed liquidity, market cap and bonding % with Axiom on several tokens: a graduated token, a Flap token, a token quoted in USDG, a token quoted in a stock | Which definition to display. Done for 1 Pons V2 token: Axiom shows 2 x quote reserve including the virtual reserve | Adjust the API formula; storage is unaffected |
| T11 | Per-trader tape filter (TP3) on a median token, the busiest loaded token and a synthetic 20-million-trade token, for a light and a heavy wallet; repeat with a bloom filter index on `trader` | Whether the filter is acceptable on the token-sorted table (product decision 5) | Add the bloom index if it helps; consider a token-plus-trader copy only on measured need |

---

## 5. Risks

| # | Risk | Likelihood | Effect | Mitigation |
|---|---|---|---|---|
| R1 | Insert deduplication through views does not behave as assumed | HAPPENED in test T1 (2026-11-24): view targets without their own window double-counted a retry. Fixed in the DDL and re-tested, also across a restart, on 25.3 | Double-counted bars and totals after a crash | Closed for 25.3 with the setting on every view target. Recheck if the database is placed on 24.8. `ingest_log` stays as second guard |
| R2 | The reorg repair is rarely run and rots | Medium | A real reorganisation needs an operator | Scheduled run in staging (T3); `reorg_log`; the fold stops rather than writes wrong data |
| R3 | Reorganisations are more common or deeper than assumed | Unknown: never measured | Frequent stops | Measure from day one; raise `commit_depth` |
| R4 | The provider cannot deliver every selected log of every block in order at 10 blocks a second | High on the present plan (free tier, 10 blocks per call) | The fold falls behind | A dependency, not a schema matter: see O1 |
| R5 | Trades or holder pairs are several times my estimate | Medium | Storage and merges scale with it; the design does not change | Count from the archive before the load (04i section 8) |
| R6 | The active set is much larger than 100,000 tokens | Low to medium | The board read grows | Shorter window, or delta reads |
| R7 | Tokens with very many traders make the holders and top-traders reads large | Low for launchpad tokens | Slow tabs on a few tokens | Both are cached; a cap on rows scanned with a "top by volume" fallback |
| R8 | Decimals arrive late for many tokens after the load (millions of RPC calls) | High | Prices cannot be displayed for those tokens until resolved; no data is wrong | Enrich most recently active tokens first |
| R9 | A non-standard token breaks the transfer arithmetic | Certain for some tokens | Wrong holder figures for that token | `ledger_ok = 0` withholds them |
| R10 | The dollar rate rule (previous minute's median) is manipulable on a thin pool | Low | A wrong dollar value fixed into trades | Require a minimum pool depth and swap count per minute; carry the previous rate otherwise |
| R11 | Price by venue-specific rule (04d 4.3) is wrong for a venue whose event layout is not source-verified (the Pons curve) | Medium | Chart prices off by the fee | Verify the curve's source; one field's meaning is disputed between code and docs today |
| R12 | My estimates of this design's reads are optimistic | Medium | Slower than modelled | M5 and M6 in 04i before committing to targets |

---

## 6. Open questions

### 6.1 For product

Listed with their context in 04b section 6. In short:

| # | Question |
|---|---|
| P1 | ANSWERED: keep all three, every launchpad (`04k`) |
| P2 | ANSWERED: not in version 1 (`04k`) |
| P3 | ANSWERED: the venue's named beneficiary, falling back to the sender (`04k`) |
| P4 | ANSWERED: lifetime counters plus 24-hour volume; eligibility per board column (`04k`) |
| P5 | ANSWERED: yes, on the existing trades table; benchmark it (`04k`) |
| P6 | ANSWERED: all four kept (`04k`) |
| P7 | ANSWERED: as on Axiom, plus an Early Buyers tab (`04k`) |
| P8 | ANSWERED: as on Axiom, liquidity for every token, no pool pages (`04k`) |
| P9 | ANSWERED: launch or qualifying pool; tokenized stocks as their own type (`04k`) |

All nine are answered as of 2026-11-24.

### 6.1b Requirements created by the product answers (decoder work, not schema)

| # | Requirement | From | Until it is done |
|---|---|---|---|
| R-V4LIQ | A liquidity-change decoder and a validated liquidity rule for Uniswap v4 pools (and v3). v2 reserve accounting must not be applied to them. **Status 2026-11-24 (task T06d):** the decoder exists (v3 `Mint` and `Burn`, v4 `ModifyLiquidity`) and what it tracks is validated against the chain (T13). The rule is implemented with `liquidity_known = 0`. Open: the owner's decision whether virtual reserves are the figure to show, or the pool's held tokens (which the fold cannot follow without v3 `Collect` and `Flash`, not in the log selection, and per-range amounts for v4) | Decision 8 | Liquidity shows as unknown for tokens in v4 or v3 pools |
| R-V3TRADE | A trade decoder for Uniswap v3-style pools | Decision 9 | Tokenized stocks have price, holders and search, but no tape and no trade-based chart |
| R-ROUTERS | A versioned list of known router and forwarder addresses | Decision 3 | Flap trades through an unlisted router name the router as trader |
| R-COHORT | Detectors for sniper, bundler and insider on every launchpad; a way to identify the creator where the launch event names none | Decision 1 | Cohorts show as unknown where they cannot be judged |

### 6.2 Technical, for the team

| # | Question | Why it matters | My assumption |
|---|---|---|---|
| O1 | Which RPC provider and plan will the live fold use? | It must deliver all selected logs, with transaction senders, for every block in order. The present key is capped at 10 blocks per log call | A paid plan, or a streaming source such as the one used for the archive |
| O2 | Where will this ClickHouse run: a new node, or the Solana server? | Disk and merge headroom. The Solana server is 2 TiB and already busy | A separate server. 60 to 130 GB to start |
| O3 | May an outside price feed be used for ETH when no on-chain rate exists? | An outside feed cannot be reproduced in a replay | Only as a marked fallback (`usd_source = 'external'`) |
| O4 | What `commit_depth` is acceptable to start with? | Latency of polled reads against exposure to a replaced block | 8 blocks, as today, until measured |
| O5 | Should the live capture store every log, or only the archive's selection? | A venue added later needs its past events; outside the selection they must be fetched again from a provider | The archive's selection, from a versioned list |
| O6 | Is the archive's list of 49 contracts and 29 topics still right? The repo's table has 46 identifier addresses and 63 labels; the handoff says 42 | Completeness of history for launchpads | Reconcile the list before the load |
| O7 | Does every block carry the type-106 system transaction, and should those rows be kept in the raw tail? | About 10% of transaction rows | Keep them, so an export matches the archive |
| O8 | Is the Pons curve's fourth data word the creator tax? | Fee, tax and price for the largest launchpad | MOSTLY ANSWERED 2026-11-24: on one real curve it is a deduction from the quote amount that does not enter the reserve (2%, beside a 1% fee). Whether it goes to the creator is not shown by the event. Stored in `tax_raw`. Check more curves |
| O9 | Should the old `pulse_evm` data be migrated? | It holds partial history with the defects in 04a | No. Load from the archive |
| O10 | Migration numbering: the branch's 0190 to 0194 collide with other files on `dev` and `main` | A deploy-time hazard | A separate migration directory for the new database |

### 6.3 Could not determine in this phase

| Item | Why | What would settle it |
|---|---|---|
| Any measured performance of the proposed schema | No scratch ClickHouse: the testing cluster is stopped, Docker is not running, and downloading a ClickHouse binary was not permitted in this session | Permission to run a local ClickHouse, or to start the testing cluster, or a scratch database on any server |
| Exact trade, transfer and holder-pair counts | I have no credentials for the archive | One aggregate over the archive (04i section 8) |
| Real request rates on this chain | No production deployment with metrics | Metrics after launch |
| Reorganisation history | Never recorded | `reorg_log` after a month |

---

## 7. Checklist against the brief's rules

| # | Rule | Met by |
|---|---|---|
| 1 | Existing code is a reference, not a specification | 04a, 04b |
| 2 | Challenge every query and job | 04b sections 2 and 3: 28 use cases and 26 jobs classified |
| 3 | Do not preserve functionality because it exists | 04b 5.3: removed list |
| 4 | No tables for workloads without a requirement | D19; 04f section 5 |
| 5, 6 | Ignore the dead schema; design from scratch | D1 |
| 7 | Learn from all three Solana phases | Evidence column in 04f section 1 and in section 1 above |
| 8 | Do not repeat the sorting-key mistakes | D4; 04e 3.1 |
| 9 | Do not ignore part counts and granularity | D18; 04i section 5 |
| 10 | Do not rebuild historical state in normal processing | D6; 04c 5.4 and 7 |
| 11 | Define ownership of every fact | 04c section 4 |
| 12 | Do not duplicate without justification | 04c section 4, last column |
| 13 | Optimize for actual access patterns | 04e |
| 14 | Evaluate ingestion, storage, reads and merges together | 04h tables; 04i |
| 15 | Preserve correctness and recovery | 04c sections 5 to 8 |
| 16 | No production changes | Read-only sessions only. `EXPLAIN SYNTAX` and queries over empty typed inputs; nothing created |
| 17 | Do not implement the schema yet | Nothing created anywhere. DDL exists as a file |
| 18 | Separate measured, estimated and hypothesised | Labels in every file; 04i states that no figure of this design is measured |

Also from the brief: the old "1,100 times" claim is not used anywhere (the validated range, 41 to 158 times, is). The "82% repeated work" figure is not used.
