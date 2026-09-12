# Security and isolation

*Tenancy, workload isolation and the security posture of the data platform. Findings from `research/code-trace-serving-path.md` §2, `research/code-inventory-redis.md` §F, `research/code-trace-solana-lane.md` §6 and the k8s manifests. Money-path security (keystore custody, signing) is a separate track and out of scope here.*

---

## 1. Findings that must be closed regardless of architecture

| Finding | Where | Risk | Fix |
|---|---|---|---|
| `evm-api` has **no auth, no rate limit, CORS `Any/Any/Any`**, and `/terminal/*` is 1–3 uncoalesced ClickHouse queries per request | `crates/st-indexerd-evm/src/http_server.rs:938`; ft-1 ingress public | trivial DoS of the EVM ClickHouse; acceptable behind a test wall only | merge into `st-serve` behind the gateway (auth optional, rate limits, chproxy quotas); until then nginx rate-limit annotations on `t-hood-*` |
| The gRPC tee is **plaintext, unauthenticated**; `consumer_id` is a label | `tee/client.rs:71`; ClusterIP/internal LB only | anyone on the VNet can pull the raw firehose or (via a mis-typed Service) inject | replaced by JetStream mirrors with credentials + TLS; until then keep ClusterIP/internal and never front it publicly |
| Redis has **no `requirepass`/ACL** in prod, staging or tenants; the auth-hardening branch is "built, not applied" | `k8s/frankfurt/data/redis.yaml`; `redis-seed-replica.yaml:26` documents `nopass` | any pod on the network can read money ledgers, publish fabricated market frames, `XADD` bot commands | per-service ACLs (branch exists); apply before the leaf is exposed to a second region |
| ClickHouse EVM ran the stock `default` user passwordless with open networks until 2026-09; the testing cluster **has no enforcing NetworkPolicy engine** | `evm-lane.yaml:101-119`; `feed.yaml:49-59` | any pod could `DROP pulse_evm` | done for EVM (`ChCredentials`); apply per-consumer ClickHouse users everywhere (`serve`, `api`, `ai`, `sink`, `backfill`) with quotas; enable a policy engine on the testing cluster |
| st-ai relays **model-authored SQL to ClickHouse uninspected** | `routes/internal_ai.rs:3951`; `st_ai_ro` role + `st_ai_sql` profile (40 M rows) are the whole boundary | unbounded read surface; resource exhaustion; data exfiltration limited only by the role | keep the read-only role; add workload class `ai` with hard `max_bytes_per_second`/`max_memory`/`max_execution_time`; allow-list tables; chproxy per-user cap; log every statement |
| Tenant hosts are public and share staging's Privy app; ft-1's login wall is still **down** (`LOGIN_WHITELIST_ENFORCED=false` pinned in the deployment) | `current-state-analysis.md` §1; k8s/testing | strangers create wallets in the shared Privy app | remove the env pin, enforce from the Secret (documented retrofit) |
| Rate limiting **fails open** on Redis error (Rust), and `swap:idem` fails open | `rate_limit.rs:313`; `swap_idempotency.rs:250` | a Redis incident becomes a money incident | money keys fail closed; idempotency to Postgres (`redis-role-and-migration.md`) |
| No inbound rate limiting at the edge is in version control (Cloudflare rules may exist, not in repo) | — | drift; unreviewable | Cloudflare rate rules as code (Terraform/API) in the repo |
| Alchemy key for Robinhood was pasted in chat | `research/prior-work.md` memory | credential exposure | rotate; secrets only via sealed/SOPS paths |

## 2. Isolation model

### 2.1 Units

| Boundary | Mechanism | What it isolates |
|---|---|---|
| **Chain** | own adapter/builder/sink processes; own topics and consumer groups; own Redis channel namespace; `chain` key in storage; own metrics labels | one chain's flood, bug or provider outage from another's |
| **Consumer** | own cursor on the log; own ClickHouse user + workload class + quota; own DLQ | a stalled sink or a heavy AI query from the builder or serve |
| **Plane** | ingest / storage / real-time / serving / execution on separate node pools (as today: dataarm/chpoole/apparm/botdf) with taints; Redis per plane per region | a serving burst from ingest; a bot CPU spike from relays |
| **Environment** | separate clusters (prod, staging, testing); tenants as namespaces with quotas, pools, secrets, allow-lists; log mirrors instead of raw tees | a tenant from prod; a tenant from a tenant |
| **Region** | edge kit holds no truth, no money keys; independent Redis; writes proxied home | an edge compromise from money and history |
| **Tenant (user)** | JWT + service tokens on st-api; per-user channels (`bots:events:{user}`); Postgres RLS (currently **off on 99 tables** — separate finding, unticketed) | user data from other users |

### 2.2 Network

- Production: three Azure LBs source-locked to Cloudflare ranges; no Ingress object; tee ClusterIP only; ClickHouse and Redis ClusterIP. Keep. Add: NetworkPolicies with an enforcing CNI (Cilium) so "ClusterIP" is not the only control; deny-by-default between planes except declared flows (adapter→log, sink→ClickHouse, builder→Redis, serve→chproxy→ClickHouse, api→Postgres/Redis).
- Testing: shared nginx, CF source-lock dropped (documented: `CF-Connecting-IP` is forgeable there); no policy engine. Add the engine; keep the tenant wall.
- Edge: kit exposes only ws/serve/api; leaf and Redis internal; JetStream leaf over TLS with per-region credentials.

### 2.3 Data classification

| Class | Examples | Handling |
|---|---|---|
| Public chain facts | trades, tokens, holders, candles | replicable anywhere; cacheable at CDN |
| Derived platform state | boards, cohorts, labels | replicable; not user data |
| User data | accounts, positions, PnL, watchlists, bots | home Postgres; edge read replica only with residency review (EU users likely need EU storage — `research/streaming-redis-multiregion-ingestion.md` §C data residency) |
| Money / secrets | intents, keystore, provider keys, JWT secrets | home only; KMS custody (existing tech-debt item); never in logs (the fanout relay once logged a Redis URL with credentials — redact rule exists, keep it) |

## 3. Secrets and credentials

- One provider credential per chain per environment, in the environment's sealed secret; rotation runbook per provider; never in Deployment env literals (the EVM lane already mounts `evm-secrets` only on the indexer, not the API — keep that discipline).
- JetStream: per-service and per-region credentials; mirrors are read-only.
- ClickHouse: per-consumer users; `default` removed; quotas per user.
- Redis: per-service ACLs (the branch `anand/redis-replica-setup` has them).
- Cloudflare tokens, Azure SPs scoped per cluster (the testing SP is Contributor on the testing cluster only — keep that shape for edge clusters).

## 4. Supply chain and change control

- Greptile 5/5 gate, drift check, migration version guards, the `MANUAL` migration list, the pre-push hook — keep.
- Add: schema-registry CI for the event contract; image provenance (SHA-pinned, arm64-only where deployed); the `pulse-fanout`-style "pip install at container start" pattern replaced by built images (already flagged as deliberate debt).

## 5. Abuse and multi-tenancy of the public surfaces

- Board/terminal reads are public by product design; protect them with CDN caching (a hot token's card is the same bytes for everyone), chproxy quotas per anonymous class, per-IP admission on WS, and Cloudflare rate rules — not with auth.
- `/ws` guest access denied; `/pulse` guest allowed with per-IP caps (rev-5 admission list).
- Any surface that can trigger provider spend (DAS lookups, RPC proxies, KOL scans) keeps its Redis budget keys, fail-closed.
