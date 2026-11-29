# RV2C: REVIEW-2 runtime fixes: stall watch works without a head socket, live snipe flag, enrich refresh bounded, lookup queue bounded

Roadmap phase 9. Repo: st. Depends on: B22.
Decisions this task needs: none.

## Goal

Fix REVIEW-2 findings RV2-03 RV2-09 RV2-12 RV2-13 RV2-15 FAIL-05 with the smallest correct change and a test that FAILS without each fix.

## Why

Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).

## Read first

- review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)
- open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)
- orchestration/COMMON.md rule 12a

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- crates/st-indexerd-evm/src/foldv3/run.rs (stall watch wiring only)
- crates/st-indexerd-evm/src/foldv3/health.rs
- crates/st-indexerd-evm/src/foldv3/live.rs
- crates/st-indexerd-evm/src/foldv3/enrich.rs (refresh query only)
- crates/st-indexerd-evm/src/foldv3/publish.rs (lookup queue only)
- crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)
- .github/workflows/bnb-fold-clickhouse.yml (floors only)

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV2-03 RV2-09 RV2-12 RV2-13 RV2-15 FAIL-05: re-read the cited code; if the finding is wrong, say so with evidence and leave it.
2. Otherwise fix it with a failing-before test that names the finding id.
3. RV2-03: the stall watch takes the head from the fetch path (eth_blockNumber) when no head socket is configured, so a hung loop is seen in the shipped manifest.
4. FAIL-05 (tests/FIRST_RUN_FT1.md test 3): when Redis is unreachable the fold keeps committing but must log a WARN at least once a minute and expose evm_fold_publish_errors_total and evm_fold_redis_up.

## Tests to add

- One failing-before test per fixed finding.

## Acceptance criteria

- PR into feat/bnb-v3
- bnb-fold-clickhouse green on the PR
- Every finding id in acceptance as fixed or disproved

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV2-03 RV2-09 RV2-12 RV2-13 RV2-15 FAIL-05

## CI

Crates for the task CI: `st-indexerd-evm`.
