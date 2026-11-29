# Open items

| Field | Value |
|---|---|
| Purpose | Every defect and finding from every audit, review and agent report; nothing buried |
| Summary | 37 items so far: writer-side audit (34), orchestration gaps (3) |
| Status | IN PROGRESS |
| Owner session | main orchestrator |
| Last updated | 2026-11-25 |
| Sources | audits/CURRENT_SCHEMA_AUDIT.md, audits/INDEXER_CORRECTNESS_AUDIT.md, orchestration setup |
| Open questions | Base block time 0.2 s vs 2 s (B-IDX-18) |
| Next actions | add the other three audits' findings; map each item to a task in build_briefs.py |

State: OPEN (no task yet), TASKED (task id), FIXED (evidence), ACCEPTED.

| Id | Severity | Finding (one line) | Source | State | Task |
|---|---|---|---|---|---|
| B-IDX-01 | critical | Base is an instance of the Robinhood indexer. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-02 | critical | No insert deduplication token on any insert. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-03 | critical | No reorg handling. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-04 | high | Dedup key excludes the transaction. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-05 | high | Checkpoints carry no real hash and nothing checks one on restart. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-06 | critical | Most Base venues are not decoded. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-07 | critical | Pool trades stored with unknown decimals, so they vanish from derived data. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-08 | high | Trader rule is wrong or inconsistent. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-09 | high | Dollars not stored; Base has no on-chain price source. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-10 | medium | L1 fee is not in ClickHouse. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-11 | high | Verified quote table is three assets. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-12 | high | Swaps of unknown pools are skipped and the cursor moves. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-13 | high | No RPC rate limiter. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-14 | medium | Hook cuts are not accounted in indexed swaps. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-15 | high | No liveness or readiness probe on the indexer pod. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-16 | medium | Registry and pool caps are Robinhood-sized. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-17 | high | Cold start and history. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-18 | medium | Block-time constants unverified. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-19 | medium | Many small inserts feed insert-time views. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-20 | medium | Two writers, two dedup rules, one table. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-21 | medium | Tests do not cover the failure modes. | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-IDX-22 | low | Postgres trading tables are shared across chains | INDEXER_CORRECTNESS_AUDIT | OPEN | |
| B-SCH-01 | critical | One database for all chains. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-02 | high | Trades sort key does not match the writer's own reads. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-03 | high | The three views are hand-made and fold every insert block. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-04 | critical (for Base) | Pool trades never reach any derived table. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-05 | high | Eight applied tables have no `non_replicated_deduplication_window`: | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-06 | high | `trades` has no block hash, no transaction index, no sender, no `as_of_block`. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-07 | medium | Unknown shown as zero. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-08 | medium | Retention hides history. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-09 | medium | Duplicated facts (L3). | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-10 | medium | Types and codecs. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-11 | medium | Migration identity problems. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-SCH-12 | high | No raw layer and no pool state. | CURRENT_SCHEMA_AUDIT | OPEN | |
| B-ORC-01 | high | No Base real-ClickHouse CI workflow; run.py still calls `hood-fold-clickhouse.yml` (exists on feat/hood-v3 only) | orchestration setup | OPEN | |
| B-ORC-02 | medium | build_briefs.py has no Base task list yet | orchestration setup | OPEN | |
| B-ORC-03 | medium | BNB program shares hood-bf-vm and ft-1 ClickHouse: risk of contention and accidental cross-touch | orchestration setup | OPEN | |
| B-ARC-01 | critical | Pass 1 archive is a launchpad-only extract (194 addresses, dense:false): no pool swaps, no transfers, no calldata, no L1 fee. Not a replayable archive | INFRASTRUCTURE_AUDIT / ARCHIVE A | PARKED (D3-5) | |
| B-ARC-02 | high | Pass 1 incomplete: 28 of 43 folders complete; 47M has a 39,087-block hole; 48M partial; 49M to 61.68M missing; head now 62.11M | ARCHIVE A | PARKED (D3-5: other engineer backfilling all data) | |
| B-ARC-03 | medium | No manifest.json for base/v1/pass1; Robinhood scripts need one (state/*.json has parts, rows, sha256) | ARCHIVE A | OPEN | |
| B-ARC-04 | medium | Block timestamps stored as binary in Parquet; verify decode | ARCHIVE A | OPEN | |
| B-ARC-05 | high | Archive has one copy only and the read SAS expires 2026-12-08; protect, never overwrite | INFRASTRUCTURE_AUDIT | OPEN | |
| B-INF-01 | high | No Base RPC provider, secret or rate limit configured anywhere (L15 unaddressed) | INFRASTRUCTURE_AUDIT | OPEN | |
| B-INF-02 | medium | base, base_raw, base_scratch do not exist on ft-1 ClickHouse (149 of 540 GB free; robinhood_raw holds 317 GiB) | INFRASTRUCTURE_AUDIT | OPEN | |
| B-INF-03 | low | hood-bf-vm running with no job (cost); shared with BNB program, so not ours to stop | INFRASTRUCTURE_AUDIT | OPEN | |
| B-INF-04 | low | Storage account wbf24259c712d (container epochs) and snapshot wbf-base-snap: owner and purpose unknown, not listable | INFRASTRUCTURE_AUDIT | OPEN | |
| B-INF-05 | medium | ft-1 ClickHouse restarted and robinhood looks mid-rebuild: another session is active there; contention risk | INFRASTRUCTURE_AUDIT | OPEN | |
| B-IDX-18 | medium | RESOLVED by measurement: blocks are 0.2 s (evidence/phase0/block-time-2026-11-25.txt); safe depth 8 = 1.6 s, sniper window 10 blocks = 2 s | measurement | FIXED (fact) | |
| B-INH-01 | high | evm-fold replay and backfill build windows without transactions, so historic pools are named by hook only (foldv3/replay.rs:283, backfill.rs:418 on feat/hood-v3) | ROBINHOOD_LESSONS | OPEN | |
| B-INH-02 | critical | evm-fold is hard-wired to Robinhood: no chain profile, default db `robinhood`, Pons/Flap venues, 58-asset quote list and 16 routers Robinhood-only | ROBINHOOD_LESSONS | OPEN | |
| B-INH-03 | high | Full token and pool registry held in memory (fold.rs:942, verified) vs 3Gi pod limit; 6.7 GiB MEASURED at 2.2M tokens on Robinhood; Base registers about 3,890 v4 pools a day | ROBINHOOD_LESSONS | OPEN | |
| B-INH-04 | medium | Backfill and replay leave cohorts unknown and v3/v4 liquidity not tracked for history | ROBINHOOD_LESSONS | OPEN | |
| B-INH-05 | high | Trading path reads at most 8 v4 pools per token (st-api/src/hood/adapters.rs:48 MAX_POOLS_READ=8, verified); Q01: 48.7% of Robinhood trades are in tokens above it | ROBINHOOD_LESSONS | OPEN | |
| B-INH-06 | low | Month merge is a manual loop, not a job | ROBINHOOD_LESSONS | OPEN | |
| B-INH-07 | high | ClickHouse CI workflow triggers only on robinhood and feat/hood-v3; branch protection off | ROBINHOOD_LESSONS | OPEN | |
| B-INH-08 | medium | ST_EVM_FOLD_RAW_ALL_LOGS and receipts default off; export to Blob never run against Blob | ROBINHOOD_LESSONS | OPEN | |
| B-INH-09 | medium | Tested on ClickHouse 25.3; production is 24.8 | ROBINHOOD_LESSONS | OPEN | |
| B-INH-10 | medium | Live path 6-hour reliability, Redis outage, socket drop and deep reorg tests never done | ROBINHOOD_LESSONS | OPEN | |
| B-INH-11 | low | Schema generator build_schema.py and robinhood_raw DDL are in no repo | ROBINHOOD_LESSONS | OPEN | |
| B-INH-12 | high | 15 files edited on both Base and feat/hood-v3: bringing evm-fold to Base needs real conflict work | ROBINHOOD_LESSONS | OPEN | |
| B-INH-13 | high | Robinhood window and commit depth (20 blocks = 2 s at 0.1 s) must not be copied; Base is 0.2 s per block | TRANSFERABILITY_MATRIX | OPEN | |
| B-QRY-01 | high | Board reads 7 days of all trades with FINAL plus whole tokens, holders, token_holders, image_mirror: 8.4M rows, 54 s cold vs 10 s limit (MEASURED on Robinhood proxy) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-02 | high | Token header pulse_token uncached, reads whole token life; run by /overview, /holders, /top-traders | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-03 | high | Holders and top traders hash a token's whole trade history to enrich 100-200 rows; no per-token state | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-04 | high | Read floor days x parts x 8192 rows (daily partitions): 170k-260k rows for an 8-trade token (MEASURED proxy) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-05 | medium | dev_tokens scans whole tokens twice per call; /top-traders calls it only to find the deployer | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-06 | medium | search scans whole tokens dimension per distinct query | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-07 | medium | /tokens/{t} builds tok_lite and mir over the whole chain before joining (not measured) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-08 | medium | Candle ladder and trader_daily empty without population marker; charts always fall back to trades; MVs ignore tombstones and double-count retries | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-09 | medium | Base SQL needs migrations 0196/0197; cluster tokens lacks those columns: reader fails Code 47 (MEASURED) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-10 | medium | Trading POOLS_OF_TOKEN_SQL scans chain pools per quote; key (chain, pool_id), no token key | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-11 | low | SETTINGS inside search SQL contradicts module readonly rule (verify) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-QRY-12 | low | /tokens/{t}/trades allows LIMIT 1000 with FINAL and has no caller | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-API-01 | high | No Base read route deployed or wired; evm-api one chain per process with Base commented out; frontend has no Base page | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-API-02 | medium | st-ws-server relays only robinhood by default; Base silent unless extra-chains env lists it | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-API-03 | medium | About 125 statements a minute per open tab (ESTIMATE): unbounded read cost at Base scale | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-API-04 | medium | No reorg correction frame and no pending-trader state on the live push | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-API-05 | low | /tokens/{t}/trades route has no frontend caller and allows 1000 rows | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-TRD-01 | medium | Quote max_network_fee_wei omits Base L1 fee while balance check and settled gas include it | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-TRD-02 | low | With a fee transfer the L1 bound is counted twice (over-reserves balance) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-TRD-03 | low | Follower settles only the trade tx; fee transfer gas and L1 fee not recorded | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-TRD-04 | medium | Pool scan per quote; token with more than 8 pools refused (48.7% of Robinhood trades); same as B-INH-05 | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-TRD-05 | low | l1_fee_wei NOT NULL DEFAULT 0 cannot tell not-landed from no-L1-fee (unknown as zero) | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-TRD-07 | low | LISTING_SQL decides graduation from graduated_block > 0; no writer set it on Robinhood; check Base | QUERY_WORKLOAD_AUDIT / API_AND_FRONTEND_AUDIT | OPEN | |
| B-P01-01 | low | BSC and Base quote rows have empty names except native; read name() on chain when seeding (P01 follow-up) | status/P01.json | OPEN | |
| B-P02-01 | low | Fold chain profile is process-global, set once at start of run(); two chains in one process would collide. Fine for one chain per pod; document | P02 summary | OPEN | |
| B-P08-01 | medium | P08 pins clickhouse-base 0002 quote seed to BASE_QUOTE_ASSETS (3 assets); P06 extends the list: needs a new 0003 seed migration or the pin test fails. Watch P06 merge | status/P08.json | TASKED | P14 |
| B-P04-01 | high | Fold on Base selects no Transfer logs: no balances or holders for Base tokens | status/P04.json | TASKED | P12 |
| B-P04-02 | medium | Flaunch and Virtuals launches not decoded (no verified event layout) | status/P04.json | TASKED | P13 |
| B-P04-03 | low | Fold tokens row has no name/symbol and no launch_known column; launch known = launchpad asset_kind + launch event row (R-04 met by convention) | status/P04.json | OPEN | |
| B-P09-01 | high | PRE-EXISTING, all EVM chains: no code path creates an OrderKind::Fee order, so the platform fee transfer is never sent; evm_fee_ledger rows stay owed (fee revenue not collected). Outside Base data scope; reported to Anand | status/P09.json | OPEN | |
| B-P06-01 | medium | Unpriced trade stores usd_per_quote_raw Float64 0.0 (flag usd_source none): unknown as zero | status/P06.json | TASKED | P14 |
| B-P06-02 | medium | No depeg check: stables pegged unconditionally | status/P06.json | TASKED | P14 |
| B-P06-03 | medium | onchain_quotes unregistered-pool ETH path uses Robinhood WETH/USDG constants: never fires on Base | status/P06.json | TASKED | P14 |
| B-P06-04 | low | USD pool ranking sampled 1,200 blocks (public RPC getLogs limit); DEGEN and ZORA ranking gaps small | status/P06.json | OPEN | |
| B-F01-01 | medium | F01 merged with tsc errors (import inside react import) and stale tests; frontend PRs into base-v3-fe had no check. FIXED by #13616; Hood FE checks now trigger on base-v3-fe | orchestrator | FIXED (run 45638257596) | |
| B-P13-01 | medium | 8 older Flaunch hook versions and 1 older Virtuals bonding contract not registered: launch topics unverifiable over public RPC (archive ranges refused). Verify against the other engineer's backfill (D3-5) | status/P13.json | PARKED (needs archive) | |
| B-P13-02 | medium | Virtuals curve trades and graduation not decoded; FPair recorded as curve only | status/P13.json | OPEN | |
| B-P13-03 | low | Flaunch creator is the zap contract (tx.to), not the user | status/P13.json | OPEN | |
| B-P13-04 | low | st-evm-core launchpads.rs lists virtuals as Unknown/Unproven and has no flaunch entry | status/P13.json | OPEN | |
| B-P12-01 | high | Base restart guard: token first registered in the window in doubt loses its Transfer balance rows (guard reads registry before folding; later insert dropped by dedup token) | status/P12.json | TASKED | P16 |
| B-P12-02 | medium | Base launchpad custody contracts (lockers, Zora/Doppler/Flaunch/Virtuals holders of supply) counted as holders | status/P12.json | TASKED | P16 |
| B-P12-03 | low | Fee-on-transfer and rebasing tokens: balances from Transfer events drift from balanceOf (same as Robinhood) | status/P12.json | OPEN | |
| B-P12-04 | low | Registered-token Transfer volume per window not measured (upper bound 11,640 per 1,000 blocks); measure on the test cluster | status/P12.json | OPEN | |
| B-W-01 | critical | Two unlisted Slipstream-style factories (0x9cb22058..., 0xf8f2eb49...) carry a large share of the about 47 percent Slipstream-style swaps; not decoded. Venue must come from pool factory | BASE_CHAIN_WORKLOAD | TASKED | P17 |
| B-W-02 | high | Known routers explain 19 percent of swaps; 76 percent via unlisted contracts; tx.from = recipient only 8.9 percent: router-list trader rule insufficient | BASE_CHAIN_WORKLOAD | TASKED | P18 |
| B-W-03 | medium | 2 L1 deposit txs per block (9 percent of tx rows) must be excluded from trade and trader paths | BASE_CHAIN_WORKLOAD | TASKED | P18 |
| B-W-04 | high | Public RPC cannot do live ingest or backfill: mainnet.base.org refuses eth_getLogs (429); publicnode needs address filter, follows head at 1-2.5 blocks/s vs 5 needed. Testing live lane needs another source | BASE_CHAIN_WORKLOAD | OPEN (D3-6) | |
| B-W-05 | medium | Block time switched 2 s -> 0.2 s on 2026-11-05 18:00:01 UTC (block 53,556,127): block-number backfill folders unequal (23 days vs 55.6 h per 1M blocks); window/sniper settings must be in seconds for history before the switch | BASE_CHAIN_WORKLOAD | OPEN | |
| B-W-06 | low | doppler::AIRLOCK module constant emits 0 Create on Base; fold uses BASE_DOPPLER_AIRLOCK from profile (verified OK); keep decoders reading the profile | BASE_CHAIN_WORKLOAD | FIXED (verified base_launch.rs:287) | |
| B-D-01 | critical | Trading reads Q24/Q25 hard-coded to database robinhood, v4 only, LIMIT 9: Base trading path cannot find pools | design/QUERY_DESIGN.md | TASKED | P21 |
| B-D-02 | high | Board Q01 with Robinhood stage rules lists newest dead pools on Base; needs B1-Base with 0007 flags | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-03 | medium | marks_sql about 36M rows / 2.4 s on busiest token with wide window: bound window in seconds | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-04 | medium | holders_sql/top_traders_sql about 1.3 GB memory at 3M traders: optimize_aggregation_in_order in reader profile | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-05 | medium | creator_tokens_sql: zap creators 100k+ rows, mixed ORDER BY full sort | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-06 | medium | search: spam outranks real token, 1-letter prefix explodes join: two-step bounded, min prefix 2 | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-07 | low | EARLY_BUYS_READ 2,000 too low for Base: 10,000 | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-08 | high | Fold boot reads K7/K8 load whole registry (6.7 GiB on Robinhood vs 3Gi pod): active-set read (R-23) | design/QUERY_DESIGN.md | TASKED | P20 |
| B-D-09 | medium | All-unpriced candle bar returns zero price (fixed by 0008 usd_trades) | design/QUERY_DESIGN.md | TASKED | P19 |
| B-D-10 | medium | Zora content coins quoted in creator coins: no verified quote side, no trade written (unverified) | design/QUERY_DESIGN.md | TASKED | P22 |
| B-D-11 | medium | Flap curve trades on Base not decoded (6.1k logs/day) | design/QUERY_DESIGN.md | TASKED | P22 |
| B-P17-01 | low | Factories 0x9cb22058 (slipstream-like-a, 43.8 percent of v3-style swaps) and 0x70fe4a44 named by behaviour, not verified source | status/P17.json | OPEN | |
| B-P21-01 | high | Trading engine (ExecRoute) routes only v4, curve and Flap: Base tokens on v2/v3/Aerodrome/Slipstream not tradable. Frontend must show 'not tradable here' (D5-1); engine routing is later work | status/P21.json | OPEN (D5-1) | |
| BR-01 | high | see review/REVIEW-1-design.md BR-01 | REVIEW-1-design | TASKED | P19 |
| BR-02 | high | see review/REVIEW-1-design.md BR-02 | REVIEW-1-design | TASKED | P20 |
| BR-03 | high | see review/REVIEW-1-design.md BR-03 | REVIEW-1-design | TASKED | P20 |
| BR-04 | high | see review/REVIEW-1-design.md BR-04 | REVIEW-1-design | TASKED | P20 |
| BR-05 | high | see review/REVIEW-1-design.md BR-05 | REVIEW-1-design | TASKED | P20 |
| BR-06 | high | see review/REVIEW-1-design.md BR-06 | REVIEW-1-design | TASKED | P23 |
| BR-07 | high | see review/REVIEW-1-design.md BR-07 | REVIEW-1-design | OPEN | measure reorgs 6h+ on ft-1 (phase 8); commit depth stays 1.6 s, reorg repair exists |
| BR-08 | medium | see review/REVIEW-1-design.md BR-08 | REVIEW-1-design | TASKED | P19 |
| BR-09 | medium | see review/REVIEW-1-design.md BR-09 | REVIEW-1-design | TASKED | P19 |
| BR-10 | medium | see review/REVIEW-1-design.md BR-10 | REVIEW-1-design | TASKED | P20 |
| BR-11 | medium | see review/REVIEW-1-design.md BR-11 | REVIEW-1-design | TASKED | P23 |
| BR-12 | medium | see review/REVIEW-1-design.md BR-12 | REVIEW-1-design | TASKED | P20 |
| BR-13 | medium | see review/REVIEW-1-design.md BR-13 | REVIEW-1-design | OPEN | closed-month merge job, phase 12 runbook |
| BR-14 | medium | see review/REVIEW-1-design.md BR-14 | REVIEW-1-design | TASKED | P19 |
| BR-15 | medium | see review/REVIEW-1-design.md BR-15 | REVIEW-1-design | TASKED | P20 |
| BR-16 | medium | see review/REVIEW-1-design.md BR-16 | REVIEW-1-design | TASKED | P19 |
| BR-17 | medium | see review/REVIEW-1-design.md BR-17 | REVIEW-1-design | TASKED | P19 |
| BR-18 | medium | see review/REVIEW-1-design.md BR-18 | REVIEW-1-design | OPEN | re-estimate from ft-1 live data |
| BR-19 | low | see review/REVIEW-1-design.md BR-19 | REVIEW-1-design | OPEN | count quote-to-quote separately in checks |
| BR-20 | low | see review/REVIEW-1-design.md BR-20 | REVIEW-1-design | TASKED | P19 |
| BR-21 | low | see review/REVIEW-1-design.md BR-21 | REVIEW-1-design | FIXED | ft-1 is 25.3.8.10042.altinitystable (MEASURED 2026-11-25), matches CI 25.3 |
| BR-22 | low | see review/REVIEW-1-design.md BR-22 | REVIEW-1-design | ACCEPTED | harmless, revisit in benchmark |
| BR-23 | low | see review/REVIEW-1-design.md BR-23 | REVIEW-1-design | OPEN | revisit if creator coins become quotes |
| BR-24 | low | see review/REVIEW-1-design.md BR-24 | REVIEW-1-design | OPEN | define in DATA_MODEL |
| B-P22-01 | low | Base Flap launch path tested with a pre-registered token only (no real Base launch found in readable range) | status/P22.json | OPEN | |
| B-P22-02 | low | Zora content-coin priced path (creator coin with USD price) has no real Base fixture | status/P22.json | OPEN | |
| B-P22-03 | medium | aerodrome.rs not cargo-fmt clean on feat/base-v3: integration fmt check fails until fixed | status/P22.json | OPEN (FIX1 scope) | FIX1 |
| B-P18-01 | medium | Replay windows carry no transaction rows: tx.to and tx type unknown on replay, deposits not excluded and tx.to signal missing there. Needs raw_transactions in replay windows (archive work, parked D3-5) | status/P18.json | OPEN | |
| B-FIX1-01 | critical | live.rs:1173 v4::decode_swap accepts only Robinhood PoolManager: live push ignores every Base v4 swap (fold path fixed by FIX1) | status/FIX1.json | TASKED | P24 |
| B-FIX1-02 | high | FIXED by FIX1: fold ignored Base v4 swaps (decode_initialize/decode_swap Robinhood-only); P03 fixture test was red until FIX1 | status/FIX1.json | FIXED (task CI 45651544989) | FIX1 |
| B-P19-01 | high | R-01 not implemented: add_pool registers every pool token at creation (3,068 pools/day MEASURED) | status/P19.json | TASKED | P25 |
| B-P19-02 | low | Design's raw_logs bloom index must take a number after 0010 (0010 = dedup window 100000) | status/P19.json | OPEN | |
| B-P24-01 | high | read_v3 chain_custodians excludes only Robinhood PoolManager; Base PoolManager shows as top holder; read process never sets active chain | status/P24.json | TASKED | P27 |
| B-P24-02 | high | st-evm-core v4_fill.rs and universal_router.rs Leg::of hard-code Robinhood POOL_MANAGER, UNIVERSAL_ROUTER, WETH (money path) | status/P24.json | TASKED | P26 |
| B-P26-01 | high | Base Flap trade route derives the pair from Robinhood WETH (route.rs:234, routes/mod.rs:101); Flap Portal IS on Base (P22). Money path | status/P26.json | FIXED (refused until proven, PR #5062; integ build pending) | P28 |
| B-P26-02 | low | Quote response target shows Robinhood Universal Router on Base (display only) | status/P26.json | FIXED (PR #5062; integ build pending) | P28 |
| B-P26-03 | low | P26 could not run eth_getCode; orchestrator verified 7 Base addresses have code (evidence/phase5/base-addresses-getcode-2026-11-25.txt) | orchestrator | FIXED | |
| B-FIX2-00 | high | Integration build RED at d448b93 (run 45654983544): live::tests::the_live_task_cannot_reach_the_clickhouse_writer fails (live.rs:2971) | integ build | TASKED | FIX2 |
| B-P28-01 | medium | Enabling Base Flap trading needs together: a Base fork test in CI (BASE_FORK_RPC_URL), BASE_FLAP_FORK_PROVEN=true, and flap_listed_on for Base | status/P28.json | OPEN | |
| B-P20-01 | high | CROSS-PROGRAM (Robinhood): token_trader_stats received_quote_raw = toUInt256(quote - fee - tax) wraps to about 2^256 when fee+tax > quote. Fixed for Base by clickhouse-base 0011; Robinhood (feat/hood-v3, robinhood db) still has it. Report to Robinhood program | status/P20.json | OPEN (Robinhood owner) | |
| B-P20-02 | medium | Reader settings sent as URL params; a readonly=1 ClickHouse user refuses them. At deploy create base reader user with readonly=2 or put settings in its profile | status/P20.json | OPEN (deploy step) | |
| B-P20-03 | low | Shared statements also changed for Robinhood on feat/base-v3 (D1 order, EB1 10,000, S1 ranking, min prefix 2, M1 ifNull and 7-day bound); feat/hood-v3 untouched | status/P20.json | ACCEPTED (strictly better) | |
| B-P20-04 | medium | No statement measured on ft-1 yet (BM-2, BM-3, BM-6, BM-7); rows-read are ESTIMATES | status/P20.json | OPEN (phase 7 benchmarks) | |
| B-FIX3-00 | medium | Integration RED at 063a5b2 (run 45658466015): clippy type_complexity in st-indexerd-evm lib test blocks compile | integ build | FIXED (PR #5076, task CI 45676367948 green; test changes reviewed by orchestrator, not weakened) | FIX3 |
| B-P25-01 | low | Pool liquidity events and v2 Sync before a non-launchpad token's registering swap are not folded (by R-01 design); daily registered-token count is a range, not measured | status/P25.json | OPEN | |
| B-FIX3-01 | low | base_schema_from_count error text says migrations 0005 to 0009; BASE_SCHEMA_COLUMNS now includes 0011 | status/FIX3.json | OPEN | |
| B-FIX4-00 | high | Real ClickHouse gate RED at 9275cf3 (run 45680581973): migrations/clickhouse-base/0011_trader_stats_known.sql fails on 25.3: Code 386 no supertype for UInt256 and Int256 (P20 checked net in token_trader_stats view); all base-schema harness tests fail after it | integ build | TASKED | FIX4 |
| B-R01-00 | high | ClickHouse gate red after FIX4 (run 45684363789): 5 causes: schema-equality test outdated, NULL fingerprint hash (8 tests), quote seed v2 does not remove dropped asset, correction refill 20 vs 21 columns, migrations not idempotent (0001 after 0004 argMin Nullable) | ClickHouse gate | FIXED 5 of 5 (PR #5092; gate run 45687322585: robinhood 36/36, base 35/36) | R01 |
| B-R01-01 | high | Restart on a window touching an inactive token: token_state differs from a clean run (same 5 rows, different hash) under the on-demand registry (BR-15). Balances match | status/R01.json ROOT CAUSE: launch mint balance row stored twice after restart (guard sent nothing, so its dedup token was never held; balances_first_registered and commit insert both kept); supply_raw 2.005e27 vs 1.005e27 | FIXED (PR #5105, ClickHouse gate green on head) | R02 |
| B-DEP-01 | medium | Production needs a dedicated readonly=2 ClickHouse user for base-api with SELECT on base.* only (ft-1 uses shared evm creds, D6-2) | deploy | OPEN (phase 12) | |
| B-DEP-02 | high | Cold start from head: fold knows no pre-existing pool, skips almost all swaps (1,114 v4 swaps, 1 Initialize, 0 trades in 1,080 blocks MEASURED) | ft-1 | TASKED | P29 |
| B-DEP-03 | high | Free RPC throughput 3 blocks/s vs 5 needed: test lane lags head; latency/head-lag unmeasurable without paid RPC | ft-1 | OPEN (D6-3, phase 12) | |
| B-DEP-04 | high | /base/board 502 on ft-1 (legacy pulse_evm statement on database base, Code 47); frontend trenches page calls it | ft-1 api probe | FIXED in code (PR #5120, integ GREEN fdd788f run 45765633573); re-probe on ft-1 after redeploy | P30 |
| CR-01 | high | see review/REVIEW-2-code.md CR-01 | REVIEW-2-code | TASKED | R03 |
| CR-02 | medium | see review/REVIEW-2-code.md CR-02 | REVIEW-2-code | FIXED (PR #5122, ClickHouse gate 45766804587 36/36 both schemas) | R04 |
| CR-03 | medium | see review/REVIEW-2-code.md CR-03 | REVIEW-2-code | FIXED (PR #5128, task CI 45770063041) | R05 |
| CR-04 | medium | see review/REVIEW-2-code.md CR-04 | REVIEW-2-code | FIXED (PR #5122, ClickHouse gate 45766804587) | R04 |
| CR-05 | low | see review/REVIEW-2-code.md CR-05 | REVIEW-2-code | FIXED (PR #5128); sibling B-R05-01 -> R06 | R05 |
| CR-06 | low | see review/REVIEW-2-code.md CR-06 | REVIEW-2-code | FIXED (PR #5128) | R05 |
| CR-07 | low | see review/REVIEW-2-code.md CR-07 | REVIEW-2-code | TASKED | R03 |
| CR-08 | low | see review/REVIEW-2-code.md CR-08 | REVIEW-2-code | FIXED (PR #5128) | R05 |
| CR-09 | low | see review/REVIEW-2-code.md CR-09 | REVIEW-2-code | ACCEPTED | ACCEPTED for ft-1 test (236 GiB free MEASURED); watch disk |
| CR-10 | low | see review/REVIEW-2-code.md CR-10 | REVIEW-2-code | TASKED | R03 |
| B-P29-01 | high | Full pool seed needs archive getLogs: free RPCs cap ranges at 10-100 blocks; seed older pools from the archive (D3-5) | status/P29.json | OPEN (archive) | |
| B-P29-02 | low | P29 note that Base time is not genesis + 2 s/block is expected: two eras (D3-7); block 62,000,000 timestamp matches genesis + 53,556,127*2 s + rest*0.2 s | orchestrator | CLOSED (not a defect) | |
| B-R04-01 | low | tx_from still stored as zero bytes when unknown (replay windows lack raw_transactions, B-P18-01); trader is marked unknown (step 5) so reads are correct; fix with archive/replay work | status/R04.json | OPEN | |
| B-R05-01 | medium | Restart guard main balances insert lands before raw_logs if first attempt stopped after blocks; reorg undo then leaves orphan balance rows (CR-05 sibling) | status/R05.json | FIXED (PR #5132, ClickHouse gate green both schemas) | R06 |
| B-R05-02 | low | Curve miss cache (CR-03) has no ClickHouse test of its own (unit test of candidates only) | status/R05.json | OPEN | |
| B-FIX5-00 | medium | Integration RED at 5f61ec2 (run 45771956768): 6 http_server/read_v3 unit tests fail after R03 (route/statement expectations) | integ build | TASKED | FIX5 |
| B-R06-01 | low | Question: re-fold after reorg undo with same fork epoch would be dropped by the undo's in-doubt token. VERIFIED SAFE: repair_reorg always continues with epoch + 1 and resets the checkpoint to it (run.rs:1007, origin/feat/base-v3), and tokens carry the epoch | orchestrator | CLOSED (verified) | |
| B-CHK-01 | high | ft-1 data check: Clanker launch-tx swap (before the launch event in the same tx) stored in trades but missing from token_state (trades 0 vs 1) and holders (one short) for 2 of 22 Clanker tokens; venue unknown | data checks 2026-11-26 | VERIFIED on ft-1 live data 2026-11-27 (evidence/phase8/data-checks-fixed-image-2026-11-27.txt) | R07 |
| B-CHK-02 | high | 47 Flap curve trades have trader_step 'unset' (the Flap path does not set the Base rule step) | data checks 2026-11-26 | TASKED (same cause as B-CHK-04) | R11 |
| B-CHK-03 | low | Seed range D6-5 was after the fold position (orchestrator mistake): seeded pools only help pools created before the fold's start; rows are correct and deduplicated | orchestrator | ACCEPTED | |
| B-R07-01 | high | Real ClickHouse CI harness runs only the Robinhood chain profile (process-global): Base fold logic never ran on real ClickHouse in CI; base-schema 36/36 = Base schema + Robinhood logic | status/R07.json | FIXED (PR #5140: tests/fold_clickhouse_base.rs gate step; mutants proven) | R08 |
| B-R07-02 | high | FIXED by R07: every Base v4 pool got venue 'unknown' (on_v4_initialize used Robinhood-only classify_v4_launch) | status/R07.json | FIXED (PR #5136; verify on ft-1 after redeploy) | R07 |
| B-R07-03 | low | replace_first_pool change also affects Robinhood Flap launches after a first-pool Initialize in the same tx: a swap between them is now counted (was dropped) | status/R07.json | ACCEPTED (more correct) | |
| B-R08-01 | high | Base-profile real ClickHouse gate: restart on Clanker launch window (block 62,286,851) leaves token_state/token_board content different from a clean write | status/R08.json | FIXED (PR #5144; ClickHouse gate all 3 steps green run 45812641025); also fixed a second double-write: guard and fold both stored first-registered balance rows (52 vs 46) | R09 |
| B-R08-02 | medium | FIXED by R08: Base restart on o1 launch window wrote an extra pool_created event (run 45798618610) | status/R08.json | FIXED (PR #5140) | R08 |
| B-R08-03 | medium | No real fixtures for Aerodrome v2, Slipstream, PancakeSwap v3 in the Base-profile gate | status/R08.json | FIXED (PR #5154) | R10 |
| B-T-01 | info | Restart test PASS on ft-1 (force kill mid-window): contiguous, no duplicates, trades = logged | evidence/phase8/restart-test.txt | VERIFIED | |
| B-CHK-04 | high | My first router check (C6) was broken (`AND 0`, always 0) and reported as PASS. Corrected check: 80 of 5,679 trades store a contract as trader, all Flap curve trades, step 'unset', 5 contracts ...6666 (212 bytes code). The 3 'router-like' addresses of a second heuristic are EOAs (no code): false positive | ft-1 check 2026-11-26 | TASKED | R11 |
| B-DEP-05 | high | Migration 0012 (trader_step 'unknown') was not applied on ft-1 although the running image writes it: applied 2026-11-26 17:07 IST (Enum8 verified) | doc agent finding | FIXED | |
| B-OPS-01 | info | Fixes tracker entry logged: https://ops.trenchers.ai/fixes-tracker?fix=cmwxhcuta0j7op824n8a1zrtg (check 2026-12-10; snooze if Base not on production) | orchestrator | LOGGED | |
| B-R09-01 | low | R08 edge (first-trade registration, second pool, later launch in the same window) covered by rule but not by a fixture | status/R09.json | OPEN | |
| B-T-02 | medium | First reorg watch (16:53-22:25) measured nothing: mainnet.base.org returns 403 to Python's default User-Agent and the script swallowed it (0 blocks, 0 rechecks). Fixed (generic UA, progress every 60 loops, exits if 0 blocks in 5 min) and restarted 22:31 IST for 6 h | orchestrator | FIXED; watch running | |
| B-T-03 | info | Laptop sleep paused all local work 17:43-22:25 IST (sessions, master, watcher); everything resumed by itself; integration GREEN at bd37b65 (run 45817618937) logged on resume | orchestrator | NOTED | |
| B-R10-01 | medium | FIXED by R10: Base restart defect with Aerodrome v2 Sync for a token registered later in the window (skip Sync before registration) | status/R10.json | FIXED (PR #5154, gate run 45869711680) | R10 |
| B-R10-02 | medium | When tx.to is unknown (test windows without tx rows), a bot contract that is swap recipient and tx.to is named trader; live windows carry tx rows. Verify with the corrected C6 check after redeploy | status/R10.json | OPEN (verify on ft-1) | |
| B-R10-03 | low | aerodrome.rs doc comment says PoolCreated at block 61,999,082; actual 61,741,034 | status/R10.json | OPEN | |
| B-RAW-01 | medium | Loader restarts (orchestrator, to raise parallelism 12->20->48) left INSERTs running server-side; retries wrote some blocks again: 829,769 same-pass duplicate log keys in v4swaps, 65,409 in poolswaps_g10. Exact key copies; ReplacingMergeTree collapses them; OPTIMIZE FINAL run per partition. Runbook: never restart a running loader; KILL its queries first | evidence/phase6/verify-base-raw.txt | FIXING (OPTIMIZE FINAL) | |
| B-R13-01 | low | Bankr label reads tx calldata; base_raw has only the 4-byte sighash, so historic Bankr launches stay labelled doppler (live ones get bankr). Fix later: fetch calldata of Airlock create txs for a top-up | status/R13.json | ACCEPTED (history) | |
| B-R13-02 | low | Feel.cash, Stonx and Pools Instant/CCA not labelled: no provable launch on Base | status/R13.json | ACCEPTED | |
| B-DEC-01 | high | History replay is bound by per-key ClickHouse lookups (balances point queries 330/s, node 19 percent CPU): about 70 h for full history | decode trials 2026-11-27 | TASKED | R14 |
| BR-07 | high | Reorg evidence was 959 blocks over ~3 min. MEASURED 2026-11-27: 0 replaced in 24,227 head blocks over 6 h (45,656 rechecks) plus the live fold's reorg_log on Dwellir; commit depth 1.6 s kept, reorg repair code exists and is tested in CI | evidence/phase8/reorg_watch.jsonl | VERIFIED (sample) | |
