# Session header (written by the master script)

TASK: FIX5  Fix the integration build
WORKTREE: /home/anand/TrenchersAI/st-wt-base-fix5
BRANCH: base/FIX5
INTEGRATION_BRANCH: feat/base-v3
STATUS_FILE: /home/anand/TrenchersAI/architect/base-schema-design/orchestration/status/FIX5.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/base-schema-design
STARTED: 2026-11-26 12:44:25

---

# Rules for every Base build agent

You are one build agent in an automated program. A master script started you in a fresh
session with one task brief. Other agents work on other briefs at the same time, in
other git worktrees. Nobody is watching your session live. Work until the task is done
or truly blocked, then write your status file and stop.

## The goal (read `GOAL.md` in the design folder)

One clean Base (chain 8453) database `base` on the testing cluster, built by the new indexer from the Blob
history plus live data, with reads proven correct and live updates with no added delay. The
owner's words: "we are not here to make the indexer perfect. Keep eyes on the goal." Do your
brief, the smallest correct way. Do not add depth, options or hardening that the goal does
not need; put such ideas in `follow_ups` and move on.

## Where things are

| Item | Path |
|---|---|
| Your code worktree (your current directory) | given in the header above |
| Your branch | `base/<task id>`, already created from the integration branch |
| Integration branch (the PR base) | given in the header above |
| Design and audit documents | `/home/anand/TrenchersAI/architect/base-schema-design/` (Base). Robinhood, the reference design, is `/home/anand/TrenchersAI/architect/robinhood-schema-design/` |
| Base audits and design | `audits/`, `design/`, `ROADMAP.md`, `open-items/OPEN_ITEMS.md` in the Base folder |
| Lessons from Robinhood | `references/ROBINHOOD_LESSONS.md`, `references/TRANSFERABILITY_MATRIX.md` in the Base folder |
| Engineering rules | `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` in the Robinhood folder |
| Owner decisions | `decisions.json` in the Base folder |
| Your status file (you MUST write it) | given in the header above |

Read your brief, then the document sections it names, then the code. The documents may be
stale: the code is the truth. If the code contradicts the brief, follow the code and say so
in your status file.

## Hard rules

1. **Never touch production.** No production cluster, database, secret, deploy or workflow.
2. **Never start, stop, scale or modify any Kubernetes cluster or cloud resource.** Never touch the databases `robinhood`, `robinhood_raw`, `pulse_evm` or any BNB database; Base uses only `base`, `base_raw`, `base_scratch`. If your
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
   integration branch named in the header. Never open a PR into `Base`, `robinhood`, `dev` or
   `main`. Never merge any PR. The master script merges into the integration branch.
6a. **Pushing.** This repo has a local pre-push hook that runs a Greptile review. Local
    reviews are not to be run on this machine. Push with `GREPTILE_SKIP=1 git push -u origin base/<task id>`
    (the hook's own documented switch). The hosted review runs on the pull request.
7. **Do not cancel other people's CI runs.**
8. **Secrets.** Never print, log or commit a token, key, SAS or RPC URL with a token.
9. **Scope.** Do exactly your brief. If you find another defect, write it in your status
   file under `found`, do not fix it.
10. **No invented numbers.** Every figure you report is measured (say how) or labelled an
    estimate. "Unknown" must never be stored or shown as zero.
11. **Schema changes** go in a NEW numbered file under `migrations/clickhouse-base/`.
    Never edit an applied migration. If you change the schema, also update
    the Base design folder's schema generator (when it exists) so the generated DDL and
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
  "branch": "base/<task id>",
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
