# Storage architecture

*Every durable thing the platform holds, who owns it, how long, where, and how it is rebuilt. ClickHouse specifics are in `clickhouse-architecture.md`; this document is the map across all stores.*

---

## 1. Inventory of durable state (target)

| Class | Store | Owner (single writer) | Retention | Rebuildable from | Backed up? |
|---|---|---|---|---|---|
| Canonical chain events (L1) | per-chain log (`evt.{chain}.v1`) | chain adapter | 7 d | provider replay (24 h Solana; any EVM archive) + backfill job | no — it is the replay source, not the archive |
| Control facts (watermarks, gaps, epochs) | `ctl.{chain}.v1` | adapter | 30 d | — | no |
| Historical facts (trades, transfers, creates, graduations, pools, holders) | ClickHouse family DB, hot → warm → Parquet cold | `ch-sink-{chain}` | forever (cold) | log (7 d) + backfill; beyond that: the chain | non-derivable tables + incremental facts |
| Derived rollups (candles, trade rollups, trader PnL, mint daily) | ClickHouse (AggregatingMergeTree via MVs) | MVs on sink inserts | 30–90 d | facts | no |
| Derived state (cards, boards, rooms, windows, holder books) | state builder RAM + redb checkpoint on PVC | `st-state-{chain}` | rolling | checkpoint + log replay (≤ 1 min) | no |
| Current scalars (price, mc, liq, phase per token) | Redis hash `state:{chain}:{token}` | state builder | rolling | builder | no |
| Real-time frames | Redis pub/sub + relay rings (≤ 15 s) | builder | none by contract | next tick / snapshot | no |
| Money, users, bots, intents, notifications, award log | Postgres (Supabase) | st-api / st-botd | forever | — | Supabase PITR |
| Token images | Azure Blob `token-images` (`img.trenchers.ai`) | image mirror | forever | re-fetch from source | Blob redundancy |
| Backups | Azure Blob `ch-backups` | clickhouse-backup | 180 incremental / 7.5 d full | — | it is the backup |
| Cold exports | Azure Blob Parquet | nightly export job | forever | ClickHouse (until DROP) | Blob redundancy |
| Config / registry | git (`chains.toml`, k8s manifests, secrets encrypted) | repo | forever | — | git |

Absent from the table, on purpose: `registry:snapshot` (deleted in R7 of `redis-role-and-migration.md`), the raw-byte tee (replaced by log mirrors), raw provider frames (not retained; the 24 h capture for parser CI is a file in `st-bench`, not a store).

## 2. Data lifecycle

```
provider frame ──► adapter ──► ChainEvent (PROVISIONAL)
     │                             ├──► state builder (RAM, provisional; checkpoint 60 s)
     │                             ├──► bots → order_intents (Postgres, forever)
     │                             └──► log (7 d disk)
     │  height CONFIRMED marker ─────────► sink → ClickHouse hot (SSD, 60 d) → MVs (30–90 d, DELETE)
     │                                                │
     │                                                ├──► TTL TO VOLUME → Blob warm (cache disk; queryable; op-cost)
     │                                                └──► nightly Parquet export → Blob cold → DROP PARTITION (out of Keeper)
     └── (provider replay window: 24 h Solana, fork-true 20 min) ── beyond: backfill job → evt.{chain}.backfill.v1 (FINAL) → sink
```

Two properties this enforces:

1. **A fact is durable before it is queryable, and queryable before it is served as history.** The log ack precedes the sink; the sink ack precedes the cursor commit; the MV folds on the same insert. There is no path where ClickHouse holds a row the log never held (except backfill, which is `FINAL` and idempotent by the R12 probe).
2. **Derived data is deleted; facts are demoted.** Candles and rollups have `DELETE` TTLs because they are rebuildable in minutes from the fact table; the fact tables move to cheaper media and are never deleted (owner ruling 2026-07-31). Parquet + `DROP PARTITION` is a *demotion*, not a deletion — the data remains queryable through `azureBlobStorage()`/Iceberg table functions.

## 3. Hot / warm / cold, decided by access pattern

| Tier | Holds | Access pattern | Why this medium |
|---|---|---|---|
| **Hot** (local Premium SSD) | last 60 d of facts, all derived tables, dimension tables (`token_card`, `tokens`, `holders`) | terminal reads (candles, tape, holders, top traders) — 93 % of read bytes are mint-keyed scans of `pulse.trades` today; sink inserts and merges | merges are the request generator; they must happen on fast block storage (`perform_ttl_move_on_insert=false`) |
| **Warm** (Blob-backed volume + local cache) | 60 d – ~1 y of facts | history charts beyond 60 d, wallet histories, cohort backfills | bytes are cheap, operations are not; the 45 Gi SLRU cache keeps ~85 % of the cold set resident at ~$0.22/day after the July fix, versus $250–680/mo op-dominated before |
| **Cold** (Parquet on Blob) | > 1 y, or delisted chains | audits, re-derivations, ML/analytics, DR | removes parts from Keeper and from merge/TTL bookkeeping; the cheapest per retained byte; Parquet is the lingua franca (Dune: Parquet + Delta; SQD: Parquet chunks; Firehose: dbin bundles in object storage) |

The registry carries per-chain `retention = { hot_days, derived_days }` so a class-C chain can run shorter hot windows than Solana.

## 4. Object storage as a raw lake — deliberately not now

The conceptual diagram in the brief has a "Raw Storage / Object Storage" branch off the durable stream. This platform does **not** retain raw provider frames, for measured reasons:

- Solana's raw stream is 504 GB/day uncompressed (~150 GB/day wire); the canonical event stream it produces is ~0.2 MB/s (~17 GB/day). Retaining raw frames costs 10–30× the facts for a re-decode capability that the 24 h provider replay already covers for the common case (a decoder bug caught the same day).
- CryptoHouse's Solana *transactions* table is 79 TiB compressed; Coinhall's entire 23-chain, 4-year trading platform is 325 GB. The difference is exactly "raw vs facts". We are a trading terminal, not a data warehouse.
- The Parquet cold tier of **facts** (which exists: `cold_export.rs`, nightly, ledgered in `pulse.exports`) is the lake we do keep.

Trigger to revisit: a decoder bug that requires re-decoding more than 24 h of raw frames more than once a quarter. The mechanism then is the adapter's byte ring writing a bounded raw spool (7 d) to Blob per chain, consumed only by the backfill job.

## 5. Per-chain storage partitions

| What | How it is partitioned by chain |
|---|---|
| Log | one stream per chain (`evt.{chain}.v1`), retention per registry |
| ClickHouse | family database + `chain` first in every sort key; **never** in `PARTITION BY`; placement per `ch_cluster` |
| Warm/cold Blob | per-cluster prefixes via macros (`{replica}`), per-chain Parquet paths `cold/{chain}/{table}/{yyyymm}/` |
| Builder checkpoint | one PVC per builder process (= per chain) |
| Redis | chain-namespaced keys/channels (`channel_for`) |
| Postgres | `chain` column with `DEFAULT 'solana'`; unique keys include `chain`; one global database (money is single-writer) |
| Images | keyed by `(chain, address)` (`0x` lowercase for EVM; base58 for Solana) in one container |

## 6. Recovery matrix

| Lost | Recover from | Time | Data loss |
|---|---|---|---|
| Builder checkpoint (PVC) | log from earliest offset (7 d) + backfill topic beyond | minutes–hours depending on cards | none |
| Log (all replicas — a region-level disaster) | provider replay (Solana 24 h; EVM archive) via the backfill job → sink and builders | hours | events older than the provider window that never reached ClickHouse (there are none in steady state: the sink lags seconds) |
| ClickHouse hot disk | backup restore (DDL + non-derivable + incremental facts) + sink replay from cursor for the gap | RTO measured by drill (target < 4 h) | none if backups are current; derived tables rebuilt from facts |
| ClickHouse warm/cold Blob | Blob redundancy (ZRS/GRS) | — | none |
| Redis (home) | AOF for streams/ledger; everything else rebuilt (scalar state from builder in seconds) | seconds–minutes | ≤ 1 s of `botcmd`/ledger writes (AOF everysec) |
| Postgres | Supabase PITR | provider SLA | ≤ PITR granularity |
| Parquet cold | Blob redundancy; or re-export from ClickHouse if not yet dropped | — | none |
| Whole home region | (out of scope until the second region exists) other chains' homes unaffected; the region's chains are STALE | — | see `reliability-and-failure-model.md` §5 |

## 7. Backups: what and why

Most tables are re-derivable from the chain; the backup targets are the ones whose re-derivation exceeds any sane RTO or is impossible:

- **Always**: DDL; `pulse.creates`, `graduations`, `cohorts`, `coverage`, `exports`, `token_card`, `pulse_evm.tokens`, `quote_assets`, `image_mirror`, `watermark`, `ingest_breaks` (audit trail).
- **Incremental**: `trades`, `transfers` (re-indexing 60 d from the chain is possible but slow; from Parquet cold it is fast).
- **Never**: candles, rollups, `holder_book` (2 h), `trades_unpriced`.
- Weekly full + daily incremental (`base_backup`), to `ch-backups`, retention 180 incremental; **a restore drill into a scratch instance quarterly, with the result recorded** — the drill log is empty today and that is the P0.

## 8. Testing environments and storage

ft tenants currently each own a 64 Gi Solana ClickHouse (or borrow ft-1's) and ft-1 owns a second one for EVM. After the log exists, a tenant consumes a **mirror of the home log** (one JetStream mirror per cluster, in-cluster fan-out) and runs its own sink into its own small ClickHouse with a short hot window (7 d), or borrows a shared testing cluster read-only as today. The per-tenant `registry:snapshot` seeding from staging's Redis disappears: a tenant's builder replays the mirror from `now − 24 h` and has a board in minutes.
