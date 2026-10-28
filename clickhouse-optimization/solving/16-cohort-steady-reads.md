# Issue 16 · Cohort steady-state reads: `cohort_backfill` and `cohort_birth` read 6-18 TB/day after issue 5 closed

**Linear:** [TRE-8436](https://linear.app/trenchersai/issue/TRE-8436) (related: TRE-6288 issue 5, TRE-7416 issue 11)

**Status:** FILED 2026-10-28, RESEARCH NOT STARTED. Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
**Owner:** Anand · **Opened:** 2026-10-28
**This file is self-contained.** Evidence: `evidence/16-cohort-steady/` (start at `00-INDEX.md`). §11 holds the rules.

**Labels:** MEASURED (prod number with its query, or code with file:line) · INFERRED · ESTIMATE · PROPOSED · UNKNOWN (§9 says how to settle).

---

## 1. The problem in plain words

Issue 5 (TRE-6288) made launch cohorts and the dev ratio trustworthy and ran a one-time re-derivation sweep that ended about 2026-10-24 05:00Z. The sweep is over, but the two cohort lanes keep reading between 6 and 18 TB a day. On 2026-10-27, a quiet day, they were the second-largest cost in production (`cohort_backfill` 4.92 TB over 236,101 queries, `cohort_birth` 1.33 TB over 49,141). Issue 5's scope was correctness; the steady reads were never in it. Nobody owns them.

The 4-7 TB/day program target cannot be reached while this lane alone is 6 TB/day.

## 2. Live metrics (MEASURED, `evidence/16-cohort-steady/01-daily-trend.txt`)

| Day | `cohort_backfill` TB / queries | `cohort_birth` TB / queries |
|---|---:|---:|
| 10-22 | 3.54 / 93 K | 1.98 / 32 K |
| 10-23 | 6.43 / 161 K | 3.44 / 57 K |
| 10-24 | 5.74 / 133 K | 2.81 / 46 K |
| 10-25 | 12.27 / 259 K | 5.32 / 93 K |
| 10-26 | 7.96 / 212 K | 3.20 / 54 K |
| 10-27 | 4.92 / 236 K | 1.33 / 49 K |

About 20 MB per `cohort_backfill` query and 27-57 MB per `cohort_birth` query. The byte count tracks query count, so the cost is per call, not per occasional big scan.

## 3. How it works today (code pointers only; MEASURED lines, `origin/dev` 10-28, `crates/st-indexer/src/`)

- `cohort_backfill.rs` emits `COHORT_BACKFILL` at lines 580, 1312, 1330, 1446, 1474, 2402, 2511, 2530, 3830, 4372, 7722 and `COHORT_BIRTH` at 2790, 3057, 3077, 3196.
- `cohort_proof_close.rs:330` and `cohort_scan_marks.rs:415` also emit `COHORT_BACKFILL`.
- Which of these statements carry the bytes is UNKNOWN (U1). The research session maps `normalized_query_hash` to these lines first.
- Issue 5's file (`05-launch-cohorts-and-dev-ratio.md`) describes the trust model; read it before touching any of this.

## 4. What must stay exact (invariants)

1. Cohort membership and the dev ratio stay exactly as issue 5 defined them. No cohort is derived from fewer trades than today.
2. Bot unknown-block handling stays OFF unless issue 5's owner turns it on.
3. Insiders are untouched (issue 5's design).

## 5. Options

Not researched. Settle §9 first.

## 6. The plan, in phases (PROPOSED, to be revised after research)

| Phase | What | Depends on |
|---|---|---|
| 0 | Map hashes to code lines; per-statement bytes, calls, rows, cadence; who triggers each (timer, trade, restart) | nothing |
| 1 | Cut the per-call cost of the top statement (bounded window, keyed read, or memory) | phase 0 |
| 2 | Remove re-reads whose answer cannot have changed (final cohorts) | phase 0, D1 |

## 7. Expected effect

ESTIMATE after research. Floor needed by the program: under 1 TB/day for both lanes together.

## 8. Defects found

None yet.

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Which statement (hash) carries the bytes and which code line emits it | `system.query_log` grouped by `normalized_query_hash` for `shape=cohort_backfill`, 1 day; `query` text matched to the lines in §3 |
| U2 | What triggers the calls: per trade, per sweep tick, per restart, per room | per-hour counts vs `st_indexerd` restarts and trade volume; code at the emitting lines |
| U3 | Whether a cohort already proven final is re-read | the statements' WHERE clauses vs the proof-close state in `cohort_proof_close.rs` |
| U4 | Why 10-25 was 2.3× 10-27 at similar traffic | hourly bytes on both days, matched to restarts or sweeps |

## 10. Product decisions (genuine, for Anand)

- **D1.** Whether a cohort proven final may stop being re-derived at all (today it is re-read on a cadence). Only if research shows re-reads of final cohorts.

## 11. Rules for working on this issue

- Correctness first (C1). No cohort trust is traded for fewer reads. Decisions R1-R4, C1-C7 in `redesign/DECISIONS.md` apply.
- **Production is read-only:** `evidence/16-cohort-steady/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. Every data-table read bounded, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
- Code: read-only via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`, or `gh api …/contents?ref=`. Never checkout, pull, fetch or modify that repo, never `cd` into it inside a command that writes files. Never run cargo.
- Never read or print secrets.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

## 12. History

- 2026-10-28: filed from the daily read check. Yesterday 30.0 TB total; these two lanes 6.25 TB, second only to `tape_page` (issue 15). Research not started.
