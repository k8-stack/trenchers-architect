# <UNIT ID> · <table | query family | writer | control>

**Opened:** YYYY-MM-DD · **Done:** YYYY-MM-DD · **Verdict:** OPEN | IN PROGRESS | DONE | DONE-WITH-LIMIT | BLOCKED
**Evidence folder:** `evidence/<date>-<unit>/`

## 1. What it is
Purpose · who writes it (code path) · who reads it (code path, trigger, frequency) · first decision: keep / redesign / remove / move out of ClickHouse, and why.

## 2. Current state (production, dated)
- DDL or SQL exactly as on prod.
- Storage: rows, bytes, parts, partitions, column sizes, compression ratio (SQL used).
- Workload: calls/day, rows read, bytes read, result rows, p50/p95/p99, kills, lane (SQL used).
- EXPLAIN indexes = 1 for the dominant shape (parts / granules selected vs total).

## 3. Best possible
What must be read for this question (rows, granules) vs what is read today; the ideal physical design or query shape and the arithmetic; alternatives considered and why they lose.

## 4. The change
DDL / code / config, built beside the old object; parity check; swap or flag; the rollback written before applying; hand steps for Anand if the agent cannot run them.

## 5. Measured after (production, dated)
| Measure | Before | After | Source |
|---|---|---|---|

## 6. Verdict
DONE (target met) / DONE-WITH-LIMIT (what stopped us, why, what would remove the limit) / BLOCKED (on what).

## 7. Final document update
Sections of `final-production-clickhouse.md` changed; LEDGER row added.
