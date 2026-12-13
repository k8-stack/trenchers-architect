-- Synthetic trades for one day, shaped from the 11 to 13 Dec measurements:
-- 28.3M trades a day; 55% on 5,000 long-lived coins with a heavy head; 45% on that day's
-- 56,000 newborn coins, each trading in a burst after its birth; 1M wallets plus 2,000 bots;
-- about 16% curve rows.
-- Signatures are fully random (worst case for size: real rows repeat a signature 1.2 times).
-- Parameters: db, day (Date), day_index, rows.
INSERT INTO {db:Identifier}.trades
SELECT
    toFixedString(concat(reinterpretAsFixedString(sipHash128(coin)), reinterpretAsFixedString(sipHash128(coin, 1))), 32) AS mint,
    380000000 + toUInt64({day_index:UInt32}) * 216000 + intDiv(n * 216000, {rows:UInt64}) AS slot,
    toUInt32(n % 1400) AS tx_index,
    toUInt16(0) AS event_index,
    toDateTime({day:Date}, 'UTC') + toUInt32(intDiv(n * 86400, {rows:UInt64})) AS block_time,
    randomFixedString(64) AS signature,
    toFixedString(concat(reinterpretAsFixedString(sipHash128(coin, pool_no)), reinterpretAsFixedString(sipHash128(coin, pool_no, 7))), 32) AS pool,
    multiIf(v < 59, 'pumpswap', v < 75, 'pump', v < 81, 'meteora_damm_v2', v < 86, 'whirlpool', v < 91, 'raydium_clmm', v < 95, 'dlmm', 'raydium_cpmm') AS venue,
    if(r1 % 20 = 0, toFixedString(repeat('U', 32), 32), toFixedString(repeat('S', 32), 32)) AS quote_mint,
    if(r1 % 2 = 0, 'buy', 'sell') AS side,
    toFixedString(concat(reinterpretAsFixedString(sipHash128(w)), reinterpretAsFixedString(sipHash128(w, 1))), 32) AS trader,
    toFixedString('', 32) AS signer,
    toUInt64(exp(randNormal(22., 2.5))) AS token_amount_raw,
    toUInt64(exp(randNormal(18., 2.))) AS quote_amount_raw,
    if(v >= 59 AND v < 75, 1000000000000000 - n % 1000000000, 0) AS virtual_token_reserves,
    if(v >= 59 AND v < 75, 800000000000000 - n % 1000000000, 0) AS real_token_reserves,
    if(v >= 59 AND v < 75, toInt128(30000000000 + n % 1000000000), toInt128(0)) AS quote_virtual_reserve_raw,
    if(v >= 59 AND v < 75, n % 1000000000, 0) AS quote_real_reserve_raw,
    toUInt8(v >= 59 AND v < 75) AS reserves_known,
    (1 + coin % 1000) * 1e-9 * (1 + 0.3 * sin(n / 200000. + coin)) AS price,
    (1 + coin % 1000) * 1e-9 * (1 + 0.3 * sin(n / 200000. + coin)) * 1.0005 AS price_after,
    150 + 10 * sin(n / 3000000.) AS quote_usd,
    toUInt8(1) AS quote_usd_known,
    toUInt64(exp(randNormal(13., 2.))) AS fee_lamports,
    toUInt64(exp(randNormal(10., 2.))) AS creator_fee_lamports,
    toUInt64(0) AS buyback_fee_lamports,
    5000 + r1 % 100000 AS tx_fee_lamports,
    if(r1 % 4 = 0, r1 % 10000000, 0) AS tip_lamports,
    toUInt8(pool_no = 0) AS main_pool,
    multiIf(r1 % 10 < 5, 'direct', r1 % 10 < 8, 'jupiter', 'okx') AS route,
    ['none', 'axiom', 'photon', 'bullx', 'gmgn', 'trojan'][1 + w % 6] AS platform,
    toUInt16(1) AS decoder_version
FROM
(
    SELECT
        number AS n,
        toUInt32(intDiv(number * 1440, {rows:UInt64})) AS minute_of_day,
        toUInt32(pow(rand64(1) / 18446744073709551616., 2.2) * 5000) AS c0,
        rand(6) % 100 < 55 AS is_head,
        -- A long-lived coin is quiet two minutes of three: its trades then go to a busier coin.
        -- A newborn coin trades mostly in the minutes after its birth, with a tail of about two hours.
        if(is_head,
           if(sipHash64(c0, minute_of_day) % 3 = 0, c0, intDiv(c0, 16)),
           1000000000 + {day_index:UInt32} * 100000
             + toUInt32(greatest(toInt64(intDiv(number * 56000, {rows:UInt64})) - toInt64(pow(rand64(7) / 18446744073709551616., 6) * 5000), 0))) AS coin,
        -- 20% of trades come from 2,000 bots that trade every coin; the rest from a coin's own
        -- regulars (300 for a long-lived coin, 40 for a newborn), drawn from a pool of 1M wallets.
        if(rand(8) % 5 = 0,
           toUInt32(pow(rand64(2) / 18446744073709551616., 2.) * 2000),
           2000 + toUInt32(sipHash64(coin, toUInt32(pow(rand64(9) / 18446744073709551616., 2.) * if(is_head, 300, 40))) % 1000000)) AS w,
        rand64(3) AS r1,
        toUInt8(if(rand(4) % 10 < 8, 0, 1 + rand(5) % 2)) AS pool_no,
        toUInt8(sipHash64(coin) % 100) AS v
    FROM numbers({rows:UInt64})
)
SETTINGS max_insert_threads = 8, max_threads = 8, max_block_size = 1048576, min_insert_block_size_rows = 4000000, min_insert_block_size_bytes = 2000000000, insert_deduplicate = 0;
