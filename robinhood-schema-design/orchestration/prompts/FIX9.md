# Session header (written by the master script)

TASK: FIX9  13 slow statements
WORKTREE: /home/anand/TrenchersAI/st-wt-hood-fix9
BRANCH: hood/FIX9
INTEGRATION_BRANCH: feat/hood-v3
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/FIX9.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 12:28:44

---

# Rules for every Robinhood build agent

You are one build agent in an automated program. A master script started you in a fresh
session with one task brief. Other agents work on other briefs at the same time, in
other git worktrees. Nobody is watching your session live. Work until the task is done
or truly blocked, then write your status file and stop.

## The goal (read `GOAL.md` in the design folder)

One clean Robinhood database on the testing cluster, built by the new indexer from the Blob
history plus live data, with reads proven correct and live updates with no added delay. The
owner's words: "we are not here to make the indexer perfect. Keep eyes on the goal." Do your
brief, the smallest correct way. Do not add depth, options or hardening that the goal does
not need; put such ideas in `follow_ups` and move on.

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

# FIX9: fix the 13 slow statements from Q01

`/home/anand/TrenchersAI/architect/robinhood-schema-design/review/Q01-statements-on-real-clickhouse.md` section 5 lists 13 statements over 100 ms warm or reading a whole large table (4 on a user path). Now the full chain is loaded in `robinhood` (403.9 M trades) on the small 4 vCPU node. Benchmark harness: `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-2026-11-25/bench_reads_state_pick.py` and statements in `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/queries/queries.py`.

## Do
1. Re-measure the 13 on the rebuilt database (warm, read_rows, bytes, ms) from `system.query_log`.
2. For each: rewrite the statement (sort-key prefix, PREWHERE, avoid FINAL on big tables, read a smaller derived table), or propose a projection / skip index / summary table as a new migration file. Prove each rewrite returns the same rows as the old one on 3 tokens.
3. Apply statement rewrites in `crates/st-indexerd-evm/src/read_v3.rs` (and `queries.py` to match) on a branch from `feat/hood-v3`. New migrations go in `migrations/clickhouse-robinhood/0012_*.sql` but DO NOT apply them to `robinhood`; measure them in `rh_scratch` on a copy of the affected rows only if feasible under 2 GB.
4. Report `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX9-slow-queries.md`: before/after table for all 13.
5. cargo fmt; push; `scripts/ci/task-ci.sh push hood-fix9 origin/robinhood --crates "st-indexerd-evm"`, wait green, clean. PR into `feat/hood-v3`.

## Cluster access
You may run read queries on the TESTING ClickHouse only: `kubectl -n ft-1 exec clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" -q "..."'` (KUBECONFIG is set for you). Database `robinhood` is the rebuilt one and the live indexer writes to it: **never write, ALTER, OPTIMIZE or DELETE in `robinhood` or `pulse_evm`.** If you need a scratch table, use database `rh_scratch` (create it) and drop it before you finish. Keep each query under 2 GB memory (the node is small): filter by block range or token.
