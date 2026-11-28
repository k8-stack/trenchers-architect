# ROBINHOOD FILE INDEX

| Field | Value |
|---|---|
| Purpose | Verified index of the Robinhood project files |
| Summary | PROMPT.md section 13 checked against disk and against `origin/feat/hood-v3`: all 138 listed Markdown files exist, 32 summaries needed a correction, and a list of files present but not listed |
| Status | COMPLETE (existence and corrections). Read depth varies, see column "Read" |
| Owner session | main orchestrator (step zero agent) |
| Last updated | 2026-11-25 |
| Sources | PROMPT.md section 13; `/home/anand/TrenchersAI/architect/robinhood-schema-design/`; `git show origin/feat/hood-v3:<path>`; `git ls-tree origin/Base` |
| Open questions | Is the Blob content under `base/v1/pass1/` the only Base raw data (see section 5)? Who owns the HyperSync producer that is in no repo? |
| Next actions | Re-run the existence check after Robinhood stage 16 finishes; read the 33 files marked HEAD in depth before relying on their summaries |

## 1. The answer first

| Question | Answer |
|---|---|
| Do all files in section 13 exist? | Yes. 138 of 138 Markdown files, 8 of 8 non-Markdown references, 24 of 24 repo docs on `feat/hood-v3`, migrations 0001 to 0011 |
| Which are missing? | None |
| Which summaries were wrong or stale? | 32 of 138 (marked CORRECTED below). The worst: orchestration README (stale counts), FIX4 brief (overwritten with the FIX5 text), README (table and task counts), F03 (lesson half wrong), 04j (superseded decisions) |
| Which files exist on `origin/Base`? | Only `k8s/testing/evm/evm-lane.yaml` (old lane version) of everything listed. No `foldv3/`, no `read_v3.rs`, no `migrations/clickhouse-robinhood/`, no `scripts/hood/`, no `tools/hood-archive/`, no `docs/architecture/robinhood-v3/` (section 4) |
| Files present but not listed? | Yes, 14 groups (section 6). Two matter: `evidence/rebuild-from-raw-2026-11-25/` (untracked, an unfinished rebuild) and `evidence/raw-load-2026-11-25/` |

Labels: Read = FULL (read end to end), PART (read the answer sections and sampled the rest), HEAD (first lines and structure only). A HEAD row means I did not verify the summary beyond the file's own opening text; the summary comes from PROMPT.md.

## 2. Corrections that change what Base should do

| # | Where | Wrong or stale statement | Correct statement | Evidence |
|---|---|---|---|---|
| C1 | `review/F03-historic-pool-naming.md` | "Lesson: archive what you need to name pools" | The v1 archive already held all five naming inputs. The readers dropped them. Still true at the tip | F03 section 1; `replay.rs:283`, `backfill.rs:418` (`txs: Vec::new()`) |
| C2 | `orchestration/briefs/FIX4.md` | FIX4 is the RPC rate limit task | FIX4 was the clippy build fix (PR 4969). The brief file was overwritten with the FIX5 text | `orchestration/fixes.json`, MASTER-TRACKER 8.3 |
| C3 | `orchestration/README.md` | 23 tasks, tmux `hood-orch`, never run | 38 planned tasks plus 15 fix tasks, 53 briefs, 109 status files, master has run for 2 days | `build_briefs.py`, `fixes.json`, `ls briefs` |
| C4 | README, playbook, matrix, audit | 32 statements | 39 statements | `evidence/phase4/queries/queries.py` (list length 39) |
| C5 | README | 23 tables | 24 tables, 6 views in 04f; 22 in MOTIVE | `04f` section 2 |
| C6 | 04j D15 and D16 | Raw stays in Parquet only; history by fold replay | Raw is also kept in `robinhood_raw` in testing (D9). History is loaded by the parallel backfill, balances by SQL | `orchestration/decisions.json` D9, `08-parallel-backfill.md` |
| C7 | Archive design sections 5 to 7 | 10,000-block segments, 45 minute exposure | Daily export of 1,000,000-block folders (decision D1) | design section 15 |
| C8 | `06-BRIEF` status line | Playbook does not exist | It exists, 2,898 lines | file list |
| C9 | PROMPT section 1 | "L1 fee migration" implies a ClickHouse field | `migrations/20261123200001_evm_l1_fee.sql` on Base is Postgres (`evm_orders`, `evm_trades`). No ClickHouse table or column holds an L1 fee anywhere | `git show origin/Base:migrations/20261123200001_evm_l1_fee.sql` |
| C10 | PROMPT section 4 L10 | Archive design shows archive "ideally full calldata and receipts" | Base `pass1` in Blob is narrower than the Robinhood archive: 194 addresses, `dense:false`, blocks have 4 columns, transactions 13 | `base-schema-design/evidence/phase0/base_pass1_meta_summary.txt` |

## 3. The index (138 Markdown files of PROMPT.md section 13)

Columns: file, exists, bytes, PROMPT status, read depth, check result. The one-line contents are in PROMPT.md section 13 and are not repeated unless corrected.

| File | Exists | Bytes | Status | Read | Check |
|---|---|---:|---|---|---|
| `00-BRIEF.md` | yes | 13,484 | authoritative | PART | OK as listed |
| `01-solana-database-audit.md` | yes | 39,431 | authoritative | PART | CORRECTED: Right, with the correction banner on top (1,100 times became 41 to 158 times). |
| `01a-table-and-column-inventory.md` | yes | 227,401 | authoritative | HEAD | OK as listed |
| `02-query-workload-analysis.md` | yes | 39,088 | authoritative | PART | CORRECTED: Right, with the correction banner on top (the 82 percent figure is a classification; measured floor 28 percent, ceiling about 94 percent). |
| `02a-query-family-inventory.md` | yes | 38,691 | authoritative | HEAD | OK as listed |
| `03-root-cause-analysis.md` | yes | 36,939 | authoritative | PART | OK as listed |
| `03a-optimization-opportunity-matrix.md` | yes | 22,102 | authoritative | PART | OK as listed |
| `03b-data-ownership-and-duplication.md` | yes | 17,114 | authoritative | PART | OK as listed |
| `03c-wallet-tracker-deep-dive.md` | yes | 27,773 | authoritative | PART | CORRECTED: Right. Note the refinement banner on top: the wallet-tracker/ audit supersedes two of its points (page read twice; the 0.5% per-trade update success). |
| `03d-market-data-physical-layout-analysis.md` | yes | 19,880 | authoritative | PART | OK as listed |
| `04-architecture-overview.md` | yes | 11,900 | authoritative | PART | OK as listed |
| `04a-existing-robinhood-codebase-audit.md` | yes | 19,902 | authoritative | FULL | CORRECTED: Right for branch robinhood at d45e154138. But Base is not that commit: Base is robinhood plus 40 commits (chain profile, Base launch decoders, EVM trading core, L1 fee in Postgres). So 04a is the starting point for Base, not an exact description of it. |
| `04b-usecase-validation-and-scope.md` | yes | 19,964 | authoritative | PART | OK as listed |
| `04c-data-ownership-and-lifecycle.md` | yes | 21,242 | authoritative | PART | CORRECTED: Right. The repo copy on feat/hood-v3 differs from this copy (md5 differs); the repo copy is newer or edited. Read the repo copy for the code's reality. |
| `04d-logical-data-model.md` | yes | 12,147 | authoritative | FULL | OK as listed |
| `04e-query-access-patterns.md` | yes | 9,644 | authoritative | PART | OK as listed |
| `04f-clickhouse-physical-schema.md` | yes | 96,572 | authoritative | PART | CORRECTED: Right and it is THE schema design, but it says 24 tables and 6 views where the README says 23. The repo copy differs from this copy (review finding F35: 125 differing lines against the generator). Source of truth for the real schema is migrations/clickhouse-robinhood/0001 to 0011 on feat/hood-v3. |
| `04g-query-design-and-mapping.md` | yes | 50,966 | authoritative | PART | CORRECTED: Right. The statement count is 39 (queries.py), not the 32 quoted in README, playbook, matrix and audit. The line '26 of 39 type-checked' is from before the build. The repo copy differs from this copy. |
| `04h-architecture-alternatives.md` | yes | 17,000 | authoritative | PART | CORRECTED: W6 (raw data: Parquet archive plus short hot tail) was changed by decisions D1 and D9 (daily export, raw also in ClickHouse in testing). |
| `04i-capacity-and-performance-model.md` | yes | 15,885 | authoritative | PART | OK as listed |
| `04j-design-decisions-and-open-questions.md` | yes | 21,207 | authoritative | FULL | CORRECTED: Partly superseded. D15 and the rejected alternative 'all raw data in ClickHouse' were overturned by decision D9 of 2026-11-25 (raw kept in robinhood_raw during testing). D16 'history loaded by the fold in replay mode, not by SQL' was overturned by the parallel backfill (balances by SQL). |
| `04k-product-decisions.md` | yes | 40,691 | authoritative | PART | OK as listed |
| `05-ft1-test-results.md` | yes | 36,035 | authoritative | PART | CORRECTED: Right. This copy is the full 36 KB version; the repo copy is a 13 KB earlier version. Two sections are numbered 16 (the 11-25 rebuild section is placed after section 17). |
| `06-BRIEF-clickhouse-schema-engineering-playbook.md` | yes | 19,736 | authoritative | PART | CORRECTED: Right, but the file's own status line still says 'not started, the playbook does not exist'. The playbook exists (CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md). |
| `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` | yes | 232,272 | authoritative | FULL | CORRECTED: Right for method and for the Solana lessons. Its Robinhood status sections (6.6, 11, 12, 14, 20) are a 2026-11-24 snapshot: they predate the fixes of 11-25 (dedup window on all written tables, reorg repair, writer lease, raw capture v2, live push, FIX7 to FIX15). Read them as design intent, then check ROBINHOOD_LESSONS.md for what the code does now. |
| `FINAL-CHECKLIST.md` | yes | 5,237 | authoritative | FULL | CORRECTED: Right as the list. Its status column is the snapshot from the morning of 2026-11-25 (A1 RUNNING, B1 to B8 WAITING); every row of A to F has since been done or measured, see MASTER-TRACKER.md stages 8 to 13. |
| `GOAL.md` | yes | 2,573 | authoritative | FULL | OK as listed |
| `MASTER-TRACKER.md` | yes | 23,825 | authoritative | FULL | CORRECTED: Accurate. Stage 16 (rebuild from robinhood_raw, live from block 122,923,203) is still open; the rebuild from raw started 2026-11-25 12:44 UTC and had not finished when read. Stage numbering is not strictly in order (14 after 16). |
| `MOTIVE.md` | yes | 4,181 | authoritative | FULL | CORRECTED: Right as a motive note. Its table counts differ from every other file: 22 tables here, 23 in README and the repo 05, 24 in 04f. |
| `PROGRESS.md` | yes | 126,722 | auto-generated | HEAD | CORRECTED: Auto-generated; accurate only as of its last run. |
| `README.md` | yes | 14,415 | authoritative | FULL | CORRECTED: Index is right in kind but stale in content: says 23 tables (04f has 24), 23 task briefs and 'Not started' (53 briefs exist and 49 of them ran), 32 statements (queries.py holds 39), and its findings list stops at 2026-11-24. |
| `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` | yes | 29,845 | authoritative | FULL | CORRECTED: Right for commit 86252d654c. Defects D1 to D13 were mostly fixed later (see ROBINHOOD_LESSONS.md section 3). D9 (whole registry in memory) is still open at the tip. The audit says 32 statements; there are 39. |
| `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` | yes | 65,012 | authoritative | PART | CORRECTED: Right as the plan. Its section 5 is the state at 2026-11-25 early morning; FIX4 to FIX15 and stage 16 are tracked only in MASTER-TRACKER.md. |
| `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md` | yes | 43,898 | authoritative | PART | CORRECTED: Right, but only with its section 15 and 16 applied: sections 5 to 7 (10,000-block segments, 45-minute exposure) were replaced by the daily 1,000,000-block folder export of decision D1. Decision D9 (raw also in ClickHouse in testing) is not mentioned. |
| `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md` | yes | 29,689 | authoritative | PART | CORRECTED: Right for the old-to-new mapping. Says 32 statements (39 exist). Statement gaps listed in its section 5 were closed by T08 and T09. |
| `review/F03-historic-pool-naming.md` | yes | 25,175 | authoritative | PART | CORRECTED: The index lesson 'archive what you need to name pools' is only half right. The report found the archive ALREADY holds all five inputs of the naming rule; the readers (backfill registry pass, replay) drop them. Lesson for Base: keep tx `to` and the launcher logs AND pass them in every reader. Still open at the tip: replay.rs:283 and backfill.rs:418 build windows with txs: Vec::new(). |
| `review/FIX7-unpriced-curve-trades.md` | yes | 3,289 | authoritative | FULL | OK as listed |
| `review/FIX8-relay-contracts.md` | yes | 8,454 | authoritative | PART | OK as listed |
| `review/FIX9-slow-queries.md` | yes | 9,050 | authoritative | FULL | OK as listed |
| `review/Q01-statements-on-real-clickhouse.md` | yes | 44,530 | authoritative | PART | CORRECTED: Right. Two Q01 findings matter beyond the 13 slow statements: the trading path refuses tokens with more than 8 v4 pools (MAX_POOLS_READ = 8, crates/st-api/src/hood/adapters.rs:48, still at the tip) and migration 0007 on a loaded database made the board 12 times larger until a TTL merge ran (46 to 65 minutes). |
| `review/REVIEW-2-after-fixes.md` | yes | 23,155 | authoritative | FULL | CORRECTED: Right. Its blocker B3 (F03) and several mediums (F06, F09, F10, F13, F14, F15, F16, F18) were fixed later by X01 to X04; F03 and F10 are not, see ROBINHOOD_LESSONS.md. |
| `review/REVIEW-2026-11-24-merged-tasks.md` | yes | 47,802 | authoritative | FULL | OK as listed |
| `review/REVIEW-3-final.md` | yes | 8,867 | authoritative | FULL | OK as listed |
| `review/S01-realtime-architecture-solana-and-robinhood.md` | yes | 56,222 | authoritative | PART | OK as listed |
| `review/TRIAGE-open-items.md` | yes | 94,857 | authoritative | PART | CORRECTED: Right. Written at commit 6992036169, before X01 to X04 and FIX4 to FIX15; its counts (103 items) are a snapshot. Reports that landed later (Q01, T06e, T11a) are not in it. |
| `orchestration/COMMON.md` | yes | 6,844 | authoritative | FULL | OK as listed |
| `orchestration/README.md` | yes | 4,601 | authoritative | FULL | CORRECTED: Stale. Says 23 tasks (build_briefs.py defines 38 and fixes.json adds 15; 53 briefs exist), tmux session hood-orch, 'No real agent session has been started', and no mention of HOLD, inbox.json, the integration build, FIX tasks or MAX_FIXES. run.py itself has all of these. |
| `orchestration/briefs/FIX1.md` | yes | 1,314 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX10.md` | yes | 1,848 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX11.md` | yes | 1,246 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX12.md` | yes | 2,223 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX13.md` | yes | 1,514 | historical brief | FULL | OK as listed |
| `orchestration/briefs/FIX14.md` | yes | 2,498 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX15.md` | yes | 2,209 | historical brief | FULL | OK as listed |
| `orchestration/briefs/FIX2.md` | yes | 1,314 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX3.md` | yes | 1,314 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX4.md` | yes | 2,678 | historical brief | PART | CORRECTED: The file holds the RPC rate-limit brief, a copy of FIX5. MASTER-TRACKER and fixes.json say FIX4 was the clippy fix (PR 4969, 'Fix the integration build'). The real FIX4 brief was overwritten. Do not trust the FIX4 title; trust fixes.json. |
| `orchestration/briefs/FIX5.md` | yes | 2,678 | historical brief | HEAD | CORRECTED: Right. This is the real rate-limit task (ST_EVM_RPC_MAX_RPS, ST_EVM_FOLD_RPC_BATCH). |
| `orchestration/briefs/FIX6.md` | yes | 3,319 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX7.md` | yes | 1,826 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX8.md` | yes | 2,026 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/FIX9.md` | yes | 2,134 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/Q01.md` | yes | 4,712 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/R01.md` | yes | 3,557 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/R02.md` | yes | 3,237 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/R03.md` | yes | 3,372 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/R04.md` | yes | 2,611 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/R05.md` | yes | 3,226 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/RV2.md` | yes | 2,958 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/S01.md` | yes | 4,654 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T01.md` | yes | 5,615 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T02.md` | yes | 3,666 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T03.md` | yes | 2,846 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T04.md` | yes | 3,735 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T05a.md` | yes | 1,777 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T05b.md` | yes | 2,875 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T06a.md` | yes | 2,750 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T06b.md` | yes | 2,029 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T06c.md` | yes | 1,512 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T06d.md` | yes | 1,984 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T06e.md` | yes | 1,369 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T07a.md` | yes | 3,150 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T07b.md` | yes | 1,348 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T08.md` | yes | 2,586 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T09a.md` | yes | 2,178 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T09b.md` | yes | 1,284 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T09c.md` | yes | 1,375 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T10.md` | yes | 1,692 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T11a.md` | yes | 5,544 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T11b.md` | yes | 1,486 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T11c.md` | yes | 1,636 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T11m.md` | yes | 2,135 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T12a.md` | yes | 1,383 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T12b.md` | yes | 1,219 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/T12c.md` | yes | 1,123 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/TR1.md` | yes | 5,935 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/X01.md` | yes | 3,742 | historical brief | FULL | OK as listed |
| `orchestration/briefs/X02.md` | yes | 3,650 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/X03.md` | yes | 3,629 | historical brief | HEAD | OK as listed |
| `orchestration/briefs/X04.md` | yes | 3,168 | historical brief | HEAD | OK as listed |
| `wallet-tracker/00-summary-and-problem-register.md` | yes | 19,822 | authoritative | PART | OK as listed |
| `wallet-tracker/01-architecture.md` | yes | 24,166 | reference | HEAD | OK as listed |
| `wallet-tracker/02-schema-audit.md` | yes | 100,027 | reference | HEAD | OK as listed |
| `wallet-tracker/03-sql-query-audit.md` | yes | 41,269 | reference | HEAD | OK as listed |
| `wallet-tracker/04-repeated-processing-and-incremental-state.md` | yes | 24,226 | reference | PART | OK as listed |
| `wallet-tracker/05-raw-transaction-table.md` | yes | 16,559 | reference | PART | OK as listed |
| `wallet-tracker/06-read-floor.md` | yes | 11,820 | reference | PART | OK as listed |
| `wallet-tracker/07-concurrency-and-workers.md` | yes | 18,166 | reference | PART | OK as listed |
| `wallet-tracker/evidence/README.md` | yes | 5,523 | reference | HEAD | OK as listed |
| `wallet-tracker/evidence/architecture-and-workers-code-trace.md` | yes | 94,164 | reference | HEAD | OK as listed |
| `wallet-tracker/evidence/column-meaning-code-trace.md` | yes | 163,926 | reference | HEAD | OK as listed |
| `wallet-tracker/evidence/explain_plans_representative.md` | yes | 11,929 | reference | HEAD | OK as listed |
| `wallet-tracker/evidence/prometheus_counters.md` | yes | 4,960 | reference | HEAD | OK as listed |
| `wallet-tracker/evidence/schema_tables_fragment.md` | yes | 79,634 | reference | HEAD | CORRECTED: Right. Title is just the table name wallet_tracker.raw_tx. |
| `wallet-tracker/evidence/sql_audit_sql_blocks.md` | yes | 11,019 | reference | HEAD | OK as listed |
| `wallet-tracker/evidence/sql_audit_table.md` | yes | 13,531 | reference | HEAD | CORRECTED: Right. No title in the file; it is an excerpt of the SQL audit table. |
| `evidence/phase3/README.md` | yes | 4,795 | reference | HEAD | OK as listed |
| `evidence/phase3/boards-lab-flags-code-trace.md` | yes | 79,472 | reference | HEAD | OK as listed |
| `evidence/phase3/data-ownership-code-trace.md` | yes | 72,394 | reference | HEAD | OK as listed |
| `evidence/phase3/family_root_cause_fragment.md` | yes | 13,476 | reference | HEAD | OK as listed |
| `evidence/phase3/trades_resort_runbook_excerpt.md` | yes | 22,676 | reference | HEAD | OK as listed |
| `evidence/phase3/wallet-tracker-logic-and-correctness.md` | yes | 73,988 | reference | HEAD | OK as listed |
| `evidence/phase2/README.md` | yes | 2,475 | reference | HEAD | OK as listed |
| `evidence/phase2/code-query-inventory-pulse.md` | yes | 772,273 | reference | HEAD | OK as listed |
| `evidence/phase2/code-query-inventory-wallet-tracker.md` | yes | 107,359 | reference | HEAD | OK as listed |
| `evidence/phase2/october-research-recovered.md` | yes | 111,191 | reference | HEAD | OK as listed |
| `evidence/rebuild-2026-11-25/RESULTS.md` | yes | 6,788 | authoritative | FULL | CORRECTED: Right and the best model of 'verified'. Section 9 promises results of the full rebuild from robinhood_raw; they are not written yet. The 6-hour live reliability test did not run (QuickNode daily limit), so section 6 covers 50 minutes only. |
| `evidence/phase1/README.md` | yes | 2,349 | reference | HEAD | OK as listed |
| `evidence/phase1/inventory_fragment.md` | yes | 13,656 | reference | HEAD | OK as listed |
| `evidence/phase4/robinhood-api-and-product-audit.md` | yes | 110,914 | reference | HEAD | OK as listed |
| `evidence/phase4/robinhood-chain-facts.md` | yes | 44,894 | reference | HEAD | OK as listed |
| `evidence/phase4/robinhood-indexer-code-audit.md` | yes | 108,858 | reference | HEAD | OK as listed |
| `evidence/phase4/schema/04f_footer.md` | yes | 4,973 | reference | HEAD | OK as listed |
| `evidence/phase6/evm-fold-code-audit.md` | yes | 68,763 | reference | HEAD | OK as listed |
| `evidence/phase6/old-schema-dependency-and-query-audit.md` | yes | 114,880 | reference | HEAD | OK as listed |
| `evidence/phase6/raw-archive-provenance-and-infra.md` | yes | 53,592 | reference | HEAD | OK as listed |
| `evidence/phase6/q01/README.md` | yes | 2,084 | reference | HEAD | OK as listed |
| `evidence/phase6/q01/report_tables.md` | yes | 17,472 | reference | HEAD | CORRECTED: Right. The auto-derived title in the index ('Read API ...') is a line of the report, not its title; the file holds the Q01 per-statement tables. |

## 4. Repo docs and code, `origin/feat/hood-v3` against `origin/Base`

Checked with `git ls-tree` and `git cat-file -e`. Tip of `feat/hood-v3` is `e323b7d64e` (PR 4996, 2026-11-25 15:24 IST). Tip of `Base` and `feat/base-v3` is `281b81d25a` (2026-11-24 04:05). Base is 40 commits ahead of `robinhood` and 181 commits behind `feat/hood-v3` (`git rev-list --count`, MEASURED). `feat/base-v3` equals `Base` (0 commits apart).

| Path (feat/hood-v3) | Files there | Exists on Base | Note |
|---|---:|---|---|
| `docs/architecture/robinhood-v3/04*.md` to `13-gap-fill-plan.md` (24 listed) | 24 of 24 | no | Repo copies of 04c, 04f, 04g, 05 differ from the design-folder copies |
| `docs/architecture/robinhood-v3/robinhood_v1.sql`, `evidence-liquidity-check/` | 2 groups | no | Not in PROMPT list. The `.sql` differs from `evidence/phase4/ddl/robinhood_v1.sql` |
| `crates/st-indexerd-evm/src/foldv3/` | 27 files (about 1.1 MB source) | no | `fold.rs` 276 KB, `enrich.rs` 187 KB, `live.rs` 112 KB, `run.rs` 103 KB |
| `crates/st-indexerd-evm/src/read_v3.rs` | 1 file, 291,939 bytes | no | |
| `crates/st-indexerd-evm/tests/fold_clickhouse.rs` | 1 | no | 21 tests, 16 need ClickHouse |
| `migrations/clickhouse-robinhood/` | 11 files, 0001 to 0011, no gap | no | 0004 and 0006 are real (the review's note that they were unused is out of date) |
| `scripts/hood/` | 15 files | no | Hard-codes `hoodbfd1f2b8`, `hood-backfill`, pod `clickhouse-evm-0` |
| `k8s/testing/evm/` | 9 files | 5 files (`README.md`, `bootstrap.sh`, `evm-lane.yaml`, `migrate.sh`, `secrets.example.yaml`) | Base lacks the fold, backfill, replay and export manifests |
| `tools/hood-archive/` | `hood_archive.py`, `test_hood_archive.py` | no | JSON-RPC downloader. It is NOT the HyperSync producer; that one is still in no repo |
| `.github/workflows/hood-fold-clickhouse.yml`, `scripts/ci/hood-fold-verdict.py` | 1 and 1 | no | Workflow triggers only on `robinhood` and `feat/hood-v3` branches (lines `on:` block). Base needs its own branch entry |

What Base has that `feat/hood-v3` lacks (40 commits, 105 files, none in ClickHouse): chain profile `crates/st-evm-core/src/chain.rs` (Robinhood, BSC, Base), `base_launch.rs` (Zora, Clanker v4, Clanker v5/o1, Doppler Airlock proofs), v4 fill accounting for hooks, EVM trading per chain, and Postgres migrations for trading chains and the L1 fee. 15 files are edited on both sides (`launchpads.rs`, `http_rpc.rs`, `st-api/src/hood/adapters.rs`, `route.rs`, `mod.rs`, `evm-lane.yaml`, others): a merge needs real conflict work.

## 5. Non-Markdown references

| Reference | Exists | Note |
|---|---|---|
| `migrations/clickhouse-robinhood/0001_init.sql` to `0011_*.sql` | yes (feat/hood-v3) | OK |
| `evidence/phase4/queries/queries.py` | yes | 39 statements |
| `evidence/rebuild-2026-11-25/bench_reads_state_pick.py`, `checks.txt`, `compare_pulse_evm.txt` | yes | OK. `checks.txt` shows two memory-limit failures of whole-table `uniqExact` audit queries |
| `scripts/hood/*.sh` | yes (15) | OK |
| `crates/.../foldv3/*.rs` | yes (27) | OK |
| `orchestration/run.py`, `build_briefs.py`, `progress.py`, `decisions.json` | yes | `run.py` has HOLD, inbox.json, MAX_FIXES = 4, MAX_ATTEMPTS = 3, `--session-id`. All of PROMPT section 7's claims hold |
| `k8s/testing/evm/evm-lane.yaml`, `evm-fold-backfill-job.yaml` | yes | Base has only the old `evm-lane.yaml` |

Base raw data in Blob (from `base-schema-design/evidence/phase0/`, MEASURED by the Phase 0 audit, not by me): container `hood-backfill`, prefix `base/v1/pass1/`, chain 8453, blocks 19,000,000 to 48,311,208 downloaded so far (`end_block` target 61,679,572), 1,444 blobs, 10.56 GB, 100.6 M logs, 39.8 M transactions, 14.1 M blocks. Selection: 194 addresses, `dense:false`. It is not an archive of everything. It does not satisfy decision D2 ("archive everything").

## 6. Present on disk but not listed in PROMPT.md section 13

| Path | What it is | Why it matters |
|---|---|---|
| `evidence/rebuild-from-raw-2026-11-25/` (untracked in git) | `run_rebuild.sh`, `rekey.sh`, logs of the rebuild from `robinhood_raw` | The only record that a rebuild from raw in ClickHouse failed once (queries cancelled, exit 138) and needed a re-key of the raw tables. Unfinished when read |
| `evidence/raw-load-2026-11-25/` | Load of 372 archive folders into `robinhood_raw`: 122,923,203 blocks, 1,247,166,691 transactions, 2,783,440,941 logs, 204.09 GiB. 4 runs, 6 + 0 + 58 + 4 failed folders before all passed | Real cost of lesson L12 |
| `evidence/rebuild-2026-11-25/` other files | `api/` (130 JSON route answers), `live6h/` (Prometheus snapshots, QuickNode watcher), `finish.log`, `handover.txt`, `restart_test.txt`, logs | Proof files for RESULTS.md |
| `orchestration/` data | `plan.json` (38 tasks), `fixes.json` (15), `state.json`, `integ.json` (green_sha = tip), `triage.json`, `decisions.json`, `watch.py`, `auto_images*.sh`, `image_ready*.json`, `HOLD`, `prompts/` (95), `status/` (109 files), `logs/` | The machinery PROMPT section 7 asks Base to copy |
| `review/REVIEW1.status.json`, `review/F03-evidence/` | Raw output of review 1 and the pool naming census scripts | Reproduces F03 numbers |
| `evidence/phase1` to `phase3` (TSV, py) | Raw Solana measurements, scripts | Source of every Solana number |
| `evidence/phase4/{archive,ddl,full-load,liquidity-check,rpc-samples,validation,ft1-tests,schema,queries}` | Chain samples, DDL generator (`build_schema.py`, 86 KB, outside git), load logs, T1 to T11 outputs | `build_schema.py` is the generator that review finding F36 says is outside git |
| `evidence/phase6/q01/{cases.json,results,tools,sanity,oldlane,migrations}` | Q01 raw results and the scripts that cut SQL out of the Rust source | Template for "test the SQL the code really sends" |
| `wallet-tracker/evidence/*.tsv, *.txt` | Raw wallet tracker measurements | |
| `orchestration/briefs/*.sh`, `prompts/*.sh` | Launch shells | |
| `.gitignore` | Ignores `orchestration/logs/*.log` and `*.out` | |
| `evidence/phase4/rpc-samples/` | 60 RPC captures from Robinhood chain | Base needs its own set |
| `/home/anand/TrenchersAI/architect/bnb-schema-design/` | Sibling BNB program (not part of this index) | Shares `hood-bf-vm` and ft-1 ClickHouse |

## 7. Repo docs table (24 listed files)

All 24 listed files exist on `feat/hood-v3` and none on `Base`. Read depth: `06` (grep for status), `08`, `09`, `10`, `11-*`, `12`, `13` HEAD or status lines only; the others were compared by md5 with the design-folder copies.

| Repo doc | Same as design copy? | Stale statement found |
|---|---|---|
| `04-architecture-overview`, `04a`, `04b`, `04d`, `04e`, `04h`, `04i`, `04j`, `04k` | identical (md5) | 04j: see C6 |
| `04c`, `04f`, `04g` | differ | Repo `04f` is 86,937 bytes against 96,572 in the design folder |
| `05-ft1-test-results` | differs | Repo copy is the short 13 KB version |
| `11-lease-reorg-corrections.md` | repo only | Line 7: "Status: written and unit tested. Never run against a server." False now: harness tests 11 to 13 pass on ClickHouse 25.3 (REVIEW-2 section 2) and the lease ran live on ft-1 |
| `07-archive-replay.md` | repo only | Line 145: trimming "not built" is still true |
| `11-live-path.md` | repo only | Status line is current: run once, 50 minutes |
| `12-clickhouse-ci-gate.md` | repo only | Line 117 says the check name changes after merge: now `hood-fold-clickhouse` runs on every push (success on tip, run 45589825852). Branch protection is still `false` (MEASURED with `gh api`, 2026-11-25) |

## 8. Method and limits

- Existence: Python `os.path.exists` on each of the 138 rows parsed from PROMPT.md lines 196 to 335; `git cat-file -e` for repo paths.
- Git read-only: `git show`, `git ls-tree`, `git grep`, `git rev-list` on `origin/*` refs. Nothing checked out, pulled or stashed in the shared clone. `git ls-remote` confirmed the tips on GitHub.
- Not read in depth: 01a, 02a (appendices), all of `evidence/phase1` to `phase6` raw files, 60 of 109 status files, 95 prompts, about 45 briefs (only FIX4, FIX13, FIX15, X01 and titles of all were read), `run.py` below line 140 (grep only), `build_briefs.py` (grep only).
