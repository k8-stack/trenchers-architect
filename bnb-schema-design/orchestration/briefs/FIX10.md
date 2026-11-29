# FIX10: make the integration branch build and pass its tests

The integration branch `feat/bnb-v3` at `5010e2153e25459cdb65154d2e53f3610ee0398c` fails its build or tests on GitHub.
Run: https://github.com/TrenchersAI/solana-terminal/actions/runs/45883213841
The failing part of the log (last 60 KB) is at `/home/anand/TrenchersAI/architect/bnb-schema-design/orchestration/logs/FIX10.ci-failed.log`. Read it first.

## Goal

Make `feat/bnb-v3` compile and pass its tests, with the smallest change that is correct.

## What to do

1. Read the failing log. Find every compile error and every failing test.
2. Fix them in your worktree. Do not change what a feature does to make a test pass; fix the
   cause. Do not delete or weaken a test unless it is wrong, and say why in your status file.
3. Run `cargo fmt` on the files you touched.
4. This task is the exception to "do not run CI": push your branch, run
   `scripts/ci/task-ci.sh push bnb-fix10 origin/robinhood`, wait with
   `scripts/ci/task-ci.sh status bnb-fix10` until it completes, and repeat until green.
   Then `scripts/ci/task-ci.sh clean bnb-fix10`.
5. Open the pull request into `feat/bnb-v3`.

## Acceptance criteria

- Your task CI run is green. Put its URL in `ci_run` and set `ci` to `green`.
- Nothing outside the failures was changed.
