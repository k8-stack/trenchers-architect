# Evidence index · Issue 9 (holder reads)

Issue file: `../../09-holder-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), the deployment env with `kubectl get deploy` (non-secret values only), and code via `git show` at the deployed sha `f16360f82`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-trend.txt` | calls, TB, rows per call and exceptions per holder shape per day, 10-11 → 10-17 |
| `02-cost-per-hash-1016.txt` | **the cost table:** per statement hash on 10-16, with SQL samples |
| `F1-sample.sql` | one full holder-flows statement |
| `03-F1-bound.txt` | the sample token's create time and first day; EXPLAIN of the read as it runs |
| `04-F1-equivalence.txt` | **as it runs vs. creation-time bound:** same 9 rows and hash, 9.37 M → 116 K rows; 0 transfers before the bound |
| `05-flows-mint-age.txt` | token age at call time for F1/F2 on 10-16 (93 % / 91 % under 48 h) |
| `06-meta-repeat.txt` | single-mint meta lookups: calls, tokens, repeats, zero share |
| `07-prom-series.txt`, `08-prom-outcomes.txt` | holder metrics: hydration outcomes (0 hydrated), trust verdicts and divergence, dev filled (0), snapshot hydrates, book sources, breaker |
| `30-code-references.md` | **code map** of every holder read: trigger, guard, consumer, time bound, flags, history, metrics; trust-pass and hydration status (written by a sub-agent; flags re-checked in the deployment spec) |

**2026-10-18 re-check (issue file §13):**

| File | What it shows |
|---|---|
| `40-recheck-1017.txt` | per statement, full day 10-17, and holder totals 10-16 → 10-18 |
| `41-prom-recheck-1018.txt` | counters 24 h to 10-18 00:00Z (0 hydrated, 0 dev filled), downgrades (no reason label), rollup floor answers, hydrations across today's deploys |
| `42-u2-self-downgrade.txt` | U2: meta row each hydration read saw (72/79 the downgrade shape, median 59 h old) and the code summary of the two `clear_holder_complete` callers |
| `43-u1-floors.txt` | U1: per-token earliest transfer vs create row and rollup floor (135 tokens of 10-17): create alone 2 violations, lower of both 0; floor lookup costs |
| `44-calls-per-mint-1017.tsv` | F1/F2 calls and bytes per token on 10-17 (input to the phase 1 estimate) |
| `45-u4-consumers.txt` | U4: alerts, rules, dashboards, code that read the trust counters |

**2026-10-20 ideal-fix evidence (issue file §14):**

| File | What it shows |
|---|---|
| `46-transfers-layout.txt` | `pulse.transfers` layout: 2,985 parts / 911 day partitions / 47.96 GiB; 2,841 parts on blob where `prefer_not_to_merge = 1`; hot disk 66 GiB free of 504; size per month (2026-08 = 33 GiB, 1,318 parts); every reader of the table on 10-19 (F1 1,746 GB, F2 533 GB) |

**2026-10-21 feature review evidence (`tables/transfers-rebuild-plan.md`):**

| File | What it shows |
|---|---|
| `47-ch-features-prod.txt` | version 24.8.14.39, DDL, disks and policies, changed settings, per-column sizes, every reader by shape with SelectedParts/Marks, insert pattern (part_log), part size buckets, 7-day trend, caches, month sizes, other tables with many parts |
| `48-cohort-rederive-live.txt` | the issue 5 sweep: 99,462 lookups, one per token, 91 % empty, day by day to 2026-08-03 |
| `49-transfers-code-map.md` | every reader and writer of the table at 98d9c5dac, day-partition and type dependencies |
| `50-ch-features-storage.md` | storage-layer feature catalogue (versions, verdicts, URLs) |
| `51-ch-features-query.md` | query, ingest, workload and upgrade feature catalogue (versions, verdicts, URLs) |
| `52-recheck-1025.txt` | 10-25: hot disk 170 GiB free; 3,676 parts; readers 10-23..25 (rederive fixed, holder 10.3-10.6 M rows/call, cohort_backfill 11.6 M rows/call on 10-25) |
