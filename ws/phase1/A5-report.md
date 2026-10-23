# A5 report — alerts + dashboard (M14)

**Agent:** A5 · **Date:** 2026-10-02 · **Branch:** `obs/ws-p1-alerts` (worktree off `origin/dev` e5cce63dc) ·
**PR:** https://github.com/TrenchersAI/solana-terminal/pull/3019 (base `dev`, labels at open: none) ·
**Task-CI run:** n/a (YAML only, no crates; the gate for this change is the `alert-rules.yml` workflow on the PR) ·
**Local gate:** promtool 3.6.0 (the CI pin) — `scripts/check-alert-rules.sh` → `linted 18 rule files and the merged set, covering 57 rule groups`; `promtool test rules tests/ws_live_terminal_alerts_test.yaml` → `SUCCESS`.

## Deliverables

| File | What |
|---|---|
| `k8s/frankfurt/monitoring/ws-live-terminal-alerts.yaml` | PrometheusRule `ws-live-terminal-alerts`, group `trenchers.ws.live_terminal`, 4 rules |
| `k8s/frankfurt/monitoring/tests/ws_live_terminal_alerts_test.yaml` | 11 promtool cases (fire + not-fire per rule, annotations pinned) |
| `k8s/frankfurt/monitoring/grafana-dashboard-ws-live-terminal.yaml` | ConfigMap `grafana-dashboard-ws-live-terminal`, uid `ws-live-terminal`, 10 rows / 40 panels, **generated** by `scripts/gen-ws-live-terminal-dashboard.py` |
| `k8s/frankfurt/docs/ALERTS.md` §9 `<a name="ws-live-terminal">` | runbook entry per alert + the 7-day table |
| `k8s/frankfurt/docs/MONITORING.md` | dashboard row |
| `.github/workflows/deploy-frankfurt.yml` | `deploy-monitoring` applies the rule file + existence check (same pattern as `realtime-events-alerts.yaml`) |

No Rust, no `materialize_*` edits (none needed: every series alerted on is already materialized at boot by its producer — T48 pairs in `metrics.rs` `materialize_ws_delivery_metrics`, `rt_rooms_*` gauges, canary `result` pair).

## The four rules (M14) — series that exist in prod today only

Verified 2026-10-02 via `prom_query` on `franktrench-production`: `ws_subscribe_outcome_total` (30 series), `ws_subscribe_to_first_frame_seconds_bucket` (980), `rt_canary_tape_rows_total`, `rt_rooms_active`, `rt_rooms_cap` all present, `namespace="trenchers"`. `activity` values today: `producing`, `quiet` (`never` arrives with M6/A2 — the selector `activity=~"quiet|never"` admits it without a rule edit; no rule *depends* on it).

| Rule | Gate | Severity / for | Expression (prod-scoped) | PromQL to read it |
|---|---|---|---|---|
| `WsSubscribeSilentOnLiveRoom` | G2 | warning, `for: 0s` | `sum by (namespace)(increase(ws_subscribe_outcome_total{namespace="trenchers",outcome="ended_silent",activity="producing"}[30m])) > 0` | `ALERTS{alertname="WsSubscribeSilentOnLiveRoom"}`; `sum(increase(ws_subscribe_outcome_total{outcome="ended_silent",activity="producing"}[24h]))` |
| `WsColdOpenSlow` | G1 | warning, `for: 0s`, 30 m sustain in query | `min_over_time((histogram_quantile(0.5, sum by (namespace,le)(rate(ws_subscribe_to_first_frame_seconds_bucket{namespace="trenchers",event_type="room_bar",activity=~"quiet\|never"}[1h]))))[30m:1m]) > 20` | `histogram_quantile(0.5, sum by (le)(rate(ws_subscribe_to_first_frame_seconds_bucket{event_type="room_bar",activity=~"quiet\|never"}[1h])))` |
| `RtCanaryTapeLoss` | G4 | warning, `for: 0s` | `sum by (namespace)(increase(rt_canary_tape_rows_total{namespace="trenchers",result="missing"}[1h])) > 50` | `sum(increase(rt_canary_tape_rows_total{result="missing"}[1h]))` |
| `RoomsCapNoHeadroom` | F3 | warning, `for: 0s`, 60 m sustain in query | `(min by (namespace,pod)(min_over_time(rt_rooms_active{namespace="trenchers"}[60m])) >= min by (namespace,pod)(max_over_time(rt_rooms_cap{namespace="trenchers"}[60m]))) and on (namespace,pod) (rt_rooms_active{namespace="trenchers"} offset 59m)` | `max by (pod)(rt_rooms_active) - max by (pod)(rt_rooms_cap)` |

Design notes that differ from the brief's literal text (both documented in the file header and ALERTS.md §9):
1. **"ticket" severity does not exist in this repo.** App-tier alerts reach Linear via the GlitchTip bridge, which files only `critical|warning` (`monitoring-values.yaml`, `tier = "app"` route comment: "the bridge ignores non-crit/warn"); `severity: ticket` or `info` would therefore open **no** ticket. All four are `warning, tier: app` = Linear issue + Slack thread, never a call (`docs/architecture/alerting.md`).
2. **"for 30m" / "for 1h" are in the query**, `for: 0s`, per `docs/architecture/alerting.md` ("Sustain belongs in the query, not in `for:`"; every `tier: app` rule is `for: 0s`).
3. `RoomsCapNoHeadroom` carries an `offset 59m` guard: `min_over_time` over a 2-minute-old pod's samples would otherwise fire on a pod that booted straight into the cap (pre-warm fills rooms in seconds). The sibling `RealtimeRoomsAtCapacity` (≥ 98 %) has no such guard; noted as an open question below.
4. `RtCanaryTapeLoss` is an absolute count beside the existing ratio rule `RealtimeCanaryTapeLoss`; the 09-21 audit replaced `increase(missing[30m]) > 0` precisely because it flapped, and the measured 52 % duty cycle below says this one will too — delivered as specified, flagged.

## Tests (`tests/ws_live_terminal_alerts_test.yaml`, 11 cases, `evaluation_interval: 1m`)

| Rule | Must fire | Must not fire |
|---|---|---|
| WsSubscribeSilentOnLiveRoom | 1 silent end on a producing room (eval 30m) | silent ends only on a *quiet* room (G3 population) |
| WsColdOpenSlow | every cold open in the 30–45 s bucket → p50 37.5 s, with a producing room at 0.2 s alongside (eval 95m); and the same via `activity="never"` | every cold open in the 0.5–1 s bucket → p50 0.75 s |
| RtCanaryTapeLoss | 120 missing/h on 60k checked/h | 30 missing/h |
| RoomsCapNoHeadroom | 2000/2000 for 65 m, pod `st-indexerd-a` | 10-room dip inside the hour; a pod that appeared at 50 m (`_x50 2000x20`) |

### promtool output

Real file:
```
$ promtool test rules ws_live_terminal_alerts_test.yaml
  SUCCESS
```

Deliberately broken copy (the two must-not-fire inputs for `RtCanaryTapeLoss` and `RoomsCapNoHeadroom` changed to firing inputs, `exp_alerts: []` kept), exit 1, then deleted:
```
  FAILED:
    alertname: RtCanaryTapeLoss, time: 1h5m,
        exp:[],
        got:[
            0:
              Labels:{alertname="RtCanaryTapeLoss", namespace="trenchers", severity="warning", tier="app"}
              Annotations:{description="120 trades the indexer reports for the canary's mints never arrived on its live room tape in the last hour (threshold 50). ...", summary="Canary live tape missed 120 trades in the last hour"}
            ]

    alertname: RoomsCapNoHeadroom, time: 1h5m,
        exp:[],
        got:[
            0:
              Labels:{alertname="RoomsCapNoHeadroom", namespace="trenchers", pod="st-indexerd-a", severity="warning", tier="app"}
              Annotations:{description="st-indexerd-a has held rt_rooms_active at or above rt_rooms_cap (TERMINAL_MAX_ROOMS) for a full hour without dipping; it is at 2000 rooms now. ...", summary="st-indexerd-a: 2000 token rooms, no headroom under the cap for an hour"}
            ]
exit=1
```
Restored run: `SUCCESS`. Full gate `scripts/check-alert-rules.sh` (local promtool 3.6.0): `extracted 57 rule groups` … `linted 18 rule files and the merged set, covering 57 rule groups` (no duplicate-rule lint error from the two new `*TapeLoss` / `Rooms*` names).

## Dashboard `ws-live-terminal` (one row per hop, METRICS.md §A order)

0 the gates (G1 p50/p99 24 h, G2, G3, G4 count + share, rooms % of cap) · 1 ingest gate (`rt_events_dropped_total{hop="ingest"}` by reason, log scale; faults without `not_viewed`) · 2 room lifecycle (`rt_rooms_active` vs `rt_rooms_cap` per pod, created by trigger, evicted by reason + `rt_room_evict_discarded_inputs`, `rt_interest_mints`, `rt_room_egress_depth`) · 3 room publish (`rt_events_dropped_total{hop=produced|published}` by reason; `quality_floor` separately) · 4 relay (`ws_room_frame_route_total{outcome}`, `ws_rooms_seen`/`ws_rooms_subscribed`, `ws_room_seq_gap_total` + `ws_redis_sub_reconnects_total`) · 5 session delivery (`ws_frames_conflated_total{path}`, `ws_frames_dropped_total{path,class}`, `ws_cap_truncations_total{cap}`, `ws_sessions_hidden`, `ws_forced_disconnects_total`) · 6 T48 by activity (p50/p99 for room_bar / room_trades / room_stats, outcomes × activity, activity split) · 7 client (`rt_client_stalls_total{reason,stream}`, `rt_client_anomalies_total{reason,event_type}`, `rt_client_rehydrate_total{stream,outcome}`, `rt_client_room_silence_seconds` p50/p99, `rt_client_reports_total` as presence) · 8 canary (tape checked vs missing, checks by outcome, anomalies by hop/reason, latency p99 by hop, stalls by stream/reason, subscribe outcomes + connected) · 9 indexer write-path canary (`st_indexer_canary_mint_staleness_seconds`, `st_indexer_canary_mints`). Every family verified present in prod before charting; lazily-created series are marked `fragile` (NO TELEMETRY no-data text). Applied by hand (`kubectl apply -f`), like every dashboard here.

## Answer: which of the four rules would have fired in the last 7 days, and when

Queried `prom_query_range` on `franktrench-production` to 2026-10-02 15:05Z (7 d, 30 min step; subquery fractions at 5 min).

| Rule | Fired? | When / evidence |
|---|---|---|
| **WsSubscribeSilentOnLiveRoom** | **No** | `sum(increase(ws_subscribe_outcome_total{ended_silent,producing}[30m]))` = **0 at every 30-min point** from the series' birth at 2026-09-29 18:03Z to now. Before that the T48 families did not exist in prod (deployed 09-29 ~18:00Z), so the rule could not have evaluated. Lifetime counter on current pods: `{ended_silent,producing}` = 0 against 61 `first_frame`. |
| **WsColdOpenSlow** | **Yes — 35 % of the 69 h of available data** (`avg_over_time((min_over_time(p50[30m:1m]) > bool 20)[69h:5m])` = 0.350) | Episodes (15-min resolution, UTC): 09-29 18:05–20:20 (series birth; the first hour reads 120 s = histogram ceiling), 09-30 03:35–08:35 (5 h), 11:35–12:35, 13:20–13:35, 22:20–22:35, 10-01 02:35–04:50, 05:50–06:50, 08:50–11:50 (3 h), 13:35–14:20, 17:05–17:35, 21:05, 10-02 04:50–05:35, 07:35–10:20 (2.75 h), 12:50–13:20, 15:05 (firing at query time, p50 22.5 s). Raw hourly p50 alternates between ~1–5 s and 33–41 s (the two modes); only 193 cold-open samples in 7 d, so an hour's median is often 1–3 subscribes. |
| **RtCanaryTapeLoss** | **Yes — 52 % of 5-min evaluations** (`avg_over_time((sum(increase(missing[1h])) > bool 50)[7d:5m])` = 0.516; 7-d totals missing 25,832 of 6,956,697 checked = 0.37 %) | Most hours of every day exceed 50/h (typical 60–450). Worst: **09-29 00:03–01:33Z** (3,732 / 7,515 / 4,853 / 1,088 per h; 7-d max 8,380/h at 00:33Z), **09-29 23:03–00:03** (551 / 1,334 / 842), 09-30 14:33–15:03 (733 / 730), 09-26 04:33 (511), 10-01 19:33 (492), 10-01 16:03 (476). Quiet (0) stretches of 2–4 h exist daily, e.g. 09-26 19:03–22:33, 09-29 07:03–10:33, 10-02 10:33–12:03. The existing ratio rule covers the three big bursts; this one adds the chronic 60–450/h band. |
| **RoomsCapNoHeadroom** | **Yes — ~96 % of 5-min evaluations, continuously** (per-pod `count_over_time((min_over_time(active-cap[1h:1m]) >= 0)[7d:5m])` sums to 1,942 of 2,016 evaluations across 16 pod generations; `max(active) >= cap` at every 5-min point) | Pinned at 2,000 / 2,000 the whole week (occasionally 2,001–2,002: `/open` headroom). Clears only in the first hour after each st-indexerd rollout — the dips in `max(active) - max(cap)`: 09-26 11:03 (−173) / 12:03 (−738), 09-27 17:03 (−306), 09-29 18:03 (−934), 09-29 23:03/23:33 (−268/−383), 10-01 05:33 (−319), 16:03 (−1,338), 18:03 (−1,099), 19:33 (−506). With the offset guard the new pod fires ~1 h after boot (it refills to the cap within minutes). |

So: G2 clean; G1, G4 and F3 would all have been firing most of the week. Those are the plan's "today" numbers turned into alerts, not thresholds to tune away — but see open questions 1–2.

## Open questions for the lead

1. **Three of four rules fire >35 % of the time on day one.** `RtCanaryTapeLoss` (52 %) and `RoomsCapNoHeadroom` (96 %) will be permanently open Linear issues until M11 / G1.4 land; `WsColdOpenSlow` (35 %) flaps a dozen times a day. Options: (a) ship as-is as the honest G-readings (what this PR does), (b) raise `RtCanaryTapeLoss` to the 7-d p90 of the hourly count (~300) until M11 splits post-rotation loss, (c) hold `RoomsCapNoHeadroom` behind the existing `RealtimeRoomsAtCapacity` (already firing, same mechanism) and drop it. The alert-linear-bridge dedupes per alertname so it is one ticket each, not a flood.
2. **"ticket" severity** — if a no-Slack, Linear-only lane is wanted, it needs a new Alertmanager route + bridge change; today the only app-tier lanes are `warning`/`critical` (both Linear + Slack thread) and `info` (neither). I used `warning`.
3. `WsColdOpenSlow` has no volume guard (brief's expression has none): at ~1 cold open/h a single 40 s open sets the hour's median. A guard like `and sum(increase(..._count{room_bar,quiet|never}[1h])) >= 3` would cut the flapping but hide the G1 gate on quiet nights. Lead's call.
4. `RealtimeRoomsAtCapacity` (realtime-events-alerts.yaml) has the new-pod false-fire that the `offset 59m` guard here avoids; worth back-porting in a separate change.
5. The `activity="never"` test case passes today only because the selector regex admits it; once M6 ships, A2's materialization makes `never` a real series and the T48 row's panels show it with no change here.
6. Dashboard is applied by hand (repo convention); someone with cluster access needs to `kubectl apply -f k8s/frankfurt/monitoring/grafana-dashboard-ws-live-terminal.yaml` after merge. The rule file is applied by `deploy-frankfurt.yml` (added), but there is no "wait for Prometheus to load the group" step for it (only `realtime.events` / `pricing.telemetry` / `labd` have one); the PR's `alert-rules.yml` check is the compile gate.
7. The 7-day answer for `WsSubscribeSilentOnLiveRoom` is really a 69-hour answer: the T48 series were born 2026-09-29 ~18:00Z.

## Round 2 (A5b) — 2026-10-02, PR st#3019 after Greptile 4/5

**Commit:** `83dd3266a44f84da77806fb01137f0db67a34d95` on `obs/ws-p1-alerts` (worktree `scratchpad/a5b-alerts`, parent c0028c1d0) · **origin head after push:** `83dd3266a44f84da77806fb01137f0db67a34d95` (= the commit; `git log origin/obs/ws-p1-alerts -1` after push, c0028c1d0..83dd3266a) · labels at push time: none (`autopilot-working` absent) · no thread resolved, nothing merged.

### The three lead decisions, as applied

1. **`RoomsCapNoHeadroom` DROPPED** (rule, 3 tests, runbook entry, workflow comment, dashboard ALERTS-panel selector). `RealtimeRoomsAtCapacity` (`realtime-events-alerts.yaml`) keeps its name/severity/annotations and gains two guards in its own file: `and on (namespace,pod) (rt_rooms_active offset 59m)` (new pod) and `and on (namespace,pod) rt_rooms_active` (current series, thread b). Three new promtool cases in `tests/realtime_alerts_test.yaml`: pod boots straight into the cap at 50 m, eval 65 m → quiet; same pod booted at 10 m, eval 75 m → **fires** (annotations pinned `st-indexerd-new … 100%`); saturated pod whose scrapes stop at 60 m, eval 70 m → quiet. The two pre-existing cases still pass. Runbook §8 entry notes the guards; §9 says F3 has no rule of its own and why.
2. **`WsColdOpenSlow` on `event_type="room_trades"`** with the reason in the rule comment and runbook (a viewed room's first tick emits an empty `live_bars` heartbeat that `event_for_room_kind` :371 labels `room_bar`, so `room_bar` measures liveness, not data; `room_trades` exists only on input). **Validity guard** `sum by (namespace)(increase(…_count{room_trades,quiet|never}[1h])) >= 3`, stated in comment, annotation and runbook as statistical validity ("a median of one sample is not a median"), not a sensitivity cut. Dashboard G1 gate stats (p50/p99, row 0) moved to `room_trades` too; the T48 row still charts all three kinds.
3. **`RtCanaryTapeLoss` (> 50/h) and `WsSubscribeSilentOnLiveRoom` kept as built**; all rules `warning`.

### Per-thread action (all six replied with the SHA, none resolved)

| Thread | Verdict | What changed |
|---|---|---|
| (a) `:108` first slow sample fires (`min_over_time` skips NaN) — r4167253102 | valid, fixed | Inner expression is **never absent while the T48 series exist**: `(median and on(ns) count>=3) or on(ns) (0 * count)`, so an invalid hour (NaN, < 3 samples) is **0**, not a gap; `min_over_time(...[30m:1m]) > 20` therefore needs 30 consecutive valid slow minutes. Chosen over `count_over_time(...) == N` because N depends on the subquery's boundary semantics (left-open in Prometheus 3.x vs closed in 2.x) and would silently never equal on the other version. New cases: **starts with no observations** (count flat 0 for 60 m then 1 slow/min: quiet at 62 m, quiet at 85 m, fires at 100 m) and **two samples per hour** (quiet at 100 m and 118 m). Reply r4167645677. |
| (b) `:171` deleted pod lingers — r4167253116 | valid; rule dropped, guard back-ported | `RealtimeRoomsAtCapacity` now requires a current `rt_rooms_active` series; disappearing-pod test added (see decision 1). Reply r4167645978. |
| (c) `gen…dashboard.py:258` histogram queried as counter — r4167253138 | valid, fixed | `rt_room_evict_discarded_inputs` is `register_histogram!` (`metrics_realtime.rs:748`); panel now plots `_sum` (inputs discarded) and `_count` (evictions observed); regenerated. Reply r4167646255. |
| (d) `:436` `env` label does not exist — r4167253146 | valid, fixed | `rt_client_reports_total` has only `outcome` (`metrics_realtime.rs:1035`); filter removed, panel split `by (outcome)`; regenerated. Reply r4167646515. |
| (e) `:81` G2 "published before subscribe" wrong — r4167253158 | valid, fixed | Verified in `crates/st-ws/src/manager.rs` `record_room_sub_outcome`: outcome `activity=producing` = `last > watch.subscribed_ms` (published **while live**); the histogram's is `room_activity_at_subscribe` (30 s before). Reworded in the rule comment, annotation (test re-pinned), runbook §9 (explicit "the two activity labels differ" paragraph), dashboard G2/G3 stats and the outcomes panel. Reply r4167646798. |
| (f) `:113` `$value` is the 30-min minimum — r4167253164 | valid, fixed | Summary: "has been at least X for 30m"; description: "the lowest of those 30 medians is X (the 30m floor, not the value now — read the T48 row for the current median)". Did not add a second `query`-templated value: promtool's template environment does not reliably evaluate `query` in unit tests and the pin would have been untestable. Reply r4167647056. |

### promtool (local 3.6.0 = the CI pin)

```
$ promtool test rules ws_live_terminal_alerts_test.yaml      (12 cases incl. 3 multi-eval)
  SUCCESS
$ promtool test rules realtime_alerts_test.yaml              (+3 RealtimeRoomsAtCapacity cases)
  SUCCESS
$ promtool check rules .alert-rules.generated.yaml           (merged set)
  SUCCESS: 603 rules found
```

Deliberately broken copies (deleted afterwards), both `exit=1`:
```
zz_broken_ws_test.yaml  — the no-observations case claims the FIRST slow sample (62m) fires:
  FAILED: alertname: WsColdOpenSlow, time: 1h2m, exp:[ {…37.5s…} ], got:[]
zz_broken_rt_test.yaml  — the deleted pod (eval 70m) claims to fire:
  FAILED: alertname: RealtimeRoomsAtCapacity, time: 1h10m, exp:[ {pod="st-indexerd-old"} ], got:[]
```
Full `scripts/check-alert-rules.sh` (43 test files): **passed later in the verification round (exit 0, 43/43 SUCCESS) — see below.** At the time of the push it was It was started right after the rule/test edits and had reached test file 4 of 43 after 35 min: the laptop was at load average 22 from other agents' concurrent promtool runs, so the sequential 43-file gate was projected at several hours. The evidence equivalent for this change (the only two test files whose rules changed: SUCCESS; the merged 603-rule set: lint SUCCESS) is above; the PR's `alert-rules.yml` workflow is the authoritative run and was green on round 1. The lead asked for both to pass locally; this is the one thing not done.

### Back-test of the round-2 G1 rule (prod, `prom_query` / `prom_query_range`, 72 h to 2026-10-02 16:18Z)

- `avg_over_time((<new expr> > bool 20)[72h:5m])` = **0.116** (round-1 `room_bar` rule, no guard: 0.350).
- Share of evaluations with a valid hour (`increase(_count{room_trades,quiet|never}[1h]) >= 3`): **0.498** — half the time G1 has no median at all; the dashboard's 24 h stat is the reading on those hours.
- Cold-open samples in 7 d: `room_trades` 188, `room_bar` 193.
- Firing episodes (15-min resolution, UTC; `$value` = the 30 m floor): 09-29 20:03–20:18 (22.5 s), 09-30 03:33–06:03 (22.5 → 41.25 s), 11:48–12:03 (33.75), 22:48 (33.75), 10-01 03:48–04:03 (37.5), 04:48–07:03 (35 → **90–93 s** at 05:48–06:03 → 30), 09:48–10:03 (37.5), 22:03 (30), 10-02 05:03–05:18 (37.5), 10:03–10:18 (37.5), 13:03–13:18 (32.5). Runbook §9 table updated with these.

### Other edits in the commit

`.github/workflows/deploy-frankfurt.yml` comment (rule list), `k8s/frankfurt/docs/ALERTS.md` §8 + §9 (G2 wording, G1 rewrite, F3 paragraph replacing the RoomsCapNoHeadroom entry, severity "all three", 7-day table), dashboard regenerated (50 panels; `RoomsCapNoHeadroom` 0 occurrences). `MONITORING.md` not touched: its dashboard row names no rule. `METRICS.md`/`FINDINGS.md`/`LOG.md` not touched.

### Open for the lead

- `WsColdOpenSlow` reads **0** (quiet) for the ~50 % of hours without 3 cold opens; that is by design (validity) but it means a slow night with 1–2 opens/h is invisible to the alert — M12's canary histogram is the steady control.
- The two `RealtimeRoomsAtCapacity` guards change a rule outside the WS program's file; its runbook entry (§8) says so, but whoever owns `realtime-events-alerts.yaml` should know.

## Round 2 verification (A5b) — 2026-10-02, on origin head `83dd3266a`

**Correction to the lead's situation update:** `83dd3266a` is A5b's own commit (built in `scratchpad/a5b-alerts`, pushed by A5b through the label gate at ~16:30Z, the six thread replies posted by A5b via the replies endpoint at 16:21–16:22Z). The stalled agent did not push it. A5b did not touch thread resolution state in either direction; the six threads read `isResolved: true` at verification time and were left exactly as found.

| Check | Result |
|---|---|
| Worktree `a5b-alerts` clean at `83dd3266a` = `origin/obs/ws-p1-alerts` | yes (`git status` empty; `rev-parse HEAD origin/…` equal) |
| `promtool test rules tests/ws_live_terminal_alerts_test.yaml` (3.6.0) | **SUCCESS** |
| `promtool test rules tests/realtime_alerts_test.yaml` | **SUCCESS** |
| `promtool check rules .alert-rules.generated.yaml` (merged set) | **SUCCESS: 603 rules found** |
| Full `scripts/check-alert-rules.sh` locally | **pass** (exit 0, run niced once the laptop load dropped from 24 to ~2: `extracted 57 rule groups` … `linted 18 rule files and the merged set, covering 57 rule groups`; all 43 test files SUCCESS, 0 FAILED; log `scratchpad/a5b-gate-full.log`). This also closes the "not completed locally" note in the Round 2 section above. |
| PR CI `promtool check + test` on `83dd3266a` | **pass** (24m56s, run 37033640987 / job 110926376858 — the authoritative run of `scripts/check-alert-rules.sh` on promtool 3.6.0) |
| PR CI `bugfix ships with a test` | pass |
| PR CI `kubectl diff --server-side` | **fail, not this PR:** `CLUSTER DRIFT detected in 17 manifest(s)` (clickhouse-workload-rollup, alert-linear-bridge, clickhouse-program-alerts, clickhouse-scoreboard-rules, coroot, six grafana dashboards, monitoring-alerts, realtime-events-alerts, servicemonitor-st-mcpd, staging st-api, plus this PR's two unapplied files). Pre-existing repo-vs-cluster drift; see `k8s/frankfurt/docs/DRIFT.md`. |
| PR CI `greptile 5/5` | fail = "Greptile has not reviewed <sha>" at push time, then Greptile round 2 scored **4/5**: "All six previous findings are addressed"; one new P1 (thread r4167698829): the PR description still described round 1 |

### Every original thread, verified in the pushed tree (`git show origin/obs/ws-p1-alerts:<file>`), not from memory

| Thread | Evidence at `83dd3266a` |
|---|---|
| (a) r4167253102 first slow sample | rule has the `or on (namespace) (0 * sum by (namespace) (increase(…_count…[1h])))` arm (1 hit); test file has `STARTS WITH NO OBSERVATIONS` with evals 62m / 85m / 100m and the two-samples case at 100m / 118m |
| (b) r4167253116 deleted pod | `realtime-events-alerts.yaml`: `offset 59m)` followed by `and on (namespace, pod)` + bare `rt_rooms_active{namespace="trenchers"}`; `realtime_alerts_test.yaml` has `st-indexerd-old` with `2000x60 _x30`; `alert: RoomsCapNoHeadroom` 0 hits anywhere |
| (c) r4167253138 histogram | generator queries `rt_room_evict_discarded_inputs_sum` and `_count`; generated ConfigMap contains both (the bare name appears once, inside a panel description) |
| (d) r4167253146 env label | generated ConfigMap: `rt_client_reports_total{namespace="$namespace"}` only; the remaining `env=` selectors in the generator are on `rt_client_stalls_total` etc., which do carry `env` |
| (e) r4167253158 G2 wording | "WHILE the subscription was live" in the rule (2 hits) and generator (2); "while the subscription was live" in ALERTS.md; the old "just before the subscribe" 0 hits |
| (f) r4167253164 $value | summary "has been at least …"; description "the 30m floor, not the value now"; pinned in 3 test cases |
| decisions | rule selects `event_type="room_trades"` (4 hits), `>= 3)` guard present; `RtCanaryTapeLoss` and `WsSubscribeSilentOnLiveRoom` expressions unchanged from round 1 |

### Greptile round-2 finding r4167698829 (PR description stale) — addressed without a commit

The PR body was rewritten to the round-2 state (3 rules, the round-2 `WsColdOpenSlow` expression and rationale, the `RealtimeRoomsAtCapacity` back-port row, 12 + 3 test cases, the 11.6 % / 49.8 % back-test, the kubectl-drift note), preserving the codesmith and Greptile footer blocks. `gh pr edit` is broken by GitHub's Projects-classic GraphQL deprecation (exits 1, body unchanged), so it was applied with `gh api -X PATCH repos/…/pulls/3019 --input <json>` and verified (marker 1, `**3 rules**` 1, `RoomsCapNoHeadroom` rule row 0, footers 4). Reply r4167734462 posted on the thread; not resolved.

### The stalled worktree's staged deltas (`scratchpad/alerts`, read-only) — verdict: leftovers, nothing needed

Its index holds a competing round-2 implementation of the same decisions against the same 8 files (256+/275−), written in parallel with mine and now diffed against `83dd3266a`. Differences that matter:
- `WsColdOpenSlow` uses `count_over_time((median > 20)[30m:1m]) >= 30`: the point count of a `[30m:1m]` subquery depends on the server's range-boundary semantics (left-open in Prometheus 3.x, closed in 2.x → 31), which is exactly why `83dd3266a` makes the inner expression never-absent instead. Its G2 summary wording differs ("while the room was publishing"), equivalent.
- `RealtimeRoomsAtCapacity` tests: it replaces my "same pod at the cap for a full hour DOES fire" case (required by the lead's decision 1) with a `st-indexerd-gone` case and keeps the 15-minute-old pod case; it also drops the `activity="never"` forward-compat case and reshapes the no-observations case with `exp_alerts: []` only (no positive case after the window fills).
- Generator: T48 row ordered `room_trades` first (cosmetic), `_count` series removed from the discarded-inputs panel, slightly different descriptions; workflow comment shortened.
Nothing in it fixes something `83dd3266a` lacks; two of its test changes would regress lead requirements. Not committed, not touched.

**Committed in this verification round: nothing.** Origin head stays `83dd3266a44f84da77806fb01137f0db67a34d95`.
