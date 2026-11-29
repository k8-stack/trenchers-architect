# Session header (written by the master script)

TASK: TR1  Triage every open item; update the roadmap; nothing may be lost
WORKTREE: /home/anand/TrenchersAI/architect/robinhood-schema-design
BRANCH: hood/TR1
INTEGRATION_BRANCH: (no repo: documents only, open no PR)
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/TR1.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 01:12:48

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

# TR1: Triage every open item; update the roadmap; nothing may be lost

Roadmap phase 13. Repo: none. Depends on: nothing.
Decisions this task needs: none.

## Goal

Review every open item reported by any agent or review, categorise each one, remove duplicates without losing references, and bring the roadmap up to date with every task and decision.

## Why

Owner, 2026-11-25: 'no task, bug, decision or follow-up should get lost between agents or development phases.' About 290 items sit in separate status files and two review reports. Nobody has triaged them.

## Read first

- /home/anand/TrenchersAI/architect/robinhood-schema-design/PROGRESS.md (the collected open items; regenerated every 2 minutes, so read the source files too)
- /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/*.json and *.old (every agent's not_done, follow_ups, found)
- /home/anand/TrenchersAI/architect/robinhood-schema-design/review/*.md (review 1 with its 37 findings, the pool-naming report, any report that exists when you start: Q01, S01, RV2, T06e)
- /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/decisions.json
- /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/plan.json and briefs/
- /home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_IMPLEMENTATION_ROADMAP.md, ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md (defects D1 to D13), ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 5, CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md section 20

All document paths are under `/home/anand/TrenchersAI/architect/robinhood-schema-design/`.

## Files

- /home/anand/TrenchersAI/architect/robinhood-schema-design/review/TRIAGE-open-items.md (new)
- /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/triage.json (new, machine readable)
- /home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_IMPLEMENTATION_ROADMAP.md (update)
- /home/anand/TrenchersAI/architect/robinhood-schema-design/README.md (index only)

Line numbers come from the audit at commit `86252d654c`. Find the code by its content if they moved.

## What to do

1. DO NOT MODIFY APPLICATION CODE. No branch, no commit, no pull request, no cluster. You write only the four files listed. Read code only to check whether an item is already fixed: `git -C /home/anand/TrenchersAI/solana-terminal fetch origin feat/hood-v3` then `git -C ... show origin/feat/hood-v3:<path>` and `git -C ... grep -n <pattern> origin/feat/hood-v3 -- <path>`. Record the commit you checked against.
2. Collect EVERY open item from: each status file (current and .old) fields not_done, follow_ups, found, blocked_on; every finding of every review report; the audit's D1 to D13 and its gap lists; the migration matrix section 5; the roadmap's 'missing work' and risks; the playbook's section 20.1. Count them and state the count per source. Nothing may be dropped silently: the totals must reconcile at the end (items in = items in the four categories + duplicates merged).
3. Merge duplicates into one entry that keeps ALL source references (task id, file, finding id).
4. Put each merged entry in exactly one category: 1 ALREADY FIXED (cite the commit or pull request and the file and line that prove it; if you cannot prove it, it is not fixed); 2 REQUIRES A NEW TASK (give a title, the files, what done means, what it depends on, and a severity: blocker for integration testing, before production, or later); 3 REQUIRES THE OWNER'S DECISION (state the question in one sentence, the options, and your recommendation); 4 ACCEPTED AS IS (with the reason, and what would change that).
5. Group the 'requires a new task' entries into a small number of sensible tasks (not one task per item), each sized for one agent session, with dependencies on existing task ids.
6. Write `orchestration/triage.json`: {"checked_commit": ..., "counts": {...}, "items": [{"id": "TI-001", "category": 1|2|3|4, "title": ..., "severity": ..., "refs": [...], "evidence_or_reason": ..., "proposed_task": "N-xx" or ""}], "proposed_tasks": [{"id": "N-01", "title": ..., "repo": "st|fe|none", "deps": [...], "gates": [...], "files": [...], "do": [...], "done": [...], "severity": ...}], "decisions_needed": [{"id": "DN-01", "question": ..., "options": [...], "recommendation": ..., "blocks": [...]}]}.
7. Write `review/TRIAGE-open-items.md` for a person: the counts, the four tables, the proposed tasks in order, the decisions needed, and the reconciliation of totals. Plain short sentences, tables, no em-dashes.
8. Update `ROBINHOOD_IMPLEMENTATION_ROADMAP.md`: do not delete its history. Add a dated section 'State and changes since 2026-11-24' with: every task that exists now (the original 23, FIX1, R01 to R05, RV2, Q01, S01, TR1) and its state from `orchestration/state.json`; every decision made (D1, D2, D3, D8, the test database plan) and every decision still open; the corrections to the original plan (thirteen phases not twelve; live push from the head; daily export of 1,000,000-block folders; public RPC in testing; the ClickHouse job as part of green); your proposed new tasks; future dependencies in order up to production. Mark anything in the older text that is now wrong with a short dated note beside it.
9. Say what you could not verify.

## Tests to add

- None.

## Acceptance criteria

- Every collected item is in exactly one category or merged into one; the totals reconcile and are shown.
- Every 'already fixed' entry cites proof.
- triage.json is valid JSON in the stated shape.
- The roadmap has the dated section with every task, decision and future dependency.
- No application code, branch or cluster was touched.

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

- Fixing anything. Creating the new tasks' briefs (the master does that from triage.json).

## CI

Crates for the task CI: `none (no Rust change expected)`.
