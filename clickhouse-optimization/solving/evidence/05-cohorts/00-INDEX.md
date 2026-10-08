# Evidence index · Issue 5 (launch cohorts and the dev ratio)

Issue file: `../../05-launch-cohorts-and-dev-ratio.md`. Every file below holds the exact SQL / PromQL / command with its raw output, appended with a UTC timestamp. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), pod logs with `kubectl logs`, code with `git show` at the deployed sha `d40111e62`.

Helpers (in this folder):
- `chq.sh <file> < query.sql`: production ClickHouse, `--readonly 1`, appends the query and its output.
- `pq.sh <file> '<promql>' [time]`: production Prometheus on `localhost:${PQ_PORT:-19171}` (start the port-forward first, stop it after).
- `labq.sh`: lab ClickHouse (`clickhouse-lab-0`, user `lab_ro`; the password is read inside the pod, never printed).
- `16-pair.py`, `18-pair2.py`: parse cohort log lines (run with `python3 -I`).

Windows: **full day 2026-10-07 00:00 → 10-08 00:00 UTC** (image `f123c8b45`, no restart that day) and **10-08 11:12 → 18:30 UTC** (image `d40111e62`, after its second boot). Trend: 10-02 → 10-08 (`system.query_log` starts 10-01).

## Cohort arms (parent session)

| File | What it shows |
|---|---|
| `00-scratch-outcomes.txt` | outcome and lane values in `ops.ch_query_shapes_hourly`; query_log retention (from 10-01) |
| `01-shape-daily-trend.txt` | per family per day, from the hourly rollup (10-02..10-08) |
| `02-cost-per-hash-1007.txt` | **the cost table**: per `normalized_query_hash`: calls, GB, rows/call, result rows, zero share, p50/p95/p99, exceptions, killed, parts, partitions (10-07) |
| `03-sample-sql-per-hash.txt` | one sample statement per hash (10-08 12:00 hour) |
| `04-hourly-per-arm-1007-1008.txt` | hourly calls/GB per arm, 10-07 00:00 → 10-08 18:00 (shows the 10-07 09:00 jump and the restarts) |
| `05-daily-trend-per-arm.txt` | daily calls/TB per arm, 10-02 → 10-08 |
| `06-cohorts-table.txt` | engines, sizes and sort keys of the tables involved; `pulse.cohorts` columns |
| `07-bundle-scan-repeat-per-mint.txt` | bundle scans per mint per day (10-07) |
| `08-per-mint-class-1007.txt` | per-mint classes A-F (read-back hit/miss pattern) with scans, GB, birth probes (10-07) |
| `09-classA-repeat-gaps-1007.txt` | gaps between repeated restores of one mint (10-07) |
| `10-prom-cohort-outcomes.txt` | card evictions by reason per day (10-02..10-08); settle read-back outcomes; publish sites; durable writes; balance loads; insider blank guard |
| `11-prom-evictions-hourly.txt` | card evictions per hour 10-06 19:00 → 10-08 18:00 (the 10-07 09:00 emergency storm) |
| `12-per-mint-class-post-restart.txt` | same classes after the 10-08 restart (12:00-18:00), and bundle-scan repeat gaps |
| `13-bundle-scan-mint-age-1007.txt` | age (create row) of the mints bundle-scanned on 10-07 |
| `14-class-x-create-row-1007.txt` | classes split by whether the mint has a `pulse.creates` row |
| `15-no-create-mints-first-day-1007.txt` | first stored trading day (`pulse.mint_daily`) of the mints with no create row |
| `16-logs-restore-vs-rescan-3h.txt` (+ `16-pair.py`) | pod logs: each restore paired with the rescan that followed; bundler and sniper counts before/after |
| `17-cohorts-rule-stamps.txt` | `pulse.cohorts` rows by rule stamp (`anchored`, `sniper_window`); rows written per day |
| `18-logs-rescan-change-by-rule-8h.txt` (+ `18-pair2.py`, raw `18a-raw-cohort-log-lines.txt`) | **how often a rescan changes a stored cohort, by the row's rule stamp** |
| `19-prom-helius-cohort-lanes.txt` | Helius RPC calls by lane, 10-07 |
| `20-indexer-env-cohort.txt` | production st-indexerd env relevant here (names and values of non-secret flags) |
| `21-restored-mints-cross-day.txt` | share of each day's restored mints that were already restored on an earlier day |
| `22-bundle-scan-window-class-1007.txt` | bundle scans whose window was capped at 27,000 slots vs ended at graduation |
| `23-creates-graduations-lookups-1007.txt` | the create-anchor and graduation point reads (cohort part included) |
| `30-code-references.txt` | every code line cited for the cohort arms, at `d40111e62`; diff vs `origin/dev` |
| `31-state-check-1008-1905Z.txt` | review state check: deployed image, PR states (st#3249 open, `CH_ZERO_EXACT` not in prod), U14 answered (leader-only lanes), issue 3's 10-09 decision |

## Dev arms (`dev-*`, fork agent, verified by the parent against `02-…`)

| File | What it shows |
|---|---|
| `dev-00-code-references.txt` | code lines for dev_ratio, dev_tokens, dev_lifetime, registry, write path |
| `dev-01-arms.txt` | cost per arm, 10-07 and 10-08 11:12-18:30 |
| `dev-02-fast-repeat-ask.txt` | fast-lane asks per creator |
| `dev-03-resolvable.txt` | asked creators with / without a create row |
| `dev-04-change-rate.txt` | creates and graduations per day (how often the answer can change) |
| `dev-05-lost.txt` | killed fast-lane queries |
| `dev-06-env.txt` | `DEV_*` env (none set: defaults apply) |
| `dev-07-sweep-creators.txt` | creators per sweep |
| `dev-08-seed-estimate.txt` | EXPLAIN ESTIMATE of a one-shot per-creator seed (not run) |
| `dev-09-schemas.txt` | `pulse.creates`, `pulse.graduations`, `pulse.creator_launch_history` schemas |
| `dev-10-late-creates.txt` | creates and graduations written late (by `ingest_time`) |
| `dev-11-non-birth.txt` | the hourly non-birth list: same 965 rows every read |
| `dev-prom-01-outcomes.txt` | dev-ratio and dev-lifetime Prometheus outcomes |

## Insider, transfers airdrop arm, consumers (`ins-*`, `xfer-*`, `cons-*`, fork agent)

| File | What it shows |
|---|---|
| `ins-00-code-references.txt` | code lines for insider_graph, insider_reconciler, the blank guard, the transfers arm, bot gates, frontend |
| `ins-01-env.txt` | insider env |
| `ins-02-wallet-links-table.txt` | `pulse.wallet_links` schema and size |
| `ins-03-prom-guard-and-links.txt` | guard outcomes (`kept_known_funding` etc.) |
| `ins-04-prom-walks-and-misc.txt` | insider walks and related series |
| `ins-05-insider-reread-per-mint.txt` | hash 34844931963085507 per mint |
| `ins-06-guard-per-wallet.txt` | guard asks per wallet |
| `ins-07-asked-wallets-vs-table.txt` | asked wallets vs stored rows |
| `xfer-01-transfers-partitions.txt` | `pulse.transfers` rows per day partition (coverage) |
| `xfer-02-scan-by-launch-era.txt` | the airdrop scan split by launch era |
| `xfer-03-1006-spike.txt` | the 10-06 23:00 spike (3,861 scans, Bags tokens with no create row) |
| `cons-01-lab-frames.txt` | lab `pulse.signals_frames`: bot frames with an unknown cohort % |

## Sources outside this folder
- `../../../evidence/2026-10-05-step1b/cohorts/`: the 10-05 workload-map evidence (A1 window 10-04 08:00 → 10-05 08:00), reused for the "before" numbers.
- `../../../evidence/2026-10-06-decisions/q12-cohorts-old-tokens/README.txt`, `../../../evidence/2026-10-06-decisions/q13-dev-ratio/README.txt`: Decision 12 and 13 evidence.
- `../04-coverage/`: issue 4 (cohort birth scan, zero rule).
- Pull requests read with `gh pr view` (state on 2026-10-08 ~19:00Z): st#3249 OPEN (dev → main promotion); st#3245, #3248, #3250, #3251, #3253, #3247 MERGED into dev.
