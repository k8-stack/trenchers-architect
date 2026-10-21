# ClickHouse redesign: session handover

**Give this whole file to a new session as its first message.** It is written so a session with no memory of the earlier work can continue exactly from here.
**Last updated:** 2026-10-06, end of day (issues 1 to 3 in `solving/`; issue 1 being built). Whoever finishes a piece of work updates §5 and §6 of this file in the same turn.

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
7. **Discussion mode by default.** Explain and propose; do not write code, open PRs or change infrastructure unless Anand says to execute that specific thing. Read-only measurement is always fine. **Exception in force:** issue 1 is approved for building on `feat/counters-exact` and staging ("lets go, build end to end, deploy to staging"), following §11 of its file; production changes still need his go.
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
| `solving/` | one self-contained file per issue being solved; issue 1 = `solving/01-counters-exact-and-cheap.md` (Linear TRE-6074); issue 2 = `solving/02-global-fees-paid.md` (Linear TRE-6078); issue 3 = `solving/03-phantom-forked-trades.md` (Linear TRE-6086); issue 4 = `solving/04-coverage-lookups.md` (Linear TRE-6190); issue 5 = `solving/05-launch-cohorts-and-dev-ratio.md` (Linear TRE-6288); issue 6 = `solving/06-transfers-backfill.md` (Linear TRE-6770); issue 7 = `solving/07-ath-lookups.md` (Linear TRE-7079); issue 8 = `solving/08-chart-1s-reads.md` (Linear TRE-7113); issue 9 = `solving/09-holder-reads.md` (Linear TRE-7174); issue 11 = `solving/11-trader-analytics-reads.md` (Linear TRE-7416); issue 12 = `solving/12-candle-repair-reads.md` (Linear TRE-7417); issue 13 = `solving/13-point-lookups.md` (Linear TRE-7420); issue 14 = `solving/14-insider-graph.md` (Linear TRE-7536) |
| `redesign/BACKLOG.md` | approved but deferred units (U1 gate outcome metric, U2 build check) with what is already known |
| `LEDGER.md` | one row per unit or step, with status and headline numbers |
| `HAND-STEPS.md` | what only Anand can do, open and done |
| `final-production-clickhouse.md` | the living target architecture; read its **Changelog** at the top; older sections (§G schema) are candidates, not settled |
| `00-plan.md` | the earlier program (stages P, I, Q, S, T, W, C, O) and the 19-metric scoreboard (§5) |
| `tables/INVENTORY.md`, `tables/SCHEMA.md`, `tables/*.md` | table inventory (77 tables) and an earlier schema design: **candidate only**, designed before the workload map |
| `queries/CATALOGUE.md`, `queries/*.md` | earlier query catalogue: evidence about today's queries, not designs |
| `evidence/…` | raw SQL, PromQL and outputs for every number (`2026-10-05-A1/`, `2026-10-05-step1b/`, `2026-10-05-R1R2/`, `2026-10-05-R3R4/`, `2026-10-05-dashboard/`) |

---

## 5. Where we are (2026-10-06, end of day)

### 5.1 The program in one paragraph
Step 1 (the workload map) is complete: 67.9 of 68.7 TB/day mapped; only ~2 TB/day is work that should stay as it is. Questions 1 to 4 from it became requirements R1 to R4 (`redesign/DECISIONS.md`). From 2026-10-06 the work moved to **solving issues one at a time**, each in one self-contained file in `solving/` with its own evidence folder and a Linear issue. Issue 1 is being **built** (Anand said "lets go, build end to end, deploy to staging"); issues 2 and 3 are researched and planned. In parallel, a separate thread decides the remaining workload-map questions one at a time in `redesign/DECISIONS.md`.

### 5.2 The issues

| # | Issue | File | Linear | State |
|---|---|---|---|---|
| 1 | Exact token counters without the ~23 TB/day lifetime re-check | `solving/01-counters-exact-and-cheap.md` | TRE-6074 | **Building** on `feat/counters-exact` (see 5.3). Nothing in production |
| 2 | Global Fees Paid: exact, durable, correctable, safe for bots (`exec_fee` 7.75 TB/day) | `solving/02-global-fees-paid.md` | TRE-6078 | Researched, not started. Parts depend on issue 1 (§7 of the file) |
| 3 | Phantom and forked-chain trades stored and counted | `solving/03-phantom-forked-trades.md` | TRE-6086 (urgent) | Planned, phases 0 to 6; not started. Its core (the confirmation gate) is issue 1 part A |
| 4 | Coverage and completeness lookups (~9.4 TB/day, ~500 kills) | `solving/04-coverage-lookups.md` | TRE-6190 | Researched, phases 0 to 5; not started. Only product question: Decision 5 (skipped) |
| 5 | Launch cohorts and dev ratio (~7.67 TB/day) | `solving/05-launch-cohorts-and-dev-ratio.md` | TRE-6288 | Researched, phases 0 to 5; not started. No new product decisions (Decisions 12 and 13 cover it) |
| 6 | Transfers backfill landed check scans all 902 day parts (~2.5 TB/day) | `solving/06-transfers-backfill.md` | TRE-6770 | **DONE 2026-10-19.** Writer commit receipts + open capped rows in RAM, flags removed (st#3557, st#3565, st#3590; prod `97913ebbf`). ClickHouse reads of the transfers backfill 5,458 GB (10-16) → 0.72 GB (10-18) and 0.36 GB (10-19); 0 lost rows, 0 re-walks; 0 Helius credits added by the fix. Backfill job (credits, finish ~10-30, disarm) handed to shri-prakhar. |
| 7 | ATH lookups re-read a year of candles and trades (~14 TB/day, 37 % of reads on 10-15) | `solving/07-ath-lookups.md` | TRE-7079 | Researched 10-16. 1a per-token day bound on the data-quality and clean-peak candle reads (proven identical, 21x fewer rows); 1b floor-lane failed batches back off; 2 durable seed stamp; 3 = Decision 14 (awaiting Anand) |
| 8 | Uncached USD 1s chart reads re-read 25 minutes per request (~2.8 TB/day on 10-15) | `solving/08-chart-1s-reads.md` | TRE-7113 | Researched 10-16. 1 USD through the SOL ring + coalescer; 2 FE top-up from last settled bucket; 2b no USD companion on warm prefetch (U3). Chart rooms are not the source (corrects RC23). No product decision |
| 9 | Holder reads: undated transfer scans, shadow trust pass, hydration with 0 successes (~2.3 TB/day on 10-16; holder flows alone 2.28 TB on 10-19) | `solving/09-holder-reads.md` | TRE-7174 | Researched 10-17, re-checked 10-18. **10-20: the creation-time floor is REJECTED by Anand** (it only helps young tokens). New phase 1 = rebuild `pulse.transfers` in the target layout of `tables/transfers.md` (month partitions, merged before the no-merge cold tier; today 2,985 tiny parts), §14. 2 HOLDER_DURABLE_TRUST=off; 3 HOLDER_HYDRATE=0; 4 no-row memo. Paused by Anand ("we will come later"). No product decision |
| 11 | Trader analytics re-aggregate what was already aggregated (~1.9 TB/day 10-19, 3.2 on 10-18) | `solving/11-trader-analytics-reads.md` | TRE-7416 | Researched 10-20. 1 KOL today chunk incremental; 2 funders cache; 3 Top Traders carried forward; 4 pro-trader scans. No product decision |
| 12 | Candle repair re-reads a day of trades ~8x per 64-token batch (~1.1 TB/day) | `solving/12-candle-repair-reads.md` | TRE-7417 | Researched 10-20. Bucket-scoped repair with insert-before-delete, in one design with the candle investigation's K1 fix (architect/candles/REPORT.md); fallback stage once per batch. Coordination: which session builds it is Anand's call |
| 13 | Per-token point lookups re-asked for answers that never change or do not exist (~1.3 TB/day) | `solving/13-point-lookups.md` | TRE-7420 | Researched 10-20. 1 creates+graduations write-through map; 2 card sticky merge reads its own image; 3 cold-card 10 s positive cache + single-flight. No product decision |
| 14 | Insider graph: walks repeated after restarts; funder drifts for busy wallets (~280 K Helius credits/day, Helius not ClickHouse) | `solving/14-insider-graph.md` | TRE-7536 | Researched 10-21. 1 final/capped per link + lookup before walking; 2 capped funders shown unknown (correctness); 3 walk only where consumed. Issue 5 built nothing for insiders. Decision D1 = wording only |

Headline numbers:
- **Issue 1:** `counters_rebuild` 22.8 TB/day (32 % of reads), ~2,200 kills/day, 570 unrepaired disagreements/day.
- **Issue 2:** 7.75 TB/day, 152 kills/day, 98.4 % of calls raise nothing; ~15,000 fills/day stored without fee legs; room frame and frontend merge by maximum so values never come down.
- **Issue 3 (measured over 5.6 days):** ~919 phantom rows/day from ~20 abandoned slots/day, all from the live stream; the duplicate door keeps the wrong fork copy in 46 % of pairs (full count); ~341 real trades/day counted twice, ~24/day missing; ~778 SOL fake volume and ~4 SOL fake fees a day; J7's phantom check is a false alarm.

### 5.3 Issue 1 build state (repo `solana-terminal`, branch `feat/counters-exact`, cut from `main` at `af9b3b44b`, clone `~/TrenchersAI/st-wt-counters-exact`)
Every part sits behind its own flag, default OFF.

| Part | Flags | State |
|---|---|---|
| A. Slot-status feed + confirmation gate in the writer | `ST_SLOT_STATUS`, `CH_CONFIRMED_GATE` (+ stall / hold / max-rows limits) | merged into `feat/counters-exact` (`837d0822e`) |
| B. Daily exact reconciliation + `mint_daily` fingerprint (migration 0141) | `CH_COUNTERS_RECONCILE`, `CH_MINT_DAILY_FP`, `CH_MINT_DAILY_FP_SINCE` | merged (`7d9f6ac80`) |
| C. Exact card (durable sum + committed deltas + identity-keyed overlay) | `CARD_COUNTERS_EXACT` | building on `feat/counters-exact-card`; blocked on product decision P4 (gross or net volume) |
| Switch-off of the lifetime re-check | `CH_SHADOW_VERIFY_POST_WRITE=0` | only after B runs clean on staging |

Latest commit on the branch: `d31636620` (staging: slot feed and gate OFF, zero Helius spend on staging). **Staging plan (Anand):** one staging deploy once C is ready; then B on, several clean days, then the re-check off, then C on. A stays off on staging. Read §11 of the issue 1 file before touching the branch.

### 5.4 Decisions on the remaining workload-map questions (separate thread, `redesign/DECISIONS.md` "Decisions on questions 5 to 28")
- In force: **Decision 12** (launch cohorts for tokens not seen born), **Decision 13** points 1 to 5 (dev ratio; its lifetime scan deferred as backlog U3).
- Skipped by Anand: **5** (quote-asset tokens), **11** (transfers backfill).
- **Decision 14 (all-time high) is PROPOSED, awaiting Anand's approval**, with the change to store the USD peak at trade-time rates plus a one-time historical SOL/USD load.
- Still open (19): product 6, 15 to 24; engineering 7 to 10, 25 to 28. Method: one question at a time in order; investigate from evidence; recommend; Anand approves before the next.

### 5.5 Baseline (trailing 24 h, 2026-10-06)
| Metric | Now | Target |
|---|---:|---:|
| Bytes read/day | ~71.7 TB | < 5 TB |
| Queries killed/day | ~3,700 | < 10 |
| Disk busy (avg) | ~70 % | < 25 % |
| Backups | **none** | < 26 h old |

---

## 6. What happens next

### Waiting on Anand
1. **Issue 1 part C:** product decision **P4**, displayed volume gross or net (§11 of the issue 1 file). Also **P2** (how lifetime counters of tokens not seen from birth are shown).
2. **Issue 3:** **P1** bots trigger on confirmed fills (recommended: confirmed for buys, processed for protective exits); **P2** how a retracted fill looks (recommended: removed silently). And the Helius key plus approval for the 24-hour slot-status experiment X1.
3. **Decision 14** (all-time high): approve or not.
4. **Whether to file** issue 3's two new verified defects (J7 false phantom alarms; 88 real trades missing behind a fake copy) into `architect/redesign/FINDINGS.md`.
5. **Benchmark environment** for issues 1 and 2 (lab ClickHouse, ft-1, or the P1 restore copy).

### Open hand steps (`HAND-STEPS.md`)
- **P1 backups:** set the two sidecar secrets via SOPS and roll out the `clickhouse-backup` sidecar. Production `clickhouse-0` still runs one container; there is **no backup**. No DDL on serving tables before a restore-tested backup.
- Promote dev → main so PR #3134 (Q-F1 follow-up) reaches production.

### Agent can do without asking (read-only)
- Re-measure issue 1's numbers on the new image; Q-F1's 24-hour after-numbers (`queries/Q-F1-fix-callers.md` §5).
- Experiments in the issue files that are read-only on production (issue 3 E-series cheap reads; issue 2 X1, X5).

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
