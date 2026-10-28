# 11 — Security observability, detection and incident response

Sources: `_work/observability.md` (full detail, 5-minute edge tables, commands), ops-MCP read-only tools
(alert store, Prometheus, Loki, audit log, Defender), Cloudflare GraphQL analytics, `kubectl get` (managed
fields), `az monitor` list/show, Linear TRE-8292, `k8s/frankfurt/monitoring/**` at `894447ef3`.
Notation: FACT = measured or read from code; ASSUMPTION = inferred and labelled.

## 1. Incident timeline, 2026-10-27 (UTC) — evidence-based reconstruction

The flood hit `pulse-production.trenchers.ai` only; `api-production` stayed at ~1–3 k requests per 5 min
throughout (FACT, CF). Size: ~32.9 M requests between 11:30 and 12:28; 99.99 % of query strings in the first
five minutes were the single fingerprint `?res=1S&to=1793073114&limit=301`.

| Time (UTC) | Observed fact | Source | Fact / assumption |
|---|---|---|---|
| 10-24 → 11:28 | `st-indexerd` working set 19.0–19.3 GB of 21.47 GB (88.5–89.9 %) for three days; live heap 5–8.5 GB | Prometheus range | FACT |
| 07:22:33 | `ContainerMemoryNearLimit` (80 %, "critical", Slack only) fires; `IndexerCgroupUsageHigh` 07:52; both stay firing 4 h 09 m until the pod dies; no human action recorded | ops alert store | FACT |
| 11:25–11:29 | Baseline 110–190 req/min on pulse-production | CF per-minute | FACT |
| **11:30** | **First abnormal minute: 32,123 requests** (vs 244 at 11:29). Flood start ~11:30:30 | CF | FACT (minute) / ASSUMPTION (second) |
| 11:31 | ~1.05 M requests in one minute (~17 k req/s): 495 k L7-DDoS managed-challenge, 27 k L7-DDoS block, 42 k rate-limit 429, ~480 k forwarded to origin (499: 313 k, 504: 110 k, 52x: 48 k, 200: 10 k) | CF | FACT. **L7 DDoS and the 600/10 s rule both engaged in the first minute, before any custom rule** |
| 11:31:01 | `st-indexerd` OOMKilled (exit 137, 20.79 GB anon RSS) | TRE-8292 | FACT per Linear |
| **11:31:57** | **First pager-grade alert**: `ContainerOOMKilledFallback` (voice). Detection latency ≈ 90 s after flood start; this is the only signal that fired on the attack itself | ops alert store | FACT |
| 11:33:44 | `StIndexerdErrors` (critical, Loki) starts and is still firing 3 h later; since 10-26 its content is OTel export errors to a dead Tempo, so it carried no information | alert store | FACT |
| 11:33–11:36 | Origin completes 220–240 candle reads/s then collapses while the edge forwards ~2.7 k req/s | Prometheus + CF | FACT |
| 11:43 | `IndexerCgroupUsageHigh/Critical` on the second container (20.3 GB) | alert store | FACT |
| ~11:48–11:50 | Next pod runs image `296fd725b` (not `91be34d9e` as the post-mortem says); OOM #2 at 11:50:57; `IndexerChRowsDropped` "5,156 rows for trades"; `IndexerLeaderFlapping` | alert store, image label | FACT (discrepancy with TRE-8292) |
| 11:55 | The two PEG TECH IPs (AS54600) are ~20 % of the top-100 IP sample; ≥100 other IPs across ≥32 countries/ASNs are already present | CF clientIP/ASN | FACT (sampled). **The botnet was distributed from 11:30, not from 12:15** |
| ~12:03 | OOM #3 | alert store | FACT (±1 min) |
| 12:05:09 | Out-of-band `kubectl set env` on `deploy/st-indexerd` touching 11 variables (backfills off, `GLIBC_TUNABLES`, and others); no audit trail beyond `managedFields` | kubectl managedFields | FACT (what exactly changed: unknown) |
| **12:11:17** | **Custom rule: block AS54600 + 2 IPs** — first human edge mitigation, ~41 min after flood start | CF ruleset timestamps | FACT |
| ~12:12 | OOM #4 (backlog) | alert store | FACT |
| 12:11–12:19 | Flood unaffected by the ASN block: 170–425 k/min still forwarded to origin | CF | FACT |
| **12:17:16** | **Fingerprint rule** `path contains "/candles" and query contains "to=1793073114"` live; 70–700 k/min blocked by it afterwards; origin-forwarded share collapses | CF | FACT |
| 12:23:28 | Candle rate-limit rule (40/10 s/IP, block 60 s) last updated | CF | FACT (last_updated) |
| 12:26:57 | `kubectl rollout restart deploy/st-indexerd` | deploy annotation | FACT |
| **12:27–12:28** | **The flood stops abruptly**: 542,739 requests at 12:27, 4,094 at 12:28, 66 at 12:29. The rules had been blocking ~700 k/min for ten minutes without reducing the send rate | CF per-minute | FACT (cliff) / ASSUMPTION (the attacker stopped; C2 is not observable). The post-mortem's attribution of the stop to the rules is not supported by the data |
| 12:29:59 | New pod ready at ~5 GB; handover gap from slot 462070886 recorded for the healer | TRE-8292 | per Linear |
| ~12:33 | #4049 (load-shed) pod live; climbs 2.0 → 12.4 GB by 12:58 | Prometheus | FACT |
| 13:03 | #4050 (`malloc_trim`) pod `qq7pn` live, 0 restarts | Prometheus | FACT |
| 13:05–13:55 | Second, smaller `/candles` burst: 8–12 k req/5 min blocked by the 40/10 s rule, almost all AS24560 (IN), many mints, no fingerprint | CF | FACT (volumes) / ASSUMPTION (a scraper or real users retrying; possible false positives) |
| 13:30:52 | `RealtimeIndexerMemoryGrowing` fires on `qq7pn` and is still firing | alert store | FACT |
| 14:43 | `qq7pn` working set 12.60 GB, heap 7.05 GB (post-mortem states 8.5 GB / 4.7 GB at 13:10) | Prometheus | FACT |
| 15:31 | `qq7pn` working set 12.20 GB, heap 7.07 GB: heap has levelled at ~7 GB; ~9 GB headroom | Prometheus (lead re-sample) | FACT |

### 1.1 Requests reaching origin vs blocked (pulse-production, 11:30–12:25, sampled)

| Disposition | Requests | Share |
|---|---|---|
| Forwarded to origin (no edge action) | 15.44 M | 47 % |
| L7 DDoS managed challenge | 12.55 M | 38 % |
| L7 DDoS block | 2.42 M | 7 % |
| Rate-limit block (600/10 s) | 0.96 M | 3 % |
| Custom rules (from 12:11) | 1.56 M | 5 % |
| **Total** | **32.92 M** | |

Of the 15.44 M forwarded requests only ~0.34 M (1 % of the flood) got a 200 from the origin; the rest ended
in 499/504/52x. The origin spent its memory on requests nobody received — the retry/abandon amplifier that is
visible only at the edge. (Full 5-minute table in `_work/observability.md` §1.)

### 1.2 Control effectiveness (what detected, what stopped, what failed)

| Control | Detected? | Stopped? | Notes |
|---|---|---|---|
| Cloudflare L7 DDoS managed ruleset | yes, minute 1 | partially (45 % handled) | challenge action wastes effort on bots that cannot solve it; 47 % still forwarded |
| Rate limit 600/10 s/IP | yes | no (3 %) | per-IP counting vs ≥100 IPs each under 60 req/s; 10 s mitigation timeout |
| Pager (`ContainerOOMKilledFallback`) | after the OOM (~90 s) | n/a | the only automatic signal; one alertname for four OOMs (OBS-003) |
| Memory alerts (80 % / 90 %) | 4 h earlier at 80 % (Slack only) | n/a | 90 % voice threshold sat above the 89.9 % steady state (OBS-002) |
| Custom IP/ASN rule | manual, +41 min | no | attacker was already distributed |
| Fingerprint rule | manual, +47 min | cut origin-forwarded traffic | incident-specific; the send rate did not drop until the attacker stopped |
| #4049 semaphores | n/a | prevents OOM recurrence | converts flood into 503 brownout (DOS-001) |
| #4050 malloc_trim | n/a | reclaims retained pages | heap now levels at ~7 GB, not 4.7 GB |
| Origin access logs | **absent** (no client IP/UA) | — | attribution depended entirely on CF analytics (31-day retention) |

## 2. Findings (summary; full entries in `05-FINDINGS-REGISTER.md`)

| ID | Sev | Class | Title |
|---|---|---|---|
| OBS-001 | High | CONFIRMED-MISCONFIG | No alert on request rate, in-flight concurrency or shed (503) rate for indexer terminal reads; the flood was discovered by the OOM. The only indexer HTTP counter is a completion counter (invisible during a flood). |
| OBS-002 | Medium | CONFIRMED-MISCONFIG | Memory thresholds tuned so a permanently saturated process (89.9 %) never pages; the 80 % "critical" alert is Slack-only and fired 4 h before. Same condition (`RealtimeIndexerMemoryGrowing`) is firing again now. |
| OBS-003 | Medium | PLAUSIBLE | The primary kmsg `ContainerOOMKill` rule never fired; four OOMs collapsed into one `ContainerOOMKilledFallback` alertname; the Azure bridge pages per alertname, so OOMs 2–4 probably did not re-page. |
| OBS-004 | Medium | CONFIRMED-MISCONFIG | No access log at the indexer (no client IP, UA, method, path, status); st-api has `client.ip` in spans but no per-request access line and no UA. Loki retention 7 d. |
| OBS-005 | High | PLAUSIBLE | Edge escalation is manual and slow (41–47 min); Cloudflare Notifications could not be read (token lacks account scope), so whether any CF alert reaches a human is unknown. |
| OBS-006 | Medium | CONFIRMED-MISCONFIG | Mitigations are fingerprint/substring based and mint- and host-agnostic; the 40/10 s candle limit blocked ~8–12 k requests per 5 min from a single Indian ISP with normal-looking traffic after the incident (possible false positives). |
| OBS-007 | Medium | CONFIRMED-MISCONFIG | WebSocket session JWTs travel in `?token=` and are recorded in Cloudflare analytics `clientRequestQuery` (36 of 40 distinct ws queries sampled carried ~400-char tokens). Anyone with CF analytics access can lift live bearer tokens. |
| OBS-008 | Medium | CONFIRMED-MISCONFIG | `/admin/*` state changes are not durably audited: `admin_audit` table exists and `PgAdminAuditRepo::insert` has no caller; most admin handlers emit unstructured log lines without an actor field. The ops control plane does keep an audit store, but several entry types lack IP. |
| OBS-009 | Medium | CONFIRMED-MISCONFIG | Observability stack degraded: Tempo crash-looping for 41 days (3,554 restarts); OTel export errors keep `StApiErrors`/`StIndexerdErrors` permanently critical; 82 firing alerts, ~12 older than 7 days; ClickHouse backup alerts firing since 10-20. |
| OBS-010 | Medium | CONFIRMED-MISCONFIG | Grafana on a public LB with every Google-Workspace user auto-assigned Admin; Loki (`auth_enabled: false`), Prometheus and Alertmanager unauthenticated inside a cluster with no NetworkPolicies (a compromised pod can read all logs, create silences, or push forged log lines). |
| OBS-011 | Medium | CONFIRMED-MISCONFIG | No AKS diagnostic settings (no kube-audit export); Activity Log alerts only for resource health; Defender High findings (204) route to a push/email group; CI identity is cluster-admin with no cluster-side audit. The 12:05 `kubectl set env` has no author. |
| OBS-012 | Low | CONFIRMED-MISCONFIG | Live `st-indexerd` env has drifted from the manifest in both directions; `INDEXER_MALLOC_TRIM_SECS` kill switch exists only as a code default; manifest image is `:latest` with the real pin applied by CI. |
| OBS-013 | Medium | CONFIRMED-MISCONFIG | No metrics/alerts for st-api auth failures, authz denials, 401/403/429 ratios or credential abuse (only MCP and WS have failure-spike alerts). |
| OBS-014 | Low | DEFENSE-IN-DEPTH | Post-mortem inaccuracies (attacker evolution, rollback image order, rule times, request totals, stabilisation numbers); no flood/edge runbook; no evidence-preservation step; hotfix path blocked by flow-guard. |
| OBS-015 | Info | DEFENSE-IN-DEPTH | No secret values found in tracing statements; `RUST_LOG` comes from the shared secret (unknown); `TraceLayer` at DEBUG would log full URIs incl. `?token=` if ever enabled. |

## 3. Detection assessment (mission §13)

| Capability | Signal exists | Alert | Routed to | State |
|---|---|---|---|---|
| HTTP floods | edge analytics only; st-api `http_requests_total`; indexer completion counter | none on rate surge (`ApiTrafficCollapse` covers drops only) | — | **Verified missing** |
| Distributed bot activity | CF only; no origin client IP at indexer | none | — | **Verified missing** |
| Abnormal per-route traffic | st-api per-path counters; indexer `route` label | global p99 latency only | Slack/Linear | Partial |
| High request concurrency | st-api in-flight gauge; indexer permits not exported | none | — | **Verified missing** |
| Repeated identical requests | none | none | — | **Verified missing** |
| Expensive request patterns | `StIndexerdCandleRawScans`, `StIndexerdCandleReadLatency` | yes (fired during, not before) | Slack | Partial |
| Memory pressure / allocator retention | heap vs working set; 80 %/90 % rules; `RealtimeIndexerMemoryGrowing` | yes, mis-tuned | Slack / voice | Partial |
| CPU saturation | `CriticalWorkloadCPUAtLimit` | yes | voice | Verified present |
| DB / Redis exhaustion | `RedisDown`, Redis memory; `DbConnectionExhaustion` (Loki, after the fact); no Supabase pool-saturation metric | partial | Slack/voice | Partial |
| Queue growth | indexer gap-queue rules (chronically firing → fatigue) | yes | Slack | Partial |
| WebSocket abuse | zero-connections/egress/frame-drop/invalid-signature rules; no per-IP connection metric | yes | Slack | Partial |
| Authentication failures | `McpAuthFailureSpike`, `WsInvalidSignatureSpike`; none for st-api login | partial | Slack | Partial / missing |
| Authorization denials | success-path access log only; no denial counter | none | — | **Verified missing** |
| Credential misuse | none | none | — | **Verified missing** |
| Unusual admin actions | ops audit store (good); st-api admin routes not audited | none | — | Partial |
| Unexpected egress | tracked outbound HTTP, Helius credit rules; no generic egress monitor | partial | Slack | Partial |
| Service-to-service anomalies | none (no mesh, no NetworkPolicy, shared tokens) | none | — | **Verified missing** |
| Container compromise indicators | Defender for Containers sensor (prod Standard; staging Free); no Falco | `warn-defender-security-alert` | push/email | Partial |
| Crash / restart loops | `PodCrashLoopingTrenchers`, `ContainerRestartSlope`, OOM rules | yes | voice/Slack | Verified present (OBS-003 caveat) |
| Missing ingestion / data gaps | `IndexerNoLeader`, lag, publish-stalled, canary freshness | yes, well tested | voice/Slack | Verified present |
| Monitoring-of-monitoring | Watchdog dead-man (ok, 38 s); `LokiDown`, `PromtailDown`, bridge-down rules | yes | Slack | Verified present, but Tempo dead and GlitchTip disk critical |

## 4. Incident-response process

- **Runbooks**: six in `deploy/runbooks/` (bot-stuck, kill-switch, lander-degraded, postgres-failover,
  st-indexerd-ops, vault-rotation). None for an edge flood, Cloudflare rule recipes, or evidence preservation.
- **On-call**: five voice receivers via the Azure alert bridge (one never connected in tests), Slack mentions on
  critical roots; node-level alerts cannot page (documented trap).
- **Hotfix path**: `main-flow-guard.yml` requires promotion via a lane; #4049 was delayed by it. No documented P0
  bypass with audit.
- **Rollback**: `deploy-frankfurt.yml` runs `kubectl set image`; manual `kubectl` was used ad hoc during the
  incident (12:05 env change, 12:26 rollout restart), leaving drift (OBS-012) and no author trail (OBS-011).
- **Evidence**: origin has no client IP/UA logs; Loki 7 d, Prometheus 45 d, Tempo dead; Cloudflare security
  events retained 31 days on Pro. Incident evidence expires 2026-11-03 (Loki) and 2026-11-27 (CF) unless exported.
- **Post-mortem quality**: TRE-8292 is thorough on the memory mechanism but its timeline misstates the attacker's
  evolution, the rollback image order, two rule times, the request total, and the stabilised memory numbers.

## 5. Recommended improvements (not implemented)

1. **Detect abuse before exhaustion**: a started-requests counter and in-flight gauge per indexer route; alerts
   on request-rate step change (>10× 15-min baseline), permit saturation, and 503/429 ratio; same per-route
   rate/4xx alerts for st-api; auth-failure and authz-denial counters with spike alerts (OBS-001, OBS-013).
2. **Fix the pager**: memory alerts on headroom in bytes and on "firing > N hours"; per-pod key or re-notify for
   OOM episodes; promtool test for the kmsg OOM rule (OBS-002, OBS-003).
3. **Origin attribution**: structured access log (CF-Connecting-IP, UA hash, route, status, latency) sampled
   normally and always on 4xx/5xx/shed (OBS-004).
4. **Edge alerting**: Cloudflare HTTP DDoS + rate-limit notifications to Slack/pager; account-scoped read token
   for verification; export security events before they age out (OBS-005).
5. **Token hygiene**: short-lived single-use WS tickets or first-message auth so JWTs leave the URL (OBS-007).
6. **Durable admin audit**: wire `admin_audit`; include actor, IP, UA, payload hash; export to WORM (OBS-008).
7. **Repair the stack**: fix or remove Tempo; auto-close chronic alerts; separate names for page-capable alerts
   (OBS-009); Grafana default role Viewer, NetworkPolicies for `monitoring`, Alertmanager auth (OBS-010).
8. **Control-plane audit**: AKS diagnostic settings (kube-audit-admin) to the existing Log Analytics workspace;
   Activity Log alerts for RBAC/NSG/Key Vault changes; Defender High to voice after burn-in (OBS-011).
9. **Process**: edge-flood runbook with rule recipes and an evidence checklist; documented P0 hotfix lane with
   audit; correct TRE-8292 (OBS-012, OBS-014).
