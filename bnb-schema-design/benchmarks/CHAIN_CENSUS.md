# BNB Chain census (phase 2): the real workload

**Purpose:** Measure BNB Chain (56) as it is today so sort keys, partitions and sizing come from data, not guesses.
**Summary:** BNB runs 0.45 s blocks (2.22 blocks/s), about 16.7M tx and 112M logs per day, of which about 5.6M are swap-type events (65 per second on average). Only about 12 to 17 percent of those events fall in venues the `BNB` branch decodes. No reorg was seen in 25 minutes.
**Status:** COMPLETE for what a public RPC can give. Day-level numbers come from a 1-in-60 sample (24 one-minute windows, one per hour). HyperSync was NOT used (see CEN-01).
**Owner session:** bnb-schema phase 2 chain census agent
**Last updated:** 2026-11-25
**Sources:** public RPC `bsc-dataseed.bnbchain.org` (at most 5 calls/s, about 5,900 calls in total), openchain.xyz signature lookup (topic hashes only), code on `origin/BNB` (`venues/four_meme.rs`, `venues/flap.rs`, `chain.rs`), `audits/INFRASTRUCTURE_AUDIT.md`, `audits/INDEXER_CORRECTNESS_AUDIT.md`. Scripts: `benchmarks/census_scripts/` (raw results in `census_scripts/results/`).
**Open questions:** (1) A HyperSync token would let us count the whole day exactly instead of sampling (CEN-01). (2) The exact quote assets and tokens behind the 29 percent of trades with no non-quote token. (3) Is the sale/buy ratio of four.meme (58 vs 297 sampled) real? (CEN-07).
**Next actions:** Use these numbers in `design/PHYSICAL_SCHEMA_DESIGN.md`. If Anand supplies a token, re-run `c3`/`c7` as an exact one-day HyperSync count (about 1 day of data, allowed by D4).

Rule D4 (owner): no history download or bulk pull; another engineer backfills BNB. Nothing here downloaded history. Only 3,192 sampled blocks (about 1.7 percent of one day) plus about 1,200 header and call reads were fetched, and nothing was touched on `hood-bf-vm`.

Method for every "per day" figure: stratified sample of day 2026-11-24 UTC (blocks 135,363,158 to 135,555,088, 191,931 blocks). One window per hour, random offset, 133 consecutive blocks (about 59 s) each, read with `eth_getBlockReceipts` (24 windows, 3,192 blocks, 277,425 tx, 1,855,209 logs). Day value = sample x 60.13. The 95 percent range uses the spread between the 24 windows. Counts of rare events (launches) use a Poisson range. Everything below is MEASURED in the sample and ESTIMATE when scaled to a day.

## 1. Block rate and history

| Fact | Value | Label | Method |
|---|---|---|---|
| Head when measured | 135,663,072 (ts 1795613410 s) | MEASURED | `eth_getBlockByNumber latest`, `c1_blockrate.py` |
| Blocks in last 24 h | 191,947 in 86,400 s = 2.2216 blocks/s = 0.4501 s per block | MEASURED | binary search for the block at head-24h by timestamp |
| Interval from `milliTimestamp`, last 2,000 blocks | 0.450 s | MEASURED | header field `milliTimestamp` |
| Blocks per hour over the last 24 h | 7,993 to 8,000 (mean 7,998) | MEASURED | 25 hour boundaries by timestamp search |
| Blocks on 2026-11-24 UTC | 191,931 (135,363,158 to 135,555,088) | MEASURED | same |
| Gas limit | 79.4M to 80.0M, average gas used 14.9M (19 percent) in 300 random headers | MEASURED | `c11` |
| Genesis | 2020-04-20 (ts 1587390414); block 8k-ish still 14 s intervals (early chain) | MEASURED | timestamp at block 0 |

Block-time milestones (found by timestamp bisection to about 200 blocks; fork names are my labels, ESTIMATE):

| Block (approx) | Date UTC | Interval before to after | Likely fork |
|---|---|---|---|
| 0 to 7,812 | 2020-04-20 to 2020-08-29 | 14.3 s to 3.0 s | launch period |
| 48,773,515 | 2025-04-29 05:02 | 2.66 s (average over mixed span) to 1.5 s | Lorentz |
| 52,336,952 to 52,337,108 | 2025-06-30 02:26 | 1.5 s to 1.0 s to 0.75 s (two steps within 156 blocks) | Maxwell |
| 75,140,546 | 2026-01-14 02:29 | 0.75 s to 0.45 s | Fermi |

Blocks per day by era: 28.8k (3 s), 57.6k (1.5 s), 115.2k (0.75 s), 191.9k (0.45 s). 135.66M blocks exist; 60.5M of them (45 percent) are in the 0.45 s era, which is only 313 days.

## 2. Reorgs and finality

| Fact | Value | Label | Method |
|---|---|---|---|
| Heads observed | 597 distinct heads over 25 min (each polled about every 2.5 s, so about 18 percent of blocks) | MEASURED | `c2_reorg.py` |
| Heads later replaced | 0 of 588 re-checked (each re-checked at least 30 blocks, 13.5 s, later) | MEASURED | compare stored hash with canonical hash at that height |
| Parent-hash breaks between consecutive observed heads | 0 | MEASURED | |
| Hash-chain continuity | 600 consecutive blocks, 0 parent hash mismatches | MEASURED | `c11` |
| Uncle evidence | `sha3Uncles` is the empty-list hash in all 300 headers; difficulty 2 (in-turn) in 300 of 300; 36 distinct validators in 300 blocks, top validator 6.3 percent | MEASURED | `c11` |
| `finalized` minus `latest` | median 0 blocks, 95th percentile 1, max 2 (lag in seconds: median 0, max 1). Lowest value -92 blocks = load balancer served `finalized` from a node ahead of the `latest` node | MEASURED | 597 cycles |
| Reorg rate bound | 0 of 588 means under 0.5 percent of heads at 95 percent confidence (rule of three). One 25-minute test cannot see rare events | ESTIMATE | |

Reading: with fast finality the `finalized` tag trails the head by about 0 to 2 blocks (under 1 s). The 15-block safe depth in `config.rs:250` is far more than this evidence needs, but a longer observation (days, over WebSocket) is still required before choosing a smaller one. This is open, not closed.

## 3. One day: blocks, transactions, logs

| Metric (2026-11-24) | Day value | 95 percent range | Label |
|---|---|---|---|
| Blocks | 191,931 | exact | MEASURED |
| Transactions | 16.68M (86.9 per block) | +-1.3M | ESTIMATE |
| Failed transactions | 0.49M (2.9 percent) | +-0.12M | ESTIMATE |
| Logs | 111.6M (581 per block, 6.7 per tx) | +-8.4M | ESTIMATE |
| Average log data | 65 bytes, 3.1 topics (raw log about 223 bytes with topics) | | MEASURED |
| Transactions with calldata | 85.8 percent, average calldata 524 bytes | | MEASURED (16,867 tx) |
| Transactions with value | 18.5 percent | | MEASURED |
| Transactions with at least one trade event | 3.64M (21.8 percent of all tx) | | ESTIMATE |
| Blocks with at least one trade event | 99.8 percent | | MEASURED |

Log counts by topic0 (day, ESTIMATE; names via keccak of the signature or openchain lookup):

| Event | Per day | Share of logs |
|---|---|---|
| ERC-20 Transfer (3 topics) | 45.4M +-3.8M | 40.7 percent |
| ERC-1155 TransferSingle | 8.2M | 7.4 percent |
| Approval | 8.1M | 7.3 percent |
| FeedUpdated (oracle, not a trade) | 6.5M | 5.8 percent |
| OrderFilled (order-book/prediction market) | 2.3M | 2.1 percent |
| FeeCharged | 2.3M | 2.1 percent |
| **PancakeSwap v3 Swap (9-arg, protocol-fee variant)** | **2.26M** | 2.0 percent |
| V2 Sync | 1.82M | 1.6 percent |
| **v2 Swap (Pancake, Uniswap, Biswap, Ape and forks)** | **1.76M** | 1.6 percent |
| FeeRefunded, Credited, TransferWithUIAmount, TransferBatch, MakerRebateDistributed, PositionSplit, TransferFlapToken, OrdersMatched, FlapDividendShareChanged | 0.9M to 1.7M each | about 1 percent each |
| **Pancake Infinity CL Swap** | **0.73M** | 0.7 percent |
| **v3 Swap (Uniswap v3 and forks, 7-arg)** | **0.45M** | 0.4 percent |
| **Uniswap v4 Swap** | **0.27M** | 0.2 percent |
| v2 Mint / Burn | 36k / 5.6k | |
| v3 Mint / Burn / Collect | 15.7k / 31.0k / 24.2k | |
| v4 ModifyLiquidity | 51k | |
| **Flap TokenBought / TokenSold** | **68k / 48k** | |
| **four.meme TokenPurchase / TokenSale** | **17.9k / 3.5k** | |
| **Pancake Infinity Bin Swap** | **1.0k** (17 sampled events only) | |

About 12 non-trade event kinds each exceed 1M per day: logs are dominated by transfers, approvals, oracle updates and order-book events, not swaps. ERC-20 Transfer alone is 41 percent of all logs.

## 4. Swap events, venues and the top 50 contracts

Trade events per day (all kinds above in bold): **5.61M (ESTIMATE, 93,294 sampled)**, 65 per second on average.

| Family | Per day | Share |
|---|---|---|
| PancakeSwap v3 | 2.26M | 40.3 percent |
| v2 (all forks) | 1.76M | 31.3 percent |
| Pancake Infinity CL | 0.73M | 13.1 percent |
| Uniswap v3 and forks | 0.45M | 8.0 percent |
| Uniswap v4 | 0.27M | 4.8 percent |
| Flap curve | 0.12M | 2.1 percent |
| four.meme curve | 0.021M | 0.4 percent |
| Pancake Infinity Bin | 0.001M | 0.02 percent |

Top 50 trade-emitting contracts (by sampled trade events; day = sample x 60.1; 5,166 distinct trade-emitting addresses were seen in the sample, so the tail is long). The five singleton managers hold their pools inside one address; per-pool numbers are in section 6. Factory labels marked "memory" were not verified against code; `factory()` itself was read on chain (`c8_resolve.py`). Pair names could not be decoded (symbol decoding failed), so addresses only.

| # | Contract | Day est. | Share | Venue |
|---|---|---|---|---|
| 1 | 0xa0ffb9c1ce1fe56963b0321b32e7a0302114058b | 734k | 21.0 pct of top-50 total | Pancake Infinity CLPoolManager (singleton, memory) |
| 2 | 0x172fcd41e0913e95784454622d1c3724f546f849 | 304k | 8.7 | Pancake v3 pool |
| 3 | 0x28e2ea090877bf75740558f6bfb36a5ffee9e9df | 269k | 7.7 | Uniswap v4 PoolManager (in repo code) |
| 4 | 0x26deb24a2623cf54452ab5183e2c34551831d54d | 155k | 4.4 | Pancake v3 pool |
| 5 | 0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0 | 116k | 3.3 | Flap Portal (in repo code) |
| 6 | 0x1ce0cc3d473dc5938e55c78eae9ff17bbd99c972 | 74k | 2.1 | v3 pool of unlabeled factory 0x3051540bfee1110a9533a961d87e5725e24... |
| 7-9 | 0x49986efb..., 0xb433ae7e..., 0x4d3bf29b... | 73k, 68k, 61k | 2.1, 2.0, 1.7 | Pancake v3 pools |
| 10 | 0xcaaf3c41a40103a23eeaa4bba468af3cf5b0e0d8 | 59k | 1.7 | Pancake v2 pair (factory in repo code) |
| 11 | 0x47a90a2d92a8367a91efa1906bfc8c1e05bf10c4 | 53k | 1.5 | Uniswap v3 pool (memory) |
| 12-16 | 0x9f599f3d..., 0xf2688fb5..., 0x0e6e1f47..., 0xa5dbeaf1..., 0x57cf8c65... | 44k to 36k | 1.3 to 1.0 | Pancake v3 pools |
| 17 | 0x16b9a82891338f9ba80e2d6970fdda79d1eb0dae | 35k | 1.0 | Pancake v2 pair |
| 18-21 | 0xfff4857a..., 0xcbeaad78..., 0xfc584625..., 0x4620f5c1... | 35k to 32k | 1.0 to 0.9 | Pancake v3 pools |
| 22 | 0xb720ea2a201c03578cca05191e8b4ab859704cfe | 29k | 0.8 | Pancake v2 pair |
| 23-50 | full list with counts in `census_scripts/results/c12_top50.json` | each 0.4 to 0.8 pct | | 22 more Pancake v3 pools, 6 more Pancake v2 pairs (#26, 31, 36, 38, 39, 42), 3 more Uniswap v3 (#24, 35 and 11), unlabeled factory 0xcb010ed3... (#44), four.meme TokenManager2 (#37, 18k) |

The top 50 addresses hold 83 percent of sampled trade events, but only because of the singleton managers. By real pool (manager pool id), the top 10 pools hold 18.2 percent and the top 50 pools 37.6 percent. Pancake v3 pools dominate the named list (about 35 of the top 50).

## 5. Share covered by the decoded venues

Decoded per the indexer audit: four.meme TokenManager2, Flap Portal, OpenFour core, a Uniswap v4 pool lane, and PancakeSwap v2 pairs of graduated launchpad tokens only.

| Bucket | Events per day | Share of 5.61M | Label |
|---|---|---|---|
| four.meme + Flap curves | 0.137M | 2.4 percent | MEASURED sample |
| v2 swaps where the traded token ends in 4444, ffff, 7777 or 8888 (launchpad vanity suffixes), an upper bound for "graduated launchpad pair" | 0.53M | 9.4 percent | ESTIMATE (heuristic) |
| Uniswap v4 (counted only if the lane follows all pools, an upper bound) | 0.27M | 4.8 percent | ESTIMATE |
| **Decoded, minimum** | **0.67M** | **11.9 percent** | ESTIMATE |
| **Decoded, maximum** | **0.93M** | **16.7 percent** | ESTIMATE |
| **Not decoded** | **4.7M to 4.9M** | **83.3 to 88.1 percent** | ESTIMATE |

Not decoded at all: PancakeSwap v3 (40.3 percent), Pancake Infinity CL and Bin (13.1 percent), Uniswap v3 (8.0 percent), v2 pairs of non-launchpad tokens (about 22 percent). OpenFour trade topics were not separable in this sample (topic 0x8728... 8.7k per day on its core contract, meaning unproven).

## 6. Tokens, traders, rates

| Metric (per day) | Observed in sample | Day estimate | Label / method |
|---|---|---|---|
| Trade events | 93,294 | 5.61M | ESTIMATE |
| Trades per second, average | | 64.9 | ESTIMATE |
| Trades per second, slowest / median / fastest sampled minute | 35 / 65 / 100 | | MEASURED (24 minutes) |
| Busiest sampled minute | 5,974 trades | the true peak minute of the day is higher than any of 24 samples; expect 1.3 to 2 times (150 to 200 per s) | ESTIMATE |
| Most trades in one block (0.45 s) | 195 | | MEASURED (3,192 blocks) |
| Most trades in 2 blocks (0.9 s) | 316 (about 350 per s) | | MEASURED |
| Distinct tokens traded | 3,286 in 24 minutes | about 32,000 (growth fit exponent 0.56 from 1 to 24 minutes, extended to 1,440); true value between 3.3k and about 700k, so treat as order 10^4 | ESTIMATE, weak |
| Distinct pools (pool id for managers) | 6,022 | about 56,000 | ESTIMATE, weak |
| Distinct transaction senders (`tx.from`) of trades | 19,462 | about 510,000 (fit exponent 0.79) | ESTIMATE |
| Distinct named beneficiaries (swap recipient or curve account) | 11,430 | about 320,000 | ESTIMATE |
| Trades with no non-quote token (WBNB, USDT, USDC, BUSD, FDUSD, USD1 pairs, native pools) | 28.7 percent | | MEASURED |
| Tokens with exactly one trade in the sample | 30 percent; median token 3, 90th percentile 34, 99th percentile 339, max 3,712 | | MEASURED |
| Busiest token (0xaa036928c9c0df07d525b55ea8ee690bb5a628c1) | 3,712 | about 223,000 trades per day (4.0 percent of all). Next are BTCB (169k) and ETH (150k) | ESTIMATE |
| Busiest single pool (0x172fcd41...) | 5,056 | about 304,000 per day | ESTIMATE |
| Busiest sender (0x9999b0cdd35d7f3b281ba02efc0d228486940515) | 2,441 | about 147,000 per day = 2.6 percent of trades. Top 10 senders 10.2 percent | ESTIMATE |

The distinct-count rows are extrapolated 60 times from a sample, so they are rough. An exact figure needs the whole day (CEN-01).

## 7. New tokens per day

`eth_getLogs` is blocked on the public RPC (CEN-02), so these come from the sample with a Poisson range.

| Event | Per day | 95 percent range | Label |
|---|---|---|---|
| four.meme TokenCreate | 2,044 | 1,360 to 2,730 | ESTIMATE (34 sampled) |
| Flap TokenCreated | 4,269 | 3,280 to 5,260 | ESTIMATE (71 sampled) |
| Pancake / v2-fork PairCreated (all v2 factories) | 10,703 | 9,100 to 12,300 | ESTIMATE (178 sampled) |
| Uniswap v4 Initialize (new pools) | 1,623 | 1,000 to 2,200 | ESTIMATE |
| OpenFour core topic 0x8728... (meaning not proven) | 8,719 | | ESTIMATE |
| four.meme TradeStop (graduation) / Flap LaunchedToDEX | 0 sampled | too rare for a 1-in-60 sample | MEASURED |

Other launchpads in the archive selection list (Cheesepad, Gang.fun and others) were not separately measured: their addresses were not part of the sample queries and the sample keeps trade-type rows only. Flap launches twice as many tokens as four.meme but four.meme TokenManager2 has far fewer trades (21k) than Flap (116k) per day.

## 8. Data volume

Compressed size = columnar zstd level 3 on the sampled rows (an approximation of Parquet+zstd; Parquet dictionaries may do better or worse by about 30 percent). Check: Blob pass 1 measured 82.7 B per log, 47 B per tx, 72 B per block, but that was sparse launchpad data with large `data` fields.

| Item | Value | Label |
|---|---|---|
| Raw (uncompressed) logs + tx receipt fields, 1 day | 26.4 GB | ESTIMATE |
| Compressed, all logs: 23.0 B per log x 111.6M | 2.57 GB per day | ESTIMATE |
| Compressed, all tx: 58.3 B per tx (receipt fields + 8 B for value, nonce, sighash) x 16.7M | 0.97 GB per day | ESTIMATE |
| Compressed, blocks: 72.5 B x 191,931 (Blob measured) | 0.014 GB per day | |
| **Dense day total (blocks + tx + all logs)** | **about 3.6 GB per day** | ESTIMATE |
| Add full calldata (524 B average, assume 2 times compression) | +4.4 GB per day | ESTIMATE |
| Trade-event logs only (5.61M x about 81 B) | 0.45 GB per day | ESTIMATE |
| Trade logs + their tx rows (3.64M x 58 B) + blocks | 0.68 GB per day | ESTIMATE |
| Plus all ERC-20 Transfers inside trade txs (15.7M, 23 B each) | 1.04 GB per day | ESTIMATE |

Full history from genesis (20 random blocks at each of 17 heights, interpolated; each height has wide error, about +-30 percent):

| Metric | Value | Label |
|---|---|---|
| Logs from genesis to head | about 70 billion | ESTIMATE |
| Transactions | about 15.4 billion | ESTIMATE |
| Blocks | 135.66M | MEASURED |
| v2/v3/Pancake v3 swap logs | about 5.3 billion (v4, Infinity and launchpad curves excluded) | ESTIMATE |
| Dense compressed, at today's measured row sizes | about 2.5 TB | ESTIMATE |
| Dense compressed, at Blob's row sizes (82.7 B/log, 47 B/tx) | about 6.5 TB | ESTIMATE |

Volume per height (logs/block, tx/block): 3 s era 19 to 841 logs (peak at block 10M, 263 tx/block, 2021), 380 to 450 at 20M to 40M; 0.75 s era about 520 to 560; 0.45 s era 320 to 730 (noisy). Logs per block did not fall as blocks got faster, so the daily volume roughly quadrupled from the 3 s era (about 12M logs/day at 30M to about 112M now). Per-height detail is in `census_scripts/results/c10` columns and `c4b_volume_by_height.json`.

## 9. Implications for schema

Archive download parked (D4); census numbers are for schema sizing only.

| Decision | Evidence | Recommendation |
|---|---|---|
| Trade rows per day | 5.6M now (5.3B v2/v3 events from genesis, perhaps 6 to 7B in total) | About 14 times Robinhood's 403.9M trades if history is complete; the 5.6M per day is 21 trade rows per block |
| Sort key for trades | Reads filter by token or pool; 56,000 pools and 32,000 tokens per day, but the busiest token has 223k trades per day and the median 3 | Lead with the token (or pool for pure-pool reads), then time and block; never lead with block. One busiest-token read is about 4 percent of a day, so benchmark that token first |
| Partition | 192k blocks per day; 5.6M trades per day; 65 per second | Partition trades by month (about 170M rows per month, 5.6M per day) or coarser by quarter. A per-day partition gives 365 parts per year per table and is not needed. Keep under about 100 partitions for the whole history |
| Blocks per partition for block-keyed raw tables | 191,931 per day, 5.8M per month | Month partitions again; do not partition by block range of 1M (that is 135 partitions at a 3 s era mixing) |
| Block-keyed tables | 99.8 percent of blocks hold at least one trade, so a "blocks with trades" side table saves nothing | Store every block header row (about 14 MB per day) |
| Dedup tokens and window size | 192k blocks per day, 133 blocks per minute | Windows of 1,000 to 5,000 blocks (about 7 to 38 minutes) give 38 to 192 inserts per day per table; the token must not depend on window size (lesson L4) |
| Reorg safe depth | 0 reorgs in 588 sampled heads, finalized lag at most 2 blocks | Keep the 15-block depth in the live path until a multi-day observation exists, then consider fewer; always store the block hash (lesson L5) |
| Rate-limit design for live | 65 trades per second average, 350 per second in 0.9 s | The live path must absorb at least 350 trades per second burst and 200 trade rows per block |
| Trader rule | 2.6 percent of trades come from one sender; 28.7 percent have no non-quote token | One trader rule and a router/bot list are needed; named beneficiaries (about 320k distinct) and tx senders (about 510k distinct) differ in count, so the two rules give different trader sets |
| Quote assets | Pairs against WBNB, USDT, USDC, FDUSD, USD1 exist; 28.7 percent of trades have no non-quote token | Keep a quote-asset table and USD book (lesson L9) |
| Decoder gap | 83 to 88 percent of trades are not decoded | Phase 4 must add Pancake v3, Infinity CL and Bin, Uniswap v3 and generic v2; a "launchpad only" product would see about 12 percent of volume |
| Backfill time | Cannot be measured without HyperSync (CEN-01). Pass 1 achieved 0.19 MB per second sparse (13.3 GB in about 19 h, 15 requests per minute). At that rate a dense history of 2.5 to 6.5 TB would take 150 to 400 days, a trade-only history (about 0.4 to 0.8 TB) 25 to 50 days | ESTIMATE; real rate is unknown. The other engineer's backfill, not this document, decides. ClickHouse load: Robinhood loaded 404M trades in 2 h from 121 folders, so 6.5B trades is about 32 hours at the same parallelism (ESTIMATE) |

## 10. Scripts used

| Script | Does |
|---|---|
| `common.py` | rate limiter (default 3.5 calls/s), RPC wrapper, pure-Python keccak256 (self-checked) |
| `c1_blockrate.py` | head, 24 h block rate, hourly blocks, day boundaries |
| `c2_reorg.py` | 25 min finality and reorg poller |
| `c3_sample.py` | the 24-window receipt sample (run as 3 shards) |
| `c4_history_blocktime.py`, `c4b_volume_by_height.py` | block time per 1M blocks, volume at 17 heights |
| `c5_launches.py` | exact getLogs counts: does not work on this RPC (CEN-02), kept as evidence |
| `c6_sigs.py` | name unknown topics via openchain.xyz |
| `c7_analyze.py`, `c9_trades.py`, `c10_volume.py`, `c12_top50.py` | analysis |
| `c8_resolve.py` | `factory()`, `token0()`, `token1()` for top contracts |
| `c11_headers_forks.py` | header statistics, hash-chain check, fork refinement |

Total RPC calls: about 5,900 at no more than 5 per second across processes (3 x 1.1 + 1.3 or less running together).

## 11. Defects and surprises

| ID | Item | Severity (high/med/low) | Evidence |
|---|---|---|---|
| CEN-01 | No HyperSync token reachable: unauthenticated `/query` returns "token malformed". The token sits on `hood-bf-vm` (`~/.envio-tokens.env`); reading it was denied by the session's permission check, so I did not retry. All day numbers are sampled at 1 in 60 (about +-8 percent on totals, wide on distinct counts) | med | `curl https://bsc.hypersync.xyz/query` |
| CEN-02 | Public RPC `eth_getLogs` fails for every call, even one block with address and topic filters (`-32005 limit exceeded`). No exact per-event counts are possible there; `eth_getBlockReceipts` works and serves history back to block 1M | med | `c5_launches.py`, manual probes |
| CEN-03 | Only 11.9 to 16.7 percent of trade events are in decoded venues. 40.3 percent are PancakeSwap v3 alone | high | section 5 |
| CEN-04 | Swap topics of Pancake v3 (9-arg) and Infinity CL/Bin differ from Uniswap's; four filters for four topic hashes are needed. Infinity Bin swap (0x3e8aae37...) is tiny (1k per day) today | low | section 3 |
| CEN-05 | Non-trade log load is large: oracle `FeedUpdated` (6.5M), order-book `OrderFilled`/`OrdersMatched`/`PositionSplit` (about 4.4M), Flap token-level events (about 2.5M), Credited/FeeCharged (about 4M). A dense archive would hold 100M+ logs per day that no trade read needs | med | section 3 |
| CEN-06 | The `finalized` tag seen through the public RPC pool is sometimes ahead of `latest` by up to 92 blocks (load balancer skew). Any reorg check using `finalized` and `latest` from one public endpoint is unreliable | med | `c2_reorg.json` min -92 |
| CEN-07 | four.meme TokenSale (58 sampled) is 5 times rarer than TokenPurchase (297). Either most sells use another topic (TokenSale2 or the V1 manager, which the code skips) or buys dominate. Unproven; may mean sell trades are missed | med | section 3; `four_meme.rs:50-56` skips `TokenSale2` and V1 |
| CEN-08 | Block time steps at Maxwell happened twice in 156 blocks (1.5 to 1.0 to 0.75 s). Time-based assumptions (blocks per hour, minute bars from block number) are wrong across heights; use the header timestamp (`milliTimestamp` from Lorentz on) | med | `c11` fork refinement |
| CEN-09 | Pass 1 selection began at block 39M, but 45 percent of all chain blocks are in the 0.45 s era after block 75M and busiest history is blocks 5M to 15M (up to 263 tx/block) | low | `c4b` |
| CEN-10 | `milliTimestamp` in headers is non-standard; an indexer built on `timestamp` alone cannot order trades inside a second at 0.45 s blocks (about 2.2 blocks per second) | low | header sample |
| CEN-11 | Pair symbols and token names could not be decoded in my resolver (symbol ABI parse failed); the top-token and pair columns hold addresses | low | `c12_top50.json` |
| CEN-12 | Factory labels (Uniswap v3, Biswap, Ape, Infinity managers) come from memory, not code or an on-chain check against a known list | low | section 4 |
| CEN-13 | Distinct token, pool and trader counts are 60 times extrapolations with a power-law fit; true values could be 3 times off | med | section 6 |
