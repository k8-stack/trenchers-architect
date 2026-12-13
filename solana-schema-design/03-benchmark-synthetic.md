# Solana ix schema v1: benchmark on the new server (synthetic data)

Step 3 of the new-ClickHouse program. What schema v1 does on the new server with 2.575 billion trades.

| Field | Value |
|---|---|
| Run | 2026-12-12, 16:00 to 18:50 UTC |
| Server | VM `sol-ch-1` (resource group `solana-clickhouse`, Germany West Central): Standard_E8ads_v7, 8 vCPU, 64 GiB, Premium SSD v2 1 TiB (8,000 IOPS, 500 MB/s), ClickHouse 26.8.63.7, single node |
| Schema | `ddl/solana_v1.sql`, executed as written |
| Data | **Synthetic**, generated on the server (`bench/gen_trades_day.sql`): 91 days (Sep to Nov 2026 dates), 28.3 million trades a day |
| Reads | `bench/run_bench.py`: each read once cold (server caches and OS page cache dropped) and three times warm, `max_threads = 2`, query cache and query-condition cache off. Rows, bytes, parts and time are from `system.query_log` |
| Raw results | `bench/results-full.tsv`, `bench/results-mid.tsv` |
| Label | MEASURED on synthetic data. Not yet measured: real data, the cold (blob) tier, reads while writes run, concurrent readers |

## 1. What the synthetic data is, and what it is good for

Shaped from the 11 to 13 Dec production measurements:

| Property | Synthetic | Production (measured) |
|---|---|---|
| Trades a day | 28.3 million | 28.2 million (11 Dec) |
| Coins traded a day | 61,000 | 36,000 to 62,000 per 6 hours |
| Wallets a day | 965,000 | about 355,000 per 6 hours |
| New wallet-coin pairs a day | 7.0 million | 1.36 to 1.52 million per 6 hours |
| Minute bars a day | 5.6 million | 1.2 million |
| Busiest coin's share of trades | 3.1% | about 1.4% |
| Signatures | fully random | one signature repeats about 1.2 times |

- **Good for:** rows read, parts and marks per read, latency by coin size, merge and month-close time, rebuild time. The busiest synthetic coin (79.7 million trades in 91 days) is harder than production's busiest (10.4 million in 30 days).
- **Pessimistic for:** bytes per row (random signatures), the bar tables (4.6 times too many bars), the busiest key.
- **Not good for:** compression of real values, and anything about the correctness of decoded values.

## 2. What was loaded

| Table | Rows | Size | Bytes a row | Parts |
|---|---:|---:|---:|---:|
| `trades` | 2,575,300,000 | 289.80 GiB | 120.8 | 3 (one a month) |
| `candles_1m` | 509,670,594 | 26.96 GiB | 56.8 | 3 (one a month) |
| `positions` | 432,208,422 | 26.20 GiB | 65.1 | 8 |
| `positions_by_trader` | 432,254,369 | 27.91 GiB | 69.3 | 8 |
| `candles_1h` | 25,960,553 | 1.88 GiB | 77.6 | 4 |
| `launches` (with two projections) | 5,101,000 | 1.46 GiB | 307 | 5 |
| `candles_1d` | 5,551,000 | 485 MiB | 91.6 | 1 |
| `coin_state` | 5,101,000 | 442 MiB | 90.9 | 5 |
| `token_meta` | 5,101,000 | 221 MiB | 45.4 | 5 |

Disk used: about 500 GiB of 1 TiB at the peak of the build.

## 3. Write side

| Step | Result |
|---|---|
| Insert one day of trades (28.3 million rows, sorted by coin) | 21 to 30 s, about 1.1 million rows a second |
| Month close of `trades` (`OPTIMIZE … FINAL` to one part) | 849 to 877 million rows, 95.5 to 98.7 GiB: 1,100 s, 1,296 s and 1,274 s (18 to 22 minutes). Under the 150 GiB merge cap |
| Month close of `candles_1m` | 97 to 139 s |
| Rebuild `candles_1m` and `positions` from `trades` in SQL, three months in parallel | About 31 minutes for 2.575 billion trades |
| Hourly and daily bars, coin state, launches, metadata, ledger | 166 s |
| Retry test (gate B1) | A batch sent twice under the same token changes nothing in `trades`, `positions` or `positions_by_trader`; a new token is kept; the same holds after a server restart |

A long `OPTIMIZE` needs a client `receive_timeout` above its run time. The default 300 s made the first load script exit while the merge carried on and finished on the server.

## 4. Reads on one coin, by coin size (warm, best of three; cold in brackets)

| Read | Busiest: 79.7 M trades | Rank 10: 10.0 M | Rank 100: 2.9 M | Rank 1000: 109 k | Median: 226 |
|---|---|---|---|---|---|
| Coin state (card, flags, last price, ATH) | 3 ms (31) | 3 (42) | 3 (35) | 3 (30) | 3 (35) |
| Launch row (card identity) | 4 (37) | 4 (33) | 4 (30) | 3 (28) | 4 (31) |
| Newest 100 trades | 4 (176) | 4 (172) | 4 (176) | 4 (174) | 4 (136) |
| First 100 trades (early buyers) | 4 (158) | 4 (148) | 4 (147) | 4 (215) | 3 (106) |
| Chart, 1-minute bars, 24 h | 4 (57) | 4 (55) | 4 (55) | 4 (53) | 3 (55) |
| Chart, 2,000 newest 1-minute bars | 19 (136) | 19 (132) | 22 (123) | 12 (117) | 4 (51) |
| Chart, hourly bars, 91 days | 4 (35) | 4 (35) | 4 (39) | 5 (34) | 4 (35) |
| Chart, daily bars, 91 days | 3 (23) | 3 (18) | 3 (20) | 3 (19) | 3 (19) |
| Chart, 1-second bars over 1,000 s, from trades | 7 (114) | 5 (105) | 4 (102) | 4 (109) | 4 (129) |
| Chart, 2,000 bars of 15 s, from trades | 31 (144) | 11 (121) | 6 (111) | 4 (104) | 4 (104) |
| Chart marks, 24 h, top 3 per minute | 70 (214) | 23 (120) | 12 (113) | 4 (82) | 4 (138) |
| Top 100 traders | 5 (82) | 5 (93) | 5 (90) | 4 (79) | 4 (77) |
| Full recount of the coin (audit only) | 944 (1,105) | 123 (304) | 38 (164) | 5 (98) | 3 (47) |

Rows read for the busiest coin: 10,240 for the newest trades, 12,288 for the 1-second chart, 307,200 for the 15-second chart, 878,592 for the marks (119 MB), 79.7 million for the recount.

- Every user read is under 100 ms warm on a coin with 79.7 million trades. The slowest is chart marks at 70 to 83 ms.
- Coin size barely moves the card, tape and stored-bar reads. It moves only the reads that walk a window of the coin's own trades.
- Cold first reads are 20 to 215 ms from the local disk.

## 5. Other reads

| Read | Key | Rows read | Warm best / worst | Cold |
|---|---|---:|---|---:|
| Card for a batch of 50 coins: `coin_state` | 50 coins | 62,208 | 14 / 18 ms | 207 |
| Card batch: `launches` | 50 coins | 19,712 | 15 / 17 ms | 174 |
| Card batch: `token_meta` | 50 coins | 34,560 | 8 / 9 ms | 114 |
| 24 h windows for 50 coins, from minute bars | 50 coins | 5,187,016 | 43 / 73 ms | 411 |
| One wallet's trades in the busiest coin, wallet with 3,905 trades | bloom filter on trader | 1,701,888 | 57 / 61 ms | 853 |
| Same, wallet with 3.68 million trades | | 30,720 | 9 / 11 ms | 228 |
| Holder totals for 200 wallets of the busiest coin | `positions` | 20,480 | 6 / 7 ms | 90 |
| Wallet page, ordinary wallet | `positions_by_trader` | 70,656 | 15 / 18 ms | 156 |
| Wallet page, busiest bot (3.2 million coins) | `positions_by_trader` | 3,238,912 | 221 / 236 ms, 410 MiB | 465 |
| **Wallet page without the wallet-order copy** | `positions` | 432,208,422 | 4,187 / 4,258 ms | 30,526 |
| A creator's coins | projection `p_creator` | 1,280 | 3 / 3 ms | 23 |
| Search, exact symbol (458 coins) | projection `p_symbol` | 3,584 | 4 / 4 ms | 53 |
| Search, name substring | scan of 5.1 million launches | 5,102,024 | 46 / 47 ms | 116 |
| Rows per day per table | `ingest_log` | 91 | 2 / 2 ms | 5 |

## 6. Against the same reads on production today (11 Dec, `01-read-inventory.md`)

The two sides are not the same data or the same machine. This table shows the order of the change, not a ratio to quote.

| Read | Production today, rows read a call and p50 / p99 | Schema v1 on the new server |
|---|---|---|
| Card batch | 57,437 rows, 94 ms / 2,428 ms | About 17 ms for 50 coins (three reads in parallel) |
| Last price, first and last trade, counts | 100,000 to 300,000 rows, 22 to 78 ms / 267 to 843 ms | 1,536 rows, 3 ms |
| Tape page | 38,043 rows, 31 ms / 1,060 ms | 10,240 rows, 4 ms on the busiest coin |
| Chart marks | 542,144 rows avg, 4.67 million p99, 79 ms / 2,483 ms | 878,592 rows, 70 ms on the busiest coin; 4 to 23 ms otherwise |
| A creator's coins | 7.6 million rows, 430 ms / 2,724 ms | 1,280 rows, 3 ms |
| Search | 6.6 million rows, 435 ms / 4,485 ms | 4 ms exact symbol; 46 ms name scan at 5.1 million coins |

## 7. Gates (from `02-schema-design.md`, section 7)

| Gate | Result |
|---|---|
| B1 DDL runs; a retry changes nothing | **Pass** on 26.8.63.7, including the view target and a restart |
| B2 Bytes per row on real data | **Open.** Synthetic worst case: 120.8 bytes a trade |
| B3 Month close | **Pass:** 18 to 22 minutes for about 97 GiB, one part, under the merge cap. A 140 GiB month is untested |
| B4 Sub-minute chart from trades | **Pass:** 7 ms (1 s bars) and 31 to 39 ms (2,000 bars of 15 s) on the busiest coin. The 1-second candle tables are not needed |
| B5 Tape, marks, wallet-in-coin on the busiest coin | **Pass** warm on local disk. The cold tier is untested |
| B6 Wallet-order copy of `positions` | **Keep it:** 15 ms with the copy against 4.2 s (30 s cold) without |
| B7 Card batch | **Pass:** 8 to 18 ms per table for 50 coins |
| B8 Name search | **Borderline:** 46 ms at 5.1 million coins is linear, so about 320 ms at 35 million. Plan an n-gram index |
| B9 Granule size 512 / 1,024 / 2,048 | **Open** |
| B10 Reconciliation | **Open.** The derived tables were built from `trades` by SQL, so equal counts here would prove little; it needs the indexer's own writes |
| B11 Days of live writes with reads running | **Open** |

## 8. What the run changes in the design

1. **`positions_by_trader` stays** (decision D-WALLET).
2. **The 1-second candle tables can go** (decision D-1S), by the measurement in gate B4.
3. **The wallet page needs a bound for bots.** A wallet that traded 3.2 million coins costs 221 ms and 410 MiB, because sorting by last trade means summing every coin first. Page it in key order, or cap it, for wallets above a stated size.
4. **Name search gets an n-gram index before 35 million coins.**
5. **`candles_1d` must say `PARTITION BY tuple()`** (already fixed in the DDL).
6. **Month-close scripts must set a long client timeout.**

## 9. Still to do

- Copy the real `pulse.trades` and `pulse.transfers` and repeat sections 2, 4 and 5 on them (gate B2). Blocked: the VM has no network path or login to the production ClickHouse yet.
- Put the cold volume on real blob storage and measure a closed month from it (gate B5, cold).
- Granule comparison (B9), reads under live writes (B11), concurrent readers.
- Scale test past three months. The disk holds about six months of synthetic trades as it is; ten times the rows needs the cold tier or a bigger disk.
