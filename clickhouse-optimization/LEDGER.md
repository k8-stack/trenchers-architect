# ClickHouse Optimization — Ledger

One row per unit. Verdict vocabulary: OPEN · IN PROGRESS · APPLIED-UNMEASURED · DONE · DONE-WITH-LIMIT · BLOCKED.

| Unit | Opened | Done | Verdict | Before → after (headline) | Card |
|---|---|---|---|---|---|
| P1 Backups + restore drill | 2026-10-01 | | IN PROGRESS | Azure done 07:12 UTC (ch-backups, soft delete 14 d, versioning, snapshot); secrets PR #2962 closed unmerged (discussion mode; secrets to be set by hand at execution); rollout + drill = hand steps | `ops/P1-backups.md` |
| P2 log_comment shape ids | 2026-10-01 | | IN PROGRESS | 0 % of reads attributed → 100 %; background agent implementing (PR to dev, not merged), card pending | `ops/P2-shape-ids.md` |
| P3 Missing alerts | 2026-10-01 | | IN PROGRESS | 0 of 7 signals alerted → 7 rules; background agent implementing (PR to dev, not merged), card pending; routing decision: warning = channel, disk-busy/backup = page | `ops/P3-alerts.md` |
| P4 Baseline scoreboard | 2026-10-01 | | OPEN | | `00-plan.md` §5 |
