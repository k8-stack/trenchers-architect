# Redesign program: rules for every session and every agent

This folder is the realtime/data-path redesign program. Start with `HANDOFF.md`, then `00-plan.md`.

## The ledger rules (Anand, 2026-09-29; `00-plan.md` §6 rules 5-8)

1. **Only TRUE findings go into `FINDINGS.md`, and every true one goes in the moment it is shown.** A finding is a verified
   defect: CONFIRMED (code AND production/chain), or INFERRED only where the code plainly shows the defect (e.g. a missing
   agreement check). Never skip a real defect as "by design", "rare" or "later". An observation not yet shown to be wrong
   (uninvestigated counter, a number that moved, a guessed cause, intended design, comment wording) goes in the phase
   document's "Open unknowns" with what will settle it; it becomes a finding only once verified. (R-006: fifteen unverified
   items were written as findings on 2026-09-29 and removed.)
2. **Every metric goes into `TELEMETRY.md` in the same turn** it is proposed, built, changed, PR'd, merged, deployed or read.
   Exact names and label sets as prod emits them; every row names the F-IDs it serves.
3. **All ledgers move together, same turn, before reporting done:** `FINDINGS.md`, `TELEMETRY.md`, the phase document
   (`0N-*.md`) and the `00-plan.md` Progress line. Say in the reply which files were updated.
4. **Re-read "Next free ID" in `FINDINGS.md` (and the last T-ID in `TELEMETRY.md`) immediately before writing.** Parallel
   sessions assign IDs.
5. **Every phase brief and agent brief restates rules 1-4** (copy them in). An agent that cannot write here (worktree
   isolation) returns the exact ledger edits in its report; the launching session applies them the turn it receives it.

## Other standing rules (details in `00-plan.md` §6)

- No code except measurement (counters, histograms, rate-limited logs); no fixes except fix plans Anand opens.
- Verify, never recall: code at the commit prod runs (read from the live pod) and live production are the only sources.
- Never run cargo locally; use `scripts/ci/task-ci.sh`. kubectl, Redis and ops MCP are read-only for research.
