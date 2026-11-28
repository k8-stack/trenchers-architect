# BNB build: live progress

Generated 2026-11-27 10:41 by `orchestration/progress.py` from the live state. Do not edit by hand.

## Summary

| State | Tasks |
|---|---|
| done | 62 |

Last green integration build (build AND real-ClickHouse job): `be2a219b76`. Build in progress: False.

## Every task

| Task | Phase | Title | State | Tries | Pull request | Waits for |
|---|---|---|---|---|---|---|
| B01 | 5 | Bring evm-fold into feat/bnb-v3 and make chain identity configurable | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5013 |  |
| B02 | 5 | Real ClickHouse CI gate for feat/bnb-v3 | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5014 |  |
| B03 | 5 | BNB venues and decoders: PancakeSwap v2/v3, four.meme, Flap, per-chain venue sets | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5030 |  |
| B03Q | 5 | BNB quote assets, USD pricing and router list | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5018 |  |
| B05A | 5 | Fold core correctness tests for BNB: crash mid-window, retry, window-size change, reorg, restart hash | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5020 |  |
| B06 | 7 | evm-api chain profile: read_v3 serves bnb from database bnb | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5016 |  |
| B10 | 7 | BNB trading path on the v3 schema: no pool caps, no evicted pairs, unknown not zero | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5017 |  |
| B03X | 5 | Remaining BNB venues: PancakeSwap Infinity CL/Bin, Uniswap v3, Uniswap v4; four.meme TokenSale2 and V1 manager | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5038 |  |
| B05B | 5 | Core correctness tests must cover decoded trades; record a deliberate red run | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5034 |  |
| B04 | 4 | Implement the BNB physical schema and read statements from design/SCHEMA_CHANGES_FOR_B04.md | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5042 |  |
| B04B | 5 | Fold side of the BNB schema: hot-set registry, raw-tail selection, launch position, Infinity holder exclusion, R3-1 at window 5 | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5045 |  |
| B04C | 7 | API side of the BNB schema: P2 on pools_by_token, F1 fee route | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5044 |  |
| F01 | 7 | Frontend: BNB chain on the v3 pages, unknown shown as unknown | done | 1 | https://github.com/TrenchersAI/trenchers_fe/pull/13640 |  |
| D01 | 12 | BNB v3 docs and runbooks | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5050 |  |
| B11P | 8 | BNB test-cluster manifests ready for the first run: live channel, relay, image, probes | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5052 |  |
| B12 | 5 | Log source from eth_getBlockReceipts (BNB default): free BSC RPCs refuse unfiltered eth_getLogs | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5059 |  |
| RV1A | 9 | REVIEW-1 fold fixes: graduation quote, Infinity kinds, one trader rule, four.meme quote, emitter cache | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5066 |  |
| RV1B | 9 | REVIEW-1 read-side fixes: one custodian list, no legacy pulse_evm reader for bnb, unpriced USD stays unknown | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5063 |  |
| RV1C | 9 | REVIEW-1 chain-safety fixes: no Robinhood defaults on bnb (Flap portal, Blob archive), eth_chainId check, recursive literal test | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5065 |  |
| RV1D | 9 | REVIEW-1 CI fixes: unit tests gated on feat/bnb-v3, honest test floors | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5061 |  |
| B13 | 5 | On-demand discovery of BNB pools and tokens (live-only lane), pre-discovery state not tracked | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5083 |  |
| B14 | 5 | Classify the unknown BNB relay contracts and extend the BNB router list | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5088 |  |
| RV1E | 9 | REVIEW-1 leftovers: API eth_chainId check (RV1-05), four.meme cost basis (RV1-15), unpriced USD in BNB candles (RV1-16) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5081 |  |
| B13N | 7 | Not-tracked rule for wallet lifetime totals (HO2) and top traders (TT1) of discovered tokens | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5090 |  |
| B15 | 5 | Discovery without stalling windows: batch a window's lookups and resolve ahead | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5099 |  |
| B16 | 7 | API answers for discovered BNB tokens: no partial balances, real last price, consistent highs | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5101 |  |
| B17 | 7 | True supply for discovered BNB tokens (market cap never from a partial ledger) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5103 |  |
| B18 | 7 | Overview of discovered tokens: decimals, supply, USD price and ATH consistent; every traded token enriched | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5108 |  |
| G2 | 9 | Triage G2: cohort constants per D6 (sniper 5 blocks on BNB) | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5107 |  |
| G4 | 9 | Triage G4: missing BNB quote assets and the 2% depeg guard | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5109 |  |
| G8 | 9 | Triage G8: deploy config for the ws relay and the funding route | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5111 |  |
| G9 | 9 | Triage G9: gas never defaults to 0 in the BNB trading store | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5110 |  |
| G1 | 9 | Triage G1: board eligibility (D6), giant-token gate and cache, ATH source consistency | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5113 |  |
| G5 | 9 | Triage G5: four.meme price basis, last price per quote, taxed tokens, unclassified Bin emitter | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5112 |  |
| G6 | 9 | Triage G6: ClickHouse dispatch tests for Pancake v3, Uniswap, Flap; remaining bnb_sql statements | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5114 |  |
| G3 | 9 | Triage G3: liquidity for v3/v4/Infinity/Flap and the giant-token ledger rule | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5115 |  |
| G11 | 9 | Triage G11: keep BNB-only fields out of the Robinhood decoder fingerprint in code | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5116 |  |
| G10 | 9 | Triage G10: frontend BNB gaps and a CI build of bnb-v3-fe | done | 1 | https://github.com/TrenchersAI/trenchers_fe/pull/13661 |  |
| B19 | 8 | BNB live push: find and remove the 2-7 s delay; frames carry real millisecond block time | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5117 |  |
| B20 | 7 | Board route fails on ft-1 (FINAL on a MergeTree) and every read statement runs on a real bnb schema in CI | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5123 |  |
| B21 | 11 | Fold hangs before its first window on restart (regression since b702b0d429); stall detector misses it | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5130 |  |
| B22 | 11 | RPC failures: retry at start-up, prove the mid-run stall alarm, separate budget for live lookups | done | 3 | https://github.com/TrenchersAI/solana-terminal/pull/5146 |  |
| RV2A | 9 | REVIEW-2 fold fixes: no lost trades on a transient discovery error, error classes, giant set persisted, discovered launch fields, receipts match | done | 3 | https://github.com/TrenchersAI/solana-terminal/pull/5150 |  |
| RV2B | 9 | REVIEW-2 read fixes: giant holders bounded, funding gate only for BSC, discovered tokens labelled consistently, early buyers | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5147 |  |
| RV2C | 9 | REVIEW-2 runtime fixes: stall watch works without a head socket, live snipe flag, enrich refresh bounded, lookup queue bounded | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5151 |  |
| RV2D | 9 | REVIEW-2 CI: run the Robinhood fold ClickHouse tests on feat/bnb-v3; answer whether the depeg guard is fed | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5149 |  |
| B23 | 7 | All-time high, last price and chart highs from real markets only (no thin or off-market pool prints) | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5160 |  |
| B24 | 8 | Live push tail latency regressed (p90 3.2 s): find what delays 19% of trade frames inside the fold | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5161 |  |
| B25 | 8 | Live path decodes every BNB venue: Flap, four.meme, PancakeSwap Infinity CL/Bin, Uniswap v4 | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5163 |  |
| B26 | 7 | Recompute stored ATH and price highs under the B23 eligibility rule | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5162 |  |
| B27 | 7 | When no trade qualifies for the high, the high is unknown (never the stored thin-pool print) | done | 2 | https://github.com/TrenchersAI/solana-terminal/pull/5164 |  |
| B28 | 5 | liquidity_known for v3 / Infinity pools of discovered tokens; renumber BNB Postgres migrations | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5165 |  |
| FIX1 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5039 |  |
| FIX2 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5046 |  |
| FIX3 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5077 |  |
| FIX4 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5079 |  |
| FIX5 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5098 |  |
| FIX6 | 0 | Fix the integration build | done | 1 |  |  |
| FIX7 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5126 |  |
| FIX8 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5135 |  |
| FIX9 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5159 |  |
| FIX10 | 0 | Fix the integration build | done | 1 | https://github.com/TrenchersAI/solana-terminal/pull/5174 |  |

## Decisions

| Key | Answer |
|---|---|

## Open items reported by the agents

Collected from every status file, so nothing an agent left undone is lost. Each needs a task or a decision.

### Not done (in the brief, not finished)

| Task | Item |
|---|---|
| B01 | evidence/phase4/schema/build_schema.py does not exist in the BNB design folder, so there was no generator to update. The init was generated by /tmp/b01/fold_sql.py, a concatenation with the database renamed, and the PR test pins it. |
| B02 | The Robinhood fold tests (fold_clickhouse.rs: run loop, kill and retry, reorg halt) are not run with the BNB profile. They depend on Robinhood fixtures, venue decoders and the quote seed, and the BNB profile has venues disabled until B03. Porting them is new tests, out of scope. |
| B03 | Merge resolution not compiled locally (rule 3); the integration build checks it. |
| B03Q | CHAIN_CENSUS.md is absent, so the quote list is the brief's named assets plus USD1 (already in the old BSC list); no census-driven additions such as BTCB, ETH or CAKE. |
| B03Q | Feeding the anchor pool's swaps into the RateBook depends on the venue selection and decoders (task B03, out of scope); the pricing code path is ready and tested with the on-chain slot0 price. |
| B03X | No fixture-backed test for the four.meme V1 manager: it logged nothing in the 3M blocks before 135,674,000, and the public node answers 403 for older logs. The V1 test encodes a log in the official layout instead. |
| B03X | A V1 TokenCreate registers no token: the V1 manager's _tokenInfos layout is not proven, so its quote asset is unknown (counted in four_quote_unknown, never guessed). With no V1 activity today this affects only a backfill of 2024 history. |
| B03X | No fold-level (dispatch) test with the BNB profile installed for the new venues: the unit tests cover the decoders and the venue set; an integration test in tests/fold_clickhouse_bnb.rs needs ClickHouse. |
| B04 | token_meta.launch_block and launch_log_index are not written by the enrichment worker (enrich.rs is not in the brief's file list). They read 0, so the token_search ranking by launch position ties until a follow-up fills them. |
| B04 | P2 (st-api adapters.rs POOLS_OF_TOKEN_SQL on pools_by_token, LIMIT 200) is not changed. It is outside the brief's file list and needs st-api work. |
| B04 | The K7, K8, K11 and K12 hot-set boot reads in fold.rs load_boot, and the K9 7-day bound, are not done. They are registry work for a later task (SCHEMA_CHANGES section 3, 'B04 and the tasks after it'). |
| B04 | The selection list, SELECTION_VERSION bump and raw-tail rules (raw_transactions only for kept non-Transfer logs, input only for launch and pool creation) are not done. That is fetch, select and commit work for a later task. |
| B04 | F1 has a statement (fee_pct_sql) but no route reads it. The header fee stays null as before, because wiring it changes the windows response. |
| B04 | evidence/phase4/schema/build_schema.py does not exist in the design folder, so it was not updated. The migration is the design's section 5 text verbatim. |
| B04 | The R3-1 guard test with window size 5 (REF-01) and the retried-window-in-every-view test were not added. |
| B05A | Deliberate red-run evidence not recorded: running and waiting for CI is not allowed for build agents; the integration build checks it. |
| B05B | Whole-job green: blocked by should_fold_the_recorded_four_meme_lifecycle_into_bnb, which already fails on feat/bnb-v3 (run 45638488881). It is outside this brief, so per rule 9 I did not fix it. |
| B06 | WS relay: no code change. The relay already subscribes per chain name via WS_CHAINS; the BNB profile chain name is bsc, so the channel is bsc:pulse:events. The brief mentions a bnbv3: prefix from B03, which is not on this branch; if B03 changes the prefix, WS_CHAINS must follow it. Documented in bnb-api.yaml and the doc. |
| B10 | No ClickHouse integration test runs the bnb_sql statements against a real server. The mock tests match the exact SQL text only. See follow_ups. |
| B11P | check.sh was not executed in this session: execution was refused by the permission check. Its logic was verified by an equivalent grep only. |
| B13 | Token decimals are not read by eth_call inside the fold. The discovered token's tokens row queues it for the existing enrichment worker, which already reads decimals() and writes decimals_known=0 when unknown (enrich.rs). discover::token_decimals holds the same rule and is unit tested. This saves one call per token on the discovery budget. |
| B13 | The per-window retry list is implemented as an inline await: the swap waits for its pool's answer, and the fold's HttpRpc retries transient errors (backoff, three retries) before the pool is marked unresolvable. A separate retry queue would add no correctness, because the window cannot commit before the answer anyway. |
| B13 | evidence/phase4/schema/build_schema.py does not exist in the design folder, so there was nothing to update. Migration 0003 is the only DDL source. |
| B13 | Trader-level lifetime totals (HO2 wallet totals, TT1 top traders) for a discovered token are not nulled. Only the token-level totals (pulse, board) and the holder, balance and cohort panel figures follow the not-tracked rule. |
| B14 | The ft-1 warning addresses were not compared with this list, because reading the cluster log is not allowed in this task. The public-node sample was used instead, as the brief allows. |
| B14 | About 35 contracts with 1 to 4 sampled trades each were not classified. They stay traders. |
| B15 | Nothing was compiled or tested locally (agent rule 3). Types and signatures were checked by reading the code. |
| B16 | The fold state was not changed. Storing a price for non-primary-quote trades needs a cross-quote conversion in the fold, and fold discovery is out of scope. The read-side LP1 fallback covers the overview only. Pulse and board rows serve null instead of 0.0. |
| B18 | Did not measure on ft-1 why the BTCB high is 63,572. The brief forbids cluster work here, and the fold math is consistent. Check by hand whether the stored WBNB usd_per_quote_raw at those trades was about 584 USD. |
| B18 | RUN-12: the 1,171 vs 1,948 gap looks like enrich backlog (RPC budget, batch 64 per pass) or retry or gave_up rows, not a skipped path. This was not measured on the cluster. |
| B19 | No live measurement on ft-1 after the change: the PR is not deployed, and agents may not deploy. The p50 under 1 s target must be checked with tests/live_latency_sub.py once the image runs with ST_EVM_FOLD_LIVE=1. |
| B19 | No ClickHouse integration test added: the change is in the live task, which never touches ClickHouse, so it is covered by unit tests in live.rs. |
| B20 | The brief limited the Rust change to the board statements in read_v3.rs. The fix also needed http_server.rs (the handler switch and caches) and a doc line, because the failing statement was in the old read path and not in read_v3. I made those changes. |
| B20 | The new ClickHouse test does not run the old read.rs board SQL to show error 181 directly. That SQL also reads tables that do not exist in bnb (image_mirror), so the error code it fails with is not reliably 181. The unit test proves the route no longer asks the old reader when pulse is switched. |
| B21 | The restart test was not run here (no local compile allowed). That it fails on the old code is reasoned, not measured: it depends on the live task issuing lookups for the fixture's v2 swap fast enough to keep the 10 rps window from ever holding 5 free calls. |
| B24 | The goal numbers (p90 under 1.5 s, p99 under 2.5 s, late under 2%) are not measured. That needs a deploy to ft-1 and a re-run of tests/live_latency_sub.py, which this agent may not do. |
| B24 | I edited run.rs although the brief did not list it. The live view can only learn cold-loaded markets from the commit loop's side (LiveFeed and live_delta), and live.rs may not read the fold (its source test forbids it). |
| B25 | evm_live_frames_late_total under 2% of trade frames on ft-1 can only be measured after deploy to ft-1; not measured here. |
| B25 | No test in fold_clickhouse_bnb.rs was added, so the MIN_TESTS floors are unchanged. The live tests are unit tests in live.rs. |
| B26 | No in-place repair of token_state.ath_*. The fold only raises a running max, and re-deciding eligibility per historical trade needs historical liquidity, which only the replay has. The documented repair is the rebuild from raw. |
| B26 | Pulse, board and dev-token rows still show the stored ATH. One trades query per list row is too costly; they are fixed by the rebuild. |
| B27 | BTCB root cause not measured on ft-1. The query I would run: SELECT hex(liquidity_market), liquidity_market_kind, liquidity_known, toString(liquidity_quote_raw), last_usd_per_quote_raw, hex(graduation_market) FROM bnb.token_state FINAL WHERE token = unhex('7130d2a12b9bcbfae4f2634d864a1ee1ce3ead9c'). Then: SELECT hex(market), market_kind, count(), sum(price_eligible), max(price_raw) FROM bnb.trades WHERE token = unhex('7130d2a12b9bcbfae4f2634d864a1ee1ce3ead9c') GROUP BY 1,2 ORDER BY 3 DESC LIMIT 10. Compare the deepest pool with liquidity_market. If they differ, the rule should take the deepest known pool. |
| B28 | Did not run scripts/check-migrations.sh locally: the sandbox required approval for it and nobody is present to approve. |
| F01 | No explorer links were added to pages: the Robinhood pages link none today and the brief forbids new features. evmExplorerUrl exists for when they do. |
| FIX1 | Could not wait on or read scratch CI: task-ci.sh status needs approval in this session. Run scripts/ci/task-ci.sh status bnb-fix1, then clean bnb-fix1. |
| FIX2 | The ClickHouse test was not run against ClickHouse by the task CI (ignored there); the integration build checks it. |
| G1 | DES-10 benchmark on a synthetic 5 M-holder token not run: no ClickHouse may be started from this session. GIANT_ROWS=100000 and PANEL_MAX_ROWS=5000000 are estimates and need the benchmark to set them. |
| G1 | No ClickHouse integration test for the HO1/TT1 gate. It is covered by unit tests only. |
| G10 | F01-02: pre-existing test failures not reproduced or fixed; local vitest was not permitted in this session. Read run 45709507909 test job. |
| G10 | API-01: no preview against bnb-api; Vercel Ignored Build Step skips this branch. |
| G11 | The test is not literally byte-for-byte its pre-d9676800ea form: it calls robinhood_debug(x) instead of {x:?}, since plain Debug would include the BNB field and move the hash. |
| G3 | Claiming v3/v4 liquidity (virtual reserves) needs the owner decision named in state.rs; not taken here. |
| G3 | Infinity CL/Bin liquidity rule not implemented: D-S3 requires a validated rule on one real market first, and Infinity ModifyLiquidity events are not read. |
| G4 | Any other top quote of the census: no quote census (top pairs by quote token) was found in the design folder, so only the three named assets were added. |
| G4 | evidence/phase4/schema/build_schema.py does not exist in the design folder. 0006 is a data seed, not a schema change, so no DDL changed. |
| G5 | B03X-03: classification of 0x7f8e5a02... needs chain RPC access, not available to this agent |
| G5 | cargo fmt not run: the tool call was refused in this session |
| G8 | Did not probe the BSC endpoint for alchemy_getAssetTransfers: no RPC credential may be used or printed here. The gate makes the trail unknown on BSC; enable it later if an Alchemy BSC node is configured. |
| G8 | Could not run k8s/testing/bnb/check.sh: the sandbox refused to execute it. The master script or CI should run it. |
| RV1A | Task CI was not run, per the rules: the integration build checks it. |
| RV1B | RV1-16: confirmed (candles_1m/1h volume_usd and high_usd treat an unpriced trade as 0; state.rs adds only usd > 0). Not fixed because windows_sql and candles_sql are shared with Robinhood: adding a priced_trades column to bnb candles breaks the Robinhood read unless the SQL becomes chain-aware or Robinhood gets the same column. That is a schema decision across both projects, larger than this brief's smallest change. |
| RV1C | RV1-17: I could not run a day of BSC head observation: agents may not start workloads and must not touch clusters. The safe_depth 4 and 64-block ring stay unproven. I corrected the comment only. |
| RV1C | RV1-05: the eth_chainId check for the API's RPC (bin/evm_api.rs, http_server.rs) is not added. Those files are outside this brief's file list. |
| RV1D | RV1-12 part (b): run hood-fold-clickhouse.yml on feat/bnb-v3. The brief limits files to ci.yml and bnb-fold-clickhouse.yml, and turning it on may make the BNB gate red on an existing Robinhood regression, which needs its own task. |
| RV1E | RV1-15 has no failing-before test: the finding is a misreading. The sell's cost already includes the fee, so both sides are on one basis. The pinning test passes before and after. |
| RV1E | build_schema.py does not exist under evidence/phase4/schema in the design folder, so there was nothing to update. |
| RV2C | RV2-15 (b) migration 0004 backfill of priced_trades, (c) the read_v3 source-text test, (d) LP1 on /pulse and the token row: these need migrations or read_v3.rs, which are not in this brief's files. |
| RV2C | RV2-13: lookups of transactions in blocks already committed are not skipped; the cap bounds the backlog instead. |
| RV2C | No ClickHouse integration test was added; the unit tests cover each fix, so the test floors did not change. |

### Follow-ups

| Task | Item |
|---|---|
| B01 | B03: fill BNB venues, quote assets and routers in profile::BNB and replace the venues_enabled switch with per-chain venue sets. Decoder modules (venues::pons, flap, POOL_MANAGER, launchpads::ARCHIVE_V1_*) still hold Robinhood addresses. They are only gated off, not parameterised. |
| B01 | Measure BSC block time, reorg depth and the public RPC rate limit, then set block_time_ms_hint, safe_depth and ST_EVM_RPC_MAX_RPS from those numbers. All three are estimates today. |
| B01 | Confirm the BNB Redis chain name (bsc). With ST_EVM_FOLD_LIVE on, frames go to bsc:pulse:events, which the old evm-indexer BSC lane may also publish on. |
| B01 | Run the fold_clickhouse integration harness with ST_EVM_FOLD_CHAIN=bnb against a bnb_scratch database. The integration test was not written: no ClickHouse here. |
| B01 | migrations/clickhouse-bnb/0001_init.sql is a concatenation of the Robinhood files, so it keeps their ALTERs after the CREATEs. B04 may rewrite it as final CREATE statements in a new file. |
| B01 | read_v3 takes its database and chain from the caller (ST_EVM_API_DB_V3). evm-api has no chain profile yet. |
| B02 | Once B03 adds BNB venues and recorded BNB fixtures, add fold run-loop, commit-kill and reorg tests to fold_clickhouse_bnb.rs and raise MIN_TESTS and MIN_CLICKHOUSE_TESTS. |
| B02 | split_sql is now duplicated between fold_clickhouse.rs and fold_clickhouse_bnb.rs; move it into a shared tests/common module. |
| B02 | Make the bnb-fold-clickhouse check a required check on feat/bnb-v3 if branch rules are wanted there. |
| B03 | The B05A core tests now run with the B03 decoders on; the synthetic fixture's pair has no PairCreated so it decodes no trade. A synthetic PairCreated would make those tests cover decoded trades. |
| B03 | Uniswap v4 / Pancake Infinity decoding if the census shows over 5 percent of swaps. |
| B03Q | rows.rs and metrics.rs still stamp meaning::ROUTER_LIST_VERSION (Robinhood's, 3) on every row; they should read profile::active().router_list_version so BNB rows carry the BNB list version 1. |
| B03Q | peg_rows writes quote_prices_1m peg rows only for the first peg row (USDT); USDC, BUSD, FDUSD and USD1 are priced at peg by rate_for but get no peg rows. |
| B03Q | One hop uses the token's last direct USD price (TokenUsd), not a per-minute series; consider a per-minute book if the read path needs it. |
| B03Q | BUSD is no longer minted by Paxos; check its market price against peg before trusting peg pricing long term. |
| B03Q | Router identities (which project runs each address) come from public deployment lists; only code presence was checked on chain. Confirm with the census which routers actually appear as beneficiaries. |
| B03Q | Pricing WBNB also from the WBNB/USDC pools needs a second peg anchor in v3_rate_observation (today only the first peg row anchors). |
| B03Q | evidence/phase4/schema/build_schema.py does not exist in the BNB design folder; the seed is data, not schema, so nothing was regenerated. |
| B03X | Make SELECTION_VERSION (and DECODER_VERSION) per chain. Both stay 2: they are one constant for both chains, and raising them would mark Robinhood rows as stale. Any testing-cluster bnb database built from the B03 list must be rebuilt. |
| B03X | Decode Infinity liquidity events (CL ModifyLiquidity, Bin Mint/Burn) for pool liquidity state; today they count as undecoded (labels infinity_cl, infinity_bin). |
| B03X | Add the PancakeSwap Infinity Vault 0x238a358808379702088667322f80ac48bad5e6c4 to the holder exclusions (excluded_addrs); it holds every Infinity pool's tokens. |
| B03X | BNB live fast path (live.rs) and backfill filters (backfill.rs) still know only the Robinhood topics; add Infinity, the PancakeSwap v3 Swap and the BSC v4 PoolManager when BNB live decoding or backfill is enabled. |
| B03X | Integration test in tests/fold_clickhouse_bnb.rs that folds bnb_infinity_cl.json, bnb_infinity_bin.json and bnb_uniswap_v4.json into bnb_t_venues and checks pools and trade rows (needs B03Q quote assets for trade rows). |
| B03X | Long tail: pools whose factory() reverts (37 of 2,641 holdout logs) and unlisted factories. A factory() check by eth_call for unknown pools would cover more, but trusts any factory; that is a design decision. |
| B03X | Re-measure the fork list periodically: it reflects one sample on 2026-11-25. Biswap-style factories can have per-pair fees; every pair sampled here agreed. |
| B03X | Name the fork factories once verified on chain or from a trusted list (CEN-12); they are v2-fork / v3-fork for now. |
| B04 | Make the enrichment worker copy launch_block and launch_log_index from tokens into token_meta, so token_search ranks by launch position. |
| B04 | Wire F1 into the windows or header response with the 30-day-then-unbounded widening. |
| B04 | P2 in st-api: read pools_by_token, all kinds, LIMIT 200, with no pool-count refusal (REF-07, QRY-10). |
| B04 | Harness: a_half_written_window_of_5_blocks_refolded_with_another_size_is_refused and a_retried_window_is_dropped_in_every_view_target_including_token_search. |
| B04 | The k8s BNB manifests could drop ST_EVM_FOLD_WINDOW and ST_EVM_FOLD_COMMIT_DEPTH overrides now that the profile carries 5 and 4. |
| B05A | MIN_CLICKHOUSE_TESTS could be raised by one to count the B06 reader test now on feat/bnb-v3. |
| B05B | Fix or re-baseline should_fold_the_recorded_four_meme_lifecycle_into_bnb (see found). Then bnb-fold-clickhouse is green on feat/bnb-v3. |
| B05B | The synthetic four.meme quote is native BNB. A core variant quoted in a BEP-20 (USD1 or CAKE) would cover the quote-from-manager path for non-native quotes. |
| B06 | Add bsc to WS_CHAINS in the tenant st-ws-server manifest when the BNB live path (ST_EVM_FOLD_LIVE) is turned on. |
| B06 | Router-level test that /livez answers 200 (no tower oneshot helper in this crate's tests today). |
| B06 | The legacy reader in evm-api still points at pulse_evm for non-v3 routes on bnb. |
| B10 | Add a harness test in crates/st-indexerd-evm/tests that runs every st_evm_core::bnb_sql::TRADING_STATEMENTS entry on rows the BNB fold wrote. Robinhood does the same in fold_clickhouse.rs. |
| B10 | Set ST__EVM_TRADING__BSC__TOKENS_SCHEMA=bnb and TOKENS_STATE_MAX_AGE_BLOCKS on the testing deploy once the bnb database is built and its token_state backfill is complete. |
| B10 | Decision recorded: unknown liquidity (liquidity_known 0) keeps a pair routable and is never shown as zero. Only known-empty reserves make a pair untradable. If the owner wants unknown to block trading too, change tradable_pairs in bnb_directory.rs. |
| B10 | Only the main market's liquidity is known in token_state. A secondary v2 pair's reserves are always unknown here. |
| B11P | The tenant st-ws-server manifest (outside k8s/testing/bnb) must get WS_CHAINS=robinhood,bnbv3 when live push is turned on. |
| B11P | The frontend must request pulse chain bnbv3 (set_pulse_chains), since the relay labels frames with the WS_CHAINS entry, not bsc. |
| B11P | Wire check.sh into CI (python or safety job). |
| B12 | At ST_EVM_RPC_MAX_RPS=5 the receipts path needs 2 s of calls per ~2.25 s window; measure the real bsc-dataseed / publicnode limits before going live, there is little headroom. |
| B12 | The receipt fixture is about 4 MB; if repo size matters, trim transaction inputs (not read by these tests) in bnb_receipts_record.py. |
| B12 | fold_clickhouse_bnb.rs could run more of its existing tests through both sources once the receipts path is proven in CI. |
| B13 | Uniswap v4 pools on BSC stay unresolvable: the PoolManager has no id-to-key getter. A StateView or an Initialize-log lookup (eth_getLogs by pool id topic) could resolve them. |
| B13 | Measure trades per 5-block window on ft-1 with discovery on, against the census (~146), and tune ST_EVM_FOLD_DISCOVERY_RPS. The first windows after a cold start will be slow while the hot pools resolve (3 to 5 calls per pool at 3 rps). |
| B13 | token_board_mv is SELECT * of token_state. If ClickHouse expanded the column list when the view was created, token_board.discovered_at_block stays at its DEFAULT 0. Reads use tokens.discovered_at_block, so nothing depends on it, but the view could be recreated. |
| B13 | A discovered token's tokens.launch_block is the discovery block (a placeholder). A later historic backfill (D4) should overwrite it with the real launch and set discovered_at_block to 0. |
| B13 | buildstate.rs (rebuild from raw) writes discovered_at_block 0; a rebuild of a lane that discovered pools would lose the flag. |
| B13N | Early buyers rows (EarlyBuyerOut) have plain u64 buy_count and sell_count and no unknown list, so a discovered token shows 0 there. Add an unknown mechanism or make them Option. |
| B13N | Expose since-discovery window totals as separately labelled fields if the frontend wants them. |
| B13N | TT1 ranking for a discovered token still orders by partial realized PnL; consider ordering by wallet or flagging the order as since-discovery. |
| B13N | Update docs/architecture for st-indexerd-evm to describe the HO2/TT1 not-tracked rule (not in the brief's file list). |
| B14 | Compare the evm-fold warning lines on ft-1 against list version 2 and classify anything left. |
| B14 | The four.meme sample counted only 8-word TokenPurchase and TokenSale logs (85 events). Repeat the sample with topic filters for the four.meme v2 events. |
| B14 | Check more than one transaction per relay for forwarding, especially 0x90497450 (3 senders) and 0x6b96b83f (6 senders). |
| B14 | Add a ClickHouse test: a Flap trade whose beneficiary is a B14 relay folds with trader equal to tx_from. |
| B15 | A round is sent in HTTP batches of at most the discovery batch size, which with_limits caps at ST_EVM_FOLD_DISCOVERY_RPS (default 3). So one HTTP batch per call kind holds only when a window has no more unknown pools than the cap. At the ft-1 setting of 10 rps, 50 unknown pools are 5 HTTP requests per call kind. Raising the cap is a config decision. |
| B15 | Measure the cold-start lag on ft-1 again with B15 and compare it with the ~830 blocks from RUN-03. |
| B15 | If an ahead prefetch computed its wants before the previous window registered a shared pool, it may ask that pool once more. The extra answer stays unused in the bounded ready map. Tracking found keys earlier would remove this. |
| B15 | Brief file list did not include http_rpc.rs or metrics.rs. Both were needed: a per-item batch eth_call and the new histogram. |
| B16 | Consider registering a discovered token's quote from its most traded pool, or keeping a USD last price in token_state, so pulse and board rows also get a price. |
| B16 | The B16 ClickHouse test builds the USDT-trade case with a hand-inserted trade and state version. A recorded fixture with a real USDT pool after a WBNB discovery would be stronger. |
| B17 | The refresh subquery reads tokens WHERE discovered_at_block > 0 every pass; its cost on a full bnb database is not measured. |
| B17 | Holder pct for discovered tokens stays null (B16); it could later use the contract supply as its basis if balances become known. |
| B17 | SUPPLY_REFRESH_EVERY is a constant (1 hour); it could become an env setting. |
| B18 | On ft-1, count the token_meta rows by enrich_state and check the st_evm_enrich_backlog metric to confirm RUN-12 is backlog. |
| B18 | The pulse and board rows still compute market_cap_usd without token decimals. Only the overview follows the new single-price rule. |
| B19 | Decode PancakeSwap Infinity CL/Bin, Uniswap v4 on BSC and four.meme V1 trades live; today they arrive at the reconcile, flagged late. |
| B19 | Announce four.meme TokenCreate launches at the head (head_launch), so a new token's first trades before its first commit are published live. |
| B19 | A log read before its header (52 of 476 in the 40 s sample) carries blockTimestamp x 1000, not milliseconds. The header that follows could correct the overlay time (as retime does for estimated trades). |
| B19 | Re-run tests/live_latency_sub.py on ft-1 after deploy. Count only frames with late false, since reconcile frames are late by design. Read evm_live_block_to_socket_seconds next to it. |
| B19 | The latency script measures every frame with block_time_ms, including late reconcile frames. It should report late and not-late frames apart. |
| B20 | Other routes with no v3 switch (for example /{chain}/tokens/{t}/trades on the old reader, and read.rs holders and search) still use the old reader whenever their switch is off. On BNB every switch must be on. Audit the handlers for any route that reaches state.reader with no switch at all. |
| B20 | Re-check GET /bsc/board?limit=3 on ft-1 after this ships. |
| B21 | Trader lookups still share the RPC cap with the fold, so busy trading slows window fetches. Give lookups a lower priority or their own small budget. |
| B21 | Cap or dedupe outstanding trader lookups: each v2 swap spawns a task that waits on the semaphore, so the queue can grow without bound. |
| B21 | Alert on evm_fold_stalled == 1 for the BNB lane. |
| B23 | Rebuild ATH for tokens already affected on ft-1 (BTCB, BUSD) by the rebuild from the archive that the doc names as the repair (rows written before 0007 default to eligible), then re-check the final image. |
| B24 | After the deploy, read evm_live_frames_late_by_reason_total. If not_seen dominates, the remainder is new four.meme tokens (their quote needs an RPC read, so the live task cannot register them at the TokenCreate log) and pools discovered in the window. |
| B24 | Hand over all pools of a cold-loaded token, not only the market a trade used, so a token's second pool is not late once. |
| B24 | Measure commit lag at the head (evm_fold_stage_seconds) before and after RV2A to see whether RV2-01 window retries lengthen the late-frame tail. |
| B25 | After the deploy, measure evm_live_frames_late_total / trade frames on ft-1 and re-run the 60 s late sample by venue. |
| B25 | The live path does not register Infinity or v4 pools from their Initialize log at the head, so a swap in a pool's first window is late. A head-side Initialize registration could close that. |
| B25 | The live path takes no dollar-rate observation from v4 or Infinity CL swaps. v3 does. |
| B26 | Run the rebuild from raw on bnb_scratch so stored ath_* follows B23, then the list rows are correct too. |
| B26 | Born-here tokens whose first pool is not the tracked liquidity market and is thin now lose that pool from EH1; their stored high is kept only if no trade qualifies at all. |
| B26 | Check by hand after deploy: BTCB overview high_price_usd is no longer $468,331. |
| B27 | If the BTCB check shows its deep pool is not the tracked liquidity_market, let eligible_high_markets accept any pool whose known liquidity is at or above the floor, not only the single tracked one. |
| B28 | The ClickHouse test drives the real fold rule (TokenState::apply_pool_swap) and the real EH1 read on ClickHouse, but does not fold a recorded on-chain v3 swap of a discovered token through the live discovery lane; a recorded fixture for that (discovery fixture today is v2 only) would make it end to end. |
| B28 | Infinity CL/Bin pools: apply_pool_swap/apply_pool_liquidity only track kinds 3 and 4, so an Infinity main market still never gets liquidity_known = 1. Needs its own validated rule (D-S3). |
| B28 | Comments and docs still name the old migration versions (crates/st-db/src/pool.rs test message, crates/st-db/tests/it/*.rs, scripts/ci/ignored-tests.toml comments, docs/architecture/st-evm-exec.md, st-db.md, st-common.md, comments inside the SQL files). Text only, left because the brief allowed rename only. |
| B28 | docs/architecture doc for st-indexerd-evm should mention that liquidity_known for v3/v4 now means read-from-chain and CL_LIQUIDITY_CLAIMED gates display only. |
| B28 | After deploy, re-check BTCB on ft-1: token_state.liquidity_known should be 1 once its pool's next swap is folded, and its highs non-null. |
| D01 | A BNB replay/correct Job manifest under k8s/testing/bnb/; the Robinhood evm-fold-replay-job.yaml targets robinhood. |
| D01 | BNB-aware versions of scripts/hood/replay_archive.sh and load_archive_folder.sh (they default to HOOD_DB=robinhood and check deploy/evm-fold). |
| D01 | st-ws-server relay for the bnbv3:pulse:events channel before the BNB live push is turned on. |
| D01 | Measure the public BSC RPC limit and replace the ST_EVM_RPC_MAX_RPS=5 estimate. |
| D01 | Prove the rebuild from raw on bnb_scratch (REF-04). |
| F01 | A BNB deploy needs VITE_EVM_CHAIN=bnb and VITE_BNB_API_BASE_URL set to the bnb evm-api origin. |
| F01 | Copy text that names Robinhood Chain or ETH in i18n strings was not made chain-aware. |
| F01 | hood-types.ts keeps its own HOOD_CHAIN = robinhood for the old v2 hood-sync path, which is unused (TRE-9051). |
| FIX1 | Run scripts/ci/task-ci.sh clean bnb-fix1 after merge. |
| FIX10 | The test name a_graduated_pons_pool_is_tracked_from_its_first_swap_and_not_claimed still says not_claimed; it is not shown in the header but is now known. Rename if wanted. |
| FIX3 | When RV1-09 is closed, remove both pulse_evm allow-list entries in foldv3/profile.rs together. |
| FIX4 | holder_snapshots_relayout clickhouse_tests picks a host port that can collide with another container on the runner; consider a retry on bind failure. |
| FIX5 | The fingerprint test hashes Debug text. Any new BNB-only field on a shared row struct will break it again. A row-to-wire-bytes fingerprint under the Robinhood profile would be sturdier. |
| FIX7 | Two test fixes were test corrections, not code changes: the live.rs substring match was a false positive, and the read_v3 old sample was missing two values. A reviewer should confirm both. |
| G1 | Run the D-S31 benchmark of HO1 and TT1 on a synthetic 5 M-holder token and set GIANT_ROWS and PANEL_MAX_ROWS from it. |
| G1 | FE (bnb-v3-fe) must show 'not available' when holders/top-traders rows_available is false. TopTraders count is 0 in that case and must not be shown as zero traders. |
| G1 | TT1 uses lifetime trades as an upper bound on the trader rows. A real trader count in token_state would gate more exactly. |
| G1 | Add a ClickHouse integration test that seeds a token_state with holders above PANEL_MAX_ROWS and asserts rows_available=false over HTTP. |
| G1 | Existing token_state rows keep their old cross-quote ath_price_usd_raw until rebuilt. Rebuild BNB state, or accept it for the live-only lane. |
| G10 | Fix whatever the test job of run 45709507909 reports for terminal-panels-read-only-chain, trades-tab-labels and terminal-liquidity-banner-coverage (F01-02). |
| G10 | Preview deployment of bnb-v3-fe pointed at bnb-api to close API-01. |
| G10 | Tape timestamp: tradeTimestamp returns 0 when neither ts nor block_time_ms is stated; check how the tape renders 0. |
| G2 | No ClickHouse integration test asserts the BNB sniper window end to end in fold_clickhouse_bnb.rs; adding one needs the CI floors bumped (rule 12a). |
| G2 | Bundler threshold 4 on 0.45 s blocks is flagged for product review per D6. |
| G3 | Expose max_token_ledger as an env var (like ST_EVM_FOLD_MAX_LEDGER_ENTRIES) and a counter/metric for giant tokens. |
| G3 | Giant tokens: supply_raw no longer moves from the ledger total; consider a SQL recount path from balances for holders and supply. |
| G3 | After a restart a giant token's ledger is read once in full before it is marked again; persist the giant flag if that read is too heavy. |
| G3 | ClickHouse integration test for the giant rule in tests/fold_clickhouse_bnb.rs (update both floors). |
| G4 | Run a census of quote tokens by pair count on bnb_raw and add any further top quotes as list version 3. |
| G4 | Integration test in fold_clickhouse_bnb.rs: an FDUSD/USDT pool at 0.95 stamps an FDUSD-quoted trade onchain (would raise MIN_TESTS floors). |
| G4 | DEPEG_MAX_AGE_MINUTES = 60 is a chosen value. Confirm it with the owner. |
| G4 | Stable pools (FDUSD/USDT, USD1/USDT, USDC/USDT) must be registered pools for the guard to receive observations. Check that venue selection includes them. |
| G5 | Classify 0x7f8e5a02... with eth_call (e.g. a poolManager or factory getter) and one sample Bin-topic log |
| G5 | Run cargo fmt on bnb_venues.rs and state.rs in the integration build |
| G8 | If a BSC node that serves alchemy_getAssetTransfers is adopted, make funding_trail_supported a chain profile field and turn it on for BNB. |
| G8 | Run k8s/testing/bnb/check.sh in CI so the WS_CHAINS assertion is enforced. |
| G9 | Task CI crate list should be st-api, not st-evm-exec: the changed file is in st-api. |
| RV1B | RV1-16: add unpriced_trades (countIf(usd_per_quote_raw = 0)) to bnb candles_1m/1h and token_state (edit 0001, nothing applied yet, plus build_schema.py), make windows_sql/candles_sql chain-aware, and return volume_usd null when unpriced_trades > 0. |
| RV1B | Fix DATA_MODEL.md:112 to list all 7 BNB custodians (RV1-02 doc part). |
| RV1B | Other legacy EvmReader routes not covered by V3Routes would now error against bnb instead of reading pulse_evm; consider refusing them explicitly with 404 on BNB. |
| RV1C | Write chain_id into the meta of any BNB Blob archive manifest. Without it a bnb Blob backfill now refuses the manifest. |
| RV1C | Add the eth_chainId startup check to the bnb-api RPC client. |
| RV1C | Run a day of BSC head observation (reorg count and depth, finality lag) and record it in the census (RV1-17). |
| RV1C | Remove the pulse_evm allow-list line from the literal test once RV1-09 is fixed. |
| RV1D | Add feat/bnb-v3 to hood-fold-clickhouse.yml pull_request and push branches so Robinhood's fold_clickhouse.rs runs on shared fold changes (RV1-12 b). |
| RV1D | ci.yml on feat/bnb-v3 PRs may surface pre-existing unit test or clippy failures on the integration branch; the first integration build will show them. |
| RV1E | correct.rs refill (shared with Robinhood) does not fill priced_trades, so bars rebuilt by a BNB correction read USD as unknown. Make CANDLE_AGGREGATES and CANDLE_COLUMNS profile-aware. |
| RV1E | windows_sql (H2 trailing windows) still sums volume_usd without a priced count. Apply the same rule to the token windows on BNB. |
| RV1E | Existing bnb rows written before 0004 have priced_trades = 0 and read as unknown until the database is rebuilt. Apply 0004 with the fold stopped. |
| RV2A | RV2-08 read part: readers must serve unknown launch fields for tokens with discovered_at_block set. |
| RV2B | Frontend should read the new early buyers rows_available field and pulse high_since_discovery. |
| RV2B | Integration test in fold_clickhouse_bnb.rs for a discovered token on /early-buyers and /pulse launch fields (floors must move with it). |
| RV2B | RV2-05 pairs with RV2-04 persisted giant flag; trades is an upper-bound proxy, not the holder count. |
| RV2C | RV2-12: add a minmax skip index on tokens.discovered_at_block, or a small discovered_tokens table, in a new migration, and run the refresh statement at scale. |
| RV2C | FAIL-05: run FIRST_RUN_FT1 test 3 again on ft-1 and confirm the WARN, evm_fold_redis_up 0 and the error counter going up. |
| RV2C | RV2-03: an integration test with no socket and a node that still answers eth_blockNumber while the loop hangs. |
| RV2D | Run cargo fmt --check on fold_clickhouse_bnb.rs in CI; the merge only added a closing brace between the two tests, but rustfmt was not run locally. |

### Defects found outside the task's scope

| Task | Item |
|---|---|
| B01 | k8s/testing/evm migrate.sh and the evm-fold manifests hardcode robinhood. That is expected for the Robinhood lane and was left alone. |
| B02 | The first run on the PR (45626582750) was cancelled by the pull_request concurrency group when the next commit was pushed. This is expected behaviour copied from the hood workflow, not a defect. |
| B03Q | verified_quotes::BSC_QUOTE_ASSETS (the old lane) lists WBNB and native BNB as NoFeed and lacks USDC, BUSD and FDUSD. |
| B03Q | v3_rate_observation returned None for a pool ordered (peg, wrapped native); fixed here because the BNB anchor needs it. |
| B03X | The census 'v2 (all forks)' family includes 37 swap logs per 60 blocks from contracts whose factory() reverts; they cannot be attributed to a factory. |
| B03X | Contract 0x7f8e5a02f9007b19408ef731982adbba7ae08eb1 emits the Infinity Bin Swap topic and is not the BinPoolManager (all 9 Bin-topic logs of the holdout came from it). Not decoded; its nature is unknown. |
| B03X | CHAIN_CENSUS.md CEN-07 can be closed: TokenSale2 is an echo of TokenSale, not a hidden sell (192 vs 29 on the day sample, 98 vs 23 on a 2,000-block probe). |
| B04 | foldv3/fold.rs excluded_addrs leaves out the Flap portal, the four.meme manager and the v4 manager from the venue set, but not the PancakeSwap Infinity CL and Bin managers. So token_state.holders on BNB can count them as holders, while HO1 now leaves them out. |
| B04B | The B05A harness default ST_EVM_FOLD_RAW_ALL_LOGS=1 hid the BNB raw-tail trim from every ClickHouse test; fixed here in the test file only. |
| B05B | should_fold_the_recorded_four_meme_lifecycle_into_bnb fails on the feat/bnb-v3 tip 733f0ea867 (run 45638488881): decoded_trades is 5, the test wants 4 (fold_clickhouse_bnb.rs line 1819 on my branch). The B03 merge with B03Q probably made WBNB a quote asset, so a swap on the graduation PancakeSwap v2 pair now decodes as a fifth trade, while the test counts only four.meme curve trades. This is an estimate from reading the code, not a measurement. |
| B06 | read_v3 holders_out and top-traders answers use a constant NATIVE_SYMBOL (not from the profile), so bnb answers may label native balances with the Robinhood gas asset. |
| B06 | evm-api's old reader reads quote_assets from pulse_evm keyed by chain; for bsc this is the old schema, not database bnb. |
| B10 | The trading-path statements on pulse_evm (adapters.rs) still scan v2_pairs and pools per quote under a 3 s timeout (API-09). This is fixed only when tokens_schema = bnb is set. |
| B12 | ST_EVM_FOLD_HTTP_URL in bnb-fold.yaml is bsc-dataseed, which also refuses some batched calls per the census; not checked by this task whether it serves eth_getBlockReceipts at batch 5 (publicnode does). |
| B13 | On the base branch the BNB test floors already disagreed with the file (21/18 at the worktree start against 24/21 real tests). Upstream fixed this to 25/22 before the merge. |
| B14 | 0x9689992f5b5c09447f15906d8d11214944488341 is a relay on BNB and on Robinhood (FIX8): the same forwarder address is deployed on both chains. |
| B15 | HttpRpc::batch_calls fails the whole batch when one item answers an error, so it cannot batch calls where a revert is a normal answer. B15 added eth_calls instead and left batch_calls unchanged. |
| B16 | supply_of() prefers token_state.supply_raw when it is not zero. For a discovered token that ledger supply covers only the transfers since discovery, so market caps could use a partial supply. Not checked on ft-1. |
| B16 | high_price_quote (primary quote only) and high_price_usd (all quotes) come from different trade sets, so they can describe different trades. |
| B18 | RUN-08 and RUN-09 still stand: the fold moves last_price_raw and ath_price_raw only on primary-quote trades, while ath_price_usd_raw uses all quotes. |
| B19 | meaning::v2_pays_tax_processor checks profile.live_venues, so the Flap tax-processor filter never applies on BNB, in the fold or live. Whether BNB Flap has a tax processor address was not checked. |
| B20 | /{chain}/board had no V3Routes switch, so on BNB it always reached the legacy reader, even though ApiChain requires every route to be switched for a chain with no legacy database. |
| B21 | An aborted fetch task leaves its RPC booking in the window; harmless (conservative) but the slot is wasted for up to 1 s. |
| B24 | four.meme TokenCreate is not registered at the head (on_four_meme_log handles only trades), so the first trades of every new four.meme token are late. It cannot be fixed without the quote, which needs an RPC read. |
| B25 | The test robinhood_does_not_read_the_bnb_venues asserted exactly 5 BNB topics. It now asserts 15 (B19's 5, v4 Swap, 7 Flap, 2 Infinity). |
| B27 | The ci.yml safety job fails on feat/bnb-v3 with 'Duplicate migration versions in migrations/'. Postgres migrations 20261122210001 to 20261123200001 sort below origin/dev's newest, 20261125200001. This is in the integration branch, not in this PR. |
| B27 | should_report_a_stall_during_a_node_outage_and_resume_without_a_gap_b22 failed once with 'error sending request' at fold_clickhouse_bnb.rs:1538 and passed on the re-run. It may be flaky. |
| B28 | If these six migrations were already applied to any database under the old versions (e.g. a staging or testing Postgres that ran feat/bnb-v3), sqlx will see six new versions and try to re-apply them. Confirm none was applied before merging. |
| D01 | k8s/testing/bnb/bnb-fold.yaml header says the venue sets are empty until B03; BNB_VENUES is populated. |
| D01 | bnb-fold.yaml and bnb-api.yaml comments say frames go to bsc:pulse:events; the code publishes on bnbv3:pulse:events (profile.rs:178, publish.rs:60). bnb-api.yaml's WS_CHAINS=bsc advice is therefore wrong. |
| F01 | terminal-panels-read-only-chain.test.tsx: expected subscript price '$0.0₅45' but got '$0.0545' (format, not touched by F01). |
| F01 | terminal-panels-read-only-chain.test.tsx: Dev Tokens Solana test crashes, rows undefined in terminal-dev-tokens-v2.tsx:214. |
| F01 | trades-tab-labels.test.ts and terminal-liquidity-banner-coverage.test.ts fail on source text regexes; many terminal test files fail to load without VITE_PRIVY_APP_ID locally. |
| FIX10 | The first CI log was truncated and did not show the fourth stale test; it surfaced only on the task CI run. |
| FIX3 | orchestration/logs/FIX3.ci-failed.log was empty (0 bytes); the master script's log capture failed for this run. |
| FIX4 | Flaky: holder_snapshots_relayout::clickhouse_tests::should_refuse_a_table_with_a_skipping_index_and_change_nothing failed once with 'Bind for 127.0.0.1:42285 failed: port is already allocated'. |
| FIX9 | orchestration/logs/FIX9.ci-failed.log was 0 bytes; the log capture step of the master script may be broken. |
| G1 | The RUN-08 fix is in foldv3/state.rs, which is shared with the Robinhood fold. Robinhood's dollar high is now primary-quote only too. I judged that correct for both chains, but it is a Robinhood behaviour change. |
| G1 | RUN-11 (named in the G1 group of the triage, not in this brief): its high_price_usd 63,572 is likely the same cross-quote cause as RUN-08. Not checked separately. |
| G2 | src/config.rs still has ST_EVM_SNIPER_WINDOW_BLOCKS with default 20 for the old EVM lane config; the foldv3 path does not read it. Left untouched. |
| G3 | Infinity CL swaps update liquidity tracking via apply_pool_swap, but apply_pool_liquidity accepts only kinds 3/4 and Infinity liquidity events are not decoded, so tracked in-range liquidity drifts between swaps. Harmless while unclaimed. |
| G4 | read_v3.rs:857 doc comment names only seed 0002 for BNB quote_assets. It is now 0006 as well (doc only). |
| RV1C | The ClickHouse integration tests that start run::run against a node with no eth_chainId answer would now fail. I updated the two mock nodes I found. Any other mock node would need the same answer. |
| RV1E | four_meme_trade sets price_raw = cost / tokens for both sides, while other venues use the after-fee price. On a sell that differs from (gross - fee) / tokens by the fee. |
| RV1E | Before this PR the BNB floors (21 and 18) were already below the real counts (24 and 21). |
| RV2B | read_v3.rs near line 2575 serves launch_time_ms from facts.launch_time on another surface; not checked for discovered tokens, may need the same RV2-08 treatment. |
| RV2C | evidence/phase4/schema/build_schema.py named in COMMON rule 11 does not exist in the design folder. |
| RV2C | migrations/clickhouse-bnb has no 0005 file (0004 then 0006). |

## Blocked or failed

| Task | State | Problem |
|---|---|---|

## Reports

- `review/REVIEW-1.md`
- `review/REVIEW-2.md`

## Where things are

- Briefs: `orchestration/briefs/`. Agent status: `orchestration/status/`. Master log: `orchestration/logs/master.log`.
- Plan source: `orchestration/build_briefs.py`. Decisions: `orchestration/decisions.json`.
