# Session header (written by the master script)

TASK: FIX14  Backfill reads v1 + v1-tail
WORKTREE: /home/anand/TrenchersAI/st-wt-hood-fix14
BRANCH: hood/FIX14
INTEGRATION_BRANCH: feat/hood-v3
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/FIX14.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 15:08:59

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

# FIX14: the backfill reads more than one archive prefix, with folders on any boundary

Blob container `hood-backfill` now has two archives:
- `v1/` blocks 0 to 120,626,216 (exclusive), folders `raw/<dataset>/<start10>-<end10>/` on 1,000,000-block boundaries; the last is `0120000000-0120626216`.
- `v1-tail/` blocks 120,626,216 to 122,923,203 (exclusive), folders NOT on million boundaries: `0120626216-0121626216`, `0121626216-0122626216`, `0122626216-0122923203`. Its own `v1-tail/manifest.json`, same schema (meta.from_block, meta.end_block, parts[] with dataset, path, from, to, rows, bytes, sha256). Same columns as v1.

Scripts in `scripts/hood/` (`_common.sh` az() and fetch_manifest, `backfill_parallel.sh`, `backfill_balances.sh`, `backfill_state_inputs.sh`, `backfill_finish.sh`, `gapfill_prepare.sh`, `compare_backfill.sh`) and the Rust backfill job (`ST_EVM_FOLD_FROM/UNTIL`, how it lists Blob parts: grep for `v1/` and `manifest.json` in `crates/st-indexerd-evm/src/foldv3/`) assume one prefix and million-aligned folders.

## Do (branch from `feat/hood-v3`)
1. `HOOD_ARCHIVES` env (default `v1`) = ordered list of prefixes, e.g. `v1 v1-tail`. Build ONE merged folder list from all manifests: each folder = (prefix, folder path, from, to). Refuse on any gap or overlap between archives, and end = last archive's `meta.end_block`.
2. Every script loops over that folder list instead of `seq 0 1000000 ...`. Markers in `checkpoints` (lanes `bf_balances`, `bf_state_inputs`, `bf_registry`, ...) must key on the folder's `from` block (unique), not assume a multiple of 1,000,000. Dedup tokens likewise use `from`.
3. The Rust side: wherever it reads Blob parts or the manifest, accept the same list (env `HOOD_ARCHIVES`) and the parts' `from`/`to`; a job given FROM/UNTIL reads parts overlapping that range from any prefix.
4. `backfill_finish.sh`: the last block is `end_block - 1` of the last archive; read its hash from the folder that holds it.
5. Keep the SAS rules of `_common.sh` exactly (stdin, redacted).
6. Tests: shell unit check of the folder-list builder on the two real manifests (download them read-only with the SAS file `~/.hood-read-sas`, never print it); Rust unit tests for any changed code.
7. cargo fmt; push; task CI `hood-fix14` with crates `st-indexerd-evm` and the ClickHouse job if touched; wait green; clean. PR into `feat/hood-v3`. Doc: update `08-parallel-backfill.md` and `13-gap-fill-plan.md`.

Do not write to the real container, do not touch ClickHouse.
