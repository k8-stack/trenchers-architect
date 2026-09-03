# Greptile Merge Gate — Plan

**Status:** Plan. Nothing applied. Supersedes the "just make the check required" idea.
**Date:** 2026-09-04
**Repos:** `TrenchersAI/solana-terminal`, `TrenchersAI/trenchers_fe`
**Depends on:** st#1837 / fe#3361 (base `.greptile/` config, both 5/5, both awaiting approval)
**Related:** [greptile-feature-inventory.md](greptile-feature-inventory.md), TRE-821

Every claim below carries measured evidence. `UNKNOWN` means not verified — treat as an open question.

---

## Executive Summary

`CLAUDE.md` says a PR is not mergeable below **5/5 with zero open findings**. Nothing enforces that.
GitHub cannot currently tell the difference between *reviewed clean*, *reviewed badly*, and *never reviewed
at all* — all three merge identically.

The obvious fix — "make the `Greptile Review` check required" — **does not work**, and the research is what
proved it. That check reports `success` on a 3/5 review with two open P1s. Requiring it would close one hole
(reviews that never ran) and give false confidence about the other (reviews that ran and failed).

So the plan is three layers, only one of which is the vendor's check:

| Layer | Enforces | Mechanism | New infra |
|---|---|---|---|
| **L1** | "Never merge over an open Greptile comment" | `required_review_thread_resolution: true` | None — native GitHub |
| **L2** | "5/5, and a review actually happened" | `greptile-gate` workflow, made a required check | One small workflow |
| **L3** | *(rejected)* liveness | required `Greptile Review` check | — subsumed by L2 |

---

## 1. Evidence

All measured on 2026-09-03/04 against live repos.

### 1.1 The vendor check is a liveness signal, not a quality gate

`st#1837` scored 3/5, then 4/5, then 5/5 across three commits. The check-run conclusion at each:

| Commit | Confidence score | Open findings | `Greptile Review` conclusion |
|---|---|---|---|
| `953e4081` | **3/5** | 2 × P1 | `success` |
| `5f1a55de` | **4/5** | 1 | `success` |
| `0864a5b7` | **5/5** | 0 | `success` |

Across the **45 most recent PRs**, the conclusion distribution is `45 × success`, `0 × anything else`.

> **Requiring this check would enforce nothing about review quality.** It only proves a review ran.

### 1.2 Skipped reviews post no check at all

The PRs killed by the 100-file limit:

| PR | Greptile check |
|---|---|
| #345 | **ABSENT** |
| #410 | **ABSENT** |
| #441 | **ABSENT** |

This is the useful half. A required check *would* have blocked these, forcing someone to run
`@greptile-apps` (which bypasses the file limit). Same for `fe#3361`, which sat 20 hours unreviewed.

### 1.3 Current branch protection

| Ruleset | Branches | Approvals | Code owner | Thread resolution | Required status checks |
|---|---|---|---|---|---|
| `solana-terminal` / `protect-dev` | `dev` | 1 | yes | **false** | **none** |
| `solana-terminal` / `protect-main` | `main` | 1 | yes | **false** | `flow-guard`, `gate-check` |
| `trenchers_fe` / `protect-dev-main-prod` | `dev`, `main`, `prod` | 1 | yes | **false** | **none** |

Neither ruleset has **bypass actors** — nobody can override. That matters in §5.

`trenchers_fe` has **zero required status checks on `prod`**. That is a larger hole than anything on `dev`.

### 1.4 The review block is stable and machine-readable

Verified identical on #1880, #1871, #1837:

```
<!-- greptile_comment -->
  …<h3>Confidence Score: N/5</h3>…
<!-- /greptile_comment -->
```

Skipped PRs instead carry `<!-- greptile-status -->` + `Too many files changed`.

### 1.5 Actual review volume — higher than assumed

Measured across 30 recent `solana-terminal` PRs: **88 reviews / 30 PRs = 2.93 reviews per PR**
(worst single PR: **#1880 at 19 reviews**).

Two consequences:

- At ~1,481 PRs/month across both repos, the run-rate is **~4,340 reviews/month**, not ~1,481.
- **`triggerOnUpdates` is evidently already on at the dashboard level.** Our config isn't merged yet, yet
  re-reviews already happen. So the `triggerOnUpdates: true` in st#1837/fe#3361 is very likely
  *codifying existing behavior, not adding cost.* Good news, and it corrects the warning in the inventory doc.

---

## 2. What the naive plan got wrong

The version pitched in chat was: *add `Greptile Review` to the required checks on `protect-dev` and
`protect-main`.* Research killed two of its three assumptions.

| Assumption | Reality |
|---|---|
| The check fails on a low score | **False.** `success` at 3/5 with open P1s (§1.1) |
| Requiring it enforces the 5/5 policy | **False.** It enforces only "a review completed" |
| It closes the silent-skip hole | **True** (§1.2) — this part survives, and L2 inherits it |

---

## 3. The design

### L1 — Thread resolution (native, zero infra)

Set `required_review_thread_resolution: true` on both rulesets.

`CLAUDE.md` already says: *"never dismiss, wave off, or merge over an open Greptile comment"* and *"if a
finding is genuinely a false positive… reply on the comment… only proceed once it is explicitly resolved."*
GitHub enforces exactly this natively. No parsing, no workflow, no vendor dependency.

**Side effect to accept:** it applies to *all* review threads, not just Greptile's. A stale human nit will
also block the merge. That is arguably correct, and it is the main thing to watch during rollout.

### L2 — `greptile-gate` workflow (the real gate)

A workflow that reads the PR body and fails unless Greptile has reviewed at 5/5.

It fails when:
- the review block is **absent** → no review ran, or someone overwrote the PR body
- the body says **"Too many files changed"** → the 100-file skip
- the score is **< 5/5**

It passes when the score is 5/5, or the PR carries the `greptile-bypass` label (§5).

```yaml
# .github/workflows/greptile-gate.yml
name: greptile-gate

on:
  pull_request:
    types: [opened, edited, synchronize, reopened, labeled, unlabeled]

permissions:
  contents: read

concurrency:
  group: greptile-gate-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  score:
    name: Greptile 5/5
    runs-on: ubuntu-latest
    steps:
      - name: Assert Greptile reviewed this PR at 5/5
        env:
          # Passed through env, never interpolated into the script body:
          # a PR description is attacker-controlled text.
          BODY: ${{ github.event.pull_request.body }}
          LABELS: ${{ join(github.event.pull_request.labels.*.name, ',') }}
        run: |
          set -euo pipefail

          if [[ ",$LABELS," == *",greptile-bypass,"* ]]; then
            echo "::warning::greptile-bypass label present - gate skipped deliberately."
            exit 0
          fi

          if [[ "$BODY" == *"Too many files changed"* ]]; then
            echo "::error::Greptile skipped this PR (over the 100-file limit)."
            echo "Comment '@greptile-apps review' on the PR to force a review."
            exit 1
          fi

          if [[ "$BODY" != *"<!-- greptile_comment -->"* ]]; then
            echo "::error::No Greptile review found on this PR."
            echo "A review takes ~3 minutes. If the body was edited by hand the block may have been"
            echo "overwritten - comment '@greptile-apps review' to regenerate it."
            exit 1
          fi

          SCORE=$(grep -oE 'Confidence Score: [0-9]+/5' <<<"$BODY" | head -1 | grep -oE '^[^ ]*[0-9]+' | grep -oE '[0-9]+$' || true)
          if [[ -z "$SCORE" ]]; then
            echo "::error::Greptile review block present but no confidence score could be parsed."
            exit 1
          fi

          echo "Greptile confidence score: $SCORE/5"
          if (( SCORE < 5 )); then
            echo "::error::Greptile scored this PR $SCORE/5. CLAUDE.md requires 5/5 before merge."
            exit 1
          fi

          echo "Greptile 5/5 - gate satisfied."
```

**Why a workflow rather than the vendor check:** §1.1. Also, we own it — during a Greptile outage the
behavior is ours to define, not the vendor's.

**Why the `edited` trigger matters:** Greptile writes its summary *into the PR description*. `edited` is what
makes the gate re-evaluate the moment the score lands, without waiting for another push.

### L3 — Requiring `Greptile Review` — rejected

Redundant. L2 already fails when the block is absent, which is the only thing L3 would add. One gate is
easier to reason about than two, and two gates means two things to debug when a merge is blocked.

---

## 4. Rollout

Deliberately slow. This tightens the merge path for ~1,481 PRs/month, on rulesets with **no bypass actors**.

| Phase | Action | Gate to advance | Rollback |
|---|---|---|---|
| **0** | Merge st#1837 / fe#3361 | Needs Anand's approval (`protect-dev` = 1 review + code owner) | — |
| **1** | Land `greptile-gate.yml` on `solana-terminal` **not required**. It runs and reports only | 1 week. Measure false-fail rate: how often does it fail a PR a human would have merged? | Delete the file |
| **2** | Add `Greptile 5/5` to `protect-dev` required checks | 1 week clean on `dev` | Remove from ruleset (seconds) |
| **3** | Set `required_review_thread_resolution: true` on `protect-dev` | 1 week; watch for stale-thread blockage | Flip back to `false` |
| **4** | Same workflow + both rules on `protect-main` | Phases 2–3 stable | As above |
| **5** | Repeat 1→4 on `trenchers_fe` (`protect-dev-main-prod` covers `dev`/`main`/`prod` in one ruleset — **it cannot be staged per-branch**; see §6) | — | As above |

**Phase 1 is not optional.** The false-fail rate is the whole question, and it is cheap to measure before
anything blocks.

---

## 5. Failure modes and escape hatches

| Failure | Effect | Mitigation |
|---|---|---|
| **Greptile outage** | No review block posts → every PR blocked. No bypass actors exist, so *nobody* can override | The `greptile-bypass` label, handled inside our own workflow. Label use is visible in the PR timeline and auditable |
| **Someone rewrites the PR body** | Block wiped → gate fails until the next review. *Observed: I did this to st#1837 on 2026-09-02* | Gate error message says how to regenerate. Consider documenting "append to, don't replace, a PR description" |
| **100-file PRs** | Blocked instead of silently merging unreviewed | Working as intended. Error message names the `@greptile-apps` bypass |
| **Score sits below 5/5** | Blocked | Working as intended — this is the policy |
| **Stale human review threads** (L1) | Merge blocked on an unrelated old comment | Watch in Phase 3. `dismissal_restriction` is available if it gets abused |
| **More fix→push→re-review cycles** | Higher credit burn on top of 2.93 reviews/PR | §7 |
| **Greptile changes its HTML** | Parser breaks, everything blocks | Markers verified stable across 3 PRs and months of history, but this is a real vendor dependency. The bypass label is the backstop |

**Recommendation:** add a repo-admin **bypass actor** to both rulesets before Phase 2. Right now there is no
break-glass path at all, and a required check with no override on a repo doing 25 PRs/day is a
self-inflicted outage waiting to happen.

---

## 6. Constraints found

1. **`protect-dev` requires 1 approval + code-owner review.** Automation cannot self-merge; every one of
   these PRs needs Anand. This is why st#1837 and fe#3361 are still open.
2. **`trenchers_fe` uses one ruleset for `dev`, `main` and `prod`.** A required check added there hits
   production immediately — no staged rollout. Splitting it into per-branch rulesets is a prerequisite for
   doing FE safely, and is worth doing regardless.
3. **No bypass actors anywhere.** See §5.
4. **`trenchers_fe` also runs CodeRabbit** (`coderabbitai[bot]`) on the same PRs. Out of scope here, but
   TRE-821 is the right place to decide whether two paid AI reviewers is deliberate.

---

## 7. Cost

Measured run-rate: **2.93 reviews/PR × ~1,481 PRs/month ≈ 4,340 reviews/month**, already happening today
without our config merged.

A hard 5/5 gate increases fix→push→re-review cycles, so this number goes **up**, not down. Direction is
certain; magnitude is `UNKNOWN` until Phase 1 gives a false-fail rate.

Pro bills 1 credit/review with 50 credits included per seat and $1 per extra credit. **Confirm the current
plan and last month's invoice before Phase 2** — the gate makes an existing cost worse, and it would be bad
to discover that after making it mandatory.

Mitigation available now: the **Greptile CLI** reviews the working tree locally with no PR and no credit
against PR review, which moves fix cycles off the billed path entirely.

---

## 8. Open questions

1. What plan are we on, how many credits are included, and what did last month cost? (blocks Phase 2)
2. Should the `greptile-bypass` label be restricted to admins? GitHub cannot restrict labelling natively;
   it would need a second workflow check on `github.actor`.
3. Do we want L1 (thread resolution) applied to human threads too, or is that too blunt? Phase 3 answers it.
4. Split `trenchers_fe`'s single ruleset into per-branch rulesets first? (recommended — §6.2)

---

## 9. Exact changes

**Phase 1** — one new file per repo:
- `.github/workflows/greptile-gate.yml` (§3, L2)

**Phase 2** — ruleset edit, `protect-dev`:
```
rules[type=required_status_checks].parameters.required_status_checks += { context: "Greptile 5/5" }
```

**Phase 3** — ruleset edit, `protect-dev`:
```
rules[type=pull_request].parameters.required_review_thread_resolution = true
```

**Phases 4–5** — the same two edits on `protect-main`, then on `trenchers_fe` after its ruleset is split.

---

# Research Round 2 — 2026-09-04

Deeper research before building Phase 1. It found a live incident, two cases of documented-vs-actual drift,
and four traps that would have made a naive implementation wrong.

## R2.1 The break-glass risk is not hypothetical — it is currently firing

`main-flow-guard.yml`'s own header states:

> *"The GitHub Actions app has ruleset bypass on protect-dev so sync-dev's fast-forward push is allowed."*

**It does not.** `bypass_actors` is `[]` on both rulesets, verified against the API. The consequence, from
the failing job's log:

```
remote: error: GH013: Repository rule violations found for refs/heads/dev.
  - Changes must be made through a pull request.
! [remote rejected]   origin/main -> dev (push declined due to repository rule violations)
```

`sync-dev` has failed on **every** push to main since at least 2026-08-31 (5/5 consecutive runs). The
invariant it exists to maintain is broken: `main` and `dev` are **diverged — main ahead 3, behind 7**.

> This is the §5 risk playing out in production, unnoticed, for four days: a rule was tightened, the
> automation that depended on a bypass was never granted it, and the failure was silent because nothing
> watches that workflow. **Grant the bypass actor before Phase 2, not after.**

This is a real bug independent of the gate work. It should be fixed on its own.

## R2.2 Documented-vs-actual ruleset drift

| Claim in `main-flow-guard.yml` | Live reality |
|---|---|
| "gate-check is a REQUIRED status check on dev" | **False.** `protect-dev` requires no status checks |
| "The GitHub Actions app has ruleset bypass on protect-dev" | **False.** No bypass actors on either ruleset |

The first is now stale-by-design (see R2.3), but the comment was never updated. Worth correcting in the same
PR that fixes R2.1.

## R2.3 CI was deliberately removed from `dev` PRs one day before this plan

`ci.yml` (2026-09-03, PR #1877) narrowed `pull_request` to `branches: [main]`. Their stated reasoning:

> *"a run on a `dev` PR was advisory — it could not block a merge — yet still paid for a full workspace
> compile on the billed 16-core arm runner, on every PR, at roughly 21 merges/day into dev."*

**This is the single most important finding for where the gate belongs.** Two things follow:

1. **The gate must still go on `dev` PRs.** Greptile reviews feature→dev PRs; that is the only place the
   5/5 signal exists. The dev→main promotion PR is the whole of `dev` in one diff — routinely over the
   100-file limit, so Greptile skips it entirely. A gate on `main` would gate a PR that was never reviewed.
2. **Their cost objection does not transfer.** It was about a *full workspace compile on a billed
   16-core runner*. This gate is a string match: seconds, on a standard runner, on included minutes.

   > **Trap avoided:** copying house style and writing `runs-on: ${{ vars.CI_RUNNER }}` would put a
   > five-second grep on the billed 16-core arm machine, ~1,481 times a month. Pin `ubuntu-24.04`.

The decision to put *any* required check back on `protect-dev` is still Anand's — it reverses part of a
deliberate 2026-09-03 choice. The argument for it is that the cost shape is completely different.

## R2.4 The `merge_group` trap — documented by us, applies to us

From `ci.yml`:

> *"A required check that does not run on `merge_group` never reports, so every queued PR sits until it
> times out and gets ejected. Do not remove this without disabling the merge_queue rule first."*

Neither ruleset has a `merge_queue` rule today, so it fires for nothing — but the trap is silent if a queue
is enabled later. The gate therefore declares `merge_group:` and **passes trivially** there: on
`merge_group` there is no `github.event.pull_request`, and the review already happened at PR time. Guarding
the step with `if: github.event_name == 'pull_request'` makes the job report success without evaluating.

## R2.5 `cancel-in-progress` is wrong for a required check

The draft in §3 carried `concurrency: cancel-in-progress: true`, copied from `ci.yml`. A cancelled run
reports `cancelled`, which is **not** success — so for a required check it can leave a PR blocked with no
run to replace it. `ci.yml` can afford it because it cancels *superseded compiles*; this job takes seconds
and there is nothing to save. **Dropped from the design.**

## R2.6 The design's one real dependency: does `edited` fire?

The gate re-evaluates when Greptile writes its score into the PR description, via `pull_request: edited`.
That holds because Greptile is a **separate GitHub App** acting with its own installation token — GitHub
suppresses workflow re-triggering only for events raised by the repo's own `GITHUB_TOKEN`.

Confirmed that Greptile does edit the body as the App (st#1837's `updated_at` moved to 17:50:25Z when the
summary landed). **Not yet confirmed that this fires the event.** `UNKNOWN` until observed.

> **This is exactly what Phase 1 measures.** If `edited` does not fire, the gate goes red on `opened` and
> never recovers, which will be obvious within one PR. Fallback if so: bounded polling for the block on
> `opened`/`synchronize`, at the cost of runner minutes.

## R2.7 Skip-condition coupling — a future feature can break this gate

Anything that makes Greptile *not* review a PR leaves no block in the body, and the gate then blocks that PR
forever. Today nothing does. But three queued/available features would:

| Feature | Effect on the gate |
|---|---|
| `excludeAuthors` for bots (queued next) | Bot PRs never reviewed → permanently blocked |
| `disabledLabels` | Labelled PRs never reviewed → permanently blocked |
| `skipReview: "AUTOMATIC"` | Nothing auto-reviewed → everything blocked |

**Rule going forward: every skip condition added to `.greptile/config.json` must be mirrored as a skip
condition in the gate, in the same PR.** Recorded here so it is not rediscovered the hard way.

## R2.8 Revised recommendation

Order changed. R2.1 now comes first, because it is a live bug and it is the prerequisite for Phase 2 anyway.

| # | Action | Why now |
|---|---|---|
| **0** | **Fix `sync-dev`**: grant the GitHub Actions app bypass on `protect-dev`, and correct the two stale claims in `main-flow-guard.yml` | Live bug, `main`/`dev` diverged for 4 days. Also the break-glass prerequisite for any required check |
| 1 | Land `greptile-gate.yml` on `solana-terminal`, **not required** | Measures the false-fail rate and settles R2.6 |
| 2 | Confirm plan + last month's invoice | Gate raises fix→push cycles on an already-4,340/month run-rate |
| 3 | Add `greptile 5/5` to `protect-dev` required checks | Reverses part of the 2026-09-03 decision — Anand's call |
| 4 | `required_review_thread_resolution: true` on `protect-dev` | Native enforcement of the no-open-comments rule |
| 5 | Extend to `protect-main`, then `trenchers_fe` after splitting its ruleset | |
