# OBS: Security observability, detection, alerting, incident response (2026-10-27)

Snapshot: solana-terminal @ 894447ef (prod image 8cd98cfdb). Live checks 2026-10-27 14:30-14:50Z. Strictly read-only.
Evidence helpers: CF GraphQL (GET/POST read only, zone 9a9ae4...), ops MCP prom/logs/alerts/audit, kubectl get, az show/list.

Notation: FACT = measured in a live system or code path cited. ASSUMPTION = inferred. CF `httpRequestsAdaptiveGroups` counts are
sampled estimates (Cloudflare adaptive sampling); read totals as +/- a few percent. No secret values appear below (JWT
query strings were counted and length-measured only).

---------------------------------------------------------------------------------------------------------------------

## 1. Incident timeline 2026-10-27 (UTC), reconstructed from evidence

Host scope: the flood hit `pulse-production.trenchers.ai` only. `api-production` stayed at 0.9-2.8k req per 5 min throughout (FACT, CF).
Flood size 11:30-12:28 on pulse-production: ~32.9M requests (sum of 5-min buckets). 99.99% of the 5-min bucket query strings
were the single fingerprint `?res=1S&to=1793073114&limit=301` (1,794,648 of ~1.795M in 11:30-11:35).

| Time (UTC) | Observed fact | Source | Fact / assumption |
|---|---|---|---|
| 10-24 .. 10-27 11:28 | st-indexerd working set 19.0-19.3 GB steady (limit 20Gi = 21.47 GB, i.e. 88.5-89.9 %) | prom `container_memory_working_set_bytes` pod c9456db4-zxjvr: 19.04 GB @10:43 ... 19.30 GB @11:23 | FACT |
| 07:22:33 | `ContainerMemoryNearLimit` (80 %, severity critical, NOT pager) fires on zxjvr; `IndexerCgroupUsageHigh` 07:52. Stayed firing 4h09m until the pod died | ops alert store ids cmvqcym6.., cmvqe144.. | FACT. Slack only; no human action recorded |
| 11:25-11:29 | Baseline: pulse-production ~110-190 req/min | CF per-minute | FACT |
| **11:30 (minute)** | **First abnormal request rate: 32,123 req in the 11:30-11:31 minute** (vs 244 at 11:29). Start of flood is inside this minute, probably ~11:30:30 (ASSUMPTION on the second) | CF httpRequestsAdaptiveGroups datetimeMinute | FACT (minute), ASSUMPTION (second) |
| 11:31 | ~1.05M req in the minute (~17k req/s). Of these: 495k `l7ddos managed_challenge`, 27k `l7ddos block`, 42k `ratelimit block` (429), ~480k reached origin forwarding (edge status 499 313k, 504 110k, 522/521/520 48k, 200 only 10k) | CF minute 11:31 by securitySource/edgeResponseStatus | FACT |
| 11:31:01 | st-indexerd OOMKilled (exit 137, 20.79 GB anon RSS) | TRE-8292 (human note); first alert-store evidence is the next row | FACT per Linear; not independently re-read |
| **11:31:57** | **First pager-grade alert: `ContainerOOMKilledFallback` (pager: call) on st-indexerd-c9456db4-zxjvr.** Detection latency ~56 s after the OOM and ~90 s after flood start | ops alert store cmvqlvc9y.. startedAt 11:31:57.287 | FACT. This is the FIRST and only signal; no alert on request rate, CF mitigation volume or candle concurrency exists (see OBS-001) |
| 11:31-11:35 | L7 DDoS (managed, default sensitivity) challenges/blocks 779k+173k per 5 min starting in the first minute; 600/10s rate limit blocks 42k | CF securitySource | FACT. **L7 DDoS and the 600/10s limit both fired BEFORE any custom rule** (first custom block is 12:11) |
| 11:33:44 | `StIndexerdErrors` (critical, Loki) starts; still firing 3 h later (209 occurrences). From 10-26 its content is OTel export errors to dead Tempo, so it now carries no information (OBS-009) | alert store | FACT |
| 11:33-11:36 | Origin completes 220-240 candle reads/s then collapses; origin sees ~2.7k req/s attempts; 504/499 dominate | prom `st_indexer_terminal_http_requests_total{route="candles"}` rate 1m; CF 504/499 counts | FACT |
| 11:43:29 / 11:43:57 | `IndexerCgroupUsageHigh` / `Critical` (>85 / >92 %) on zxjvr (second container, 20.3 GB) | alert store | FACT |
| ~11:48-11:50 | Next pod `d7c67844f-lvqn2` is image `296fd725b` (NOT 91be34d9e as TRE-8292 says); cgroup >92 % at 11:50:29; `ContainerOOMKilledFallback` #2 at 11:50:57; `IndexerChRowsDropped` (critical) 11:50:39 "DROPPED 5.156k rows for trades"; `IndexerLeaderFlapping` 11:51:39 | alert store; prom `image` label on pod series | FACT. Discrepancy with TRE-8292 narrative (rollback to 91be34d9e at ~11:50). 91be34d9e pods appear from 12:03 |
| 11:55 | Flood: 1.56M challenged + 1.23M reaching origin per 5 min; two PEG TECH IPs (AS54600) = ~20 % of the top-100 IP sample; the rest are >=100 other IPs across >=32 countries | CF clientIP/clientAsn on exact fingerprint query | FACT (sampled) |
| ~12:03 | OOM #3 on `b9dd9c46b-6szbw` (alert 12:03:57) | alert store | FACT (timestamp = alert start, may lag actual kill by up to ~1 min) |
| 12:05:09 | Out-of-band `kubectl set env` on deploy/st-indexerd (11 variable names touched incl. ENVIRONMENT, ST_TEE_ENABLE, ST_RESUME_FROM_SLOT, TRUNCATION_REFILL, HOLDER_HYDRATE, SENTRY_RELEASE ...); unaudited except in managedFields | `kubectl get deploy -o json --show-managed-fields` manager `kubectl-set` time 12:05:09Z | FACT (what changed: unknown; no k8s audit log) |
| 12:09-12:11 | `ratelimit` 600/10s blocks 67k in minute 12:10; first custom-rule blocks at 12:11 | CF per minute | FACT |
| **12:11:17** | **Custom rule ab0584f9 (AS54600 + 2 IPs) live** (rule last_updated 12:11:17.70Z; TRE says 12:11:24). First human edge mitigation = **~41 min after flood start** | CF ruleset `http_request_firewall_custom` entrypoint | FACT |
| ~12:12 | OOM #4 on `b5bdc979-rh2zz` (alert 12:12:37); `RealtimeUsersSlowerThanCanary` p95 2.06 s | alert store | FACT |
| 12:11-12:19 | Flood unaffected by the AS54600 block: ~170k-425k/min still forwarded to origin and 140-370k/min handled by L7 DDoS | CF per minute | FACT. **TRE-8292 says the attacker "switches to a botnet ~12:15"; CF shows the botnet (>=100 IPs, ASNs 212238, 9009, 215373, 8075, 60781, 60068, 4812, 397423 ...) was in the traffic from the first 5-minute bucket (11:30)**; the 2 PEG IPs were a minority from the start |
| **12:17:16** | **Fingerprint rule cb881fc2 live** (`path contains "/candles" and query contains "to=1793073114"`; rule last_updated 12:17:16.20Z, matches TRE). 70k-700k/min blocked by it afterwards | CF | FACT. Origin-forwarded 'unknown' share then collapses (12:20 bucket: 605k, all 504/200) |
| 12:23:28 | Candles per-IP rate limit rule 74a8f190 (40 req/10 s per ip+colo, 60 s block) `last_updated` = 12:23:28Z (TRE says ~12:20; creation time not distinguishable from last update) | CF ruleset `http_ratelimit` | FACT (last_updated) |
| 12:26:57 | `kubectl rollout restart` st-indexerd (annotation restartedAt 17:56:57+05:30) | deploy annotation; managedFields `kubectl-rollout` 12:26:58 | FACT |
| **12:27-12:28** | **The flood stops abruptly: 542,739 req in minute 12:27, 4,094 in 12:28, 66 in 12:29.** Whatever blocked or stopped it, it was not a gradual edge effect: the rules had been blocking 700k/min for 10 minutes without reducing the send rate. Cause = attacker stopped (ASSUMPTION; attacker command-and-control not observable) | CF per minute | FACT (cliff), ASSUMPTION (cause). TRE-8292 attributes recovery to the rules; the data does not show that |
| 12:29:59 | New pod `d6867cf67-w2qmn` (91be34d9e) ready ~5 GB; handover gap recorded | TRE | per Linear |
| ~12:33 | #4049 pod `5fc8664447-w4cm2` (19a6701f7) first sample 2.0 GB; climbs 10.8 -> 12.4 GB by 12:58 | prom | FACT |
| 13:03 | #4050 pod `5997889667-qq7pn` (8cd98cfdb), 0 restarts | prom restarts_total = 0; image label | FACT |
| 13:05-13:55 | Second, smaller `/candles` burst on pulse-production: ~8-12k req/5 min `ratelimit block` (40/10s rule) + ~5k reaching origin, **almost all AS24560 (IN), many different mints, no fingerprint**. Not the botnet; likely a single-ISP crowd/scraper retrying (ASSUMPTION). Stops 14:00. Shows the 40/10s limit is blocking real-looking traffic; check for false positives | CF securitySource/clientAsn/clientRequestPath | FACT (volumes), ASSUMPTION (identity) |
| 13:30:52 | `RealtimeIndexerMemoryGrowing` (warning) fires on qq7pn: working set trending past limit within 6 h | alert store | FACT |
| **14:43 (now)** | **Stabilisation NOT demonstrated.** qq7pn working set 8.65 GB (13:03) -> 12.60 GB (14:43), heap `st_heap_live_bytes` 7.05 GB (TRE-8292 states heap ~4.7 GB and working set "flat ~8.5 GB" as of 13:10). Heap itself is growing ~2.3 GB in ~1.5 h, so `malloc_trim` cannot be the whole fix. At the observed slope the 21.47 GB ceiling is reachable in the order of hours (ASSUMPTION; trend fluctuates 10.6-12.7) | prom range 5 min step; `st_heap_live_bytes` | FACT (values), ASSUMPTION (projection) |

### Requests reaching origin vs blocked (pulse-production, 5-min buckets, 11:30-12:25; sampled)

| bucket | total | origin-forwarded (no CF action) | l7ddos challenge | l7ddos block | ratelimit block | custom block |
|---|---|---|---|---|---|---|
| 11:30 | 1,795,347 | 800,742 | 779,265 | 173,016 | 42,324 | 0 |
| 11:35 | 4,606,366 | 1,724,206 | 2,702,662 | 74,112 | 105,386 | 0 |
| 11:40 | 4,512,746 | 792,597 | 3,581,314 | 120,162 | 18,673 | 0 |
| 11:45 | 3,072,812 | 2,409,752 | 211,924 | 94,922 | 356,214 | 0 |
| 11:50 | 1,577,058 | 728,232 | 586,658 | 261,277 | 891 | 0 |
| 11:55 | 3,126,949 | 1,228,847 | 1,561,729 | 272,593 | 63,780 | 0 |
| 12:00 | 3,978,860 | 2,873,638 | 816,632 | 41,769 | 246,821 | 0 |
| 12:05 | 1,320,655 | 650,510 | 436,128 | 229,578 | 4,439 | 0 |
| 12:10 | 3,175,639 | 2,124,265 | 665,001 | 253,081 | 98,580 | 34,712 |
| 12:15 | 2,224,373 | 1,151,092 | 595,505 | 293,480 | 26,842 | 157,454 |
| 12:20 | 2,167,718 | 605,498 | 505,198 | 397,964 | 0 | 659,058 |
| 12:25 | 1,364,387 | 347,758 | 103,030 | 209,344 | 6 | 704,249 |
| **sum** | **32.92M** | **15.44M (47 %)** | **12.55M (38 %)** | **2.42M (7 %)** | **0.96M (3 %)** | **1.56M (5 %)** |

Of the 15.44M origin-forwarded requests only ~0.34M (1.0 % of the flood) were answered 200 by the origin; the rest ended 499 (client gave up),
504 (CF gateway timeout), 520-524. The origin was therefore doing expensive in-flight work for requests nobody received, which is exactly
the memory growth mechanism (a retry/abandon amplifier visible only at the edge).

**Did the 600 req/10 s limit trigger?** Yes: 0.96M blocks (3 % of the flood), in every bucket 11:30-12:15. Why insufficient (FACT + analysis):
(1) it counts per `ip.src + colo` and the botnet used >=100 IPs across >=32 countries, each below 60 req/s; (2) the candle read is the expensive
operation (15-107 s of origin time per page), so request COUNT is the wrong unit; (3) mitigation_timeout is 10 s so a blocked IP is
re-admitted almost immediately (ruleset 607f7f10: period 10, 600, timeout 10); (4) the 2 PEG IPs sending ~215 req/s were exactly
the traffic it does block but they were only ~20 % of the load.

**Was `to=1793073114` a reliable signature?** `1793073114` = **2026-10-27T03:51:54Z** (`date -u -d @1793073114`), i.e. 7 h 39 m BEFORE the flood
began (flood-start epoch ~1793100660). It is a replayed cursor, probably captured from a real page load, and it was the sole query string
in the first 5 minutes (1,794,648 of 1.795M). Collision with legitimate traffic: low but non-zero, and the rule is mint-agnostic.
A legit client sends it only if a cursor recorded at that second is replayed (stale tab, bookmark, shared link, cache), and the
rule matches by SUBSTRING (`query contains "to=1793073114"`): it also matches a millisecond-epoch `to=1793073114xxx` and any param ending in `to=`. It is trivially
bypassable (vary `to` by 1 s, add a param) so it stopped the single-fingerprint tooling, not the attacker; the sharp stop at 12:28
is not explained by it (see timeline). Frontend `to` values seen in the same CF data are 'now'-ish (`to=1793100881`).

---------------------------------------------------------------------------------------------------------------------

## 2. Findings

### OBS-001  No detection on request volume, concurrency or shedding for st-indexerd terminal reads; the flood was found only by the OOM
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: st-indexerd (`/terminal/{mint}/candles`), monitoring rules, Cloudflare
- Evidence: `st_indexer_terminal_http_requests_total{route,status_class}` exists (`crates/st-common/src/metrics.rs:17258`, labels route,status_class) but no alert references it
  (`grep st_indexer_terminal_http k8s/frankfurt/monitoring/*.yaml` hits only a dashboard); it is a COMPLETION counter, so during the flood
  it showed only 220-670 completed reads/s while the edge saw ~17k req/s; in-flight/abandoned requests are invisible. No per-route in-flight gauge is alerted. No alert on 503/shed
  rate (#4049 adds shedding; its counter is not alerted either). First alert: `ContainerOOMKilledFallback` 11:31:57 (~90 s after flood start).
  st-api has `http_requests_total{method,path,status}` and an in-flight gauge (`crates/st-common/src/metrics.rs:3502`, `crates/st-api/src/middleware.rs:588`) but alerts exist only for latency p99 global (`monitoring-alerts.yaml:2661`), traffic collapse (2689) and error-budget burn (3005+), none for per-route request RATE surge or 429/503 ratio. `ALERTS-GAPS.md:37` still says st-api has no HTTP metrics (stale).
- Missing property: detection of abuse before resource exhaustion (anomaly in request rate / concurrency / shed rate).
- Attack scenario: any L7 flood of an expensive indexer route; defenders learn about it from the OOM.
- Impact: availability; ~58 min of degradation, 4 OOMKills, data gaps.
- Exploitability conditions: public route; no per-IP bound on the candle route (the indexer applies `client_ip_key` only to marks/batch routes, `crates/st-indexer/src/http_server.rs:3400`).
- Validation: live prom queries above; code grep. Not tested by sending traffic.
- Existing controls: OOM pager alert (late), CF 600/10s, L7 DDoS (fired, partial).
- Remediation (do not implement): alert on `rate(st_indexer_terminal_http_requests_total{route="candles"})` vs baseline and on in-flight candle permits saturation / shed (503) rate; add a started-requests counter and in-flight gauge; CF notification for DDoS/rate-limit event volume to Slack.
- Regression test: promtool unit test with a synthetic 100x rate step; staged load in staging only.
- References: CWE-770, OWASP API4:2023 (Unrestricted Resource Consumption), OWASP A09.
- Related: OBS-002, OBS-004, OBS-005.

### OBS-002  Memory alert thresholds sat just above steady state; the 80 % critical alert fired 4 h earlier and did not page
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: `ContainerMemoryNearLimit` (`monitoring-alerts.yaml:4891`, 80 %, for 10m, severity critical, no pager label), `CriticalWorkloadMemoryAtLimit` (4927: >90 %, for 15m, pager: call)
- Evidence: working set 19.04-19.30 GB vs limit 20Gi (21.47 GB) = 88.7-89.9 %, below the 90 % call threshold, for 10-24 to 10-27 (prom range); `ContainerMemoryNearLimit` firing 07:22 -> 11:31 (alert store) with Slack-only routing; `RealtimeIndexerMemoryGrowing` fired again 13:30 and is still firing (warning).
- Missing property: the page tier is tuned so a permanently saturated process looks healthy to the pager.
- Impact: 4 h of unacted warning before the incident; same condition now recurring (timeline last row).
- Remediation: threshold on headroom (bytes free) or on heap-vs-limit; page when a critical-workload memory alert has been firing >N hours; fix the root cause (heap growth).
- Regression test: promtool test with 19.2 GB/21.47 GB for 6 h expecting a notification.
- Related: OBS-001, OBS-003.

### OBS-003  The primary OOM rule never fired; four OOMKills produced one alert name; calls collapse per alertname
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: Medium   Confidence: Medium
- Affected: `ContainerOOMKill` (`monitoring-alerts.yaml:1726`, kmsg counter, pager: call) and `ContainerOOMKilledFallback` (1736)
- Evidence: `count(container_oom_events_total)` = 581 series exist, yet the ops alert store contains no `ContainerOOMKill` for st-indexerd on 10-27, only `ContainerOOMKilledFallback` (pods zxjvr 11:31:57, lvqn2 11:50:57, 6szbw 12:03:57, rh2zz 12:12:37; plus tempo-0 since 10-26 18:07 in ns monitoring). All four share ONE alertname; the Azure bridge splits by `alertname` (memory ops-pager-banner-per-alertname.md), so on the pager the 2nd-4th OOMs are most likely the same open episode, not new calls (ASSUMPTION; Azure call records not read). `pager_call_gaps_test.yaml` is the only test touching these rules; there is no promtool test of the kmsg rule firing.
- Missing property: reliable, per-event paging for crash loops of a critical service.
- Remediation: find why the kmsg expression did not fire (label mismatch or counter reset); add a per-pod key to the Azure alert or a repeating re-notify; assert with promtool.
- Validation needed: `increase(container_oom_events_total{pod=~"st-indexerd.*"}[10m])` history for 11:30-12:30; Azure action-group call log.
- Related: OBS-002.

### OBS-004  No access log at the indexer (no client IP, UA, method, path, status); only the edge can attribute
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: st-indexerd http_server; also st-api (partial)
- Evidence: no `TraceLayer` outside st-api (`grep -rl TraceLayer crates` -> `crates/st-api/src/router.rs` only); the indexer reads `CF-Connecting-IP` only to key the marks/batch limiters (`crates/st-indexer/src/http_server.rs:3372-3410`), never logs it; UA is never read anywhere in the indexer path. st-api: `trace_http` puts `client.ip` into the request span so every log event carries it (`crates/st-api/src/middleware.rs:544-553`, live line in Loki confirms `"client.ip":"2a02:..."` inside `access` audit lines) but there is NO per-request access line (method/path/status/duration/UA); `TraceLayer` default is DEBUG (`router.rs:768`) so is off at INFO. UA is not logged by any service. The only attributable evidence is Cloudflare analytics (retention-limited) and the ops audit store.
- Missing property: forensic attribution at origin (who, what, how often) independent of the CDN.
- Impact: the incident source was identified only from CF GraphQL; if CF analytics are unavailable or aged out, no origin evidence remains. Loki retention 168 h (loki-values.yaml:19).
- Remediation: structured per-request access log (ip from CF header, UA hash, route, status, latency) at least sampled and always on shed/5xx/4xx; shed events log ip+mint.
- Regression test: integration test asserting a log record per request with `client_ip` for `/terminal/*`.
- Related: OBS-001, OBS-016.

### OBS-005  Edge detection and escalation are manual and slow; CF alerting could not be verified
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: High   Confidence: Medium
- Affected: Cloudflare zone trenchers.ai (Pro), account 046a99...
- Evidence: L7 DDoS managed rules engaged in the first minute (CF securitySource l7ddos 11:31), so edge DETECTION worked; but there is no deployed managed WAF ruleset (lead fact), the first custom mitigation was 12:11:17 (~41 min), the effective one (fingerprint) 12:17:16 (~47 min), and the 600/10s rule that did fire protected nothing material. Cloudflare Notifications (`GET /accounts/046a99.../alerting/v3/policies`, `/destinations/*`) returned `Authentication error (10000)`: token has no account scope, so whether Cloudflare DDoS/Advanced attack/HTTP-DDoS notifications exist and where they go is UNKNOWN. No repo file configures CF notifications. The ops alert store has no alert with a Cloudflare origin.
- Missing property: automatic alerting/escalation on edge-security events; MTTD from the CDN side.
- Attack scenario: repeat flood while on-call is asleep; the pager triggers only after the origin has fallen over.
- Remediation: enable CF HTTP DDoS Attack Alert + Rate-limit notifications to Slack/pager, verify in dashboard (needs account-scoped read token); set L7 DDoS sensitivity per TRE follow-up; edge cache for candle pages.
- Validation needed: dashboard check by an account owner or a token with `Notifications:Read`.
- Related: OBS-001, OBS-006.

### OBS-006  Edge mitigations were fragile/fingerprint-based; the 40/10s candle limit also blocks other users
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: CF custom rule cb881fc2 (substring on `to=1793073114`), rate-limit rules 607f7f10 and 74a8f190
- Evidence: see timeline; substring match semantics; rule is mint-agnostic and host-agnostic (no host clause) so it also covers dev/other hosts; the 74a8f190 rule blocked ~8-12k requests per 5 min from AS24560 (IN) on many different mints 13:05-13:55 (FACT) with no fingerprint, i.e. plausible collateral on real users (ASSUMPTION). Both rate-limit rules use `ip.src + cf.colo.id` as key (CF Pro maximum of 2 rules).
- Remediation: block by cost not by count (concurrency at origin is already added in #4049); add edge cache on candle pages; an origin per-IP cap on the candle route.
- Related: OBS-001.

### OBS-007  WebSocket JWTs are stored in Cloudflare analytics (`?token=`)
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: ws-production.trenchers.ai, ws-dev.trenchers.ai; CF analytics/logs
- Evidence: `clientRequestQuery` for ws-production in 13:00-13:30 returned 40 distinct queries, 36 containing a `token=` parameter 396-421 characters long (JWT-sized) (values not printed). Code: `crates/st-ws-server/src/auth.rs:4` ("`?token=<jwt>` on the WS upgrade URL OR `Authorization: Bearer`"), `ws_route.rs:12`, `pulse_route.rs:32`. Services do not log the URL (no TraceLayer on st-ws-server; the application logs were not found to contain it), but the CDN does, and any holder of CF analytics/Logpush read can lift live bearer tokens. (Browsers cannot set headers on WS so the query token is a known pattern.)
- Missing property: bearer tokens kept out of URLs/third-party logs.
- Impact: session theft by anyone with CF analytics access until token expiry; extends to any future Logpush/SIEM sink.
- Remediation: short-lived single-use WS tickets (separate from the session JWT), or a first-message auth frame; CF: scrub `token` via log field redaction (Logpush) if used.
- Regression test: query CF `clientRequestQuery` for ws hosts in a staging soak and assert no JWT-shaped values.
- Related: OBS-004.

### OBS-008  Admin and privileged actions in st-api are not audit-logged to a durable store; `admin_audit` table has no writer
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Affected: st-api `/admin/*` (pause/resume trading, live-trading, whitelist, users, flags, config, plus-tier, view-token, paper-seed), `admin_audit` Postgres table
- Evidence: table defined (`migrations/20260427000001_bots_and_admin.sql:350-370`), repo `PgAdminAuditRepo::insert` exists (`crates/st-db/src/repo_admin.rs:185`) and is exported (`lib.rs:73`) but has NO caller (`grep PgAdminAuditRepo crates` -> only the definition). `target: "audit"` tracing events exist for ai_catalog (5), arena (15+1) and tuner (1) routes; admin.rs, admin_users.rs, admin_whitelist.rs, admin_accounting.rs, admin_privy.rs, admin_wallet_migration.rs, admin_user_volume.rs contain no `audit` events, only unstructured `tracing::info!`/`warn!` lines (e.g. `admin_whitelist.rs:118,132,144`) without a clear actor field. The structured access log (`crates/st-privacy/src/access_log.rs:50`) is only reached by user-route `enforce()` calls and is stdout -> Loki (7 d). Positive: the separate ops control plane has a real audit store (`audit_log` tool: 337 rows, LOGIN, REVEAL_SECRET, VIEW_SCOPE, DESK_VIEW_AS, PAPER_SOL_APPROVE incl. actor email); but `ipAddress` is null for DESK_VIEW_AS, PAPER_SOL_APPROVE and auto-approve entries, and `audit_log email=mcp:` returns total 0 (no mutating MCP call ever recorded, or none ever made: unknown).
- Missing property: non-repudiation for privileged state changes (who paused trading, toggled whitelist, enabled live trading).
- Remediation: wire admin handlers to `admin_audit` (actor, ip, ua, payload hash); WORM export; require ip on ops entries.
- Related: OBS-004, OBS-012.

### OBS-009  Observability stack degraded: Tempo crash-loop 41 days, log flood masks real errors, 82 firing alerts
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: Tempo, OTel collector, Alertmanager routing, ops alert store
- Evidence: `kubectl -n monitoring get pods`: `tempo-0 CrashLoopBackOff 3554 restarts (41d)`; tempo last OOMKilled; blocks only through 10-14 (previous log: compaction of 2026-10-14 blocks). The TRE note "Tempo down since 10-26" understates it. `OtelCollectorRefusingSpans` (393k/15 m, since 10-25) and `OtelCollectorDroppingSpans` firing; `StApiErrors` summary = "HTTP export failed: network error" since 10-27 10:57 and `StIndexerdErrors` critical since 11:33 hold critical Slack alerts permanently open on a meaningless condition (OBS-002 style masking). Dead-man switch OK: `monitoring_health` = ok, age 38 s (Watchdog firing since 10-07). Alert fatigue: `alerts_list` = 82 firing (13 critical, 53 warning), 400 recent resolved; 29 have been firing >24 h and ~12 >7 days (CPUThrottlingHigh x10 on node-exporter since 10-07, Watchdog, TargetDown 10-14, KubePodCrashLooping/ContainerRestartSlope/PodNotReady tempo 10-14, XApiBreakerOpen x5, RealtimeRoomFramesUnsequenced since 10-07, WtWalk* info). `ClickHouseWalletTrackerBackupNeverSucceeded` (backup never succeeded) and `ClickHouseBackupMetricsTargetDown` firing since 10-20/21 (memory: no ClickHouse backups). `ObservabilityVolumeCriticallyFull` (glitchtip-pg) critical since 10-20; `NodeDiskSpaceHigh` critical x2 (staging node) since 10-26.
- Impact: real security/availability signals compete with ~70 stale alerts; trace-based forensics unavailable for the whole incident (Tempo retention 48 h, `tempo-values.yaml:17`, and down).
- Remediation: fix or remove Tempo + exporter; dedupe/auto-close; a "firing > N days = review" tier; page-capable alerts must not share names with chronic ones.
- Related: OBS-002, OBS-010.

### OBS-010  Monitoring plane trust: Grafana public + everyone is Admin; unauthenticated Loki/Prometheus/Alertmanager inside a cluster without NetworkPolicies
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Affected: monitoring-grafana (LB 9.141.1.24), loki, alertmanager, prometheus
- Evidence: `monitoring-values.yaml:632` Grafana `type: LoadBalancer`; login form disabled, Google OAuth restricted to `trenchers.ai` (`allowed_domains`/`hosted_domain`, lines 645-666, good) but `auto_assign_org_role: Admin` (line ~655) so any Workspace account is a Grafana Admin (edit datasources, read all Loki logs); persistence off. Loki `auth_enabled: false` (`loki-values.yaml:8`), Loki/Alertmanager/Prometheus Services are ClusterIP without auth and the lead established ZERO NetworkPolicies, so any compromised pod can (a) read all logs, (b) POST to Alertmanager `/api/v2/silences` to silence the pager, (c) push forged lines to Loki to trigger or hide Loki-ruler alerts. Not tested (read-only); service definitions only.
- Remediation: Grafana default role Viewer/Editor with group mapping; NetworkPolicies on `monitoring`; Alertmanager behind a proxy or `web.config` auth; alert on silence creation.
- Related: lead's netpol finding.

### OBS-011  No Kubernetes control-plane audit export, almost no Azure Activity Log alerting; CI is cluster-admin
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Affected: AKS franktrench-production, Azure subscription
- Evidence: `az monitor diagnostic-settings list --resource <franktrench-production AKS id>` -> 0 settings (no kube-audit/kube-apiserver logs); `az monitor activity-log alert list` -> only `crit-aks-resource-health`; scheduled query rule `warn-defender-security-alert` is the only Defender route and goes to `ag-warning` (push/email, no voice, by design `DEFENDER.md`). Defender plan Containers Standard on prod, Free on the staging cluster (MCP `defender_security` plans/sensors); runtime alerts list currently empty (`alerts: []`), secure score 5/25 with 204 High findings (posture, not runtime). The unaudited 12:05:09 `kubectl set env` (managedFields only) shows the gap: who ran it is unknowable. `gh-deploy-prod` is cluster-admin (lead fact), so a CI compromise leaves no cluster-side audit either. Defender for Containers can ingest K8s audit agentlessly (DEFENDER.md §1) but that is not available to our own queries.
- Remediation: enable AKS diagnostic settings (kube-audit-admin, guard) to the existing LAW (`law-flowlogs-franktrench`); Activity Log alerts for role assignment, key vault, NSG, cluster-admin binding changes; send Defender High to the voice group after burn-in.
- Related: OBS-008, OBS-012.

### OBS-012  Out-of-band changes during the incident; manifests on main have drifted from the live Deployment
- Class: CONFIRMED-MISCONFIG   Severity: Low   Confidence: High
- Affected: deploy/st-indexerd (ns trenchers)
- Evidence: managedFields: `kubectl-set` 12:05:09Z touched 11 env names; `kubectl-patch` 2026-09-25 touched GLIBC_TUNABLES; `kubectl-rollout` 12:26:58Z. Live env has names missing from `k8s/frankfurt/apps/st-indexerd.yaml` (CREATOR_SENTINEL_REPAIR, ENVIRONMENT, ST_BOARD_PAGES, ST_DATA_QUALITY, TOKEN_CARD_BACKFILL) and the manifest has names not live (CH_MINT_DAILY_REBUILD_DAYS, CH_MINT_DAILY_REPAIR_MINTS, CH_SMALL_TABLE_BATCH_SIZE, CH_ZERO_MIN_AGE_SECS, TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX, TERMINAL_CANDLE_RING_HYDRATE). The GLIBC value is persisted (live arena_max=8 = `st-indexerd.yaml:257-258`), and `INDEXER_MALLOC_TRIM_SECS` is not set anywhere (code default 30), so the kill switch is only reachable through a new `kubectl set env`. Image in manifest is `:latest` (`st-indexerd.yaml:94`), the real pin is applied by CI `kubectl set image`. Possible that some names are regex artefacts of my comparison (manifest uses other YAML forms); treat as a prompt to re-run `kubectl diff`.
- Remediation: GitOps for env changes (ArgoCD per DRIFT.md plan), nightly `k8s-drift-check` result surfaced; ban `kubectl set env` except via break-glass log.
- Related: OBS-011.

### OBS-013  No metrics or alerts for auth failures, authorization denials, rate-limit rejections or credential abuse (st-api)
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Evidence: `ALERTS-GAPS.md` Tier 3 still unchecked: "login-failure spike, rate-limit-rejection surge" (needs `auth_failures_total`, `rate_limit_rejections_total`). Present: `McpAuthFailureSpike` (`monitoring-alerts.yaml:7403`), `WsInvalidSignatureSpike` (3136), `AiAuthFailed` (2077, upstream provider auth, not user auth), `BotCreateRejectionsSpike`. st-api `http_requests_total` has a `status` label but no alert on 401/403/429 ratios per route. No metric for per-client key. Auth rate limiter keys on `CF-Connecting-IP` (`crates/st-api/src/routes/auth.rs client_ip`).
- Impact: credential stuffing, token brute force or authz probing are invisible until they have a user-visible effect.
- Remediation: alert on `sum(rate(http_requests_total{status=~"401|403|429"}))` per route and as a ratio; add a counter for auth denial reason.
- Related: OBS-001.

### OBS-014  Post-mortem TRE-8292 timeline inaccuracies; hotfix path and rollback gaps
- Class: DEFENSE-IN-DEPTH   Severity: Low   Confidence: High
- Evidence: (1) attacker evolution: TRE says two IPs then botnet ~12:15; CF shows the distributed botnet from 11:30 with the 2 IPs at ~20 % of sample; (2) rollback image: pod `d7c67844f` ran image `296fd725b` first (~11:48-12:02), 91be34d9e later; (3) "rule 3 ~12:20" -> last_updated 12:23:28; (4) "26.9 M requests to that mint" -> ~32.9 M pulse-wide in 11:30-12:28 incl. other mints; (5) stabilisation claim "8.5 GB working set, 4.7 GB heap" is stale (12.6 GB / 7.05 GB at 14:43). Process: `main-flow-guard.yml` requires promotion via a lane for every change to main, no documented P0 hotfix path (TRE follow-up already notes it); rollback = CI `kubectl set image` (`deploy-frankfurt.yml`) or manual kubectl; runbooks present: `deploy/runbooks/{bot-stuck,kill-switch,lander-degraded,postgres-failover,st-indexerd-ops-runbook,vault-rotation}.md` - none for DDoS/flood/edge mitigation or evidence preservation. On-call: 5 voice receivers (memory oncall-voice-numbers.md, as of 09-09; oncall4 never connected in tests), email anand@trenchers.ai, Slack @-mentions of "on-call five" on critical roots; known traps documented (node alerts cannot page; Azure native rules do not reach the ops banner). Evidence preservation: no origin IP logs (OBS-004), CF analytics retention unknown, Loki 7 d, Prometheus 45 d, Tempo dead -> incident logs from 10-27 expire 11-03 unless exported.
- Remediation: correct the post-mortem; add `deploy/runbooks/edge-flood.md` (CF rule recipes, what to snapshot: CF GraphQL export, pod logs, prom ranges); define hotfix lane bypass with audit.
- Related: OBS-005, OBS-008.

### OBS-015  Log content hygiene: no secret leakage found in tracing statements; access to logs is broad
- Class: DEFENSE-IN-DEPTH   Severity: Informational   Confidence: Medium
- Evidence: grep of `info!/warn!/error!` calls for authorization/bearer/jwt/api_key/secret/password/private_key returned only messages that mention a variable NAME (e.g. `st-labd/src/main.rs:117`), no value interpolation; no TraceLayer on st-ws-server so WS URLs are not in application logs; st-api `TraceLayer` (DEBUG) would log full URI incl. query if debug were enabled in prod. RUST_LOG is not set in the st-api/st-indexerd manifests (comes from `trenchers-secrets` envFrom, which was not read), so the prod filter is UNKNOWN. Log fields include user_id/accessor and client IP (PII) in `access` events (retained 7 d).
- Related: OBS-007, OBS-010.

---------------------------------------------------------------------------------------------------------------------

## 3. Detection assessment (mission section 13)

Legend: Metric/log = signal exists; Alert = name, threshold; Route = Slack (tier app/infra via slack-thread-bridge), Linear (alert-linear-bridge, crit/warn app tier), Voice (pager: call -> azure-alert-bridge -> ag-critical-oncall), Push (pager: push); Test = promtool test in `k8s/frankfurt/monitoring/tests/` (71 files).

| Item | Metric/log | Alert | Routed | Actionable | Tested | Status |
|---|---|---|---|---|---|---|
| HTTP floods | CF analytics (edge only); st-api `http_requests_total`; indexer completion counter only | none on rate surge; `ApiTrafficCollapse` only for drops | n/a | no | no | **Verified missing** |
| Distributed bots | CF only; no origin client IP at indexer | none | n/a | no | no | **Verified missing** |
| Per-route anomalies | st-api `http_requests_total{path}` (59 routes), indexer `route` label | `ApiHighLatencyP99` global p99>2s (deliberately not per-route, line 2661) | Slack/Linear | partial | no | **Partial** |
| Concurrency | st-api in-flight gauge; indexer permits (#4049) not exported/alerted | none | n/a | no | no | **Verified missing** |
| Repeated identical requests | none (no query/route-key metric) | none | n/a | no | no | **Verified missing** |
| Expensive patterns | `StIndexerdCandleRawScans`, `StIndexerdCandleReadLatency` (p95 >2 s) fired 13:22/11:51 | exists | Slack | yes after the fact | partial | **Partial** (fired during, not before) |
| Memory pressure / allocator retention | `st_heap_live_bytes` vs working set; `IndexerCgroupUsage*`, `ContainerMemoryNearLimit` 80 %, `CriticalWorkloadMemoryAtLimit` 90 %/15 m call, `RealtimeIndexerMemoryGrowing` | yes (OBS-002) | Slack / Voice | thresholds mis-tuned | `pager_call_gaps_test` | **Partial** |
| CPU | `CriticalWorkloadCPUAtLimit` 90 %/30 m call; `ContainerCPUNearLimit` | yes | Voice/Slack | yes | no | **Verified present** |
| DB / Redis exhaustion | `RedisDown`, Redis memory rules, `DbConnectionExhaustion` (Loki, fires after), no pool-saturation metric for Supabase | partial | Slack/Voice | late | some | **Partial** |
| Queue growth | `IndexerGapQueueGrowing/RangeStale`, `IndexerRestartGapUnhealed` fired throughout (chronic 26 days 'range stale' = alert fatigue) | yes | Slack | yes but ignored | yes | **Partial** |
| WS abuse | `WsConnectionsZero`, `WsEgressStalled`, `WsFrameDropRatioHigh`, `WsInvalidSignatureSpike` | yes | Slack | partial; no per-IP connection/subscribe metric | yes | **Partial** |
| Auth failures | none for st-api; `McpAuthFailureSpike`, `WsInvalidSignatureSpike` | partial | Slack | partial | mcp test | **Partial/missing** (OBS-013) |
| Authz denials | `enforce()` access log only on success path; no denial counter | none | n/a | no | no | **Verified missing** |
| Credential misuse | none | none | n/a | no | no | **Verified missing** |
| Admin actions | ops audit store (good); st-api admin routes not durably audited (OBS-008) | none | none | no | no | **Partial** |
| Unexpected egress | `external_http_requests_total{host,outcome}` for tracked outbound; Helius credit rules; no generic egress monitor | `ExternalHttp*`, `RpcCreditBurnRate*`, `LaserStreamBytesSpike` | Slack | partial | yes | **Partial** |
| Service-to-service anomalies | none (no mesh, zero NetworkPolicies, single shared ops token) | none | n/a | no | no | **Verified missing** |
| Container compromise indicators | Defender for Containers sensor on prod (runtime alerts list empty now); no Falco/netpol logs; Cluster Activity Log not alerted | `warn-defender-security-alert` -> ag-warning | push/email | partial | n/a | **Partial** |
| Crash loops | `PodCrashLoopingTrenchers`, `ContainerRestartSlope` (>4/6 h), OOM rules | yes | Voice/Slack | yes | partial | **Verified present** (OBS-003 caveat) |
| Ingestion gaps | `IndexerNoLeader`, `IndexerIngestLagHigh`, `IndexerPublishStalled`, canary mint stale, freshness SLO | yes (strongest area) | Voice/Slack | yes | many tests | **Verified present** |

Dead-man switch: Watchdog -> `monitoring_health` ok. Alert-delivery path health (Slack bridge, azure-alert-bridge, alert-linear-bridge): bridges run in-cluster; `GlitchTipBridgeDown`, `LokiDown`, `PromtailDown` exist. Azure-native rules do not appear in the ops store (known gap). Not verified: whether a real voice call occurred on 10-27 (Azure side not read).

---------------------------------------------------------------------------------------------------------------------

## 4. Monitoring of monitoring (summary)

- Alerting plane alive: Watchdog age 38 s; Prometheus 64 d uptime, Alertmanager 66 d; retention 45 d / 28 GiB cap on 48 Gi PVC (`monitoring-values.yaml:25-26`).
- Loki: single instance, filesystem, retention 168 h with compactor retention enabled (lines 19, 42-44), restarted 4x in 14 d, previously OOMKilled (kube-state last_terminated_reason=OOMKilled for loki). Promtail ok (no `up==0`).
- Tempo: crash-looping 41 d (OBS-009). GlitchTip pg PVC <15 % free, critical alert open since 10-20.
- Grafana: public LB, Google OAuth only, everyone Admin (OBS-010).

## 5. Incident response and process (see OBS-014, OBS-012)

Runbooks: 6 in `deploy/runbooks` (none for edge flood). Alert docs `k8s/frankfurt/docs/ALERTS.md` (1799 lines) carry per-alert runbook text; `ALERTS-GAPS.md` and its statement about st-api metrics are stale. Hotfix path: PRs to main are blocked by flow-guard unless the head is a lane branch; #4049 shipped via a lane promotion. Rollback: `kubectl set image` via `deploy-frankfurt.yml`; manual `kubectl` used ad hoc (12:05 env set, 12:26 rollout restart). Persistence check: GLIBC_TUNABLES persisted in manifest (matches live). The `INDEXER_MALLOC_TRIM_SECS` default is code-only.

---------------------------------------------------------------------------------------------------------------------

## (a) Verified-secure / rejected hypotheses
- REJECTED: "No request metrics at all in st-api." `http_requests_total{method,path,status}` and duration/in-flight exist (`metrics.rs:3502`, `middleware.rs:588`); ALERTS-GAPS.md is stale.
- REJECTED: "CF L7 DDoS and rate limit were absent before custom rules." Both fired in the first minute (11:31).
- REJECTED: "Secrets are logged by tracing statements" (no hits; OBS-015 residual unknown RUST_LOG).
- VERIFIED OK: dead-man switch healthy; pager allowlist mechanism (pager: call) with namespace guard documented and in place; Grafana login form disabled with domain-locked OAuth; Loki retention actually enforced (compactor enabled); ops audit store captures secret reveals with IP and actor.
- VERIFIED OK: indexer trusts only `CF-Connecting-IP` (not XFF) for limiter keys and documents the lock (`http_server.rs:3372`); st-api client IP in audit uses the same rule (`middleware.rs:537-544`).
- VERIFIED OK: GLIBC_TUNABLES change persisted in manifest.
- Not a finding: Defender runtime alerts are empty now (nothing detected).

## (b) Coverage
Inspected: monitoring/*.yaml (alert rules grep, monitoring-values, loki/tempo values, pager routing), docs ALERTS-GAPS/DEFENDER/DRIFT (heads), `crates/st-common/src/metrics.rs` (http + indexer terminal metrics), `st-api` middleware/audit/router, `st-indexer/http_server.rs` client-ip code, admin routes audit greps, ws auth docs, deploy runbooks list, main-flow-guard header; TRE-8292 (via Linear get_issue, read-only).
Live read-only calls: ops MCP `monitoring_health`, `alerts_list` (firing + all/search indexerd, OOM), `prom_query`/`prom_query_range` (working set, restarts, ALERTS, terminal http metrics, heap), `audit_log`, `logs_query` (st-api client.ip line), `k8s_pod_logs` tempo previous, `defender_security`; kubectl get (deploy env, managedFields, pods/svc in monitoring); `az account show`, `az aks show`, `az monitor diagnostic-settings list`, `az monitor activity-log alert list`, `az monitor scheduled-query list`, `az security pricing show`. Cloudflare: GraphQL `httpRequestsAdaptiveGroups` (pulse-production 5-min and minute buckets, api-production, ws hosts query strings, top IP/ASN/UA/paths), GET `/zones/{id}`, `/zones/{id}/rulesets/phases/{http_ratelimit,http_request_firewall_custom,ddos_l7}/entrypoint`, `/accounts` and `/accounts/{id}/alerting/v3/*` (auth error). No HTTP requests were sent to any production origin endpoint by me.
Not inspected: Azure call records, Slack message history, Linear bridge issues, GlitchTip contents, `trenchers-secrets` (RUST_LOG), CF dashboard/notifications, CF Logpush, per-service Sentry config, staging cluster.

## (c) Open questions needing access or authorized tests
1. CF Notifications policies and destinations (needs account-scoped read token) and CF analytics retention for Pro.
2. Azure Monitor action-group call log: did all four OOM episodes call, and who answered? Did the OOM kmsg rule fire?
3. RUST_LOG / log format in prod (values of `trenchers-secrets`, read by an authorised owner).
4. Why the flood stopped at 12:27-12:28 (attacker side) and whether the 13:05 AS24560 burst is legitimate.
5. Why live heap is growing again (7.05 GB, +2.3 GB in 90 min) on the #4050 pod: heap profile on staging.
6. Whether `kubectl set env` at 12:05:09 changed ENVIRONMENT/ST_TEE_ENABLE in a way that matters (no audit trail; compare to previous ReplicaSet spec).
7. Safe test (staging only): replay a 100 req/s synthetic burst to `/terminal/*/candles` to confirm a rate/concurrency alert fires after the remediation in OBS-001.
