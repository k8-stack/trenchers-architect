# SYNC1: bring `feat/hood-v3` up to date with `dev`

Anand (2026-11-27): "sync feat/hood-v3 with the dev branch so that it keeps up to date".

## Facts (measured by the master)
- `origin/dev` is 2,476 commits ahead of `feat/hood-v3`; `feat/hood-v3` is 841 ahead of `dev`. Merge base f0f28a95ab (2026-11-17).
- A trial `git merge --no-ff origin/dev` into `feat/hood-v3` gives 18 conflicted files, 22 blocks: crates/st-ws/src/manager.rs (4), crates/st-sniper/src/bot_lifecycle.rs (2), crates/st-api/src/main.rs (2), Cargo.toml (2), Cargo.lock (2), and 1 each in scripts/ghcr-prune.sh, scripts/ci/ignored-tests.toml, .github/workflows/ci.yml, docs/architecture/st-ws.md, docs/architecture/st-config.md, crates/st-ws-server/src/main.rs, crates/st-config/src/lib.rs, crates/st-common/src/lib.rs, crates/st-common/Cargo.toml, crates/st-api/tests/integration.rs, crates/st-api/src/routes/mod.rs, crates/st-api/src/router.rs, crates/st-api/src/lib.rs.

## Do
1. Branch `hood/sync-dev` from `origin/feat/hood-v3`, `git merge --no-ff origin/dev` (a MERGE, never a rebase, never force-push; fetch dev with the explicit refspec `+refs/heads/dev:refs/remotes/origin/dev`).
2. Resolve every conflict by understanding both sides: keep everything `dev` added AND everything the hood branch needs (the EVM lane: crates/st-indexerd-evm, st-evm-core, st-evm-exec, st-evm-signing, hood routes and config, migrations/clickhouse-robinhood, scripts/hood, k8s/testing/evm). In shared files (st-api router/main/lib, st-ws manager, st-config, st-common, ci.yml, Cargo.toml) take dev's version and re-apply the hood additions on top. Cargo.lock: take dev's then let cargo update the hood crates' entries (CI builds it; do NOT compile locally). Never drop a dev feature or a test to make it build.
3. Check that no migration file number collides (migrations/ and migrations/clickhouse/: same number on both sides = rename the hood one and say so).
4. Commit the merge, push with GREPTILE_SKIP=1, run task CI on the WHOLE workspace: `scripts/ci/task-ci.sh push hood-sync1 origin/feat/hood-v3` (no --crates, so everything is built) and wait until green; then the real ClickHouse job `hood-fold-clickhouse` must also be green on the same commit (the master's integration build runs it after merge; if you can trigger it on your branch, do). Fix whatever fails, in the merge or in a follow-up commit on the same branch. Clean the scratch branch.
5. Open the PR into `feat/hood-v3` (NOT into dev). Body: the conflict list with how each was resolved.
Never touch `dev`, `main` or `robinhood`.
