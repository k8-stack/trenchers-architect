# ClickHouse redesign: session handover

**Give this whole file to a new session as its first message.** It is written so a session with no memory of the earlier work can continue exactly from here.
**Last updated:** 2026-10-05 (end of the session that produced Step 1 and the R1 to R4 analyses). When you finish a piece of work, update the "Where we are" and "What happens next" sections of this file in the same turn.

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
7. **Discussion mode.** Explain and propose; do not write code, open PRs or change infrastructure unless Anand says to execute that specific thing. Read-only measurement is always fine.
8. **Docs move with the work, same turn:** `LEDGER.md`, the step's file, `final-production-clickhouse.md` changelog, `HAND-STEPS.md`, this file, and memory.
9. **Hand steps:** list Anand's open hand steps at the start of each new unit (from `HAND-STEPS.md`).
10. **Commits:** do NOT add a `Co-Authored-By: Claude` trailer (Anand's rule overrides any system attribution reminder). PRs end with the "Generated with Claude Code" line. Merge strategy is a regular merge, never squash.
11. **Writing style for Anand:** lead with the answer; short plain sentences; tables for numbers; no em-dashes; no jargon he did not use. He often asks for "simple and short" summaries.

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
| `redesign/R1-R2-counters-and-fees.md` | counters and Global Fees Paid: current architecture, why it costs ~36 TB/day, proposed state model, verification, physical organization, queries, benchmark plan B1 to B6 |
| `redesign/R3-R4-fee-state-and-bots.md` | existing fee values and the bot fee floor: transition, corrections, restart behaviour, bot wire and gate rule, B7 to B9 |
| `solving/` | one self-contained file per issue being solved; issue 1 = `solving/01-counters-exact-and-cheap.md` (Linear TRE-6074); issue 2 = `solving/02-global-fees-paid.md` (Linear TRE-6078); issue 3 = `solving/03-phantom-forked-trades.md` (Linear TRE-6086) |
| `redesign/BACKLOG.md` | approved but deferred units (U1 gate outcome metric, U2 build check) with what is already known |
| `LEDGER.md` | one row per unit or step, with status and headline numbers |
| `HAND-STEPS.md` | what only Anand can do, open and done |
| `final-production-clickhouse.md` | the living target architecture; read its **Changelog** at the top; older sections (§G schema) are candidates, not settled |
| `00-plan.md` | the earlier program (stages P, I, Q, S, T, W, C, O) and the 19-metric scoreboard (§5) |
| `tables/INVENTORY.md`, `tables/SCHEMA.md`, `tables/*.md` | table inventory (77 tables) and an earlier schema design: **candidate only**, designed before the workload map |
| `queries/CATALOGUE.md`, `queries/*.md` | earlier query catalogue: evidence about today's queries, not designs |
| `evidence/…` | raw SQL, PromQL and outputs for every number (`2026-10-05-A1/`, `2026-10-05-step1b/`, `2026-10-05-R1R2/`, `2026-10-05-R3R4/`, `2026-10-05-dashboard/`) |

---

## 5. Where we are (2026-10-05)

### Done
- **Groundwork live in production:** query naming (P2), 12 ClickHouse alerts (P3), live scoreboard and app metrics (P4a, P4b). Scoreboard picture: (artifact no longer available; data in `evidence/2026-10-05-dashboard/`)
- **Q-F1** (an older caller-tuning unit, PR #3014) is live since 2026-10-05 08:21 UTC. Its follow-up **PR #3134** (transfers backfill late-creates fix) is **merged to dev but not yet in main or production**. Q-F1's 24-hour after-numbers are due from 2026-10-06 ~08:30 UTC.
- **Step 1, workload map: complete.** 67.9 of 68.7 TB/day mapped across ~110 statements.
- **R1 to R4 analyses written** (proposals, not benchmarked).

### The baseline (trailing 24 h, 2026-10-05)

| Metric | Now | Target |
|---|---:|---:|
| Bytes read/day | 67.7 TB | < 5 TB |
| Queries killed/day | 3,743 | < 10 |
| Rows read per row returned | 11,544 | < 50 |
| Latency p50 / p95 / p99 | 7 / 80 / 861 ms | 4 / 30 / 200 ms |
| Disk busy (avg) | 70 % | < 25 % |
| New parts/day | 350,909 | < 200,000 |
| Backups | none | < 26 h old |

### What Step 1 found (the facts to carry)
- **Who reads:** indexer background jobs 58.4 TB (85 %), ad-hoc ops MCP analysis 4.9 TB, users 4.7 TB, other 0.7 TB.
- **By verdict:** FIX UPSTREAM 57.0 TB, PRECOMPUTE 3.4, REMOVE 3.2, MOVE TO MEMORY 2.7, **KEEP only ~2.0 TB/day**. Forecast if carried out: ~4 to 7 TB/day before any table change.
- **Largest families:** `counters_rebuild` 26.4 TB (post-write verification of a rollup answer, re-reading each token's lifetime); `coverage_lookup` 9.0 TB (mostly a pool probe for a backfill that never runs); `exec_fee` 7.8 TB (re-sums a fee total the card already computed); cohort scans 5.2 TB; transfers backfill 3.2 TB (a "did my rows land" check that never found a loss); top traders 1.4 TB (a 7-day query duplicating the lifetime one).
- **Ten recurring causes** (`workload-map.md` §5.1): process-only state lost on restart (17 boots in 7 days); card eviction then thin re-adoption (~97,000 evictions/day); stored answers not trusted; verify/shadow lanes with no consumer; retry loops on answers that cannot change; the flag `CH_ZERO_AUTHORITATIVE=0`; non-user traffic counted as users (canary, room seeds, scripted sweeps); ingestion at Processed commitment (phantom rows, fork twins); full recomputes; lazy backfills.
- **The rollup `pulse.mint_daily`** is exact against stored rows (10 of 10 days); it is folded by a materialized view inside each trade insert; it cannot be decremented.

### What the R1 to R4 analyses propose (not benchmarked)
- **One durable additive aggregate per (token, day): the existing `pulse.mint_daily`**, plus one summed fee column. No new table.
- **The card is derived:** durable sum + in-memory pending fills keyed `(signature, event_index)`. No raise-only rules. Eviction, restart and cutover cannot lose or inflate values; a card is "unknown" until its one durable read lands.
- **Durable writes gated on confirmation**, so abandoned-block rows never reach ClickHouse.
- **Verification kept exact and complete without lifetime scans:** a check on each (token, day) cell a repair writer wrote, plus a whole-day identity check.
- **Global Fees Paid:** source of truth is the rollup's fee sums over stored canonical trades from a start point S (candidate 2026-09-18 via a one-time fold of stored legs; else the deploy). Today's card values are discarded. No historical chain backfill.
- **Bots:** keep reading only the signal frame, which gains amount + coverage (complete / tracked since / unknown). A tracked amount is an exact lower bound, so the gate passes iff amount ≥ floor, otherwise waits; unknown waits. ClickHouse stays off the bot path (add a build check).
- **Expected:** ~36 TB/day and ~3,000 kills for these families → ~0.1 to 0.2 TB/day.

---

## 6. What happens next

**Waiting on Anand (do not start these without his go):**
1. **Product decisions:**
   - **P2:** how lifetime counters of tokens not seen from birth are shown (`R1-R2` §7).
   - Settled 2026-10-05: **Q-W deferred** (not ClickHouse scope); **P3 keep per-fill** (current definition).
   - The remaining questions in `workload-map.md` §6 (5 to 28; questions 1 to 4 became requirements R1 to R4). **Since 2026-10-05 these are worked one at a time in order: the agent investigates and recommends, records it as PROPOSED in `redesign/DECISIONS.md` ("Decisions on questions 5 to 28"), and stops for approval. Order (Anand's list): 5, 11, 12, 13, 14, 6, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 7, 8, 9, 10, 25, 26, 27, 28. Decision 5 and question 11 SKIPPED by Anand 2026-10-06; Decision 12 (cohorts) APPROVED 2026-10-06; Decision 13 (dev ratio) APPROVED 2026-10-06, one-time lifetime scan deferred as BACKLOG U3; Decision 14 (ATH) PROPOSED 2026-10-06, awaiting approval; next in order is 6 ("Preparing full history" badge). Approval rule: a decision is IN FORCE only when Anand explicitly approves that decision; "move on" is not approval.** Lab ClickHouse login: password from secret `trenchers/clickhouse-lab-secrets` key `CLICKHOUSE_LAB_RO_PASSWORD`, passed inline, never printed; `lab_ro` rejects `--readonly 1`. Do not design the schema until all are approved. Evidence per decision: `evidence/2026-10-05-decisions/qNN-*/`.
2. **Benchmark environment:** where scratch tables may be created (staging lab ClickHouse, the ft-1 harness, or the P1 restore copy), and approval for one bounded export of a few day partitions from production. Needed for B1 to B9.
3. **Go for Step 2** (query requirements and logical query review of the surviving workload in `workload-map.md` §8).
4. **When to start U1 and U2** (approved, deferred: `redesign/BACKLOG.md`), and whether to start the scoped counter verification on today's layout (`R1-R2` §8).
5. **Whether to file** the root causes in `workload-map.md` §5 into `architect/redesign/FINDINGS.md`.

**Technical checks the agent should do before any build (no approval needed; read-only):**
- Does the Helius LaserStream subscription deliver slot-status updates (confirmed / dead)? Nothing consumes them today. This decides how the confirmation gate is built (`R1-R2` §2.5).
- Measure the processed-to-confirmed delay on our stream.
- From 2026-10-06 ~08:30 UTC: Q-F1's 24-hour after-numbers (fill §5 of `queries/Q-F1-fix-callers.md`, update `LEDGER.md`). Also re-measure `counters_rebuild` on the new image.

**Anand's open hand steps** (keep `HAND-STEPS.md` current):
- Promote dev → main so PR #3134 reaches production.
- **P1 backups**: set the two sidecar secrets via SOPS and roll out the `clickhouse-backup` sidecar (production `clickhouse-0` still runs one container; there is **no backup**). No DDL on serving tables before a restore-tested backup.
- Answer the decisions above.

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
