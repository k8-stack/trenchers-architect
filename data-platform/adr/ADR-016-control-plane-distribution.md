# ADR-016: Control-plane configuration distribution

**Status:** Accepted, rev 2 (2026-09-14), simplified after independent review.

## Context
Chain facts are compiled constants or FE build-time env today: `ST_EVM_CHAIN`, `check_chain`, Pons addresses, `HOOD_CHAIN`, `VITE_HOOD_API_BASE_URL`. No region facts exist (`REGION` means bot shard) (A §12, C §2, C §4). Runtime flags live in Postgres `runtime_config` and Redis `ops_view:enabled`. Cloudflare zone rules are in no repo (C §4). Static stability and xDS guidance: keep last-known-good config when the control plane is unreachable (F §5.1).

## Decision
1. **Sources in git:** `chains.toml` (chains, venues, providers, finality, placement, capacity class, read-model budget, partitions, salting threshold, history depth) and, from Stage 6, `regions.toml`. Cloudflare configuration goes in as code.
2. **Until region #2:**
   - CI validates schemas and **generates Kubernetes manifests and a ConfigMap per environment**; no hand-edited per-chain manifests.
   - Services read the ConfigMap at boot and on change.
   - Chain facts that change data semantics (decoder addresses, finality depth) apply only on restart, with the version recorded.
3. **From region #2 (Stage 6):** CI publishes a **versioned, signed config bundle** per environment to Blob, or a GitOps controller pulls per cluster. Services poll, validate before applying, and keep last-known-good.
4. **Runtime flags** stay in Postgres at home, with a per-region read-through cache. Edges never need Postgres to boot.
5. Events and metrics carry `config_version`.

## Alternatives considered
- **Signed bundle from day one** (rev-2 first draft): premature for one region.
- **A synchronous config service:** a data-plane dependency.
- **etcd or Consul:** a new stateful system.
- **Env vars per deployment** (today): drift and redeploys.

## Why
Adding a chain becomes a reviewed diff with a generated deployment now. The heavier distribution mechanism arrives only when a second region makes it necessary.

## Consequences
- Manifest generation tooling in Stage 1.
- A bundle signer and poller in Stage 6.

## Revisit when
There are more than ~5 environments × regions, which argues for a pull-based GitOps controller everywhere.
