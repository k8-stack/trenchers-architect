# RV1B: REVIEW-1 read-side fixes: one custodian list, no legacy pulse_evm reader for bnb, unpriced USD stays unknown

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Fix REVIEW-1 findings RV1-02 RV1-09 RV1-16 with the smallest correct change and a test that FAILS without each fix.

## Why

Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.

## Read first

- review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)
- design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them
- DECISIONS.md D9

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- crates/st-indexerd-evm/src/read_v3.rs
- crates/st-indexerd-evm/src/bin/evm_api.rs
- crates/st-indexerd-evm/src/foldv3/profile.rs (custodian list only)
- migrations/clickhouse-bnb/0003_*.sql (new, only if RV1-16 needs DDL; nothing is applied yet so 0001 may also be edited, say which)
- crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append only)

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV1-02 RV1-09 RV1-16: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.
2. Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.
3. RV1-02: HO1 and the fold use ONE excluded-address list from the profile (all 7+ custodians: four.meme managers, Flap portal, Infinity Vault/managers, v4 PoolManager); test with every one.

## Tests to add

- One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs).

## Acceptance criteria

- PR into feat/bnb-v3
- Every finding id listed in acceptance as fixed or disproved with evidence
- ci green

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV1-02 RV1-09 RV1-16

## CI

Crates for the task CI: `st-indexerd-evm st-api`.
