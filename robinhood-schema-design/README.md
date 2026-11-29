# Robinhood Chain schema design

Design of the ClickHouse schema for Robinhood Chain (chain id 4663), done by first learning from the existing Solana database.

Started 2026-11-23. Owner: Anand.

## Files

| File | What it is | State |
|---|---|---|
| `MOTIVE.md` | Why this folder exists, and where the Robinhood schema stands today | Done |
| `00-BRIEF.md` | The full brief, verbatim | Done, do not edit |
| `01-solana-database-audit.md` | Phase 1, Deliverable 1: audit of the Solana ClickHouse database | Done 2026-11-23 |
| `01a-table-and-column-inventory.md` | Appendix to Phase 1: every table and every column, with type, codec and size | Done 2026-11-23 |
| `evidence/phase1/` | Raw outputs behind every number, the queries, and the script that builds the appendix | Done |
| `02-query-workload-analysis.md` | Phase 2, Deliverable 2: how the application reads ClickHouse, by feature, cost and cause | Done 2026-11-23 |
| `02a-query-family-inventory.md` | Appendix to Phase 2: all 196 query families with every measurement | Done 2026-11-23 |
| `evidence/phase2/` | Code traces (market data and wallet tracker), the recovered October research, raw measurements and SQL samples | Done |
| `03-root-cause-analysis.md` | Phase 3, Deliverable 3: what is wrong, why, and which kind of change each problem needs. Start here for Phase 3 | Done 2026-11-23 |
| `03a-optimization-opportunity-matrix.md` | 15 opportunities ranked, with evidence and trade-offs | Done 2026-11-23 |
| `03b-data-ownership-and-duplication.md` | Source-of-truth matrix for 13 duplicated facts | Done 2026-11-23 |
| `03c-wallet-tracker-deep-dive.md` | Why the wallet tracker reads 23.8 TB a day | Done 2026-11-23 |
| `03d-market-data-physical-layout-analysis.md` | Layout alternatives for the trade table, measured | Done 2026-11-23 |
| `evidence/phase3/` | Validation queries, EXPLAIN output, pod flags, deploy history, code traces | Done |
| `wallet-tracker/` | Dedicated wallet tracker audit: architecture, schema, every query, repeated processing, the raw archive, the read floor, workers. Start with `wallet-tracker/00-summary-and-problem-register.md` | Done 2026-11-23 |
| `04-architecture-overview.md` | Phase 4: the new architecture for Robinhood Chain in one page. Start here for Phase 4 | Done 2026-11-23 (design only) |
| `04a-existing-robinhood-codebase-audit.md` | What the existing Robinhood indexer and API do, with an inventory and a dependency diagram | Done 2026-11-23 |
| `04b-usecase-validation-and-scope.md` | Every use case and background job challenged: keep, redesign, remove, or ask product | Done 2026-11-23 |
| `04c-data-ownership-and-lifecycle.md` | Who owns each fact; writes, checkpoints, restarts, reorganisations, history load | Done 2026-11-23 |
| `04d-logical-data-model.md` | Entities and exact definitions (trader, price, dollar value, holder) | Done 2026-11-23 |
| `04e-query-access-patterns.md` | Every read by what it filters on, how often and how fresh | Done 2026-11-23 |
| `04f-clickhouse-physical-schema.md` | Every table and column with the reason for each choice (23 tables, 6 views) | Done 2026-11-23 |
| `04g-query-design-and-mapping.md` | The SQL for every feature, what it replaces, expected read | Done 2026-11-23 |
| `04h-architecture-alternatives.md` | Alternatives for 8 critical workloads and why each choice was made | Done 2026-11-23 |
| `04i-capacity-and-performance-model.md` | Storage, writes, merges, reads. Estimates only: nothing was benchmarked | Done 2026-11-23 |
| `04j-design-decisions-and-open-questions.md` | 20 decisions, 12 risks, 14 tests required before building, open questions | Done 2026-11-23 |
| `04k-product-decisions.md` | Product answers to the nine questions, logged one by one with what each changed | Done 2026-11-24: 9 of 9 answered |
| `05-ft1-test-results.md` | Everything measured on ft-1: schema tests, archive counts, the live indexer, the sequential and the parallel history load, infrastructure changes | Done 2026-11-24. Section 17 is the verdict on the schema |
| `06-BRIEF-clickhouse-schema-engineering-playbook.md` | Anand's brief, saved verbatim, for one long-term reference document on ClickHouse schema design drawn from this whole project | Brief saved 2026-11-24. Do not edit |
| **`CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md`** | **The long-term reference.** Everything learned in this project about designing, testing and running ClickHouse schemas: the Solana audit and root causes, the reasoning behind the Robinhood schema, the nine product decisions, the wallet tracker deep dive, physical design, ingestion, correctness, benchmarking method, the full-history results with their limits, a twelve-question decision framework, an 18-phase workflow, anti-patterns and checklists. 21 sections, about 2,900 lines. Every figure is labelled measured, reconciled, tested, estimate, inferred or unknown. Section 20 lists the evidence gaps | Written 2026-11-24. Start here for any future schema work |
| `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` | What runs today (old indexer and API on `pulse_evm`; new indexer on `robinhood`; nothing connects them), 13 defects found in the new indexer, every gap to the target architecture | Done 2026-11-24. Audit only, nothing implemented |
| `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md` | Every component and every query mapped from the old schema to the new: 26 components, the query migration matrix, response fields whose meaning changes, statement gaps | Done 2026-11-24 |
| `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md` | Proposed design for raw data in Blob Storage, real-time decoding, idempotency, reorganisation repair and replay, with alternatives and four decisions for the owner | Done 2026-11-24. Proposal, untested |
| `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` | Thirteen phases (0 to 12) with files, dependencies, risks, tests, completion criteria, acceptance criteria for the migration, and what can start now. Section 5 is the state on 2026-11-25: every task, every decision made and open, the corrections to the plan, the proposed new tasks, and the order up to production | Plan 2026-11-24. Section 5 added 2026-11-25 |
| **`review/TRIAGE-open-items.md`** | **Triage of every open item (task TR1)**: 809 items from the status files, both reviews, the reports, the audit, the matrix, the roadmap and the playbook, merged into 103 entries in four categories (already fixed with proof, needs a task, needs the owner, accepted as is), 19 proposed tasks, 17 open decisions, the reconciliation of totals, and a map to `GOAL.md` that says what is on the path and what is parked | Done 2026-11-25. Reports that landed later (Q01, T06e, T11a) are not in it |
| `orchestration/triage.json` | The same triage for the master script: items, proposed tasks, decisions needed, additions to existing briefs, and the text of every collected item | Done 2026-11-25 |
| **`PROGRESS.md`** | **Live progress of the build, regenerated every 2 minutes**: every task with its state and pull request, every decision, and every open item the agents reported (not done, follow-ups, defects found). Read this to see that no step is lost | Live |
| `review/` | Independent review reports and investigations: the first review, historic pool naming, queries on the real database, the real-time study | Growing |
| `orchestration/` | A master script (`run.py`) that runs the roadmap as separate Claude Code sessions: 23 task briefs, dependencies, decision gates. Start with `orchestration/README.md` | Built and dry-tested 2026-11-24. Not started |
| `evidence/phase6/` | The three code and archive audits behind those four documents: the new indexer, every old-schema statement and reader, and the Blob archive (with the handoff document verbatim) | Done 2026-11-24 |
| `evidence/phase4/` | Code audits of the Robinhood branch, chain measurements, the schema generator, the DDL, the 32 statements, and the check outputs | Done |

## Phases

| Phase | Deliverable | State |
|---|---|---|
| 1 | Solana database audit | Done |
| 2 | Query workload analysis | Done |
| 3 | Root cause analysis and opportunities | Done |
| 4 | New database architecture and table specifications | Design done 2026-11-23. Not benchmarked, not implemented. Waiting for approval and for answers to the open questions |
| 5 | Query migration mapping | Covered for Robinhood by `04g`. Implementation started 2026-11-24: schema created on ft-1, tests in `05-ft1-test-results.md`, new indexer being written on branch `feat/hood-fold` |
| 6 | Alternative architectures | Covered for Robinhood by `04h`. Not started as a separate phase |
| 7 | Performance validation plan | Not started |
| 8 | Migration and implementation plan | Not started |

## Findings so far

1. Of 41.3 TB read a day, 5.5 TB is for a user waiting on a screen. The wallet tracker reads 58% and background jobs 28%.
2. Four root causes explain almost all of it: state rebuilt from history, a minimum read of one block from every part, the trade table sorted by block and read by token, and the same work done more than once.
3. Sorting trades by token makes token reads 41 to 158 times cheaper (measured on production) and 14 to 250 times (the team's own September rehearsal). A token-ordered table is already built and is switched off in production.
4. Every key lookup reads parts times granule size. That floor is separate from the sort order and is set at table creation.
5. Thirteen facts are each kept in 5 to 12 stores, and the stores disagree for 3 to 9% of sampled tokens.
6. Wallet tracker audit: the per-trade summary update succeeds for 0.5% of summary writes, and every correction falls back to re-reading the whole wallet. The schema's sort keys are right; the cost is application behaviour first, table layout second.
7. Corrections to earlier phases: the "1,100 times" figure in Phase 1 was wrong (41 to 158 times), and the "82% repeated work" figure in Phase 2 is a judgement, now bounded by measurement at 28% to about 94%.
8. Phase 4, existing Robinhood code: it recomputes current state from trade history on every request (the board reads 7.7 million rows per call by the authors' own measurement), has no reorganisation handling, never stores dollars or the graduation block, and covers holders for about 1,000 tokens. Finality on the chain is 25 to 27 minutes, measured.
9. Phase 4, proposed design: one process folds the chain in order and writes current state with its position. 23 tables and 6 views, large tables sorted by token, estimated 60 to 130 GB for the whole chain. The DDL parses and all 32 statements type-check on the production server; nothing was benchmarked, because no scratch database was available. All nine product questions are answered (`04k`).
10. Phase 5 start, ft-1 (2026-11-24): the schema executes; a retried insert was double-counted by the views until the view targets got their own de-duplication window (fixed); the reorg repair restores the exact state; real tokens read 512 to 1,024 rows in one part in 3 to 9 ms; the board reads 15,000 to 89,000 rows in 17 to 81 ms; a trade is 72.9 bytes against 114.5 in the old table (`05-ft1-test-results.md`).
11. History load (2026-11-24): the whole chain (blocks 0 to 120,626,215) is in the new schema on ft-1: 403.9 million trades, 181.1 million holder rows, 2.21 million tokens, about 47.5 GiB. A parallel backfill did it in about 1 hour 35 minutes against a projected 15 hours for the sequential replay, and matches the sequential result table by table on the blocks compared. Code: pull request 4895 into `robinhood` (`feat/hood-fold`), not merged.
12. Verdict at full size (2026-11-24): token state equals a recount for all 1,801,687 traded tokens; every user-facing read is under 100 ms on the busiest token (7.03 million trades) and 4 to 12 ms on a typical one; the board reads 38,453 rows in 34 to 38 ms. Open: a paid RPC source for catch-up, 53,729 unplaced curve trades, long-running live load, the API switch (`05-ft1-test-results.md` section 17).

13. Playbook (2026-11-24): the lessons of all phases are collected in `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md`. Its section 14 is the reference for every Robinhood measurement and section 20 lists what is still unproven: live writes at peak rate for days, ClickHouse 24.8, deep reorganisations, liquidity beyond one Pons V2 curve, the 53,729 unplaced curve trades, and every wallet-tracker remedy (none was built or tested).

14. End-to-end audit (2026-11-24): the new indexer is correct on loaded history and not yet safe unattended. Found: insert de-duplication missing on 5 written tables (a gap in the Phase 4 schema generator), launch events lost on a retry, the sequential replay cannot hand over to live, reorganisation handling is detect-and-halt only, receipt fields are fabricated by default, no raw data goes to Blob, and `token_meta`, `quote_assets` and `cohort_members` have no writer. No reader uses the new schema. The existing Blob archive has no calldata, only a selection of logs, no delete protection, and its producer tool is in no repo.

## Where to start

| You want | Read |
|---|---|
| **Everything, start to finish, in order: done, running, next, parked, decisions** | **`MASTER-TRACKER.md`** |
| The goal | `GOAL.md` |
| The remaining list for migration and indexer testing | `FINAL-CHECKLIST.md` |
| Where the build stands right now | `PROGRESS.md` |
| Every open item, what is already fixed, what needs a task or a decision | `review/TRIAGE-open-items.md` |
| The lessons, for any future database | `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` |
| The Robinhood design | `04-architecture-overview.md` |
| What it takes to move Robinhood to the new schema | `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md`, then `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` |
| What was measured on the test cluster | `05-ft1-test-results.md` |
| The wallet tracker audit | `wallet-tracker/00-summary-and-problem-register.md` |

## Rules for this work

- Production is read-only. No table is changed or dropped.
- Every number is measured, or marked INFERRED or UNKNOWN.
- No new schema is proposed before the audit and the query analysis are done.
- Reads of production data tables are kept small: system tables first, `EXPLAIN` before any data read.

## Related work

`architect/clickhouse-optimization/` holds the October 2026 program that mapped and fixed the Solana read workload. `CONTEXT.md` there is its handover file.
