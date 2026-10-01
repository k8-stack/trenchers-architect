# ClickHouse Optimization — Ledger

One row per unit. Verdict vocabulary: OPEN · IN PROGRESS · APPLIED-UNMEASURED · DONE · DONE-WITH-LIMIT · BLOCKED.

| Unit | Opened | Done | Verdict | Before → after (headline) | Card |
|---|---|---|---|---|---|
| P1 Backups + restore drill | 2026-10-01 | | IN PROGRESS | Azure done 07:12 UTC (ch-backups, soft delete 14 d, versioning, snapshot); secrets PR #2962 closed unmerged (discussion mode; secrets to be set by hand at execution); rollout + drill = hand steps | `ops/P1-backups.md` |
| P2 log_comment shape ids | 2026-10-01 | | IN PROGRESS | 0 % of reads attributed → 100 %; first agent stopped by the API weekly limit; restarted 2026-10-01 on Opus, continuing the partial edits in worktree `st-wt-p2-shape-ids` (PR to dev, not merged) | `ops/P2-shape-ids.md` (pending) |
| P3 Missing alerts | 2026-10-01 | | IN PROGRESS | 0 of 7 signals alerted → 7 rules; agent still running in worktree `st-wt-p3-alerts` (PR to dev, not merged) | `ops/P3-alerts.md` (pending) |
| P4 Baseline scoreboard | 2026-10-01 | | IN PROGRESS | read-only agent measuring the 18 scoreboard metrics on yesterday's UTC day; per-family rows keyed by hash until P2 ships | `ops/P4-baseline.md` (pending) |
