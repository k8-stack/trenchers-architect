# Issue 16 · Cohort steady-state reads: `cohort_backfill` and `cohort_birth` read 6-18 TB/day after issue 5 closed

**Linear:** [TRE-8436](https://linear.app/trenchersai/issue/TRE-8436) (related: TRE-6288 issue 5, TRE-7416 issue 11)

**Status:** **DUPLICATE of TRE-8136** (2026-10-28, Anand). These two lanes are exactly what TRE-8136 (issue 5 follow-up, "launch cohort reads under 0.5 TB/day") cuts; the work, the measurements and the close-out live there (`05-redesign-under-0.5tb.md` §6). This file is kept for its history; §13 maps it onto TRE-8136. No separate work is planned here.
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
- 2026-10-28 ~14:30Z: closed as duplicate of TRE-8136 (§13).

## 13. Mapping onto TRE-8136 (MEASURED 2026-10-28)

§1 premise correction: issue 5 had a read-cutting follow-up, TRE-8136, owning exactly `cohort_backfill` + `cohort_birth`. Most of its steps reached production 10-27/10-28, after this file's data window (10-22..10-27).

**Today, same two lanes** (prod `system.query_log`, `type = 'QueryFinish'`, `shape=cohort_backfill` / `cohort_birth`, 3-hour buckets):

| 10-28 UTC | `cohort_backfill` TB / queries | `cohort_birth` TB / queries |
|---|---:|---:|
| 00-03 | 0.203 / 25 K | 0.022 / 4.8 K |
| 03-06 | 0.103 / 11 K | 0.014 / 3.0 K |
| 06-09 | 0.117 / 32 K | 0.008 / 6.2 K |
| 09-12 | 0.128 / 34 K | 0.010 / 6.0 K |
| 12-14:30 | 0.072 / 25 K | 0.006 / 4.0 K |
| **total** | **0.62** | **0.06** |

About 0.68 TB by ~14:30Z: ~1.1 TB/day pace across the day, ~0.8 TB/day in the last hours, vs 6.25 TB on 10-27. Per call, day average: ~4.8 MB backfill (0.62 TB / 129 K), ~2.1 MB birth (0.06 TB / 28 K), was ~20 / 27-57 MB. The §7 floor (under 1 TB/day for both lanes) is met or about met; TRE-8136's own target is 0.5 TB/day.

| This file | TRE-8136 |
|---|---|
| Phase 0 / U1: hashes to code lines | done: bundle + sniper launch scans, birth reads, `creates_lookup`, `token_card_lookup`, each measured by hash |
| Phase 1: per-call cost | steps 2, 4, 4b (scans read the mint-sorted `pulse.trades_marks` bounded by the launch window), 11 (copy at 1024-row granules, refilled 30 days): ~0.6 MB per marks scan; steps 10, 14 (lookups off `pulse.creates`, longer memos) |
| Phase 2 / U3 / D1: final cohorts re-read | step 6 (proof written at window close), step 8 (one-time re-derivation from `trades_marks` / `pulse.trades`, running 10-28 08:54Z), step 7 (per-part rule epochs, so the next bump does not invalidate every row) |
| U2: triggers | card reloads after restarts (distrusted rows rescan) |
| U4: 10-25 = 2.3x 10-27 | restarts made readers distrust the marks copy (fold-unproven marker horizon, cols floor), so scans fell back to `pulse.trades`; fixed by the coverage refill and st#4061 |

Left (tracked in TRE-8136): the 24 h proof after the step 8 job; a follow-up for tokens that graduate inside their launch era (rescan cannot prove them).
