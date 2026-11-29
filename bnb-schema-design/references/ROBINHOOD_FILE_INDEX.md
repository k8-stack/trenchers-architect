# Robinhood design folder: file index (checked)

| | |
|---|---|
| Purpose | The PROMPT.md section 13 index of every Markdown file in `/home/anand/TrenchersAI/architect/robinhood-schema-design/`, after checking that each file exists and that its summary is right |
| Summary | All 138 indexed folder files and all 22 repo design docs exist; no file is missing and no Markdown file in the folder is left out of the index; 18 summaries or statuses needed correction (section 2), mostly "stale against the feat/hood-v3 code"; no filename was wrong |
| Status | COMPLETE |
| Owner session | BNB step zero (reference reading) |
| Last updated | 2026-11-25 |
| Sources | The folder itself (`os.walk`, `wc -c`); `git -C ~/TrenchersAI/solana-terminal ls-tree` and `cat-file` on `origin/feat/hood-v3` at `e323b7d64e` (2026-11-25 15:24 IST); `orchestration/plan.json`, `fixes.json`, `state.json`; PROMPT.md section 13 |
| Open questions | (1) PROMPT section 12 says the folder is pushed on branch `robinhood-schema-design-2026-11` of `k8-stack/trenchers-architect`. The local clone `/home/anand/TrenchersAI/architect` is on that branch and its last commit is `8256fdf` (2026-11-25 18:03 IST); evidence files written after that commit are not on the remote (no network check was made). (2) Whether `origin/BNB` changed any file that 04a audits (a phase 1 check). |
| Next actions | Re-run the existence check when the Robinhood folder changes. The checker is a short script (`os.walk` plus `git cat-file`), not committed. |

## 1. Answer

| Check | Result | Label |
|---|---|---|
| Files in the index that exist in the folder | 138 of 138 | MEASURED |
| Repo design docs that exist on `origin/feat/hood-v3` (`docs/architecture/robinhood-v3/`) | 22 of 22 | MEASURED |
| Non-Markdown references in the last PROMPT table | all exist (section 4, last table) | MEASURED |
| Markdown files in the folder that the index leaves out | 0 (prompts, status and logs under `orchestration/` are omitted on purpose) | MEASURED |
| Files in the repo docs directory that the index leaves out | 2 non-Markdown: `robinhood_v1.sql` (27,257 bytes, the design-time DDL) and `evidence-liquidity-check/` (5 files) | MEASURED |
| Summaries or statuses corrected | 18 (section 2) | |
| Branch tip used for every code check in the four reference files | `origin/feat/hood-v3` = `e323b7d64e89f53977997c71017c0f37dd6713a4` ("Merge pull request #4996 from TrenchersAI/hood/FIX15") | MEASURED |

Reading order that works for BNB: `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` (rules), then `evidence/rebuild-2026-11-25/RESULTS.md` (what "verified" looks like), then the code and migrations on feat/hood-v3 (the truth), then `review/` (what agents get wrong). Treat every `04*` document as design intent that the code has moved past.

## 2. Corrections to the PROMPT index

| # | File | Where | What is true | Evidence |
|---|---|---|---|---|
| C1 | `README.md` | in the index row below | Index of the Robinhood design folder. STALE: it stops at the 2026-11-24 state (phases 5 to 8 'Not started', 'orchestration: built and dry-tested, not started', findings 1 to 12). Use MASTER-TRACKER.md for the current state. | README.md 'Phases' table: phases 5 to 8 'Not started'; row `orchestration/`: 'Built and dry-tested 2026-11-24. Not started'. MASTER-TRACKER.md stages 5 to 16 are done or running. |
| C2 | `orchestration/README.md` | in the index row below | How the orchestration works (run.py, briefs, status, worktrees, tmux). Numbers are stale: it says 23 tasks and 'no real agent session has been started'; plan.json now holds 38 tasks and fixes.json 15 more (53), of which 45 are done and 8 pending (state.json). | orchestration/README.md 'Tested' section; python on plan.json (38 tasks), fixes.json (15), state.json (45 done, 8 pending). |
| C3 | `04c-data-ownership-and-lifecycle.md` | in the index row below | Who owns each fact, the write path, restart, reorg and history load. Three details are out of date against the code: the insert token is `<table>:<start>-<end>:<fork epoch>` (not `<table>:<window start>:<fork epoch>`), `checkpoints` has no TTL (not 30 days) and `ingest_log` has no TTL (not 14 days). The repair procedure of section 6 is now implemented (`foldv3/correct.rs`, `run.rs`). | `foldv3/window.rs:37-39`; migrations 0002 (`REMOVE TTL` on checkpoints) and 0011 (`REMOVE TTL` on ingest_log); `foldv3/run.rs` module doc (repair). |
| C4 | `04f-clickhouse-physical-schema.md` | in the index row below | The design-time schema with the reason for every choice (24 tables, 6 views, generated 2026-11-24). It is NOT the current DDL: migrations 0002 to 0011 add dedup windows, `receipt_known`, version columns, raw v2 columns, `launch_time`, pool-liquidity columns, enrichment state and remove two TTLs. The DDL authority is `migrations/clickhouse-robinhood/0001..0011` on feat/hood-v3. The folder copy (96,572 bytes) and the repo copy (86,937 bytes) differ. | `migrations/clickhouse-robinhood/0002..0011`; review F35 (repo copies lack 0002, 0003, 0007, 0008); `wc -c` of both copies. |
| C5 | `04g-query-design-and-mapping.md` | in the index row below | Every statement (B1, T1, TP1, C1, HO1, TT1...) with expected rows read, generated from queries.py on 2026-11-24. The running statements are in `read_v3.rs`, `foldv3/fold.rs`, `foldv3/enrich.rs`; FIX9 changed several (D2 narrow read, fetch_states keys first, fetch_ledgers, enrich discovery and backlog). | `review/FIX9-slow-queries.md` section 6 (code changed); queries.py note 'D2 now lists the code's nine columns'. |
| C6 | `05-ft1-test-results.md` | in the index row below | Measured results on the test cluster: schema tests T1 to T11 (T5, T10, T13 not run when written), full-chain load, read benchmarks, and an appended section 'Rebuild from Blob on the corrected code (2026-11-25)'. Section numbers repeat (two sections 16). The index said 'T1-T8'. | `grep -n '^## ' 05-ft1-test-results.md`: sections 1 to 17 then another `## 16. Rebuild from Blob...`; the test table lists T1, T1b, T2 to T4, T6 to T8, T9, T11, T12, T14. |
| C7 | `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` | in the index row below | End-to-end audit as of 2026-11-24 (old lane on `robinhood` d45e154138, first evm-fold on `feat/hood-fold` 86252d654c). The old-lane parts (sections 2 and 4) are what BNB inherits. Defects D1 to D13 are defects of that FIRST evm-fold, not of the old lane; they were fixed in feat/hood-v3 (T01, T07a, X01 to X04, FIX13), so read them as a list of what to test in BNB, not as current defects. | File header; section 5 against `foldv3/run.rs` module doc (reorg repaired) and `foldv3/health.rs:3-11` (/livez and /readyz). |
| C8 | `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md` | in the index row below | Raw archive in Blob, Parquet layout, replay, recovery. Sections 5 to 7 (10,000-block segments, window-level export) are superseded by owner decision D1 (section 15: a daily job exports each finished 1,000,000-block folder after verification) and by D9 (2026-11-25: all raw data also kept in ClickHouse `robinhood_raw`). Sections 10 and 11 describe gaps and repairs that are now implemented. Section 16 is the live path. | File sections 15 and 16; MASTER-TRACKER.md decisions D1, D9; `foldv3/correct.rs` module doc. |
| C9 | `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` | in the index row below | Reusable ClickHouse rules, 21 sections, 2,897 lines, written 2026-11-24 BEFORE the v3 rebuild. Rules and measurements hold; code-state claims are stale (insert token format, 'no reorg repair', 'cohort detectors not built', 'v3/v4 liquidity not written', 'token_meta has no writer'). 'Not tested on ClickHouse 24.8' is still true. See ROBINHOOD_LESSONS.md section 4. | Playbook 12.3 and D-16 (token `<table>:<window start>:<fork epoch>`) against `window.rs:37-39`; playbook 20.1 gaps 8, 9, 10 against T06b, T06d, T05b merged. |
| C10 | `PROGRESS.md` | in the index row below | Auto-generated progress. Last written 2026-11-25 17:27 (45 done, 8 pending); the refresh loop is not running, so it is stale after that time. | Header line of PROGRESS.md; `progress.py` has no loop, an external loop runs it. |
| C11 | `MASTER-TRACKER.md` | in the index row below | The single sequential tracker. Last hand edit 2026-11-25 15:30. Stage 16 (raw data in ClickHouse, full rebuild from `robinhood_raw`) is open (16.7 to 16.11 unticked). Evidence files written later (evidence/rebuild-from-raw-2026-11-25/, 18:14 to 18:45) show the first raw-based rebuild attempt failing in the balances step (exit code 138) and a re-key of the raw tables; the tracker does not say so. | MASTER-TRACKER.md 'Last hand edit' and stage 16; `evidence/rebuild-from-raw-2026-11-25/{parallel.log,rekey-run1.log,rekey.log}` (exit code 138 lines, `*_k` re-key tables). |
| C12 | `evidence/rebuild-2026-11-25/RESULTS.md` | in the index row below | Measured results of the clean rebuild from Blob (about 2 h 05 min) and of the live run. Not done, and stated so: 6 hour live reliability, latency against an independent observer, Redis-outage and socket-drop recovery. Section 9 announces the raw rebuild; its results are not in this file. | RESULTS.md section 1 table ('6 hour live reliability: Not done yet') and section 9. |
| C13 | `04i-capacity-and-performance-model.md` | in the index row below | Size and speed model. ESTIMATES only; measured values replaced several (72.9 bytes per trade against 95 to 110 estimated; 47.5 GiB against 60 to 130 GB; 2.21 million tokens against 0.3 to 1 million). Use 04i for the formula, RESULTS.md and playbook section 13.5 for numbers. | Playbook 13.5 estimate-against-measured table. |
| C14 | `04j-design-decisions-and-open-questions.md` | in the index row below | Design decisions with rationale, risks, tests and open questions as of 2026-11-24. Several are answered or happened since: R1 (view-target dedup) happened and was fixed; T12 to T14 were run for one curve; O4, O5 and O10 were decided in code (commit depth 8, raw selection widened, own migration directory). | 04j section 4 test table notes ('Done 2026-11-24 (task T06d)') and R1 row ('HAPPENED in test T1'). |
| C15 | `review/TRIAGE-open-items.md` | in the index row below | Triage of 809 notes into 103 items. Code checked at 6992036169, so X01 to X04, Q01, T06e and T11a results and FIX1 to FIX15 are not in it. | TRIAGE header: 'Code checked at origin/feat/hood-v3 commit 6992036169'. |
| C16 | `review/REVIEW-3-final.md` | in the index row below | Third review: R3-1 (high) window-end dedup token bug, R3-2, R3-3, limiter notes. R3-1 is fixed since (FIX13, PR 4989): `run.rs` has `half_written_window` and the harness has `a_half_written_window_folded_again_with_another_size_is_refused`. | `foldv3/run.rs:541` (`half_written_window`), `tests/fold_clickhouse.rs:1722`, MASTER-TRACKER Stage 15 (FIX13). |
| C17 | `evidence/phase6/evm-fold-code-audit.md` | in the index row below | evm-fold code audit (read only) of the FIRST evm-fold (feat/hood-fold 86252d654c). Stale against feat/hood-v3; keep as the list of what to re-check. | File header and ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md header (code read at 86252d654c). |
| C18 | `04a-existing-robinhood-codebase-audit.md` | in the index row below | Audit of the OLD Robinhood indexer (`evm-indexer`, `pulse_evm`) at robinhood d45e154138. BNB inherits this design only as far as the BNB branch was cut from `robinhood` at or after that commit; whether `origin/robinhood...origin/BNB` changed these files is a phase 1 check, not verified here. | 04a header ('commit d45e154138'); PROMPT section 0 (BNB built from robinhood). |

Summaries that were checked and are right (by reading the file): `00-BRIEF.md`, `01-*`, `02-*`, `03*`, `04k`, `06-BRIEF`, `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` as to "21 sections, about 2,900 lines", `GOAL.md`, `MOTIVE.md`, `FINAL-CHECKLIST.md` (sections A to G, plus "Needs Anand" and "Parked"), `review/Q01` (300 statement and token combinations, 900 runs), `review/REVIEW-2026-11-24-merged-tasks.md` (F01 to F37 = 1 critical, 4 high, 12 medium, 20 low), `review/REVIEW-2-after-fixes.md` (21 of 21 ClickHouse tests pass on 6992036169), and all 53 briefs under `orchestration/briefs/` (FIX1, FIX2 and FIX3 are the same text, as are FIX4 and FIX5).

## 3. Present in the folder, not in the PROMPT index

| Path | What it is | Use for BNB |
|---|---|---|
| `evidence/rebuild-2026-11-25/{checks.txt, handover.txt, restart_test.txt, compare_pulse_evm.txt, parallel.log, finish.log, bench_reads_rebuilt_small_node.tsv, api/, live6h/}` | Raw output behind RESULTS.md: the verification queries, hand-over proof, kill-restart proof, old-vs-new compare, six hour live collector scripts | Copy the check queries (`checks.txt`) and the hand-over proof format |
| `evidence/raw-load-2026-11-25/` | Load of all raw Parquet into ClickHouse `robinhood_raw`: 372 folders, 122,923,203 blocks, 1,247,166,691 transactions, 2,783,440,941 logs, 204.09 GiB (`totals.txt`), 09:49 to 12:32 UTC in four runs. Failures seen: Parquet reader out of memory, total memory limit 40.98 GiB, i/o timeout | The cost and failure modes of decision D9 (raw in ClickHouse) |
| `evidence/rebuild-from-raw-2026-11-25/` | The attempt to rebuild `robinhood` from `robinhood_raw` (stage 16.7). The balances step died with exit code 138 repeatedly; raw tables were re-keyed into `*_k` copies | Evidence that a rebuild from raw-in-ClickHouse is NOT yet proven |
| `evidence/phase4/{archive/manifest.json (5.0 MB), ddl/, ft1-tests/, full-load/, liquidity-check/, rpc-samples/, schema/build_schema.py, validation/}` | Schema generator (the single source of DDL and 04f), T1 to T11 scripts, RPC samples, load verification | `build_schema.py` is the template for a BNB generator |
| `evidence/phase6/q01/` | Q01 harness (`tools/*.py`) and raw outputs | Reuse the statement runner and sanity checker for BNB benchmarks |
| `orchestration/{decisions.json, plan.json, fixes.json, state.json, triage.json, integ.json, image_ready*.json, auto_images*.sh, HOLD}` | Machine state of the master loop | Copy the `decisions.json` shape; `auto_images.sh` starts an image build when the integration branch is green |
| `review/F03-evidence/` | Scripts and outputs of the historic pool-naming study (census, sampling, RPC) | Pattern for measuring a naming rule against an archive |
| `review/REVIEW1.status.json` | Machine status of the first review task | none |
| Repo `docs/architecture/robinhood-v3/robinhood_v1.sql`, `evidence-liquidity-check/` | Design-time DDL; liquidity check scripts and outputs | DDL superseded by migrations; checks reusable |

## 4. The index (every row checked)

Columns: path (folder-relative, or repo path on feat/hood-v3), exists, size in bytes, status (corrected where marked), what it contains (corrected where marked with its id from section 2).

| File | Exists | Bytes | Status | What it contains |
|---|---|---:|---|---|
| `00-BRIEF.md` | yes | 13484 | authoritative | Anand's original brief for the whole program, verbatim: learn from Solana first, then design Robinhood. |
| `01-solana-database-audit.md` | yes | 39431 | authoritative | Audit of the Solana production ClickHouse: every database, table size, engine, sort key and what is wrong with them. |
| `01a-table-and-column-inventory.md` | yes | 227401 | authoritative | Appendix: every Solana ClickHouse table and column with type, size and meaning. Reference, very long. |
| `02-query-workload-analysis.md` | yes | 39088 | authoritative | What the Solana ClickHouse actually reads: 41.3 TB a day, 196 query families, who issues them and why they are expensive. |
| `02a-query-family-inventory.md` | yes | 38691 | authoritative | Appendix: every measured Solana query family with rows read, bytes, frequency and caller. |
| `03-root-cause-analysis.md` | yes | 36939 | authoritative | Why the Solana database is slow: wrong sort keys, the parts x granule read floor, FINAL on big tables, duplicated facts. |
| `03a-optimization-opportunity-matrix.md` | yes | 22102 | authoritative | The 15 optimisation opportunities ranked by gain, risk and effort. The source of most schema rules. |
| `03b-data-ownership-and-duplication.md` | yes | 17114 | authoritative | Which writer owns which fact, and where the same fact is written two to five times. Teaches one-owner-per-fact. |
| `03c-wallet-tracker-deep-dive.md` | yes | 27773 | authoritative | Deep dive on the wallet tracker's 600 GiB raw table and read floor. Teaches why raw data must not be the query table. |
| `03d-market-data-physical-layout-analysis.md` | yes | 19880 | authoritative | Physical layout of trades and candles on Solana: part counts, granules, how a token read touches every part. |
| `04-architecture-overview.md` | yes | 11900 | authoritative | First-principles architecture for Robinhood: one fold writer, ClickHouse as the store, raw archive in Blob. |
| `04a-existing-robinhood-codebase-audit.md` | yes | 19902 | authoritative | Audit of the OLD Robinhood indexer (`evm-indexer`, `pulse_evm`) at robinhood d45e154138. BNB inherits this design only as far as the BNB branch was cut from `robinhood` at or after that commit; whether `origin/robinhood...origin/BNB` changed these files is a phase 1 check, not verified here. **[C18]** |
| `04b-usecase-validation-and-scope.md` | yes | 19964 | authoritative | Every product feature mapped to the data it needs; what is in scope and what is not. |
| `04c-data-ownership-and-lifecycle.md` | yes | 21242 | authoritative | Who owns each fact, the write path, restart, reorg and history load. Three details are out of date against the code: the insert token is `<table>:<start>-<end>:<fork epoch>` (not `<table>:<window start>:<fork epoch>`), `checkpoints` has no TTL (not 30 days) and `ingest_log` has no TTL (not 14 days). The repair procedure of section 6 is now implemented (`foldv3/correct.rs`, `run.rs`). **[C3]** |
| `04d-logical-data-model.md` | yes | 12147 | authoritative | Entities and their identities: token, pool, trade (block, log index), trader rule, prices, units, unknown vs zero. |
| `04e-query-access-patterns.md` | yes | 9644 | authoritative | Every read the product makes, with its filter, sort and cardinality. The input to the physical schema. |
| `04f-clickhouse-physical-schema.md` | yes | 96572 | authoritative | The design-time schema with the reason for every choice (24 tables, 6 views, generated 2026-11-24). It is NOT the current DDL: migrations 0002 to 0011 add dedup windows, `receipt_known`, version columns, raw v2 columns, `launch_time`, pool-liquidity columns, enrichment state and remove two TTLs. The DDL authority is `migrations/clickhouse-robinhood/0001..0011` on feat/hood-v3. The folder copy (96,572 bytes) and the repo copy (86,937 bytes) differ. **[C4]** |
| `04g-query-design-and-mapping.md` | yes | 50966 | authoritative | Every statement (B1, T1, TP1, C1, HO1, TT1...) with expected rows read, generated from queries.py on 2026-11-24. The running statements are in `read_v3.rs`, `foldv3/fold.rs`, `foldv3/enrich.rs`; FIX9 changed several (D2 narrow read, fetch_states keys first, fetch_ledgers, enrich discovery and backlog). **[C5]** |
| `04h-architecture-alternatives.md` | yes | 17000 | authoritative | Alternatives considered (more views, wallet copies, Postgres, separate stores) and why they were rejected. |
| `04i-capacity-and-performance-model.md` | yes | 15885 | authoritative | Size and speed model. ESTIMATES only; measured values replaced several (72.9 bytes per trade against 95 to 110 estimated; 47.5 GiB against 60 to 130 GB; 2.21 million tokens against 0.3 to 1 million). Use 04i for the formula, RESULTS.md and playbook section 13.5 for numbers. **[C13]** |
| `04j-design-decisions-and-open-questions.md` | yes | 21207 | authoritative | Design decisions with rationale, risks, tests and open questions as of 2026-11-24. Several are answered or happened since: R1 (view-target dedup) happened and was fixed; T12 to T14 were run for one curve; O4, O5 and O10 were decided in code (commit depth 8, raw selection widened, own migration directory). **[C14]** |
| `04k-product-decisions.md` | yes | 40691 | authoritative | Nine product decisions (eligibility, trader attribution, unknown states, cohorts) taken with Anand. |
| `05-ft1-test-results.md` | yes | 36035 | authoritative | Measured results on the test cluster: schema tests T1 to T11 (T5, T10, T13 not run when written), full-chain load, read benchmarks, and an appended section 'Rebuild from Blob on the corrected code (2026-11-25)'. Section numbers repeat (two sections 16). The index said 'T1-T8'. **[C6]** |
| `06-BRIEF-clickhouse-schema-engineering-playbook.md` | yes | 19736 | authoritative | The brief that asked for the playbook. |
| `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` | yes | 232272 | authoritative | Reusable ClickHouse rules, 21 sections, 2,897 lines, written 2026-11-24 BEFORE the v3 rebuild. Rules and measurements hold; code-state claims are stale (insert token format, 'no reorg repair', 'cohort detectors not built', 'v3/v4 liquidity not written', 'token_meta has no writer'). 'Not tested on ClickHouse 24.8' is still true. See ROBINHOOD_LESSONS.md section 4. **[C9]** |
| `FINAL-CHECKLIST.md` | yes | 5237 | authoritative | The final checklist used for the Robinhood rebuild and test (sections A to G). |
| `GOAL.md` | yes | 2573 | authoritative | The goal in Anand's words: one clean database from Blob history plus live data; scope limits. |
| `MASTER-TRACKER.md` | yes | 23825 | authoritative | The single sequential tracker. Last hand edit 2026-11-25 15:30. Stage 16 (raw data in ClickHouse, full rebuild from `robinhood_raw`) is open (16.7 to 16.11 unticked). Evidence files written later (evidence/rebuild-from-raw-2026-11-25/, 18:14 to 18:45) show the first raw-based rebuild attempt failing in the balances step (exit code 138) and a re-key of the raw tables; the tracker does not say so. **[C11]** |
| `MOTIVE.md` | yes | 4181 | authoritative | Why the program exists, in plain words. |
| `PROGRESS.md` | yes | 126722 | auto-generated | Auto-generated progress. Last written 2026-11-25 17:27 (45 done, 8 pending); the refresh loop is not running, so it is stale after that time. **[C10]** |
| `README.md` | yes | 14415 | reference (stale) (corrected) | Index of the Robinhood design folder. STALE: it stops at the 2026-11-24 state (phases 5 to 8 'Not started', 'orchestration: built and dry-tested, not started', findings 1 to 12). Use MASTER-TRACKER.md for the current state. **[C1]** |
| `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` | yes | 29845 | authoritative | End-to-end audit as of 2026-11-24 (old lane on `robinhood` d45e154138, first evm-fold on `feat/hood-fold` 86252d654c). The old-lane parts (sections 2 and 4) are what BNB inherits. Defects D1 to D13 are defects of that FIRST evm-fold, not of the old lane; they were fixed in feat/hood-v3 (T01, T07a, X01 to X04, FIX13), so read them as a list of what to test in BNB, not as current defects. **[C7]** |
| `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` | yes | 65012 | authoritative | Phased roadmap with task dependencies, gates and the dated state section. |
| `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md` | yes | 43898 | authoritative | Raw archive in Blob, Parquet layout, replay, recovery. Sections 5 to 7 (10,000-block segments, window-level export) are superseded by owner decision D1 (section 15: a daily job exports each finished 1,000,000-block folder after verification) and by D9 (2026-11-25: all raw data also kept in ClickHouse `robinhood_raw`). Sections 10 and 11 describe gaps and repairs that are now implemented. Section 16 is the live path. **[C8]** |
| `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md` | yes | 29689 | authoritative | Old table/query/writer to new table/statement, one row each. Template for your migration matrix. |
| `review/F03-historic-pool-naming.md` | yes | 25175 | authoritative | Why historic v4 pool names were wrong and the repair plan. Lesson: archive what you need to name pools. |
| `review/FIX7-unpriced-curve-trades.md` | yes | 3289 | authoritative | Root cause of 1% unpriced trades (quote tokens not in quote list) and the one-hop price fix. |
| `review/FIX8-relay-contracts.md` | yes | 8454 | authoritative | How relay contracts were found and classified so a router is never shown as the trader. |
| `review/FIX9-slow-queries.md` | yes | 9050 | authoritative | Before/after measurements of the 13 slow statements and why five were left as they are. |
| `review/Q01-statements-on-real-clickhouse.md` | yes | 44530 | authoritative | Every new statement run 900 times on real ClickHouse; sanity checks; 13 slow ones. |
| `review/REVIEW-2-after-fixes.md` | yes | 23155 | authoritative | Second independent review after the fixes. |
| `review/REVIEW-2026-11-24-merged-tasks.md` | yes | 47802 | authoritative | First independent review: findings F01-F37. Shows what implementation agents get wrong. |
| `review/REVIEW-3-final.md` | yes | 8867 | authoritative | Third review: R3-1 (high) window-end dedup token bug, R3-2, R3-3, limiter notes. R3-1 is fixed since (FIX13, PR 4989): `run.rs` has `half_written_window` and the harness has `a_half_written_window_folded_again_with_another_size_is_refused`. **[C16]** |
| `review/S01-realtime-architecture-solana-and-robinhood.md` | yes | 56222 | authoritative | How Solana publishes live (in-memory registry, no commit wait) and what the EVM live path must copy. |
| `review/TRIAGE-open-items.md` | yes | 94857 | authoritative | Triage of 809 notes into 103 items. Code checked at 6992036169, so X01 to X04, Q01, T06e and T11a results and FIX1 to FIX15 are not in it. **[C15]** |
| `orchestration/COMMON.md` | yes | 6844 | authoritative | Rules every build agent gets (scope, no production, push, PR target, status JSON). Copy and adapt. |
| `orchestration/README.md` | yes | 4601 | authoritative | How the orchestration works (run.py, briefs, status, worktrees, tmux). Numbers are stale: it says 23 tasks and 'no real agent session has been started'; plan.json now holds 38 tasks and fixes.json 15 more (53), of which 45 are done and 8 pending (state.json). **[C2]** |
| `orchestration/briefs/FIX1.md` | yes | 1314 | historical brief | FIX1: make the integration branch build and pass its tests |
| `orchestration/briefs/FIX10.md` | yes | 1848 | historical brief | FIX10: the daily export of finished folders from ClickHouse to Blob (decision D1) |
| `orchestration/briefs/FIX11.md` | yes | 1246 | historical brief | FIX11: third independent review of the final Robinhood v3 code |
| `orchestration/briefs/FIX12.md` | yes | 2223 | historical brief | FIX12: gap-fill preparation: archive download scripts and the hand-over plan |
| `orchestration/briefs/FIX13.md` | yes | 1514 | historical brief | FIX13: fix review 3 findings R3-1, R3-2, R3-3 |
| `orchestration/briefs/FIX14.md` | yes | 2498 | historical brief | FIX14: the backfill reads more than one archive prefix, with folders on any boundary |
| `orchestration/briefs/FIX15.md` | yes | 2209 | historical brief | FIX15: the backfill can read raw data from ClickHouse (`robinhood_raw`) instead of Blob |
| `orchestration/briefs/FIX2.md` | yes | 1314 | historical brief | FIX2: make the integration branch build and pass its tests |
| `orchestration/briefs/FIX3.md` | yes | 1314 | historical brief | FIX3: make the integration branch build and pass its tests |
| `orchestration/briefs/FIX4.md` | yes | 2678 | historical brief | FIX4: evm-fold must live within a 15 requests-a-second RPC limit (QuickNode) |
| `orchestration/briefs/FIX5.md` | yes | 2678 | historical brief | FIX5: evm-fold must live within a 15 requests-a-second RPC limit (QuickNode) |
| `orchestration/briefs/FIX6.md` | yes | 3319 | historical brief | FIX6: bring the Robinhood v3 docs and the test manifest up to date with the 2026-11-25 run |
| `orchestration/briefs/FIX7.md` | yes | 1826 | historical brief | FIX7: why about 1% of Pons curve trades have no dollar price, and fix it |
| `orchestration/briefs/FIX8.md` | yes | 2026 | historical brief | FIX8: classify the unknown relay contracts on curve trades |
| `orchestration/briefs/FIX9.md` | yes | 2134 | historical brief | FIX9: fix the 13 slow statements from Q01 |
| `orchestration/briefs/Q01.md` | yes | 4712 | historical brief | Q01: Run every new-schema statement on the real test ClickHouse |
| `orchestration/briefs/R01.md` | yes | 3557 | historical brief | R01: F01: Flap launch registered as a plain v2 pool token |
| `orchestration/briefs/R02.md` | yes | 3237 | historical brief | R02: F04/F05: metadata worker terminal-state handling |
| `orchestration/briefs/R03.md` | yes | 3372 | historical brief | R03: F07/F08: make the ClickHouse tests prove what they claim |
| `orchestration/briefs/R04.md` | yes | 2611 | historical brief | R04: F02: the real ClickHouse job must gate; why did all runs fail |
| `orchestration/briefs/R05.md` | yes | 3226 | historical brief | R05: F03: investigate historic pool naming (report only) |
| `orchestration/briefs/RV2.md` | yes | 2958 | historical brief | RV2: Fresh independent test report after the fixes |
| `orchestration/briefs/S01.md` | yes | 4654 | historical brief | S01: Study: real-time data in the Solana indexer and the existing Robinhood indexer |
| `orchestration/briefs/T01.md` | yes | 5615 | historical brief | T01: Indexer correctness fixes |
| `orchestration/briefs/T02.md` | yes | 3666 | historical brief | T02: Integration test harness, metrics, version constants |
| `orchestration/briefs/T03.md` | yes | 2846 | historical brief | T03: Raw capture version 2 |
| `orchestration/briefs/T04.md` | yes | 3735 | historical brief | T04: Archive export job and version 2 reader |
| `orchestration/briefs/T05a.md` | yes | 1777 | historical brief | T05a: Quote assets seed |
| `orchestration/briefs/T05b.md` | yes | 2875 | historical brief | T05b: Token metadata enrichment worker and image upload |
| `orchestration/briefs/T06a.md` | yes | 2750 | historical brief | T06a: Pool naming, one trader rule, graduation market, v4 price |
| `orchestration/briefs/T06b.md` | yes | 2029 | historical brief | T06b: Cohort detectors |
| `orchestration/briefs/T06c.md` | yes | 1512 | historical brief | T06c: Launch decoders for the remaining launchpads |
| `orchestration/briefs/T06d.md` | yes | 1984 | historical brief | T06d: Liquidity for v2, then v3 and v4 |
| `orchestration/briefs/T06e.md` | yes | 1369 | historical brief | T06e: Find where the 53,729 unplaced curve trades belong |
| `orchestration/briefs/T07a.md` | yes | 3150 | historical brief | T07a: Writer lease, reorganisation repair, scoped corrections |
| `orchestration/briefs/T07b.md` | yes | 1348 | historical brief | T07b: Second-database rebuild and switch; backfill guards |
| `orchestration/briefs/T08.md` | yes | 2586 | historical brief | T08: Schema and statement additions |
| `orchestration/briefs/T09a.md` | yes | 2178 | historical brief | T09a: API foundation: new reader, database setting, board, token row, header |
| `orchestration/briefs/T09b.md` | yes | 1284 | historical brief | T09b: API: tape, candles, marks, status |
| `orchestration/briefs/T09c.md` | yes | 1375 | historical brief | T09c: API: holders, top traders, dev tokens, search, open bundle, early buyers |
| `orchestration/briefs/T10.md` | yes | 1692 | historical brief | T10: Trading path: four statements on the new schema |
| `orchestration/briefs/T11a.md` | yes | 5544 | historical brief | T11a: Live push from the chain head, built from study S01 |
| `orchestration/briefs/T11b.md` | yes | 1486 | historical brief | T11b: Frontend: dollar chart, early buyers, unknown states |
| `orchestration/briefs/T11c.md` | yes | 1636 | historical brief | T11c: Frontend: trader pending on live trades, trader update frame |
| `orchestration/briefs/T11m.md` | yes | 2135 | historical brief | T11m: Measure the live path on the test cluster: latency, reliability, recovery |
| `orchestration/briefs/T12a.md` | yes | 1383 | historical brief | T12a: Reconciliation suite and recount sampler |
| `orchestration/briefs/T12b.md` | yes | 1219 | historical brief | T12b: Peak load test on the test cluster |
| `orchestration/briefs/T12c.md` | yes | 1123 | historical brief | T12c: Retire the old lane |
| `orchestration/briefs/TR1.md` | yes | 5935 | historical brief | TR1: Triage every open item; update the roadmap; nothing may be lost |
| `orchestration/briefs/X01.md` | yes | 3742 | historical brief | X01: Review findings in the fold core: F14, F15, F16, F18, F06, F23, F25, F22 |
| `orchestration/briefs/X02.md` | yes | 3650 | historical brief | X02: Review findings in schema, migrations and the test harness: F09, F19 leftovers, F20, F21, F26, F27, F28,  |
| `orchestration/briefs/X03.md` | yes | 3629 | historical brief | X03: Review findings in the enrichment worker and quote assets: F05 gap, F11, F30 (worker points), F31, F32 |
| `orchestration/briefs/X04.md` | yes | 3168 | historical brief | X04: Review findings in the trading path: F10, F13 |
| `wallet-tracker/00-summary-and-problem-register.md` | yes | 19822 | authoritative | Wallet tracker audit summary and problem register. |
| `wallet-tracker/01-architecture.md` | yes | 24166 | reference | Wallet tracker audit 01: the architecture, end to end |
| `wallet-tracker/02-schema-audit.md` | yes | 100027 | reference | Wallet tracker audit 02: complete schema audit |
| `wallet-tracker/03-sql-query-audit.md` | yes | 41269 | reference | Wallet tracker audit 03: complete SQL query audit |
| `wallet-tracker/04-repeated-processing-and-incremental-state.md` | yes | 24226 | reference | Wallet tracker audit 04: repeated processing, incremental state, and the guard reads |
| `wallet-tracker/05-raw-transaction-table.md` | yes | 16559 | reference | Wallet tracker audit 05: the 597 GiB raw transaction table |
| `wallet-tracker/06-read-floor.md` | yes | 11820 | reference | Wallet tracker audit 06: the 30-part, 60,000-row read floor |
| `wallet-tracker/07-concurrency-and-workers.md` | yes | 18166 | reference | Wallet tracker audit 07: concurrency and worker behaviour |
| `wallet-tracker/evidence/README.md` | yes | 5523 | reference | Wallet tracker audit: evidence |
| `wallet-tracker/evidence/architecture-and-workers-code-trace.md` | yes | 94164 | reference | Wallet Tracker: architecture and worker behaviour, traced from the code |
| `wallet-tracker/evidence/column-meaning-code-trace.md` | yes | 163926 | reference | Wallet tracker ClickHouse: column meaning traced from code |
| `wallet-tracker/evidence/explain_plans_representative.md` | yes | 11929 | reference | Execution plans of representative wallet tracker statements |
| `wallet-tracker/evidence/prometheus_counters.md` | yes | 4960 | reference | Wallet tracker counters from production Prometheus |
| `wallet-tracker/evidence/schema_tables_fragment.md` | yes | 79634 | reference | `wallet_tracker.raw_tx` |
| `wallet-tracker/evidence/sql_audit_sql_blocks.md` | yes | 11019 | reference | SELECT chain, wallet, height, signature, tx_index, block_time, source, norm_version, body FROM wallet_tracker.raw_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (h |
| `wallet-tracker/evidence/sql_audit_table.md` | yes | 13531 | reference | (no title) |
| `evidence/phase3/README.md` | yes | 4795 | reference | Phase 3 evidence |
| `evidence/phase3/boards-lab-flags-code-trace.md` | yes | 79472 | reference | Phase 3: boards, lab and flags: code trace |
| `evidence/phase3/data-ownership-code-trace.md` | yes | 72394 | reference | Phase 3: data ownership code trace (who writes each duplicated fact) |
| `evidence/phase3/family_root_cause_fragment.md` | yes | 13476 | reference | (no title) |
| `evidence/phase3/trades_resort_runbook_excerpt.md` | yes | 22676 | reference | 3.3 Timing model for prod (MODEL from §3.4) |
| `evidence/phase3/wallet-tracker-logic-and-correctness.md` | yes | 73988 | reference | Wallet tracker: why it reads what it reads, and what its correctness rules are (Phase 3) |
| `evidence/phase2/README.md` | yes | 2475 | reference | Phase 2 evidence |
| `evidence/phase2/code-query-inventory-pulse.md` | yes | 772273 | reference | Phase 2: ClickHouse query inventory for the `pulse` database (code side) |
| `evidence/phase2/code-query-inventory-wallet-tracker.md` | yes | 107359 | reference | Wallet tracker: code query inventory (Phase 2) |
| `evidence/phase2/october-research-recovered.md` | yes | 111191 | reference | October 2026 research, recovered for the Robinhood schema design |
| `evidence/rebuild-2026-11-25/RESULTS.md` | yes | 6788 | authoritative | Measured results of the clean rebuild from Blob (about 2 h 05 min) and of the live run. Not done, and stated so: 6 hour live reliability, latency against an independent observer, Redis-outage and socket-drop recovery. Section 9 announces the raw rebuild; its results are not in this file. **[C12]** |
| `evidence/phase1/README.md` | yes | 2349 | reference | Phase 1 evidence |
| `evidence/phase1/inventory_fragment.md` | yes | 13656 | reference | `pulse` (Solana market data) |
| `evidence/phase4/robinhood-api-and-product-audit.md` | yes | 110914 | reference | Robinhood Chain: API and product audit (phase 4) |
| `evidence/phase4/robinhood-chain-facts.md` | yes | 44894 | reference | Robinhood Chain (chain id 4663): data model and volumes |
| `evidence/phase4/robinhood-indexer-code-audit.md` | yes | 108858 | reference | Robinhood Chain EVM indexer: code audit (reference for requirements, not a spec) |
| `evidence/phase4/schema/04f_footer.md` | yes | 4973 | reference | 4. What was checked, and what was not |
| `evidence/phase6/evm-fold-code-audit.md` | yes | 68763 | reference | evm-fold code audit (read only) of the FIRST evm-fold (feat/hood-fold 86252d654c). Stale against feat/hood-v3; keep as the list of what to re-check. **[C17]** |
| `evidence/phase6/old-schema-dependency-and-query-audit.md` | yes | 114880 | reference | Phase 6: old-schema dependency and query migration audit (Robinhood Chain) |
| `evidence/phase6/raw-archive-provenance-and-infra.md` | yes | 53592 | reference | Robinhood Chain raw archive: provenance, contents, infra (read-only investigation, 2026-11-24) |
| `evidence/phase6/q01/README.md` | yes | 2084 | reference | Q01 raw outputs |
| `evidence/phase6/q01/report_tables.md` | yes | 17472 | reference | Read API (`crates/st-indexerd-evm/src/read_v3.rs`) |
| `docs/architecture/robinhood-v3/04-architecture-overview.md` | yes (repo) | 11900 | design doc in repo | Phase 4: first-principles database architecture for Robinhood Chain |
| `docs/architecture/robinhood-v3/04a-existing-robinhood-codebase-audit.md` | yes (repo) | 19902 | design doc in repo | Phase 4a: audit of the existing Robinhood indexer and backend |
| `docs/architecture/robinhood-v3/04b-usecase-validation-and-scope.md` | yes (repo) | 19964 | design doc in repo | Phase 4b: use-case validation and scope |
| `docs/architecture/robinhood-v3/04c-data-ownership-and-lifecycle.md` | yes (repo) | 21380 | design doc in repo | Phase 4c: data ownership and lifecycle |
| `docs/architecture/robinhood-v3/04d-logical-data-model.md` | yes (repo) | 12147 | design doc in repo | Phase 4d: logical data model |
| `docs/architecture/robinhood-v3/04e-query-access-patterns.md` | yes (repo) | 9644 | design doc in repo | Phase 4e: query access patterns |
| `docs/architecture/robinhood-v3/04f-clickhouse-physical-schema.md` | yes (repo) | 86937 | design doc in repo | Phase 4f: ClickHouse physical schema for Robinhood Chain |
| `docs/architecture/robinhood-v3/04g-query-design-and-mapping.md` | yes (repo) | 51433 | design doc in repo | Phase 4g: query design and mapping |
| `docs/architecture/robinhood-v3/04h-architecture-alternatives.md` | yes (repo) | 17000 | design doc in repo | Phase 4h: architecture alternatives |
| `docs/architecture/robinhood-v3/04i-capacity-and-performance-model.md` | yes (repo) | 15885 | design doc in repo | Phase 4i: capacity and performance model |
| `docs/architecture/robinhood-v3/04j-design-decisions-and-open-questions.md` | yes (repo) | 21207 | design doc in repo | Phase 4j: design decisions, risks and open questions |
| `docs/architecture/robinhood-v3/04k-product-decisions.md` | yes (repo) | 40691 | design doc in repo | Phase 4k: product decisions |
| `docs/architecture/robinhood-v3/05-ft1-test-results.md` | yes (repo) | 13031 | design doc in repo | Phase 5 (start): test results on ft-1 |
| `docs/architecture/robinhood-v3/06-evm-fold-milestone-1.md` | yes (repo) | 73295 | design doc in repo | Phase 6: evm-fold, milestone 1 |
| `docs/architecture/robinhood-v3/07-archive-replay.md` | yes (repo) | 16214 | design doc in repo | Phase 7: archive replay |
| `docs/architecture/robinhood-v3/08-parallel-backfill.md` | yes (repo) | 8452 | design doc in repo | Phase 8: parallel backfill |
| `docs/architecture/robinhood-v3/09-enrichment-worker.md` | yes (repo) | 26080 | design doc in repo | The enrichment worker (`ST_EVM_FOLD_MODE=enrich`) |
| `docs/architecture/robinhood-v3/10-api-reader.md` | yes (repo) | 28886 | design doc in repo | The read API on the new schema (T09a, T09b, T09c) |
| `docs/architecture/robinhood-v3/11-lease-reorg-corrections.md` | yes (repo) | 16827 | design doc in repo | Robinhood v3: one writer, reorganisation repair, scoped corrections (task T07a) |
| `docs/architecture/robinhood-v3/11-live-path.md` | yes (repo) | 33359 | design doc in repo | Robinhood v3: the live path (task T11a) |
| `docs/architecture/robinhood-v3/12-clickhouse-ci-gate.md` | yes (repo) | 12698 | design doc in repo | 12. The ClickHouse CI gate |
| `docs/architecture/robinhood-v3/13-gap-fill-plan.md` | yes (repo) | 14248 | design doc in repo | 13. Gap fill: new raw data after the v1 archive, and the hand-over to live |

### Non-Markdown references (PROMPT section 13, last table), checked

| Path | Exists | Note |
|---|---|---|
| `migrations/clickhouse-robinhood/0001_init.sql` to `0011_keep_ingest_log_and_token_meta_dedup.sql` (feat/hood-v3) | yes, 11 files | The real schema. Applied on every deploy by `k8s/testing/evm/migrate.sh`, so every statement must be repeatable (the `MODIFY TTL` then `REMOVE TTL` pair in 0002 and 0011 exists for that reason) |
| `evidence/phase4/queries/queries.py` | yes (35,698 bytes) | Source of 04g; partly behind the code (C5) |
| `evidence/rebuild-2026-11-25/bench_reads_state_pick.py`, `checks.txt`, `compare_pulse_evm.txt` | yes | The verification queries and the old-vs-new compare |
| `scripts/hood/*.sh` | yes, 15 files (14 shell scripts and `compare_backfill.sql`) | Parallel backfill (`backfill_parallel.sh`, `backfill_balances.sh`, `backfill_state_inputs.sh`, `backfill_finish.sh`), load (`load_archive_folder.sh`), replay, export (`export_folder.sh`, `export_daily.sh`), gap fill, `_common.sh`, `compare_backfill.sql` |
| `crates/st-indexerd-evm/src/foldv3/*.rs` | yes, 27 files (fold.rs 276 KB, enrich.rs 187 KB, live.rs 113 KB, run.rs 104 KB) | The fold |
| `orchestration/run.py` (607 lines), `build_briefs.py` (1,298), `progress.py` (74), `decisions.json` | yes | Automation |
| `k8s/testing/evm/evm-lane.yaml`, `evm-fold-backfill-job.yaml` (also `evm-fold-replay-job.yaml`, `hood-export-cronjob.yaml`, `migrate.sh`, `bootstrap.sh`) | yes | Deployment |
| `tools/hood-archive/hood_archive.py` (23,588 bytes) and its test (10,140 bytes) | yes | RPC-based downloader for the v1 Parquet layout, with the decision D2 content (every log, calldata) |

## 5. Defects

| ID | Item | Severity (high/med/low) | Evidence |
|---|---|---|---|
| RLX-1 | `README.md` of the Robinhood folder and `orchestration/README.md` describe a state that no longer exists; a reader who starts there is misled about what is built | med | C1, C2 |
| RLX-2 | `04c`, `04f`, `04g` and the playbook still show the old insert token and old TTLs; copying them into BNB would recreate the F15 and R3-1 class of bug | high | C3, C4, C5, C9 |
| RLX-3 | `PROGRESS.md` and `MASTER-TRACKER.md` do not record the failed raw-based rebuild of stage 16 | med | C10, C11 |
| RLX-4 | The schema generator `build_schema.py` lives outside git in a shared folder and is edited by parallel agents (review F36); the repo copies of 04f and the DDL lack migrations 0002, 0003, 0007, 0008 (F35) | med | review/REVIEW-2026-11-24-merged-tasks.md F35, F36 |
| RLX-5 | Folder files written after commit `8256fdf` (2026-11-25 18:03 IST) are not committed in `architect` | low | PROMPT section 12 and `git log` in `~/TrenchersAI/architect` |
