# ADR-003: Durable ingestion boundary

**Status:** Accepted 2026-09-12

## Context
There is no boundary between "decoded" and "consumed": consumers are coupled to the indexer's process lifetime, a ClickHouse stall becomes drops, a second consumer type has nowhere to attach, and a remote region cannot rebuild state without a second provider feed. Making the Solana stream durable *as-is* would record duplicates (no dedupe in `handle_trade`; SDK 31-slot rewinds) and forks (`processed`, no un-apply) permanently (`research/prior-work.md`).

## Decision
The durable boundary is **at the decoder**, after identity minting and the dedupe window, carrying commitment and per-height status markers: the adapter emits canonical `ChainEvent`s + `HeightStatus`/`UndoRange` to `evt.{chain}.v1`; every consumer reads through `SlotGate` in the view it needs (confirmed for storage/notifications/analytics; provisional for state builders and bots). Correctness (Stage 1) precedes durability (Stage 2).

## Alternatives considered
- Emit after the registry (rev 1): records the fold's errors durably; rejected.
- Per-event `Retract` tombstones for Solana: tombstones never reach additive MVs; rejected in favour of the confirmed view.
- Every consumer handles NEW/UNDO/IRREVERSIBLE (the review's proposal): more machinery than needed; three consumers never need to see forks; rejected in favour of `SlotGate` modes.
- No log; consumers re-read ClickHouse: no cursors, no backpressure, no provisional view; rejected.

## Why
Decode once, make it durable once, consume many times — with the finality semantics carried on the stream so the platform, not each consumer, owns fork handling. This is the pattern every serious data platform implements (Firehose cursor + fork steps, Goldsky changelog, Allium confirmed/latest tiers); Solana is where the industry stops writing it down, and Helius is explicit that Geyser sends no rollback notifications.

## Consequences
`st-events` crate (envelope, `event_id`, `event_key`, partitioner, `SlotGate`, `EventLog` trait); adapters split from folds; a shadow phase with parity gates before any consumer depends on the log.

## Revisit when
A chain family appears whose finality cannot be expressed as per-height markers or undo ranges (none known).
