# ADR-003: Durable ingestion boundary at the decoder

**Status:** Accepted, rev 2 (2026-09-14).

## Context
Nothing between "the provider sent it" and "a consumer used it" is durable today.
- **Solana:** socket → lanes → handler → RAM fold → (lossy) ClickHouse `try_send` and Redis publish (B §Q2).
- **EVM:** walk and socket → RAM → ClickHouse and Redis (A §3).
- **Testing environments:** they consume a plaintext, unauthenticated, no-replay tee and lose 4–10 % of trades (D §5, §6.3).

The folds are not correct yet: there is no signature dedupe, no reorg retraction, and the EVM dedupe key is wrong (B §5, A §7–8). Emitting a log **after** the fold would make those errors permanent (the rev-1 review's central finding, kept). Emitting raw frames would push chain-specific decoding into every consumer.

## Decision
The durable boundary is **two layers at the adapter**:
1. **Raw spool** (ADR-013): provider frames for our subscription filter, written from the socket tap before decoding, in height-bundled objects.
2. **Canonical log** (ADR-004, ADR-014): decoded, deduped, commitment-tagged `ChainEvent`s plus `HeightMarker`s. They are produced after the adapter's dedupe window and finality tracker, and before any fold.

Every consumer (state, sink, bots, edges, testing environments) attaches to the canonical log by chain cursor. The ingest process does nothing else.

## Alternatives considered
- **Log after the fold** (rev-1 draft). Rejected: it records corrupted state.
- **Raw log only, decoding in consumers.** Rejected: N decoders per chain and inconsistent identities.
- **ClickHouse Kafka engine or ClickPipes as the only consumer.** Rejected: it does not serve state or bots, and ClickPipes is Cloud-only (F §1.3).
- **Keep the tee and add replay to it.** Rejected: it duplicates a broker poorly and has no identity or finality.

## Why
It is the only placement where durability does not preserve errors, and where every consumer shares one identity and one finality model.

## Consequences
- Adapter correctness work (dedupe, finality, identity) is a prerequisite and ships in-process first (migration Stage 1).
- The tee is retired once testing environments read the log or the spool.

## Revisit when
A chain's provider offers a canonical, fork-aware cursor stream we can consume directly as L1 without our own adapter (then only the spool plus a thin adapter remain).
