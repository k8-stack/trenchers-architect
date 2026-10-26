# st-botd horizontal scaling: architecture and financial-safety audit

Date 2026-10-26. Audit only, no code changed. All evidence at origin/main **e761296ac** (2026-10-25, prod),
read from a detached worktree `/home/anand/TrenchersAI/st-wt-botd-audit`. The checkout at
`/home/anand/TrenchersAI/solana-terminal` is stale (fe287fe63, 2026-09-01) and was NOT used for any cited line.

Verdict: **NOT SAFE** to scale; six single-replica money defects to fix first. See 09.

| File | Deliverable | Content |
|---|---|---|
| 01-architecture-understanding.md | A | process layout, lifecycle, where each kind of state lives, money path in one paragraph |
| 02-financial-execution-map.md | B | buy/sell trace, persistence, crash-at-every-stage table, writers to financial tables |
| 02b-submission-internals-and-error-classes.md | B | rails, signing, post-submit error classes, orphan handling |
| 03-ownership-and-single-replica-assumptions.md | A/D | boot guards, ledgers, ownership, control, status, events, reconcile, drain, tests |
| 03b-schema-deploy-tests.md | A/D | Postgres schema, k8s/Docker, test inventory, Redis keys |
| 03c-paper-dormancy-funding-config.md | A/C | paper, dormancy, funding watcher, config, wallet, stop/archive, transition table |
| 03d-st-api-side-and-consumers.md | A/C | st-api producers, status reader, outside writers, fund/withdraw/archive, MCP/AI |
| 04-edge-case-matrix.md | C | S1-S16 single-replica, M1-M16 multi-replica, 11 fields each |
| 05-scaling-blockers.md | D | confirmed / architectural / needs-investigation |
| 06-recommended-architecture.md | E | options A-E; recommendation E = fenced Postgres lease + durable buy intent + user_id placement |
| 07-implementation-roadmap.md | F | phases 0-5 with files, invariants, tests, rollout, rollback, completion criteria |
| 08-test-strategy.md | §11 | invariants I-OWN..I-DRAIN, two-engine harness, T1-T18, chaos cases |
| 09-readiness-assessment.md | G | verdict, exact conditions for SAFE, insufficient-evidence list, what not to do |

Evidence convention: `path:line` at e761296ac; **C** confirmed, **H** hypothetical, **U** unknown. BRIEF-CONTEXT.md is
the helper brief, not a deliverable.
