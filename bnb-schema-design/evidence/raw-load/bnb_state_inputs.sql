-- Phase C side inputs for the BNB history decode, built from bnb_raw (same filters as scripts/hood/backfill_state_inputs.sh,
-- BNB Flap portal per RV1-03), whole history at once. Idempotent by insert tokens.
CREATE TABLE IF NOT EXISTS bnb.bf_flap_progress (token FixedString(20), block_number UInt64, log_index UInt32, progress_raw UInt256)
  ENGINE = MergeTree ORDER BY (token, block_number, log_index);
CREATE TABLE IF NOT EXISTS bnb.bf_v2_sync (pair FixedString(20), block_number UInt64, log_index UInt32, r0 UInt256, r1 UInt256)
  ENGINE = MergeTree ORDER BY (pair, block_number, log_index);
INSERT INTO bnb.bf_flap_progress
SELECT toFixedString(substring(data, 13, 20), 20), block_number, toUInt32(log_index), reinterpretAsUInt256(reverse(substring(data, 33, 32)))
FROM bnb_raw.logs
WHERE block_number < 135473316 AND topic0 = unhex('4c35e20d1e9bce377c7d9ec1572d934e46d62961f4da8af5beb8002d5906742d')
  AND address = unhex('e2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0') AND length(data) = 64
SETTINGS insert_deduplication_token = 'bf_flap_progress:bnb_raw:all:135473316', max_execution_time = 0;
INSERT INTO bnb.bf_v2_sync
SELECT address, block_number, toUInt32(log_index), reinterpretAsUInt256(reverse(substring(data, 1, 32))), reinterpretAsUInt256(reverse(substring(data, 33, 32)))
FROM bnb_raw.logs
WHERE block_number < 135473316 AND topic0 = unhex('1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1') AND topic1 IS NULL AND length(data) = 64
SETTINGS insert_deduplication_token = 'bf_v2_sync:bnb_raw:all:135473316', max_execution_time = 0;
SELECT 'bf_flap_progress', count() FROM bnb.bf_flap_progress;
SELECT 'bf_v2_sync', count() FROM bnb.bf_v2_sync;
