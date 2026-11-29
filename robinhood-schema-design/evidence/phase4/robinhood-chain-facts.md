# Robinhood Chain (chain id 4663): data model and volumes

Read-only research. Facts only, no schema proposals.

Labels used on every number:

- MEASURED: read from the public RPC by me on 2026-11-23 (call saved in `rpc-samples/`, file id in brackets).
- DOCUMENT: stated in a file at commit `d45e154138` (path and line given) or in the load handoff.
- ESTIMATE: derived by me. Method and sample size are given.

Sources:

- HANDOFF = `/home/anand/Downloads/hood-blob-to-clickhouse-handoff.md` (line numbers are that file).
- FACTS = `docs/architecture/hood-v2-facts.md`, DESIGN = `docs/architecture/hood-v2.md`, IDX = `docs/architecture/st-indexerd-evm.md`, SCHEMA = `docs/architecture/pulse-evm-schema.md`, VENUES = `docs/architecture/hood-venues.md`, CORE = `docs/architecture/st-evm-core.md`, all at `d45e154138` (merge of PR #4817, 2026-11-22).
- RPC = `https://rpc.mainnet.chain.robinhood.com`. 59 JSON-RPC calls were made between 14:25 and 14:40 UTC on 2026-11-23, bare bodies, no identifying headers. Every call returned HTTP 200. No rate limit was hit. Two of the 59 (eth_getLogs on blocks I mistyped) were discarded and are not in the folder. Raw responses: `rpc-samples/NN_name.json`, with `.meta` files holding the request body and send/receive times.

---

## 1. What kind of chain this is

| Item | Value | Label and source |
|---|---|---|
| Chain id | 4663 (`0x1237`) | MEASURED [01_chainId] |
| Stack | Arbitrum Nitro based L2 ("Arbitrum Orbit L2 settling to Ethereum"), ETH gas token, centralized first-come-first-served sequencer | DOCUMENT IDX:8-10, `config.rs:82-89` |
| What the RPC shows | Header fields `l1BlockNumber`, `sendCount`, `sendRoot`; `miner` = `0xa4b000000000000000000073657175656e636572` (the Arbitrum sequencer pseudo-address); `mixHash` packs sendCount, l1BlockNumber and an ArbOS word; receipts carry `gasUsedForL1` and `l1BlockNumber`; `difficulty` = 1 | MEASURED [03_latest, 60_receipts] |
| Parent chain | Header `l1BlockNumber` was 26,478,417 at the head. That height matches Ethereum mainnet. | ESTIMATE (the doc says "Ethereum"; the number is consistent with it) |
| System tx type 106 | Type `0x6a` (ArbitrumInternal) tx, `from` = `to` = `0x00000000000000000000000000000000000a4b05`, `gas` 0, `gasPrice` 0, nonce 0, sits at `transactionIndex` 0. It was present in 3 of 3 blocks fetched with full transactions. | MEASURED [50_full_121475812, 51_full_70000000, 52_full_5001000] |
| Is the 0x6a tx in every block? | Nitro puts a start-block internal tx in each block. All 36 header samples had at least 2 txs, none had 1. If it is in every block, at least 120.6M of the 1,228,551,712 downloaded transaction rows (9.8%) are internal txs. | ESTIMATE (Nitro behaviour from my own knowledge, 3 of 3 full blocks agree; not verified for all blocks) |
| Native asset | ETH, 18 decimals. Native ETH is the zero address in launch events. | DOCUMENT FACTS:30, 228, `verified_quotes.rs:94` |
| Genesis | Block 0 has `timestamp` 0. Block 1 is at 2026-04-30 16:52:11 UTC (ts 1777567931) and holds 3 txs with 11.1M gas (deployments). | MEASURED [11_blk_0, 90_early_blocks] |
| Block 1,000,000 | 2026-07-02 02:01:45 UTC (ts 1782957705). So blocks 1 to 1,000,000 took 63 days (0.18 blocks/s). The chain was nearly idle before July. | MEASURED [90_early_blocks] |
| Backfill end block 120,626,215 | 2026-11-22 12:25:27 UTC | MEASURED [22_blk_120626215] |
| Gas limit | `gasLimit` = `0x4000000000000` = 2^50 in every sampled block (effectively unlimited) | MEASURED |
| Base fee | 0.020 gwei is the floor (blocks 40M, 85M, 100M, 118M); 0.4 gwei at block 55.01M; 0.0376 gwei and 0.1086 gwei at the head 5 minutes apart. `eth_maxPriorityFeePerGas` was 0 on 2026-10-29. | MEASURED [14,16,19,03,80]; DOCUMENT DESIGN:750 |

### Block production rate (MEASURED, header timestamps of sampled blocks)

Source files: `11_` to `22_` (single blocks), `80_latest_again`, `03_latest`.

| From block | To block | Dates (UTC) | Blocks | Seconds | Blocks per second |
|---|---|---|---|---|---|
| 1,000,000 | 5,000,000 | 07-02 to 07-09 | 4,000,000 | 620,575 | 6.45 |
| 5,000,000 | 13,000,000 | 07-09 to 07-18 | 8,000,000 | 801,411 | 9.98 |
| 13,000,000 | 26,841,846 | 07-18 to 08-03 | 13,841,846 | 1,388,388 | 9.97 |
| 26,841,846 | 40,000,000 | 08-03 to 08-18 | 13,158,154 | 1,318,276 | 9.98 |
| 40,000,000 | 55,010,000 | 08-18 to 09-05 | 15,010,000 | 1,513,763 | 9.92 |
| 55,010,000 | 70,000,000 | 09-05 to 09-22 | 14,990,000 | 1,514,673 | 9.90 |
| 70,000,000 | 85,000,000 | 09-22 to 10-10 | 15,000,000 | 1,520,764 | 9.86 |
| 85,000,000 | 100,000,000 | 10-10 to 10-28 | 15,000,000 | 1,547,222 | 9.69 |
| 100,000,000 | 110,000,000 | 10-28 to 11-09 | 10,000,000 | 1,038,625 | 9.63 |
| 110,000,000 | 118,000,000 | 11-09 to 11-19 | 8,000,000 | 846,390 | 9.45 |
| 118,000,000 | 120,626,215 | 11-19 to 11-22 | 2,626,215 | 282,535 | 9.30 |
| 120,626,215 | 121,475,812 | 11-22 to 11-23 | 849,597 | 93,633 | 9.07 |
| 121,475,812 | 121,478,763 | 5 minutes at the head | 2,951 | 296 | 9.97 |

What this says:

- The sequencer targets about 10 blocks per second (100 ms). The rate is 9.9 to 10.0 when the chain is busy and lower over a long span when there are idle gaps. The 5-minute reading at the head was 9.97.
- Over the whole life of the chain the average is 9.07 to 9.98 blocks/s, matching the doc value of 9.76 (FACTS:58) and 9.86 (FACTS:59) for their spans. Other doc values: 9.91 (IDX:1562), 10.2 (IDX:2012), 9.82 (IDX:4376).
- Whole seconds are stored. About 10 blocks share each timestamp. Timestamps never decreased in the sample. Never order by timestamp (FACTS:60).
- Calendar blocks per day: about 862,000 at 9.98/s, 784,000 at 9.07/s.
- Empty blocks: no block with only the internal tx was seen in 36 header samples (minimum 2 txs, 1 user tx). Blocks of 2 to 3 txs are common between 85M and 118M. So the chain does not skip blocks; it produces a block about every 100 ms while there is traffic and has idle gaps when not (ESTIMATE from 36 samples).

### Transactions per block, gas, types (MEASURED)

- Types seen in 3 full blocks (43 txs): `0x0` legacy (7), `0x2` EIP-1559 (33), `0x6a` internal (3). Type 1, 3, 4 and the other Arbitrum types (100 deposit, 101, 102, 104 retryable, 105) were not seen in 43 txs. The handoff says type can include Arbitrum system types.
- Tx fields in the RPC: `blockHash, blockNumber, blockTimestamp (non-zero on txs), chainId, from, gas, gasPrice, maxFeePerGas, maxPriorityFeePerGas, hash, input, nonce, to, transactionIndex, type, value, v, r, s, yParity, accessList`.
- Receipt gas fields: `gasUsed, cumulativeGasUsed, effectiveGasPrice, gasUsedForL1`. `gasUsedForL1` was `0x0` in all 28 receipts of block 121,475,812.
- Failed txs: 5 of 28 receipts had `status` 0x0 in block 121,475,812 (18%). A reverted tx has no logs (MEASURED [60_receipts]).
- Peak seen: block 26,843,846 had 482 txs, 14,859,552 gas, header `size` 85,167 bytes (MEASURED [33_batch_26841846]). It sits 2 seconds after the Pons factory deploy block. The largest gas seen in a block was 18,544,078 at block 26,841,846.
- Typical: median 8 txs per block in 36 samples, mean 24.6 including the 482 outlier and 11.5 without it (standard error 1.7). Details in section 3.

---

## 2. Finality and reorganizations

### The three tags now (MEASURED, two readings 5 minutes apart)

| Reading | Tag | Block | Header timestamp | Lag behind latest (blocks) | Lag behind latest (seconds) |
|---|---|---|---|---|---|
| 14:26:01 [03,04,05] | latest | 121,475,812 | 1795443960 | 0 | 0 |
| | safe | 121,463,692 | 1795442747 | 12,120 | 1,213 (20.2 min) |
| | finalized | 121,460,775 | 1795442454 | 15,037 | 1,506 (25.1 min) |
| 14:30:57 [80,81,82] | latest | 121,478,763 | 1795444256 | 0 | 0 |
| | safe | 121,467,251 | 1795443104 | 11,512 | 1,152 (19.2 min) |
| | finalized | 121,463,692 | 1795442747 | 15,071 | 1,509 (25.2 min) |

- Safe is ahead of finalized by 2,917 blocks (293 s) in the first reading and 3,559 blocks (357 s) in the second.
- The `safe` tag moves in steps. It advanced 3,559 blocks while the head advanced 2,951.
- The block that was `safe` at 14:26 (121,463,692, hash `0x61e03f86...`) was the `finalized` block at 14:31, with the same hash. That is one consistent observation. It is not evidence about reorgs in general.
- Header `l1BlockNumber`: latest 26,478,417 and finalized 26,478,293, a gap of 124 L1 blocks, about 25 minutes at 12 s per block. This matches the finalized lag.
- All three tags returned a block for `eth_getBlockByNumber` and are supported.

### What the documents say

| Statement | Source |
|---|---|
| "safe lags about 8 to 9.5 min, finalized about 14 to 16 min (L1; the critic measured 7.9 and 14.0 min at block 100765556 on 2026-10-29)" | DOCUMENT DESIGN:15, DESIGN:186-190 |
| My reading today is 19 to 20 min (safe) and 25 min (finalized). That is more than double the 2026-10-29 figures. | MEASURED, compare |
| "Finality tags (`safe`, `finalized`) and reorg depth on this chain. This lane did not test them." (open item 10) | DOCUMENT FACTS:339 |
| "Robinhood Chain runs a centralized first-come-first-served sequencer with no public mempool, so it has no competing forks; its reorg exposure is a sequencer restart or an L1 batch reorg, which is a different shape from L1 finality. The honest default is small, and the real value comes from measuring the observed reorg depth once detection is running." Default `safe_depth` = 8 blocks, "Conservative until measured". | DOCUMENT `crates/st-indexerd-evm/src/config.rs:82-89` and `:199-200` |
| "Reorg repair, the candle ladder and every serving surface are NOT built." (status of the lane at that commit) | DOCUMENT IDX:3-5 |
| Design says: write rows at soft (latest), track `safe` and `finalized` as watermarks, tombstone on reorg. A reorg at or below `safe`, or deeper than the header ring, is an incident ("DeepReorg": stop truth writes and page). | DOCUMENT DESIGN:77, DESIGN:112, DESIGN:189-190, DESIGN:821-822 |
| The header ring keeps every header above `final_block`, "at 0.105 s blocks a 15 min finalized lag is about 8,600 headers"; at 100,000 headers (about 3 h) it raises `evm_ring_over_cap`. | DOCUMENT DESIGN:109 |
| Consistency check by hash chaining: one header call at the `safe` tag detects a fork below it. | DOCUMENT DESIGN:117 |
| Block log proof: header `logsBloom` equals the OR of the log blooms in 9 of 9 fixture blocks. | DOCUMENT FACTS:63 |
| `eth_subscribe` logs can carry `removed`; the live path treats a removed log as retracted. | DOCUMENT IDX:5079-5105 |
| "A header from the socket describes the chain as it looked then. If that block is later orphaned..." the code drops timestamps within the reorg window. | DOCUMENT IDX:2239-2250 |

### Answers

- Can a sequencer-ordered chain still retract soft blocks? The docs say yes, in two cases: sequencer restart and L1 batch reorg (config.rs:82-89). The existing design treats soft blocks as retractable and writes them anyway, with tombstones.
- How deep can a reorg be? Unknown. No document reports a reorg actually observed on this chain, and I saw none. I cannot prove none happened. The upper bound is the unfinalized window: 15,000 blocks (25 minutes) today. The design's default window is 8 blocks (provisional) and 15 min (ring).
- What does the existing design treat as final? The `finalized` tag. Rows below `final_block` never change and a reorg there is an incident (DESIGN:147, 189). `safe` is the level at which the hash check runs (DESIGN:186). Bars are marked `final` when their end time is at or below the finalized block time (DESIGN:167).
- What I measured about lag: safe 11,500 to 12,100 blocks (19 to 20 min), finalized 15,000 blocks (25 min). The doc ring size of 8,600 headers is too small for today's lag; that matches the 15,000 blocks measured.

---

## 3. Volumes and growth (capacity inputs)

### Totals from the handoff (DOCUMENT, HANDOFF:12, 17-19)

| Dataset | Rows | Per block |
|---|---|---|
| Blocks | 120,626,216 | 1 |
| Transactions | 1,228,551,712 | 10.19 |
| Selected logs | 2,761,249,919 | 22.89 |
| All three | 4,110,427,847 | |

- Files: 19,374 Parquet files, 141.97 GB zstd (HANDOFF:12). 121 folders of 1M blocks per dataset (manifest example in HANDOFF section 1). Average file 7.3 MB.
- Block range 0 to 120,626,215, up to 2026-11-22. At the time of my RPC reading the head was 121,478,763, so 852,547 blocks (about 1.05 days) after the backfill end are not in the history.
- Logs per tx: 2,761,249,919 / 1,228,551,712 = 2.25 selected logs per tx (derived, over the life).
- Parquet bytes per row: the handoff gives no per-dataset size. Blended over all rows: 141.97 GB / 4.11 billion = 34.5 bytes per row. Per dataset: UNKNOWN. (The handoff says raw staging in ClickHouse would be about 150 to 200 GB, HANDOFF:414, and decoded about 350 to 500 GB, an ESTIMATE in the doc.)

### Per-day averages (derived from handoff totals and measured timestamps)

| Window | Calendar days | Blocks/day | Tx/day | Selected logs/day | Label |
|---|---|---|---|---|---|
| Block 1 (2026-04-30) to block 120,626,215 (2026-11-22) | 205.8 | 586,000 | 5.97M | 13.4M | ESTIMATE (totals / calendar span) |
| Block 1,000,000 (2026-07-02) to block 120,626,215 | 143.4 | 834,000 | 8.55M | 19.3M | ESTIMATE (assumes the first 1M blocks hold almost no txs: 3 per block in the two samples) |

### How the rate changed (sample-based ESTIMATE)

Method: 12 points across the range. At each point I read 3 block headers (the point, +1,000, +2,000 blocks; for the last two points -1,000 and -2,000). The tx count per block is the length of `transactions`. Blocks per day uses the measured local block rate. Sample size n = 3 blocks per point, 36 blocks total. Standard deviation of tx per block is 9.9 without the outlier. A 3-block mean has a standard error near 5, so each point is rough. Files `31_` to `42_` and `11_` to `22_`.

| Point (block) | Date (UTC) | Tx counts in 3 blocks | Median | Local blocks/s | Estimated tx/day (median x blocks per day) |
|---|---|---|---|---|---|
| 5,000,000 | 07-09 | 3, 14, 8 | 8 | 9.98 | 6.9M |
| 13,000,000 | 07-18 | 6, 3, 9 | 6 | 9.98 | 5.2M |
| 26,841,846 | 08-03 | 29, 30, 482 | 30 | 9.97 | 25.8M (launch day of the Pons factory; one block had 482 txs) |
| 40,000,000 | 08-18 | 10, 8, 6 | 8 | 9.98 | 6.9M |
| 55,010,000 | 09-05 | 14, 6, 11 | 11 | 9.92 | 9.4M |
| 70,000,000 | 09-22 | 10, 4, 13 | 10 | 9.90 | 8.6M |
| 85,000,000 | 10-10 | 5, 2, 6 | 5 | 9.86 | 4.3M |
| 100,000,000 | 10-28 | 3, 6, 2 | 3 | 9.69 | 2.5M |
| 110,000,000 | 11-09 | 7, 8, 4 | 7 | 9.63 | 5.8M |
| 118,000,000 | 11-19 | 2, 2, 5 | 2 | 9.45 | 1.6M |
| 120,626,215 | 11-22 | 31, 35, 31 | 31 | 9.30 | 24.9M |
| 121,475,812 (head) | 11-23 | 26, 15, 28 | 26 | 9.07 | 20.4M |

Reading of the table (all ESTIMATE):

- Daily tx counts sit mostly between 2M and 10M from July to mid November, with a trough near 100M to 118M (Oct 28 to Nov 19: about 1.6M to 5.8M per day).
- The last 2 days show a jump to about 18M to 26M per day (31 and 23 tx per block). This is 6 blocks from 2 points, so it is a signal, not a rate. It matches the handoff's own cue: the block at the backfill end (120,626,215) holds 31 txs.
- Cross-check: integrating the medians over the block spans gives 1.22 billion txs, against 1.2286 billion in the handoff. The agreement is close, but with n = 3 per point it may partly be luck. The mean-based integral (3.2 billion) is far off because of the one 482-tx block. So sample means are unreliable here; medians are safer.
- Recent daily transactions: about 20M (ESTIMATE, n = 6 blocks over 2 days). Life average since July 2: 8.55M per day.

### Logs, selected share, Transfer share

All-logs per block, MEASURED from `eth_getLogs` on single blocks (no filter). The "selected" column is my lower bound: ERC-20/721 `Transfer` + Uniswap v2/v3 events from any address + any log from the v4 PoolManager. It does not include logs from the 49 launchpad contracts or the 29 launchpad topics (I do not have the lists; the handoff names them but gives no addresses outside the repo table). So the true selected share is at least this.

| Block | Txs in block | All logs | ERC-20 Transfer | ERC-721 Transfer | v2/v3 events | PoolManager logs | Selected lower bound | Distinct emitters |
|---|---|---|---|---|---|---|---|---|
| 70,000,000 [70_] | 10 | 96 | 36 | 0 | 4 | 2 | 42 (44%) | 24 |
| 110,000,000 [71_] | 7 | 8 | 4 | 0 | 1 | 0 | 5 (62%) | 6 |
| 120,626,215 [72_] | 31 | 96 | 49 | 0 | 13 | 6 | 68 (71%) | 17 |
| 121,475,812 [61_] | 28 | 39 | 17 | 0 | 6 | 2 | 25 (64%) | 25 |
| Sum | 76 | 239 | 106 | 0 | 24 | 10 | 140 (59%) | |

- ESTIMATE (n = 4 blocks): ERC-20 Transfer is 44% of all logs and at least 76% of the selected lower bound. The handoff says about 2 billion transfers would result from 2.76 billion selected logs (HANDOFF:325); that is 72%, in line.
- No ERC-721 Transfer (4 topics) was seen in 106 transfers over 4 blocks. The handoff split rule is `topic3 IS NULL` for ERC-20 (HANDOFF:169-173).
- The ratio of selected to all logs: at least 59% in the sample (n = 4). The true ratio is unknown because the launchpad set is missing from my count. Since selection is "any ERC-20 Transfer" it is likely to be well above 60% (ESTIMATE).
- Logs per block, all logs: 8 to 96 in the 4 samples. The doc A9 measured 4,614 logs in 300 blocks on 2026-10-29: 15.4 per block, from 418 emitters (DESIGN:81). That doc extrapolates to "about 150 logs/s and about 13M logs/day" (an illustrative extrapolation).
- Selected logs per day: life average 13.4M (whole life) or 19.3M (since July 2) (ESTIMATE above). For the recent surge, 25 to 68 selected logs per block times about 784,000 blocks per day gives 20M to 53M per day (ESTIMATE, n = 2 blocks).
- Logs per tx in samples: 1.4 (39/28), 9.6 (96/10), 3.1 (96/31). Life average of selected: 2.25.
- 19 of 106 ERC-20 transfers (18%) had an amount of at least 2^64 and none reached 2^128 (MEASURED, n = 106).
- Failed txs emit no logs (5 of 28 txs failed in block 121,475,812; those had 0 logs).

### Other volume figures from the documents (DOCUMENT)

| Figure | Value | Where and when |
|---|---|---|
| Pons V2 trades written by the old lane | about 900,000 rows per day into `trades` | IDX:5050 (2026-09) |
| Tokens in ft-1 `pulse_evm.tokens` | 56,582 (early Sept), then 96,692 (2026-09-13), 538 launches in the last hour | IDX:3676, IDX:3863-3864 |
| New v4 pools per day | about 250, most hookless | IDX:5272 |
| Doppler Airlock `Create` logs in one 24 h window (blocks 117,509,477 to 118,349,476) | 990 in 990 distinct txs | VENUES:178 (2026-11-19) |
| Hookless v4 `Initialize` in that same window | 1,351 | VENUES:196 |
| Pools LiquidityLauncher txs in that window | 19 (9 Instant launches, 10 CCA distributions) | `launchpads.rs:765` |
| Flap launches in a 24 h window | 622 (`TokenQuoteSet` after `TokenCreated`); 751 buys and 174 sells; 2,234 of 2,243 `TokenQuoteSet` ever are native | CORE:62, `st-evm-core.md` Flap section, VENUES:261 |
| Flap graduations | 20 from block 60M; 4 between 100M and 109.2M, none after | CORE (Flap proof table end), VENUES:270 |
| Pons V2 graduations | 185 `LaunchSwept` and 185 `PoolGraduated` between blocks 92,000,000 and 101,985,000 | FACTS:195 |
| Uniswap V2 canonical factory | 151,553 pairs made (2026-11-22) | FACTS:293 |
| Registry rows at boot | about 100,000 (design estimate) | DESIGN:153 |

---

## 4. The raw EVM entities and their exact fields

### Block header (RPC, MEASURED [03_latest])

| Field | Type / size | In handoff Parquet? |
|---|---|---|
| number | uint64 (quantity) | yes (`number`, uint64) |
| hash | 32 bytes | yes |
| parentHash | 32 bytes | yes (`parent_hash`) |
| timestamp | uint, 4 bytes now (`0x6b044cf8`), seconds | yes (minimal big-endian binary) |
| gasUsed | uint | yes |
| baseFeePerGas | uint | yes |
| gasLimit | uint (2^50) | NO |
| logsBloom | 256 bytes | NO |
| transactionsRoot, receiptsRoot, stateRoot, sha3Uncles, extraData (the sendRoot), mixHash | 32 bytes each | NO |
| miner | 20 bytes (the sequencer pseudo-address) | NO |
| nonce | 8 bytes | NO |
| difficulty | 1 | NO |
| size | uint (e.g. 9,126 bytes at the head) | NO |
| l1BlockNumber, sendCount, sendRoot | Arbitrum fields (uint, uint, 32 bytes) | NO |
| transactions | hash list or full objects | (separate table) |
| uncles | empty array | NO |

### Transaction (RPC, MEASURED [50_full_121475812] and others)

| Field | Type / size | In handoff Parquet? |
|---|---|---|
| hash | 32 bytes | yes |
| blockNumber, transactionIndex | uint64 | yes |
| blockHash | 32 bytes | NO |
| blockTimestamp | uint (non-zero on txs) | NO (use blocks) |
| from | 20 bytes | yes |
| to | 20 bytes or null (contract creation) | yes |
| value | uint256 wei, minimal bytes | yes |
| nonce | uint | yes |
| gas | uint (gas limit) | yes |
| gasPrice, maxFeePerGas, maxPriorityFeePerGas | uint | NO (only `effective_gas_price` from the receipt) |
| input | bytes (up to 30,922 hex chars in one sample) | NO (only the 4-byte `sighash`) |
| type | 0x0, 0x2, 0x6a seen | yes (uint8) |
| chainId, accessList, v, r, s, yParity | | NO |

### Receipt (RPC, MEASURED [60_receipts_121475812])

Fields: `blockHash, blockNumber, contractAddress, cumulativeGasUsed, effectiveGasPrice, from, gasUsed, gasUsedForL1, l1BlockNumber, logs, logsBloom, status, to, transactionHash, transactionIndex, type`.

In the Parquet: `gas_used`, `effective_gas_price`, `status` (uint8), `contract_address` (20 bytes). NOT stored: `cumulativeGasUsed`, `gasUsedForL1` (the L1 posting cost share), `l1BlockNumber`, per-tx `logsBloom`.

### Log (RPC, MEASURED [61_logs_121475812])

Fields: `address` (20 bytes), `topics` (0 to 4 items of 32 bytes), `data` (bytes, 32-byte words; sample lengths 32 to 192 bytes), `blockNumber`, `blockHash`, `blockTimestamp` (always `0x0`), `transactionHash`, `transactionIndex`, `logIndex`, `removed`.

- `logIndex` is block-wide and contiguous 0 to n-1: true in 4 of 4 sampled blocks (MEASURED) and 9 of 9 fixture blocks (DOCUMENT FACTS:61).
- `blockTimestamp` = `0x0` in all 239 sampled logs (MEASURED) and 459 of 459 fixture logs (DOCUMENT FACTS:62).
- Topic counts seen: 1 (11 logs), 3 (28 logs) in the head block. 4-topic logs are ERC-721 Transfers or v4/Long.xyz events.

In the Parquet (HANDOFF:120-130): `block_number`, `transaction_index`, `log_index` (uint64), `transaction_hash` (32 bytes), `address` (20 bytes), `topic0..topic3` (32 bytes, nullable), `data`. NOT stored: `blockHash`, `blockTimestamp`, `removed`.

### What the history holds and what it does not (HANDOFF:155-185)

Included logs:

- Every log from 49 launchpad contracts (the 42 entries in `launchpads.rs`, the Pons V2 registry contracts, Doppler Airlock and its initializer, the Long.xyz factory).
- The 29 launchpad event topics from any address.
- Uniswap v4 PoolManager `0x8366a39cc670b4001a1121b8f6a443a643e40951`, all events.
- Uniswap v3-style Swap, Mint, Burn, PoolCreated from any address; v2-style Swap, Mint, Burn, Sync, PairCreated from any address.
- ERC-20 and ERC-721 `Transfer` from any address.

Not included: internal ETH transfers (HyperSync has no traces), Approvals and every other log outside the list, calldata beyond the 4-byte selector, token name/symbol/decimals, balances.

Note: the handoff says 42 entries; at commit `d45e154138`, `launchpads.rs` has 46 identifier rows (20 factory, 15 hook, 9 launcher, 2 locker, all distinct addresses) and 63 launchpad labels (DOCUMENT `launchpads.rs:166-342, 359-730`, VENUES:152-154). The handoff count of 42 is from an earlier version of the file. I cannot tell from the handoff which addresses are in the 49.

### What can be rebuilt from the history alone, and what cannot

Can be rebuilt:

- Block timeline: number, hash, parent hash, timestamp, gas used, base fee. Whole chain, no gaps (HANDOFF section header table: checks passed).
- Every tx: sender, receiver, top-level wei value, nonce, gas, gas used, effective price (so the fee paid), success flag, type, 4-byte selector, created contract address.
- Native ETH moved by top-level tx value (not internal calls).
- ERC-20 balances and holder sets for tokens whose balance changes are all plain `Transfer` events (mint/burn show as transfers to or from the zero address).
- Pons V2 / Flap / Doppler / Long.xyz / StonkBrokers launch, trade, graduation facts (section 5).
- Uniswap v4 pool creation and swaps; v2 and v3 swaps and reserves.
- Trader identity, via `tx.from` joined from the transactions table.
- Block time for every log, via a join on `block_number`.

Cannot be rebuilt:

- Token metadata (name, symbol, decimals, supply, URI). Needs `eth_call`. The node is not an archive node, so old state is gone after a few minutes to a few hours (FACTS:67); current metadata can still be read at the head.
- Native ETH balances (internal transfers, refunds, unwraps, router pay-outs are invisible; FACTS:330 says even the native refund transfer is unverifiable).
- Router swap parameters, slippage limits, recipients that are only in calldata.
- Any event outside the selection: Approvals, Permit2, WETH `Deposit` and `Withdrawal` (the sampled WETH logs were `Transfer` only [61, 72], so wrap/unwrap shows as Transfer from or to the zero address), liquidity-provider NFT events, ownership changes, any non-selected protocol.
- Balances for fee-on-transfer or tokens that emit extra mirror events (see section 5).
- USD values and prices: none in the data. Block-time ETH/USD must come from elsewhere.
- L1 gas cost split (`gasUsedForL1` is not stored).
- Log `removed` flags and reorg history.
- Traces: the public RPC refuses them, see below.

### Trace support (MEASURED)

`trace_block` and `debug_traceTransaction` both returned `-32601 "the method ... does not exist/is not available"` [62_trace_block, 63_debug_traceTransaction]. `eth_getBlockReceipts` works [60]. `eth_getLogs` with no address filter works for a single block [61]. FACTS:68 adds: one-address filters up to 10,000,000 blocks, lists up to 100,000, unfiltered 30,000 blocks, hard cap of 10,000 logs per call (observed 2026-10-30).

---

## 5. On-chain facts the product can derive, per venue

Addresses are lowercase hex unless noted. Where a venue says "tx.from" it means the sender from the transactions table, not a log field.

### 5.1 Pons V2 (slug `pons-v2`, own curve, proven on chain)

Contracts: factory `0x7ed598bcef8bd9edd8c97a195c6d13f40801ec7e` (deployed at block 26,841,846, 2026-08-03); per-token curve contracts (one per token, learned from `TokenLaunched`); MemeHook `0xe5e702641ea86f4ae6cc3cdaed2b886f976be044`; PoolManager `0x8366a39c...951`; GraduationExecutor `0xc7819b64a1daecd7ec19856d026cb14efbd89046`; launch forwarder `0xe33e9e479df8802cb0866d5d05258bec4cf62948`; router for graduated pools is the Uniswap Universal Router `0x8876...0904` (DOCUMENT FACTS:77-78, `registry.rs:10-20`).

| Event | topic0 | Emitter | Layout (topics, then data words) | Business fact | Source |
|---|---|---|---|---|---|
| TokenLaunched | `0x8d4aad49...9607` | factory | topics: token, curve, deployer. Data: pairToken, launchConfigId, graduationThreshold | token creation. creator = `deployer` (topic3), never the forwarder (0 of 41). quote asset = `pairToken` (zero = native ETH). Threshold is in quote units. | FACTS:209-222, 257 |
| CurveBuy | `0xec36bf57...c455` | each curve | topics: buyer(payer), recipient. Data: quoteIn, tokensOut, fee, tax | buy. trader = `recipient` (a router can be the `buyer`). gross = quoteIn, fee already holds the snipe tax, net = quoteIn - fee - tax | FACTS:105-137, 258 |
| CurveSell | `0x8113d738...59df` | each curve | topics: seller, recipient. Data: tokensIn, quoteOut, fee, tax | sell. net = quoteOut, gross = quoteOut + fee + tax | FACTS:259 |
| SnipeTaxCharged | `0x3bc39a55...9934` | each curve | topic: buyer. Data: amount | early-buy tax, already inside CurveBuy.fee | FACTS:138-149 |
| CurveBuyRefunded | `0xa69e8258...0262` | each curve | topic: buyer. Data: refund | refund when the buy completes the curve. CurveBuy.quoteIn is after the refund | FACTS:151-172 |
| CurveCompleted | `0xf8d37a90...fb67` | each curve | no topics. Data: factory address, pairAmount, tokenAmount | curve full | FACTS:262 |
| LaunchSwept | `0xcdb72f15...b6b4` | factory | topic: token. Data: pairAmount, tokenAmount | liquidity swept out of the curve | FACTS:199-205, 263 |
| GraduationTokensPermanentlyLocked | `0xa0a18f5b...1361` | factory | topic: token. Data: amount | locked supply at graduation | FACTS:264 |
| PoolGraduated | `0x0a44ef75...c259` | factory | topic: token. Data: id (meaning unverified), tokensIntoPool, pairTokenAmount | graduation (migration to a v4 pool). Can happen in the same tx or up to 24 blocks later | FACTS:174-197, 265 |
| AutoGraduationFailed | `0xe2cd2f31...c7c6` | not seen | layout unchecked | failure | FACTS:266 |
| PoolRegistered | `0x01bf263a...d573` | MemeHook | topic: poolId. Data: token, pairToken, third address | pool created by the launchpad | FACTS:267 |
| HookFeeCollected | `0xc532c43b...4b4d` | MemeHook | topic: poolId. Data: currency, feeAmount, third word (unverified) | hook fee on a v4 swap, floor(1% of swap output), 3 of 3 samples | FACTS:239-249, 268 |
| Initialize (v4) | `0xdd466e67...6438` | PoolManager | topics: poolId, currency0, currency1. Data: fee, tickSpacing, hooks, sqrtPriceX96, tick | pool creation | FACTS:269 |
| Swap (v4) | `0x40e9cecb...112f` | PoolManager | topics: poolId, sender. Data: amount0, amount1, sqrtPriceX96, liquidity, tick, fee | post-graduation trade. Amounts are signed (negative = swapper paid). The swapper is NOT the log `sender` (a router, 0 of 30 matched tx.from); trader = tx.from in the pool lane (`pool_lane.rs:729-732`), or the counterparty of the PoolManager token transfer in `normalize` (CORE:210-211) | FACTS:270, `uniswap_v4.rs:28-29` |

Needs data NOT in logs:

- The launch creator when it is not in the event: Pons uses `deployer`, fine.
- Trader on pool trades: `tx.from` (from transactions) or ERC-20 transfer logs.
- Token decimals and metadata: `eth_call` (FACTS:340 open item 11).
- USD: a price feed. Quote value in USD is 0 in the live tables today (HANDOFF:425).
- Block timestamp: from blocks.

### 5.2 Flap (slug `flap`, own curve, Portal `0x26605f322f7ff986f381bb9a6e3f5dab0beaeb09`, an EIP-1967 proxy)

Source: CORE "Flap Portal decoder" table, VENUES:240-275, FACTS:291-326, `abi/flap.rs:25-81`.

| Event | topic0 prefix | Layout | Business fact |
|---|---|---|---|
| TokenCreated | `0x504e7f36` | 7 head words + strings (ts, creator, nonce, token, name, symbol, meta) | token creation. `creator` is the Portal's caller, a router contract in every launch, not the EOA. The EOA would need tx.from. (VERIFIED observed, CORE Flap table) |
| TokenQuoteSet | `0x3ceb902d` | token, quoteToken | quote asset. Zero = native on 618 of 622 launches; 2,234 of 2,243 overall |
| TokenBought | `0xa800a203` | ts, token, buyer, tokenAmount, quoteAmount, fee, postPrice | buy. gross quote; fee = floor(quote/100) on 751 of 751 buys |
| TokenSold | `0x03a4693e` | same 7 words | sell. quoteAmount is net; gross = quote + fee + tax |
| TaxCharged | `0xb4aa5d6b` | topic token, data amount | per-trade tax, 1% to 10% of a buy |
| FlapTokenCirculatingSupplyChanged | `0x115c78ad` | token, newSupply | per trade |
| FlapTokenProgressChanged | `0x4c35e20d` | token, newProgress (1e18 = 100%) | graduation progress |
| LaunchedToDEX | `0x6e4f4763` | token, pool, amount, eth | graduation to a Uniswap V2 pair against WETH |
| 6 launch config topics | `0x71a10912`, `0x6f10bbe1`, `0x37502bf2`, `0xcf2372b9`, `0x1546924f`, `0x46cc246a` | token + params | curve, DEX threshold, version, migrator, tax rates (not decoded) |

- Trader: `tx.from` on all four sample txs (VENUES:242-243). Trades carry a `buyer`/`seller` word as well.
- After graduation a Flap token trades on its V2 pair; the Portal then emits no `TokenBought`/`TokenSold`. The fill is the pair `Swap` plus Transfers (FACTS:295-303). A tax token can also trigger an in-tx tax liquidation Swap by the token itself, so a block can hold two Swaps from one pair (FACTS:313-324).
- 29 launchpad topics are in the handoff selection; I do not have the list.

### 5.3 Other launchpad families with decoders in the repo

| Family | Contracts | Event(s) | Fact established | Source |
|---|---|---|---|---|
| Doppler (slug `doppler`) | Airlock `0xeb7c034704ef8dcd2d32324c1545f62fb4ad0862`; initializer/hook `0x4e3468951d49f2eea976ed0d6e75ffcb44a9a544` | `Create(address asset, address indexed numeraire, address initializer, address poolOrHook)`, topic0 `0x68ff1cfc...79ab` | token creation. No creator field; tx.from is a bundler/router in 34 of 46 launches. 990 per day | `abi/doppler.rs:31-42`, VENUES:178, 194 |
| Long.xyz (`long-xyz`) | factory `0x1eef016f22a943abc7dd11422edee9d235942104` | `LaunchCreated(asset, poolOrHook, numeraire indexed; initializer, creator, word5, uint48, uint48, string)`, topic0 `0xadc6f1f7...267b` | token creation with a `creator` word. Every launch also goes through the Doppler Airlock (12 of 12) | `abi/long_xyz.rs:32-50, 190-194`, VENUES:195 |
| StonkBrokers (`stonkbrokers`) | pads `0xfcd61b25bbf3abd6cf0070d6328e351cc30eec9f`, `0xeca5726dae1e53365c37ffc02369d947a91d71f9` | `SafeBuy(id indexed, buyer indexed, quoteIn, taxPaid, taxBps, tokensOut, mcapUsd8)`, `SafeSell(...)` | trade. Quote is WETH (18 decimals). The event has a launch id, not the token. It carries a USD market cap with 8 decimals | `abi/stonkbrokers.rs:1-40` |
| Pools Instant / Pools CCA | LiquidityLauncher `0x0000ffff...19c0`, token factory `0x000000e2...d49b`, CCA strategy `0xbf1ab81f...e000` | none decoded; named by rule: hookless v4 pool, fee 2,500, tick spacing 25, both contracts in the tx | pool creation + launchpad label | `launchpads.rs:765-790` |
| Uniswap v4 hooks (many) | 15 hook addresses in the identifier table | v4 `Initialize`/`Swap` | the pool belongs to a launchpad by its `PoolKey.hooks` | `launchpads.rs:359-730` |

Launchpad identification table: 63 labels (21 proven, 17 probable, 25 unproven), 46 identifier addresses (`launchpads.rs`, VENUES:152-154). Of these, only Pons V2, Flap, Doppler, Long.xyz, StonkBrokers and the v4 PoolManager have event decoders at this commit. The other rows only name a pool by its identifier.

### 5.4 Uniswap v4, v3 and v2 (shared DEX events)

| Family | Contract | Events in the selection | Facts |
|---|---|---|---|
| v4 | PoolManager `0x8366a39cc670b4001a1121b8f6a443a643e40951` (all events) | Initialize, Swap (decoded); others (ModifyLiquidity, Donate and so on) are in the history but no decoder exists in the repo | pool creation (Initialize with PoolKey: currency0, currency1, fee, tickSpacing, hooks); trade (Swap, token/quote chosen by the verified quote table; if neither or both currencies are a verified quote the swap goes to `trades_secondary`); liquidity change = ModifyLiquidity (not decoded) |
| v3 style | any address emitting Swap (`0xc42079f9...ca67`), Mint, Burn, PoolCreated | `Swap(sender, recipient, amount0, amount1, sqrtPriceX96, liquidity, tick)` | used only for USD prices (`onchain_quotes.rs:79`); the v3 pool lane is not built ("v3 and v2 get their own kind later", `pool_lane.rs:85`). Any contract can emit a v3 Swap-shaped log, so a pool must be checked against the real factory |
| v2 style | any address emitting Swap, Mint, Burn, Sync, PairCreated; canonical factory `0x8bceaa40b9acdfaedf85adf4ff01f5ad6517937f` (151,553 pairs) | `Swap(sender, amount0In, amount1In, amount0Out, amount1Out, to)`, `Sync(reserve0, reserve1)` | pair address is CREATE2 from the token pair; used for graduated Flap tokens (FACTS:293-326) |

### 5.5 Quote assets, tokens, pools

| Figure | Value | Date and source |
|---|---|---|
| Distinct quote assets across 150 launches | 13; only 44.1% of Pons trades are native-quoted | DOCUMENT `pulse-evm-schema.md:125-126`, written 2026-09-08 (git log of that line) |
| Quote assets Pons had launched against (>= 40 launches each) | 57: native ETH + 56 ERC-20, of which 53 are tokenized US equities/ETFs ("<Company> Robinhood Token", beacon proxies, 18 decimals), plus USDG (6 decimals), cbBTC (8 decimals), TAO | DOCUMENT `verified_quotes.rs:16-22`, `onchain_quotes.rs:3-5`, 2026-09-11. The 53 equities' decimals are inferred from the GOOGL/USDG test comment ("an 18-decimal asset against 6-decimal USDG", `onchain_quotes.rs:956`), not stated per asset |
| Verified quote table size today | 58 rows: native ETH, WETH (added 2026-11-06), USDG, cbBTC, TAO and 53 equities | `verified_quotes.rs:94-` (58 `row(` lines) |
| Native-quoted launches in the 41 most recent (Oct 30) | 29 native, 12 ERC-20; USDG `0x5fc5360d...` 10, `0x4a0e65a3...` 1, `0xe93237c5...` 1 | DOCUMENT FACTS:228-237 |
| Native-quoted Flap | 2,234 of 2,243 | DOCUMENT VENUES:261 |
| Why the two docs disagree | 13 vs 57 quote assets: the first is a count over 150 launches (Sept 8); the second counts every quote with at least 40 launches (Sept 11, bigger sample). Both are DOCUMENT; I did not re-measure. | |
| Tokens | no chain-wide count. ft-1 stored 96,692 tokens on 2026-09-13; 538 launches in one hour then | IDX:3863 |
| Pools | about 250 new v4 pools per day; V2 factory has 151,553 pairs; no v3 pool count | IDX:5272, FACTS:293 |
| Handoff selection | "ERC-20/ERC-721 Transfer from any address" gives about 2B transfer rows | HANDOFF:325 |

### 5.6 Transfer-event specifics

- `Transfer(address indexed from, address indexed to, uint256 value)` topic0 `0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef`. ERC-20: 3 topics (from, to), amount in `data` (32 bytes). ERC-721: 4 topics, token id in topic3, empty data. Split on `topic3 IS NULL` (HANDOFF:169-173, `holder_ledger.rs:72-110`). MEASURED: 106 of 106 sampled transfers have 3 topics.
- Companion and mirror events: the pair token `0x9bff87700337babf5099e99f322f888dafb1d551` emits a second event (topic0 `0x37e7f0db430e...`) for every Transfer. Count only the standard topic0 or amounts double (FACTS:237). MEASURED: `0x37e7f0db` also appears in the head blocks (2 and 4 logs, [61, 72]). Flap tax tokens emit a mirror event `0xc4f02cd4...` after each Transfer (FACTS:305). Other undecoded events from known pair tokens: `0x29e088df...`, seen 17 times in block 120,626,215 [72].
- Fee-on-transfer: Flap tax tokens send the tax as a Transfer to the token contract itself (taxRate 300 bps seen), so the received amount is below the sent amount (FACTS:305, 295). Pons creator tax is taken inside the curve event, not by the token. No rebasing token is mentioned anywhere in the docs. Pair token transfers inside one tx can be refunds, so a Transfer sum is not a trade amount (FACTS:155-162).
- Mint and burn are Transfers from or to the zero address; WETH wrap and unwrap are also plain Transfers (MEASURED, WETH emitted only the Transfer topic in 29 sampled WETH logs [61, 72]).
- Transfer share: ERC-20 Transfer is 44% of all logs in 4 sampled blocks (see section 3).

---

## 6. Amount ranges and identifier formats

| Item | What the documents and samples show | Label |
|---|---|---|
| Block number | now 121.5M; fits UInt32 until 4.29 billion, which is about 15 years at 9 blocks/s. Stored as uint64 in the history, UInt64 in the old tables | MEASURED, DOCUMENT HANDOFF:97-104, DESIGN:333 |
| Timestamp | whole seconds, 4 bytes today (`0x6b044cf8`); log `blockTimestamp` is always 0x0 | MEASURED, DOCUMENT HANDOFF:97-105 |
| Blocks per second | 9.07 to 9.98 measured; doc 9.76 | MEASURED |
| tx index | 0 to 481 seen; uint64 in Parquet, UInt32 in the old tables | MEASURED, DOCUMENT DESIGN:224 |
| log index | block-wide, 0 to n-1; max 95 seen (block 70M and 120.6M); UInt32 in the old tables, tx-relative in Postgres `evm_trades` | MEASURED, DOCUMENT FACTS:61, DESIGN:589 |
| Tx hash, block hash, topics | 32 bytes (66 chars with 0x) | MEASURED |
| Address | 20 bytes. The RPC returns lowercase hex. The code parses to bytes and compares by bytes; stored as lowercase `0x` + 40 hex | MEASURED, DOCUMENT `launchpads.rs:29-30`, DESIGN:525, 640 |
| Topic address | 32-byte word, address in the last 20 bytes | DOCUMENT HANDOFF section 2 |
| Wei and token amounts | uint256 on chain. In samples: 19 of 106 ERC-20 transfer amounts are >= 2^64; 0 are >= 2^128. Token supply seen: 1e27 (Flap), 2.857e26 (Pons curve) which is about 2^90 and 2^88. A "gag" token can mint above 2^128. Policy in the old design: reject rows above 2^128 - 1 | MEASURED, DOCUMENT CORE Flap table, FACTS:190, SCHEMA:154-196 |
| Wei per trade | 61,405,392,452,195 (6.1e13) to 3.7e16 in the golden trades; the native graduation threshold is 4.2e18 (4.2 ETH). Wei overflows 2^64 at 18.4 ETH, so UInt64 is too small even for ordinary trades | DOCUMENT FACTS:100-134, SCHEMA:125 |
| USDG amounts | 6 decimals; graduation threshold 8,090,000,000 = 8,090 USDG | DOCUMENT FACTS:233 |
| Quote decimals | 18 (ETH, WETH, equities), 6 (USDG), 8 (cbBTC), others unknown. 18 is a convention, not a guarantee | DOCUMENT `verified_quotes.rs`, SCHEMA:213-214 |
| Token decimals | not on chain in logs; open item 11 "Token decimals. All amounts above are raw integers" | DOCUMENT FACTS:340 |
| v4 swap amounts | signed int128; `sqrtPriceX96` is uint160 (needs more than 128 bits); `liquidity` uint128; `tick` int24; `fee` uint24 | DOCUMENT `abi/uniswap_v4.rs:12-13`, DESIGN:318 |
| Reserve amounts in v2 `Sync` | uint112 | DOCUMENT `abi/uniswap_v2.rs:23` |
| Flap progress | 1e18 = 100% | DOCUMENT CORE |
| Gas price | wei, 0.02 gwei floor (20,000,000 wei) | MEASURED |
| Nonce | up to 2.79M in samples | MEASURED |
| Where the code stores these as hex strings | `pulse_evm.tokens.token`, `pools.pool_id`, `transfers.tx_hash/block_hash/from_addr/to_addr`, `trades.block_hash`, `tokens.deployer` are `String` with `0x` lowercase hex (DESIGN:224, 280-353); `tokens.total_supply_raw` and amounts are `UInt128`; `pools.sqrt_price_x96_init` is `UInt256`; Postgres uses `TEXT` with `CHECK (address ~ '^0x[0-9a-f]{40}$')` and `NUMERIC(78,0)` | DOCUMENT |
| The load handoff | Parquet holds raw `binary` bytes; convert with `concat('0x', lower(hex(...)))` and `reinterpretAsUInt256(reverse(value))` | DOCUMENT HANDOFF section 2 |

---

## 7. What is unknown

- True peak rates. The only peak seen is 482 txs and 14.9M gas in one block (block 26,843,846). Max logs per block is unknown (max sampled 96). Peak transactions per second is unknown.
- Daily transactions and logs at any one date. My estimates use 3 blocks per point (36 blocks). The reading for the last two days (18M to 26M tx per day) rests on 6 blocks.
- Selected logs per day. The Parquet manifest (per-folder row counts) would give the exact time series. It was not available to me.
- Per-dataset Parquet size (blocks, transactions, logs).
- Whether every block holds the type-106 internal tx. 3 of 3 full blocks did.
- Real reorg history and depth. No doc reports any. I saw none, but 59 calls cannot show it. Whether sequencer restarts retract soft blocks is not documented.
- Why safe/finalized lag grew from 8 and 14 minutes (2026-10-29) to 19 to 20 and 25 minutes (2026-11-23). Two readings only. It may vary over the day.
- Total distinct tokens, pools, wallets and holders on the chain. No count exists beyond the ft-1 figures (96,692 tokens on 2026-09-13).
- The 29 launchpad topics and the exact 49 contract addresses in the selection (the handoff 42 vs the repo 46).
- Token decimals for any token that is not a verified quote asset.
- The tx type distribution beyond 43 txs. Arbitrum deposit and retryable types might appear.
- Layout of unverified events: `AutoGraduationFailed`, the third word of `HookFeeCollected`, `PoolGraduated` word 0, forwarder event `0xdcacba5e...`, `0x29e088df...`, `0x79538f34...` (10 logs in the head block from one contract), and the mirror events.
- ERC-721 volume: none seen in 106 transfers.
- Whether the public RPC or a paid RPC will be used for live data; the public RPC is not archive and refused traces.

---

## Appendix: RPC calls (all HTTP 200)

| Files | Method | Notes |
|---|---|---|
| 01, 02 | `eth_chainId`, `eth_blockNumber` | |
| 03, 04, 05, 80, 81, 82 | `eth_getBlockByNumber` for `latest`, `safe`, `finalized`, twice | finality lags |
| 11 to 22 | single blocks 0, 5M, 13M, 26,841,846, 40M, 55.01M, 70M, 85M, 100M, 110M, 118M, 120,626,215 | timestamps, tx counts |
| 31 to 42 | JSON-RPC batches of 2 blocks at each point | tx counts (24 calls) |
| 50, 51, 52 | full transactions for blocks 121,475,812, 70,000,000, 5,001,000 | tx fields and types |
| 60 | `eth_getBlockReceipts` for 121,475,812 | receipt fields |
| 61, 70, 71, 72 | `eth_getLogs` single blocks 121,475,812, 70,000,000, 110,000,000, 120,626,215 | log fields and mix |
| 62, 63 | `trace_block`, `debug_traceTransaction` | both refused (-32601) |
| 90 | blocks 1 and 1,000,000 | genesis and early rate |
| 83 | one block header fetched in error (block 121,465,356, not the one I meant); kept as a normal sample | |
