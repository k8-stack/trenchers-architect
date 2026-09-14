# ADR-014: Event identity, completeness, and consumer checkpoints

**Status:** Accepted, rev 2 (2026-09-14), amended after independent review (C1–C3, C9, C11).

## Context
Today's dedupe mechanisms are inconsistent and partly wrong:
- content-hash ClickHouse dedup tokens (1 h window);
- an EVM in-RAM insert-once key `(block_number, log_index)` without `tx_hash`;
- no Solana registry dedupe;
- Solana `event_index` is an ordinal over a transaction's trade events with per-venue offsets and no instruction path (B §Q5).

Broker offsets differ across brokers, across geo-failover (Event Hubs: "some data might have duplicate processing"; F §4), and between the log and the raw spool. Several event kinds come from **account updates**, not transactions: holder balances from stream B, pool state, and the Pyth oracle (B §1.3, §1.5). The log is partitioned by token, so no single partition holds the total order a height-based batch or a deterministic cross-token digest needs (review C1–C2).

## Decision
1. **Identity**
   - **Transaction-derived events:** `event_id = H(chain, tx signature | tx hash, ix_path | log position within the tx receipt, ordinal, kind)`. It is height-independent on every chain.
     - `ordinal` separates several same-kind events emitted by one instruction.
     - EVM block-scoped `log_index` is never part of identity; a re-included transaction keeps its id and consumers update height and `block_hash` (latest confirmed placement wins).
   - **Account-derived events:** `event_id = H(chain, pubkey, slot | block, write_version | tx_index, kind)`.
   - **Enrichment is data, not lookup.** Oracle price, token decimals and metadata are **logged events**. `Trade` carries `price_quote`/`price_usd` computed by the adapter from those events, so replay and re-decode are deterministic.
2. **`ChainCursor`:**
   - SVM: `(slot, tx_index, ix_path, ordinal)`;
   - EVM: `(block_number, tx_index, log_position, ordinal)`.
   - Totally ordered per chain. Every consumer checkpoints it.
3. **Completeness.** `HeightMarker{Confirmed}` carries `events_per_partition[]` and `event_id_xor` for that height.
   - **Per-token folds** apply on arrival (per-partition order suffices for one token).
   - **Cross-token outputs** (boards, cohorts, bundles, state digests) and **sink batches** advance only across *complete* heights.
   - This makes standby state equivalent to the leader, makes batch contents deterministic for a dedup token, and makes reconciliation a by-product.
4. **Checkpoints are pending/committed, never "same batch".** ClickHouse has no multi-table atomic insert, so the sink:
   - writes a `sink_batches` ledger row (chain, height range, per-kind counts, `event_id_xor`, state `pending`);
   - inserts data with the range token;
   - marks the ledger row `committed`.
   - On restart, a pending batch is re-driven with identical contents.
   - `st-state` checkpoints to its store; bots to Postgres.
5. **Seek** by cursor: broker timestamp index, then scan to cursor; else raw spool.
6. **Fencing:**
   - producer `(epoch, seq)` with epochs minted by Postgres at lease acquisition (ADR-002);
   - consumers discard lower-epoch events **only for cursors after the handover cursor, per partition**, so legitimate pre-handover events still in flight are applied.
7. **History copied before the log existed** gets `legacy_event_id`. A **no-replay boundary cursor** per chain marks below which re-sinking from the spool is forbidden.

## Alternatives considered
- **Broker offsets as checkpoints.** Not portable across broker swap, failover or spool replay.
- **Content hashes.** Change when enrichment changes.
- **A single partition per chain for total order.** Simple, but it caps a chain at one partition's throughput (Event Hubs Premium ~1–2 MB/s; F §2.4) and blocks salting for hot tokens.
- **Waiting for complete heights in every consumer.** Couples per-token latency to the slowest partition.

## Why
Identity must survive every replay path we rely on and every broker we might switch to, and correctness across partitions must be provable, not assumed.

## Consequences
- The adapter maintains per-height, per-partition counters.
- `sink_batches` becomes the reconciliation source.
- Enrichment services (oracle, decimals, metadata) emit events.
- A seek-by-cursor implementation is part of the `EventLog` trait.

## Revisit when
A chain lacks stable transaction or account-write identity (none in scope).
