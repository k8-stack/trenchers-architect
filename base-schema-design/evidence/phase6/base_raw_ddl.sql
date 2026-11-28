CREATE DATABASE IF NOT EXISTS base_raw;
CREATE TABLE IF NOT EXISTS base_raw.logs
(
    pass LowCardinality(String), block_number UInt64, transaction_index UInt64, log_index UInt64,
    transaction_hash FixedString(32), address FixedString(20),
    topic0 Nullable(FixedString(32)), topic1 Nullable(FixedString(32)), topic2 Nullable(FixedString(32)), topic3 Nullable(FixedString(32)),
    data String
)
ENGINE = ReplacingMergeTree PARTITION BY intDiv(block_number, 10000000) ORDER BY (block_number, log_index)
SETTINGS non_replicated_deduplication_window = 100000;
CREATE TABLE IF NOT EXISTS base_raw.transactions
(
    pass LowCardinality(String), rich UInt8, block_number UInt64, transaction_index UInt64, hash FixedString(32),
    `from` Nullable(FixedString(20)), `to` Nullable(FixedString(20)),
    nonce Nullable(String), value Nullable(String), effective_gas_price Nullable(String), gas_used Nullable(String),
    contract_address Nullable(FixedString(20)), type Nullable(UInt8), status Nullable(UInt8), sighash Nullable(FixedString(4))
)
ENGINE = ReplacingMergeTree(rich) PARTITION BY intDiv(block_number, 10000000) ORDER BY (block_number, transaction_index)
SETTINGS non_replicated_deduplication_window = 100000;
CREATE TABLE IF NOT EXISTS base_raw.blocks
(
    pass LowCardinality(String), number UInt64, hash FixedString(32), parent_hash FixedString(32), timestamp String
)
ENGINE = ReplacingMergeTree PARTITION BY intDiv(number, 10000000) ORDER BY number
SETTINGS non_replicated_deduplication_window = 100000;
CREATE TABLE IF NOT EXISTS base_raw.loaded
(
    pass LowCardinality(String), dataset LowCardinality(String), folder String,
    rows UInt64, expected UInt64, files UInt32, query_id String, at DateTime DEFAULT now()
)
ENGINE = MergeTree ORDER BY (pass, dataset, folder, at);
