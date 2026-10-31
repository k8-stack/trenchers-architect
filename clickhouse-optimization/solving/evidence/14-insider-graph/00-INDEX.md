# Evidence index · Issue 14 (insider graph)

Issue file: `../../14-insider-graph.md`. All reads were read-only (10-21 research; 10-28 phase-1 U1/U3 reads; 10-29 phase-2 reads too): production ClickHouse `clickhouse-0` with `--readonly 1`, Prometheus through a port-forward (filter `namespace="trenchers"`), code via `git show` / `gh api` at the deployed sha `98d9c5dac`. No Helius calls were made.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-prom-series.txt` | Helius and insider metric names |
| `02-prom-1d.txt` | 1 day to 10-21 00:00: Helius credits and calls by lane and method; insider walks, rule wallets, shape events, blank guard |
| `03-prom-totals.txt` | total estimated and billed credits; insider-graph credits per day 10-08 → 10-20; walks per day |
| `04-wallet-links.txt` | `pulse.wallet_links` size and rows per day; the 10-20 writes against what was already stored (53 % known, 28 % identical, 7,853 changed funders) |
| `05-u1-final-share.txt` | **U1 (10-28)**: wallet_links schema/size (3.97 M rows, 343 MiB, 7 parts, G256); per-wallet final proof (1.27 M of 3.86 M wallets have a funding pair = proven final; 2.29 M pre-0096 unprovable; 22 K proven capped); the 10-27 writes vs stored (73,173 rows, 34,621 known, 16,089 already final and ALL identical, 10,095 funder changes); pair rows start 09-25 (0096 + genesis gate shipped together, st#2663) |
| `06-prom-1027.txt` | 1 day to 10-28 00:00: link outcomes (sol_funding 54.0 K, no_sol_received 11.1 K, not_first_funding 7.4 K, truncated 1.0 K), guard, walks 60.2 K, credits by lane (insider_graph 311 K: gSFA 189 K + getTransaction 122 K), daily insider credits 10-21..10-27, 12 pods in 2 days |
| `07-u3-consumers.txt` | U3 proxy: Top Traders funder cells filled 100.5 K / absent 40.7 K, blank guard, rule wallets (both 19.1 K, legacy_only 9.0 K, shape_only 619 K) |
| `08-wt-tags-1027.txt` | 10-27 `wt:` tag bytes (1.413 TB, raw_tx_wallet 1.005 TB) and the insider/funder CH shapes (insider_graph 23,245 queries, 8.67 GiB) |
| `09-lookup-shape-check.txt` | the phase-1 lookup SQL shape run on today's schema (walk_final→0, first_tx_at→funded_at): valid with `stored_*` aliases; 50 wallets = 110 marks / 27 K rows |
| `10-p2-unknown-cells.txt` | **phase 2 (10-29)**: every wallet the Top Traders funder reads asked on 10-28 (query_log), joined to its wallet_links proof: 109,709 filled cell reads, 63,817 (58.2 %, upper bound) become "unknown" (9,473 legacy pre-0096, 54,344 post-0096 without a pair) |
| `11-p2-creator-credits.txt` | **phase 2 (10-29)**: 10-28 lane calls (gSFA 142.7 K, getTransaction 96.8 K, credits = calls), link outcomes, walks; 10-27 creators (17,678; 14,360 proven, 2,327 unproven, 746 certainly capped); ESTIMATE of the 5-page creator walk: +2-28 K credits/day, central ~7 K |
| `12-postdeploy-1030.txt` | **day-1 checks (10-30)**: I14-M01..M10 readings (credits 179.7 K/24 h, proven-wallet drift 0, unknown 24.1 %, guard) |
| `13-postdeploy-1031.txt` | **10-31**: I14-M05 PASS (schema, lookups, CH 6.87 GiB/day) and I14-M11 API PASS (live `/pulse/migrated` + Top Traders: unknown rows carry no funder) |
| `14-p3-estimate.txt` | **phase 3 + follow-ups (10-31)**: 24 h lane calls (gSFA 109.1 K + getTransaction 65.6 K = 174.7 K credits), walks by role/outcome, mint walks by reason/born, TT funder rows; ESTIMATE after A+B ~76 K/day (range ~50-125 K) |
| `HAND-STEPS.md` | phase 1, phase 2, phase 3 (PR A), follow-ups (PR B) and the FE "≥" PR: Anand's merge / promotion / FE follow-up / deploy steps and post-deploy checks |
| `30-code-references.md` | **code map**: sweep trigger, one mint walk, caches and warm-load, the 2-page cap and fee-payer funder, consumers (shape rule vs walk), flags, git log, missing metrics (written by a sub-agent; matches `04-…`) |
