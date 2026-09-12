# ADR-010: Data retention and tiering

**Status:** Accepted 2026-09-12

## Context
Owner ruling 2026-07-31: facts are never deleted, they go cold. Today: `pulse.trades`/`transfers` 60 d SSD → Blob cold (immutable parts, `prefer_not_to_merge`, 45 Gi SLRU cache); derived tables 30–90 d DELETE; `pulse_evm.trades` has no TTL; nightly Parquet export exists; the cold tier was op-cost dominated ($250–680/mo) before the July fixes; the log will hold 7 d; provider replay is 24 h (Solana).

## Decision
| Data | Retention |
|---|---|
| Per-chain log | 7 d disk (sized per chain); `ctl` 30 d; backfill topic 3 d |
| Facts (trades, transfers, creates, graduations, pools, holders) | hot SSD 60 d (registry `hot_days` per chain) → Blob-backed warm volume (queryable) → Parquet cold + `DROP PARTITION` after > 1 y or delisting; **never deleted** |
| Derived (candles 30 d, rollups 90 d, `holder_book` 2 h) | DELETE; rebuildable from facts |
| Builder checkpoints | rolling, one per builder |
| Redis leaf | rolling; AOF for the ledger and control stream only |
| Postgres | forever (money) |
| Backups | weekly full + daily incremental; 180 incremental; drill quarterly |
| Raw provider frames | not retained (24 h capture file for parser CI only) |

Partition by month; `perform_ttl_move_on_insert=false`; `ttl_only_drop_parts` where partition = TTL unit; zero-copy replication off; per-replica Blob prefixes; no Blob lifecycle policies.

## Alternatives considered
- Delete facts after N days: contradicts the ruling and destroys audits; rejected.
- Keep everything hot: SSD cost and merge budget at 25 chains; rejected.
- Raw-frame lake: 10–30× the bytes for a re-decode capability the provider window covers; deferred with a trigger.
- Longer log retention instead of Parquet: the log is a replay buffer, not an archive; rejected.

## Why
Storage cost is dominated by operations, not bytes; demoting facts out of the merge/Keeper bookkeeping is what scales, and Parquet keeps them queryable.

## Consequences
`pulse_evm` gets TTL + tiering; the cold export becomes a scheduled, verified, per-chain job; the registry carries per-chain windows.

## Revisit when
A product needs interactive history beyond the warm window (then edge/cold read paths via `azureBlobStorage()`/Iceberg), or a decoder bug needs raw re-decode more than quarterly.
