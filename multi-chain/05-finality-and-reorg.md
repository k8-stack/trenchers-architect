# 05 — Finality and reorg handling

Source: audit doc 11 A2/B5, ADR-026 (applies rev-2 ADR-009, accepted 2026-09-14, to Robinhood), failure row
FM-IN-13. **None of this exists in main for either chain**: Solana folds at `processed` and only the
ClickHouse sink is gated on the confirmed slot (PA-02-03; processed-commitment phantoms still reach cards,
WS and bot signals, FM-IN-12); the ft-1 lane walked at head − 8 and ignored `removed:true`.

## 1. Tiers on Robinhood Chain

| Tier | Source | Latency | Rollback source |
|---|---|---|---|
| **T0 soft** | sequencer feed / `newHeads`, `logs` subscription | sub-second (~100 ms blocks) | sequencer misbehaviour or provider node re-sync; surfaced as `removed:true` logs |
| **T1 depth-N** | `eth_getBlockReceipts` at head − N; parent-hash continuity for N descendants | N × ~100 ms (ft-1 N=8 ≈ 0.8 s) | deep sequencer reorder — never observed, never measured |
| **T2 posted** | batch posted to L1, L1 `safe` | ~12–15 min | L1 reorg below `safe` (rare) |
| T3 challenge-final | 6 d 8 h | ~6.3 d | successful fraud proof; irrelevant unless the product holds user funds on-chain |

**Depth N is a latency choice, not a safety bound, and its adequacy is [Unknown]** until parent-hash breaks
and `removed` logs have been logged for several weeks (X2: seven days of `newHeads`, read-only, no prod
impact). ADR-026 refuses "8 by default".

## 2. Who may act on which tier (default until Q7/Q8 are answered)

| Consumer | Solana view | Robinhood view | On rollback |
|---|---|---|---|
| Live price / last trade (latest-wins) | processed | **T0** | the next trade overwrites; no correction frame needed |
| Candles | confirmed view for the sink; live edge from state | **T1** for the sink; live edge T0 | recompute affected bucket(s) from corrected facts; **ClickHouse never gets a provisional row** |
| Counters (buys, volume, holders) | confirmed (additive) | **T1** | `Undo` marker reverses the additive fold; or provisional display with a `corrected` frame (product choice, Q8) |
| ATH | confirmed | T1 | recompute; ATH is monotone, so a false high needs an explicit `Undo` path |
| Cohorts / boards | complete heights only | complete heights only | rebuild at the next complete height |
| Bot triggers (buy) | provisional allowed? (open) | **T0 only if the product accepts the risk; default: not on EVM** (Q2, Q7) | fills reconcile to receipts, not to the trigger event |
| Bot PnL / accounting | final, or confirmed + receipt | **T2 posted** for "final"; receipt `status` for fills | corrections via the Postgres ledger |
| Notifications | confirmed | T1 | suppress then send |

Display latency at T1 is depth-N × block time (about 1 s at N=10). If Q7/Q8 choose provisional display with
corrections, ADR-032 gains a `corrected` frame kind and the counters tier changes.

## 3. The marker contract (rev-2 ADR-009, confirmed)

The adapter owns finality and emits `HeightMarker {Confirmed | Final | Dead | Undo | CoverageGap}` per
height on the control lane. A shared `FinalityGate` library turns the provisional stream into per-consumer
views:

- state builder and (if allowed) bots take **provisional**, applying by field class: latest-wins immediately;
  additive and monotone at confirmed; structural provisionally with eviction on `Dead`/`Undo`;
- sink, notifications and PnL take **confirmed**;
- accounting takes **final**.

`Confirmed` markers carry `events_per_partition[]` and an `event_id_xor` for the height so completeness is a
by-product and standby state equals the leader (ADR-014 §3). Name clash to resolve: main's `SlotGate`
(`crates/st-indexer/src/slot_gate.rs`) is a **deploy-handover writer gate**, not a finality gate (PA-11-15).

## 4. EVM-specific rules

1. **Honour `removed:true` logs** — a free signal ft-1 ignored (`indexer.rs:1129-1133`). They produce `Undo`.
2. **Keep `block_hash` and `parent_hash`**; a discontinuity produces `Dead` for the orphaned height.
3. **Identity is `event_id` with within-tx position**, so re-inclusion keeps the id and the canonical trade
   is never lost (replaces ft-1's `(block_number, log_index)` insert-once; PA-11-05).
4. **Sequencer down is a stall, not a reorg**: the freshness alert is chain-head-relative and pages.
5. Deep corrections (a reorg deeper than N) trigger the range-rewrite runbook: replay the height range from
   the provider (block-addressed; Robinhood's provider is already a complete replay source, so a raw spool
   buys the EVM lane less — ADR-031), rewrite facts with deterministic versions, `is_deleted` rows with their
   old sort key, rebuild affected rollup partitions, re-emit corrections to state. Tested in the lab cluster.
6. ERC-20 balance semantics must be declared per chain/venue (native value, rebasing, fee-on-transfer,
   non-standard) with a budgeted `balanceOf` reconciliation (rev-2 onboarding step 3b).

## 5. Solana counterpart (same contract, separate change)

Gate processed-commitment events from live consumers (FM-IN-12, F-003: a trade that never finalised can open
a paper, and in principle live, position). Tracked with the multi-chain finality work under the same marker
contract; the confirmed-slot gate for ClickHouse already exists. Solana's finalized recount (J7) is
miscalibrated, so the Solana fork-out rate is **unmeasured** (memory `multi-chain-data-platform-architecture`).

## 6. Acceptance (ADR-026)

- X2 histogram collected; N chosen with a stated tolerance.
- Recorded-height replay containing a reorg leaves **no orphan row** in `pulse_evm`; recomputed candles equal the corrected facts.
- `removed:true` handled in replay; an `Undo` reverses an additive counter exactly.
- Chain-head-relative freshness alert fires in a synthetic sequencer-stall test.
- **No Robinhood data is user-visible before this passes** (R-36 gate).

Revisit when Q7/Q8 are answered, when Robinhood publishes block time / sequencer ordering guarantees / a
finality API, or when a reorg deeper than N is observed.
