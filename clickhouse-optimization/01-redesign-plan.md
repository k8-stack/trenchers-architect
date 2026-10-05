# ClickHouse query + schema redesign: the plan

**Written:** 2026-10-05 · **Owner:** Anand · **Status:** PLAN (analysis is read-only; nothing here changes production)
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

This changes the order of the work. The first question for each expensive query is **"should this query exist?"**, and only for the survivors **"what layout serves it best?"**.

**How the work runs.** Eight analysis steps (A1 to A8, §4), all read-only, each producing one named file in `redesign/`. Then a prioritised implementation plan whose phases are executed through the existing unit method (card, before number, change beside, parity, swap, after number).

**What is blocked on Anand.** P1 backups (no production table changes before a restore-tested backup), merging PR #3014, and the product answers in §9 that code cannot give.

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

Full 19-row scoreboard: `00-plan.md` §5. Picture: https://claude.ai/artifact/68SuZawT2L3TtHtcmuSXBV.

**A read budget, to make "< 5 TB" concrete.** This is a working hypothesis that A1 to A5 must confirm or replace, not a promise:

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
| Schema review, target DDL for 26 tables | `tables/SCHEMA.md` | 4, 5, 6 | **candidate only.** It was designed before any use-case review, to serve the queries as they are. Every key and partition in it must be re-justified against the A1 verdicts (rule 11). Tables whose queries disappear may need no redesign at all. |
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

From the brief (its rules 1 to 15), plus the program's own:

1. Order of work is fixed: workload → use case → query families → access patterns → data model → partition → sort key → physical layout → queries → benchmark → migration.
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

## 4. The analysis: eight steps

Each step has inputs we already hold, the gap to close, one output file, and a done-when. Steps A1 to A5 are desk work on code and prod metrics. A6 needs a place to run. A7 and A8 assemble.

### A1 · Workload map (brief steps 1 and 8; replaces "Stage U")

**Question.** For each query family: who needs it, what answer is really required, how fresh, how often the answer changes against how often we ask, where it should live, and whether it should exist.

**Scope.** Every family above 50 GB/day or 10,000 calls/day or with any lost query, in cost order. About 40 families cover more than 97 % of bytes. The ops-lane and unlaned statements are included: four unnamed ops statements read 3.6 TB/day and nobody has said what they are.

**Inputs.** Caller and trigger lines in the 27 query cards; lane and shape columns in `ops.ch_query_shapes_hourly`; the code at the deployed commit; app metrics (cache hit ratios, client-side cancels).

**Method per family.**
1. Trace the call chain upward from the SQL builder to the thing that starts it: an HTTP route, a WebSocket push, a timer, or another job. Name the product surface or the internal job.
2. State the semantic requirement in one sentence ("the 100 newest trades of token X", not the SQL).
3. Freshness class: realtime, seconds, minute, hourly, daily, static. From the product, not from what the code happens to do.
4. Measure ask rate (calls/day) against change rate (how often the underlying answer changes; from insert rates in `system.part_log` or the writer's counters).
5. Root cause: does it exist to repair, verify or rediscover something another part of the system got wrong or already knows? If yes, name that cause and how often it fires.
6. Verdict, one of: **KEEP** (ClickHouse, raw or rollup), **PRECOMPUTE** (rollup or value maintained at write time), **MOVE** (memory or Redis), **ELIMINATE-ROOT-CAUSE** (fix upstream, retire the query), **ELIMINATE-REDUNDANT** (another table already answers it), **BOUND** (legitimate but unbounded today).

**Output.** `workload-map.md` (program folder): one row per family with the brief's eleven columns, and a short evidence note per verdict. Product answers that code cannot give are collected in §9 and asked once.

**Done when.** Every in-scope family has a verdict with evidence, the verdicts add up to a per-lane read forecast, and the open product questions are answered or explicitly parked.

### A2 · Access-pattern map (brief step 2)

**Question.** For each table that still has readers after A1: what does it represent, who writes it, and what do the surviving queries filter on, order by, and ask for in time range and result size?

**Method.** From `system.query_log`, per surviving family: the columns in `WHERE` and `ORDER BY` (from the normalized text), the time range requested (from literal samples), result rows, rows and bytes read, parts and partitions touched (`ProfileEvents['SelectedParts']`, `SelectedRanges`, `SelectedMarks`). Weight each pattern by calls and by bytes. The table's **dominant patterns** are the two or three that cover most of its surviving cost.

**Output.** `redesign/02-access-patterns.md`: one block per table in the brief's format, ending in "dominant patterns" and "patterns that must not get worse".

**Done when.** Every kept table has its dominant patterns named and weighted, from prod numbers.

### A3 · Schema diagnosis (brief step 3)

**Question.** Does each table's physical layout match its dominant patterns?

**Inputs.** Mostly exists: engine, keys, granularity, types, codecs, parts, merges, mutations per table in `tables/INVENTORY.md`, the cards, and `tables/SCHEMA.md`. The step re-reads them against A2, refreshes numbers older than a week, and writes the mismatches in the brief's plain form ("queries filter by mint but the sort key starts with slot").

**Output.** `redesign/03-schema-diagnosis.md`: per table, the mismatch list with the measured cost of each mismatch.

**Done when.** Each mismatch is tied to a number (rows read per call, parts opened, merge bytes) and to the families that pay for it.

### A4 · Target data model (brief steps 4, 5 and 6)

**Question.** What is the ideal logical and physical model for the workload that survives A1?

**Method.** Decide in this order, table group by table group:
1. **Should the table exist, and is it one table?** Split immutable history from mutable current state. Split raw from aggregate. Give a workload its own table when its pattern conflicts with the dominant one.
2. **Where does each answer live?** ClickHouse raw, ClickHouse rollup, writer memory, Redis.
3. **Partition.** From query time ranges, retention, volume, parts per partition, partitions touched per query. Not from habit.
4. **Sort key and primary key.** From the dominant patterns: which columns let ClickHouse skip the most. Each key column gets its reason, what it clusters, which families gain, which may lose.
5. **Physical details.** Granularity, types, codecs, projections, TTL. `tables/SCHEMA.md` already holds measured answers for codecs and granularity; reuse what survives.

**Output.** `redesign/04-target-model.md` (the brief's table-by-table format) and `redesign/06-architecture.md` (the overall picture, drawn from the actual workload).

**Done when.** Every kept table has a model in which each partition and key choice cites families from A2, and every table to be removed or moved has a named replacement for each reader.

### A5 · Query redesign and the elimination list (brief steps 7 and 8)

**Output 1.** `redesign/05-query-redesign.md`: for each surviving major family, the old query, why it is expensive, the new organisation, the new query, and expected rows, bytes and latency.
**Output 2.** `redesign/05b-queries-to-eliminate.md`: every family with an ELIMINATE or MOVE verdict, grouped by the brief's seven reasons, each with what replaces it and what must be true before it can be switched off.

**Done when.** The forecast of the per-lane read budget (§1) is rebuilt from these two files, family by family, and compared with the target.

### A6 · Benchmark and correctness (brief steps 9, 10 and 11)

**Question.** Do the new tables and queries deliver the forecast on real data, with the same answers?

**Where.** Not on production serving tables. Candidates, to be decided at the start of A6 with measured capacity: the staging lab ClickHouse, the ft-1 benchmark harness, or a restored copy. The P1 restore drill produces a full real copy in staging; using it as the benchmark dataset gives the drill a second purpose. If only a sample fits, the sample is whole tokens with full history, drawn across the size distribution (a few of the largest, many small), not a time slice.

**What.** For each of the top families by cost: literal parameter sets taken from `system.query_log` (the family's median, p95 and worst calls), run old and new, recording rows read, bytes read, parts and partitions read, p50/p95/p99, CPU, disk I/O.

**Correctness.** Old and new run on the same data and results are compared. A comparison per answer type: trade ordering, timestamps, decimals, prices, volumes, token identity, holder balances, PnL, market cap, aggregation semantics, history completeness. A difference is either explained and accepted in writing, or the design changes.

**Output.** `redesign/07-benchmark.md` with the brief's CURRENT versus NEW table per family and the correctness result.

**Done when.** Every phase proposed in A7 has a measured before and after on realistic data and a passing correctness comparison.

### A7 · Migration and the implementation plan (brief step 12 and deliverable 7)

**Output.** `redesign/08-implementation-plan.md`. Phases ranked by bytes × frequency × latency × product importance × failure rate. Each phase states: exact problem, exact change, affected tables, affected queries, expected metric movement, risk, validation, rollback. Each table migration follows: new table beside → backfill → validate → shadow read comparison → switch reads → monitor → retire old. Accounts for backfill cost, load on prod, disk headroom (222 GiB free of 504 on 2026-10-05; trades is 303 GiB, so trades cannot be copied whole), backup, dual writes, cutover.

**Done when.** Anand can read each phase and say go or no-go without asking what it touches or how to undo it.

### A8 · Executive diagnosis (deliverable 1)

**Output.** `redesign/09-executive-diagnosis.md`, written last from the measured results: why the system is expensive, whether the cause is schema, queries, data model or all three, the biggest structural problems, and the highest-leverage changes.

---

## 5. Deliverables and where they live

All in `architect/clickhouse-optimization/redesign/`.

| Brief deliverable | File | Produced by |
|---|---|---|
| (the brief) | `00-BRIEF.md` | done |
| 2. Workload map | `../workload-map.md` (top of the program folder, as Anand's Step 1 instruction names it) | A1 |
| (access patterns) | `02-access-patterns.md` | A2 |
| (schema diagnosis) | `03-schema-diagnosis.md` | A3 |
| 3. Table-by-table redesign | `04-target-model.md` | A4 |
| 4. Query redesign | `05-query-redesign.md` | A5 |
| 5. Queries to eliminate | `05b-queries-to-eliminate.md` | A5 |
| 6. New architecture | `06-architecture.md` | A4, finalised after A6 |
| (benchmark and correctness) | `07-benchmark.md` | A6 |
| 7. Prioritised implementation plan | `08-implementation-plan.md` | A7 |
| 1. Executive diagnosis | `09-executive-diagnosis.md` | A8 |

When a deliverable settles a point, `final-production-clickhouse.md` (the living target) is revised and its changelog gets a line. Existing table and query cards gain a link to the row that decided them; they are not rewritten.

---

## 6. Starting hypotheses

> **Results so far (2026-10-05, `workload-map.md`):** H1 refuted (the counters rebuild is 99.9 % post-write verification; the gate causes 24 calls/day). H2 partly (exec fee is triggered when the coverage sweep settles a mint, and re-reads a total ingestion already computed). H3 confirmed for terminal completeness and tokens born live; the larger cost was a pool probe nobody had costed (8.1 TB). H11 refuted (monitoring is 31 GB/day; the ops lane is ad-hoc ops MCP scans). The "36.5 % refused" criterion in §1 counts a door that is closed by construction and needs redefining. H4 to H10 and H12 are not yet tested.

From the brief's "important existing findings" and today's lane split. These are evidence to test, not conclusions. Each names the test that settles it.

| # | Hypothesis | Evidence today | The test (step) | If true |
|---|---|---|---|---|
| H0 | The dominant cost is the indexer's own background work, not users. | Background lane 58.4 of 68.7 TB (85 %), 3,936 of 4,017 lost queries. | A1 confirms per family which are repair, verify or rediscovery. | Elimination comes before layout; the user-facing schema can be designed for a 5 TB workload, not a 68 TB one. |
| H1 | `counters_rebuild` (27.9 TB, 41 %) should mostly not exist. | Runs when the `mint_daily` gate refuses (36.5 % of answers) and on every post-write verify (`CH_SHADOW_VERIFY_POST_WRITE=1`), driven by 30 s sweeps. 2,862 of 20,030 calls killed. | A1: split calls by trigger (gate refused vs verify); find why the gate refuses (which ledger day, which drift). | Fix the gate and the verify policy; the raw rebuild becomes a rare repair path. |
| H2 | `exec_fee` (9.8 TB) rides inside the counter rebuild and has no rollup door. | Caller `rebuild_exec_fees_sql_bounded` from `rebuild_counters_inner`. | A1: which surface shows exec fee, how fresh; A4: a per-mint fee column maintained at write time or in `mint_daily`. | Disappears with H1 or becomes a rollup read. |
| H3 | Coverage and completeness lookups (`coverage_lookup` 8.4 TB, `terminal_completeness` 0.5 TB, ~270 k calls) ask ClickHouse what the indexer already knows. | Sweep every 30 s with up to 128 probes; WS status push every 5 s for up to 32 open rooms, new client per call. | A1: what the indexer holds in memory at that moment; change rate of coverage per mint. | Coverage becomes writer-owned state in memory or Redis; ClickHouse keeps a durable copy nobody polls. |
| H4 | Repair jobs compensate for upstream defects (`candle_repair`, `transfers_backfill` 3.2 TB, `cohort_backfill` 2.1 TB, `cohort_birth` 1.5 TB, `creator_repair`, `dev_ratio` 1.5 TB). | Each is a timer-driven sweep in the indexer. | A1: for each, the defect it repairs, how often that defect occurs now, and whether it is a one-time historical backfill or permanent. | One-time backfills get an end date; permanent repairs are replaced by fixing the cause. |
| H5 | `top_traders` (1.4 to 1.6 TB, the largest user-facing family) reads raw trades although `trader_pnl_daily` exists. | Caller `build_trader_agg_sql_inner`; 20 s in-process cache. | A1: does the aggregate hold what the screen shows (windows, fields)? A2: its key is (mint, trader, day) but readers group by trader. | Serve from the aggregate, with a key that matches the read. |
| H6 | `ath_seed` (1.2 TB) recomputes a value that only rises. | Runs per rebuild after a `mint_price_summary` miss for history before 20 Aug. | A1: how many mints still miss; A4: running max in `mint_daily`. | One finite backfill, then zero reads. |
| H7 | `trades` should be token-first. | 98.8 % of read bytes filter by mint on a (slot, signature, event_index) key; 81 to 83 % of all reads hit trades. | A2 on the surviving families only: after H1 to H6, what still reads raw trades, and by what key and time range? | Sort key led by mint; partition and granularity chosen from the surviving reads (tape, charts from trades, traders). |
| H8 | `transfers` partitioning is wrong for its reads. | 890 day partitions, 2,072 parts, 26.6 M rows per call, p95 12 s. | A1 first: its main reader is the backfill (H4). A2: what user-facing read remains. | Layout follows the surviving reader, or the table shrinks to a retention window. |
| H9 | Point lookups (`creates` 169 k rows/call, `mint_daily` 202 k, `graduations`, `holder_book_meta`, `token_card`, `coverage`) are current-state lookups on analytical tables. | 120 k to 240 k calls/day each, one row returned. | A1: who asks and how often the answer changes (a create never changes). | Immutable facts cached by the asker; the tables keep a small-granule layout for the cold path. |
| H10 | `holder_state` models mutable current state as append-only history. | +8.3 M rows/day, no expiry, 2.2 M rows read for 45 returned. | A1: who needs holders, how fresh; A4: current state versus history split. | Current state held where it is mutated; ClickHouse keeps what analysis needs. |
| H11 | Our own measurement is too expensive. | Ops lane 4.9 TB/day; four unnamed statements read 3.6 TB with ~400 calls each. | A1: identify them (rollup CronJob, scoreboard duplicate checks, burn ledger, dashboards). | Bound them; measurement must cost under 0.5 TB. |
| H12 | The 36.5 % gate refusal and the 199 phantom rows/day are upstream correctness problems that generate read load. | Gate refusals trigger H1; fork re-lands produce duplicates that repairs then chase. | A1 root-cause column; link to `architect/redesign/FINDINGS.md` for the fork findings. | The commitment gate on the trades lane removes a class of repair reads. |

---

## 7. Priority order inside A1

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

The first twelve rows are about 63 of the day's 68.7 TB, and all but one are background or ops. The remaining families follow in cost order until the scope rule in A1 is met.

---

## 8. Sequence and gates

| Order | Work | Who | Needs | Output |
|---|---|---|---|---|
| now | Merge PR #3014 (Q-F1) after its checks pass | Anand | Greptile 5/5 on the latest commit | first measured saving |
| now | P1 backups: two secrets, sidecar rollout | Anand | a quiet hour | restore drill possible; unblocks every table change and gives A6 its dataset |
| 1 | A1 families 1 to 4 (counters, exec fee, coverage, ops statements) | agent, reviewed with Anand | read-only | first verdicts; the largest part of the forecast |
| 2 | A1 remaining families | agent | read-only | `01-workload-map.md` complete, questions in §9 answered |
| 3 | A2 and A3 for tables that still have readers | agent | A1 | `02`, `03` |
| 4 | A4 target model, A5 query redesign and elimination list | agent, design reviewed with Anand | A2, A3 | `04`, `05`, `05b`, `06` draft |
| 5 | A6 benchmark and correctness | agent | a benchmark environment; P1 restore helps | `07` |
| 6 | A7 implementation plan, A8 diagnosis | agent, approved by Anand | A6 | `08`, `09` |
| then | Execute phases one unit at a time | per phase | P1 for any DDL; Anand's go per phase | scoreboard moves |

**Work that does not wait for the full analysis.** A verdict of ELIMINATE or MOVE that needs no table change (for example a gate fix, an in-memory fact, a bounded sweep) can be proposed as its own unit as soon as its A1 row is complete and reviewed. It still follows the unit method. The existing queue items 2 to 6 in `00-plan.md` §4 are frozen until their families have A1 verdicts, because a verdict may replace or remove them.

**Review points with Anand.** After A1 families 1 to 4; after A1 complete; after A4 and A5 (the design); after A6 (the proof); A7 (go or no-go per phase).

---

## 9. Product questions for Anand

Code shows what the system does. It does not show what the product needs. These are collected here and answered once; A1 adds to the list.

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
| Redesigning for queries that are about to disappear | A1 before A2 to A4; `SCHEMA.md` treated as candidate only |
| A wrong elimination removes a safety net (a repair job that still catches real damage) | A1 measures how often each repair still finds something; elimination needs the cause fixed and counted at zero first |
| Benchmark on unrepresentative data | whole-token samples across the size distribution; literal parameters from `query_log` |
| Silent change in an answer | A6 old-versus-new comparison per answer type |
| No backups while changing tables | rule 7: P1 first |
| Disk too small to copy trades | A7 plans trades in slices; headroom measured before each phase |
| Analysis itself loads prod | one statement at a time, bounded windows, read-only; the ops lane is already 4.9 TB and is itself under review (H11) |
| Scope creep into rebuilding everything | A7 ranks by measured cost; the smallest set of changes that reaches the targets wins |

---

## 11. How this fits the existing program

- **Stages P, I, Q, S** (`00-plan.md`): done or in place; they are this plan's inputs (§2).
- **Stage U** (proposed 2026-10-05): absorbed into **A1**.
- **Stages T, W, C, O**: become the execution of `08-implementation-plan.md`. Their order comes from A7, not from the earlier queue.
- **Ledger:** `LEDGER.md` gets one row per step A1 to A8, then one per executed phase.
- **Hand steps:** `HAND-STEPS.md`, listed at the start of every step.
