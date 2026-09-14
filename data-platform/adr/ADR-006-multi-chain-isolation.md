# ADR-006: Multi-chain abstraction and isolation

**Status:** Accepted, rev 2 (2026-09-14).

## Context
There is no chain registry anywhere.
- **Prod `main`:** no chain dimension in Redis keys, WS frames, `TokenMint`/`WalletAddress` (which wrap `solana_sdk::Pubkey`), or most ClickHouse tables (B §8).
- **Robinhood:** a sibling stack on a diverged branch.
  - ~37.3 k lines: ~36 % generic, ~11 % Pons-specific, ~49 % interleaved.
  - One chain per process (`check_chain`), with Pons addresses and quote tables compiled in, and the chain id never verified against the node (A §12).
  - Separate unauthenticated API.
  - The FE selects the chain by address shape (`0x`+40 hex), which cannot distinguish Base from Robinhood (C §2).
- **Evidence from others** (E §2.2, §3.7–3.8):
  - Coinbase ran 60 chains through one generic pipeline, then carved Solana out.
  - Data vendors run one schema family per VM class.
  - Terminals such as Axiom clone per-chain fleets by name.

## Decision
1. **Chain registry** (`chains.toml` in git, validated in CI, served as `/chains`, pushed to regions; ADR-016) is the only place a chain is named. Each entry holds: id, VM family, chain id (verified at boot against the provider), block/slot timing, finality model and depths, native unit/decimals, quote assets, venues (decoder id + addresses/topics), providers, home region, ClickHouse placement, and capacity class.
2. **One binary per VM family, one process per chain:** `st-ingest-svm`, `st-ingest-evm`, and chain-agnostic `st-state` and `st-sink`, all selected by `CHAIN=`. Small chains share nodes; the elephant chain gets dedicated nodes. There are no multi-chain ingest or state processes, so a chain's crash, backlog or decoder bug is contained.
3. **Venue decoders are plugins** behind a `VenueDecoder` trait, registered per chain in the registry. Launchpad semantics (curve, graduation, sniper window in *time*, not blocks) live in decoders and a shared lifecycle model, not in the pipeline.
4. **Solana keeps a dedicated adapter implementation** and the `pulse` database, and emits the same canonical contract. EVM chains share one adapter with per-flavour finality modules: OP Stack, Arbitrum Orbit (sequencer feed plus L1 posting), L1 PoS, BSC.
5. **Identity everywhere is `(chain, address)`.** Rooms are `{chain}:{token}`, routes `/{chain}/…`, channels `{chain}:…`, and metrics carry a `chain` label. Postgres gains `chain` columns where users touch tokens (positions, watchlists, trades, alerts).
6. **Isolation per chain:**
   - separate processes and leases;
   - separate topics and consumer groups;
   - per-chain provider budgets and circuit breakers;
   - per-chain concurrency bulkheads in st-market;
   - per-chain ClickHouse quotas via users or settings;
   - per-chain placement on trigger.

## Alternatives considered
- **Process-per-chain forks** (today's Robinhood pattern). Rejected: N pipelines to keep correct.
- **One multi-chain ingest process.** Rejected: a blast radius covering all chains, plus a single hot process.
- **One fully generic adapter for all VMs.** Rejected on Coinbase's evidence.
- **Axiom-style per-chain fleets.** Fast time-to-market per chain but linear operational cost. Rejected for a small team.

## Why
It makes marginal chain cost equal to decoders plus configuration plus provider contracts, while keeping per-chain failure isolation.

## Consequences
- Robinhood's crate splits: generic EVM mechanics go to `st-ingest-evm` and `st-state`; Pons becomes a decoder plugin.
- The FE drops `HOOD_*` constants and address-shape routing.
- The onboarding checklist becomes the acceptance test for "platform, not fork".

## Revisit when
- More than ~40 small chains make per-chain processes a scheduling burden: batch class-C chains into one process with per-chain task isolation and separate leases.
- A non-SVM/EVM family (Move, HyperCore) arrives: a new adapter family.
