# ADR-035: Security isolation: Redis authentication, NetworkPolicies, per-service Secrets, source ranges

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; new for this package (the security audit 2026-10-27/28 owns the detail)  
**Relates to:** ADR-021, ADR-022, ADR-020; doc 01 PA-01-03/-04/-05/-13; doc 06 PA-06-13; security-audit 01 section 8, 17-GAP-ANALYSIS; FM-RM-09, FM-SO-03/-04/-05/-06  
**Rev-2 position:** New. Rev 2's security-and-isolation.md is background; this ADR records the minimum isolation the architecture depends on and the staged rollout, not the full security program.

## Context
- Redis: `default` user, no password, 125 of 125 clients unnamed, `timeout 0`, floating `redis:7-alpine` tag; any pod can publish a bot command, write `auth:revoked`, claim `swap:idem` or `FLUSHALL`; no audit trail (PA-06-13, FM-RM-09, rank 2).
- Zero NetworkPolicies and zero Ingress objects in all namespaces; staging, prod and observability share one flat network; the ft-1 tee points at a prod pod IP (PA-01-04, FM-SO-06).
- One 89-key Secret (`trenchers-secrets`) `envFrom`-ed by seven Deployments including public-facing ws-server and st-ai; includes the treasury seed, keystore master key and Privy secret; staging reportedly holds equal values (PA-01-03, FM-SO-03).
- CI uses a cluster-admin kubeconfig; agent permission rules pre-approve cluster-admin kubectl; an old admin certificate and an under-demoted SOPS service principal remain (PA-01-13, FM-SO-04).
- Grafana, GlitchTip, Chatwoot web and `st-support-public` are public LoadBalancers with no source ranges, behind HTTP-only origins with Cloudflare Flexible SSL (PA-01-05, FM-SO-05).
- Agent-stored credentials are the first to rotate (security-audit gap extension 10-28).
- A second chain adds EVM signing keys that must not join the shared Secret (FM-SO-03 widens).

## Decision
1. **Redis ACL users per service** with named clients and per-command/key-pattern permissions, rolled out one service at a time with `default` kept until the last step; client names and response timeouts set first (redis-rs 0.27.6 has no default response timeout).
2. **NetworkPolicies**: default-deny in `trenchers` with explicit allows (bus Redis and mirror from the named services only; Postgres egress; ClickHouse egress); staging blocked from prod namespaces; observability scrape allowed.
3. **Secret split**: one Secret per service holding only the keys it reads; treasury/keystore/Privy keys mounted only where used; EVM keys in their own Secret; rotate agent-stored credentials before splitting.
4. **Source ranges** on admin LoadBalancers (Grafana, GlitchTip, Chatwoot, support) and edge rules exported to the repo (GET-only review first).
5. **CI and agent privileges** reduced to namespace-scoped roles; the drift gate covers the manifests it excludes today.
6. Fault-injection drills run on the lab cluster, not staging (PA-12-05).
7. The audit makes no claim about Supabase Data API/anon exposure or PITR; those are owner-run checks (FM-SO-14 is Hypothetical).

## Alternatives considered
- Redis `requirepass` only: a shared secret, no per-service identity or audit.
- NetworkPolicies only: any pod allowed to reach Redis can still call it unauthenticated.
- Service mesh with mTLS: a large new component; rev-2 review lists it under 'do not build'.
- Move every secret to an external vault first: valuable but not a prerequisite for the split.

## Consequences
- Positive: closes the top-2 and top-4 ranked rows; limits a single-pod compromise from becoming a custody event.
- Positive: makes later drills safe and an EVM key location clean.
- Negative: rollout risk: a wrong ACL or policy is an outage of frames or bot commands (I6, I10).
- Negative: operations overhead (per-service credentials, rotation).

## Invariants at risk
- Availability of the bus: an ACL mistake takes down frames and bot commands (I6, I10); rollout is one service at a time with `default` kept until the end.
- Guarded services (mcpd, labd, tracker, alt-fleetd) can silently skip a roll.

## Rollback
- Keep the old env and the `default` user until each service is verified; Secrets are split additively (old Secret stays mounted until verified).

## How to validate safely in production
- Lab-cluster rehearsal; canary one low-risk service first (st-rt-canary).
- `CLIENT LIST` shows 0 unnamed and 0 `default` clients at the end; an out-of-allow-list pod cannot connect.

## Evidence
- PA-01-03, PA-01-04, PA-01-05, PA-01-13, PA-06-13, PA-06-14, PA-12-05, PA-17-04, FM-RM-09, FM-SO-03, FM-SO-04, FM-SO-05, FM-SO-06; security-audit 01 section 8, 17-GAP-ANALYSIS.

## Acceptance criteria
- `CLIENT LIST` shows 0 unnamed clients and 0 on `default`; a test pod outside the allow-list cannot connect to either Redis.
- No public-facing Deployment mounts treasury, keystore or Privy keys; per-service env diff equals the inventory.
- Admin LoadBalancers have source ranges; edge rules are in the repo.
- Staging cannot reach prod namespaces (NetworkPolicy test).
- Rotation evidence for agent-stored credentials recorded by the owner.

## Revisit when
- Security audit findings P0 list changes.
- A service mesh or vault is adopted for another reason.
- A multi-cluster or multi-region deployment appears.
