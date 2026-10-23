# ClickHouse query + schema redesign: the plan

**Written:** 2026-10-05 · **Revised:** 2026-10-05 (order of work, §4) · **Owner:** Anand · **Status:** PLAN (analysis is read-only; nothing here changes production)
**Note (2026-10-23):** steps 2 to 8 below were in effect replaced from 2026-10-06 by solving the workload one issue at a time (`solving/`, 14 issues; state in `CONTEXT.md` §5). The schema questions of steps 4 and 5 survive as backlog T1 and issue 9's `tables/transfers-rebuild-plan.md`. This file is kept as the original plan.
**Brief this plan answers:** `redesign/00-BRIEF.md` (Anand, 2026-10-05, verbatim)
**Program this belongs to:** `00-plan.md` (stages, unit method, ledger). This file is the plan for the redesign itself: what we analyse, in what order, what each step produces, and how the result is judged.

---

## 0. The one-page version

**What we are doing.** Redesigning the ClickHouse data model and the query layer together, from what the product needs and what production measures. Not tuning queries one by one, and not keeping the current schema because queries depend on it.

**What the evidence already says** (trailing 24 h to 2026-10-05 07:00 UTC, `evidence/2026-10-05-dashboard/lanes.txt`):

| Who reads | Calls/day | TB read/day | Share | Lost queries/day |
|---|---:|---:|---:|---:|
| Background jobs inside the indexer (rebuild, repair, verify, backfill) | 1,042,762 | 58.4 | 85 % | 3,936 |
| Our own ops and monitoring queries | 2,209 | 4.9 | 7 % | 10 |
| Users (terminal screens, charts, API) | 476,849 | 4.7 | 7 % | 71 |
| Everything else (AI, writer, unlaned) | 17,800 | 0.7 | 1 % | 0 |
| **Total** | 1,539,620 | 68.7 | | 4,017 |

So the system is not expensive because users ask hard questions. It is expensive because **the indexer spends 85 % of all reads talking to itself**: rebuilding answers it could keep, checking facts it already knows, and repairing data that arrived wrong. 98 % of lost queries are those same background jobs. Users already cost less than the whole 5 TB target.

This changes the order of the work. The first question for each expensive query is **"should this query exist?"**.

**The order (revised, §4).** Schema and queries are both poor, so neither can be the fixed point for the other. We do not optimize today's queries against today's schema, and we do not design the new schema around today's queries. Between them sits a schema-free statement of what each query must answer:

1. **Workload map:** should this work exist?
2. **Query requirements and logical query review:** what answer is needed, what data it really requires, whether today's query is logically right. No physical tuning.
3. **Access-pattern analysis:** how the required answers are accessed.
4. **Current-schema diagnosis:** why today's layout serves those patterns badly.
5. **New schema and data model.**
6. **Final query design:** the optimal query, written for the new schema.
7. **Benchmark:** old against new, on real data.
8. **Migration:** with validation and rollback.

Steps 1 to 6 are read-only desk work on code and production metrics, each producing one named file. The production scoreboard is used in every step.

**Where we are.** Step 1 is complete (`workload-map.md`): 67.9 of 68.7 TB/day mapped. About 2 TB/day is work that should stay as it is; the forecast after the verdicts is roughly 4 to 7 TB/day before any table change. Step 2 takes the surviving workload in `workload-map.md` §8.

**What is blocked on Anand.** P1 backups (no production table changes before a restore-tested backup), merging PR #3134, and the questions in `workload-map.md` §6.

---

## 1. Acceptance criteria

These are the judge. A design that does not explain how it moves them is not accepted. "Now" is the pre-optimization starting line.

| Metric | 30 Sep baseline | Now (05 Oct) | Target | Live series |
|---|---:|---:|---:|---|
| Bytes read/day | 60.4 TB | 67.7 TB | < 5 TB | `clickhouse:scoreboard:select_read_bytes:24h` |
| Queries killed/day | 2,829 | 3,743 | < 10 | `…:select_code159:24h` |
| Rows read / row returned | 9,175 | 11,544 | < 50 | `…:rows_read_per_row_returned:24h` |
| Latency p50 / p95 / p99 | 6 / 63 / 786 ms | 7 / 80 / 861 ms | 4 / 30 / 200 ms | `…:select_latency_ms:24h` |
| Average disk busy | 58 % | 70 % | < 25 % | `…:disk_busy_avg:24h` |
| New parts/day | 358,558 | 350,909 | < 200,000 | `…:new_parts:24h` |
| Phantom rows/day | 270 | 199 | 0 | `…:forked_rows:1d` |
| Rollup safety-check refusals | 44.5 % | 36.5 % | 0 % | `…:rollup_refused:ratio24h` |
| Backups | none | none | < 26 h old | `…:backup_age_hours` (after P1) |

Full 19-row scoreboard: `00-plan.md` §5. Picture: (artifact no longer available; data in `evidence/2026-10-05-dashboard/`).

**A read budget, to make "< 5 TB" concrete.** This is a working hypothesis that steps 1 to 6 must confirm or replace, not a promise:

| Lane | Now | Budget | How it could get there |
|---|---:|---:|---|
| Background | 58.4 TB | < 1.5 TB | most families eliminated (answers kept incrementally, facts kept in memory, upstream causes fixed); survivors read rollups |
| Users | 4.7 TB | < 2.5 TB | token-first layout for raw history, rollups for top traders and long charts |
| Ops | 4.9 TB | < 0.5 TB | our own measurement must not be a top-10 reader |
| Other | 0.7 TB | < 0.5 TB | name and bound the unlaned statements |

The targets must not be reached by hiding failures or dropping useful product behaviour (brief, "Prioritization").

---

## 2. What we already have, and what it is worth

Work done before the brief is input, not conclusion. Each item is listed with how far it can be trusted.

| Asset | File | Brief step it feeds | Trust |
|---|---|---|---|
| Query-family instrumentation, 91 families, 99.92 % of selects named | `ops/P2-shape-ids.md` | all | measured on prod |
| Alerts and recording rules, 12/12 healthy | `ops/P3-alerts.md` | 9 | measured on prod |
| Live scoreboard and app-side metrics | `ops/P4a-…`, `ops/P4b-…`, `TELEMETRY.md` | 9, 10 | measured on prod |
| Table inventory, 77 tables with writer, readers, cost, verdict | `tables/INVENTORY.md` + 26 cards | 2, 3 | measured 01 Oct; re-check numbers that moved |
| Query catalogue, 49 families with caller, trigger, cost, EXPLAIN | `queries/CATALOGUE.md` + 27 cards | 1, 2, 7 | measured 30 Sep, before shape ids; asks "how to make it cheaper", never "should it exist" |
| Schema review, target DDL for 26 tables | `tables/SCHEMA.md` | 4, 5, 6 | **candidate only.** It was designed before any use-case review, to serve the queries as they are. Every key and partition in it must be re-justified against the step 1 verdicts and the step 2 requirement cards. Tables whose queries disappear may need no redesign at all. |
| Q-F1 caller fixes | `queries/Q-F1-fix-callers.md`, PR #3014 | 7 | correct whatever the redesign decides; continues |

**Gaps the brief exposes:**
1. No product view. No card says which screen or job needs the answer, how fresh, or how often it changes.
2. No elimination list. Nothing asks whether a query should exist.
3. The schema was designed around today's queries.
4. No benchmark on realistic data, and no old-versus-new correctness comparison.
5. No migration plan per table.
6. The lane split in §0 was not known until today.

---

## 3. Rules

0. **Correctness is never traded for fewer reads** (Anand, 2026-10-05, `redesign/DECISIONS.md` C1 to C7). Optimize the work, not just the SQL; schema and queries together; no unnecessary new tables; corrections and failures handled without full historical rebuilds; metrics as proof; product semantics preserved. Implementation is determined from code, schema, workload and metrics; only genuine product decisions go to Anand.

From the brief (its rules 1 to 15), plus the program's own:

1. Order of work is fixed (§4): workload map → query requirements and logical query → access patterns → schema diagnosis → new schema → final queries → benchmark → migration. No step decides what belongs to a later step (§4.1).
1a. Do not optimize a current query against the current schema, and do not design the new schema from current queries. Removing work that should not exist is not optimization and may proceed.
2. Production evidence beats assumption. If prod can answer it, measure it. A claim with no number and no source is written as UNKNOWN with the experiment that settles it.
3. Every `PARTITION BY`, `ORDER BY` and index choice names the query families it serves, the ones it hurts, and the granules it skips.
4. Every query rewrite has a measured reason: rows and bytes before, expected after.
5. A bad schema is not kept for its queries. A bad query is not kept for its schema. A query that exists because something upstream is broken is fixed upstream.
6. Analysis is read-only. Prod reads use `kubectl --context franktrench-production-admin … clickhouse-client --readonly 1`, one statement at a time.
7. No DDL on a serving table before P1 (backup restored and row-counted).
8. No migration is recommended until correctness comparison and rollback are written.
9. Docs move with the work: `LEDGER.md`, the step's file, `final-production-clickhouse.md` changelog, `HAND-STEPS.md`, memory, same session.
10. Only verified defects go to `architect/redesign/FINDINGS.md`. Observations stay as open questions.

---

## 4. The order of work, and why it is this order

> **Revised 2026-10-05 on Anand's instruction.** The first version of this plan went from the workload map straight to access patterns, and put "query redesign" after the schema. It never separated *what a query must answer* from *how a query is physically tuned*. That left a circular dependency. This section replaces it.

### 4.0 The problem this order solves

Both halves of the system are poor at once: the schema and data organization, and many of the queries. That creates two traps.

| Trap | What it looks like | Why it is wrong |
|---|---|---|
| **Optimize today's queries against today's schema** | "Add a bound, a PREWHERE, a better key match, a cache, and this query gets 10× cheaper." | The schema is about to be redesigned. The tuning is thrown away, and worse, a tuned bad query looks acceptable and survives into the new design. |
| **Design tomorrow's schema around today's queries** | "98 % of reads filter by mint, so sort by mint." | Today's reads include queries that should not exist, queries that ask for more than the product needs, and queries shaped by the current layout. A schema built from them preserves their mistakes. |

The way out is to put a **schema-free statement of each query** between the two:

> **First determine what the product actually needs, then determine what the correct query should logically do, then determine the access pattern, then design the physical schema around those requirements, and finally write and optimize the query specifically for the new schema.**

```text
1. Workload map                  Should this work exist at all?
        ↓
2. Query requirements and        What answer does the product need? What data does that
   logical query review          really require? Is today's query logically correct?
                                 What unnecessary work goes? (No physical tuning.)
        ↓
3. Access-pattern analysis       How will the REQUIRED answer be accessed: filters, time
                                 ranges, cardinality, result size, frequency, freshness.
        ↓
4. Current-schema diagnosis      Why does today's physical organization serve those
                                 access patterns badly?
        ↓
5. New schema / data model       Tables, PARTITION BY, ORDER BY, types, rollups,
                                 projections, current-state tables, built on steps 2-3.
        ↓
6. Final query design            The optimal ClickHouse query for each requirement,
                                 written for the new schema.
        ↓
7. Benchmark                     Old system vs new schema + new queries, real data.
        ↓
8. Migration                     Safe cutover with validation and rollback.
```

**The key distinction.** We do not "optimize the current query". We understand the correct answer → define the correct logical query → understand its access pattern → design the schema → implement the final optimized query.

**What "logical query" means here.** A statement of the question in terms of the product's facts, with no reference to how data is stored: which facts (trades of a token, a wallet's fills, a token's holders), which filter, which time range, which grouping and aggregation, which order, how many results, and the correctness rules (deduplication, forks and commitment level, decimals, rounding, tie-breaks). It names no table, key, partition, index, projection, `PREWHERE`, `FINAL` or setting. Two different physical schemas must be able to answer the same logical query.

### 4.1 What each step may and may not decide

This table is the guard. A step that finds itself deciding something in a later row stops and records it as input for that step.

| Step | Decides | Must NOT decide |
|---|---|---|
| 1 Workload map | whether the work exists; who needs it; root causes | anything about SQL or storage |
| 2 Logical query review | the required answer; the minimal data it needs; logical defects of today's query; work to remove | key alignment, index use, bounds added for speed, caching, settings, any rewrite tuned to today's tables |
| 3 Access patterns | filters, ranges, cardinality, result size, frequency and freshness of the *required* answers | table layout; and it must not read patterns off today's SQL where step 2 changed the requirement |
| 4 Schema diagnosis | why today's layout serves those patterns badly, with measured cost | the fix |
| 5 New schema | tables, split of history / aggregate / current state, partition, sort key, types, rollups, projections, TTL, what leaves ClickHouse | the final SQL text |
| 6 Final queries | the SQL for the new schema, expected rows, bytes, latency | changes to requirements (that reopens step 2) |
| 7 Benchmark | whether the forecast holds on real data, and whether answers match | scope |
| 8 Migration | order, backfill, shadow, cutover, rollback, phases | design |

**What is still allowed before step 5.** Removing work that should not exist. A Step 1 verdict of FIX UPSTREAM, MOVE TO MEMORY or REMOVE does not depend on any schema, so it can ship as its own unit as soon as it is reviewed (§8). That is deleting or relocating work, not tuning a query. An emergency safety limit on a query that is harming production is also allowed, and is recorded as temporary.

**What is not allowed before step 5.** Any unit whose content is "make this existing query cheaper on the current tables": adding bounds for speed, reordering predicates for the current key, new projections or skip indexes on current tables, caches placed in front of a query whose requirement has not been reviewed. The earlier queue items Q-R1a, Q-B1, Q-C1, Q-R2 and Q-R1b (`00-plan.md` §4) were this kind of unit. They are **retired as units**; what they learned is input to steps 2 and 6. Q-F1 (PR #3014, already live) was done under the old plan; it stays, it is measured, and nothing more is built on that pattern.

**The metrics run through every step.** The production scoreboard (§1) and the query-family metrics are not a step. Step 1 uses them to rank and to find waste; step 2 to see how far today's query is from the required answer (rows read per row needed); step 3 to weight patterns; step 4 to cost each mismatch; steps 5 and 6 to forecast; step 7 to verify; step 8 to accept each phase.

---

### Step 1 · Workload map

**Question.** Should this workload or query exist at all?

**Method per family.** Trace the call chain to what starts it (route, WebSocket push, timer, another job). Name the consumer. State the answer needed in one sentence. Freshness class. Ask rate against change rate. Root cause if it exists to repair, verify or rediscover. Verdict: KEEP, PRECOMPUTE, CACHE, MOVE TO REDIS, MOVE TO MEMORY, REMOVE, FIX UPSTREAM.

**Scope.** Every family above 50 GB/day or 10,000 calls/day or with any lost query, in cost order.

**Output.** `workload-map.md`. The elimination list (brief deliverable 5) starts here: every REMOVE, MOVE and FIX UPSTREAM verdict with what must be true before the query can be switched off.

**State.** Complete on 2026-10-05: ten areas, 41 families, about 110 statements, 67.9 of 68.7 TB/day. Verdict totals and the surviving workload are in `workload-map.md` §1 and §8.

**Done when.** Every in-scope family has a verdict with evidence, and the open product questions are answered or parked.

### Step 2 · Query requirements and logical query review (new)

**Question.** For each family that survives step 1: what answer does the product actually need, what data does that answer really require, is today's query logically correct, and what unnecessary work should be removed?

**Applies to.** Families with verdict KEEP or PRECOMPUTE (they stay in ClickHouse); the *residual* query of a FIX UPSTREAM family (for example a verify scoped to what was written); and MOVE families, for the requirement only, so that the replacement is correct.

**Method per family: one requirement card.**

```text
REQUIREMENT        one sentence, in product terms
CONSUMER           screen / API / bot / job (from step 1)
LOGICAL QUERY      facts needed · filter · time range · grouping and aggregation ·
                   order · limit · result shape and typical size
CORRECTNESS RULES  deduplication · forks / commitment level · decimals and rounding ·
                   tie-breaks · what "complete" means · behaviour on missing data
FRESHNESS          class, and what staleness the consumer tolerates
CONSISTENCY        must it agree with another answer shown beside it? (e.g. counters vs tape)
TODAY'S QUERY      what it actually computes (from the SQL and the code around it)
LOGICAL REVIEW     is it correct against the requirement?
                   what does it read or compute that the requirement does not need?
                     - columns never used
                     - time range wider than the answer needs
                     - re-derivation of something already known or already stored
                     - per-item calls where the consumer needs a set (or the reverse)
                     - work repeated because a result is not kept
                     - dedup or ordering done in the query because of how data is written
                   what does the requirement need that it does NOT provide?
MINIMAL DATA       the smallest set of facts that can answer the requirement
                   (rows-needed per answer; compare with rows read today)
OPEN QUESTIONS     product answers needed
```

**Rules for this step.**
- Write the logical query without naming any table, key, partition, index or setting.
- Judge today's query only for **logical** defects. "It scans too much because the key is wrong" is a step 4 finding, not a step 2 finding.
- Do not rewrite today's SQL. Do not propose bounds, caches or hints.
- "Rows needed per answer" comes from the requirement and the data's real cardinality (measured), not from what today's query reads.

**Output.** `redesign/02-query-requirements.md`: one requirement card per surviving family, and a summary table (family, requirement, logical defects found, minimal data, rows needed vs rows read today).

**Done when.** Every surviving family has a logical query that a person could implement on any reasonable schema, its logical defects are listed with evidence, and product questions are answered or parked.

### Step 3 · Access-pattern analysis

**Question.** How will the *required* answers be accessed?

**Method.** For each logical query from step 2: the filter columns and their cardinality and skew (measured on production data: tokens by size, wallets by activity), the time ranges really needed, result size, call frequency and concurrency, freshness, and whether it is a point read, a range read, a top-N or an aggregate. Frequencies come from production metrics for the families that keep their shape; where step 2 changed the requirement, frequency is re-derived from the consumer (how often the screen or job needs it), not copied from today's call count. Then group logical queries that share a pattern, weight each pattern by expected calls and data touched, and name each logical data set's **dominant patterns** and the patterns that must not get worse.

**Output.** `redesign/03-access-patterns.md`.

**Done when.** Every logical data set has its dominant patterns named and weighted from measured cardinalities and frequencies.

### Step 4 · Current-schema diagnosis

**Question.** Why does the existing physical organization perform badly for these access patterns?

**Inputs.** Engine, keys, granularity, types, codecs, parts, merges and mutations per table already exist in `tables/INVENTORY.md`, the table cards and `tables/SCHEMA.md`; numbers older than a week are refreshed.

**Method.** For each table, set its layout against the step 3 patterns and state each mismatch plainly ("the required read is by token; the sort key starts with slot; a token's rows are spread over N parts") with its measured cost (rows read per row needed, parts and partitions opened, merge bytes, mutations). Also diagnose the write side: part creation, merge pressure, mutation load.

**Output.** `redesign/04-schema-diagnosis.md`.

**Done when.** Each mismatch is tied to a number and to the logical queries that pay for it. No fixes are proposed.

### Step 5 · New schema and data model

> **Input recorded 2026-10-06:** the table requirements from issue 1's exact daily verification (`../solving/01-counters-exact-and-cheap.md` §5.4, `redesign/BACKLOG.md` T1) are mandatory inputs to this step.

**Question.** What is the right logical and physical model for the validated requirements and access patterns?

**Method.** Decide in this order, data set by data set:
1. **What exists.** Split immutable history from mutable current state. Split raw from aggregate. Give a workload its own table when its pattern conflicts with the dominant one. Decide what leaves ClickHouse.
2. **Where each answer lives.** Raw history, rollup, value maintained at write time, memory, Redis.
3. **Partition.** From required time ranges, retention, volume, parts per partition, partitions touched per read. Not from habit.
4. **Sort key and primary key.** From the dominant patterns: which columns let ClickHouse skip the most. Each key column gets its reason, what it clusters, which logical queries gain, which may lose.
5. **Physical details.** Granularity, types, codecs, projections, TTL. `tables/SCHEMA.md` holds measured codec and granularity results; reuse what survives. Its keys and partitions are candidates only, because they were designed around today's queries.

**Output.** `redesign/05-target-model.md` (the brief's table-by-table format) and `redesign/05b-architecture.md` (the overall picture, drawn from the actual workload).

**Done when.** Every choice cites the logical queries and patterns it serves; every table to be removed or moved has a named replacement for each reader.

### Step 6 · Final query design

**Question.** What is the optimal ClickHouse query for each requirement, on the new schema?

**Method.** For each requirement card: the old query, why it was expensive (from step 4), the new organization (from step 5), the new SQL, and expected rows scanned, bytes read and latency. This is the first and only place physical tuning is done, and it is done once, against the schema that will exist.

**Output.** `redesign/06-final-queries.md`, and the completed elimination list `redesign/06b-queries-to-eliminate.md` (from steps 1 and 2).

**Done when.** The per-lane read budget (§1) is rebuilt from these files, family by family, and compared with the targets.

### Step 7 · Benchmark and correctness

**Question.** Do the new schema and new queries deliver the forecast on real data, with the same answers?

**Where.** Not on production serving tables. Candidates, decided at the start of this step with measured capacity: the staging lab ClickHouse, the ft-1 benchmark harness, or a restored copy. The P1 restore drill produces a full real copy; using it as the benchmark data gives the drill a second purpose. If only a sample fits, it is whole tokens with full history drawn across the size distribution, not a time slice.

**What.** For each top family: literal parameter sets from production (median, p95 and worst calls), run old and new, recording rows read, bytes read, parts and partitions read, p50/p95/p99, CPU, disk I/O.

**Correctness.** Old and new on the same data, compared per answer type: trade ordering, timestamps, decimals, prices, volumes, token identity, holder balances, PnL, market cap, aggregation semantics, history completeness. The correctness rules on each requirement card are the test list. A difference is explained and accepted in writing, or the design changes.

**Output.** `redesign/07-benchmark.md`.

**Done when.** Every phase proposed in step 8 has a measured before and after on realistic data and a passing correctness comparison.

### Step 8 · Migration

**Question.** How do we get there safely?

**Method.** Phases ranked by bytes × frequency × latency × product importance × failure rate. Each phase: exact problem, exact change, affected tables and queries, expected metric movement, risk, validation, rollback. Each table: new table beside → backfill → validate → shadow read comparison → switch reads → monitor → retire old. Accounts for backfill cost, load on production, disk headroom (222 GiB free of 504 on 2026-10-05; trades is 303 GiB, so it cannot be copied whole), backup, dual writes and cutover.

**Output.** `redesign/08-migration-plan.md`, and last, written from measured results, `redesign/09-executive-diagnosis.md` (why the system was expensive; schema, queries, data model or all three; the highest-leverage changes).

**Done when.** Anand can read each phase and say go or no-go without asking what it touches or how to undo it.

---

## 5. Deliverables and where they live

In `architect/clickhouse-optimization/` (`redesign/` unless shown otherwise).

| Brief deliverable | File | Step |
|---|---|---|
| (the brief) | `redesign/00-BRIEF.md` | done |
| (requirements and decisions from Anand, with rationale; superseded answers kept as record) | `redesign/DECISIONS.md` | every step reads it first |
| (R1 counters and R2 fees: full chain from requirement to proposed model, organization, query and benchmark plan; a vertical slice through steps 2 to 7 for these two problems, done first at Anand's request) | `redesign/R1-R2-counters-and-fees.md` | analysis and proposal written 2026-10-05; benchmark not run |
| 2. Workload map | `workload-map.md` | 1 |
| (requirement cards and logical queries) | `redesign/02-query-requirements.md` | 2 |
| (access patterns) | `redesign/03-access-patterns.md` | 3 |
| (schema diagnosis) | `redesign/04-schema-diagnosis.md` | 4 |
| 3. Table-by-table redesign | `redesign/05-target-model.md` | 5 |
| 6. New architecture | `redesign/05b-architecture.md` | 5, finalised after 7 |
| 4. Query redesign | `redesign/06-final-queries.md` | 6 |
| 5. Queries to eliminate | `redesign/06b-queries-to-eliminate.md` | starts in 1, completed in 6 |
| (benchmark and correctness) | `redesign/07-benchmark.md` | 7 |
| 7. Prioritised implementation plan | `redesign/08-migration-plan.md` | 8 |
| 1. Executive diagnosis | `redesign/09-executive-diagnosis.md` | 8, written last |

Earlier labels: A1 = step 1; A2 = step 3; A3 = step 4; A4 = step 5; A5 = step 6; A6 = step 7; A7 and A8 = step 8. Step 2 is new.

When a deliverable settles a point, `final-production-clickhouse.md` (the living target) is revised and its changelog gets a line. Existing table and query cards gain a link to the row that decided them; they are not rewritten.

---

## 6. Starting hypotheses

> **Results so far (2026-10-05, `workload-map.md`):** H1 refuted (the counters rebuild is 99.9 % post-write verification; the gate causes 24 calls/day). H2 partly (exec fee is triggered when the coverage sweep settles a mint, and re-reads a total ingestion already computed). H3 confirmed for terminal completeness and tokens born live; the larger cost was a pool probe nobody had costed (8.1 TB). H11 refuted (monitoring is 31 GB/day; the ops lane is ad-hoc ops MCP scans). The "36.5 % refused" criterion in §1 counts a door that is closed by construction and needs redefining. **Step 1 complete (same day):** H4 confirmed in a different form (the transfers backfill is a genuine finite job whose cost is a landed-check that never found a loss; cohort scans re-read stored results; candle repair mostly rebuilds correct candles). H5 confirmed and sharper (a 7-day arm duplicates the lifetime arm; the rollup read is disabled by a hard-coded `false`). H6 split (the summary re-read is waste; the raw scan is a real one-time backfill of pre-08-20 peaks). H7 and H8 cannot be judged from today's reads: after Step 1 very little legitimate work reads raw trades or transfers (§8 of the workload map). H9 half right (immutable facts, but asked after eviction and re-adoption, and the largest block is a retry loop on a fact that does not exist). H10 stronger than stated (no product path reads holder data from ClickHouse; the two lanes that do have served nothing in 30 days). H12 confirmed as cause T8.

From the brief's "important existing findings" and today's lane split. These are evidence to test, not conclusions. Each names the test that settles it.

| # | Hypothesis | Evidence today | The test (step) | If true |
|---|---|---|---|---|
| H0 | The dominant cost is the indexer's own background work, not users. | Background lane 58.4 of 68.7 TB (85 %), 3,936 of 4,017 lost queries. | step 1 confirms per family which are repair, verify or rediscovery. | Elimination comes before layout; the user-facing schema can be designed for a 5 TB workload, not a 68 TB one. |
| H1 | `counters_rebuild` (27.9 TB, 41 %) should mostly not exist. | Runs when the `mint_daily` gate refuses (36.5 % of answers) and on every post-write verify (`CH_SHADOW_VERIFY_POST_WRITE=1`), driven by 30 s sweeps. 2,862 of 20,030 calls killed. | step 1: split calls by trigger (gate refused vs verify); find why the gate refuses (which ledger day, which drift). | Fix the gate and the verify policy; the raw rebuild becomes a rare repair path. |
| H2 | `exec_fee` (9.8 TB) rides inside the counter rebuild and has no rollup door. | Caller `rebuild_exec_fees_sql_bounded` from `rebuild_counters_inner`. | step 1: which surface shows exec fee, how fresh; step 5: a per-mint fee column maintained at write time or in `mint_daily`. | Disappears with H1 or becomes a rollup read. |
| H3 | Coverage and completeness lookups (`coverage_lookup` 8.4 TB, `terminal_completeness` 0.5 TB, ~270 k calls) ask ClickHouse what the indexer already knows. | Sweep every 30 s with up to 128 probes; WS status push every 5 s for up to 32 open rooms, new client per call. | step 1: what the indexer holds in memory at that moment; change rate of coverage per mint. | Coverage becomes writer-owned state in memory or Redis; ClickHouse keeps a durable copy nobody polls. |
| H4 | Repair jobs compensate for upstream defects (`candle_repair`, `transfers_backfill` 3.2 TB, `cohort_backfill` 2.1 TB, `cohort_birth` 1.5 TB, `creator_repair`, `dev_ratio` 1.5 TB). | Each is a timer-driven sweep in the indexer. | step 1: for each, the defect it repairs, how often that defect occurs now, and whether it is a one-time historical backfill or permanent. | One-time backfills get an end date; permanent repairs are replaced by fixing the cause. |
| H5 | `top_traders` (1.4 to 1.6 TB, the largest user-facing family) reads raw trades although `trader_pnl_daily` exists. | Caller `build_trader_agg_sql_inner`; 20 s in-process cache. | step 1: does the aggregate hold what the screen shows (windows, fields)? step 3: its key is (mint, trader, day) but readers group by trader. | Serve from the aggregate, with a key that matches the read. |
| H6 | `ath_seed` (1.2 TB) recomputes a value that only rises. | Runs per rebuild after a `mint_price_summary` miss for history before 20 Aug. | step 1: how many mints still miss; step 5: running max in `mint_daily`. | One finite backfill, then zero reads. |
| H7 | `trades` should be token-first. | 98.8 % of read bytes filter by mint on a (slot, signature, event_index) key; 81 to 83 % of all reads hit trades. | step 3 on the surviving families only: after H1 to H6, what still reads raw trades, and by what key and time range? | Sort key led by mint; partition and granularity chosen from the surviving reads (tape, charts from trades, traders). |
| H8 | `transfers` partitioning is wrong for its reads. | 890 day partitions, 2,072 parts, 26.6 M rows per call, p95 12 s. | step 1 first: its main reader is the backfill (H4). step 3: what user-facing read remains. | Layout follows the surviving reader, or the table shrinks to a retention window. |
| H9 | Point lookups (`creates` 169 k rows/call, `mint_daily` 202 k, `graduations`, `holder_book_meta`, `token_card`, `coverage`) are current-state lookups on analytical tables. | 120 k to 240 k calls/day each, one row returned. | step 1: who asks and how often the answer changes (a create never changes). | Immutable facts cached by the asker; the tables keep a small-granule layout for the cold path. |
| H10 | `holder_state` models mutable current state as append-only history. | +8.3 M rows/day, no expiry, 2.2 M rows read for 45 returned. | step 1: who needs holders, how fresh; step 5: current state versus history split. | Current state held where it is mutated; ClickHouse keeps what analysis needs. |
| H11 | Our own measurement is too expensive. | Ops lane 4.9 TB/day; four unnamed statements read 3.6 TB with ~400 calls each. | step 1: identify them (rollup CronJob, scoreboard duplicate checks, burn ledger, dashboards). | Bound them; measurement must cost under 0.5 TB. |
| H12 | The 36.5 % gate refusal and the 199 phantom rows/day are upstream correctness problems that generate read load. | Gate refusals trigger H1; fork re-lands produce duplicates that repairs then chase. | step 1 root-cause column; link to `architect/redesign/FINDINGS.md` for the fork findings. | The commitment gate on the trades lane removes a class of repair reads. |

---

## 7. Priority order inside step 1

Families are taken in this order (TB/day read, trailing 24 h on 2026-10-05; lost = timeouts and cancels):

| # | Family | Lane | TB/day | Calls/day | Lost | Main table |
|---|---|---|---:|---:|---:|---|
| 1 | counters_rebuild | background | 27.9 | 20,030 | 2,862 | trades |
| 2 | exec_fee | background | 9.8 | 34,818 | 1.7 TB in killed calls | trades |
| 3 | coverage_lookup | background | 8.4 | 38,525 | 337 | coverage |
| 4 | the four unnamed ops statements | ops | 3.6 | ~900 | 10 | to identify |
| 5 | transfers_backfill | background | 3.2 | 2,630 | 0 | creates, transfers |
| 6 | cohort_backfill | background | 2.1 | 38,435 | 0 | cohorts |
| 7 | top_traders | users | 1.6 | 2,626 | 0.4 TB in killed calls | trades |
| 8 | dev_ratio | background | 1.5 | 25,645 | 0 | creates |
| 9 | cohort_birth | background | 1.5 | 18,845 | 0 | trades |
| 10 | mint_daily_counters | background | 1.4 | 140,493 | 13 | mint_daily |
| 11 | ath_seed | background | 1.2 | 43,644 | 0.1 TB in killed calls | mint_price_summary |
| 12 | candle_repair | background | 0.9 | 4,765 | 0 | trades |
| 13 | terminal_marks | users | 0.7 | 9,309 | few | dex_orders |
| 14 | holder_state_owners | background | 0.6 | 5,738 | 0 | holder_state |
| 15 | terminal_completeness | users | 0.5 | 234,183 | 0 | coverage |
| 16 | holder_book_meta_lookup | background | 0.5 | 126,855 | 9 | holder_book_meta |
| 17 | search_mint_in | users | 0.4 | 37,833 | 0 | several |
| 18 | creates_lookup | background | 0.4 | 124,158 | 0 | creates |
| 19 | tape_page | users | 0.4 | 1,418 | few | trades |
| 20 | chart_1m, chart_1s | users | 0.7 | 141,643 | 0 | candles |

The first twelve rows are about 63 of the day's 68.7 TB, and all but one are background or ops. The remaining families follow in cost order until the scope rule in step 1 is met. Rows 1 to 4 are done (`workload-map.md`).

---

## 8. Sequence and gates

| Order | Work | Who | Needs | Output |
|---|---|---|---|---|
| now | Merge PR #3134 (Q-F1 follow-up fix) | Anand | checks green | closes the gap left by the early merge of #3014 |
| now | P1 backups: two secrets, sidecar rollout | Anand | a quiet hour | unblocks every table change; gives step 7 its data |
| now | Answer the questions in `workload-map.md` §6 | Anand | | decides which upstream fix is chosen |
| 1 | Step 1 for the remaining families | agent | read-only | DONE 2026-10-05 |
| 2 | Step 2 requirement cards for the survivors | agent, reviewed with Anand | step 1 verdicts; product answers | `02-query-requirements.md` |
| 3 | Step 3 access patterns | agent | step 2 | `03` |
| 4 | Step 4 schema diagnosis | agent | step 3 | `04` |
| 5 | Step 5 new schema and data model | agent, design reviewed with Anand | steps 2 to 4 | `05`, `05b` |
| 6 | Step 6 final queries | agent | step 5 | `06`, `06b` |
| 7 | Step 7 benchmark and correctness | agent | a benchmark environment; P1 restore helps | `07` |
| 8 | Step 8 migration plan and diagnosis | agent, approved by Anand | step 7 | `08`, `09` |
| then | Execute phases one unit at a time | per phase | P1 for any DDL; Anand's go per phase | scoreboard moves |

**Gates between steps.** A step starts only when the previous step's "done when" holds for the families it needs, and Anand has said go. A family can move ahead of others (the largest families first), but no family skips a step.

**Work that runs in parallel with the analysis.** Step 1 verdicts that remove or relocate work (FIX UPSTREAM, MOVE TO MEMORY, REMOVE) need no schema decision. Each can be proposed as its own unit once reviewed, and follows the unit method (card, before number, change, after number). This is where most of the read reduction is expected to come from: the first four areas forecast about 45 TB/day gone this way.

**Review points with Anand.** After step 1 complete; after step 2 (are these the right requirements?); after step 5 (the design); after step 7 (the proof); step 8 (go or no-go per phase).

---

## 9. Product questions for Anand

Code shows what the system does. It does not show what the product needs. These are collected here and answered once; steps 1 and 2 add to the list. The questions raised by the first four areas are in `workload-map.md` §6.

1. **Token counters** (trades, volume, buyers, sellers on the terminal): how fresh must they be, and is a counter that is a few seconds behind acceptable if it is never wrong?
2. **Exec fee:** which screen or bot consumes it, and does anything need it per trade rather than per token?
3. **Top traders and holders tabs:** which windows does the product show (7 d, lifetime, others), and how stale may the list be?
4. **Tape (recent trades):** how far back may a user scroll? Today the read covers 1 h, then 72 h.
5. **Charts:** which resolutions and how much history per resolution are product requirements?
6. **Transfers history:** does any user-facing feature read transfers older than 90 days?
7. **Holder data:** is a full holder history needed, or only the current holders and periodic snapshots?
8. **Post-write verification** of counters: is it a permanent safety net or was it a rollout check that can end?
9. **Cohort, bundle and dev-ratio badges:** computed once at token birth, or expected to keep changing?
10. **Retention:** how long must raw trades stay queryable for product features, as opposed to archived?

---

## 10. Risks

| Risk | Guard |
|---|---|
| Redesigning for queries that are about to disappear | step 1 before everything; `SCHEMA.md` treated as candidate only |
| Tuning today's queries on today's schema (work thrown away; bad queries made to look acceptable) | §4.1: no such unit before step 5; old queue items Q-R1a, Q-B1, Q-C1, Q-R2, Q-R1b retired as units |
| Designing the schema from today's SQL instead of from requirements | step 2 requirement cards are schema-free; step 3 reads patterns from them, not from today's SQL |
| A wrong elimination removes a safety net (a repair job that still catches real damage) | step 1 measures how often each repair still finds something; elimination needs the cause fixed and counted at zero first |
| Benchmark on unrepresentative data | whole-token samples across the size distribution; literal parameters from `query_log` |
| Silent change in an answer | step 2 writes the correctness rules; step 7 compares old and new per answer type |
| No backups while changing tables | rule 7: P1 first |
| Disk too small to copy trades | step 8 plans trades in slices; headroom measured before each phase |
| Analysis itself loads prod | one statement at a time, bounded windows, read-only; the ops lane is already 4.9 TB and is itself under review (H11) |
| Scope creep into rebuilding everything | step 8 ranks by measured cost; the smallest set of changes that reaches the targets wins |

---

## 11. How this fits the existing program

- **Stages P, I, Q, S** (`00-plan.md`): done or in place; they are this plan's inputs (§2). Stage Q's query cards describe today's queries and their cost; they are evidence for steps 1, 2 and 4, not designs. Stage S's `SCHEMA.md` is a candidate input to step 5.
- **Stage U** (proposed 2026-10-05): absorbed into **step 1**.
- **Queue items Q-R1a, Q-B1, Q-C1, Q-R2, Q-R1b** (`00-plan.md` §4): retired as units (§4.1). Q-F1 is live and will be measured; no further caller-tuning units.
- **Stages T, W, C, O**: become the execution of `redesign/08-migration-plan.md`. Their order comes from step 8.
- **Ledger:** `LEDGER.md` has one row per step, then one per executed phase or upstream-fix unit.
- **Hand steps:** `HAND-STEPS.md`, listed at the start of every step.
