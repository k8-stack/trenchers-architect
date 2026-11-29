-- T7: signed 256-bit sums in balances, across separate inserts and a forced merge
TRUNCATE TABLE rh_test.balances;
INSERT INTO rh_test.balances SELECT toFixedString(unhex('7ed598bcef8bd9edd8c97a195c6d13f40801ec7e'),20), toFixedString(unhex('aa00000000000000000000000000000000000001'),20), toInt256('1000000000000000000000000000000000000000000000000000000000000'), 100, 1;
INSERT INTO rh_test.balances SELECT toFixedString(unhex('7ed598bcef8bd9edd8c97a195c6d13f40801ec7e'),20), toFixedString(unhex('aa00000000000000000000000000000000000001'),20), toInt256('-999999999999999999999999999999999999999999999999999999999999'), 105, 1;
INSERT INTO rh_test.balances SELECT toFixedString(unhex('7ed598bcef8bd9edd8c97a195c6d13f40801ec7e'),20), toFixedString(unhex('aa00000000000000000000000000000000000002'),20), toInt256('500'), 101, 1;
INSERT INTO rh_test.balances SELECT toFixedString(unhex('7ed598bcef8bd9edd8c97a195c6d13f40801ec7e'),20), toFixedString(unhex('aa00000000000000000000000000000000000002'),20), toInt256('-500'), 102, 1;
SELECT 'T7 before merge: rows' AS t, count() FROM rh_test.balances;
SELECT 'T7 before merge' AS t, hex(holder), sum(delta_raw) AS balance, max(last_block), sum(transfers) FROM rh_test.balances GROUP BY holder ORDER BY holder;
OPTIMIZE TABLE rh_test.balances FINAL;
SELECT 'T7 after merge: rows (expect 2)' AS t, count() FROM rh_test.balances;
SELECT 'T7 after merge (expect 1 and 0; last_block 105 and 102; transfers 2 and 2)' AS t, hex(holder), sum(delta_raw) AS balance, max(last_block), sum(transfers) FROM rh_test.balances GROUP BY holder ORDER BY holder;

-- T8: column TTL on blocks.hash (older than 90 days is cleared on merge; newer is kept)
TRUNCATE TABLE rh_test.blocks;
INSERT INTO rh_test.blocks SELECT 1, now() - INTERVAL 200 DAY, toFixedString(unhex(repeat('11',32)),32), 5, 9, 100, 20000000, 1;
INSERT INTO rh_test.blocks SELECT 2, now() - INTERVAL 1 DAY, toFixedString(unhex(repeat('22',32)),32), 5, 9, 100, 20000000, 1;
OPTIMIZE TABLE rh_test.blocks FINAL;
SELECT 'T8 (expect block 1 hash all zero, block 2 hash kept)' AS t, number, hex(hash) FROM rh_test.blocks ORDER BY number;
