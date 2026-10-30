# Issue 9 · Holder reads: undated transfer scans, a shadow pass nobody reads, and a hydration that never succeeds
**Linear:** [TRE-7174](https://linear.app/trenchersai/issue/TRE-7174) (related: TRE-6770 issue 6, TRE-7079 issue 7)

**Status 2026-10-25: BUILDING (Anand said go; test on production).** Four branches in my own clone `/home/anand/TrenchersAI/st-wt-transfers-v2` (+ worktrees `st-wt-holder-p2/p3/p4`), one PR to dev each: phase 1 st#3949, phase 2 st#3950, phase 3 st#3951, phase 4 st#3952 (opened 10-25; Greptile and CI run on GitHub, Anand asked not to run locally):
- **2026-10-30 07:02Z: final docs PR st#4123 merged (3aa2f855d): st-indexerd.md and the rebuild runbook record the production results.** Nothing is left on issue 9 except TRE-8628 (cleanup, due 11-05 / 11-11).
- **2026-10-30 06:30Z: CLOSED (TRE-7174 Done).** Phase 4b live: st#4090 (code, dev 10-28) + st#4096 (prod flag "1", merged 10-29 09:13Z), prod switched 2026-10-29 ~12:00Z. Live `pulse.holder_snapshots` = 256-row granules; live and `holder_snapshots_prev_g8192` equal on every pre-switch row (1,707,775 rows, 604,783 mints, all-column digest 14143231550483960703) (MEASURED). Snapshot newest-row read (hash 7518957546531772271): 35,888 -> 801 rows/call, 193 GB/day -> ~4 GB/day (MEASURED, 24 h before vs 18 h after). Issue 9 readers, 10-29 12:05Z..10-30 06:05Z (MEASURED, per-day ESTIMATE): holder_meta 82 GB/day, holder_state_owners 4.9, terminal_holder_flows 2.2, terminal_holder_fanout 0.6, holder_book_meta_lookup ~0; **total ~0.09 TB/day vs 2.33 on 10-16 (~26x), under the 0.2 target.** Cleanup TRE-8628 (drop `transfers_v2` on/after 11-11; flag off + drop `holder_snapshots_prev_g8192` on/after 11-05). Staging 10-28 14:39Z: 1,214,753 rows equal, 2.5 s.
- **2026-10-28 ~12:50Z: phases 1-3 PASS, phase 4 MISSED, phase 4b BUILDING.** All PRs (#3949/#3950/#3951/#3952/#4020) live in prod (st-indexerd d5ae7232d, later pods to fb9d7bddd). Disk P20 -> P30 (1 TiB) online 10-28.
  - Phase 1: rebuild copied 189/189 chunks, 515,101,652 keys, every fingerprint equal; delta 3,113,285 = 3,113,285; swap 10:58:30Z, catch-up 0 missing. `pulse.transfers` = month layout, 114 parts / 35 partitions / 35.2 GiB (old day table, 4,124 parts / 50.9 GiB, kept as `pulse.transfers_v2` until ~11-11, then `drop-old`). 1 h after: `terminal_holder_flows` 11.48 -> 0.008 M rows/call, `terminal_holder_fanout` 11.49 -> 0.010 M (MEASURED).
  - Phases 2-3 (24 h from 10-27 13:00Z): lanes `holder_durable_observe` / `holder_hydrate` = 0, verdicts 0, M2 0 calls, M1 20 calls (0.06 GB), `holder_state_owners` 536 GB/day (10-26) -> ~5 GB/day (residual is a non-trust caller) (MEASURED).
  - Phase 4 MISSED: M3 snapshot newest-row read (hash 7518957546531772271) ~125 K calls/day, ~0.24 TB/day (ESTIMATE from 12.7 h). Memo 84 hits vs 8,169 no_row reads on the pod since 11:11Z. Cause: 9,606 calls hit 9,547 mints in 77 min (99.5% asked once), so a per-mint TTL memo cannot hit; indexerd restarted 5x on 10-28 (MEASURED). Each call reads ~35 K rows: 10 parts x one 8,192-row granule (`ReplacingMergeTree(ts) ORDER BY (mint, ts)`, 1.7 M rows, 522 MiB, 602 K mints).
  - Phase 4b: `pulse.holder_snapshots` 256-row-granule re-layout behind `CH_HOLDER_SNAPSHOTS_RELAYOUT` (wallet_links protocol), staging first. ESTIMATE ~0.24 -> ~0.01-0.02 TB/day. Issue 9 total today ~0.3 TB/day (from 2.33 on 10-16); after 4b ~0.06.
  - Split out: `cohort_rederive` coverage probe -> TRE-8432 (issue 5 owns it).
- **2026-10-26 15:52Z (TRE-8130):** research says do NOT serve dev% from the book (167 calls/day, 0.004 % of Helius). Cleanup PR st#4020 → dev (head e22333a8b) deletes the serving path, keeps shadow + F-123 counter; merges after st#3950. Doc: `tre-8130-durable-trust.md` §7.
- **2026-10-27 16:50Z:** #3949 LIVE prod (indexerd 5fd92a97d). LAB PASS on staging CH (757,121 keys, every chunk fingerprint equal; swap 0 missing; rollback 0 missing; staging back on day layout). PROD REBUILD BLOCKED: hot disk 102 GiB free < 126 GiB floor (MEASURED, falling 155 → 144 → 102 GiB over 10-25..27); rollup ConfigMap not yet applied (Anand).
- **2026-10-26 12:30Z:** the main promotion st#3994 deployed at 11:24Z (rev 319, image 5deb9d73b) and reset `HOLDER_DURABLE_TRUST` to `shadow` (phase 2 OFF again, ran 10:10-11:24Z). `HOLDER_HYDRATE=0` survived (the manifest does not set it). Fix: merge st#3950 + st#3951 and promote. Phase 2 is a cost stop only; the durable-trust goal (serve dev% from the book, retire ~347 K Helius credits/day) moved to **TRE-8130**, after holder ledger v2. st#3949 / st#3952 merged with dev and re-pushed (53826e4e4 / 94e86e872): the earlier lint + test-shard failures came from a stale dev merge.
- **Phase 1** `feat/transfers-month-layout` (f76721030 + 8af512f7f): month-layout support in the indexer (old-lane parts guard probes day OR month id; J9 expands month partitions into days), repair/arm scripts and the partition-age rollup accept month ids, and the owner-run rebuild tool `scripts/transfers-month-rebuild.sh` + runbook `docs/runbooks/transfers-month-rebuild.md` + fake-ClickHouse flow test. Read-only `plan` phase run on prod: 35 months, 160 chunks, 170 GiB hot free, columns as expected; v2 DDL and every tool SQL parse on 24.8 (`formatQuery`). Greptile P1 (partial chunk plan) fixed.
- **Phase 2** `ops/holder-trust-off` (e182affa5): `HOLDER_DURABLE_TRUST: "off"`. Re-checked 10-25: trust mode gates only the reconciler's read pass; `holder_state` writes are `HOLDER_DURABLE_WRITE` (default on), so the new listed-holders rows (a2f458028) are unaffected.
- **Phase 3** `ops/holder-hydrate-off` (cf329b769): `HOLDER_HYDRATE: "0"`. 10-25: 0 hydrated of ~650 K in 7 days (evidence 53).
- **Phase 4** `perf/holder-snapshot-no-row-memo` (d5e454a75): the no-row memo, with a 900 s arm delay so rows from another process (deploy overlap, log replay) cannot be hidden.
Production writes (the rebuild phases, manifest applies, merges) are Anand's.

**2026-10-25 ~10:10Z: phases 2 and 3 LIVE in production by hand (Anand chose "set env on prod now").** `kubectl set env deploy/st-indexerd -c st-indexerd HOLDER_DURABLE_TRUST=off HOLDER_HYDRATE=0` (was `shadow` and unset). Rollout from revision 316 (pod `st-indexerd-68f8864655-v2d29`) to new pod `st-indexerd-9f7bcc847-78l8m`. It is Ready with 0 restarts and 0 ERROR lines in its first 10 minutes; its WARN lines are the usual boot ones. Its env is verified (MEASURED). The image is unchanged (`e33aaefade3d`). **The cluster now DRIFTS from main** until st#3950 and st#3951 are merged and promoted. To roll back: `kubectl set env deploy/st-indexerd -c st-indexerd HOLDER_DURABLE_TRUST=shadow HOLDER_HYDRATE-`. Post-ship checks are in `solving/solved-todo-later.md`.
- **Greptile round 1 (10-25), all fixed and pushed, each awaiting re-review.** st#3949 `183793226`: `drop-old` needs a checked swap; swap and rollback resume without a second exchange; a key-by-key payload check. st#3952 `d2ab2f583`: the memo's read ticket, a pending set and a flush stamp, and a stand-down during write-log replay. All 5 threads have replies and are left open.
- **Seen, not ours (old build, before the change):** `holder-backfill: candidate read failed`, a SYNTAX_ERROR (Code 62) at `max_threads`. It fails 12 times an hour, for at least the last 12 hours (MEASURED, `system.query_log` ExceptionBeforeStart). This is issue 5's lane (holder/cohort backfill); not investigated.

**Status:** RESEARCH DONE 2026-10-17; RE-CHECKED and U1/U2/U4 SETTLED 2026-10-18 (§13, read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase. **2026-10-20: §14 supersedes phase 1 entirely.** The creation-time floor (§5.1, §13.5) is REJECTED by Anand: it only helps young tokens. The ideal fix is to rebuild `pulse.transfers` in the layout ClickHouse needs (month partitions, merged before the cold tier), so every token's read is cheap whatever its age. Paused: "we will come later on this". Read §14 first. **2026-10-21: the full plan after a review of every ClickHouse feature is `tables/transfers-rebuild-plan.md` (bloom index on mint, month partitions, cold move after merge, mint-range copy, ingest_time delta, EXCHANGE); it supersedes §14.4-§14.8 where they differ. Also found: the issue 5 `cohort_rederive` sweep reads 20-25 TiB/day from this table (plan §7).**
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

- Add `block_time >= floor` to both. **Superseded 2026-10-18 by §13.5:** `floor` = the LOWER of `ch_bounds::creates_floor` and the rollup floor, minus one day, and only when both exist; otherwise unbounded as today. The create row alone dropped real transfers for 2 of 107 tokens (§13.2).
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
- ~~**Re-partition `pulse.transfers` by month:** a 45 GiB rewrite; the bound gets the same effect.~~ **WRONG, corrected 2026-10-20:** the bound only helps young tokens; the re-layout fixes every token and is now the recommended phase 1 (§14). 48 GiB once is small.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Kind | Depends on |
|---|---|---|---|
| 1 | ~~Creation-time bound on F1/F2~~ REJECTED 2026-10-20; now: rebuild `pulse.transfers` (month partitions, merged before cold), see §14 | schema step, lab run first | nothing |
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
- **P4.** Hydration is attempted where it cannot succeed: in steady state it reads the exit downgrade of an earlier subscription (§13.3). (Reworded 2026-10-18: the ~1.69 M downgrades in 7 days are by design, one per bootstrap drain plus one per exit, not the defect.)
- **P5.** The snapshot "no row" result is not memoized.

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Whether any F1/F2 call is for a token with transfers before its create row (address reuse, a create row written late) | **SETTLED 2026-10-18 (§13.2): YES, 2 of 107.** The create row alone is unsafe; the lower of create and rollup had 0 of 107 |
| U2 | Why holder books are downgraded so often (and so never stay `complete`) | **SETTLED 2026-10-18 (§13.3):** by design, one per bootstrap drain plus one per exit; hydration reads the exit downgrade. Residual: why 0 hydrated even across rolling deploys (UNKNOWN, not needed for phase 3) |
| U3 | The cost of F1 for the 7 % of calls on older tokens after phase 1 | After-numbers |
| U4 | Whether anyone plans to read the shadow trust counters before phase 2 | **SETTLED 2026-10-18 (§13.4):** no dashboard, no recording rule; one alert reads only the breaker gauge |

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
- 2026-10-18: live re-check on the full day 10-17; U1, U2, U4 settled; phases 1-4 specified exactly (§13). U1 changed the phase 1 floor rule.
- 2026-10-20: Anand rejected the floor (it only helps young tokens). Root cause measured: 2,985 tiny parts from daily partitions frozen on a no-merge cold tier. New phase 1 = rebuild the table (§14). F1+F2 reached 2.28 TB on 10-19. Paused by Anand.

---

## 13. Re-check and settled unknowns (2026-10-18 ~14:30-15:20Z, read-only)

**Deployed now:** st-indexerd and st-api `a015b61d0` (rollouts 10-18 13:00Z and 14:59Z; 1 replica, RollingUpdate maxSurge 1). Since `f16360f82` only two holder files changed, both removing unused functions (`holder_meta_sticky::restored_rows`, `holder_stream::holder_suspicion_epoch`). The code map's lines still hold. `a015b61d0` is not in the shared `solana-terminal` clone; it was read with `git show` from `st-wt-counters-exact` (read-only). Plain env unchanged: `HOLDER_DURABLE_TRUST=shadow`, `HOLDER_GPA_PAGINATED=1`, `HOLDER_HYDRATE` unset (default on). (MEASURED, `kubectl get deploy`.)

### 13.1 Live state, full day 10-17 (MEASURED, `40-recheck-1017.txt`, `41-prom-recheck-1018.txt`)

| | Statement | 10-16 calls | 10-17 calls | 10-16 GB | 10-17 GB | 10-17 rows/call |
|---|---|---:|---:|---:|---:|---:|
| F1 | flows, main form | 1,260 | 1,254 | 611 | 629 | 9.31 M |
| F1 | flows, second form | 197 | 193 | 94 | 98 | 9.36 M |
| F2 | fan-out (6 hashes > 5 GB) | 524 | 397 | 255 | 197 | 9.2-9.4 M |
| O1 | trust: owners per mint | 2,828 | 2,875 | 318 | 372 | 2.1 M |
| O2 | trust: (mint, owner) balances, many hashes | ~2,800 | ~2,870 | ~450 | ~525 | 1-2.7 M |
| M2 | trust: meta batch | 2,854 | 2,880 | 138 | 91 | 0.54 M |
| M1 | meta, one mint (hydration) | 114,943 | 108,416 | 304 | 187 | 0.03 M |
| M3 | snapshot newest row | | 47,943 | | 88 | 0.03 M |
| M3 | sticky supply (2 hashes) | | 22,629 | | 55 | 0.03-0.07 M |
| | **All holder shapes** | | | **2,320** | **2,241** | |

- All reads: 40.8 TB on 10-16, **70.7 TB on 10-17**, 42.3 TB on 10-18 to 15:12Z. Holder share 10-17: 3.2 %.
- **10-18 is running higher:** 1.82 TB in 15.2 h, ~2.9 TB/day pace. F1 0.80 TB and F2 0.28 TB so far (~1.27 and ~0.43 TB/day pace).
- A new `holder_book` shape on 10-18: 8,105 calls, 6 GB. Negligible.

| Counter, 24 h to 10-18 00:00Z | 10-16 (24 h to 10-17) | 10-17 (24 h to 10-18) |
|---|---|---|
| hydrations `hydrated` | 0 (7 d: 0) | **0 (7 d: 0)**; also 0 in the 3 h covering today's two rolling deploys |
| hydrations `not_complete` / `no_meta` | 67,048 / 47,959 | 62,250 / 46,000 |
| trust verdicts `trusted` / `not_complete` / `epoch_mismatch` | 57,068 / 27,498 / 5,211 | 56,753 / 28,959 / 4,985 |
| count divergence `agree` / `within_10pct` / `diverged` | 2,086 / 27,738 / 27,796 | 1,837 / 29,461 / 26,211 |
| `dev_filled` | 0 (7 d: 0) | **0 (7 d: 0)** |
| snapshot hydrates `no_row` / `filled_count` / `filled_top10_only` | 21,186 / 5,069 / 1,737 | 30,026 / 12,917 / 4,932 |
| book downgrades `queued` / `dropped` | | 230,198 / 0 (7 d: 1,679,039 / 0) |
| lane gauges | observe 1, trust 0, hydrate 1 | same |

Nothing in §2 changed direction. M1 bytes fell 304 → 187 GB at the same call count (rows per call 0.05 → 0.03 M; INFERRED: merges of `holder_book_meta`).

### 13.2 U1 settled: the create row alone is NOT a safe floor for transfers (MEASURED, `43-u1-floors.txt`)

Every distinct token in F1/F2 calls on 10-17 (135). Per token: `min(block_time)` and `count()` from `pulse.transfers WHERE mint = ?` (one read each, EXPLAIN ESTIMATE 1,179 parts / 8.85 M rows, measured 447 MiB; USDT refused by the 20 M-row guard, not probed). Floors: `pulse.creates` `min(block_time)` and `pulse.mint_daily` `min(day)`.

| Floor (minus 1 day) | Tokens it applies to | Tokens with a transfer below it |
|---|---:|---:|
| `creates` alone | 107 | **2** |
| `creates`, else rollup (the chain as first proposed) | 110 | **2** |
| `mint_daily` first day | 110 | 0 |
| **lower of `creates` and `mint_daily`, both required** | 107 | **0** |

- The two: `A7bdiYdS…` (create rows `meteora_damm_v2_native` + `orca_native`; first transfer 782 h before the create) and `DezXAZ8z…` (BONK, `meteora_damm_v2_native`; 1,579 h before). Both are pool-native creates that date a later pool, the same class issue 7 found for candles (07 §13.4).
- Why the create row moves: `pulse.creates` is `ReplacingMergeTree(block_time) ORDER BY mint` (MEASURED, `system.tables`), so a merge keeps the row with the HIGHEST `block_time`, the latest pool-opening create. `min(block_time)` sees the birth only until the merge.
- 24 of the 134 tokens had **no transfers at all**; their reads return nothing and cost 9 M rows each.
- `trader_agg_floor` (`terminal/traders.rs:1159-1199`) already uses exactly the safe rule for the same reason ("lower of two independent sources, none unless BOTH answer"; Greptile on #2811).
- The rollup floor answers in production: `st_indexer_rollup_answer_total{read="earliest_floor"}` 24 h: `ok` 2,463, `zero_unanchored` 48, `gate_closed` 0 (MEASURED).

**Consequence:** the rule in §5.1 and in the brief ("creates_floor, falling back to the rollup floor") would have dropped real transfers for 2 of 107 tokens. Phase 1 uses the lower of both, and stays unbounded unless both exist (§13.5).

### 13.3 U2 settled: why books are downgraded, and why hydration cannot succeed (MEASURED code at `a015b61d0`; `42-u2-self-downgrade.txt`)

- `st_indexer_holder_book_downgrades_total` has **no reason label**, only `outcome` (`queued` 230 K/day, `dropped` 0). "By reason" has to come from the code.
- `Registry::clear_holder_complete` (`registry/mod.rs:12271`) has two production callers, both in `holder_stream.rs`:
  1. `:4024` a mint **leaves** the subscription after its exit grace (900 s, `:423`): its book would be complete but stale.
  2. `:4199` **every** mint drained into the bootstrap queue (set entry, reconnect, failed retry) is cleared **before** its bootstrap ("bootstrap-then-complete").
- Each writes `{complete 0, boot_epoch 0}` to `holder_book_meta`. Bootstraps were 173 K on 10-17 (`holder_bootstrap_outcome_total`), so 230 K downgrades ≈ one per bootstrap + ~57 K exits (INFERRED). **This is correct by design, not a defect.** P4 is reworded: downgrades are not the cause.
- Hydration runs only for the first book per process (`first_book`, `holder_stream.rs:4889`). Of 79 hydration reads whose earlier meta row survived merges (sample, last 2 h): **72 read `{complete 0, boot_epoch 0}`, 7 read `complete 1`, none was written in the 60 s before the read, median age 59 h.** So in steady state hydration reads the exit downgrade of an earlier subscription. It must decline there, and it does.
- The module says hydration is meant to fire on a rolling deploy (`holder_hydrate.rs:114-118`). Two rolling deploys today still gave 0 hydrated. Why: **UNKNOWN**; INFERRED candidate: the new pod's own drain (`:4199`) writes `complete 0` for each entering mint before the bootstrap worker reads. Phase 3 does not depend on it: whatever the cause, 0 successes in 7 days including 6 rollouts.

### 13.4 U4 settled: nothing reads the trust counters (MEASURED, `45-u4-consumers.txt`)

- PrometheusRules: one alert, `HolderDurableBreakerOpen` (`st_indexer_holder_durable_breaker_open == 1` for 10 m). No recording rule.
- Grafana (cluster pod DB and dashboard configmaps): no panel uses any `st_indexer_holder_durable_*` or hydration series. Ops box: no Grafana; `trenchers-ops`: no reference.
- Code: `trust_mode()` is read only at `holder_reconciler.rs:424`. With `off`, no client is built, the breaker stays 0 and the alert cannot fire, which is expected for a lane that does not run.

### 13.5 Phase 1, exactly (REJECTED 2026-10-20, kept for the record; see §14)

**Files and functions.**
- `crates/st-indexer/src/ch_bounds.rs`: move `trader_agg_floor` and `lower_floor` out of `terminal/traders.rs` (`:1159-1214`) as the shared helper:
  - `pub(crate) async fn first_possible_floor(ch, mint) -> Option<LifecycleFloor>`: `creates_floor` and `mint_daily::earliest_floor_with_deadline` read **concurrently**; `None` unless both answer; the lower of the two, edge by edge. Body unchanged from `trader_agg_floor`.
  - `pub(crate) fn first_possible_day_predicate(floor: Option<LifecycleFloor>) -> String`: `" AND block_time >= toDateTime64('<UTC day start of floor.block_time_unix − 1 day>', 3, 'UTC')"`, or `""` for `None`.
  - `traders.rs` calls the moved function; its SQL and behaviour do not change (its tests stay as pins).
- `crates/st-indexer/src/terminal/holder_flows.rs`:
  - `build_holder_flows_sql(in_list, floor_pred)` and `build_fanout_sql(senders, ranges, floor_pred)` append the predicate after `mint = ?`.
  - `read_flows` (`:871`) resolves the floor once per read and passes it to both. A failed or missing floor is `None`: the read runs exactly as today (unbounded is today's behaviour, so it is never wrong).
  - Flag `HOLDER_FLOWS_FLOOR` (default **off**, `ch_bounds::parse_flag`): off renders today's SQL byte for byte.
  - Shadow check: reuse `ch_bounds::ShadowSampler` (permille + daily cap, e.g. 50/day ≈ 22 GB): the sampled read also runs unbounded and compares the folded result; a disagreement counts and trips the floor off for the process (the existing guard pattern). Metric `st_indexer_holder_flows_floor_total{outcome=bounded|unbounded_no_floor|shadow_agree|shadow_diverged}`.
  - The module doc's "No time floor" paragraph (`:63-65`) is replaced: the card age is still never used; the floor comes from two chain sources and needs both.
- **Why per read and not cached:** the flows answer itself lives only 20 s and is never stored, so a floor that moves earlier (a history walk adds older trades) is picked up by the next read. Cost: ~4.5 MB per read (`creates_lookup` 4.1 MB, `mint_daily` 0.4 MB, MEASURED 10-17), ~7 GB/day.

**Tests (pins).**
1. Off: both SQL strings equal today's text exactly.
2. On with a floor: both contain the predicate once, at the day start one day before the lower floor; a create at 00:00:00.000 and at 23:59:59.999 both land a full day inside.
3. The lower floor wins: fixture of the `DezXAZ8z…` shape (create row 66 days after the first trade day) bounds at the rollup day, not the create.
4. One source missing, or a lookup error: no predicate (mutation test: a chain fallback to either source alone fails this test).
5. F2's slot ranges always lie above the floor (ranges come from F1 receipts, which are inside the floor; the neighbour bucket is 300 slots).
6. `traders.rs` floor tests unchanged and green after the move.

**Why it keeps the invariants.**
- Invariant 1: a transfer of a token cannot precede its birth. The floor is below the birth unless BOTH sources are late at once (a replaced create AND no trade within a day of the first transfer). Measured 0 of 107 (§13.2); the shadow sampler watches it live.
- No user-visible change other than speed: same rows, same columns, same 20 s cache, same shed path.

**Effect (ESTIMATE, `44-calls-per-mint-1017.tsv`, bytes scaled by the share of the 909 day partitions at or after each token's floor):** F1 726 → ~22 GB, F2 197 → ~11 GB on 10-17 (1,418 of 1,447 F1 calls and 377 of 397 F2 calls get a floor; 1,356 / 351 span ≤ 3 days). **~0.92 → ~0.04 TB/day** plus ~7 GB of floor lookups; at the 10-18 pace ~1.7 → ~0.07 TB/day. The measured single-token case was 1/81 (§2.3).

**Reuse by issues 6 and 7 (MEASURED status, so the claim is honest):**
- Issue 6 no longer needs it: the landed check was replaced by writer commit receipts (live 10-17, 0 landed reads).
- Issue 7 closed its candle-bound PR (st#3571, unmerged) in favour of the `mint_daily.high` column. Its bound was `mint_daily` ∪ summary first day, never `creates` (candles come only from trades). If a bounded candle read returns, it should call the rollup half of the helper, not the create half.
- So the helper's real second user today is Top Traders (`trader_agg_floor`, moved, not duplicated). Any later "named the token, not the day" read on `pulse.transfers` takes `first_possible_floor`; any on a trade-derived table takes the rollup floor.

**Before building, one more read (recommended):** repeat §13.2 for 7 days of F1/F2 tokens but only those at risk (a native-venue create row, more than one create row, or no create row): a few dozen tokens, ~20 GB. Launchpad-born tokens (110 of 135 were `pump.fun`) create and first trade in the same transaction (INFERRED).

### 13.6 Phases 2 and 3, exactly (PROPOSED; Anand's manifest hand steps)

`k8s/frankfurt/apps/st-indexerd.yaml`, the env block at `:465-488` (the comment above `HOLDER_DURABLE_TRUST` should say why it is off: 0 dev % filled in 7 days, half the trusted books disagree by > 10 %, no consumer; see this file):

```yaml
            - name: HOLDER_DURABLE_TRUST
              value: "off"
            - name: HOLDER_HYDRATE
              value: "0"
```

Both lines can ship in one rollout (one indexer restart); each has its own after-check.

| After | Watch (24 h) | Expected |
|---|---|---|
| Phase 2 | `st_indexer_lane_enabled{lane="holder_durable_observe"}` | 0 |
| | `holder_state_owners` calls; M2 hash `6861338784830780276` | 0 (from ~5,750 and 2,880/day) |
| | `holder_durable_verdicts_total` | flat |
| | dev % lane: Helius `getTokenAccountsByOwner` on `holder_reconciler`, cards with `dev_pct` | unchanged (the pass never served) |
| Phase 3 | `st_indexer_lane_enabled{lane="holder_hydrate"}` | 0 |
| | M1 hash `13144923561936856657` | ~108 K → < 1 K/day (the Holders-tab durable read stays) |
| | `holder_bootstrap_outcome_total` mix; `getProgramAccountsV2` on `holder_book` | unchanged (every bootstrap already walks) |
| | `holders_book_source_total` | unchanged |

Saves (10-17): phase 2 ~0.99 TB/day (O1 372 + O2 ~525 + M2 91 GB); phase 3 ~0.19 TB/day.

### 13.7 Phase 4, exactly (PROPOSED; small PR on go)

- `cohort_backfill.rs`: a process-local "no snapshot row" memo, `mint → expires_at`, TTL 600 s (the snapshot writer's per-(mint, source) 10-minute gate), capped (clear on full, like the sticky memo). `hydrate_holder_snapshot` (`:234`) returns `NoRow` from the memo without a read, and counts it (`outcome="no_row_memo"`).
- **Invalidation:** both production writers of `holder_snapshots` clear the mint first: `holder_reconciler.rs` `maybe_send_holder_snapshot` (`:2379-2399`) and `registry/mod.rs` `write_recompute_holder_snapshot` (`~:27909`). One helper used by both, so a third writer cannot forget it.
- **Exact because:** inside one process every snapshot write passes through those two sites, and the writer has already put the same values on the card, so the sweep's `top10_pct.is_none()` gate stops asking anyway. Across processes (a deploy overlap) the TTL bounds a missed row to 10 minutes, during which the card shows what it shows today before its RPC reconcile.
- Saves ~30 K of ~48 K reads/day, ~0.05 TB/day (ESTIMATE).

### 13.8 Open risks and what settles each

| # | Risk / unknown | Settled by |
|---|---|---|
| R1 | A token whose create row was replaced AND whose first trade is > 1 day after its first transfer (both floors late) | The 7-day at-risk probe (§13.5) before the PR; the shadow sampler after; `shadow_diverged` must stay 0 |
| R2 | Older tokens (no floor, or a floor far back) keep most of their cost (U3) | After-numbers: F1 calls with `unbounded_no_floor`; 29 F1 + 20 F2 calls on 10-17 |
| R3 | Rollup floor `Unavailable` for newborns before their first trade fold | `rollup_answer_total{read="earliest_floor"}` (48/day today); those reads stay unbounded, never wrong |
| R4 | Why hydration fails even across rolling deploys | Not needed for phase 3; for the holder-book owner: outcome mix in the 10 min after a deploy with the drain clear moved after the hydration read in a test build |
| R5 | The breaker alert becomes inert with phase 2 | Expected; remove or keep, no signal is lost |

### 13.9 Recommendation and cost of delay

1. **Phases 2 and 3 first**, in one manifest change: no code, already proven to have no consumer and 0 successes, ~1.2 TB/day. Each day of delay costs **~1.2 TB**.
2. **Phase 1 next** (one PR, flag off, then flip): ~0.9 TB/day at the 10-17 rate, ~1.6 TB/day at the 10-18 pace. Each day of delay costs **~0.9-1.6 TB**. It needs the 7-day at-risk probe (one read session) and the review cycle, so it cannot ship as fast as a manifest line.
3. **Phase 4** last: ~0.05 TB/day.

After all four: ~2.24 → ~0.15-0.2 TB/day (ESTIMATE, 10-17 rates).

---

## 14. The ideal fix: change the table, not the query (2026-10-20, Anand's direction; PROPOSED, discussion only)

> 2026-10-21: superseded in detail by `tables/transfers-rebuild-plan.md` (feature review, evidence 47-51).

**This section replaces phase 1 of §5.1 and §13.5 (the creation-time floor). The floor is REJECTED.** Phases 2, 3 and 4 are unchanged (§13.6, §13.7). Nothing is built; Anand: "we will come later on this".

### 14.1 Why the floor was the wrong fix

Anand, 2026-10-20: "these kind of things we have to never do ... token can born 2 year ago then we have to read from that day ... we are using clickhouse and clickhouse is for optimal read."

- **It only helps young tokens.** The floor says "skip the days before the token existed". A token born 2 years ago still reads ~700 day partitions. Today 93 % of calls happen to be on young tokens, so the floor looks good on today's mix, but the cost of any old token stays exactly as bad.
- **It patches the query around a bad layout.** CONTEXT §2.3: never tune today's query on today's schema. The read is slow because of how the table is stored (§14.2), not because of what the query asks.
- **It adds risk and moving parts.** Two extra lookups per read, a correctness trap (U1: the create row can move later after a merge, which cut real transfers for 2 of 107 tokens), and a shadow sampler to guard it.
- **Rule for the whole program** (written into `CONTEXT.md` §2): never make a per-token read cheaper by bounding it to the token's birth. A per-token read should cost about the size of that token's data, whatever its age. Fix the layout, or keep the answer as state.

### 14.2 The real cause: one table split into ~3,000 tiny pieces (MEASURED 2026-10-20, `evidence/09-holders/46-transfers-layout.txt`)

| `pulse.transfers` | Value |
|---|---|
| Size | 47.96 GiB, 492 M rows, days 2023-08-16 → 2026-10-20 |
| Partition key | `toYYYYMMDD(block_time)`: **one partition per day, 911 partitions** |
| Parts | **2,985**; **2,733 hold fewer than 100 K rows** |
| On the cold tier (`blob`) | 2,841 parts, 880 day partitions, 38.1 GiB, ~133 K rows per part |
| On the hot disk (`default`) | 146 parts, 31 day partitions, 9.9 GiB |
| Cold volume setting | `prefer_not_to_merge = 1`: **parts on blob never merge** |
| Sort key | `(mint, slot, signature, event_index)`, granularity 8192 |

How a read by token works in ClickHouse, and why it costs 9 M rows:
- ClickHouse keeps rows sorted by `mint` **inside each part**. To find a token it opens every part that could hold it and reads at least one block of 8,192 rows from each, even when the token has no row there.
- With ~3,000 parts that is millions of rows for every single token. Measured: the sample token read 9.37 M rows for a 9-row answer (§2.3); **24 of 134 tokens with no transfers at all still cost 9 M rows each** (§13.2).
- Why the parts are so small: a day partition can only merge with itself, so each day stops at ~3 parts. After 30 days the TTL moves the day to the cold tier, where merging is switched off, so those small parts are frozen there **forever**. Every day adds ~3 more.
- The token's own data is tiny. The cost is opening the pieces.

### 14.3 What ClickHouse needs for a fast read by token

1. One token's rows in **few, large parts** (so the read opens few blocks).
2. Rows sorted by token inside each part (already true).
3. **Few partitions:** monthly or none. Daily partitions only pay off when every read names a day range, and holder reads cannot (they need the token's whole life).
4. Parts **fully merged before they reach the cold tier**, because nothing merges there.

The program already decided this in the schema step: `tables/transfers.md` §3 (target `pulse.transfers_v2`: month partitions, `PRIMARY KEY (mint, slot)`, granularity 4096, ZSTD codecs) and `tables/SCHEMA.md` X5 (raw facts with long retention partition by month; lab ft-1 T1: 19 day-parts read 155,648 rows where 1 month-part read 8,192). It was never applied. Issue 9 is the reason to apply it now.

### 14.4 The plan

**Step A (the fix): rebuild `pulse.transfers` in the right layout.** Same columns, same sort key, same SQL everywhere; only the storage changes.
- Partition by month (`toYYYYMM(block_time)`): 911 → 35 partitions (MEASURED month count). Merged: ~1-5 parts per month, ~40-120 parts in all (ESTIMATE), against 2,985.
- `PRIMARY KEY (mint, slot)`, granularity 4096, ZSTD codecs (as `tables/transfers.md`; ~107 → ~73 bytes per row in the lab).
- **Large parts before cold:** the rebuild writes each month as a few large parts (big insert blocks; see Disk below), and from then on each closed month is merged on the hot disk (`OPTIMIZE ... PARTITION ... FINAL` once the month is closed, small after the rebuild) before it moves to blob, so nothing small is frozen. The move rule becomes month-based (for example the month's start + 2 months) instead of a per-day 30-day move. The lab run (§14.6) settles the exact rule and how long a month stays hot.
- **Build beside, then swap:** create `pulse.transfers_v2`, copy month by month with `INSERT ... SELECT`, check each month (row count and a `cityHash64(signature, event_index)` fingerprint equal in both), then `EXCHANGE TABLES`, and keep the old table until the after-numbers are confirmed.
- **Writes during the copy:** copy closed months first, the current month last. For the last step the live writer either writes to both tables or the swap includes a short catch-up copy of rows inserted since the copy started (choose in the lab run). The transfers backfill job (issue 6, owned by shri-prakhar) still inserts old days until ~10-30; doing the swap after it ends avoids chasing its writes.
- **Disk:** the hot disk has **66 GiB free of 504** (MEASURED). Month sizes (MEASURED, 35 months): **2026-08 = 33.0 GiB, 328 M rows, 1,318 parts** (the backfill window), 2026-10 8.3 GiB, 2026-07 2.6 GiB, 2026-09 2.2 GiB, 2026-06 1.8 GiB, every other month under 5 MiB. So August cannot be copied and then merged on the hot disk in one go (a merge needs room for the old and new parts at once).
  - Instead, write big parts directly: copy August in a few slot ranges with large insert blocks, so each insert lands as one large sorted part (a handful of parts for the month, no `OPTIMIZE` needed). Each chunk moves to blob before the next; never go below a safe free floor (the full-disk deadlock in memory `ch-full-disk-deadlock-and-old-parts-lever` is the risk to avoid). The lab run (L2, L5) measures the part sizes this gives.
  - The small months are trivial; 2026-10 stays hot until it closes.
- **Retention is not changed here.** `tables/transfers.md` proposed a 90-day DELETE because, on 10-02, only birth-window readers existed. Holder flows read the whole life of a token (who sent a holder its tokens, even 2 years ago), so a 90-day delete would change what users see. Keep today's "never delete" until there is a product decision on holder history.
- **Exact by construction:** the same rows, stored differently. Every reader returns the same result (checked by result hash in the lab run).
- The X2 columns in `transfers_v2` (`ingest_version`, `is_deleted`, `lane`, `writer_epoch`) need writer changes. They can wait; the layout fix does not need them. If the writer work is ready in time, do both in one rewrite so the table is copied once.

**Step B (only if Step A's after-numbers say so): keep the holder-flow answer as state.**
- Holder flows always ask the same thing: per token and wallet, amounts in and out by kind and counterparty, count, first time, largest slot. Fan-out asks: per token, sender and 300-slot bucket, the set of recipients. Both can be folded at insert time into one small aggregated table keyed `(mint, owner, ...)`, so the read costs about the size of the answer for any token.
- When it would be needed: very large tokens (millions of transfers) after Step A, because F1 still reads all of a token's rows to filter by owner.
- Correctness condition: the raw table can hold a row twice until a merge, and a sum folded on insert would count it twice (the same trap `mint_daily` hit). Step B therefore needs exactly-once inserts (issue 10's write log with dedup tokens) plus a daily check against the raw rows with a fingerprint (the issue 1 pattern). Recipient sets are safe as they are (a set ignores duplicates).
- It is a new table, so C4 applies: only with Step A's numbers showing it is needed.

### 14.5 Effect (ESTIMATE)

- Holder-flow reads (F1 + F2): **10-19 = 2.28 TB/day** (3,468 F1 calls 1,746 GB; 1,068 F2 calls 533 GB; MEASURED, `46-…`), up from 0.92 TB on 10-17 as calls grow. With ~40-120 merged parts instead of 2,985, rows per read fall ~25-75x for **every** token, old or new (ESTIMATE from the parts ratio; the lab run replaces it with a measurement). That is ~2.3 → ~0.03-0.1 TB/day.
- Other readers of `pulse.transfers` gain the same way (10-19: `cohort_backfill` 12.7 GB, `persist_probe` 11.6 GB, `consistency_jobs` 3.1 GB). No reader depends on day partitions (U to confirm: no `DROP PARTITION` or per-day `OPTIMIZE` on this table in code).
- Disk: ~48 → ~35 GiB with the codecs (lab ratio).
- One-time cost: one read and one write of ~48 GiB, paced month by month.
- Nothing per read: no floor lookups, no shadow sampler, no flag on the query.

### 14.6 How it is proven before production

1. **Lab run (ft-1 or the lab ClickHouse):** copy a few months of `pulse.transfers` into today's layout and the target layout. Run the real F1 and F2 statements from `system.query_log` for young tokens, 2-year-old tokens, tokens with no transfers and the biggest tokens. Compare rows read, bytes, time, and that the result hashes match. Also test the month-based cold move and the merge-before-move step.
2. **Production build beside:** month by month, count and fingerprint equal in both tables before the swap.
3. **After the swap:** F1/F2 rows per call and TB/day, every other transfers reader's rows per call, parts count on blob (should grow by a few per month, not ~90), hot-disk free space.

### 14.7 Plan, updated

| Phase | What | Kind | Status |
|---|---|---|---|
| ~~1~~ | ~~creation-time floor on F1/F2~~ | ~~PR~~ | **REJECTED 2026-10-20** (§14.1) |
| **1 (new)** | Rebuild `pulse.transfers`: month partitions, merged before cold, codecs, build beside + swap (Step A) | schema step; lab run, then Anand's go for the production copy and swap | PROPOSED |
| 1b | Holder-flow aggregate (Step B) | new table, only if Step A's numbers need it | conditional |
| 2 | `HOLDER_DURABLE_TRUST=off` | manifest (Anand) | PROPOSED, unchanged (§13.6) |
| 3 | `HOLDER_HYDRATE=0` | manifest (Anand) | PROPOSED, unchanged (§13.6) |
| 4 | "no snapshot row" memo | small PR | PROPOSED, unchanged (§13.7) |

### 14.8 Open questions for when this resumes

| # | Question | Settled by |
|---|---|---|
| L1 | Exact rows per read after the rebuild, for young, old, empty and huge tokens | Lab run (§14.6) |
| L2 | The cold-move rule for month partitions, and how long a month stays on the hot disk | Lab run |
| L3 | Whether huge tokens still cost too much after Step A (the Step B trigger) | After-numbers, F1 rows per call for the top tokens |
| L4 | How writes during the copy are handled (dual write or catch-up) and whether to wait for the backfill job to end | Code read of the writer + issue 6 job status |
| L5 | Hot-disk headroom for one month at a time | `system.disks` before each month's copy |
| L6 | No code path relies on day partitions of `pulse.transfers` | `git grep` for `transfers` with `PARTITION`, `OPTIMIZE`, `DROP` |
| L7 | Holder-history retention (product) | Later, only if storage needs it; today's "never delete" stays |

### 14.9 Recommendation when this resumes

1. Phases 2 and 3 (two manifest lines, ~1.2 TB/day, independent of the table work).
2. The lab run for Step A, then the production rebuild: it fixes the cause for every token and every reader of the table, and the holder-flow cost is now the largest part of issue 9 (2.28 TB on 10-19).
3. Phase 4, then Step B only if L3 says so.
