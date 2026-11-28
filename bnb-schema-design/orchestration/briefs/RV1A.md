# RV1A: REVIEW-1 fold fixes: graduation quote, Infinity kinds, one trader rule, four.meme quote, emitter cache

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Fix REVIEW-1 findings RV1-01 RV1-06 RV1-07 RV1-08 RV1-10 RV1-14 RV1-15 RV1-19 with the smallest correct change and a test that FAILS without each fix.

## Why

Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.

## Read first

- review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)
- design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them
- DECISIONS.md D9

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- crates/st-indexerd-evm/src/foldv3/fold.rs
- crates/st-indexerd-evm/src/foldv3/quotes.rs
- crates/st-indexerd-evm/src/foldv3/chains/bnb_venues.rs
- crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append only)
- crates/st-indexerd-evm/tests/fixtures/bnb_*.json

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV1-01 RV1-06 RV1-07 RV1-08 RV1-10 RV1-14 RV1-15 RV1-19: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.
2. Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.
3. RV1-01: native BNB and WBNB are the same quote for a token's primary market (price, ATH, volume, candles, trader stats continue after graduation); extend the four.meme lifecycle test to assert the post-graduation swap updates token_state and candles.
4. RV1-07: one trader rule for every venue (DATA_MODEL:78, D-S5): named beneficiary (v2 to, v3 recipient, launchpad buyer) unless a known router, then tx.from.
5. RV1-08: a missing four.meme quote fails the window (transient) or stores the token as pending, never a silent skip.

## Tests to add

- One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs).

## Acceptance criteria

- PR into feat/bnb-v3
- Every finding id listed in acceptance as fixed or disproved with evidence
- ci green

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV1-01 RV1-06 RV1-07 RV1-08 RV1-10 RV1-14 RV1-15 RV1-19

## CI

Crates for the task CI: `st-indexerd-evm`.
