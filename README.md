# infra/

Infrastructure runbooks & records for TrenchersAI production (`franktrench-production`
AKS cluster, Germany West Central). Cross-cutting ops docs that don't belong to a
single code repo live here, outside `solana-terminal/`.

## Docs

### Platform architecture
- **[multi-chain/](multi-chain/00-README.md)**: **MULTI-CHAIN INTEGRATION DESIGN OF RECORD (2026-11-03, draft, nothing built).**
  Robinhood Chain (EVM, Arbitrum Orbit, id 4663) as chain #2: its own `st-indexerd` process at isolation I1, `(chain, …)`
  identity and `event_id`, the `ChainEvent` adapter boundary, finality tiers T0/T1/T2, `pulse_evm` on the second ClickHouse
  server, read-only and dark first; Phase 3 of the audit roadmap (R-32..R-38), gated on R-15, R-25 and Part C Q1/Q2.
  Consolidates the multi-chain parts of `platform-audit-2026-10/` (doc 11, 12 §5, 15 §4, 16, 17, ADR-018..036) and
  `data-platform/` rev 2 (ADR-006/009/014/015) in the `botd-scaling/` layout. Start at `00-README.md` or `SUMMARY.md`.
- **[platform-audit-2026-10/](platform-audit-2026-10/00-README.md)**: **FIRST-PRINCIPLES INFRA AUDIT + MULTI-CHAIN REDESIGN (2026-10-29/30, read-only).**
  Helius → st-indexerd → ClickHouse/Redis/Postgres → ws/api/botd → browser, traced at `d0dc05d9a` with 72 h of
  telemetry; 17 docs, 19 ADRs (018–036), 358 indexed findings (`EVIDENCE.md`), 102-row failure matrix, capacity model
  with dated cliffs, options A–D with recommendation D → B (no broker on measured load). Extends `data-platform/` rev 2.
  Entry point: `00-README.md`; executive summary at the top of `17-target-architecture-roadmap.md`.
- **[clickhouse-optimization/](clickhouse-optimization/00-plan.md)**: **ClickHouse optimization program (started 2026-10-01).** Bottom-up,
  one unit at a time (table, query family, writer, control), each measured on prod before and after. `00-plan.md` = method,
  stages (prerequisites → inventory → query catalogue → tables → writers → candles → operations), the prioritised queue and the
  scoreboard; `final-production-clickhouse.md` = the living target (baseline: the 2026-10-01 final decision); `LEDGER.md` = unit
  states; `evidence/` = the raw numbers; `tables/`, `queries/`, `writers/`, `ops/` = unit cards.

- **[redesign/FINDINGS.md](redesign/FINDINGS.md)**: the findings ledger for the realtime / data-path redesign
  (`redesign/`). Every defect, gap and unknown with ID, severity, CONFIRMED/INFERRED/UNKNOWN status and
  evidence. Started 2026-09-24 with 30 Phase 1 (Source) findings, headed by ~370 phantom trades/day from
  forked-out slots reaching users, bots and history.

- **[paper-bot-points-architecture.md](paper-bot-points-architecture.md)**: paper bot points redesign, rev 1
  (2026-09-14). Proposal only; nothing implemented.
  - Problem: paper legs earn exactly like live legs (96% of all bot points) and feed tier volume.
  - Paper legs move to a separate Practice Points policy: 10% rate, per-leg notional cap and a
    saturating daily cap.
  - Each award is 30% vested / 70% locked in a Live Unlock Vault; live points unlock it 1:1, plus a
    one-time go-live bonus.
  - A κ-governor keeps unbacked points at ≤30% of fee-backed issuance.
  - Rollout: legacy → shadow → on. Live and manual reward mechanics are untouched.
- **[data-platform/](data-platform/README.md)** — **DATA PLATFORM ARCHITECTURE PACKAGE (2026-09-12).** End-to-end
  redesign from `ft-1`/Robinhood to a multi-chain, multi-region platform: current-state analysis from four
  code traces + live measurements, capacity model, target architecture, multi-chain/multi-region/ingestion/
  storage/ClickHouse/query/Redis/reliability/observability/security docs, a seven-stage migration plan,
  twelve ADRs, an adversarial review with the "do not build yet" list, and three primary-source research
  reports under `data-platform/research/`. Supersedes the multi-chain docs below in scope; keeps their
  verified findings.
- **[account-deletion-architecture.md](account-deletion-architecture.md)**: account deletion (TRE-3503),
  rev 2, 2026-09-12. Research only; nothing implemented.
  - The model is tombstone + erase. The Privy delete is the gated money step, and everything goes quiet
    before an irreversible commit.
  - It offers two modes: self-serve, and "send everything to my wallet and delete".
  - It adds a retired-DID login gate, retention classes and a Store MVP-first rollout.
  - Rev 1 was red-teamed twice; every finding is dispositioned in §24. Evidence and reviews are in
    `evidence/account-deletion/`.
- **[multi-chain-data-platform-final-architecture.md](multi-chain-data-platform-final-architecture.md)**
  — **ARCHITECTURE OF RECORD (2026-09-11).** Reconciles rev 1 against the independent review and
  against `origin/main` @ `ad3eb1213` + production: correctness before durability (height-independent
  event ids, per-height status markers, `SlotGate` confirmed/provisional views, field-class apply),
  bot money safety via Postgres order intents + resolver, paper/live split, Redpanda 3×RF3 after the
  adapter is correct, ClickHouse on the confirmed view, rev 5 real-time plane kept, CDN fan-out and
  regions on measured gates. P0–P3 roadmap with a step-by-step migration and scaling triggers.
- [multi-chain-data-platform-independent-review.md](multi-chain-data-platform-independent-review.md)
  — independent red-team review of rev 1 (2026-09-10); verified and adjudicated in the final doc §4–§6.
- [multi-chain-data-platform-architecture.md](multi-chain-data-platform-architecture.md)
  — rev 1 (2026-09-10), **superseded**; kept as the audit trail. Was the plan of record for the multi-chain / multi-region
  pipeline: durable normalized-event log (Redpanda) per chain home-region for
  ClickHouse/bots/notifications; rev 5 real-time plane kept on Redis Pub/Sub
  with relayed edges; one ClickHouse cluster per region with a DB family per VM
  type; Redis demoted from the indexer's persistence; six-phase migration from
  the code as it is. Evaluates Kafka/Redpanda/NATS/Redis Streams against the
  measured workload.

### Node pools (one per production node pool — what runs there, why, and the migration record)
- **[apparm.md](apparm.md)** — app-tier node (`apparm`, D4pls_v6, 4c/8GB ARM,
  **System**, autoscale 1→3): runs st-api / st-ws-server / st-ai. The 2026-08-22
  move off `servearm` for **zero-downtime deploys**, and the 2026-08-23
  cluster-autoscaler fix after the HPA-scaled-up-into-Pending incident.
- **[botdf.md](botdf.md)** — trade-engine node (`botdf`, F2als_v6, 2c/4GB **x86**,
  tainted `workload=botd`): runs **st-botd only**. The 2026-08-21 move onto
  dedicated fast x86 cores + the multi-arch image, isolating the trade hot path.
- **[dataarm4.md](dataarm4.md)** — data node (`dataarm4`, D4ps_v6, 4c/16GB ARM,
  tainted `workload=data`): runs **st-indexerd** (singleton) + **redis**. The
  2026-08-19 contention incident and the 2026-08-21 redis re-co-location that
  deleted the old `dataarm` pool.
- **[obsd4.md](obsd4.md)** — observability node (`obsd4`, D4ps_v6, 4c/16GB ARM,
  `--max-pods 60`): runs the whole monitoring + support stack (Prometheus,
  Alertmanager, Grafana, Loki, Tempo, GlitchTip, Phoenix, Chatwoot, the bridges…).
  The 2026-08-22 **2→1 consolidation** (~$61/mo saved) + the 2026-08-23 Prometheus
  PVC 32→48Gi expansion.

- **[stagingarm.md](stagingarm.md)** — staging environment node (`stagingarm`,
  D4ps_v6, 4c/16GB ARM, tainted `staging=true`): hosts the `staging` namespace's
  **app tier** (api / ws / botd / ai + staging Postgres/Redis). The 2026-08-25
  data-tier split that moved ClickHouse + the indexer off it, and the staging
  no-burn policy.
- **[stgdata.md](stgdata.md)** — **staging** data node (`stgdata`, E4ps_v6,
  4c/32GB ARM, tainted `workload=staging-data`): the 2026-08-25 dedicated pool for
  staging **clickhouse-0 + st-indexerd**, prod-parity sizing derived from
  `chpoole4`, the namespace-quota raise, and the **25%→100% prod-tee** flip.
  **Status: done, healthy (PR #1581 merged to dev).**

### Realtime (Rev 5)
- **[realtime-ws-architecture.md](realtime-ws-architecture.md)** — the **normative
  design** (rev 5 / 5.1): the indexer-owned board broadcast (`board_tick` +
  `board_snapshot` on a fenced `(epoch, tick)` clock), WS pods as relays, the
  dedicated `/pulse` socket in a Web Worker, the separate Session socket with
  per-plane loss contracts, and the §F Final Decision.
- **[rev5-observability.md](rev5-observability.md)** — the Rev 5 realtime
  **observability pass** (2026-08-30): the 24 decisions, the T0→T9 trace and
  `diag` frame, the full metric catalogue by hop (`metrics_rev5.rs`), the
  snapshot-mismatch classifier, overhead/memory evidence plan, the A–J bench
  ladder with the pre-P1 staging baseline, dashboard rows + the 12 inert-guarded
  alerts, and the honest gap list.
- **[rev5-implementation-and-benchmark-evidence.md](rev5-implementation-and-benchmark-evidence.md)**
- [rev5-1-architecture-decision.md](rev5-1-architecture-decision.md) — adjudicates the independent review against code/benchmark: what it got right (null sentinel, shadow policy, read-thread risk), what it got wrong (bandwidth, memory causality), what it missed (ring margin, untested TS applier), and the Rev 5.1 P0/P1/P2 plan
- [rev5-1-final-report.md](rev5-1-final-report.md) — FINAL: what was fixed, before/after staging numbers (mismatch 69%->0%, 500-client OOM -> 1000 clients, publisher 40.5%->15.0% over 100ms), what is still open, errors made, and the Phase 5 gate
  — evidence/handoff: what was wrong, what Rev 5 changed, what the 2026-08-30
  staging benchmark proved, what is still broken, and what must happen before
  Phase 5. **Status: Phases 1–4 live on staging, all prod flags OFF.**
- **[rev5-architecture-review.md](rev5-architecture-review.md)** — **independent
  adversarial review** of Rev 5 as *built* (2026-08-31). Verdict **B — keep Rev 5
  + specific architectural changes**; **Phase 5: NO**, 12 conditions listed.
  Finds the `card_cells` root cause (`null` in `cells` is overloaded — the
  publisher means "value is null", both appliers mean "delete the key"),
  corrects three conclusions in the evidence doc (the 26.5 % shadow rate is
  repair policy, not an applier defect; the 500-client OOM is likely allocator
  retention; the 100 ms window is a net loss), and flags two architectural
  weaknesses: repair is all-or-nothing (one card ⇒ 360 kB to every session) and
  the frontend still re-sorts the board client-side. Score **6.5/10**.

### Testing environment
- **[testing-multi-tenant-namespaces.md](testing-multi-tenant-namespaces.md)** —
  **design proposal** (2026-09-04, nothing built): turn the single always-on
  `testing` namespace into **3–6 ephemeral, per-developer namespaces** (`pt-*`
  partial / `ft-*` full) that idle at near-zero cost. Names three verified
  blockers in what exists today: the node pool is `mode=System` so it **cannot
  scale to 0**, there is **no ingress** (3 public IPs for one namespace), and
  the ResourceQuota has **288Mi of headroom** so every rollout fails-and-retries.
  Key finding: `kube-system` costs **867m CPU per node and is near-fixed**, so
  one `D8ps_v6` gives **65% more usable CPU than four `D2ps_v6` at the same
  price** — hence one big tenant node on `min=0` autoscale. Also: cross the VNet
  peering **once** and fan the pulse feed out in-cluster (~$20/mo regardless of
  tenant count, vs ~$20 each), and give `ft` its own tee from **staging** rather
  than production so no tenant can ever reach prod. ~$129/mo for six
  environments vs ~$93 for today's one. Six phases; §12 lists what is still
  unresolved, including the frontend-per-namespace problem and the shared Privy
  app. **Status: proposal, awaiting decisions in §12.**

### Ingest
- **[laserstream-region-failover.md](laserstream-region-failover.md)** — **design
  proposal** (2026-09-02, nothing built): make the `st-indexerd` LaserStream
  region a **runtime decision** instead of a boot-time env var. Written after the
  2026-09-02 09:38 UTC Helius degradation cost **28 min of dead feed, 100 % live
  bot-trade failure and 2 manual pod restarts**, while **6 of 9 regions were
  healthy throughout** (measured table inside). Key finding: `supervise_laserstream()`
  is *already* a failover engine — it rebuilds the subscription every iteration
  and calls `build_request()` fresh each time; only the endpoint is frozen. Also
  documents two live defects: the `sg` region code **does not resolve** (should be
  `sgp`) yet passes `region_is_known()`, and the compiled-in default region is
  `ewr`, one of the two that flapped. Five phases, shadow mode first.
  **Status: proposal, awaiting decisions in §10.**

### Alerting
- **[azure-alerting.md](azure-alerting.md)** — the 2026-08-23 Azure-native
  alerting build-out: the phone-call pager (2 Action Groups, 16 rules), the
  Prometheus→Azure bridge (crashloop/OOM/PVC-fill → phone), the kubelet-identity
  auth, cost, and the same-day fixes it surfaced (Prometheus disk, the Alertmanager
  mute reconciliation). **Status: live + verified (real call fired end-to-end).**

> **Current pools (franktrench-production, 2026-08-25):** apparm · botdf ·
> dataarm4 · obsd4 · chpoole4 · stagingarm · **stgdata**. The `app` (x64),
> `servearm`, `dataarm`, `chpoolarm`, and `obsarm` pools were all migrated away
> and deleted — the docs above are their record.

### Database (Postgres / Supabase)
- **[db-pool-timeout-sell-path-diagnosis.md](db-pool-timeout-sell-path-diagnosis.md)** —
  end-to-end diagnosis of the `sell-intent claim failed … pool timed out` signal
  (2026-09-02). **Retracts the triage claim that prompted it**: those lines were
  *staging*, not prod (un-namespaced Loki selector). The real prod event is the
  **56 s Postgres restart during the Small→Large resize on 08-30**, where
  PgBouncer's cached `server_login_retry` made failures arrive **2.4× faster
  after** recovery than during the outage. 868 failed ops; no sell lost, ~3 min
  delayed. Also maps who really holds a DB pool (st-ws-server holds **none**
  despite its env vars) and that `with_pool_retry` covers **~1.3%** of query
  sites. **Status: diagnosis only, nothing applied.**

### Cost
- **[ci-runners.md](ci-runners.md)** — self-hosted GitHub Actions runners (2026-10-20).
  GitHub-hosted minutes were ~$79/day of Azure spend (~$1,073 for 1–20 Oct). Five ARM64 VMs in
  Prakhar's subscription (UAE North, no inbound), one runner per VM, three pools by trust: PR/CI
  (3 × D4ps_v6, no secrets), deploy (D8ps_v6), ops (D2ps_v6); a job hook wipes credentials around
  every job. Records the first shared-VM attempt and why it was replaced, the cut-over checklist
  and rollback. **Status: on-demand (~$18/day), PRs st#3703 / fe#9317 open, spot quota blocked.**
- **[ci-runners-arc.md](ci-runners-arc.md)** — autoscaling PR/CI runners on AKS with ARC (2026-10-21).
  Ephemeral runner pod per job; E4ps_v6 node pool scales 0..11, plus a warm light pool (D2ps_v6) for small jobs; sccache on Blob. Replaces
  the fixed trenchers-ci-1..6 (cut over 2026-10-21 via `CI_RUNNER`/`DEFAULT_RUNNER`). **Status: live; old VMs deleted 2026-10-21.**
- **[ci-deploy-environments.md](ci-deploy-environments.md)** — deploy credentials moved into GitHub Environments: prod main-only, staging scoped to its namespace + pod guard (2026-10-21). Script `ci-phase3.sh`.
- **[azure-cost-cleanup.md](azure-cost-cleanup.md)** — Azure resources removed to cut cost, with what each cost (2026-10-21: `trenchers-autofix` VM; 2026-10-22: coroot, Phoenix).
- **[vercel-cost-optimization.md](vercel-cost-optimization.md)** — the 2026-09-03 Vercel
  spend audit (invoices `AIAVVZG0-0017/0018/0019` + 1,765 deployment records). The next
  invoice projects to **$319.62**, up from $143.81, because build usage nearly doubled *and*
  seats silently went **4 → 6** (`quantity: 6` vs `highestQuantity: 4` = +$40/cycle already
  locked in). Four ranked moves take it to **$141.96/cycle (−56%, $2,132/yr)**: kill
  feature-branch previews but keep `dev` (−$88.49), reclaim 2 non-developer seats (−$40),
  drop Speed Insights + Web Analytics (−$11.69), and — the only estimate — proxy the frontend
  through Cloudflare (−$37.47). Key findings: **every push builds** (1,747 SHAs → 1,764
  deploys, ratio 1.01), **~70% of each build's cost is fixed overhead** so only *fewer* builds
  help (not faster ones), and `dev.trenchers.ai` has been serving **`arena-platform`**, not
  `dev`. Corrects an earlier "elastic build machine" theory (it is a standard 4-core box) and
  records that **`grep -qv` returns the wrong exit code on this box**.
  **Status: investigation complete, nothing applied.**

## Related (in the code repo)
- `solana-terminal/k8s/frankfurt/NODEPOOL-MIGRATION.md` — node-pool migration runbooks
- `solana-terminal/k8s/frankfurt/provision-azure.sh` — how the pools are created
- `solana-terminal/k8s/frankfurt/deployments.yaml`, `clickhouse.yaml` — the live manifests

## Conventions
- Prod is driven from the `solana-terminal` repo; **app deployments** apply via CI
  (`deploy-frankfurt.yml`), **data StatefulSets** (clickhouse, redis) apply
  **manually** (`kubectl apply -f` + pod delete). **Node pools** are imperative
  `az aks nodepool add`, documented in `provision-azure.sh`.
- Every imperative az/kubectl change must be mirrored into those manifests or it
  drifts / reverts on the next deploy.
- **Every infra change is documented here.** Any change to a node pool, disk/PVC,
  alerting, autoscaler, Alertmanager routing, or cluster config gets a
  runbook/record in this folder — create a new doc (one per node/topic) or add a
  dated section to the existing one, **as part of the same work**. Match the
  [clickhouse.md](clickhouse.md) format and ground it in real, measured data
  (never fabricate metrics). Update this index when adding a doc.
