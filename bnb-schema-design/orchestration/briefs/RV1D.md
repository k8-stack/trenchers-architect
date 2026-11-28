# RV1D: REVIEW-1 CI fixes: unit tests gated on feat/bnb-v3, honest test floors

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Fix REVIEW-1 findings RV1-12 with the smallest correct change and a test that FAILS without each fix.

## Why

Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.

## Read first

- review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)
- design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them
- DECISIONS.md D9

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- .github/workflows/ci.yml (branches filter only)
- .github/workflows/bnb-fold-clickhouse.yml (floors)

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV1-12: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.
2. Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.
3. Add feat/bnb-v3 to the PR branch filters of ci.yml so the crate unit tests gate BNB PRs; set MIN_TESTS / MIN_CLICKHOUSE_TESTS to the actual counts on feat/bnb-v3 tip (count them from the source) so a deleted test fails the job.

## Tests to add

- One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs).

## Acceptance criteria

- PR into feat/bnb-v3
- Every finding id listed in acceptance as fixed or disproved with evidence
- ci green

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV1-12

## CI

Crates for the task CI: `none (no Rust change expected)`.
