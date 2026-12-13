# Solana new indexer (ix): read and write inventory

Step 1 of the new-ClickHouse program. Every read and write the new indexer makes against ClickHouse today, measured, and what each one needs from the new schema.

| Field | Value |
|---|---|
| Written | 2026-12-12 |
| Source | Production ClickHouse `system.query_log` (24.8.14.39), one day: 2026-12-11, about 21 hours (statement tags start 03:03 UTC). Read-only. SQL shapes from the same log and from `TrenchersAI/Indexer` at `69b479e` |
| What ran | The new indexer in namespace `ix-test` on the production cluster: daemons A and B, users `ix_serve` (reads) and `ix_sink` (writes) |
| Label | MEASURED unless a row says otherwise. Frequencies are from the test deployment, not from full user traffic, so treat call counts as a floor |
| Not covered | `ix-img`, `ix-seed` and `ix-diff` (no tagged statements that day); the old platform's readers of `pulse.*` (st-api, wallet tracker); reads the plan adds that do not exist yet (section 5) |

## 1. Totals

| Caller | Statements | Calls (2 days to 12 Dec 14:51) | Read |
|---|---:|---:|---:|
| `serve` (the read API) | 36 | 432,725 | 4.56 TiB |
| `adoption` (the H-boundary readers) | 9 | 278,778 | 997 GiB |
| `board` (boards feed) | 7 | 104,546 | 843 GiB |
| `keyframe` | 7 | 7,445 | 65 GiB |

Every statement but six filters on a coin (`mint = ?` or `mint IN (batch)`). The six: four dev-panel reads by creator, the search, and the quote-rate read by quote and minute. No read filters by slot alone, by time alone or by wallet alone.

## 2. Reads, by what they ask for (11 Dec)

Rows read are per call. "Out" is rows returned per call.

### 2.1 Coin card and flags (one row per coin)

| Statement | Calls | Rows read avg / p99 / max | Out | ms p50 / p99 | Table today | Filter |
|---|---:|---|---:|---|---|---|
| `serve:token_card_batch` | 106,425 | 57,437 / 561,880 / 1,954,462 | 5.6 | 94 / 2,428 | `pulse.token_card FINAL` | `mint IN (batch)` |
| `serve:token_card` | 16,966 | 9,918 / 11,735 / 12,829 | 0.3 | 77 / 1,382 | same | `mint = ?` |
| `serve:token_flags` | 8,822 | 34,877 / 220,975 / 672,427 | 4.0 | 24 / 221 | same | `mint IN` |
| `board:token_card_batch`, `keyframe:token_card_batch` | 2,919 | 13,469 to 17,705 avg | 1.2 to 1.4 | 48 to 60 / 1,521 to 1,819 | same | `mint IN` |
| `board:token_flags`, `keyframe:token_flags` | 158 | about 10,000 | 1 | 11 to 13 / 93 | same | `mint IN` |

- The card is the largest read of all: 2.55 TiB in the day for `serve:token_card_batch` alone, about 10,000 rows read per row returned, 91 failures.
- Cause: `FINAL` over 11 parts at 1,024 rows a granule, 25 columns wide.
- Needs: a point read of one small row per coin, no `FINAL`, 256 rows a granule.

### 2.2 Last price, windows, first and last trade (derived from minute bars today)

| Statement | Calls | Rows read avg / p99 / max | Out | ms p50 / p99 | Table today | Filter |
|---|---:|---|---:|---|---|---|
| `board:windows_ix` | 14,869 | 205,784 / 862,821 / 1,324,486 | 4.6 | 56 / 451 | `ix_b.candles_1m FINAL` | `mint IN`, `ts >=` (24 h) |
| `serve:windows_ix` | 3,258 | 84,319 / 724,747 / 1,127,897 | 1.5 | 76 / 446 | same | same |
| `serve:day_older_ix` | 32,608 | 54,773 / 73,397 / 1,262,931 | 15.4 | 78 / 639 | same | `mint IN`, `ts` range |
| `board:day_older_ix`, `keyframe:day_older_ix` | 11,626 | 103,014 and 344,596 avg | 251 and 557 | 51 to 101 / 552 to 839 | same | same |
| `board:last_close_ix` | 16,152 | 132,234 / 379,600 / 741,620 | 0 | 22 / 384 | same | `mint IN`, `ts >` |
| `serve:last_close_ix`, `keyframe:last_close_ix` | 1,532 | 306,773 and 125,766 avg | 0 | 25 to 50 / 843 | same | same |
| `serve:trade_minutes` | 26,218 | 106,637 / 161,126 / 350,238 | 1 | 24 / 267 | `ix_b.pool_candles_1m` | `mint = ?`, `ts >` |
| `serve:trade_extent` | 21,528 | 140,266 / 1,355,305 / 16,373,367 | 1 | 37 / 691 | `ix_b.trades`, `ix_b.candles_1m` | `mint = ?`, slot and time range |
| `serve:first_candle` | 4 | 62,729 | 1 | 89 | `ix_b.candles_1m` | `mint = ?` |
| `*:last_close_pulse`, `*:last_close_dormant` | 20,090 | 1,852 to 24,759 avg | 0 to 3.8 | 5 to 23 | `pulse.candles_1m`, `pulse.candles_1m_last_close` | `mint IN` |

- `last_close`, `trade_minutes`, `trade_extent` and `first_candle` each return one row a coin (last price, first and last trade time, trade count) and read 100,000 to 300,000 rows to get it. That is a running total asked from history.
- Day partitions are the multiplier: 7 to 16 parts a call.
- Needs: last price, first and last trade and lifetime counts as stored state per coin; the 24 h windows as a short range of minute bars in month partitions.

### 2.3 Charts

| Statement | Calls | Rows read avg / p99 / max | Out | ms p50 / p99 | Table today | Filter |
|---|---:|---|---:|---|---|---|
| `serve:candles_ix` | 4,876 | 70,604 / 231,897 / 328,567 | 79.7 | 60 / 2,004 | `ix_b.candles_1m`, `candles_1s`, `quote_rates_1m` | `mint = ?`, `ts` range |
| `serve:candles_pulse` | 547 | 563,365 / 1,398,019 / 1,516,716 | 575 | 233 / 10,420 | `pulse.candles_*` (four tables) | same |
| `serve:last_second_ix` | 1 | 6,373 | 1 | 3 | `ix_b.candles_1s` | `mint = ?`, one minute |
| `serve:pool_volume_ix` | 117 | 68,022 | 2.7 | 69 / 1,179 | `ix_b.pool_candles_1m FINAL` | `mint = ?`, `ts >=` |
| `serve:trade_minute_rates` | 496 | 5,534 | 5.3 | 5 / 195 | `ix_b.quote_rates_1m` | `quote_mint IN`, `ts` range |

- The old side's chart p99 is 10.4 s with 82 parts a call (day partitions, four candle families).
- Needs: `(mint, ts)` bars in month partitions; an hourly and a daily tier for long ranges.

### 2.4 Trades tab and chart marks

| Statement | Calls | Rows read avg / p99 / max | Out | ms p50 / p99 | Table today | Filter |
|---|---:|---|---:|---|---|---|
| `serve:trades_ix` | 41,541 | 38,043 / 480,940 / 4,301,081 | 1.1 | 31 / 1,060 | `ix_b.trades FINAL` | `mint = ?`, slot range, optional `trader = ?`, `main_pool = 1`, key cursor |
| `serve:trades_ix_sigs` | 1,067 | 26,963 / 259,408 | 6 | 17 / 747 | `ix_b.trades` | `mint = ?`, key list |
| `serve:marks_ix` | 1,236 | 542,144 / 4,671,803 / 4,674,004 | 3.6 | 79 / 2,483 | `ix_b.trades` | `mint = ?`, slot and time range |
| `serve:marks_ix_sigs` | 64 | 31,983 | 7.5 | 10 / 495 | `ix_b.trades` | `mint = ?`, key list |
| `serve:trades_pulse` | 542 | 51,641 / 633,110 / 2,430,068 | 1.8 | 345 / 7,291 | `pulse.trades FINAL` | same shape |
| `serve:marks_pulse` | 6 | 489,104 | 0 | 4,402 / 10,250 | `pulse.trades_marks` | same |
| `serve:marks_migration`, `serve:marks_dex_paid` | 3,612 | 44,764 and 16,286 | 1 | 5 to 8 / 141 | `migrations`, `graduations`, `dex_orders` | `mint = ?` |
| `serve:liquidity` | 174 | 23,788 | 2.6 | 48 / 1,146 | `liquidity_events FINAL` (both sides) | `mint = ?` |

- `trades_ix` is 96 failures a day and reads 38,043 rows to return 1.1: the table was still slot-sorted that day and read with `FINAL`.
- `marks_ix` is the heaviest read per call: up to 4.67 million rows for the top three trades per chart bucket.
- A separate signature read exists only because the old projection had no signature.
- Needs: `(mint, slot, tx_index, event_index)` with the signature in the row, no `FINAL`, a trader filter that works on a busy coin.

### 2.5 Dev panel and search (not keyed by coin)

| Statement | Calls | Rows read avg / max | Out | ms p50 / p99 | Table today | Filter |
|---|---:|---|---:|---|---|---|
| `serve:dev_list` | 49 | 7,599,685 / 7,828,797 | 55.6 | 430 / 2,724 | `pulse.creates`, `ix_b.creates` | `creator = ?` |
| `serve:dev_total` | 24 | 7,597,626 | 1 | 150 / 866 | same | `creator = ?` |
| `serve:dev_old` | 44 | 2,395,558 / 7,695,700 | 501 | 584 / 6,663 | `pulse.creates` | `creator = ?` |
| `serve:dev_new` | 240 | 21,620 | 2.1 | 7 / 271 | `ix_b.creates` | `creator = ?` |
| `serve:dev_names` | 287 | 465,043 / 2,385,033 | 15.9 | 18 / 868 | both `creates` | `mint IN` |
| `serve:dev_creator` | 73 | 106,614 | 0.9 | 47 / 1,241 | both `creates` | `mint = ?` |
| `serve:search_mints` | 145 | 6,620,025 / 9,522,881 | 214 | 435 / 4,485 | both `creates` | `lower(symbol) = ?`, `lower(name) LIKE ?` |

- A creator read scans the whole 7.6-million-row table. A search scans 6.6 to 9.5 million rows and fails 24 times of 145.
- Both grow with the coin count: 25 to 40 million coins with full history.
- Needs: a creator-ordered and a symbol-ordered representation of the launch rows.

### 2.6 Adoption (the H boundary). Goes away with full history

| Statement | Calls | Rows read avg / max | Table today |
|---|---:|---|---|
| `adoption:adoption` | 82,932 | 21,145 / 280,576 | `ix_b.adopt_pnl_daily`, by `(mint, trader IN ...)` |
| `adoption:adoption_ix` | 4,638 | 320,390 / 453,446; **2,210 failed** | `ix_b.trades FINAL`, by `mint IN`, `trader IN` |
| `adoption:mint_adoption_*` (7 statements) | 77,071 | 3,622 to 2,781,000 avg | `pulse.creates`, `graduations`, `token_card`, `coverage`, `token_completeness`, `candles_1m_day_high`, `trader_pnl_daily`, `ix_b.trades` |

- These rebuild a coin's and a holder's history from the old tables when ix first meets them. 48% of `adoption_ix` calls fail.
- They need no table of their own in the new schema. What they ask for stays a requirement: **per coin, each holder's lifetime totals, read by `(mint, trader list)`**. That is `positions` keyed by coin first.

## 3. Writes (11 Dec, user `ix_sink`)

6,531 batches in the day, one about every 13 seconds. One insert per table per batch. No failures.

| Table | Inserts | Rows | Rows per insert | Bytes written (uncompressed) | ms p50 / p99 |
|---|---:|---:|---:|---:|---|
| `trades` | 6,531 | 28,211,029 | 4,320 | 10.08 GiB | 37 / 241 |
| `pool_candles_1s` | 6,522 | 11,018,271 | 1,689 | 2.52 GiB | 11 / 122 |
| `candles_1s` | 6,522 | 8,695,670 | 1,333 | 1.56 GiB | 9 / 126 |
| `quote_rates_1m` | 1,420 | 3,073,659 | 2,165 | 64 MiB | 10 / 144 |
| `transfers` | 6,523 | 2,805,097 | 430 | 700 MiB | 6 / 134 |
| `pool_candles_1m` | 1,420 | 1,849,241 | 1,302 | 433 MiB | 12 / 198 |
| `candles_1m` | 1,420 | 1,226,246 | 864 | 226 MiB | 10 / 186 |
| `adopt_pnl_daily` | 33 | 573,960 | 17,393 | 115 MiB | 90 / 721 |
| `cohorts` | 6,527 | 231,898 | 36 | **17.48 GiB** | 14 / 156 |
| `pools` | 6,515 | 100,519 | 15 | 20 MiB | 4 / 112 |
| `token_card`, `creates` | 6,475 each | 50,971 each | 8 | 12 and 19 MiB | 5 / 128 |
| `liquidity_events` | 3,273 | 6,570 | 2 | 2 MiB | 5 / 116 |
| `migrations` | 1,952 | 2,457 | 1 | 0.7 MiB | 4 / 118 |
| `meta` | 6,531 | 6,531 | 1 | 0.1 MiB | 1 / 29 |

- **`cohorts` writes more bytes than `trades`**: 17.48 GiB a day for 231,898 rows, about 75 KB a row. Each change rewrites the coin's whole sniper, bundler and insider address lists as text arrays.
- The 1-second candle tables are 19.7 million rows a day, 70% as many as trades. Their readers that day: `serve:candles_ix` (4,876 calls, shared with the 1-minute table) and `serve:last_second_ix` (1 call). Nothing read `pool_candles_1s`.
- `ix_b.transfers` takes 2.8 million rows a day and **no tagged statement read it**. The daemon uses transfers from memory; the table is a rebuild and audit source.
- The retry model is sound and stays: a batch sent again after a crash is cut the same way and carries the same `{table}:{first}:{last}` token, tested with a changed batch size (`docs/ix-sink.md`, "The K protocol"). **This corrects my review of 12 Dec**, which said a re-cut batch is stored twice. It is not. `ReplacingMergeTree` on `trades` is therefore a second guard, not the working one, and the trade table can be a plain event table.

## 4. What the measurements say the schema must do

| # | Requirement | From |
|---:|---|---|
| 1 | Coin first in every large table's key | 2.1 to 2.4: every statement names the coin |
| 2 | One small state row per coin for the card, flags, last price, first and last trade, lifetime counts, ATH | 2.1, 2.2: 250,000 calls a day read history to return one row |
| 3 | Month partitions on bars and trades, closed months merged to one part | 2.2, 2.3: 7 to 82 parts a call on day partitions |
| 4 | No `FINAL` on a user read of a large table | 2.1, 2.2, 2.4: every heavy read carries it |
| 5 | Signature in the trade row; a trader filter that works inside a busy coin | 2.4 |
| 6 | Launch rows readable by creator and by symbol | 2.5 |
| 7 | Holder totals readable by `(mint, trader list)` | 2.6 |
| 8 | Cohorts stored as member rows, not rewritten arrays | Section 3 |
| 9 | Sub-minute bars: prove they can come from coin-sorted trades before keeping two 1-second tables | Section 3 |
| 10 | Insert tokens and a dedup window on every table an insert reaches | Section 3, rule 4 |

## 5. Reads the plan adds (no measurement yet: ESTIMATE of shape only)

| Read | Filter | Rows expected | Served by |
|---|---|---|---|
| Wallet PnL across every coin | `trader = ?` | A wallet's coin count: median unknown; heavy bots in the 100,000s | `positions` in wallet order |
| One wallet's trades in one coin | `mint = ?`, `trader = ?` | Up to the coin's whole range without an index | `trades` plus the trader filter |
| Long-range chart (1h, 4h, 1D over a year) | `mint = ?`, `ts` range | A few thousand bars | `candles_1h`, `candles_1d` |
| Old coin's trades tab | `mint = ?`, slot range | The coin's rows, from cold storage | `trades`, one part a closed month |
| Top traders and holders' entry prices of a coin | `mint = ?` | The coin's trader count: up to 100,000s | `positions` in coin order |
| Full-history ATH and daily stats | `mint = ?` | 1 row, or a coin's days | `coin_state`, `candles_1d` |

Frequencies for these must be measured once a caller exists. Until then they get the cheapest representation that answers them, and nothing more.

## 6. The indexer's own readers to keep cheap

A coin-sorted trade table makes any slot-range or day-range read a scan (the September rehearsal: 33 to 53 times worse). Today the daemon avoids them: boot reads `meta`, the sink counts rows from metadata, the fold reads its WAL, and the history fold is planned to read files, not ClickHouse. Two things in the plan still read by day or slot and need a ledger instead of a scan:

- the per-day copy check (`count()`, `uniqExact(slot, tx_index, event_index)` per day);
- the cutover verification "trades per day and venue".

Both are served by a small per-batch ledger written with the batch (`ingest_log`), and by the per-epoch manifests of the backfill.
