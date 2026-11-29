# Robinhood new schema: master tracker

**The one file to read so nothing is forgotten.** Everything from start to finish, in order: what was done, what is running, what is next, what is parked, and every decision. Started 2026-11-23. Owner: Anand.

How it is kept current: section 1 is rewritten automatically every 2 minutes from the live state. The rest is updated by the master agent whenever a step finishes, a decision is made or something is parked. Last hand edit: 2026-11-25 15:30.

Marks: [x] done, [~] running or in progress, [ ] not started, [P] parked on purpose.

---

## 0. The goal

One clean Robinhood database on the testing cluster, built by the new indexer from the history already in Blob plus new live data, with the reads proven correct and live updates sent with no added delay.

Not the goal now: making it production ready, closing the gap to the chain head, perfecting pools and decoders.

---

## 1. Live status (automatic)

<!-- LIVE:START -->
Updated 2026-11-25 17:27.

Last fully green commit: `e323b7d64e`. A build is running: no.

| State | Tasks |
|---|---|
| done | T01, T02, T03, T05a, T05b, T06a, T06b, T06d, T07a, T08, T09a, T09b, T09c, T10, T11a, T11c, T11b, R01, R02, R03, R04, R05, RV2, Q01, S01, TR1, X01, X02, X03, X04, FIX1, FIX2, FIX3, FIX4, FIX5, FIX6, FIX7, FIX8, FIX9, FIX10, FIX11, FIX12, FIX13, FIX14, FIX15 |
| pending | T04, T06c, T06e, T07b, T11m, T12a, T12b, T12c |
<!-- LIVE:END -->

---

## 2. Everything done so far, in order

### Stage 1: learn from Solana (2026-11-23)
- [x] Audit of the Solana ClickHouse database (`01-solana-database-audit.md`)
- [x] Audit of the query workload: 41.3 TB read a day, 196 query families (`02-query-workload-analysis.md`)
- [x] Root causes and 15 opportunities (`03-*.md`)
- [x] Wallet tracker audit (`wallet-tracker/`)

### Stage 2: design the Robinhood schema (2026-11-23 to 24)
- [x] Audit of the existing Robinhood code
- [x] New design: 23 tables, 6 views (`04-*.md`)
- [x] Nine product decisions (`04k-product-decisions.md`)

### Stage 3: first test on the testing cluster (2026-11-24)
- [x] Schema tests; found and fixed the retry double-count in view targets
- [x] First version of the new indexer `evm-fold` (pull request 4895)
- [x] Whole chain loaded from Blob: 403.9 million trades, about 47.5 GiB
- [x] Reads under 100 ms on the busiest token (`05-ft1-test-results.md`)
- [x] Playbook of lessons (`CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md`)

### Stage 4: end-to-end audit and plan (2026-11-24)
- [x] Architecture audit: 13 defects in the new indexer, nothing reads the new schema
- [x] Migration matrix, raw archive design, roadmap (`ROBINHOOD_*.md`)
- [x] Automated build system: one new agent session per task (`orchestration/`)

### Stage 5: automated build (2026-11-24 to 25). All merged into `feat/hood-v3`
- [x] T01 indexer correctness fixes (PR 4930)
- [x] T05a quote assets seed (PR 4929)
- [x] T06a pool naming, trader rule, graduation market, v4 price (PR 4932)
- [x] T08 schema and query additions (PR 4933)
- [x] FIX1 one failing test, automatic (PR 4934)
- [x] T10 trading path on the new schema (PR 4935)
- [x] T06b cohort detectors (PR 4936)
- [x] T06d liquidity for v2, v3, v4 (PR 4938)
- [x] T05b token metadata worker and image upload (PR 4939)
- [x] T02 test harness against a real ClickHouse, metrics, versions (PR 4940)
- [x] T09a, T09b, T09c the read API on the new schema (PRs 4941, 4944, 4943)
- [x] T07a reorganisation repair, writer lease, corrections (PR 4945)
- [x] T03 raw capture: all logs, full calldata (PR 4951)
- [x] T11b frontend: dollar chart, early buyers, unknown states (fe PR 13495)

### Stage 6: independent review and fixes (2026-11-25)
- [x] Review 1: 1 critical, 4 high, 12 medium, 20 low. Verdict: not ready (`review/REVIEW-2026-11-24-merged-tasks.md`)
- [x] R01 Flap tokens registered wrongly, critical (PR 4946)
- [x] R02 metadata never marked permanently unknown after a temporary error (PR 4948)
- [x] R03 tests that detect real duplicate rows (PR 4950)
- [x] R04 the real-ClickHouse job is part of "green" (PR 4947)
- [x] R05 historic pool naming investigated, report only (`review/F03-historic-pool-naming.md`)
- [x] Review 2: blockers fixed, real-ClickHouse job 21 of 21 (`review/REVIEW-2-after-fixes.md`)
- [x] FIX2 one failing unit test (PR 4954)
- [x] Build fully green at 01:52 on 2026-11-25
- [x] S01 study of how Solana and the old Robinhood indexer send live data (`review/S01-*.md`)
- [x] TR1 triage: 809 notes merged into 103 items (`review/TRIAGE-open-items.md`)
- [x] Testing cluster started; ClickHouse and data intact
- [x] Indexer and API images built once (now out of date; rebuild after stage 7)

---

## 3. Running now

### Stage 7: fix every remaining review finding (started 01:52)
- [x] X01 indexer core: F14, F15, F16, F18, F06, F23, F25, F22
- [x] X02 schema, migrations, tests, metrics: F09, F20, F21, F26, F27, F28, F30, F37
- [x] X03 metadata worker and quote assets: F05 gap, F11, F30, F31, F32
- [x] X04 trading path: F10, F13

### Also running
- [x] T11a live push from the chain head, built from study S01 (PR 4958). Code only: not yet run or measured
- [x] Q01 every new query run on the real test database: 97 code sites, 900 runs, 0 failed; 420 sanity checks, 0 differences; all 8,292,024 old trades present. 13 queries slow, recorded (`review/Q01-statements-on-real-clickhouse.md`)
- [x] T11c frontend for the pending trader

---

## 4. What comes next, in order

Do not skip a step. Each one needs the one before it.

### Stage 8: get ready to rebuild
- [x] 8.1 X01 to X04 merged (PRs 4961, 4962, 4963, 4960), FIX3 merged (4967). Branch tip `25aa73682c`
- [x] 8.2 Q01 report read: no query fails. The 13 slow ones are recorded, not fixed now
- [x] 8.3 Build GREEN at `d45c91b86b` (03:52) after automatic FIX4 (clippy, PR 4969). Earlier note: SKIPPED as a gate on Anand's word ("just merge everything ... skip things"). Last fully green commit `31356c8478`; X01 and X03 merged after it without a final ClickHouse check
- [x] 8.4 Image `b3391735b9f8` green 03:00 (used for the whole backfill). Build the indexer and API images from that commit (automatic: `orchestration/auto_images.sh` starts it when 8.1 and 8.3 hold)

### Stage 9: rebuild the database (testing cluster)
- [x] 9.1 03:00 node pool `ft1evmxl` (1 x D16ps_v6) up; quota 48 CPU / 120Gi; ClickHouse 12 CPU / 48Gi, server memory 44 GB; small node cordoned. Add the 16 vCPU node; raise ClickHouse limits
- [x] 9.2 03:03 done, 8 databases dropped, 243 GiB free, `pulse_evm` intact (8,309,413 trades). Delete the stale new-schema databases: `robinhood`, `robinhood_seq`, `robinhood_live1`, `robinhood_run1`, `rh_trial`, `rh_par`, `rh_bench`, `rh_test`. **Never `pulse_evm`**
- [x] 9.3 03:05 migrations 0001 to 0011 applied from `25aa73682c`, no errors: 24 tables, 6 views
- [x] 9.4 58 rows in `quote_assets` (migration 0005)
- [x] 9.5 Balances 121/121 folders in 11 min; registry, prices, trades 1 h 22 min with 6 workers; 403,897,664 trades stored = decoded. Logs `evidence/rebuild-2026-11-25/`. Backfill from the Blob archive (blocks 0 to 120,626,215). No new download
- [x] 9.6 16 min: state inputs 121/121, 8 state jobs ok, 2,213,827 tokens; checkpoint block 120,626,215 hash a6beeedb...ae94. Build token state; write the hand-over checkpoint with the real block hash
- [x] 9.7 12 min (734 s). Merge closed months to one part
- [x] 9.8 ClickHouse back on the small node, limits and quota restored, `ft1evmxl` delete requested. Remove the 16 vCPU node; restore ClickHouse limits

### Stage 10: check the rebuilt data
- [x] 10.1 Duplicate trade keys: 0 (checked in 10M-block slices). Every block present once
- [x] 10.2 403,897,664 = 403,897,664. Trades stored equal trades decoded
- [x] 10.3 403,897,664 in candles_1m, candles_1h, token_trader_stats. Bars and trader totals carry the same trade count as `trades`
- [x] 10.4 1,801,687 of 1,801,687 on trades, buys, USD volume, last block. Token state equals a recount for every traded token
- [x] 10.5 300 sampled: every difference is 1 or 2 = the excluded curve/pool contracts (designed). Holder counts match balances on a sample
- [x] 10.6 398,470 Flap tokens, 0 without a launch event. Flap tokens registered as Flap, with a launch event
- [x] 10.7 0 trades. No known router appears as trader
- [x] 10.8 Liquidity: no row with known=0 carries a value. v4 10,585 all 'not known' (as designed until next swap). Cohort known flags 0 for all historic tokens (designed: historic cohorts unknown). Cohorts and liquidity filled where known; "unknown" where not; never zero
- [ ] 10.9 Unplaced events counted and recorded

### Stage 11: start the new indexer live
- [x] 11.1 Started at 120,626,216, parent hash ok. Start from the hand-over checkpoint; no halt
- [x] 11.2 204 blocks after hand-over, 204 unique, contiguous; 0 duplicate trade keys around it. No gap and no duplicate across the hand-over
- [~] 11.3 FIX5 merged (rate limiter, PR into feat/hood-v3), image `0703426fc9c2`. QuickNode HTTP then refused 20-block all-log windows (413 Payload Too Large), so fold HTTP is back on the public RPC capped at `ST_EVM_RPC_MAX_RPS=5`: commits steadily, about 20 blocks a minute (throttled). Live socket on QuickNode. Running since 06:00 IST. It writes every table correctly for several hours
- [x] 11.4 06:03 force-killed: resumed at next window, in-doubt window handled, 0 duplicate trades, 364/364 blocks contiguous (`restart_test.txt`). Restart test: kill it; it resumes with no duplicate rows
- [~] 11.5 evm-enrich running 05:21, public RPC 2 rps, ~64 tokens/min, board first. Image mirror OFF on purpose (its target is the production image store). Metadata worker fills names and decimals for active tokens

### Stage 12: reads and API
- [x] 12.1 Small node: all reads 4 to 30 ms except busiest token TT1 108 ms, K5 298 ms. HO1/M1 fail only in the bench script (unfilled placeholders); API serves them. `bench_reads_rebuilt_small_node.tsv`. Re-run every query on the rebuilt database, with timings
- [x] 12.2 evm-api on image b3391735 with all 13 routes on `robinhood`; `evm-api-old` copy on `pulse_evm` for comparison. Deploy the new API reading the new database
- [~] 12.3 6 tokens x 12 routes + pulse + search: all 200 except candles 503 (decimals not filled yet, waits for 11.5) and funding 502 (external Alchemy 429, same on old API). `evidence/rebuild-2026-11-25/api/routes.tsv`. Check each screen's data: board, header, tape, chart, holders, top traders, search, dev tokens
- [x] 12.4 All 8,292,024 pulse_evm trade keys present; side 100% equal; token amounts 100% equal; Pons quote differs in 3,859,558 = old + fee + tax in every case (new stores gross, by design); trader 87% equal (new trader rule, by design). `compare_pulse_evm.txt`. Compare with the old API where it overlaps `pulse_evm`
- [ ] 12.5 Trading-path reads correct on a sample of tokens

### Stage 13: live updates
- [x] 13.1 T11a merged
- [ ] 13.2 T11c frontend shows a trade with a pending trader, then fills it in
- [~] 13.3 ws-server started 06:20 on the evm node, forwarding the channel. Indexer live path ON + Redis (moved onto the evm node) running since 06:00 IST; old evm-indexer off (one publisher). WebSocket server NOT started (needs the app and data node pools); Redis is the measured end. Run indexer, Redis and the WebSocket server on the test cluster
- [~] 13.4 First 3 min: socket to queue mean 0.04 ms, socket to Redis ack mean 0.26 ms, 2,894 frames, 0 dropped; trader lookups 501 ok / 60 not found / 0 failed. 6 h record in `evidence/rebuild-2026-11-25/live6h/`. Measure latency: log received to published; published to client; trader resolve time
- [~] 13.5 STOPPED 06:50: QuickNode 'daily request limit reached' (my independent observer used a second subscription and the plan's allowance). Live path OFF so the fold does not restart in a loop. `live6h/qn_watch.sh` (tmux hood-qnwatch) checks every 30 min, then turns live on and runs the 6 h collector. Collector `live6h/collect.sh` (tmux hood-live6h) every 10 min until ~12:10 IST. QuickNode log stream reliability over 6 hours
- [~] 13.6 Indexer restart: done (11.4). Socket drop and Redis outage: waiting for QuickNode. Recovery after a socket reconnect and an indexer restart

### Stage 15: work that needs no paid RPC (started 2026-11-25 12:28)
- [x] FIX6 docs and test manifest brought up to date with the 11-25 run
- [x] FIX7 (PR 4986: one-hop price via the quote token's own USD price; 228,368 trades) unpriced curve trades (about 1%): cause and fix
- [x] FIX8 (PR 4988: 12 relays added, 7 bot contracts kept) unknown relay contracts on curve trades: classify, router list
- [x] FIX9 (PR 4991: 5 faster, 2 already fine, 5 left with reasons) the 13 slow statements from Q01
- [x] FIX10 (PR 4987, not run against Blob) daily ClickHouse to Blob export (decision D1), not run against Blob
- [x] FIX11 (review/REVIEW-3-final.md: 1 high, 2 medium; fixed by FIX13 PR 4989) third independent review (read only)
- [x] FIX12 (PR 4990: tools/hood-archive + doc 13 + gapfill_prepare.sh; 8 Parquet tests not yet run, need pyarrow) gap-fill prep: archive download tool + hand-over plan
- [ ] Decisions owed by Anand: historic v3/v4 liquidity (5), historic cohorts (6), F03 pool-name repair (7), protect the Blob archive (11)
- [ ] Waits for paid RPC + socket: live push 6 h test, frames vs rows, metadata speed, gap fill

### Stage 16: raw data in ClickHouse, full rebuild with the tail (started 2026-11-25 15:00)
- [x] 16.1 Tail downloaded by Anand's session: `hood-backfill/v1-tail/`, blocks 120,626,216 to 122,923,203; 2,296,987 blocks, 18,614,979 txs, 22,191,022 logs; hash check complete; 30/30 blocks match RPC. Folders are NOT on million boundaries
- [x] 16.2 FIX14 (PR 4995): backfill reads several archive prefixes (`HOOD_ARCHIVES="v1 v1-tail"`), folders on any boundary
- [x] 16.3 ClickHouse disk 256 to 512 GiB; ClickHouse on the 16 vCPU node (12 CPU / 48 GiB, server memory 44 GB); live fold paused
- [x] 16.4 372/372 folders, counts equal the manifests (204 GiB). Then re-keyed to `block_number` with 1M partitions (the first key was unusable by the rebuild: 7x over-read). Load all raw data into `robinhood_raw` (372 folders, 6 at a time, each checked against its manifest). Expected 122,923,203 blocks, 1,247,166,691 txs, 2,783,440,941 logs, about 170 to 190 GiB. Log: `evidence/raw-load-2026-11-25/`
- [x] 16.5 FIX15 (PR 4996): backfill can read `robinhood_raw` (`HOOD_RAW_SOURCE=clickhouse`) instead of Blob
- [x] 16.6 Image `8fd48adc44c7`. New image with FIX14 + FIX15 (building)
- [x] 16.7 Done 20:23 IST on a 32 vCPU node, disk upgraded Standard SSD 100 MB/s -> Premium P50 250 MB/s. Trades phase 36 min (was 82). One disk-full stop (old copy left after swap) and one script bug (non-executable helper), both fixed. Full rebuild of `robinhood` from `robinhood_raw`, history gets FIX7 prices and FIX8 relays. Time it against 2 h from Blob
- [x] 16.8 State vs recount 1,808,199/1,808,199; bars = trader totals = trades = 406,124,107; 0 duplicates; 400,115 Flap tokens, 0 without launch; 0 router traders; 0 unknown-but-nonzero liquidity; curve priced 99.97% (was 99.3%, FIX7). Data checks as stage 10
- [x] 16.9 Started exactly at 122,923,203, no halt; contiguous, 0 duplicates. Live from block 122,923,203
- [x] 16.10 ClickHouse back on the 4 vCPU node, limits and quota restored, pools ft1evm32 and ft1evmxl delete requested. Disk stays 512 GiB Premium P50 (lower the tier after 12 h). Remove the 16 vCPU node; restore limits (disk stays 512 GiB while robinhood_raw exists)
- [~] 16.12 FIX16: materialized view copies live raw rows into `robinhood_raw` in the archive format, plus calldata (decision D11)
- [ ] 16.11 Later, Anand's call: move all raw data to Blob once decoders are proven (D11); only then drop `robinhood_raw`

### Stage 17: finish everything (started 2026-11-26 06:18 IST; paid RPC + socket available)
Wave 1 (parallel sessions):
- [~] Z01 launch decoders for remaining launchpads + historic pool naming (T06c, N-01, F03)
- [~] Z02 unplaced curve trades: investigation (T06e)
- [~] Z03 phase C builds historic cohorts and v3/v4 liquidity (N-09, decision D12)
- [~] Z04 reconciliation suite and recount sampler (T12a)
- [~] Z06 metadata worker round 2 (N-05)
- [~] Z07 read API + trading path round 2 (N-06, N-07, 12.5)
- [~] Z08 metrics and alert rules (N-14)
- [~] Z11 frontend round 2 (N-12)
Wave 2 (start automatically on their dependencies):
- [ ] Z05 indexer correctness round 2 (N-02, N-03, N-04) after Z01, Z03
- [ ] Z02b fix unplaced curve trades after Z02, Z01
- [ ] Z10 missing harness tests (N-10) after Z05
- [ ] Z12 retire the old lane from the test setup (T12c) after Z05
Master (ops):
- [~] T11m live push on the paid socket: 6 h metrics `evidence/live-paid-2026-11-26/` (start 00:49 IST: 23 blocks behind, 796,359 frames, 0 dropped, 0 reconnects, 0 gaps, 0 HTTP 429)
- [ ] T11m recovery tests: indexer restart, Redis outage 1 min, ClickHouse outage 1 min, socket drop
- [ ] Wave 3: image from the merged tip, rebuild from robinhood_raw, reconcile suite (Z04), load test (T12b), review 4 (N-18), docs + runbook (N-11, N-19)
- [x] FE1 frontend preview on Vercel against the new backend (Anand confirmed Privy and data 2026-11-26)

### Stage 18: complete what is left (started 2026-11-28 21:01 IST)
Parallel sessions:
- [x] W1 review 4: 13 findings (2 high), report review/REVIEW-4.md; fixed by W6, W7, W8. W1 independent review 4 of everything since review 3 (N-18)
- [x] W2 (PR 5234) load test harness (T12b)
- [x] W4 (PR 5237, 9 tests) remaining harness tests + test-only back-off knob (Z10 leftovers)
- [x] W5 (PR 5236) rebuild the open rate minute at restart (N-02 leftover)
- [x] W6 (PR 5235) rebuild covers the live range in robinhood_raw without a manifest (blocks the rebuild)
- [x] W3 (PR 5242) docs in line with code + rollout runbook (N-11, N-19), after W6
Master (after W6 and a green build):
- [x] Image 88b9aac (after Cargo.lock fix PR 5243). Rebuild 2026-11-29 from robinhood_raw incl. live range: 128 folders, blocks 0-125,206,299, 408,660,584 trades stored = decoded; state = recount 1,816,676/1,816,676; unknown launchpad 83,114 -> 66,680; historic cohorts filled; checkpoint 125,206,299. Finding: 558,335 v3/v4 tokens with reserves but liquidity_known=0 -> W9
- [~] Reconcile full ran (snapshot bug -> W9); route sweep 55/63 200, 8 x 404 = dev-tokens/funding without creator (correct); /board and candles now 200; enrich with Multicall3 about 5,000 tokens/min (was about 200)
- [x] Load tests: 0 errors up to 200 users, 388 req/s, every route p99 under about 130 ms (LOADTEST-2.md)
- [x] W9 (PR 5248) + W11 (PR 5254) liquidity: unknown never carries a value (558,335 -> 0); reconcile snapshot fixed. W10 (PR 5251) holders/open/top-traders 1.5 s -> p99 about 125 ms
- [x] Final report: FINAL_REPORT.md. Final reconcile sample: 12 of 12 PASS. Big nodes deleted, ClickHouse back on the 4 vCPU node, image ff6825071f62
- [ ] Live push 6 h + recovery tests: needs ST_EVM_FOLD_LIVE=1 (Anand switched it off 11-27; ask before turning on)

### Stage 14: write up
- [x] 14.1 `evidence/rebuild-2026-11-25/RESULTS.md` (to be extended with the 6 h run). Results document with every measured number
- [x] 14.2 RESULTS.md section 5. What failed and what was fixed
- [x] 14.3 RESULTS.md section 6. What is still unproven

**When stages 8 to 14 are done, the goal is met.**

---

## 5. Parked on purpose

Not forgotten. Not worked until Anand asks. Each stays in the plan.

### Parked tasks
- [P] T04 export new raw data to Blob daily. Production concern
- [P] T07b rebuild into a second database and switch. Needs T04
- [P] T06c launch decoders for other launchpads (Doppler, Long.xyz and more)
- [P] T06e find where the 53,729 unplaced curve trades belong (0.16% of curve events)
- [P] T12a acceptance suite and recount sampler
- [P] T12b peak load test
- [P] T12c retire the old indexer, old tables, old migrations

### Parked findings
- [P] F03 historic pool names. Old pool tokens loaded from Blob get a wrong launchpad label (Pools Instant shows as `uniswap`, Long.xyz as `doppler`). Report with recovery options: `review/F03-historic-pool-naming.md`. Accepted for the test rebuild
- [P] F02 second half: make the real-ClickHouse job a required check in GitHub's branch settings. The master enforces it meanwhile

### Parked work that triage proposed (19 groups; see `review/TRIAGE-open-items.md`)
- [P] N-01 history pool naming fix in the backfill
- [P] N-02 a retried window writes exactly the same rows (partly covered by X01)
- [P] N-03 indexer correctness, round 2 (partly covered by X01)
- [P] N-04 versions and log hygiene (partly covered by X01, X02)
- [P] N-05 metadata worker, round 2 (partly covered by X03)
- [P] N-06 read API, round 2
- [P] N-07 trading path, round 2 (partly covered by X04)
- [P] N-08 old against new data comparison (this is step 12.4)
- [P] N-09 backfill builds cohorts and v3, v4 liquidity
- [P] N-10 harness tests the agents listed as missing
- [P] N-11 bring documents and the schema generator in line with the code
- [P] N-12 frontend, round 2
- [P] N-14 metrics and alert rules
- [P] N-15 read-only chain measurements
- [P] N-16 full-size checks on the test cluster
- [P] N-18 independent review 3 of code no review has read (T03, T07a, T09b, T09c, T11a, X01 to X04)
- [P] N-19 rollout runbook

**Checked 2026-11-25 (code read):** the fast backfill does not judge cohorts for history and cannot rebuild the in-range liquidity of a v3 or v4 pool. After the rebuild, historic tokens show cohorts as "unknown" and such pools as "not tracked" until their next swap. Tokens launched while the live indexer runs are judged normally. Accepted for the test; N-09 stays parked.

### Parked for production
- [P] Paid RPC provider
- [P] Production ClickHouse server and version (all tests ran on 25.3.8; production is 24.8)
- [P] Protecting the Blob archive: no soft delete, no lock, and its download tool is in no repo
- [P] Closing the gap between the archive's end (22 November) and the chain head
- [P] Monthly merge job, alerts, runbooks
- [P] Fixes tracker entries and Linear issues for the agent pull requests

---

## 6. Decisions

### Made
| When | Decision | Answer |
|---|---|---|
| 11-24 | D2 what to archive | Everything: all logs, full calldata, transaction and block metadata. Historic recovery is a separate workstream |
| 11-25 | D1 when raw data goes to Blob | ClickHouse first; a daily job exports each finished 1,000,000-block folder, verifies it, then the ClickHouse copy may be dropped |
| 11-25 | D3 RPC in testing | Free public RPC plus the QuickNode WebSocket. Paid RPC later, for production |
| 11-25 | D8 live updates | No added delay, not even milliseconds, like the Solana registry |
| 11-25 | L1 | QuickNode WebSocket carries the trade log stream in testing. Verify it is reliable |
| 11-25 | L2 | Publish a trade at once with the trader "pending"; fetch the transaction in the background; send an update. Never show a router |
| 11-25 | L3 | Card rate limit 0. No intentional delay or batching |
| 11-25 | L4 | Holders and cohorts pushed after the ClickHouse commit. No second holder ledger |
| 11-25 | Test database | Keep data for now; rebuild from Blob after fixes; never delete `pulse_evm` |
| 11-25 | Scope | Keep to the goal. Do not perfect the indexer. Park production items |
| 11-25 | Gap to chain head | Not our concern in testing |
| 11-25 | Fix all findings first | Fix every fixable review finding before the rebuild |
| 11-25 night | Overnight authority | Anand (03:15): "keep working ... if any decision needed you take all the command". Decisions below made by the master under that |
| 11-25 05:00 | Fold HTTP RPC | Moved from the public RPC (429 on nearly every call) to the QuickNode HTTP endpoint already in `evm-fold-secrets` (D3 allows QuickNode in testing). Needs FIX5 because QuickNode caps 15 req/s |
| 11-25 05:15 | FIX5 | Rate limiter `ST_EVM_RPC_MAX_RPS` + batch size `ST_EVM_FOLD_RPC_BATCH`, defaults unchanged; "request limit reached" treated as throttling |
| 11-25 05:20 | Metadata worker images | Image mirror OFF: the manifest points it at the production image store (`trenchersimg`). Tokens keep their source image URL |
| 11-25 15:00 | D9 raw data in ClickHouse | Keep all raw data in `robinhood_raw` on the testing ClickHouse so rebuilds need no Blob read; Blob stays the permanent copy; drop only when Anand says decoding is reliable |
| 11-25 22:00 | D11 all raw data in ClickHouse | Keep history AND live raw data in `robinhood_raw` until the decoders are proven. Cancelled: D1 daily export, trimming after 1 day or N blocks, FIX10 export. Later: move everything to Blob once. A view copies live raw rows into `robinhood_raw` (FIX16) |
| 11-25 15:00 | D10 full rebuild | Rebuild the whole database from v1 + v1-tail so history gets FIX7 and FIX8 |
| 11-25 05:20 | Old-API comparison | A second Deployment `evm-api-old` (same image, no new-schema routes) runs beside `evm-api` for side-by-side checks |
| 11-25 04:50 | Holder check | Accepted: all 300 sampled tokens differ from raw positive balances by exactly 1 or 2, the excluded curve and pool contracts |

### Open, needed for the goal
| Question | Needed at |
|---|---|
| Approval to run indexer, Redis and WebSocket server on the test cluster to measure the live path. Taken as given by "complete everything" on 11-25; confirm if not | Stage 13 |
| Is the QuickNode WebSocket URL still valid | ANSWERED 05:00: yes, head socket streams headers with 0 reconnects |
| Accept empty cohorts and pool liquidity for history (see N-09) | Taken as accepted by the master overnight: they show as 'not known', never zero (check 10.8) |

### Open, parked with production
| Id | Question |
|---|---|
| D4 | Where the archive lives, who owns it, who runs the download tool |
| D5 | Which ClickHouse server and version in production |
| D6 | Lifetime distinct traders and "unknown" reason codes: still wanted? |
| D7 | Which launchpads get launch decoders first |
| F03 | How to repair historic pool names |
| DN-12 | For a v3 or v4 pool, what "liquidity" means |
| DN-13 | How stale a token's state may be before a trade is refused |
| DN-14 | How a token or pool is delisted |
| DN-15 | Cohort rules: keep the old thresholds on a chain with 0.1-second blocks? |
| DN-18 | Turn on the required check in GitHub |
| DN-19 | Fixes tracker and Linear for agent pull requests |
| DN-20 | Product sign-off on numbers whose meaning changes (lifetime counters, trader, dollar values) |
| DN-21 | Paid RPC provider for production |
| DN-23 | How `feat/hood-v3` and `hood-v3-fe` get promoted, and who reviews |
| | Approvals: load test, retiring the old code |

---

## 7. Known and accepted for the test

- Some old pool tokens carry a wrong launchpad label (F03).
- The indexer will run behind the chain head on the free RPC.
- Receipt fields are stored as unknown, because receipts are off on the free RPC.
- Token metadata fills slowly.
- Historic tokens have cohorts "unknown"; v3 and v4 pool liquidity reads "not tracked" until the pool's next swap.
- 13 queries are slow on some tokens (over 100 ms or a whole-table read). They work.
- No third independent review of the four fix tasks; they must pass the real-ClickHouse check, and stage 10 checks the data.
- All tests run on ClickHouse 25.3.8.
- No agent's code has been read by a human. Checks so far: the GitHub build, the real-ClickHouse tests, and two independent agent reviews.

---

## 8. Rules that always apply

- Testing cluster only. Never production. Never unrelated Azure resources.
- Never delete `pulse_evm`.
- Nothing merges into `robinhood`, `dev` or `main`. Only into `feat/hood-v3` and `hood-v3-fe`.
- A build is green only when the ordinary build and the real-ClickHouse job both pass on the same commit.
- No number is reported unless measured, or labelled an estimate.
- Unknown is never shown as zero.

---

## 9. Where everything is

| What | Where |
|---|---|
| This tracker | `MASTER-TRACKER.md` |
| The goal | `GOAL.md` |
| Remaining checklist with pass conditions | `FINAL-CHECKLIST.md` |
| Live task table and every open note | `PROGRESS.md` |
| Reviews, study, triage, reports | `review/` |
| Decisions in full | `orchestration/decisions.json` |
| Task briefs | `orchestration/briefs/` |
| Master log | `orchestration/logs/master.log` |
| Code | `solana-terminal` branch `feat/hood-v3`; frontend branch `hood-v3-fe` |
