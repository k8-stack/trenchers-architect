# Base (chain 8453) data platform: final report

| Field | Value |
|---|---|
| Purpose | Close the Base program: say what is verified, unverified, accepted and blocked, what was wrong, what replaced it, and what needs Anand |
| Summary | The Base indexer, schema and read API are rebuilt on `evm-fold` and run on ft-1 against real Base blocks. The data checks pass except 2 Clanker tokens (fixed in code, not yet re-checked on ft-1). Not verified: production-scale speed (needs a paid RPC), live push latency, backfill and hand-over (needs the archive), schema benchmarks BM-1 to BM-10 (never run), Base trading on a real fork. Nothing was done to production |
| Status | FINAL, with four items pending (section 8): R09, R10, redeploy plus re-run of the data checks, the 6 h reorg watch |
| Owner session | closing documentation session (sub-session of the main orchestrator) |
| Last updated | 2026-11-26 |
| Sources | PROMPT.md (sections 8, 11, 12), MASTER-TRACKER.md, PROGRESS.md, DECISIONS.md, decisions.json, open-items/OPEN_ITEMS.md, audits/*.md, design/*.md, benchmarks/BASE_CHAIN_WORKLOAD.md, review/*.md, evidence/phase5/*, evidence/phase8/*, orchestration/status/*.json; code read from `origin/feat/base-v3` (tip 35d32b5269) with `git show`; read-only looks at ft-1 on 2026-11-26 between 16:55 and 17:00 IST (deployments, node memory, table sizes, one `/base/board` call) |
| Open questions | 1. Which paid RPC and what monthly budget (Anand)? 2. When is the other engineer's archive complete (D3-5)? 3. Dense or topic-filtered archive (D3-2 rule versus workload numbers, section 9)? 4. Who owns the Robinhood wrap bug B-P20-01? |
| Next actions | Finish the four pending items (section 8). Then follow runbooks/ROLLOUT_PLAN.md. Nothing goes to production before Anand approves |

Labels. MEASURED = counted from the chain or from ft-1. ESTIMATE = derived by a formula. VERIFIED = shown by evidence (a file, a query result or a CI run). UNVERIFIED = built but not proven. ACCEPTED = a limitation that was decided and recorded. BLOCKED = cannot proceed without an outside input.

## 1. The answer

| Question | Answer |
|---|---|
| Is the Base data platform built? | Yes, on a test lane. 44 of 46 tasks are merged into `feat/base-v3` (PROGRESS.md); R09 is running and R10 waits for it |
| Is it correct on real data? | Mostly. On ft-1, 34,100 contiguous blocks gave 2,969 trades with 0 duplicates, bars and trader totals equal to the trade count, and a launch event for all 158 launchpad tokens (evidence/phase5/data-checks-2026-11-26.txt). Two Clanker tokens differed from a recount. The fix is merged (PR #5136) but not re-checked on ft-1 |
| Is it fast enough for production? | Unknown. The free public RPC gives about 3 blocks a second against the 5 needed. The fold is 186,648 blocks (10.4 h) behind the head, MEASURED 2026-11-26 16:59 IST. Speed, head lag and live latency can only be measured with a paid RPC |
| Does it have history? | No. It runs from block 62,270,650 forward. Full history needs the other engineer's archive (D3-5). Nothing was downloaded |
| Was it compared with the old Base database? | There is none. Base never had data in any ClickHouse (audits/END_TO_END_AUDIT.md). The planned "old versus new" check is replaced by a recount against the chain, which is not yet done |
| Can it go to production? | Not yet. Needs: paid RPC, archive and backfill, read-only ClickHouse user, sized nodes and disk, a rerun of the checks on a redeployed image, monitoring, Anand's approval |

Verified, unverified, accepted, blocked in one table:

| State | Items |
|---|---|
| VERIFIED | Audits (item 1); two independent reviews exist (item 7); schema applied and tested on real ClickHouse (item 2, schema part); crash, restart, retry on fixtures and on ft-1 (item 3, except R09); 13 of 14 API routes on ft-1 and `/base/board` after P30 (item 5, routes) |
| UNVERIFIED | Schema benchmarks BM-1 to BM-10; reorg behaviour on the live fold; resource use at head; recount against the chain; Base trading on a fork; documentation followed by a second engineer |
| ACCEPTED | D5-1 (tokens on v2, v3, Aerodrome, Slipstream shown but not tradable here); D5-2 (Flap trading refused on Base); CR-09 (all-logs raw capture on the test lane); B-P20-03 (shared statements better for Robinhood); B-R07-03; BR-22. Recorded by the orchestrator under D0-4; Anand has not signed them. `open-items/ACCEPTED_LIMITATIONS.md` is still empty |
| BLOCKED | Archive, backfill and hand-over (waits for the other engineer, D3-5); live push latency and reliability (waits for a paid RPC); Base Flap trading (waits for a Base fork test, B-P28-01) |

## 2. Success items (PROMPT.md section 11)

### Item 1. A complete audit of the existing Base indexer, schema and queries: VERIFIED

Seven audits exist: audits/INFRASTRUCTURE_AUDIT.md, ARCHIVE_AND_REPLAY_AUDIT.md, CURRENT_SCHEMA_AUDIT.md, INDEXER_CORRECTNESS_AUDIT.md, QUERY_WORKLOAD_AUDIT.md, API_AND_FRONTEND_AUDIT.md, END_TO_END_AUDIT.md. They produced 84 defects and findings, each with a row in open-items/OPEN_ITEMS.md. Spot checks: `config.rs:160` default chain is robinhood, `evm_indexer.rs:302` hard-codes `pulse_evm`, `read.rs` is byte-identical to the Robinhood file (md5 9cc83cf6), 0 dedup tokens. Caveat: ARCHIVE_AND_REPLAY_AUDIT.md part B was folded into the design phase and has no separate report.

### Item 2. A workload-driven schema with benchmarks proving it beats the old one: schema VERIFIED, benchmarks UNVERIFIED

| Part | State | Evidence |
|---|---|---|
| Base workload measured | VERIFIED | benchmarks/BASE_CHAIN_WORKLOAD.md, about 21,000 public RPC calls, evidence/phase2/ |
| Schema designed from it and reviewed | VERIFIED | design/*.md; review/REVIEW-1-design.md (PASS WITH FIXES, 24 findings, 0 critical) |
| Schema applied | VERIFIED | `migrations/clickhouse-base/0001` to `0012` on the branch; 0001 to 0011 applied on ft-1: 30 tables, 11 quote assets (evidence/phase5/migrate-base-2026-11-26.log) |
| Real ClickHouse tests, both schemas | VERIFIED | run 45705973317: 36 of 36 on Robinhood and on Base schema (integration build, f2f3734496); R04 gate run 45766804587 36 of 36 on both |
| Benchmarks BM-1 to BM-10 (parts, state write rate, balances merge, pool_state, bloom index, search, top traders, checkpoints, codecs, 90-day disk) | UNVERIFIED | Never run. P20 records that no statement was measured on ft-1 (B-P20-04). Every rows-read figure in design/QUERY_DESIGN.md is an ESTIMATE |
| "Beats the old one" | UNVERIFIED | No old Base database exists to compare. Proxy evidence is from Robinhood: the old board read 8.4 M rows in 54 s, the new design targets under 150 ms (MEASURED on Robinhood, not on Base) |

Note on numbering. The design numbered 0010 as the `raw_logs` bloom index and 0011 as `pool_state` (both held back, D4-3). The code uses 0010 for the dedup window of 100,000 and 0011 for trader stats flags (B-P19-02). 0012 adds the `unknown` trader step.

### Item 3. Indexer and decoders proven under retries, crashes and reorgs, real ClickHouse tests gating CI: PARTLY VERIFIED

| Part | State | Evidence |
|---|---|---|
| Dedup tokens, window-size change, retry | VERIFIED | Every insert token carries start, end and epoch (REVIEW-2 verified list); dedup window 100,000 on every table (0010) |
| Crash mid-window and restart | VERIFIED on fixtures and ft-1 | CI Base-profile test (R08) on four windows; R02 fixed a double write (run 45702613460); R06 fixed an orphan balance row; ft-1 force kill (evidence/phase8/restart-test.txt): blocks 52,940 before, 53,260 after, 0 duplicates, contiguous |
| Restart on the Clanker launch window | NOT YET | R09 running. Run 45802286040 shows token_state and token_board differ after a restart on block 62,286,851 |
| Real ClickHouse gate with the Base chain profile | PARTLY | `tests/fold_clickhouse_base.rs` (R08, PR #5140) proves its checks can fail (mutants). Its kill-restart step is red until R09 merges. The last fully green integration build is bbceca1645 (PROGRESS.md); the tip 35d32b5269 adds the red step. I did not open that run |
| Fixtures for Aerodrome v2, Slipstream, PancakeSwap v3 in that gate | NOT YET | R10 (waits for R09). These venues carry about 60 percent of v3-style swaps (P17) |
| Reorg correctness | UNVERIFIED live | Repair code exists and its restart safety was read and checked (B-R06-01). 0 reorgs seen in 959 head blocks (MEASURED, phase 2); the 6 h watch is running (section 8). Deep-reorg, Redis-drop and socket-drop tests were never done (B-INH-10) |

### Item 4. A complete raw archive and a measured parallel backfill with a clean hand-over to live: BLOCKED

| Part | State | Why |
|---|---|---|
| Raw archive | BLOCKED | Anand 2026-11-25 (D3-5): another engineer is backfilling all of Base. Blob `base/v1/pass1/` is a launchpad-only extract (194 addresses, 10.56 GB, blocks 19.0M to 48.31M, 28 of 43 folders complete, no pool swaps, no receipts). It cannot be replayed (B-ARC-01, B-ARC-02) |
| Parallel backfill, measured | BLOCKED | Tooling exists: `base-fold-backfill-job.yaml` with phases registry, prices, backfill_trades, build_state, plus the `scripts/hood/*` set. Never run on Base. No backfill time is measured |
| Hand-over to live | BLOCKED | Never run. Open: replay windows carry no transaction rows (B-P18-01, B-R04-01) |
| Cold start from head | VERIFIED (workaround) | P29 pool seed (PR #5124): `evm-fold` in mode `seed_pools` reads pool creation events. On ft-1 it ran only for the v4 PoolManager and the last hours (D6-4 to D6-6) because free RPCs cap `eth_getLogs` at 10 to 100 blocks |

### Item 5. API and trading reads on the new database, compared with the old one: routes VERIFIED, comparison N/A, trading UNVERIFIED

| Part | State | Evidence |
|---|---|---|
| Read routes on `base` | VERIFIED | 13 of 14 probes answered on 2026-11-26 (evidence/phase5/api-routes-2026-11-26.txt). Unknown values stay null (for example holders `count: null`). `/base/board` returned 502 (legacy statement, B-DEP-04); P30 fixed it (PR #5120). Re-probed on the deployed image acba4dc: HTTP 200 in 0.9 s (MEASURED by me, 2026-11-26 about 17:00 IST, one call, through a port-forward) |
| Comparison with the old database | N/A | There is no old Base data. Replaced by a recount against the chain: NOT DONE (UNVERIFIED) |
| Trading reads on the new database | VERIFIED in tests | P21 (pool choice by liquidity, up to 64 pools), P26 (constants from the Base profile), P09 (L1 fee in the quote bound). Unit tests only |
| Trading on a real Base fork | UNVERIFIED | No `BASE_FORK_RPC_URL` in CI. Flap trading on Base is refused (`BASE_FLAP_FORK_PROVEN = false`, D5-2) |
| Tokens on v2, v3, Aerodrome, Slipstream | ACCEPTED | Shown with full data, marked not tradable (D5-1). Routing them is new money-path work (B-P21-01) |
| Frontend | VERIFIED in CI | trenchers_fe PRs #13615 and #13616; Hood FE checks green on `base-v3-fe` (run 45638257596). Not run against ft-1 by a person |

### Item 6. Live push with measured latency, reliability and recovery: BLOCKED and UNVERIFIED

The live task on ft-1 is switched off (`ST_EVM_FOLD_LIVE=0`). P24 fixed the case where the live path dropped every Base v4 swap (B-FIX1-01), proven by two unit tests on a real Base swap. No latency, 6 h reliability, Redis outage or socket drop run was done. It needs a paid RPC with a WebSocket (D6-3, D3-6). `design/REALTIME_PUBLISHING_DESIGN.md` is still an empty stub.

### Item 7. Independent reviews passed, with a report separating verified, unverified, accepted, blocked: VERIFIED (this file)

| Review | Verdict | Findings | Closed |
|---|---|---|---|
| review/REVIEW-1-design.md | PASS WITH FIXES | 24: 0 critical, 7 high, 11 medium, 6 low | BR-01 to BR-06, 08 to 12, 14 to 17, 20 tasked into P19, P20, P23 (merged). BR-21 fixed (ft-1 is 25.3.8), BR-22 accepted. Open: BR-07 (reorg depth, watch running), BR-13 (month merge job, runbook), BR-18, BR-19, BR-23, BR-24 |
| review/REVIEW-2-code.md | PASS WITH FIXES | 10: 0 critical, 1 high, 3 medium, 6 low | CR-01, 07, 10 in R03; CR-02, 04 in R04 (gate 45766804587); CR-03, 05, 06, 08 in R05; CR-09 accepted. A sibling of CR-05 was found and fixed in R06 |

Not done: a second independent read of the code after these fixes (resume step 5 in MASTER-TRACKER.md). Fixes are confirmed by CI, not by a second reviewer.

### Item 8. Documentation another engineer can follow without this conversation: WRITTEN, UNVERIFIED

Written now: this report, runbooks/TESTING_CLUSTER_RUNBOOK.md, runbooks/ROLLOUT_PLAN.md, README.md. Nobody else has followed them. Still stubs: ROADMAP.md, design/INDEXER_DESIGN.md, design/ARCHIVE_AND_REPLAY_DESIGN.md, design/REALTIME_PUBLISHING_DESIGN.md, open-items/ACCEPTED_LIMITATIONS.md (section 9).

## 3. Quality gates (PROMPT.md section 8)

| Gate | State | Evidence or reason |
|---|---|---|
| Correctness | VERIFIED, 2 tokens open | ft-1 data checks (table in section 4); CI Base invariant test with mutants (R08). Clanker fix R07 not yet re-checked on ft-1 |
| Idempotency | VERIFIED | 0 duplicate (block, log_index) on ft-1 (C1b); restart test 0 duplicates; R02 fix proven by gate run 45702613460 |
| Duplicate handling | VERIFIED | Dedup window 100,000 on 24 tables (0010); insert tokens with window end; `deduplicate_blocks_in_dependent_materialized_views = 1` (REVIEW-1) |
| Retry behaviour | VERIFIED on 3 of 4 windows | R08 stored-but-reported-failed retry test passes; the Clanker window waits for R09 |
| Partial-failure recovery | VERIFIED except R09 | Kill tests in CI (AfterSend, BeforeSend); ft-1 force kill (restart-test.txt); R06 |
| Reorg correctness | UNVERIFIED live | See item 3. 0 reorgs in 959 head blocks (MEASURED). Watch running |
| Backfill completeness | BLOCKED | Item 4 |
| Backfill to live hand-over | BLOCKED | Item 4 |
| Physical read cost | UNVERIFIED | BM-1 to BM-10 not run; all rows-read figures are ESTIMATES |
| Write amplification | UNVERIFIED | `token_state` and `token_board` write rate (BM-2) not measured. Disk per block is MEASURED (section 5) |
| Resource use | UNVERIFIED | Fold memory at head over time was never recorded. Node memory MEASURED 80 percent at 16:57 IST (stop rule is 90). Fold limit is 1,536 Mi; the fold registry grew to 6.7 GiB on Robinhood (B-INH-03), so the limit is a risk until the active-set boot (P20, R-23) is measured |
| API compatibility | VERIFIED for routes | Section 2 item 5. Comparison with the old database N/A |
| Trading-path correctness | UNVERIFIED on chain | Unit tests only; Flap refused; no fork test |
| Live publish latency and recovery | BLOCKED | Item 6 |
| Documentation completeness | PARTLY | Item 8 |

## 4. Data checks (PROMPT.md section 8), run on ft-1 on 34,100 blocks 62,270,650 to 62,304,749 (evidence/phase5/data-checks-2026-11-26.txt)

The image deployed now (acba4dc) does not contain R07 (checked with `git merge-base --is-ancestor`). The image at 15:10 is not recorded; the Clanker failure fits an image without R07.

| # | Check | Result | Notes |
|---|---|---|---|
| 1 | Trades stored equal trades decoded; 0 duplicate keys | PASS: 2,969 = 2,969; 0 duplicates | C1, C1b |
| 2 | Bars and trader totals carry exactly the trade count | PASS: 2,969 = 2,969 = 2,969 | C2, C2b |
| 3 | Token state equals recount for every traded token | FAIL on 2 tokens (state 0 trades, recount 1) | Both are Clanker launches where the swap comes before the launch event in one transaction (B-CHK-01). Fixed in R07 (PR #5136), not re-checked |
| 4 | Holder counts equal positive balances minus exclusions | 156 of 158 PASS; 2 Clanker fail, same cause | The evidence file shows three earlier attempts: one query error, one syntax error, and one with 49 differing tokens because the Flap Portal address was compared as text instead of FixedString. The last ("typed") run gives 2 |
| 5 | Every launchpad token under its launchpad with a launch event | PASS: 158 of 158 (doppler 72, flap 47, clanker 22, zora 13, o1 3, virtuals 1) | The first query counted 46 "without launch event"; those are pool tokens registered at first trade (R-01), not launchpad tokens. The refined query returns none |
| 6 | No known router appears as a trader | UNVERIFIED on ft-1. Zero-address trader: PASS (0) | The query's router column is `countIf(trader = tx_from AND 0)`, which is always 0, so it proves nothing. A working query is in the runbook (section 7). The CI test covers it on fixtures |
| 7 | No unknown value stored as zero | PASS: 0 trades with `usd_source = none` and a non-null rate; 2 unpriced trades hold NULL | C7 |
| 8 | Blocks after hand-over contiguous, each once | PASS: 34,100 blocks = 34,100 distinct = span. Again after the restart test: 53,260 = 53,260 = span | C8, restart-test.txt. There was no hand-over (no history) |
| 9 | Old database versus new on the overlap | N/A | No old Base database. Replacement (RPC recount of sample blocks): NOT DONE |

Restart test detail (evidence/phase8/restart-test.txt, force kill with grace 0): before the kill 5,464 trades stored and 5,463 logged; after the restart 5,515 and 5,515, 0 duplicates. The one-row difference before the kill fits a window in flight; it was not separately proven. The tracker line "trades = logged" holds after the restart.

## 5. Measured numbers

### Chain (benchmarks/BASE_CHAIN_WORKLOAD.md, public RPC, 2026-11-25)

| Quantity | Value | Label |
|---|---|---|
| Block time | 0.2 s since block 53,556,127 (2026-11-05 18:00:01 UTC); 2 s before | MEASURED |
| Per second now | 110 transactions, 432 logs, 20.5 swap logs | MEASURED, 988 blocks |
| Per day | 9.51 M transactions, 37.5 M logs, 1.77 M swaps (trades) | MEASURED, 19 days sampled |
| New pools a day | 3,068 mean (2,070 to 5,338); v4 `Initialize` 2,699 | MEASURED, whole days |
| New launchpad tokens a day | 1,988 mean (1,086 to 3,760) | MEASURED |
| Reorgs | 0 in 959 head blocks, rechecked at 30 s, 5 min, 30 min | MEASURED (not proof of zero) |
| `safe` and `finalized` lag | 40 s and 28.5 min median | MEASURED |
| Trader attribution | known routers explain 19 percent of swaps; recipient equals `tx.to` for about 50 percent; 76 percent go through unlisted contracts | MEASURED |
| Slipstream-style factories | about 47 percent of swaps | MEASURED |
| L1 fee share of fee | 0.1 percent now | MEASURED |
| Dense raw archive | 1.64 GB a day (2.27 GB with calldata), compressed | ESTIMATE |
| Full history | 8.3 G transactions, 30.5 G logs, 1.37 TB (2.07 TB with calldata) compressed, plus or minus 25 percent | ESTIMATE |
| Public RPC budget at head | 5 to 10 requests a second | ESTIMATE |

### ft-1 test lane (2026-11-26)

| Quantity | Value | Label |
|---|---|---|
| Free public RPC throughput | about 3 blocks a second against 5 needed (72 windows in 4 min); average 2.6 blocks a second from 11:13 to 17:00 IST | MEASURED |
| Fold position | block 62,324,339 against head 62,510,987: 186,648 blocks, 10.4 h behind | MEASURED 16:59 IST |
| Raw storage in ClickHouse, all logs captured | 53,860 blocks: `raw_logs` 5.21 M rows 154 MiB, `raw_transactions` 1.19 M rows 158 MiB; about 6.1 KB a block, 2.5 GiB a day | MEASURED, extrapolated to a day: ESTIMATE |
| Trades stored | 5,594 in 53,860 blocks (0.10 a block) | MEASURED. Far below 4 swaps a block on chain because most pools are unknown on a cold start (B-DEP-02) and tokens register at first trade (R-01). Do not extrapolate |
| Disk | 231 GiB free of 503 GiB, shared with Robinhood and BNB | MEASURED |
| Node memory | 80 percent (12.3 GiB of 15.5 GiB) with ClickHouse, Robinhood, BNB and Base lanes running | MEASURED 16:57 IST |
| Pool seed on drpc | about 0.6 calls a second, 6 rate-limit restarts, 74,500 v4 blocks in 21 min | MEASURED (D6-6) |
| Free RPC limits | see runbook section 3 | MEASURED |
| CI | real ClickHouse 25.3: 36 of 36 on both schemas | MEASURED (run 45705973317) |

## 6. What was wrong in the old Base design and what replaced it

Verdict (audits/END_TO_END_AUDIT.md): Base had no working data platform. It was the Robinhood indexer with `ST_EVM_CHAIN=base`, writing into Robinhood's database, never deployed, with no data anywhere except a partial launchpad-only archive.

| Old design (finding) | Replacement | State |
|---|---|---|
| Base is an instance of the old `evm-indexer`, database `pulse_evm` hard-coded (B-IDX-01) | `evm-fold` made chain-generic: a `FoldChain` profile chosen by `ST_EVM_CHAIN`, database `base`, raw database `base_raw` (P01, P02) | VERIFIED |
| One database for all chains (B-SCH-01) | Own database `base` (24 tables with a dedup window, 30 objects with views), 12 migrations in `migrations/clickhouse-base/` | VERIFIED |
| No insert dedup token, no reorg handling, checkpoints without hashes (B-IDX-02 to 05) | Window tokens with epoch, real hashes, reorg undo and repair, restart guard | VERIFIED on fixtures |
| Most Base venues not decoded (B-IDX-06); about 47 percent of swaps from unlisted Slipstream-style factories | v4, v3, v2, Aerodrome v2, Slipstream, Pancake, Sushi and the unlisted factories; venue from the pool's factory (P03, P05, P17) | VERIFIED on fixtures. Aerodrome, Slipstream, Pancake fixtures in the Base gate wait for R10 |
| Launchpads missing | Zora, Clanker v4 and v5, o1, Doppler, Flaunch, Virtuals, Flap (P04, P13, P22) | VERIFIED: 158 of 158 on ft-1 |
| Pool trades with unknown decimals vanish from derived data (B-IDX-07, B-SCH-04) | Trades stored with flags; derived tables fed from the same row | VERIFIED (C2) |
| Trader rule by router list (B-IDX-08); lists explain 19 percent | Rule from data: not zero, router, pool, `tx.to`, contract, unknown hop; then beneficiary, token Transfer party, ERC-4337 sender, `tx.from`; deposit transactions excluded (P07, P18, R04) | VERIFIED on fixtures; ft-1 router check vacuous (section 4) |
| No dollars, 3 quote assets (B-IDX-09, 11) | 11 quote assets, per-minute on-chain USD book, unknown stays NULL (P06, P14, 0004) | VERIFIED (C7) |
| L1 fee not stored (B-IDX-10); fee bound wrong (B-TRD-01 to 03) | `raw_transactions.l1_fee_wei` with `l1_fee_known`; quote bound includes L1 once (P09) | VERIFIED in tests |
| Unknown shown as zero (B-SCH-07) | NULL plus `*_known` flags, API returns null (0004, 0007, R03) | VERIFIED (C7, API probes) |
| Reads scan whole tables: board 8.4 M rows in 54 s, 170k to 260k rows for an 8-trade token (B-QRY-01 to 04, Robinhood proxy) | Token-first keys, month partitions, 512-row granules, per-token state, bounded statements (P19, P20) | Design VERIFIED by review; speed UNVERIFIED (no benchmarks) |
| No raw layer (B-SCH-12) | `base_raw` and hot tail tables | VERIFIED for the tail; archive BLOCKED |
| No rate limiter, no probes (B-IDX-13, 15) | `ST_EVM_RPC_MAX_RPS`, `/livez`, `/readyz`, `/metrics` | VERIFIED |
| Registry and pools capped at Robinhood sizes; trading reads at most 8 pools (B-INH-05) | Read up to 64 pools, ranked by 24 h volume (P21) | VERIFIED in tests |
| Time rules in blocks, wrong across the 2 s to 0.2 s switch (B-W-05) | Rules in milliseconds with block-time eras (P23) | VERIFIED in tests |
| No API, no frontend, no live relay (B-API-01, 02) | `base-api` with 14 routes, chain-aware frontend, relay test (P11, P15, P30, F01) | VERIFIED for routes |

## 7. What needs Anand

| # | Item | Why | Cost or options | Recommendation |
|---|---|---|---|---|
| 1 | Paid RPC with WebSocket, archive `eth_getLogs`, JSON-RPC batches, 5 to 10 requests a second | Free endpoints give 3 blocks a second, refuse batches or `getLogs`, or cap ranges at 10 to 100 blocks. Without it: no head lag, live latency, reliability or seed measurement | Price not known (no quote requested). A node is the alternative | Buy one provider for testing first, then size production from the 24 h run. Purchases need Anand (D0-4) |
| 2 | Archive and backfill | D3-5 parked it. The workload numbers say dense costs 2.8 to 5 times the topic-filtered set (D3-2 rule: dense only if within 1.5 times), yet the other engineer backfills everything | Dense 1.64 GB a day, 1.37 to 2.07 TB for full history (ESTIMATE) | Tell the program when the backfill is complete and where it is. Then audit it, load into `base_raw`, run the hand-over |
| 3 | Bigger disk or a dedicated ClickHouse | ft-1 has 231 GiB free, shared. Raw capture alone is about 2.5 GiB a day (MEASURED rate). A 90-day hot tail is about 220 GiB, history needs 1 to 2 TB | Disk or node purchase | Keep a 7-day hot tail in ClickHouse (about 17 GiB), history in Blob. Needs sizing from the first 24 h run |
| 4 | Production rollout approval | Hard rule: production is read-only for the program | See runbooks/ROLLOUT_PLAN.md | Approve only after the pending items and a clean re-run of the checks |
| 5 | B-P09-01, pre-existing, all EVM chains | No code path creates an `OrderKind::Fee` order, so the platform fee transfer is never sent and `evm_fee_ledger` rows stay owed. Not caused by the Base work | Fee revenue not collected | Separate task outside Base data scope. Decide owner |
| 6 | B-P20-01, Robinhood wrap bug | In `feat/hood-v3`, `token_trader_stats.received_quote_raw = toUInt256(quote - fee - tax)` wraps to about 2^256 when fee plus tax is above quote. Fixed for Base in migration 0011 (FIX4). Robinhood's `robinhood` database still has it | Wrong trader totals on Robinhood | Hand to the Robinhood owner with the 0011 text |
| 7 | Sign the accepted limitations | Decisions were taken under D0-4; accepting a correctness limitation is on the "ask Anand" list | D5-1, D5-2, CR-09, B-P20-03 | Confirm or reject; then fill ACCEPTED_LIMITATIONS.md |

## 8. Pending at time of writing (2026-11-26, about 17:00 IST)

These four items were still running or waiting. Update this section when each closes. Do not treat the verdicts above as final for these.

| Item | State now | What closes it | Evidence to add |
|---|---|---|---|
| R09: Base restart on the Clanker launch window | RUNNING (task R09, tries 1, no PR yet). Target: after a force restart on block 62,286,851, `token_state` and `token_board` equal a clean write | PR merged into `feat/base-v3`, Base-profile gate green (the `fold_clickhouse_base` step of `hood-fold-clickhouse`) | Gate run URL |
| R10: Aerodrome v2, Slipstream, PancakeSwap v3 fixtures | PENDING, waits for R09 | Real fixtures committed and folded in the Base-profile gate | PR and gate run URL |
| Redeploy and re-run of the data checks | NOT DONE. ft-1 runs image acba4dc (run 45784697759), which lacks R07 and R08. Migration 0012 is NOT applied on ft-1 though that image contains R04 (see runbook section 10) | Apply 0012; build an image from the green tip; redeploy; run the checks of runbook section 7 on a fresh span; expect check 3 and check 4 to pass for the 2 Clanker tokens; re-probe the 14 routes | New file `evidence/phase5/data-checks-<date>.txt` |
| 6 h reorg watch (BR-07) | RUNNING. Started 2026-11-26 16:53 IST, ends about 22:53 IST. `evidence/phase8/reorg_watch.jsonl` was empty at 16:56 (it writes a progress line every 10 minutes and a line for every replaced block) | File ends with an `event: done` line. `replaced: 0` supports commit depth 8 blocks (1.6 s); any replaced block gives the depth to set | The finished `reorg_watch.jsonl` |

## 9. Inconsistencies found between documents

| # | Where | What | Effect |
|---|---|---|---|
| 1 | MASTER-TRACKER.md header and stage rows | Header still says "Phases 0 and 1 COMPLETE, P01 running"; stage 5.2 says "proven only by integration build"; the live block says progress.py is not running. PROGRESS.md is the current record | Stale text, no data effect |
| 2 | open-items/OPEN_ITEMS.md | Header says 37 items; the tracker says 84; the file has about 190 rows. Many rows say OPEN or TASKED although their task finished (for example B-P04-01 to P12, B-P12-01 to P16, B-W-01 to P17, B-D-xx to P20, P21, P22) | Reconcile before using it as a to-do list |
| 3 | open-items/ACCEPTED_LIMITATIONS.md | Empty "NOT STARTED" though D5-1, D5-2, CR-09, B-P20-03, B-R07-03 are accepted | Needs Anand's sign-off (section 7) |
| 4 | ROADMAP.md, design/INDEXER_DESIGN.md, ARCHIVE_AND_REPLAY_DESIGN.md, REALTIME_PUBLISHING_DESIGN.md | Empty stubs "NOT STARTED" dated 2026-11-25 while the work is in REQUIREMENTS, PHYSICAL_SCHEMA_DESIGN and the status files | The indexer, archive and live designs have no document |
| 5 | Archive scope | Workload doc says dense (decision D2 for Anand); REQUIREMENTS R-09 recommends topic-filtered with every Transfer; D3-1 does not list R-09; D3-2's rule (dense if within 1.5 times filtered) is not met by the workload numbers (2.8 to 5 times), yet D3-5 hands the download to another engineer who takes everything | Scope never formally decided |
| 6 | Migration numbers | Design: 0010 bloom index, 0011 pool_state (held back, D4-3). Code: 0010 dedup window, 0011 trader stats flags, 0012 unknown step | Check numbers in code, not in design |
| 7 | ft-1 versus branch | ft-1 has 0001 to 0011 applied; the branch has 0012; the deployed image has R04 | Apply 0012 before any redeploy |
| 8 | MASTER-TRACKER.md "Paused" block | Says images 0529dc09 and RPC drpc; the deployed image is acba4dc and the RPC is blastapi (D6-3, resumed block) | Read the "Resumed" block |
| 9 | k8s/testing/evm/base-lane.yaml header | Says requests 600m and 1.25Gi, limits 2.5 CPU and 4.5Gi; the file holds fold 500m and 1Gi, limit 2 CPU and 4Gi; ft-1 runs fold 100m and 512Mi, limit 1 CPU and 1,536Mi (D6-1) and api 50m and 256Mi, limit 500m and 512Mi | The ft-1 render edits the resource lines by hand |
| 10 | docs/architecture/base-v3/runbook-testing.md (in the repo) | Tells you to create user `base_ro` with `readonly = 1`, use `mainnet.base.org`, and run `migrate.sh ft-1 base`. In practice: the evm user cannot CREATE USER (D6-2), `readonly = 1` refuses reader settings sent as URL parameters (B-P20-02), `mainnet.base.org` refuses `getLogs`, and `migrate.sh` also applies the legacy pulse_evm files into the shared database | Follow runbooks/TESTING_CLUSTER_RUNBOOK.md |
| 11 | data-checks-2026-11-26.txt | Check 6 router column is always 0 (vacuous); the first C5 count of 46 and the C4 count of 49 are query artifacts | Section 4 |
| 12 | evidence/phase8/restart-test.txt versus the tracker line B-T-01 | Before the kill: 5,464 trades, 5,463 logged. Tracker says trades equal logged | Equal only after the restart |
| 13 | PROMPT.md section 1 | "About 2 s blocks" is superseded by D0-5 (0.2 s) and D3-7 (two eras) | Use D3-7 |
| 14 | Tracker "Data checks" holders line | "156 of 158 PASS" is the final typed run; the evidence file also holds three earlier failed attempts | Section 4 |

## 10. Known open items that matter after this report

| Id | What | Needs |
|---|---|---|
| B-DEP-03 | Free RPC 3 blocks a second against 5 needed | Paid RPC |
| B-P29-01, B-P13-01 | Full pool seed and 8 older Flaunch hooks and 1 older Virtuals contract unverified | Archive |
| B-P18-01, B-R04-01 | Replay windows have no transaction rows: deposits not excluded, `tx_from` zero on replay | Archive work |
| B-P21-01 | Base tokens on v2, v3, Aerodrome, Slipstream not tradable | New engine work after the data platform is verified |
| B-P28-01 | Flap trading on Base needs a Base fork test, the proven flag and `flap_listed_on` | Fork RPC in CI |
| B-DEP-01, B-P20-02 | Read-only ClickHouse user with `readonly = 2` | Production deploy step |
| B-CHK-02 | 47 Flap curve trades have `trader_step = unset` | Small fix |
| B-P13-02, B-P13-03 | Virtuals curve trades not decoded; Flaunch creator is the zap contract | Later |
| B-P20-04 | No statement measured on ft-1 | BM-1 to BM-10 on 24 h of live data |
| B-R05-02 | Curve miss cache has no ClickHouse test | Small test |
| BR-13 | Month merge is a manual loop | Runbook or job |
| CR-01 follow-up | Board row for a token with no trades shows `last_price_quote: 0.0` with `priceable: 0` | Check that the flag is honored by the frontend; the number is a placeholder, not a known price |
