# Decisions
- Purpose: Every decision with rationale; mirrors decisions.json
- Summary: No decisions yet
- Status: IN PROGRESS
- Owner session: main (2026-11-25)
- Last updated: 2026-11-25
- Sources: PROMPT.md
- Open questions: none yet
- Next actions: Record phase 0/1 choices


## D0 (2026-11-25) Full autonomy
Anand: run end to end, no human interaction. The main agent decides everything, records rationale here, and continues. Kept as safety floor: production stays read-only; Robinhood and pulse_evm data untouched; existing Blob raw data is never deleted or overwritten (new data goes to new prefixes); spend only on existing test infra.

## D1 (2026-11-25) Raw archive: do not resume the sparse pass yet
Pass 1 in `bsc/v1/pass1/` is launchpad-only (74 addresses), 58% of blocks, no calldata. Resuming it would still miss PancakeSwap v2/v3 and every non-launchpad venue (IDX-04). Decision: leave pass 1 untouched as-is; decide the pass 2 shape (topic-filtered all-swap-emitters vs dense) in phase 2 after a one-day census of swap emitters and log volume (MEASURED). New data goes to a new prefix, never over `bsc/v1/`.

## D2 (2026-11-25) Replace evm-indexer with evm-fold for BNB
Evidence: 85 defects in phase 1 audits (IDX-01..21, ARC-01..09, SCH-01..18, QRY-01..14, API-01..13, INF-01..10). The blocking ones (no dedup tokens IDX-03, no hash checkpoints IDX-01, no reorg IDX-02, shared pulse_evm SCH-01, FINAL whole-chain reads QRY-01, no raw archive ARC-01) are all solved by design in Robinhood's evm-fold (feat/hood-v3), which passed three reviews and a verified rebuild. Patching evm-indexer would rebuild the same thing worse. Decision: BNB runs evm-fold with its own database `bnb` and migrations dir `migrations/clickhouse-bnb/`; the old lane stays untouched until retirement. Schema keys/partitions are re-derived from the BNB census (phase 2), not copied.

## D3 (2026-11-25) Integration branch
`feat/bnb-v3` is created from `origin/BNB`. The evm-fold code is brought in by a task that merges `origin/feat/hood-v3` into it (regular merge) and makes chain identity configurable; no PR ever targets `robinhood`, `dev` or `main`.

## D4 (2026-11-25) No raw download by this program (Anand)
Anand: "we don't have to download anything; another engineer is currently backfilling all data; skip this part for now." This program starts NO HyperSync/RPC history download and does not touch hood-bf-vm downloads. Raw archive work (phase 6 download, D1 pass 2 shape) is PARKED until Anand says the other engineer's backfill is complete; then we inventory it (location, coverage, columns) and design load/replay on it. D1 is superseded. The census may still sample ~1 day for measurement only.

## D5 (2026-11-25) Run independent tasks in parallel (Anand)
Anand: go fast; run every non-dependent task in parallel; the main agent resolves merge conflicts and merges. Master runs with HOOD_MAX_PARALLEL=6. Tasks may share a file only where the overlap is small (profile.rs); run.py relaunches a conflicted task with a note, and the main agent resolves by hand if that fails.

## D-S1..D-S39 (2026-11-25) Schema design decisions (design agent; adopted by main agent)

| ID | Decision | Rationale | Source |
|---|---|---|---|
| D-S9 | One database `bnb` (owned tables) and one `bnb_raw` (archive copy); chain identity lives only in the database name, the profile and Redis keys; no `chain` column | PROMPT section 0; a constant leading key column removes nothing (playbook 6.7, MEASURED on Solana); SCH-01 | design/DATA_MODEL.md |
| D-S10 | Amounts are raw `UInt256`, gross of fee and tax; price is `Float64` raw per raw unit after fee and tax; decimals applied at the API | 04d, D-10; BSC stable decimals are 18 (MEASURED) so a "6 decimals" assumption would be wrong by 1e12 | design/DATA_MODEL.md |
| D-S11 | Dollar value is fixed on the trade from the previous closed minute's rate; stables are `peg` with a 2 percent depeg guard that switches to `onchain`; one hop only; no rate stays 0 with `usd_source = 'none'` | L9, D-9; IDX-05; the guard is new for BNB (many stables, FDUSD depeg) | design/DATA_MODEL.md |
| D-S12 | Holder exclusions are written down: the token's curve, its pool hooks, its v2 and v3 pool contracts, the chain-wide custodians (v4 `PoolManager`, Infinity managers, Flap portal); `ledger_ok = 0` withholds holder figures for tokens whose transfers do not conserve supply | L34; 172 of 200 matched without the exclusions on Robinhood; BSC has many fee-on-transfer and rebasing tokens | design/DATA_MODEL.md |
| D-S13 | Time is the header `timestamp` as `DateTime` seconds plus `blocks.block_ms` (0 to 999) with `block_ms_known`; order is `(block_number, log_index)`; no row stores milliseconds except `blocks` | CEN-08, CEN-10: 2.2 blocks share a second; trades and bars need seconds only; the millisecond part serves latency measurement and time-based thresholds | design/DATA_MODEL.md |
| D-S14 | The trader rule adds one clause to Robinhood's: a named beneficiary that is a registered pool, pair or manager is replaced by `tx_from` | Multi-hop swaps name the next pair as `to`; without the clause a pair would be shown as a trader. Effect UNMEASURED | design/DATA_MODEL.md |
| D-S38 | No data migration from `pulse_evm`; `bnb` is built from raw; the overlap comparison runs only when production is readable and is reported "not run" until then | no BNB row exists in `pulse_evm` on the test cluster; old rows carry known defects (SCH-04, IDX-06) | design/MIGRATION_MATRIX.md |
| D-S39 | The old BNB lane stays untouched and keeps writing `pulse_evm` until the BNB API and frontend run on `bnb` | D2 ("the old lane stays untouched until retirement"); gives a rollback | design/MIGRATION_MATRIX.md |
| D-S15 | `trades` is `MergeTree` ordered `(token, block_number, log_index)`; no `FINAL` on any read | 23 of 29 reads lead with a token and none with a block or a wallet (section 4.1); events are immutable, so duplicate protection comes from insert tokens, not the engine | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S16 | `trades` and `candles_1m` are partitioned by quarter; closed quarters are merged once to one part (`OPTIMIZE ... PARTITION ... FINAL`, a few days after the quarter ends) | Busy old tokens touch about 34 parts instead of 86 (MEASURED (synthetic): 33 against 95, rows read 22 k against 63 k); a merge of one closed quarter is about 26 GB and 13 minutes; the reorg scan stays under 0.4 GB (section 4.2) | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S17 | `trades` granule 512; skip indexes `bf_token`, `mm_time`, `bf_trader` as on Robinhood | The bloom on `token` removed every part that lacks the token (E3); the floor is parts, not granule size (section 4.3; E4: rows read 22,016 with 33 parts) | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S18 | `tx_hash` stays on `trades` (`FixedString(32)`, no codec) | 44 percent of the row but the explorer link is on every tape row; the lookup alternative saves 17 GB a year and adds a join to a 4-second read | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S19 | Bars: `candles_1m` and `candles_1h` only, no TTL; sub-minute bars come from `trades` | A stored 1 s table is as large as `trades` (section 4.8); no TTL cliff | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S20 | Commit window 5 blocks; insert token `<table>:<start>-<end>:<fork_epoch>`; `non_replicated_deduplication_window = 20000` on every written table including view targets and `token_search`; `deduplicate_blocks_in_dependent_materialized_views = 1` | Same 2.25 s cadence as Robinhood's 2 s; 12.5 h horizon; the T1 failure of Robinhood; R3-1 | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S21 | Commit depth 4 blocks; hash ring 64 blocks; `blocks.hash` 90-day column TTL; a mismatch at or below `finalized` is an incident | Finalized lag 0 to 2 blocks and 0 reorgs in 588 heads (MEASURED); CEN-06 forces one provider for both tags | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S22 | The hot raw tail keeps the logs a decoder selects (swaps, `Sync`, liquidity, creations, Transfers of non-quote tokens) and the transactions that hold a kept non-Transfer log; `input` only for launch transactions; `blocks.log_count` = rows kept, `blocks.total_log_count` = all | 59 M of 111.6 M logs a day have no reader (CEN-05); keeps the export invariant checkable | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S23 | Raw tables and `bnb_raw` are partitioned by `intDiv(block_number, 1000000)` (5.2 days); `bnb_raw` is a bounded window of whole folders, selected logs only; its DDL waits for the archive inventory | MEASURED block rate; 156.9 GiB free; D4 | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S24 | `balances` receives Transfers of every token except verified quote assets; before it is built for every token, a one-day count of Transfers by emitter and of new `(token, holder)` pairs decides: fold all, or fold only registered tokens and rebuild a late-qualifying token from raw by a scoped SQL | 45.3 M transfers a day, unmeasured pair growth (5 to 15 M rows a day, 47 to 140 GB a year); quote assets have no page | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S25 | The fold holds a hot-set registry (tokens and pools active or created in 7 days) and reads misses with one batched `pools` point read per window; boot loads the board's active set; no whole-table registry read | 3 KB per token times 15 to 30 M tokens is 45 to 90 GiB (REF-08) | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S26 | `token_search` is a replacing copy of `token_meta` keyed `(key, kind, token)` with two rows per token, filled by `token_search_mv`; `token_meta` gains `launch_block`, `launch_log_index` | A prefix is a primary-key range (E2); Robinhood's own exit threshold is 5 M tokens | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S27 | Enum values and the always-zero columns `l1_block_number`, `base_fee_wei` stay; only new values are added (`infinity_cl`, `infinity_bin`) | An unused value or an all-zero column costs no compressed bytes; removal touches nine files for nothing | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S28 | Control tables have no TTL; `ingest_log` is partitioned by `intDiv(window_start, 10000000)` | A TTL lost a checkpoint (D13) and version evidence (F09); 168 M `ingest_log` rows a year need a droppable unit | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S29 | `token_board` keeps the 7-day TTL as a storage bound only; the conditional 1-day TTL rule is a lever, not applied | 04k decision 4: expiry must not depend on a product rule; the table is about 100 k rows | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S30 | The tape asks first for a 1-day window, then 30 days, then all time | The window prunes closed quarters (E3: 13 parts to 6; E4: 33 parts to 2, 22,016 rows to 1,024; EB1a: 185,856 rows to 4,096) | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S31 | Reads of a token's whole holder set (HO1) or trader set (TT1) are cached 60 s for tokens above a row threshold and benchmarked first on a synthetic 5 M-holder token | OD-3; costs grow with the set | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S32 | Search requires a prefix of at least 3 characters; address search is a point read | A 1-character prefix matches millions of rows | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S33 | `pools_by_token` is read with `LIMIT 200` and no application cap | REF-07 | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S34 | Boot reads are bounded: `quote_prices_1m` by 7 days; board by 7 days; creations by 7 days | Robinhood's K9 read every row, growing 525,600 rows per asset a year | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S35 | `migrations/clickhouse-bnb/0001_init.sql` is rewritten as final `CREATE`s (no `ALTER`s) and `0002_bnb_quote_seed.sql` is unchanged; any later schema change is `0003` and up | Nothing is applied (MEASURED: no `bnb`, `bnb_raw`, `bnb_scratch` on the test cluster before this work); the file never reached any server | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S36 | `token_meta.launch_block` and `launch_log_index` are written by the enrichment worker from the `tokens` row it already reads | Keeps one writer per table and one owner per fact (the copy is a view) | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S37 | Repair deletes carry a `block_time` bound as well as a block bound | Partition pruning; keeps a reorg repair at 0.1 to 0.4 GB | design/PHYSICAL_SCHEMA_DESIGN.md |
| D-S1 | BNB ships the Robinhood product (11 features R-01..R-11, 9 inherited product decisions) on database `bnb` with no `chain` column; wallet page, tracker and portfolio stay out of scope | PROMPT section 0 and 11; 04k P1..P9 inherited; a constant key column removes nothing (playbook 6.7) | design/REQUIREMENTS.md |
| D-S2 | Three eligibility layers: storage of every swap with a non-quote side, a page per registered token, the board as a WHERE clause | 04k decision 9; reversible; late-qualifying tokens keep complete data | design/REQUIREMENTS.md |
| D-S3 | Decoder priority follows the census share: Pancake v3, v2 forks, Infinity CL, Uniswap v3, v4, Flap, four.meme, Infinity Bin. A venue is "supported" only after its liquidity rule is validated on one real market | CEN-03 (83 to 88 percent undecoded), L26, L31 | design/REQUIREMENTS.md |
| D-S4 | A swap of two quote assets is not stored (it feeds the per-minute rate book); a swap of two non-quote tokens with no verified quote is counted as unplaced and not stored | 28.7 percent of swap events have no non-quote side (MEASURED); a stored row would have no page to serve; counts keep the loss visible | design/REQUIREMENTS.md |
| D-S5 | One trader rule (named beneficiary unless a known router, then `tx_from`), both columns stored, router list version 1 (13 addresses) | L8, 04k decision 3, `bnb_routers.rs` | design/REQUIREMENTS.md |
| D-S6 | Timing constants of section 9.2 replace the Robinhood block-count constants (window 5, depth 4, ring 64, readiness 140 blocks, socket silence 5 s, cold lookback 450) | Measured block interval 0.450 s and finalized lag at most 2 blocks (CEN section 1 and 2) | design/REQUIREMENTS.md |
| D-S7 | Cohort thresholds default to the same time span as Robinhood (5 blocks); the detector and its version are stored with every member | OD-2 open; storing the result with the rule version makes a change free (04k decision 1) | design/REQUIREMENTS.md |
| D-S8 | The test cluster load is bounded to whole recent quarters until more disk is approved | 156.9 GiB free against about 0.5 TB for full history (INF-09, section 10) | design/REQUIREMENTS.md |

## D6 (2026-11-25) Product questions OD-1..3: adopt the design defaults (D0 autonomy)
- OD-1 board eligibility: new stage = launchpad launch, or >=3 trades and >=2 distinct traders in 24 h. Reversible (a WHERE clause).
- OD-2 cohorts: sniper window 5 blocks (2.25 s, same time span as Robinhood's 20 x 0.1 s); bundler rule unchanged, detector_version 1, flagged.
- OD-3 giant tokens: 60 s cache, benchmark HO1/TT1 first; over target -> "not available" (unknown), never 0.
## D7 (2026-11-25) Disk: load only whole recent quarters on ft-1
Full history needs ~0.5-1.0 TB (ESTIMATE); ft-1 has 156.9 GiB free. No new spend (D0 floor): when the backfill arrives, load the newest quarters that fit with 30% headroom; full depth waits for capacity.

## D8 (2026-11-25) BNB fold takes logs from eth_getBlockReceipts, not eth_getLogs
MEASURED 2026-11-25 22:2x: unfiltered `eth_getLogs` over 5 blocks is refused by bsc-dataseed.bnbchain.org (-32005 limit exceeded) and bsc-rpc.publicnode.com (-32701 address required). `eth_getBlockReceipts` works (census used ~5,900 calls). evm-fold fetch_window always calls eth_getLogs (fetch.rs:388-404), so it cannot run on a free BSC RPC. Decision: add a log source `receipts` (logs taken from block receipts) and make it the BNB default; no paid RPC (D0 floor). Cost: ~2 calls per block (block + receipts) = ~4.4 calls/s at 0.45 s blocks, under the 5 rps cap; batched.

## D9 (2026-11-25) Window size change stays REFUSED (REVIEW-1 open question)
A changed ST_EVM_FOLD_WINDOW over a half-written window stays refused (R3-1 guard), not made token-stable. Rationale: refusal is safe and proven by tests (B04B at window 5); a token-stable scheme changes the dedup identity of every insert and would need its own review. BNB window is fixed at 5 by the profile. Reversible later.

## D10 (2026-11-26) Live-only BNB lane discovers pools and tokens on demand; pre-discovery state is "not tracked"
MEASURED on ft-1 (tests/FIRST_RUN_FT1.md): started at the head with an empty registry, the fold stored 5 trades in 220 blocks while the census expects ~146 swaps per 5-block window, because swaps of pools it did not see created are ignored (fold.rs on_v3_swap; RV1-10 limits RPC resolution to anchor pools). The backfill that would seed the registry is parked (D4). Decision: add on-demand discovery: the first swap of an unknown emitter is resolved once over RPC (factory(), token0/token1, fee/tickSpacing per venue), accepted only if the factory is in the BNB venue set, and registers the pool and its token (decimals via eth_call; metadata via the enrich worker). Discovery uses its own rate budget and a negative cache. Correctness rule (L7): a token or pool registered by discovery carries `discovered_at_block`; its holder counts, balances, cohorts and lifetime totals before that block are NOT TRACKED and read as unknown, never as 0, until a backfill fills them. Trades, candles and prices from discovery onward are complete. This is an accepted limitation of the live-only lane, logged in ACCEPTED_LIMITATIONS.md (D0 autonomy).

## D11 (2026-11-26) Merge a task PR only after its own bnb-fold-clickhouse check is green
B12 and G6 were merged by run.py while their ClickHouse check was still pending, and the branch went red (INT-02, INT-03). run.py now waits for the PR's bnb-fold-clickhouse conclusion; a red check relaunches the task with the failure (max 3 attempts), never merges.

## D12 (2026-11-27) Merge gate covers every code-testing workflow
After B28 merged with hood-fold-clickhouse red (INT-04), run.py waits for every non-skipped check of bnb-fold-clickhouse, hood-fold-clickhouse and Check · CI on the task PR, and relaunches the task if any fails. Supersedes the narrower D11 gate.

## D13 (2026-11-27) Accept B28's liquidity_known semantics for both chains (FIX10 #5174)
B28 sets liquidity_known = 1 for a v3/v4 pool once its reserves come from its own folded events. FIX10 kept that for Robinhood too: four fold unit tests now expect 1, DECODER_VERSION 2 -> 3 and the output fingerprint re-pinned; no feature code changed; hood-fold-clickhouse green. Accepted because the new value is truthful (unknown is not zero applies to both chains) and Robinhood has no liquidity floor, so its prices do not change. It IS a Robinhood decoder-output change in shared code: flagged as ROB-01 for the Robinhood lane owner before that lane adopts this code.

## D14 (2026-11-27) Load the BNB history into a dedicated ClickHouse on a 64-vCPU node (Anand: "take some big machine ... utilise 80-90% ... pull very fast")
The other engineer's BNB backfill is complete in Blob (hoodbfd1f2b8/hood-backfill/bsc/v1/, 238.54 GB, handoff doc of 2026-11-27 01:00 UTC). D4 is lifted for the load. Recipe = Base's proven one (base-schema-design D7-1..3, 3.07B rows in ~23 min): dedicated clickhouse-bnb (altinity 25.3.8) in its own namespace `bnb`, own AKS pool ft1chbnb = 1 x Standard_E64ps_v6 (64 vCPU, 512 GB; quota Epsv6 16/350, regional 58/350), 2 TiB Premium SSD; loader = in-cluster Job, one INSERT per (pass, dataset, chunk folder) from the state-file parts list, zero-row parts skipped, range guard, dedup token, ledger. Parallelism raised until the node runs at 80-90% CPU. Never restart a running loader (Base B-RAW-01: duplicates). Scale the node down after the load (as Base did). Cost ESTIMATE about $4-5/h for the node while loading, about $260/month for 2 TiB until right-sized.

## D15 (2026-11-27) BNB raw right-sized after the load (Anand: reduce everything)
After the load and dedup were verified, clickhouse-bnb moved to pool ft1chbnbsm (1 x Standard_D2ps_v6, 2 vCPU, 8 GB) with a 512 GiB Premium SSD (data 191 GiB); the E64ps_v6 pool ft1chbnb and the 2 TiB disk were deleted 14:58 IST. Counts re-checked exact on the small node. A big node returns only for a heavy job (decode) that will use it at 60-70 percent or more.

## D16 (2026-11-27) History decode on a 32-vCPU node, B31 merged without waiting for CI (Anand: "leave this CI and go ahead")
Decode ran on 1 x Standard_E32ps_v6 (256 GiB), 24 trade workers. The registry step (A1) needed up to ~37 GiB and state shards up to ~30-60 GiB, so caps were raised per step (A1 180Gi, C 64Gi). B31 was merged with its test fix pushed but CI unfinished; the test run on caba6ce448 later passed. Result: 668,882,918 trades 39M..135,473,315, 96% priced, all integrity checks pass. Node deleted afterwards.

## D17 (2026-11-28) Gap 135,473,316..head filled by copy + parallel RPC fetch + replay, on Dwellir (paid RPC/WSS from Anand)
The live fold's own catch-up (5-10 blocks/s, serial, one RPC fetch per window) would have taken ~28 h. Instead: 255,230 blocks copied with remote() from the old live db on clickhouse-evm (counts equal); ~435k blocks fetched by 9 parallel pods (scripts/bnb/gapfetch.py, ~100 blocks/s, byte-for-byte equal to live-written rows on a 20-block sample) into bnb.blocks/raw_transactions/raw_logs; folded with ST_EVM_FOLD_MODE=replay REPLAY_SOURCE=own (20-45 blocks/s, single core) in three rounds; then live. Four.meme quotes for the gap launches (12,041) were bulk-read in a side db bnb_fq because replay holds an exclusive writer lease. Dwellir refuses RPC_BATCH=25 ('response too large'); 5 works.

## D18 (2026-11-28) BNB live lane moved to namespace bnb on an E4ps_v6 node; API/enrich repointed; /bsc ingress; FE ft-1-hood wired
bnb-fold (15Gi; ~11 GiB used holding 7.36M tokens) and clickhouse-bnb share 1 x Standard_E4ps_v6 (workload=ft-1-bnblive). The 2-vCPU node is too small for live with full history. ft-1 bnb-api/bnb-enrich read clickhouse-bnb.bnb.svc; ingress t-hood-ft-1.trenchers.ai/bsc -> bnb-api; Vercel preview ft-1-hood got VITE_BNB_API_BASE_URL and was rebuilt (ft-1.trenchers.ai). Token metadata for 7.4M history tokens bulk-filled via Multicall3 (scripts/bnb/metafetch.py, 300/300 equal to enrich rows); 8,026 left to the enrich worker.

## D19 (2026-11-28) DEC-04 closed as by design
four.meme progress is unknown until graduation in LIVE too (refresh_progress computes progress only for Pons curves; four.meme offers/funds are dropped). History matches live. Computing four.meme progress needs _tokenInfos maxRaising/maxOffers per token: a new feature, recorded as FEAT-01, not a defect.
