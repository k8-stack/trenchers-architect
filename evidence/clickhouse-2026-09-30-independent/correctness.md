# ClickHouse production data-correctness audit (independent) — 2026-09-30

Target: `clickhouse-0` prod, 24.8.14.39, via read-only MCP `ch_query` (500-row cap, one query at a time).
All timestamps UTC. Every raw `pulse.trades` read is bounded by `toYYYYMMDD(block_time)` and (for per-mint checks) `mint`, with `max_execution_time = 60`.

## 0. Schema facts used (from `system.tables.create_table_query`, read 2026-09-30 ~19:30Z)

- `candles_1s` / `candles_1m`: AggregatingMergeTree ORDER BY (mint, ts), PARTITION BY toYYYYMMDD(ts). `open` = `AggregateFunction(argMin, Float64, Tuple(UInt64, Int32))`, `close` = argMax with the same ordinal, `high`/`low` = SimpleAggregateFunction(max/min), `vol_sol`, `vol_token`, `trades`, `buys`, `sells` = SimpleAggregateFunction(sum). 1s TTL 30 d, 1m TTL 365 d. `non_replicated_deduplication_window = 1000` on both.
- `candles_1s_mv` reads `pulse.trades`; ordinal `ord = (if(block_time >= 2026-08-25, slot*2^30 + if(slot >= 451719008 AND tx_index < 2^30, tx_index, cityHash64(signature) & (2^30-1)), slot), event_index)`. `price_sol` = post_price_sol if > 0 else reserve-derived; `open_price` = pre_price_sol if > 0 else pump.fun virtual-reserve back-calc else post_price_sol else reserve-derived. `ohlc_eligible = NOT is_dust AND ohlc_side_pool = 0 AND NOT exec_disagree(>10x vs exec price on AMM ix) AND isFinite(open_price) AND open_price > 0 AND ohlc_main != 0`. Row filter: `isFinite(price_sol) AND price_sol > 0`. `high = max(if(eligible, greatest(open_price, price_sol), 0))`, `low = min(if(eligible, least(open_price, price_sol), inf))`. `trades = count()`, `buys = countIf(side='buy')`, `vol_sol = sum(sol_amount_lamports)/1e9`, `vol_token = sum(token_amount_raw / 10^dec)` where dec = token_decimals or (9 for boop/daos_fun/printr/moonit/heaven else 6) when 0. **Counts and volumes are NOT gated by ohlc_eligible; only OHLC is.**
- `candles_1m_mv` reads `candles_1s` (chain): argMinMergeState(open), max(high), min(low), argMaxMergeState(close), sums; GROUP BY mint, toStartOfInterval(ts, 1 min).
- `pulse.trades_ohlc` VIEW exposes `price_sol`, `open_price`, `is_dust`, `ohlc_eligible`, `reject_reason`, `price_source` with the identical expressions (used below for raw recomputation).
- `mint_daily` AMT ORDER BY (mint, day), PARTITION BY toYYYYMM(day): min_slot, max_slot, first_sig/first_time (argMin), last_sig (argMax), trades, buys, sells, vol_lamports, fees_lamports (fee + creator_fee, each capped: if fee > 10 % of vol (55 % for meteora_damm_v2) then 0.3 % of vol). **Ordinal differs from candles: uses `slot*2^30 + cityHash64(signature)&mask` (no tx_index).** MV filter: block_time >= 2026-08-07.
- `trader_pnl_daily` AMT ORDER BY (mint, trader, day), TTL 90 d; MV filter trader != '' AND block_time >= 2026-08-08.
- `mint_price_summary` AMT ORDER BY mint: ath_high = max(high) **from candles_1s** (so ATH covers only what candles_1s holds/held when folded), first_ts, last_ts. No `covered`/stamp column.
- `holder_state` ReplacingMergeTree(ver) ORDER BY (mint, owner): balance_raw, slot, boot_epoch, ver, source, writer_epoch, ingest_time.

## 1. Candle consistency: candles_1m vs candles_1s rolled to 1 minute (day 2026-09-29)

**Sample.** 10 high-activity mints by `sum(trades)` in candles_1m on 20260929 (`SELECT mint, count(), uniqExact(ts), sum(trades) FROM pulse.candles_1m WHERE toYYYYMMDD(ts)=20260929 GROUP BY mint ORDER BY sum(trades) DESC LIMIT 10`, 19:33Z):

| mint | 1m rows | distinct ts | trades |
|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 1401 | 1395 | 217,599 |
| 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 1388 | 1383 | 158,463 |
| Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 1282 | 1276 | 126,914 |
| DJTu7vi8norVzdVAffgvb39VP7wjKeTsgaMBJrzfxvoF | 1177 | 1174 | 113,532 |
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 1443 | 1439 | 108,202 |
| 9k7NgXqiJ7tvLtiB6HXdJHnKZZynFz46AB6Eg4Uwpump | 1217 | 1215 | 104,029 |
| GFPSV2er2VxXvQHAGj3rLKG7rk2QyBPrxcjGafEK2TCD | 228 | 228 | 87,226 |
| 7Wh6rxVWUBFCNCWCz7nLaV7z3SDr2M6rFTjjWP6aE8p1 | 130 | 128 | 83,897 |
| 64ptPt5uFrFrC7VKNWoqptDe3e2HXh5cNJdKQo8Kp7SZ | 164 | 164 | 66,529 |
| 8n1Qyjo7LrQMFaZsTJ3K1qPkNRMxDmS6R4eDjkvjpump | 1299 | 1296 | 64,998 |

(rows > distinct ts = unmerged AMT state rows; expected, collapsed by -Merge at read.)

10 low-activity mints: the tail with exactly 10 trades/day (`HAVING sum(trades) BETWEEN 10 AND 40 ORDER BY trades ASC, mint LIMIT 10`): 11CuqiVV3E22ieWSWRpibk7W6P3rC1hmebB5eaApump, 1218fTnHYWSuERQXF55jzbneYycQ3fb39tbCn9oxgift, 12utVV58y4HfCRjymXjytXSGiYskRQGZEjDEveJAF2YN, 13rVhgTtEjE9zA7f33GhQTnbqJeq18uN6PN4Fbwmpump, 14EhQ7TKmNo2QonoGpxaSHtBgdLh3VVgy2XDn2u7pNah, 1o9choka2ygn4me4WPvbN82ax39r74hsMjeYpHGryAQ, 211kuMgUbqUqUuDp6SKgtgvF4VFhGq1AthYUBP7vbonk, 2142zE6fNVYSZLWDfYFapj4UMprChxwxyAtRmamgpump, 21uK1vtXucqrfDhQUQSjrucQffdoqWnR2rqtEAaLkC94, 22azVcPYk8TbNLEfvV6KTTtUxwLodcQSeK7H4YScpump (1-8 buckets each; 26 buckets total). Sampling note: the literal tail (1-trade mints) gives one-row comparisons, so the tail was taken at the 10-trade rung.

**SQL (19:35Z).** Full day, all 20 mints (the whole day rather than one hour, since both tables are mint-sorted and the read is cheap):
```sql
WITH mints AS (SELECT arrayJoin([...20 mints...]) AS m),
m1 AS (SELECT mint, ts, argMinMerge(open) o, max(high) h, min(low) l, argMaxMerge(close) c, sum(vol_sol) vs, sum(vol_token) vt, sum(trades) t, sum(buys) b, sum(sells) s
       FROM pulse.candles_1m WHERE toYYYYMMDD(ts)=20260929 AND mint IN (SELECT m FROM mints) GROUP BY mint, ts),
s1 AS (SELECT mint, toStartOfMinute(ts) ts, argMinMerge(open) o, max(high) h, min(low) l, argMaxMerge(close) c, sum(vol_sol) vs, sum(vol_token) vt, sum(trades) t, sum(buys) b, sum(sells) s
       FROM pulse.candles_1s WHERE toYYYYMMDD(ts)=20260929 AND mint IN (SELECT m FROM mints) GROUP BY mint, ts)
SELECT is_high, count() buckets, countIf(m1.mint='') missing_in_1m, countIf(s1.mint='') missing_in_1s,
  countIf(all 11 fields bitwise equal) exact_match, countIf(h!=h OR l!=l) hl_mismatch, countIf(o!=o OR c!=c) oc_mismatch,
  countIf(rel diff vol > 1e-9) vol_mismatch, countIf(t!=t OR b!=b OR s!=s) count_mismatch
FROM m1 FULL OUTER JOIN s1 USING (mint, ts) GROUP BY is_high
```

**Result.**

| group | buckets | missing in 1m | missing in 1s | exact (bitwise) | high/low mismatch | open/close mismatch | volume mismatch (>1e-9 rel) | trade/buy/sell count mismatch |
|---|---|---|---|---|---|---|---|---|
| 10 high mints | 9,698 | 0 | 0 | 3,099 | 0 | 0 | 0 | 0 |
| 10 low mints | 26 | 0 | 0 | 24 | 0 | 0 | 0 | 0 |

Follow-up on the non-bitwise buckets (19:36Z): 4,855 / 9,724 buckets differ bitwise in `vol_sol` and 4,811 in `vol_token`; max relative difference 9.1e-16 (vol_sol) / 1.2e-15 (vol_token); max absolute vol_sol difference 2.3e-12 SOL. That is Float64 summation-order noise (the 1m MV folds 1s partial states in a different order than a read-time GROUP BY), not a data difference.

**Verdict: MATCH.** The 1s -> 1m chain is internally consistent for all 9,724 buckets across 20 mints: OHLC identical, counts identical, volumes identical to 1e-15 relative. The 1m rung has no missing buckets relative to 1s and no double-folded counts (1m trades never > 1s trades).

## 2. Candles vs raw trades (recompute with the exact MV expression)

**Method.** For each (mint, window) the 1-minute OHLCV is recomputed from `pulse.trades` bounded by `toYYYYMMDD(block_time)=20260929 AND mint=... AND block_time in window`, `SETTINGS max_execution_time=60`, using the literal `candles_1s_mv` SELECT body (ord with tx_index, price_sol / open_price multiIf, is_dust, exec_px 10x disagreement, `ohlc_eligible`, `isFinite(price_sol) AND price_sol > 0` row filter, `dec` fallback), then FULL OUTER JOINed against `candles_1m` (-Merge) and `candles_1s` rolled to 1 min. Template saved as `rawq.sql` in the session scratchpad; the per-mint SQL is the template with `__MINT__/__T0__/__T1__` substituted. Output columns: buckets, missing on each side, raw rows vs `uniqExact(signature,event_index)` (duplicate detector), raw ineligible rows, trades per side, per-field match counts, `m1_more`/`m1_fewer` (double-fold / missing-row detector).

**Context fact (19:44Z):** `SELECT name, metadata_modification_time FROM system.tables WHERE database='pulse' AND name IN (...)` -> `candles_1s_mv`, `trades_ohlc`, `candles_1s`, `candles_1m`, `mint_daily_mv`, `trades` were all re-created at **2026-09-29 18:00:27-28 UTC**; `candles_1m_mv` dates from 2026-07-25. So every candle folded before 09-29 18:00Z was produced by the *previous* `candles_1s_mv` formula, and the comparison below is "current formula vs what is stored".

| # | mint | window (UTC, 09-29) | raw rows | uniq keys | ineligible | post_price_sol=0 rows | 1m trades | 1s trades | open | high | low | close | vol_sol | vol_token | counts | missing | time |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| H1 | H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 12:00-13:00 | 20,396 | 20,396 | 0 | (not measured) | 20,396 | 20,396 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 0 | 19:40Z |
| H2 | 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 12:00-13:00 | 6,476 | 6,476 | 0 | (pumpswap rows: post=0) | 6,476 | 6,476 | 60/60 | 43/60 | 28/60 | **14/60** | 60/60 | 60/60 | 60/60 | 0 | 19:42Z |
| H2b | same mint | 20:00-21:00 (after MV change) | 2,907 | 2,907 | 464 (dust) | 0 | 2,907 | 2,907 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 0 | 19:46Z |
| H3 | Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 12:00-13:00 | 7,857 | 7,857 | 0 | 7,857 (non-pumpswap venue, reserve path) | 7,857 | 7,857 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 60/60 | 0 | 19:47Z |
| L1 | 1218fTnHYWSuERQXF55jzbneYycQ3fb39tbCn9oxgift | 00:00-01:00 | 10 | 10 | 0 | 10 (pump.fun bonding curve, ix buy/sell) | 10 | 10 | **0/3** | 1/3 | 2/3 | 3/3 | 3/3 | 3/3 | 3/3 | 0 | 19:49Z |

H2 drill-down (19:43Z; 8 of the 46 mismatching buckets): every mismatching close is a `venue='pump.fun', ix_name='pumpswap_buy'/'pumpswap_sell'` row with `post_price_sol = 0`. Stored 1m close == stored 1s close == that row's `open_price` (its `pre_price_sol`), while the current formula gives the post-trade back-calc `((real_sol+virtual_sol) +/- sol_leg) / (real_tok -/+ tok_leg)`. Ratio raw/stored = 0.9957 .. 1.0020 (i.e. the stored close lags by exactly one trade's price impact). Example: 12:02 bucket, sig tXNcLKTt1t8E9DRnCiVRsHEph6Wh5YqdUaxSn2t7Awu6ALghRxUrGKbN7mb9EXMgGiTxo44dM8e9Tc3V6YyCxBm, stored close 2.0672e-5, recomputed 2.0710e-5.

L1 drill-down: pump.fun bonding-curve rows with `pre_price_sol = post_price_sol = 0`. Stored open == post-trade price of the first trade (old formula: open = price_sol of first trade), recomputed open == pre-trade virtual-reserve back-calc (new `open_price` branch). E.g. single-trade bucket 00:20: stored open = close = 2.7960e-8; recomputed open = 2.8237e-8 (= previous bucket's close). Stored high/low likewise miss the pre-trade leg.

| L2 | 2142zE6fNVYSZLWDfYFapj4UMprChxwxyAtRmamgpump | 18:00-19:00 (after MV change) | 10 | 10 | 0 | 10 post=0, 0 pre=0 (pump.fun buy) | 10 | 10 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 0 | 19:52Z |
| L3 | 211kuMgUbqUqUuDp6SKgtgvF4VFhGq1AthYUBP7vbonk | 22:00-23:00 | 10 | 10 | 0 | 0 (bonk buy_exact_in) | 10 | 10 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 0 | 19:53Z |

**Findings.**
- No duplicates in any window (`count() == uniqExact(signature, event_index)` for all 37,666 raw rows); no phantom/late rows (candle `trades` == raw rows in every bucket; `m1_more = m1_fewer = 0`); no missing buckets either way. Volumes and buy/sell counts match everywhere (7/7 windows). => the *count/volume* path of the candle MV chain is correct.
- OHLC mismatches exist only in windows folded **before 2026-09-29 18:00Z** and only for rows where the parser left `post_price_sol = 0` (pumpswap AMM rows: H2 46/60 buckets differ on close, 17 on high, 32 on low) or `pre_price_sol = post_price_sol = 0` (pump.fun bonding-curve rows before the parser started filling `pre_price_sol`: L1 3/3 buckets differ on open). Rows written after 18:00Z carry `pre_price_sol > 0` (pump.fun) or `post_price_sol > 0` (pumpswap) and match 100 %.
- Most likely reason: **formula change**, not duplicates, phantoms or late rows. The `candles_1s_mv` re-created at 18:00:27Z added (a) the pumpswap post-trade reserve back-calc for `price_sol` and (b) the pump.fun pre-trade virtual-reserve back-calc for `open_price`; candles folded by the previous MV stored close = pre-trade price (pumpswap) and open = post-trade price (pump.fun). Magnitude per bucket 0.002-0.5 % on close (one trade's price impact), larger on single-trade buckets where old open == old close. Whether the 18:00Z change was accompanied by a rebuild of older days is checked in section 12 (`candles_1m_backfill_ledger`, `candle_day_trust`).

**Verdict: MISMATCH (OHLC only, pre-18:00Z 09-29 history, pumpswap + pump.fun bonding-curve rows); MATCH for counts, volumes, bucket coverage, and for everything folded after the MV change.**

## 3. mint_daily vs raw (day 2026-09-28, closed day)

**Sample (19:57Z).** `WITH md AS (SELECT mint, sum(trades) t FROM pulse.mint_daily WHERE day='2026-09-28' GROUP BY mint)` -> 5 high (top by trades), 5 mid (`t BETWEEN 200 AND 300 ORDER BY mint`), 5 low (`t BETWEEN 5 AND 10 ORDER BY mint`). Every sampled (mint, day) had exactly 1 physical row (fully merged).

**SQL (19:58Z, 3.1 s).**
```sql
WITH mints AS (SELECT arrayJoin([...15 mints...]) m),
raw AS (SELECT mint, min(slot) min_slot, max(slot) max_slot,
   argMin(signature, (slot*2^30 + cityHash64(signature)&(2^30-1), event_index)) first_sig, argMax(signature, (same ordinal)) last_sig,
   count() trades, countIf(side='buy') buys, countIf(side='sell') sells, sum(sol_amount_lamports) vol,
   sum(<exact mint_daily_mv fee expression: fee_lamports and creator_fee_lamports, each capped at 0.3% of vol when > 10% (55% meteora_damm_v2)>) fees,
   uniqExact(signature, event_index) uk
 FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260928 AND mint IN (SELECT m FROM mints) GROUP BY mint SETTINGS max_execution_time=60),
md AS (SELECT mint, min(min_slot), max(max_slot), argMinMerge(first_sig), argMaxMerge(last_sig), sum(trades), sum(buys), sum(sells), sum(vol_lamports), sum(fees_lamports)
 FROM pulse.mint_daily WHERE day='2026-09-28' AND mint IN (SELECT m FROM mints) GROUP BY mint)
SELECT ... field-by-field equality ... FROM raw FULL OUTER JOIN md USING (mint)
```

| group | mint | raw rows | raw uniq keys | mint_daily trades | buys/sells | vol_lamports | fees_lamports | min/max slot | first_sig | last_sig |
|---|---|---|---|---|---|---|---|---|---|---|
| high | FFzTy32bZbPA8zRLbbiWoNzW2emGv86tUxaoqhz1pump | 202,243 | **202,241** | 202,243 | ok | ok (58,603,491,031,040) | ok (591,513,863,556) | ok | ok | ok |
| high | pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 115,882 | 115,882 | 115,882 | ok | ok | ok | ok | ok | ok |
| high | 2yu92oYzBWLAdVpu8BoaLzmM1oxPsHoboay2BXmeDDZr | 97,246 | 97,246 | 97,246 | ok | ok | ok | ok | ok | ok |
| high | CbcyNo7m1amFWqEQm2m4PLv1UNvpcL3C1Ujm6AkzpKoU | 93,005 | **93,004** | 93,005 | ok | ok | ok | ok | ok | ok |
| high | BM2k8mJUbMthHoioykyUm2NjMrXvLBYhoXruwYLpump | 71,212 | **71,204** | 71,212 | ok | ok | ok | ok | ok | ok |
| mid | 22A7iN7asRsSL8zDywRjUhfXi3Z8d36bSoK7YGQUpump | 293 | 293 | 293 | ok | ok | ok | ok | ok | ok |
| mid | 12drfDASM4gxqNCHqAuBAVJnEXHzM9FjsfJHdUnmHMhP | 258 | 258 | 258 | ok | ok | ok | ok | ok | ok |
| mid | 21CrVUEQ4ZHp51RtYFptbWEC8ztc8Zm6Y7WZYGmK7nLA | 254 | 254 | 254 | ok | ok | ok | ok | ok | ok |
| mid | 217s4LZr6Q3hyDMw473ryzvBaDSYpPTmSDbJAcTh26ek | 249 | 249 | 249 | ok | ok | ok | ok | ok | ok |
| mid | 1orJE1k9JvnhFKB4EhHNQvfCZQN1H7XzWUNa4gCpump | 244 | 244 | 244 | ok | ok | ok | ok | ok | ok |
| low | 12esAFrV21G4gKoZjZbVs4kcMrs9AEvPzpMnNYDK9dtN | 10 | 10 | 10 | ok | ok | ok | ok | ok | ok |
| low | 12nsKLc9oZmC4ATJ8UCsdcdadNhSrbAgHfYmRP2Bdumb | 9 | 9 | 9 | ok | ok | ok | ok | ok | ok |
| low | 12BXC1zkgsZadaCY2mgvmNJNhD4yc4uPB8iB9oYgS3jY | 7 | 7 | 7 | ok | ok | ok | ok | ok | ok |
| low | 12LnkP6eLJVbb17JiDD9cpTaooZGyLeiieBxGZMSpump | 6 | 6 | 6 | ok | ok | ok | ok | ok | ok |
| low | 12VVvPthYjC6ZitJ39aoCWC6YAMbpyMtrZ4jarP2cRw7 | 5 | 5 | 5 | ok | ok | ok | ok | ok | ok |

**Verdict: MATCH against the physical raw table (15/15 mints, all 10 fields).** Caveat: three high-activity mints carry exact-key duplicate rows in `trades` (2 + 1 + 8 rows) and `mint_daily` counts them too (it is a faithful fold of the physical rows, so duplicates in `trades` are double-folded into trades/vol/fees). Quantified in section 6.


## 4. trader_pnl_daily vs raw (day 2026-09-28)

**MV body (read 20:05Z):** `trader_pnl_daily_mv` = `sumIf(sol_amount_lamports, side='buy'/'sell')`, `sumIf(token_amount_raw, ...)`, `countIf(side=...)`, `min/max(toDateTime(block_time))` GROUP BY mint, trader, toDate(block_time); filter `trader != '' AND block_time >= 2026-08-08`.

**Sample (20:06Z).** Top 3 pairs by `sum(buys)+sum(sells)` on 2026-09-28 plus 2 mid-activity pairs (n = 42 and 60) taken from mints already read in section 3:

**SQL (20:07Z, 3.3 s).**
```sql
WITH pairs AS (SELECT arrayJoin([(mint, trader) x5]) p),
raw AS (SELECT mint, trader, count() rows, uniqExact(signature, event_index) uk, sumIf(sol_amount_lamports, side='buy') bl, sumIf(sol_amount_lamports, side='sell') sl,
   sumIf(token_amount_raw, side='buy') bt, sumIf(token_amount_raw, side='sell') st, countIf(side='buy') b, countIf(side='sell') s, min(toDateTime(block_time)) ft, max(toDateTime(block_time)) lt
   FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260928 AND mint IN (SELECT p.1 FROM pairs) AND (mint, trader) IN (SELECT p.1, p.2 FROM pairs) GROUP BY mint, trader),
tp AS (SELECT mint, trader, count() phys_rows, sum(buy_lamports) bl, sum(sell_lamports) sl, sum(buy_tokens_raw) bt, sum(sell_tokens_raw) st, sum(buys) b, sum(sells) s, min(first_trade) ft, max(last_trade) lt
   FROM pulse.trader_pnl_daily WHERE day='2026-09-28' AND mint IN (...) AND (mint, trader) IN (...) GROUP BY mint, trader)
SELECT ..., (all 8 fields equal) all_match FROM raw FULL OUTER JOIN tp USING (mint, trader) SETTINGS max_execution_time=60
```

| mint | trader | raw rows | uniq keys | tpd phys rows | buys | sells | buy_lamports | sell_lamports | buy_tokens_raw | sell_tokens_raw | first_trade | last_trade | match |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | MfDuWeqSHEqTFVYZ7LoexgAK9dxk7cy4DFJWjWMGVWa | 30,300 | 30,300 | 3 | 12,702 | 17,598 | 76,038,046,874,346 | 98,421,366,222,342 | 1,769,382,883,544,511 | 2,301,701,893,967,762 | 00:00:00 | 23:57:49 | all 8 |
| KMNo3nJsBXfcpJTVhZcXLW7RmTwTt4GVFE7suUBo9sS | Hasda78TSaT9bjiPxDBvP4GpohFpP3TDTaJEcCYK5kyN | 15,016 | 15,016 | 3 | 7,542 | 7,474 | 6,108,864,475,780 | 6,060,698,284,564 | 16,057,094,266,936 | 15,907,029,350,397 | 00:00:09 | 23:59:59 | all 8 |
| G7vQWurMkMMm2dU3iZpXYFTHT9Biio4F4gZCrwFpKNwG | HYe4vSaEGqQKnDrxWDrk3o5H2gznv7qtij5G6NNG8WHd | 11,564 | 11,564 | 3 | 5,599 | 5,965 | 1,115,801,260,284 | 1,125,769,760,727 | 1,969,486,494,271 | 1,985,783,900,459 | 00:08:26 | 23:58:20 | all 8 |
| FFzTy32bZbPA8zRLbbiWoNzW2emGv86tUxaoqhz1pump | HfbHfvXh7fD9YnESXBv1EjYFzb8inPaCgAZ9JFcyqE3H | 60 | 60 | 2 | 38 | 22 | 183,562,464 | 169,555,140 | 45,128,294,085 | 45,128,294,085 | 02:07:07 | 20:26:33 | all 8 |
| 22A7iN7asRsSL8zDywRjUhfXi3Z8d36bSoK7YGQUpump | GmYkXKYqUE8g5XyzcWCok98sbE3YXGAA77uRwwZU8Mup | 42 | 42 | 1 | 22 | 20 | 1,920,000,000 | 2,245,175,621 | 43,243,357,143,913 | 55,179,066,253,844 | 05:25:48 | 12:45:13 | all 8 |

Every raw value in the table equals the `trader_pnl_daily` value bit-for-bit (`all_match = 1` on all 5 rows). Physical rows per (mint, trader, day) are 1-3 (unmerged AMT parts, collapsed by `sum`/`min`/`max` at read). No duplicate keys in any of the 5 trader slices (`rows == uniqExact`).

**Verdict: MATCH (5/5 pairs, 8/8 fields each).** Same caveat as section 3: the MV folds physical rows, so an exact-key duplicate in `trades` (section 6) would be double-counted; none fell in these 5 slices.

## 5. mint_price_summary ATH vs candles vs raw

**Clock note.** `SELECT now()` on the server returned `2026-09-30 14:21:02` (UTC) at the moment the sections 0-4 stamps read "20:0xZ"; the earlier "Z" stamps in this file are local time (UTC+5:30). From here on stamps are server UTC.

**MV body (14:20Z):** `mint_price_summary_mv` = `SELECT mint, max(high) ath_high, min(ts) first_ts, max(ts) last_ts FROM pulse.candles_1s GROUP BY mint`; table and MV both created 2026-08-20 21:16:13. No partition, ORDER BY mint.

**SQL A (14:20Z, 1.4 s):** for the 10 section-1 mints (5 high, 5 low), `max(ath_high)`/`min(first_ts)`/`max(last_ts)` from `mint_price_summary` vs `max(high)` from `candles_1s` (last 30 d) vs `max(high)` from `candles_1m` (all history), plus `countIf(high = 0)` in candles_1s.

| mint | summary phys rows | ath_high | candles_1s max(high) 30 d | candles_1m max(high) all | ratio | first_ts (summary / 1s / 1m) | candles_1s rows with high = 0 |
|---|---|---|---|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 4 | 1.52005e-5 | = | = | 1.000000 | 09-16 01:25:36 / same / 01:25 | 0 |
| 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 2 | 3.85446e-5 | = | = | 1.000000 | 09-29 00:57:46 / same | 2,158 |
| Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 3 | 1.96936 | = | = | 1.000000 | 09-27 17:00:19 / same | 0 |
| DJTu7vi8norVzdVAffgvb39VP7wjKeTsgaMBJrzfxvoF | 5 | 4.09957 | = | = | 1.000000 | 09-09 21:05:54 / same | 0 |
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 3 | 5.26938e-5 | = | = | 1.000000 | 08-25 21:30:48 / 09-27 08:47:55 (1s TTL) / 08-25 21:30 | 15,577 |
| 11CuqiVV3E22ieWSWRpibk7W6P3rC1hmebB5eaApump | 1 | 3.91840e-8 | = | = | 1.000000 | 09-29 04:19:27 | 0 |
| 1218fTnHYWSuERQXF55jzbneYycQ3fb39tbCn9oxgift | 1 | 3.09555e-8 | = | = | 1.000000 | 09-29 00:08:55 | 0 |
| 12utVV58y4HfCRjymXjytXSGiYskRQGZEjDEveJAF2YN | 1 | 3.71212e-8 | = | = | 1.000000 | 09-29 05:49:44 | 0 |
| 13rVhgTtEjE9zA7f33GhQTnbqJeq18uN6PN4Fbwmpump | 2 | 3.15757e-8 | = | = | 1.000000 | 09-23 02:21:51 | 0 |
| 14EhQ7TKmNo2QonoGpxaSHtBgdLh3VVgy2XDn2u7pNah | 1 | 4.19297e-8 | = | = | 1.000000 | 09-29 05:34:35 | 0 |

10/10: `ath_high` is bit-identical to `max(high)` of both candle rungs, and `first_ts`/`last_ts` equal the candle bounds (for pumpCmX the summary keeps the 08-25 first_ts that candles_1s has since TTL'd away, which is the intended behaviour of a min() fold).

**SQL B (14:24Z, raw, 1.1 s + 0.5 s):** `SELECT mint, count(), max(post_price_sol), max(pre_price_sol), countIf(post_price_sol=0) FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260929 AND mint IN (5 high) GROUP BY mint` and the same for the 5 low mints.

| mint | raw rows 09-29 | max(post_price_sol) 09-29 | post=0 rows | summary ATH | ATH >= raw max? |
|---|---|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 217,599 | 1.33790e-5 | 132,258 | 1.52005e-5 | yes (ATH set 09-16..28) |
| DJTu7vi8norVzdVAffgvb39VP7wjKeTsgaMBJrzfxvoF | 113,532 | 0.0771480 | 105,229 | 4.09957 | yes |
| Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 126,914 | 1.93430 | 39,423 | 1.96936 | yes |
| 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 158,463 | 2.55902e-5 | 142,059 | 3.85446e-5 | yes |
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 108,202 | **5.33284e-5** | 87,922 | 5.26938e-5 | **no, raw is +1.2 %** -> drilled down below |
| 5 low mints (11Cuqi.., 1218f.., 12utVV.., 13rVhg.., 14EhQ7..) | 10 each | 0 (pre = post = 0 on all 50 rows; pump.fun bonding curve, price is reserve-derived) | 10 each | 3.1e-8..4.2e-8 | n/a (raw column empty; candle high came from the reserve back-calc) |

**Drill-down (14:29Z, raw, 0.9 s):** `pulse.trades WHERE toYYYYMMDD(block_time)=20260929 AND mint='pumpCmX...' AND post_price_sol > 5.2693784e-5` with the `trades_ohlc` eligibility expression inlined -> 3 rows, all `ohlc_main = 0` (non-main pool), 0 eligible, 0 dust, 0 side-pool, 0 exec-disagree. Max row: 2026-09-29 20:51:13, venue pump.fun, ix pumpswap_buy, 0.4936 SOL, post 5.3328e-5 vs exec price 5.1509e-5, sig EBakmwVhjckzWetNoyTNzkNd87AiZfa28BirWWxRDocy98Tkiq4L6dmsAt5RBdzvmtQ5gxcUvHgoVUBAwudTbia. So the higher raw print is on a secondary pool and is excluded by design; the ATH is correct under the MV's rule. (Note: `pulse.trades_ohlc` over this 108k-row mint made the MCP proxy return "endpoint not found" 3 times; small mints through the view work; so the view is usable only for small slices via this transport.)

**Coverage (14:31Z):**
- `SELECT count(), countIf(no summary row) FROM (DISTINCT mint FROM candles_1m WHERE toYYYYMMDD(ts)=20260929) LEFT JOIN mint_price_summary` -> **86,883 mints traded on 09-29, 0 without a `mint_price_summary` row.**
- `mint_price_summary` totals: 2,379,333 physical rows / 2,074,218 mints; **295,114 mints have first_ts < 2026-08-20** (the MV's creation date), earliest first_ts 2026-08-08 16:41:27, latest last_ts 2026-09-30 14:22:53 (live). So the table was seeded from the candles_1s content that existed on 08-20 (back to 08-08) and has been MV-fed since; mints whose whole life predates 08-08 have no row (they also have no candles_1s, so not a fold defect).
- 3,318 rows have `ath_high = 0`: mints whose every 1s bucket had no OHLC-eligible trade (candles_1s stores `high = max(if(eligible, ., 0)) = 0` for such buckets; 3kmyg and pumpCmX above carry 2,158 and 15,577 such buckets). An ATH consumer must treat 0 as "unknown", not as a price.

**Verdict: MATCH.** ATH equals the candle max for 10/10 mints, is never below an eligible raw print, every mint traded on 09-29 has a summary row, and the seeded history is consistent with the candles_1s retention on the seed date. Observation (not a defect of the fold): `ath_high = 0` on 3,318 mints and `high = 0 / low = +inf` buckets in candles_1s for ineligible-only seconds.

## 6. Duplicates in `pulse.trades` (2026-09-29 and 2026-09-28)

**SQL A (14:35Z / 14:36Z, 12 s each):** `SELECT count(), uniqExact(signature, event_index), uniqExact(mint, slot, signature, event_index) FROM pulse.trades WHERE toYYYYMMDD(block_time)=D SETTINGS max_execution_time=60`

| day | rows | uniqExact(signature, event_index) | uniqExact(mint, slot, signature, event_index) | surplus (sig, ev) keys | exact-key duplicate rows |
|---|---|---|---|---|---|
| 2026-09-29 | 18,209,161 | 18,209,082 | 18,209,161 | 79 | **0** |
| 2026-09-28 | 20,165,167 | 20,165,036 | 20,165,167 | 131 | **0** |

**SQL B (14:38Z, 34 s):** `SELECT count() keys, countIf(um>1), countIf(us>1), countIf(um=1 AND us=1), sum(c)-count(), countIf(up>1) FROM (SELECT signature, event_index, count() c, uniqExact(mint) um, uniqExact(slot) us, uniqExact(_part) up ... WHERE toYYYYMMDD(block_time)=20260929 GROUP BY signature, event_index HAVING c>1)` -> keys 79, **multi-mint keys 0**, multi-slot keys 79, exact-duplicate keys 0, surplus rows 79, keys whose rows sit in different `_part` 35 (irrelevant: they cannot collapse anyway, the sorting key differs).

**SQL C (14:41Z / 14:45Z, 18 s / 45 s; `GROUP BY cityHash64(signature), event_index` to fit the proxy timeout; the string-key variant with groupArray timed out once):** the surplus keys bucketed by `toStartOfMinute(min(block_time))`:

| day | episode minute (UTC) | keys | slot range | first ingest | second copy ingested | delay |
|---|---|---|---|---|---|---|
| 09-28 | 01:51 | 22 | 451176400-451176444 | 01:51:41 | 02:14:12 | 22 min |
| 09-28 | 08:19 | 109 | 451263163-451263276 | 08:19:14 | 08:38:14 | 19 min |
| 09-29 | 01:54 | 27 | 451499565-451499609 | 01:55:01 | 03:39:12 | 1 h 44 min |
| 09-29 | 06:43 | 9 | 451564260-451564287 | 06:43:12 | 06:59:43 | 16 min |
| 09-29 | 17:58 | 17 | 451715680-451715700 | 17:58:35 | 18:06:23 | 8 min |
| 09-29 | 22:28 | 26 | 451776024-451776068 | 22:28:27 | 22:44:00 | 16 min |

**SQL D (14:43Z, 0.6 s):** examples from the 09-29 01:54 episode (`block_time` in [01:54, 01:56) GROUP BY signature, event_index HAVING count()>1 LIMIT 5) and (14:37Z, 5 s) the 11 keys inside the three section-3 mints on 09-28:

| signature (prefix) | mint | slots | venue / ix / side | block_time | ingest_time | same _part | sol_amount differs | token_amount / trader / post_price differ |
|---|---|---|---|---|---|---|---|---|
| 2SoyycPJSqEf89hb... | DNgNHHTvXk85VpqgPanEHfgFGxoFS5DQfn9AxhJCpump | 451499565, 451499590 | pump.fun / pumpswap_sell / sell | 01:54:58, 01:55:05 | 01:55:01.274, 03:38:41.809 | yes (20260929_22361253_22378708_66) | yes | no / no / no |
| 2X2cRcScmAC6ifYZ... | DNgNHHTvXk85Vpqg... | 451499565, 451499590 | pump.fun / pumpswap_sell / sell | 01:54:58, 01:55:05 | 01:55:01, 03:38:41 | yes | yes | no |
| 2XxayK65BWzZcwTr... | DNgNHHTvXk85Vpqg... | 451499565, 451499591 | pump.fun / pumpswap_sell / sell | 01:54:58, 01:55:05 | 01:55:01, 03:38:41 | yes | yes | no |
| 2jificrqFxRDzKob... | DNgNHHTvXk85Vpqg... | 451499565, 451499591 | pump.fun / pumpswap_sell / sell | 01:54:58, 01:55:05 | 01:55:01, 03:38:41 | yes | yes | no |
| 2mZeaWbT2wSuKxBX... | CM3Te9RcPQfXGxh1ZF4dFHF5pe3UdXbqpPqTWU3Ppump | 451499565, 451499574 | pump.fun / pumpswap_sell / sell | 01:54:58, 01:55:01 | 01:55:01, 03:39:12 | yes | yes | no |
| 4YGjWbXrAiDiMkzZ... (09-28) | BM2k8mJUbMthHoioykyUm2NjMrXvLBYhoXruwYLpump | 451263166, 451263170 | pump.fun / pumpswap_sell / sell | 08:19:13, 08:19:15 | 08:19:14.286, 08:38:14.718 | yes | yes | no |
| 4DX6HxgasiGw3sbq... (09-28) | BM2k8mJUbMthHoio... | 451263163, 451263167 | pump.fun / pumpswap_buy / buy | 08:19:12, 08:19:13 | 08:19:14, 08:38:14 | yes | no | no |
| (09-28: 11 keys in the 3 mints) | | every pair = one slot in {451263163, 451263166} + one slot in 451263167-451263172 | all pump.fun pumpswap | | first 08:19:14-16, second 08:38:14 | all same _part | 7 of 11 | 0 of 11; writer_epoch identical (1048608) |

**Interpretation.** There are no exact-key duplicates on either day (0 rows collapsible by `(mint, slot, signature, event_index)`), so ReplacingMergeTree-style dedup or `non_replicated_deduplication_window` would not remove anything. What exists is **fork replay**: 210 transactions over two days were first written from a slot that was later skipped/forked (all first copies sit in 1-2 slots at the head of each episode: 451263163/166, 451499565, ...), then re-written 8 min-1 h 44 min later from the confirmed slot (a heal/re-ingest pass; same writer_epoch, same part after merge). The original phantom row is never deleted, so both the fork copy and the confirmed copy count in `mint_daily`, `trader_pnl_daily`, candles (section 3 confirmed the fold matches the physical rows, i.e. the double count propagates). `sol_amount_lamports` differs between the two copies in the majority of pairs (the fork block executed at a different pool state), so the phantom also carries a wrong SOL amount, not just a wrong slot. Scale: 79 + 131 = 210 rows over 38.4 M (5.5 ppm), concentrated in 6 episodes (each 9-109 keys), i.e. one fork episode every ~8 h. This matches the "processed-fork phantom trades" ledger in memory; the phantom-detection tables are inspected in section 7.

**Verdict: MISMATCH (small).** 0 exact duplicates (MATCH on the dedup key), but 210 fork-phantom rows on 09-28/29 that are the same signature at two slots, kept in the table and folded into every downstream aggregate; magnitude 5.5 ppm of rows, 6 episodes in 48 h.

## 7. Phantoms / forks: `ingest_breaks`, `slot_shortfall*`, `trade_key_breaks`

**Schema (14:47Z):** `pulse.ingest_breaks` = ReplacingMergeTree ORDER BY (kind, slot_from, slot_to): expected, landed, detail, status, detected_at, updated_at, chain. `slot_shortfall` (slot, notes, version) and `slot_shortfall_judged` (slot, judged_version, judged_at): 1 row each. `trade_key_breaks` = MergeTree ORDER BY (day, mint, kind): slot, signature, event_index, venue, kept, other_mint, other_slot, detected_at (TTL 400 d).

**SQL A (14:48Z):** `SELECT kind, status, count(), uniqExact(kind, slot_from, slot_to), min/max(detected_at), max(updated_at), sum(expected), sum(landed) FROM pulse.ingest_breaks GROUP BY kind, status`

| kind | status | rows | keys | first detected | last detected | sum(expected) | sum(landed) |
|---|---|---|---|---|---|---|---|
| candle_fold_parity | open | 13 | 13 | 09-12 05:43 | 09-22 12:32 | 16,803 | 16,950 |
| deploy_discard | open | 1 | 1 | 09-19 22:50 | 09-19 22:50 | 0 | 0 |
| expected_lost | open | 1 | 1 | 09-29 23:15 | 09-29 23:15 | 739 | 0 |
| gap_queue | open | 579 | 579 | 09-25 13:12 | 09-30 14:21 | 0 | 0 |
| gap_queue | resolved | 14,659 | 14,659 | 09-25 13:14 | 09-30 14:29 | 0 | 6,015,352 |
| gap_queue | written_off | 358 | 358 | 09-27 16:50 | 09-29 20:27 | 0 | 0 |
| gap_queue_scan | resolved | 1 | 1 | 09-25 13:12 | | 28,406 | 0 |
| pg_pulse_parity | open | 40 | 40 | 09-09 13:02 | 09-29 23:28 | 1,284 | 557 |
| **phantom_finalized** | open | 3,763 | 3,763 | 09-10 05:04 | 09-30 05:14 | 273,077 | 213,282 |
| recount_delta | open | 960 | 960 | 09-10 05:04 | 09-30 05:14 | 18,355,891 | 12,048,056 |
| restart_gap | open | 1 | 1 | 09-25 13:12 | | 0 | 0 |
| restart_gap | resolved | 11 | 11 | 09-25 13:54 | 09-30 14:07 | 0 | 1,722 |
| slot_missing_rows | open | 211,488 | **144,364** | 09-10 20:59 | 09-30 14:27 | 13,325,059 | 13,001,931 |
| slot_missing_rows | resolved | 3,789 | 3,789 | 09-27 20:05 | 09-30 14:27 | 288,396 | 377,333 |
| slot_missing_rows | written_off | 3,313 | 3,313 | 09-27 17:05 | 09-30 14:27 | 225,899 | 220,005 |

Nothing is ever closed for `phantom_finalized`, `recount_delta`, `candle_fold_parity`, `pg_pulse_parity`, `expected_lost`: every row is `open`. `slot_missing_rows` open has 211,488 physical rows for 144,364 keys (ReplacingMergeTree, unmerged re-detections) and is still growing (last 14:27Z today); 144k open slot keys with 13.3 M expected vs 13.0 M landed rows (2.4 % short) is the largest single ledger.

**SQL B (14:49Z, `FINAL`, last 7 d, kind = 'phantom_finalized'):** 1,189 rows since 09-24 05:03, expected 67,456 vs landed 68,580 (landed > expected: the fork slot carried rows the finalized replay does not have). Latest 5 (all detected 2026-09-30 05:14:00, all `open`):

| slot_from = slot_to | expected | landed | detail |
|---|---|---|---|
| 451769740 | 83 | 116 | J7 phantom check: 34 landed signature(s) absent from the finalized replay, first=22dTiJWWSVpe... |
| 451769737 | 45 | 67 | 23 absent, first=22b4Uwvn2LLP... |
| 451769738 | 63 | 82 | 20 absent, first=2RnGRPn1gkir... |
| 451769736 | 38 | 51 | 13 absent, first=2bCwY43C8Rti... |
| 451769739 | 79 | 101 | 23 absent, first=2MmrAdj8w2eP... |

**SQL C (14:50Z, raw, 0.5 s):** `SELECT slot, count(), uniqExact(signature), countIf(signature IN (3 named "first" sigs)), ... FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260929 AND slot IN (451769740, 451769737, 451769738) GROUP BY slot`

| slot | rows now | signatures now | ledger "landed" | named phantom sig still present | block_time | ingest_time (single) |
|---|---|---|---|---|---|---|
| 451769737 | 72 | 67 | 67 | yes | 09-29 22:00:10 | 22:00:11.349 |
| 451769738 | 87 | 82 | 82 | yes | 09-29 22:00:10 | 22:00:11.349 |
| 451769740 | 123 | 116 | 116 | yes | 09-29 22:00:10 | 22:00:16.330 |

The trades table still holds exactly the "landed" signature set, including every named phantom signature: **detection does not remove phantoms** (7 h after detection, 16.5 h after the block).

**SQL D (14:51Z):** `slot_shortfall` = 1 row (slot 448351043, notes 1, 09-19 08:19); `slot_shortfall_judged` = 1 row (same slot, judged 09-19 08:27). Both effectively unused since 09-19.

**SQL E (14:52Z / 14:53Z):** `trade_key_breaks` GROUP BY kind, then by day:

| kind | rows all (= last 7 d) | kept = 1 | days | keys (sig, ev) | mints | pattern |
|---|---|---|---|---|---|---|
| key_collision | 29,972 | 14,986 | 09-26..09-30 | 14,986 | 2,059 | same slot, `mint != other_mint` in 29,958 rows (14 same-mint/different-venue) |
| fork_reinclusion | 3,428 | 1,714 | 09-26..09-30 | 1,240 | 530 | same mint, `slot != other_slot` |

| day | fork_reinclusion keys (rows) | detect minutes | slot range | key_collision keys (rows) |
|---|---|---|---|---|
| 09-26 | 212 (424) | 3 | 450716969-450767530 | 3,731 (7,462) |
| 09-27 | 203 (406) | 3 | 451030872-451126524 | 5,760 (11,520) |
| 09-28 | 226 (890) | 5 | 451176400-451263276 | 1,108 (2,216) |
| 09-29 | 545 (1,600) | 11 | 451499565-451776068 | 1,775 (3,550) |
| 09-30 (to 14:29) | 54 (108) | 1 | 451977223-451977296 | 2,612 (5,224) |

The fork_reinclusion slot ranges for 09-28 and 09-29 are exactly the check-6 episode ranges (451176400.., 451263163.., 451499565.., 451776068), so the detector sees the same events. It logged 545 keys on 09-29 while 79 duplicated keys survive physically; the difference is either later collapse or keys where the second copy was really dropped; not resolvable from CH alone.

**SQL F (14:55Z):** the 5 check-6 example signatures in `trade_key_breaks` (09-29, fork_reinclusion): each appears **4 times** (two detection passes at 01:56:06 and 02:09:13/02:10:14), and in every pass the row at **slot 451499565 (the fork slot, first seen) is `kept = 1`** and the row at the confirmed slot (451499590/591/574) is `kept = 0`. The physical table (check 6) nevertheless holds both, the confirmed-slot copy with `ingest_time` 03:38:41-03:39:12, i.e. written ~1.5 h after the detector twice rejected it. Net effect for these keys: the fork copy (wrong slot, wrong `sol_amount_lamports` in most pairs) is the one the writer chose to keep, and the confirmed copy was added anyway by a later pass.

**SQL G (14:57Z / 14:58Z):** `key_collision` sample (09-29, slots 4516xxxxx): sig 3SWjHdNU... and 29DVY8Mf..., mint APmLv2VarkC5yEjjutYkeK3byr9L2KwCgrVMWHWsgaG7, event_index 14000, `raydium_cpmm` row kept = 1, `meteora_damm_v1` row kept = 0. In `pulse.trades` (day + mint + signature): **only the raydium_cpmm rows exist** (cpmm_buy, pool BY668k2z..., 5,036,434 / 237,234,216 lamports). So a `key_collision` drop is a real row loss: the second leg of a multi-pool route (usually a different mint, 29,958 / 29,972 rows) never reaches the table because it shares `(signature, event_index)` with the first leg. Rate 1,108-5,760 keys/day over the last 5 days (avg ~3,000/day = ~150 ppm of ~20 M rows/day).

**Verdict: MISMATCH.** (a) Fork phantoms are detected (phantom_finalized 3,763 slots open, ~1,189 in 7 d) but never removed, and the in-writer fork_reinclusion arbitration keeps the fork copy while a later pass still writes the confirmed one (check 6: 210 double rows in 2 days). (b) `key_collision` drops ~3,000 trade rows/day whose `(signature, event_index)` coincides with another mint's leg in the same tx; verified missing in `trades`. (c) 144,364 `slot_missing_rows` keys open, 2.4 % rows short in those slots. (d) No ledger row of the phantom/recount/parity kinds has ever been resolved.

## 8. Missing slots on 2026-09-29

**SQL A (15:00Z, 0.7 s; the "slot" column alone is cheap to scan):** `SELECT uniqExact(slot), min(slot), max(slot), count() FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260929 SETTINGS max_execution_time=120` -> **322,417 distinct slots**, 451473824..451796515 (span 322,692), 18,209,161 rows. So 275 slots inside the span have no trades row.

**SQL B (15:01Z, 0.7 s; `lagInFrame` window, `neighbor` is deprecated on 24.8):** gap distribution over the sorted distinct slots: 147 gaps > 1 (275 slots missing in total), 29 gaps > 4, 0 gaps > 10, **largest contiguous gap = 8 slots (451740944..451740951)**, p50/p99/p99.9 gap = 1/1/1. Solana skips roughly 2-5 % of leader slots, so 275 / 322,692 (0.085 %) empty slots is far below the natural skip rate; the table is not missing any block-sized range on this day.

**Schema (14:51Z):** `pulse.slot_expected` = ReplacingMergeTree(flushed_at) ORDER BY (slot, writer_epoch), PARTITION BY toYYYYMMDD(flushed_at), TTL 90 d: expected_txs, expected_rows, committed_rows, chain, flushed_at.

**SQL C (15:02Z, 0.8 s):** `slot_expected FINAL WHERE toYYYYMMDD(flushed_at)=20260929` (grouped per slot, max over epochs) LEFT JOIN the distinct trades slots of the day (all of them, not a 200-sample, since the slot scan is cheap):

| metric | value |
|---|---|
| expected slots flushed on 09-29 | 322,132 (451473752..451796425; 322,060 inside the day's trades slot range) |
| expected slots with a trades row | 322,037 |
| expected slots in range with **no** trades row | 23, all with `expected_rows = 0` (legitimately empty) |
| expected slots with expected_rows > 0 and no trades row | **0** |
| sum(expected_rows) / sum(committed_rows) | 18,178,123 / 18,176,199 (99.989 %) |
| slots with committed < expected | 1,433 (rows short 2,483 = 0.014 %) |
| slots seen from > 1 writer_epoch | 0 |

Distinct trades slots (322,417) exceed expected slots (322,132) by 285: rows that landed in slots the expectation ledger never flushed (restart windows / gap-queue backfills, cf. `gap_queue resolved` 14,659 rows in section 7). `sum(committed_rows)` 18,176,199 vs table rows 18,209,161: the table holds 32,962 more rows than the writer committed under expectation, i.e. rows added by heal/backfill/fork re-ingest paths outside the expectation accounting (0.18 %).

**Verdict: MATCH (slot coverage).** No expected slot with rows is absent, largest gap 8 slots, 0.014 % rows short by the writer's own ledger. The residual 2,483 short rows in 1,433 slots and the 32,962 out-of-ledger rows are the reconciliation surface, not missing blocks.

## 9. Late data on 2026-09-29 (`ingest_time - block_time`)

**SQL A (15:04Z, 1.1 s):** `SELECT count(), quantiles(0.5,0.9,0.99,0.999)(dateDiff('millisecond', block_time, ingest_time)/1000), max(...), min(...), countIf(ingest_time < block_time), countIf(toDate(ingest_time) > toDate(block_time)+1), countIf(toDate(ingest_time) > toDate(block_time)), countIf(lag > 60 s / 600 s / 3600 s), uniqExact(writer_epoch) FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260929 SETTINGS max_execution_time=60`

| metric | value |
|---|---|
| rows | 18,209,161 |
| lag p50 / p90 / p99 / p99.9 | 3.10 s / 5.45 s / 6.37 s / 11.23 s |
| lag min / max | 0.242 s / **46,274.6 s (12 h 51 min)** |
| negative lag (ingest before block) | 0 |
| ingested on the next calendar day | 2,596 |
| ingested >= 2 days after block | **0** |
| lag > 60 s / > 10 min / > 1 h | 13,681 (0.075 %) / 13,101 / 11,255 (0.062 %) |
| writer epochs on the day | 5 |

**SQL B (15:05Z, 1.6 s):** same by `writer_epoch`:

| writer_epoch | rows | block_time range | ingest_time range | p50 lag | max lag | rows > 60 s late | rows > 1 h late | hours of block_time with > 1 h late rows |
|---|---|---|---|---|---|---|---|---|
| 1048608 | 12,507,967 | 00:00:00 .. 18:00:00 | 00:00:00 .. 18:00:05 | 3.05 s | 46,274.6 s | 10,025 | 8,772 | 6 |
| 1048609 | 2,585,265 | 17:50:26 .. 20:44:22 | 18:00:34 .. 20:44:24 | 2.99 s | 3,362.9 s | 871 | 0 | 0 |
| 1048610 | 1,938,545 | 20:10:12 .. 22:42:40 | 20:44:30 .. 22:42:42 | 3.31 s | 4,278.5 s | 239 | 5 | 1 |
| 1048611 | 556,436 | 22:28:24 .. 23:15:23 | 22:42:48 .. 23:15:25 | 3.19 s | 936.8 s | 43 | 0 | 0 |
| 1048612 | 620,948 | 22:00:23 .. 23:59:59 | 23:15:30 .. 09-30 05:27:59 | 3.53 s | 26,047.2 s | 2,503 | 2,478 | 2 |

Reading: four writer restarts on 09-29 (18:00, 20:44, 22:42, 23:15; the 18:00 one coincides with the MV re-creation in section 2). Each new epoch starts by re-reading the previous ~10-35 min (min block_time precedes min ingest_time by 10-44 min), which is the 60 s-1 h "late" mass (871 + 239 + 43 rows). The > 1 h tail (11,255 rows, 0.062 %) is concentrated in 2 places: epoch 1048608 wrote 8,772 rows 1-12.9 h late within 6 distinct block hours (the fork/heal re-ingests of section 6 are inside this set: 01:54 -> 03:39 etc.), and epoch 1048612 wrote 2,478 rows for block hours 22:00-23:59 between 23:15 and 05:28 next day (a gap_queue/backfill drain; matches `gap_queue resolved` activity in section 7). No row is ever 2+ days late, so daily-partitioned consumers that close a day at D+1 would see everything; consumers that read within ~15 min of the block (candles, live PnL) miss the 0.062 % tail until the heal lands, and when the heal is a fork re-inclusion it adds rather than replaces (section 6).

**Verdict: MATCH (freshness), with a documented tail.** p99.9 lag 11 s; 0.075 % of rows arrive > 60 s late, 0.062 % > 1 h, max 12.9 h, none >= 2 days.

## 10. Decimals, prices, quotes, `trades_unpriced` (2026-09-29)

**SQL A (15:07Z, 1.3 s):** one-pass counters over `pulse.trades WHERE toYYYYMMDD(block_time)=20260929`:

| metric | rows | share |
|---|---|---|
| total | 18,209,161 | |
| `token_decimals_known = 0` | 554,273 | 3.04 % |
| `token_decimals = 0` | 13,796 | 0.076 % (the MV's 6/9 fallback applies to these) |
| `token_decimals = 6` / `= 9` / other | 17,231,993 / 560,108 / 403,264 | 94.6 % / 3.1 % / 2.2 % |
| `post_price_sol <= 0` | 13,693,640 | **75.2 %** (parser leaves post price empty; candles fall back to the reserve back-calc, section 2) |
| `pre_price_sol <= 0` | 13,387,753 | 73.5 % |
| both pre and post > 0 | 4,479,923 | 24.6 % |
| `post_price_sol` non-finite | 0 | |
| pre > 0 AND post > 0 AND post/pre > 1000 or < 0.001 | **636** | 3.5 ppm (14 ppm of both-priced rows) |
| `sol_amount_lamports = 0` / `token_amount_raw = 0` | 0 / 2 | |
| `sol_usd > 0` / `quote_usd > 0` | 970,435 / 970,435 | 5.33 % |

**SQL B (15:08Z, 1.0 s):** `GROUP BY quote_mint`: the SOL quote is stored as `quote_mint = ''` (17,238,726 rows, 94.67 %, 26 venues) and on those rows `sol_usd` and `quote_usd` are **always 0**. Every non-SOL-quoted row (970,435 = 5.33 %, top quotes Xsc9qvGR.. 127,709, DJTu7vi8.. 85,558, DEW9dSN6.. 77,545, oPAiAikW.. 68,968, Xs3oZwbH.. 68,875, pumpCmXq.. 54,405, NFLX7qV5.. 49,637 ...) has `sol_usd > 0` and `quote_usd > 0` (100 %). So "non-SOL quote share" = 5.33 %, "USD filled among them" = 100 %; the USD columns are a non-SOL-quote feature, not a general price stamp. `token_decimals_known = 0` is concentrated in non-SOL quotes (e.g. 71,722 / 127,709 for Xsc9.., 67,293 / 85,558 for DJTu..) vs 60,938 / 17.2 M (0.35 %) for SOL-quoted rows.

**SQL C (15:10Z, 4.3 s):** `pulse.trades_unpriced WHERE block_time >= now() - 7 d GROUP BY reason, venue` (top rows; 40 groups returned):

| reason | venue | rows (7 d) | keys |
|---|---|---|---|
| dust | meteora_damm_v2 | 5,328,362 | 5,312,656 |
| dust | pump.fun | 4,250,046 | 4,242,153 |
| exotic_quote | stonkfun | 437,756 | 437,729 |
| exotic_quote | pumpswap | 130,648 | 130,647 |
| dust | stonkfun | 101,340 | 101,340 |
| dust | meteora_dbc | 100,301 | 100,148 |
| exotic_quote | pump.fun | 99,160 | 99,154 |
| exotic_quote | meteora_damm_v2 / raydium_cpmm / orca / meteora_dbc / raydium_clmm | 27,744 / 22,481 / 16,116 / 12,980 / 6,071 | |
| implausible_quote | pumpswap / stonkfun / raydium_launchpad / orca / raydium_clmm / bonk | 149 / 132 / 26 / 19 / 3 / 2 | |
| (everything else) | | < 8,000 each | |

Total ~10.6 M unpriced rows in 7 d (~1.5 M/day, i.e. about 8 % of the priced-table volume), 90 % of them `dust` on meteora_damm_v2 and pump.fun. Several `exotic_quote` venues (meteora_damm_v2, raydium_cpmm, orca, meteora_damm_v1, meteora_dlmm, raydium_amm) start exactly at 2026-09-27 16:50, i.e. a classifier change on that date began diverting those venues' non-SOL-quoted trades out of `trades`. Rows > keys in the dust groups (5,328,362 vs 5,312,656: 15,706 duplicated keys on meteora_damm_v2, 7,893 on pump.fun) show that `trades_unpriced` has no dedup at all.

**SQL D (15:12Z, 4.6 s):** overlap on 09-29, `(cityHash64(signature), event_index) IN (SELECT ... FROM pulse.trades WHERE toYYYYMMDD(block_time)=20260929)`:

| reason | unpriced rows 09-29 | keys | also in `trades` |
|---|---|---|---|
| dust | 1,103,315 | 1,103,259 | 1 |
| exotic_quote | 42,540 | 42,537 | 119 |
| implausible_quote | 23 | 23 | 0 |

120 / 1,145,878 (0.01 %) keys exist in both tables (the routing is otherwise exclusive); 56 + 3 keys are internally duplicated inside `trades_unpriced` on the day.

**Verdict: MATCH on structural integrity (no non-finite prices, no zero SOL amounts, exclusive routing 99.99 %), with three data-quality observations:** (1) 75 % of rows carry no parser price and depend on the reserve back-calc; (2) 636 rows/day have a > 1000x pre/post swing that no filter in the candle MV rejects unless `exec_disagree`/dust catch them; (3) 3.0 % of rows have unknown decimals (0.35 % of SOL-quoted rows), and the 6/9 venue fallback silently sizes `vol_token` for the 13,796 rows with `token_decimals = 0`.

## 11. `holder_state` vs `holder_book_meta` vs `holder_snapshots`

**Schemas (15:16Z):** `holder_state` ReplacingMergeTree(ver) ORDER BY (mint, owner), 162,228,593 rows (system.tables); `holder_book_meta` ReplacingMergeTree(ver) ORDER BY mint: complete, boot_epoch, holders_est, as_of, last_walk_slot, armed_slot, supply_raw, supply_resolved (2,112,370 rows); `holder_snapshots` ReplacingMergeTree(ts) ORDER BY (mint, ts): holders, top10_pct, dev_pct, top_owners[], top_balances[], source, venue (1,586,710 rows).

**SQL A (15:14Z, 27 s; `uniqExact(mint, owner)` over the full table exceeded a server limit, `uniq` HLL used instead, +/-1 %):** `holder_state`: **162,223,789 rows, ~133.8 M distinct (mint, owner), ~1.01 M mints**, 58,086,715 rows with `balance_raw = 0` (35.8 %), 356 boot epochs, 2 sources, ingest 09-10 18:49 .. 09-30 14:35 (live). Unmerged surplus ~28.5 M rows (17.5 %).

**SQL B (15:20Z, 3.7 s; `GROUP BY mint` without FINAL, so counts are upper bounds incl. unmerged versions):** 1,011,502 mints; rows per mint p50/p90/p99/p99.9 = 7 / 223 / 2,199 / 8,971; non-zero rows per mint = 3 / 80 / 1,950 / 7,285; **67 mints > 100k rows (65 > 100k non-zero rows)**, 887 mints > 10k rows; largest = EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v (USDC) with 6,932,815 rows; total non-zero rows 104,140,219; only 3 mints have no non-zero row.

**SQL C (15:18Z, 0.7 s):** `holder_book_meta FINAL`: 2,058,603 mints, **complete = 1 on only 8,498**, `holders_est` p50/p90/p99/p99.9 = 0 / 0 / 0 / 150, max 39,529, **2,049,377 mints (99.55 %) have holders_est = 0**, 0 mints > 100k, 12 > 10k, sum(holders_est) 1,472,032 (vs ~104 M non-zero holder_state rows), `as_of` max 14:36Z (67,510 mints touched in 24 h), supply_resolved on 728,471.

**SQL D (15:19Z, 0.9 s, bounded by mint on all three tables, `FINAL` on holder_state):**

| mint | holder_state raw rows | FINAL rows | FINAL owners with balance > 0 | FINAL zero-balance rows | boot epochs | last ingest | meta holders_est | meta complete | meta as_of | snapshot holders | snapshot ts / source |
|---|---|---|---|---|---|---|---|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 23,566 | 10,437 | **6,260** | 4,177 | 15 | 09-30 14:06 | **3,887** | 0 | 09-30 13:57 | **185** | 09-28 23:41 / gpa |
| 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 30,557 | 30,557 | **10,368** | 20,189 | 22 | 09-29 22:19 | **0** | 0 | 09-29 22:19 | **5,192** | 09-29 04:00 / recompute |
| Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 94,450 | 71,338 | **29,870** | 41,468 | 1 | 09-27 17:10 | **0** | 0 | 09-27 17:10 | none | |
| DJTu7vi8norVzdVAffgvb39VP7wjKeTsgaMBJrzfxvoF | 54,332 | 25,361 | **20,912** | 4,449 | 49 | 09-25 22:25 | **0** | 0 | 09-25 22:24 | **17,081** | 09-26 04:00 / recompute |
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 488,893 | 296,736 | **126,703** | 170,033 | 1 | 09-30 14:37 | **0** | 0 | 09-30 14:06 | none | |

Observations: (a) for the top-traded mints of the day, `holder_book_meta.holders_est` is 0 on 4 of 5 and 38 % low on the fifth, `complete = 0` on all 5; `holder_snapshots` is stale (1-2 days) and off by 2-34x versus the live state (185 vs 6,260 for H8WTvo). The three holder sources are not reconcilable with each other and no consumer can tell which one is right from the data alone. (b) `holder_state` for Xsc9qvGR and DJTu7vi8 stopped updating on 09-27 17:10 / 09-25 22:25 although both traded 127k / 114k times on 09-29 (section 1): the holder walker is not keeping those books current (stale by 2-5 days). (c) 41-57 % of FINAL rows are zero-balance tombstones (Xsc9 41,468 / 71,338; pumpCmX 170,033 / 296,736) that are never purged.

**Verdict: MISMATCH.** `holder_book_meta.holders_est` is 0 for 99.55 % of mints and wrong on the rest of the sample; `holder_snapshots` is stale and 2-34x off; `holder_state` itself is live for some mints and 2-5 days stale for others that trade heavily. No two of the three sources agree on any sampled mint.

## 12. Candle gaps and the candle/mint_daily ledgers

**SQL A (15:22Z, 0.8 s):** for the 5 top mints of 09-29, 1-minute buckets with raw trades (`toStartOfMinute(block_time)`, bounded by day + mint) FULL OUTER JOIN `candles_1m` (-Merge `sum(trades)`):

| mint | buckets | raw buckets missing in 1m | 1m buckets missing in raw | count mismatches | raw rows = 1m trades |
|---|---|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 1,395 | 0 | 0 | 0 | 217,599 |
| 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 1,383 | 0 | 0 | 0 | 158,463 |
| Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 1,276 | 0 | 0 | 0 | 126,914 |
| DJTu7vi8norVzdVAffgvb39VP7wjKeTsgaMBJrzfxvoF | 1,174 | 0 | 0 | 0 | 113,532 |
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 1,439 | 0 | 0 | 0 | 108,202 |

6,667 buckets, 0 missing in either direction, 0 count differences. **Candle bucket coverage: MATCH.**

**Ledger schemas (15:23Z):** `candle_repair_queue` RMT(ver) ORDER BY (day, mint): reason, state, attempts, detail. `candle_day_trust` RMT(version) ORDER BY (rung, day): trusted, formula_version, source, detail, source_watermark (336 rows). `candles_1m_backfill_ledger` RMT(done_at) ORDER BY day: state, rows, seed_version, source_watermark (354). `mint_daily_backfill_ledger` (day, done_at) (448). `mint_daily_confirmed` (day, physical_rows, deduped_rows, confirmed_at) (61). `candle_unsafe_days` / `candle_unsafe_mints`: **0 rows each** (empty). `candle_repair_owner` (lane, owner, at).

**SQL B (15:24Z) `candle_repair_queue FINAL GROUP BY state, reason`:**

| state | reason | (day, mint) items | days | oldest day | newest day | attempts | detail |
|---|---|---|---|---|---|---|---|
| queued | phantom_finalized | **9,689** | 17 | 2026-09-09 | 2026-09-29 | max 3, avg 0.01 | |
| queued | formula_0127 | 2,100 | 7 | 09-22 | 09-28 | 0 | rebuild both rungs under candle formula 127 (migration 0127, one pool per price line) |
| queued | formula_0122 | 1,086 | 7 | 09-22 | 09-28 | 0 | rebuild both rungs under candle formula 122 (migration 0122) |
| queued | fork_reinclusion | 203 | 3 | 09-27 | 09-30 | 0 | |
| failed | phantom_finalized | 1,301 | 5 | 09-22 | 09-27 | 5 | no verification agreed within the rebuild's runs (an insert overlapped every window) |
| failed | fork_reinclusion | 178 | 3 | 09-26 | 09-28 | 5 | same |
| done | phantom_finalized | 85 | 1 | 09-27 | 09-27 | | rebuilt and verified: trades=3 buys=2 sells=1 |

13,078 (day, mint) repairs queued (99 % never attempted, oldest 3 weeks old), 1,479 failed after 5 attempts because a live insert overlapped every verification window, 85 done. The queue is effectively not draining: the section-2 OHLC mismatches for pre-18:00Z-09-29 candles are exactly what `formula_0122`/`formula_0127` rebuilds would fix, and they sit at attempts = 0.

**SQL C (15:25Z) `candle_day_trust FINAL`:** 334 days, **all `trusted = 1`, source = verifier**; formula 101 for 2025-09-27..10-03 (7 days), formula 127 for 2025-10-04..**2026-08-26** (327 days). Days in the last 40: **6** (08-21..08-26). **No trust row exists for any day after 2026-08-26** (35 days, 08-27..09-30), so the "trusted candle day" gate has nothing to say about September.

**SQL D (15:27Z) backfill ledgers:**
- `candles_1m_backfill_ledger FINAL`: done 340 days (2025-09-21 .. **2026-08-26**, 44,584,379 rows written), `started` (never finished) 11 days 2025-09-10..09-20; seed_version 3 on 331 days (2025-09-30..2026-08-26, last touched 2026-09-30 14:39:40), seed_version 1 on 4 days, 0 on 16 days. Same 08-26 horizon as the trust table: September candles were never backfilled/seeded under the current formula, they are MV-fed only (consistent with section 2: formula-change drift is unrepaired).
- `mint_daily_backfill_ledger FINAL`: 448 days, 2024-08-20 .. **2026-08-13**, last done_at 2026-08-26 18:41. Nothing after 08-13.
- `mint_daily_confirmed FINAL`: 61 days 2026-07-31..09-29 (last confirmed 09-30 00:00:34). Last 5 days: 09-29 phys = dedup = 18,206,681; 09-28 20,165,164 = 20,165,164; 09-27 17,878,435; 09-26 17,836,378; 09-25 15,178,666. The confirm on 09-29 (00:00:34) counted 18,206,681 rows; the table now holds 18,209,161 (+2,480 = the epoch-1048612 rows ingested until 05:28, section 9), and its "dedup" key evidently includes slot since the 79 fork pairs of section 6 are not counted as duplicates.
- **31 of 61 confirmed days have physical != deduped; total surplus 91,477,639 rows (7.7 % of 1.195 G).** Concentrated in 12 days: 2026-07-31 8.8 %, **08-01..08-10 between 22.9 % and 39.4 % duplicate rows per day** (e.g. 08-08: 29,138,190 physical vs 17,665,298 deduped, 39.4 %), 08-11 10.7 %; from 08-13 on the surplus is 1-16,533 rows/day (<= 0.1 %). All the big-surplus rows were confirmed on 2026-09-19 14:58-16:01 and have not been re-confirmed since (only 08-12 was re-run, 09-29 18:00, surplus 1). Whether those partitions were deduplicated after 09-19 cannot be verified within this audit's read budget (cold disk; raw reads restricted to D >= 09-25); `mint_daily` for 08-07..08-11 was MV-fed from those rows and its backfill ledger stops at 08-13 (done 08-26, i.e. *before* the 09-19 count, so the backfill did not remove them either).
- `candle_repair_owner`: lane `candle_repair`, owner 7a40c06e-6cc1-4662-bda9-a43604183bb2, heartbeat 2026-09-30 14:06:58 (alive).

**Verdict: MATCH for candle bucket coverage; MISMATCH for the ledgers.** (1) 13,078 candle repairs queued/unattempted and 1,479 failed, so the section-2 formula drift and the phantom-tainted (day, mint) pairs since 09-09 are unrepaired; (2) `candle_day_trust` and `candles_1m_backfill_ledger` both end at 2026-08-26, no day since is trusted or seeded; (3) `mint_daily_confirmed` records 22.9-39.4 % exact-duplicate rows in `trades` for 2026-08-01..08-10 (91.5 M rows) as of 09-19, with no later re-confirmation and no mint_daily rebuild after 08-13.

## 13. Transfers vs trades; `wallet_transfers`

**Schema (15:31Z):** `pulse.transfers` ReplacingMergeTree(block_time) ORDER BY (mint, slot, signature, event_index), PARTITION BY toYYYYMMDD(block_time), TTL 30 d to cold, 388,419,369 rows: from_owner, to_owner, amount_raw, kind, venue, source, ingest_time. `pulse.wallet_transfers` ReplacingMergeTree ORDER BY (owner, slot, signature, event_index): direction, counterparty, mint, kind, amount_raw, decimals; 9,413 rows total.

**SQL A (15:29Z) `system.parts` active, table transfers, last 45 partitions:**

| partition | rows | disk | | partition | rows | disk |
|---|---|---|---|---|---|---|
| 20260930 (to 14:41Z) | 4,005,504 | default | | 20260909 | 774,627 | default |
| 20260929 | 4,713,847 | default | | 20260908 | 9,864 | default |
| 20260928 | 4,279,274 | default | | **20260907** | **no partition** | |
| 20260927 | 1,557,114 | default | | 20260906 | 14,736 | default |
| 20260926 | 62,452 | default | | 20260905 | 3,221 | default |
| 20260925 | 117,862 | default | | 20260904 | 28,007 | default |
| 20260924 | 107 | default | | 20260903 | 9,808 | default |
| 20260923 | 4,941 | default | | 20260902 | 171,879 | default |
| 20260922 | 24,958 | default | | 20260901 | 24,786 | default |
| 20260921 | 80,016 | default | | 20260831 | 20,895 | default |
| 20260920 | 7 | default | | 20260830 | 24,089 | blob |
| 20260919 | 108,539 | default | | 20260829 | 7,398 | blob |
| 20260918 | 3 | default | | 20260828 | 4,446,198 | blob |
| 20260917 | 43,522 | default | | 20260827 | 6,726,210 | blob |
| 20260916 | 20,961 | default | | 20260826 | 431,878 | blob |
| 20260915 | 83,365 | default | | 20260825 | 13,040,356 | blob (321 parts) |
| 20260914 | 18,047 | default | | 20260824 | 14,737,904 | blob |
| 20260913 | 40,416 | default | | 20260823 | 14,624,273 | blob |
| 20260912 | 98,195 | default | | 20260822 | 16,260,440 | blob |
| 20260911 | 8,766 | default | | 20260821 | 17,345,563 | blob |
| 20260910 | 20,632 | default | | 20260820..0816 | 16.2 M / 16.7 M / 15.7 M / 14.4 M / 13.2 M | blob |

Reading: 13-17 M transfer rows/day through 2026-08-25, then **08-26 .. 09-26 near-dead (3 .. 774 k rows/day, median ~25 k, no partition at all for 09-07)**, partial recovery 09-27 (1.56 M) and 09-28..30 at 4.0-4.7 M/day, i.e. ~30 % of the August rate. Older partitions are still being touched (modification_time 09-26..09-30 on 08-18..08-25 parts): a backfill/heal writer is inserting into cold partitions (08-25 has 321 active parts, 08-27 291), which is also the "old mints retry storm" pattern from the storage review.

**SQL B (15:33Z, 1.5 s):** 3 mints on 09-29, distinct `signature` from `trades` (day + mint) FULL OUTER JOIN distinct `signature` from `transfers` (day + mint):

| mint | trade sigs | transfer sigs | in both | trade without transfer | transfer without trade | transfer rows | kinds | sources |
|---|---|---|---|---|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 217,598 | 9,206 | **0** | 217,598 | 9,206 | 81,419 | transfer, burn | stream_t, stream_a |
| 3kmygWKZBkCYrgZHKfiuB9UFKTcDLTFFsKo3BWpmpump | 153,894 | 506 | **0** | 153,894 | 506 | 517 | transfer, burn | stream_t, stream_a |
| pumpCmXqMfrsAkQ5r49WcJnRayYRqmXz6ae8H7H9Dfn | 107,363 | 54,564 | **0** | 107,363 | 54,564 | 59,386 | transfer, burn | stream_t, stream_a |

The intersection is exactly 0 for all three mints: `transfers` holds only non-swap movements (`kind` in transfer/burn) and never the token legs of a trade, so it cannot be used to cross-check trade amounts; the two tables are disjoint by construction. (Whether that is the intended contract is a design question; from the data it is consistent.)

**SQL C (15:35Z) `wallet_transfers` by day (last 30):** 21-356 rows/day, 8-31 owners/day, kinds sol/spl, ingest continuous every day through 2026-09-30 14:29:46 (84 rows today). Not dead, but it tracks only a handful of wallets (~10-20/day), i.e. it is a per-user feed, not a market table.

**Verdict: MISMATCH (transfers volume).** `transfers` ingestion collapsed from ~15 M rows/day to ~25 k rows/day for 08-26..09-26 (one month, 09-07 entirely absent) and runs at ~30 % of the old rate since 09-28; any holder/flow feature built on transfers for September is computed on <1 % of the data. Trades-vs-transfers signature overlap is 0 by construction (not a defect in itself). `wallet_transfers` is alive (last ingest 14:29Z today) but tiny.

## 14. `token_card` / `coverage` / `holder_book_meta` freshness for mints traded in the last hour

**Schemas (15:37Z):** `token_card` ReplacingMergeTree(ver) ORDER BY (chain, mint), 2,535,641 rows, `updated_at` MATERIALIZED now(); `coverage` ReplacingMergeTree(updated_at) ORDER BY mint, 2,475,848 rows: birth_slot, have_from, have_to, reached_birth; `holder_book_meta` as in section 11.

**SQL (15:38Z, 0.7 s; server now = 14:42Z):** top-10 mints by `sum(trades)` in `candles_1m WHERE ts >= now() - 1 h` (all on partition 20260930), LEFT JOIN each table `FINAL` bounded by mint:

| mint | trades 1 h | last candle | card | card updated | card age | decimals/supply known | name / image | coverage updated | cov age | reached_birth | holder_book as_of | hb age | holders_est / complete |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| HjVBF3YdmUcLe5cnVv7z5NpMv6unyUfgsH8NAq4Gpump | 16,063 | 14:19 | yes | 14:04:37 | 38 min | 1/1 | yes/yes | 14:09:36 | 33 min | 1 | 14:41:58 | 1 min | 9 / 1 |
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 14,394 | 14:42 | yes | 09-29 20:44:32 | **18 h** | 1/1 | yes/yes | 06:40:31 | 8 h | 1 | 13:57:47 | 45 min | 3,887 / 0 |
| 9twiuSdTVkwtAC9XQDG57dFRhF4iqPih461HJfMZKci9 | 12,462 | 14:42 | yes | 14:25:05 | 17 min | 1/1 | yes/yes | 14:07:03 | 35 min | 1 | 14:41:58 | 1 min | 3,606 / 1 |
| FUuVj3FGmXSyDcJ8Ck3xJLXSgrkdUqfkYfnhfkAfLtWp | 10,901 | 14:42 | yes | 14:19:07 | 23 min | 1/1 | yes/yes | 14:09:38 | 33 min | 1 | 14:41:58 | 1 min | 2,087 / 1 |
| Xsc9qvGR1efVDFGLrVsmkzv3qi45LTBjeUKSPmx9qEh | 10,139 | 14:42 | yes | 14:07:02 | 35 min | 1/1 | yes/**no** | **09-27 18:19:55** | **68 h** | 1 | **09-27 17:10:04** | **70 h** | 0 / 0 |
| BBq4XbkDt2gX2ifZ73m3QtcKhE6TcinZNVV5YX52WNq1 | 9,659 | 14:10 | yes | 13:50:53 | 52 min | 1/1 | yes/yes | 14:07:03 | 35 min | 1 | 14:41:58 | 1 min | 1,122 / 1 |
| Cb2pMbsRRvaeZoxpRqnTP6k6hLziSUf5pnqW9Jx5T3Wz | 9,054 | 14:42 | yes | 13:37:17 | 65 min | 1/1 | yes/yes | 13:37:01 | 65 min | 1 | 13:59:42 | 43 min | 0 / 0 |
| oXDZBhUA6B9kRoemxrrp3Ngr6AktES931HWDvf5o4pm | 8,658 | 14:24 | yes | 13:57:37 | 45 min | 1/1 | yes/yes | 13:57:02 | 45 min | 1 | 14:17:28 | 25 min | 0 / 0 |
| HkieMAugYMmTdYgrgWHWRYUAKBHQwtwwqVXqFGXYhfYD | 8,553 | 14:42 | yes | 13:36:33 | 66 min | 1/1 | yes/yes | 13:19:03 | 83 min | 1 | 14:00:32 | 42 min | 0 / 0 |
| CbVTvRQY7aRpXfUKVMW2BZ53mtaUtWgo3KqjU6oYpump | 7,832 | 14:42 | yes | 14:09:51 | 33 min | 1/1 | yes/yes | 14:14:36 | 28 min | 1 | 14:41:58 | 1 min | 4,892 / 1 |

10/10 have a `token_card` row with decimals and supply resolved, a name, `identity_src = create`, a `coverage` row with `reached_birth = 1`, and a `holder_book_meta` row. Card age is 17-66 min for 9 mints and 18 h for H8WTvo (a 2-week-old token; the card is a static identity record, so age is only a problem if a field changed). `coverage.updated_at` is 28-83 min old for 8, 8 h for H8WTvo and **68 h for Xsc9qvGR**; `holder_book_meta.as_of` is 1-45 min for 9 and **70 h for Xsc9qvGR** (same stale mint as in section 11, `holders_est = 0`). 4 of the 10 hottest mints of the hour have `holders_est = 0, complete = 0` (Xsc9, Cb2p, oXDZ, Hkie), so a holder count shown for them is empty or comes from another source.

**Verdict: MATCH for presence (10/10 rows in all three tables) and for card freshness; MISMATCH for holder/coverage freshness on 1 of 10 (Xsc9qvGR, 68-70 h stale while trading 10k times/hour) and for `holders_est` (0 on 4 of 10).**

## 15. `quote_price_log` freshness

**Schema (15:37Z):** MergeTree PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts), TTL 400 d: usd_per_raw, decimals, trust, writer, path, sol_usd, observed_at, valid_until. 2,409,478 rows (system.tables).

**SQL A (15:40Z, 0.7 s) top quote mints by rows in the last 7 d:**

| quote mint | rows 7 d | latest ts | age | latest sol_usd | trust / writer | rows today / d-1 / d-2 / d-3 / d-4 |
|---|---|---|---|---|---|---|
| H8WTvo3ZXSYHJAcYqzCforbG8coR1FDAX2kHFfqHBAGS | 66,032 | 14:43:18 | 0 min | 118.92 | deep_pool / gate | 30,807 / 35,189 / 36 / 0 / 0 |
| DEW9dSN6QpWyNthphCpMmAbZP1Q4cEKR9xQXAri98WDP | 30,771 | 14:42:38 | 1 min | 118.85 | corroborated / gate | 2,956 / 24,569 / 1,506 / 1,252 / 488 |
| N7Q5fYX7YRnDQksfdBKnoUb3awm92n7QNAD35X3Rq1X | 29,578 | 14:41:56 | 2 min | 118.85 | corroborated / gate | 493 / 1,057 / 28,028 / 0 / 0 |
| oPAiAikWTaFj9RYoRFD35ccfwhnMcB3ThgBZRHSkjTZ | 14,317 | 14:42:23 | 1 min | 118.85 | corroborated / gate | 810 / 4,386 / 5,479 / 2,595 / 1,047 |
| C1mBfBoDkwWfd6uTFZp62ARHLjeVp3bDpCDMfMZtPngE | 12,567 | 14:43:21 | 0 min | 118.92 | corroborated / gate | 1,149 / 3,988 / 7,430 / 0 / 0 |
| CbcyNo7m1amFWqEQm2m4PLv1UNvpcL3C1Ujm6AkzpKoU | 10,727 | 14:42:28 | 1 min | 118.85 | deep_pool / gate | 1,117 / 1,880 / 2,862 / 2,888 / 1,980 |
| 6XhzSy3V.. / 3rLbP63g.. / 7EDBH3yP.. / 9h5AzEQz.. / FMjzvhNV.. / 9UtaRjir.. | 8-10 k | 14:41-14:42 | 1-2 min | 118.75-118.92 | outside / outside | |
| 7C94RweVKZtBhA291WpXW7pkYEnbqhGvCFTU8nPoBTFY | 10,050 | 14:42:11 | 1 min | 118.85 | deep_pool / gate | |
| AfVUPhruMtJuFVtPj4u8kvpNbNEuy7VQ3ME5eAHq9999 | 9,893 | 14:05:10 | 38 min | 120.88 | **withdrawn** (usd_per_raw = 0) | |
| CARDSccUMFKoPRZxt5vt3ksUbxEFEcnZ3H2pd3dKxYjp | 8,813 | 14:43:03 | 0 min | 118.92 | corroborated / gate | |

`valid_until` = ts + 5 min on every live row, so a quote price is considered stale after 5 minutes; the top 14 quote mints were all refreshed within the last 2 minutes at 14:43Z.

**SQL B (15:44Z, 0.6 s) rows per day, last 7 d:**

| day | rows | distinct quote mints | latest ts | sol_usd at latest | withdrawn rows | rows with mint = SOL |
|---|---|---|---|---|---|---|
| 2026-09-26 | 164,101 | 569 | 23:59:58 | 121.42 | 1,857 | 0 |
| 2026-09-27 | 421,934 | 1,825 | 23:59:59 | 121.93 | 4,648 | 0 |
| 2026-09-28 | 661,832 | 2,506 | 23:59:59 | 118.83 | 30,983 | 0 |
| 2026-09-29 | 701,792 | 2,697 | 23:59:59 | 119.07 | 24,486 | 0 |
| 2026-09-30 (to 14:44Z) | 460,674 | 2,121 | **14:44:12** | **118.80** | 7,630 | 0 |

Days before 09-26 have no rows (the five days sum to 2,410,333 = the whole table), so `quote_price_log` began on 2026-09-26 (same week as the `exotic_quote` routing change in section 10). There is no row for the SOL mint itself: the SOL/USD price is carried as the `sol_usd` column stamped on every quote row (118.80 at 14:44:12Z, moving 121.4 -> 118.8 over the 5 days, i.e. a live feed, not a constant). Writer/trust mix: `gate` writes deep_pool/corroborated rows, `outside` writes rows for quotes priced off-platform, `withdrawn` rows carry `usd_per_raw = 0` (4-5 % of rows on 09-28/29; consumers must not treat 0 as a price).

**Verdict: MATCH (fresh).** SOL/USD is < 1 min old at read time and updates continuously; per-quote prices for the active quote mints are 0-2 min old with a 5-min validity window; the table is 4.5 days old, so nothing earlier than 09-26 can be re-priced from it.

## Summary

Server clock note: sections 0-4 carry local-time stamps (UTC+5:30) labelled "Z"; sections 5-15 use server UTC. Raw `pulse.trades` reads: 6 full-day column scans (counts, uniqExact, slots, lag, price counters; 12-45 s each) and ~28 day+mint bounded reads (0.5-5 s each), all on 09-28/29/30.

| # | check | verdict | headline number |
|---|---|---|---|
| 1 | candles_1m vs candles_1s (20 mints, full day) | MATCH | 9,724 buckets, 0 OHLC/count/volume differences (volume diff <= 1.2e-15 rel) |
| 2 | candles vs raw trades (exact MV recompute) | MISMATCH (OHLC only, pre-09-29 18:00Z history) | H2: 46/60 close, 17/60 high, 32/60 low buckets differ (0.002-0.5 %); counts/volumes 7/7 windows exact; post-change windows 100 % |
| 3 | mint_daily vs raw (15 mints, 09-28) | MATCH | 15/15 mints x 10 fields; folds physical rows incl. fork pairs |
| 4 | trader_pnl_daily vs raw (5 pairs, 09-28) | MATCH | 5/5 pairs x 8 fields bit-exact (30,300 / 15,016 / 11,564 / 60 / 42 rows) |
| 5 | mint_price_summary ATH vs candles vs raw | MATCH | 10/10 ATH == candle max; 86,883 traded mints, 0 without summary; the one raw print above ATH is a non-main-pool row (excluded by design) |
| 6 | duplicates (09-28, 09-29) | MISMATCH (small) | 0 exact duplicates; 210 same-signature/different-slot fork pairs in 6 episodes (5.5 ppm), both copies folded downstream, SOL amount differs in most pairs |
| 7 | phantoms/forks ledgers | MISMATCH | phantom_finalized 3,763 slots open, never removed (named phantom sigs still in trades 16 h later); fork arbitration keeps the fork copy; key_collision drops ~3,000 rows/day (verified missing); 144,364 slot_missing_rows keys open |
| 8 | missing slots (09-29) | MATCH | 322,417 slots, largest gap 8, 0 expected slots with rows absent, 0.014 % rows short per writer ledger |
| 9 | late data (09-29) | MATCH (with tail) | p50 3.1 s, p99.9 11.2 s; 0.062 % > 1 h, max 12.9 h, 0 rows >= 2 days |
| 10 | decimals / prices / unpriced | MATCH (structural), observations | 0 non-finite; 75 % rows without parser price; 636 rows/day > 1000x pre/post; 3.0 % decimals unknown; unpriced routing 99.99 % exclusive |
| 11 | holder_state vs holder_book_meta vs holder_snapshots | MISMATCH | holders_est = 0 on 99.55 % of mints (4 of 5 sampled hot mints); snapshots 2-34x off and 1-2 days old; holder_state 2-5 days stale for 2 of 5 hot mints; 36 % zero-balance tombstones |
| 12 | candle gaps + ledgers | MATCH (gaps) / MISMATCH (ledgers) | 6,667 buckets 0 missing; 13,078 repairs queued (99 % unattempted), 1,479 failed; trust + 1m backfill ledgers end 2026-08-26; mint_daily_confirmed shows 22.9-39.4 % duplicate rows/day for 08-01..08-10 (91.5 M rows) as of 09-19 |
| 13 | transfers vs trades, wallet_transfers | MISMATCH (volume) | transfers 15 M/day -> ~25 k/day for 08-26..09-26 (09-07 absent), ~4.5 M/day since 09-28; trades/transfers signature overlap 0 by construction; wallet_transfers alive (84 rows today) |
| 14 | token_card / coverage / holder_book freshness (10 hot mints) | MATCH (presence) / MISMATCH (1 of 10 stale) | 10/10 rows everywhere; card 17-66 min; Xsc9qvGR coverage 68 h and holder_book 70 h stale while trading 10k/h; holders_est = 0 on 4/10 |
| 15 | quote_price_log freshness | MATCH | SOL/USD 118.80 at 14:44:12Z (< 1 min old), 5-min validity; table starts 09-26; withdrawn rows carry price 0 |

### Ten most important correctness findings

1. **Fork phantoms are never removed and are double-folded.** 210 transactions on 09-28/29 exist twice in `trades` (same signature, different slot; 6 episodes, 9-109 keys each, second copy 8 min-1 h 44 min later). `trade_key_breaks` shows the writer keeps the *fork* copy (`kept = 1` on slot 451499565) and rejects the confirmed one twice, yet the confirmed copy is written anyway 1.5 h later. `ingest_breaks.phantom_finalized` has 3,763 open slots (1,189 in 7 d, 67,456 expected vs 68,580 landed) and the named phantom signatures are still in `trades` 16 h after detection. mint_daily/trader_pnl/candles fold both copies (sections 3, 4, 6, 7).
2. **`key_collision` drops real trades: ~3,000 rows/day.** 14,986 keys in 5 days where two legs of one tx share `(signature, event_index)` (29,958 of 29,972 rows are a *different* mint); the `kept = 0` leg is absent from `trades` (verified for sig 3SWjHdNU.., meteora_damm_v1 leg missing). No downstream table can see those trades (section 7).
3. **Historical candle OHLC is stale under the current formula and the repair queue is not draining.** Candles folded before 2026-09-29 18:00Z carry the old close/open for pumpswap `post_price_sol = 0` rows and pump.fun `pre = post = 0` rows (H2: 46/60 closes differ, L1: 3/3 opens differ). `candle_repair_queue` holds 13,078 queued (day, mint) items (9,689 phantom since 09-09; 3,186 formula_0122/0127 rebuilds for 09-22..28, all `attempts = 0`) and 1,479 failed after 5 attempts ("an insert overlapped every window"); only 85 done (sections 2, 12).
4. **No candle day since 2026-08-26 is trusted or seeded.** `candle_day_trust` (334 days, all trusted) and `candles_1m_backfill_ledger` (340 days done) both end at 08-26; `mint_daily_backfill_ledger` ends at 08-13. September is MV-fed only (section 12).
5. **`mint_daily_confirmed` records 22.9-39.4 % exact-duplicate rows per day in `trades` for 2026-08-01..08-10** (91,477,639 surplus rows over 12 days, e.g. 08-08: 29.1 M physical vs 17.7 M deduped) as counted on 09-19, with no re-confirmation since and no `mint_daily` rebuild for those days after 08-13. Those partitions are cold and were not re-read here; whether they were deduplicated after 09-19 is UNKNOWN (section 12).
6. **Holder data is inconsistent across all three sources.** `holder_book_meta.holders_est = 0` for 2,049,377 of 2,058,603 mints (99.55 %), `complete = 1` on 8,498; for 5 top mints of 09-29: holder_state 6,260 / 10,368 / 29,870 / 20,912 / 126,703 non-zero owners vs meta 3,887 / 0 / 0 / 0 / 0 vs snapshots 185 / 5,192 / none / 17,081 / none. `holder_state` itself is 2-5 days stale for Xsc9qvGR and DJTu7vi8 (127k / 114k trades on 09-29). 58.1 M of 162.2 M rows are zero-balance tombstones (sections 11, 14).
7. **`transfers` ingestion was effectively dead for a month.** 13-17 M rows/day through 08-25, then 3-774 k rows/day (median ~25 k) for 08-26..09-26 with no partition at all for 09-07, recovering to 4.0-4.7 M/day (~30 % of the old rate) from 09-28. Heal writers keep inserting into cold August partitions (08-25: 321 active parts) (section 13).
8. **`slot_missing_rows` has 144,364 open slot keys** (211,488 unmerged rows, growing at 14:27Z today) with 13,325,059 expected vs 13,001,931 landed rows (2.4 % short in those slots); `recount_delta` 960 open (18.4 M expected vs 12.0 M landed); no row of the phantom/recount/parity kinds has ever been resolved (section 7).
9. **Prices are parser-empty on 75 % of rows** (`post_price_sol <= 0` on 13,693,640 of 18,209,161 on 09-29) and the candle chain relies on the reserve back-calc for them; 636 rows/day show a > 1000x pre/post swing; `ath_high = 0` on 3,318 summary mints and candles_1s stores `high = 0 / low = +inf` for ineligible-only seconds (e.g. 15,577 such buckets for pumpCmX) which consumers must treat as "no price" (sections 5, 10).
10. **Late-data tail is small but shaped by restarts and heals**: 4 writer epochs restarted on 09-29 (18:00, 20:44, 22:42, 23:15), each re-reading 10-44 min of history; 11,255 rows (0.062 %) landed > 1 h late (max 12.9 h), 2,596 on the next calendar day, none >= 2 days; the table holds 32,962 rows (0.18 %) more than `slot_expected.committed_rows`, i.e. rows added outside the expectation ledger. Any consumer that closes a day earlier than D+1 06:00Z misses this tail; where the heal is a fork re-inclusion it adds a duplicate instead of replacing (sections 6, 8, 9).

What is verified clean: the 1s -> 1m -> mint_daily -> trader_pnl_daily -> mint_price_summary fold chain is arithmetically faithful to the physical `trades` rows (checks 1, 3, 4, 5, 12-gaps), slot coverage is complete (check 8), freshness of candles/cards/quotes is minutes (checks 9, 14, 15). Every defect found is upstream of the folds: what is in `trades` (fork pairs, dropped collision legs, historical duplicates, empty parser prices) or in the repair/trust machinery that is supposed to correct it.
