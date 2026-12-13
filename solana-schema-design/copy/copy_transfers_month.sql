-- Copy one month of pulse.transfers into solana.transfers. The old rows have no tx_index: 0.
-- Parameters: lo, hi (DateTime strings, UTC).
INSERT INTO solana.transfers
SELECT
    toFixedString(if(length(tryBase58Decode(mint) AS m) = 32, m, ''), 32) AS mint,
    slot,
    toUInt32(0) AS tx_index,
    toUInt32(greatest(event_index, 0)) AS event_index,
    toDateTime(block_time, 'UTC') AS block_time,
    toFixedString(if(length(tryBase58Decode(signature) AS s) = 64, s, ''), 64) AS signature,
    toFixedString(if(length(tryBase58Decode(from_owner) AS f) = 32, f, ''), 32) AS from_owner,
    toFixedString(if(length(tryBase58Decode(to_owner) AS t) = 32, t, ''), 32) AS to_owner,
    amount_raw, kind, venue, source, toUInt16(0) AS decoder_version
FROM prod.transfers
WHERE block_time >= toDateTime64({lo:String}, 3, 'UTC') AND block_time < toDateTime64({hi:String}, 3, 'UTC')
SETTINGS max_insert_threads = 6, max_threads = 2, insert_deduplicate = 0, min_insert_block_size_rows = 4000000, min_insert_block_size_bytes = 2000000000,
         receive_timeout = 14400, send_timeout = 14400;
