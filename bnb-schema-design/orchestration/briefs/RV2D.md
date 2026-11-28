# RV2D: REVIEW-2 CI: run the Robinhood fold ClickHouse tests on feat/bnb-v3; answer whether the depeg guard is fed

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Fix REVIEW-2 findings RV2-07 and the review's open question (is the D-S11 depeg guard fed for USDC/FDUSD/USD1/BUSD?) with the smallest correct change and a test that FAILS without each fix.

## Why

Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).

## Read first

- review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)
- open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)
- orchestration/COMMON.md rule 12a

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- .github/workflows/hood-fold-clickhouse.yml (triggers only)
- crates/st-indexerd-evm/src/foldv3/quotes.rs (only if the guard is unfed)
- crates/st-indexerd-evm/src/foldv3/chains/bnb_quotes.rs (only if needed)

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV2-07 and the review's open question (is the D-S11 depeg guard fed for USDC/FDUSD/USD1/BUSD?): re-read the cited code; if the finding is wrong, say so with evidence and leave it.
2. Otherwise fix it with a failing-before test that names the finding id.
3. RV2-07: add feat/bnb-v3 to the hood-fold-clickhouse pull_request and push triggers so shared fold code is gated for Robinhood too; if a Robinhood test then fails, fix the cause (never weaken it).
4. Depeg: show with code references whether any stable other than the anchor gets a measured book price on BNB; if none does, feed it from its deepest stable/WBNB pool and add a test.

## Tests to add

- One failing-before test per fixed finding.

## Acceptance criteria

- PR into feat/bnb-v3
- bnb-fold-clickhouse green on the PR
- Every finding id in acceptance as fixed or disproved

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV2-07 and the review's open question (is the D-S11 depeg guard fed for USDC/FDUSD/USD1/BUSD?)

## CI

Crates for the task CI: `st-indexerd-evm`.
