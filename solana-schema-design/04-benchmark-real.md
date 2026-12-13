# Solana ix schema v1: benchmark on real production data

Step 4 of the new-ClickHouse program. Schema v1 on the new server, loaded with trades and transfers copied from the production ClickHouse.

| Field | Value |
|---|---|
| Run | Copy 2026-12-12 19:20 to 23:45 UTC; derived build to 00:01; benchmark 00:04 UTC on 13 Dec |
| Server | VM `sol-ch-1`: 8 vCPU, 64 GiB, Premium SSD v2 (2 TiB), ClickHouse 26.8.63.7 |
| Data | `pulse.trades` and `pulse.transfers` from production, 1 Sep to 11 Dec 2026 (102 days), reshaped into schema v1 by `copy/copy_trades_day.sql` and `copy/copy_transfers_month.sql` |
| Method | Same harness as the synthetic run (`bench/run_bench.py`): one cold run, three warm, `max_threads = 2`, numbers from `system.query_log` |
| Raw results | `bench/results-real.tsv`, keys in `bench/keys-real.json` |
| Label | MEASURED. The rows are the **old indexer's** decoding: good for size, key distribution and read cost, not for the correctness of the new indexer's values |

## 1. What was copied

| Check | Result |
|---|---|
| Days copied | 102 of 102, each day's row count equal to the source's |
| Trades | 2,100,122,355 copied; 2,100,122,339 after month close (16 exact duplicate rows removed) |
| Transfers | 352,067,267 (September and December are small because the source holds few rows there) |
| Keys that failed to decode from base58 | 0 in the test range |
| Production while copying, 4 threads | Median query about 28 to 35 ms against about 21 ms before; p99 about 3 s against 2.4 s; no rise in failures |

Not copied: June to August (stopped on purpose; three months is enough for the benchmark). `launches` and `token_meta` were **not** copied from production: they were generated from the copied coins with made-up names, so the two search rows below measure the layout, not real names.

## 2. Sizes on real data

| Table | Rows | Size | Bytes a row | Parts |
|---|---:|---:|---:|---:|
| `trades` | 2,100,122,339 | 191.64 GiB | **98.0** | 4 (one a month) |
| `transfers` | 352,067,267 | 22.28 GiB | 68.0 | 4 |
| `positions` | 352,372,099 | 17.17 GiB | 52.3 | 9 |
| `positions_by_trader` | 352,590,990 | 19.14 GiB | 58.3 | 7 |
| `candles_1m` | 103,830,585 | 2.10 GiB | 21.7 | 4 |
| `candles_1h` | 18,882,680 | 669 MiB | 37.1 | 3 |
| `candles_1d` | 8,771,130 | 404 MiB | 48.3 | 4 |
| `coin_state` | 4,970,389 | 325 MiB | 68.7 | 5 |

- **A trade is 98 bytes** in schema v1 on real data. The plan estimated 100 to 110; the indexer's current table is about 176 with its projection; the synthetic worst case was 120.8.
- By month: 43.22 GiB (September, 547 M rows), 60.78 GiB (October, 630 M), 66.20 GiB (November, 697 M), 21.45 GiB (December to the 11th, 227 M).
- Real minute bars are far fewer than synthetic: 20 trades a bar, so `candles_1m` is 2.1 GiB for 102 days.
- The copied rows carry less than the full v1 row (no `signer`; the old indexer's route and platform values), so expect a few bytes more from the new indexer.

## 3. Write side on real data

| Step | Result |
|---|---|
| Month close of `trades` with duplicate removal | 344 s (December, 21 GiB), 1,053 s (November, 66 GiB), 1,038 s (October, 61 GiB), 696 s (September, 43 GiB) |
| Rebuild `candles_1m` and `positions` from 2.1 billion trades | About 15 minutes |
| Hourly and daily bars, coin state, launches, ledger | 85 s |

## 4. Reads on one coin (warm best / worst of three; cold first read in brackets)

Real coin sizes over the 102 days: busiest 12.3 million trades, 99.9th percentile 37,132, 99th percentile 5,930, median 21.

| Read | Busiest: 12.3 M trades | p99.9: 37 k | p99: 5.9 k | Median: 21 |
|---|---|---|---|---|
| Coin state (card, last price, ATH) | 3 / 4 ms (24) | 3 / 4 (34) | 3 / 3 (31) | 3 / 3 (34) |
| Launch row | 3 / 4 (28) | 3 / 3 (27) | 4 / 5 (76) | 4 / 5 (122) |
| Newest 100 trades | 4 / 5 (135) | 4 / 4 (164) | 4 / 4 (122) | 4 / 4 (114) |
| First 100 trades | 4 / 4 (134) | 3 / 3 (110) | 3 / 4 (126) | 3 / 4 (102) |
| Chart, 1-minute bars, 24 h | 5 / 5 (39) | 4 / 5 (28) | 4 / 5 (37) | 4 / 4 (44) |
| Chart, 2,000 newest 1-minute bars | 16 / 22 (86) | 5 / 6 (52) | 4 / 5 (41) | 4 / 4 (41) |
| Chart, hourly bars, all | 4 / 4 (32) | 4 / 4 (33) | 3 / 4 (23) | 3 / 4 (23) |
| Chart, daily bars, all | 4 / 4 (31) | 4 / 4 (29) | 3 / 3 (17) | 3 / 3 (19) |
| Chart, 1-second bars from trades | 5 / 25 (61) | 4 / 4 (58) | 4 / 5 (94) | 4 / 4 (89) |
| Chart, 15-second bars from trades | 5 / 5 (55) | 4 / 4 (51) | 5 / 5 (93) | 4 / 4 (88) |
| Chart marks, 24 h | 6 / 24 (55) | 4 / 4 (47) | 5 / 5 (85) | 4 / 4 (81) |
| Top 100 traders | 56 / 88 (164) | 5 / 6 (66) | 4 / 4 (109) | 4 / 4 (51) |
| Full recount (audit only) | 137 / 157 (262) | 3 / 3 (66) | 3 / 3 (46) | 3 / 3 (62) |

The busiest coin was quiet in the last 24 hours of the copy (15 one-second bars in the last 1,000 seconds), so its windowed reads are lighter here than in the synthetic run, where the busiest coin traded 878,592 times in a day.

## 5. Other reads

| Read | Rows read | Warm best / worst | Cold |
|---|---:|---|---:|
| Card batch of 50 coins: `coin_state` | 63,744 | 13 / 18 ms | 299 |
| Card batch: `launches` | 29,696 | 17 / 18 ms | 251 |
| Card batch: `token_meta` | 29,696 | 8 / 9 ms | 127 |
| 24 h windows for 50 coins | 5,042,069 | 33 / 65 ms | 340 |
| One wallet's trades in the busiest coin (wallet with 20 trades) | 143,360 | 8 / 9 ms | 216 |
| Same, wallet with 172,367 trades | 51,200 | 7 / 7 ms | 155 |
| Holder totals, 200 wallets of the busiest coin | 74,752 | 7 / 29 ms | 87 |
| Wallet page, ordinary wallet | 5,120 | 4 / 25 ms | 94 |
| Wallet page, busiest bot (1.42 million coins) | 1,430,528 | 77 / 92 ms | 263 |
| **Wallet page without the wallet-order copy** | 261,048,465 | 854 / 902 ms | 18,737 |
| A creator's coins | 1,280 | 3 / 18 ms | 25 |
| Search, exact symbol (generated names) | 3,584 | 4 / 4 ms | 49 |
| Search, name substring (generated names) | 4,971,413 | 45 / 47 ms | 110 |

## 6. What real data confirms and changes

1. **Every user read is under 100 ms warm**, the busiest coin and the busiest bot included.
2. **98 bytes a trade.** Full history at the plan's 21.5 to 48 billion rows is about 1.9 to 4.3 TiB of trades, before the cold tier.
3. **The wallet-order copy of `positions` stays:** 4 ms against 854 ms warm and 18.7 s cold.
4. **Sub-minute charts from trades are fast** (5 ms), so the 1-second candle tables are not needed.
5. **Top traders of the busiest coin is the slowest coin read** on real data: 533,504 rows, 56 to 88 ms, because real coins have many distinct traders. It is inside the target; it grows with the coin's trader count.
6. **Month close stays under 20 minutes** for a 66 GiB month, duplicate removal included.

## 7. Still open

- Reads from a real blob cold tier (the cold volume here is a local stand-in).
- Reads while the indexer writes, and concurrent readers.
- Granule comparison (512 / 1,024 / 2,048).
- Real `launches` and metadata, for the search reads.
- Reconciliation of derived tables against the indexer's own writes (here they were rebuilt from trades by SQL).

## 8. Left in place

- Production: read-only user `sol_copy_ro` (remove with `DROP USER sol_copy_ro`) and the VNet peering `prod-to-solch` / `solch-to-prod`.
- New server: database `solana` (real copy), `solana_synth` (synthetic set), `prod` (remote tables pointing at production).
