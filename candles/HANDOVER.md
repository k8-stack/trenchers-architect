# Candles program: handover (start here)

Last updated: 2026-10-21. Owner: Anand. Written so a new session can resume without the chat history.

## 1. Rules in force

Correctness (non-negotiable):

- A shown bucket is the stored bucket.
- Any cached bucket is invalidated when its stored version changes (late fill, revision, history write, retraction).
- A bucket after `complete_to` is always read fresh or folded live, never served stale.
- USD is the trade-time USD price (`candles_usd_1s`), never SOL x the current rate.
- Do not propose raising the browser TTL, capping requests per token, or dropping the USD leg.
- Do not ask Anand to pick an implementation that code, schema or metrics can answer.

Production is read-only. Not authorized without an explicit go:

- writing or deleting prod data, running repair/backfill jobs, destructive SQL;
- deploying, changing prod flags;
- merging PRs (merges and promotions are Anand's).

How to read prod:

- ClickHouse: `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1`. EXPLAIN ESTIMATE first; under 2 GB and 20 M rows.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `trenchers`), stop the port-forward after.

Code workflow:

- Own clones only. Never touch `/home/anand/TrenchersAI/solana-terminal` or `trenchers_fe`, or other sessions' branches.
- No local cargo. Use the PR's CI, or `scripts/ci/task-ci.sh push|status|clean <topic>`.
- No local `pnpm build` while RAM is low; FE PR CI runs lint, tests and build.
- No Co-Authored-By Claude trailer. PR bodies end with the "Generated with Claude Code" line.
- One phase = one PR to dev. Records go in this folder (commit, never push the architect repo).
- Labels: MEASURED / INFERRED / ESTIMATE / UNKNOWN / CODE.

## 2. What was found (reports)

| Doc | Commit |
| --- | --- |
| `REPORT.md` (end-to-end correctness) | 7f989d9 |
| `latency/REPORT.md` (latency) | f4391ba |
| `build/PHASE*.md`, `build/N4-missing-fills.md` (per-lane build records) | 896c33b .. c18bbf2 |

| ID | Finding | Status |
| --- | --- | --- |
| K1 | 10-10: 1,429 mints have no candles. The repair DELETEd, then its re-insert hit the memory limit 5 times. | Code fix in P1; data restore needs a go (P2 step 1) |
| N1 | Every repair blanked the batch's day for 40-95 s | P1 shrinks it to the copy's duration (UNKNOWN until measured) |
| new | Repair INSERT lacked `deduplicate_blocks_in_dependent_materialized_views=1`; a retry doubles 1m | Fixed in P1 |
| K2 | 10-16: 10,626 trades without candles | Already repaired 10-20 10:16 UTC by an `operator` (who: UNKNOWN); USD 19:03 has +1 |
| K3 | 10-18: 14,042 trades / 607 mints with `sol_usd = 0` (17:12-17:20 UTC) | Data restore needs a go (P2 step 2) |
| N2 | 10-19: exotic-quote trades held out of candles (3NZ9... 30,233 rows and others) | Needs `unpriced_reprice` (Helius credits) and a go |
| F1 | `complete_to` lag 2-6 s -> ~41 s since aa8b3df36 (10-08) | Fix in P3 (draft) |
| L | FE chart-open serial waits ~0.9-1.8 s; live edge waits on USD; half-open socket 45-55 s | P4a / P4b |
| L | Periodic ~100 ms ingest stalls at :10.4/:15.4/:45.4; ws-server deflates 96 % of frames for no one | P5 (probe + ws skip) |
| N4 | 2 "missing" fills are J5 false alarms (side-pool filter; quote-base USDT) | Fix belongs in `crates/st-api/src/consistency_parity.rs`; closing 3 `pg_pulse_parity` rows needs a go |

## 3. What was built: PRs (all open, none merged or deployed)

| Phase | PR | Linear | Clone / branch | Head | Greptile | CI |
| --- | --- | --- | --- | --- | --- | --- |
| P1 repair: stage, check, swap | st#3704 | TRE-7406 | `st-wt-candle-repair` / `fix/candle-repair-staged-swap` | cc4c663f3 (dev merged 10-21) | 5/5 | 2 dev-side tests (below) + drift |
| P2 recovery script | st#3705 (stacked on 3704) | TRE-7442 | `st-wt-candle-recover` / `fix/candle-recover-tooling` | 85376e4b2 (P1 merged in) | 4/5 (round 3 result not read) | same |
| P6 monitoring + parity lane | st#3706 | TRE-7445 | `st-wt-candle-obs` / `obs/candle-latency-correctness` | a86ddc9e6 (dev merged 10-21) | 5/5 | same |
| P5 stall probe + ws skip | st#3707 | TRE-7444 | `st-wt-tails` / `perf/tails-instrument-ws-skip` | 2a7bf2fdf | 5/5 | same (no drift fail) |
| P3 finality | st#3708 **DRAFT** | TRE-7443 | `st-wt-candle-finality` / `fix/candle-complete-to-scope` | a40fb40fe (dev merged 10-21) | none (Greptile skips drafts) | same |
| P4a FE chart open | fe#9326 | TRE-7113 | `fe-wt-chart-open` / `fix/chart-open-serial-waits` | 41c4c99dc | 5/5 | green |
| P4b FE live edge | fe#9327 (stacked on 9326) | TRE-7113 | `fe-wt-chart-live` / `fix/chart-live-edge` | 6a386a588 | 4/5 (latest push not re-scored when read) | was green before the latest push |

All clones live in `/home/anand/TrenchersAI/`.

**The two failing tests on every backend PR are from dev, not ours** (MEASURED 10-21, same on all five):

- `counters_reconcile::tests::should_read_watermarks_records_and_cost_from_metadata`: fixed on dev by `28303ca42`.
- `routes::tracker_strict::tests::should_monitor_answer_the_legacy_token_cards_with_labels` ("7.50"): fixed by #3687 (merged, `5852fa536`).
- **Done 10-21:** `origin/dev` merged into P1, P6, P3 (and P1 into P2) and pushed. P5 still to do (its review agent was busy in that clone). Next: re-read CI on the new heads.
- The `kubectl diff` drift check flags 12 manifests that already drift from prod. Other PRs fail it too. Ours adds the new alert rules only.

### What each PR does (one line each; detail in `build/PHASE*.md`)

- **P1:** rebuild into 6 plain `pulse.<rung>_repair_stage` tables (migration 0179), check against raw trades, record `'publishing'`, delete + copy, record `'published'`. A failed rebuild never deletes candles; an owed copy is finished first on the next pass. Metrics `..._publish_pending`, `..._failed_keys`, `..._stage_checks_total`; alerts `CandleRepairPublishPending`, `CandleRepairKeysExhausted`. Scratch CH proof 25/25. Greptile rounds fixed: USD/quote stage tables absent, recopy loop after a failed ledger write, a test that could not fail, an owed copy blocked by the partition check.
- **P2:** `scripts/candle-recover.sh` (`failed-day`, `minutes`, `usd-unpriced`, `verify`), dry run by default, `--apply` refuses without 0179, reruns skip already-queued keys. Runbook section 5.6.
- **P6:** chain-to-publish histograms, `clock_uncertainty`, 3 `complete_to` alerts (0 firings on 7 d of prod), daily `candle_parity` lane (**on by default**, `CANDLE_PARITY=0` off; waits for the day's rebuild lease so a repair never reads as a loss), `st_indexer_candle_requests_total{caller,unit}`.
- **P5:** `stall_probe` spans on 9 periodic jobs + overlap metrics (measurement only); ws-server skips copy/deflate for frames no local session watches.
- **P3:** `complete_to` follows a trades-only frontier (`TERMINAL_CANDLE_COMPLETE_TO_TRADES_ONLY`), resubscribe hold released on proof (`TERMINAL_CANDLE_LOSS_PROOF`). **Both flags default ON**, so it stays draft until ft-1 validation (procedure in `build/PHASE3-finality.md`). Expected lag 41 s -> ~3-6 s (ESTIMATE).
- **P4a:** SOL never waits on USD; USD re-asks only bars without legs (and bars the poll changed); history page fetched beside the window. **Raised the chart bundle cap 200,000 -> 210,000 bytes** (5th raise this month; Anand may prefer trimming).
- **P4b:** catch-up skips the USD wait in SOL mode; reads drawn in order; settle by `complete_to` proof (10 min cap, hidden tab owes one read); adaptive dead-socket detection (`VITE_WS_ADAPTIVE_STALE=0` off).

## 4. Waiting on Anand (none of these is approved yet)

1. Code-owner review and merges, in order: #3704, then #3705; #3706, #3707; fe#9326, then fe#9327. #3708 after ft-1.
2. Deploy P1 (prod).
3. After P1 is live: `candle-recover.sh failed-day 20261010 --apply` (10-10), then `usd-unpriced 20261018 --apply` (10-18).
4. 10-19 exotic-quote reprice (`unpriced_reprice`, Helius credits; set `QUARANTINE_REPLAY_ENABLED` off first via manifest PR).
5. Power on ft-1 to validate P3.
6. P5 prod stall experiment (read probe 2 h, then one toggle at a time).
7. Close the 3 open J5 `pg_pulse_parity` rows (N4).
8. fe#9326 bundle cap raise: keep or trim.

## 5. Next work: TRE-7454 "Add the initial candle to manual trading charts" (diagnosed, not built)

Reported by Prakhar, assigned Anand, High. FE issue fe#9333. Screenshot: a 52 s old pump.fun token with only the dev's "Add" row; Axiom draws a first candle, ours is empty (O∅).

Root cause (CODE, dev `dad0fb521`):

- The tape's Add row is synthesized at read time by `genesis_add_row` / `try_genesis_add_row` (st-indexer `http_server.rs`) from the venue's fixed genesis reserves (`st-indexer-core/src/venue.rs`, `curve_model(venue).genesis()`). It is gated on the registry's `seen_create` (RAM only).
- It is never stored in `pulse.trades`, and candles fold only `pulse.trades` (`candles_1s_mv` -> 1m cascade). So no bar exists until the first swap.
- Once a swap lands, a stored bar opens at the price just before the fill (migration 0122, `CANDLE_OPEN_PRICE_SQL`), which for a first pump.fun trade is the genesis price. So the gap is only creation -> first trade (INFERRED).

Proposed fix (recommended, awaiting go):

- The candle read adds a genesis bar at the creation second when no stored bar exists there: O=H=L=C = genesis price, zero volume and trades.
- Inputs must be durable: the create record (time, venue) and the venue's genesis constants. Not the RAM registry, which forgets tokens across restarts.
- A stored bar always wins. Genesis never changes, so a cached genesis bar can never be stale.
- USD = genesis SOL price x the creation minute's rate from `sol_usd_minute`; no USD bar if that minute has no rate. Never the current rate. (The tape Add row today uses the warm/current rate.)
- Apply in the HTTP candle read and the room seed/live path.
- Venues: nonzero genesis only: pump.fun, LaunchLab, Boop, Sugar, Send, Trench, Heaven (check Printr). Out of scope: Meteora DBC brands (Bags, Believe, Jupiter Studio, Daos, Moonshot, Soar), Moonit, AMM-natives (genesis price 0 in our model).
- Trade-off: drawn, not stored. Rejected alternative: write a zero-volume bar into the six rungs, which would need the repair rebuild (trades-only source), parity and USD/quote families changed.

Checks before building:

1. Does `pulse.creates` carry the venue for every launchpad? (0001 schema comment says "every Pump.fun create".)
2. How many prod tokens sit untraded long enough for this to show (read-only, bounded).
3. Does Axiom's first candle match ours once a dev buy exists?

## 6. Housekeeping after merges

- `scripts/ci/task-ci.sh clean <topic>` for: `candle-repair-staged-swap`, `candle-complete-to`, `tails`, `candle-obs` (each from its clone).
- Delete merged feature branches and the clones above.
- Post-ship checks go into `solving/solved-todo-later.md` the same turn each PR ships (P1's list is in `build/PHASE1-repair.md`).
- After P3 lands: lower the P6 `LagRegressed` threshold to ~10 s.
