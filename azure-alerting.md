# Azure-native infra alerting — pager, bridge & phone calls

Runbook + record for the **2026-08-23** build-out of Azure-native infrastructure
alerting for the `franktrench-production` AKS cluster (Germany West Central).
Scope: the Azure Monitor alerting layer, the Prometheus→Azure bridge, the two
Action Groups, and the same-day fixes that came out of it (Prometheus disk, the
Alertmanager mute reconciliation). Lives at `TrenchersAI/infra/` (outside the code
repo). Companion in the code repo: `solana-terminal/docs/architecture/alerting.md`
(the in-cluster Prometheus/Alertmanager/GlitchTip design) and
`solana-terminal/k8s/frankfurt/monitoring/` (the scripts + manifests).

> **Status (2026-08-23): LIVE and verified.** Both Action Groups tested (real
> call + email received); 16 Azure-native rules active; the bridge is deployed,
> receiving real critical alerts, and has fired a real phone call end-to-end.
>
> **Update (2026-08-26): the pager was fully REFINED into an explicit 3-tier model
> and the "call on resolve" bug was fixed. This is the current live state — read
> "§A. The current 3-tier pager" below first; §1–§3 are the original build + the
> mechanism history that led here.**

---

## A. The current 3-tier pager (updated 2026-08-26) — READ THIS FIRST

> **Update (2026-08-30): both bridge Azure alerts were found DISABLED (since 08-27
> 07:39 UTC, switched off by hand to stop a call every 6 minutes) and were RE-ENABLED
> as STATEFUL (`autoMitigate: true`).** The "no call on resolve" design below
> (`autoMitigate: false` + bridge close) is retired: in Azure Monitor
> `autoMitigate:false` makes a metric alert *stateless*, which re-notifies "sometime
> between one and six minutes" for as long as the condition holds — one 7-hour
> incident on 08-26/27 placed ~115 calls, and the PT1M→PT5M window revert did not
> stop it. Live now: `enabled=true autoMitigate=true windowSize=PT5M freq=PT1M`,
> `CLOSE_AFTER_SECS=330`. Cost: one "resolved" notification per incident. Source of
> truth updated in solana-terminal PR #1707. Full audit: claude.ai/code/artifact/7b45a149-d6e2-48d2-8c1c-5f032e3162cf.
> Still open from that audit: `crit-node-notready` ignores `Ready=unknown`; nightly
> 22:05 UTC `crit-pods-unschedulable` call is the `chatwoot-backup` CronJob; `botdf`
> CPU push flaps.


The pager went from *"every infra `severity=critical` minus a growing IGNORE
blocklist"* to an explicit **allowlist keyed by a `pager` label**. A rule reaches
a phone tier **iff it carries the label** — nothing else does. The whole thing is
grep-able:

```
grep 'pager: call' k8s/frankfurt/monitoring/monitoring-alerts.yaml   # -> 📞 voice call
grep 'pager: push' k8s/frankfurt/monitoring/monitoring-alerts.yaml   # -> 📱 Azure app push
```

### The three tiers

| Tier | Label | Delivery | Meaning | Count |
|---|---|---|---|---|
| 📞 **Call** | `pager: call` | voice call (`ag-critical-oncall`) + email | prod DOWN / money / data loss — wake me | **32** Prometheus + **6** Azure-native |
| 📱 **Push** | `pager: push` | Azure app push (`ag-warning`) + email, **no call, no SMS** | important, act-soon — the early warning that *precedes* a call | **13** |
| 💬 **Slack** | *(none)* | GlitchTip + `#alert-and-monitering` | the full record — every alert | **all ~362** |

**Delivery decoupled from `severity`:** the `pager` label decides the phone;
`severity` still drives Slack colour/routing. A `warning`-severity rule can carry
`pager: call`/`push`, and a `critical` with no `pager` label just goes to Slack.

### 📞 Call list (32 Prometheus + 6 Azure) — "wake me"

- **Production down:** `StApiDown`, `StWsServerDown`, `CriticalDeploymentZeroReplicas`,
  `ApiAvailabilityBudgetBurnFast` (5xx), `WsBusIngestSilent`, `WsEgressStalled`.
  *(`ApiHighLatencyP99` was dropped 2026-08-26 — a transient latency blip is a
  push/Slack signal, not a call.)*
- **Trading & pipeline:** `BotEngineFleetCollapsed`, `BotLiveTradeFailureRatioHigh`
  (excludes `insufficient_balance`), `BotdStatusKeyAbsent`, `StIndexerdDown`,
  `IndexerPublishStalled`, `StIndexerdMultipleReplicas`, `HeliusStreamSilent`,
  `HeliusPlanCreditsExhausted`.
- **AI chat:** `AiAllRequestsFailing`, `AiTurnsFailingForUsers`, `AiCreditExhausted`,
  `AiAuthFailed`, `AiRequestsRejectedAsMalformed`, `AiBudgetNearlyExhausted`.
- **Data stores:** `ClickHouseDown`, `ClickHouseContainerNotReady`,
  `ClickHouseRejectedInserts` (>5 in 2m — grounded in the Jul 23-26 rate),
  `RedisDown`, `RedisOOMRejections`, `ApplicationDatabaseConnectivityCritical`
  (Supabase pool `open==0` unreachable OR `idle==0` exhausted).
- **Container health (prod only):** `ContainerOOMKill`, `PodCrashLoopingTrenchers`,
  `PodNotReadyTrenchers`.
- **Infra floor:** `NodeNotReady`, `NodeReadyUnknown`, `ProductionFilesystemImminentFull`
  (any trenchers PVC <10% free) + the **6 Azure-native** (`crit-node-notready`,
  `crit-pods-unschedulable`, `crit-etcd-full`, `crit-lb-vip-down`,
  `crit-lb-backend-unhealthy`, `crit-aks-resource-health`).

### 📱 Push list (13) — "act soon, before it becomes a call"

Each push is the early warning for a call it precedes:
`NodeCPUHigh`, `NodeMemoryHigh`, `NodeDiskSpaceHigh`, `WorkloadMemoryPressureCritical`
(→ node/OOM outage) · `ClickHouseMaxPartsPerPartitionCritical`, `ClickHouseDelayedInserts`
(→ `ClickHouseRejectedInserts`) · `IndexerFreshnessBudgetBurnFast`, `ContainerRestartSlope`
(→ stall/crashloop) · `HeliusCreditsCritical`, `HeliusRpc429NotClearing`,
`RpcCreditBurnRateCeiling`, `AiBudget30PercentLeft`, `AiProviderOverloadedOrDown`
(→ credit/AI exhaustion). *(To receive them: install the **Microsoft Azure** app,
sign in as `anand@trenchers.ai`, allow notifications.)*

### The mechanism (bridge v2)

- **Routing.** Two Alertmanager routes — `pager = "call"` and `pager = "push"` —
  each `continue: true`, each carrying the guard `namespace !~ "monitoring|kube-system"`
  (a few call rules like `ContainerOOMKill`/`PodCrashLoopingTrenchers` are
  deliberately cluster-wide for Slack, so the guard scopes their *phone* to prod;
  alerts with no `namespace` label — `NodeNotReady`, the infra floor — still page).
  Both routes hit the same `azure-alert-bridge`, which separates tiers by the label.
- **Bridge.** `bridge.py` (stdlib in a ConfigMap) tracks a per-tier active set
  keyed by **Alertmanager fingerprint** (so a per-deployment/per-PVC alert with
  several instances stays independent — a partial resolve can't clear the page),
  and publishes two custom metrics: `prom_critical_firing` (call) and
  `prom_warning_firing` (push), each `_total = count of firing instances`.
- **Azure alerts.** `crit-prometheus-critical-firing` (metric `prom_critical_firing`,
  → `ag-critical-oncall`) and `warn-prometheus-warning-firing` (metric
  `prom_warning_firing`, → `ag-warning`). Both `windowSize: PT1M`.

### 🔕 No call/push on RESOLVE (fixed 2026-08-26)

Verified via the alert history that the metric alert (with `autoMitigate: true`)
fired `ActionsTriggered` on **both** create **and** `Resolved` — i.e. a **second
voice call every time an incident cleared**. Fix:

1. Both Azure metric alerts are now **`autoMitigate: false`** → Azure never sends a
   "resolved" notification (no resolve call/push).
2. When a tier goes all-clear for `CLOSE_AFTER_SECS` (150s), the **bridge closes
   the Azure alert** via the Alerts-Management API — closing sends **no**
   notification and **re-arms** the rule for the next incident; `PT1M` window means
   it re-fires fast.
3. Closing needs the kubelet identity to hold **`Monitoring Contributor`** on the
   resource group (Alerts read + `changestate/action`), on top of the existing
   `Monitoring Metrics Publisher`. **Granted 2026-08-26.** Until granted, close is a
   logged no-op (alerts linger `Fired` but never resolve-call; paging unaffected).

Net: **one call when it breaks, silence when it clears.**

### Deploy / apply

Source of truth: `k8s/frankfurt/monitoring/{monitoring-alerts.yaml, monitoring-values.yaml,
azure-alert-bridge.yaml, azure-alert-bridge-rule.sh}`. Order (matters):

1. **Role grant** (admin/Owner) — `azure-alert-bridge-rule.sh` step 1 (`Monitoring Contributor`).
2. **Bridge** — `kubectl apply -f azure-alert-bridge.yaml && kubectl -n monitoring rollout restart deploy/azure-alert-bridge` (close logic must be live *before* the `autoMitigate:false` flip, or re-firing breaks).
3. **Azure alerts** — `bash azure-alert-bridge-rule.sh` (flips call to `autoMitigate:false`, creates the push alert).
4. **Rules** — `kubectl apply -f monitoring-alerts.yaml` (the `pager` labels).
5. **Routes** — `helm upgrade monitoring` with `monitoring-values.yaml` (CI's
   `deploy-frankfurt.yml` does this cleanly; a local `helm upgrade` of the heavy
   chart tends to time out — pre-`helm pull` the chart, or let CI do it).

**Status 2026-08-26: all of the above is LIVE and verified** (bridge v2 healthy,
both Azure alerts `autoMitigate:false`, 32 call + 13 push labels live, both routes
live, role granted, nothing false-firing). Shipped in solana-terminal PRs #1620
(allowlist + Stage 3 rules), #1624 (`ApiHighLatencyP99` drop), #1625 (bridge v2 —
tiers + no-resolve-call).

### Still open

- **Slack "gets all":** the `tier=app` / `severity` Slack routes are still `null`
  (the old "TEMPORARY INCIDENT MUTE") — GlitchTip gets everything but the Slack
  channel does not until that mute is lifted (point those routes back at
  `slack-thread-bridge`).
- **Stage 4:** `ApplicationDatabaseDiskCritical` (Supabase disk %) needs the
  `postgres-exporter` (`postgres-exporter.yaml`, built) + the plan disk size / a
  service-role key.

---

## TL;DR

- **The problem:** infra breakage went to Slack/GlitchTip only — no phone call —
  and the whole alerting stack rode on ONE tool (in-cluster Prometheus). If
  Prometheus itself died (e.g. its disk filling), we'd go blind **and** lose every
  alert at once, silently.
- **Layer 1 — Azure-native pager (independent of Prometheus):** 16 alert rules
  built directly on **free Azure Monitor** signals (AKS platform metrics + Load
  Balancer metrics + Resource Health). Shares **no component** with the in-cluster
  stack, so it still pages when Prometheus is down.
- **Two delivery lanes:** **critical → phone call** (both on-call numbers) + email;
  **warning → Azure mobile-app push** + email. Voice-call only (no SMS, by choice).
- **Layer 2 — the bridge:** a tiny in-cluster `azure-alert-bridge` takes the
  Prometheus `severity=critical` alerts (the things Azure can't natively see —
  crashloop, OOM, PVC-fill), publishes an Azure **custom metric**, and one Azure
  alert on it dials the same phone. So Prometheus criticals ring the phone too,
  without the call path depending on Prometheus staying healthy.
- **Cost:** ~$2–3/mo in rule fees; calls/SMS only bill when something fires. **No**
  Container Insights / managed Prometheus / Log Analytics (the expensive traps).
- **Same-day fixes it surfaced:** grew the Prometheus PVC **32→48Gi** (was 87%
  full, actively paging); reconciled a **hidden Alertmanager mute** (prod had
  Slack/email muted but git didn't — a `helm upgrade` would have flooded the
  channel).

---

## 0. Why Azure-native, not "just add a Slack alert"

Everything in `docs/architecture/alerting.md` (app tier, infra tier, GlitchTip,
the Slack/Linear bridges) rides on the **single** in-cluster Prometheus +
Alertmanager stack. That stack has a failure mode it cannot alert on itself:
**when Prometheus is the thing that's down, it cannot page you.** Not hypothetical
— Prometheus runs on one `obsd4` node with a fixed PVC, and on 2026-08-22 that PVC
crossed **87%** (`ObservabilityVolumeCriticallyFull` firing); a full disk stops
Prometheus, which takes every alert path down with it, and **silence is
indistinguishable from health**.

So the Azure layer is a **second, fully independent alerting plane**: no
Prometheus, no Alertmanager, no bridges, not even the `obsd4` node. It reads only
free Azure sources. If the whole monitoring namespace is down, this plane still
calls the phone.

**No Container Insights, no managed Prometheus** are enabled on the cluster
(deliberately — to avoid the ~$2.30/GB Log Analytics ingestion bill), so the
Azure layer is limited to the **free platform-metric surface**, which is exactly
the infra/hardware/control-plane layer.

---

## 1. Delivery — the two Action Groups

| Group | Delivers | Used by |
|---|---|---|
| **`ag-critical-oncall`** | 📞 **voice call** to two numbers + ✉ email | severity 0/1 (critical) rules |
| **`ag-warning`** | 📱 Azure mobile-app **push** + ✉ email | severity 2 (warning) rules |

- Voice call to **two on-call numbers** (India, +91), **no SMS** (by choice).
  Email to `anand@trenchers.ai`.
- The Azure mobile-app push receiver targets the same email's Azure account
  (install the **Microsoft Azure** app, sign in, enable push).
- Both created in resource group `franktrench-production`. **Verified working**
  (test notification produced a real call + email).

---

## 2. Layer 1 — the 16 Azure-native rules

Built on the **free** AKS platform metrics + the `kubernetes` Load Balancer
resource metrics + Resource Health. Source of truth (idempotent, `az create` =
PUT): **`k8s/frankfurt/monitoring/azure-native-alerts.sh`**.

### 2.1 CRITICAL → 📞 call (6)

| Rule | Fires when | Why it's a call |
|---|---|---|
| `crit-node-notready` | any node `Ready≠true` >5m | on the single-node pools (botdf/dataarm4/chpoole4) a NotReady node = a **full-tier outage** |
| `crit-pods-unschedulable` | `cluster_autoscaler_unschedulable_pods_count > 0` for 5m | pods can't be placed — the apparm Pending incident |
| `crit-etcd-full` | `etcd_database_usage_percentage > 90` | control-plane write freeze imminent |
| `crit-lb-backend-unhealthy` | LB `DipAvailability < 50` for 5m | ≥half the LB backends failing probes = a public service (st-api/st-ws/st-indexerd) is down |
| `crit-lb-vip-down` | LB `VipAvailability < 90` for 5m | LB data path down — the front door isn't reachable |
| `crit-aks-resource-health` | Azure Resource Health = **Unavailable** | activity-log based → fires even when metric scraping is impossible (closest Azure-native "monitoring is down" signal) |

### 2.2 WARNING → 📱 push + email (10)

| Rule | Fires when |
|---|---|
| `warn-node-cpu-high` | a node > 85% CPU for 15m |
| `warn-node-mem-high` | a node > 85% working-set memory for 15m |
| `warn-node-disk-high` | a node's OS disk > 80% for 15m |
| `warn-apiserver-cpu-high` | API server CPU > 90% for 15m |
| `warn-etcd-usage` | etcd DB > 75% (early warning before the 90% critical) |
| `warn-pods-failed` | a `trenchers` pod in `Failed` phase >10m |
| `warn-pods-pending` | a `trenchers` pod `Pending` >10m (early warning before unschedulable escalates to a call) |
| `warn-autoscaler-unsafe` | `cluster_autoscaler_cluster_safe_to_autoscale < 1` for 15m (scaling stuck) |
| `warn-lb-backend-degraded` | LB `DipAvailability < 90` for 10m (a service degraded, not fully down) |
| `warn-lb-snat-failed` | failed SNAT connections (outbound port exhaustion → egress to Supabase/Helius/Jupiter starts failing) |

### 2.3 What Layer 1 deliberately does NOT cover

The free platform metrics **cannot see** three infra things:

| Gap | Why |
|---|---|
| per-pod **crashloop / OOMKilled** | not in the free platform-metric set |
| **PVC filesystem %** | Azure disk metrics are IOPS/throughput, **not** fill — so the 87%-full Prometheus disk has no Azure-native signal |
| **app / external-dependency** signals | Helius, Jupiter, Pyth, Privy, DB throughput live in the app, not Azure |

Those all already exist in the in-cluster Prometheus — Layer 2 escalates the
critical ones to the phone.

---

## 3. Layer 2 — the `azure-alert-bridge`

**Manifest:** `k8s/frankfurt/monitoring/azure-alert-bridge.yaml`.
**Azure side (role grant + custom-metric alert):** `azure-alert-bridge-rule.sh`.

```
 Prometheus/Alertmanager  --(severity=critical webhook)-->  azure-alert-bridge
   --> Azure custom metric  trenchers.bridge / prom_critical_firing
   --> Azure metric alert (max > 0)  crit-prometheus-critical-firing
   --> ag-critical-oncall  --> 📞 voice call
```

- **Independent by design:** Prometheus only has to fire **once**; from there the
  signal lives in Azure, so a dead Prometheus can't silence the call.
- **The bridge:** a stdlib-python-in-a-ConfigMap pod (same pattern as
  `alert-linear-bridge` / `slack-thread-bridge`), on `obsd4`, `replicas: 1`,
  `Recreate`. It keeps an in-memory set of currently-firing critical alerts and
  republishes a **heartbeat gauge** every 60s (so the Azure metric is continuous
  and the alert evaluates reliably). Series `_total` = count of active criticals
  (drives the alert, `maximum > 0` → one call no matter how many alerts);
  per-alertname series carry the name into the alert payload. On resolve the
  alertname drops and `_total` falls back to 0 → the Azure alert **self-clears**.
- **Auth with no secret:** the pod gets an AAD token from **IMDS** as the node's
  **kubelet managed identity** (`franktrench-production-agentpool`,
  clientId `36ef8c12-…`). That identity holds **Monitoring Metrics Publisher** on
  the AKS cluster resource (granted 2026-08-23; publishing a custom metric to the
  AKS resource requires exactly this role — validated with a 200 publish before
  shipping).
- **🔔 THE CALL GATE IS NOW AN ALLOWLIST — `pager: call` (2026-08-26, Stage 2).**
  A rule places a phone call **iff it carries the label `pager: call`**. Full list:
  `grep 'pager: call' k8s/frankfurt/monitoring/monitoring-alerts.yaml`. Mechanism:
  an Alertmanager route `pager = "call" → azure-alert-bridge` (continue:true) sits
  *above* the terminal `tier=app`/`staging` routes (so curated app-tier symptoms
  reach the phone), and the bridge's own gate now checks `pager==call` (not
  `severity==critical`). `IGNORE_ALERTNAMES` is retired (`""`) — a blocklist is
  unnecessary when the label is an opt-in. **`pager: call` is decoupled from
  `severity`:** severity still drives Slack colour/routing, the label alone decides
  the phone (e.g. `ApiHighLatencyP99` stays `warning` but pages). A new critical
  rule added later does NOT call until someone deliberately tags it — safe default.
  The current call set (~33 Prometheus rules + the 6 Azure-native platform rules) is
  the curated pager list; the sections below (`severity`/`tier` model, IGNORE) describe
  the PRIOR mechanism and are kept for history.
  - **Namespace guard on the pager route:** the route matcher is
    `pager = "call", namespace !~ "monitoring|kube-system"`. A few pager:call rules
    (the blanket container net — `PodCrashLoopingTrenchers`, `PodNotReadyTrenchers`,
    `ContainerOOMKill`) are deliberately cluster-wide (`namespace != "staging"`) for
    Slack visibility; the guard scopes their *phone* to PROD pods so an
    observability-tier crashloop/OOM (e.g. Tempo) doesn't page. Infra-floor alerts
    with no `namespace` label (NodeNotReady etc.) have an empty value that the regex
    doesn't match, so they still page.
  - **Per-instance bridge state:** the bridge keys its active set by the Alertmanager
    **fingerprint**, not the alertname, so multi-instance pages
    (`CriticalDeploymentZeroReplicas` per-deployment, `ProductionFilesystemImminentFull`
    per-PVC) stay independent — a partial resolve can't clear the call while another
    instance is still firing.
  - **Stage 3 (2026-08-26) added 4 new symptom pages** (all `pager: call`, group
    `trenchers.pager.symptoms` in monitoring-alerts.yaml): `HeliusStreamSilent`
    (Helius ingest silent >2m), `CriticalDeploymentZeroReplicas` (a prod deploy at 0
    ready replicas), `ApplicationDatabaseConnectivityCritical` (Supabase pool open==0
    / idle==0 — DB unreachable or exhausted), `ProductionFilesystemImminentFull`
    (any trenchers PVC <10% free). And retuned `ClickHouseRejectedInserts` to
    `>5 in 2m` (grounded in the Jul 23-26 ~5.6/2m rate; `>10/2m` would miss it).
    **Pending Stage 4:** `ApplicationDatabaseDiskCritical` (Supabase disk %) needs
    the `postgres-exporter` (k8s/frankfurt/monitoring/postgres-exporter.yaml) + the
    plan disk size. Shipped in solana-terminal PR #1620.
  - **🔔 BRIDGE v2 — two tiers + NO CALL/PUSH ON RESOLVE (2026-08-26).**
    - **Two tiers.** A rule opts into a tier via its `pager` label:
      `pager: call` → metric `prom_critical_firing` → `crit-prometheus-critical-firing`
      → `ag-critical-oncall` → **voice call**; `pager: push` → metric
      `prom_warning_firing` → `warn-prometheus-warning-firing` → `ag-warning` →
      **Azure mobile push** (no call). Lists: `grep 'pager: call' / 'pager: push'
      monitoring-alerts.yaml`. The **push tier** is the "early-warning / act-soon"
      band — each push precedes a call it warns about (e.g. `NodeCPUHigh` →
      `NodeNotReady`, `ClickHouseMaxParts` → `ClickHouseRejectedInserts`,
      `HeliusCreditsCritical` → `HeliusStreamSilent`). Both routes carry the
      `namespace !~ "monitoring|kube-system"` guard.
    - **No resolve-call.** Both Azure metric alerts are now **`autoMitigate: false`**
      (was true), so Azure never sends a "resolved" notification — which was placing
      a SECOND voice call when an incident cleared (proven 2026-08-26 in the alert
      history: `ActionsTriggered` fired on BOTH create and `Resolved`). Instead, when
      a tier goes all-clear for `CLOSE_AFTER_SECS` (150s), the **bridge closes the
      Azure alert** via the Alerts-Management API — closing sends no notification and
      re-arms the rule; `windowSize` is now `PT1M` so a closed alert re-fires quickly.
    - **New role.** Closing needs the kubelet identity to hold **`Monitoring
      Contributor`** on the resource group (Alerts read + changestate/action), in
      addition to the existing `Monitoring Metrics Publisher`. Granted (admin-only) by
      `azure-alert-bridge-rule.sh`. Until granted, close is a logged no-op (alerts
      linger Fired but never resolve-call; paging is unaffected).
  - *(Historical, pre-2026-08-26)* **Scope = INFRA criticals only:** the old
  Alertmanager route (`severity=critical`, `continue:true`) sat *after* the terminal
  `tier=app` and `namespace=staging` routes, so app-tier and staging criticals never
  reached it. The phone rang for **infra** emergencies, not the noisy app-failure
  stream. That is what the `pager: call` allowlist above replaced.
  - **⚠️ The mute is label-driven, not airtight.** A critical is muted only if it
    actually carries `tier: app` (or `namespace=staging`). A `severity=critical`
    alert with **no `tier` label** falls through every terminal null route and
    **reaches the phone by design** — it is treated as infra. So an alert's paging
    behaviour is decided by its *labels*, and a missing label is a silent leak.
    This bit us on **2026-08-25** — see §3's ClickHouse note below.

### Tuning what pages — `IGNORE_ALERTNAMES` (2026-08-24)
The bridge takes an `IGNORE_ALERTNAMES` env (comma-separated) — alertnames listed
there are **skipped**: they never reach the Azure custom metric, so they never
place a phone call, but they **still flow to GlitchTip / ops** via Alertmanager
(nothing is hidden). Seeded with **`AlertmanagerClusterFailedToSendAlerts`** —
that alert fires whenever the `ops-webhook` target (`ops.trenchers.ai`, an
external EC2 box) is unreachable, and since the `ops-webhook` route is
`continue:true` every alert tries (and fails) to POST there. A delivery-path blip
to a secondary sink is not a wake-the-on-call event. Add more names here to stop
paging on a specific alert without touching Alertmanager routing.

**Current ignore set (expanded 2026-08-26 in an on-call-noise review):**
- `AlertmanagerClusterFailedToSendAlerts` — the ops-webhook delivery blip above.
- **Monitoring stack, end-to-end (22):** all `Prometheus*` (6), `Alertmanager*` (5),
  `Loki*` (3), `PromtailNotSending`, `KubeStateMetrics*` (4), `SlackThreadBridge*` (2),
  and `ObservabilityVolumeCriticallyFull`. These are self-referential
  observability-health signals: if the cluster or the monitoring stack itself is down,
  the **Azure-native plane** (Resource Health + node/LB platform metrics) pages
  **independently**, so the in-cluster monitoring's own internal alerts shouldn't wake
  on-call. They stay fully visible in Slack/GlitchTip.
  - ⚠️ **`ObservabilityVolumeCriticallyFull` (Prometheus PVC filling) is included by
    explicit choice** — it no longer places a call. This was the alert that motivated
    the whole Azure layer (a full Prometheus disk has no Azure-native signal and
    silently kills all alerting). With it off the phone, watch the Prometheus disk via
    Slack/GlitchTip and the Azure `warn-node-disk-high` push; re-add it to the *call*
    path if disk-fill blindness ever bites.
- **Noisy-for-a-call (19) — Stage 1 of the pager refinement (2026-08-26):** cause /
  saturation criticals that aren't a wake-the-oncall event on their own:
  cert-expiry ×3 (`Kube*CertificateExpiration`), high/near-limit utilisation
  (`NodeCPUHigh`, `NodeMemoryHigh`, `NodeDiskSpaceHigh`, `NodeFileDescriptorLimit`,
  `ContainerCPUNearLimit`, `ContainerMemoryNearLimit`), node filesystem-filling
  (`NodeFilesystem*` ×4), the fuzzy **`ContainerOOMKilledFallback`** (the precise
  `ContainerOOMKill` STILL pages), `RedisEvictions`/`RedisMemorySpike`, and the
  ClickHouse precursors `ClickHouseMaxPartsPerPartitionCritical` /
  `ClickHouseQueryTimeoutsStorm` / `ClickHouseBackupNeverSucceeded`. All still flow
  to Slack/GlitchTip. **HELD (still paging):** `CoreDNSDown`, `KubeProxyDown` — no
  symptom cover until Stage 2 promotes `StApiDown`/`StWsServerDown`.
  Shipped in solana-terminal PR #1619 (42-name list total).

There is also **`IGNORE_ALERT_NS`** — `alertname:namespace` pairs, for alerts
that are a real prod page in one namespace but noise in another. Seeded with
**`ContainerOOMKilledFallback:monitoring`**: a Tempo/observability-tier OOM
self-heals and the Resource-Health watchdog covers "monitoring is down"
independently, so it should not wake on-call — while the *same* alert in
`trenchers` (prod st-api/ClickHouse/redis) still pages. The namespace-scoped skip
does not drop the alertname from the bridge's active set, so a non-ignored
instance in another namespace still drives the call.

### The ClickHouse `FailedInsertQueries` pager leak (2026-08-25)
On-call got **~8 phone calls overnight**, all from the bridge
(`crit-prometheus-critical-firing`) — not 8 problems, **one flapping alert**:
`ClickHouseFailedInsertQueries`. Two root causes, both in the *alert*, not the
pager wiring (which behaved exactly as designed):
1. **Missing `tier` label.** It was the *only* ClickHouse critical without
   `tier`, so — unlike its siblings — it fell through the `tier=app` mute and
   reached the phone (see the label-driven caveat in §3). Every other overnight
   critical (`BotdStatusKeyAbsent`, `BotLiveTradeFailureRatioHigh`,
   `IndexerPublishStalled`, …) carried `tier: app` and was correctly silenced.
2. **Hair-trigger.** `increase(...[10m]) > 0`, `for: 0m`, unscoped — a *single*
   transient/retried failed insert fired it. ~20 scattered failures across the
   night = ~8 fire→resolve→fire episodes = ~8 calls. Crucially,
   `ClickHouseRejectedInserts` (the definitive "rows ACTIVELY dropped" page)
   **never fired** — so these were transient failures, not a broken write path.

**Fix (NOT a mute — muting would silence a real write-path outage, the exact
thing this alert exists to catch after the Jul 23-26 incident):** de-twitched it
in `monitoring-alerts.yaml` to prod-scope + require a *sustained* failure rate —
`increase(...{namespace="trenchers"}[10m]) > 5`, `for: 5m`. A genuinely broken
write path still pages; blips don't. `ClickHouseRejectedInserts` /
`ClickHouseMaxPartsPerPartitionCritical` remain the first-drop tripwires.
Applied live to the `trenchers-app-alerts` PrometheusRule and shipped in
solana-terminal PR #1574. **Lesson: every `severity=critical` Prometheus rule
must carry a deliberate `tier`, or it pages the phone by default.**

### Validated live before shipping
- IMDS token as the kubelet identity → custom-metric publish → **HTTP 200**.
- A simulated firing critical → `active=1`, **warning correctly ignored**,
  `publish_errors=0`, `token_errors=0`.
- A **real** firing critical (`ObservabilityVolumeCriticallyFull`) drove the metric
  → the Azure alert fired → **both numbers were called** → then auto-resolved.

---

## 4. Same-day fixes this work surfaced

### 4.1 Prometheus PVC 32 → 48Gi (was 87% full, paging)
The disk this whole system exists to survive was itself nearly full. Online-
expanded (managed-premium, `allowVolumeExpansion=true`, no restart:
`Resizing → FileSystemResizePending → 48Gi`). `retentionSize` stays 28GiB — the
extra space is pure headroom. See `obsd4.md` and the code-repo
`monitoring-values.yaml` (`storage: 48Gi`). **Note:** editing the values file does
NOT resize the live StatefulSet PVC (template immutable) — the live disk was grown
with `kubectl patch pvc … storage=48Gi`.

### 4.2 Alertmanager mute reconciliation
Discovered while wiring the bridge: **production Alertmanager had Slack/email
delivery for `tier=app`, `severity=critical`, `severity=warning`, `Helius.*`
routed to `null` (muted)** — muted in-cluster during a sustained alert storm and
**never committed**. Git said `slack-thread-bridge`; prod said `null`. A
`helm upgrade -f monitoring-values.yaml` from the repo would have **silently
un-muted everything and flooded** `#alert-and-monitering`. Reconciled the repo to
match live (verified route-for-route), with a `TEMPORARY INCIDENT MUTE` banner +
un-mute instructions. **Not dark:** `ops-webhook` + `glitchtip-bridge` (both
`continue:true`) still receive everything, and infra criticals still page by phone
via the bridge. Un-mute once the storm calms.

---

## 5. Cost

| Item | Cost |
|---|---|
| ~16 Azure metric alert rules | ~$0.10/rule/mo → **~$1.60/mo** |
| Resource Health / activity-log alerts | **free** |
| Custom metric (bridge) | effectively free at this volume |
| SMS | not used |
| Voice call notifications | ~$0.02–0.20 **per call**, only when a critical fires |
| Azure app push + email | **free** |
| Container Insights / Log Analytics / managed Prometheus | **$0 — deliberately not enabled** |

**Steady state: a few dollars/month.** Calls only bill during real incidents.

---

## 6. How to manage it (source of truth)

Everything is version-controlled in `solana-terminal/k8s/frankfurt/monitoring/`:

| File | What |
|---|---|
| `azure-native-alerts.sh` | idempotent — recreates both Action Groups + all 16 rules (`az create` = PUT; edit + re-run, never click in the portal) |
| `azure-alert-bridge.yaml` | the bridge Deployment/Service/ConfigMap |
| `azure-alert-bridge-rule.sh` | the kubelet role grant + the custom-metric Azure alert |
| `monitoring-values.yaml` | the Alertmanager route that feeds the bridge (+ the current mute) |

To edit a threshold: change `azure-native-alerts.sh` and re-run it.
To change what the bridge calls on: edit the Alertmanager route in
`monitoring-values.yaml` and `helm upgrade` (version-pinned) the `monitoring`
release. To test the pager: `az monitor action-group test-notifications create`
against `ag-critical-oncall`.

**Note on identity:** the role grant in `azure-alert-bridge-rule.sh` needs an
Owner/User-Access-Administrator account — the infra service principal is only a
Contributor and cannot grant roles.

---

## 7. Plain-English glossary

- **Action Group** — an Azure "who to tell, and how" object: a named list of
  receivers (phone, SMS, email, app push, webhook). Alert *rules* point at it. A
  phone call can only come from an Action Group, and only an Azure alert rule can
  trigger one (you can't just POST a webhook to dial it — that's why the bridge
  publishes a metric instead).
- **Azure platform metrics (AKS)** — a set of infrastructure metrics Azure emits
  for free for the cluster (node CPU/mem/disk, pod phase, node readiness, API
  server, etcd, autoscaler). No agent, no ingestion bill. The catch: they cover
  the *infra* layer only — not per-pod crashloops, not filesystem fill, not app
  metrics.
- **Custom metric** — a metric you publish yourself into Azure Monitor against a
  resource, then alert on like any built-in metric. The bridge uses this to turn a
  Prometheus alert into something an Azure Action Group can call on.
- **IMDS (Instance Metadata Service)** — a link-local endpoint (169.254.169.254)
  every Azure VM/pod can reach to get an AAD token for the node's **managed
  identity**, with no secret stored anywhere. The bridge uses it to authenticate
  its metric publish.
- **Managed identity / Monitoring Metrics Publisher** — the node's kubelet has an
  Azure identity; granting it the "Monitoring Metrics Publisher" role lets the
  bridge publish the custom metric without any password/secret in the cluster.
- **Resource Health** — Azure's own "is this resource up?" signal, derived from
  the platform (activity log), independent of any metric scraping — which is why
  it can report the cluster Unavailable even when metrics can't be collected.
- **Dead-man's switch / "silence ≠ health"** — an alerting stack that delivers its
  own alerts cannot tell you it has died; an empty channel looks identical to a
  healthy one. The whole reason this Azure plane exists is to be the failsafe for
  when the in-cluster Prometheus stack goes down.
- **DipAvailability / VipAvailability (Load Balancer)** — DipAvailability = are the
  backends (pods) passing the LB health probe; VipAvailability = is the LB's data
  path itself passing traffic. Together they're the truest "front door up?" signal.
- **SNAT exhaustion** — the cluster shares a pool of outbound (source-NAT) ports
  for egress; run out and outbound connections to Supabase/Helius/Jupiter start
  failing intermittently. `warn-lb-snat-failed` watches for that.
