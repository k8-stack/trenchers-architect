# ClickHouse Optimization Program — Plan

**Owner:** Anand. **Started:** 2026-10-01. **Folder:** `architect/clickhouse-optimization/`.
**Goal:** every byte that enters ClickHouse, every table, and every query is examined one at a time, made as good as it can be, measured on production, and written down. The living target document `final-production-clickhouse.md` is updated after every unit, so at any moment it describes what is actually running plus the next decided step, never a hoped-for end state.

**How this differs from the earlier architecture work.** The earlier documents (audit, proposal, review, final decision; now in git history and summarised in `final-production-clickhouse.md`) were top-down: one big design, seven phases. This program is bottom-up: small units, each finished completely (measured → changed → measured → documented) before the next one starts. The final architecture is the map; this plan is the road, one step at a time.

---

## 1. Principles (the rules every unit follows)

1. **One unit at a time.** A unit is one table, one query family, one writer, or one operational control. It is open, in progress, or done. Never two "in progress" units that touch the same table.
2. **Measure before, measure after, on production.** Every unit carries the exact SQL/PromQL used, the number before, the number after, and the date. A unit without a production "after" number is not done.
3. **Make it really good, not just better.** For every unit the question is "what is the best this can be with ClickHouse and this workload?", then we hit that or write down exactly why we stopped short.
4. **Safety first, always.** No DDL on a serving table without a restore-tested backup less than 24 hours old. Every change has a rollback written before it is applied. New tables are built beside old ones and swapped; nothing is dropped before 7 clean days.
5. **Write it down the same day.** The unit card, the ledger, and `final-production-clickhouse.md` are updated in the same session as the change. Numbers in the final document always cite the unit card that produced them.
6. **Evidence over opinion.** If two of us disagree, we run the query. If we cannot measure it, we mark it UNKNOWN and define the experiment.
7. **Nothing is added because ClickHouse has it.** Every MV, projection, index, setting or table must show a measured reason to exist in its card.

---

## 2. Method for a unit (the card)

Every unit gets one file: `tables/<table>.md` for a table, `queries/<family>.md` for a query family, `writers/<writer>.md` for an ingestion path, `ops/<control>.md` for an operational control. The card template is `UNIT-TEMPLATE.md`. Sections:

```
1. What it is            purpose, who writes it, who reads it, why it exists at all (keep / change / remove / move out of ClickHouse)
2. Current state         DDL or SQL exactly as on prod; rows, bytes, parts, partitions; calls/day, rows read, bytes read, p50/p95/p99, kills; the evidence SQL
3. Best possible         what the ideal physical design / query shape is for THIS workload, with the arithmetic (rows that must be read vs rows read today)
4. The change            DDL / code / config, built beside the old object; the rollback
5. Measured after        the same measurements as §2, on prod, with dates; before→after table
6. Verdict               DONE (target met) / DONE-WITH-LIMIT (what stopped us and why) / BLOCKED (on what)
7. Final doc update      which sections of final-production-clickhouse.md were changed
```

Measurement sources, always the same so numbers are comparable:
- `system.query_log` by `normalized_query_hash` and, once Unit P2 is done, by `log_comment` shape id (24 h and 7 d windows; `ops.ch_query_shapes_hourly` for history).
- `system.parts`, `system.part_log`, `system.columns` for storage, parts, merges, column sizes.
- `EXPLAIN indexes = 1` for pruning (parts / granules selected vs total).
- Prometheus: node disk `io_time`, IOPS, MB/s; ClickHouse exporter parts, merges, memory; indexer counters.
- ft-1 benchmark harness (`k8s/testing/benchmark`) for A/B replays when a change rewrites query text.
- Access: ops MCP `ch_query` (one statement at a time; the proxy fails above 2-3 concurrent), Prometheus, Azure CLI. `kubectl exec` on prod is RBAC-denied for the agent; hand steps are listed in the card for Anand.

---

## 3. Program structure

### Stage P: Prerequisites (do first, nothing else until P1 passes)

| Unit | What | Done when |
|---|---|---|
| P1 Backups | deploy the `clickhouse-backup` sidecar (in `clickhouse.yaml` since 07-27, never applied), `ch-backups` container, Blob soft-delete 14 d + versioning, one full backup, **restore into staging and count rows**, weekly disk snapshot | restore drill passed; `clickhouse_backup_last_backup_end` < 26 h; alert on backup age live |
| P2 Query attribution | every st-indexer and st-api statement carries `log_comment = shape=<id> lane=<lane>`; `ops.ch_query_shapes_hourly` keyed on it | 100 % of reads attributed; the query catalogue (Stage Q) can be built by shape id |
| P3 Alerts that were missing | flush contract, new-part rate > 2x baseline, timeouts > 100/h, readonly rejections, insert parse errors, disk busy > 70 %, backup age | rules live and tested by a synthetic condition |
| P4 Baseline | 24 h snapshot of every number in §5 (the scoreboard) | scoreboard row "baseline" filled |

### Stage I: Inventory — what goes into ClickHouse and why

One card per table (56 `pulse` tables + 8 `ops`), in order of bytes. For each: who writes it (which `WriterEvent` / job), rows and bytes per day, who reads it and how often, and the first decision: **keep as is / redesign / remove / move out of ClickHouse** (Redis, Postgres, or nowhere). Expected outcomes from what we already know: 9 tables are empty and unused; `watermark` is a heartbeat as inserts; `slot_expected` is rewritten 700x a day; the indexer's own `coverage`/`creates` lookups (340 k/day) belong in its cache. Output: `tables/INVENTORY.md` (the table of tables) and one card per table that is kept.


### Schema checklist (every table card, column by column; Stage I asks it, Stage T answers it with DDL and measured bytes/row)

1. Does the column need to exist: who reads it, from which code path?
2. Smallest correct type: UInt64 → UInt32/UInt16? Int32 → UInt16? DateTime64(3) → DateTime? Float64 → Float32? String → Enum8 / LowCardinality / FixedString? (decide from the measured value range, never by habit)
3. Is `Nullable` justified, or is a default sentinel correct?
4. Codec from the measured column ratio (`system.columns` compressed vs uncompressed): Delta/DoubleDelta for monotone, T64 for small-range integers, Gorilla for floats, ZSTD level for text.
5. Sort key = the dominant filter prefix; PRIMARY KEY no longer than the columns that are range-filtered.
6. Partition unit = TTL unit = repair unit, and parts touched per read is bounded (EXPLAIN).
7. The version column really orders versions; deletes are tombstones, never mutations.
8. TTL on anything that grows; archive before drop if the data is ever wanted again.
9. Every index, projection and MV has a measured reason in the card.
10. `index_granularity` matches the access pattern (512-1,024 for point lookups, 8,192 for ranges).
11. Settings: `non_replicated_deduplication_window`, `ttl_only_drop_parts`, force-merge rules, `max_bytes_to_merge_at_max_space_in_pool`.
12. Bytes per row and parts per read measured before and after on prod.

Starting hypothesis for each table = the DDL in `final-production-clickhouse.md` §G; the card's answers overrule it.

### Stage Q: Query catalogue — what we ask and whether each ask is optimal

One card per query family (by shape id after P2; by normalized hash until then). Start from the top 30 by bytes, then the top 30 by calls, then everything that is killed or returns zero rows. For each: the SQL, the caller and trigger, calls/day, rows read vs rows returned, p95, kills; then the best possible shape (served by a rollup? bounded? a different key? cached? removed?). Output: `queries/CATALOGUE.md` with the ranking and one card per family.

> **2026-10-05: superseded as a plan by `01-redesign-plan.md`.** Stage U is now step A1 (workload map) of the redesign plan, which answers Anand's brief (`redesign/00-BRIEF.md`). The text below is kept as the record of why it started.

### Stage U: Use-case review — should each query exist, and is it the right way to get the answer (added 2026-10-05)

Stage Q asked what each query costs and how to make it cheaper. Stage U asks the product question first, because the cheapest query is the one we no longer need. Anand, 2026-10-05: "we don't have to just fix ClickHouse, we have to fix all these queries as well; it is very possible the query we do is not the correct way for our use case."

For each query family, in cost order (top 20 families = ~95 % of bytes read), the card gets a §1a "Use case" block with five answers:
1. **Who needs it:** which screen, bot or internal job, named by route or job.
2. **How fresh:** the freshness the product actually needs (live, seconds, minutes, daily).
3. **Change rate vs ask rate:** how often the answer changes against how often we ask.
4. **Right home:** ClickHouse, the writer's own memory, Redis, or a value computed once at write time.
5. **Root cause:** does the query exist only to repair or check something that went wrong upstream?

Verdict per family: KEEP, REWRITE, MOVE-OUT (memory/Redis/write-time), or REMOVE-BY-ROOT-CAUSE (fix the upstream defect and retire the query). Product answers that code cannot give (for example how fresh a screen must be) are asked of Anand or the team and recorded with who answered. Read-only: no code, no PRs.

First suspects from the 2026-10-05 scoreboard:
- `counters_rebuild` (27.9 TB/day, 41 % of reads): runs because the `mint_daily` gate refuses 36.5 % of answers. Fixing the gate may retire most calls.
- `coverage_lookup` + `terminal_completeness` (~270 k calls/day): the indexer asks ClickHouse about data it wrote itself.
- repair jobs (`candle_repair`, `transfers_backfill`, `cohort_backfill`, `creator_repair`): exist to patch upstream defects.
- `top_traders` (1.6 TB/day) reads raw trades although `trader_pnl_daily` exists.
- `ath_seed` (1.2 TB/day) recomputes a value that only ever rises.
- `exec_fee` (9.8 TB/day): which screen, how fresh.

Output: verdicts in each card, a "Use case" column in `queries/CATALOGUE.md`, and the queue below re-ranked. Q-F1 (PR #3014) is unaffected: its fixes are right whatever the answers.

### Stage S: Schema review (read-only; every kept table, before any rebuild)

For each table kept in Stage I, answer the twelve schema-checklist questions column by column from the inventory facts (`system.columns` sizes and ratios, value ranges measured by SQL, the reader list from Stage Q) and write the **target DDL** into the table card with the expected bytes/row and parts-per-read. Cross-table decisions are made here once: the ordinal shared by candles and `mint_daily`, the version/tombstone columns shared by `trades`, `transfers` and `trades_recent`, the dedup window on every MV target, the codec vocabulary, the partition unit per retention class. Output: `tables/SCHEMA.md` (one row per table: current DDL summary → target DDL summary → expected gain → unit that applies it). Nothing changes on prod in this stage.

### Stage T: Tables, one at a time (applies the Stage S DDL)

The physical design of each kept table: types, codecs, ORDER BY, PRIMARY KEY, partition, TTL, settings, indexes, projections. Built beside, parity-checked, swapped. The order comes from Stage I and Q (bytes read x calls), not from the table size.

### Stage W: Writers, one at a time

Each ingestion path: batching, tokens, timeouts, backpressure, drain on deploy, what happens on failure; the fork/commitment gate for the trades lane.

### Stage C: Candles end to end

Treated as its own stage because it is the product's most visible path: what exists, what is exact, what is expensive, what is broken; then each rung and each resolution as a unit, including the open bucket and the frontend's polling.

### Stage O: Operations

Retention and archive, compaction of closed partitions, repair workflow, users and profiles, memory and cache settings, the replica decision.

Stages I, Q and S run first and in full (they are read-only). Stages T, W, C, O then run as a single prioritised queue (§4): the next unit is always the one with the largest measured cost that is not blocked.

---

## 4. The work queue (initial order; re-ranked after Stages I and Q)

Ranked by measured cost today (bytes/day x kills x operational risk) and by dependency. Each line is one unit card.

| # | Unit | Why it is ranked here (measured) | Depends on |
|---|---|---|---|
| 1 | P1 Backups + restore drill | no backup exists; RPO 65 d hot, infinite cold | — |
| 2 | P2 log_comment shape ids | 100 % of reads anonymous; families vanish when text changes | — |
| 3 | P3 alerts, P4 baseline | the 09-26 cadence regression ran 3.3 days unnoticed | — |
| 4 | I: Inventory (all tables) | decides what we optimise at all | P4 |
| 5 | Q: Query catalogue (top families) | decides the order of everything below | P2 |
| 5b | S: Schema review of every kept table → target DDL per table (`tables/SCHEMA.md`) | the schema is measurably wrong on most tables (no codecs, wrong key/partition on trades, version ties, text-heavy rollups, point tables at 8,192 granularity); decided once, consistently, before any rebuild | I, Q |
| 6 | T: point-lookup tables (`coverage`, `creates`, `holder_book_meta`, `graduations`, `mint_daily`, `token_card`, …) | 1.02 M calls/day read 8.5-157 k rows each for ≤ 1 row; fix = granularity 512/1,024 + forced merge, minutes per table | I |
| 7 | Q: rollup coverage in `mint_daily` (fee tier, exec-fee, priced counts, high price, uniq traders) | counters/exec-fee/min-max-slot/ATH raw families = ~17 TB/day; the rollup answers 75,000x cheaper | Q, P1 |
| 8 | Q: the two zero-result families, the descending-deadline ladder, the `DISTINCT` catalogue walk | 1.4 G rows/day read for nothing | Q |
| 9 | W: small-table cadence (30 s), `watermark` → Redis, `slot_expected` month partitions | ~60 % of parts created; 700x merge amplification | I |
| 10 | W: INSERT timeouts, preStop drain, spill queue (never drop) | prod: 438,684 queue-saturation events 09-26..30 and uncounted loss paths (channel abandoned on stop, discarded `try_send`); counted drops only 28/7 d (5.70 M was staging, corrected by P4) | — |
| 11 | W: sequence-based dedup tokens on every inserter (one chunk = one block) | content-hash token blind to re-seals; small tables carry none; restart double-folds | 10 |
| 12 | W: Confirmed-slot gate on the ClickHouse lane (after measuring the lag) | ~370 forked rows/day reach every rollup; the after-the-fact loop never closed | 11 |
| 13 | T: `candles_1m` month partitions | 1 h / 1 d charts read 650-700 k rows per call because of 366 day partitions | P1 |
| 14 | C: candle repair by partition swap; retire lightweight deletes and the Blob re-seed | deletes rewrite all 28 candle partitions every minute (F-167) | 13 |
| 15 | O: `txs_undecodable` claim ledger instead of `ALTER UPDATE` | ~6,000 mutations/day on a 7 MiB table | — |
| 16 | T: **`pulse.trades`** re-sort (mint-first, month partitions, codecs, versions, tombstones), `trades_recent` | 98.8 % of trades bytes filter by mint; 52 TB/day; every kill | P1, 11, 12, disk P30 |
| 17 | T: `trader_pnl_daily` trader projection; drop `idx_trader`/`idx_mint` | wallet reads 9 M rows/call through a 470 MiB bloom | 16 |
| 18 | C: scheduled 1 h rung, `formula_version`, open-bucket path, FE polling | 1 h is the third most requested resolution | 13 |
| 19 | T: `holder_state` tombstones + zero-balance TTL + weekly OPTIMIZE | 22 % duplicates, 36 % zero-balance, +240 M rows/month | — |
| 20 | T: `transfers` (writer repair first, then the same layout as trades) | writer at 30 % of its August rate; 1,936 Blob parts | 16 |
| 21 | O: single tier, Blob retirement, Parquet archive, 13-month TTL | Blob: $3/month of benefit, 3.1 % errors, dust | 16, 20 |
| 22 | O: users/profiles, memory cap, mark cache, log retention | one plaintext user on `default`; cap at 95 % peaks | P2 |
| 23 | O: replica + Keeper | pod immovable; upgrades blocked | P1, 16 |
| 24 | O: decommission (old tables, empty tables, obsolete migrations) | after 7 clean days on each replacement | all |


### Re-ranked after Stages I and Q (2026-10-01)

Measured basis: `queries/CATALOGUE.md` (49 families = 94.9 % of 60.4 TB/day) and `tables/INVENTORY.md` (77 tables). Units that change only callers or read rollup columns that already exist ship first; DDL waits for P1.

| # | Unit | Today → after (GB/day) | Needs |
|---|---|---|---|
| 1 | Q-F1 FIX-CALLER: candle-repair verification bounded (±10 min, not 3 days FINAL); transfers-backfill worklist read once per pass; creator_repair DISTINCT walk; descending-deadline ladder | 12,356 → ~3,841 | P2 |
| 2 | Q-R1a ROLLUP on existing `mint_daily` columns (coverage_probe, cohort_birth) + REMOVE chart_trades_exist | ~4,200 → ~13 | P2 |
| 3 | Q-B1 BOUND: transfers_backfill_landed, bundle_buyers_window, cohort_transfers, terminal_marks | 3,424 → ~801 | P2 |
| 4 | Q-C1 CACHE in st-indexer: coverage, creates/graduations, supply, holder snapshots, search metrics; st-api identity negative cache | 1,970 → ~1 (666 k calls/day) | P2 |
| 5 | Q-R2 top traders from `trader_pnl_daily` (enable the existing path) | 1,060 → 16 | P2 |
| 6 | Q-R1b ROLLUP needing new `mint_daily` columns (fee tier re-cut, exec_fee, high_price, …): counters_rebuild, exec_fee, ath_seed | ~27,500 → ~75; kills −2,716/day | P1 (DDL) |
| 7 | Stage S schema review (26 REDESIGN tables) | — | I, Q |
| 8+ | Stage T: GRANULARITY tables (2,055 → 265), then KEY units incl. the trades re-sort (4,576 → 217), then W/C/O as in the initial queue | | P1, S |

**2026-10-05 (order revised):** units 2-6 below (Q-R1a, Q-B1, Q-C1, Q-R2, Q-R1b) are **retired as units**. Each is "make an existing query cheaper on the current tables", which the redesign plan forbids before the new schema exists (`01-redesign-plan.md` §4.1): the tuning would be thrown away and would make bad queries look acceptable. What they measured is input to the plan's step 2 (logical query review) and step 6 (final queries). Q-F1 is live and stays. Upstream fixes and removals from the workload map are a different kind of unit and may proceed. Earlier note: the redesign plan (`01-redesign-plan.md`) now governs the order. Units 2-6 below are frozen until their families have A1 verdicts. Earlier note: Stage U (use-case review) runs before units 2-6; its verdicts may replace a unit (e.g. Q-R1b for `counters_rebuild` may become "fix the rollup gate") or remove one entirely. Q-F1 stays first.

Removals from Stage I (17 tables, 2 move-outs) are scheduled as one O unit after their writers are switched off in code and 7 quiet days pass.

Every unit that changes production goes through: card §2 filled → change built beside → parity → swap or flag → card §5 filled within 24 h → final doc updated → ledger row.

---

## 5. Scoreboard (the numbers the whole program is judged on)

Filled at P4 (baseline) and after every unit that moves one of them. "Now" = trailing 24 h to 2026-10-05 05:00 UTC, before any optimization unit is deployed (evidence `evidence/2026-10-05-dashboard/`, picture (artifact no longer available; data in `evidence/2026-10-05-dashboard/`)). Source SQL is fixed in `evidence/scoreboard.sql`.

| Metric | Baseline (2026-09-30 UTC day, P4) | Target | Now |
|---|---|---|---|
| SELECT bytes/day (finished + killed) | 44.9 TB + 15.5 TB | < 5 TB | 67.7 TB (45.0 + 22.7) (2026-10-05) |
| rows read per row returned | 9,175 (3,645-4,794) | < 50 | 11,544 (2026-10-05) |
| SELECT p50 / p95 / p99 | 6 / 63 / 786 ms | 4 / 30 / 200 ms | 7 / 80 / 861 ms (2026-10-05) |
| killed queries/day (Code 159) | 2,829 | < 10 | 3,743 (2026-10-05) |
| single-mint trades read, rows/call (counter family) | 8.86 M | < 150 k | 12.26 M (2026-10-05) |
| point lookup rows/call (`coverage`, `creates`, …) | 36-185 k (8.5-157 k) | < 3 k | 33-215 k (2026-10-05) |
| 1 s / 1 m / 1 h / 1 d chart rows/call | 21 k / 46 k / 688 k / 666 k | < 2 k / < 2 k / < 2 k / < 8 k | 10 k / 31 k / 818 k / 758 k (2026-10-05) |
| new parts/day (pulse) | 358,558 | < 200 k | 350,909 (2026-10-05) |
| merge write bytes/day | 184.5 GB | < 90 GB | 172.7 GB (2026-10-05) |
| mutations + lightweight deletes/day | 5,999 + 222 | 0 | 5,500 + 68 (2026-10-05) |
| Azure Blob GETs/day from serving | 1.07 M (2.31 TB; 87 % of bytes in killed queries) | 0 | 1.33 M (2.75 TB, 89 % killed) (2026-10-05) |
| disk busy avg / p95 | 58 % / 82 % | < 25 % / < 40 % | 70 % / 88 % (2026-10-05) |
| trades on disk | 286.7 GiB (173.4 B/row) | ~185 GiB | 303.4 GiB (175.4 B/row) (2026-10-05) |
| rows dropped by the writer / 7 d | 28 on prod (5.70 M was the staging indexer) | 0 | 28 (+18,114 heal refused) (2026-10-05) |
| phantom (forked) rows visible | 270/day (79-131) | 0 | 199/day (2026-10-05) |
| duplicate folds into rollups | 271 (signature, event_index) duplicates on 09-30, all fork re-lands; restart replays not measured | 0 | 98 (2026-10-05) |
| rollup answers refused by the gate | 44.5 % | 0 | 36.5 % (2026-10-05) |
| backup age / restore drill | none / never | < 26 h / quarterly | none / never (2026-10-05) |
| Processed → Confirmed lag p95 | UNKNOWN | measured, < 5 s | not measured (2026-10-05) |

Baseline source: `ops/P4-baseline.md`, raw values and conditions in `evidence/2026-10-01-P4-baseline/results.md`, queries in `evidence/scoreboard.sql`. Values in parentheses are the earlier 2026-09-30 figures where P4 differs materially. 09-30 is not a steady-state day (re-seed until 14:39, Code-164 storm until 14:06, lightweight DELETEs from 14:00); trailing-24 h comparison values are in the card.

---

## 6. Ledgers and documents in this folder

| File | What it holds | Updated when |
|---|---|---|
| `00-plan.md` | this plan, the queue, the scoreboard | queue re-ranked; scoreboard row added |
| `01-redesign-plan.md` | the query + schema redesign plan (steps A1-A8, hypotheses, deliverables, gates) | a step changes scope or order |
| `redesign/` | the brief (`00-BRIEF.md`) and the redesign deliverables `01`-`09` | each step A1-A8 |
| `final-production-clickhouse.md` | the living target architecture (today: the 2026-10-01 decision); each unit edits the sections it settles and adds a line to its changelog | same session as the unit |
| `HAND-STEPS.md` | every step only Anand can run (prod applies, secrets, grants, merges, promotions), Open / Done | same turn a unit creates one; reminded at the start of every next unit |
| `LEDGER.md` | one row per unit: id, date opened, date done, verdict, before→after headline, card link | every unit state change |
| `UNIT-TEMPLATE.md` | the card template | — |
| `tables/INVENTORY.md`, `tables/SCHEMA.md`, `tables/<table>.md` | Stages I, S, T | |
| `queries/CATALOGUE.md`, `queries/<family>.md` | Stage Q | |
| `writers/<writer>.md`, `ops/<control>.md` | Stages W, O | |
| `evidence/<date>-<unit>/` | the raw query outputs behind a card's numbers | per unit |

Rules: a unit's numbers live in its card and its evidence folder, never only in chat; the final document cites cards; a change that is live but not yet re-measured is marked "applied, unmeasured" in the ledger, never "done".

---

## 7. First week

1. P1 Backups: hand steps for Anand listed in `ops/P1-backups.md` (container, SOPS secrets, soft-delete/versioning, StatefulSet orphan-recreate at the quietest hour with a disk snapshot first, restore into staging). Agent prepares every command and verifies after.
2. P2 shape ids: one PR per service (st-indexer, st-api); verify with `SELECT countIf(log_comment = '') FROM system.query_log WHERE event_date = today()` = 0 for reads.
3. P3/P4: alert rules PR; baseline scoreboard captured and committed.
4. Stage I started: `tables/INVENTORY.md` drafted from `system.tables`/`system.parts`/`part_log`/writer code, one card per table in bytes order; Stage S begins on the first inventoried tables (`tables/SCHEMA.md`).
