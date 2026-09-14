# ADR-008: Serving and query routing

**Status:** Accepted, rev 2 (2026-09-14). Replaces rev 1's per-chain `st-serve-{chain}`.

## Context
Four serving surfaces with different contracts exist (C §1):
- **st-api:** HPA 2–3, no timeouts or load-shedding, a Postgres check on every authenticated request.
- **st-indexerd HTTP:** singleton, 26 routes, no concurrency limit, per-call ClickHouse clients, uncached Helius RPC per request on `/holders` and `/top-traders`; binds only after leadership plus hydrate plus DDL, so every deploy is a 60–90 s outage.
- **evm-api:** one chain per process, no auth, `CORS: Any`, no rate limit, several uncached ClickHouse routes, and a Redis writer.
- **st-ws-server:** relays; guest downgrade; no Origin or per-IP limits.

The FE holds 4–5 first-party base URLs, and on ft-1 picks the chain by address shape. Every ClickHouse reader shares one user and a 56-query-per-user cap. Terminal HTTP doubled in two days (D §8).

## Decision
1. **`st-market`: one stateless, multi-chain read service per region**, horizontally scaled.
   - It replaces st-indexerd HTTP and evm-api.
   - Routes: `/chains`, `/{chain}/pulse/*`, `/{chain}/terminal/{token}/*`, `/{chain}/search`, `/{chain}/tokens/{token}`. Solana aliases (`/pulse/*`, `/terminal/{mint}/*`) are kept for one FE release.
   - It holds **replicated per-chain read models**: snapshot from `st-state` at boot plus `rt.{chain}` deltas (in-region bus at home, `rt` topic at edges), with an epoch/tick consistency check and resync.
   - A process may serve a subset of chains (`CHAINS=`); **Solana runs in its own pool from day one**.
   - Each chain has a registry `read_model_budget_bytes`; the read model must fit it.
   - Bootstrap: in Stage 1 from an indexer snapshot RPC plus the existing Redis bus deltas (no broker needed); from Stage 3 from the `st-state` Blob checkpoint mirror (never a thundering herd on the leader). Pod ready ≤ 30 s is a gate.
   - Every response carries `X-Tick: {epoch}.{tick}`; reads are monotonic per client (sticky routing by client id, or refuse to serve a tick older than the client's last). CDN caching applies only to tick-independent or settled responses.
2. **One public read hostname with the chain in the path**, e.g. `market.*`, plus `ws.*` and `api.*`. Cloudflare and ingress route by host and path. The FE derives every URL from `/chains` and an explicit route chain (`/{chain}/terminal/{token}`).
3. **History queries** go st-market / st-api → chproxy → ClickHouse read replica, under per-workload users, deadlines and concurrency limits. Uncached raw scans are forbidden on public routes: each public query shape must hit a rollup, projection or bounded window, and must have a cache or single-flight gate.
4. **CDN caching is part of the contract.** Settled candle windows, token metadata, images and `/chains` carry `s-maxage`, and Cloudflare cache rules are managed as code.
5. **Point lookups** (tx by signature, wallet history) are served from Postgres or an indexed KV table, not from ClickHouse scans (ADR-005 §9).
6. **Paid RPC never sits on a public request path** without a cache, per-chain budget and circuit breaker. Balances and funding come from the state builder or a bounded enrichment job.
7. **Every server:**
   - request timeouts and load-shedding (429/503 with reason);
   - per-IP and per-user limits at the edge and origin;
   - Origin checks on ws;
   - `/metrics` on an internal port;
   - `ST__SERVER__ENVIRONMENT` set explicitly per environment.
8. **st-api authentication stops hitting Postgres per request:** a short-TTL session/auth cache (Stage 0.9), which is also the prerequisite for regional read-only st-api.

## Alternatives considered
- **`st-serve-{chain}` per chain** (rev 1). Rejected: N deployments, N sets of alerts and N release trains for identical code.
- **A unified gateway service** (new binary). Rejected: host/path routing already exists at Cloudflare and ingress.
- **GraphQL layer** (Bitquery-style). Rejected: no consumer needs arbitrary queries; public query shapes must be fixed and cacheable.
- **Keep serving in the ingest process with a warm standby.** Rejected: reads cannot scale independently, and deploys still couple.

## Why
Serving capacity and regions become a pod count, and ingest deploys stop being user-visible. Per-chain isolation on the read side is achieved with bulkheads and optional `CHAINS=` pools instead of per-chain services.

## Consequences
- `st-state` must expose a snapshot RPC and publish deltas with a monotonic `(epoch, tick)` per chain.
- The FE chain registry and explicit chain routes are needed before chain #3.
- evm-api and st-indexerd HTTP are deleted after parity.

## Revisit when
- A single chain's read model exceeds ~50 % of a st-market pod's memory: dedicated `CHAINS=` pool.
- A public API product for third parties is launched: an API gateway with keys and quotas.
