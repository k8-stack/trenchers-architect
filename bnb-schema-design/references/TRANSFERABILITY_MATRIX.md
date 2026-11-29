# Transferability matrix: Robinhood and Solana lessons for BNB Chain (id 56)

| | |
|---|---|
| Purpose | For every lesson in `ROBINHOOD_LESSONS.md` (L1 to L40) and `SOLANA_LESSONS.md` (S1 to S21): applies directly, needs adapting, or must not be copied to BNB, and why; plus which `feat/hood-v3` code is chain-generic and which is Robinhood-specific |
| Summary | Most method and mechanism lessons apply directly; anything expressed in blocks, in a month of data, or in Robinhood venues needs adapting; nine items must not be copied as written (section 4) |
| Status | COMPLETE |
| Owner session | BNB step zero (reference reading) |
| Last updated | 2026-11-25 |
| Sources | `ROBINHOOD_LESSONS.md`, `SOLANA_LESSONS.md`, PROMPT sections 1 and 4, code at `origin/feat/hood-v3` `e323b7d64e` |
| Open questions | Every BNB fact below marked UNVERIFIED comes from general knowledge, not from this repository or the chain, and must be measured in phase 0 to 2: block time (PROMPT says sub-second), timestamp resolution, finality and reorg depth, log volume per block, PancakeSwap v2/v3 event signatures, four.meme contract and events, quote assets and their decimals, the number of pairs and tokens, tax and rebasing token share. |
| Next actions | Phase 0 measures the UNVERIFIED items; phase 1 diffs `origin/robinhood...origin/BNB`; phase 4 turns each "adapt" row into a design decision with evidence |

Ratings: **DIRECT** copy the mechanism; **ADAPT** keep the idea, re-derive the numbers or the rule from BNB data; **NO** do not copy as written.

## 1. BNB differences that drive the ratings

| BNB property (from PROMPT section 1) | Effect | Label |
|---|---|---|
| High volume, 10x or more than Robinhood | Part sizes, merge time, raw size, registry memory, backfill time and the balances ledger all scale; month partitions and "fold every ERC-20 transfer" must be re-checked. Robinhood loaded 2.76 B selected logs in 2 h 05 min on 16 vCPU | ESTIMATE of direction only; measure |
| Sub-second blocks (Robinhood about 0.1 s; BNB value UNVERIFIED, PROMPT says measure) | Anything counted in blocks changes meaning in seconds: window 20 blocks, commit depth 8, sniper window 20, bundle 4 buys per block, `/readyz` 600 blocks, socket silence 15 s | CODE constants (`config.rs`, `cohorts.rs`, `health.rs`, `ws.rs`) |
| PancakeSwap v2/v3 | v2 `Swap` and `Sync` are the same topics as Uniswap v2, so the v2 decoder transfers (UNVERIFIED). The Pancake v3 pool `Swap` event carries extra fields (protocol fee amounts), so its topic0 differs from Uniswap v3 and `topic_v3_swap()` (`select.rs`) would not select it (UNVERIFIED, from general knowledge; check with a chain sample). Pancake's v4-style "Infinity" pools and any Uniswap v4 deployment have their own events | UNVERIFIED |
| four.meme (launchpad) | A bonding-curve launchpad: needs its own launch and trade decoder, like Pons V2 and Flap; contract, events, fee and graduation rule must be read from the chain and the BNB branch decoders (UNVERIFIED) | UNVERIFIED |
| Quote assets | BNB has native BNB, WBNB and several dollar stables (USDT and USDC use 18 decimals on BSC, UNVERIFIED); Robinhood's anchor is the peg USDG = 1.00 | UNVERIFIED |
| Reorg and finality | Robinhood: no reorg ever recorded, finalized 25 to 27 min behind. BNB: fast finality exists, reorg depth and frequency to MEASURE (PROMPT) | PROMPT |

## 2. Robinhood lessons

| # | Lesson | Rating | Why, and what to change |
|---|---|---|---|
| L1 | Design from measured queries | DIRECT | Method is chain-independent. The access table must be rebuilt from BNB's own API and workers; do not assume 20 of 25 patterns lead with token |
| L2 | rows read = parts x granule | DIRECT (formula), ADAPT (values) | Granules 512/256/1024 and "month partitions merged to one part" were set for 403.9 M trades and 28 GiB. At 10x, a closed month may be a single part of hundreds of GiB (Robinhood: 770 s to merge about 26 GiB); choose partition width from measured monthly bytes and merge capacity, and state the floor per table |
| L3 | One owner per fact; extra copies earn their cost | DIRECT | No BNB change. Re-measure the +66 percent trader-projection cost only if a trader read is a requirement |
| L4 | Insert token + dedup window on every written table incl. MV targets | DIRECT (mechanism), NO (formula in documents) | Use `<table>:<start>-<end>:<fork epoch>` from code, never the documented start-only formula. Window `10000` is a count of tokens: at BNB window sizes the retry horizon in time changes (ESTIMATE: 10,000 windows x window seconds); size it to the longest retry or in-doubt gap. Keep `deduplicate_blocks_in_dependent_materialized_views = 1`. Re-run T1 on the BNB ClickHouse version and on any replicated setup (never tested) |
| L5 | `as_of` position on state; checkpoints with real hash | DIRECT | Add: set the hand-over hash from the archive's last block; treat all-zero as none held; do not TTL checkpoints; keep `blocks.hash` long enough for the hash ring. `l1_block_number` is Robinhood-specific (L2 chain) and not needed on BNB |
| L6 | Test retries, crashes, reorgs on purpose | DIRECT | Reuse the fault-injection harness shape and the kill sweeps; add a test at BNB's real reorg depth |
| L7 | Unknown is not zero | DIRECT | Keep every flag pattern. New BNB-only unknowns to add: tax or reflection tokens whose transfers do not conserve supply (`ledger_ok`), unknown decimals on 18-decimal stables vs assumed |
| L8 | One trader rule + versioned router list | ADAPT (rule), NO (list) | The rule `beneficiary unless known router, else tx_from` is generic. `KNOWN_ROUTERS` (16 addresses) is Robinhood's. BNB needs its own list from data (Pancake routers, aggregators, MEV and sandwich bots, wallet routers) found with the FIX8 method (transaction `to` on many unrelated senders). Expect the list and its share of volume to be larger |
| L9 | Per-minute USD book, quote verification, one hop | ADAPT | Medians per minute from the chain's own pools are generic; the anchor is not (no USDG). BNB needs its own anchor (a stable pool such as WBNB/USDT) and a depeg rule; the thin-pool manipulation risk R10 is larger with many pairs; 1-minute granularity with sub-second blocks is fine |
| L10 | Keep raw data (all logs, calldata, receipts) | DIRECT (principle), ADAPT (size) | Check what is already in Blob for BNB (PROMPT section 1) before downloading. Pick the selection and decide receipts from BNB log volume; Robinhood's v1 selection (49 contracts, 29 topics) is useless for BNB; F03 shows that a selection must contain what naming and decoding need (transaction `to`, launchpad evidence logs) |
| L11 | Parallel backfill by folder | DIRECT (phases), ADAPT (sizing) | Same A1/A2/B1/B2/C split. Folder unit of 1,000,000 blocks was about 1.2 days on Robinhood; on BNB it is far shorter in time (UNVERIFIED) and 10x denser: re-choose folder size; balances by SQL spilled at 16 GB group-by on Robinhood's densest folder; plan memory for BNB |
| L12 | Raw copy in ClickHouse (`bnb_raw`) for fast rebuilds | ADAPT | Robinhood needed 204 GiB for 122.9 M blocks and the rebuild from it was not proven. At BNB volume the raw copy may be many times larger; decide a bounded window or sample for the test cluster and prove one rebuild from it before relying on it |
| L13 | Live push from the socket with pending trader | DIRECT (design), ADAPT (constants) | Decode in the read turn, no timers, trader pending, reconcile at commit. Re-derive silence timeout (15 s), head freshness (5 s), poll (250 ms) for BNB block time; a BNB `logs` subscription filtered by the venues' topics may be heavy; provider limits differ |
| L14 | The real ClickHouse CI job gates | DIRECT | Copy the workflow, verdict script, empty-run proof and floors; set floors from the BNB test count |
| L15 | RPC limits shape the design | DIRECT (limiter), ADAPT (numbers) | Keep `ST_EVM_RPC_MAX_RPS`, batch cap, bisect on refused ranges. 20-block unfiltered `eth_getLogs` hit HTTP 413 on QuickNode for Robinhood; at BNB's log density a 20-block window is likely larger still; choose the fetch unit in time and bytes, and use a provider plan that serves it |
| L16 | `/livez` vs `/readyz` | DIRECT | Express "behind the head" in seconds, not 600 blocks |
| L17 | Independent reviews find bugs after green builds | DIRECT | Plan three reviews; give reviewers the dedup, retry and reorg paths first |
| L18 | Benchmark by rank incl. busiest and synthetic | DIRECT | Pick keys from BNB's own distribution; BNB's busiest token may be orders larger than 7.03 M trades |
| L19 | Writer lease | DIRECT | Lease in `checkpoints` lane; keep exclusive vs shared |
| L20 | Scoped delete-then-rewrite corrections, `correction_log` | DIRECT | At BNB reorg frequency this path may run often: test cost at depth, not just depth 1 and 20 |
| L21 | Version selection, decoder, router list on every `ingest_log` row | DIRECT | Add a version for any BNB-specific list (stable set, tax-token list) |
| L22 | One pure decode path for fold and live | DIRECT | |
| L23 | Check log `blockHash` against header | DIRECT | Same RPC two-call hazard |
| L24 | Never write placeholder raw fields | DIRECT | |
| L25 | Registry and ledger memory limits, boot streaming | ADAPT | Robinhood registry 6.7 GiB for 2.2 M tokens; BNB will have far more tokens and pairs (UNVERIFIED): size the registry, eviction limits (200,000 states, 5,000,000 ledger entries) and pod memory from measured counts |
| L26 | Count events by type before loading | DIRECT | First BNB measurement after raw is located; also finds missing decoders (Pancake v3 variant, four.meme) |
| L27 | Enrichment separate; answered vs failed | DIRECT | Metadata for BNB's token count is millions of RPC calls (risk R8); keep most recently active first |
| L28 | Trading-path rules can refuse the busiest tokens | DIRECT | Check BNB's multi-pool tokens: many tokens have several pairs and fee tiers; do not cap pools |
| L29 | Migrations that rewrite loaded rows cost transiently | DIRECT | |
| L30 | Idempotent migrations, own directory, seed guard | DIRECT | BNB already has numbers `0198`, `20261123*` on its branch: use a new directory (PROMPT rule) |
| L31 | Not "supported" until reserve rule validated | DIRECT | Per venue: Pancake v2, v3, four.meme curve |
| L32 | Gross amounts, fee and tax beside, price after fee | ADAPT | Fee-on-transfer and tax meme tokens are common on BNB (UNVERIFIED); tax appears in Transfer logs; decide whether tax is `tax_raw` or part of a Transfer to the token contract |
| L33 | Cohort labels as results + versions | DIRECT (storage), NO (thresholds) | `SNIPER_WINDOW_BLOCKS = 20` and `BUNDLE_MIN_BUY_TXS = 4` were set for 0.1 s blocks and flagged "needs a product decision"; BNB needs thresholds in seconds and a product answer (open decision DN-15) |
| L34 | Write holder exclusions down; `ledger_ok` | ADAPT | Rebasing and reflection tokens are more common on BNB (UNVERIFIED); measure how many tokens fail the sum check |
| L35 | A source bottleneck is not a schema result | DIRECT | |
| L36 | Read running state not manifests | DIRECT | |
| L37 | Version the schema generator with the branch | DIRECT | Keep `build_schema.py` equivalent in git from day one (F35, F36) |
| L38 | Protect the archive first | DIRECT | PROMPT: do not touch Blob without Anand; BNB pass-1 download on `hood-bf-vm` may be in the same unprotected account |
| L39 | No heavy audit queries on shared servers | DIRECT | Test cluster is shared (`robinhood` must never be touched) |
| L40 | Orchestration practice | DIRECT | Add: start tasks only from a green branch for correctness-sensitive tasks (Robinhood ran with `HOOD_GATE_ON_GREEN=0`) |

## 3. Solana lessons

| # | Rating | Why |
|---|---|---|
| S1 | DIRECT | Applies to the inherited BNB indexer (built from the Robinhood old lane, which recomputed the board from history); verify in phase 1 |
| S2 | DIRECT | Same ClickHouse mechanism |
| S3 | DIRECT | Check `pulse_evm` order `(chain, token, block_number, tx_hash, log_index)` for BNB: sorted by token already, but the `chain` constant column removes nothing |
| S4 | DIRECT | Audit read-before-write in BNB code (cursor read-modify-write) |
| S5 | DIRECT | |
| S6 | DIRECT | |
| S7 | ADAPT | Merge ratios were measured on Solana tables at Solana rates; measure BNB `part_log` |
| S8 | DIRECT | Aggregating views cost, copies are cheap |
| S9 | DIRECT | Inherited `pulse_evm` stores hex text and u128 amounts (03a O12, 04a); BNB's own bytes/UInt256 columns per `ROBINHOOD_LESSONS` L2 and `04d` ranges. Check BEP-20 amount ranges (some tokens exceed 2^128) |
| S10 | DIRECT | |
| S11 | DIRECT | |
| S12 | ADAPT | Only if BNB adds a wallet feature; Robinhood had none in v1 |
| S13 | ADAPT | Distributions are chain-specific; BNB likely has larger skew (UNVERIFIED) |
| S14 | DIRECT | |
| S15, S16 | DIRECT | |
| S17 | DIRECT | |
| S18 | ADAPT | Test node size for BNB volume |
| S19, S20, S21 | DIRECT | |

## 4. Must not be copied as written (summary)

| Item | Why not |
|---|---|
| Insert token formula from the documents | Wrong for the code (L4) |
| Robinhood venues: Pons V2, Flap, Doppler, Long.xyz, Pools, Clanker, Klik, Letscash, v4 hooks and the 49 contract archive selection | Robinhood-only addresses and events; BNB has PancakeSwap and four.meme (UNVERIFIED) |
| `quote_assets` seed (ETH, WETH, USDG, cbBTC, TAO, 53 tokenized stocks) and the USDG peg | Robinhood-specific assets and anchor |
| `KNOWN_ROUTERS` (16 addresses), `FLAP_TAX_PROCESSOR`, relay measurements | Robinhood contracts |
| Sniper window 20 blocks, bundle 4 buys | Tuned for 0.1 s blocks |
| 20-block window / commit depth 8 / readiness 600 blocks / socket silence 15 s | Block-count constants for a 10 blocks/s chain |
| Month partitions merged to one part, granule 512 on trades | Set for 28 GiB; re-derive |
| Fold every ERC-20 transfer into `balances` for every token | 1.97 B transfers from 2.5 M tokens on Robinhood; BNB volume and tokens differ; measure before accepting (design D-4) |
| `robinhood` database name, `robinhood` JSON chain label, Redis channel for `robinhood`, tenant namespace `ft-1`, Blob account `hoodbfd1f2b8` | PROMPT: never share databases, checkpoints, identities or configuration |

## 5. Code on feat/hood-v3: chain-generic or Robinhood-specific

Paths relative to `crates/st-indexerd-evm/src/` unless stated. "Generic" means no Robinhood address, venue or chain constant in the logic (constants such as window size are parameters or env). Counts of venue words are `grep -ci 'pons|flap|doppler|usdg|weth|uniswap|long.xyz|clanker'`.

| Piece | Class | What is Robinhood-specific inside it |
|---|---|---|
| `foldv3/window.rs` (aligned windows, `insert_token`) | Generic | none |
| `foldv3/commit.rs` (table order, ingest_log, checkpoint) | Generic over EVM; table list is the Robinhood schema | `TABLE_ORDER` names the 10 tables |
| `foldv3/ch.rs` (RowBinary writer, UInt256, token and settings) | Generic | none |
| `foldv3/lease.rs`, `health.rs`, `headsig.rs`, `metrics.rs`, `num.rs` | Generic | `health.rs` 600-block readiness; `headsig.rs` ms constants |
| `foldv3/run.rs` (window loop, hash ring, reorg repair, boot) | Generic (1 venue word) | uses `fetch_hashes`, `safe` and `finalized` tags (chain must support them); `l1_block_number` column |
| `foldv3/fetch.rs` (batch blocks, unfiltered logs, receipts, `check_log_block`) | Generic | one test fixture contains an Arbitrum-style system address `0x...a4b05` |
| `foldv3/correct.rs`, `replay.rs` | Generic mechanism; 3 venue words | venue filter strings |
| `foldv3/config.rs` | Generic | defaults `DEFAULT_WINDOW = 20`, `DEFAULT_COMMIT_DEPTH = 8`, `ST_EVM_FOLD_DB` default `robinhood` |
| `foldv3/rows.rs` | Generic row types; one Robinhood idea | `ASSET_TOKENIZED_STOCK`, `l1_block_number`, enum values `launch_kind`, `asset_kind` |
| `foldv3/select.rs` | Mixed | generic topic helpers; `selection_emitters` (50 launchpad contracts) and `selection_topics` are Robinhood; Uniswap v2/v3/v4 topics are generic Uniswap (Pancake v3 differs, UNVERIFIED) |
| `foldv3/fold.rs` (276 KB: decoders glue, registry, pricing, liquidity, state) | Specific | Pons, Flap, v4 hooks launchpad classification (`launchpads::classify_v4_launch`, in `st-evm-core`), first-pool rule, graduation market; 53 hard-coded addresses (mostly tests); Uniswap v2/v3 swap decoding and v2 `Sync` liquidity are reusable |
| `foldv3/meaning.rs` | Rule generic, data specific | `KNOWN_ROUTERS`, `FLAP_TAX_PROCESSOR`, `pons_gross`, `after_fee_price` (Pons) |
| `foldv3/quotes.rs` and `verified_quotes.rs` | Algorithm generic, data specific | `ROBINHOOD_QUOTE_ASSETS`, USDG peg, WETH; median-per-minute `RateBook`, `TokenUsd` one hop are reusable |
| `foldv3/state.rs`, `buildstate.rs` | Mostly generic state machine with venue branches | 45 and 30 venue words (progress, curve, stage) |
| `foldv3/cohorts.rs` | Specific thresholds, generic storage | 20 blocks, 4 buys |
| `foldv3/enrich.rs` (187 KB) | ERC-20 metadata, retry state generic | Pons curve virtual reserves, media and socials rules (73 venue words) |
| `foldv3/backfill.rs`, `scripts/hood/*.sh` | Phases generic; inputs specific | A1 topics (Pons, Flap, v4 `Initialize`, v3 `PoolCreated`, v2 `PairCreated`), `backfill_state_inputs.sh` (Flap Portal address, progress and v2 `Sync` topics), Blob endpoint `hoodbfd1f2b8`, container `hood-backfill`, paths `v1/raw/...`; the Transfer topic and the balances SQL are generic ERC-20 |
| `foldv3/live.rs`, `publish.rs`, `ws.rs` | Design generic, content specific | frames for Pons/Flap/v4, `SNIPER_WINDOW_BLOCKS`, Redis channel via `pulse_events(chain)`, socket silence 15 s |
| `read_v3.rs` (292 KB read API) | Specific | database name configurable (`ST_EVM_API_DB_V3`), `chain: "robinhood"` in JSON in tests and defaults, routes behind `ST_EVM_API_V3_ROUTES`, board/stage logic from Pons/Flap, 67 venue words |
| `migrations/clickhouse-robinhood/0001..0011` | Schema shape generic; names specific | `CREATE DATABASE robinhood`, `0005` quote seed, `launch_kind` and `asset_kind` enums, `market_kind` enum (curve, portal, v2, v3, v4), `l1_block_number`, `vol_usd_hourly` |
| `k8s/testing/evm/*` | Specific | namespace `ft-1`, `https://rpc.mainnet.chain.robinhood.com`, `ST_EVM_FOLD_DB=robinhood`, `ST_EVM_RPC_MAX_RPS=5`, QuickNode secret keys |
| `tools/hood-archive/hood_archive.py` | Mostly generic JSON-RPC to Parquet | name and 1,000,000 folder, `l1_block_number` and `miner` extras, env `HOOD_RPC_URL` |
| `.github/workflows/hood-fold-clickhouse.yml`, `scripts/ci/hood-fold-verdict.py` | Generic | test file name and floors |
| `orchestration/` (folder) | Generic | integration branch names, worktree prefix, tmux session, crates list |

## 6. Defects

| ID | Item | Severity (high/med/low) | Evidence |
|---|---|---|---|
| TM-1 | Several BNB properties used above (Pancake v3 event shape, four.meme, stable decimals, timestamp resolution) are not measured; rows depending on them are provisional | med | Section 1 UNVERIFIED rows |
| TM-2 | `select.rs` `topic_v3_swap()` is the Uniswap v3 signature; if Pancake v3 emits a different topic0 BNB would silently decode no v3 trades | high | `foldv3/select.rs` (`Swap(address,address,int256,int256,uint160,uint128,int24)`) against section 1 |
| TM-3 | Counts of "venue words" are a rough proxy for coupling | low | Section 5 intro |
