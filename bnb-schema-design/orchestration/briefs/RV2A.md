# RV2A: REVIEW-2 fold fixes: no lost trades on a transient discovery error, error classes, giant set persisted, discovered launch fields, receipts match

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Fix REVIEW-2 findings RV2-01 RV2-02 RV2-04 RV2-08(fold part) RV2-11 RV2-14 with the smallest correct change and a test that FAILS without each fix.

## Why

Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).

## Read first

- review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)
- open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)
- orchestration/COMMON.md rule 12a

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- crates/st-indexerd-evm/src/foldv3/fold.rs
- crates/st-indexerd-evm/src/foldv3/discover.rs
- crates/st-indexerd-evm/src/foldv3/fetch.rs
- crates/st-indexerd-evm/src/http_rpc.rs (error classification only)
- crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)
- .github/workflows/bnb-fold-clickhouse.yml (floors only)

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV2-01 RV2-02 RV2-04 RV2-08(fold part) RV2-11 RV2-14: re-read the cited code; if the finding is wrong, say so with evidence and leave it.
2. Otherwise fix it with a failing-before test that names the finding id.
3. RV2-01: a transient node error during discovery fails the window (it is retried), like four_quote; only a definite answer marks a pool unresolvable or negative.
4. RV2-08 fold part: a discovered token never stores the discovery block/time as its launch; launch fields are unknown (null/flag) for it.

## Tests to add

- One failing-before test per fixed finding.

## Acceptance criteria

- PR into feat/bnb-v3
- bnb-fold-clickhouse green on the PR
- Every finding id in acceptance as fixed or disproved

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV2-01 RV2-02 RV2-04 RV2-08(fold part) RV2-11 RV2-14

## CI

Crates for the task CI: `st-indexerd-evm`.
