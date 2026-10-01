# ClickHouse Optimization — Ledger

One row per unit. Verdict vocabulary: OPEN · IN PROGRESS · APPLIED-UNMEASURED · DONE · DONE-WITH-LIMIT · BLOCKED.

| Unit | Opened | Done | Verdict | Before → after (headline) | Card |
|---|---|---|---|---|---|
| P1 Backups + restore drill | 2026-10-01 | | IN PROGRESS | Azure done 07:12 UTC (ch-backups, soft delete 14 d, versioning, snapshot); secrets PR #2962 closed unmerged (discussion mode; secrets to be set by hand at execution); rollout + drill = hand steps | `ops/P1-backups.md` |
| P2 log_comment shape ids | 2026-10-01 | | APPLIED-UNMEASURED | 0 % of reads attributed → every st-indexer/st-api statement stamped `shape=<id> lane=<lane>` as a URL option (118 ids in `st_common::ch_shapes`, wiremock-tested; writer label `rows=N` removed, producer lane now `producer=`); PR st#2967 → dev (not merged), task CI green, Greptile pass; the red `kubectl diff` gate is pre-existing repo-vs-cluster drift unrelated to this PR. After merge: hand-apply `clickhouse-workload-rollup.yaml`; update `evidence/scoreboard.sql` writer filters (`lane=live` → `producer=live`) | `ops/P2-shape-ids.md` |
| P3 Missing alerts | 2026-10-01 | | APPLIED-UNMEASURED | 0 of 7 signals alerted → 10 alerts + 2 recording rules in `trenchers.clickhouse.optimization` (adds QueryTimeoutsBurst and MutationsThrottled after review); PR st#2966 → dev (not merged), Greptile 5/5, promtool pass; expected red on deploy: PartsPerPartitionHigh, QueryTimeouts, DiskBusy, InsertParseErrors; DiskBusy routes to slack-infra (no voice page) | `ops/P3-alerts.md` |
| P4 Baseline scoreboard | 2026-10-01 | 2026-10-01 | DONE-WITH-LIMIT | 18/18 measured on 09-30: 60.4 TB SELECT/day (25.7 % killed), 2,829 kills, counter family 8.86 M rows/call, disk 58/82 %, 44.5 % rollup refusals; prod writer drops 28 (the 5.70 M was staging); metrics 5-7 keyed by hash/regex until P2 | `ops/P4-baseline.md` |
| I Inventory | 2026-10-01 | 2026-10-01 | DONE | 77 tables: 32 keep / 26 redesign / 17 remove / 2 move-out | `tables/INVENTORY.md` |
| Q Query catalogue | 2026-10-01 | 2026-10-01 | DONE | 49 families: 9 ROLLUP, 3 FIX-CALLER, 4 BOUND, 10 CACHE, 2 REMOVE, 9 GRANULARITY, 8 KEY, 4 OK; 57.34 TB/day of 60.41 TB (94.9 %) and 1.40 M of 1.50 M calls/day (93.2 %) covered (UTC day 09-30); expected after all verdicts ~5.2 TB/day for these families | `queries/CATALOGUE.md` |
