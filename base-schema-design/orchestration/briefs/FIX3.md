# FIX3: make the integration branch build and pass its tests

The integration branch `feat/base-v3` at `063a5b2d1fda04277f382942fdf68ab1f99f9e6f` fails its build or tests on GitHub.
Run: https://github.com/TrenchersAI/solana-terminal/actions/runs/45658466015
The failing part of the log (last 60 KB) is at `/home/anand/TrenchersAI/architect/base-schema-design/orchestration/logs/FIX3.ci-failed.log`. Read it first.

## Goal

Make `feat/base-v3` compile and pass its tests, with the smallest change that is correct.

## What to do

1. Read the failing log. Find every compile error and every failing test.
2. Fix them in your worktree. Do not change what a feature does to make a test pass; fix the
   cause. Do not delete or weaken a test unless it is wrong, and say why in your status file.
3. Run `cargo fmt` on the files you touched.
4. This task is the exception to "do not run CI": push your branch, run
   `scripts/ci/task-ci.sh push base-fix3 origin/Base`, wait with
   `scripts/ci/task-ci.sh status base-fix3` until it completes, and repeat until green.
   Then `scripts/ci/task-ci.sh clean base-fix3`.
5. Open the pull request into `feat/base-v3`.

## Acceptance criteria

- Your task CI run is green. Put its URL in `ci_run` and set `ci` to `green`.
- Nothing outside the failures was changed.
