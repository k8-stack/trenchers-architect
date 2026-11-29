# Base master tracker

| Field | Value |
|---|---|
| Purpose | The single sequential record of the Base (chain 8453) data platform program |
| Summary | Phases 0 and 1 COMPLETE (84 open items). P01 (evm-fold merge) running; phase 2 measurement and phase 3 requirements running |
| Status | IN PROGRESS |
| Owner session | main orchestrator |
| Last updated | 2026-11-25 |
| Sources | PROMPT.md, audits/, open-items/ |
| Open questions | see "Decisions open for Anand" |
| Next actions | collect the four audit reports, write END_TO_END_AUDIT, fill OPEN_ITEMS, then plan phase 2 |

## Goal
Give Base the same treatment as Robinhood (`evm-fold`, own database `base`, raw archive, measured backfill, live push), from Base's own measured workload. Integration branch `feat/base-v3`. Nothing goes to production without Anand.

## Live block
<!-- LIVE:BEGIN -->
(progress.py not running yet; orchestration machinery not set up)
<!-- LIVE:END -->

## Stages
Legend: [x] done with evidence, [~] in progress, [ ] not started, [P] parked.

| # | Stage | State | Evidence |
|---|---|---|---|
| 0.1 | Folder structure, tracker, decisions files | [x] | this folder |
| 0.2 | Branch check: `feat/base-v3` exists, equal to `Base` (281b81d25a); `Base` lacks all 181 `feat/hood-v3` commits (no evm-fold) | [x] | `git rev-list --left-right --count` run 2026-11-25 |
| 0.3 | Infrastructure and Blob discovery | [x] | audits/INFRASTRUCTURE_AUDIT.md, ARCHIVE_AND_REPLAY_AUDIT.md part A, evidence/phase0/; block time MEASURED 0.2 s |
| 0.4 | Robinhood references | [x] | references/*.md (4 files); 32 of 138 summaries corrected; spot-checked fold.rs:942, adapters.rs:48 |
| 1.1 | Indexer and schema audit | [x] | audits/CURRENT_SCHEMA_AUDIT.md, INDEXER_CORRECTNESS_AUDIT.md; 34 defects; spot-checked config.rs:160, evm_indexer.rs:302, 0 dedup tokens |
| 1.2 | Query, API, trading, frontend audit | [x] | audits/QUERY_WORKLOAD_AUDIT.md, API_AND_FRONTEND_AUDIT.md; read.rs md5 equal to robinhood (verified) |
| 1.3 | END_TO_END_AUDIT synthesis | [x] | audits/END_TO_END_AUDIT.md (archive part B folds into design phase 6) |
| 1.4 | Every finding in open-items/OPEN_ITEMS.md | [x] | 84 items |
| 1.5 | Orchestration machinery | [x] | orchestration/; run.py running in tmux base-orch since 19:02; progress.py every 2 min |
| 5.0 | P01 merge feat/hood-v3 into feat/base-v3 | [x] | PR #5011 merged 19:28, merge a559dd2bbc, task CI 45625154535 green (verified), feat/base-v3 0 behind hood-v3; integration build GREEN at 5fc667a1a2 (run 45629084691, task CI + real ClickHouse job) |
| 5.1 | P02 chain-generic fold | [x] | PR #5015; integration build GREEN at 4002e1ef82 (run 45632981735, task CI + real ClickHouse) |
| 5.2 | P08 clickhouse-base schema + per-chain CI harness | [~] | PR #5019 merged 20:03; proven only by integration build |
| 5.3 | F01 frontend Base parity | [x] | PR #13615 + fix #13616 (orchestrator: misplaced imports, tab tests, checks trigger); Hood FE checks GREEN on base-v3-fe fix (run 45638257596) |
| 2 | Chain workload measurement | [x] | benchmarks/BASE_CHAIN_WORKLOAD.md, evidence/phase2/ (about 21,000 public RPC calls); 1.77M swaps/day, 3,068 pools/day, 0 reorgs in 959 head blocks |
| 3 | Requirements and decisions | [x] | design/REQUIREMENTS.md (28 reads, 32 R-rows); D3-1..D3-4 decided; R-09 waits for S-01 |
| 4 | Schema design | [x] | design/ 4 files; D4-1..D4-6; independent review review/REVIEW-1-design.md PASS WITH FIXES (24 findings, 0 critical; fixes TASKED into P19, P20, P23) |
| 9 | Independent code review 2 | [x] | review/REVIEW-2-code.md PASS WITH FIXES (10 findings, 0 critical); fixes TASKED R03, R04, R05 |
| 5 to 12 | See ROADMAP.md | [~] | |

## Decisions made
See DECISIONS.md (D0-1 to D0-3).

## Decisions open for Anand
None. Anand delegated all decisions (D0-4); orchestrator decides and records.

## Parked
| Item | Why | Resume when |
|---|---|---|
| Raw archive download (phase 6 download, R-09) | D3-5: another engineer is backfilling all Base data | Anand says the backfill is complete; then audit it and load into base_raw |

## Known and accepted
None.

## Rules
PROMPT.md section 2. Plus: BNB program (architect/bnb-schema-design) runs in parallel and shares hood-bf-vm and ft-1 ClickHouse; never touch its databases or downloads.

## Paused 2026-11-26 ~03:50 IST (Anand: stop for the night). Resume here
| Item | State |
|---|---|
| Code | All tasks P01-P28, F01, FIX1-FIX4, R01, R02 merged into feat/base-v3; integration build GREEN at f2f3734496 (task CI + real ClickHouse 36/36 on both schemas, run 45705973317) |
| Images | evm-indexer and evm-api tag 0529dc09e7ed2519fd922b430262be0f2656c68b (run 45709543611) |
| ft-1 | Database base created, migrations 0001-0011 applied (30 tables, 11 quote assets). Secrets base-fold-secrets (RPC https://base.drpc.org) and base-api-clickhouse. Manifest rendered at evidence/phase5/base-lane.ft-1.yaml and applied. base-fold, base-api, base-enrich SCALED TO 0 for the night |
| Last seen | mainnet.base.org refused eth_getLogs (429); switched to base.drpc.org (verified topic getLogs works, also 1rpc.io/base, blastapi, tenderly) and restarted; the result after the switch was NOT observed |
| Resume steps | 1) kubectl -n ft-1 scale deploy base-fold base-api --replicas=1 (check node memory first, D6-1 stop rule); 2) read base-fold logs: windows advancing, no 429; 3) section 8 data checks + RPC recount; 4) head lag, reorg watch 6 h (BR-07); 5) second independent code review |
| Orchestrator | run.py, progress.py, auto_images.sh stopped (tmux base-orch empty). Nothing queued |

## Resumed 2026-11-26 11:13 IST
| Item | State |
|---|---|
| Lane | base-fold and base-api running on ft-1 (node 73-75 percent memory, ClickHouse stable 12 h) |
| RPC | drpc refuses JSON-RPC batches; switched to base-mainnet.public.blastapi.io (batches + getLogs OK). Throughput 3 blocks/s vs 5 needed (D6-3) |
| Fold | windows commit; 1,080 blocks, 107,315 raw logs, 1 pool, 0 trades: cold start knows no older pool -> P29 pool seed |
| API | 14 routes probed (evidence/phase5/api-routes-2026-11-26.txt): unknown stays null; /base/board 502 (legacy reader) -> P30 |
| Running | P29 pool seed, P30 v3 board, independent code review 2 |

## Data checks on ft-1, 2026-11-26 15:10 IST (34,100 contiguous blocks 62,270,650..62,304,749)
Evidence: evidence/phase5/data-checks-2026-11-26.txt
| Check | Result |
|---|---|
| Trades stored = decoded (ingest_log) | PASS 2,969 = 2,969 |
| 0 duplicate (block, log_index) | PASS 0 |
| Bars and trader totals carry the trade count | PASS 2,969 = 2,969 = 2,969 |
| Token state = recount | FAIL 2 tokens (Clanker launch-tx ordering) -> R07 |
| Holders = positive balances minus exclusions | 156 of 158 PASS; 2 Clanker (same cause) -> R07 |
| Every launchpad token has a launch event | PASS 158 of 158 (doppler 72, flap 47, clanker 22, zora 13, o1 3, virtuals 1) |
| No zero or unknown trader | PASS 0 |
| No unknown USD stored as zero | PASS (2 unpriced, NULL) |
| Blocks contiguous, each once | PASS 34,100 = 34,100 = span |

## Phase 8/11 tests, 2026-11-26
| Test | Result | Evidence |
|---|---|---|
| Force-kill base-fold mid-window (grace 0), restart | PASS: blocks 53,260 = unique = span (contiguous), 0 duplicate blocks, trades 5,515 = logged, 0 duplicate trades; R06 path seen in log | evidence/phase8/restart-test.txt |
| Reorg watch 6 h on Base head (30 s, 5 min, 30 min rechecks) | first run INVALID (403, 0 blocks); RESTARTED 22:31 IST | evidence/phase8/reorg_watch.jsonl |
| Base-profile real ClickHouse gate (R08) | 1 restart defect found and fixed, 1 open -> R09 | status/R08.json |

## Base raw history load, 2026-11-27 (doc: Base Blob handoff, 2026-11-26 18:05 UTC + 2026-11-27 banner)
| Step | Result | Evidence |
|---|---|---|
| Capacity | clickhouse-base (altinity 25.3.8) in namespace base, node pool ft1chbase 1 x E32ps_v6 (32 vCPU, 256 GB), 2 TiB Premium SSD (D7-1, D7-2) | evidence/phase6/clickhouse-base.ns-base.yaml |
| Inventory | 33 passes, 1,990 state files, 5,151 jobs, 135 zero-row parts skipped, 0 range-guard violations; expected = doc exactly (2,138,008,392 logs, 692,030,603 tx, 243,971,488 blocks) | evidence/phase6/jobs.tsv, build_jobs.py |
| Excluded per doc | poolswaps (old), swapids, transfers_t5_g00..g23, lists/topup5.json (still downloading) | D7-3 |
| Load | 5,151/5,151 jobs, 3,074,010,483 rows, ledger rows = expected for every folder, ~23 min (00:42-01:05 IST), 48 parallel INSERTs at the end | base_raw.loaded |
| pass1 RPC check (doc open item 5) | 40/40 blocks identical (20 held + 20 random), block hashes match | evidence/phase6/pass1-rpc-check.json |
| Transfer seed ranges (doc 3.2, 8.6) | 520 (pass, chunk) groups, 0 rows outside [seed.to, next_block) | evidence/phase6/seed-range-check.txt |
| Duplicates | logs distinct keys 2,121,529,007 of 2,138,158,311 stored before full merge: cross-pass overlaps (doc 8.3) plus loader-restart copies (B-RAW-01); OPTIMIZE FINAL per partition RUNNING | evidence/phase6/verify-base-raw.txt |

## Live on Dwellir (ft-1 test lane, fixed image 78c91fbd), 2026-11-27 02:35 IST
| Measure | Result | Evidence |
|---|---|---|
| Dwellir limits | getLogs max 500 blocks/call; batch OK; archive OK; receipts with l1Fee; 200-call burst at 40 parallel = 24 req/s, 0 errors; WSS newHeads 31 in 6 s, no missed head | evidence/phase8/dwellir-test.txt |
| Catch-up and head | cold start 2,000 behind; caught up in about 6 min (about 6 blocks/s); at head 150 windows/5 min = 5 blocks/s; ready 1/1; 0 errors, 0 rate limits | live monitor |
| Live push latency (block time to frame arrival, includes kubectl hop, 1 s block-time granularity) | p50 477 ms, p90 852 ms, max 911 ms over 29 trades | evidence/phase8/live-latency.txt |
| Section 8 data checks on fixed image (10,370 live blocks 62,681,380..62,691,749, Dwellir) | ALL PASS: contiguous; trades 542 = decoded; 0 duplicates; bars and trader totals 542; token_state = recount (0 differ); holders 81/81; launch event 81/81; 0 contract-as-trader; 0 zero/unknown trader; 7 unpriced all NULL; 0 v4 venue unknown. No Flap trade in window (R11 proven by CI fixture only) | evidence/phase8/data-checks-fixed-image-2026-11-27.txt |

## Right-sized 2026-11-27 03:24 IST
| Item | Now | Cost (ESTIMATE) |
|---|---|---|
| clickhouse-base node | 1 x Standard_D2ps_v6 (2 vCPU, 8 GB), pool ft1chsmall | about $0.08/h |
| clickhouse-base disk | 512 GiB Premium SSD (P20), 386 GiB free | about $75/month |
| E32 pool ft1chbase and 2 TiB disk | deleted | 0 |
| Base lane (fold + api) on ft-1 | live on Dwellir on the existing ft1evm node | no extra node |
| Reorg watch (BR-07), 22:31-04:31 IST, public RPC, UA fixed | 24,227 head blocks recorded, 45,656 rechecks at 30 s / 5 min / 30 min, 0 replaced (about 22 percent of the ~108k blocks in 6 h, sampled). Live fold on Dwellir: reorg_log rows, blocks: 0	0	0 39570	62681380	62720949  | evidence/phase8/reorg_watch.jsonl |
| Live lane rolled to a371ae88 (R12 + R13, integ GREEN 059091f) at 04:47 IST | restart under load: blocks 42,980 = unique = span (62,681,380..62,724,359), 0 duplicate trades; at head, 0 errors | this file |
| History decode trials (3), 04:24-04:38 IST | about 40 s per 10,000-block window, node 19 percent CPU; bound by per-key ClickHouse lookups (not RPC, not caps). Same rows on every trial (deterministic). Fix TASKED R14; E8 scaled to 0 meanwhile | evidence/phase6/decode-trial-34M-*.log |
