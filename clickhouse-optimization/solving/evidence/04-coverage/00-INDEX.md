# Evidence index: issue 4, coverage / completeness lookups

Collected 2026-10-07 06:45-07:55 UTC, read-only. Main file: `../../04-coverage-lookups.md`.

- **Production ClickHouse:** `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1`, run by `chq.sh <file> < sql`, which appends the SQL and its output to the file.
- **Production Prometheus:** a port-forward of `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to localhost:19161, filtered to `namespace="trenchers"`, run by `pq.sh <file> '<promql>' [time]`. The port-forward was stopped after use.
- **Code:** `git -C /home/anand/TrenchersAI/solana-terminal show/grep f123c8b45`, which is the deployed st-indexerd and st-api image (rolled out 2026-10-06 18:32:50Z).
- **Frontend:** `trenchers_fe` `origin/main` `530aa5908`.
- **Windows:**
  - Standard window: **2026-10-06 07:00 → 2026-10-07 07:00 UTC**. It ran image af9b3b44b until 18:32, then f123c8b45. The coverage code is identical in both images.
  - Comparison window: the A1 window, 2026-10-04 08:00 → 10-05 08:00, image c26c8d420 (`../../../evidence/2026-10-05-A1/coverage/`).
- **Retention:** `system.query_log` and `ops.ch_query_shapes_hourly` only go back to 2026-10-02, so the "8-day" trend covers 10-02 to 10-07.

| File | What | Source |
|---|---|---|
| 01-cost-per-hash-24h.txt | Cost table per `normalized_query_hash` for coverage_lookup, terminal_completeness and mint_daily_counters: calls, TB, rows/call, p50/95/99, killed, parts, partitions, zero-row share | query_log |
| 02-daily-trend-per-hash.txt | Daily calls / TB / killed per coverage arm, 10-02..10-07 | query_log |
| 03-hourly-per-arm.txt | Hourly calls per arm, 10-04 00:00 → 10-07 07:00. Shows the 10-05 08:00-24:00 unfloored spike and the zero-confirm dropping to 0 | query_log |
| 04-shape-daily-trend-ops-rollup.txt | Shape-level daily trend. The `n_failed` column is invalid | ops.ch_query_shapes_hourly |
| 10-prom-backfill-and-pool.txt | Quote-asset walk outcomes (24 h, 7 d), deep-walk skips, probe backoff, raw-read bounds, client failures, readopted outcomes, zero disagreements | Prometheus |
| 11-prom-zero-shadow-and-rollup-answers.txt | `rollup_shadow_total` by check (7 d / 24 h / 30 d), rollup answers by reason, guard trips, gate open | Prometheus |
| 12-prom-gate-and-coverage-answers-by-hour.txt | Gate open, coverage answers and raw-read bounds at 7 sample hours (10-05 07:00 … 10-07 06:00) | Prometheus |
| 13-mint-daily-mv-metadata-and-ledger.txt | `metadata_modification_time` of `mint_daily_mv` (2026-10-05 08:24:03), the CREATE + MODIFY QUERY statements at the af9b boot, and ledger days 08-01..08-13 | system.tables, query_log, ledger |
| 14-coverage-table-shape.txt | `pulse.coverage`: 2.76 M rows, 167 MiB, 10 parts, `ReplacingMergeTree(updated_at) ORDER BY mint`, no TTL. Trades TTL is move-to-cold only | system.parts/tables |
| 15-coverage-writes-per-day.txt | Coverage rows by `updated_at` day (40-55 k/day), 2.56 M mints | pulse.coverage |
| 16-prom-rooms-status-http.txt | Rooms (avg 1,984 at the 2,000 cap), viewers (avg 11.2), 80,869 rooms created/day, status frames 163 k/day, terminal HTTP routes | Prometheus |
| 17-terminal-completeness-per-mint.txt | 77,076 distinct mints, 3.5 calls each, 38,746 mints never had a row (183 k calls) | query_log |
| 18-creates-shape.txt | creates / mint_daily / trades keys and sizes | system.tables |
| 19-terminal-completeness-vs-creates.txt | Completeness calls split by "row exists" × "created since 09-29": 35,726 born-live mints with no row = 173 k calls, first asked at 0.2 h of age | query_log × pulse.creates |
| 20-cohort-birth-arms-24h.txt | cohort_birth unfloored scan: 2,325 calls, 2.2 TB | query_log |
| 21-cohort-birth-scan-hits.txt | The 40 of 2,292 scanned mints that found rows. Earliest stored slot = the first trade at scan time. 39 have no create row | query_log, creates, mint_daily |
| 22-the-113-cases-10-04.txt | The "113" (114) cases of 10-04: all 114 are first-trade races (earliest stored slot = the buy slot at scan time, first day = scan day) | query_log, mint_daily |
| 23-prom-raw-read-bounds-all.txt | `ch_raw_read_total` by shape and bound, `rollup_answer_total` by read and reason, 24 h and 7 d | Prometheus |
| 24-coverage-writes-hourly.txt | Coverage rows per hour around two boots | pulse.coverage |
| 25-pool-probe-per-pair-24h.txt | Pool probe: 314 pairs / 255 mints, 68 pairs never answered (1.86 TB), top mints (JitoSOL, mSOL, WEN, …) | query_log |
| 26-prom-daily-walk-requested-and-evictions.txt | walk_requested per day (85 → 847 → 58) and card evictions by reason per day (budget ~70 k/day → 0 after 10-05) | Prometheus |
| 27-coverage-rows-pool-probed-mints.txt | Coverage rows of the 255 pool-probed mints: 174 have birth 0, 37 have a provable birth | pulse.coverage |
| 28-unfloored-probe-mints-24h.txt | Unfloored mint probe: 1,308 mints, 1,243 first traded since 10-06, 0 with older history, 1,035 without a create row | query_log, mint_daily, creates |
| 31-issue1-0141-modify-query.txt | Issue 1 migration 0141 re-runs `MODIFY QUERY` on `mint_daily_mv` under guards production already satisfies; branch `zero_floor()` still reads `metadata_modification_time` (D1 re-trigger risk R-0141) | git show origin/feat/counters-exact b99a0bc2f, kubectl get deploy |
| 32-writer-barrier-and-rollup-columns.txt | `WriterEvent::TradeFlush` barrier semantics (FIFO, forces a live flush, named old-partition rows report pending) and the live `pulse.mint_daily` column list (min_slot, max_slot, fp, gfee) | git show f123c8b45, system.columns |
| 33-d1-retrigger-2026-10-08.txt | D1 re-triggered by d40111e62 (10-08 10:13:05 MODIFY QUERY): hourly zero-confirm → 0, unfloored → 297/h; 396,728 exact cards parked uncovered_history, 1,372 ready | query_log, Prometheus |
| 30-code-references.txt | Every code line used, at f123c8b45, plus the frontend lines | git show / grep |

## Not obtained

- **Loki:** the ops MCP rejected its auth header, so the log line "adopted card walks its primary pool" could not be searched (U2).
- **Pool-walk slot occupancy:** no metric exists for it (U2).
