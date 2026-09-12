# ADR-009: Reorg and finality handling

**Status:** Accepted 2026-09-12

## Context
Solana: `processed` commitment, no un-apply, forked rows permanent in `pulse.trades` (no `ver`/`is_deleted`), fork rate unmeasured (J7 miscalibrated). EVM: `safe_depth=8` walk lag, `removed` skipped on arrival (tri-state: absent ≠ false), block hash parsed but never compared, `build_tombstone` never called, candle MVs cannot unfold. Providers: Helius "Geyser does not send explicit rollback notifications"; fork-true replay ~20 min, finalized-only beyond; Alchemy `newHeads` gives duplicate heights, no undo. Robinhood Chain finality is undocumented; generic Orbit semantics apply.

## Decision
- **Per-chain finality mapping is registry config**: provisional / confirmed (depth) / final labels and the reversible tail bound.
- **SVM**: slot-status subscription → per-height `CONFIRMED`/`DEAD`/`FINAL` markers on the stream; not-ancestor detection via the parent chain; `UNKNOWN` resolved against finalized replay; identity without height (`signature`, `ix_path`, `sub`) so re-landings are the same fact.
- **EVM**: parent-hash tracker on every header; `UndoRange(from, to)` on mismatch, then canonical re-emission from the walk; `safe`/`finalized` polled and recorded; identity `(tx_hash, log_index, sub)`; the walk remains truth.
- **Consumers choose a `SlotGate` view**: ClickHouse, notifications, analytics, wallet writer take the **confirmed** view (no forked Solana row ever lands; no tombstones/MV repair); state builder and bots take the **provisional** view with a precise undo (field-class apply: latest-wins restore, additive discard, structural evict; clients see `corrected`).
- **Deep reorgs** (confirmed-slot rollback, EVM reorg beyond depth): `UndoRange` on `ctl` + page + `CorrectionRange` runbook (tombstone facts, rebuild MV buckets, replay the range). Not automated until it has happened once.
- **Measure the fork rate** daily from the markers (Stage 1) before sizing provisional-card flicker.

## Alternatives considered
- Read everything at `confirmed`: +0.4–0.8 s on discovery and bot triggers; rejected for those two consumers only (exactly what `SlotGate` modes express).
- `Retract` per event with tombstones on Solana: tombstones never reach additive MVs; rejected.
- Trust `newHeads`/`removed` from the provider as the undo signal: insufficient by the providers' own docs; the adapter synthesises undo from parent hash.

## Why
Fork semantics are handled once, where they arise, and every consumer states what it can tolerate; this is Firehose's cursor+step model and Allium's confirmed-vs-latest tiering, adapted to Solana where nobody documents it.

## Consequences
Solana adapter gains slot tracking and a dedupe window; EVM adapter gains a head tracker and retraction; `pulse_evm` keeps `ver`+`is_deleted`; `pulse` needs neither.

## Revisit when
Alpenglow changes the marker mapping (re-verify against the SDK before activation); Robinhood publishes finality semantics; a chain family cannot express finality as heights.
