# ClickHouse Optimization — Ledger

One row per unit. Verdict vocabulary: OPEN · IN PROGRESS · APPLIED-UNMEASURED · DONE · DONE-WITH-LIMIT · BLOCKED.

| Unit | Opened | Done | Verdict | Before → after (headline) | Card |
|---|---|---|---|---|---|
| P1 Backups + restore drill | 2026-10-01 | | IN PROGRESS | Azure done 07:12 UTC (ch-backups, soft delete 14 d, versioning, snapshot); secrets PR #2962 closed unmerged (discussion mode; secrets to be set by hand at execution); rollout + drill = hand steps | `ops/P1-backups.md` |
| P2 log_comment shape ids | 2026-10-01 | | IN PROGRESS (PAUSED) | 0 % of reads attributed → 100 %; implementation agent stopped 2026-10-01 by the API weekly limit (resets 2026-10-03 08:30 IST); partial edits are in worktree `st-wt-p2-shape-ids` (branch feat/ch-query-shape-ids, 15+ files modified, uncommitted, not compiled); no PR opened; resume from the brief in this row's session notes | `ops/P2-shape-ids.md` (not yet written) |
| P3 Missing alerts | 2026-10-01 | | IN PROGRESS (PAUSED?) | 0 of 7 signals alerted → 7 rules; agent may also be stopped by the API weekly limit; partial edits in worktree `st-wt-p3-alerts` (2 rule files modified + new promtool test file, uncommitted); no PR yet | `ops/P3-alerts.md` (not yet written) |
| P4 Baseline scoreboard | 2026-10-01 | | OPEN | | `00-plan.md` §5 |
