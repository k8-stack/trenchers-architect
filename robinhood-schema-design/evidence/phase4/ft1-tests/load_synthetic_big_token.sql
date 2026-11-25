-- One synthetic token with 20,000,000 trades over 10 days (about 23 a second), 200,000 distinct traders,
-- one of them (ee..01) heavy with about 1% of trades. For the worst-case benchmarks (T11, C3, TT1).
INSERT INTO rh_bench.trades
SELECT
    toFixedString(unhex('b16b16b16b16b16b16b16b16b16b16b16b16b16b'), 20),
    60000000 + {day} * 864000 + intDiv(number * 864000, 2000000) AS bn, toUInt32(number % 40),
    toDateTime('2026-09-08 00:00:00') + {day} * 86400 + intDiv(number * 86400, 2000000),
    reinterpretAsFixedString(sipHash128(number, {day})) || reinterpretAsFixedString(sipHash128(number, {day}, 1)),
    if(cityHash64(number, {day}) % 2 = 0, 'buy', 'sell'),
    if(cityHash64(number, {day}, 7) % 100 = 0, toFixedString(unhex('ee00000000000000000000000000000000000001'), 20), toFixedString(unhex('ff' || lower(hex(toUInt32(cityHash64(number, {day}, 3) % 200000))) || repeat('00', 15)), 20)) AS tr,
    tr, toFixedString(unhex(repeat('cd', 32)), 32), 'v4', 'uniswap', toFixedString(unhex(repeat('00', 20)), 20),
    toUInt256(cityHash64(number, 5) % 1000000000000000000000), toUInt256(cityHash64(number, 6) % 100000000000000000), toUInt256(0), toUInt256(0), 0,
    1e-9 * (1 + (cityHash64(number, 8) % 1000) / 1000), 1743e-18, 'onchain'
FROM numbers(2000000)
SETTINGS deduplicate_blocks_in_dependent_materialized_views = 1
