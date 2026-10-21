# Evidence index · Issue 11 (trader analytics reads)

Issue file: `../../11-trader-analytics-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1` and code via `git show` / `gh api` at the deployed sha `a9494336b`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | calls, TB, rows per call, zero share and exceptions per shape per day, 10-14 → 10-20 |
| `02-cost-per-hash-1019.txt` | **the cost table:** per statement over 10-18 + 10-19, with SQL samples and calling address |
| `03-schemas.txt` | `trades`, `trader_pnl_daily`, `wallet_links` engines, keys, sizes, skip indexes |
| `04-repeats.txt` | calls vs distinct statements per hash on 10-19 |
| `05-kol-cadence.txt` | the KOL chunk on 10-19: 2 distinct statements, 144 runs of today's chunk |
| `sample-7046848772306471556.sql`, `sample-11767490714079191069.sql` | full KOL chunk and funders statements |
| `30-code-references.md` | **code map**: top traders (7-day read + lifetime full refresh), funders, KOL sweep and Redis day cache, pro-trader hydrate and classifier; flags, triggers, metrics, the 10-18 traffic rise (written by a sub-agent; KOL and funders claims checked against the measurements, the 20 s refresh claim left open as U2) |

### Phase 0 (2026-10-20 ~11:30Z, read-only; issue file §13)

| File | What it shows |
|---|---|
| `06-phase0-24h-by-image.txt` | the four shapes per statement, 24 h to 10-20 11:30Z, split by image (97913ebbf / ff3b8dc23 / a9494336b from 09:28Z) |
| `07-top-traders-hash-forms.txt` | which top_traders hash is which form (T1 unfloored lifetime, T2 floored lifetime, T3 7-day serve) |
| `08-u2-full-refresh-per-mint-hour.txt` | U2: full refreshes per mint-hour (24 h, and 10-18 T1), top tokens |
| `09-hourly-36h.txt` | hourly GB per statement, 10-19 00:00 → now (restart burst at 09:28Z) |
| `10-prom-u1-retractions.txt` | U1: live_retract_*, phantom audit/repair, confirmed gate outcomes (24 h / 7 d) |
| `11-trades-columns.txt` | `pulse.trades` columns (`ingest_time MATERIALIZED now64(3)`), engines |
| `12-u1-durable-removals.txt` | no DELETE / ALTER / mutation on `pulse.trades` (7 d / 30 d) |
| `13-u1-reinserts-late.txt` | 0 duplicate or changed keys (slot samples, two hot mints); trade insert lanes |
| `14-prom-ingest-freshness.txt` | late rows by producer (gap_heal, catch_up, live) 24 h / 7 d |
| `15-u4-pro-trader-small.txt` | U4: all pro_trader statements (axiom_users inserts) |
| `16-wallet-links-writers.txt` | the only writer of `wallet_links` (persist_insert, one pod) |
| `17-funders-wallet-reuse.txt` | 94.5 % of funder wallet lookups are repeats; 19,545 distinct/day |
| `18-prom-pro-trader.txt` | P1 window admits 36 wallets/7 d; hydrate outcomes |
| `19-win7-serve-prior-read.txt` | 7-day serves by time since the previous read of the token |
| `20-phase3-estimate-inputs.txt` | one full pass per mint-hour cost; 7-day serves duplicated by a lifetime read; insert durations |
| `21-increment-cost-probe.txt` | measured cost of one Top Traders and one KOL increment read |
| `22-axiom-users-wallet-links-parts.txt` | `axiom_users` / `wallet_links` columns and parts |
| `23-rollup-first-schema.txt` | `trader_pnl_daily` + view DDL; rollup partitions/parts |
| `24-rollup-read-probes.txt` | rollup lifetime read cost for 5 hot tokens; rollup vs raw per-trader equality (day 10-19) |
| `25-decimals-mix.txt` | tokens mixing effective decimals, 6 h of 10-20 vs 6 h of 08-20; max decimals |
| `26-rollup-history-coverage.txt` | Top Traders reads for tokens older than the view; raw size before 08-08 |
| `27-funders-relayout-rehearsal.txt` | funders replay on local CH 24.8: 1,000 prod statements, granularity 8192 vs 256 vs one part; identical results |
| `28-step2-rehearsal-and-disk.txt` | projection rehearsal on AggregatingMergeTree (rejected: lightweight DELETE blocked); prod free disk 61 GiB |
| `28-wallet-links-relayout-rehearsal.txt` | builder 1b rehearsal of the re-layout itself (copy, verify, swap) on a prod copy, with replayed reads |
| `28-wallet-links-relayout-drive.py` | builder 1b script that drove that rehearsal |
| `31-step1-live-check.txt` | step 1 live: both PRs in prod and staging, re-layout logs, table granularity, funders read before/after (22x) |
