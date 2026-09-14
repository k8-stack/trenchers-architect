# ADR-010: Data retention and tiering

**Status:** Accepted, rev 2 (2026-09-14).

## Context
- **Prod `pulse.trades`:** grows ~3.1 GiB/day compressed. It holds 40 days on local SSD (92.5 GiB) plus 138 GiB in Azure Blob with 1,365 parts. System logs use ~10 GiB (D §6.3).
- **ft-1 Solana ClickHouse:** at 70 % disk with a 30-day TTL that needs ~73 GiB on a 64 Gi PVC, so it fills around 2026-09-20. System logs use ~18 GiB (D §5).
- **EVM `pulse_evm.trades`:** no TTL.
- **Provider replay:** LaserStream ~24 h (E §2.9).
- **Blob pricing:** Hot LRS $0.018–0.0196/GB-month in Germany West Central. Operation charges dominated the July cold-tier cost (memory: ch-cold-storage-cost).

## Decision
| Data | Hot | Warm | Cold | Delete |
|---|---|---|---|---|
| Raw spool (per chain) | Blob Hot 7 d | Blob Cool to 30 d | optional Archive for the elephant chain on request | after 30 d (default) |
| Canonical log | broker 7 d (Standard maximum; Premium's 1 TB/PU included storage holds ~44–64 d at the S1 rate, depending on the event-rate estimate; `scaling-and-capacity-model.md` §4) | — | — | 7 d |
| ClickHouse facts (confirmed) | SSD 30 d per chain family | Blob-backed volume to 180 d (cache disk, zero-copy off) | monthly Parquet export to Blob Cool, then `DROP PARTITION` | per chain class: A keeps Parquet indefinitely; B/C keep 1 year unless product needs more |
| ClickHouse rollups (candles ≥ 1 m, daily) | SSD indefinitely (small) | — | — | never |
| ClickHouse `candles_1s` and similar fine-grain | SSD 30 d | — | — | 30 d |
| ClickHouse system logs | 3–7 d TTL on every cluster | — | — | 7 d |
| State checkpoints | PVC latest + Blob last 48 h (hourly) | — | — | 48 h |
| Backups | Blob (separate storage account from the cold tier): weekly full × 4, daily incremental × 14, hourly incremental on hot fact tables × 48 h, monthly full × 3 (a full is ~300 GiB today: local ~139 GiB + warm tier, so daily fulls would keep ~2 TiB) | — | — | as listed |
| Postgres | managed PITR | — | — | provider policy |

- Partitions are monthly (`toYYYYMM`), except where a daily partition is required for TTL moves on the elephant chain's hot table. Partition count stays within 100–1,000 per table (F §1.7).
- Retention values live in the registry per chain class.

## Alternatives considered
- **Keep everything on SSD:** linear SSD cost.
- **Zero-copy object-storage replication:** vendor "not recommended for production".
- **Iceberg/Delta lake for cold data:** no consumer yet.
- **Raw spool retained forever:** cost without a use case; re-decode needs are days, not years.

## Why
Replay and correction windows need days; analytics needs months of hot history; long history is cheap as Parquet and rarely queried.

## Consequences
- The system-log TTL fix is a Stage 0 item on every ClickHouse.
- Cold Parquet readers use ClickHouse `s3`/`azureBlobStorage` table functions for ad-hoc history.
- Backups need a separate storage account and a drill.

## Revisit when
- Product requires multi-year tick-level history online.
- Blob operation costs exceed storage costs for two consecutive months.
