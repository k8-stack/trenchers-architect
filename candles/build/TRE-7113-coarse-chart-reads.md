# TRE-7113 · Coarse chart reads from 1-minute candles (issue 8)

**Answer.** Long 1m-rung chart reads now name only the days the mint has a 1m candle on (plus yesterday and today), using the existing per-day bound `pulse.candles_1m_day_high` (0178). No new table, no DDL, no flag, no backfill. PR **st#3961** (draft, to `dev`). ESTIMATE at 10-24 traffic: the two 1 h hashes go from **0.392 TB/day to ~0.08 TB/day** (SOL 0.256 -> ~0.05, USD 0.136 -> ~0.03), and to ~0.05 total once the FE floor probe stops sending its USD companion (fe-wt-i8-usd, 2a). No FE change from this lane.

Labels: MEASURED (prod, read-only), CODE (dev `b3eef62e2`), INFERRED, ESTIMATE.

## 1. Cause

| hash | table | 10-24 calls | avg read | rows read / returned | TB/day |
|---|---|---:|---:|---:|---:|
| 4314881246932619730 | `candles_1m` 1 HOUR | 4,075 | 63 MB | 976 K / 35 | 0.256 |
| 14198015302267284060 | `candles_usd_1m` 1 HOUR | 4,014 | 34 MB | 488 K / 27 | 0.136 |
| 1125226038451476187 | `candles_1m` 1 MINUTE | 15,385 | 4 MB | 37 K / 37 | 0.062 |

MEASURED (`evidence-TRE-7113-1h/01-hashes.txt`, `03-shape-1024.txt`, `06-chart1m-by-interval-1024.txt`):
- Callers: the FE history-floor probe (`terminal-history-floor.ts`, `res=60&from=0`, CODE). SOL `from` is clamped to 32 days before `to` (span p10-p90 31.85-32.0 d); USD to the USD floor 10-06 (18 d). `to` = now (p50 0-1 s). 1,358 mints, 3 calls per mint per day; repeats: median gap 10 s, 45 % within 1 min, 62 % within 1 h (`04-repeat-gaps-1024.txt`). Equal SOL and USD counts: the USD read is the probe's `unit=usd` companion.
- Why it costs: both rungs `PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts)`, ~5 parts per day (`05-parts.txt`). Every part of every day in the window costs >= 1 granule (8,192 rows) whether or not the mint traded: 149 parts / 1.09 M rows for a token that traded on one day. Most probed tokens traded on 1-3 days (result 1-35 rows).
- All 1 h+ reads on the 1m rung: 0.395 TB of chart_1m's ~0.51 TB on 10-24.
- Hash 1125226038451476187 is the 1-minute chart's own read (short windows, 0.43 d median span): 0.512 TB on 10-22, 0.062 on 10-24, 0.034 on 10-25 (part day). Not coarse, no longer large; untouched except scroll-back pages that reach 2+ days back, which this PR also prunes.

## 2. Fix (CODE, st#3961)

`crates/st-indexer/src/terminal/candles/day_prune.rs`, called in `fetch_candles_shaped_with_trust` (SOL ladder, M1 rung) and `fetch_usd_candles` (`res >= 60`):
1. If the window starts before yesterday 00:00 UTC: `candle_day_high::complete` (identity + cached completion record), then read `DISTINCT day FROM pulse.candles_1m_day_high WHERE mint = ? AND day in [from, yesterday)` (shape `chart_day_bounds`), then re-read the identity.
2. Plan ranges: listed days, days before `keep_below` (USD: `owned_from`), and the live days; adjacent days merge.
3. Append `AND ((ts >= a AND ts < b) OR ...)` after the window clause. Binds unchanged.
4. Whole-window fallback on any failure; metric `st_indexer_candle_day_prune_total{family,outcome}`.

Rejected:
- Stored `candles_1h` / `candles_usd_1h` rollup: ~60x cheaper per read, but an additive table would need exact hooks in every remover (candle repair swap + its fenced verification, 1m backfill DROP PARTITION, quote backfill, quote scale repair binary with unaligned ranges) and an exact one-time fill against a live MV (sums double-count on overlap). A fingerprint-sealed variant fails because every lightweight DELETE renames every part of the table (10.6 K MutatePart/day). Kept as a follow-up if the residual matters.
- Ring for coarse buckets: 62 % of calls repeat within 1 h, so at best ~60 %, and it overlaps the phase 1 ring PR.
- FE narrowing: the probe's 32-day ask is the product (history-end proof); the only FE waste is its USD companion, already removed by fe-wt-i8-usd ("The floor probe (res=60 from=0) reads SOL only").

## 3. Invariants kept

- Shown bucket = stored bucket: a day is skipped only when it holds no row of the mint. The bound has a row for every row ever inserted into `candles_1m` (0178: view on every insert, completed fill, no TTL, removals only leave empty-day rows). MEASURED: SOL pairs on 10-10/10-20/10-24 0 missing; all 1,724,016 USD pairs 10-04..10-25 0 missing (`09-subset-check.txt`). Deployed SOL and USD 1s views share the byte-identical price formula (`08-1s-views.txt`). Completion record names the live identity (checked on prod).
- Buckets after `complete_to`: yesterday and today are always read; the read is as fresh as before.
- USD stays `candles_usd_1m`; nothing derived from SOL. USD days before `owned_from` never skipped.
- No birth-floor bound: only the stored per-day index decides.

## 4. Before / after and how to measure

| Measure | Before (10-24) | Expected after | How |
|---|---:|---:|---|
| 1m-rung 1 h+ reads, TB/day | 0.395 | ~0.08 (~0.05 with FE 2a) | Q1 |
| SOL 1 h read, MB/call | 63 | ~8-12 incl. day list | Q1 |
| `chart_day_bounds` TB/day | 0 | ~0.02 | Q2 |
| pruned share of 1m-rung reads | n/a | most coarse reads `pruned` | `sum by (family,outcome)(increase(st_indexer_candle_day_prune_total[1d]))` |

Sample (MEASURED on prod, `11-real-read-sample.txt`): 56.6 MiB -> 5.95 + 2.56 MiB. 12 samples: rung rows 11.7 M -> 1.48 M (`10-estimate-sol.txt`).

Q1 (one day after deploy):
```sql
SELECT extract(query, 'toStartOfInterval\\(ts, (INTERVAL \\d+ \\w+)\\)') iv, extract(query, 'FROM (pulse\\.candles_\\w+)') tbl,
  count() calls, round(sum(read_bytes)/1e12,4) tb, round(avg(read_bytes)/1e6,1) mb, countIf(query LIKE '%OR (ts >=%' OR query LIKE '%) AND ((ts >=%') pruned
FROM system.query_log WHERE event_date = '<day>' AND type='QueryFinish' AND log_comment LIKE '%shape=chart_1m%'
GROUP BY iv, tbl ORDER BY tb DESC
```
Q2: same filter with `log_comment LIKE '%shape=chart_day_bounds%'`, `sum(read_bytes)`.

## 5. CI / Greptile

- Scratch CI topic `i8-day-prune` (clean it when done). PR CI: see report.
- Local Greptile (CLI, reviewed against the wrong base, so it also flagged an unrelated 0186 migration on main..dev): one real finding, st-common doc missing; fixed in `c2a0bb33e`.

## 6. Follow-ups

- Optional: stored `candles_1h` with exact remover hooks if the residual (~0.05-0.08 TB/day) is worth it.
- Optional: `candles_1m_day_high` with smaller `index_granularity` (DDL, rewrite) would cut the day list's 2.6 MB/call.
- Overlap: `candles.rs` call sites also touched by the USD ring PR (phase 1).
