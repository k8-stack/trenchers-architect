# RV1E: REVIEW-1 leftovers: API eth_chainId check (RV1-05), four.meme cost basis (RV1-15), unpriced USD in BNB candles (RV1-16)

Roadmap phase 9. Repo: st. Depends on: nothing.
Decisions this task needs: none.

## Goal

Close the last three REVIEW-1 findings with failing-before tests.

## Why

review/REVIEW-1.md; RV1C left the API-side chain check (files out of its scope); RV1A did not take RV1-15; RV1B confirmed RV1-16 but did not fix it because the candle SQL is shared with Robinhood.

## Read first

- review/REVIEW-1.md RV1-05 RV1-15 RV1-16
- status/RV1B.json not_done
- status/RV1C.json not_done
- orchestration/COMMON.md rule 12a

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

- crates/st-indexerd-evm/src/bin/evm_api.rs
- crates/st-indexerd-evm/src/http_server.rs (startup check only)
- crates/st-indexerd-evm/src/foldv3/chains/bnb_venues.rs (four.meme gross/fee only)
- migrations/clickhouse-bnb/0004_bnb_candles_priced.sql (new, bnb-only column if needed)
- crates/st-indexerd-evm/src/read_v3.rs (bnb candle reads only)
- crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append)
- .github/workflows/bnb-fold-clickhouse.yml (floors only)

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

## What to do

1. RV1-05: evm-api calls eth_chainId at startup when it has an RPC URL and refuses a mismatch with the profile.
2. RV1-15: make four.meme buy and sell gross/fee consistent with gross = net + fee + tax for both sides (CLAUDE.md raw-integer rule).
3. RV1-16: BNB candles carry a priced-trade count (or equivalent) so a candle whose trades are all unpriced reads USD as unknown, not 0; Robinhood SQL unchanged.
4. Raise the test floors per COMMON 12a.

## Tests to add

- One failing-before test per finding.

## Acceptance criteria

- PR into feat/bnb-v3
- bnb-fold-clickhouse green

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Other findings

## CI

Crates for the task CI: `st-indexerd-evm st-api`.
