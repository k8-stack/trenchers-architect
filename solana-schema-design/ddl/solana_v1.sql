-- Solana new indexer (ix): ClickHouse schema v1 for the new production server.
-- 2026-12-12. Executed clean on ClickHouse 26.8.63.7 (VM sol-ch-1), 12 Dec. One fix from that
-- run: candles_1d needs PARTITION BY tuple(), or CREATE ... AS inherits the month partition.
-- Target: the new VM, newest LTS (26.8 at the time of writing).
-- Reasons for every choice: ../02-schema-design.md. Reads it serves: ../01-read-inventory.md.
--
-- Conventions
--   Public keys      FixedString(32)  raw bytes; base58 only at the API (base58Encode / base58Decode)
--   Signatures       FixedString(64)  raw bytes
--   Raw amounts      UInt64           SPL amounts and lamports are u64 on chain
--   Unknown          a *_known UInt8 flag beside the value; 0 is a real zero
--   Events           MergeTree; duplicates are stopped by the insert token, not by the engine
--   State            ReplacingMergeTree(version), version = the slot that wrote the row
--   Additive sums    AggregatingMergeTree with SimpleAggregateFunction, never partitioned by time
--   Every table an insert reaches has non_replicated_deduplication_window
--   No TTL moves data to cold. A month goes cold only after it is closed and merged to one
--   part, by the month-close job (02-schema-design.md, section 6).

CREATE DATABASE IF NOT EXISTS solana;
CREATE DATABASE IF NOT EXISTS solana_raw;

-- ---------------------------------------------------------------------------
-- 1. Events
-- ---------------------------------------------------------------------------

-- Every trade ix decodes. The one raw table every displayed value derives from.
CREATE TABLE IF NOT EXISTS solana.trades
(
    mint                      FixedString(32)                CODEC(ZSTD(1)),
    slot                      UInt64                         CODEC(Delta, ZSTD(1)),
    tx_index                  UInt32                         CODEC(T64, ZSTD(1)),
    event_index               UInt16                         CODEC(T64, ZSTD(1)),
    block_time                DateTime('UTC')                CODEC(Delta, ZSTD(1)),
    signature                 FixedString(64)                CODEC(ZSTD(1)),
    pool                      FixedString(32)                CODEC(ZSTD(1)),
    venue                     LowCardinality(String)         CODEC(ZSTD(1)),
    quote_mint                LowCardinality(FixedString(32)) CODEC(ZSTD(1)),
    side                      Enum8('buy' = 1, 'sell' = 2)   CODEC(ZSTD(1)),
    trader                    FixedString(32)                CODEC(ZSTD(3)),
    -- The fee payer when it is not the trader; 32 zero bytes when it is the trader.
    signer                    FixedString(32)                CODEC(ZSTD(1)),
    token_amount_raw          UInt64                         CODEC(ZSTD(3)),
    quote_amount_raw          UInt64                         CODEC(ZSTD(3)),
    -- Bonding-curve reserves after the trade. reserves_known = 0 on a venue that reports none.
    virtual_token_reserves    UInt64                         CODEC(Delta, ZSTD(3)),
    real_token_reserves       UInt64                         CODEC(Delta, ZSTD(3)),
    quote_virtual_reserve_raw Int128                         CODEC(ZSTD(3)),
    quote_real_reserve_raw    UInt64                         CODEC(Delta, ZSTD(3)),
    reserves_known            UInt8                          CODEC(ZSTD(1)),
    -- Executed price (fees out) and the price after the trade, quote raw units per token raw unit.
    price                     Float64                        CODEC(Gorilla, ZSTD(1)),
    price_after               Float64                        CODEC(Gorilla, ZSTD(1)),
    -- USD per whole quote unit at the previous closed minute, fixed at write. 0 with known = 0 when no rate.
    quote_usd                 Float64                        CODEC(Gorilla, ZSTD(1)),
    quote_usd_known           UInt8                          CODEC(ZSTD(1)),
    fee_lamports              UInt64                         CODEC(T64, ZSTD(3)),
    creator_fee_lamports      UInt64                         CODEC(T64, ZSTD(3)),
    buyback_fee_lamports      UInt64                         CODEC(T64, ZSTD(3)),
    tx_fee_lamports           UInt64                         CODEC(T64, ZSTD(3)),
    tip_lamports              UInt64                         CODEC(T64, ZSTD(3)),
    main_pool                 UInt8                          CODEC(ZSTD(1)),
    -- 'direct' when no router; 'unknown' when not judged.
    route                     LowCardinality(String)         CODEC(ZSTD(1)),
    -- 'none' when no terminal fee account; 'unknown' when not judged.
    platform                  LowCardinality(String)         CODEC(ZSTD(1)),
    decoder_version           UInt16                         CODEC(ZSTD(1)),
    INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 1,
    INDEX idx_time block_time TYPE minmax GRANULARITY 1
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, tx_index, event_index)
SETTINGS index_granularity = 2048,
         non_replicated_deduplication_window = 10000,
         storage_policy = 'hot_cold';

-- Every SPL transfer of a tracked coin. No user read today; rebuild and audit source.
CREATE TABLE IF NOT EXISTS solana.transfers
(
    mint            FixedString(32)        CODEC(ZSTD(1)),
    slot            UInt64                 CODEC(Delta, ZSTD(1)),
    tx_index        UInt32                 CODEC(T64, ZSTD(1)),
    event_index     UInt32                 CODEC(T64, ZSTD(1)),
    block_time      DateTime('UTC')        CODEC(Delta, ZSTD(1)),
    signature       FixedString(64)        CODEC(ZSTD(1)),
    from_owner      FixedString(32)        CODEC(ZSTD(3)),
    to_owner        FixedString(32)        CODEC(ZSTD(3)),
    amount_raw      UInt64                 CODEC(ZSTD(3)),
    kind            LowCardinality(String) CODEC(ZSTD(1)),
    venue           LowCardinality(String) CODEC(ZSTD(1)),
    source          LowCardinality(String) CODEC(ZSTD(1)),
    decoder_version UInt16                 CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, tx_index, event_index)
SETTINGS index_granularity = 2048,
         non_replicated_deduplication_window = 10000,
         storage_policy = 'hot_cold';

-- A coin's creation: chain facts only, never rewritten. Card identity, dev panel, search.
CREATE TABLE IF NOT EXISTS solana.launches
(
    mint            FixedString(32)                 CODEC(ZSTD(1)),
    slot            UInt64                          CODEC(ZSTD(1)),
    tx_index        UInt32                          CODEC(ZSTD(1)),
    block_time      DateTime('UTC')                 CODEC(ZSTD(1)),
    signature       FixedString(64)                 CODEC(ZSTD(1)),
    creator         FixedString(32)                 CODEC(ZSTD(1)),
    creator_known   UInt8                           CODEC(ZSTD(1)),
    venue           LowCardinality(String)          CODEC(ZSTD(1)),
    platform        LowCardinality(String)          CODEC(ZSTD(1)),
    curve           FixedString(32)                 CODEC(ZSTD(1)),
    quote_mint      LowCardinality(FixedString(32)) CODEC(ZSTD(1)),
    name            String                          CODEC(ZSTD(3)),
    symbol          String                          CODEC(ZSTD(3)),
    uri             String                          CODEC(ZSTD(3)),
    decimals        UInt8                           CODEC(ZSTD(1)),
    decimals_known  UInt8                           CODEC(ZSTD(1)),
    supply_raw      UInt64                          CODEC(ZSTD(1)),
    supply_known    UInt8                           CODEC(ZSTD(1)),
    token_program   LowCardinality(String)          CODEC(ZSTD(1)),
    decoder_version UInt16                          CODEC(ZSTD(1)),
    symbol_lc       String MATERIALIZED lower(symbol) CODEC(ZSTD(3)),
    name_lc         String MATERIALIZED lower(name)   CODEC(ZSTD(3)),
    PROJECTION p_creator (SELECT creator, mint, slot, block_time, venue ORDER BY creator, mint),
    PROJECTION p_symbol (SELECT symbol_lc, mint, creator, block_time, name, symbol ORDER BY symbol_lc, mint)
)
ENGINE = MergeTree
ORDER BY (mint, slot)
SETTINGS index_granularity = 256,
         non_replicated_deduplication_window = 10000;

-- A coin leaving its curve. Every event kept; a reader takes the earliest.
CREATE TABLE IF NOT EXISTS solana.migrations
(
    mint            FixedString(32)        CODEC(ZSTD(1)),
    slot            UInt64                 CODEC(ZSTD(1)),
    tx_index        UInt32                 CODEC(ZSTD(1)),
    block_time      DateTime('UTC')        CODEC(ZSTD(1)),
    signature       FixedString(64)        CODEC(ZSTD(1)),
    venue           LowCardinality(String) CODEC(ZSTD(1)),
    target_dex      LowCardinality(String) CODEC(ZSTD(1)),
    kind            LowCardinality(String) CODEC(ZSTD(1)),
    pool            FixedString(32)        CODEC(ZSTD(1)),
    curve           FixedString(32)        CODEC(ZSTD(1)),
    decoder_version UInt16                 CODEC(ZSTD(1))
)
ENGINE = MergeTree
ORDER BY (mint, slot, tx_index)
SETTINGS index_granularity = 256,
         non_replicated_deduplication_window = 10000;

-- LP adds, removals and drains.
CREATE TABLE IF NOT EXISTS solana.liquidity_events
(
    mint                 FixedString(32)                 CODEC(ZSTD(1)),
    slot                 UInt64                          CODEC(ZSTD(1)),
    tx_index             UInt32                          CODEC(ZSTD(1)),
    event_index          UInt32                          CODEC(ZSTD(1)),
    block_time           DateTime('UTC')                 CODEC(ZSTD(1)),
    signature            FixedString(64)                 CODEC(ZSTD(1)),
    pool                 FixedString(32)                 CODEC(ZSTD(1)),
    venue                LowCardinality(String)          CODEC(ZSTD(1)),
    kind                 LowCardinality(String)          CODEC(ZSTD(1)),
    provider             FixedString(32)                 CODEC(ZSTD(1)),
    quote_mint           LowCardinality(FixedString(32)) CODEC(ZSTD(1)),
    quote_amount_raw     UInt64                          CODEC(ZSTD(1)),
    token_amount_raw     UInt64                          CODEC(ZSTD(1)),
    token_amount_known   UInt8                           CODEC(ZSTD(1)),
    pool_quote_after_raw UInt64                          CODEC(ZSTD(1)),
    pool_token_after_raw UInt64                          CODEC(ZSTD(1)),
    pool_after_known     UInt8                           CODEC(ZSTD(1)),
    closes_position      UInt8                           CODEC(ZSTD(1)),
    pool_drained         UInt8                           CODEC(ZSTD(1)),
    decoder_version      UInt16                          CODEC(ZSTD(1))
)
ENGINE = MergeTree
ORDER BY (mint, slot, tx_index, event_index)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

-- ---------------------------------------------------------------------------
-- 2. State (one newest row per key, written by the fold, version = slot)
-- ---------------------------------------------------------------------------

-- Running state of a coin, written when one of its minutes closes or a flag changes.
-- The row is its own checkpoint: it holds the position it is valid for.
CREATE TABLE IF NOT EXISTS solana.coin_state
(
    mint                      FixedString(32)        CODEC(ZSTD(1)),
    version                   UInt64                 CODEC(ZSTD(1)),
    as_of_slot                UInt64                 CODEC(ZSTD(1)),
    as_of_tx_index            UInt32                 CODEC(ZSTD(1)),
    as_of_event_index         UInt16                 CODEC(ZSTD(1)),
    first_trade_slot          UInt64                 CODEC(ZSTD(1)),
    first_trade_time          DateTime('UTC')        CODEC(ZSTD(1)),
    last_trade_slot           UInt64                 CODEC(ZSTD(1)),
    last_trade_time           DateTime('UTC')        CODEC(ZSTD(1)),
    last_price                Float64                CODEC(ZSTD(1)),
    ath_price                 Float64                CODEC(ZSTD(1)),
    ath_slot                  UInt64                 CODEC(ZSTD(1)),
    ath_time                  DateTime('UTC')        CODEC(ZSTD(1)),
    -- Lifetime counters on the main pool, and off it.
    trades                    UInt64                 CODEC(ZSTD(1)),
    buys                      UInt64                 CODEC(ZSTD(1)),
    sells                     UInt64                 CODEC(ZSTD(1)),
    vol_lamports              UInt128                CODEC(ZSTD(1)),
    trades_off                UInt64                 CODEC(ZSTD(1)),
    vol_lamports_off          UInt128                CODEC(ZSTD(1)),
    main_pool                 FixedString(32)        CODEC(ZSTD(1)),
    main_venue                LowCardinality(String) CODEC(ZSTD(1)),
    graduated                 UInt8                  CODEC(ZSTD(1)),
    graduated_slot            UInt64                 CODEC(ZSTD(1)),
    graduated_time            DateTime('UTC')        CODEC(ZSTD(1)),
    target_dex                LowCardinality(String) CODEC(ZSTD(1)),
    lp_burned                 UInt8                  CODEC(ZSTD(1)),
    lp_burned_known           UInt8                  CODEC(ZSTD(1)),
    virtual_token_reserves    UInt64                 CODEC(ZSTD(1)),
    real_token_reserves       UInt64                 CODEC(ZSTD(1)),
    quote_virtual_reserve_raw Int128                 CODEC(ZSTD(1)),
    quote_real_reserve_raw    UInt64                 CODEC(ZSTD(1)),
    reserves_known            UInt8                  CODEC(ZSTD(1)),
    -- Cohort results; the members are in cohort_members.
    snipers                   UInt32                 CODEC(ZSTD(1)),
    snipers_known             UInt8                  CODEC(ZSTD(1)),
    bundlers                  UInt32                 CODEC(ZSTD(1)),
    bundlers_known            UInt8                  CODEC(ZSTD(1)),
    insiders                  UInt32                 CODEC(ZSTD(1)),
    insiders_known            UInt8                  CODEC(ZSTD(1)),
    cohorts_through_slot      UInt64                 CODEC(ZSTD(1)),
    cohort_rule_epoch         UInt16                 CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
ORDER BY mint
SETTINGS index_granularity = 256,
         non_replicated_deduplication_window = 10000;

-- Facts fetched from outside the chain (metadata uri, DexScreener). One writer: the metadata worker.
-- Kept apart from chain-derived tables: it cannot be rebuilt from the chain.
CREATE TABLE IF NOT EXISTS solana.token_meta
(
    mint           FixedString(32)                               CODEC(ZSTD(1)),
    version        UInt64                                        CODEC(ZSTD(1)),
    state          Enum8('pending' = 0, 'ok' = 1, 'failed' = 2)  CODEC(ZSTD(1)),
    image_url      String                                        CODEC(ZSTD(3)),
    description    String                                        CODEC(ZSTD(3)),
    twitter        String                                        CODEC(ZSTD(3)),
    website        String                                        CODEC(ZSTD(3)),
    telegram       String                                        CODEC(ZSTD(3)),
    dex_paid       UInt8                                         CODEC(ZSTD(1)),
    dex_paid_known UInt8                                         CODEC(ZSTD(1)),
    dex_paid_at    DateTime('UTC')                               CODEC(ZSTD(1)),
    fetched_at     DateTime('UTC')                               CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
ORDER BY mint
SETTINGS index_granularity = 256,
         non_replicated_deduplication_window = 10000;

-- Pool registry: facts about a pool, not its running reserves.
CREATE TABLE IF NOT EXISTS solana.pools
(
    mint            FixedString(32)                 CODEC(ZSTD(1)),
    pool            FixedString(32)                 CODEC(ZSTD(1)),
    version         UInt64                          CODEC(ZSTD(1)),
    venue           LowCardinality(String)          CODEC(ZSTD(1)),
    pool_kind       LowCardinality(String)          CODEC(ZSTD(1)),
    base_vault      FixedString(32)                 CODEC(ZSTD(1)),
    quote_vault     FixedString(32)                 CODEC(ZSTD(1)),
    quote_mint      LowCardinality(FixedString(32)) CODEC(ZSTD(1)),
    base_decimals   UInt8                           CODEC(ZSTD(1)),
    quote_decimals  UInt8                           CODEC(ZSTD(1)),
    decimals_known  UInt8                           CODEC(ZSTD(1)),
    discovered_slot UInt64                          CODEC(ZSTD(1)),
    retired         UInt8                           CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
ORDER BY (mint, pool)
SETTINGS index_granularity = 256,
         non_replicated_deduplication_window = 10000;

-- Cohort results as member rows. A better detector writes a higher detector_version;
-- is_member = 0 withdraws a label. Replaces the rewritten address arrays of ix.cohorts.
CREATE TABLE IF NOT EXISTS solana.cohort_members
(
    mint             FixedString(32)                                                CODEC(ZSTD(1)),
    cohort           Enum8('sniper' = 1, 'bundler' = 2, 'insider' = 3, 'dev' = 4)   CODEC(ZSTD(1)),
    wallet           FixedString(32)                                                CODEC(ZSTD(1)),
    version          UInt64                                                         CODEC(ZSTD(1)),
    is_member        UInt8                                                          CODEC(ZSTD(1)),
    first_slot       UInt64                                                         CODEC(ZSTD(1)),
    detector         LowCardinality(String)                                         CODEC(ZSTD(1)),
    detector_version UInt16                                                         CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
ORDER BY (mint, cohort, wallet)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

-- Bars. One row per (coin, bucket); the open bucket is rewritten with a higher version.
-- Prices in quote raw units per token raw unit; volumes raw. *_off = trades off the main pool.
CREATE TABLE IF NOT EXISTS solana.candles_1m
(
    mint              FixedString(32) CODEC(ZSTD(1)),
    ts                DateTime('UTC') CODEC(Delta, ZSTD(1)),
    version           UInt64          CODEC(ZSTD(1)),
    open_raw          Float64         CODEC(Gorilla, ZSTD(1)),
    high_raw          Float64         CODEC(Gorilla, ZSTD(1)),
    low_raw           Float64         CODEC(Gorilla, ZSTD(1)),
    close_raw         Float64         CODEC(Gorilla, ZSTD(1)),
    vol_lamports      UInt64          CODEC(T64, ZSTD(1)),
    vol_token_raw     UInt128         CODEC(ZSTD(1)),
    vol_usd           Float64         CODEC(Gorilla, ZSTD(1)),
    trades            UInt32          CODEC(T64, ZSTD(1)),
    buys              UInt32          CODEC(T64, ZSTD(1)),
    sells             UInt32          CODEC(T64, ZSTD(1)),
    vol_lamports_off  UInt64          CODEC(T64, ZSTD(1)),
    vol_token_raw_off UInt128         CODEC(ZSTD(1)),
    trades_off        UInt32          CODEC(T64, ZSTD(1)),
    buys_off          UInt32          CODEC(T64, ZSTD(1)),
    sells_off         UInt32          CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
PARTITION BY toYYYYMM(ts)
ORDER BY (mint, ts)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

CREATE TABLE IF NOT EXISTS solana.candles_1h AS solana.candles_1m
ENGINE = ReplacingMergeTree(version)
PARTITION BY toYear(ts)
ORDER BY (mint, ts)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

-- Daily bars: long-range charts, daily stats, ATH per day. Replaces the plan's coin_daily.
CREATE TABLE IF NOT EXISTS solana.candles_1d AS solana.candles_1m
ENGINE = ReplacingMergeTree(version)
PARTITION BY tuple()
ORDER BY (mint, ts)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

CREATE TABLE IF NOT EXISTS solana.pool_candles_1m
(
    mint              FixedString(32) CODEC(ZSTD(1)),
    pool              FixedString(32) CODEC(ZSTD(1)),
    ts                DateTime('UTC') CODEC(Delta, ZSTD(1)),
    version           UInt64          CODEC(ZSTD(1)),
    open_raw          Float64         CODEC(Gorilla, ZSTD(1)),
    high_raw          Float64         CODEC(Gorilla, ZSTD(1)),
    low_raw           Float64         CODEC(Gorilla, ZSTD(1)),
    close_raw         Float64         CODEC(Gorilla, ZSTD(1)),
    vol_lamports      UInt64          CODEC(T64, ZSTD(1)),
    vol_token_raw     UInt128         CODEC(ZSTD(1)),
    trades            UInt32          CODEC(T64, ZSTD(1)),
    buys              UInt32          CODEC(T64, ZSTD(1)),
    sells             UInt32          CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
PARTITION BY toYYYYMM(ts)
ORDER BY (mint, pool, ts)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000,
         storage_policy = 'hot_cold';

-- SOL and USD value of every quote asset, per minute. The one owner of historical rates.
CREATE TABLE IF NOT EXISTS solana.quote_rates_1m
(
    quote_mint         LowCardinality(FixedString(32)) CODEC(ZSTD(1)),
    ts                 DateTime('UTC')                 CODEC(Delta, ZSTD(1)),
    version            UInt64                          CODEC(ZSTD(1)),
    lamports_per_quote Float64                         CODEC(Gorilla, ZSTD(1)),
    usd_per_quote      Float64                         CODEC(Gorilla, ZSTD(1)),
    usd_known          UInt8                           CODEC(ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
PARTITION BY toYear(ts)
ORDER BY (quote_mint, ts)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

-- ---------------------------------------------------------------------------
-- 3. Additive sums
-- ---------------------------------------------------------------------------

-- A wallet's lifetime totals in a coin. Rows are deltas (one per coin and wallet per batch);
-- the engine sums them. Read with sum() ... GROUP BY, correct merged or not, no FINAL.
-- Coin first: holders' entry prices, top traders, and a per-coin rebuild are key-prefix reads.
CREATE TABLE IF NOT EXISTS solana.positions
(
    mint            FixedString(32)                           CODEC(ZSTD(1)),
    trader          FixedString(32)                           CODEC(ZSTD(1)),
    first_trade     SimpleAggregateFunction(min, DateTime('UTC')) CODEC(ZSTD(1)),
    last_trade      SimpleAggregateFunction(max, DateTime('UTC')) CODEC(ZSTD(1)),
    buys            SimpleAggregateFunction(sum, UInt64)      CODEC(T64, ZSTD(1)),
    sells           SimpleAggregateFunction(sum, UInt64)      CODEC(T64, ZSTD(1)),
    bought_raw      SimpleAggregateFunction(sum, UInt128)     CODEC(ZSTD(1)),
    sold_raw        SimpleAggregateFunction(sum, UInt128)     CODEC(ZSTD(1)),
    spent_lamports  SimpleAggregateFunction(sum, UInt64)      CODEC(T64, ZSTD(1)),
    got_lamports    SimpleAggregateFunction(sum, UInt64)      CODEC(T64, ZSTD(1)),
    spent_usd       SimpleAggregateFunction(sum, Float64)     CODEC(ZSTD(1)),
    got_usd         SimpleAggregateFunction(sum, Float64)     CODEC(ZSTD(1)),
    -- Trades counted in the USD sums; (buys + sells) - usd_trades had no rate.
    usd_trades      SimpleAggregateFunction(sum, UInt64)      CODEC(T64, ZSTD(1)),
    fees_lamports   SimpleAggregateFunction(sum, UInt64)      CODEC(T64, ZSTD(1))
)
ENGINE = AggregatingMergeTree
ORDER BY (mint, trader)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

-- The same deltas in wallet order, for the wallet page. A copy of a fact positions owns:
-- built for the benchmark, kept only if the wallet-page read needs it (gate B6).
CREATE TABLE IF NOT EXISTS solana.positions_by_trader AS solana.positions
ENGINE = AggregatingMergeTree
ORDER BY (trader, mint)
SETTINGS index_granularity = 1024,
         non_replicated_deduplication_window = 10000;

CREATE MATERIALIZED VIEW IF NOT EXISTS solana.positions_by_trader_mv
TO solana.positions_by_trader
AS SELECT * FROM solana.positions;

-- ---------------------------------------------------------------------------
-- 4. Control
-- ---------------------------------------------------------------------------

-- One row per table per batch, written after the batch's inserts. Append-only.
-- K (the last slot stored) is max(last_slot). Also the ledger for per-day and per-venue
-- checks, so no check has to scan the coin-sorted trade table by slot or by day.
CREATE TABLE IF NOT EXISTS solana.ingest_log
(
    first_slot      UInt64                 CODEC(Delta, ZSTD(1)),
    last_slot       UInt64                 CODEC(Delta, ZSTD(1)),
    table_name      LowCardinality(String) CODEC(ZSTD(1)),
    rows            UInt32                 CODEC(ZSTD(1)),
    first_time      DateTime('UTC')        CODEC(Delta, ZSTD(1)),
    last_time       DateTime('UTC')        CODEC(Delta, ZSTD(1)),
    source          LowCardinality(String) CODEC(ZSTD(1)),
    decoder_version UInt16                 CODEC(ZSTD(1)),
    written_at      DateTime('UTC')        CODEC(Delta, ZSTD(1))
)
ENGINE = MergeTree
ORDER BY (first_slot, table_name)
SETTINGS non_replicated_deduplication_window = 10000;

-- ---------------------------------------------------------------------------
-- 5. Raw archive (owner decision D-RAW: build or accept re-extraction)
-- ---------------------------------------------------------------------------

-- Every transaction that touched a venue program, whole, so a decoder fix re-decodes
-- without downloading the chain again. Range reads only, one reader (the re-decode job).
-- 10 epochs (4,320,000 slots, about 20 days) per partition: an Old Faithful epoch file
-- maps into one partition.
CREATE TABLE IF NOT EXISTS solana_raw.txs
(
    slot       UInt64          CODEC(Delta, ZSTD(1)),
    tx_index   UInt32          CODEC(T64, ZSTD(1)),
    block_time DateTime('UTC') CODEC(Delta, ZSTD(1)),
    signature  FixedString(64) CODEC(ZSTD(1)),
    -- The transaction as ix's TxView reads it: message, meta, inner instructions, balances, logs.
    body       String          CODEC(ZSTD(6)),
    source     LowCardinality(String) CODEC(ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY intDiv(slot, 4320000)
ORDER BY (slot, tx_index)
SETTINGS index_granularity = 8192,
         non_replicated_deduplication_window = 10000,
         storage_policy = 'hot_cold';
