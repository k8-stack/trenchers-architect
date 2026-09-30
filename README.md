# infra/

Infrastructure runbooks & records for TrenchersAI production (`franktrench-production`
AKS cluster, Germany West Central). Cross-cutting ops docs that don't belong to a
single code repo live here, outside `solana-terminal/`.

## Docs

### Platform architecture
- **[clickhouse-production-architecture-final-2026-09-30.md](clickhouse-production-architecture-final-2026-09-30.md)**: **FINAL
  ClickHouse production architecture decision (2026-10-01)**, a second independent synthesis of the original proposal and the
  independent review after re-verifying both against production (`evidence/clickhouse-2026-10-01-final/`). Adopts one
  month-partitioned mint-first `trades` on local SSD (no Blob in the serving path), `trades_recent`, the Confirmed-slot
  ingest gate with sequence tokens and the one-chunk-one-block invariant, 1 s → 1 m MV chain + scheduled 1 h rung,
  lifetime `mint_daily`, partition-swap repair, lane users, backups then replica; rejects age-forced merges on closed
  months and retires the rollup gate only after a clean 14-day parity run. Full DDL, read/write paths, cost, capacity,
  staged migration, twelve answers and a decision register. Files F-167; F-159 marked resolved on prod.
- **[clickhouse-production-architecture-independent-review-2026-09-30.md](clickhouse-production-architecture-independent-review-2026-09-30.md)**:
  independent review of the 09-30 design of record (44 sections + Final Answer, every number re-measured on prod:
  storage/parts/columns, 24 h + 7 d query families, 15 correctness cross-checks, code trace at 99a7270df, infra/cost/prices,
  ft-1 engine experiments). Verdict: keep the mint-first key, versioned rows, rollups-first, tokens, no mutations, backups
  first; replace the hot/cold Blob pair + Merge view with ONE month-partitioned table on local SSD (P30 → 2 TiB), gate
  writes on Confirmed slot status instead of judging forks afterwards, stop the candle MV chain at 1 m (+ scheduled 1 h),
  retire `mint_price_summary` and the hash partition, restate part-count targets by arithmetic. Options A/B/C, full DDL,
  capacity + cost (list prices), 7-phase migration, benchmark table. Evidence in `evidence/clickhouse-2026-09-30-independent/`.
- **[clickhouse-production-architecture-2026-09-30.md](clickhouse-production-architecture-2026-09-30.md)**: ClickHouse
  production architecture, design of record (2026-09-30, PROPOSED). Implementable spec only: topology (single writer
  now, replica later), canonical model with `(mint, slot, sig_hash, event_index)` + `ingest_version` + tombstones,
  full DDL (`trades_hot` 60 d day partitions + `trades_cold` 13 mo month partitions on Blob behind a `Merge` view;
  candle chain 1s→1m→5m→15m→1h; rollups with exec-fee/priced/uniq-trader states; trader-first projection; holder_state
  with zero-balance TTL; point-read tuning for state tables), ingestion contract (tokens + MV dedup, cadence tiers,
  spill queue, preStop drain), nightly hot→cold job, partition-swap repair, users/profiles, retention, observability.
- **[clickhouse-deep-audit-and-redesign-2026-09-30.md](clickhouse-deep-audit-and-redesign-2026-09-30.md)**: the
  forensic audit behind that architecture (sections A-U: live system-table forensics, workload/storage/query
  analysis, feature audit, three options, table designs, candle/trade/ingestion/backfill/tiering designs,
  observability, capacity, cost, 7-phase migration with rollback, validation table, explicit unknowns). Evidence in
  `evidence/clickhouse-2026-09-30/` (forensics log, ingestion/read-path/infra/prior-docs audits).
- **[redesign/FINDINGS.md](redesign/FINDINGS.md)**: the findings ledger for the realtime / data-path redesign
  (`redesign/`). Every defect, gap and unknown with ID, severity, CONFIRMED/INFERRED/UNKNOWN status and
  evidence. Started 2026-09-24 with 30 Phase 1 (Source) findings, headed by ~370 phantom trades/day from
  forked-out slots reaching users, bots and history.
- **[clickhouse-target-architecture-2026-09-18.md](clickhouse-target-architecture-2026-09-18.md)**: ClickHouse
  target architecture + remediation program, 2026-09-18. **READY WITH CONDITIONS.** Supersedes the recommendation
  sections of the 09-16 audit and corrects the 0048 draft.
  - New evidence: mint-ordering alone touches one granule per part (`transfers` proof: 793/1,180 parts), so the
    re-sort must be preceded by lifecycle bounding + cold-part compaction or Blob GETs go UP; each GET costs 25 ms
    init + 4.7 ms read (timeouts are latency-bound); cache evictions are 0 under the passive lane (Blob reads cannot
    converge by cache size); there are no backups, no soft delete, no versioning.
  - Design: one re-sorted `trades` + rollups as the authoritative fast path with NONZERO/ZERO/UNKNOWN/INCOMPLETE
    states + `slot >= create_slot` bounds with a correctness contract + 5 s/30 s flush + compaction; 7 phases in
    dependency order (backups first), go/no-go gates on the `ops.*` rollup, shadow validation, rollback per phase,
    scale triggers to 10×, cost model, rejected alternatives.
- **[clickhouse-production-architecture-2026-09-16.md](clickhouse-production-architecture-2026-09-16.md)**: ClickHouse
  production audit and target architecture, 2026-09-16. Measured live (`system.query_log`/`part_log`, Prometheus, `az`).
  - Root cause: `pulse.trades` is `ORDER BY (slot, …)` while 95% of its bytes are `WHERE mint = ?`; the bloom
    filter can skip but not cluster, so one-row answers read 15–22 M rows across 226 parts / 2 years of partitions.
  - 93 TiB/day of reads for 1.74 M queries; 3,105 timeouts/day pull 3.2 TiB from Blob (2.6× what all successes
    pull); local P20 SSD saturated (1,961 IOPS / 145 MiB/s) serving the blob cache; 931 k parts/day, 41× merge
    write amplification from a 1 s flush timer.
  - The `mint_daily` counters rollup is gate-closed by construction (`fee_model_current=0`: cutover 08-07 <
    fee floor 08-14); migration 0036 was never applied; `TERMINAL_ATH_SUMMARY_READ` never flipped.
  - Phase 1 (app/env, no data surgery): rollup counters without the fee leg, cancel-on-client-close, floored
    bundle scan, 5 s flush, fee-gate repair, ATH flip. Phase 2: re-sort `trades` to
    `ORDER BY (mint, slot, signature, event_index)` via copy + `EXCHANGE TABLES`. Options A–F compared; SLOs,
    capacity model, validation and rollback plans included. Blob account verified Hot tier ($44/mo of GETs).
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
- **[clickhouse.md](clickhouse.md)** — ClickHouse node/disk (`chpoole4`, E4ps_v6):
  the 2026-08-20 migration off the old 2c/8GB node, the warm re-check + disk
  decision, cost, and a plain-English glossary. **Status: done, healthy, disk on
  monitor-only.**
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
