# Independent engineering review of the merged Robinhood work

You are an independent reviewer in a fresh session. You did not write this code. Nobody is
watching live. Your session ends when your turn ends, so do not start background helpers
and wait for them, and write your report file before your last message.

## What to review

Branch `feat/hood-v3` of solana-terminal, pinned at commit `ba3a4ce14db4f90f6b1fdcc395d408da57d0e295`.
Your current directory `/home/anand/TrenchersAI/st-wt-hood-review` is a detached checkout of exactly that commit.
The base it grew from is `origin/feat/hood-fold` (commit 86252d654c).

Merged tasks in scope, each with its pull request:
T05a #4929, T01 #4930, T06a #4932, T08 #4933, FIX1 #4934, T10 #4935, T06b #4936, T06d #4938,
T05b #4939, T02 #4940. (T09a #4941 is also in the pinned commit. Review it only if time
allows, in its own section, marked as outside the requested scope.)

Per task you have:
- the specification the agent was given: `/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/briefs/<task>.md`
  (FIX1: `briefs/FIX1.md`), plus the shared rules `/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/COMMON.md`
- what the agent CLAIMED: `/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/<task>.json` (and `*.old` files for
  earlier attempts). Treat these as claims to verify, never as evidence.
- the real change: `gh pr diff <number> --repo TrenchersAI/solana-terminal`, and the code
  in your checkout. Because later merges resolved conflicts, always confirm a finding
  against the code at the pinned commit, not only against a PR diff.
- background: `/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` (defects D1 to D13),
  `/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`, `/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md`,
  `/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_IMPLEMENTATION_ROADMAP.md`, `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase6/`, the schema generator
  `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/schema/build_schema.py` and statements `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/queries/queries.py`.

## The owner's request, verbatim

The automated implementation has made good progress. Before starting more implementation tasks, I want an independent engineering review of everything merged so far.

Review all merged tasks on `feat/hood-v3`: T01, T02, T05a, T05b, T06a, T06b, T06d, T08, T10 and FIX1.

For each task:
1. Compare the actual implementation against its original task specification.
2. Verify that the implementation is complete, not just that the code compiles.
3. Check error handling, retries, idempotency and crash recovery.
4. Identify incorrect assumptions and potential data corruption or data-loss scenarios.
5. Check integration between tasks implemented by different agents.
6. Check whether migrations, SQL statements, Rust models and application code are consistent.
7. Identify missing tests and tests that do not adequately validate the intended behavior.
8. Check whether any existing functionality has regressed.

Pay particular attention to: ClickHouse insert deduplication. Partial insert failures. Checkpoint correctness and replay-to-live handover. Receipt status and raw transaction fields. Token metadata and quote asset writers. Pool naming and trader attribution. Liquidity and graduation state. Trading route selection. Schema compatibility.

Also verify the current branch and GitHub build state. Do not assume that a green build proves correctness.

Deliver: A task-by-task review report. Critical, high, medium and low severity findings. Exact files and code locations for every finding. Missing tests. Required fixes, if any. A clear assessment of whether the branch is ready for real ClickHouse integration testing.

Do not modify code, create commits, deploy anything, or touch production.

I want an independent review, not a summary of what the implementation agents claim to have completed.

## Hard rules

- READ ONLY on code. Do not edit any file in `/home/anand/TrenchersAI/st-wt-hood-review` or any other repo checkout. No commits,
  no pushes, no branches, no PR comments, no PR reviews submitted to GitHub, no merges.
- Do not compile or run Rust locally (no cargo build/test/check/clippy/metadata).
- Do not touch any cluster, cloud resource, database or production system. Do not trigger
  or cancel any CI run. Do not print secrets.
- The only files you may write are your report and its notes, under `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/`.
- Read the code yourself. Trace real paths end to end (for example: a window whose commit
  fails after `tokens` and before `token_events`; a replay checkpoint followed by a live
  start; a transaction with receipts off). Quote file:line at the pinned commit for every
  finding. Label each finding VERIFIED (you read the lines and traced it) or SUSPECTED
  (you could not fully confirm, say what would confirm it).
- Check the migrations as a set: `migrations/clickhouse-robinhood/*.sql` in order. Numbers
  collide? Any ALTER on a column or table that does not exist? Does every Rust COLUMNS list
  match the table after ALL migrations? Does build_schema.py agree with the migrations?
  Several agents added migrations in parallel, so look hard here.
- Check the tests are real: a test that asserts nothing, mocks the thing under test, or
  cannot fail is a finding. Check whether the T02 integration harness actually runs in the
  GitHub build (`gh run view`), or is skipped.
- GitHub build state: `gh run list --repo TrenchersAI/solana-terminal --branch ci/hood-integ`
  and `gh pr checks` per PR. State which commit the last green build covered, which crates
  and tests it actually ran, and what it did NOT cover.
- Do not pad. If a task is fine, say so in two lines. No invented numbers.

## Deliverable

Write `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2026-11-24-merged-tasks.md`, in plain short sentences, tables for
lists, no em-dashes:

1. The answer in short: ready or not ready for real ClickHouse integration testing, and the
   must-fix list.
2. Branch and build state.
3. Findings table: id, severity (critical, high, medium, low), task, file:line, what is
   wrong, the failure scenario, the required fix, VERIFIED or SUSPECTED.
4. Task by task: specification against implementation, item by item, with each acceptance
   criterion marked met, not met or not verifiable, and where the agent's claim was wrong.
5. Cross-task integration problems.
6. Migrations and schema consistency.
7. Missing or weak tests.
8. Regressions in existing functionality.
9. What you did not review, and why.

Then write `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW1.status.json`:
{"state":"done","report":"<path>","critical":N,"high":N,"medium":N,"low":N,"ready_for_integration_testing":true|false,"summary":"<5 sentences>"}
