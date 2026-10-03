# P3 · Alerts that were missing

**Opened:** 2026-10-01 · **Done:** 2026-10-03 · **Verdict:** DONE (merged #2966, loaded on prod with main 200010ba4; first 24 h measured 2026-10-03 14:02 UTC; one follow-up: the `ClickHouseDiskBusy` pager decision after units 7 + 16)
**Evidence folder:** `evidence/2026-10-01-P3/` (every number below is a `prom_query` against prod Prometheus on 2026-10-01 ~05:20 UTC through the read-only ops MCP; the queries are reproduced inline so they are re-runnable)

## 1. What it is
Alert rules for the signals that had none when the 2026-09-26..30 incidents happened. Not a table or a query family: a **control**. Who writes it: this PR (`solana-terminal` branch `feat/ch-missing-alerts`, one new rule group `trenchers.clickhouse.optimization` in `k8s/frankfurt/monitoring/clickhouse-program-alerts.yaml`, applied by the existing `deploy-monitoring` job; no new manifest to list). Who reads it: Alertmanager. No rule carries `tier`, so every alert in the group, warning and critical alike, is delivered by the `tier != "app"` route to `slack-infra` (#infra-alerts; critical only changes the title emoji), plus the ops platform and GlitchTip. The `severity = "critical"` route is `null` under the current incident mute, so a critical here gets no extra delivery (Alertmanager routing deliberately not changed). Decision: **build, with the plan's thresholds, on series that exist today** (ClickHouse exporter `:9363`, node-exporter through the `clickhouse:*` recording rules, the st-indexerd writer counter). No dependency on P2's `log_comment` shape ids. Two existing rules are tightened or replaced instead of duplicated (§4).

## 2. Current state (production, 2026-10-01 ~05:20 UTC, before this unit)

Which signals had **no alert**, with the incident each missed:

| Signal | Alert before P3 | What happened unalerted | Measured now (prom_query) |
|---|---|---|---|
| trades flush cadence (commits/h) | none (`ClickHouseWriterStalled` covers silence, not speed) | **09-26 → 09-29**: writer fell to a 1 s flush, 3,600+/h, 702 k parts/day, 426 GB/day merge writes, 3.3 days | 786/h now, 797/h 24h avg; **7-day max 4,846/h** (`max_over_time((sum(rate(st_indexer_ch_inserts_total{namespace="trenchers",table="trades",outcome="committed"}[15m]))*3600)[7d:5m])`) |
| new parts/h vs its own baseline | only the ABSOLUTE `ClickHousePartsPerHourHigh` (> 20 k/h), which was already red before the regression and so said nothing new | same regression: 18 k → 63 k/h | 18,583/h now; 7d avg (offset 1h) 24,930/h; **7d max 62,892/h** (`clickhouse:parts_created:rate15m*3600`) |
| Code 159 timeouts per hour | `ClickHouseQueryTimeouts` = > 50 per **15m**, `for: 0m` (burst only); `ClickHouseTimeoutsHigh` = > 300 per 6h | the steady **2,000-2,800/day** through September | 2,802 in 24h; 2,259/day over 7d; **34% of the week's hours > 100/h** (`avg_over_time((sum(increase(ClickHouseErrorMetric_TIMEOUT_EXCEEDED[1h])) > bool 100)[7d:5m])` = 0.343) |
| Code 164 READONLY | none | **09-29/30 storm**: one caller failed 100% for 20 h; fixed on prod 09-30 14:06 UTC | 8,535 over 7d; 1,951 in the last 24h; **0 in the last 6h** |
| INSERT parse errors (Code 117) | none | **~257-300/day**, every day, rows the writer believes landed | 2,028 over 7d; 307 in 24h; 0 in the last hour |
| data disk busy | `ClickHouseIoPressureHigh` (container IO-PSI > 0.4), which the 08-25 audit showed stays < 0.1 with the disk at its IOPS cap; no utilisation rule | **65-87% busy** on the single-mint scan workload (§C row 1) | 0.91 now; 24h avg 0.669, max 0.919; 7d avg 0.666; **above 0.7 for 46.3% of the week**, above 0.85 for 5.2% (`clickhouse:data_disk_busy:ratio10m{device="sdb",nodename="aks-chpoole4-36914366-vmss000000"}`) |
| mutations executing | none | §C row 6: mutations as a queue and as repair | `ClickHouseMetrics_PartMutation` > 0 for 0.9% of the week, max 10 at once |
| parts per partition (program line) | only the parts-bomb pack: `ClickHouseMaxPartsRatchet` (2h floor > 500) and `...Critical` (> 1500) | two frozen Blob partitions sat at ~300 parts under both lines | **330 now, 7d minimum 293** |
| backup age | `ClickHouseBackupStale` (> 2h) + 5 siblings in `monitoring-alerts-backup.yaml`, loaded (`prometheus_rule_group_rules` = 6 per the P1 card) but inert until the sidecar is scraped | n/a (P1) | untouched by this unit |

## 3. Best possible
The plan's §L sketches, verbatim, where a series exists today; every threshold tested at the level the incident measured and at the steady state, so the rule fires on the way back to the old world and is quiet at the target. What is NOT possible yet and deliberately left out: per-shape timeouts/latency (`ClickHouseInteractiveP95`, `ch_query_duration_quantile{lane,shape}`) need P2's `log_comment` and an exporter; `ClickHouseInsertLatencyHigh`, `ClickHouseWriterSpilling/Dropping`, `ClickHouseMissingSlots`, `ClickHousePhantomUnrepaired` need writer counters the final design adds in units 10 / 11; `ClickHouseMergeBacklog` needs a pool-size series baseline. Alternatives considered: (a) a new manifest file: loses to a new group in the already-applied program file (a manifest nobody lists in deploy-frankfurt does not exist); (b) hard-coding the 5 s batch age in the alert: loses to a recording-rule constant read with `scalar()`, changed in one place; (c) `pager: call` on the disk rule: loses, because the rule is true 46% of the time today and a chronically firing voice page deafens the pager (the Jul 23-26 lesson in `monitoring-alerts.yaml`).

## 4. The change
PR: `solana-terminal` `feat/ch-missing-alerts` → `dev` (URL in the ledger row). Files:

- `k8s/frankfurt/monitoring/clickhouse-program-alerts.yaml`: new group `trenchers.clickhouse.optimization`, 2 recording rules + 10 alerts.
- `k8s/frankfurt/monitoring/monitoring-alerts.yaml`: `ClickHouseQueryTimeouts` (the 15m burst rule) removed, pointer comment left; `ClickHouseQueryTimeoutsStorm` unchanged.
- `k8s/frankfurt/monitoring/tests/clickhouse_optimization_alerts_test.yaml`: 23 promtool test groups (fire at the incident's level, quiet at steady state, label/namespace scoping, the derived threshold).
- `docs/architecture/clickhouse-observability.md` §8 (rule table, day-one state, response queries); `k8s/frankfurt/docs/ALERTS.md` catalog rows.

| Rule | Expression (summary) | Threshold | Severity |
|---|---|---|---|
| `clickhouse:writer_max_batch_age_seconds{table="trades"}` (record) | `vector(5)` | the ONE place the 5 s timer is written for alerting; mirrors `CH_WRITER_MAX_BATCH_AGE_MS=5000` | — |
| `clickhouse:parts_created_per_hour:baseline7d` (record) | `avg_over_time(clickhouse:parts_created:rate15m[7d] offset 1h) * 3600` | the hour being judged is excluded | — |
| `ClickHouseFlushContract` | trades committed batches/h (15m rate) `> 1.5 * scalar(3600 / constant)` | > 1,080/h for 30m | warning |
| `ClickHouseNewPartsRateHigh` | parts/h `> 2 * baseline7d and > 3600` | 2x, floor 1 part/s, for 30m | warning |
| `ClickHouseQueryTimeouts` (moved, redefined) | `increase(TIMEOUT_EXCEEDED[1h]) > 100` | for 1h; **expected red** | warning |
| `ClickHouseQueryTimeoutsBurst` | `increase(TIMEOUT_EXCEEDED[15m]) > 50` (the old 15m line, kept; Greptile P1) | `for: 0s` | warning |
| `ClickHouseReadonlyRejections` | `increase(READONLY[1h]) > 10` | — | warning |
| `ClickHouseInsertParseErrors` | `increase(CANNOT_PARSE_INPUT_ASSERTION_FAILED[1h]) > 0` | — | warning |
| `ClickHouseDiskBusy` | `clickhouse:data_disk_busy:ratio10m > 0.7` (by `nodename`/`device`, no address pinned) | for 30m | **critical** (delivered to slack-infra like the rest), no `pager:` |
| `ClickHouseMutationBacklog` | `max by (namespace) (PartMutation) > 0`: parts executing NOW; a mutation stalled between retries reads 0 | for 15m | warning |
| `ClickHouseMutationsThrottled` | `increase(DelayedMutations[15m]) + increase(RejectedMutations[15m]) > 0`: the stuck-mutation backstop (server guard `number_of_mutations_to_delay` = 500 unfinished per table, 24.8 default; no scraped series exports `system.mutations`) | `for: 0s` | warning |
| `ClickHousePartsPerPartitionHigh` | `max by (namespace) (MaxPartCountForPartition) > 150` | for 30m; **red until unit 21** | warning |

Untouched, confirmed: `ClickHousePartsPerHourHigh`, `ClickHouseTimeoutsHigh` (09-20 gates), `ClickHouseMaxPartsRatchet`, `ClickHouseMaxPartsPerPartitionCritical`, the six `ClickHouseBackup*` rules.

Parity check: `scripts/check-alert-rules.sh` locally with promtool 3.6.0 (the CI pin): every rule file lints `--lint-fatal`, the merged set has no duplicate, and every test file under `tests/` passes (output in the PR). Rollback: revert the PR; the rule group disappears on the next deploy-monitoring run, `ClickHouseQueryTimeouts` returns to its 15m definition. Hand steps for Anand: merge the PR into `dev` (then `dev → main` on the usual cadence); nothing else, the deploy job applies the manifest.

## 5. Measured after (production, dated)
Post-deploy check, to run once the deploy-monitoring job has applied the manifest:

```
prometheus_rule_group_rules{rule_group=~".*optimization.*"}        # expect 12 (2 recording rules + 10 alerts)
count(ALERTS{alertname=~"ClickHouse(FlushContract|NewPartsRateHigh|QueryTimeouts|QueryTimeoutsBurst|ReadonlyRejections|InsertParseErrors|DiskBusy|MutationBacklog|MutationsThrottled|PartsPerPartitionHigh)", alertstate="firing"})
clickhouse:writer_max_batch_age_seconds                             # expect 5, table="trades"
clickhouse:parts_created_per_hour:baseline7d                        # expect ~25k on day one, settling to ~18-19k
```

| Rule | Expected initial state (from §2's numbers) | Measured after deploy | Source |
|---|---|---|---|
| `ClickHousePartsPerPartitionHigh` | **firing** (330 > 150) until unit 21 | firing now (70 samples/24 h) ✓ as expected | `ALERTS` |
| `ClickHouseQueryTimeouts` | **firing** most hours (34% of hours > 100/h) until units 7 + 16 | firing now (29 samples/24 h) ✓ as expected | `ALERTS` |
| `ClickHouseDiskBusy` | **firing** for stretches (above 0.7 46% of the time) until units 7 + 16 | fired in stretches (32 samples/24 h), not firing at 14:02 ✓ | `ALERTS` |
| `ClickHouseInsertParseErrors` | **firing** in bursts daily (~300/day) until the producer is found | fired in bursts (119 samples/24 h) ✓ | `ALERTS` |
| `ClickHouseFlushContract` | quiet (786/h vs 1,080/h) | quiet ✓ | `ALERTS` |
| `ClickHouseNewPartsRateHigh` | quiet (18.6 k/h vs 2 x 24.9 k/h) | quiet ✓ | `ALERTS` |
| `ClickHouseReadonlyRejections` | quiet (0 in 6h) | quiet ✓ | `ALERTS` |
| `ClickHouseMutationBacklog` | quiet | quiet ✓ | `ALERTS` |
| `ClickHouseMutationsThrottled` | quiet (0 delayed / 0 rejected over 7d) | quiet ✓ | `ALERTS` |
| `ClickHouseQueryTimeoutsBurst` | as the old 15m `ClickHouseQueryTimeouts` (bursts > 50/15m) | fired in bursts (25 samples/24 h) ✓ | `ALERTS` |
| `prometheus_rule_group_rules{rule_group=~".*optimization.*"}` | 12 | **12** ✓; all 12 rules health=ok; `clickhouse:writer_max_batch_age_seconds{table="trades"}` = 5 ✓; `parts_created_per_hour:baseline7d` = 25,566 ✓ (day-one ~25 k) | prom_query |

"Tested by a synthetic condition" (the plan's done-when): the promtool cases ARE the synthetic conditions (each rule driven at the incident's measured level and at the steady state); the live confirmation is the four expected-red rules firing on day one with the values above.

## 6. Verdict
**DONE 2026-10-03** (evidence `evidence/2026-10-02-post-deploy/``prometheus.txt`): merged, 12 rules loaded and healthy, the four expected-red rules fired, the five expected-quiet rules stayed quiet for 24 h. Still open: revisit the `ClickHouseDiskBusy` `pager:` decision after units 7 and 16. Original criterion: DONE requires: the PR merged, `prometheus_rule_group_rules` = 10, the four expected-red rules firing with the values in §5 and the five expected-quiet rules not firing over the first 24h, and the `ClickHouseDiskBusy` `pager:` decision revisited after units 7 and 16.

## 7. Final document update
`final-production-clickhouse.md` §L: the eight sketches marked LIVE (pending merge) with their final expressions; §C row 10's "no alerts on the signals that mattered" closed for these eight. LEDGER row P3 updated with the PR URL. (Both edits are for the program owner; this card does not touch other files in `architect/`.)
