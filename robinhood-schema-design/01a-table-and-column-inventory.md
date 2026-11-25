# Appendix to the Solana audit: every table and every column

Generated from production `system.tables`, `system.parts`, `system.columns`, `system.part_log` and `system.query_log` on 2026-11-23 (server 24.8.14.39). Raw files and the script are in `evidence/phase1/`.

- Sizes are active parts on disk. Ratio is uncompressed bytes divided by compressed bytes.
- Inserts and reads are per-day averages over the 6 full days the logs hold: 2026-11-17 to 2026-11-22.
- Reads count a query once for each table it touches.
- "default" codec means the server default, which is LZ4 on this server.
- Views and materialized views have no columns of their own. They are listed in `01-solana-database-audit.md` section 5.

## Database `pulse`

### `pulse.trades`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(block_time)` |
| ORDER BY | `slot, signature, event_index` |
| PRIMARY KEY | `slot, signature, event_index` |
| Index granularity | 8192 |
| TTL | `toDateTime(block_time) + toIntervalDay(60) TO VOLUME 'cold'` |
| Storage policy | hot_cold |
| Rows | 2,931,833,464 |
| Size on disk | 522.31 GiB (ratio 2.0) |
| Parts / partitions | 1,828 / 550 (869 parts under 1,000 rows) |
| Disks | blob,default |
| Inserts per day | 25,472,562 rows in 17,362 new parts (1,467 rows per part) |
| Reads per day | 59,964 queries, 12,566.5 GB read, 2,558,773 rows read per query, 1125.8 rows returned per query, p95 3,312 ms |
| Skip index | `idx_mint` bloom_filter(0.01) on `mint`, granularity 4, 108.49 MiB |
| Skip index | `idx_trader` bloom_filter(0.01) on `trader`, granularity 4, 1006.49 MiB |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 325.65 MiB | 0.1% | 68.6 | partition |
| 2 | `slot` | `UInt64` | default | 461.22 MiB | 0.1% | 48.5 | sort, primary |
| 3 | `signature` | `String` | default | 238.63 GiB | 45.8% | 1.0 | sort, primary |
| 4 | `event_index` | `Int32` | default | 3.01 GiB | 0.6% | 3.5 | sort, primary |
| 5 | `mint` | `String` | default | 21.63 GiB | 4.2% | 5.7 |  |
| 6 | `trader` | `String` | default | 93.05 GiB | 17.9% | 1.3 |  |
| 7 | `creator` | `String` | default | 4.78 GiB | 0.9% | 6.2 |  |
| 8 | `side` | `LowCardinality(String)` | default | 1.34 GiB | 0.3% | 2.0 |  |
| 9 | `ix_name` | `LowCardinality(String)` | default | 1.90 GiB | 0.4% | 1.4 |  |
| 10 | `sol_amount_lamports` | `UInt64` | default | 15.94 GiB | 3.1% | 1.4 |  |
| 11 | `token_amount_raw` | `UInt64` | default | 19.67 GiB | 3.8% | 1.1 |  |
| 12 | `token_decimals` | `UInt8` | default | 398.80 MiB | 0.1% | 5.6 |  |
| 13 | `token_decimals_known` | `UInt8` | default | 176.82 MiB | 0.0% | 7.3 |  |
| 14 | `token_decimals_authority` | `UInt8` | default | 522.18 MiB | 0.1% | 2.5 |  |
| 15 | `token_decimals_source` | `LowCardinality(String)` | default | 519.65 MiB | 0.1% | 3.9 |  |
| 16 | `fee_lamports` | `UInt64` | default | 8.89 GiB | 1.7% | 2.5 |  |
| 17 | `creator_fee_lamports` | `UInt64` | default | 4.24 GiB | 0.8% | 4.2 |  |
| 18 | `buyback_fee_lamports` | `UInt64` | default | 2.44 GiB | 0.5% | 8.7 |  |
| 19 | `is_mayhem` | `UInt8` | default | 294.09 MiB | 0.1% | 3.3 |  |
| 20 | `virtual_sol_reserves` | `UInt64` | default | 11.43 GiB | 2.2% | 1.9 |  |
| 21 | `virtual_token_reserves` | `UInt64` | default | 8.51 GiB | 1.6% | 2.6 |  |
| 22 | `real_sol_reserves` | `UInt64` | default | 18.62 GiB | 3.6% | 1.2 |  |
| 23 | `real_token_reserves` | `UInt64` | default | 16.99 GiB | 3.3% | 1.3 |  |
| 24 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 1.03 GiB | 0.2% | 21.2 |  |
| 25 | `venue` | `LowCardinality(String)` | default | 1.11 GiB | 0.2% | 2.5 |  |
| 26 | `writer_epoch` | `UInt64` | default | 104.40 MiB | 0.0% | 204.4 |  |
| 27 | `network_fee_lamports` | `UInt64` | default | 3.73 GiB | 0.7% | 3.3 |  |
| 28 | `counted_tip_lamports` | `UInt64` | default | 1.01 GiB | 0.2% | 12.1 |  |
| 29 | `router_fee_gross_lamports` | `UInt64` | default | 651.89 MiB | 0.1% | 14.4 |  |
| 30 | `pool` | `String` | default | 8.79 GiB | 1.7% | 4.9 |  |
| 31 | `quote_mint` | `String` | default | 888.36 MiB | 0.2% | 8.9 |  |
| 32 | `quote_amount_raw` | `UInt64` | default | 1.12 GiB | 0.2% | 8.8 |  |
| 33 | `quote_decimals` | `UInt8` | default | 331.26 MiB | 0.1% | 3.8 |  |
| 34 | `quote_virtual_reserve_raw` | `UInt128` | default | 657.33 MiB | 0.1% | 20.6 |  |
| 35 | `quote_real_reserve_raw` | `UInt128` | default | 857.81 MiB | 0.2% | 19.7 |  |
| 36 | `quote_usd` | `Float64` | default | 945.15 MiB | 0.2% | 10.7 |  |
| 37 | `sol_usd` | `Float64` | default | 93.62 MiB | 0.0% | 111.4 |  |
| 38 | `quote_path` | `String` | default | 888.75 MiB | 0.2% | 8.9 |  |
| 39 | `quote_trust` | `LowCardinality(String)` | default | 344.93 MiB | 0.1% | 4.1 |  |
| 40 | `pre_price_sol` | `Float64` | default | 8.48 GiB | 1.6% | 1.3 |  |
| 41 | `post_price_sol` | `Float64` | default | 8.47 GiB | 1.6% | 1.3 |  |
| 42 | `ohlc_side_pool` | `UInt8` | default | 199.67 MiB | 0.0% | 4.9 |  |
| 43 | `tx_index` | `UInt32` | default | 2.88 GiB | 0.6% | 1.9 |  |
| 44 | `ohlc_main` | `UInt8` | default | 314.37 MiB | 0.1% | 4.4 |  |
| 45 | `fee_counted_lamports` | `UInt64` | default | 2.82 GiB | 0.5% | 3.3 |  |
| 46 | `fee_rule_version` | `UInt8` | default | 144.43 MiB | 0.0% | 8.3 |  |
| 47 | `is_wash_dust` | `UInt8` | default | 78.67 MiB | 0.0% | 5.7 |  |
| 48 | `execution_provider` | `LowCardinality(String)` | default | 201.06 MiB | 0.0% | 4.8 |  |
| 49 | `execution_route_program` | `String` | default | 251.13 MiB | 0.0% | 12.7 |  |
| 50 | `execution_liquidity_dex` | `LowCardinality(String)` | default | 199.78 MiB | 0.0% | 4.9 |  |
| 51 | `execution_attribution_status` | `LowCardinality(String)` | default | 197.73 MiB | 0.0% | 4.9 |  |
| 52 | `execution_evidence_version` | `UInt8` | default | 4.26 MiB | 0.0% | 225.4 |  |
| 53 | `execution_evidence_kind` | `LowCardinality(String)` | default | 199.21 MiB | 0.0% | 4.9 |  |
| 54 | `execution_attribution_reason` | `LowCardinality(String)` | default | 250.04 MiB | 0.0% | 3.9 |  |

### `pulse.trades_marks`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(block_time)` |
| ORDER BY | `mint, block_time, slot, signature, event_index` |
| PRIMARY KEY | `mint, block_time, slot, signature, event_index` |
| Index granularity | 1024 |
| TTL | `toDateTime(block_time) + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 695,248,507 |
| Size on disk | 53.76 GiB (ratio 2.9) |
| Parts / partitions | 191 / 31 (32 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 25,472,562 rows in 17,362 new parts (1,467 rows per part) |
| Reads per day | 71,713 queries, 203.2 GB read, 11,396 rows read per query, 8.4 rows returned per query, p95 40 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 440.63 MiB | 0.8% | 12.0 | partition, sort, primary |
| 2 | `slot` | `UInt64` | DoubleDelta, ZSTD(1) | 441.04 MiB | 0.8% | 12.0 | sort, primary |
| 3 | `signature` | `String` | ZSTD(1) | 40.63 GiB | 75.7% | 1.4 | sort, primary |
| 4 | `event_index` | `Int32` | default | 211.10 MiB | 0.4% | 12.6 | sort, primary |
| 5 | `mint` | `String` | ZSTD(1) | 135.27 MiB | 0.2% | 219.8 | sort, primary |
| 6 | `trader` | `String` | ZSTD(3) | 7.46 GiB | 13.9% | 3.9 |  |
| 7 | `creator` | `String` | ZSTD(1) | 91.59 MiB | 0.2% | 108.1 |  |
| 8 | `side` | `LowCardinality(String)` | default | 282.81 MiB | 0.5% | 2.4 |  |
| 9 | `sol_amount_lamports` | `UInt64` | ZSTD(1) | 2.59 GiB | 4.8% | 2.0 |  |
| 10 | `ohlc_side_pool` | `UInt8` | default | 44.38 MiB | 0.1% | 14.3 |  |
| 11 | `execution_provider` | `LowCardinality(String)` | default | 86.57 MiB | 0.2% | 7.9 |  |
| 12 | `execution_route_program` | `String` | default | 128.08 MiB | 0.2% | 18.4 |  |
| 13 | `execution_liquidity_dex` | `LowCardinality(String)` | default | 81.31 MiB | 0.1% | 8.4 |  |
| 14 | `execution_attribution_status` | `LowCardinality(String)` | default | 79.68 MiB | 0.1% | 8.5 |  |
| 15 | `execution_evidence_version` | `UInt8` | default | 2.96 MiB | 0.0% | 224.1 |  |
| 16 | `execution_evidence_kind` | `LowCardinality(String)` | default | 82.24 MiB | 0.1% | 8.3 |  |
| 17 | `execution_attribution_reason` | `LowCardinality(String)` | default | 114.22 MiB | 0.2% | 6.0 |  |
| 18 | `sol_usd` | `Float64` | default | 438.34 MiB | 0.8% | 12.1 |  |
| 19 | `ix_name` | `LowCardinality(String)` | default | 307.97 MiB | 0.6% | 2.2 |  |
| 20 | `venue` | `LowCardinality(String)` | default | 63.41 MiB | 0.1% | 10.7 |  |

### `pulse.transfers_v2`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(block_time)` |
| ORDER BY | `mint, slot, signature, event_index` |
| PRIMARY KEY | `mint, slot, signature, event_index` |
| Index granularity | 8192 |
| TTL | `toDateTime(block_time) + toIntervalDay(30) TO VOLUME 'cold'` |
| Storage policy | hot_cold |
| Rows | 523,150,401 |
| Size on disk | 50.94 GiB (ratio 2.4) |
| Parts / partitions | 4,127 / 921 (2,525 parts under 1,000 rows) |
| Disks | blob |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 170.44 MiB | 0.3% | 22.4 | partition |
| 2 | `slot` | `UInt64` | default | 528.62 MiB | 1.1% | 7.2 | sort, primary |
| 3 | `signature` | `String` | default | 30.13 GiB | 62.0% | 1.4 | sort, primary |
| 4 | `event_index` | `Int32` | default | 278.26 MiB | 0.6% | 6.8 | sort, primary |
| 5 | `mint` | `String` | default | 166.96 MiB | 0.3% | 128.4 | sort, primary |
| 6 | `from_owner` | `String` | default | 6.76 GiB | 13.9% | 3.1 |  |
| 7 | `to_owner` | `String` | default | 8.27 GiB | 17.0% | 2.2 |  |
| 8 | `amount_raw` | `UInt64` | default | 2.17 GiB | 4.5% | 1.7 |  |
| 9 | `kind` | `LowCardinality(String)` | default | 9.21 MiB | 0.0% | 52.0 |  |
| 10 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 165.06 MiB | 0.3% | 23.2 |  |
| 11 | `venue` | `LowCardinality(String)` | default | 2.26 MiB | 0.0% | 211.5 |  |
| 12 | `source` | `LowCardinality(String)` | default | 3.06 MiB | 0.0% | 45.1 |  |

### `pulse.transfers`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMM(block_time)` |
| ORDER BY | `mint, slot, signature, event_index` |
| PRIMARY KEY | `mint, slot` |
| Index granularity | 2048 |
| TTL | `toDateTime(ingest_time) + toIntervalDay(45) TO VOLUME 'cold'` |
| Storage policy | hot_cold |
| Rows | 663,738,454 |
| Size on disk | 44.55 GiB (ratio 3.5) |
| Parts / partitions | 185 / 36 (87 parts under 1,000 rows) |
| Disks | blob,default |
| Inserts per day | 4,819,353 rows in 17,134 new parts (281 rows per part) |
| Reads per day | 4,629 queries, 89.4 GB read, 145,359 rows read per query, 42.6 rows returned per query, p95 356 ms |
| Skip index | `mint_bf` bloom_filter(0.025) on `mint`, granularity 1, 2.16 MiB |
| Skip index | `block_time_mm` minmax on `block_time`, granularity 1, 2.98 MiB |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 227.34 MiB | 0.5% | 22.3 | partition |
| 2 | `slot` | `UInt64` | Delta(8), ZSTD(1) | 193.62 MiB | 0.4% | 26.1 | sort, primary |
| 3 | `signature` | `String` | ZSTD(1) | 26.57 GiB | 59.7% | 2.1 | sort |
| 4 | `event_index` | `Int32` | ZSTD(1) | 102.98 MiB | 0.2% | 24.2 | sort |
| 5 | `mint` | `String` | ZSTD(1) | 90.99 MiB | 0.2% | 311.8 | sort, primary |
| 6 | `from_owner` | `String` | ZSTD(3) | 7.18 GiB | 16.1% | 3.9 |  |
| 7 | `to_owner` | `String` | ZSTD(3) | 7.96 GiB | 17.9% | 2.8 |  |
| 8 | `amount_raw` | `UInt64` | T64, ZSTD(1) | 2.03 GiB | 4.6% | 2.4 |  |
| 9 | `kind` | `LowCardinality(String)` | default | 13.91 MiB | 0.0% | 45.8 |  |
| 10 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | Delta(8), ZSTD(1) | 140.99 MiB | 0.3% | 35.9 |  |
| 11 | `venue` | `LowCardinality(String)` | default | 2.97 MiB | 0.0% | 214.7 |  |
| 12 | `source` | `LowCardinality(String)` | default | 8.27 MiB | 0.0% | 77.1 |  |

### `pulse.trader_pnl_daily`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMM(day)` |
| ORDER BY | `mint, trader, day` |
| PRIMARY KEY | `mint, trader, day` |
| Index granularity | 1024 |
| TTL | `none` |
| Storage policy | default |
| Rows | 473,549,418 |
| Size on disk | 42.26 GiB (ratio 2.0) |
| Parts / partitions | 62 / 21 (21 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 17,660,396 rows in 17,354 new parts (1,018 rows per part) |
| Reads per day | 961 queries, 1,138.8 GB read, 7,406,898 rows read per query, 23071.9 rows returned per query, p95 3,032 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 429.62 MiB | 1.0% | 47.2 | sort, primary |
| 2 | `trader` | `String` | default | 18.65 GiB | 44.2% | 1.1 | sort, primary |
| 3 | `day` | `Date` | default | 149.69 MiB | 0.3% | 6.0 | partition, sort, primary |
| 4 | `buy_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 2.08 GiB | 4.9% | 1.7 |  |
| 5 | `sell_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.96 GiB | 4.6% | 1.8 |  |
| 6 | `buy_tokens_raw` | `SimpleAggregateFunction(sum, UInt64)` | default | 2.77 GiB | 6.6% | 1.3 |  |
| 7 | `sell_tokens_raw` | `SimpleAggregateFunction(sum, UInt64)` | default | 2.26 GiB | 5.4% | 1.6 |  |
| 8 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 695.51 MiB | 1.6% | 5.2 |  |
| 9 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 656.87 MiB | 1.5% | 5.5 |  |
| 10 | `first_trade` | `SimpleAggregateFunction(min, DateTime)` | default | 1.39 GiB | 3.3% | 1.3 |  |
| 11 | `last_trade` | `SimpleAggregateFunction(max, DateTime)` | default | 1.40 GiB | 3.3% | 1.3 |  |
| 12 | `buy_tokens_e18` | `SimpleAggregateFunction(sum, UInt128)` | default | 4.38 GiB | 10.4% | 1.6 |  |
| 13 | `sell_tokens_e18` | `SimpleAggregateFunction(sum, UInt128)` | default | 3.48 GiB | 8.3% | 2.0 |  |
| 14 | `router_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 118.42 MiB | 0.3% | 17.2 |  |
| 15 | `trade_time_sum` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.83 GiB | 4.3% | 1.9 |  |

### `pulse.holder_state`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, owner` |
| PRIMARY KEY | `mint, owner` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 482,303,950 |
| Size on disk | 26.23 GiB (ratio 2.3) |
| Parts / partitions | 14 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 37,203,482 rows in 13,239 new parts (2,810 rows per part) |
| Reads per day | 2,681 queries, 59.6 GB read, 1,434,142 rows read per query, 309.1 rows returned per query, p95 750 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 254.79 MiB | 0.9% | 81.0 | sort, primary |
| 2 | `owner` | `String` | default | 20.14 GiB | 76.8% | 1.0 | sort, primary |
| 3 | `balance_raw` | `UInt64` | default | 1.61 GiB | 6.2% | 2.2 |  |
| 4 | `slot` | `UInt64` | default | 1.16 GiB | 4.4% | 3.1 |  |
| 5 | `boot_epoch` | `UInt32` | default | 158.08 MiB | 0.6% | 11.6 |  |
| 6 | `ver` | `UInt64` | default | 1.91 GiB | 7.3% | 1.9 |  |
| 7 | `source` | `LowCardinality(String)` | default | 70.40 MiB | 0.3% | 6.5 |  |
| 8 | `writer_epoch` | `UInt64` | default | 2.71 KiB | 0.0% | 190.8 |  |
| 9 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 937.20 MiB | 3.5% | 3.9 |  |
| 10 | `accounts` | `Array(Tuple(account String, raw UInt64, slot UInt64))` | default | 16.39 MiB | 0.1% | 224.4 |  |

### `pulse.candles_usd_1s`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 214,806,561 |
| Size on disk | 15.47 GiB (ratio 2.0) |
| Parts / partitions | 162 / 31 (31 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 7,305,615 rows in 17,362 new parts (421 rows per part) |
| Reads per day | 7,014 queries, 41.8 GB read, 57,506 rows read per query, 81.4 rows returned per query, p95 91 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 157.11 MiB | 1.0% | 58.4 | sort, primary |
| 2 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 121.88 MiB | 0.8% | 6.7 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 3.16 GiB | 20.5% | 1.4 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 1.56 GiB | 10.1% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 1.55 GiB | 10.1% | 1.0 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 3.18 GiB | 20.6% | 1.4 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 1.57 GiB | 10.1% | 1.0 |  |
| 8 | `vol_usd` | `SimpleAggregateFunction(sum, Float64)` | default | 1.59 GiB | 10.3% | 1.0 |  |
| 9 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 1.58 GiB | 10.2% | 1.0 |  |
| 10 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 316.07 MiB | 2.0% | 5.2 |  |
| 11 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 360.94 MiB | 2.3% | 4.5 |  |
| 12 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 316.23 MiB | 2.0% | 5.2 |  |

### `pulse.candles_1s`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 212,851,023 |
| Size on disk | 13.97 GiB (ratio 2.2) |
| Parts / partitions | 171 / 31 (39 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 7,305,615 rows in 17,362 new parts (421 rows per part) |
| Reads per day | 121,096 queries, 329.0 GB read, 17,702 rows read per query, 23.3 rows returned per query, p95 184 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 156.20 MiB | 1.1% | 58.1 | sort, primary |
| 2 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 120.54 MiB | 0.8% | 6.7 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 3.12 GiB | 22.4% | 1.4 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 1.53 GiB | 11.0% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 1.50 GiB | 10.7% | 1.1 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 3.13 GiB | 22.5% | 1.4 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 1.55 GiB | 11.1% | 1.0 |  |
| 8 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 1.56 GiB | 11.2% | 1.0 |  |
| 9 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 313.96 MiB | 2.2% | 5.2 |  |
| 10 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 357.73 MiB | 2.5% | 4.5 |  |
| 11 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 313.51 MiB | 2.2% | 5.2 |  |
| 12 | `vol_sol_off` | `SimpleAggregateFunction(sum, Float64)` | default | 4.83 MiB | 0.0% | 1.2 |  |
| 13 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 5.04 MiB | 0.0% | 1.1 |  |
| 14 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.42 MiB | 0.0% | 4.0 |  |
| 15 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 996.10 KiB | 0.0% | 3.7 |  |
| 16 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 913.01 KiB | 0.0% | 4.6 |  |
| 17 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 313.96 MiB | 2.2% | 5.2 |  |

### `pulse.pool_candles_1s`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, pool, ts` |
| PRIMARY KEY | `mint, pool, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 195,616,573 |
| Size on disk | 12.09 GiB (ratio 2.9) |
| Parts / partitions | 148 / 31 (32 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 7,121,669 rows in 17,362 new parts (410 rows per part) |
| Reads per day | 6 queries, 16.1 GB read, 9,337,188 rows read per query, 1.1 rows returned per query, p95 9,294 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 71.17 MiB | 0.6% | 117.0 | sort, primary |
| 2 | `pool` | `String` | default | 95.83 MiB | 0.8% | 87.2 | sort, primary |
| 3 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 126.40 MiB | 1.0% | 5.9 | partition, sort, primary |
| 4 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 2.74 GiB | 22.8% | 1.4 |  |
| 5 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 1.30 GiB | 10.8% | 1.1 |  |
| 6 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 1.30 GiB | 10.8% | 1.1 |  |
| 7 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 2.76 GiB | 22.9% | 1.4 |  |
| 8 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 1.42 GiB | 11.8% | 1.0 |  |
| 9 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 1.42 GiB | 11.8% | 1.0 |  |
| 10 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 261.55 MiB | 2.1% | 5.7 |  |
| 11 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 302.86 MiB | 2.5% | 4.9 |  |
| 12 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 261.65 MiB | 2.1% | 5.7 |  |

### `pulse.candles_1m`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMM(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 1024 |
| TTL | `ts + toIntervalMonth(13)` |
| Storage policy | default |
| Rows | 170,423,839 |
| Size on disk | 9.47 GiB (ratio 2.6) |
| Parts / partitions | 53 / 14 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,285,203 rows in 17,373 new parts (247 rows per part) |
| Reads per day | 114,720 queries, 2,411.4 GB read, 554,300 rows read per query, 23.1 rows returned per query, p95 209 ms |
| Skip index | `ts_mm` minmax on `ts`, granularity 1, 1.01 MiB |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 304.09 MiB | 3.1% | 23.9 | sort, primary |
| 2 | `ts` | `DateTime` | Delta(4), ZSTD(1) | 152.71 MiB | 1.6% | 4.3 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | ZSTD(1) | 2.04 GiB | 21.6% | 1.7 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | Gorilla, ZSTD(1) | 1.09 GiB | 11.5% | 1.2 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | Gorilla, ZSTD(1) | 1.08 GiB | 11.5% | 1.2 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | ZSTD(1) | 2.05 GiB | 21.7% | 1.7 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | ZSTD(1) | 1.20 GiB | 12.7% | 1.1 |  |
| 8 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | ZSTD(1) | 1.20 GiB | 12.7% | 1.1 |  |
| 9 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 89.65 MiB | 0.9% | 14.5 |  |
| 10 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 81.62 MiB | 0.8% | 15.9 |  |
| 11 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 78.36 MiB | 0.8% | 16.6 |  |
| 12 | `vol_sol_off` | `SimpleAggregateFunction(sum, Float64)` | ZSTD(1) | 14.82 MiB | 0.2% | 1.2 |  |
| 13 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | ZSTD(1) | 15.12 MiB | 0.2% | 1.2 |  |
| 14 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 2.07 MiB | 0.0% | 8.9 |  |
| 15 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 1.51 MiB | 0.0% | 7.8 |  |
| 16 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 1.59 MiB | 0.0% | 8.6 |  |
| 17 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | T64, ZSTD(1) | 61.47 MiB | 0.6% | 15.2 |  |

### `pulse.cohorts`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 8,249,709 |
| Size on disk | 8.31 GiB (ratio 1.4) |
| Parts / partitions | 13 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 136,197 rows in 3,032 new parts (45 rows per part) |
| Reads per day | 41,598 queries, 37.9 GB read, 3,425 rows read per query, 1.4 rows returned per query, p95 84 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 236.87 MiB | 2.8% | 1.5 | sort, primary |
| 2 | `creator` | `String` | ZSTD(1) | 230.80 MiB | 2.7% | 1.5 |  |
| 3 | `create_slot` | `UInt64` | ZSTD(1) | 28.83 MiB | 0.3% | 2.2 |  |
| 4 | `anchored` | `UInt8` | ZSTD(1) | 471.44 KiB | 0.0% | 17.1 |  |
| 5 | `snipers` | `Array(String)` | ZSTD(1) | 399.55 MiB | 4.7% | 1.8 |  |
| 6 | `bundlers` | `Array(String)` | ZSTD(1) | 5.22 GiB | 62.9% | 1.4 |  |
| 7 | `insiders` | `Array(String)` | ZSTD(1) | 2.16 GiB | 26.0% | 1.4 |  |
| 8 | `updated_at` | `DateTime64(3, 'UTC')` | ZSTD(1) | 22.07 MiB | 0.3% | 2.9 |  |
| 9 | `venue` | `LowCardinality(String)` | ZSTD(1) | 1.58 MiB | 0.0% | 5.3 |  |
| 10 | `sniper_window` | `UInt8` | ZSTD(1) | 597.74 KiB | 0.0% | 13.5 |  |
| 11 | `complete_through_slot` | `UInt64` | ZSTD(1) | 15.54 MiB | 0.2% | 4.0 |  |
| 12 | `rule_epoch` | `UInt16` | ZSTD(1) | 2.39 MiB | 0.0% | 6.6 |  |
| 13 | `insiders_checked` | `UInt8` | ZSTD(1) | 540.10 KiB | 0.0% | 6.0 |  |

### `pulse.candles_1m_prev_day8192`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(365)` |
| Storage policy | default |
| Rows | 107,709,448 |
| Size on disk | 7.50 GiB (ratio 2.0) |
| Parts / partitions | 442 / 340 (206 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 398.61 MiB | 5.2% | 11.5 | sort, primary |
| 2 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 120.96 MiB | 1.6% | 3.4 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 1.57 GiB | 20.9% | 1.4 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 794.94 MiB | 10.4% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 769.25 MiB | 10.0% | 1.1 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 1.57 GiB | 21.0% | 1.4 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 810.13 MiB | 10.6% | 1.0 |  |
| 8 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 810.30 MiB | 10.6% | 1.0 |  |
| 9 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 206.41 MiB | 2.7% | 4.0 |  |
| 10 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 203.91 MiB | 2.7% | 4.0 |  |
| 11 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 204.47 MiB | 2.7% | 4.0 |  |
| 12 | `vol_sol_off` | `SimpleAggregateFunction(sum, Float64)` | default | 8.24 MiB | 0.1% | 1.1 |  |
| 13 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 8.31 MiB | 0.1% | 1.1 |  |
| 14 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 2.75 MiB | 0.0% | 3.2 |  |
| 15 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.72 MiB | 0.0% | 3.3 |  |
| 16 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.92 MiB | 0.0% | 3.3 |  |
| 17 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 101.80 MiB | 1.3% | 4.1 |  |

### `pulse.candles_usd_1m`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(365)` |
| Storage policy | default |
| Rows | 55,795,922 |
| Size on disk | 4.38 GiB (ratio 1.9) |
| Parts / partitions | 195 / 60 (59 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,285,980 rows in 17,362 new parts (189 rows per part) |
| Reads per day | 35,438 queries, 1,790.1 GB read, 926,395 rows read per query, 2.3 rows returned per query, p95 185 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 187.42 MiB | 4.2% | 12.5 | sort, primary |
| 2 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 60.21 MiB | 1.4% | 3.5 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 886.15 MiB | 20.1% | 1.3 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 416.63 MiB | 9.4% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 416.79 MiB | 9.4% | 1.0 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 886.91 MiB | 20.1% | 1.3 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 418.55 MiB | 9.5% | 1.0 |  |
| 8 | `vol_usd` | `SimpleAggregateFunction(sum, Float64)` | default | 421.38 MiB | 9.5% | 1.0 |  |
| 9 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 416.46 MiB | 9.4% | 1.0 |  |
| 10 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 102.39 MiB | 2.3% | 4.1 |  |
| 11 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 103.01 MiB | 2.3% | 4.1 |  |
| 12 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 100.94 MiB | 2.3% | 4.2 |  |

### `pulse.trades_unpriced`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(block_time)` |
| ORDER BY | `mint, slot, signature, event_index, reason` |
| PRIMARY KEY | `mint, slot` |
| Index granularity | 1024 |
| TTL | `toDateTime(block_time) + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 35,771,789 |
| Size on disk | 3.48 GiB (ratio 2.5) |
| Parts / partitions | 110 / 31 (28 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 309,394 rows in 10,230 new parts (30 rows per part) |
| Reads per day | 468 queries, 7.0 GB read, 1,446,430 rows read per query, 591.8 rows returned per query, p95 251 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | ZSTD(1) | 214.80 KiB | 0.0% | 165.3 |  |
| 2 | `reason` | `LowCardinality(String)` | ZSTD(1) | 509.62 KiB | 0.0% | 69.4 | sort |
| 3 | `mint` | `String` | ZSTD(1) | 34.43 MiB | 1.0% | 44.3 | sort, primary |
| 4 | `quote_mint` | `String` | ZSTD(1) | 8.54 MiB | 0.2% | 14.4 |  |
| 5 | `venue` | `LowCardinality(String)` | ZSTD(1) | 1.25 MiB | 0.0% | 27.8 |  |
| 6 | `slot` | `UInt64` | Delta(8), ZSTD(1) | 30.97 MiB | 0.9% | 8.8 | sort, primary |
| 7 | `signature` | `String` | ZSTD(1) | 2.15 GiB | 62.1% | 1.4 | sort |
| 8 | `event_index` | `Int32` | ZSTD(1) | 2.30 MiB | 0.1% | 59.2 | sort |
| 9 | `block_time` | `DateTime64(3, 'UTC')` | Delta(8), ZSTD(1) | 31.02 MiB | 0.9% | 8.8 | partition |
| 10 | `trader` | `String` | ZSTD(1) | 904.88 MiB | 25.5% | 1.7 |  |
| 11 | `side` | `LowCardinality(String)` | ZSTD(1) | 2.58 MiB | 0.1% | 13.5 |  |
| 12 | `sol_amount_lamports` | `UInt64` | T64, ZSTD(1) | 75.55 MiB | 2.1% | 3.6 |  |
| 13 | `token_amount_raw` | `UInt64` | T64, ZSTD(1) | 141.52 MiB | 4.0% | 1.9 |  |
| 14 | `token_decimals` | `UInt8` | ZSTD(1) | 186.73 KiB | 0.0% | 186.4 |  |
| 15 | `quote_amount_raw` | `UInt64` | ZSTD(1) | 11.79 MiB | 0.3% | 8.9 |  |
| 16 | `detail` | `String` | ZSTD(3) | 646.53 KiB | 0.0% | 34.5 |  |
| 17 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | ZSTD(1) | 23.89 MiB | 0.7% | 11.4 |  |
| 18 | `pool` | `String` | ZSTD(1) | 13.22 MiB | 0.4% | 9.4 |  |
| 19 | `quote_decimals` | `UInt8` | ZSTD(1) | 732.73 KiB | 0.0% | 20.0 |  |
| 20 | `token_decimals_known` | `UInt8` | ZSTD(1) | 530.29 KiB | 0.0% | 27.7 |  |
| 21 | `virtual_quote_reserve_raw` | `UInt128` | ZSTD(1) | 8.62 MiB | 0.2% | 13.9 |  |
| 22 | `real_quote_reserve_raw` | `UInt128` | ZSTD(1) | 13.71 MiB | 0.4% | 13.6 |  |
| 23 | `virtual_token_reserve_raw` | `UInt128` | ZSTD(1) | 8.35 MiB | 0.2% | 6.9 |  |
| 24 | `real_token_reserve_raw` | `UInt128` | ZSTD(1) | 15.11 MiB | 0.4% | 11.7 |  |
| 25 | `fee_quote_raw` | `UInt64` | ZSTD(1) | 6.35 MiB | 0.2% | 9.1 |  |
| 26 | `creator` | `String` | ZSTD(1) | 2.98 MiB | 0.1% | 17.0 |  |
| 27 | `virtual_quote_reserve_signed_raw` | `Int128` | ZSTD(1) | 2.21 MiB | 0.1% | 12.6 |  |

### `pulse.mint_daily`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, day` |
| PRIMARY KEY | `mint, day` |
| Index granularity | 1024 |
| TTL | `none` |
| Storage policy | default |
| Rows | 18,365,870 |
| Size on disk | 3.31 GiB (ratio 1.4) |
| Parts / partitions | 11 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 9,646,552 rows in 52,065 new parts (185 rows per part) |
| Reads per day | 153,887 queries, 305.7 GB read, 62,993 rows read per query, 122.3 rows returned per query, p95 110 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 470.88 MiB | 13.9% | 1.7 | sort, primary |
| 2 | `day` | `Date` | default | 25.33 MiB | 0.7% | 1.4 | sort, primary |
| 3 | `min_slot` | `SimpleAggregateFunction(min, UInt64)` | default | 89.61 MiB | 2.6% | 1.6 |  |
| 4 | `max_slot` | `SimpleAggregateFunction(max, UInt64)` | default | 89.56 MiB | 2.6% | 1.6 |  |
| 5 | `first_sig` | `AggregateFunction(argMin, String, Tuple(UInt64, Int32))` | default | 1.06 GiB | 32.1% | 1.1 |  |
| 6 | `first_time` | `AggregateFunction(argMin, DateTime64(3, 'UTC'), Tuple(UInt64, Int32))` | default | 160.54 MiB | 4.7% | 1.6 |  |
| 7 | `last_sig` | `AggregateFunction(argMax, String, Tuple(UInt64, Int32))` | default | 1.06 GiB | 32.1% | 1.1 |  |
| 8 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 33.35 MiB | 1.0% | 4.2 |  |
| 9 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 29.42 MiB | 0.9% | 4.8 |  |
| 10 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 31.69 MiB | 0.9% | 4.4 |  |
| 11 | `vol_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 69.45 MiB | 2.1% | 2.0 |  |
| 12 | `fees_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 55.88 MiB | 1.6% | 2.5 |  |
| 13 | `fp` | `SimpleAggregateFunction(sum, UInt64)` | default | 37.85 MiB | 1.1% | 2.3 |  |
| 14 | `gfee_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 31.71 MiB | 0.9% | 4.4 |  |
| 15 | `gfee_unstamped_rows` | `SimpleAggregateFunction(sum, UInt64)` | default | 5.45 MiB | 0.2% | 4.1 |  |
| 16 | `gfee_dust_rows` | `SimpleAggregateFunction(sum, UInt64)` | default | 4.76 MiB | 0.1% | 4.4 |  |
| 17 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 78.27 MiB | 2.3% | 1.1 |  |

### `pulse.candles_q_1s`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, quote_mint, ts` |
| PRIMARY KEY | `mint, quote_mint, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 37,644,139 |
| Size on disk | 2.76 GiB (ratio 2.7) |
| Parts / partitions | 128 / 31 (25 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 1,403,981 rows in 17,352 new parts (81 rows per part) |
| Reads per day | 5 queries, 0.0 GB read, 135,849 rows read per query, 155.5 rows returned per query, p95 102 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 31.55 MiB | 1.1% | 50.1 | sort, primary |
| 2 | `quote_mint` | `String` | default | 21.63 MiB | 0.8% | 72.8 | sort, primary |
| 3 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 33.18 MiB | 1.2% | 4.3 | partition, sort, primary |
| 4 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 557.47 MiB | 20.1% | 1.4 |  |
| 5 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 265.71 MiB | 9.6% | 1.1 |  |
| 6 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 264.12 MiB | 9.5% | 1.1 |  |
| 7 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 560.91 MiB | 20.2% | 1.4 |  |
| 8 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 282.98 MiB | 10.2% | 1.0 |  |
| 9 | `vol_quote` | `SimpleAggregateFunction(sum, Float64)` | default | 275.75 MiB | 9.9% | 1.0 |  |
| 10 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 272.85 MiB | 9.8% | 1.0 |  |
| 11 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 46.91 MiB | 1.7% | 6.0 |  |
| 12 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 59.16 MiB | 2.1% | 4.8 |  |
| 13 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 56.57 MiB | 2.0% | 5.0 |  |
| 14 | `vol_quote_off` | `SimpleAggregateFunction(sum, Float64)` | default | 484.22 KiB | 0.0% | 1.1 |  |
| 15 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 480.30 KiB | 0.0% | 1.1 |  |
| 16 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 116.28 KiB | 0.0% | 4.7 |  |
| 17 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 98.58 KiB | 0.0% | 4.2 |  |
| 18 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 92.12 KiB | 0.0% | 4.0 |  |
| 19 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 46.91 MiB | 1.7% | 6.0 |  |

### `pulse.pool_candles_1m`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, pool, ts` |
| PRIMARY KEY | `mint, pool, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(365)` |
| Storage policy | default |
| Rows | 40,184,806 |
| Size on disk | 2.68 GiB (ratio 2.7) |
| Parts / partitions | 142 / 35 (41 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,659,733 rows in 17,362 new parts (211 rows per part) |
| Reads per day | 6 queries, 13.1 GB read, 8,216,639 rows read per query, 1.5 rows returned per query, p95 7,523 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 45.59 MiB | 1.7% | 37.1 | sort, primary |
| 2 | `pool` | `String` | default | 70.88 MiB | 2.6% | 24.0 | sort, primary |
| 3 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 41.18 MiB | 1.5% | 3.7 | partition, sort, primary |
| 4 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 595.50 MiB | 22.0% | 1.4 |  |
| 5 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 272.52 MiB | 10.1% | 1.1 |  |
| 6 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 272.84 MiB | 10.1% | 1.1 |  |
| 7 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 596.16 MiB | 22.0% | 1.4 |  |
| 8 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 302.79 MiB | 11.2% | 1.0 |  |
| 9 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 296.74 MiB | 11.0% | 1.0 |  |
| 10 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 71.48 MiB | 2.6% | 4.2 |  |
| 11 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 71.26 MiB | 2.6% | 4.2 |  |
| 12 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 69.53 MiB | 2.6% | 4.4 |  |

### `pulse.trader_pnl_fp`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toDate(at)` |
| ORDER BY | `run, day, mint` |
| PRIMARY KEY | `run, day, mint` |
| Index granularity | 8192 |
| TTL | `at + toIntervalDay(3)` |
| Storage policy | default |
| Rows | 13,918,301 |
| Size on disk | 1.95 GiB (ratio 1.6) |
| Parts / partitions | 31 / 4 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 1,671,498 rows in 132 new parts (12,631 rows per part) |
| Reads per day | 6 queries, 0.4 GB read, 282,528 rows read per query, 0.1 rows returned per query, p95 236 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `run` | `UInt64` | default | 486.78 KiB | 0.0% | 222.8 | sort, primary |
| 2 | `day` | `UInt32` | default | 242.04 KiB | 0.0% | 224.0 | sort, primary |
| 3 | `mint` | `String` | default | 382.30 MiB | 19.2% | 1.6 | sort, primary |
| 4 | `src` | `UInt8` | default | 58.59 KiB | 0.0% | 220.7 |  |
| 5 | `n` | `UInt64` | default | 35.53 MiB | 1.8% | 3.0 |  |
| 6 | `ft` | `DateTime('UTC')` | default | 51.63 MiB | 2.6% | 1.0 |  |
| 7 | `lt` | `DateTime('UTC')` | default | 51.61 MiB | 2.6% | 1.0 |  |
| 8 | `f_b` | `UInt128` | default | 99.51 MiB | 5.0% | 2.1 |  |
| 9 | `f_s` | `UInt128` | default | 123.15 MiB | 6.2% | 1.7 |  |
| 10 | `f_bl` | `UInt128` | default | 133.51 MiB | 6.7% | 1.6 |  |
| 11 | `f_sl` | `UInt128` | default | 177.35 MiB | 8.9% | 1.2 |  |
| 12 | `f_bt` | `UInt128` | default | 145.43 MiB | 7.3% | 1.5 |  |
| 13 | `f_st` | `UInt128` | default | 195.55 MiB | 9.8% | 1.1 |  |
| 14 | `f_be` | `UInt128` | default | 148.51 MiB | 7.5% | 1.4 |  |
| 15 | `f_se` | `UInt128` | default | 197.78 MiB | 9.9% | 1.1 |  |
| 16 | `f_rt` | `UInt128` | default | 29.73 MiB | 1.5% | 5.9 |  |
| 17 | `f_tm` | `UInt128` | default | 203.05 MiB | 10.2% | 1.0 |  |
| 18 | `at` | `DateTime` | default | 16.81 MiB | 0.8% | 3.1 | partition |

### `pulse.creates`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 6,763,145 |
| Size on disk | 1.95 GiB (ratio 0.9) |
| Parts / partitions | 12 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 47,136 rows in 15,542 new parts (3 rows per part) |
| Reads per day | 31,734 queries, 552.9 GB read, 318,269 rows read per query, 1693.3 rows returned per query, p95 55 ms |
| Skip index | `idx_symbol_lc` bloom_filter(0.01) on `lower(symbol)`, granularity 4, 4.28 MiB |
| Skip index | `idx_name_ngram` ngrambf_v1(3, 4096, 2, 0) on `lower(name)`, granularity 4, 844.23 KiB |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 37.41 MiB | 2.3% | 1.4 |  |
| 2 | `slot` | `UInt64` | default | 33.10 MiB | 2.1% | 1.6 |  |
| 3 | `signature` | `String` | default | 572.13 MiB | 35.9% | 1.0 |  |
| 4 | `mint` | `String` | default | 268.92 MiB | 16.9% | 1.1 | sort, primary |
| 5 | `creator` | `String` | default | 265.08 MiB | 16.6% | 1.1 |  |
| 6 | `name` | `String` | default | 73.06 MiB | 4.6% | 1.1 |  |
| 7 | `symbol` | `String` | default | 38.95 MiB | 2.4% | 1.1 |  |
| 8 | `uri` | `String` | default | 271.42 MiB | 17.0% | 1.6 |  |
| 9 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 30.48 MiB | 1.9% | 1.7 |  |
| 10 | `venue` | `LowCardinality(String)` | default | 2.28 MiB | 0.1% | 2.8 |  |
| 11 | `cashback_enabled` | `UInt8` | default | 256 B | 0.0% | 29.0 |  |

### `pulse.token_card`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `chain, mint` |
| PRIMARY KEY | `chain, mint` |
| Index granularity | 1024 |
| TTL | `none` |
| Storage policy | default |
| Rows | 6,457,617 |
| Size on disk | 1.68 GiB (ratio 1.5) |
| Parts / partitions | 16 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 304,306 rows in 17,068 new parts (18 rows per part) |
| Reads per day | 133,047 queries, 457.7 GB read, 41,289 rows read per query, 341.6 rows returned per query, p95 274 ms |
| Skip index | `idx_symbol_lc` bloom_filter(0.01) on `lower(symbol)`, granularity 1, 6.33 MiB |
| Skip index | `idx_name_ngram` ngrambf_v1(3, 4096, 2, 0) on `lower(name)`, granularity 1, 23.47 MiB |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 34.32 KiB | 0.0% | 186.1 | sort, primary |
| 2 | `mint` | `String` | default | 260.17 MiB | 15.5% | 1.1 | sort, primary |
| 3 | `ver` | `UInt64` | default | 32.26 MiB | 1.9% | 1.5 |  |
| 4 | `name` | `String` | default | 62.17 MiB | 3.7% | 1.2 |  |
| 5 | `symbol` | `String` | default | 35.05 MiB | 2.1% | 1.1 |  |
| 6 | `uri` | `String` | default | 259.98 MiB | 15.5% | 1.6 |  |
| 7 | `creator` | `String` | default | 242.07 MiB | 14.4% | 1.1 |  |
| 8 | `launchpad` | `LowCardinality(String)` | default | 2.50 MiB | 0.1% | 2.5 |  |
| 9 | `also_on` | `Array(LowCardinality(String))` | default | 1.04 MiB | 0.1% | 47.5 |  |
| 10 | `created_at` | `DateTime64(3)` | default | 37.39 MiB | 2.2% | 1.3 |  |
| 11 | `create_slot` | `UInt64` | default | 31.52 MiB | 1.9% | 1.6 |  |
| 12 | `creation_anchored` | `UInt8` | default | 480.65 KiB | 0.0% | 13.1 |  |
| 13 | `decimals` | `UInt8` | default | 385.68 KiB | 0.0% | 16.3 |  |
| 14 | `decimals_known` | `UInt8` | default | 127.30 KiB | 0.0% | 49.4 |  |
| 15 | `supply_raw` | `UInt128` | default | 23.23 MiB | 1.4% | 4.2 |  |
| 16 | `supply_resolved` | `UInt8` | default | 3.31 MiB | 0.2% | 1.9 |  |
| 17 | `token_program` | `LowCardinality(String)` | default | 1.93 MiB | 0.1% | 3.2 |  |
| 18 | `image_url` | `String` | default | 307.87 MiB | 18.3% | 1.5 |  |
| 19 | `description` | `String` | default | 146.93 MiB | 8.7% | 1.5 |  |
| 20 | `twitter` | `String` | default | 86.15 MiB | 5.1% | 1.8 |  |
| 21 | `website` | `String` | default | 67.02 MiB | 4.0% | 1.5 |  |
| 22 | `telegram` | `String` | default | 2.71 MiB | 0.2% | 2.0 |  |
| 23 | `dex_paid` | `UInt8` | default | 291.39 KiB | 0.0% | 4.4 |  |
| 24 | `dex_paid_at` | `DateTime` | default | 692.08 KiB | 0.0% | 6.8 |  |
| 25 | `lp_burned` | `UInt8` | default | 1.23 MiB | 0.1% | 5.0 |  |
| 26 | `graduated` | `UInt8` | default | 1.96 MiB | 0.1% | 3.1 |  |
| 27 | `graduated_at` | `DateTime64(3)` | default | 5.61 MiB | 0.3% | 8.8 |  |
| 28 | `identity_src` | `LowCardinality(String)` | default | 1.42 MiB | 0.1% | 4.4 |  |
| 29 | `identity_rank` | `UInt8` | default | 1.42 MiB | 0.1% | 4.3 |  |
| 30 | `updated_at` (materialized) | `DateTime` | default | 23.44 MiB | 1.4% | 1.0 |  |
| 31 | `lp_burned_known` | `UInt8` | default | 1.43 MiB | 0.1% | 4.3 |  |
| 32 | `pool_fee_bps` | `Nullable(UInt32)` | default | 9.70 MiB | 0.6% | 3.2 |  |
| 33 | `pool_fee_venue` | `LowCardinality(String)` | default | 3.11 MiB | 0.2% | 2.0 |  |
| 34 | `pool_fee_at` | `DateTime64(3)` | default | 26.11 MiB | 1.6% | 1.9 |  |
| 35 | `dex_paid_known` | `UInt8` | default | 1.81 MiB | 0.1% | 2.2 |  |

### `pulse.candles_q_1m`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, quote_mint, ts` |
| PRIMARY KEY | `mint, quote_mint, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(365)` |
| Storage policy | default |
| Rows | 13,697,789 |
| Size on disk | 1.10 GiB (ratio 2.4) |
| Parts / partitions | 142 / 56 (42 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 852,944 rows in 17,352 new parts (49 rows per part) |
| Reads per day | 0 queries, 0.0 GB read, 5,777 rows read per query, 2 rows returned per query, p95 22 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 40.30 MiB | 3.7% | 14.0 | sort, primary |
| 2 | `quote_mint` | `String` | default | 19.95 MiB | 1.8% | 28.3 | sort, primary |
| 3 | `ts` | `DateTime` | DoubleDelta, ZSTD(1) | 15.46 MiB | 1.4% | 3.3 | partition, sort, primary |
| 4 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 212.04 MiB | 19.4% | 1.3 |  |
| 5 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 97.24 MiB | 8.9% | 1.0 |  |
| 6 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 96.13 MiB | 8.8% | 1.1 |  |
| 7 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 212.43 MiB | 19.5% | 1.3 |  |
| 8 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 101.46 MiB | 9.3% | 1.0 |  |
| 9 | `vol_quote` | `SimpleAggregateFunction(sum, Float64)` | default | 100.38 MiB | 9.2% | 1.0 |  |
| 10 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 99.82 MiB | 9.1% | 1.0 |  |
| 11 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 24.29 MiB | 2.2% | 4.2 |  |
| 12 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 24.16 MiB | 2.2% | 4.2 |  |
| 13 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 24.52 MiB | 2.2% | 4.1 |  |
| 14 | `vol_quote_off` | `SimpleAggregateFunction(sum, Float64)` | default | 198.28 KiB | 0.0% | 1.1 |  |
| 15 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 196.11 KiB | 0.0% | 1.1 |  |
| 16 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 64.85 KiB | 0.0% | 3.2 |  |
| 17 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 49.01 KiB | 0.0% | 2.8 |  |
| 18 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 44.75 KiB | 0.0% | 2.9 |  |
| 19 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 22.50 MiB | 2.1% | 4.2 |  |

### `pulse.quote_price_log`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `toDateTime(ts) + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 41,628,052 |
| Size on disk | 1.08 GiB (ratio 3.6) |
| Parts / partitions | 15 / 3 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 1,281,858 rows in 17,089 new parts (75 rows per part) |
| Reads per day | 1,659 queries, 5.8 GB read, 220,611 rows read per query, 34.3 rows returned per query, p95 157 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 191.33 KiB | 0.0% | 212.9 |  |
| 2 | `ts` | `DateTime64(3, 'UTC')` | default | 205.63 MiB | 18.6% | 1.5 | partition, sort, primary |
| 3 | `mint` | `String` | ZSTD(1) | 2.54 MiB | 0.2% | 700.5 | sort, primary |
| 4 | `usd_per_raw` | `Float64` | default | 132.59 MiB | 12.0% | 2.4 |  |
| 5 | `decimals` | `UInt8` | default | 1.90 MiB | 0.2% | 20.9 |  |
| 6 | `trust` | `LowCardinality(String)` | default | 5.66 MiB | 0.5% | 7.0 |  |
| 7 | `writer` | `LowCardinality(String)` | default | 5.51 MiB | 0.5% | 7.2 |  |
| 8 | `path` | `String` | ZSTD(1) | 1.12 MiB | 0.1% | 148.6 |  |
| 9 | `sol_usd` | `Float64` | default | 235.83 MiB | 21.3% | 1.3 |  |
| 10 | `observed_at` | `DateTime64(3, 'UTC')` | default | 200.09 MiB | 18.1% | 1.6 |  |
| 11 | `valid_until` | `DateTime64(3, 'UTC')` | default | 200.37 MiB | 18.1% | 1.6 |  |
| 12 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 115.37 MiB | 10.4% | 2.8 |  |

### `pulse.programs_undecoded`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(window_start)` |
| ORDER BY | `program, window_start` |
| PRIMARY KEY | `program, window_start` |
| Index granularity | 8192 |
| TTL | `toDateTime(window_start) + toIntervalDay(14)` |
| Storage policy | default |
| Rows | 5,326,565 |
| Size on disk | 947.25 MiB (ratio 1.5) |
| Parts / partitions | 53 / 15 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 367,540 rows in 1,437 new parts (256 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 25.55 KiB | 0.0% | 194.4 |  |
| 2 | `window_start` | `DateTime64(3, 'UTC')` | default | 8.43 MiB | 0.9% | 4.6 | partition, sort, primary |
| 3 | `program` | `String` | default | 2.64 MiB | 0.3% | 81.7 | sort, primary |
| 4 | `tx_count` | `UInt64` | default | 12.78 MiB | 1.4% | 3.0 |  |
| 5 | `undecoded_tx_count` | `UInt64` | default | 8.31 MiB | 0.9% | 4.7 |  |
| 6 | `known_mint_tx_count` | `UInt64` | default | 12.21 MiB | 1.4% | 3.2 |  |
| 7 | `ix_count` | `UInt64` | default | 12.99 MiB | 1.4% | 3.0 |  |
| 8 | `first_slot` | `UInt64` | default | 20.07 MiB | 2.2% | 1.9 |  |
| 9 | `last_slot` | `UInt64` | default | 20.07 MiB | 2.2% | 1.9 |  |
| 10 | `signatures` | `Array(String)` | default | 803.20 MiB | 89.0% | 1.0 |  |
| 11 | `sampled` | `UInt8` | default | 1.41 MiB | 0.2% | 3.4 |  |
| 12 | `truncated` | `UInt8` | default | 400.33 KiB | 0.0% | 12.4 |  |

### `pulse.holder_snapshots`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1,983,920 |
| Size on disk | 689.01 MiB (ratio 2.3) |
| Parts / partitions | 13 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 10,341 rows in 2,828 new parts (4 rows per part) |
| Reads per day | 153 queries, 0.2 GB read, 31,184 rows read per query, 1.2 rows returned per query, p95 60 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 33.78 MiB | 5.0% | 2.5 | sort, primary |
| 2 | `ts` | `DateTime64(3, 'UTC')` | default | 11.03 MiB | 1.6% | 1.4 | sort, primary |
| 3 | `holders` | `UInt32` | default | 3.39 MiB | 0.5% | 2.0 |  |
| 4 | `top10_pct` | `Float64` | default | 9.74 MiB | 1.4% | 1.5 |  |
| 5 | `dev_pct` | `Float64` | default | 1.36 MiB | 0.2% | 9.6 |  |
| 6 | `top_owners` | `Array(String)` | default | 512.68 MiB | 75.7% | 2.4 |  |
| 7 | `top_balances` | `Array(UInt64)` | default | 103.67 MiB | 15.3% | 2.2 |  |
| 8 | `source` | `LowCardinality(String)` | default | 755.82 KiB | 0.1% | 2.7 |  |
| 9 | `venue` | `LowCardinality(String)` | default | 700.24 KiB | 0.1% | 2.9 |  |

### `pulse.candles_1m_day_high`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, day` |
| PRIMARY KEY | `mint, day` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 14,372,314 |
| Size on disk | 593.81 MiB (ratio 1.6) |
| Parts / partitions | 13 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,290,001 rows in 17,356 new parts (190 rows per part) |
| Reads per day | 47,011 queries, 8.6 GB read, 3,146 rows read per query, 38.1 rows returned per query, p95 32 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 377.95 MiB | 64.5% | 1.6 | sort, primary |
| 2 | `day` | `Date` | default | 19.71 MiB | 3.4% | 1.4 | sort, primary |
| 3 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 103.99 MiB | 17.8% | 1.0 |  |
| 4 | `n_rows` | `SimpleAggregateFunction(sum, UInt64)` | default | 33.90 MiB | 5.8% | 3.2 |  |
| 5 | `last_at` | `SimpleAggregateFunction(max, DateTime64(9, 'UTC'))` | default | 49.99 MiB | 8.5% | 2.2 |  |

### `pulse.candles_1m_last_close`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 9,851,169 |
| Size on disk | 583.37 MiB (ratio 1.2) |
| Parts / partitions | 12 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,339,625 rows in 17,356 new parts (192 rows per part) |
| Reads per day | 22 queries, 1.3 GB read, 958,107 rows read per query, 156.5 rows returned per query, p95 1,038 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 392.98 MiB | 68.2% | 1.1 | sort, primary |
| 2 | `last_close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 146.45 MiB | 25.4% | 1.4 |  |
| 3 | `last_ts` | `SimpleAggregateFunction(max, DateTime)` | default | 36.49 MiB | 6.3% | 1.0 |  |

### `pulse.holder_snapshots_prev_g8192`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1,707,790 |
| Size on disk | 525.27 MiB (ratio 2.6) |
| Parts / partitions | 4 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 25.88 MiB | 4.9% | 2.8 | sort, primary |
| 2 | `ts` | `DateTime64(3, 'UTC')` | default | 9.62 MiB | 1.8% | 1.4 | sort, primary |
| 3 | `holders` | `UInt32` | default | 3.33 MiB | 0.6% | 2.0 |  |
| 4 | `top10_pct` | `Float64` | default | 8.02 MiB | 1.5% | 1.6 |  |
| 5 | `dev_pct` | `Float64` | default | 1.32 MiB | 0.3% | 9.9 |  |
| 6 | `top_owners` | `Array(String)` | default | 393.68 MiB | 75.0% | 2.6 |  |
| 7 | `top_balances` | `Array(UInt64)` | default | 81.86 MiB | 15.6% | 2.4 |  |
| 8 | `source` | `LowCardinality(String)` | default | 666.06 KiB | 0.1% | 2.5 |  |
| 9 | `venue` | `LowCardinality(String)` | default | 543.38 KiB | 0.1% | 3.1 |  |

### `pulse.pools`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, venue, pool` |
| PRIMARY KEY | `mint, venue, pool` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 3,822,734 |
| Size on disk | 417.05 MiB (ratio 1.5) |
| Parts / partitions | 11 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,853,732 rows in 17,638 new parts (275 rows per part) |
| Reads per day | 2,138 queries, 2,391.3 GB read, 8,051,339 rows read per query, 1096.3 rows returned per query, p95 5,002 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 135.46 MiB | 32.9% | 1.2 | sort, primary |
| 2 | `venue` | `LowCardinality(String)` | default | 2.05 MiB | 0.5% | 1.8 | sort, primary |
| 3 | `pool` | `String` | default | 162.73 MiB | 39.5% | 1.0 | sort, primary |
| 4 | `base_vault` | `String` | default | 16.27 MiB | 3.9% | 1.1 |  |
| 5 | `quote_vault` | `String` | default | 16.27 MiB | 3.9% | 1.1 |  |
| 6 | `quote_mint` | `String` | default | 19.21 MiB | 4.7% | 8.3 |  |
| 7 | `discovered_slot` | `UInt64` | default | 4.57 KiB | 0.0% | 1.8 |  |
| 8 | `retired` | `UInt8` | default | 4.57 KiB | 0.0% | 1.8 |  |
| 9 | `ver` | `UInt64` | default | 17.52 MiB | 4.3% | 1.6 |  |
| 10 | `writer_epoch` | `UInt64` | default | 4.57 KiB | 0.0% | 1.8 |  |
| 11 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 21.16 MiB | 5.1% | 1.4 |  |
| 12 | `sol_reserve_lamports` | `UInt64` | default | 16.15 MiB | 3.9% | 1.8 |  |
| 13 | `quote_decimals` | `UInt8` | default | 1.92 MiB | 0.5% | 1.9 |  |
| 14 | `base_decimals` | `UInt8` | default | 1.61 MiB | 0.4% | 2.2 |  |
| 15 | `pool_kind` | `LowCardinality(String)` | default | 1.59 MiB | 0.4% | 2.3 |  |

### `pulse.wallet_links`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet` |
| PRIMARY KEY | `wallet` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 4,402,496 |
| Size on disk | 383.26 MiB (ratio 1.3) |
| Parts / partitions | 6 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 8,570 rows in 1,668 new parts (5 rows per part) |
| Reads per day | 10,626 queries, 61.7 GB read, 99,036 rows read per query, 45 rows returned per query, p95 246 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | default | 188.65 MiB | 49.5% | 1.0 | sort, primary |
| 2 | `funder` | `String` | default | 141.22 MiB | 37.0% | 1.3 |  |
| 3 | `source` | `LowCardinality(String)` | default | 21.48 KiB | 0.0% | 212.1 |  |
| 4 | `first_seen` | `DateTime64(3, 'UTC')` | default | 25.87 MiB | 6.8% | 1.3 |  |
| 5 | `venue` | `LowCardinality(String)` | default | 21.46 KiB | 0.0% | 212.3 |  |
| 6 | `funded_lamports` | `Nullable(UInt64)` | default | 12.91 MiB | 3.4% | 2.9 |  |
| 7 | `funded_at` | `Nullable(DateTime('UTC'))` | default | 10.80 MiB | 2.8% | 1.9 |  |
| 8 | `walk_final` | `UInt8` | default | 163.03 KiB | 0.0% | 2.6 |  |
| 9 | `first_tx_at` | `Nullable(DateTime('UTC'))` | default | 1.63 MiB | 0.4% | 1.3 |  |

### `pulse.slot_expected`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(flushed_at)` |
| ORDER BY | `slot, writer_epoch` |
| PRIMARY KEY | `slot, writer_epoch` |
| Index granularity | 8192 |
| TTL | `flushed_at + toIntervalDay(90)` |
| Storage policy | default |
| Rows | 27,226,053 |
| Size on disk | 339.23 MiB (ratio 2.5) |
| Parts / partitions | 156 / 76 (68 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 402,015 rows in 16,777 new parts (24 rows per part) |
| Reads per day | 869 queries, 1.1 GB read, 93,342 rows read per query, 1800 rows returned per query, p95 36 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `slot` | `UInt64` | default | 88.43 MiB | 30.7% | 2.0 | sort, primary |
| 2 | `writer_epoch` | `UInt64` | default | 825.19 KiB | 0.3% | 219.2 | sort, primary |
| 3 | `expected_txs` | `UInt32` | default | 64.75 MiB | 22.5% | 1.4 |  |
| 4 | `expected_rows` | `UInt32` | default | 64.55 MiB | 22.4% | 1.4 |  |
| 5 | `committed_rows` | `UInt32` | default | 64.42 MiB | 22.4% | 1.4 |  |
| 6 | `chain` | `LowCardinality(String)` | default | 110.93 KiB | 0.0% | 204.2 |  |
| 7 | `flushed_at` | `DateTime` | default | 5.09 MiB | 1.8% | 17.3 | partition |

### `pulse.wallet_links_prev_g8192`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet` |
| PRIMARY KEY | `wallet` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 3,648,166 |
| Size on disk | 310.78 MiB (ratio 1.3) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | default | 156.77 MiB | 50.4% | 1.0 | sort, primary |
| 2 | `funder` | `String` | default | 115.11 MiB | 37.0% | 1.4 |  |
| 3 | `source` | `LowCardinality(String)` | default | 16.76 KiB | 0.0% | 212.9 |  |
| 4 | `first_seen` | `DateTime64(3, 'UTC')` | default | 21.74 MiB | 7.0% | 1.3 |  |
| 5 | `venue` | `LowCardinality(String)` | default | 16.76 KiB | 0.0% | 213.0 |  |
| 6 | `funded_lamports` | `Nullable(UInt64)` | default | 9.21 MiB | 3.0% | 3.4 |  |
| 7 | `funded_at` | `Nullable(DateTime('UTC'))` | default | 7.89 MiB | 2.5% | 2.2 |  |

### `pulse.mint_price_summary`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 5,028,035 |
| Size on disk | 277.53 MiB (ratio 1.1) |
| Parts / partitions | 8 / 1 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,205,314 rows in 17,354 new parts (185 rows per part) |
| Reads per day | 125,383 queries, 304.4 GB read, 43,591 rows read per query, 4.9 rows returned per query, p95 175 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 191.72 MiB | 72.8% | 1.1 | sort, primary |
| 2 | `ath_high` | `SimpleAggregateFunction(max, Float64)` | default | 34.82 MiB | 13.2% | 1.0 |  |
| 3 | `first_ts` | `SimpleAggregateFunction(min, DateTime)` | default | 18.33 MiB | 7.0% | 1.0 |  |
| 4 | `last_ts` | `SimpleAggregateFunction(max, DateTime)` | default | 18.33 MiB | 7.0% | 1.0 |  |

### `pulse.fee_claims`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `claimer, block_time, signature, event_index` |
| PRIMARY KEY | `claimer, block_time, signature, event_index` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 2,989,244 |
| Size on disk | 268.98 MiB (ratio 2.3) |
| Parts / partitions | 8 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 50,706 rows in 9,690 new parts (5 rows per part) |
| Reads per day | 4 queries, 0.0 GB read, 49,095 rows read per query, 5.8 rows returned per query, p95 48 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `claimer` | `String` | ZSTD(1) | 25.53 MiB | 9.6% | 5.0 | sort, primary |
| 2 | `venue` | `LowCardinality(String)` | default | 486.39 KiB | 0.2% | 6.0 |  |
| 3 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 11.85 MiB | 4.4% | 1.9 | sort, primary |
| 4 | `slot` | `UInt64` | default | 13.34 MiB | 5.0% | 1.7 |  |
| 5 | `signature` | `String` | ZSTD(1) | 174.70 MiB | 65.5% | 1.4 | sort, primary |
| 6 | `event_index` | `Int32` | default | 990.63 KiB | 0.4% | 11.4 | sort, primary |
| 7 | `mint` | `String` | ZSTD(1) | 882.29 KiB | 0.3% | 5.4 |  |
| 8 | `quote_mint` | `String` | ZSTD(1) | 3.82 MiB | 1.4% | 28.5 |  |
| 9 | `quote_amount_raw` | `UInt64` | default | 15.32 MiB | 5.7% | 1.5 |  |
| 10 | `base_amount_raw` | `UInt64` | default | 7.68 KiB | 0.0% | 1.3 |  |
| 11 | `writer_epoch` | `UInt64` | default | 4.14 MiB | 1.6% | 5.5 |  |
| 12 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 15.57 MiB | 5.8% | 1.5 |  |

### `pulse.holder_book_meta`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 4,011,607 |
| Size on disk | 242.12 MiB (ratio 1.4) |
| Parts / partitions | 6 / 1 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 75,210 rows in 14,516 new parts (5 rows per part) |
| Reads per day | 17,958 queries, 49.9 GB read, 51,450 rows read per query, 0.6 rows returned per query, p95 31 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 156.72 MiB | 67.0% | 1.1 | sort, primary |
| 2 | `complete` | `UInt8` | default | 86.60 KiB | 0.0% | 1.8 |  |
| 3 | `boot_epoch` | `UInt32` | default | 332.78 KiB | 0.1% | 3.4 |  |
| 4 | `holders_est` | `UInt32` | default | 423.11 KiB | 0.2% | 2.5 |  |
| 5 | `as_of` | `DateTime64(3, 'UTC')` | default | 22.84 MiB | 9.8% | 1.3 |  |
| 6 | `last_walk_slot` | `UInt64` | default | 803.27 KiB | 0.3% | 2.8 |  |
| 7 | `armed_slot` | `UInt64` | default | 777.92 KiB | 0.3% | 2.8 |  |
| 8 | `supply_raw` | `UInt128` | default | 5.17 MiB | 2.2% | 11.5 |  |
| 9 | `supply_resolved` | `UInt8` | default | 2.10 MiB | 0.9% | 1.8 |  |
| 10 | `ver` | `UInt64` | default | 21.88 MiB | 9.4% | 1.4 |  |
| 11 | `writer_epoch` | `UInt64` | default | 2.35 KiB | 0.0% | 3.5 |  |
| 12 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 22.80 MiB | 9.7% | 1.3 |  |
| 13 | `covered_through_slot` | `UInt64` | default | 2.35 KiB | 0.0% | 3.5 |  |

### `pulse.coverage`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 3,842,670 |
| Size on disk | 235.35 MiB (ratio 1.2) |
| Parts / partitions | 10 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 66,185 rows in 10,144 new parts (7 rows per part) |
| Reads per day | 45,800 queries, 114.4 GB read, 41,674 rows read per query, 0.9 rows returned per query, p95 25 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 150.70 MiB | 65.6% | 1.1 | sort, primary |
| 2 | `birth_slot` | `UInt64` | default | 17.93 MiB | 7.8% | 1.6 |  |
| 3 | `have_from` | `UInt64` | default | 18.29 MiB | 8.0% | 1.6 |  |
| 4 | `have_to` | `UInt64` | default | 18.15 MiB | 7.9% | 1.6 |  |
| 5 | `reached_birth` | `UInt8` | default | 1.07 MiB | 0.5% | 3.3 |  |
| 6 | `updated_at` | `DateTime64(3, 'UTC')` | default | 21.93 MiB | 9.5% | 1.3 |  |
| 7 | `venue` | `LowCardinality(String)` | default | 1.54 MiB | 0.7% | 2.3 |  |

### `pulse.candles_usd_1s_repair_stage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1,414,580 |
| Size on disk | 105.94 MiB (ratio 2.0) |
| Parts / partitions | 5 / 3 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 279.94 KiB | 0.3% | 220.1 | sort, primary |
| 2 | `ts` | `DateTime` | default | 5.37 MiB | 5.1% | 1.0 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 21.05 MiB | 19.9% | 1.4 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 10.47 MiB | 9.9% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 10.49 MiB | 9.9% | 1.0 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 21.11 MiB | 19.9% | 1.4 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 10.67 MiB | 10.1% | 1.0 |  |
| 8 | `vol_usd` | `SimpleAggregateFunction(sum, Float64)` | default | 10.82 MiB | 10.2% | 1.0 |  |
| 9 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 10.57 MiB | 10.0% | 1.0 |  |
| 10 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.22 MiB | 1.2% | 8.9 |  |
| 11 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 2.08 MiB | 2.0% | 5.2 |  |
| 12 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.73 MiB | 1.6% | 6.2 |  |

### `pulse.graduations`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 516,842 |
| Size on disk | 73.95 MiB (ratio 1.1) |
| Parts / partitions | 9 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 2,785 rows in 2,548 new parts (1 rows per part) |
| Reads per day | 22,792 queries, 225.4 GB read, 215,200 rows read per query, 833.9 rows returned per query, p95 105 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 2.58 MiB | 3.8% | 1.4 |  |
| 2 | `slot` | `UInt64` | default | 2.31 MiB | 3.4% | 1.6 |  |
| 3 | `signature` | `String` | default | 40.38 MiB | 59.4% | 1.0 |  |
| 4 | `mint` | `String` | default | 19.97 MiB | 29.4% | 1.0 | sort, primary |
| 5 | `version` | `LowCardinality(String)` | default | 207.80 KiB | 0.3% | 2.2 |  |
| 6 | `target_dex` | `LowCardinality(String)` | default | 223.05 KiB | 0.3% | 2.1 |  |
| 7 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 2.05 MiB | 3.0% | 1.8 |  |
| 8 | `venue` | `LowCardinality(String)` | default | 217.75 KiB | 0.3% | 2.1 |  |

### `pulse.token_completeness`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, facet` |
| PRIMARY KEY | `mint, facet` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 5,170,194 |
| Size on disk | 64.20 MiB (ratio 4.9) |
| Parts / partitions | 8 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 110,766 rows in 28,858 new parts (4 rows per part) |
| Reads per day | 29,208 queries, 56.9 GB read, 36,671 rows read per query, 0.3 rows returned per query, p95 20 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 37.02 MiB | 58.7% | 5.9 | sort, primary |
| 2 | `facet` | `LowCardinality(String)` | default | 72.35 KiB | 0.1% | 68.7 | sort, primary |
| 3 | `state` | `LowCardinality(String)` | default | 613.59 KiB | 1.0% | 8.1 |  |
| 4 | `verified_at` | `DateTime64(3, 'UTC')` | default | 12.28 MiB | 19.5% | 3.2 |  |
| 5 | `source` | `LowCardinality(String)` | default | 843.70 KiB | 1.3% | 5.9 |  |
| 6 | `ver` | `UInt64` | default | 12.28 MiB | 19.5% | 3.2 |  |

### `pulse.candles_1s_repair_stage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 851,372 |
| Size on disk | 58.16 MiB (ratio 2.2) |
| Parts / partitions | 4 / 2 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 171.72 KiB | 0.3% | 217.5 | sort, primary |
| 2 | `ts` | `DateTime` | default | 3.23 MiB | 5.6% | 1.0 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 12.77 MiB | 22.0% | 1.4 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 6.07 MiB | 10.4% | 1.1 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 6.10 MiB | 10.5% | 1.1 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 12.80 MiB | 22.0% | 1.4 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 6.38 MiB | 11.0% | 1.0 |  |
| 8 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 6.35 MiB | 10.9% | 1.0 |  |
| 9 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 894.90 KiB | 1.5% | 7.4 |  |
| 10 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.33 MiB | 2.3% | 4.9 |  |
| 11 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.15 MiB | 2.0% | 5.7 |  |
| 12 | `vol_sol_off` | `SimpleAggregateFunction(sum, Float64)` | default | 1.46 KiB | 0.0% | 1.4 |  |
| 13 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 1.46 KiB | 0.0% | 1.4 |  |
| 14 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 682 B | 0.0% | 3.0 |  |
| 15 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 545 B | 0.0% | 2.9 |  |
| 16 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 469 B | 0.0% | 3.2 |  |
| 17 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 894.90 KiB | 1.5% | 7.4 |  |

### `pulse.candles_usd_1m_repair_stage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 565,096 |
| Size on disk | 44.11 MiB (ratio 1.9) |
| Parts / partitions | 13 / 10 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 151.74 KiB | 0.4% | 133.8 | sort, primary |
| 2 | `ts` | `DateTime` | default | 491.92 KiB | 1.3% | 3.7 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 7.75 MiB | 21.3% | 1.3 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 3.56 MiB | 9.8% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 3.56 MiB | 9.8% | 1.0 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 7.76 MiB | 21.3% | 1.3 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 3.55 MiB | 9.8% | 1.0 |  |
| 8 | `vol_usd` | `SimpleAggregateFunction(sum, Float64)` | default | 3.58 MiB | 9.8% | 1.0 |  |
| 9 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 3.57 MiB | 9.8% | 1.0 |  |
| 10 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 880.33 KiB | 2.4% | 4.1 |  |
| 11 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 820.10 KiB | 2.2% | 4.4 |  |
| 12 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 727.86 KiB | 2.0% | 5.0 |  |

### `pulse.candles_1m_repair_stage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, ts` |
| PRIMARY KEY | `mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 565,096 |
| Size on disk | 41.01 MiB (ratio 2.1) |
| Parts / partitions | 13 / 10 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 151.74 KiB | 0.4% | 133.8 | sort, primary |
| 2 | `ts` | `DateTime` | default | 491.92 KiB | 1.4% | 3.7 | partition, sort, primary |
| 3 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 7.73 MiB | 22.9% | 1.3 |  |
| 4 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 3.55 MiB | 10.5% | 1.0 |  |
| 5 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 3.55 MiB | 10.5% | 1.0 |  |
| 6 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 7.74 MiB | 22.9% | 1.3 |  |
| 7 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 3.55 MiB | 10.5% | 1.0 |  |
| 8 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 3.57 MiB | 10.6% | 1.0 |  |
| 9 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 880.33 KiB | 2.5% | 4.1 |  |
| 10 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 820.10 KiB | 2.4% | 4.4 |  |
| 11 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 727.86 KiB | 2.1% | 5.0 |  |
| 12 | `vol_sol_off` | `SimpleAggregateFunction(sum, Float64)` | default | 68.48 KiB | 0.2% | 6.2 |  |
| 13 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 68.34 KiB | 0.2% | 6.2 |  |
| 14 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 25.39 KiB | 0.1% | 16.7 |  |
| 15 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 13.04 KiB | 0.0% | 3.1 |  |
| 16 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 13.29 KiB | 0.0% | 3.2 |  |
| 17 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 880.33 KiB | 2.5% | 4.1 |  |

### `pulse.dex_checked`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 818,074 |
| Size on disk | 28.21 MiB (ratio 1.5) |
| Parts / partitions | 8 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 27,512 rows in 13,193 new parts (2 rows per part) |
| Reads per day | 1,522 queries, 32.8 GB read, 406,665 rows read per query, 1.1 rows returned per query, p95 341 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 21.55 MiB | 84.8% | 1.5 | sort, primary |
| 2 | `checked_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 3.74 MiB | 14.7% | 1.5 |  |
| 3 | `source` | `LowCardinality(String)` | default | 3.52 KiB | 0.0% | 204.3 |  |
| 4 | `had_orders` | `UInt8` | default | 124.35 KiB | 0.5% | 3.9 |  |

### `pulse.axiom_users`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `wallet` |
| PRIMARY KEY | `wallet` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 582,375 |
| Size on disk | 26.93 MiB (ratio 1.0) |
| Parts / partitions | 7 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 6,548 rows in 1,910 new parts (3 rows per part) |
| Reads per day | 10 queries, 0.4 GB read, 564,882 rows read per query, 275186.9 rows returned per query, p95 2,139 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | default | 18.44 MiB | 93.3% | 1.0 | sort, primary |
| 2 | `source` | `LowCardinality(String)` | default | 196.87 KiB | 1.0% | 2.1 |  |
| 3 | `first_seen` | `DateTime` | default | 1.13 MiB | 5.7% | 1.4 |  |

### `pulse.holder_book`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, snap_ts, owner` |
| PRIMARY KEY | `mint, snap_ts, owner` |
| Index granularity | 8192 |
| TTL | `toDateTime(snap_ts) + toIntervalHour(2)` |
| Storage policy | default |
| Rows | 424,450 |
| Size on disk | 20.33 MiB (ratio 2.1) |
| Parts / partitions | 6 / 1 (5 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,954,618 rows in 114 new parts (43,525 rows per part) |
| Reads per day | 768 queries, 2.7 GB read, 51,368 rows read per query, 9.9 rows returned per query, p95 129 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 76.81 KiB | 0.4% | 240.4 | sort, primary |
| 2 | `snap_ts` | `DateTime64(3, 'UTC')` | default | 15.22 KiB | 0.1% | 217.8 | sort, primary |
| 3 | `owner` | `String` | default | 18.26 MiB | 89.9% | 1.0 | sort, primary |
| 4 | `balance` | `UInt64` | default | 1.97 MiB | 9.7% | 1.6 |  |

### `pulse.candles_q_1s_repair_stage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, quote_mint, ts` |
| PRIMARY KEY | `mint, quote_mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 257,164 |
| Size on disk | 19.39 MiB (ratio 2.7) |
| Parts / partitions | 3 / 2 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 51.75 KiB | 0.3% | 213.7 | sort, primary |
| 2 | `quote_mint` | `String` | default | 49.27 KiB | 0.2% | 228.7 | sort, primary |
| 3 | `ts` | `DateTime` | default | 996.63 KiB | 5.0% | 1.0 | partition, sort, primary |
| 4 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 3.73 MiB | 19.3% | 1.4 |  |
| 5 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 1.82 MiB | 9.4% | 1.1 |  |
| 6 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 1.78 MiB | 9.2% | 1.1 |  |
| 7 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 3.79 MiB | 19.6% | 1.4 |  |
| 8 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 1.97 MiB | 10.2% | 1.0 |  |
| 9 | `vol_quote` | `SimpleAggregateFunction(sum, Float64)` | default | 1.89 MiB | 9.8% | 1.0 |  |
| 10 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 1.90 MiB | 9.8% | 1.0 |  |
| 11 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 317.12 KiB | 1.6% | 6.3 |  |
| 12 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 417.68 KiB | 2.1% | 4.8 |  |
| 13 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 395.72 KiB | 2.0% | 5.1 |  |
| 14 | `vol_quote_off` | `SimpleAggregateFunction(sum, Float64)` | default | 861 B | 0.0% | 1.2 |  |
| 15 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 854 B | 0.0% | 1.2 |  |
| 16 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 354 B | 0.0% | 3.0 |  |
| 17 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 288 B | 0.0% | 2.6 |  |
| 18 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 281 B | 0.0% | 2.7 |  |
| 19 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 317.12 KiB | 1.6% | 6.3 |  |

### `pulse.mint_first_fill`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 315,878 |
| Size on disk | 18.82 MiB (ratio 1.1) |
| Parts / partitions | 7 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 1,933,709 rows in 9,342 new parts (207 rows per part) |
| Reads per day | 4,713 queries, 7.2 GB read, 19,335 rows read per query, 1 rows returned per query, p95 62 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 8.61 MiB | 67.8% | 1.1 | sort, primary |
| 2 | `first_fill` | `AggregateFunction(argMin, Tuple(Float64, UInt32), Tuple(UInt64, Int32))` | default | 4.08 MiB | 32.2% | 1.3 |  |

### `pulse.trade_key_breaks`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(detected_at)` |
| ORDER BY | `day, mint, kind` |
| PRIMARY KEY | `day, mint, kind` |
| Index granularity | 8192 |
| TTL | `toDateTime(detected_at) + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 151,924 |
| Size on disk | 12.91 MiB (ratio 2.1) |
| Parts / partitions | 6 / 3 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 601 rows in 12 new parts (53 rows per part) |
| Reads per day | 134 queries, 0.6 GB read, 131,600 rows read per query, 1 rows returned per query, p95 307 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 569 B | 0.0% | 179.3 |  |
| 2 | `day` | `Date` | default | 1.05 KiB | 0.0% | 189.4 | sort, primary |
| 3 | `mint` | `String` | default | 1.04 MiB | 12.6% | 4.1 | sort, primary |
| 4 | `kind` | `LowCardinality(String)` | default | 1.70 KiB | 0.0% | 58.6 | sort, primary |
| 5 | `slot` | `UInt64` | default | 205.28 KiB | 2.4% | 3.9 |  |
| 6 | `signature` | `String` | default | 6.63 MiB | 80.1% | 1.3 |  |
| 7 | `event_index` | `Int32` | default | 60.61 KiB | 0.7% | 6.6 |  |
| 8 | `venue` | `LowCardinality(String)` | default | 28.84 KiB | 0.3% | 3.5 |  |
| 9 | `kept` | `UInt8` | default | 1.34 KiB | 0.0% | 74.2 |  |
| 10 | `other_mint` | `String` | default | 121.53 KiB | 1.4% | 10.3 |  |
| 11 | `other_slot` | `UInt64` | default | 33.43 KiB | 0.4% | 23.8 |  |
| 12 | `detected_at` | `DateTime64(3, 'UTC')` | default | 166.33 KiB | 2.0% | 4.8 | partition |

### `pulse.ingest_breaks`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `kind, slot_from, slot_to` |
| PRIMARY KEY | `kind, slot_from, slot_to` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 192,413 |
| Size on disk | 6.59 MiB (ratio 4.6) |
| Parts / partitions | 3 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 412 rows in 146 new parts (3 rows per part) |
| Reads per day | 4,829 queries, 17.6 GB read, 94,089 rows read per query, 5.1 rows returned per query, p95 70 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `kind` | `LowCardinality(String)` | default | 1.08 KiB | 0.0% | 163.1 | sort, primary |
| 2 | `slot_from` | `UInt64` | default | 727.91 KiB | 12.9% | 1.9 | sort, primary |
| 3 | `slot_to` | `UInt64` | default | 727.95 KiB | 12.9% | 1.9 | sort, primary |
| 4 | `expected` | `UInt64` | default | 480.30 KiB | 8.5% | 2.9 |  |
| 5 | `landed` | `UInt64` | default | 506.83 KiB | 9.0% | 2.8 |  |
| 6 | `detail` | `String` | default | 2.95 MiB | 53.5% | 6.7 |  |
| 7 | `status` | `LowCardinality(String)` | default | 5.37 KiB | 0.1% | 32.9 |  |
| 8 | `detected_at` | `DateTime` | default | 69.81 KiB | 1.2% | 10.1 |  |
| 9 | `updated_at` | `DateTime64(3)` | default | 111.64 KiB | 2.0% | 12.6 |  |
| 10 | `chain` | `LowCardinality(String)` | default | 914 B | 0.0% | 197.8 |  |

### `pulse.liquidity_events`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, block_time, signature, pool` |
| PRIMARY KEY | `mint, block_time, signature, pool` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 31,669 |
| Size on disk | 6.52 MiB (ratio 1.3) |
| Parts / partitions | 4 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,811 rows in 4,369 new parts (1 rows per part) |
| Reads per day | 357 queries, 1.2 GB read, 10,559 rows read per query, 2.9 rows returned per query, p95 24 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `pool` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `signature` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 8 | `provider` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `sol_amount_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `token_amount_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `token_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `pool_sol_after_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `pool_token_after_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `closes_position` | `Bool` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `pool_drained` | `Bool` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.creates_mint_genesis`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 21,275 |
| Size on disk | 3.78 MiB (ratio 1.1) |
| Parts / partitions | 6 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,130 rows in 3,130 new parts (1 rows per part) |
| Reads per day | 96 queries, 0.1 GB read, 6,484 rows read per query, 0.5 rows returned per query, p95 17 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `creator` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `signature` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.creator_launch_history`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `creator` |
| PRIMARY KEY | `creator` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 56,459 |
| Size on disk | 3.13 MiB (ratio 1.3) |
| Parts / partitions | 2 / 1 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 0 queries, 0.0 GB read, 56,459 rows read per query, 1.3 rows returned per query, p95 80 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `creator` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `filled_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `pump_created` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `pump_migrated` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `dbc_created` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `dbc_migrated` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `launchlab_created` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `launchlab_migrated` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `complete` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `pages` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `read_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.wallet_transfers`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(block_time)` |
| ORDER BY | `owner, slot, signature, event_index` |
| PRIMARY KEY | `owner, slot, signature, event_index` |
| Index granularity | 8192 |
| TTL | `toDateTime(ingest_time) + toIntervalDay(90) TO VOLUME 'cold'` |
| Storage policy | hot_cold |
| Rows | 23,855 |
| Size on disk | 3.13 MiB (ratio 1.6) |
| Parts / partitions | 205 / 116 (204 parts under 1,000 rows) |
| Disks | blob,default |
| Inserts per day | 447 rows in 296 new parts (2 rows per part) |
| Reads per day | 294 queries, 0.0 GB read, 198 rows read per query, 1 rows returned per query, p95 166 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 | partition |
| 2 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `signature` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `event_index` | `Int32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `owner` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `direction` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `counterparty` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `mint` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `amount_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.dex_orders`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, order_type, payment_at, observed_at` |
| PRIMARY KEY | `mint, order_type, payment_at, observed_at` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 105,582 |
| Size on disk | 2.92 MiB (ratio 2.8) |
| Parts / partitions | 4 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 1,665 rows in 978 new parts (2 rows per part) |
| Reads per day | 1,857 queries, 1.6 GB read, 14,971 rows read per query, 10.1 rows returned per query, p95 23 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `order_type` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `payment_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `status` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `observed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candle_repair_queue`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `day, mint` |
| PRIMARY KEY | `day, mint` |
| Index granularity | 8192 |
| TTL | `makeDate(intDiv(day, 10000), intDiv(day, 100) % 100, day % 100) + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 42,734 |
| Size on disk | 2.36 MiB (ratio 2.1) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 4,453 queries, 17.1 GB read, 45,230 rows read per query, 0.6 rows returned per query, p95 108 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `attempts` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `detail` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `ver` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `finished_ms` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.venue_reconciler_price_events`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, observed_at` |
| PRIMARY KEY | `mint, observed_at` |
| Index granularity | 1024 |
| TTL | `toDateTime(observed_at) + toIntervalDay(90)` |
| Storage policy | default |
| Rows | 49,395 |
| Size on disk | 2.21 MiB (ratio 2.1) |
| Parts / partitions | 4 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 527 rows in 527 new parts (1 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `dex` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `event` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `price_sol` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 5 | `price_sol_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `liquidity_sol` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 7 | `liquidity_sol_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `observed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 9 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |

### `pulse.token_boosts`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, payment_at, boost_id` |
| PRIMARY KEY | `mint, payment_at, boost_id` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 138,480 |
| Size on disk | 2.07 MiB (ratio 6.6) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 2,003 rows in 399 new parts (5 rows per part) |
| Reads per day | 2,071 queries, 0.9 GB read, 8,303 rows read per query, 0.3 rows returned per query, p95 18 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 414.31 KiB | 19.6% | 14.6 | sort, primary |
| 2 | `payment_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 273.77 KiB | 13.0% | 3.9 | sort, primary |
| 3 | `boost_id` | `String` | ZSTD(1) | 646.49 KiB | 30.6% | 4.4 | sort, primary |
| 4 | `amount` | `UInt32` | default | 74.41 KiB | 3.5% | 7.3 |  |
| 5 | `observed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 336.59 KiB | 15.9% | 3.2 |  |
| 6 | `source` | `LowCardinality(String)` | default | 746 B | 0.0% | 185.9 |  |
| 7 | `writer_epoch` | `UInt64` | default | 104.61 KiB | 5.0% | 10.3 |  |
| 8 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 260.24 KiB | 12.3% | 4.2 |  |

### `pulse.candles_q_1m_repair_stage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(ts)` |
| ORDER BY | `mint, quote_mint, ts` |
| PRIMARY KEY | `mint, quote_mint, ts` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 21,128 |
| Size on disk | 1.69 MiB (ratio 2.5) |
| Parts / partitions | 7 / 6 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 4.58 KiB | 0.4% | 143.8 | sort, primary |
| 2 | `quote_mint` | `String` | default | 3.82 KiB | 0.3% | 176.3 | sort, primary |
| 3 | `ts` | `DateTime` | default | 23.41 KiB | 1.9% | 2.6 | partition, sort, primary |
| 4 | `open` | `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))` | default | 243.77 KiB | 20.0% | 1.3 |  |
| 5 | `high` | `SimpleAggregateFunction(max, Float64)` | default | 109.12 KiB | 9.0% | 1.1 |  |
| 6 | `low` | `SimpleAggregateFunction(min, Float64)` | default | 107.05 KiB | 8.8% | 1.1 |  |
| 7 | `close` | `AggregateFunction(argMax, Float64, Tuple(UInt64, Int32))` | default | 245.09 KiB | 20.1% | 1.3 |  |
| 8 | `vol_sol` | `SimpleAggregateFunction(sum, Float64)` | default | 120.36 KiB | 9.9% | 1.0 |  |
| 9 | `vol_quote` | `SimpleAggregateFunction(sum, Float64)` | default | 118.68 KiB | 9.7% | 1.0 |  |
| 10 | `vol_token` | `SimpleAggregateFunction(sum, Float64)` | default | 119.75 KiB | 9.8% | 1.0 |  |
| 11 | `trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 29.48 KiB | 2.4% | 4.1 |  |
| 12 | `buys` | `SimpleAggregateFunction(sum, UInt64)` | default | 27.41 KiB | 2.2% | 4.4 |  |
| 13 | `sells` | `SimpleAggregateFunction(sum, UInt64)` | default | 26.27 KiB | 2.2% | 4.6 |  |
| 14 | `vol_quote_off` | `SimpleAggregateFunction(sum, Float64)` | default | 3.80 KiB | 0.3% | 1.1 |  |
| 15 | `vol_token_off` | `SimpleAggregateFunction(sum, Float64)` | default | 3.82 KiB | 0.3% | 1.1 |  |
| 16 | `trades_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 1.28 KiB | 0.1% | 3.2 |  |
| 17 | `buys_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 932 B | 0.1% | 2.6 |  |
| 18 | `sells_off` | `SimpleAggregateFunction(sum, UInt64)` | default | 895 B | 0.1% | 2.8 |  |
| 19 | `split_trades` | `SimpleAggregateFunction(sum, UInt64)` | default | 29.48 KiB | 2.4% | 4.1 |  |

### `pulse.mint_daily_repair_pending`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `mint, day` |
| PRIMARY KEY | `mint, day` |
| Index granularity | 8192 |
| TTL | `toDateTime(intDiv(ver, 1000)) + toIntervalDay(30) WHERE state = 0` |
| Storage policy | default |
| Rows | 35,468 |
| Size on disk | 1.33 MiB (ratio 1.5) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 316 rows in 26 new parts (12 rows per part) |
| Reads per day | 12,980 queries, 3.5 GB read, 5,036 rows read per query, 267.7 rows returned per query, p95 26 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `state` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `ver` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.transfers_backfill_capped`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `lane, mint` |
| PRIMARY KEY | `lane, mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 14,460 |
| Size on disk | 921.35 KiB (ratio 1.9) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 34 rows in 12 new parts (3 rows per part) |
| Reads per day | 2 queries, 0.0 GB read, 14,449 rows read per query, 4.6 rows returned per query, p95 94 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `lane` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `create_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `span_from` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `span_to` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `resume_token` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `done` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `updated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.shed_ranges`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMM(shed_at)` |
| ORDER BY | ``table`, partition, min_slot, reason` |
| PRIMARY KEY | ``table`, partition, min_slot, reason` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 44,758 |
| Size on disk | 829.80 KiB (ratio 2.1) |
| Parts / partitions | 8 / 5 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 44,800 rows in 2,737 new parts (16 rows per part) |
| Reads per day | 27 queries, 0.0 GB read, 6,375 rows read per query, 6.5 rows returned per query, p95 145 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `table` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `partition` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `min_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `max_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 7 | `recovered` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `shed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | partition |

### `pulse.sol_usd_minute`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMM(minute)` |
| ORDER BY | `minute` |
| PRIMARY KEY | `minute` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 50,362 |
| Size on disk | 593.25 KiB (ratio 1.7) |
| Parts / partitions | 2 / 2 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 0 queries, 4.2 GB read, 157,050,969 rows read per query, 1 rows returned per query, p95 5,814 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `minute` | `DateTime` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `rate` | `Float64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `written_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.holder_walk_cursor`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 7,416 |
| Size on disk | 511.87 KiB (ratio 1.4) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,752 rows in 4,752 new parts (1 rows per part) |
| Reads per day | 2 queries, 0.0 GB read, 5,143 rows read per query, 5140.2 rows returned per query, p95 86 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `walk_epoch` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `phase` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `walk_cursor` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `walk_started_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `watermark_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `walk_pages` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `owners` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `completed` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `credit_day` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `credits_on_day` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `updated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `seq` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.creates_provisional`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, signature` |
| PRIMARY KEY | `mint, signature` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 600 |
| Size on disk | 106.15 KiB (ratio 1.2) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 15 rows in 14 new parts (1 rows per part) |
| Reads per day | 43 queries, 2.2 GB read, 953,401 rows read per query, 778668.3 rows returned per query, p95 6,314 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 2 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `signature` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `creator` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `name` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `symbol` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `uri` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `cashback_enabled` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candle_repair_publish`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `day` |
| PRIMARY KEY | `day` |
| Index granularity | 8192 |
| TTL | `makeDate(intDiv(day, 10000), intDiv(day, 100) % 100, day % 100) + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 16 |
| Size on disk | 61.18 KiB (ratio 1.1) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 1,420 queries, 0.1 GB read, 16 rows read per query, 0 rows returned per query, p95 15 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `target` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `mints` | `Array(String)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `owner` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `ver` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.txs_undecodable`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMMDD(window_start)` |
| ORDER BY | `venue, window_start` |
| PRIMARY KEY | `venue, window_start` |
| Index granularity | 8192 |
| TTL | `toDateTime(window_start) + toIntervalDay(14)` |
| Storage policy | default |
| Rows | 171 |
| Size on disk | 44.60 KiB (ratio 0.9) |
| Parts / partitions | 19 / 13 (19 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 6 rows in 6 new parts (1 rows per part) |
| Reads per day | 877 queries, 0.0 GB read, 250 rows read per query, 0.7 rows returned per query, p95 17 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 2 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `window_start` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 4 | `program` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `tx_count` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `first_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `last_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `signatures` | `Array(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `sampled` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `discriminators` | `Array(String)` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `redriven_at` | `Nullable(DateTime64(3, 'UTC'))` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `redrive_outcome` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.transfers_rebuild_log`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `kind, month, lo` |
| PRIMARY KEY | `kind, month, lo` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 192 |
| Size on disk | 20.74 KiB (ratio 1.2) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `month` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `lo` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `hi` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `old_keys` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `new_keys` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `old_xor` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `new_xor` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `t1` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `t2` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `note` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `updated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candle_day_trust`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `rung, day` |
| PRIMARY KEY | `rung, day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 402 |
| Size on disk | 16.76 KiB (ratio 3.7) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 62 rows in 62 new parts (1 rows per part) |
| Reads per day | 1,661 queries, 0.0 GB read, 399 rows read per query, 381.6 rows returned per query, p95 44 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `rung` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `trusted` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `formula_version` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `detail` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `source_watermark` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `short_mints` | `Array(String)` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candles_1m_backfill_ledger`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `day` |
| PRIMARY KEY | `day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 420 |
| Size on disk | 8.75 KiB (ratio 1.4) |
| Parts / partitions | 3 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 2 rows in 2 new parts (1 rows per part) |
| Reads per day | 44,485 queries, 0.1 GB read, 415 rows read per query, 414.5 rows returned per query, p95 10 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `done_at` | `DateTime` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `seed_version` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `source_watermark` | `Int64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.mint_daily_backfill_ledger`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `day` |
| PRIMARY KEY | `day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 448 |
| Size on disk | 4.12 KiB (ratio 0.8) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 1,615 queries, 63.6 GB read, 3,622,120 rows read per query, 288.9 rows returned per query, p95 910 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `done_at` | `DateTime` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.mint_daily_confirmed`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `day` |
| PRIMARY KEY | `day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 116 |
| Size on disk | 3.23 KiB (ratio 0.8) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 7 rows in 7 new parts (1 rows per part) |
| Reads per day | 2 queries, 0.0 GB read, 140 rows read per query, 111.2 rows returned per query, p95 43 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `physical_rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `deduped_rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `confirmed_at` | `DateTime` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.pool_candles_days`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `version, day` |
| PRIMARY KEY | `version, day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 46 |
| Size on disk | 2.41 KiB (ratio 0.7) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 2 rows in 2 new parts (1 rows per part) |
| Reads per day | 788 queries, 0.0 GB read, 41 rows read per query, 37.6 rows returned per query, p95 45 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `version` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `source_rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `source_watermark` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `written_at` | `DateTime64(6, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.slot_shortfall`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `slot` |
| PRIMARY KEY | `slot` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 17 |
| Size on disk | 1.43 KiB (ratio 0.4) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 289 queries, 0.0 GB read, 6 rows read per query, 0 rows returned per query, p95 50 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `notes` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `updated_at` | `DateTime64(3)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.token_card_backfill_ledger`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `unit` |
| PRIMARY KEY | `unit` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 64 |
| Size on disk | 1.17 KiB (ratio 1.3) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `unit` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `rows_written` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `done_at` | `DateTime` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.trades_marks_coverage`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `written_at` |
| PRIMARY KEY | `written_at` |
| Index granularity | 8192 |
| TTL | `written_at + toIntervalDay(365)` |
| Storage policy | default |
| Rows | 30 |
| Size on disk | 1.02 KiB (ratio 0.2) |
| Parts / partitions | 2 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 1,124 queries, 0.4 GB read, 6,567 rows read per query, 1 rows returned per query, p95 30 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `covered_from` | `DateTime('UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 2 | `written_at` | `DateTime('UTC')` | default | 0 B | 0.0% | 0.0 | sort, primary |

### `pulse.transfers_backfill_cursor`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `lane` |
| PRIMARY KEY | `lane` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1 |
| Size on disk | 1.01 KiB (ratio 0.1) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 12 rows in 12 new parts (1 rows per part) |
| Reads per day | 2 queries, 0.0 GB read, 1 rows read per query, 1 rows returned per query, p95 244 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `lane` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `cursor_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `cursor_mint` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `mints_done` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `pages` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `credits` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `done` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `updated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.watermark`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `id` |
| PRIMARY KEY | `id` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 2 |
| Size on disk | 990 B (ratio 0.1) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 15,058 rows in 15,058 new parts (1 rows per part) |
| Reads per day | 2,890 queries, 0.0 GB read, 3 rows read per query, 1 rows returned per query, p95 52 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `id` | `UInt8` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `last_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `heal_from` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `heal_to` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `heal_lossy` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `heal_lossy_from` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `heal_lossy_to` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `updated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.ingest_pins`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `name, pinned_at` |
| PRIMARY KEY | `name, pinned_at` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 17 |
| Size on disk | 986 B (ratio 0.9) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 0 rows in 0 new parts (1 rows per part) |
| Reads per day | 2,806 queries, 0.0 GB read, 541 rows read per query, 1 rows returned per query, p95 8 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `name` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `value` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `pinned_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.schema_fingerprint`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `target` |
| PRIMARY KEY | `target` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1 |
| Size on disk | 752 B (ratio 0.2) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 0 rows in 0 new parts (1 rows per part) |
| Reads per day | 4 queries, 0.0 GB read, 1 rows read per query, 1 rows returned per query, p95 10 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `target` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `fingerprint` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `shape` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `statements` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `build` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `written_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.slot_shortfall_judged`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `slot` |
| PRIMARY KEY | `slot` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 17 |
| Size on disk | 712 B (ratio 0.7) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 289 queries, 0.0 GB read, 6 rows read per query, 0 rows returned per query, p95 50 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `judged_version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `judged_at` | `DateTime64(3)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candle_repair_owner`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `lane` |
| PRIMARY KEY | `lane` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 3 |
| Size on disk | 492 B (ratio 0.3) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 2 rows in 2 new parts (1 rows per part) |
| Reads per day | 1,447 queries, 0.0 GB read, 37 rows read per query, 1 rows returned per query, p95 37 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `lane` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `owner` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.trader_pnl_backfill_ledger`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `day` |
| PRIMARY KEY | `day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `done_at` | `DateTime` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.trade_fee_legs_backfill_coverage`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `tuple()` |
| ORDER BY | `epoch` |
| PRIMARY KEY | `epoch` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `epoch` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `first_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `last_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `first_block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `last_block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `events` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `missing_signatures` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `completed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.trade_fee_legs_backfill`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `toYYYYMM(block_time)` |
| ORDER BY | `mint, signature, event_index` |
| PRIMARY KEY | `mint, signature, event_index` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `signature` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `event_index` | `Int32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | partition |
| 6 | `network_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `counted_tip_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `router_fee_gross_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `written_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.mint_decimals`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `authority` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `observed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `conflicted` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `conflicting_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `conflicting_source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `resolved_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.mint_daily_backfill_null`

| Property | Value |
|---|---|
| Engine | Null |
| PARTITION BY | `none` |
| ORDER BY | `none` |
| PRIMARY KEY | `none` |
| Index granularity | n/a |
| TTL | `none` |
| Storage policy | n/a |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 2 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `signature` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `event_index` | `Int32` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `mint` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `trader` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `creator` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `side` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `ix_name` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `sol_amount_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `token_amount_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `token_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `token_decimals_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `token_decimals_authority` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `token_decimals_source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `creator_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `buyback_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `is_mayhem` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `virtual_sol_reserves` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `virtual_token_reserves` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `real_sol_reserves` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `real_token_reserves` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 24 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 25 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 26 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 27 | `network_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 28 | `counted_tip_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 29 | `router_fee_gross_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 30 | `pool` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 31 | `fee_counted_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 32 | `fee_rule_version` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 33 | `is_wash_dust` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.exports`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `table_name, partition_day` |
| PRIMARY KEY | `table_name, partition_day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `table_name` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `partition_day` | `Date` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `s3_path` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `exported_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candles_q_days`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `family, day` |
| PRIMARY KEY | `family, day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | 634 queries, 0.0 GB read, 0 rows read per query, 0 rows returned per query, p95 11 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `family` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `source_rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `written_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `source_watermark` | `Int64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candle_unsafe_mints`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, day, reason` |
| PRIMARY KEY | `mint, day, reason` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `active` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `batch_affected_rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `batch_first_observed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `batch_last_observed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `details` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.candle_unsafe_days`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `day, reason` |
| PRIMARY KEY | `day, reason` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `active` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `batch_affected_rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `batch_first_observed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `batch_last_observed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `details` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `pulse.mint_decimals_conflicts`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, authority, existing_decimals, observed_decimals` |
| PRIMARY KEY | `mint, authority, existing_decimals, observed_decimals` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `authority` | `UInt8` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `existing_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `observed_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `existing_source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `observed_source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `day` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `observed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `observed_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `version` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

## Database `wallet_tracker`

### `wallet_tracker.raw_tx`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY | `chain, wallet, height, signature` |
| PRIMARY KEY | `chain, wallet, height, signature` |
| Index granularity | 1024 |
| TTL | `none` |
| Storage policy | default |
| Rows | 934,310,238 |
| Size on disk | 596.97 GiB (ratio 6.7) |
| Parts / partitions | 59 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 18,804,680 rows in 20,799 new parts (904 rows per part) |
| Reads per day | 33,633 queries, 9,192.4 GB read, 57,071 rows read per query, 998.1 rows returned per query, p95 2,999 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 12.52 MiB | 0.0% | 72.8 | partition, sort, primary |
| 2 | `wallet` | `String` | default | 198.82 MiB | 0.0% | 201.4 | sort, primary |
| 3 | `height` | `UInt64` | default | 2.57 GiB | 0.4% | 2.7 | sort, primary |
| 4 | `signature` | `String` | default | 77.60 GiB | 13.0% | 1.0 | sort, primary |
| 5 | `tx_index` | `UInt32` | default | 2.46 GiB | 0.4% | 1.4 |  |
| 6 | `block_time` | `DateTime64(3, 'UTC')` | default | 2.54 GiB | 0.4% | 2.7 |  |
| 7 | `source` | `Enum8('stream' = 1, 'backfill' = 2, 'heal' = 3)` | default | 4.10 MiB | 0.0% | 217.5 |  |
| 8 | `norm_version` | `UInt16` | default | 7.97 MiB | 0.0% | 223.7 |  |
| 9 | `body` | `String` | ZSTD(6) | 511.10 GiB | 85.6% | 7.5 |  |
| 10 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 417.49 MiB | 0.1% | 17.1 |  |

### `wallet_tracker.wallet_tx`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY | `chain, wallet, height, signature` |
| PRIMARY KEY | `chain, wallet, height, signature` |
| Index granularity | 2048 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1,599,473,169 |
| Size on disk | 192.86 GiB (ratio 3.0) |
| Parts / partitions | 28 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 52,283,450 rows in 88,395 new parts (591 rows per part) |
| Reads per day | 367,799 queries, 6,321.1 GB read, 128,340 rows read per query, 2789.3 rows returned per query, p95 1,344 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 8.84 MiB | 0.0% | 173.9 | partition, sort, primary |
| 2 | `wallet` | `String` | default | 332.01 MiB | 0.2% | 206.4 | sort, primary |
| 3 | `height` | `UInt64` | default | 4.58 GiB | 2.4% | 2.6 | sort, primary |
| 4 | `tx_index` | `UInt32` | default | 4.08 GiB | 2.1% | 1.5 |  |
| 5 | `signature` | `String` | default | 132.82 GiB | 68.9% | 1.0 | sort, primary |
| 6 | `block_time` | `DateTime64(3, 'UTC')` | default | 4.69 GiB | 2.4% | 2.5 |  |
| 7 | `block_time_src` | `Enum8('unknown' = 0, 'chain' = 1, 'interpolated' = 2)` | default | 6.85 MiB | 0.0% | 222.6 |  |
| 8 | `failed` | `UInt8` | default | 1.66 MiB | 0.0% | 7.8 |  |
| 9 | `err` | `LowCardinality(String)` | default | 11.03 MiB | 0.0% | 140.3 |  |
| 10 | `is_fee_payer` | `UInt8` | default | 202.78 MiB | 0.1% | 7.5 |  |
| 11 | `is_signer` | `UInt8` | default | 205.82 MiB | 0.1% | 7.4 |  |
| 12 | `native_pre` | `UInt128` | default | 7.17 GiB | 3.7% | 3.3 |  |
| 13 | `native_post` | `UInt128` | default | 7.17 GiB | 3.7% | 3.3 |  |
| 14 | `native_delta` | `Int128` | default | 4.28 GiB | 2.2% | 5.6 |  |
| 15 | `wrap_delta` | `Int128` | default | 319.18 MiB | 0.2% | 10.1 |  |
| 16 | `fee_total` | `UInt128` | default | 2.43 GiB | 1.3% | 9.8 |  |
| 17 | `fee_base` | `UInt128` | default | 627.00 MiB | 0.3% | 38.9 |  |
| 18 | `fee_priority` | `UInt128` | default | 2.35 GiB | 1.2% | 10.1 |  |
| 19 | `fee_split_src` | `Enum8('none' = 0, 'sig_count' = 1, 'compute_budget' = 2)` | default | 298.19 MiB | 0.2% | 5.1 |  |
| 20 | `tip` | `UInt128` | default | 713.95 MiB | 0.4% | 30.9 |  |
| 21 | `pf_ours_wallet` | `UInt128` | default | 2.25 MiB | 0.0% | 7.0 |  |
| 22 | `pf_other_wallet` | `UInt128` | default | 640.82 MiB | 0.3% | 20.4 |  |
| 23 | `venue_fee_wallet` | `UInt128` | default | 1.60 MiB | 0.0% | 8.0 |  |
| 24 | `pf_ours_route` | `UInt128` | default | 1.60 MiB | 0.0% | 8.0 |  |
| 25 | `pf_other_route` | `UInt128` | default | 12.38 MiB | 0.0% | 3.8 |  |
| 26 | `pf_ours_quote` | `UInt128` | default | 1.61 MiB | 0.0% | 8.0 |  |
| 27 | `pf_other_quote` | `UInt128` | default | 13.60 MiB | 0.0% | 4.3 |  |
| 28 | `quote_fee_asset` | `String` | default | 4.47 MiB | 0.0% | 30.1 |  |
| 29 | `rent_paid_own` | `UInt128` | default | 244.23 MiB | 0.1% | 33.6 |  |
| 30 | `rent_refund_own` | `UInt128` | default | 46.55 MiB | 0.0% | 26.5 |  |
| 31 | `rent_paid_other` | `UInt128` | default | 205.07 MiB | 0.1% | 22.1 |  |
| 32 | `rent_refund_other` | `UInt128` | default | 4.63 MiB | 0.0% | 11.1 |  |
| 33 | `rent_gifted` | `UInt128` | default | 16.58 MiB | 0.0% | 12.5 |  |
| 34 | `rent_closed_away` | `UInt128` | default | 2.73 MiB | 0.0% | 7.6 |  |
| 35 | `swap_native` | `Int128` | default | 1.83 GiB | 0.9% | 11.2 |  |
| 36 | `transfer_native` | `Int128` | default | 1.35 GiB | 0.7% | 15.7 |  |
| 37 | `unexplained` | `Int128` | default | 1.95 MiB | 0.0% | 7.0 |  |
| 38 | `unattributed_value` | `Int128` | default | 49.01 MiB | 0.0% | 3.1 |  |
| 39 | `leg_count` | `UInt16` | default | 436.92 MiB | 0.2% | 6.6 |  |
| 40 | `class` | `Enum8('unknown' = 0, 'trade' = 1, 'token_swap' = 2, 'transfer' = 3, 'airdrop' = 4, 'fee_only' = 5, 'failed' = 6, 'conversion' = 7, 'lp' = 8, 'mint_burn' = 9)` | default | 253.30 MiB | 0.1% | 6.0 |  |
| 41 | `venue` | `LowCardinality(String)` | default | 414.52 MiB | 0.2% | 3.7 |  |
| 42 | `programs` | `Array(LowCardinality(String))` | default | 2.23 GiB | 1.2% | 7.4 |  |
| 43 | `flags` | `UInt64` | default | 638.75 MiB | 0.3% | 19.1 |  |
| 44 | `source` | `Enum8('stream' = 1, 'backfill' = 2, 'heal' = 3, 'rederive' = 4)` | default | 7.02 MiB | 0.0% | 217.2 |  |
| 45 | `parser_version` | `UInt16` | default | 13.74 MiB | 0.0% | 222.1 |  |
| 46 | `cfg_rev` | `UInt32` | default | 27.34 MiB | 0.0% | 223.2 |  |
| 47 | `writer_epoch` | `UInt32` | default | 29.78 MiB | 0.0% | 204.9 |  |
| 48 | `ver` | `UInt64` | default | 6.19 GiB | 3.2% | 1.9 |  |
| 49 | `is_deleted` | `UInt8` | default | 825.87 KiB | 0.0% | 8.4 |  |
| 50 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 482.65 MiB | 0.2% | 25.3 |  |
| 51 | `transfer_counterparty` | `String` | default | 5.19 GiB | 2.7% | 2.2 |  |
| 52 | `created_mints` | `Array(String)` | default | 189.34 MiB | 0.1% | 65.1 |  |

### `wallet_tracker.legs`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY | `chain, wallet, height, signature, asset` |
| PRIMARY KEY | `chain, wallet, height, signature, asset` |
| Index granularity | 2048 |
| TTL | `none` |
| Storage policy | default |
| Rows | 839,110,318 |
| Size on disk | 107.35 GiB (ratio 2.7) |
| Parts / partitions | 25 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 12,376,456 rows in 82,898 new parts (149 rows per part) |
| Reads per day | 332,135 queries, 3,474.2 GB read, 51,524 rows read per query, 2582.4 rows returned per query, p95 907 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 4.72 MiB | 0.0% | 170.8 | partition, sort, primary |
| 2 | `wallet` | `String` | default | 174.84 MiB | 0.2% | 205.4 | sort, primary |
| 3 | `height` | `UInt64` | default | 2.60 GiB | 2.4% | 2.4 | sort, primary |
| 4 | `tx_index` | `UInt32` | default | 1.88 GiB | 1.8% | 1.7 |  |
| 5 | `signature` | `String` | default | 59.11 GiB | 55.1% | 1.2 | sort, primary |
| 6 | `asset` | `String` | default | 5.80 GiB | 5.4% | 6.0 | sort, primary |
| 7 | `asset_kind` | `Enum8('fungible' = 1, 'native' = 2, 'perp' = 3)` | default | 4.04 MiB | 0.0% | 197.9 |  |
| 8 | `token_program` | `Enum8('none' = 0, 'spl' = 1, 't22' = 2)` | default | 98.02 MiB | 0.1% | 8.2 |  |
| 9 | `role` | `Enum8('position' = 1, 'quote' = 2, 'wrap' = 3)` | default | 135.95 MiB | 0.1% | 5.9 |  |
| 10 | `kind` | `Enum8('unknown' = 0, 'buy' = 1, 'sell' = 2, 'swap_in' = 3, 'swap_out' = 4, 'transfer_in' = 5, 'transfer_out' = 6, 'airdrop' = 7, 'mint' = 8, 'burn' = 9, 'lp_in' = 10, 'lp_out' = 11, 'conversion' = 12)` | default | 280.99 MiB | 0.3% | 2.8 |  |
| 11 | `leg_index` | `UInt16` | default | 92.39 MiB | 0.1% | 17.3 |  |
| 12 | `delta_raw` | `Int128` | default | 4.50 GiB | 4.2% | 2.8 |  |
| 13 | `decimals` | `UInt8` | default | 131.89 MiB | 0.1% | 6.1 |  |
| 14 | `decimals_src` | `Enum8('unknown' = 0, 'tx_meta' = 1, 'conflict' = 2, 'token_meta' = 3)` | default | 3.56 MiB | 0.0% | 224.7 |  |
| 15 | `pre_observed_raw` | `UInt128` | default | 4.60 GiB | 4.3% | 2.7 |  |
| 16 | `post_observed_raw` | `UInt128` | default | 4.61 GiB | 4.3% | 2.7 |  |
| 17 | `accounts_opened` | `UInt8` | default | 133.86 MiB | 0.1% | 5.0 |  |
| 18 | `accounts_closed` | `UInt8` | default | 50.58 MiB | 0.0% | 11.9 |  |
| 19 | `value_asset` | `LowCardinality(String)` | default | 135.73 MiB | 0.1% | 6.0 |  |
| 20 | `value_raw` | `Int128` | default | 1.85 GiB | 1.7% | 6.7 |  |
| 21 | `value_src` | `Enum8('none' = 0, 'exact_single' = 1, 'route_flow' = 2, 'per_ix' = 3, 'unknown' = 4, 'market' = 5)` | default | 130.99 MiB | 0.1% | 6.1 |  |
| 22 | `route_fee_raw` | `UInt128` | default | 11.88 MiB | 0.0% | 3.5 |  |
| 23 | `counterparty` | `String` | default | 6.67 GiB | 6.2% | 2.0 |  |
| 24 | `pool` | `String` | default | 3.06 GiB | 2.8% | 4.6 |  |
| 25 | `pool_base_post` | `UInt128` | default | 2.48 GiB | 2.3% | 5.0 |  |
| 26 | `pool_quote_post` | `UInt128` | default | 2.10 GiB | 2.0% | 6.0 |  |
| 27 | `flags` | `UInt32` | default | 289.62 MiB | 0.3% | 11.0 |  |
| 28 | `source` | `Enum8('stream' = 1, 'backfill' = 2, 'heal' = 3, 'rederive' = 4)` | default | 3.84 MiB | 0.0% | 208.3 |  |
| 29 | `parser_version` | `UInt16` | default | 7.38 MiB | 0.0% | 217.0 |  |
| 30 | `ver` | `UInt64` | default | 2.93 GiB | 2.7% | 2.1 |  |
| 31 | `is_deleted` | `UInt8` | default | 520.78 KiB | 0.0% | 7.1 |  |
| 32 | `block_time` | `DateTime64(3, 'UTC')` | default | 2.91 GiB | 2.7% | 2.1 |  |
| 33 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 350.64 MiB | 0.3% | 18.3 |  |
| 34 | `fills` | `UInt16` | default | 188.55 MiB | 0.2% | 8.5 |  |
| 35 | `lp_share_bps` | `UInt16` | default | 1.12 MiB | 0.0% | 6.2 |  |

### `wallet_tracker.pos_state`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet, method, slot, asset` |
| PRIMARY KEY | `chain, wallet, method, slot, asset` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 35,091,720 |
| Size on disk | 17.12 GiB (ratio 6.5) |
| Parts / partitions | 14 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 12,734,686 rows in 64,756 new parts (197 rows per part) |
| Reads per day | 17,482 queries, 297.0 GB read, 40,200 rows read per query, 20.2 rows returned per query, p95 290 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 254.93 KiB | 0.0% | 135.1 | sort, primary |
| 2 | `wallet` | `String` | default | 7.57 MiB | 0.0% | 198.5 | sort, primary |
| 3 | `method` | `LowCardinality(String)` | default | 254.90 KiB | 0.0% | 135.1 | sort, primary |
| 4 | `slot` | `UInt8` | default | 230.56 KiB | 0.0% | 148.4 | sort, primary |
| 5 | `asset` | `String` | default | 1.37 GiB | 8.0% | 1.1 | sort, primary |
| 6 | `state` | `LowCardinality(String)` | default | 5.19 MiB | 0.0% | 6.5 |  |
| 7 | `last_ms` | `Int64` | default | 177.81 MiB | 1.0% | 1.5 |  |
| 8 | `report` | `String` | default | 15.54 GiB | 90.8% | 6.7 |  |
| 9 | `base` | `UInt64` | default | 1.76 MiB | 0.0% | 151.8 |  |
| 10 | `write_id` | `UInt64` | default | 1.76 MiB | 0.0% | 152.4 |  |
| 11 | `ver_hi` | `UInt128` | default | 2.69 MiB | 0.0% | 199.4 |  |
| 12 | `ver_lo` | `UInt128` | default | 2.65 MiB | 0.0% | 202.3 |  |
| 13 | `ver` | `UInt256` | default | 5.41 MiB | 0.0% | 198.0 |  |
| 14 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 1.80 MiB | 0.0% | 148.5 |  |

### `wallet_tracker.wallet_bucket`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet, method, slot, bucket` |
| PRIMARY KEY | `chain, wallet, method, slot, bucket` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 60,009,710 |
| Size on disk | 6.28 GiB (ratio 8.2) |
| Parts / partitions | 15 / 1 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 9,822,926 rows in 3,182 new parts (3,088 rows per part) |
| Reads per day | 40 queries, 2.6 GB read, 67,565 rows read per query, 472.7 rows returned per query, p95 1,061 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 319.51 KiB | 0.0% | 183.8 | sort, primary |
| 2 | `wallet` | `String` | default | 11.27 MiB | 0.2% | 228.2 | sort, primary |
| 3 | `method` | `LowCardinality(String)` | default | 319.47 KiB | 0.0% | 183.8 | sort, primary |
| 4 | `slot` | `UInt8` | default | 319.57 KiB | 0.0% | 183.4 | sort, primary |
| 5 | `bucket` | `UInt32` | default | 197.67 MiB | 3.1% | 1.2 | sort, primary |
| 6 | `base` | `UInt64` | default | 2.13 MiB | 0.0% | 214.7 |  |
| 7 | `write_id` | `UInt64` | default | 2.13 MiB | 0.0% | 214.7 |  |
| 8 | `realized_native_known` | `UInt8` | default | 281.69 KiB | 0.0% | 208.0 |  |
| 9 | `realized_native` | `Int64` | default | 136.24 MiB | 2.1% | 3.4 |  |
| 10 | `realized_usd_known` | `UInt8` | default | 330.92 KiB | 0.0% | 177.1 |  |
| 11 | `realized_usd_e6` | `Int64` | default | 129.35 MiB | 2.0% | 3.5 |  |
| 12 | `disposals` | `UInt32` | default | 43.95 MiB | 0.7% | 5.2 |  |
| 13 | `wins` | `UInt32` | default | 25.85 MiB | 0.4% | 8.9 |  |
| 14 | `losses` | `UInt32` | default | 32.75 MiB | 0.5% | 7.0 |  |
| 15 | `rated` | `UInt8` | default | 48.98 KiB | 0.0% | 4.5 |  |
| 16 | `last_t_ms` | `Int64` | default | 323.79 MiB | 5.0% | 1.4 |  |
| 17 | `ver_hi` | `UInt128` | default | 4.18 MiB | 0.1% | 219.2 |  |
| 18 | `ver_lo` | `UInt128` | default | 4.21 MiB | 0.1% | 217.5 |  |
| 19 | `ver` | `UInt256` | default | 8.13 MiB | 0.1% | 225.1 |  |
| 20 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 2.13 MiB | 0.0% | 214.5 |  |
| 21 | `end_native_balance` | `Int64` | default | 241.74 MiB | 3.8% | 1.9 |  |
| 22 | `end_position_basis_native` | `Int64` | default | 117.04 MiB | 1.8% | 3.9 |  |
| 23 | `end_known` | `UInt8` | default | 301.49 KiB | 0.0% | 194.4 |  |
| 24 | `v2_known` | `UInt8` | default | 259.55 KiB | 0.0% | 225.8 |  |
| 25 | `v2` | `String` | default | 5.03 GiB | 80.0% | 8.0 |  |

### `wallet_tracker.slot_log`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(observed_at)` |
| ORDER BY | `chain, height, status` |
| PRIMARY KEY | `chain, height, status` |
| Index granularity | 8192 |
| TTL | `toDateTime(observed_at) + toIntervalDay(30)` |
| Storage policy | default |
| Rows | 24,315,176 |
| Size on disk | 244.48 MiB (ratio 2.7) |
| Parts / partitions | 70 / 31 (25 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 802,937 rows in 17,002 new parts (47 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 123.88 KiB | 0.1% | 189.5 | sort, primary |
| 2 | `height` | `UInt64` | default | 79.88 MiB | 33.2% | 2.3 | sort, primary |
| 3 | `parent` | `UInt64` | default | 50.78 MiB | 21.1% | 3.6 |  |
| 4 | `parent_known` | `UInt8` | default | 106.43 KiB | 0.0% | 219.8 |  |
| 5 | `dead_error` | `String` | default | 6.86 KiB | 0.0% | 6.0 |  |
| 6 | `status` | `Enum8('confirmed' = 1, 'finalized' = 2, 'dead' = 6)` | default | 106.45 KiB | 0.0% | 219.8 | sort, primary |
| 7 | `lane` | `LowCardinality(String)` | default | 10.39 MiB | 4.3% | 2.2 |  |
| 8 | `observed_at` | `DateTime64(3, 'UTC')` | default | 98.96 MiB | 41.2% | 1.8 | partition |

### `wallet_tracker.pos_ckpt`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet, method, slot, asset` |
| PRIMARY KEY | `chain, wallet, method, slot, asset` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 276,574 |
| Size on disk | 105.96 MiB (ratio 11.5) |
| Parts / partitions | 10 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 75,332 rows in 161 new parts (468 rows per part) |
| Reads per day | 177 queries, 0.4 GB read, 2,218 rows read per query, 2.6 rows returned per query, p95 20 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 14.64 KiB | 0.0% | 19.6 | sort, primary |
| 2 | `wallet` | `String` | default | 64.82 KiB | 0.1% | 186.3 | sort, primary |
| 3 | `method` | `LowCardinality(String)` | default | 14.63 KiB | 0.0% | 19.6 | sort, primary |
| 4 | `slot` | `UInt8` | default | 1.59 KiB | 0.0% | 169.2 | sort, primary |
| 5 | `asset` | `String` | default | 11.26 MiB | 10.7% | 1.0 | sort, primary |
| 6 | `base` | `UInt64` | default | 10.58 KiB | 0.0% | 202.9 |  |
| 7 | `write_id` | `UInt64` | default | 10.62 KiB | 0.0% | 202.2 |  |
| 8 | `ckpt_version` | `UInt16` | default | 2.46 KiB | 0.0% | 218.2 |  |
| 9 | `ckpt` | `String` | ZSTD(3) | 93.67 MiB | 89.1% | 12.4 |  |
| 10 | `ver_hi` | `UInt128` | default | 21.69 KiB | 0.0% | 198.0 |  |
| 11 | `ver_lo` | `UInt128` | default | 21.66 KiB | 0.0% | 198.2 |  |
| 12 | `ver` | `UInt256` | default | 45.16 KiB | 0.0% | 190.1 |  |
| 13 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 14.17 KiB | 0.0% | 151.5 |  |

### `wallet_tracker.wallet_card`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet, method` |
| PRIMARY KEY | `chain, wallet, method` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 17,855 |
| Size on disk | 10.64 MiB (ratio 3.7) |
| Parts / partitions | 4 / 1 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 65,835 rows in 65,835 new parts (1 rows per part) |
| Reads per day | 1,765,866 queries, 4,497.3 GB read, 4,421 rows read per query, 0.7 rows returned per query, p95 23 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 288 B | 0.0% | 59.2 | sort, primary |
| 2 | `wallet` | `String` | default | 745.33 KiB | 7.2% | 1.0 | sort, primary |
| 3 | `method` | `LowCardinality(String)` | default | 282 B | 0.0% | 60.4 | sort, primary |
| 4 | `fold_version` | `UInt16` | default | 205 B | 0.0% | 165.0 |  |
| 5 | `height` | `UInt64` | default | 59.86 KiB | 0.6% | 2.2 |  |
| 6 | `tx_index` | `UInt32` | default | 37.57 KiB | 0.4% | 1.8 |  |
| 7 | `signature` | `String` | default | 900.25 KiB | 8.8% | 1.0 |  |
| 8 | `ledger_txs` | `UInt64` | default | 49.47 KiB | 0.5% | 2.7 |  |
| 9 | `writer` | `LowCardinality(String)` | default | 2.72 KiB | 0.0% | 6.1 |  |
| 10 | `stale` | `UInt8` | default | 5.19 KiB | 0.1% | 3.2 |  |
| 11 | `floor_known` | `UInt8` | default | 5.19 KiB | 0.1% | 3.2 |  |
| 12 | `floor_height` | `UInt64` | default | 11.69 KiB | 0.1% | 11.3 |  |
| 13 | `floor_tx_index` | `UInt32` | default | 9.30 KiB | 0.1% | 7.1 |  |
| 14 | `floor_signature` | `String` | default | 159.42 KiB | 1.5% | 1.1 |  |
| 15 | `floor_txs` | `UInt64` | default | 1.17 KiB | 0.0% | 1.3 |  |
| 16 | `usd_final` | `UInt8` | default | 2.57 KiB | 0.0% | 6.4 |  |
| 17 | `complete` | `UInt8` | default | 9.75 KiB | 0.1% | 1.7 |  |
| 18 | `native_balance_known` | `UInt8` | default | 9.86 KiB | 0.1% | 1.7 |  |
| 19 | `native_balance_raw` | `UInt128` | default | 53.53 KiB | 0.5% | 4.9 |  |
| 20 | `last_tx_known` | `UInt8` | default | 9.60 KiB | 0.1% | 1.7 |  |
| 21 | `last_tx_ms` | `Int64` | default | 68.12 KiB | 0.7% | 1.9 |  |
| 22 | `undated_txs` | `UInt32` | default | 22.20 KiB | 0.2% | 3.0 |  |
| 23 | `ledger_known` | `UInt8` | default | 2.58 KiB | 0.0% | 6.4 |  |
| 24 | `ledger_rows` | `UInt64` | default | 48.44 KiB | 0.5% | 2.7 |  |
| 25 | `ledger_max_recorded_at_ms` | `Int64` | default | 62.74 KiB | 0.6% | 2.1 |  |
| 26 | `ledger_legs` | `UInt64` | default | 46.99 KiB | 0.5% | 2.8 |  |
| 27 | `rate_known` | `UInt8` | default | 144 B | 0.0% | 117.5 |  |
| 28 | `rate_boot` | `Int64` | default | 29.11 KiB | 0.3% | 4.5 |  |
| 29 | `rate_generation` | `Int64` | default | 11.07 KiB | 0.1% | 11.9 |  |
| 30 | `rated` | `UInt8` | default | 8.96 KiB | 0.1% | 1.8 |  |
| 31 | `slot` | `UInt8` | default | 9.79 KiB | 0.1% | 1.7 |  |
| 32 | `base` | `UInt64` | default | 67.53 KiB | 0.7% | 2.0 |  |
| 33 | `base_ver_hi` | `UInt128` | default | 143.96 KiB | 1.4% | 1.8 |  |
| 34 | `base_ver_lo` | `UInt128` | default | 134.07 KiB | 1.3% | 2.0 |  |
| 35 | `write_id` | `UInt64` | default | 67.64 KiB | 0.7% | 2.0 |  |
| 36 | `ver_hi` | `UInt128` | default | 143.07 KiB | 1.4% | 1.8 |  |
| 37 | `ver_lo` | `UInt128` | default | 121.64 KiB | 1.2% | 2.2 |  |
| 38 | `ver` | `UInt256` | default | 262.16 KiB | 2.5% | 2.0 |  |
| 39 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 83.44 KiB | 0.8% | 1.6 |  |
| 40 | `has_buckets` | `UInt8` | default | 2.58 KiB | 0.0% | 6.4 |  |
| 41 | `aggregates_known` | `UInt8` | default | 3.61 KiB | 0.0% | 4.6 |  |
| 42 | `aggregates` | `String` | default | 6.32 MiB | 63.0% | 4.8 |  |
| 43 | `ckpt_known` | `UInt8` | default | 1.58 KiB | 0.0% | 4.4 |  |
| 44 | `ckpt` | `String` | default | 395.84 KiB | 3.8% | 4.8 |  |

### `wallet_tracker.copy_outbox`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(emitted_at)` |
| ORDER BY | `region, seq` |
| PRIMARY KEY | `region, seq` |
| Index granularity | 8192 |
| TTL | `toDateTime(emitted_at) + toIntervalDay(14)` |
| Storage policy | default |
| Rows | 28,289 |
| Size on disk | 4.47 MiB (ratio 5.4) |
| Parts / partitions | 11 / 4 (7 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,235 rows in 2,086 new parts (2 rows per part) |
| Reads per day | 4 queries, 0.0 GB read, 1,854 rows read per query, 3.1 rows returned per query, p95 11 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `region` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `seq` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `kind` | `Enum8('fill' = 1, 'exit_hint' = 2, 'retraction' = 3, 'confirmed' = 4, 'gap' = 5)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `signature` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `height` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `commitment` | `Enum8('processed' = 1, 'confirmed' = 2, 'finalized' = 3)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `xadd` | `Enum8('ok' = 1, 'failed' = 2, 'skipped_guard' = 3)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `payload` | `String` | ZSTD(3) | 0 B | 0.0% | 0.0 |  |
| 11 | `emitted_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | partition |

### `wallet_tracker.sol_usd_minute`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY | `chain, minute` |
| PRIMARY KEY | `chain, minute` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 51,967 |
| Size on disk | 2.40 MiB (ratio 1.5) |
| Parts / partitions | 4 / 1 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 1,438 rows in 1,437 new parts (1 rows per part) |
| Reads per day | 41,775 queries, 4.8 GB read, 1,749 rows read per query, 145.4 rows returned per query, p95 13 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `minute` | `DateTime('UTC')` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `expo` | `Int32` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `open` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `high` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `low` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `close` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `samples` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `last_conf` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `last_publish_time` | `DateTime('UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `ver` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.armed_log`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet, at_height, at` |
| PRIMARY KEY | `chain, wallet, at_height, at` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 11,011 |
| Size on disk | 566.26 KiB (ratio 1.3) |
| Parts / partitions | 2 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 38 rows in 34 new parts (1 rows per part) |
| Reads per day | 6,652 queries, 5.5 GB read, 10,771 rows read per query, 10172.4 rows returned per query, p95 455 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `lane` | `Enum8('w1' = 1, 'w2' = 2)` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `action` | `Enum8('arm' = 1, 'disarm' = 2, 'shed' = 3)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `at_height` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `writer_epoch` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | sort, primary |

### `wallet_tracker.quarantine`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(recorded_at)` |
| ORDER BY | `chain, wallet, height, signature, reason` |
| PRIMARY KEY | `chain, wallet, height, signature, reason` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 156 |
| Size on disk | 179.41 KiB (ratio 6.3) |
| Parts / partitions | 2 / 2 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4 rows in 2 new parts (2 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `height` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `signature` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `detail` | `String` | ZSTD(3) | 0 B | 0.0% | 0.0 |  |
| 7 | `parser_version` | `UInt16` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 | partition |

### `wallet_tracker.writer_epochs`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, role, epoch, nonce` |
| PRIMARY KEY | `chain, role, epoch, nonce` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 438 |
| Size on disk | 12.38 KiB (ratio 1.8) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 9 rows in 9 new parts (1 rows per part) |
| Reads per day | 8,646 queries, 0.2 GB read, 407 rows read per query, 1 rows returned per query, p95 6 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `role` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `epoch` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `nonce` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `holder` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `started_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.wallet_card_pending`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet, method` |
| PRIMARY KEY | `chain, wallet, method` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 49 |
| Size on disk | 8.92 KiB (ratio 1.0) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `method` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `floor_height` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `floor_tx_index` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `floor_signature` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `floor_txs` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `write_id` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `ver` | `UInt128` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.gap_log`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, address, from_height` |
| PRIMARY KEY | `chain, address, from_height` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 162 |
| Size on disk | 5.19 KiB (ratio 2.2) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 26 rows in 26 new parts (1 rows per part) |
| Reads per day | 2,515 queries, 0.0 GB read, 58 rows read per query, 2.1 rows returned per query, p95 475 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `lane` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `address` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `from_height` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `to_height` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `writer_epoch` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `detected_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.watermarks`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, name` |
| PRIMARY KEY | `chain, name` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 157 |
| Size on disk | 4.35 KiB (ratio 1.8) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 177,130 rows in 177,130 new parts (1 rows per part) |
| Reads per day | 673 queries, 0.0 GB read, 145 rows read per query, 143 rows returned per query, p95 8 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `name` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `value` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `epoch` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `rev` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `updated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.schema_log`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `none` |
| ORDER BY | `file` |
| PRIMARY KEY | `file` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 12 |
| Size on disk | 1.61 KiB (ratio 0.8) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | none in the 6 days |
| Reads per day | 19 queries, 0.0 GB read, 11 rows read per query, 11 rows returned per query, p95 12 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `file` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `sha256` | `FixedString(64)` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `app_version` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `applied_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.legacy_fills`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet, slot, signature, leg_index` |
| PRIMARY KEY | `wallet, slot, signature, leg_index` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | 4 queries, 0.0 GB read, 0 rows read per query, 0 rows returned per query, p95 2 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `slot` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `signature` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `leg_index` | `UInt16` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `ver` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `block_time_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `side` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `mint` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `token_raw` | `UInt128` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `token_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `token_decimals_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `token_post_observed_raw` | `UInt128` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `token_accounts_observed` | `UInt16` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `token_accounts_closed` | `UInt16` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `activity` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `value_kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `value_leg_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `value_lamports` | `UInt128` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `quote_mint` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `quote_raw` | `UInt128` | default | 0 B | 0.0% | 0.0 |  |
| 24 | `quote_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 25 | `tx_fee_lamports` | `UInt128` | default | 0 B | 0.0% | 0.0 |  |
| 26 | `is_fee_payer` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 27 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 28 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 29 | `migrated_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

### `wallet_tracker.wallet_card_coverage`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `chain, wallet` |
| PRIMARY KEY | `chain, wallet` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | 1,115 queries, 0.0 GB read, 0 rows read per query, 0 rows returned per query, p95 8 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `coverage` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `write_id` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `ver` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |

## Database `wt`

### `wt.fills`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `intDiv(slot, 216000)` |
| ORDER BY | `wallet, slot, signature, leg_index` |
| PRIMARY KEY | `wallet, slot, signature, leg_index` |
| Index granularity | 2048 |
| TTL | `none` |
| Storage policy | default |
| Rows | 13,068,867 |
| Size on disk | 1.18 GiB (ratio 2.7) |
| Parts / partitions | 2,419 / 1,420 (1,405 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 141,310 rows in 1,077 new parts (131 rows per part) |
| Reads per day | 57 queries, 10.0 GB read, 2,025,702 rows read per query, 23478.7 rows returned per query, p95 8,001 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | ZSTD(1) | 509.86 KiB | 0.2% | 219.6 | sort, primary |
| 2 | `slot` | `UInt64` | DoubleDelta, ZSTD(1) | 3.60 MiB | 1.6% | 5.4 | partition, sort, primary |
| 3 | `signature` | `String` | ZSTD(1) | 149.09 MiB | 66.6% | 1.4 | sort, primary |
| 4 | `leg_index` | `UInt16` | default | 181.35 KiB | 0.1% | 15.2 | sort, primary |
| 5 | `ver` | `UInt32` | default | 45.83 KiB | 0.0% | 217.5 |  |
| 6 | `source` | `LowCardinality(String)` | default | 15.32 KiB | 0.0% | 164.0 |  |
| 7 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 5.80 MiB | 2.6% | 3.4 |  |
| 8 | `block_time_src` | `LowCardinality(String)` | default | 15.47 KiB | 0.0% | 162.5 |  |
| 9 | `side` | `LowCardinality(String)` | default | 1.04 MiB | 0.5% | 2.4 |  |
| 10 | `venue` | `LowCardinality(String)` | default | 787.27 KiB | 0.3% | 3.3 |  |
| 11 | `program` | `String` | ZSTD(1) | 3.05 KiB | 0.0% | 3.7 |  |
| 12 | `mint` | `String` | ZSTD(1) | 19.58 MiB | 8.7% | 5.6 |  |
| 13 | `token_raw` | `UInt64` | default | 13.60 MiB | 6.1% | 1.4 |  |
| 14 | `token_decimals` | `UInt8` | default | 277.03 KiB | 0.1% | 9.0 |  |
| 15 | `token_decimals_src` | `LowCardinality(String)` | default | 15.27 KiB | 0.0% | 164.6 |  |
| 16 | `token_post_observed_raw` | `UInt64` | default | 12.91 MiB | 5.8% | 1.5 |  |
| 17 | `token_accounts_observed` | `UInt16` | default | 377.02 KiB | 0.2% | 13.2 |  |
| 18 | `token_accounts_closed` | `UInt16` | default | 345.84 KiB | 0.2% | 12.2 |  |
| 19 | `activity` | `LowCardinality(String)` | default | 422.86 KiB | 0.2% | 5.9 |  |
| 20 | `value_kind` | `LowCardinality(String)` | default | 415.88 KiB | 0.2% | 6.0 |  |
| 21 | `value_leg_src` | `LowCardinality(String)` | default | 421.99 KiB | 0.2% | 6.0 |  |
| 22 | `value_lamports` | `UInt64` | default | 9.45 MiB | 4.2% | 2.1 |  |
| 23 | `quote_mint` | `String` | ZSTD(1) | 41.95 KiB | 0.0% | 67.0 |  |
| 24 | `quote_raw` | `UInt64` | default | 330.31 KiB | 0.1% | 1.7 |  |
| 25 | `quote_decimals` | `UInt8` | default | 45.99 KiB | 0.0% | 2.9 |  |
| 26 | `value_usd_e6` | `Int64` | default | 2.29 KiB | 0.0% | 4.9 |  |
| 27 | `value_usd_src` | `LowCardinality(String)` | default | 15.12 KiB | 0.0% | 166.2 |  |
| 28 | `sol_usd_e6` | `UInt64` | default | 2.29 KiB | 0.0% | 4.9 |  |
| 29 | `sol_usd_src` | `LowCardinality(String)` | default | 15.12 KiB | 0.0% | 166.2 |  |
| 30 | `sol_usd_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 3.05 KiB | 0.0% | 3.7 |  |
| 31 | `tx_fee_lamports` | `UInt64` | default | 3.86 MiB | 1.7% | 5.0 |  |
| 32 | `is_fee_payer` | `UInt8` | default | 313.69 KiB | 0.1% | 7.9 |  |
| 33 | `venue_fee_lamports` | `UInt64` | default | 2.29 KiB | 0.0% | 4.9 |  |
| 34 | `venue_fee_known` | `UInt8` | default | 2.29 KiB | 0.0% | 4.9 |  |
| 35 | `writer_epoch` | `UInt64` | default | 2.29 KiB | 0.0% | 4.9 |  |
| 36 | `recorded_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 224.56 KiB | 0.1% | 88.8 |  |
| 37 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 202.88 KiB | 0.1% | 98.3 |  |
| 38 | `chain` | `LowCardinality(String)` | default | 15.22 KiB | 0.0% | 165.1 |  |

### `wt.token_identity`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint, chain` |
| PRIMARY KEY | `mint, chain` |
| Index granularity | 1024 |
| TTL | `none` |
| Storage policy | default |
| Rows | 1,860,634 |
| Size on disk | 213.78 MiB (ratio 1.9) |
| Parts / partitions | 11 / 1 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 204,000 rows in 6,448 new parts (32 rows per part) |
| Reads per day | 21,911 queries, 115.1 GB read, 44,574 rows read per query, 5.8 rows returned per query, p95 34 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | ZSTD(1) | 53.24 MiB | 25.3% | 1.5 | sort, primary |
| 2 | `chain` | `LowCardinality(String)` | default | 10.54 KiB | 0.0% | 172.1 | sort, primary |
| 3 | `ver` | `UInt64` | default | 5.87 MiB | 2.8% | 2.4 |  |
| 4 | `symbol` | `String` | ZSTD(1) | 8.50 MiB | 4.0% | 1.3 |  |
| 5 | `name` | `String` | ZSTD(1) | 15.82 MiB | 7.5% | 1.5 |  |
| 6 | `image_uri` | `String` | ZSTD(1) | 44.20 MiB | 21.0% | 2.1 |  |
| 7 | `json_uri` | `String` | ZSTD(1) | 58.89 MiB | 27.9% | 2.1 |  |
| 8 | `decimals` | `UInt8` | default | 288.23 KiB | 0.1% | 6.2 |  |
| 9 | `decimals_known` | `UInt8` | default | 8.27 KiB | 0.0% | 215.9 |  |
| 10 | `supply_raw` | `UInt128` | default | 9.16 MiB | 4.3% | 3.0 |  |
| 11 | `supply_known` | `UInt8` | default | 8.30 KiB | 0.0% | 215.2 |  |
| 12 | `token_program` | `LowCardinality(String)` | default | 911.17 KiB | 0.4% | 2.0 |  |
| 13 | `src` | `LowCardinality(String)` | default | 21.19 KiB | 0.0% | 85.8 |  |
| 14 | `fetched_at` | `DateTime64(3, 'UTC')` | default | 5.87 MiB | 2.8% | 2.4 |  |
| 15 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 7.94 MiB | 3.8% | 1.8 |  |

### `wt.wallet_coverage`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet, parser_version` |
| PRIMARY KEY | `wallet, parser_version` |
| Index granularity | 256 |
| TTL | `none` |
| Storage policy | default |
| Rows | 688 |
| Size on disk | 100.72 KiB (ratio 1.4) |
| Parts / partitions | 1 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 20 rows in 20 new parts (1 rows per part) |
| Reads per day | 148 queries, 0.0 GB read, 234 rows read per query, 0.5 rows returned per query, p95 38 ms |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `parser_version` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `rev` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `covered_from_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `covered_to_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `walk_complete` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `stop_reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `pages` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `txs_walked` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `fills_written` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `txs_quarantined` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `oldest_block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `newest_block_time` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `lanes` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `walk_ms` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `funder` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 18 | `funder_name` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 19 | `funder_type` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `funded_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `funded_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `funded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `funding_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 24 | `reconciled_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 25 | `recorded_at` | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 26 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 27 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.flows`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `intDiv(slot, 216000)` |
| ORDER BY | `wallet, slot, signature, event_index` |
| PRIMARY KEY | `wallet, slot, signature, event_index` |
| Index granularity | 2048 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `slot` | `UInt64` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 3 | `signature` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `event_index` | `Int32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `ver` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 8 | `block_time_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `direction` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `flow_kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `counterparty` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 13 | `mint` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 14 | `amount_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `decimals_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `is_spam_suspect` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `spam_reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `tx_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `is_fee_payer` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `basis_effect` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `recorded_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 24 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 25 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.holdings`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet, mint, token_account` |
| PRIMARY KEY | `wallet, mint, token_account` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `token_account` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `amount_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `decimals_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `program_id` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `is_closed` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `observed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `observed_tx_index` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `observed_sig` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 13 | `block_time_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.mint_mark`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `mark_num_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `mark_den_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `token_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `decimals_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `mark_state` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `mark_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `mark_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `mark_sig` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `observed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 12 | `sol_usd_e6` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `sol_usd_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `gap_ms` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `move_bps` | `Int32` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `is_first` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `held_by_wallets` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.shed`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet, from_slot, kind, reason` |
| PRIMARY KEY | `wallet, from_slot, kind, reason` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `from_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `range_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `to_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `live_min_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `rows_lost` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `rows_lost_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `signature` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `in_flight` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `recovered` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `recovered_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 14 | `heal_attempts` | `UInt16` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `heal_bound_expired` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `rev` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `shed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 19 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.subs`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `user_id, wallet, era` |
| PRIMARY KEY | `user_id, wallet, era` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `user_id` | `UUID` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `era` | `UInt32` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `tracker_id` | `UUID` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `subscribed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `subscribed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 8 | `armed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `armed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 10 | `effective_from_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `effective_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `coverage_gap_slots` | `Nullable(UInt32)` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `boundary_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `unsubscribed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `unsubscribed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 16 | `closed` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `enabled` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `rev` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `recorded_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 21 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.token_dim`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `mint` |
| PRIMARY KEY | `mint` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `decimals_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `symbol` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `name` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `uri` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `creator` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `launchpad` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `is_stable` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `identity_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `identity_rank` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `created_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 13 | `created_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `created_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `total_supply_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `supply_known` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `updated_unix` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `ver` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.user_daily`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMM(day)` |
| ORDER BY | `user_id, wallet, day` |
| PRIMARY KEY | `user_id, wallet, day` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `user_id` | `UUID` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `day` | `Date` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 4 | `buy_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `sell_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `buy_lamports_unrated` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `sell_lamports_unrated` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `buy_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `sell_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `buy_stable_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `sell_stable_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `fee_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `venue_fee_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `venue_fee_unknown_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `fills` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `buy_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `sell_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `legs_unpriced` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `stable_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `heal_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `wallclock_time_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `first_slot` | `SimpleAggregateFunction(min, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `last_slot` | `SimpleAggregateFunction(max, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 24 | `mints_state` | `AggregateFunction(uniq, String)` | default | 0 B | 0.0% | 0.0 |  |
| 25 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.user_feed`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `intDiv(slot, 216000)` |
| ORDER BY | `user_id, rslot, wallet, signature, leg_index` |
| PRIMARY KEY | `user_id, rslot, wallet, signature, leg_index` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `user_id` | `UUID` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `rslot` | `UInt64` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `wallet` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `signature` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `leg_index` | `UInt16` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `slot` | `UInt64` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 | partition |
| 7 | `era` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `ver` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `source` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `block_time` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 11 | `block_time_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `side` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `venue` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `mint` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 15 | `token_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `token_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `token_post_observed_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `token_accounts_observed` | `UInt16` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `token_accounts_closed` | `UInt16` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `activity` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `value_kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `value_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `quote_mint` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 24 | `quote_raw` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 25 | `quote_decimals` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 26 | `value_usd_e6` | `Int64` | default | 0 B | 0.0% | 0.0 |  |
| 27 | `value_usd_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 28 | `sol_usd_e6` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 29 | `sol_usd_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 30 | `tx_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 31 | `venue_fee_lamports` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 32 | `venue_fee_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 33 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 34 | `recorded_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 35 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 36 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.user_wallet_position`

| Property | Value |
|---|---|
| Engine | AggregatingMergeTree |
| PARTITION BY | `toYYYYMM(month)` |
| ORDER BY | `user_id, wallet, mint, month` |
| PRIMARY KEY | `user_id, wallet, mint, month` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `user_id` | `UUID` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `wallet` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `mint` | `String` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `month` | `Date` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 5 | `buy_tokens_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `sell_tokens_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `buy_tokens_sol_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `sell_tokens_sol_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `buy_tokens_stable_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `sell_tokens_stable_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `buy_tokens_unpriced_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `sell_tokens_unpriced_raw` | `SimpleAggregateFunction(sum, UInt128)` | default | 0 B | 0.0% | 0.0 |  |
| 13 | `buy_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `sell_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `buy_lamports_unrated` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `sell_lamports_unrated` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `buy_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 18 | `sell_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `buy_stable_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 20 | `sell_stable_usd_e6` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 21 | `fee_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 22 | `venue_fee_lamports` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 23 | `venue_fee_unknown_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 24 | `buy_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 25 | `sell_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 26 | `buy_legs_unpriced` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 27 | `sell_legs_unpriced` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 28 | `heal_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 29 | `wallclock_time_legs` | `SimpleAggregateFunction(sum, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 30 | `token_decimals_max` | `SimpleAggregateFunction(max, UInt8)` | default | 0 B | 0.0% | 0.0 |  |
| 31 | `token_decimals_min` | `SimpleAggregateFunction(min, UInt8)` | default | 0 B | 0.0% | 0.0 |  |
| 32 | `first_slot` | `SimpleAggregateFunction(min, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 33 | `last_slot` | `SimpleAggregateFunction(max, UInt64)` | default | 0 B | 0.0% | 0.0 |  |
| 34 | `first_time` | `SimpleAggregateFunction(min, DateTime64(3, 'UTC'))` | default | 0 B | 0.0% | 0.0 |  |
| 35 | `last_time` | `SimpleAggregateFunction(max, DateTime64(3, 'UTC'))` | default | 0 B | 0.0% | 0.0 |  |
| 36 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

### `wt.watch`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `wallet` |
| PRIMARY KEY | `wallet` |
| Index granularity | 8192 |
| TTL | `none` |
| Storage policy | default |
| Rows | 0 (no active parts) |
| Inserts per day | none in the 6 days |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `wallet` | `String` | ZSTD(1) | 0 B | 0.0% | 0.0 | sort, primary |
| 2 | `armed` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 3 | `watchers` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `ever_armed` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `first_armed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `first_armed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 7 | `last_armed_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `last_armed_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 9 | `arm_src` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `evicted` | `UInt8` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `evicted_slot` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 12 | `evicted_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 13 | `evict_reason` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |
| 14 | `evictions` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |
| 15 | `writer_epoch` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 16 | `rev` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 17 | `recorded_at` | `DateTime64(3, 'UTC')` | DoubleDelta, ZSTD(1) | 0 B | 0.0% | 0.0 |  |
| 18 | `ingest_time` (materialized) | `DateTime64(3, 'UTC')` | default | 0 B | 0.0% | 0.0 |  |
| 19 | `chain` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 |  |

## Database `ops`

### `ops.query_burn_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, normalized_query_hash, user, query_kind, exception_code` |
| PRIMARY KEY | `hour, normalized_query_hash, user, query_kind, exception_code` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 803,714 |
| Size on disk | 75.68 MiB (ratio 12.0) |
| Parts / partitions | 10 / 3 (0 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 23,914 rows in 24 new parts (996 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime('UTC')` | default | 22.03 KiB | 0.0% | 141.5 | partition, sort, primary |
| 2 | `normalized_query_hash` | `UInt64` | default | 3.06 MiB | 4.1% | 2.0 | sort, primary |
| 3 | `user` | `LowCardinality(String)` | default | 137.17 KiB | 0.2% | 5.7 | sort, primary |
| 4 | `query_kind` | `LowCardinality(String)` | default | 269.08 KiB | 0.4% | 2.9 | sort, primary |
| 5 | `exception_code` | `Int32` | default | 46.80 KiB | 0.1% | 1.8 | sort, primary |
| 6 | `queries` | `UInt64` | default | 1.90 MiB | 2.5% | 3.2 |  |
| 7 | `failed` | `UInt64` | default | 55.01 KiB | 0.1% | 2.7 |  |
| 8 | `interactive_queries` | `UInt64` | default | 524.11 KiB | 0.7% | 11.9 |  |
| 9 | `background_queries` | `UInt64` | default | 1.60 MiB | 2.1% | 3.8 |  |
| 10 | `duration_ms_sum` | `UInt64` | default | 2.62 MiB | 3.5% | 2.3 |  |
| 11 | `duration_ms_p50` | `Float32` | default | 1.85 MiB | 2.5% | 1.6 |  |
| 12 | `duration_ms_p95` | `Float32` | default | 2.28 MiB | 3.0% | 1.3 |  |
| 13 | `duration_ms_p99` | `Float32` | default | 2.53 MiB | 3.4% | 1.2 |  |
| 14 | `read_rows` | `UInt64` | default | 3.45 MiB | 4.6% | 1.8 |  |
| 15 | `read_bytes` | `UInt64` | default | 4.02 MiB | 5.4% | 1.5 |  |
| 16 | `result_rows` | `UInt64` | default | 2.36 MiB | 3.2% | 2.6 |  |
| 17 | `written_rows` | `UInt64` | default | 449.65 KiB | 0.6% | 11.6 |  |
| 18 | `written_bytes` | `UInt64` | default | 509.66 KiB | 0.7% | 10.2 |  |
| 19 | `memory_peak_max` | `UInt64` | default | 3.51 MiB | 4.7% | 1.7 |  |
| 20 | `blob_read_bytes` | `UInt64` | default | 160.29 KiB | 0.2% | 1.4 |  |
| 21 | `blob_get_object` | `UInt64` | default | 108.78 KiB | 0.1% | 2.0 |  |
| 22 | `blob_read_us` | `UInt64` | default | 144.73 KiB | 0.2% | 1.5 |  |
| 23 | `cache_hit_bytes` | `UInt64` | default | 280.85 KiB | 0.4% | 9.5 |  |
| 24 | `cache_miss_bytes` | `UInt64` | default | 160.29 KiB | 0.2% | 1.4 |  |
| 25 | `os_read_bytes` | `UInt64` | default | 2.47 MiB | 3.3% | 2.5 |  |
| 26 | `disk_read_us` | `UInt64` | default | 3.01 MiB | 4.0% | 2.0 |  |
| 27 | `real_time_us` | `UInt64` | default | 3.81 MiB | 5.1% | 1.6 |  |
| 28 | `cpu_us` | `UInt64` | default | 3.58 MiB | 4.8% | 1.7 |  |
| 29 | `cpu_wait_us` | `UInt64` | default | 3.26 MiB | 4.4% | 1.9 |  |
| 30 | `tables` | `Array(LowCardinality(String))` | default | 1.60 MiB | 2.1% | 4.7 |  |
| 31 | `sample_query` | `String` | ZSTD(3) | 25.25 MiB | 33.7% | 31.0 |  |

### `ops.ch_query_shapes_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, lane, outcome, main_table, shape_hash` |
| PRIMARY KEY | `hour, lane, outcome, main_table, shape_hash` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 898,318 |
| Size on disk | 31.66 MiB (ratio 2.4) |
| Parts / partitions | 8 / 3 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 25,294 rows in 24 new parts (1,054 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime` | default | 24.55 KiB | 0.1% | 140.0 | partition, sort, primary |
| 2 | `lane` | `LowCardinality(String)` | default | 47.47 KiB | 0.1% | 18.1 | sort, primary |
| 3 | `outcome` | `LowCardinality(String)` | default | 34.82 KiB | 0.1% | 24.7 | sort, primary |
| 4 | `main_table` | `LowCardinality(String)` | default | 146.99 KiB | 0.5% | 6.0 | sort, primary |
| 5 | `query_kind` | `LowCardinality(String)` | default | 83.59 KiB | 0.3% | 10.3 |  |
| 6 | `shape_hash` | `UInt64` | default | 2.88 MiB | 9.3% | 2.3 | sort, primary |
| 7 | `bounded` | `UInt8` | default | 129.21 KiB | 0.4% | 6.7 |  |
| 8 | `calls` | `UInt64` | default | 1.80 MiB | 5.8% | 3.7 |  |
| 9 | `read_rows` | `UInt64` | default | 3.71 MiB | 12.0% | 1.8 |  |
| 10 | `read_bytes` | `UInt64` | default | 4.37 MiB | 14.1% | 1.5 |  |
| 11 | `result_rows` | `UInt64` | default | 2.47 MiB | 8.0% | 2.7 |  |
| 12 | `written_rows` | `UInt64` | default | 396.12 KiB | 1.3% | 13.5 |  |
| 13 | `azure_bytes` | `UInt64` | default | 184.23 KiB | 0.6% | 5.3 |  |
| 14 | `azure_get` | `UInt64` | default | 125.86 KiB | 0.4% | 7.8 |  |
| 15 | `cache_bytes` | `UInt64` | default | 272.71 KiB | 0.9% | 4.0 |  |
| 16 | `duration_ms_sum` | `UInt64` | default | 2.87 MiB | 9.3% | 2.3 |  |
| 17 | `duration_ms_p50` | `Float32` | default | 1.87 MiB | 6.1% | 1.8 |  |
| 18 | `duration_ms_p95` | `Float32` | default | 2.45 MiB | 7.9% | 1.4 |  |
| 19 | `duration_ms_p99` | `Float32` | default | 2.71 MiB | 8.8% | 1.2 |  |
| 20 | `memory_peak_max` | `UInt64` | default | 3.76 MiB | 12.2% | 1.8 |  |
| 21 | `shape` | `LowCardinality(String)` | default | 640.12 KiB | 2.0% | 2.8 |  |

### `ops.ch_query_shapes`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `none` |
| ORDER BY | `shape_hash` |
| PRIMARY KEY | `shape_hash` |
| Index granularity | 8192 |
| TTL | `last_seen + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 106,371 |
| Size on disk | 12.30 MiB (ratio 25.8) |
| Parts / partitions | 6 / 1 (1 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 6,108 rows in 24 new parts (254 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `shape_hash` | `UInt64` | default | 817.81 KiB | 6.6% | 1.0 | sort, primary |
| 2 | `main_table` | `LowCardinality(String)` | default | 49.92 KiB | 0.4% | 2.3 |  |
| 3 | `last_seen` | `DateTime` | default | 404.79 KiB | 3.3% | 1.0 |  |
| 4 | `normalized` | `String` | default | 10.84 MiB | 89.7% | 28.5 |  |

### `ops.ch_scoreboard_reads_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, family, shape, outcome` |
| PRIMARY KEY | `hour, family, shape, outcome` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 25,098 |
| Size on disk | 11.72 MiB (ratio 3.1) |
| Parts / partitions | 6 / 2 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 386 rows in 24 new parts (16 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime` | default | 3.62 KiB | 0.1% | 14.8 | partition, sort, primary |
| 2 | `family` | `LowCardinality(String)` | default | 3.77 KiB | 0.1% | 3.6 | sort, primary |
| 3 | `shape` | `String` | default | 10.31 KiB | 0.1% | 19.1 | sort, primary |
| 4 | `outcome` | `LowCardinality(String)` | default | 5.16 KiB | 0.1% | 2.6 | sort, primary |
| 5 | `calls` | `UInt64` | default | 47.43 KiB | 0.7% | 2.3 |  |
| 6 | `c159` | `UInt64` | default | 7.61 KiB | 0.1% | 14.1 |  |
| 7 | `read_rows` | `UInt64` | default | 78.58 KiB | 1.1% | 1.4 |  |
| 8 | `read_bytes` | `UInt64` | default | 87.86 KiB | 1.2% | 1.2 |  |
| 9 | `result_rows` | `UInt64` | default | 48.27 KiB | 0.7% | 2.2 |  |
| 10 | `azure_get` | `UInt64` | default | 13.97 KiB | 0.2% | 7.7 |  |
| 11 | `azure_bytes` | `UInt64` | default | 19.94 KiB | 0.3% | 5.4 |  |
| 12 | `latency` | `AggregateFunction(quantilesTDigest(0.5, 0.95, 0.99), UInt64)` | default | 6.63 MiB | 95.4% | 2.9 |  |

### `ops.ch_parts_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, `table`, event_type` |
| PRIMARY KEY | `hour, `table`, event_type` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 226,720 |
| Size on disk | 4.22 MiB (ratio 2.4) |
| Parts / partitions | 7 / 3 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 3,367 rows in 24 new parts (140 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `table` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `event_type` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `events` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `bytes` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `read_bytes` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `duration_ms_sum` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `errors` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `ops.resource_pressure_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, scope, target, resource, kind` |
| PRIMARY KEY | `hour, scope, target, resource, kind` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 231,245 |
| Size on disk | 2.38 MiB (ratio 2.6) |
| Parts / partitions | 7 / 3 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4,333 rows in 24 new parts (181 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime('UTC')` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `scope` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `target` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `resource` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 5 | `kind` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 6 | `avg_ratio` | `Float64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `max_ratio` | `Float64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `samples` | `UInt32` | default | 0 B | 0.0% | 0.0 |  |

### `ops.ch_storage_snapshot`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(ts)` |
| ORDER BY | `ts, `table`, disk_name` |
| PRIMARY KEY | `ts, `table`, disk_name` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 108,886 |
| Size on disk | 1.87 MiB (ratio 3.9) |
| Parts / partitions | 7 / 3 (4 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 2,038 rows in 24 new parts (85 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `ts` | `DateTime` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `table` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `disk_name` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `parts` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `tiny_parts` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 6 | `partitions` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 7 | `rows` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 8 | `bytes_on_disk` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 9 | `uncompressed_bytes` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 10 | `oldest_partition` | `String` | default | 0 B | 0.0% | 0.0 |  |
| 11 | `newest_partition` | `String` | default | 0 B | 0.0% | 0.0 |  |

### `ops.ch_server_snapshot`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(ts)` |
| ORDER BY | `metric, ts` |
| PRIMARY KEY | `metric, ts` |
| Index granularity | 8192 |
| TTL | `ts + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 58,676 |
| Size on disk | 336.92 KiB (ratio 2.2) |
| Parts / partitions | 6 / 3 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 864 rows in 24 new parts (36 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `ts` | `DateTime` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `metric` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `value` | `Float64` | default | 0 B | 0.0% | 0.0 |  |

### `ops.ch_partition_age_reads_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, `table`, age_bucket` |
| PRIMARY KEY | `hour, `table`, age_bucket` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 19,295 |
| Size on disk | 146.05 KiB (ratio 2.8) |
| Parts / partitions | 6 / 3 (3 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 236 rows in 24 new parts (10 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `table` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `age_bucket` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 4 | `partition_reads` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 5 | `queries` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `ops.ch_scoreboard_events_hourly`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(hour)` |
| ORDER BY | `hour, measure` |
| PRIMARY KEY | `hour, measure` |
| Index granularity | 8192 |
| TTL | `hour + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 8,869 |
| Size on disk | 33.22 KiB (ratio 3.4) |
| Parts / partitions | 4 / 2 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 168 rows in 48 new parts (4 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `hour` | `DateTime` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `measure` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `value` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |

### `ops.ch_scoreboard_daily`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(day)` |
| ORDER BY | `day, measure` |
| PRIMARY KEY | `day, measure` |
| Index granularity | 8192 |
| TTL | `day + toIntervalDay(400)` |
| Storage policy | default |
| Rows | 212 |
| Size on disk | 2.17 KiB (ratio 1.2) |
| Parts / partitions | 2 / 2 (2 parts under 1,000 rows) |
| Disks | default |
| Inserts per day | 4 rows in 2 new parts (2 rows per part) |
| Reads per day | none in the 6 days |

| # | Column | Type | Codec | Compressed | Share | Ratio | Key |
|---:|---|---|---|---:|---:|---:|---|
| 1 | `day` | `Date` | default | 0 B | 0.0% | 0.0 | partition, sort, primary |
| 2 | `measure` | `LowCardinality(String)` | default | 0 B | 0.0% | 0.0 | sort, primary |
| 3 | `value` | `UInt64` | default | 0 B | 0.0% | 0.0 |  |
| 4 | `measured_at` | `DateTime` | default | 0 B | 0.0% | 0.0 |  |
