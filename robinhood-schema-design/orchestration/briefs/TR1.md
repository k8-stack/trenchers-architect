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
