You are one of ~13 parallel sessions. Each session owns exactly FIVE Linear issues from the realtime/data-path redesign
findings and nothing else. This is batch 01. You run the five in parallel, one background agent per issue, and you
are the orchestrator: you read, you decide, you keep Linear and the ledgers true. You do not invent fixes the evidence
does not support.

## Your five issues (and only these five)

| # | Finding | Linear | Sev | Metric (live) | CH program | Status |
|---|---|---|---|---|---|---|
| 1 | F-099 pump.fun/PumpSwap trades lost on log-truncated txs (~70k-164k/day) | TRE-5372 | S2 | T46 `st_indexer_log_truncated_events_total{venue,channel}`, `st_indexer_log_truncated_lossy_txs_total` | issue 2 X9: st#3155 `emit_cpi` recovery live since 10-09 (cutover slot 454906857); `TRUNCATION_REFILL=0` permanent (Anand 10-16) | [ ] |
| 2 | F-001 ~370 phantom trades/day stored from skipped slots | TRE-5274 | S1 | T7 `st_indexer_phantom_skipped_slot_rows_total` | issue 3 (TRE-6086): confirmation gate on every table live since 10-08; T7 0 rows after the gate (I3-M10) | [ ] |
| 3 | F-194 `/internal/ai/market/guardrails` 503 on every probe: `ST_AI_CH_RO_PASSWORD` unset on prod st-api | TRE-5819 | S2 | existing `http_requests_total{path="/internal/ai/market/guardrails",status="503"}` | none (secret = hand step for Anand) | [ ] |
| 4 | F-182 ClickHouse local disk fills in ~40-50 days; only alert at 15 % free | TRE-5796 | S3 | existing `kubelet_volume_stats_available_bytes{pvc="clickhouse-data-clickhouse-0"}` (predict_linear) | CH program: prod `default` disk 56.6 GiB free on 10-21 (was 176.6 on 10-12), issue 11 blocked on it; TRE-7075 OOM done | [ ] |
| 5 | F-061 silent-but-open LaserStream never resubscribed (stream B still alert-only) | TRE-5334 | S2 | T19 (`HeliusStreamASilent`/`BSilent` alerts), `helius_stream_bytes_total{stream}` | none | [ ] |

Everything about each issue already exists. Read it, do not re-derive it:

- **Linear is the source of truth and the first thing you read**, including every comment. Nothing happens on an issue
  before its Linear page has been read in full.
- `~/TrenchersAI/architect/redesign/FINDINGS.md`: the finding's Summary row AND its full section (search `### F-NNN`),
  the "Prod re-verification 2026-10-03" verdict row, and its "Linear tracking" row. Re-read "Next free ID" before writing.
- `~/TrenchersAI/architect/redesign/TELEMETRY.md`: the metric's catalogue row (exact series name, labels, status, how to
  read it) and the finding's row in "Finding → measurement map".
- `~/TrenchersAI/architect/redesign/2026-10-03-sweep-triage.md` and `fixing-linear-50/issue.md` for the sweep issues
  (F-176 and up): what the user sees, breadth, the one-line fix idea.
- `~/TrenchersAI/architect/redesign/CLAUDE.md` and `00-plan.md` §6: the ledger rules. They bind you.
- `~/TrenchersAI/architect/redesign/fixing-linear-50/PROMPT.md`: the original single-issue brief. Its access rules,
  read-only rules and PR rules apply unchanged.
- `~/TrenchersAI/architect/clickhouse-optimization/CONTEXT.md` §5 and the issue file named in your table's "CH program"
  column: the ClickHouse redesign shipped 14 fixes to the same code in the last two weeks. **Read it before you touch
  anything** (caveat 1 below).

## Claim protocol: how every session knows who is on what

All sessions share this laptop, this architect repo, the solana-terminal remote and Linear. Those four are the locks.
A session that skips a claim step is working blind and will collide with someone.

**Before anything else, for each of your five, in this order:**

1. **Read the Linear issue and its comments.** If the newest comment is a claim by another session
   (`claimed by session <id>, batch NN, <UTC>`) or the issue is `In Progress` / `In Review` with a PR you did not open,
   or Sahil has a PR or recent work comment on it: **it is not yours any more.** Write one comment ("batch NN saw this
   claimed by …, standing down") and skip it. Never take an issue away from whoever holds it.
2. **Read your five rows in `fixing-linear-50/BATCHES.md`.** A row already `[~]` or `[A]` with another session id means the
   same: skip it.
3. **Check the worktree and the PRs:** `git -C ~/TrenchersAI/solana-terminal worktree list` must not already contain
   `st-wt-<tre-id>`, and `gh pr list --repo TrenchersAI/solana-terminal --state open --search "<tre-id>"` must be empty.
   If either exists, the issue is held by someone else: skip it and say so in Linear.
4. **Claim it in all three places, in one go, before the first measurement:**
   - Linear: comment `claimed by session <your session id>, batch NN, <UTC>` and move the issue to **In Progress**
     (the assignee stays as it is; you are not the assignee, the claim comment is the owner mark);
   - `BATCHES.md`: set the row to `[~] <session id> <UTC>` and commit the architect repo at once (this commit IS the lock
     on this machine; if the commit fails because another session changed the file, re-read it, you may have lost the race);
   - worktree: create `~/TrenchersAI/st-wt-<tre-id>` only after the two steps above.
5. **Release it the same way** when you hand it to Anand: Linear comment with the outcome, `BATCHES.md` row to `[A]`, and
   the worktree removed once the PR is merged (or at once if nothing was built).

Linear is what Sahil and Anand read, so the Linear claim comment is the one that matters most. The worktree name and the
PR title (which must start with the TRE id) are how other sessions see your in-flight work on the machine and on GitHub.

If you lose a claim race on one of your five, you work the other four. You do not pick a replacement from another batch.

## Caveat 1: some of your five are probably already solved

The ClickHouse redesign program (`architect/clickhouse-optimization/solving/01..14`) landed the confirmation gate, the exact
card, the daily reconciliation, the durable write log, the ATH column and more between 2026-10-08 and 10-23. Nobody went
back to close the findings those fixes resolved. The "CH program" column names the likely overlap for each of your issues.

So the first thing each agent does is **re-measure the finding's metric on prod today** (the exact series from
TELEMETRY.md, plus the finding's own verification query from its FINDINGS.md section), on the current prod image
(`kubectl --context franktrench-production-admin -n trenchers get deploy st-indexerd -o jsonpath='{.spec.template.spec.containers[0].image}'`),
and compares it with the baseline recorded in the finding. Three outcomes:

- **Already solved** (metric clean, cause removed in prod code): write the evidence (query, number, UTC time, prod image,
  which PR or CH issue fixed it) as a Linear comment, update the FINDINGS.md row with that prod check, **assign the issue to
  Anand**, leave the state as it is. Do not build anything. Anand marks it Done.
- **Not solvable by you** (needs a product decision, a hand step only Anand can do such as a secret, a manifest apply, a
  data cleanup, a spend decision; or the fix belongs to another program's open plan such as issue 9's transfers rebuild):
  write exactly what is needed and why, with the numbers, as a Linear comment; **assign to Anand**; leave the state.
  Never do a hand step yourself.
- **Solvable safely**: proceed. Move the issue to **In Progress** in Linear with a comment carrying the baseline (query,
  number, UTC time, image). Build the fix. Open ONE PR into `dev` for that issue. Comment the PR link. After the PR is
  deployed to prod and the metric shows the change, comment the after-number next to the baseline, then **assign to
  Anand**. You never mark an issue Done; Anand does, from your numbers.

"Safely" means: the metric proves the before and the after; the change is bounded to this finding; the invariants in the
finding's section hold; no behaviour the finding does not name is changed; correctness is never traded for cost or speed.

## Caveat 2: a metric does not mean small

Some of these are the hardest items on the list. The metric tells you when you are done, not how long it takes. If an
issue turns out to need a design (new state, a schema change, a cross-crate change, a decision between two correct
behaviours), stop at the design: write it as a Linear comment with the options and the numbers, assign to Anand, and
move on to your other four. Do not ship half of a large fix, and do not widen a small fix into a refactor.

## Isolation: never touch anything that is not yours

- Only your five tickets. If you see another defect on the way, write it as a Linear comment on the nearest of your five
  ("found while working on this, not fixed here") and in the phase document's "Open unknowns" if it is new. Never fix it,
  never open a ticket for it, never edit another finding's rows.
- Other sessions are working right now on other batches and on the ClickHouse program. Never read, checkout, edit or
  rebase their worktrees, branches or PRs. Never resolve anyone's review threads. Never merge anything.
- One worktree per issue, named by its ticket: `git -C ~/TrenchersAI/solana-terminal worktree add ~/TrenchersAI/st-wt-<tre-id> -b <linear gitBranchName> origin/dev`.
  The shared `~/TrenchersAI/solana-terminal` clone itself is never checked out, pulled, stashed or modified; the frontend
  `~/TrenchersAI/trenchers_fe` is read-only.
- Before building, check `gh pr list --repo TrenchersAI/solana-terminal --state open` for PRs touching the same files;
  if one exists, you coordinate by Linear comment and wait, you do not race it.
- Never build locally (no cargo; the laptop has killed agent builds for lack of memory). Push and use
  `scripts/ci/task-ci.sh push|status|clean <topic>`.
- Production is read-only for you: ClickHouse via `clickhouse-client --readonly 1` on `clickhouse-0` (bounded reads,
  `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows); Prometheus via port-forward with `namespace="trenchers"`; kubectl
  get/describe/logs only; no apply, edit, exec that changes state, no DB writes, no secrets read or written.
  The ops MCP read-only server's token was rejected on 2026-10-23; use kubectl.
- Public RPC for chain truth, 1.2 s between calls, no Helius spend.

## What every issue leaves behind (same turn as the step, not later)

- **Linear**: comment per step (baseline; PR opened; after-number; or the already-solved / not-solvable evidence);
  state In Progress while a PR is open; assignee Anand at the end of your part. Linear never lags the work.
- `FINDINGS.md`: the finding's row gets the prod check (`**Fix:** st#NNNN (open → dev)` → `merged` → `deployed <UTC>` →
  after-number), or the "already solved by ..." / "needs Anand: ..." line with evidence. Mark FIXED only on prod numbers.
- `TELEMETRY.md`: any metric you add or change gets its catalogue row (exact name, labels, status) and its first prod
  reading in Results. Measurement only, present at zero from boot, bounded labels.
- `fixing-linear-50/BATCHES.md`: flip your five rows' Status (`[~]` with session id + PR, `[A]` when assigned to Anand) and
  add a Log line.
- Commit the architect repo (`~/TrenchersAI/architect`, local only, never push) after each ledger update. Commit messages
  plain. No `Co-Authored-By: Claude` trailer anywhere, ever.

## PR rules (unchanged from PROMPT.md)

One issue = one PR into `dev`, title starting with the TRE id, smallest change that moves the metric, tests that fail before and pass after, body with
Linear id + F-id, what the user saw, root cause, fix, tests, baseline, the exact post-deploy verification query and its
expected value. Hosted Greptile **Confidence 5/5** (read the score; a green check is not 5/5). Never resolve review
threads. Merges and promotions are Anand's; regular merge, never squash. Fetch the remote branch before any force-push.

## When you are done

Report, per issue, in one line each: outcome (already solved / not solvable / PR open / design handed over), the baseline
and after numbers, the Linear state and assignee, and the PR if any. Then stop. Do not start a sixth issue.
