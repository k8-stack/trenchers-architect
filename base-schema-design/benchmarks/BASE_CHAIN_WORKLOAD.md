# Base chain workload (Phase 2 measurement)

| Field | Value |
|---|---|
| Purpose | Measure the Base (chain 8453) chain itself, because no Base data exists in any database: blocks, transactions, logs, events by topic, venues, pools, tokens, trader attribution, reorgs, L1 fee, and the sizes that follow (trades, archive, RPC budget, full history) |
| Summary | Base now produces 5 blocks a second, about 110 transactions, 430 logs and 20 swap logs a second. A full 0.2 s day is 9.5 M transactions, 37.5 M logs, 1.77 M swap logs (trades). Dense raw archive of everything (logs, transactions, receipts, blocks) is only about 1.6 GB a day compressed, so the archive should be dense, not launchpad-only. The block time changed from 2 s to 0.2 s on 2026-11-05 18:00:01 UTC (block 53,556,127), so block-number folders are no longer comparable. Router lists do not solve trader attribution (known routers cover 19 percent of swaps). No reorg seen in 959 head blocks. The public RPC cannot carry live ingest at head (needs 5 to 10 requests a second) and `eth_getLogs` is blocked on `mainnet.base.org` |
| Status | COMPLETE (every number labelled; open items in section 12) |
| Owner session | Phase 2 workload measurement agent (sub-session of the main orchestrator) |
| Last updated | 2026-11-25 |
| Sources | Public RPC `https://mainnet.base.org` (primary) and `https://base-rpc.publicnode.com` (fallback, used for `eth_getLogs` by address, `eth_call`, `eth_getCode`). `https://base.llamarpc.com` returned HTTP 525 and was not used. Repo branch `origin/Base`: `crates/st-evm-core/src/abi/*.rs`, `chain.rs`, `base_launch.rs`. `evidence/phase0/base_pass1_meta.json`, `base_parquet_schema.txt`. Raw outputs and scripts: `evidence/phase2/` |
| Open questions | Section 12 |
| Next actions | Section 12 |

Conventions. MEASURED means counted from chain data with the sample size and spread given. ESTIMATE means derived by a formula shown next to it. "Fast regime" means blocks at or after 53,556,127 (0.2 s). "Slow regime" means before it (2 s). A "full day" is a complete UTC day. Jargon: a log is one event entry in a receipt; topic0 is the first indexed word of a log (the event signature hash); a receipt holds the logs and fee data of one transaction; zstd is the compression Parquet uses.

## 1. The answer

| Quantity | Value | Label |
|---|---|---|
| Block time now | 0.2 s (5 blocks/s, 432,000/day). Was 2 s until 2026-11-05 18:00:01 UTC, block 53,556,127 (block 53,556,126 at 17:59:59, 53,556,127 at 18:00:01) | MEASURED (bisect on timestamps, 23 header reads) |
| Per second now | 110 tx, 432 logs, 69 KB of log bytes (topics+data), 20.5 swap logs | MEASURED, 988 blocks over 19 days |
| Per full 0.2 s day | 9.51 M tx (min 5.97 M, max 12.22 M), 37.5 M logs (25.4 M to 51.1 M), 6.0 GB log bytes | MEASURED, 19 days x 50 stratified random blocks |
| Per block now | 22.0 tx (p50 17, p99 88), 86.5 logs (p50 64, p99 371, max 872) | MEASURED, 988 blocks |
| Trades (swap logs) per day | 1.77 M mean (1.23 M to 2.52 M); 645 M a year | MEASURED sample, ESTIMATE for the year |
| Share of logs that are ERC-20 Transfer | 30.1 percent (11.3 M/day). One contract emits another 8.3 percent (0 data bytes) | MEASURED |
| New pools a day | 3,068 mean (2,070 to 5,338). v4 `Initialize` alone 2,699 (1,739 to 4,999) | MEASURED, full-day `eth_getLogs`, 19 fast days |
| New launchpad tokens a day | 1,988 mean (1,086 to 3,760) (Zora, Clanker, o1, Doppler) | MEASURED |
| Busiest pool share of swaps | 3 to 9 percent; busiest non-quote token 2.6 to 9.4 percent | MEASURED, 4 runs of 1,000 blocks plus 5 day samples |
| tx.from equals swap recipient | 8.9 percent of v2/v3/Aerodrome swaps (500-swap sample) | MEASURED |
| Reorgs | 0 replaced blocks in 959 head blocks (200 first seen 22 s old, 759 first seen 0.7 s old), rechecked at 30 s, 5 min, 30 min | MEASURED |
| `safe` / `finalized` lag | safe 203 blocks (40 s) median; finalized 8,560 blocks (28.5 min) median | MEASURED, 20 polls over 10 min |
| L1 fee share of tx cost | 0.1 percent (fast), 1.2 percent (slow) of total fee | MEASURED |
| Raw archive, dense, per day | logs 0.98 GB, plus tx, receipts, blocks 1.64 GB; plus calldata 2.27 GB (compressed) | ESTIMATE from measured zstd on 600 blocks |
| Full history 0 to head | 8.3 G tx, 30.5 G logs (ESTIMATE, plus or minus 25 percent); 2.1 TB compressed dense; 124 M RPC requests | ESTIMATE |
| RPC at head | 5 req/s (receipts only) to 10 req/s (receipts + block with txs), 39 to 55 GB/day of JSON | ESTIMATE from MEASURED sizes |

## 2. Sample design

| Part | Design | Size | Calls |
|---|---|---|---|
| Day samples | 30 complete UTC days (2026-10-26 to 2026-11-24). Each day cut into 50 equal strata of blocks, one uniformly random block per stratum (seed 20261125). Each block: `eth_getBlockReceipts` and `eth_getBlockByNumber(full)` | 1,500 blocks (512 slow, 988 fast) | 3,000 |
| Contiguous runs | 4 runs of 1,000 consecutive blocks, 20 minutes into the hour. Hours chosen from the day sample as busiest and quietest UTC hour (14:00 and 06:00): peak weekday Tue 11-24 14:20, peak weekend Sun 11-22 14:20, quiet weekday Tue 11-24 06:20, quiet weekend Sun 11-22 06:20. Parent hashes checked: 0 breaks | 4,000 blocks, 199 s each | 8,000 |
| History | 32 points evenly spaced over blocks 0 to head, 12 contiguous blocks each (two passes, so 43 points) | 523 blocks | 1,046 |
| Creation events | `eth_getLogs` by factory address and creation topic0, whole day, 50,000-block ranges (fallback RPC) | 30 full days, all of them | about 700 |
| Pool lookup | `eth_call` `factory()`, `token0()`, `token1()` on 807 pools (top 450 by sampled swaps plus 357 random others) | 807 pools | 2,421 |
| Reorg | 200 head blocks (5 rounds of 40) rechecked at 30 s, 300 s (both RPCs), 1,800 s; plus 759 fresh head blocks polled every 0.6 s and rechecked at 30 s; plus 20 polls of `safe` and `finalized` | 959 head blocks | 2,583 |
| Compression test | Column-split bytes of 600 contiguous blocks (2 windows x 300) through zstd levels 3 and 19; plus 300 blocks with only DEX and launchpad topics | 900 blocks | 1,800 |

Total about 21,000 requests over about 2.5 hours at 3 to 5 requests a second across both endpoints. `mainnet.base.org` answered 8,000+ calls with 0 rate-limit (HTTP 429) responses on block and receipt calls, at 3.3 requests a second sustained.

Spread. Day-level values come from 50 blocks, so each has a standard error (the per-day table in `evidence/phase2/output/out_part1.txt` gives it; typically 8 to 20 percent of the day mean). Averages over 19 days are tighter. Rare events (creations, Zora swaps) are NOT taken from the sample; creations are counted over whole days.

Why per-block numbers are given for two regimes. Before block 53,556,127 a block held 10 times more per block than now (199 tx, 763 logs), but per second the chain is about the same (101 tx/s and 382 logs/s then; 110 and 432 now). Do not average across the switch.

## 3. Per block and per day

### 3.1 Per block (fast regime, 988 blocks)

| Metric | mean | sd | p5 | p50 | p95 | p99 | max |
|---|---|---|---|---|---|---|---|
| Transactions | 22.0 | 18.9 | 7 | 17 | 49.6 | 87.8 | 287 |
| Logs | 86.5 | 84.2 | 14 | 64 | 237.9 | 370.6 | 872 |
| Log bytes, topics + data | 13.9 KB | 13.3 KB | 2.1 KB | 10.3 KB | 39.0 KB | 57.4 KB | 112.7 KB |
| Log bytes, plus 20-byte address | 15.6 KB | 14.9 KB | 2.4 KB | 11.5 KB | 43.8 KB | 64.9 KB | 129.1 KB |
| Calldata bytes (sum of tx input) | 9.1 KB | 8.4 KB | 1.4 KB | 7.0 KB | 23.4 KB | 41.9 KB | 87.7 KB |
| Gas used | 3.97 M | 3.54 M | 0.78 M | 2.96 M | 10.4 M | 16.6 M | 40.0 M (the gas limit) |

Slow regime (512 blocks): 199 tx, 763 logs, 121 KB log bytes per block (p99: 551 tx, 2,046 logs). Per log: 160.4 bytes of topics+data, 180.4 with address (fast regime).

### 3.2 Per day (50 blocks per day, scaled by blocks that day)

| Group | Days | Tx/day mean (min..max) | Logs/day mean (min..max) | Log GB/day (topics+data) | Receipts JSON GB/day |
|---|---|---|---|---|---|
| Fast (0.2 s), full days 11-06 to 11-24 | 19 | 9.51 M (5.97 M..12.22 M) | 37.5 M (25.4 M..51.1 M) | 6.0 (4.0..8.6) | 39.0 (26.0..53.0) |
| Slow (2 s), full days 10-26 to 11-04 | 10 | 8.60 M (6.03 M..10.74 M) | 32.9 M (25.7 M..40.3 M) | 5.2 (4.0..6.3) | 33.3 (25.1..40.2) |
| 2026-11-05 (switch day, 140,395 blocks) | 1 | 6.59 M | 20.65 M | 3.1 | 22.3 |

Day-to-day sd is about 20 percent of the mean. Weekday logs per block 91.7 vs weekend 74.6 (n = 688 and 300, fast regime), about 19 percent lower at the weekend. Hour of day matters less than expected: logs per block by UTC hour range from 62 (07:00) to 126 (14:00), with a bump at 13:00 to 16:00 UTC (US morning). The four runs (1,000 blocks = 199 s each) had 70,506 to 103,755 logs, so the "quiet" runs are not much quieter than the "peak" ones.

### 3.3 The four contiguous runs

| Run | UTC start | Tx | Logs | Log MB | Swap logs | Swaps/s | Distinct pools | Distinct ERC-20 emitters |
|---|---|---|---|---|---|---|---|---|
| peak weekday | Tue 2026-11-24 14:20 | 25,960 | 103,755 | 16.7 | 4,093 | 20.6 | 574 | 481 |
| peak weekend | Sun 2026-11-22 14:20 | 20,772 | 81,112 | 13.5 | 3,546 | 17.8 | 633 | 522 |
| quiet weekday | Tue 2026-11-24 06:20 | 26,747 | 102,549 | 16.6 | 4,587 | 23.0 | 616 | 456 |
| quiet weekend | Sun 2026-11-22 06:20 | 18,104 | 70,506 | 11.3 | 2,388 | 12.0 | 471 | 430 |

All runs: 0 parent-hash breaks, so each was a clean contiguous segment. Largest single block seen: 872 logs, 287 tx, 40.0 M gas.

## 4. Receipt fetch cost (public RPC, MEASURED)

| Call | Bytes per block, fast (mean / p50 / p95 / p99 / max) | Latency ms (mean / p50 / p95 / p99) | Bytes per block, slow |
|---|---|---|---|
| `eth_getBlockReceipts` (all receipts and logs) | 89.9 KB / 68.4 KB / 231 KB / 366 KB / 794 KB | 434 / 361 / 500 / 692 (one 60 s timeout in 988) | 770 KB, p99 1.9 MB |
| `eth_getBlockByNumber(full)` (headers and txs, calldata) | 36.3 KB / 29.7 KB / 82.5 KB / 136 KB / 368 KB | 361 / 350 / 469 / 653 | 371 KB |

JSON bytes per log inside receipts: 1,185 (the whole receipt, including tx fields and the bloom filter). Per day (432,000 blocks): receipts 39.0 GB, blocks with txs 15.7 GB, so 54.7 GB a day of JSON to read. Receipts alone carry `from` and `to`, so one call a block gives trades and trader candidates; the block call adds calldata only.

Both endpoints serve `eth_getBlockReceipts` (checked: both returned 27 receipts for one block, 113,833 and 113,834 bytes). Old blocks (block 1,000,000, 2023-07) were served by `mainnet.base.org`, so history is readable but slow.

Public RPC limits found:

| Endpoint | Finding | Label |
|---|---|---|
| `mainnet.base.org` | `eth_getLogs` always returns HTTP 429 code -32011 "request limit reached", even for one block or one address, while block and receipt calls pass at 3.3 req/s with 0 429 in 8,000 calls | MEASURED |
| `base-rpc.publicnode.com` | `eth_getLogs` requires an `address` filter (error -32701 otherwise), at most 50,000 blocks a range, at most 8 addresses in the list (9 or more give HTTP 403) | MEASURED |
| `base.llamarpc.com` | HTTP 525 | MEASURED |
| Others seen once (not used further) | drpc free 100-block range, 1rpc 50-block range, blastapi 10-block range, meowrpc no `eth_getLogs` | MEASURED, one call each |

## 5. Events per day by topic0

All topic0 hashes below were computed with keccak256 of the signature (script `keccak.py`) and checked against constants in `origin/Base` (`uniswap_v4.rs`, `uniswap_v2.rs`, `clanker.rs`, `doppler.rs`, `zora.rs`).

### 5.1 Topic0 reference

| Event | topic0 | Emitter |
|---|---|---|
| ERC-20 Transfer (3 topics) / ERC-721 Transfer (4 topics) | `0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef` | token |
| Uniswap v2 Swap | `0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822` | pair |
| Uniswap v2 Sync | `0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1` | pair |
| Uniswap v2 PairCreated | `0x0d3648bd0f6ba80134a33ba9275ac585d9d315f0ad8355cddefde31afa28d0e9` | factory `0x8909dc15e40173ff4699343b6eb8132c65e18ec6` |
| Uniswap v3 Swap (same topic for Aerodrome Slipstream and other v3 forks) | `0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67` | pool |
| Uniswap v3 PoolCreated | `0x783cca1c0412dd0d695e784568c96da2e9c22ff989357a2e8b1d9b2b4e6b7118` | factory `0x33128a8fc17869897dce68ed026d694621f6fdfd` |
| v3 Mint / Burn | `0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde` / `0x0c396cd989a39f4459b5fa1aed6a9a8dcdbc45908acfd67e028cd568da98982c` | pool |
| Uniswap v4 Swap | `0x40e9cecb9f5f1f1c5b9c97dec2917b7ee92e57ba5563708daca94dd84ad7112f` | PoolManager `0x498581ff718922c3f8e6a244956af099b2652b2b` (verified: emits Initialize and Swap) |
| Uniswap v4 Initialize / ModifyLiquidity | `0xdd466e674ea557f56295e2d0218a125ea4b4f0f6f3307b95f85e6110838d6438` / `0xf208f4912782fd25c7f114ca3723a2d5dd6f3bcc3ac8db5af63baa85f711d5ec` | PoolManager |
| Aerodrome v2 Swap / Sync / PoolCreated | `0xb3e2773606abfd36b5bd91394b3a54d1398336c65005baf7bf7a05efeffaf75b` / `0xcf2aa50876cdfbb541206f89af0ee78d44a2abf8d328e37fa4917f982149848a` / `0x2128d88d14c80cb081c1252a5acff7a264671bf199ce226b53788fb26065005e` | pool / pool / factory `0x420dd381b31aef6683db6b902084cb0ffece40da` |
| Slipstream Swap | same as v3 Swap | pool |
| Slipstream PoolCreated | `0xab0d57f0df537bb25e80245ef7748fa62353808c54d6e528a9dd20887aed9ac2` | factories `0x5e7bb104d84c7cb9b682aac2f3d509f5f406809a` (and others, section 6.2) |
| Zora CoinCreatedV4 / CreatorCoinCreated / Swapped | `0x2de43610...aa81` / `0x74b670d6...5781` / `0xd0565428...ec4a` | factory `0x777777751622c0d3258f214f9df38e35bf45baf3` (Swapped by the Zora hooks) |
| Clanker v4 TokenCreated | `0x9299d1d1a88d8e1abdc591ae7a167a6bc63a8f17d695804e9091ee33aa89fb67` | factory `0xe85a59c628f7d27878aceb4bf3b35733630083a9` |
| Clanker v5 and o1 Launched / hook Trade | `0x207384e895174175cc774fe7f7457b37c382f27ebf53d37d5257b862f80eaf9c` / `0x94828ef2a4522ef87a2b6e4888550121212246d1a5b67ae9e967ce88210742ea` | factory `0x572e88d3cd7f23e4241eb6cedd96667271bf09a0` and 9 o1 factories |
| Doppler Airlock Create | `0x68ff1cfcdcf76864161555fc0de1878d8f83ec6949bf351df74d8a4a1a2679ab` | Airlock `0x660eaaedebc968f8f3694354fa8ec0b4c5ba8d12` |

Finding: the module constant `doppler::AIRLOCK` in `abi/doppler.rs` (`0xeb7c0347...`, the Robinhood profile uses it in `chain.rs`) is not the Base Airlock; the Base profile uses `BASE_DOPPLER_AIRLOCK` (`0x660eaaed...`). On Base the first address emitted 0 `Create` events in 30 days (queried, MEASURED); the Base address emitted 456 to 1,607 a day. The Base launch decoder must take the Airlock from the chain profile, never from the module constant. Flaunch, Virtuals and the other pass1 labels have no ABI module in the repo, so their creation events are not counted by topic (section 6.3 gives their log volume).

### 5.2 Counts per full 0.2 s day (988 fast blocks; 95 percent interval from a bootstrap over 19 days)

| Event | Per block | Per day | Day-to-day min..max | 95 percent interval of the mean |
|---|---|---|---|---|
| ERC-20 Transfer (3 topics) | 26.0 | 11.25 M | 7.44 M..19.93 M | 10.0 M..12.9 M |
| Uniswap v3 style Swap (Uniswap v3, Slipstream, forks) | 3.108 | 1.34 M | 0.77 M..2.00 M | 1.20 M..1.47 M |
| v3 Burn | 1.831 | 791 k | 475 k..1.47 M | 695 k..943 k |
| v3 Mint | 0.778 | 336 k | 164 k..536 k | 297 k..391 k |
| Uniswap v4 Swap | 0.712 | 307 k | 173 k..475 k | 263 k..337 k |
| v4 ModifyLiquidity | 0.568 | 245 k | 0..1.06 M | 123 k..407 k |
| Aerodrome v2 Swap / Sync | 0.141 / 0.159 | 60.8 k / 68.6 k | 0..121 k / 0..138 k | 47 k..74 k / 55 k..84 k |
| Uniswap v2 style Swap / Sync | 0.131 / 0.131 | 56.4 k / 56.4 k | 0..112 k | 43 k..71 k |
| Zora `Swapped` | 0.022 | 9.6 k | 0..69 k | 4.1 k..18.6 k |
| o1 / Clanker v5 hook `Trade` | 0.031 | 13.6 k | 0..34.6 k | 9.1 k..18.6 k |
| WETH Deposit / Withdrawal | 0.287 / 0.279 | 124 k / 121 k | 69 k..190 k / 69 k..225 k | 107 k..141 k / 101 k..137 k |
| ERC-4337 UserOperationEvent | 1.081 | 467 k | not computed | |
| EIP-3009 AuthorizationUsed (USDC style) | 0.687 | 297 k | not computed | |

Day-to-day min of 0 for v2, Aerodrome and v4 ModifyLiquidity means that a 50-block sample hit none that day, not that the day had none. Creation events (PairCreated, PoolCreated, Initialize, Zora, Clanker, Doppler) are not read from this sample; they are counted exactly in section 6.

### 5.3 The log mix (fast regime, 988 blocks, 85,449 logs)

| Share of logs | Event |
|---|---|
| 30.1 percent | ERC-20 Transfer |
| 8.3 percent | one unknown event, 2 topics, 0 data bytes, one emitting contract `0xe844701934d9c6085b292e428f41b911cc0b3872` (topic0 `0x29e088dffd7b...`) |
| 3.6 / 3.3 / 3.2 percent | v3 Swap / ERC-20 Approval / one 1-topic event from `0x4857db57...` |
| 2.6 / 2.2 / 2.1 / 2.1 / 2.0 / 1.9 percent | ERC-721 Transfer / one unknown 2-topic event (`0x4a57204e...`, emitter `0x14f5b419...`) / v3 Burn / pool `Collect(address,address,int24,int24,uint128,uint128)` / position-manager `Collect(uint256,address,uint256,uint256)` / ERC-721 Approval |
| 1.2 / 1.1 percent | ERC-4337 UserOperationEvent / BeforeExecution |
| 0.8 percent | v4 Swap |

All DEX and launchpad events together (the filtered set F1 of section 11.1) are 8.3 percent of logs (MEASURED on 300 peak blocks: 10.1 of 121 logs per block). ERC-20 Transfers are 30 percent. The long tail is spam-like and application-specific.

## 6. New pools and tokens

### 6.1 Creation events per day (MEASURED, `eth_getLogs` over whole days, 30 days: 19 fast, 10 slow, 1 switch)

| Event (factory) | Fast days: mean (min..max) | Slow days: mean (min..max) |
|---|---|---|
| Uniswap v4 `Initialize` (PoolManager) | 2,699 (1,739..4,999) | 2,407 (1,902..2,717) |
| Uniswap v2 PairCreated | 284 (213..363) | 261 (147..332) |
| Uniswap v3 PoolCreated | 43 (7..91) | 81 (18..148) |
| Aerodrome v2 PoolCreated | 7.7 (0..41) | 5.5 (0..17) |
| Slipstream PoolCreated, original and old factories | 0.9 (0..5) | 4.1 (0..21) |
| Slipstream-style, two newer factories (section 6.2): `0xf8f2eb49...` 23.6 (5..56), `0x9cb22058...` 6.0 (1..14) | 29.7 | not read |
| Pancake v3 / Sushi v3 / BaseSwap v2 | 3.1 / 0.7 / 0.5 | 3.8 / 0.4 / 1.0 |
| Zora coins (CoinCreatedV4 + CreatorCoinCreated) | 521 (271..1,092) | 502 (439..600) |
| Clanker v4 TokenCreated | 384 (70..1,507) | 322 (162..747) |
| Clanker v5 + o1 Launched (10 factories) | 309 (117..654) | 73 (13..138) |
| Doppler Airlock `Create` | 775 (456..1,607) | about 500 to 700 |
| All pool creations (v2, v3, aero, slipstream, v4) | 3,068 (2,070..5,338) | not summed |
| All launchpad launches (Zora, Clanker, o1, Doppler) | 1,988 (1,086..3,760) | |

The last 7 full days: pools 5,338 / 4,903 / 3,230 / 3,192 / 3,805 / 4,442 / 4,366; launches 3,579 / 3,760 / 2,377 / 2,212 / 2,698 / 3,599 / 2,832. The trend is up. The repo census of 3,890 `Initialize` for blocks 60,769,254 to 61,201,254 (one day) agrees with our 11-22 and 11-23 counts (3,395 and 4,097).

Registry growth, ESTIMATE: 3,068 new pools a day = 1.1 M a year; launchpad tokens 1,988 a day = 0.73 M a year. Non-launchpad tokens appear through v2, v3 and v4 pool creation (about 3,070 a day minus about 1,990 launch pools, so up to about 1,000 other new pools a day).

### 6.2 Venue share of swaps (fast sample, 4,042 swap logs; pool factory looked up for 89.6 percent of v2, v3 and Aerodrome swaps)

The v3 Swap topic is shared by Uniswap v3, Aerodrome Slipstream and many forks, so the venue is the pool's factory, not the topic.

| Venue | Share of swaps | Per day (ESTIMATE) |
|---|---|---|
| Unidentified factory `0x9cb22058...` (Slipstream-style: emits the Slipstream PoolCreated topic; pools with tickSpacing 1, 50, 100 and dynamic fees) | 30.2 percent | 533 k |
| Uniswap v3 (factory `0x33128a8f...`) | 18.6 percent | 329 k |
| Uniswap v4, all hooks | 17.4 percent | 307 k |
| Unidentified factory `0xf8f2eb49...` (Slipstream-style, same evidence) | 9.0 percent | 158 k |
| Aerodrome Slipstream (original `0x5e7bb104...`, old `0xade65c38...`) | 8.2 percent | 146 k |
| Aerodrome v2 | 2.3 percent | 41 k |
| Uniswap v2 | 1.4 percent | 25 k |
| Sushi v3 `0xc35dadb6...` | 1.2 percent | 22 k |
| Unidentified `0x70fe4a44...` (1.1), `0x0fd83557...` (0.6), `0x8e6a9fcd...` (Aerodrome-style, 0.5), `0xf4502a98...` (0.4) and about 12 more, each under 0.2 percent | 3.1 percent together | 55 k |
| Pool not looked up | 8.6 percent | |

Slipstream-style factories together carry about 47 percent of all swaps. Whether `0x9cb22058...` and `0xf8f2eb49...` are Aerodrome deployments is UNVERIFIED (identification here is by behaviour). Swaps per day by event kind: v3-style 1.34 M, v4 307 k, v2-style 56 k, Aerodrome v2 61 k, total 1.77 M. Swaps per transaction: 1.25 mean, 32.5 percent of swaps sit in transactions with two or more swap logs (maximum 23); 14.8 percent of all transactions contain a swap.

Quote assets in swaps (a swap counts for both tokens of its pool, so shares add to more than 100 percent; v2, v3, aero swaps with a looked-up pool, 4 runs): USDC 47 to 61 percent, WETH 26 to 35 percent, cbBTC 8 to 11 percent, USDT 2 to 4 percent, cbETH under 1 percent. USDC is 6 decimals, WETH 18.

### 6.3 Launchpad address activity (194 pass1 addresses, 988 fast blocks)

Logs per day emitted by the 194 pass1 addresses: about 202,000 (0.54 percent of all logs). By label: Doppler 98.8 k, Clanker 41.1 k, Zora 23.2 k, o1 20.6 k, Flaunch 10.5 k, Flap 6.1 k, Pangea 2.2 k. The other labels (BaseStonk, Virtuals, Base.meme, Embow, Pools CCA, Rwagmi, TheStonks, Bankr, Klik, Feel.cash) emitted no log in 988 blocks.

### 6.4 Distinct pools and tokens active per day

| Measure | Value | Label |
|---|---|---|
| Distinct swap pools in 1,000 contiguous blocks (199 s) | 471 to 633 (mean 574) | MEASURED, 4 runs |
| Distinct ERC-20 emitters in 1,000 contiguous blocks | 430 to 522 (mean 472) | MEASURED, 4 runs |
| Growth, pools in 50 / 100 / 250 / 500 / 1,000 blocks | 87 / 157 / 272 / 398 / 574 (local log-log slope falls 0.85, 0.60, 0.55, 0.53) | MEASURED |
| Growth, ERC-20 emitters over the same windows | 91 / 141 / 238 / 337 / 472 (slopes 0.63, 0.57, 0.51, 0.49) | MEASURED |
| Pools seen in the 50 random blocks of a day | 101 to 169 (mean 132); Chao1 lower bound mean 386 | MEASURED, 19 days |
| Distinct swap pools per full day | 4,000 to 13,000 (mid 7,000) | ESTIMATE: 574 x 432^s, with the slope s averaged over the extra 2.6 decades falling from 0.53 to between 0.30 and 0.50 |
| Distinct ERC-20 emitters per full day | 4,000 to 14,000 (mid 7,500) | ESTIMATE, same formula from 472 |

The exact count needs one full day of swaps. It is an open item (section 12) and falls out of the archive in Phase 6. The scattered power-law fit (570,000 pools a day) is not trusted; it ignores that the pool population saturates.

### 6.5 Concentration (busiest pool and token)

| Source | Top pool share of swaps | Top non-quote token share |
|---|---|---|
| Run peak weekday (4,093 swaps, 199 s) | 8.9 percent (364 swaps = 1.8 a second), next 3.5, 2.6 | 9.4 percent (token `0x8b7dde05...`) |
| Run peak weekend | 4.0 percent | 6.3 percent (`0x07b3d902...`) |
| Run quiet weekday | 4.1 percent | 2.9 percent |
| Run quiet weekend | 5.2 percent | 8.4 percent (`0x07b3d902...`) |
| Day samples 11-20 to 11-24 (147 to 265 swaps each) | 3.1 to 7.9 percent | 2.6 to 6.6 percent |

Token share counts a swap for both tokens of the pool and excludes quote tokens (WETH, USDC, USDT, cbBTC, DAI, USDbC, cbETH). Pool-to-token lookup covered 75 to 82 percent of swaps in the runs; v4 swaps are not resolved to tokens (the v4 swap log carries only the pool id), so their share is by pool id only. ESTIMATE for the busiest token over a day: about 5 percent of 1.77 M = 90,000 trades a day (about 1 a second), up to 9 percent (160,000 a day) in a hot window. Benchmark the busiest-token read at 200,000 rows a day, 73 M a year.

## 7. Trader attribution (L8)

Method: swap logs from the 988 fast day-sample blocks (4,042 swaps) joined to their transaction `from` and `to` (from the same receipts). v2, v3 and Aerodrome logs have `sender` (topic 1) and `recipient` (topic 2); v4 logs have only `sender` (topic 2, the router or hook caller). A random 500 swaps (seed 500) are the headline sample; all 4,042 and the 14,614 swaps of the four runs are given as a check.

| Property | Random 500 | All 4,042 | Runs (n = 14,614; range over the 4 runs) |
|---|---|---|---|
| tx.from equals recipient (base: v2, v3, aero swaps) | 8.9 percent (36 of 406) | 11.6 percent | 10.4 percent (7.8 to 14.7) |
| tx.from equals swap sender | 0 percent | 0.3 percent | 0.2 percent (0.0 to 0.3) |
| tx.to is a known router or aggregator, incl. EntryPoints | 19.0 percent | 18.8 percent | 16.7 percent (11.3 to 26.1) |
| of which EntryPoint (ERC-4337 bundles) | 5.2 percent | 5.5 percent | 5.7 percent (2.5 to 9.5) |
| Recipient is the contract that the tx called (tx.to) | 47.2 percent | 44.2 percent | 50.2 percent (42.6 to 54.5) |
| Recipient is a known router | 1.8 percent | 1.8 percent | |
| Recipient is a known pool (multi-hop leg) | 4.2 percent | 4.1 percent | |
| v4 swap sender is a known router | 30.9 percent of v4 swaps | | |
| tx.to unlisted contract, beneficiary is not tx.from | 76.4 percent | 74.3 percent | 77.3 percent (65.5 to 83.8) |
| tx.to unlisted contract, beneficiary is tx.from | 4.6 percent | 6.9 percent | 6.0 percent (4.7 to 8.3) |

Named router share of swaps: Uniswap Universal Router 5.5 percent (27.9 percent of v4 swaps), ERC-4337 EntryPoint v0.6 4.5 percent, SwapRouter02 2.9 percent, 0x AllowanceHolder 2.4 percent, Aerodrome Router 1.2 percent, EntryPoint v0.7 0.8 percent, Kyber 0.8 percent, 1inch v6, Paraswap, LI.FI, EntryPoint v0.8 each 0.2 percent or less.

What dominates instead: unlisted contracts. 667 distinct `tx.to` addresses in 14,628 swaps; top 5 cover 40.4 percent of swaps, top 20 cover 62.6 percent.

| tx.to (top, unlisted) | Share of swaps | Code size | Swaps per tx | Distinct senders | Recipient is the contract itself |
|---|---|---|---|---|---|
| `0x278d858f05b94576c1e6f73285886876ff6ef8d2` | 19.1 percent | 687 bytes (tiny proxy) | 1.0 | 268 | 93 percent |
| `0x83d55acdc72027ed339d267eebaf9a41e47490d5` | 8.0 percent | 22,679 | 1.0 | 105 | 0 percent |
| `0x29be31e7ef434a74d69da1cb6b51ad65c83e9a7b` | 4.0 percent | 23,839 | 1.03 | 57 | 99 percent |
| `0xb88bb63113b50ff258138d8349e8521e2bf43654` | 2.7 percent | 23 bytes (EIP-7702 delegation of an EOA) | 1.7 | 123 | 71 percent |
| `0x0bb5bf32ea747f497e530ad1446db010aa15ae81` | 2.4 percent | 1,104 | 1.0 | 20 | 100 percent |
| `0x4752ba5dbc23f44d87826276bf6fd6b1c372ad24` | 2.2 percent | 17,891 | 1.0 | 148 | 36 percent (v2 only) |

Reading: for about half of swaps the named beneficiary is the contract the user called, so a rule "beneficiary unless a known router" returns that contract. A hand list of 18 known router and EntryPoint addresses explains only 19 percent of swaps. The one source of truth is data: the recipient has code, or equals `tx.to`, or the swap is a leg of a multi-hop. For ERC-4337 bundles (5.2 percent) the trader is the `sender` of the `UserOperationEvent` in the same transaction, not `tx.from` (the bundler) and not necessarily the swap recipient. EIP-7702 transactions (type 0x4, 0.3 percent of txs) make `tx.to` an EOA with 23 bytes of delegation code, so code length alone is not "is a router".

## 8. Reorgs and finality

| Test | Blocks | Recheck | Replaced | No answer |
|---|---|---|---|---|
| Head blocks first read 22 s (p50) old (p95 40 s); 5 rounds of 40 | 200 | 30 s, primary | 0 | 0 |
| same | 200 | 300 s, primary | 0 | 0 |
| same | 200 | 300 s, other RPC (publicnode) | 0 | 0 |
| same | 200 | 1,800 s, primary | 0 | 0 |
| Fresh head blocks, polled `latest` every 0.6 s; first read 0.69 s (p50), 1.19 s (p95), 2.42 s (max) after the block timestamp | 759 | 30 s, primary | 0 | 0 |

Also: parent hash chain broken between adjacent head blocks in one pass 0 of 195; the same height returned a different hash on a later poll 0 times in 759 polls. Total 959 head blocks, 0 reorgs, in about 45 minutes of observation. That is evidence that the unsafe head rarely reorgs, not proof of zero. A sequencer restart or an L1 event can still cause one; checkpoints must keep the real block hash and check the parent hash.

Finality lag (20 polls over 10 minutes, both RPCs agree):

| Tag | Lag in blocks (min / median / max) | Lag in seconds (min / median / max) |
|---|---|---|
| `safe` | 77 / 203 / 586 | 16 / 40 / 117 |
| `finalized` | 7,300 / 8,560 / 9,979 | 1,460 / 1,712 / 1,996 |

`safe` advanced 2,662 blocks in 536 s; `finalized` advanced 0 in the same period (it moves in jumps). Block header timestamps have 1 second resolution, so five blocks share a timestamp.

## 9. L1 fee and receipt fields

Every receipt (100 percent of 184,000 sampled, all types) carries these OP Stack fields: `l1Fee`, `l1GasUsed`, `l1GasPrice`, `l1BaseFeeScalar`, `l1BlobBaseFee`, `l1BlobBaseFeeScalar`, plus `depositNonce`, `depositReceiptVersion`, `blobGasUsed`, and a new field `daFootprintGasScalar`. There is no `l1FeeScalar`. Deposit transactions (type 0x7e) have `l1Fee` of 0.

| Measure | Fast (0.2 s, 82,474 tx) | Slow (2 s, 101,944 tx) |
|---|---|---|
| Deposit txs per block | 2.00 (9 percent of all tx rows) | 1.01 |
| Mean `l1Fee` per non-deposit tx | 5.4e9 wei (5.4e-9 ETH) | 4.3e10 wei |
| Mean L2 fee (gasUsed x effectiveGasPrice) per non-deposit tx | 4.3e12 wei | 3.6e12 wei |
| L1 fee share of total fee | 0.1 percent (per block p5 0.0, p50 0.1, p95 0.6) | 1.2 percent (p95 0.7) |
| Mean `l1GasUsed` per non-deposit tx | 3,421 | 3,971 |
| Failed (status 0) txs | 8.5 percent | 5.6 percent |

Transaction types: type 2 92.4 percent, legacy 5.1 percent, deposit 2.0 percent, EIP-7702 type 4 0.3 percent, type 1 0.1 percent. Contract creations 0.2 percent. The L1 fee is a rounding error against the L2 fee now, but it is stored as a field and must stay known/unknown, never zero (a deposit has a real 0).

## 10. Block time history (from 43 history points)

Block time was 2.00 s from the first sampled block (1.96 M, 2023-07-30) to block 52.43 M (2026-10-10), then 0.20 s after 53,556,127. Of 62.12 M blocks, 53.56 M are 2 s blocks and 8.56 M are 0.2 s blocks (19.8 days at 0.2 s). One 1 M-block folder is 23 days before the switch and 55.6 hours after it. Transactions per block over history (mean of 12 contiguous blocks at each point): 9 (2023-09) to 20 (2023-07), 50 to 85 (2024-04 to 2024-09), 150 to 210 (2024-10 to 2025-03), 250 to 420 (2025-06 to 2025-11), 130 to 350 (2026-01 to 2026-10). Each point has high variance (two passes at the same place differ up to 2x), so history is coarse.

## 11. Derived sizing (ESTIMATE, formulas shown)

### 11.1 Trades

| Item | Formula | Value |
|---|---|---|
| Trades per day (one row per swap log) | measured swap logs/day, fast regime | 1.77 M mean (1.23 M..2.52 M over 19 days) |
| per second | 1.77 M / 86,400 | 20.5 (peak day 29.2) |
| per year | 1.77 M x 365 | 645 M |
| by kind | v3-style 1.34 M, v4 307 k, v2-style 56 k, Aerodrome v2 61 k | |
| Trades table size | 645 M x 72.9 B (Robinhood measured B/trade, a proxy) | about 47 GB a year (not a Base measurement) |
| Trades in one write window | 20.5 /s x window seconds | 1 s = 21, 5 s = 103, 20 s = 410 |

The old 20-block window is 4 s now (20 x 0.2 s) and was 40 s before 2026-11-05. Choose windows in seconds.

### 11.2 Raw archive per day (measured zstd on column-split bytes of 600 contiguous blocks; two windows agreed within 2 percent)

| Table | Raw bytes per row | zstd-3 bytes per row | zstd-19 |
|---|---|---|---|
| logs (block, tx index, log index, tx hash, address, 4 topics, data) | 272 B | 26.1 B | 22.3 B |
| transactions without calldata (hash 32 B is incompressible) | 132 B | 56.2 B | |
| calldata (`input` after the 4-byte selector) | 367 B per tx | 65.9 B | |
| receipts (status, gas, l1 fields) | 73 B | 12.0 B | |
| blocks (hash, parent, number, ts, gas, base fee) | 96 B | 41.7 B | |

Compression of real Parquet will be 10 to 20 percent worse than raw zstd on these columns (page and dictionary overhead). Pass1 in Blob, MEASURED, is 73.7 B per log (7.41 GB for 100.6 M logs, launchpad contracts, bigger data fields, tx hash included) and 52.7 B per transaction, so launchpad logs cost 2.8x the dense average.

| Scope per full day | Logs/day | Compressed per day | Per year |
|---|---|---|---|
| (a) Dense: all logs | 37.5 M x 26.1 B | 0.98 GB | 357 GB |
| (a) plus tx (no calldata) 9.51 M x 56.2 B = 0.53 GB, receipts x 12.0 B = 0.11 GB, blocks 432,000 x 41.7 B = 0.018 GB | | 1.64 GB | 0.60 TB |
| (a) plus calldata 9.51 M x 65.9 B = 0.63 GB | | 2.27 GB | 0.83 TB |
| (b) Topic-filtered DEX + launchpad logs (F1) | 3.12 M (8.3 percent of logs) x 60.5 B measured = 0.19 GB | logs 0.19 GB; plus the 21.4 percent of txs holding them (2.04 M x (56.2 + 12.0 B) = 0.14 GB) plus blocks 0.018 GB = 0.35 GB | 126 GB |
| (b) with calldata of those txs | + 2.04 M x 65.9 B = 0.13 GB | 0.48 GB | 175 GB |
| (b2) F1 plus ERC-20 Transfer | 14.4 M logs | F1 total 0.35 GB + 11.25 M x 26.1 B = 0.29 GB = 0.64 GB | 234 GB |
| Pass1 style: 194 launchpad addresses only | 0.20 M logs x 73.7 B | 15 MB | 5 GB |
| JSON as served by the RPC (not an archive format) | | receipts 39.0 GB + blocks 15.7 GB = 54.7 GB | 20 TB |

F1 = v2/v3/aero Swap, Sync, Mint, Burn; v4 Swap and ModifyLiquidity; Zora Swapped; o1 and Clanker v5 Trade; all creation topics of section 5.1. The F1 compressed size was measured on 300 peak-hour blocks (3,023 logs, 1,889 txs); logs per day were scaled by the share of dense logs (8.3 percent) from the same blocks.

Reading: dense logs cost only about 2.8 times the filtered set (0.98 GB vs 0.35 GB a day including tx), and everything fits in under 1 TB a year. This reverses the "selected addresses only" shape of pass1 (which could not rebuild anything outside 194 addresses).

### 11.3 Live ingest budget (5 blocks/s)

| Option | Requests/s | Inbound JSON | Parallel requests in flight | Label |
|---|---|---|---|---|
| `eth_getBlockReceipts` only (has `from`, `to`, logs, L1 fields) | 5.0 | 450 KB/s = 38.8 GB/day | 1.9 (5 x 0.37 s) | ESTIMATE from MEASURED sizes |
| plus `eth_getBlockByNumber(full)` (calldata, block header) | 10.0 | 631 KB/s = 54.5 GB/day | 3.7 | ESTIMATE |
| plus head polling or `eth_subscribe newHeads` | +1 or 0 | | | |
| `eth_getLogs` by topic across a window of W blocks (keyed RPC only) | 5/W | small | | public RPC blocked, see section 4 |
| What I achieved on the public RPC | 3.3 | | | MEASURED: 1.65 blocks/s with 2 calls per block, 33 percent of chain speed |

The public RPC at about 5 requests a second cannot follow the head: it gives 1 to 2.5 blocks a second. Live ingest needs a keyed provider or a node, with a block stream (WebSocket) and room for 10 requests a second.

### 11.4 Full history 0 to head

| Item | Formula | Value | Label |
|---|---|---|---|
| Blocks | head 62.12 M | 62.12 M (53.56 M at 2 s, 8.56 M at 0.2 s) | MEASURED |
| Transactions | trapezoid of tx/block over 43 points, block 0 to head | 8.3 G (two interleaved subsets: 8.30 G and 8.38 G) | ESTIMATE, plus or minus 25 percent |
| Logs | same | 30.5 G | ESTIMATE, plus or minus 25 percent |
| Log bytes, topics+data | | 5.0 TB | ESTIMATE |
| RPC JSON, receipts / blocks | | 31 TB / 14 TB | ESTIMATE |
| Compressed archive: logs 30.5 G x 26.1 B, tx 8.3 G x 56.2 B, receipts 8.3 G x 12.0 B, blocks | | 0.80 + 0.47 + 0.10 + 0.003 = 1.37 TB; with calldata (3.9 TB raw x 0.18) + 0.71 TB = 2.07 TB | ESTIMATE |
| RPC requests to download via JSON-RPC | 2 per block x 62.12 M | 124 M: 288 days at 5 req/s, 29 days at 50, 3 days at 500 | ESTIMATE |

Pass1 holds 10.56 GB for blocks 19 M to 49 M and 194 addresses, which is under 1 percent of the dense archive. A full-history download needs HyperSync or a node, not a public RPC.

## 12. Findings that change the design, open questions, next actions

### 12.1 Findings that change the design

| # | Finding | Effect |
|---|---|---|
| 1 | The block time changed 2 s to 0.2 s at block 53,556,127 (2026-11-05 18:00:01 UTC). "Block time MEASURED 0.2 s" in the audit is true only since then | Folders and windows by block number mix regimes (1 M blocks = 23 days before, 55.6 hours after). Use time or log-count work units; partition by time; the 20-block window is 4 s now |
| 2 | The archive can be dense. All logs plus txs, receipts, blocks: 1.64 GB a day, 0.6 TB a year, 1.4 TB for all history (2.1 TB with calldata) | Reverses the pass1 "194 addresses only" scope; restores L10 (keep all logs, receipts, calldata). Decision D2 for Anand |
| 3 | The public RPC cannot do live ingest or backfill: `mainnet.base.org` blocks `eth_getLogs`; publicnode needs an address; 124 M requests for history | Keyed provider or node for live; HyperSync for history; set `ST_EVM_RPC_MAX_RPS` accordingly (L15) |
| 4 | A router list does not solve the trader rule: 19 percent of swaps via known routers, 50 percent have the recipient equal to `tx.to`, 76 percent go through unlisted contracts (top 20 contracts = 63 percent) | Rule L8 must be data-driven: recipient has code, or equals `tx.to`, or is a multi-hop leg, then fall back to `tx.from`; ERC-4337 (5.2 percent) uses UserOperationEvent.sender; EIP-7702 EOAs have 23-byte code |
| 5 | The v3 `Swap` topic is shared by Uniswap v3, Slipstream and forks; Slipstream-style factories hold about 47 percent of swaps and two of them are not in the repo | Venue must come from a pool registry keyed by factory, not from topic0. Identify `0x9cb22058...`, `0xf8f2eb49...` |
| 6 | Doppler `Create` on Base comes from `0x660eaaed...` (`BASE_DOPPLER_AIRLOCK`, 456 to 1,607 a day), not from the module constant `doppler::AIRLOCK` (`0xeb7c0347...`) | A decoder or test that reads the module constant sees no Base launches; always read the Airlock from the chain profile |
| 7 | 2 deposit transactions a block (9 percent of tx rows) in the fast regime; 1 before | Exclude type 0x7e from the trade and trader paths; keep them in the dense archive |
| 8 | Reorgs: 0 in 959 head blocks; `safe` 40 s, `finalized` 28.5 min behind | Commit depth of a few seconds is enough at the unsafe head; the real-hash checkpoint rule stays; the 28.5 min bound matters only for the archive tail |
| 9 | Trades 1.77 M a day (645 M a year), 20.5 a second; busiest pool 3 to 9 percent of swaps (about 90,000 trades a day) | Sizing for trades and the busiest-token benchmark (L18); the 8-pool cap (L36) is irrelevant until pool counts per token are measured |
| 10 | 8.3 percent of all logs come from one contract; 30 percent are ERC-20 Transfers | Per-topic filters pay: a filtered store (F1) is 0.35 GB a day vs 1.64 GB dense; Transfer-only tokens do not need all Transfers |
| 11 | v4 `Initialize` 1,739 to 4,999 a day and rising; launchpad launches 1,086 to 3,760 a day | Registry sized for about 1.1 M pools and 0.7 M launch tokens a year; a daily token count above Robinhood's whole chain (2.2 M tokens) within 2 years |
| 12 | Receipts carry new `daFootprintGasScalar`; L1 share of fee is 0.1 percent | Store the field; L1 fee is no longer a trading bound issue (B-TRD fee bound) |

### 12.2 Open questions

| # | Question | Needed for |
|---|---|---|
| Q1 | Exact distinct pools and tokens with at least one swap per full day (estimate range 4,000 to 14,000) | Registry size, active-set design |
| Q2 | Identity of Slipstream-style factories `0x9cb22058...`, `0xf8f2eb49...`, `0x70fe4a44...`, `0x0fd83557...`, `0xf4502a98...`, `0x8e6a9fcd...` | Venue registry, PoolCreated topics for new pools |
| Q3 | Which contracts are the unlisted top `tx.to` (`0x278d858f...`, `0x83d55acd...`, `0x29be31e7...`)? Bot or aggregator? | Router and trader rule |
| Q4 | Who is the one contract emitting 8.3 percent of logs (`0xe8447019...`)? | Whether to drop its logs from the dense archive |
| Q5 | Creation events for Flaunch, Virtuals, Base.meme, Embow, Rwagmi, BaseStonk and others (no ABI in repo, no logs in 988 blocks except Flaunch, Flap, Pangea) | Launchpad coverage |
| Q6 | Reorg frequency over days, not 45 minutes; behaviour at sequencer restarts and L1 reorgs | Commit depth, L5 checkpoint |
| Q7 | Real Parquet size with zstd on `base_raw` columns (here: column-split bytes through `zstd` CLI) | Archive size, D2 |
| Q8 | Sample noise of the history integral (plus or minus 25 percent, 12 blocks a point) | Download plan, cost |
| Q9 | Which keyed RPC and its limits for live and for the gap fill | Plan and budget |
| Q10 | Peak load behaviour (a 5x day), only the 19 days seen here | Capacity |

### 12.3 Next actions

| # | Action | Owner |
|---|---|---|
| 1 | Feed section 1 and 11 into `design/REQUIREMENTS.md`, `PHYSICAL_SCHEMA_DESIGN.md` (partitions by time, not block number), `ARCHIVE_AND_REPLAY_DESIGN.md` (dense archive) | orchestrator |
| 2 | Ask Anand for decision D2 (dense archive of all logs, receipts and calldata) with the numbers in section 11.2 | orchestrator |
| 3 | Open item: make Doppler decoding read the Airlock from the chain profile only; add the Slipstream-style factories and the Doppler initializers to the venue list | decoder task |
| 4 | Open item: replace the router list with the data-driven trader rule, with ERC-4337 and EIP-7702 cases, and test it on the sample files in `evidence/phase2/data/days.jsonl.gz` | trader task |
| 5 | Re-run `collect.py days` on a keyed RPC for one full day of swaps to close Q1; run the real Parquet size test (Q7) | Phase 6 |
| 6 | Extend reorg observation to 24 hours (script `reorg.py`, `sniff.py`) with a keyed RPC | Phase 8 |

## 13. Files

| File | What it is |
|---|---|
| `evidence/phase2/scripts/` | `rpc.py` (rate-limited client, per-endpoint limit, 429 backoff), `keccak.py` and `topics.py` (topic hashes), `collect.py` (days, runs, history stages), `creations*.py` (whole-day `eth_getLogs`), `pools.py` and `pools2.py` (pool factory and tokens), `reorg.py`, `sniff.py`, `switch.py`, `rawsample.py` (zstd test), `topto.py`, `analyze.py` to `analyze4.py`, `run_all.sh` |
| `evidence/phase2/data/` | Gzipped per-block records (`days.jsonl.gz`, `run_*.jsonl.gz`, `history.jsonl.gz`), `creations*.jsonl.gz`, `pools.jsonl.gz`, `reorg.jsonl.gz`, `sniff.jsonl.gz`, `rawsample*.json`, `analysis_part*.json`, `day_bounds.json`, `switch.json`, `top_to.json` |
| `evidence/phase2/output/` | Raw printed results `out_part1.txt` to `out_part4.txt` (every table in this file) |

No keyed RPC URL was used or printed. No database, Blob, VM or cluster was touched. The clone `~/TrenchersAI/solana-terminal` was read only through `git show origin/Base:<path>`.
