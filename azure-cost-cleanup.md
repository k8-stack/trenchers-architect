# Azure cost cleanup

Removals made to cut Azure spend. One entry per removal: what, why, what it cost, how to bring it back.

## 2026-10-21: `trenchers-autofix` resource group deleted (CI subscription)

- Subscription `22464ed9-17a2-4424-b595-cb7c9a27dfef` (Prakhar), region uaenorth.
- Deleted the whole resource group: VM `autofix-vm` (Standard_D2ps_v6, running, created 2026-09-28), its Premium
  OS disk, NIC, public IP `40.123.205.162`, VNet `autofix-vmVNET`, NSG `autofix-vmNSG`.
- Why: no longer wanted (Anand). Nothing in `architect/` or `~/.ssh/config` referenced it; it was not a registered
  GitHub runner; no resource lock.
- Cost: ~$57 for 1–21 Oct (VM ~$43, disk ~$14, VNet ~$2.5), about $2.7/day.
- Not recoverable: the OS disk was deleted with it. Rebuilding means a new VM from scratch.

## 2026-10-22: coroot and Arize Phoenix removed (prod cluster `franktrench-production`)

- Linear TRE-7568, solana-terminal PR st#3798 (repo side: manifests, `PHOENIX_*` secrets, st-ai exporter + dependency, docs).
- **coroot** (second monitoring stack next to Prometheus/Loki/Tempo): deleted the Coroot CR, helm release
  `coroot-operator`, namespace `coroot`, CRD `coroots.coroot.com`, cluster RBAC. Its 3 premium disks (100 + 10 + 5 GiB,
  reclaimPolicy Delete) were deleted with the PVCs. Freed ~3 GiB RAM on obsd4 and the privileged eBPF node-agent
  (~0.5 GiB, 50m) on every node.
- **Phoenix** (LLM-turn tracing for st-ai): deleted `monitoring/phoenix` Deployment + Service, `phoenix-pg` StatefulSet +
  Service, PVC `data-phoenix-pg-0` (20 GiB, Delete) and secret `phoenix-secrets`. st-ai keeps running until st#3798
  deploys: its exporter only logs failed exports.
- Saving: ~$20/month in disks. The bigger gain is memory headroom on every node (~6 GiB in total), which helps the
  full pools; it does not remove a node by itself.
- Not recoverable: both had their data on the deleted disks. Reinstalling means a fresh install with no history.
