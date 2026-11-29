# Session header (written by the master script)

TASK: FIX6  Docs and test manifest up to date
WORKTREE: /home/anand/TrenchersAI/st-wt-hood-fix6
BRANCH: hood/FIX6
INTEGRATION_BRANCH: feat/hood-v3
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/FIX6.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 12:17:53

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

# FIX6: bring the Robinhood v3 docs and the test manifest up to date with the 2026-11-25 run

Docs and YAML only. No Rust changes.

## Facts to write in (all measured on ft-1, 2026-11-25; source files are under
`/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-2026-11-25/`, read `RESULTS.md` first)

1. `docs/architecture/robinhood-v3/11-live-path.md`: the status line at the top says "never run". Replace it with what was
   measured: live path ran 50 minutes on ft-1 (image 0703426fc9c2) with Redis; socket to queue mean 0.04 ms, socket to Redis
   ack mean 0.26 ms (2,319 frames); 5,176 frames published, 0 dropped, 0 reconnects in the first 10 minutes; trader lookups
   501 ok / 60 not found / 0 failed. Then QuickNode's daily request limit stopped it. Still NOT measured: percentiles over an
   hour, chain-to-client latency against an independent observer (a second QuickNode subscription exhausts the plan), frames vs
   committed rows, socket-drop and Redis-outage recovery, 6 h / 24 h reliability. Keep "the feature is not complete" true.
   Add a "QuickNode limits seen" note: 15 requests/s, batches count per call, HTTP 413 on a 20-block all-logs eth_getLogs,
   a daily request cap.
2. `docs/architecture/robinhood-v3/10-api-reader.md`: replace "no statement of this reader has run against a server" with the
   route run: all 13 routes switched to database `robinhood`, 6 tokens x 12 routes + pulse + search all 200, except candles 503
   until `token_meta` has decimals, and funding 502 from the external Alchemy limit (same on the old schema). ClickHouse read
   times on a 4 vCPU node: 4 to 30 ms, busiest token TT1 108 ms, K5 298 ms (`bench_reads_rebuilt_small_node.tsv`). Comparison
   with pulse_evm (`compare_pulse_evm.txt`): all 8,292,024 keys present, side and token amounts equal, Pons quote = old + fee + tax.
3. `docs/architecture/robinhood-v3/05-ft1-test-results.md`: add a section "Rebuild from Blob on the corrected code (2026-11-25)"
   with the timings and checks from RESULTS.md sections 2, 3, 4 and 5 (tables, short).
4. `k8s/testing/evm/evm-lane.yaml`, evm-fold Deployment: add `ST_EVM_RPC_MAX_RPS: "5"` and `ST_EVM_FOLD_RPC_BATCH: "10"` with a
   comment (public RPC throttles; QuickNode HTTP refuses 20-block all-log windows with 413, so HTTP stays on the public RPC
   and QuickNode is the socket only). Make sure the liveness probe is `/livez` (a `/healthz` probe restarted the fold every few
   minutes while it was behind the head). Add `ST_EVM_FOLD_RAW_ALL_LOGS: "1"` (decision D2).
5. Same file, evm-enrich: the image-store env (`ST_IMAGE_STORE_PUT_BASE`, `ST_IMAGE_STORE_SAS`) points at the production image
   store. In this test manifest leave both out, with a comment saying why, so a test deploy cannot write to production storage.
6. Same file, redis StatefulSet and st-ws-server: add a comment that on ft-1 they were run on the `ft-1-evm` node for the live
   test. Do not change their node selectors.

## Done when
- One PR into `feat/hood-v3`, docs and YAML only. YAML still parses (`python3 -c "import yaml,sys;list(yaml.safe_load_all(open(sys.argv[1])))" k8s/testing/evm/evm-lane.yaml`).
- No secrets, no URLs with keys. Do not run CI (docs-only). Writing style: short plain sentences, tables, no em dashes, measured vs estimate labelled.
