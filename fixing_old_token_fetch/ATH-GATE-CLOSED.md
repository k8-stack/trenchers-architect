# ATH daily-high gate closed since 2026-11-17 ~21:00 UTC (TRE-10899, parent TRE-10797)

Tags: [P] verified on production, [C] verified in code (origin/main, read 2026-11-23), [I] inferred.
Read-only investigation. Nothing was changed.

## 1. Cause, and are users affected today

**The gate is closed because the binary's rule hash no longer matches the one stored when the view was activated. It was not a stuck fold, not missing fold rows, not an env flag.**

- Stored activation (ledger `pulse.mint_daily_repair_pending`, mint `~high_mv`, written 2026-10-20 12:12:57 UTC): `high_mv_live_since:1792498377462:14953663570965058432`. [P]
- The running binary's `ath_daily_high::rule_hash()` is `3074220141148702375`. The indexer logs it every 30 s: `ERROR no activation record for this binary's rule: the deployed view predates the current expression ... activation=Some((20261020, 1792498377462, 14953663570965058432)) rule=3074220141148702375`. [P, Loki, last line 2026-11-23 15:09:42Z]
- `rule_hash()` is FNV-1a 64 of the whitespace-folded SELECT of the view `pulse.mint_daily_high_mv`, which embeds the shared candle fragments (`candle_dust_cond`, `candle_eligible`, `candle_price`). [C ath_daily_high.rs:196-215, view_select_sql at :180-193]
- PR for TRE-10020 (formula 192, commits `b825e4b62e`, `6b56e62e4c`, migration `0192_candle_drain_sell_prices.sql`) changed two of those fragments: a sell is dust when `Q + L < 0.1 SOL` (was `Q < 0.1 SOL`), and the 10x exec quarantine gained a bracket exemption (`0.9990234375` / `1.0009765625`). [C diff 3357feb1b0..24fbadf677 of `st-indexer-pricing/src/candle_price.rs`]
- The new text changes the hash. The deployed view still has the OLD text: `SHOW`/`system.tables.create_table_query` of `pulse.mint_daily_high_mv` contains `... real_sol_reserves) < 100000000)` for sells and the plain 10x guard without the bracket terms. [P]
- 0192 rewrites the candle MVs with `MODIFY QUERY` ("five statements": `candles_1s_mv`, `candles_q_1s_mv`, `candles_usd_1s_mv`, `pool_candles_1s_mv`, `trades_ohlc`) and does not touch `mint_daily_high_mv`. 0174 creates the view `IF NOT EXISTS`, so a boot never replaces it. [C migrations/clickhouse/0192, persistence/clickhouse.rs:10170 and :15645-15690]
- Result: `FoldState::complete_for(rule)` needs `current_activation(rule)` (activation hash equals this binary's hash) AND the done record naming that activation. The activation is the old hash, so false. [C ath_daily_high.rs:497-512] `ath_high_fold::plan` then refuses to fold anything and sets `st_indexer_ath_daily_high_activation = 0`. [C ath_high_fold.rs:~528-548, P gauge = 0]

What the agent's claim got right and wrong: "fold records are all present" is true and irrelevant. [P] 516 `~highfold` rows (days 20240820..20261020), 0 dirty, 0 withdrawn, and `~high_fold_done = highfolddone:1792498377462:516` written 2026-10-21 12:00:58 UTC, all for the OLD activation. `mint_daily.high` has data (e.g. 74,711 of 81,441 cells of 2026-11-23 have high > 0). [P] The rule-hash suspicion was correct. There is no env flag or cutover day in this gate. The deployed-state probe (column + view exist in `system.columns` / `system.tables`) is fine: column `high SimpleAggregateFunction(max, Float64)` and view both exist. [P, C :348-376]

**Users today:** Yes, indirectly.
- Cold token card ATH: absent until PR #4855 (live 2026-11-23 13:23 UTC), now served from `candles_1m_day_high` (gauge `st_indexer_candle_day_high_complete` = 1). [P]
- Warm card ATH seeding (registry admission / ATH seed) falls to the raw `pulse.trades` scan, which is budget-capped. Over the last 24 h [P]: `st_indexer_ath_seed_total` budget_skipped 5,574, deferred 4,676, over_cap 5,993, uncovered 5,146 (covered 33,067). Cards in the budget_skipped / over_cap / deferred buckets are not stamped with a historical ATH and keep only the summary's partial peak. Raw reads: ok 4,738, over_cap 420 in 24 h.
- Data-quality ATH lane: falls to the candle read. Fine, no raw scan. [C data_quality.rs:1806-1840]

## 2. Since when

- Gauge `st_indexer_ath_daily_high_complete` (max over pods, 15 min step): 1 up to 2026-11-17 20:53Z, 0 from 2026-11-17 21:08Z to now (no recovery). [P prom_query_range]. It was 1 on every pod from 2026-11-09 (start of the readable window) to 11-17. Series for older periods were not checked beyond 14 days; the ledger shows the gate was complete from 2026-10-21 12:00:58Z. [P]
- Deploy `deploy-frankfurt.yml` run created 2026-11-17 20:32:07Z, finished 21:12:24Z, head `24fbadf677` ("Merge PR #4488 dev"). It is the first deploy that contains `b825e4b62e` + `6b56e62e4c`. The previous deploy, `3357feb1b0` (2026-11-17 09:16Z), does not. [P gh run list, C merge-base]
- Raw-seed fallback in `system.query_log` confirms the timing: the "SELECT maxIf(greatest(open_price, price_sol) AS p ..." scan (shape of `ath_raw_max_price.sql`, `trade_backfill::trades_max_price_sql_bounded`) has zero rows before 2026-11-17 and 917 on 11-17 (after 21:00). [P]
- "Formula version moved to 192 in mid November": it is this change (`CANDLE_FORMULA_VERSION` 192). The later 2026-11-19 `00e74d6293` (TRE-10063, first-bar open) did not cause the closure; the gate was already closed.
- Two earlier-looking alarm lines (`TOO_MANY_SIMULTANEOUS_QUERIES` on 2026-11-18 21:01-21:06Z, "completeness unknown") are unrelated transient noise. [P]

## 3. Everything that reads through the gate

All use `ath_daily_high::reading(ch)` (returns `Some(generation)` only when `fold_complete`, cached 5 min). [C]

| Reader | Where | Closed-gate behaviour |
|---|---|---|
| Warm ATH seed (raw rung B), triggered by registry admission and card rebuilds | `trade_backfill.rs:3318` (`ath_column_gate`), `:4050-4200` | Falls to the raw `pulse.trades` max-price scan via `ath_raw_gate` (deadline floor 20 s, over-cap memo, Redis daily budget). When refused, outcome `deferred` / `over_cap` / `budget_skipped` and the card keeps the summary's partial peak, unstamped. Expensive. |
| Cold token card (`/pulse/tokens`, token page, token batch uses the cold path) | `cold_header_fill.rs:352` (`read`) | Since #4855: candle bound `candles_1m_day_high` with a confirm read; `AthBasis::Nothing` (no ATH) only if that bound is also not complete. Legacy `search_ch::fetch_cold_ath_high_sol` (`search_ch.rs:3613`, used only when `cold_header_fill::enabled()` is false) returns None, never scans raw. |
| Data-quality ATH lane A | `fanout/data_quality.rs:1806` | Reads candles for the whole batch (the pre-existing read). Cheap. |
| Quote repair binaries (APPLY lock) | `quote_scale_repair/settle.rs:155-165, :317` | Use `lock_state_fresh` (`complete_for`): while closed they REFUSE apply while the view is deployed and the fold is incomplete. Quote repairs are blocked until the gate reopens. [C; effect on any pending repair is I] |
| Counters reconciliation `high` leg | `counters_reconcile.rs:2268` (`high_tracked`) | `tracked_day` false for every day (no current activation), so days are labelled `high="not_tracked"` and the high column is not compared. No raw cost. |

I found no other caller (registry admission goes through the warm seed above; search result lists do not read `mint_daily.high`: `cold_header_fill` doc says a result list never reaches it). [C grep of `ath_daily_high::reading|fold_complete` over `crates/`]

### Cost of the raw fallback (system.query_log, pulse.trades scans of the seed shape)
[P] per UTC day: 11-18 7,071 calls / 5.8 TiB; 11-19 7,849 / 7.5 TiB; 11-20 7,984 / 7.8 TiB; 11-21 8,267 / 6.3 TiB; 11-22 8,352 / 4.2 TiB; 11-23 (to 15:09) 4,831 / 4.6 TiB. Averages 0.5-1.3 GiB and 2.7-10.8 s per call, 120-590 failed (cap or timeout) per day. This is the "raw-trades max-price scan" seen earlier (32 calls in 2 h was a daytime low; midnight bursts reach ~1,000 calls/h when the daily budget resets). It pins at the `TERMINAL_ATH_RAW_BUDGET_PER_DAY` default of 8,000 (not overridden in `k8s/frankfurt/apps/st-indexerd.yaml`, comment at line 1727). Before 2026-11-17 the same shape has no rows. So the earlier-seen scan is this fallback. [P+C]

## 4. How to reopen

There is no automatic recovery: with no activation under the new rule, the fold logs the error and does nothing forever (`ath_high_fold::plan`). Documented recovery (docs/architecture/st-indexerd.md, "ATH per-day high"; error text in `ath_high_fold.rs`):

1. **[PRODUCTION WRITE, NEEDS APPROVAL, destructive DDL]** `DROP VIEW pulse.mint_daily_high_mv`, then `ALTER TABLE pulse.mint_daily DROP COLUMN high`. Both are required: a refold only raises (max never lowers) and the new rule can lower a high (sell-dust got stricter), so the old values must go. Between the DROP COLUMN and the restart, cell rewrites that name `high` fail and are retried (documented).
2. **[PRODUCTION ACTION, NEEDS APPROVAL]** Restart st-indexerd immediately after (rolling restart / `kubectl rollout restart`). The boot re-adds the column at 0, `note_activation` writes a new `~high_mv` record with hash 3074220141148702375, and creates the view with the new SELECT. Every old fold/done record is void for the new activation. [C persistence/clickhouse.rs:15610-15690]
3. **Automatic:** the fold (`ath_high_fold`) refolds every `pulse.trades` partition (550 partitions, 523 GiB on disk, 2.94 B rows). Per day it reads by slot range at 2 s pacing, waits while a `pulse.trades` mutation runs or the day backfill is running, folds a day only 12 h after it ends, then writes the done record. The first fold took ~24 h (activation 2026-10-20 12:12Z, done 2026-10-21 12:00Z, 516 days) when the table was smaller. Expect about a day, more if mutations delay it. Readers stay on today's fallback until then. [C + P]
4. Verify: `st_indexer_ath_daily_high_activation` = 1 right after boot; `st_indexer_ath_high_fold_pending_days` falling to 0; log line `high fold COMPLETE: every day up to the activation day is folded`; `st_indexer_ath_daily_high_complete` = 1 (max over pods); `st_indexer_ath_daily_high_read_total{reader="seed",result="ok"}` rising; raw seed scan count in `system.query_log` falling to ~0. Ledger check: `SELECT mint, day, reason FROM pulse.mint_daily_repair_pending WHERE mint IN ('~high_mv','~high_fold_done') ORDER BY ver` shows a new `high_mv_live_since` with hash 3074220141148702375 and a `highfolddone` naming it.

Risks:
- Destructive: DROP COLUMN loses `high` for all history until the refold finishes. Safe for readers because they are already on the fallback; the refold is exact (day-wise from raw).
- Between step 1 and the restart, `rollup_repair` cell rewrites and the quote repairs that name `high` fail and retry. Do step 2 at once.
- Refold load: full read of the trades columns the expression uses (about 90 GiB at the first fold, larger now), paced; it competes with the fallback scans and background load on ClickHouse. The earlier `TOO_MANY_SIMULTANEOUS_QUERIES` (56 max) event suggests doing it off-peak.
- The same trap will recur on the next candle-formula change: nothing links a formula bump to this view. A durable fix is outside this finding's scope: either have the formula migration drop and re-activate the view, or let the gate degrade without a fold when only the rule hash changed. [I]
- Alternative that needs no DDL: leave the gate closed, rely on #4855's candle-bound ATH for cold cards, and cut the raw seed cost with a knob (not recommended: warm cards keep losing ATH when the 8,000 budget is spent). [I]

## 5. Monitoring

Current: no alert on either high-fold gate. `git grep` over `k8s/` finds `ath_daily_high`/`candle_day_high_complete` only in code, none in `k8s/frankfurt/monitoring/*.yaml`. The candle-trust alerts from PR #4824 (merged 2026-11-22; `StIndexerdCandleTrustSlackLow`, `StIndexerdCandleUntrustedDaysStanding`, in `monitoring-alerts.yaml`) are the template.

Proposal, same conventions (app tier, `for: 0s` with the window as the sustain, `max by (namespace)` inside the subquery so a rollout does not reset it, count guard so the window is full, `namespace="trenchers"`):

```yaml
        - alert: StIndexerdAthDailyHighGateClosed
          expr: |
            (max by (namespace) (st_indexer_ath_daily_high_complete{namespace="trenchers"}) == 0)
            and
            (max_over_time((max by (namespace) (st_indexer_ath_daily_high_complete{namespace="trenchers"}))[6h:1m]) == 0)
            and
            (count_over_time((max by (namespace) (st_indexer_ath_daily_high_complete{namespace="trenchers"}))[6h:1m]) >= 360)
          for: 0s
          labels: { severity: warning , tier: app }
          annotations:
            summary: "ATH daily-high gate closed for 6h: warm ATH seeds fall to raw pulse.trades scans"
            description: "st_indexer_ath_daily_high_complete = 0 for 6h. If st_indexer_ath_daily_high_activation is also 0 the view predates this binary's rule hash (a candle formula change): drop pulse.mint_daily_high_mv and the high column and restart st-indexerd (docs: ATH per-day high). Otherwise the fold is still running (st_indexer_ath_high_fold_pending_days). Meanwhile the raw seed runs up to its 8000/day budget."
        - alert: StIndexerdAthDailyHighRuleMismatch
          expr: |
            (max by (namespace) (st_indexer_ath_daily_high_activation{namespace="trenchers"}) == 0)
            and
            (max_over_time((max by (namespace) (st_indexer_ath_daily_high_activation{namespace="trenchers"}))[30m:1m]) == 0)
            and
            (count_over_time((max by (namespace) (st_indexer_ath_daily_high_activation{namespace="trenchers"}))[30m:1m]) >= 30)
          for: 0s
          labels: { severity: warning , tier: app }
          annotations:
            summary: "ATH daily-high view predates this build's rule hash: the fold will never complete"
            description: "No ~high_mv activation matches this binary's rule (grep the indexer log for 'no activation record for this binary's rule'). Nothing recovers it by itself."
        - alert: StIndexerdCandleDayHighGateClosed
          expr: |
            (max by (namespace) (st_indexer_candle_day_high_complete{namespace="trenchers"}) == 0)
            and (max_over_time((max by (namespace) (st_indexer_candle_day_high_complete{namespace="trenchers"}))[6h:1m]) == 0)
            and (count_over_time((max by (namespace) (st_indexer_candle_day_high_complete{namespace="trenchers"}))[6h:1m]) >= 360)
          for: 0s
          labels: { severity: warning , tier: app }
```

Severity: warning (ticket), no page: the fallbacks keep serving, and the only harm is missing/late ATH and raw-scan cost. Escalate to `critical` + `pager: call` only for the combination "both gates closed" (`ath_daily_high_complete == 0 and candle_day_high_complete == 0`), because then no cold card has any ATH. Add that as a fourth rule if wanted. The rule hash alert fires 30 min after a deploy that changes the formula; the 6 h one catches a fold that is stuck. Note the gauges are per pod and absent while a pod boots, hence `max by (namespace)` plus the count guard. Alerts need `promtool` tests and an ALERTS.md row (as for #4824); not written here.

## Evidence index
- Ledger rows and fold counts: queries on `pulse.mint_daily_repair_pending` (mints `~high_mv`, `~highfold`, `~high_fold_done`), 2026-11-23 ~15:05Z.
- View text: `system.tables` for `pulse.mint_daily_high_mv`.
- Metrics: `st_indexer_ath_daily_high_complete`, `_activation`, `_read_total`, `st_indexer_ath_seed_total`, `st_indexer_ath_raw_read_total`, `st_indexer_candle_day_high_complete` on `franktrench-production`.
- Deploys: `gh run list --workflow deploy-frankfurt.yml` (24fbadf677 started 2026-11-17 20:32:07Z).
- Code: `crates/st-indexer/src/{ath_daily_high.rs, ath_high_fold.rs, trade_backfill.rs, cold_header_fill.rs, search_ch.rs, fanout/data_quality.rs, quote_scale_repair/settle.rs, counters_reconcile.rs, persistence/clickhouse.rs}`, `migrations/clickhouse/{0174,0192}`, `docs/architecture/st-indexerd.md` (ATH per-day high).
- Not done: I did not compute the binary's hash independently (no build); the hash value comes from the indexer's own log line, and the formula difference was shown from the code diff and the deployed view text.
