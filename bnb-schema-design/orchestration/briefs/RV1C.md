# RV1C: REVIEW-1 chain-safety fixes: no Robinhood defaults on bnb (Flap portal, Blob archive), eth_chainId check, recursive literal test

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Fix REVIEW-1 findings RV1-03 RV1-04 RV1-05 RV1-13 RV1-17 RV1-18 with the smallest correct change and a test that FAILS without each fix.

## Why

Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.

## Read first

- review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)
- design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them
- DECISIONS.md D9

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- crates/st-indexerd-evm/src/foldv3/buildstate.rs
- crates/st-indexerd-evm/src/foldv3/backfill.rs
- crates/st-indexerd-evm/src/foldv3/run.rs (startup chain check, messages)
- crates/st-indexerd-evm/src/bin/evm_fold.rs
- crates/st-indexerd-evm/src/foldv3/profile.rs (literal test, comments only)
- scripts/hood/backfill_state_inputs.sh

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. For each of RV1-03 RV1-04 RV1-05 RV1-13 RV1-17 RV1-18: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.
2. Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.
3. RV1-04: backfill archive account/container/prefix come from the profile; bnb has NONE configured (D4 parked) and refuses to start a Blob backfill without explicit env.
4. RV1-05: at startup call eth_chainId and refuse when it differs from the profile chain id; never fall back to the shared ST_EVM_HTTP_URL for bnb.
5. RV1-13: the no-Robinhood-literal test walks foldv3 recursively and also checks Robinhood addresses and 4663, not just names.

## Tests to add

- One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs).

## Acceptance criteria

- PR into feat/bnb-v3
- Every finding id listed in acceptance as fixed or disproved with evidence
- ci green

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Findings not in RV1-03 RV1-04 RV1-05 RV1-13 RV1-17 RV1-18

## CI

Crates for the task CI: `st-indexerd-evm`.
