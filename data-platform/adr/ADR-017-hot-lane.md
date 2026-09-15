# ADR-017: Two lanes — a hot lane for display and trading, a durable lane for history and recovery

**Status:** Accepted, 2026-09-15. Amends ADR-003, ADR-004 §5 and ADR-008.

## Context
Earlier revisions put the durable event log (a managed Kafka-protocol broker) between ingest and every consumer, including the state builder, bots and read models. ADR-004 §5 argued the broker hop was noise next to a measured ingest lag of p50 1.57 s. The latency investigation (`latency-architecture.md`) changed that premise:
- **Our servers are fast.** Our server hops from provider receive to browser socket add under 5 ms in the median (L1).
- **The 1.57 s is mostly measurement.** It is partly an artifact of whole-second `blockTime` and a wrong 400 ms slot constant.
- **The floor is low.** A Frankfurt feed sees a Frankfurt leader's trade ~10–25 ms after execution (L4).
- **A broker hop would stand out.** Producer linger plus consumer fetch, typically 5–20+ ms and variable, would be one of the largest delays on the display path.
- **Competitors set the bar.** Axiom says ten milliseconds is a product difference (E §1.1).

## Decision
1. **Hot lane.** `st-ingest` serves an in-cluster, authenticated, **sequenced and resumable** stream (gRPC) of the canonical `ChainEvent`s and `HeightMarker`s, carrying the same `event_id`, cursor and producer `(epoch, seq)` as the log. `st-state`, bots and own-trade status consume it. Delivery is at-most-once per connection with gap detection by sequence.
2. **Durable lane.** The same events are written to the log asynchronously and batched. `st-sink`, testing tenants, replay, backfill and edge bootstrap use the log. The log remains the source of truth for recovery.
3. **Gap and restart rule.** A hot-lane consumer that detects a sequence gap, reconnects after its ring window, or restarts, fills from the log by cursor (and from the raw spool beyond retention), deduping by `event_id`. Correctness never depends on the hot lane.
4. **Edges.** Regional WebSocket edges receive live frames over a sequenced, resumable relay from home, not through the broker. They bootstrap from the Blob checkpoint mirror and recover from the log.
5. **Cadence by attention.**
   - The focused token room and own orders are sent immediately when idle, with micro-batches of ≤ 20 ms under bursts.
   - Boards are sent as 100 ms sequenced binary deltas.
   - Holders, PnL and candles are pushed on change instead of polled.
6. **Bot lane** (resolves ADR-004 §3's open bot-lane gate): bots consume the hot lane; money truth stays in Postgres intents.

## Alternatives considered
- **Everything through the broker.** Adds variable latency on the most latency-sensitive paths.
- **No log, hot lane only** (today's tee). No durability, replay or recovery.
- **Self-hosted low-latency broker on the display path** (Redpanda, NATS). A stateful system to operate for a benefit the in-cluster stream already gives, and JetStream's durability defaults are unsafe (F §2.3).
- **Redis pub/sub as the hot lane from ingest.** Unbounded client buffers and no sequence or resume contract; kept only for the final fan-out to ws servers.

## Why
Speed and durability are different requirements with different best transports. Splitting them keeps the display path at single-digit milliseconds while every consumer can still recover exactly from the log.

## Consequences
- `st-ingest` gains a stream server with a bounded replay ring (seconds to minutes) and per-consumer flow control; slow consumers are disconnected and fill from the log.
- The `EventLog` trait gains a "tail from cursor" helper for gap fill.
- The Stage 2 bake-off no longer needs a bot-lane latency gate.
- A hot/durable parity check (event counts per complete height) is added to reconciliation.

## Revisit when
- A managed broker demonstrates p99 ≤ 2 ms end to end in-region, making one path sufficient.
- More than ~10 hot-lane consumers per chain make the ingest stream server a bottleneck; then introduce an in-region fan-out relay.
