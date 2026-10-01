# ClickHouse Optimization — Ledger

One row per unit. Verdict vocabulary: OPEN · IN PROGRESS · APPLIED-UNMEASURED · DONE · DONE-WITH-LIMIT · BLOCKED.

| Unit | Opened | Done | Verdict | Before → after (headline) | Card |
|---|---|---|---|---|---|
| P1 Backups + restore drill | 2026-10-01 | | IN PROGRESS | Azure done 07:12 UTC (ch-backups, soft delete 14 d, versioning, snapshot); secrets PR #2962 closed unmerged (discussion mode; secrets to be set by hand at execution); rollout + drill = hand steps | `ops/P1-backups.md` |
| P2 log_comment shape ids | 2026-10-01 | | IN PROGRESS | 0 % of reads attributed → 100 %; first agent stopped by the API weekly limit; restarted 2026-10-01 on Opus, continuing the partial edits in worktree `st-wt-p2-shape-ids` (PR to dev, not merged) | `ops/P2-shape-ids.md` (pending) |
| P3 Missing alerts | 2026-10-01 | | APPLIED-UNMEASURED | 0 of 7 signals alerted → 8 rules + 2 recording rules in `trenchers.clickhouse.optimization`; PR st#2966 → dev (not merged); 4 expected red on day one (parts/partition 330, timeouts, disk busy, parse errors); disk-busy routed to Slack critical, not voice | `ops/P3-alerts.md` |
| P4 Baseline scoreboard | 2026-10-01 | 2026-10-01 | DONE-WITH-LIMIT | 18/18 measured on 09-30: 60.4 TB SELECT/day (25.7 % killed), 2,829 kills, counter family 8.86 M rows/call, disk 58/82 %, 44.5 % rollup refusals; prod writer drops 28 (the 5.70 M was staging); metrics 5-7 keyed by hash/regex until P2 | `ops/P4-baseline.md` |
