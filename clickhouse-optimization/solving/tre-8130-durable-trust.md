# TRE-8130 · Durable holder trust: measure first, then decide whether a serving path is worth building

Status: RESEARCH, 2026-10-26 (read-only on prod via the ops MCP `ch_query` / `prom_query`; no code, no deploys).
Linear: TRE-8130 (In Progress). Blocker: TRE-5799 (F-211). Dependency: holder ledger v2 stack st#3629 → #3845 → #3880 → #3902 → #3913.
Labels: MEASURED = read from prod today. INFERRED = follows from code plus a measurement. ESTIMATE = arithmetic on measurements. UNKNOWN = not yet settled.

## 1. Blocker check (step 1 of the handoff)

| Item | State 2026-10-26 14:50Z | Label |
| -- | -- | -- |
| TRE-5799 / F-211 | Todo. Nothing merged. | MEASURED (Linear) |
| Ledger v2 stack st#3629, #3845, #3880, #3902, #3913 | All OPEN, chained, none merged to dev | MEASURED (gh) |
| st#3950 (`HOLDER_DURABLE_TRUST=off`), st#3951 (`HOLDER_HYDRATE=0`) | OPEN, await Anand's merge; prod runs `shadow` again since promotion st#3994 | MEASURED |

Verdict: F-211 is unfixed, so no serving path is built. This document is steps 2 and 3 only.

## 2. Measurements

### 2.1 F-211 re-check (MEASURED, 200 complete books, `supply_resolved = 1`, touched in the last 7 d, hash-ordered sample)

Population: 3,559,056 mints in `holder_book_meta`; 21,225 `complete = 1`; 10,540 of those supply-resolved; 1,741 of those written in the last 7 d.

| Check | 2026-10-03 (F-211) | 2026-10-26 |
| -- | -- | -- |
| `sum(balance_raw) > supply × 1.01` | 76 / 200 | **14 / 200** |
| `> 1.10` | 41 | 3 |
| `> 1.50` | 10 | 2 |
| `< 0.50` | n/a | 1 |
| ratio p50 / p99 | n/a / 1.84 | 1.00 / 1.18 |
| `abs(owners − holders_est) > 10 %` | 101 / 200 | **136 / 200** |
| mints whose current top row is still `source = bootstrap` | n/a | 162 / 200 (58,419 of 227,767 rows) |

Reading: the sum-vs-supply failure fell from 38 % to 7 % of complete books, but it is not 0, and the owner-count disagreement with the book's own `holders_est` got worse (68 %). `trusted` still does not mean correct. F-211 stays open. The bootstrap rows F-211 blamed are still the live row for 26 % of balances in these books.

Query shape used (reads 9.9 M rows / 16 parts by EXPLAIN ESTIMATE, 4.6 s): `holder_book_meta` argMax per mint → 200 mints → `holder_state WHERE mint IN (…)` argMax per (mint, owner) → sum at the meta's `boot_epoch`.

### 2.2 The dev% lane's demand, which sets the on-demand read volume (MEASURED, 7 d to 10-26, calls/day)

| Lane · method | Calls/day | Note |
| -- | -- | -- |
| `holder_reconciler` · `getTokenAccountsByOwner` | **167** | the dev% lane TRE-8130 was to retire; the issue text says ~162 K/day (2026-08-07) |
| `holder_reconciler` · `getProgramAccountsV2` | 45,171 | holder count walks (issue text: ~185 K/day in August) |
| `holder_reconciler` · `getSlot` | 22,586 | |
| `holder_book` · `getProgramAccountsV2` | 335,538 | the durable book WRITER's full-book snapshots (`holder_book.rs:528`, every 1,800 s per visible mint) |
| `holder_book` · `getSlot` | 155,558 | same writer (`holder_stream.rs:4956`) |

Credits/day (MEASURED, `helius_credits_estimated_total`, 7 d mean): `holder_book` 491,108 · `holder_reconciler` 68,802 · all lanes 4,119,072. The writer alone is 11.9 % of all Helius spend.

Why the dev% lane collapsed (INFERRED from `holder_reconciler.rs:742-752`): the guard `want_dev && !registry.is_holder_tracked(mint)` already removed the 120 K/day of re-bought calls for ledger-tracked mints (TRE-7503 era). What is left is the untracked tail: 167 asks/day.

### 2.3 Shadow verdicts (MEASURED, `increase[7d]` at 14:50Z; the window includes the hours the lane was off)

trusted 254,201 · not_complete 323,698 · epoch_mismatch 33,321 · no_meta 10,571 · read_failed 4,663 · ram_not_complete 3,212 · partial_book 3,007 · stale_heartbeat 1,399. Trusted share 40 %. `dev_filled` 0.

### 2.4 Cost of a per-mint read (MEASURED / ESTIMATE)

`holder_state` is 319 M rows, 17.3 GiB, 15 parts, sorting key `(mint, owner)`, no partition key. A `WHERE mint = '<one mint>'` read is a primary-key range: the F-211 example mint (the largest book seen) reads 104,639 rows over 15 marks (EXPLAIN ESTIMATE). Sample mean 1,139 rows per complete book, max 114,402.

On-demand volume if the dev% lane asked the book instead of RPC: 167 asks/day × 1.1 K rows ≈ 0.2 M rows/day typical, ≤ 19 M rows/day if every ask hit the largest book. That is ≤ 1 GB/day against the 0.1 TB/day target (ESTIMATE). Cost is not the problem.

## 3. What the numbers say

1. The saving TRE-8130 exists for is gone. Serving dev% from the book retires 167 calls/day, 0.004 % of Helius spend. No read design, however cheap, changes that.
2. The book is net negative today: its writer spends 491 K credits/day (12 % of all Helius), it serves nothing (`dev_filled` 0, trust `off` once st#3950 merges), and its holder counts disagree with its own estimate on 68 % of complete books.
3. The remaining value of a trusted book is holder COUNT (retiring `holder_reconciler` gPA, 45 K/day, and the writer's own re-photographing after deploys). That is what ledger v2 (TRE-7850 / TRE-7894) rebuilds. It is not TRE-8130's dev% scope.

## 4. The per-mint trust read, if it is ever built (design, kept for ledger v2)

Shape (one query per ask, from the dev% or holder-count lane, never a sweep):

```sql
SELECT owner, tupleElement(w, 2) AS balance_raw FROM (
  SELECT owner, argMax(tuple(boot_epoch, balance_raw, source), ver) AS w
  FROM pulse.holder_state WHERE mint = {mint:String} GROUP BY owner
) WHERE tupleElement(w, 1) = {boot_epoch:UInt32} AND tupleElement(w, 2) > 0
```

This is already `holder_state_reader.rs:1033-1036` (`dev_pct_at_epoch`). What changes is the gate in front of it, which today reads `holder_book_meta` for the whole ask set plus a rotating sample of 32 mints per sweep (the sweep is what cost 0.99 TB/day).

Trust = all of, per mint, per read:

| Condition | Today | Proposed |
| -- | -- | -- |
| `holder_book_meta.complete = 1`, epoch matches, heartbeat fresh | yes | keep |
| `sum(balance_raw) at epoch` within `[0.99, 1.01] × supply_raw` (T67) | no | add; one `sum()` over the rows the read already fetched, so no extra ClickHouse cost |
| no live `source = bootstrap` row with `ver` older than the walk's `last_walk_slot` | no | add; the F-211 8,087× row would have failed this |
| `abs(owners − holders_est) ≤ 10 %` | counter only | make it a verdict reason, not a side counter |
| `supply_resolved = 1` (F-212 guard) | yes via registry stamp | keep |

A book failing the sum check is demoted: verdict `sum_mismatch`, counter `holder_book_sum_over_supply_total{band}` (T67), and the writer marks it `complete = 0` so the next walk rebuilds it.

Shadow soak plan: run the new gate in `shadow` for 7 d on the ledger v2 book; sample 50 `trusted` books/day against chain `getTokenAccountsByOwner` for the creator only (50 credits/day, say so before running). Flip `on` only when the sampled dev% agrees within 0.1 pp on ≥ 99 % and `holder_durable_breaker_open` stayed 0.

## 5. Recommendation (for Anand's go; the metrics answer the first line, the second is a scope call)

- Do not build a dev% serving path. 167 calls/day is not worth a soak, a PR and a flag flip.
- Re-scope TRE-8130 to done-criterion 5 for dev%: after st#3950 merges, delete the dev%-serving half of the trust pass (`durable_mode.serves()` branch, `dev_filled` counter, breaker alert), keep `TrustMode` parsing so the manifest stays valid, and leave §4 as the design the holder-count work (TRE-7894) picks up.
- File the writer's cost as a finding (F-231, done this turn) so the ledger v2 review weighs 491 K credits/day against what the book will serve.

## 7. Build (2026-10-26)

| Item | State | Label |
| -- | -- | -- |
| PR | st#4020 `chore/tre-8130-drop-devpct-serve` → dev, head e22333a8b | MEASURED |
| Removed | `TrustMode::serves()`, the dev% fill branch, `banked_dev`, `st_indexer_holder_durable_dev_filled_total`, `lane_enabled{lane="holder_durable_trust"}` | MEASURED (diff) |
| Kept | `off\|shadow\|on` parsing (`on` → `TrustMode::effective()` = shadow, one startup warn), every verdict reason, F-123 divergence counter, read breaker + `HolderDurableBreakerOpen` (wording updated), `dev_pct_at_epoch` as a measurement | MEASURED (diff) |
| Tests | existing `the_trust_flag_defaults_to_off_and_shadow_serves_nothing` updated to the new contract; new `the_on_mode_no_longer_serves_dev_pct_and_collapses_to_shadow` | MEASURED |
| Docs | `docs/architecture/st-indexerd.md` modes table, metrics table, env row, query-shape tail | MEASURED |
| Not touched | `k8s/frankfurt/apps/st-indexerd.yaml` (st#3950 owns the flag value) | MEASURED |
| CI / Greptile | see the PR; recorded below when final | UNKNOWN until recorded |
| Linear | re-scope comment on TRE-8130; §4 pointer on TRE-7894; blockedBy TRE-5799 kept | MEASURED |
| Merge order | after st#3950; merge, promote and deploy are Anand's | |

CI / Greptile final state (MEASURED 2026-10-27): head b1089aed4 (dev merged in for the #4018 candle-test fix). gate-check success, greptile 5/5 passed, 0 open threads. Awaits code-owner review and Anand's merge, after st#3950.

**Shipped (MEASURED 2026-10-27/28).** st#4020 merged to dev 10-27 08:32Z (f52cb7afe), promoted, live in prod st-indexerd 8cd98cfdb from 10-27 12:59Z with `HOLDER_DURABLE_TRUST=off`. TRE-8130 Done 10-27. Parent TRE-7174 closed 10-30.

## 6. Evidence

Queries and Prometheus expressions are in this file verbatim; raw results were read once via the ops MCP on 2026-10-26 14:49-14:53Z and not saved separately.
