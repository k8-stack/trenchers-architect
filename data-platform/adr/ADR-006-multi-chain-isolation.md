# ADR-006: Multi-chain isolation

**Status:** Accepted 2026-09-12

## Context
Each chain is a private vertical stack today (own indexer that is ingester+builder+writer+API, own ClickHouse, own read API, own FE base URL, venue constants compiled in). There is no chain registry; chain is a free-form string; four names exist for one chain; the FE discriminates by address shape.

## Decision
- A **chain registry** (`chains.toml` → typed `ChainRegistry` → `/chains`) is the only place a chain is defined; hostnames, env names, FE labels derive from `id`.
- **Adapters per VM family, one process per chain** (`CHAIN=`); decoders, provider transports, finality tracking, identity minting, venue pricing and quote rules are chain-specific and registry-driven.
- **Everything downstream is chain-agnostic and keyed by `chain`**: topics, `SlotGate`, sink, state builder, family database, Redis channel namespace (`channel_for`), serving routes `/{chain}/…`, FE registry row.
- **Isolation by process and by consumer**: one adapter/builder/sink/serve per chain; shared components (brokers, ClickHouse cluster, Redis leaf, relays) sized by trigger with per-chain observability.
- "Add a chain" = registry row + decoders + topics + instances of existing binaries + family DB rows + FE row. Anything else that must change is a platform defect.

## Alternatives considered
- One registry/builder process for all chains: RAM and tick time scale with Σ chains; one bug takes every chain down; rejected.
- Per-chain full pipelines (the EVM lane's trajectory): N × downstream; weeks per chain; rejected.
- Per-chain databases instead of per-family: fine at 25, but loses the shared MV ladder per family; per-family + `chain` key chosen, with placement per chain.

## Why
Chains share no mutable state, so process-level isolation is free; what must be shared is the contract, not the runtime.

## Consequences
`(chain, address)` identity across WS envelopes, Postgres, routes and caches (Stage 1); `TokenState` gets a chain-neutral wire projection; the EVM lane's private downstream is frozen and migrated into the shared builder.

## Revisit when
A VM family appears whose facts cannot be normalised into the canonical bodies (then a new body type, not a new pipeline).
