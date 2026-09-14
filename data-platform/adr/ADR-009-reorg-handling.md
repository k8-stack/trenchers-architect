# ADR-009: Reorg and finality handling

**Status:** Accepted, rev 2 (2026-09-14).

## Context
- **Solana:**
  - Folds at `processed` with no un-apply.
  - `pulse.trades` has no `ver`/`is_deleted`.
  - Phantom rows are measured (11,879 in 7 d via `recount`) but never retracted.
  - The LaserStream SDK replays 31 slots on clean reconnects, with no boot band armed.
  - `SlotGate` exists only in documents (B §5).
- **Robinhood EVM:**
  - The only defence is walking 8 blocks behind head.
  - `block_hash` is dropped, `removed:true` logs are ignored, and `build_tombstone` has no caller.
  - Socket-seen trades from orphaned blocks persist in `trades`, the candle MVs and pushed frames.
  - The insert-once key `(block_number, log_index)` lacks `tx_hash` (A §7–8).
- **ClickHouse:** block dedup covers only 10 k blocks or 1 h; lightweight UPDATE is Beta and skips projections (F §1.3–1.5).
- **Upcoming chain changes:**
  - Solana Alpenglow is scheduled for 2026-09-28: ~150 ms finality, no vote transactions.
  - Solana slots are moving to 200 ms.
  - Base Flashblocks carry a documented <0.001 % reorg probability (E §2.12, §0.3).
- **Industry patterns:** reorgs as an append-only correction stream with a sequence or cursor (Firehose NEW/UNDO/FINAL, ChainStorage +/-, Goldsky DELETE markers); commitment exposed as a tier (E §3.2–3.3).

## Decision
1. **The adapter owns finality.** The per-VM-family tracker emits `HeightMarker{Confirmed|Final|Dead|Undo|CoverageGap}` on `ctl.{chain}`:
   - **SVM** consumes slot status (and Alpenglow finalization when active);
   - **EVM** tracks parent-hash continuity per block, with depth from the registry, and for L2s the L1 posting status;
   - **EVM `removed:true`** logs are honoured.
2. **FinalityGate** (a shared library) turns the provisional stream into per-consumer views:
   - `st-state` and bots take **provisional**, applying by field class: latest-wins immediately; additive and monotone at confirmed; structural provisionally with eviction on `Dead`/`Undo`;
   - `st-sink`, notifications and PnL take **confirmed**;
   - accounting takes **final**.
3. **ClickHouse never receives provisional rows.** The EVM socket head-start moves out of ClickHouse into state and the bus. Below-depth corrections therefore never touch MVs.
4. **Deep corrections** (a confirmed Solana rollback, or an EVM reorg deeper than the configured depth) trigger a **range-rewrite runbook**:
   - replay the affected height range from the raw spool;
   - rewrite facts with deterministic versions (ReplacingMergeTree; corrected rows supersede by version; retracted or re-placed events get `is_deleted` rows **with their old sort key**, taken from the `sink_batches` placement record);
   - partitions older than the hot window are corrected through a staging table + `REPLACE PARTITION` (warm parts do not merge);
   - rebuild the affected rollup partitions from the corrected facts;
   - re-emit corrections to state.
   Both the alert and the runbook are tested in the testing cluster.
5. **Open product decision (owner: product/platform lead):** whether additive counters (buys, volume) are displayed provisionally with correction frames (proposed default, the Codex model) or only at confirmed. Helius describes Solana confirmed as "a few seconds"; Allium lists 1 slot (E §2.4, §2.9).
6. **Frames carry commitment.** Clients may show provisional values with a visual state and receive `corrected` frames. Candles recompute on correction (Codex's documented behaviour).
7. **Depth values are registry configuration and are measured.** A reorg-depth histogram per chain is exported, and depth is raised if p99.99 approaches it.

## Alternatives considered
- **Tombstones plus FINAL everywhere** (rev 1 for EVM). Rejected: MVs cannot unfold tombstones, and `FINAL` blocks parallel replicas and costs read CPU.
- **Wait for finality before any processing.** Rejected: unacceptable latency for a trading UI.
- **Lightweight DELETE/UPDATE on reorg.** Rejected: frequent small mutations and projection loss.
- **Ignore reorgs on L2s.** Rejected: Robinhood is "not even Stage 0" with a whitelisted-validator BoLD (E §2.13); soft finality depends on the sequencer.

## Why
It confines chain-specific finality to one component per VM family, gives every consumer an explicit correctness level, and keeps ClickHouse free of retraction mechanics in the common case.

## Consequences
- Counters and ATH values appear ~0.4–1 s later than prices (Solana confirmed; EVM depth).
- The candle live edge comes from `st-state`, not ClickHouse.
- A reorg metric is required per chain.

## Revisit when
- Alpenglow makes Solana confirmed ≈ final at ~150 ms: collapse tiers for Solana.
- A chain's confirmation depth makes confirmed latency user-visible above ~5 s: add a provisional ClickHouse table for that chain only, with explicit retraction.
