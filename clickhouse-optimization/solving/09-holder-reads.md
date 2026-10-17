# Issue 9 · Holder reads: undated transfer scans, a shadow pass nobody reads, and a hydration that never succeeds
**Linear:** [TRE-7174](https://linear.app/trenchersai/issue/TRE-7174) (related: TRE-6770 issue 6, TRE-7079 issue 7)

**Status:** RESEARCH DONE 2026-10-17 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
**Owner:** Anand · **Opened:** 2026-10-17
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/09-holders/` (start at `00-INDEX.md`; code map in `30-code-references.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed:** st-indexerd and st-api `f16360f82` (2026-10-17). It is 131 commits past `ebd949373`, none of them on these paths; the code map's line numbers are at `f16360f82`. Production env: `HOLDER_DURABLE_TRUST=shadow`, `HOLDER_GPA_PAGINATED=1`, and `HOLDER_HYDRATE` unset, so its default applies: on (MEASURED, deployment spec).

---

## 1. The problem in plain words

The holder reads come to **~2.3 TB a day** (10-16). They are steady, not spiking, and they fall into three parts.

1. **Holder flows and fan-out (~0.96 TB/day)** are user-facing.
   - The Holders tab and Top Traders (which loads on every terminal open and refreshes about every 20 s) show where each holder's tokens came from and who sent them to whom.
   - Both read `pulse.transfers` for one token **without saying which days**. The table has one part per day, so every read touches all ~900 day parts: about 9 M rows, even for a token created yesterday.
   - 93 % of these calls are for tokens under 48 hours old.
   - Bounded at the token's creation time, a live read returned **the same rows with the same hash** for 1/81 of the rows.
2. **A "durable trust" pass in shadow mode (~0.9 TB/day).** Every 30 s the reconciler reads stored holder balances to decide whether the stored holder book could replace the live one.
   - It runs with `HOLDER_DURABLE_TRUST=shadow`, so its verdict feeds only counters: it has filled 0 dev % values in 7 days.
   - Of the books it would trust, ~196 K of 402 K disagree with the live count by more than 10 %.
   - It produces no user value and only one finding: the stored book is not ready to be trusted.
3. **Boot hydration of the holder book (~0.3 TB/day)** has **never succeeded: 0 hydrated in 7 days**, from ~116 K attempts a day (`not_complete` 458 K, `no_meta` 325 K over 7 days). Every attempt then falls back to the RPC walk anyway.

---

## 2. Live metrics (MEASURED)

### 2.1 Trend, TB/day (`01-daily-trend.txt`)

| Shape | 10-11 | 10-12 | 10-13 | 10-14 | 10-15 | 10-16 |
|---|---:|---:|---:|---:|---:|---:|
| `terminal_holder_flows` | 0.85 | 1.22 | 0.77 | 0.84 | 0.66 | 0.71 |
| `terminal_holder_fanout` | 0.39 | 0.54 | 0.25 | 0.29 | 0.18 | 0.26 |
| `holder_state_owners` | 0.72 | 0.79 | 0.70 | 0.85 | 0.91 | 0.77 |
| `holder_book_meta_lookup` | 0.45 | 0.51 | 0.49 | 0.51 | 0.52 | 0.44 |
| `holder_meta` | 0.17 | 0.29 | 0.31 | 0.36 | 0.18 | 0.15 |
| **Sum** | 2.58 | 3.35 | 2.52 | 2.85 | 2.45 | **2.33** |

All reads on 10-16 came to 40.8 TB, so holder reads were ~6 %.

### 2.2 Per statement, 10-16 (`02-cost-per-hash-1016.txt`; letters as in `30-code-references.md`)

| | Shape | Calls | GB | Rows/call | Zero share | What |
|---|---|---:|---:|---:|---:|---|
| F1 | `terminal_holder_flows` | 1,260 (+197 second form) | 611 (+94) | 9.0 M | 0.54 (0.95) | `pulse.transfers` by mint, `to_owner IN (...)`, no time bound |
| F2 | `terminal_holder_fanout` | ~524 over many hashes | ~255 | 9.1 M | ~0.03 | `pulse.transfers` by mint, `from_owner IN (...)`, slot bound only |
| O1 | `holder_state_owners` | 2,828 | 318 | 1.8 M | 0 | trust pass: owners per mint from `pulse.holder_state` |
| O2 | `holder_state_owners` | ~2,800 over many hashes | ~450 | 1-2 M | 0 | trust pass: `(mint, owner) IN (...)` balances |
| M2 | `holder_book_meta_lookup`, batch | 2,854 | 138 | 0.87 M | 0 | trust pass: meta rows for the batch |
| M1 | `holder_book_meta_lookup`, one mint | 114,943 | 304 | 0.05 M | 0.42 | boot hydration (mostly), Holders tab durable read |
| M3 | `holder_meta` | ~51,500 | ~148 | 0.04-0.11 M | 0.75-0.95 | sticky supply resolver; newest snapshot row |

### 2.3 F1 taken apart, and the creation-time bound (`03-F1-bound.txt`, `04-F1-equivalence.txt`)

The token in the sample, `CJCU1Yw…sYJF`, was created **10-16 20:57:10** and first traded 10-16. Its F1 read touches 1,948 parts and 9.4 M rows.

| | Parts | Rows read | Bytes | Time | Result |
|---|---:|---:|---:|---:|---|
| As it runs | 1,948 | 9,368,375 | 476 MiB | 435 ms | 9 rows, hash `10980242067359070070` |
| `+ block_time >= created − 1 day` | 21 | 115,855 | 9.1 MiB | 17 ms | **9 rows, same hash** |

The token has 0 transfers before the bound.

### 2.4 Token age at call time, 10-16 (`05-flows-mint-age.txt`)

| | Calls | Tokens | With create row | Calls on tokens < 48 h old | Calls on tokens > 30 days old |
|---|---:|---:|---:|---:|---:|
| F1 | 1,457 | 158 | 1,410 | **1,349 (93 %)** | 47 |
| F2 | 524 | 73 | 505 | **478 (91 %)** | 18 |

### 2.5 Outcome counters, 1 day to 10-17 00:00 (`08-prom-outcomes.txt`; 7-day figures from the code map)

| Counter | Values |
|---|---|
| `holder_hydrations_total{outcome}` | `not_complete` 67,048, `no_meta` 47,959, `read_failed` 671, `no_arming` 326, others < 100. **`hydrated`: 0 (also 0 over 7 days)** |
| `holder_durable_verdicts_total{reason}` | `trusted` 57,068, `not_complete` 27,498, `epoch_mismatch` 5,211, `read_failed` 965, `no_meta` 704, `partial_book` 632 |
| `holder_durable_count_divergence_total{bucket}` | `diverged` 27,796, `within_10pct` 27,738, `agree` 2,086 |
| `holder_durable_dev_filled_total` | 0 (also 0 over 7 days) |
| `holder_snapshot_hydrates_total{outcome}` | `no_row` 21,186, `filled_count` 5,069, `filled_top10_only` 1,737, `query_error` 156 |
| `holders_book_source_total{source}` | `ram_complete` 745, `ram_partial` 31, `durable_snapshot` 3 |
| `holder_durable_breaker_open` | 0 |

### 2.6 M1 repeats (`06-meta-repeat.txt`)

114,935 calls for 61,987 tokens on 10-16, 1.85 per token (p99 9). 47,901 calls found no row, from 47,836 tokens.

---

## 3. How it works today (MEASURED; lines in `evidence/09-holders/30-code-references.md`)

- **F1 and F2** (`terminal/holder_flows.rs:229`, `:346`, run by `read_flows` `:871`):
  - Called only from the user routes `/terminal/{mint}/holders` (`http_server.rs:6646`) and `/top-traders` (`:6886`).
  - Guards: a 20 s per-mint wallet cache, one read in flight per mint, and a failure cooldown.
  - The results fill user-facing row columns: `sender_kind`, `sender_fanout`, `acquired_via`, `exit_state`, `unexplained_tokens`, `received_value_usd`.
  - F1 has **no time bound by design** (`:63`); F2 is bounded by slot only, which is not the partition key.
  - The bound needed already exists elsewhere: `ch_bounds::creates_floor` combined with the rollup floor, as `trader_agg_floor` uses it (`traders.rs:1174`).
- **The trust pass** (O1 `holder_state_reader.rs:846`, O2 `:867`, M2 `:883`, run by `load_trusted` `:1213`):
  - Runs on the reconciler sweep every 30 s (`holder_reconciler.rs:864`), ~2,880 a day.
  - In `shadow` mode the verdict goes to counters only; the observe lane gauge is 1 and the trust lane gauge is 0.
  - `HOLDER_DURABLE_TRUST=off` stops all three reads.
- **Boot hydration** (M1, `holder_hydrate.rs:635`, called from `holder_stream.rs:4904`):
  - Tries to restore a token's holder book from `pulse.holder_book_meta` and `holder_state` instead of walking RPC.
  - It needs a `complete` meta row with matching arming. In 7 days it was never satisfied.
  - `holder_book_downgrades_total` is ~1.69 M over 7 days, so books are marked incomplete again soon after they complete (U2).
  - A smaller share of M1 comes from the Holders tab durable-top read (`http_server.rs:6698`).
- **M3:**
  - The sticky supply resolver (`holder_meta_sticky.rs:254`) is a write-side guard; its misses are memoized, but the memo is lost on restart.
  - The newest snapshot row (`holder_snapshot_read.rs:279`; `cohort_backfill.rs:6526`, `:6692`) runs every 30 s for each visible card missing top-10 %, with no memo for "no row". It fills holders, top-10 % and dev %, which users see.

---

## 4. What must stay exact (invariants)

1. F1 and F2 must see every transfer of the token. A bound may only remove days before the token existed.
2. Nothing users or bots see may change from switching off a lane whose output nobody consumes.
3. Holder books served to users stay the live (RAM or RPC-walk) book until a durable book is proven complete and in agreement (that is the trust pass's question; its answer today is "not yet").

---

## 5. Options, ranked

### 5.1 Phase 1: bound F1 and F2 at the token's creation (PROPOSED, code)

- Add `block_time >= floor` to both, where `floor` = the existing `ch_bounds::creates_floor` (create time) minus one day, falling back to the rollup floor. Where neither exists, the read stays unbounded as today.
- **Exact:** a token has no transfer before it exists. On a live statement the result was identical (§2.3).
- **Cost (ESTIMATE):** 93 % of calls are on tokens < 48 h old and read ~2-21 parts. **0.96 → ~0.05-0.1 TB/day.**
- This is the same pattern as issue 6 (`landed_sql`) and issue 7 (`candles_1m`). A shared helper for "a token's first possible day" serves all three.

### 5.2 Phase 2: switch the shadow trust pass off (PROPOSED, configuration)

- Set `HOLDER_DURABLE_TRUST=off`.
- **Exact:** nothing consumes the verdict (0 dev % filled in 7 days; the trust lane gauge is 0).
- Its one result is already recorded here: the stored book disagrees with the live count by more than 10 % for ~half of the books it would trust. Re-enable it in shadow for a bounded window only after U2 is fixed.
- **Saving: ~0.9 TB/day.**

### 5.3 Phase 3: stop boot hydration until it can succeed (PROPOSED, configuration, then a fix)

- Set `HOLDER_HYDRATE=0`.
- **Exact:** in 7 days it never hydrated; every attempt already ends in the RPC walk, so behaviour is unchanged.
- **Saving: ~0.3 TB/day** (the Holders tab share of M1 stays).
- The real fix belongs to the holder-book owner (U2): why books are downgraded (~1.69 M downgrades in 7 days), so that `complete` holds and hydration can work.

### 5.4 Phase 4: memoize "no snapshot row" per token until a snapshot write (PROPOSED, small)

- Covers the 21 K `no_row` reads a day.
- **Exact** if the memo is cleared when that token's snapshot is written.
- **Saving:** ~0.1 TB/day.

### 5.5 Rejected

- **Lengthen F1's 20 s cache:** shows stale holder flows.
- **Drop the flow columns:** user-facing.
- **Re-partition `pulse.transfers` by month:** a 45 GiB rewrite; the bound gets the same effect.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Kind | Depends on |
|---|---|---|---|
| 1 | Creation-time bound on F1/F2 (shared "first possible day" helper) | one PR to dev | nothing |
| 2 | `HOLDER_DURABLE_TRUST=off` | manifest change (Anand's hand step) | nothing |
| 3 | `HOLDER_HYDRATE=0`; then the downgrade cause (U2) for the holder-book owner | manifest change; separate fix | nothing / U2 |
| 4 | "no snapshot row" memo with write invalidation | small PR | nothing |

---

## 7. Expected effect (ESTIMATE from 10-16 rates)

| | 10-16 | After 1 | After 2 | After 3 | After 4 |
|---|---:|---:|---:|---:|---:|
| F1 + F2 | 0.96 | ~0.08 | ~0.08 | ~0.08 | ~0.08 |
| Trust pass (O1, O2, M2) | ~0.91 | 0.91 | 0 | 0 | 0 |
| M1 | 0.30 | 0.30 | 0.30 | ~0.05 | ~0.05 |
| M3 | 0.15 | 0.15 | 0.15 | 0.15 | ~0.05 |
| **Total** | **~2.33 TB/day** | ~1.45 | ~0.55 | ~0.3 | **~0.2** |

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **P1.** F1/F2 read every day partition of `pulse.transfers` for a token, including tokens created hours earlier (§2.3, §2.4).
- **P2.** The shadow trust pass has run without a consumer or an end condition, ~0.9 TB/day.
- **P3.** Boot hydration has 0 successes in 7 days and still runs ~116 K times a day.
- **P4.** Holder books are downgraded ~1.69 M times in 7 days (U2), which is why `complete` never holds long enough to hydrate or be trusted.
- **P5.** The snapshot "no row" result is not memoized.

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Whether any F1/F2 call is for a token with transfers before its create row (address reuse, a create row written late) | One bounded check over a day of F1 tokens: `min(block_time)` in `pulse.transfers` vs `creates.block_time`; expected none earlier |
| U2 | Why holder books are downgraded so often (and so never stay `complete`) | Code of `clear_holder_complete` callers plus `holder_book_downgrades_total` by reason; for the holder-book owner |
| U3 | The cost of F1 for the 7 % of calls on older tokens after phase 1 | After-numbers |
| U4 | Whether anyone plans to read the shadow trust counters before phase 2 | Ask the holder-book owner; nothing in code or dashboards reads them (code map) |

---

## 10. Product decisions (genuine, for Anand)

None. Phases 2 and 3 switch off lanes with no consumer and 0 successes. They are manifest changes, which are Anand's hand steps.

---

## 11. Rules for working on this issue

- Correctness first (C1). The bound must cover every transfer. Switching a lane off must not change anything users or bots see.
- Do not ask Anand to choose an implementation that code, metrics or production can answer.
- **Production is read-only:**
  - ClickHouse: `evidence/09-holders/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
  - Read `pulse.transfers` (458 M rows) only by `mint =`.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to 19171, `evidence/09-holders/pq.sh`, filter `namespace="trenchers"`, stop the port-forward after.
- Never read or print secrets (`trenchers-secrets` is off limits).
- Code: read-only at the deployed tag via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`. Never checkout, pull, fetch or modify that repo, and never `cd` into it inside a command that writes files. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-17: research (read-only).
  - F1 bounded read proven identical on a live statement; token ages measured.
  - Trust-pass shadow status and hydration's 0 successes confirmed in counters and code (the workload map's REMOVE and FIX UPSTREAM verdicts still hold; correction: trust verdicts are now mostly `trusted`, but half of those disagree with the live count).
  - The code map was written by a sub-agent and checked against the deployment env.
