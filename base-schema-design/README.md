# README

| Field | Value |
|---|---|
| Purpose | Index of the Base (chain 8453) data platform program folder: every file with a one-line summary |
| Summary | Start with FINAL_REPORT.md (verdict and what needs Anand), then runbooks/ to operate or roll out. The program built a new Base indexer, ClickHouse schema and read API on `evm-fold`, tested on ft-1; production is untouched |
| Status | CLOSED with four items pending (FINAL_REPORT.md section 8: R09, R10, redeploy and re-run of checks, 6 h reorg watch) |
| Owner session | closing documentation session (sub-session of the main orchestrator) |
| Last updated | 2026-11-26 |
| Sources | The files listed below |
| Open questions | See FINAL_REPORT.md section 1 and section 9 |
| Next actions | Close the pending items, then Anand decides on the paid RPC, the archive and the rollout (runbooks/ROLLOUT_PLAN.md) |

Code lives on branch `origin/feat/base-v3` of `TrenchersAI/solana-terminal` (read with `git show`, never checkout the shared clone). Reading order for a new engineer: FINAL_REPORT.md, runbooks/TESTING_CLUSTER_RUNBOOK.md, MASTER-TRACKER.md, DECISIONS.md, design/REQUIREMENTS.md.

## Top level

| File | Summary |
|---|---|
| FINAL_REPORT.md | Closing report: success items 1 to 8 with verified, unverified, accepted or blocked; quality gates; data checks; what was wrong and what replaced it; measured numbers; what needs Anand; pending items; inconsistencies |
| README.md | This index |
| PROMPT.md | The master brief: rules, phases, quality gates, success criteria, where things are |
| MASTER-TRACKER.md | Sequential record of the program: stages, pause and resume blocks, data checks of 2026-11-26. Header and some rows are stale (see FINAL_REPORT.md section 9) |
| PROGRESS.md | Auto-generated task table (46 tasks: 44 done, R09 running, R10 pending) and open items reported by agents |
| ROADMAP.md | Stub copy of the phase list from PROMPT.md section 5; not filled in |
| DECISIONS.md | Every program decision D0-1 to D6-6 with rationale |
| decisions.json | Machine copy of DECISIONS.md (29 decisions; matches the Markdown) |

## runbooks/

| File | Summary |
|---|---|
| runbooks/TESTING_CLUSTER_RUNBOOK.md | Exact steps to deploy and operate the Base lane on ft-1 as done: databases, file-by-file migrations, Secrets, RPC findings, rendering with D6-1 resources, stop rule, scaling, the pool seed and its checkpoint trick, API routes, data check SQL, restart test, mistakes |
| runbooks/ROLLOUT_PLAN.md | Checklist with owners for production: paid RPC, read-only user, sizing, archive load and backfill, hand-over, deploy, alerts, security, staged go-live, rollback. Nothing done |

## audits/ (phase 0 and 1, read-only findings)

| File | Summary |
|---|---|
| audits/INFRASTRUCTURE_AUDIT.md | Every store, machine and boundary Base touches; only asset was a partial launchpad-only archive |
| audits/ARCHIVE_AND_REPLAY_AUDIT.md | What the pass 1 Blob archive holds (10.56 GB, 30 of 43 folders, not replayable); part B pending |
| audits/CURRENT_SCHEMA_AUDIT.md | Defects of the inherited `pulse_evm` schema as used for Base |
| audits/INDEXER_CORRECTNESS_AUDIT.md | 34 indexer defects: no dedup tokens, no reorgs, missing venues, wrong trader rule |
| audits/QUERY_WORKLOAD_AUDIT.md | Reader to query to table map and read costs of the old reads |
| audits/API_AND_FRONTEND_AUDIT.md | Routes, frontend and trading path gaps for Base |
| audits/END_TO_END_AUDIT.md | One-page verdict: Base had no working data platform; build clean on `evm-fold` |

## benchmarks/

| File | Summary |
|---|---|
| benchmarks/BASE_CHAIN_WORKLOAD.md | Phase 2 measurement of the chain: 0.2 s blocks, 1.77 M swaps a day, trader attribution, reorgs, L1 fee, archive sizes, RPC limits. About 21,000 RPC calls |

## design/

| File | Summary |
|---|---|
| design/REQUIREMENTS.md | Product and data requirements R-01 to R-32 with options and recommendations |
| design/DATA_MODEL.md | Logical model of the Base data |
| design/PHYSICAL_SCHEMA_DESIGN.md | Tables, keys, partitions, codecs, migrations 0005 to 0011, benchmarks BM-1 to BM-10 (not run) |
| design/QUERY_DESIGN.md | Every read statement with expected rows read (ESTIMATES) |
| design/MIGRATION_MATRIX.md | Migration by migration matrix |
| design/INDEXER_DESIGN.md | Stub, not written |
| design/ARCHIVE_AND_REPLAY_DESIGN.md | Stub, not written |
| design/REALTIME_PUBLISHING_DESIGN.md | Stub, not written |

## review/

| File | Summary |
|---|---|
| review/REVIEW-1-design.md | Independent design review: PASS WITH FIXES, 24 findings (BR-01 to BR-24) |
| review/REVIEW-2-code.md | Independent code review of `feat/base-v3`: PASS WITH FIXES, 10 findings (CR-01 to CR-10) |

## open-items/

| File | Summary |
|---|---|
| open-items/OPEN_ITEMS.md | Every defect and finding with severity, source, state and task. State column not reconciled since 2026-11-25 for many rows |
| open-items/ACCEPTED_LIMITATIONS.md | Stub; accepted limitations are in DECISIONS.md and FINAL_REPORT.md until Anand signs |

## references/ (step zero reading of other programs)

| File | Summary |
|---|---|
| references/ROBINHOOD_LESSONS.md | Robinhood lessons L1 to L45 as they apply to Base |
| references/ROBINHOOD_FILE_INDEX.md | Index of the Robinhood project files |
| references/SOLANA_LESSONS.md | Solana lessons S1 to S24 |
| references/TRANSFERABILITY_MATRIX.md | Apply, adapt or do not copy, per lesson |

## evidence/

| Path | Summary |
|---|---|
| evidence/phase0/ | Discovery outputs: Azure inventory, Blob listings, pass 1 metadata and coverage, VM logs, ClickHouse inventory on ft-1, block time, RPC config names, git and PR state (24 files) |
| evidence/phase2/scripts/ | The Python scripts that measured the chain (rate-limited RPC client, collectors, topic hashes, reorg and sniff probes, analysis) |
| evidence/phase2/data/ | Gzipped per-block samples, creation events, pool lookups, reorg checks, run metadata |
| evidence/phase2/output/ | Printed results `out_part1.txt` to `out_part4.txt`: every table of the workload report |
| evidence/phase2/pass1_labels.json | Launchpad labels of the pass 1 addresses |
| evidence/phase5/base-lane.ft-1.yaml | Manifest as rendered for ft-1 with image 0529dc09 |
| evidence/phase5/base-lane.ft-1.acba4dc009930431da051f8900146ab5c02a966f.yaml | Manifest as rendered for ft-1 with the current image acba4dc, `board` route included |
| evidence/phase5/base-seed-pools-job.ft-1.yaml, .6h.yaml, .debug.yaml | Pool seed Job renders: first try, the 6 h run (backoffLimit 200, 2 calls a second), a no-retry debug run |
| evidence/phase5/seed-range.txt | Seed block ranges used (24 h and 6 h) |
| evidence/phase5/migrate-base-2026-11-26.log | Migrations 0001 to 0011 applied on ft-1: 30 tables, 11 quote assets |
| evidence/phase5/data-checks-2026-11-26.txt | Data check results on 34,100 blocks (queries are in the runbook, section 7) |
| evidence/phase5/api-routes-2026-11-26.txt | Probe of 14 `/base/...` routes on ft-1 |
| evidence/phase5/precheck-2026-11-25.txt, deploy-before.txt | State of ft-1 before the lane was added |
| evidence/phase5/base-addresses-getcode-2026-11-25.txt | `eth_getCode` proof that 7 key Base addresses hold code |
| evidence/phase8/restart-test.txt | Force kill and restart test on ft-1: contiguous, 0 duplicates |
| evidence/phase8/reorg_watch.py, .pid, .out, .jsonl | The 6 h reorg watch (started 2026-11-26 16:53 IST); `.jsonl` is the result and was empty at 16:56 |

## orchestration/ (the machinery that ran the tasks)

| Path | Summary |
|---|---|
| orchestration/README.md | Copied from the Robinhood project and still titled "Robinhood build"; the machinery is the same |
| orchestration/COMMON.md | Rules prepended to every task brief |
| orchestration/build_briefs.py | The task list (single source); writes `plan.json` and `briefs/` |
| orchestration/run.py, progress.py, watch.py, auto_images.sh | Master loop, progress writer for PROGRESS.md and the tracker live block, transcript viewer, image-build helper |
| orchestration/plan.json, state.json, integ.json, fixes.json, decisions.json | Plan, run state, integration build state, fix counter, answers to owner decisions |
| orchestration/image_ready.json, image_ready.0529dc09.json | Last image build results (current: acba4dc, run 45784697759; earlier 0529dc09, run 45709543611) |
| orchestration/briefs/ (46 files) | One brief per task P01 to P30, F01, R01 to R10, FIX1 to FIX5 |
| orchestration/prompts/ (90 files) | The exact prompt and launch script per task |
| orchestration/status/ (99 files) | Status JSON and exit code per task, with the summaries used in FINAL_REPORT.md; `.old` files are earlier attempts |
| orchestration/logs/ (53 files) | Session logs per task |
| orchestration/__pycache__/ | Python cache, ignore |
