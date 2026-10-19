# E1: ClickHouse side of candle reads and writes

Lane E1 of the candle investigation. Production ClickHouse (`clickhouse-0`, `--readonly 1`), system tables only. Raw queries and output: `E1-ch-workload.txt` (same folder). Run 2026-10-19 around 16:30Z.

Days: 10-16 (baseline from issue 8), 10-18 (last full day, 00:00Z to 24:00Z), 10-19 (00:00Z to about 16:30Z, partial).

Labels: MEASURED (from system tables), CONFIRMED-CODE (read in `solana-terminal` at `97913ebbf` or `a015b61d0`), INFERRED, ESTIMATE, UNKNOWN.

## 1. Headline

1. **Most candle read bytes come from background ATH lanes, not charts.** On 10-18, candle-table reads totalled 12.57 TB. ATH lanes made 10.95 TB of it (87 %). Chart reads made 1.44 TB. MEASURED.
2. **The biggest single statement is the data-quality ATH lane.** Hash `13633684539976725562`: a lifetime scan of `pulse.candles_1m` for a batch of mints, once a minute. 1,443 calls, 5.49 TB, 3.8 GB per call, about 650 parts per call. MEASURED. Code: `fanout/data_quality.rs` `ath_sql` + `ath_lane_loop`, every 60 s, up to 500 mints, 5 s deadline. CONFIRMED-CODE.
3. **The candle byte rate does not follow users.** Hours with almost no chart traffic (10-19 04:00-05:00Z, 3-12 chart tokens) still read 520-580 GB per hour from candle tables. MEASURED.
4. **Chart reads fell 53 % from 10-16 to 10-18** (3.04 to 1.44 TB). S1 (USD 1s) fell 77 % (1.48 to 0.35 TB). S2 (SOL 1s) fell 46 % (1.08 to 0.58 TB). MEASURED.
5. **Room seed polling is now almost all of S2.** On 10-18, 89 % of S2 bytes (0.516 of 0.579 TB) went to windows read more than once. The median repeated window was read 26 times. MEASURED.
6. **S1 has same-second duplicates.** In 10-18 17:00Z, 1,727 of 7,626 S1 calls (23 %) repeated a (mint, window) already read in the same second. MEASURED. The USD route has no coalescer (issue 8 §13.5, CONFIRMED-CODE).
7. **Ingest stalled for 9 minutes on 10-18, 17:12 to 17:20Z.** There were zero inserts into `pulse.trades` and the writer IP did not change. A catch-up and a read burst of 7,170 candle reads per minute followed. MEASURED.
8. **No OOM on candle reads since 10-16 20:58Z.** All OOMs (code 241) fell in the 10-16 17:04-20:58Z storm. Only ATH-lane timeouts (159) remain, plus a few chart failures from the 2,000-row result cap (396). MEASURED.

## 2. Per-hash table (reads touching candle tables)

TB is per day. p50 and p99 are milliseconds. Errors means exceptions on that day. Path is CONFIRMED-CODE where marked, otherwise INFERRED from the SQL text and `log_comment`.

| hash | path | 10-16 calls / TB | 10-18 calls / TB | 10-18 MB/call | 10-18 p50 / p99 | 10-18 errors | 10-19 so far calls / TB |
|---|---|---:|---:|---:|---:|---:|---:|
| 13633684539976725562 | DQ ATH lane, lifetime `candles_1m` scan, about 70 mints per call (`data_quality.rs` `ath_sql`, CONFIRMED-CODE) | 1,474 / 5.568 | 1,443 / 5.493 | 3,807 | 2,556 / 5,123 | 78 x 159 | 968 / 3.667 |
| 10069850113691833875 | ATH clean-peak read, 1 mint per call, used by `ath_seed` and `ath_candle_floor` (`ath_clean_peak.rs:258`, CONFIRMED-CODE) | 9,004 / 1.690 | 14,419 / 2.782 | 193 | 252 / 885 | 2 x 159 | 11,131 / 2.160 |
| 9948451215691862526 | ATH clean-peak read, batch (same SQL family) | 3,586 / 1.603 | 5,783 / 2.671 | 462 | 465 / 1,979 | 3 x 159 | 5,511 / 2.776 |
| 12749628551328552072 | S2: SOL `candles_1s` (HTTP tail + room seed) | 397,463 / 1.080 | 239,562 / 0.579 | 2.4 | 14 / 95 | 1 x 396 | 63,318 / 0.169 |
| 1257712733717235287 | S1: USD `candles_usd_1s` 1,500 s window (`fetch_usd_candles`) | 217,627 / 1.479 | 73,635 / 0.347 | 4.7 | 15 / 76 | 11 x 396 | 35,777 / 0.204 |
| 4314881246932619730 | SOL `candles_1m` ladder, 1H, 32-day window | 3,305 / 0.208 | 3,659 / 0.223 | 61.0 | 59 / 616 | 0 | 2,144 / 0.140 |
| 11436040158255367386 | candle repair, USD-missing check (`candle_repair`) | 18 / 0.194 | 15 / 0.158 | 10,518 | 21,960 / 25,283 | 0 | 16 / 0.155 |
| 14198015302267284060 | USD `candles_usd_1m`, 1H, from the 10-06 floor | 3,214 / 0.074 | 3,589 / 0.091 | 25.3 | 32 / 254 | 0 | 2,093 / 0.056 |
| 1125226038451476187 | SOL `candles_1m` ladder, 1m to 30m (also the room seed M1 part) | 23,168 / 0.120 | 13,947 / 0.089 | 6.4 | 25 / 233 | 0 | 5,253 / 0.032 |
| 16839213028177619289 | USD `candles_usd_1m`, 1m to 15m | 6,030 / 0.040 | 4,489 / 0.085 | 18.8 | 46 / 265 | 9 x 396 | 1,962 / 0.020 |
| 1952806147928659920 | SOL `candles_1m`, 1m variant | 3,486 / 0.021 | 1,137 / 0.007 | 6.1 | 83 / 624 | 0 | 573 / 0.003 |
| 11579887936363141861 | SOL `candles_1m`, 1D | (none) | 110 / 0.007 | 64.8 | 205 / 1,719 | 0 | 39 / 0.002 |
| 484351438559077300 | SOL `candles_1s` variant | 705 / 0.007 | 775 / 0.007 | 8.8 | 20 / 136 | 0 | 423 / 0.004 |
| 16047191825165107093 | SOL `candles_1s` variant | 3,489 / 0.011 | 1,137 / 0.003 | 2.8 | 57 / 331 | 0 | 573 / 0.002 |
| candle_repair_queue / trust / owner (6 hashes) | repair and trust bookkeeping | about 5,800 / 0.013 | about 5,900 / 0.012 | 0 to 57 | small | 0 | small |

Chart-shaped reads on `pulse.trades` (outside candle tables, 10-18, MEASURED): `chart_trades_exist` (MV-empty probe, `candles.rs:3949`, CONFIRMED-CODE) 26,699 calls, 0.20 TB. `chart_from_trades` (raw fallback) about 4,900 calls, 0.02 TB, 28 exceptions. Candle repair/trust scans of `pulse.trades`: 0.38 TB.

### By shape, all four days (TB, MEASURED)

| shape | 10-16 | 10-17 | 10-18 | 10-19 (16.5 h) |
|---|---:|---:|---:|---:|
| ath_candle_floor | 8.154 | 9.267 | 9.197 | 7.060 |
| ath_seed | 0.707 | 1.554 | 1.751 | 1.544 |
| chart_1s | 2.578 | 0.394 | 0.936 | 0.379 |
| chart_1m | 0.466 | 0.329 | 0.505 | 0.254 |
| candle_repair | 0.206 | 0.164 | 0.170 | 0.163 |
| **total** | **12.135** | **11.763** | **12.571** | **9.403** |

10-19 full-day ESTIMATE: about 13 to 14 TB. The ATH lanes run at a flat rate.

## 3. Day-over-day, 10-16 to 10-18 (MEASURED)

| | 10-16 | 10-18 | change |
|---|---:|---:|---:|
| All candle reads | 12.14 TB | 12.57 TB | +4 % |
| ATH lanes (both shapes) | 8.86 TB | 10.95 TB | +24 % |
| `ath_seed` alone | 0.71 TB | 1.75 TB | +148 % |
| Chart reads (1s + 1m) | 3.04 TB | 1.44 TB | -53 % |
| S1 calls / TB | 217,627 / 1.479 | 73,635 / 0.347 | -66 % / -77 % |
| S2 calls / TB | 397,463 / 1.080 | 239,562 / 0.579 | -40 % / -46 % |
| S2 bytes on repeated (seed) windows | 0.716 TB | 0.516 TB | share 66 % to 89 % |
| S2 one-off (HTTP tail) bytes | 0.364 TB | 0.063 TB | -83 % |
| S1 p50 / p99 / max ms | 29 / 78 / 14,734 | 15 / 76 / 495 | |
| S2 p50 / p99 / max ms | 22 / 136 / 8,113 | 14 / 95 / 570 | |
| S1 / S2 distinct mints | 4,619 / 5,974 | 4,317 / 4,782 | |
| Candle read exceptions | 677 | 109 | |

INFERRED: the chart drop follows lower user traffic plus the FE build `4bdab71a3` (live 10-17 10:42Z). This lane cannot tell those apart.

## 4. Amplification found

| # | finding | evidence | label |
|---|---|---|---|
| A1 | The DQ ATH lane rescans all of each mint's history in `candles_1m` every minute. That is about 650 parts and 71 M rows per call, to answer about 70 mints. About 2,500 distinct mints per hour, each read about 1.7 times per hour. | 5.49 TB/day. `SelectedParts` 656 per call. Hash `13633684539976725562`. | MEASURED; cadence CONFIRMED-CODE (`ATH_LANE_EVERY_SECS = 60`, `ATH_LANE_MAX_MINTS = 500`, `ATH_LANE_DEADLINE_SECS = 5`) |
| A2 | The ATH clean-peak reads (two hashes) grew from 3.3 to 5.45 TB/day between 10-16 and 10-18. Each 1-mint call reads 193 MB (600 parts). | Table in §2 | MEASURED. Why the call count rose 60 % is UNKNOWN. |
| A3 | Hourly-and-up 1m charts read every daily partition back to the window start, even for young mints. SOL 1H uses a 32-day window: 979 K rows read and 136 parts touched per call, for 26 result rows. USD 1H/15m always start at the 10-06 floor (`from=1791244800`). Parts per call doubled from 21.6 (10-16) to 39 (10-18), because the floor stays fixed while the days grow. | `chart_1m` breakdown query | MEASURED. Saving from clamping `from` to the mint's first bar is an ESTIMATE: most of 0.3 TB/day. |
| A4 | Room seeds re-read the same S2 window: median 26 times, p90 51, max 232 reads per window. On 10-18 17:00Z, 24,493 of the 31,337 repeats came 1-2 s apart. One window was polled for 2,316 s. 10-19 max poll is 30,988 s. | Gap query | MEASURED. The cause (`complete_to` lag) is in issue 8 §13.2. |
| A5 | S1 has same-second duplicates: 23 % of calls in a busy hour. Counted with minute-rounded windows, it is about 8 calls per (mint, minute window). | Gap query | MEASURED |
| A6 | `chart_trades_exist` probes `pulse.trades` 27 K times a day, 7.5 MB per call, after an MV read comes back empty. | 0.20 TB/day | MEASURED; path CONFIRMED-CODE |
| A7 | Lightweight deletes (`UPDATE _row_exists = 0`, `candle_repair`) still run: 15-16 per table per day, in a batch about 08:30Z, each for one day of mints. Each one logs a MutatePart for every part of the table: 10.6 K a day for `candles_1m`, 3.4 K for `candles_1s`. Only 50-100 of these really read data (about 17 GB/day rewritten in total). The rest are hard-link no-ops. | `system.mutations`, `part_log` | MEASURED. Whether new part names cool the mark cache after each batch is INFERRED, not measured. |

## 5. Concurrency, latency, timeouts, OOM

- Peak candle reads per minute (MEASURED): 9,559 (10-16 20:58Z), 4,017 (10-17 23:22Z), 7,171 (10-18 17:23Z), 2,257 (10-19 10:19Z). Median per minute: 290, 28, 50, 31. Peak average concurrency (sum of duration / 60 s): 10.9, 1.7, 5.9, 3.3.
- 10-18 17:21-17:24Z: S2 5,579 and S1 1,464 in one minute, about 150-180 mints, one indexer address. This came right after the ingest stall (§6). INFERRED: rooms reseeding and FE resyncs after the gap.
- 10-19 10:19Z: the trades writer changed from 10.224.0.112 to 10.224.0.100 (indexer restart, INFERRED), with a 20 s insert gap and a read peak.
- OOM (241) on candle reads: only 10-16 17:04 to 20:58Z. That window had 247 S2, 46 S1, 23 `chart_1m`, 20 ATH and 3 trust failures, with user memory at 11.18 GiB and total memory at 18.63 GiB. Merges also failed with 241 on 10-16: 15 on `candles_1s`, 120 on `candles_usd_1s`, 115 on `candles_q_1m`, 149 on `candles_q_1s`, 41 on `trades`. None since. MEASURED.
- Timeouts (159): the DQ ATH lane hits its 5 s cap every day: 136 (10-16), 37 (10-17), 78 (10-18), 24 (10-19). Its p95 sits at 5,000 ms. ATH clean-peak hits its 10 s cap 2-5 times a day. A chart timeout burst came on 10-16 18:55:33-18:55:44Z: 27 S1, 12 S2, 6 `chart_1m`. No chart timeouts since 10-16. MEASURED.
- Code 202 (too many simultaneous queries, cap 56 per user): 10-17 10:31-10:39Z. It killed 6 `chart_1s`, 11 `chart_1m` and 11 `chart_from_trades` reads. MEASURED.
- Code 396 (result over the 2,000-row cap), which users see as failed chart pages:
  - 1S USD reads with windows of 2,408 to 13,536 s, which are scroll-back pages: 57 (10-16), 7 (10-17), 11 (10-18 09:55-09:56Z, one mint), 0 so far on 10-19.
  - `chart_1m` 1-minute reads over a 240,000 s window: 9 (10-18 00:35-00:36Z, two mints).
  - One S2 plus its `chart_from_trades` fallback (3,420 s): 10-18 15:02:57Z.
  - MEASURED. That the FE asks for more than 2,000 buckets is INFERRED from the windows.
- Memory per query (MEASURED, 10-18): `chart_1s` p50 4.7 MB, p99 17 MB. `chart_1m` p99 31 MB. ATH floor p99 32 MB. CPU wait on `chart_1s` fell from 13,976 s (10-16) to 3,908 s (10-18). `chart_1m` has a p99 CPU wait of about 0.5 s against a p50 duration of 25-60 ms. INFERRED: contention with the ATH lanes.

## 6. Write side

- `pulse.trades` inserts (MEASURED): about 19,000 a day, about 13 a minute. Rows per day: 65.7 M on 10-18, 51.5 M on 10-19 so far. p50 528 ms, p99 900 ms, max 6.5 s on 10-18. Failures: 15 on 10-16 (all 241, the OOM storm), 0 since. No async inserts are used (MEASURED: `async_insert` is 0 on every insert).
- Ingest gaps in the last 48 h (minutes with zero `trades_insert`): **10-18 17:12 to 17:20Z (9 minutes)** and 10-17 16:32Z (1 minute). During the 9-minute gap, writer 10.224.0.112 stayed the same before and after, so the pod did not restart. Catch-up came at 17:22-17:23Z: 22-24 inserts a minute and 172-227 K rows a minute, against about 50 K normally. MEASURED. The cause is UNKNOWN (an upstream stream stall is INFERRED).
- Candle MV targets: about 19.3 K new parts a day each for `candles_1s`, `candles_usd_1s`, `candles_1m`, `candles_usd_1m` and `candles_q_*`, one per trades insert. Merges keep up: today's partition has 10 parts, yesterday's 4-16. MEASURED.
- Old `candles_1s` and `candles_usd_1s` partitions keep 7-14 active parts each (worst: `candles_usd_1s` 20261013 with 14 parts). `candles_1m` has 366 daily partitions at about 2 parts each, so a lifetime scan touches about 650 parts. MEASURED.
- Repair writes (MEASURED): `candle_repair` inserts 15-16 times a day into each of `candles_1s`, `candles_usd_1s` and `candles_q_1s`. That is 2.3-2.8 M rows per table per day, at 21-25 s p50 per insert. `candles_1m_backfill_null` gets 5-7 inserts a day of 100-150 M rows, about 53 s each.
- 10-19: 7 inserts into `pulse.trades_marks` totalling 123 M rows (33 GB) from one address. These are not candle tables. Noted only.
- Lightweight deletes: see A7. No mutation is pending or failed.

## 7. Errors (system.errors, last 72 h)

Candle-related, MEASURED:
- `TOO_MANY_ROWS_OR_BYTES` (396) x 40 (chart result cap, §5).
- `TIMEOUT_EXCEEDED` (159): mostly ATH lanes.
- `TOO_MANY_SIMULTANEOUS_QUERIES` (202) x 458, last at 10-17 10:39Z.
- `ACCESS_DENIED` (497) x 60: user `wt_api` (wallet tracker, `st-wallet-tracker/src/service/store/ch_queries.rs:476`, CONFIRMED-CODE) has no SELECT grant on `pulse.candles_1m`. Last seen 10-19 01:50Z. INFERRED: the wallet-tracker last-close lookup fails every time.

Not candle tables, noted only:
- `SYNTAX_ERROR` (62) x 5,152 from `holder_book`. The SQL has `FINALSETTINGS`, with no space before `SETTINGS`.
- `terminal_marks` and `ath_seed` raw-trade reads hit the 50 M-row and 2 GiB read caps (158/307) hundreds of times a day.

## 8. Unknowns

- U1: what stalled ingest on 10-18 17:12-17:20Z.
- U2: why `ath_seed` and clean-peak calls rose 60-150 % from 10-16 to 10-18.
- U3: which FE path asks for 1S USD windows over 2,000 s.
