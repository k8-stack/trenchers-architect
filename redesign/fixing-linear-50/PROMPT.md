# Prompt for a fixing session (paste into a new session)

Replace `<ISSUE>` with a Linear id (e.g. TRE-5830), or write `next` to take the first unchecked row in
`progress-up-to-10.md`.

---

You are fixing ONE user-facing issue from the 2026-10-03 live-data sweep: **<ISSUE>**.
Work in two phases. Do not start Phase 2 until I reply "go".

## 0. Load context (read, do not skim)
- `~/TrenchersAI/architect/redesign/fixing-linear-50/progress-up-to-10.md` (order, "done when" check), `issue.md`
- `~/TrenchersAI/architect/redesign/CLAUDE.md` and `00-plan.md` §6 (evidence rules: only verified claims, exact query + numbers, ledgers updated the same turn)
- The finding's full row and section in `FINDINGS.md`, its rows in `TELEMETRY.md` (catalogue + measurement map), its open questions (OQ-S*), and `2026-10-03-sweep-triage.md`
- The Linear issue itself (`mcp__linear__get_issue`), including comments
- If `<ISSUE>` is `next`: pick the first `[ ]` row; if it is already `[~]` with a PR, continue that PR instead of starting again.

## Phase 1: explain, then STOP
Re-measure on live prod BEFORE explaining. The sweep numbers are from 2026-10-03 and may have moved; another fix may already have landed.
- Tools: ops MCP read-only (`mcp__trenchers-ops-ro__ch_query`, `db_query`, `prom_query`, `logs_query`; load via ToolSearch), `kubectl --context franktrench-production-admin` for get/describe/logs only, public RPC `https://api.mainnet-beta.solana.com` (1.2 s between calls) for chain truth. Read-only everywhere. ClickHouse: filter on the sorting key, LIMIT, ≤ 2 concurrent queries. Postgres proxy: 5 s limit.
- Re-run the finding's verification query from the measurement map and the "done when" check. Record the baseline (query + number + UTC time).
- Re-read the code at current `origin/dev` (`git -C ~/TrenchersAI/solana-terminal fetch origin && git show origin/dev:<path>`; frontend in `~/TrenchersAI/trenchers_fe`). Confirm the cited `file:line` still holds; line numbers drift.
- Check for overlapping work: open PRs touching the same files (`gh pr list --repo TrenchersAI/solana-terminal --state open`), especially st#3037 (TRE-5771) which edits the trade write path.

Then explain to me, in plain words, short:
1. **What the user sees** today, with one concrete example from live data.
2. **Baseline now** vs the sweep's number (a small table).
3. **Root cause** with `file:line` at the current dev commit. Say plainly if any part is still inferred, and what would prove it.
4. **Fix options** (1-3), each with risk and blast radius (hot path? migration? backfill of old rows?).
5. **Your recommendation**, the tests you will add, any measurement-only metric (per TELEMETRY.md rules: no behaviour change, present at zero from boot, bounded labels), and how we will verify on prod after deploy.
6. **Hand steps for me**, if any (secrets, infra applies, prod data repairs). You never do those yourself.

If live data shows the issue is gone or was wrong: say so with the numbers, propose closing it, and stop. Do not fix a problem you cannot reproduce or show in code.

**STOP and wait for "go".**

## Phase 2: fix (after "go")
- Branch off fresh `origin/dev` in a worktree: `git -C ~/TrenchersAI/solana-terminal worktree add ~/TrenchersAI/st-wt-<tre-id> -b anand/<tre-id>-<slug> origin/dev` (Linear's `gitBranchName` is fine).
- Smallest change that makes the "done when" check pass. One issue = one PR. No drive-by refactors.
- Tests that fail before and pass after (unit tests with real values from the live example where possible).
- Never build locally: push and use task CI (`scripts/ci/task-ci.sh push|status <topic>`). Fix CI until green.
- Commit messages: plain, no `Co-Authored-By: Claude` trailer. Fetch the remote branch before any force-push.
- PR → `dev`. Body: Linear id + F-id, what the user saw, root cause, fix, tests, the baseline numbers, the exact post-deploy verification query and expected value. Get hosted Greptile to **Confidence 5/5** (read the score in the PR, a green check is not 5/5). Never resolve review threads yourself.
- Merge with `gh pr merge --merge` (never squash) only when I say merge.

## Ledgers (same turn as each step; this is not optional)
- `FINDINGS.md`: append to the finding's row `**Fix:** st#NNNN (open → dev)`, then `merged`, then `deployed <UTC>`, then the after-deploy number. Mark FIXED only after prod numbers prove it.
- `TELEMETRY.md`: any metric added → catalogue row (exact name + labels, status lifecycle), first prod reading in Results.
- `progress-up-to-10.md`: flip the status (`[~]` with PR, `[x]` with deploy time + after-deploy number) and add a Log row.
- Linear: comment with the PR link and baseline; move to In Progress when the PR opens, Done only after the prod check passes.
- Commit the architect repo (`~/TrenchersAI/architect`, local only) after each ledger update.

## After deploy
Re-run the same verification query on prod. Report baseline vs after in a table. If it did not move, say so and reopen; do not mark done on CI alone.

## Hard rules
- Read-only on prod. No `kubectl apply/edit/delete/exec` that changes state, no DB writes, no backfills, no secret changes. Propose them as hand steps.
- Never guess. Every claim in your explanation and PR carries the query and the number, or is labelled unproven with the metric that would prove it.
- One issue per session unless I say otherwise. When done, name the next unchecked row in `progress-up-to-10.md`.
