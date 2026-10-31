# ClickHouse redesign: session handover

**Give this whole file to a new session as its first message.** It is written so a session with no memory of the earlier work can continue exactly from here.
**Last updated:** 2026-10-24 (15 issues in `solving/`; 1, 2, 3, 6, 10 closed or fully live; 4, 5, 7, 11 live in part; 8, 9, 12, 13, 14 researched and waiting for Anand's go). Whoever finishes a piece of work updates §5 and §6 of this file in the same turn.

---

## 1. Who and what

- **Owner:** Anand (anand@trenchers.ai). Trenchers is a Solana trading terminal: token boards, charts, trading bots.
- **The work:** redesign the production ClickHouse **data model and query layer together**, from what the product needs and what production measures. It is not query tuning. The full brief is `redesign/00-BRIEF.md` (Anand's words, verbatim; do not edit it).
- **Program folder:** `/home/anand/TrenchersAI/architect/clickhouse-optimization/` (git repo `architect`, no remote; commit there, never push).
- **Code repo:** `/home/anand/TrenchersAI/solana-terminal` (shared with other sessions: never checkout, pull, stash or modify it; read with `git -C … show <sha>:<path>` and `git -C … grep -n <pattern> <sha> -- crates/ docs/`). Frontend: `/home/anand/TrenchersAI/trenchers_fe` (read-only).
- **Production deployed image:** `af9b3b44b` (st-indexerd, st-api, st-botd). Check with `kubectl --context franktrench-production-admin -n trenchers get deploy st-indexerd -o jsonpath='{.spec.template.spec.containers[0].image}'`.

---

## 2. How Anand wants the work done (non-negotiable)

1. **Correctness is never traded for fewer reads.** Do not propose accepting errors, sampling or disabling a check, or narrowing a definition to save reads. Make the exact answer cheap instead.
2. **Do not ask Anand to choose an implementation when code, schema, workload or metrics can answer it.** Determine it yourself and show the evidence. Only genuine product or business decisions go back to him. (He withdrew his own earlier implementation answers for this reason; see `redesign/DECISIONS.md`.)
3. **Order of work (plan §4):** 1 workload map → 2 query requirements and logical query review (schema-free) → 3 access patterns → 4 current-schema diagnosis → 5 new schema → 6 final queries → 7 benchmark → 8 migration. Never tune today's query on today's schema; never design the schema from today's queries. Removing work that should not exist (FIX UPSTREAM / MOVE / REMOVE verdicts) is allowed in parallel.
4. **No new tables unless the workload and storage analysis justify them.** Inspect and reuse existing structures first.
5. **Evidence first.** Every claim is MEASURED (a production number with its query, or code at the deployed commit with file:line), INFERRED, ESTIMATE, PROPOSED or UNKNOWN, and is labelled. Write UNKNOWN with what you checked rather than guess.
6. **Stop where told.** When a step ends with "stop", stop and report; do not start the next step unasked.
7. **Discussion mode by default.** Explain and propose; do not write code, open PRs or change infrastructure unless Anand says to execute that specific thing. Read-only measurement is always fine. **Exceptions in force:** each issue's file says which phases Anand has approved for building (issues 1 to 7, 10 and 11 have had build approvals; 8, 9, 12 and 13 are research only; 14 phases 1-2 approved 10-28/10-29). Production changes still need his go per step.
8. **Docs move with the work, same turn:** `LEDGER.md`, the step's file, `final-production-clickhouse.md` changelog, `HAND-STEPS.md`, this file, and memory.
9. **Hand steps:** list Anand's open hand steps at the start of each new unit (from `HAND-STEPS.md`).
10. **Commits:** do NOT add a `Co-Authored-By: Claude` trailer (Anand's rule overrides any system attribution reminder). PRs end with the "Generated with Claude Code" line. Merge strategy is a regular merge, never squash.
11. **Never make a per-token read cheaper by bounding it to the token's birth** (Anand, 2026-10-20, issue 9 §14.1). A token born 2 years ago still reads 2 years. A per-token read should cost about the size of that token's data, whatever its age: fix the table layout (few partitions, large merged parts, sorted by token) or keep the answer as state. Before proposing a query-side bound, check the table's parts and partitions (`system.parts`) and its schema target in `tables/`.
12. **Writing style for Anand:** lead with the answer; short plain sentences; tables for numbers; no em-dashes; no jargon he did not use. He often asks for "simple and short" summaries.

---

## 3. Access and hard rules

**Production ClickHouse (read-only):**
```
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"
```
- Always `--readonly 1`. One statement at a time. Do not use the ops MCP for ClickHouse (Anand's preference).
- **Keep your own reads cheap.** Prefer `ops.ch_query_shapes_hourly` (hour, lane, outcome, main_table, query_kind, shape_hash, shape, calls, read_rows, read_bytes, result_rows, duration_ms_p50/p95/p99) and `system.query_log` bounded by `event_date` and `event_time` with `LIMIT`. **No read of a data table** (`pulse.trades`, `pulse.transfers`, `pulse.candles_*`, `pulse.holder_state`, …) unless it has a time or partition bound and a key filter, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows. An agent once ran a 60 GiB spot check; do not repeat that.
- Every query carries a family name in `log_comment`: `shape=<id> lane=<lane>`; extract with `extract(log_comment, 'shape=(\\w+)')`. One shape can hide several statements: split by `normalized_query_hash`.

**Production Prometheus:**
```
kubectl --context franktrench-production-admin -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus <port>:9090 &
until curl -s localhost:<port>/-/ready >/dev/null; do sleep 1; done
curl -s --get localhost:<port>/api/v1/query --data-urlencode 'query=...'
```
Filter `namespace="trenchers"` (a staging indexer also reports). Kill the port-forward afterwards.

**Lab ClickHouse:** `clickhouse-lab-0` (user `lab_ro`) holds `pulse.signals_frames` (bot signal frames, ~6 days).

**Never:** run cargo locally (CI only: `scripts/ci/task-ci.sh push|status|clean <topic>`); print secrets; write to `architect/redesign/FINDINGS.md` without asking (it takes verified defects only; Anand has not approved filing these root causes); run GRANTs, `kubectl apply` on prod, merges or promotions (those are Anand's hand steps unless he says otherwise).

**Agents:** delegating read-only investigations to parallel agents works well. Give each the shared brief `evidence/2026-10-05-step1b/AGENT-BRIEF.md` (access rules) plus a specific scope, a Prometheus port, and an evidence folder. Verify their key numbers yourself before writing them into a document. If an agent hits a model usage limit, relaunch with `model: opus`.

---

## 4. The documents (read in this order)

| File | What it is |
|---|---|
| `CONTEXT.md` | this file |
| `redesign/00-BRIEF.md` | Anand's brief, verbatim |
| `redesign/DECISIONS.md` | **requirements in force** (R1 to R4, C1 to C7) at the top; superseded earlier answers kept below as record |
| `01-redesign-plan.md` | the plan: acceptance criteria (§1), rules (§3), the 8 steps and what each may and may not decide (§4), deliverables (§5), hypotheses (§6) |
| `workload-map.md` | **Step 1, complete**: every query family with consumer, freshness, ask vs change rate, verdict; §1 summary, §5 ten recurring causes, §6 the 28 questions, §7 verdicts, §8 the surviving workload (input to Step 2) |
| `solving/01-…`, `02-…`, `03-…` | **the issues being solved**: one self-contained file each, evidence in `solving/evidence/0N-*/`; read the one you work on in full |
| `redesign/R1-R2-counters-and-fees.md` | (superseded for counters by solving/01, for fees by solving/02) counters and Global Fees Paid: current architecture, why it costs ~36 TB/day, proposed state model, verification, physical organization, queries, benchmark plan B1 to B6 |
| `redesign/R3-R4-fee-state-and-bots.md` | existing fee values and the bot fee floor: transition, corrections, restart behaviour, bot wire and gate rule, B7 to B9 |
| `solving/` | one self-contained file per issue being solved; issue 1 = `solving/01-counters-exact-and-cheap.md` (Linear TRE-6074); issue 2 = `solving/02-global-fees-paid.md` (Linear TRE-6078); issue 3 = `solving/03-phantom-forked-trades.md` (Linear TRE-6086); issue 4 = `solving/04-coverage-lookups.md` (Linear TRE-6190); issue 5 = `solving/05-launch-cohorts-and-dev-ratio.md` (Linear TRE-6288); issue 6 = `solving/06-transfers-backfill.md` (Linear TRE-6770); issue 7 = `solving/07-ath-lookups.md` (Linear TRE-7079); issue 8 = `solving/08-chart-1s-reads.md` (Linear TRE-7113); issue 9 = `solving/09-holder-reads.md` (Linear TRE-7174); issue 11 = `solving/11-trader-analytics-reads.md` (Linear TRE-7416); issue 12 = `solving/12-candle-repair-reads.md` (Linear TRE-7417); issue 13 = `solving/13-point-lookups.md` (Linear TRE-7420); issue 14 = `solving/14-insider-graph.md` (Linear TRE-7536); issue 15 = `solving/15-tape-page-reads.md` (Linear TRE-7913) |
| `redesign/BACKLOG.md` | approved but deferred units (U1 gate outcome metric, U2 build check) with what is already known |
| `LEDGER.md` | one row per unit or step, with status and headline numbers |
| `HAND-STEPS.md` | what only Anand can do, open and done |
| `final-production-clickhouse.md` | the living target architecture; read its **Changelog** at the top; older sections (§G schema) are candidates, not settled |
| `00-plan.md` | the earlier program (stages P, I, Q, S, T, W, C, O) and the 19-metric scoreboard (§5) |
| `tables/INVENTORY.md`, `tables/SCHEMA.md`, `tables/*.md` | table inventory (77 tables) and an earlier schema design: **candidate only**, designed before the workload map |
| `queries/CATALOGUE.md`, `queries/*.md` | earlier query catalogue: evidence about today's queries, not designs |
| `evidence/…` | raw SQL, PromQL and outputs for every number (`2026-10-05-A1/`, `2026-10-05-step1b/`, `2026-10-05-R1R2/`, `2026-10-05-R3R4/`, `2026-10-05-dashboard/`) |

---

## 5. Where we are (2026-10-23)

### 5.1 The program in one paragraph
Step 1 (the workload map) is complete: 67.9 of 68.7 TB/day mapped; only ~2 TB/day is work that should stay as it is. Questions 1 to 4 from it became requirements R1 to R4 (`redesign/DECISIONS.md`). From 2026-10-06 the work moved to **solving issues one at a time**, each in one self-contained file in `solving/` with its own evidence folder and a Linear issue; a separate session builds each issue from a hand-over prompt. By 2026-10-23 there are 14 issues: 1, 2, 3, 6 and 10 are closed or fully live; 4, 5, 7 and 11 are live in part; 8, 9, 12, 13 and 14 are researched and wait for Anand's go. Every remaining ClickHouse read family is now covered by an issue or is under ~0.3 TB/day, so new research has stopped; the work is building and verifying. The redesign steps 2 to 8 of `01-redesign-plan.md` were in effect replaced by this issue-by-issue approach; the schema questions they raised live on as backlog T1 and issue 9's table rebuild plan.

**Read volume (MEASURED, `system.query_log`):** 68.7 TB/day at the start (10-05); 38 TB on 10-15 and 10-19; back to 72-85 TB on 10-20..10-22. The rise is new work from the fixes themselves, not the old problem: issue 5's one-time re-derivation sweep (`cohort_rederive`, flagged at 20-25 TiB/day), issue 7's pruned-C regression (rolled back 10-23, st#3865), and restart bursts. The 4-7 TB/day forecast holds once the one-time jobs end and the regression is fixed.

### 5.2 The issues

| # | Issue | File | Linear | State |
|---|---|---|---|---|
| 1 | Exact token counters without the ~23 TB/day lifetime re-check | `solving/01-counters-exact-and-cheap.md` | TRE-6074 | **CLOSED 2026-10-18.** All parts live (prod `a015b61d0`), flags removed; `counters_rebuild` 25.4 → ~0.8 TB/day. Reopened 10-20 for a residual `counters_rebuild` ~1-2 TB/day (T-CLEAN item missed), handled by its session. Left to Anand: prod env drift, clone/branch cleanup |
| 2 | Global Fees Paid: exact, durable, correctable, safe for bots (`exec_fee` 7.75 TB/day) | `solving/02-global-fees-paid.md` | TRE-6078 | **CLOSED 2026-10-18.** All live and verified (prod `f16360f82`+); TRE-6078 Done. `exec_fee` reads gone. Post-ship I2-T05 in `solved-todo-later.md` |
| 3 | Phantom and forked-chain trades stored and counted | `solving/03-phantom-forked-trades.md` | TRE-6086 (urgent) | **CLOSED 2026-10-17** (last fix live 10-20). Confirmation gate on every table, live retraction on screens, flags removed, chain checks on free public RPC with batched Helius fallback (st#3650, prod `6bf63db4d`). Its cleanup is the demand behind issue 12 |
| 4 | Coverage and completeness lookups (~9.4 TB/day, ~500 kills) | `solving/04-coverage-lookups.md` | TRE-6190 | **LIVE**, ~0.3 TB/day. Exact zero, `mint_daily` re-layout, pool probe gate, flags cleaned (st#3534). 10-17 zero trip (CH OOM + async table load skipped views) acked #3588; zero-guard self-heal #3594 and fold proof #3595 merged 10-18; #3595 prod steps A and B done 10-20, step C via st#3686, then close TRE-6190 |
| 5 | Launch cohorts and dev ratio (~7.67 TB/day) | `solving/05-launch-cohorts-and-dev-ratio.md` | TRE-6288 | **LIVE 2026-10-20** (`a9494336b`): Part 1 trust stored cohorts, Part 2 one-time re-derivation RUNNING (78/130 days on 10-23; stall fix PR st#3840); venue-trust fix st#3685. Bot unknown-cohort block still OFF in prod (Decision 12 point 5). Insiders untouched by design (see issue 14) |
| 6 | Transfers backfill landed check scans all 902 day parts (~2.5 TB/day) | `solving/06-transfers-backfill.md` | TRE-6770 | **DONE 2026-10-19.** Writer commit receipts + open capped rows in RAM, flags removed (st#3557, st#3565, st#3590; prod `97913ebbf`). ClickHouse reads of the transfers backfill 5,458 GB (10-16) → 0.72 GB (10-18) and 0.36 GB (10-19); 0 lost rows, 0 re-walks; 0 Helius credits added by the fix. Backfill job (credits, finish ~10-30, disarm) handed to shri-prakhar. |
| 7 | ATH lookups re-read a year of candles and trades (~14 TB/day, 37 % of reads on 10-15) | `solving/07-ath-lookups.md` | TRE-7079 | Researched 10-16. 1a per-token day bound on the data-quality and clean-peak candle reads (proven identical, 21x fewer rows); 1b floor-lane failed batches back off; 2 durable seed stamp; 3 = Decision 14 (awaiting Anand) |
| 8 | Uncached USD 1s chart reads re-read 25 minutes per request (~2.8 TB/day on 10-15) | `solving/08-chart-1s-reads.md` | TRE-7113 | Researched 10-16. 1 USD through the SOL ring + coalescer; 2 FE top-up from last settled bucket; 2b no USD companion on warm prefetch (U3). Chart rooms are not the source (corrects RC23). No product decision |
| 9 | Holder reads: undated transfer scans, shadow trust pass, hydration with 0 successes (~2.3 TB/day on 10-16; holder flows alone 2.28 TB on 10-19) | `solving/09-holder-reads.md` | TRE-7174 | **CLOSED 2026-10-30.** ~2.33 TB/day (10-16) -> ~0.09 TB/day (18 h MEASURED after the last switch). Phase 1 transfers month layout swapped 10-28 10:58Z (515.1 M keys equal); phases 2-3 trust pass + hydration off; phase 4 memo (#3952) missed, phase 4b holder_snapshots 256-granule re-layout (st#4090 + st#4096) switched prod 10-29 12:00Z (35,888 -> 801 rows/call). TRE-8130 Done (st#4020). Cleanup TRE-8628. Split out: TRE-8432 (issue 5). History: TRE-8130 cleanup PR st#4020 (10-26, drop dev% serving). Researched 10-17, re-checked 10-18. **10-20: the creation-time floor is REJECTED by Anand** (it only helps young tokens). New phase 1 = rebuild `pulse.transfers` in the target layout of `tables/transfers.md` (month partitions, merged before the no-merge cold tier; today 2,985 tiny parts), §14. 2 HOLDER_DURABLE_TRUST=off; 3 HOLDER_HYDRATE=0; 4 no-row memo. Paused by Anand 10-20, **resumed 10-25 (BUILDING)**: st#3949 (phase 1), st#3950 (2), st#3951 (3), st#3952 (4), all into dev. 10-26: phases 2+3 set on prod by hand 10:10Z; promotion st#3994 (11:24Z) reset phase 2 to shadow, phase 3 still on. Merge st#3950/3951 + promote to make them stick. #3949/#3952 wait on CI (dev lint broken by #3996, fix #4006/#4002) and Greptile re-review. Phase 2 is a cost stop only: serving dev% from the durable book is **TRE-8130** (`solving/tre-8130-durable-trust.md`), blocked by F-211 / TRE-5799 |
| 10 | No ClickHouse write is ever lost: a durable write log in front of every insert (correctness, not reads) | `solving/10-durable-writes.md` | TRE-7388 | **ALL LIVE, always on** (prod `515ee6e1d`, 10-23; flag removed). P04/P05/P07/P09 checks PASS; close-out PR st#3859 open; S4 staging outage test blocked on a classifier (needs Anand go); P06 7-day check due 10-27. Runbook `docs/architecture/st-chlog.md` |
| 11 | Trader analytics re-aggregate what was already aggregated (~1.9 TB/day 10-19, 3.2 on 10-18) | `solving/11-trader-analytics-reads.md` | TRE-7416 | Researched 10-20. 1 KOL today chunk incremental; 2 funders cache; 3 Top Traders carried forward; 4 pro-trader scans. No product decision |
| 12 | Candle repair re-reads a day of trades ~8x per 64-token batch (~1.1 TB/day) | `solving/12-candle-repair-reads.md` | TRE-7417 | Researched 10-20. Bucket-scoped repair with insert-before-delete, in one design with the candle investigation's K1 fix (architect/candles/REPORT.md); fallback stage once per batch. Coordination: which session builds it is Anand's call |
| 13 | Per-token point lookups re-asked for answers that never change or do not exist (~1.43 TB/day on 10-27) | `solving/13-point-lookups.md` | TRE-7420 | LIVE prod since 10-30 06:06Z (P1 st#4093 `CH_POINT_LOOKUP_MAP=1`, P2 st#4095 `TOKEN_CARD_STICKY_RECENT_FIRST=1`). 24 h checks 10-31: exact (M02, M04 PASS), bytes not enough: creates+grad 0.20 (target < 0.10), card 0.164 (< 0.07), search_mint_in 0.20. Next: phase 1b design (grad "no row" past the 30 min walk retry; 1,024-row granules) + phase 3 design. 1 creates+graduations write-through map; 2 card sticky merge reads its own image; 3 cold-card positive cache + single-flight |
| 14 | Insider graph: walks repeated after restarts; funder drifts for busy wallets (~280 K Helius credits/day, 311 K on 10-27; Helius not ClickHouse) | `solving/14-insider-graph.md` | TRE-7536 | **10-31: phase 3 + follow-ups BUILT** (Anand GO): PR A st#4148 (https://github.com/TrenchersAI/solana-terminal/pull/4148) (born dev-intel books walk only the creator; on-demand Top Traders funders; hourly credit budgets `INSIDER_RPC_CREDITS_PER_HOUR` 8000 / `INSIDER_ON_DEMAND_CREDITS_PER_HOUR` 1000), PR B st#4149 (https://github.com/TrenchersAI/solana-terminal/pull/4149) stacked on A ("walked, no funder" persisted, no migration; `creator_age_is_lower_bound`; `dev_funded_subset` removed), FE trenchers_fe#10693 (https://github.com/TrenchersAI/trenchers_fe/pull/10693) ("≥"). ESTIMATE ~76 K credits/day after A+B (range ~50-125 K; 174.7 K on 10-31). Not merged: HAND-STEPS phase 3 / follow-ups / FE; checks I14-M12..M17. Earlier 10-31: phases 1-2 LIVE and checked; (clone st-wt-i14-p3). M05 PASS, M11 API PASS (0 unknown rows carry a funder), N1-N5 filed as F-232..F-236, wt_walk split to TRE-8683, TRE-7536 set back to In Progress (merge had auto-closed it). Earlier: **ALL LIVE in prod 2026-10-30**: st#4097+#4100 merged 10-29 09:13Z, prod st-indexerd/st-api 6256886c3 since ~10-29 12:05Z; FE #10472 promoted by fe#10219 10-30 07:06Z, Vercel prod READY c53a86558. First 6 h (10-30 06:30Z): insider_graph 32.4 K credits (~130 K/day pace vs 238.6 K the day before); funder rows filled 9.8 K / unknown 11.3 K / absent 7.0 K; kept_stored_link 1.4 K. Clones deleted. Left: checks I14-M01..M11 on 24 h+ data; phase 3 after a day of U3 counters. History: **Phase 1 BUILT 10-28** (GO): st#4097 to dev (migration 0188 walk_final/first_tx_at, one lookup per sweep, never re-walk a final link, N5 counters); PR CI green, Greptile 5/5 (0 threads), awaiting code-owner review; merge/promote/deploy are Anand's (`evidence/14-insider-graph/HAND-STEPS.md`). U1 settled (1.27 M of 3.86 M wallets proven final; 16,089/day identical rewrites); U3 needs the new counters. **Phase 2 BUILT 10-29** (GO; D1 answered 10-28: unproven funders show "unknown"): st#4100 (https://github.com/TrenchersAI/solana-terminal/pull/4100) to dev, stacked on #4097 (funder_status on Top Traders rows + window, creator_funder_status on the card, proven-first read, legacy funders not restored, creator walks 5 pages, capped walks never rewrite a stored row); ≤ 58.2 % of filled Top Traders cells become unknown (upper bound), creator walks +2-28 K credits/day (ESTIMATE); FE renders the word: trenchers_fe #10472 (https://github.com/TrenchersAI/trenchers_fe/pull/10472) to dev, built 10-29, safe to merge first; check I14-M11. 3 walk only where consumed waits for U3 |
| 15 | Tape fill-count base read re-scans a token's lifetime every 35 s under a 5 s timeout (~1 TB/hour since 10-24 09:20Z, PR st#3738 by sg7342); plus the 72 h page read on mega-tokens (4 TB on 10-23) | `solving/15-tape-page-reads.md` | TRE-7913 (urgent) | Researched 10-24; **kill switch st#3911 MERGED to dev 12:18Z** (`TERMINAL_TRADER_TX_COUNT`, prod `0`, staging `1`); restart-fix st#3915 merged 13:06Z; **LIVE in prod 13:31Z** (`77c133bc2`, switch `0`): base reads 0 since handover, tape serves with `null` counts; I15-P04 3-day watch and I15-C01 cleanup remain; phases 1-2 (give-up + carried-forward counts) still to build. Then 1 give up after N failed bases + counters; 2 carried-forward per-maker counts or D1 (lifetime vs 72 h count); 3 no 72 h fall-through on a first-stage timeout. Author owns `trader_txns.rs`; Anand says who builds |
| 16 | Cohort steady-state reads: `cohort_backfill` + `cohort_birth` 6-18 TB/day after issue 5's sweep (10-27: 6.25 TB) | `solving/16-cohort-steady-reads.md` | TRE-8436 → **DUPLICATE of TRE-8136** (issue 5 follow-up, `solving/05-redesign-under-0.5tb.md` §6) | Filed 10-28, closed the same day: TRE-8136 already owns these lanes and most of its steps reached prod 10-27/28; 10-28 pace ~1.1 TB/day (4.8 MB/call backfill, 2.1 MB/call birth). §13 of the file maps U1-U4 and D1 onto TRE-8136's steps. Nothing to build here |
| 17 | Ten small background/interactive jobs, 0.2-1.5 TB/day each, no owner (10-27 ~3.3 TB; 10-30 terminal_pools 1.47 TB leads; top_traders handed to issue 11: stonkfun_backfill, card_base_bulk, chart_trades_exist, consistency_jobs, trader_pnl_check, terminal_pools, creator_repair, quote_price_pool, counters_reconcile, terminal_marks) | `solving/17-background-jobs-tail.md` | TRE-8437 | FILED 10-28, research not started. Phase 0 one table per lane with keep/bound/fix verdict; one lane = one PR; target < 1 TB/day. Blank-comment 0.7 TB and issue 10 probes 0.6 TB out of scope |

Headline numbers:
- **Issue 1:** `counters_rebuild` 22.8 TB/day (32 % of reads), ~2,200 kills/day, 570 unrepaired disagreements/day.
- **Issue 2:** 7.75 TB/day, 152 kills/day, 98.4 % of calls raise nothing; ~15,000 fills/day stored without fee legs; room frame and frontend merge by maximum so values never come down.
- **Issue 3 (measured over 5.6 days):** ~919 phantom rows/day from ~20 abandoned slots/day, all from the live stream; the duplicate door keeps the wrong fork copy in 46 % of pairs (full count); ~341 real trades/day counted twice, ~24/day missing; ~778 SOL fake volume and ~4 SOL fake fees a day; J7's phantom check is a false alarm.

### 5.3 Build state
Per-issue build state lives in each issue file (its `**Status:**` line and history section) and in `solving/solved-todo-later.md` (post-ship checks). Issue 1's original build table is in `solving/01-counters-exact-and-cheap.md` §11; the branch and clone are gone (closed 10-18).

### 5.4 Decisions on the remaining workload-map questions (separate thread, `redesign/DECISIONS.md` "Decisions on questions 5 to 28")
- In force: **Decision 12** (launch cohorts for tokens not seen born), **Decision 13** points 1 to 5 (dev ratio; its lifetime scan deferred as backlog U3).
- Skipped by Anand: **5** (quote-asset tokens), **11** (transfers backfill).
- **Decision 14 (all-time high) is PROPOSED, awaiting Anand's approval**, with the change to store the USD peak at trade-time rates plus a one-time historical SOL/USD load.
- Still open (19): product 6, 15 to 24; engineering 7 to 10, 25 to 28. Method: one question at a time in order; investigate from evidence; recommend; Anand approves before the next.

### 5.5 Baseline and now
| Metric | 2026-10-06 | 2026-10-19 (best day) | 2026-10-22 | Target |
|---|---:|---:|---:|---:|
| Bytes read/day | ~71.7 TB | 38.3 TB | 74.2 TB (one-time sweeps + issue 7 regression, see 5.1) | < 5 TB |
| Queries killed/day | ~3,700 | ~226 (10-19) | | < 10 |
| Disk busy (avg) | ~70 % | | | < 25 % |
| Backups | **none** | **none** | **none** | < 26 h old |

---

## 6. What happens next

### Waiting on Anand
1. **Decision 14** (all-time high for tokens born before tracking): PROPOSED since 10-06; needed for issue 7 phase 3.
2. **Go** for research-only issues: 8 (chart 1s; FE 2a first), 9 (phases 2+3 are manifest flips; phase 1 is the `pulse.transfers` rebuild plan), 12 (and which session builds it: this program or the candle investigation), 13, 14 (phase 2 built; phase 3 waits for U3).
3. **Merges and promotions** on open PRs: issue 7: promotion st#3997 carries step 2 (st#3996/4006/4008, flags on) and step 1 PR 1 (st#4000), then deploy st-indexerd and watch ~10 min; step 1 PR 2 next, ft-1 rehearsal needs go; issue 5 st#3840 and st#3685; issue 10 st#3859; issue 4 st#3686 then close TRE-6190; issue 11 st#3800 (prod disk 56.6 GiB < 59 needed).
4. **Prod env drift** left by issues 1 and 3 (live env lines not in the manifest).
5. Whether to file the per-issue defect lists (issue 3 J7, issue 7 K1-K5, 8 H1-H6, 9 P1-P5, 11 Q1-Q4, 12 R1-R3, 13 L1-L4, 14 N1-N5) into `architect/redesign/FINDINGS.md`.

### Open hand steps (`HAND-STEPS.md`)
- **P1 backups:** set the two sidecar secrets via SOPS and roll out the `clickhouse-backup` sidecar. Production `clickhouse-0` still runs one container; there is **no backup**. Still the oldest open item.
- Everything else per issue is in `HAND-STEPS.md` and the "Waiting on Anand" list above.

### Agent can do without asking (read-only)
- Daily read check (`system.query_log` by shape); after-numbers for any issue that shipped; the checks listed in `solving/solved-todo-later.md`.
- Read-only experiments listed in each issue file's unknowns table.

### Deferred backlog (`redesign/BACKLOG.md`)
U1 bot gate outcome metric · U2 build check keeping ClickHouse off the bot path · U3 one-time lifetime dev scan · T1 table organization for exact daily verification (input to the schema step).

---

## 7. Gotchas learned the hard way

- `system.query_log` attributes multi-table queries to `tables[1]`; `main_table` in the hourly rollup can mislead (the "coverage" family really read `pulse.trades`).
- `ops.ch_query_shapes_hourly` lanes: user `ops_mcp_ro` → `ops`; user `st_ai_ro` → `ai`; `lane=` in log_comment; priority 1 → interactive, 10 → background; else `unlaned`.
- The viewer gauge `rt_room_viewers` (~12) includes the realtime canary's 10 rooms.
- `CH_ZERO_AUTHORITATIVE=0`, `CH_SHADOW_VERIFY_POST_WRITE=1`, `HOLDER_DURABLE_TRUST=shadow`, `TRADER_PNL_ROLLUP_READ` path disabled by a hard-coded `false` (`terminal/traders.rs:322-333`).
- `pulse.token_card.global_fees_paid_lamports` (migration 0139) only exists since 2026-10-05 08:24 UTC.
- "76,901 inflated fee cards" is mostly an insert-lag artefact (52 of 52 recent samples); September is unproven either way.
- The Prometheus `exec_fee` and `rollup_answer` counters, the scoreboard's `rollup_refused` (36.5 %, inflated by a door that is closed by construction), and the scoreboard series are under `clickhouse:scoreboard:*` and `st_indexer_*`.
- The ops MCP `ch_query` has no byte limit and no attribution; heavy ad-hoc reads there are a known cost (§5).
- `TaskStop` is a deferred tool: load it with ToolSearch before use.

---

## 8. Memory

Persistent memory is at `/home/anand/.claude/projects/-home-anand-TrenchersAI/memory/` (index `MEMORY.md`). The relevant files: `clickhouse-optimization-program.md`, `clickhouse-workload-map-step1.md`, `clickhouse-redesign-decisions.md`, `clickhouse-hand-steps-reminder.md`, `clickhouse-program-discussion-mode.md`, `prod-admin-kubectl-context.md`, `no-claude-coauthor-trailer.md`. Session log: `architect/session.md` (add your session id there).
