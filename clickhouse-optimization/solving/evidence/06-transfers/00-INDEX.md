# Evidence index · Issue 6 (transfers backfill)

Issue file: `../../06-transfers-backfill.md`. All reads are read-only: production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), and code via `git show` at the deployed sha `a398274d4`. Every file holds the exact SQL or PromQL with its raw output and a UTC timestamp.

Helpers: `chq.sh <file> < sql` (production ClickHouse, readonly); `pq.sh <file> '<promql>' [time]` (production Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-cursor-and-capped.txt` | the durable cursor row (lane, slot, launches done, pages, credits, `done`) and the open capped launches |
| `02-schemas.txt` | engines, partition and sort keys of `pulse.transfers`, `creates`, `mint_daily`, `graduations` and the cursor tables; the `pulse.transfers` partition count (902) |
| `03-daily-per-arm.txt` | **the cost table:** calls, GB, rows, rows per call and results per arm per day, 10-06 → 10-12 |
| `04-sample-landed-sql.txt`, `landed-sample.sql` | the newest landed checks, with cost; one full statement |
| `05-explain-current-vs-bounded.txt` | EXPLAIN ESTIMATE of that statement as it runs vs bounded by `block_time` (1,932 → 8 parts, 30.3 M → 260 K rows) |
| `06-equivalence-run.txt` | **both run for real:** same 562 rows, same hash; 1.50 GiB / 753 ms vs 16 MiB / 14 ms |
| `07-progress-and-eta.txt` | launch positions in the window behind and ahead of the cursor |
| `08-prom-series.txt`, `08-prom.txt` | backfill metrics: durable slot over time, 7-day events (`rewalk` 0), credits, rows and launches per day, pages per hour |
| `09-trade-filter-explain.txt`, `filter-sample.sql` | the trade filter before and after issue 4's `mint_daily` re-layout (7.9 M → 186 K rows per call at 12:23Z on 10-12) |
| `30-code-references.txt` | the lines of `transfers_backfill.rs` cited in the issue file |
| `10-recheck-2026-10-12.txt`, `big-landed.sql` | 12:56Z re-check: cursor, capped, 24 h landed cost (1,312 calls, 2,374 GB), Prometheus events (`rewalk` 0); largest 24 h batch (52 launches) EXPLAIN unbounded vs bounded (U3); U2 sample (0 keys in two partitions) |
| `11-recheck-2026-10-16.txt`, `resume-landed.sql`, `resume-mints.txt`, `next-capped-mints.txt` | 10-16 re-check: image `68b8d6966`; main walk done; capped resume (13,626 open / 819 closed); landed 4.1 TB / 24 h; hourly shape since the resume; parts per cold day (08-25: 502); `prefer_not_to_merge` on `cold`; live batch 81.8 M → 12.9 M rows bounded (24,514 = 24,514, 0 outside); next batch 80.5 M → 0.53 M; Prometheus (`rewalk` 0, `unproven` 200) |
| `12-need-check-2026-10-16.txt` | real cost of the landed check vs the rest of the server, 24 h: CPU-hours, Azure blob bytes and GETs, OS disk reads, per-call latency and memory; ClickHouse pod CPU limit (4) |
| `13-is-check-needed-2026-10-16.txt` | why the check exists: rollouts, the 10-12 OOM kill, `shed_ranges` in-flight markers around it, 14-day shed/drop/rewalk counters |
| `14-whole-flow-2026-10-16.txt` | the whole flow for Plan v2: deploy strategy (1 replica, maxSurge 1, grace 60 s, leader lock), the fix-01 handover drain, the writer's cold-flush timing and its pre-insert dedup reads (~21.9 GB/day) |
| `15-helius-credits-2026-10-17.txt` | Helius credits, 24 h, all lanes (Anand: "anything still consuming Helius credit, related to all 6 issues"): `helius_credits_estimated_total` by lane and method, `helius_rpc_calls_total`, the per-lane credit counters, plan usage (53.3 M of 200 M used, cycle ends 11-14; billed +3.85 M in 24 h vs 7.34 M estimated by our meters) |
| `16-stopped-2026-10-16.txt` | the 10-16 ~18:55Z stop (kill switch): backfill credits 0 over 3 m; reverted at ~19:00Z |
| `17-after-deploy-2026-10-17.txt` | after deploy `f16360f82` (flags on): backfill metrics (receipts, events, credits) and `query_log` per arm per hour 07:00-09:36Z; 0 landed checks since the lane start 09:05:30Z |
| `18-24h-check-2026-10-18.txt` | 24 h check after go-live: `query_log` per hour and per day (before/after 09:05:30Z), receipts, events, capped closes per 2 h, restarts |
| `19-day2-2026-10-19.txt` | day 2 after go-live and after the cleanup deploy `97913ebbf`: daily reads, capped open/done, receipts, events, close rate |
| `20-speed-2026-10-19.txt` | what bounds the pace: credits/h, tx/h, rows/h, old-lane drops, pod memory peaks |
| `21-reads-after-merge-2026-10-19.txt` | daily `read_bytes` 10-15..10-19 by shape for transfers-related reads after all three PRs are live |
| `22-reads-24h-2026-10-20.txt` | last 24 h to 10-20 06:54Z: backfill reads by arm, only at the two pod boots |
