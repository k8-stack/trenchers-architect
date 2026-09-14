# Security and isolation (rev 2)

*Rev 2, 2026-09-14, updated after the independent review (`architecture-review.md` §2). Scope is the data platform: ingest, logs, stores, serving, regions and testing tenants. It is not a full application security audit (see `security-exposure-audit-2026-08` and TRE-943…956 for that). Evidence:*
- *`research/code-trace-serving-path.md` (C) §1, §4, §8–9;*
- *`research/code-trace-solana-platform-redis-clickhouse.md` (B) risks 3 and 7, §B2 1.1;*
- *`research/code-trace-evm-lane.md` (A) risks 7 and 14, §1, §13;*
- *`research/infra-building-blocks.md` (F).*

*Labels: **FACT**, **INFERENCE**, **RECOMMENDATION**.*

---

## 1. Findings to close now (Stage 0)

Ranked by exposure × ease of exploitation × blast radius.

| # | Finding | Evidence | Risk | Fix (RECOMMENDATION) |
|---|---|---|---|---|
| S1 | **Plaintext Cloudflare→origin leg.** Zone SSL is Full, but a Configuration Rule forces **Flexible** for backend hostnames because origins serve HTTP :80 only. JWTs, prepared and signed swap payloads, and WS frames cross the internet unencrypted between the Cloudflare PoP and the Azure LBs. There is no cert-manager or origin certificate in any repo. | FACT, C §4 (`k8s/frankfurt/docs/cloudflare-dns.md:22-45`), C risk 2 | session theft, payload tampering on the path; blocks any multi-region plan | Cloudflare Origin CA certs (or cert-manager + DNS-01) on an ingress controller in front of st-api/ws/market; zone rule → **Full (strict)**; keep `loadBalancerSourceRanges` = Cloudflare CIDRs; add IPv6 Cloudflare ranges |
| S2 | **`ST__SERVER__ENVIRONMENT` is never set in prod.** The config defaults to `"development"`. The production guards (Swagger/OpenAPI off; boot `assert!` refusing a `*` CORS origin) key on it. | FACT that the variable is absent from every manifest, `config/default.toml` and SOPS key names (C §1.1, re-verified by grep 2026-09-14). **INFERENCE** that prod runs as development, so OpenAPI is exposed and the CORS assert is disarmed; the 2026-09-01 Cloudflare audit independently observed a public OpenAPI spec (OUT-OF-REPO). The CORS allow-list itself is set. | reconnaissance surface; a future `*` CORS misconfig would not be caught at boot | set `ST__SERVER__ENVIRONMENT=production` / `staging` / `testing` in manifests; CI check that every Deployment of a Rust service sets it |
| S3 | **Redis is unauthenticated, shared by every workload, with no ACLs**, and holds money state (`swap:idem`, `swap:intent`, the `botcmd` stream, leases). | FACT (manifest, no `requirepass`/ACL); INFERENCE from ciphertext length that `REDIS_URL = redis://redis:6379` (B §B2 1.1, B risk 3) | any in-cluster compromise can forge bot commands, clear idempotency, or steal leases | Stage 0: per-service ACL users with key-pattern and command restrictions (publishers vs subscribers; the money keys that still live in Redis until Stage 3 restricted to their owners); NetworkPolicy allowing only named workloads. Target (Stage 3): money state, leases and bot commands leave Redis entirely (Postgres, Kubernetes `Lease`), so Redis holds only disposable `redis-rt` data, which **still requires ACL auth and in-cluster TLS** (ADR-002) |
| S4 | **Swap idempotency fails OPEN** on a Redis error, and hangs on a black-holed Redis (no timeouts). | FACT, C §6 (`swap_idempotency.rs:199-257`), B §B2 2.4 | double execution of a user trade | fail closed now; move to Postgres `order_intents` (`redis-role-and-migration.md` R4) |
| S5 | **One ClickHouse credential for everything.** Every workload (indexer ingest, st-api, indexer HTTP) uses the shared read-write `trenchers` user from `trenchers-secrets`. The priority profiles exist and are unused. st-api is a second writer. EVM: evm-api uses the same admin `CH_USER` as the indexer, allowed from `::/0`. | FACT, B risk 7, C §5, A §1 (`evm-lane.yaml:101-118,361-366`), A risk 7 | a read-path bug or compromise can drop or alter history; reads and writes share one concurrency budget | per-workload users (`sink`, `market`, `api`, `ai`, `backfill`, `ops`) with `readonly` where applicable, host restrictions to pod CIDRs, settings profiles and quotas; chproxy in front of readers; no service holds admin (ADR-005 §7) |
| S6 | **evm-api has no auth, `CORS: Any`, no rate limit, no concurrency or timeout layer**, and its anonymous traffic decides which extra tokens (up to 500) the indexer tracks, via Redis. | FACT, C §1.4, A §13, A risk 14 | cost amplification (holder catch-up RPC and ClickHouse writes driven by crawlers); DoS of the testing lane; pattern must not reach prod | testing-only today. In target, evm-api is deleted in favour of `st-market` (ADR-008), with per-IP and per-route limits, a CORS allow-list, timeouts, and interest-set writes that are rate-limited and budgeted per chain |
| S7 | **WebSocket surface is anonymous and unbounded.** Missing or invalid JWTs are downgraded to guest rather than refused. No Origin check, no per-IP connection cap. Room keys are unvalidated client strings. `SetPulseChains` accepts any chain. `/metrics` is on the public port. | FACT, C §1.2, §3, C risk 7 | connection-exhaustion DoS; cross-site WS use; metric leakage | Origin allow-list on `/ws` and `/pulse`; per-IP connection and subscribe caps at Cloudflare and origin; registry-validated chains/rooms; `/metrics` on an internal port; guest sessions receive public planes only (already true) with lower caps |
| S8 | **Per-request paid RPC on public routes.** `/terminal/{mint}/holders` and `/top-traders` call Helius `getMultipleAccounts` uncached on every request, with no auth or origin rate limit. EVM `/funding` calls Alchemy-only `alchemy_getAssetTransfers`. | FACT, C §1.3, C risk 8; A §2.2 | credit burn (Helius already at 134 % of plan, D §9); DoS via provider quota exhaustion | no paid RPC on a public request path without cache + single-flight + per-chain budget + circuit breaker (ADR-008 §6); balances come from `st-state` |
| S9 | **The tee is plaintext, unauthenticated and has no replay**, and in staging the tee is exposed as a LoadBalancer (internal LB) consumed across the peered testing VNet. Staging also exposes `redis-seed-replica` (full keyspace copy, ~1.4 GB) through an internal LB. | FACT, B §1.4, C §4, B §B2 1.2 | any VNet-peered workload can read the full prod-derived stream and a copy of staging Redis | retire the tee (Stage 2): testing tenants read the canonical log with read-only consumer credentials, or the raw spool with scoped SAS; delete `redis-seed-replica` when tenants replay from log/spool |
| S10 | **Robinhood RPC key was pasted in chat** (operator memory note `robinhood-evm-lane-ft1`; the lane's own runbook says to rotate such keys). One Alchemy key serves both indexer and API, with no failover and no call budget. | INFERENCE from operator memory, not verified in code; A §2.1 | key reuse or leak; quota exhaustion takes the lane down | rotate the Alchemy key; separate keys for ingest vs serving; per-key budget alerts |
| S11 | **Unfenced multi-leader money hazards.** `st-api:writers:leader` is sticky on error with no fencing token. `SniperEngine` starts on every st-api replica with an in-memory spend limit. st-botd has no lease. | FACT, B risk 10, C §1.1 | double publishes/writes during partitions; per-replica buys if live sniper configs exist (UNVERIFIED whether any do) | Kubernetes `Lease` for every leader loop with Postgres-minted fencing epochs on every leader-gated write; sniper engine gated to one leader or removed from st-api; st-botd lease (`redis-role-and-migration.md` R8) |
| S12 | **Cloudflare zone configuration (DNS, WAF, rate limits, SSL rules) is not in any repository.** | FACT, C §4 | unreviewable changes; drift; no rollback | Terraform/wrangler for zone rules (ADR-016) |
| S13 | **Staging and testing Redis have no persistence and no auth**; ft-1 Redis persistence regressed to none between 09-12 and 09-14. | FACT, B §B2 1.2–1.3, D §3 | testing data loss; any tenant pod can mutate shared state | ACLs on tenant Redis; persistence restored where tenants rely on it; tenant isolation by namespace NetworkPolicy |

---

## 2. Isolation units and mechanisms

| Unit | What must not leak across it | Mechanism (target) |
|---|---|---|
| **Chain** | a decoder bug, backlog, provider outage, reorg storm or runaway query on one chain degrading another | separate processes and leases per chain (`st-ingest`, `st-state`, `st-sink`); separate topics and consumer groups; per-chain provider keys, budgets and circuit breakers; per-chain bulkheads (concurrency/queue) in st-market; per-chain ClickHouse quotas/workload classes; chain as placement unit (dedicated nodes or cluster on trigger); registry validation of every chain id at boot (the EVM lane never checks `eth_chainId` today, A §2.1) |
| **Workload** | reads starving writes; AI SQL scanning history; backfill starving live; paper bots starving live bots | ClickHouse users + chproxy + workload scheduling per workload (`sink` > `market` > `api` > `backfill` > `ai`); separate consumer groups per workload on the log; paper and live bot shards; separate node pools for ingest/state vs serving vs ClickHouse |
| **Environment / testing tenant** | testing traffic affecting prod; tenants reading or mutating each other | separate clusters (testing on `trenchers-testing`); tenants read prod's canonical log **only** through a per-tenant consumer group with a **read-only listen credential** scoped to `evt/ctl/rt.{chain}` topics (Event Hubs SAS policy with `Listen` only, or Entra role `Azure Event Hubs Data Receiver`); per-tenant namespace, quotas, NetworkPolicy, Redis ACLs; no tenant credential can write to a prod store; the tee and `redis-seed-replica` removed |
| **Region** | an edge failure or compromise affecting truth or money | edges hold no provider keys, no Postgres writer credentials, no lease-holding workloads, no ClickHouse writer; `rt` consumer credential per region (read-only); writes proxied home with the user's JWT and idempotency key; independent `redis-rt` per region |
| **Tenant user** (end users) | one user's traffic exhausting shared capacity; cross-user data access | JWT on every user route; per-user and per-IP limits at Cloudflare and origin; Postgres row ownership checks (existing); RLS/anon exposure in Supabase tracked separately (memory `supabase-rls-anon-exposure`) |

---

## 3. Network and identity

**Network:**
- **Ingress.** One ingress controller per cluster with origin TLS, Cloudflare CIDR allow-lists (IPv4 + IPv6), and no public LoadBalancer per service. Today prod has three LBs (C §4).
- **NetworkPolicy, default-deny per namespace.** Explicit allows:
  - `st-ingest` → providers, Event Hubs, Blob (spool);
  - `st-state` → Event Hubs, `redis-rt`, Blob (checkpoint);
  - `st-sink` → Event Hubs, chproxy/ClickHouse;
  - st-market → `redis-rt`, chproxy, `st-state` snapshot port;
  - st-api → Postgres, `redis-rt`, chproxy;
  - lease-holding workloads → Kubernetes API server (RBAC: `get/update` on their own `Lease` objects only).
  - ws → `redis-rt`.
  - ClickHouse accepts only chproxy, sinks and backup jobs. Redis accepts only named workloads.
- **Private endpoints** for Event Hubs, Blob and Key Vault in the home VNet. Edge regions reach home Event Hubs over private link/peering where available, else TLS with a firewall on the namespace.

**Workload identity** (AKS workload identity → Entra):
- **Event Hubs:** producers get `Data Sender` on `evt/ctl.{chain}` for their own chain only; `st-state` gets `Data Sender` on `rt.{chain}` and `Data Receiver` on `evt/ctl.{chain}`; sinks, bots and edges get `Data Receiver` only on what they consume. SAS policies only where Kafka clients require them, scoped `Send` or `Listen`, never `Manage`. (FACT, F §2.4: generated SAS tokens are unsupported on the Kafka endpoint, so plan for Entra OAuth or namespace-level SAS policies.)
- **Blob:**
  - raw spool: container per environment, writer = ingest identity, readers = re-decode/backfill jobs and standby replication;
  - checkpoints: writer = `st-state`;
  - **backups in a separate storage account** (ADR-005 §8; today the backup sidecar config points at the same account as cold data, B §1), writer = backup job only, immutable (time-based retention) policy, no delete permission for any runtime identity;
  - config bundles: writer = CI, readers = all.
- **Key Vault** for provider keys, JWT signing material, ClickHouse and Redis ACL passwords. CSI driver mounts. Rotation runbook per secret class.
- **Postgres roles (least privilege).** Postgres now also holds fencing epochs and the `bot_commands` queue (ADR-002, post-review). Separate roles:
  - an epoch-mint role that can only call the sequence function;
  - a `bot_commands` producer role (st-api) with insert only;
  - a consumer role (st-botd) with select/update on claimable rows only;
  - no service uses the Supabase `postgres` superuser at runtime.
  - Migrations run as a separate migration role in a Job, not at service boot.
- **Kubernetes `Lease` RBAC.** Each lease-holding ServiceAccount can `get/update` only its own named `Lease` objects in its namespace; no wildcard `coordination.k8s.io` permissions.

---

## 4. Data classes: where each may live and travel

| Class | Examples | May live in | May travel to | Must never |
|---|---|---|---|---|
| **Public market data** | trades, prices, candles, token metadata, holders (on-chain), boards | raw spool, canonical log, ClickHouse, `redis-rt`, st-market read models, CDN caches, edge regions | any region; CDN | be modified outside the adapter/sink path |
| **Derived analytics about public wallets** | cohorts (sniper/bundler/insider labels), dev flags, PnL of public wallets | `st-state`, ClickHouse, `redis-rt`, st-market | any region (public) | be mixed with user identity in public responses |
| **User PII and account data** | Privy identity, email, linked wallets, watchlists, alerts, settings | Postgres (home); session cache (TTL) at edges when read-only st-api exists | home; edge read replica (Supabase replica) only for read paths | enter the canonical log, raw spool, ClickHouse public tables, Redis bus channels (other than per-user channels carrying the user's own events), logs/traces unredacted |
| **Money and execution** | order intents, swap intents, bot configs with spend limits, positions, wallet balances of custodial/bot wallets, signing requests | Postgres (home), execution services (home) | nowhere outside home | be replicated to edges; be guarded only by Redis; be accepted by an edge |
| **Secrets** | provider keys, JWT signing keys, Privy app secret, DB/Redis/CH/Event Hubs credentials, signer keys | Key Vault; SOPS-encrypted manifests (existing) | pods via CSI mount | appear in env dumps, logs, chat, the config bundle, or edge regions (except JWT *verification* material and region-scoped read-only credentials) |
| **Operational telemetry** | metrics, logs, traces | observability stack (home) | home | contain JWTs, signed payloads or PII (redaction at the collector) |

---

## 5. Secrets management per chain and provider

- **Per chain and per purpose keys.** Ingest provider key(s) (primary and secondary), a serving enrichment key (if any paid RPC remains), and a backfill key with a separate budget. Registry entries reference Key Vault secret *names*, never values (ADR-016).
- **Budgets and alerts.** Per-key credit or compute-unit budget, alert at 70/90 % of plan by day of cycle, circuit breaker per key (FACT, D §9: Helius at 134 % of plan with prepaid nearly exhausted this cycle).
- **Rotation.** Quarterly, or immediately on exposure; the S10 Alchemy key now. Dual-key overlap window supported by reading both from Key Vault versions.
- **Chain id verification.** Every provider endpoint is verified against the registry chain id at boot (`eth_chainId`; Solana genesis hash) before any write. A mis-set URL today would index another chain under `chain='robinhood'` (A §2.1).
- **Testing tenants** never receive prod provider keys. They consume prod data only through the read-only log or spool credentials above. The prior plain `evm-secrets` per tenant pattern is replaced by tenant-scoped Key Vault references.

---

## 6. Testing tenants reading production data

**RECOMMENDATION** (replaces the plaintext tee and `redis-seed-replica`):
1. Each tenant gets a consumer group `tenant-{ns}` on `evt/ctl.{chain}` in the prod Event Hubs namespace, using a credential with **Listen only**, **one credential per tenant** (never shared across tenants), scoped to those hubs, stored in the testing cluster's Key Vault, **rotated at least quarterly and revoked when the tenant is deleted** by the testing janitor.
2. Tenant bootstrap replays from `now − N h` by cursor (ADR-014) or reads the raw spool through a read-only SAS on the spool container, time-limited.
3. Tenants never read prod ClickHouse, Redis or Postgres, and never hold prod provider keys.
4. **Quota.** Event Hubs allows 1,000 Kafka consumer groups per namespace (F §2.4). Tenant groups are pruned by the testing janitor when a tenant is deleted.
5. The prod namespace's throughput is sized for tenant fan-out (egress 10–20 MB/s per PU, F §2.4). A tenant that falls behind lags only itself.
6. **Data class.** The canonical log carries public market data only, so tenants receive no PII or money data by construction. That is a reason the log must never carry user-scoped events.
7. **What a compromised tenant credential exposes:** public chain data plus our derived signals (cohort labels, boards) for the log's retention window. It cannot write, cannot reach money or user data, and is revoked by deleting that tenant's credential only.

## 6a. Contract rule: immutable stores never carry user-linked data

The canonical log (`evt/ctl/rt.{chain}`, 7 d+ retention, geo-replicable), the raw spool (30 d, immutable objects) and ClickHouse public fact tables cannot honour a per-user deletion without rewriting immutable data. The account-deletion design (memory `account-deletion-architecture`) therefore requires:
- **Never** place user identity, user↔wallet links, bot configurations, bot events, notifications, or any other user-scoped record in the canonical log, the raw spool, `rt` topics or ClickHouse public tables.
- On-chain addresses are public chain data and may appear. The mapping from an address to *our user* lives only in Postgres (deletable).
- Per-user real-time frames travel only on per-user `redis-rt` channels (ephemeral) and are rehydrated from Postgres.
- A schema check in CI rejects `ChainEvent` fields named or typed as user identifiers, and the log producer ACL is held only by `st-ingest` and `st-state` (public-data producers).

---

## 7. Supply chain (brief)

- **New native dependencies.** `rdkafka` (librdkafka, C) enters arm64 builds (ADR-004). Pin the version, build from source in the builder stage, and track CVEs. The ClickHouse operator (ClickHouse Inc. Apache-2.0 or Altinity), chproxy (MIT, not an official ClickHouse project; F §1.9) and the Redis image pin (prod uses the floating `redis:7-alpine` tag, B §B2 1.1) all get pinned digests.
- **Licences.** Redis 8 is AGPLv3/RSALv2/SSPLv1; Valkey is BSD; Redpanda Community is BSL (fallback only); NATS stays Apache-2.0 (F §2–3). Using any of them as internal infrastructure is permitted. Re-check before offering any streaming or cache capability to third parties.
- **Images** from GHCR with digests in generated manifests; SBOM + signature (cosign) in CI before multi-region rollout, since regions multiply the places an unsigned image can run.
- **Decoders are security-relevant.** A malformed or malicious on-chain program upgrade can crash or mislead a decoder. Decoders run inside `st-ingest` with panic isolation per venue. Unknown instruction layouts are counted and dropped, never guessed. Golden-vector CI per venue, plus the parser-drift watcher (memory `parser-drift-detection-research`).
