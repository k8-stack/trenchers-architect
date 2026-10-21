# pulse.transfers code map at 98d9c5dac (prod st-indexerd + st-botd image)

Read-only `git show` / `git grep` on `/home/anand/TrenchersAI/solana-terminal` at 98d9c5dac, 2026-10-21 (Explore agent). All sites are in crate `st-indexer`. No other service reads the table by SQL.

## DDL
- Created by `migrations/clickhouse/0004_transfers_snapshots_links.sql:101` (boot DDL). `venue` 0008, `source` 0117 (boot; INSERT names `source`), `ttl_only_drop_parts` 0018, hot_cold 0006 (manual).
- 0040 says `+60 DAY TO VOLUME 'cold'` but prod DDL is `+30 DAY` (MEASURED, 47-ch-features-prod.txt). 0040 is not applied to this table.
- Boot ALTER `non_replicated_deduplication_window = CH_TRADES_DEDUP_WINDOW (1000)` (`persistence/clickhouse.rs:9348`, `:9385`).
- No projection, no skip index, no materialized view on it (`clickhouse.rs:3539`, `:40722`).
- Tests pin ORDER BY, PARTITION BY, TTL text, column names (`clickhouse.rs:35941-36000`). `pulse.schema_fingerprint` hashes create_table_query (a manual change only forces a DDL pass).

## Writers (one writer task; all producers share `transfers::derive_transfers`, so the key is stable; duplicates rely on ReplacingMergeTree)
| Producer | source | Status |
|---|---|---|
| live stream A (`transfers_live.rs:605`) | stream_a | live |
| stream T | stream_t | live |
| gap heal | gap_heal | stopped 09-25 |
| trade backfill genesis | genesis | per mint |
| hot launch-era walk | hot_walk | live |
| scoped hole backfill | backfill | armed 2026-08-25 16:00 to 09-27 17:00 |

| | Recent lane (today/yesterday) | Old-partition lane (>= 2 UTC days) |
|---|---|---|
| Route | `clickhouse.rs:24456`, `is_old_partition_ms :1689` | `OldPartitionLane`, `insert_old_batch :3486`, one INSERT per day partition |
| Batch | 5000 rows or 5 s (`CH_SMALL_TABLE_*`) | 25,000 rows or 300 s / 7200 s |
| Dedup token | content sha (`ch_wal.rs:1227`) | `xb2:<sha>` (`:9194`) |
| async_insert | no | no |
| Pre-existence probe | WAL replay only | yes, `toYYYYMMDD(block_time)=day AND mint IN AND slot IN` (`:2099`) |
| Parts guard | no | `system.parts` per day partition, shed past 1500 (`:1835`) |
| Measured dups | | 2.24 physical rows per key on cold 20260827 (code comment, 10-05) |

Live stamps exact block_time so live and walk copies land in the same day partition (`transfers_live.rs` doc).

## Readers
| # | Site | Shape | SQL gist | Freq |
|---|---|---|---|---|
| R1 | `terminal/holder_flows.rs:229` | terminal_holder_flows | `mint=? AND (to IN page OR from IN page) LIMIT 1 BY signature,event_index`, ARRAY JOIN legs, GROUP BY, LIMIT 257 BY | 20 s cache per mint, user-facing (`/terminal/{mint}/holders`, `/top-traders`) |
| R2 | `holder_flows.rs:337` | terminal_holder_fanout | `mint=? AND kind='transfer' AND from IN senders AND slot ranges` GROUP BY sender, intDiv(slot,300) | after R1 |
| R3 | `cohort_backfill.rs:1348` | cohort_backfill | `mint=? AND kind AND slot range AND block_time [lo, hi]` | sweep ~30 s |
| R4 | `cohort_rederive.rs:1115` | cohort_rederive | `mint=? AND kind AND slot range AND block_time >= day - 1 day` (no upper time bound) | one-time job, ~5,400/creation day |
| R5 | `cohort_rederive.rs:898` | cohort_rederive | `DISTINCT mint ... mint IN (day list) AND slot range AND block_time >= day-1d` | once per creation day |
| R6 | `transfers_backfill.rs:715` | transfers_backfill | `mint IN ? AND slot range` | receipt fallback only |
| R7 | `consistency_jobs.rs:1529` | consistency_jobs | `block_time >= now()-12h AND slot IN (skipped)` | every 5 min |
| R8 | `history_integrity.rs:283` | consistency_jobs | `toYYYYMMDD(block_time)=day AND mint >= 'A' AND mint < 'AM'` count + uniqExact | daily per settled day, up to 400 days |
| R9 | `history_integrity.rs:157` | | `system.parts` per partition | daily |
| R10 | `cold_export.rs:293` | cold_export | per-day `toDate(block_time)=?` export | dormant (no bucket env) |

Also: `old_row_exists_sql` (`clickhouse.rs:2999`) has no mint and no time filter (wide scan, rare).

## Day-partition dependencies (must be handled by a month layout)
Old-lane routing and per-day batches (`clickhouse.rs:1233-1301`, `:1689`); parts guard by YYYYMMDD (`:1835`); pre-existence probe (`:2099`); WAL replay filter (`ch_wal.rs:3176`, `:3233`); shed ledger partition = day (`shed_redrive.rs`); J9 parses partition ids as days (`history_integrity.rs:157`, `:542`); ops repair script `scripts/data-integrity-dedup-repair.sh` (MOVE PARTITION '<YYYYMMDD>', OPTIMIZE PARTITION); `transfers-backfill-arm.sh`; ops rollup regex `pulse\.(trades|transfers)\.\d{8}` (`k8s/frankfurt/data/clickhouse-workload-rollup.yaml:505`).

## Type dependencies (what a binary / FixedString key would break)
RowBinary String writer (`TransferRow :18359`); base58 IN-lists inlined in R1/R2/R5 and probes; `bs58::decode` on read in cohort paths; WAL replay `decode_string` fails on FixedString (`st-chlog/src/rowbinary.rs:292`); `mint >= 'A'` sample in R8; empty-string sentinels for mint_to / burn. So a type change needs ALIAS text columns or a writer + reader change.
