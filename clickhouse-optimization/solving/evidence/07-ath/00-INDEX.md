# Evidence index · Issue 7 (ATH lookups)

Issue file: `../../07-ath-lookups.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), and code via `git show` at the deployed sha `ebd949373`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | calls, TB, rows per call and exceptions per day for `ath_candle_floor` and `ath_seed`, 10-10 → 10-16 |
| `02-cost-per-hash-1015.txt` | **the cost table:** per statement hash on 10-15, with a sample of each SQL |
| `03-repeat-per-mint-1015.txt` | distinct tokens and reads per token for each hash; tokens per call |
| `04-schemas.txt` | engines, partition and sort keys, partition counts, skip indexes for `candles_1m`, `candles_1s`, `mint_price_summary`, `trades`, `mint_daily` |
| `05-A-sample-birth.txt` | first trading day of the tokens in one A batch, and that batch's cost |
| `06-A-equivalence.txt` | **A as it runs vs. day-bounded:** EXPLAIN and real runs; same 7 rows and hash, 12.6 M → 591 K rows |
| `07-B-seed-window.txt` | the `block_time` window B scans, against a token's first trading day; the newest B reads with their cost |
| `08-B-cross-day-repeat.txt` | tokens seeded on 1-4 different days (10-12 → 10-15); hash history of B |
| `09-prom-series.txt`, `10-prom-outcomes.txt` | ATH metrics: one-day outcome counters and the daily trend of read failures and seed outcomes |
| `A-sample.sql`, `B-sample.sql`, `C-sample.sql` | one full statement of each family |
| `30-code-references.md` | **code map** of every caller, its trigger, guard, use, flags, history 10-05 → 10-16, metrics, and the coverage/bot handling (written by a sub-agent from `git show ebd949373`; the requeue claim was re-checked by hand) |

**Phase 0 and U1-U6, 2026-10-16 ~18:30-19:00Z** (issue file §13):

| File | What it shows |
|---|---|
| `11-phase0-ebd949373.txt` | cost per statement: `ebd949373` 2 h vs the 22 h before; hourly A/B/C 10-14 12:00 → 10-16 18:00; first-day mix of tokens B finished on 10-16 (U2) |
| `12-phase0-prom.txt` | outcome counters (24 h, 2 h, 10-05), pod starts and container restarts since 10-09, prod env flags, exec-fee and rebuild counters (U2) |
| `13-u4-failures.txt` | exceptions per statement and code, 24 h: C batch = 10 s timeouts on ~81-token batches; A = 112 timeouts at 5 s |
| `14-u1-candle-writers.txt` | every MV feeding candles / summary / `mint_daily`; `creates` and `token_card` columns |
| `15-u1-bound-safety.txt` | **U1:** 7 probes (~399 k token-days): `creates` and anchored `created_at` violated, `mint_daily` first day 0 violations; pool-native examples; `mint_daily` TTL and backfill ledger |
| `16-1a-bounded-equivalence.txt` | **1a proof with the `mint_daily` bound:** A and C, current vs bounded, same hashes; OR vs UNION ALL cost; bound lookup cost |
| `17-u3-a-token-age.txt` | A token-read ages and bounded cost share (5.8 %); the no-`mint_daily` tokens are untraded creates |
| `18-u5-c-token-age.txt` | C token-read ages (mostly 31+ days) and bounded cost share (47-65 %) |
| `19-u6-phase2.txt` | `mint_daily` and summary columns; B repeats of finished reads over 4.8 days (39.7 %, ~2.0 TB/day) |

Raw intermediate token lists stayed in the session scratchpad (not needed to re-run: each file holds its query).
| `20-daily-rollup-option.txt` | **§14:** daily tables in ClickHouse; `candles_1s_mv` and `mint_daily_gfee_mv` full SQL; per-day candle high vs raw-trades max with B's expression (6/6 equal); column sizes for the one-time fill; cells before the candle TTL (1,981) |
| `22-c-prune-property.txt` | §17: per (token, day) candle max vs column-rule max, six days, 89 token-days: 86 equal, 2 below, 1 above (stale dust-rule candle) |

**Full 24 h phase 0, U1 re-check, 1a on real batches, 2026-10-17 ~10:30-10:55Z** (issue file §18):

| File | What it shows |
|---|---|
| `23-phase0-full24h-1017.txt` | cost per statement 10-16 10:00Z → 10-17 10:00Z; split by image window; hourly; exceptions per code |
| `24-phase0-prom-1017.txt` | outcome counters 24 h; every st-indexerd pod start since 10-09 and container restarts |
| `25-u1-recheck-1016.txt` | U1 on 10-16 and 09-01, one source per probe: mint_daily / summary 0; creates 7; anchored card 9 |
| `26-b-horizon.txt` | view metadata times; the boot DDL replay at 09:05Z; trade inserts inside each boot's replay since 10-12 (2 of 14) |
| `27-1a-index-estimate.txt` | 1a on real A / C batches by index estimate, calibrated by real reads on one 90-token A batch (hashes equal) |
| `est1a.py`, `est1a24.py`, `real1a.py`, `real1a2.py` | the scripts behind 27 (run with `python3 -I`) |
