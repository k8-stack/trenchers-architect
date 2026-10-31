# Issue 17 · Small background jobs: eleven lanes of 0.2-1 TB/day each, none owned by an issue

**Linear:** [TRE-8437](https://linear.app/trenchersai/issue/TRE-8437) (related: TRE-6074 issue 1, TRE-7388 issue 10)

**Status:** FILED 2026-10-28, RESEARCH NOT STARTED. Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
**Owner:** Anand · **Opened:** 2026-10-28
**This file is self-contained.** Evidence: `evidence/17-background-jobs/` (start at `00-INDEX.md`). §11 holds the rules.

**Labels:** MEASURED · INFERRED · ESTIMATE · PROPOSED · UNKNOWN (§9 says how to settle).

---

## 1. The problem in plain words

After issues 1-16 the production read volume still has a floor of about 10-12 TB/day. A third of that floor is a set of small background and interactive jobs that each read 0.2-1 TB a day. None is big enough to have earned its own issue; together they are 3-4 TB/day. This issue sweeps them as one piece of work: measure each, decide keep / bound / fix, and ship the fixes one PR at a time.

## 2. Live metrics (MEASURED, `evidence/17-background-jobs/01-daily-trend.txt`, 10-27 unless noted)

| Lane | TB 10-27 | Queries | Note |
|---|---:|---:|---|
| `stonkfun_backfill` | 0.87 | 2,128 | new venue; 0.06-0.18 before 10-27, then 7× |
| `card_base_bulk` | 0.39 | 215 | 5× its usual 0.07 |
| `chart_trades_exist` | 0.39 | 59 K | interactive; 0.62 on 10-22 |
| ~~`top_traders`~~ | 0.34 | 730 | **OWNED BY ISSUE 11** (`11-trader-analytics-reads.md` §2-3, shapes T1-T3); dropped from this issue 10-31. 1.20 TB on 10-30 with `top_traders_rollup` 1.56 TB (issue 11's rollup lane, live ~10-30) |
| `consistency_jobs` | 0.32 | 18 K | phantom repair jobs (issue 3's family) |
| `trader_pnl_check` | 0.26 | 1.6 K | 1.07 on 10-23 |
| `terminal_pools` | 0.25 | 776 | interactive, ~0.3 GB per call. **10-30: 1.47 TB / 1,154 calls (~1.3 GB each), 6× in three days; now this issue's biggest lane and first to research** |
| `creator_repair` | 0.24 | 51 K | steady |
| `quote_price_pool` | 0.22 | 707 | one call every 2 min, ~300 MB each, flat all week |
| `counters_reconcile` | 0.16 | 2 K | issue 1's daily check |
| `terminal_marks` | 0.16 | 5.9 K | |
| **Total** | **~3.6** | | |

Out of scope, listed so nobody re-finds them: blank-comment statements 0.71 TB (Anand: leave it); `fold_proof_probe` 0.48 + `persist_probe` 0.15 (issue 10 durable-write probes, expected cost).

## 3. How it works today (code pointers, `origin/dev` 10-28)

Shape constants: `crates/st-common/src/ch_shapes.rs` (CARD_BASE_BULK :235, CONSISTENCY_JOBS :345, QUOTE_PRICE_POOL :360, CREATOR_REPAIR :364, COUNTERS_RECONCILE :371, TRADER_PNL_CHECK :390, STONKFUN_BACKFILL :454). Emitters: `crates/st-indexer/src/consistency_jobs.rs:2276`, `consistency_jobs/phantom_repair.rs:1228-1298`; the rest are mapped in phase 0.

## 4. What must stay exact (invariants)

1. A repair or reconcile job may read less often or less widely, never check less. If a job proves a table exact today, it still proves it after.
2. Interactive lanes (`chart_trades_exist`, `top_traders`, `terminal_pools`, `terminal_marks`) keep their answers exact; only redundant reads go.
3. The stonkfun backfill lands every row it lands today.

## 5. Options

Per lane, after phase 0. The usual three: bound the window to what can have changed, read once and keep it in memory, or stop a read whose answer is already known.

## 6. The plan, in phases (PROPOSED)

| Phase | What | Depends on |
|---|---|---|
| 0 | One table: per lane, statement hash, code line, bytes per call, cadence, trigger, what it proves. Verdict per lane: keep / bound / fix | nothing |
| 1 | `stonkfun_backfill` and `quote_price_pool` (largest and most regular) | phase 0 |
| 2 | Interactive three (`terminal_pools` first, then `chart_trades_exist`, `terminal_marks`); `top_traders` is issue 11's | phase 0 |
| 3 | Repair and check jobs (`consistency_jobs`, `creator_repair`, `trader_pnl_check`, `counters_reconcile`, `card_base_bulk`) | phase 0; coordinate with issues 1 and 3 owners |

One lane = one PR. No PR touches two lanes.

## 7. Expected effect

ESTIMATE after phase 0. Program needs this group under ~1 TB/day.

## 8. Defects found

None yet.

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Why `stonkfun_backfill` went 7× on 10-27 (launch volume, a replay, or a bug) | hourly counts 10-26/27 + the backfill's log lines; code at its emitter |
| U2 | What `quote_price_pool` reads 300 MB for every 2 min and whether a keyed read answers it | statement text + `EXPLAIN ESTIMATE` |
| U3 | Whether `terminal_pools` repeats the same mint within its cache window, and why its per-call size went 0.3 → 1.3 GB between 10-27 and 10-30 | per-mint repeat counts over 1 h |
| U4 | Which of the repair jobs already have an issue owner with a plan (issues 1, 3, 12) | read those files' open items before touching them |

## 10. Product decisions (genuine, for Anand)

None expected. If a repair job's cadence is a product promise (e.g. counters reconciled daily), it stays.

## 11. Rules for working on this issue

- Correctness first (C1). Decisions R1-R4, C1-C7 in `redesign/DECISIONS.md` apply.
- **Production is read-only:** `evidence/17-background-jobs/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. Every data-table read bounded, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
- Code: read-only via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`, or `gh api …/contents?ref=`. Never checkout, pull, fetch or modify that repo, never `cd` into it inside a command that writes files. Never run cargo.
- Never read or print secrets.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

## 12. History

- 2026-10-28: filed from the daily read check (yesterday 30.0 TB total). Research not started.
- 2026-10-31: daily check 10-30 = 10.46 TB total. `top_traders` handed to issue 11 (its file already classifies the lane; `top_traders_rollup` is issue 11's). `terminal_pools` 1.47 TB (6× up) is now the lead lane. Nobody has started this issue; TRE-8437 still Triage.
