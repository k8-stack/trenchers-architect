# Azure Defender for Containers — build record (2026-09-08)

**Ask:** enable Microsoft Defender for the production environment only, done
properly. Trigger was the Founders-Hub credit unlock ($100/mo on Defender /
Monitor / Log Analytics / App Insights / Sentinel / Purview); the security case
stands on its own (CSO audit Aug-2026: committed prod secret, public indexer
boundary, zero runtime threat detection on a cluster that holds keys).

**Where it lives:** `solana-terminal/k8s/frankfurt/security/defender-for-containers.sh`
(source of truth, idempotent az-CLI, same convention as `azure-native-alerts.sh`)
and the runbook `solana-terminal/k8s/frankfurt/docs/DEFENDER.md`.
PR: `anand/defender-for-containers` → `dev`.

**Decisions**
- Resource-level plan on the prod cluster; subscription-level stays Free so the
  `staging` cluster (rg trenchers-testing) is not billed. Script guards this.
- "Production namespace only" cannot be expressed: Defender bills every vCore in
  the cluster and watches every namespace. 36 vCores incl. the 8 on the
  stagingarm/stgdata pools. Accepted.
- Cost: $0.00941/vCore-hr (germanywestcentral) → ~$247/mo. **First 30 days are
  a free trial and bill $0**, so the credit-unlock criterion is only met from the
  second calendar month.
- Reused `law-flowlogs-franktrench` rather than adding a workspace.
- Alerts: securityContacts email (High) + continuous export → SecurityAlert →
  stateful log alert → `ag-warning` (push+email). Voice (`ag-critical-oncall`)
  held back for a 2-week burn-in; promote by editing ACTION_GROUP.
- Not enabled: Azure Policy add-on (admission webhook on prod API server),
  Defender for Servers/Storage/Key Vault, Linear/Slack routing (bridge only
  parses GlitchTip shape — follow-up).

**Pre-checks done:** pod-slot headroom (obsd4 38/60, others ≤15/30), taints
(sensor DS tolerates all), no ACR (image meter ≈ 0), LAW same region.

**State:** the live apply was blocked by the autonomous-session permission
classifier; Anand runs the script by hand. Verify list in DEFENDER.md §4.
