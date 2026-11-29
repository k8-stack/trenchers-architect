# TRANSFERABILITY MATRIX

| Field | Value |
|---|---|
| Purpose | For each Robinhood and Solana lesson: apply directly, adapt, or must not copy for Base (chain 8453), why, and what to measure on Base instead |
| Summary | 45 Robinhood lessons (L1 to L45) and 24 Solana lessons (S1 to S24), one row each, plus a list of Robinhood numbers that must not be reused. most apply directly; the ones to adapt or not copy are L2, L8 to L13, L23, L30, L35, L36 and the Solana wallet lessons S10 to S12 |
| Status | COMPLETE (judgements are mine, ESTIMATE; every "measure" item is open work) |
| Owner session | main orchestrator (step zero agent) |
| Last updated | 2026-11-25 |
| Sources | ROBINHOOD_LESSONS.md, SOLANA_LESSONS.md, `base-schema-design/evidence/phase0/` (Base pass1 in Blob), `origin/Base` code, PROMPT.md section 1 |
| Open questions | Base reorg depth and safe/finalized lag; logs per block at full volume; token count (Zora, Clanker, Doppler); which RPC allows full-log windows at Base volume |
| Next actions | Turn the "Measure on Base" column into Phase 2 tasks; do the chain facts of section 4 before any schema |

Base facts used (label and source): about 2 s blocks (PROMPT, MEASURE; not measured here). Robinhood is about 10 blocks a second (MEASURED, 9.54 blocks/s head rate in `raw-archive-provenance-and-infra.md`), so one Robinhood block is 0.1 s. Base pass1 in Blob, MEASURED by the Phase 0 audit: blocks 19,000,000 to 48,311,208 so far, 100.6 M selected logs (194 addresses), peak folder 15.3 M selected logs per 1 M blocks (folder 41 to 42 M), 39.8 M transactions. Nothing in it covers all logs.

Verdict key: DIRECT = apply as is. ADAPT = same rule, other parameters or extra work. NO COPY = the Robinhood choice or number does not hold on Base.

## 1. Robinhood lessons

| # | Verdict | Why | Measure on Base instead |
|---|---|---|---|
| L1 read-first design | DIRECT | Method, chain independent | Base read inventory: trades by token, board, holders; frequencies from the Base frontend polls |
| L2 parts x granule, month partitions merged | ADAPT | A month of Base trades may be far larger than Robinhood's (Robinhood month about 30 to 60 GiB closed; ESTIMATE from 27.97 GiB for 7 months). ClickHouse stops automatic merges above `max_bytes_to_merge_at_max_space_in_pool` (default about 150 GB, to verify) | Trades per month, bytes per trade, parts per token read after merges; try week or half-month partitions if one part per month is too large |
| L3 one owner, views are write cost | DIRECT | Base has more DEX venues, so more risk of copies | Rows written per trade; ms per insert per view (`query_views_log`) at Base peak |
| L4 insert tokens and dedup window on all tables | DIRECT | ClickHouse behaviour | Re-run the T1 retry test on the production ClickHouse version (24.8 or other); view targets and every written table |
| L5 `as_of` state, real hash checkpoint | DIRECT | Needs the Base RPC to return `hash` and `parentHash` | Reorg frequency and depth at `unsafe`, `safe`, `finalized` heads |
| L6 test retries, kills, reorgs on purpose | DIRECT | | Reorg depth tests sized to Base's real depth, not Robinhood's 1 and 20 |
| L7 unknown is a flag | DIRECT | Base adds more unknowns (L1 fee, Zora creator coin metadata, hook-taxed trades) | Share of trades with fee unknown, price unknown, trader unknown |
| L8 one trader rule | ADAPT | Robinhood rule: beneficiary else tx sender; for v2, v3, v4 the sender. On Base many swaps come through smart wallets (ERC-4337 bundlers), Universal Router, aggregators; `tx_from` may be a bundler | Share of swaps where `to` or `from` is a bundler, router or EntryPoint; build a Base router list from data (the Robinhood list of 16 addresses is Robinhood only) |
| L9 verified quote list, per-minute USD, one hop | ADAPT | Quote is WETH or USDC, cbBTC; the USDG peg and the 58-asset list are Robinhood. Base USD anchor is USDC (an issuer asset, not a pool peg) | Which quote assets carry 99 percent of Base volume; unpriced share |
| L10 keep raw: all logs, calldata, receipts | ADAPT | Base pass1 is narrower (194 addresses, 4-column blocks, no `gas`, no gas used, no base fee, no L1 fee) so it cannot rebuild everything. All-logs on Base may be very large | Logs and bytes per day for all logs at Base peak; decide D2 again with numbers |
| L11 parallel backfill by folder | ADAPT | 1 M blocks on Base is about 23 days (2 s blocks), 20 times longer than a Robinhood folder (1.2 days). Folder sizes are uneven (Base pass1 folder 41 M holds 15.3 M selected logs while folder 22 M holds 18,329) | Folder size by log count; use log-count based work units; time for all folders on the real worker count |
| L12 raw in ClickHouse for rebuilds (`base_raw`) | ADAPT | Robinhood raw was 204 GiB and its load needed 4 runs; Base raw at all logs is likely bigger (ESTIMATE, unmeasured). Rebuild from raw crashed once at 12 workers | Raw bytes per folder, load time, memory per worker, sort key of raw tables chosen for block range reads before loading |
| L13 live push in the socket turn | ADAPT | Needs a WebSocket log stream for Base at Base volume; sequencer sends 2 s blocks, so "no added delay" budget differs | Frames per second at peak, socket reliability 6 h, provider quota |
| L14 real ClickHouse CI gates | DIRECT | Add `feat/base-v3` to the workflow branch lists; turn on branch protection | CI run on the first Base commit |
| L15 rate limit every RPC client | DIRECT | Base provider limits differ | Calls per window at Base logs per block; limit of chosen provider |
| L16 `/livez` vs `/readyz` | DIRECT | | |
| L17 independent reviews | DIRECT | | Review after each merge batch |
| L18 benchmark protocol | DIRECT | | Median, p99, p99.9, busiest Base token; synthetic larger than the busiest |
| L19 count events by type first | DIRECT | Base has v2, v3, v4, Aerodrome (v2 and Slipstream), launchpads | Event counts by topic over a sample or the whole pass1 data |
| L20 audit queries need slices | DIRECT | Larger on Base | |
| L21 writer lease | DIRECT | | |
| L22 versions per window | DIRECT | | |
| L23 pool naming needs tx `to` and launcher logs in every reader | ADAPT | Base branch names pools by per-pool launch proof (`base_launch.rs`, commit 5cb8c0663b), not by tx-wide launcher. That is a different and better rule; the fold lacks it | List launch proofs for Zora, Clanker v4 and v5, o1, Doppler; check archive holds them |
| L24 decode a tx's logs as a unit | DIRECT | | |
| L25 enrichment terminal states | DIRECT | Base will have far more tokens to enrich | Tokens per day, RPC calls per token |
| L26 generator and docs in git | DIRECT | | |
| L27 back-fills not in re-applied migrations | DIRECT | | |
| L28 measure finality | DIRECT, numbers NO COPY | Robinhood 25 to 27 minutes. Base: unsafe, safe, finalized lag unknown | `eth_getBlockByNumber` for `safe` and `finalized` over a day |
| L29 refuse window of another size | DIRECT | | |
| L30 window 20 blocks, depth 8 | NO COPY | 20 Base blocks is about 40 s of polled-read delay and depth 8 is about 16 s | Choose window by seconds; likely 1 to 5 blocks; measure parts per day and insert ms |
| L31 retry exactness | DIRECT | | |
| L32 estimate against measured table | DIRECT | | |
| L33 do no harm on production | DIRECT | | |
| L34 test the SQL the code sends | DIRECT | | |
| L35 registry in memory | NO COPY as sized | 2.21 M tokens needed 6.7 GiB. Base token count likely much higher (Zora creator coins, Clanker) | Distinct tokens and pools in Base logs; bytes per registry entry; load only active tokens |
| L36 trading path pool cap of 8 | NO COPY | Refused 48.7 percent of Robinhood trades; Base has many pools per token | Distribution of pools per token on Base |
| L37 unknown dollar rate after 15 min | ADAPT | Window should follow Base block time | |
| L38 no TTL on control tables | DIRECT | | |
| L39 one decoder, several readers | DIRECT | | |
| L40 rebuild and compare checks | DIRECT | Robinhood 2 h is a Robinhood number | Base rebuild time |
| L41 count provider quota in tests | DIRECT | | |
| L42 views in schema | DIRECT | | |
| L43 observable CI gate | DIRECT | | |
| L44 verify agents' evidence | DIRECT | | |
| L45 harness fidelity | DIRECT | Build a mock for Base fee and receipt fields | |

## 2. Solana lessons

| # | Verdict | Why | Measure on Base |
|---|---|---|---|
| S1, S2 sort by reader filter, token-first | DIRECT | Same read shapes expected | Base filter mix by bytes (Phase 2 on the old Base lane) |
| S3, S4 part floor, partition width | ADAPT | Numbers (61,105 rows, 5 vs 8 to 27 merge factor) are Solana's | Parts per key and merge bytes per inserted byte on Base data |
| S5 views cost | DIRECT, numbers NO COPY | 6.0 ms and 3.9 rows per trade are Solana | Per-view ms at Base trade rate |
| S6 state with position | DIRECT | | |
| S7 duplicated facts | DIRECT | Old Base lane inherits `pulse_evm` copies (see 04a) | Compare copies on the old Base database |
| S8, S9 unknown flag, correctable running state | DIRECT | | |
| S10, S11, S12 guards, incremental, corrections | NO COPY (not in scope) | Wallet tracker is not in Base v1 | Revisit only if a wallet page is approved |
| S13 raw apart from queried tables | DIRECT | | |
| S14, S15 bytes and codecs | DIRECT | | Bytes per trade on Base (Robinhood 72.9 MEASURED is not a Base number) |
| S16 widths | ADAPT | Check value ranges on one part | Max amount per token on Base |
| S17 granule 256 for state | DIRECT | | |
| S18 merge before cold tier | DIRECT | | |
| S19 merge cap | ADAPT | Choose on purpose | Largest part size and free disk |
| S20 concentration | ADAPT | Different distribution | Trades per token percentiles on Base |
| S21 query tags | DIRECT | | |
| S22 label numbers | DIRECT | | |
| S23 flags on running pods | DIRECT | | Read Base pod env before trusting docs |
| S24 old tables | DIRECT | Never touch `pulse_evm` | |

## 3. Robinhood numbers that must NOT be reused for Base

| Robinhood number | Label | Why it is wrong for Base |
|---|---|---|
| 10 blocks a second, 0.1 s blocks | MEASURED | Base about 2 s |
| 20 block window = about 2 s; commit depth 8 = 0.8 s; 12 inserts per window | design | Window and depth must be set in seconds on Base |
| Finality 25 to 27 minutes | MEASURED | Different chain, OP Stack with L1 batch posting |
| 403,897,664 trades, 2,213,827 tokens, 181 M balance rows, 82.6 M trader rows | MEASURED | Base counts unknown and larger by an unknown factor |
| 72.9 bytes a trade, 47.5 GiB for the chain, 4.31 GiB balances | MEASURED | Different rows, different amounts, L1 fee fields to add |
| Reads under 100 ms on the busiest token | MEASURED | Busiest Base token will have a different row count |
| Backfill 2 h 05 min on 16 vCPU for 121 folders; raw load 2 h 43 min for 204 GiB | MEASURED | Base folders hold different logs and 20 times more time per folder |
| 53 tokenized stocks, 58 verified quote assets, USDG peg | MEASURED, DOC | Base has no such list |
| Router list of 16 addresses, Pons, Flap, Long.xyz, Pools Instant hooks, 49 launchpad contracts | CODE | Robinhood launchpads. Base has Zora, Clanker, o1, Doppler |
| 10.5 percent misnamed v4 pools | ESTIMATE | Robinhood rule set |
| Board TTL 7 days, 24 h and 7 day eligibility | decision | Base activity differs; Anand decides |
| 6.7 GiB registry, 3 GiB pod limit, 6 backfill workers, 12 GiB job limit | MEASURED | Base registry size unknown |
| QuickNode 15 calls a second, daily limit, 413 on 20 block window | MEASURED | Different provider and volume |
| Logs per 1 M blocks median 20.4 M, peak 86.0 M | MEASURED | Base pass1 selected logs peak 15.3 M per 1 M blocks but with only 194 addresses; all logs unknown |
| Chain id 4663, DB `robinhood`, `ST_EVM_FOLD_DB` default | CODE | Use chain 8453 and DB `base` (`config.rs:475`) |

## 4. Base chain facts to measure before any design

| Fact | How |
|---|---|
| Block time and variance | 10,000 blocks from the RPC |
| Reorg depth at unsafe head; `safe` and `finalized` lag | Poll tags for a day, record hash changes |
| Logs, transactions and bytes per block (all logs), peak and recent | Sample 10,000 recent and 10,000 peak blocks (archive design test 1) |
| Venue event counts (v2, v3, v4, Aerodrome, launchpads) | Count by topic0 over pass1 data |
| L1 fee fields in receipts (`l1Fee`, `l1GasUsed`, `l1GasPrice`, `l1FeeScalar`, `l1BlobBaseFee`) and which RPC returns them | `eth_getTransactionReceipt` and `eth_getBlockReceipts` |
| Deposit transactions (type 0x7e): count and treatment | Sample blocks |
| Distinct tokens and pools; pools per token distribution | Pass1 logs |
| Share of swaps via smart wallets and routers | `tx.to` and `from` against EntryPoint and router lists |
