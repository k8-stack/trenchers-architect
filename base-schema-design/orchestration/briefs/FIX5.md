# FIX5: make the integration branch build and pass its tests

The integration branch `feat/base-v3` at `5f61ec2ede6854f11c89bccb43d13a84d9eec178` fails its build or tests on GitHub.
Run: https://github.com/TrenchersAI/solana-terminal/actions/runs/45771956768
The failing part of the log (last 60 KB) is at `/home/anand/TrenchersAI/architect/base-schema-design/orchestration/logs/FIX5.ci-failed.log`. Read it first.

## Goal

Make `feat/base-v3` compile and pass its tests, with the smallest change that is correct.

## What to do

1. Read the failing log. Find every compile error and every failing test.
2. Fix them in your worktree. Do not change what a feature does to make a test pass; fix the
   cause. Do not delete or weaken a test unless it is wrong, and say why in your status file.
3. Run `cargo fmt` on the files you touched.
4. This task is the exception to "do not run CI": push your branch, run
   `scripts/ci/task-ci.sh push base-fix5 origin/Base`, wait with
   `scripts/ci/task-ci.sh status base-fix5` until it completes, and repeat until green.
   Then `scripts/ci/task-ci.sh clean base-fix5`.
4b. Your push to `base/FIX5` also starts the real ClickHouse workflow `hood-fold-clickhouse`
   (it triggers on `base/**`). Wait for its run on your head commit with
   `gh run list --branch base/FIX5 --workflow hood-fold-clickhouse.yml --limit 1` and
   `gh run watch <id> --exit-status`, read its failures, fix, push, repeat until it is green.
   Task CI has no ClickHouse server: a green task CI alone proves nothing about migrations,
   views or inserts.
5. Open the pull request into `feat/base-v3`.

## Acceptance criteria

- Your task CI run is green. Put its URL in `ci_run` and set `ci` to `green`.
- The `hood-fold-clickhouse` run on your head commit is green (both schemas). Put its URL in `summary`.
- Nothing outside the failures was changed.
