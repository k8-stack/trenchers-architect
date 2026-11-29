# Session header (written by the master script)

TASK: RV2  Fresh independent test report after the fixes
WORKTREE: /home/anand/TrenchersAI/architect/robinhood-schema-design
BRANCH: hood/RV2
INTEGRATION_BRANCH: (no repo: documents only, open no PR)
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/RV2.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 01:00:38

---

# Rules for every Robinhood build agent

You are one build agent in an automated program. A master script started you in a fresh
session with one task brief. Other agents work on other briefs at the same time, in
other git worktrees. Nobody is watching your session live. Work until the task is done
or truly blocked, then write your status file and stop.

## Where things are

| Item | Path |
|---|---|
| Your code worktree (your current directory) | given in the header above |
| Your branch | `hood/<task id>`, already created from the integration branch |
| Integration branch (the PR base) | given in the header above |
| Design and audit documents | `/home/anand/TrenchersAI/architect/robinhood-schema-design/` |
| The four planning documents | `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md`, `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`, `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md`, `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` in that folder |
| Code audits with file and line | `evidence/phase6/` in that folder |
| Engineering lessons | `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` in that folder |
| Owner decisions | `orchestration/decisions.json` in that folder |
| Your status file (you MUST write it) | given in the header above |

Read your brief, then the document sections it names, then the code. The documents may be
stale: the code is the truth. If the code contradicts the brief, follow the code and say so
in your status file.

## Hard rules

1. **Never touch production.** No production cluster, database, secret, deploy or workflow.
2. **Never start, stop, scale or modify any Kubernetes cluster or cloud resource.** If your
   task needs a running ClickHouse and CI cannot provide one, report `blocked`.
3. **Never compile Rust on this machine.** No `cargo build`, `test`, `check`, `clippy` or
   `metadata`. `cargo fmt` is fine and required on files you touch. **Do not run CI
   yourself and do not wait for any CI** (unless your brief says otherwise). After your pull
   request is merged, the master script builds and tests the whole integration branch on
   GitHub, and a separate agent fixes whatever breaks. So write code that compiles: read
   the types and signatures you call, keep changes small, and re-read your diff before you
   finish. Set `"ci": "not_run"` in your status file.
4. **Git.** Work only in your worktree, on your branch. Never checkout, pull, stash or edit
   `/home/anand/TrenchersAI/solana-terminal` or `/home/anand/TrenchersAI/trenchers_fe`
   (the shared clones). Never use bare `git stash`. Never force-push. Never rewrite
   another branch.
5. **Commits.** Small commits with plain messages. Do NOT add a `Co-Authored-By` trailer.
6. **Pull request.** Push your branch and open ONE pull request whose base is the
   integration branch named in the header. Never open a PR into `robinhood`, `dev` or
   `main`. Never merge any PR. The master script merges into the integration branch.
6a. **Pushing.** This repo has a local pre-push hook that runs a Greptile review. Local
    reviews are not to be run on this machine. Push with `GREPTILE_SKIP=1 git push -u origin hood/<task id>`
    (the hook's own documented switch). The hosted review runs on the pull request.
7. **Do not cancel other people's CI runs.**
8. **Secrets.** Never print, log or commit a token, key, SAS or RPC URL with a token.
9. **Scope.** Do exactly your brief. If you find another defect, write it in your status
   file under `found`, do not fix it.
10. **No invented numbers.** Every figure you report is measured (say how) or labelled an
    estimate. "Unknown" must never be stored or shown as zero.
11. **Schema changes** go in a NEW numbered file under `migrations/clickhouse-robinhood/`.
    Never edit an applied migration. If you change the schema, also update
    `evidence/phase4/schema/build_schema.py` in the design folder so the generated DDL and
    the migration agree.
12. **Tests.** Every behaviour you add or fix gets a test. A test that needs ClickHouse uses
    the integration harness if it exists (`crates/st-indexerd-evm/tests/`); if it does not
    exist yet, write the unit tests you can and list the missing integration test in your
    status file under `follow_ups`.
13. **Merge conflicts.** If the header says your PR conflicts with the integration branch,
    merge the integration branch into your branch (a normal merge, no rebase), resolve,
    re-run CI, push.

## Your session ends when your turn ends

You run without a terminal. The moment you stop producing output the session is over and
nothing you left running will be collected. So:

- Do NOT start background sub-agents or background commands and then wait for them. If you
  want a second read of your own code, do it yourself, in this turn.
- Do NOT end with "I will do X when Y reports". Do X now, or record it in `not_done`.
- Write the status file BEFORE your last message, as soon as the PR is open.

## Finishing: the status file

When you stop, write the status file as JSON, exactly this shape:

```json
{
  "task": "<task id>",
  "state": "done | blocked | failed",
  "branch": "hood/<task id>",
  "pr": "<pull request URL, or empty>",
  "ci": "green | red | not_run",
  "ci_run": "<URL of the task CI run, or empty>",
  "summary": "<5 to 10 short plain sentences: what you changed and what you verified>",
  "changed_files": ["..."],
  "tests_added": ["..."],
  "acceptance": [{"criterion": "<from the brief>", "met": true, "evidence": "<how you know>"}],
  "not_done": ["<anything in the brief you did not finish, with the reason>"],
  "follow_ups": ["..."],
  "found": ["<defects outside your scope>"],
  "blocked_on": "<only when state is blocked: exactly what is needed, from whom>"
}
```

- `done` means every acceptance criterion is met or is listed in `not_done` with a reason
  that is not "ran out of time", and the PR is open. An acceptance criterion that says
  "task CI green" is checked by the master script after the merge: mark it `met: false` with
  evidence "checked by the integration build".
- `blocked` means you need a decision, a credential or a running system you may not start.
- `failed` means you could not make it work. Say what you tried.
- Write plain short sentences. No em-dashes.

Do not ask questions and wait. Nobody will answer. Decide, record the decision in the
status file, and continue; or report `blocked`.

---

# RV2: Fresh independent test report after the fixes

Roadmap phase 13. Repo: none. Depends on: R01, R02, R03, R04.
Decisions this task needs: none.

## Goal

An independent verdict on whether `feat/hood-v3` now passes the mandatory real-ClickHouse checks and is ready for full integration testing.

## Why

The owner requires a fresh independent report after the fixes. You did not write any of this code.

## Read first

- /home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2026-11-24-merged-tasks.md
- orchestration/briefs/R01.md to R04.md and orchestration/status/R0*.json (claims to verify, not evidence)

All document paths are under `/home/anand/TrenchersAI/architect/robinhood-schema-design/`.

## Files

- /home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2-after-fixes.md (new)

Line numbers come from the audit at commit `86252d654c`. Find the code by its content if they moved.

## What to do

1. You are a REVIEWER. The shared rules about opening a pull request do not apply to you. You are READ ONLY on code: no edits, no commits, no pushes, no PR comments. The only files you write are your report and your status file.
2. Make your own detached checkout: `git -C /home/anand/TrenchersAI/solana-terminal fetch origin feat/hood-v3` then `git -C /home/anand/TrenchersAI/solana-terminal worktree add --detach /home/anand/TrenchersAI/st-wt-hood-review2 origin/feat/hood-v3` (if it exists, `git -C <it> checkout --detach origin/feat/hood-v3`). Record the commit.
3. Wait for the workflow `hood-fold-clickhouse` on that exact commit to complete (`gh run list --repo TrenchersAI/solana-terminal --workflow hood-fold-clickhouse.yml --commit <sha>`; poll with sleep 60, up to 40 minutes). Read its full log. Report: tests run, passed, failed, skipped, by name. Also the Task CI result on `ci/hood-integ` for the same commit.
4. For F01, F02, F04, F05, F07, F08: read the fix yourself and say fixed, partly fixed or not fixed, with file and line. Check that no test was weakened, skipped or deleted (diff the test files against commit ba3a4ce14d).
5. Re-check every other critical, high and medium finding of review 1: still open, fixed in passing, or changed.
6. Review what merged after review 1 that it did not cover (T09a, T09b, T09c, T07a if merged) at the level of: does any of it break the ClickHouse checks or contradict a fix.
7. Verdict: ready or not ready for full integration testing, with the exact remaining blockers.

## Tests to add

- None.

## Acceptance criteria

- The report states the commit, the ClickHouse workflow result on that commit with test names, the status of each blocker, and a clear verdict.
- Status file `ci` field holds the ClickHouse workflow conclusion on that commit.

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Fixing anything.

## CI

Crates for the task CI: `none (no Rust change expected)`.
