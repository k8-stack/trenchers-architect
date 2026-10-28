# Build brief: Issue 12 (Linear TRE-7417) candle repair reads

Design: /home/anand/TrenchersAI/architect/clickhouse-optimization/solving/12-candle-repair-reads.md
(read §13 phase 0 and §14 joint design; grep, do not read the whole file at once).
Repo: TrenchersAI/solana-terminal. Code: crates/st-indexer/src/candle_repair.rs (+ candle_repair/tests.rs).
Docs to update in the same PR: docs/architecture/candle-data-model-and-repair.md (and others that describe the repair sources).

## Measured 2026-10-28 (prod, read-only)
- J7 (recount.rs) still writes 219-300 `phantom_finalized` breaks/day into pulse.ingest_breaks, all `open`, ~100 % false
  (20/20 sampled signatures finalized in the flagged slot; issue 3 found the same).
- candle_repair_queue keys with reason phantom_finalized: 650-1,305 token-days per day through 20261027; 33,107 of 42,014 keys ever.
- Repair stage inserts (candles_1s/_q_1s/_usd_1s_repair_stage, each reads the day of pulse.trades) read ~0.2-0.7 TB/day (10-23: 2.27 TB).
- Issue 3 (TRE-6086, closed 10-17) gates every row on chain confirmation before ClickHouse, so phantoms are not stored;
  T7 (skipped-slot check) stays the real phantom detector. So J7's phantom leg is pure noise for candles.

## Hard rules (same as all Trenchers builds)
- Own clone only: git clone --reference /home/anand/TrenchersAI/solana-terminal --dissociate https://github.com/TrenchersAI/solana-terminal.git /home/anand/TrenchersAI/st-wt-i12-<lane>
  Never touch /home/anand/TrenchersAI/solana-terminal except read-only git show/grep. `git config core.hooksPath .githooks` before any push.
- Never run cargo locally. rustfmt --edition 2021 --check <changed .rs> before every push. CI validates; optional scripts/ci/task-ci.sh.
- Low memory (~1 GB free): no heavy local jobs, no long watcher loops. Never wait on CI more than 5 min: push, report run id, stop.
- Production read-only: ClickHouse only via
  kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"
  EXPLAIN ESTIMATE first, <2 GB and <20 M rows per read, bounded by primary key; never bound per-token reads by token birth.
  No kubectl apply/edit/delete/rollout. Do not use the trenchers-ops MCP for ClickHouse. Never read secrets (trenchers-secrets off limits).
- Commits: conventional, author = existing git user, NO Co-Authored-By trailer, no AI attribution, stage specific files.
- PR into dev only, title contains TRE-7417, body: problem, fix, tests, docs, post-deploy check; ends with
  "🤖 Generated with [Claude Code](https://claude.com/claude-code)". Never merge, never push to dev/main, never force-push, never --no-verify, never GREPTILE_SKIP.
- Greptile: pre-push hook must be clean. After PR is up, fix valid findings, reply on the thread. NEVER resolve a thread yourself; never dispatch greptile-gate.yml.
- Check `gh pr view N --json state` before every push; once MERGED, push nothing more (open a follow-up).
- Migrations: check origin/dev and open PRs for the next free number if you need one (the design says none is needed).
- Writing: plain short sentences, no em-dashes, label claims MEASURED / INFERRED / ESTIMATE / UNKNOWN.
- Scope: do not widen. Other defects -> report, do not fix. Do not ask Anand to choose an implementation the code/data answers.
- Unit tests pin every change (with a MUTATION CHECK note, repo style). Match surrounding comment density and idiom.

## Report back (under 300 words)
PR link + head sha, the change, tests, CI run id/status, Greptile score + open threads, post-deploy check, anything open.
