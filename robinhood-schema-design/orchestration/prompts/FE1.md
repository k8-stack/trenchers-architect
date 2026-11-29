# Session header (written by the master script)

TASK: FE1  Frontend on Vercel against the new ft-1 backend
WORKTREE: /home/anand/TrenchersAI/fe-wt-hood-fe1
BRANCH: hood/FE1
INTEGRATION_BRANCH: hood-v3-fe
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/FE1.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 23:18:18

NOTE FROM THE MASTER SCRIPT: Unblocked by the master: in ft-1 postgres (sts) is 1, st-api is 1 and Ready (t-api-ft-1 /health 200), st-ws-server is Ready (readiness probe moved from /ready to /health because /ready waits for the Solana board snapshot from st-indexerd, which is off in ft-1; annotation hood-test/readiness-was=/ready), t-ws-ft-1 /health 200, /ws accepts connections. Do NOT redo the deploy unless needed: use the preview https://trenchers-ooxj4p7xw-trenchers.vercel.app. Continue step 4 (in-app checks: login, board, token page, live trades with the app's own subscription, pending trader) and step 5. kubectl is still not usable by you: if anything else in ft-1 is needed, report the exact command.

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

# FE1: connect the Robinhood frontend to the new backend on ft-1, deployed on Vercel

## Goal
A Vercel deployment of the frontend (branch `hood-v3-fe` of `TrenchersAI/trenchers_fe`, which contains `ft-1-hood` plus T11b and T11c) that
talks to the NEW Robinhood backend on the testing tenant ft-1, so Anand can open the Robinhood screens in a browser and see the
rebuilt data and live trades. Produce the URL and a short check report.

## What exists (verify each)
- Frontend: `ft-1-hood` is the frontend code for the hood lane; `ft-1` is the branch already deployed on Vercel for the ft-1 tenant.
  `hood-v3-fe` = ft-1-hood + T11b (dollar chart, early buyers, unknown states) + T11c (pending trader, trader_update frame). Deploy THIS.
  Env read in `src/lib/env.ts`, `src/lib/hood-api.ts`, `src/lib/hood-env*`: `VITE_HOOD_API_BASE_URL` (or `VITE_HOOD_API_BASE`), `VITE_HOOD_WS_URL`. Find every variable the hood screens need.
- Backend on ft-1 (testing cluster, `KUBECONFIG=~/.kube/hood-testing`, namespace `ft-1`, you may use `kubectl -n ft-1 ...`):
  - `evm-api` (Ingress `t-hood-ft-1.trenchers.ai`): new reader on database `robinhood` for 13 routes (`ST_EVM_API_DB_V3=robinhood`, `ST_EVM_API_V3_ROUTES=...`). Routes: `docs/architecture/robinhood-v3/10-api-reader.md` on solana-terminal `feat/hood-v3`.
  - `st-ws-server` (Ingress `t-ws-ft-1.trenchers.ai`): forwards Redis channel `robinhood:pulse:events` (live trades from evm-fold). It is Running but NOT Ready (its Postgres `postgres` StatefulSet in ft-1 is at 0), so the Ingress may have no endpoint. Fix that the smallest safe way (scale `postgres` to 1 if that is all it needs, or adjust only what is needed in ft-1) and record what you changed.
  - `st-api` (Ingress `t-api-ft-1.trenchers.ai`) is at 0 replicas. Find out whether the hood screens need it (login, wallet, settings). Bring up only what is needed, in ft-1 only. Login whitelist: see memory note tenant-login-allowlist if relevant.
  - DO NOT touch `evm-fold`, `evm-enrich`, `clickhouse-evm`, `redis`, or databases `robinhood`, `robinhood_raw`, `pulse_evm`. Do not change resource quota or node pools.
- Vercel: token in `~/.vercel.env` (exported as VERCEL_TOKEN for you). Find the Vercel project that serves `ft-1` (`vercel project ls`, `vercel ls`; memory notes vercel-preview-privy-origins and vercel-dev-domain-custom-environment explain previews, Privy allowed origins and custom environments). Deploy `hood-v3-fe` as a PREVIEW (never production) with the hood env set for that preview/branch only. If Privy blocks the preview origin, say exactly which origin must be added (do not change Privy production settings yourself).
- Never print the Vercel token or any secret. Never deploy to production. Never modify `main`, `dev` or the `ft-1` branch itself.

## Do
1. Inventory: env vars, which backend hosts the hood screens call, CORS (does evm-api / ws-server allow the Vercel origin?), current ft-1 Vercel project and its env.
2. Backend reachability from outside: `curl https://t-hood-ft-1.trenchers.ai/robinhood/pulse`, a token route, and a WebSocket connect to `t-ws-ft-1` that receives a `terminal_trade` frame. Fix ft-1 only if needed (st-ws-server readiness, CORS env on evm-api).
3. Deploy the preview from `hood-v3-fe` with the right env. If a code change is needed (env name, CORS, small wiring), make it on a branch off `hood-v3-fe`, open a PR into `hood-v3-fe`, and build with `pnpm build` locally (type check) before deploying.
4. Check in the deployed app (fetch the pages and API calls; a headless browser if available): board loads tokens, a token page shows header, chart, trades, holders, top traders; live trades arrive; a pending trader fills in.
5. Report: preview URL, env set, every ft-1 change made (with how to undo), what works, what does not, with evidence (HTTP codes, a frame sample with no secrets). Status JSON as usual; `pr` may be null if no code change was needed.
