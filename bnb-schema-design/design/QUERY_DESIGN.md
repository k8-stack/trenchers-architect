# BNB Chain query design (phase 4c)

**Purpose.** Give the exact SQL of every read statement against the new `bnb` tables, with the rows, marks (granules) and parts each is expected to read at BNB volume for a median token and for the busiest token, so the schema is judged by its reads (L1, L2, L18) and the benchmark task has a list to run.

**Summary.** 43 statements: 36 are Robinhood's (04g) carried over with BNB table facts, 7 are new or changed (TP1a and EB1a time windows, S1 on the new `token_search`, K7 and K8 hot-set boot reads, K11 and K12 batched miss lookups). All lead with a key prefix of their table. The statements that grow with a token's holder or trader set (HO1, TT1, K3) are the only ones above target for the largest tokens (OD-3, DES-10).

**Status.** COMPLETE for design. Every "expected read" is an ESTIMATE except the rows marked MEASURED (synthetic), which ran on 28 M generated trades in `bnb_scratch` (`PHYSICAL_SCHEMA_DESIGN.md` section 9). The statements were not executed against real BNB data (none exists).

**Owner session.** bnb-schema phase 3+4 design agent.

**Last updated.** 2026-11-25.

**Sources.** `audits/QUERY_WORKLOAD_AUDIT.md`; `read_v3.rs` on `origin/feat/bnb-v3` (function names in section 8); Robinhood `04g-query-design-and-mapping.md`, `04e`, `04i`; `design/PHYSICAL_SCHEMA_DESIGN.md`; experiments E2 and E3.

**Open questions.** (1) Real BNB rows per token (the reference tokens below are assumptions). (2) Poll rates of a BNB frontend (none exists, API-01); the 4, 15 and 60 second rates are Robinhood's. (3) Whether OD-3 is answered by a cache or by a snapshot table.

**Next actions.** The benchmark task (section 7) replaces the ESTIMATE columns. B04 and the API task apply section 8.

Labels: ESTIMATE, MEASURED (synthetic), CODE. "Marks" = granules selected; for a point read it equals the parts read.

---

## 1. The answer in short

1. **One read floor per table.** Every point or newest-rows read costs (parts the key can be in) x (granule). The design keeps parts few: closed quarters are one part, the active quarter has 6 to 12, state tables 5 to 12.
2. **Two statements are windowed.** TP1a and EB1a ask for a time window first; the window prunes closed quarters, so a busy old token answers from the few parts of its window (MEASURED (synthetic) on 32 quarters: TP1 33 parts and 22,016 rows to TP1a 2 parts and 1,024 rows; EB1 185,856 rows to EB1a 4,096).
3. **Search no longer scans.** S1 reads a key range of `token_search`, then B2 and S3 read at most 50 tokens by point reads.
4. **Boot never reads history.** K1, K2, K6 plus lazy point reads (K11, K12, T2, K3).
5. **Three statements are O(token's holders or traders):** HO1, TT1, K3. For a token with 8 M holder rows and 4 M trader rows (ESTIMATE for BTCB, ETH or CAKE) they read 0.3 to 0.6 GB. They are the open product question OD-3.

---

## 2. Reference tokens and part counts (the inputs of every estimate)

| Class | Lifetime trades | Quarters with trades | Holder rows | Trader rows | Label |
|---|---|---|---|---|---|
| p50 | 10 to 25 | 1 to 2 | 8 | 6 | ESTIMATE (MEASURED (synthetic) token with 25 trades) |
| p99 | 3,000 | 2 | 700 | 500 | ESTIMATE |
| p99.9 | 40,000 | 4 | 8,000 | 5,000 | ESTIMATE |
| Busiest | 60 M (223 k a day, in all 26 closed quarters since launch) | 27 | 8 M | 4 M | ESTIMATE |

| Table | Parts at steady state | Why |
|---|---|---|
| `trades` | closed quarters 26 (busiest: all; p50: none, the bloom filter skips them) + active quarter 6 to 12 | one part per closed quarter after `OPTIMIZE`; MEASURED (synthetic) 6 with 12 inserts |
| `candles_1m` | same shape; a time range prunes to the quarters it spans | |
| `candles_1h` | 6 yearly partitions, up to 12 parts | |
| `token_state`, `balances`, `token_trader_stats` | 10, 12, 12 | unpartitioned, merge levels |
| `tokens`, `pools`, `pools_by_token`, `token_meta`, `token_search`, `tokens_by_creator` | 3 to 6 | few writes |
| `token_board` | 3 to 8 | small |
| `checkpoints`, `quote_prices_1m` | 10, 4 | |

---

## 3. Summary of expected reads (ESTIMATE, warm, idle server)

Rows read include the key's own rows. "ms" is rows divided by 2 to 10 million rows a second (Robinhood: 7 to 20 ms for 3,000 to 14,000 rows, 54 ms for 575,000).

| ID | Feature | Table | p50: parts / marks / rows | Busiest: parts / marks / rows | Busiest ms | Within target (REQUIREMENTS 9.1) |
|---|---|---|---|---|---|---|
| B1 | Board | `token_board` FINAL | whole table: 5 / 13 to 40 per part / 100 k (50 k to 300 k) | same (not per token) | 80 to 250 | yes |
| B2 | Names, decimals (per uncached token) | `token_meta` | 6 / 6 / 1.5 k | 6 / 6 / 1.5 k | 3 | yes |
| T1 | Identity | `tokens` | 4 / 4 / 1.0 k | same | 3 | yes |
| T2 | Header state | `token_state` | 10 / 10 / 2.6 k | same | 3 | yes |
| H2 | 1 m to 24 h windows | `candles_1m` | 3 / 3 / 3 k | 8 / 8 / 9.6 k | 8 | yes |
| F1 | Newest fee, buy and sell | `trades` | 8 / 8 / 8 k | 8 / 8 / 8 k (windowed) | 8 | yes |
| TP1 | Tape, newest 101, unbounded | `trades` | 3 to 7 / 3 to 7 / 1.5 to 3.6 k (MEASURED (synthetic): 1,536 rows with 2 active parts, 3,584 with 6; 7 to 9 ms) | 34 / 34 / 22 k (MEASURED (synthetic) 33 parts: 22,016 rows, 31 ms warm, 71 ms cold) | 30 to 70 | yes |
| TP1a | Tape, 1-day window first | `trades` | 2 to 6 / 2 to 6 / 1 to 3.1 k (MEASURED (synthetic): 1,024 to 3,072, 5 to 7 ms) | 2 to 8 / 2 to 8 / 1 to 4.7 k (MEASURED (synthetic): 2 parts, 1,024 rows, 5 ms with 2 active parts; 3,584 rows with 6) | 5 to 8 | yes |
| TP2 | Tape, next page | `trades` | as TP1 | as TP1 plus 512 per extra part | 25 to 50 | yes |
| TP3 | Tape of one wallet | `trades` | 8 / 8 / 3 k (MEASURED (synthetic): 2,560) | light wallet: 34 / 3 to 12 k / 0.1 to 6 M (MEASURED (synthetic) 1.06 M-trade token: 113 k rows, 37 ms; the bloom kept 10 percent of granules) | 40 to 600 | **no, see DES-16** |
| C1 | Bars 1 m to 30 m | `candles_1m` | 3 / 3 / 3 k | 2,000 bars of 30 m: 16 / 16 / 76 k; 1,000 bars of 1 m: 8 / 8 / 9 k | 10 to 40 | yes |
| C2 | Bars 1 h to 1 d | `candles_1h` | 3 / 3 / 3 k | 12 / 12 / 60 k (2,000 daily bars = 48 k hours) | 20 | yes |
| C2U | Bars in dollars | `candles_1m` | as C1 | as C1 | | yes |
| C3 | Bars 1 s to 30 s | `trades` | 0 to 1 / 0 to 1 / 0 to 0.5 k | 1,000 s: 2 / 2 / 3.6 k (MEASURED (synthetic): 1,024, 6 ms); 2,000 bars of 30 s: 155 k rows | 6 to 100 | yes |
| HO1 | Top 100 holders | `balances` | 3 to 6 / 3 to 6 / 3 to 6 k | 12 / 8 k / **8 M** | **1,500 to 3,000** | **no (OD-3, DES-10)** |
| HO2 | Totals of 100 wallets | `token_trader_stats` | 3 / 3 / 3 k | 12 / up to 1,200 / 0.1 to 1.2 M | 30 to 200 | yes |
| EB1 | First 100 distinct buyers, unbounded | `trades` | 3 to 8 / 3 to 8 / 1.5 to 3.6 k (MEASURED (synthetic)) | 34 / 3,540 / 190 k (MEASURED (synthetic) 33 parts: 185,856 rows, 30 MiB, 27 ms warm, 53 ms cold) | 30 to 60 | yes (cached for good once full) |
| EB1a | same, windowed to the first days | `trades` | 0 to 3 / 0 to 3 / 0 to 1.5 k | 1 / 8 / 4.1 k (MEASURED (synthetic), first 10 days: 4,096 rows, 676 KiB, 5 ms; 45 times fewer rows than EB1) | 5 | yes |
| EB2 | Balances of 100 wallets | `balances` | 3 / 3 / 3 k | 12 / up to 1,200 / 0.3 to 1.2 M | 30 to 200 | yes |
| TT1 | Top traders | `token_trader_stats` | 3 / 3 / 3 k | 12 / 4 k / **4 M** | **800 to 2,000** | **no (OD-3, DES-10)** |
| D1 | A creator's launches | `tokens_by_creator` | 3 / 3 / 1 k | bot creator with 10 k launches: 3 / 40 / 12 k | 5 | yes |
| D2 | State of 100 tokens | `token_state` | 10 / 1,000 / 256 k | same | 30 to 40 (Robinhood MEASURED 30 to 36 ms) | yes |
| S1 | Search prefix (3 characters) | `token_search` | 5 / 5 / 1.3 k | common prefix: 5 / up to 800 / up to 0.2 M | 20 to 100 | yes |
| S2 | Search by address | `token_meta` | 6 / 6 / 1.5 k | same | 3 | yes |
| S3 | Facts of up to 20 hits | `tokens`, `token_state` | 14 / 280 / 72 k | same | 15 | yes |
| CM1 | Cohort members | `cohort_members` FINAL | 6 / 6 / 6.4 k | 6 / 6 / 6.7 k | 5 | yes |
| M1 | Chart marks (creator and cohort wallets) | `trades` | 8 / 8 / 3 k | 7-day window: 8 / 3 k / 0.15 to 0.5 M (Robinhood MEASURED 411 k rows, 32 ms) | 30 to 60 | yes |
| P1 | One pool | `pools` | 6 / 6 / 1.5 k | same | 3 | yes |
| P2 | Pools of a token | `pools_by_token` | 6 / 6 / 1.5 k | 6 / 12 / 3 k (up to 200 pools) | 4 | yes |
| P3 | Listing facts | `token_state` | as T2 | as T2 | 3 | yes |
| QR1 | Dollar rates | `quote_prices_1m` | 4 / 4 / 33 k | same | 5 | yes |
| K1 | Checkpoint | `checkpoints` | 10 / 10 / 82 k | same | 10 | yes |
| K2 | Boot: board | `token_board` FINAL | 5 / 40 / 100 k | same | 250 | boot only |
| K3 | Ledger of one token | `balances` | 5 / 5 / 5 k | 12 / 8 k / **8 M** | 3,000 | **no, a hot token's ledger exceeds the 5 M entry cap (DES-17)** |
| K4 | Audit: rows per table in a range | `ingest_log` | | 100 k blocks = 20 k windows = 240 k rows | 30 | ops |
| K5 | Recount of one token | `trades` | tiny | 34 / all / 60 M rows, 1.5 to 4 GB | 10 s | sampler only |
| K6 | Hash ring | `blocks` | 3 / 3 / 25 k | | 5 | boot only |
| K7 | Boot: hot-set tokens (replaces the whole registry read) | `tokens` | | about two thirds of the table: 10 to 20 M rows, streamed | 3 to 6 s | boot only |
| K8 | Boot: hot-set pools | `pools_by_token` | | 10 to 20 M rows, streamed | 3 to 6 s | boot only |
| K9 | Boot: rates, 7 days | `quote_prices_1m` | | 70 k | 10 | boot only |
| K10 | Window in doubt | `ingest_log` | 4 / 4 / 33 k | | 5 | boot only |
| K11 | Pool misses of one window | `pools` | n x 6 x 256 (n = 0 to 50) | | 50 | per window |
| K12 | Token misses of one window | `tokens` | n x 4 x 256 | | 30 | per window |

Per open token tab, per minute (statements by poll, Robinhood's intervals: 4 s = 15 a minute, 15 s = 4, 60 s = 1):

| | p50 token | Busiest token |
|---|---|---|
| 4-second poll: T2 + H2 + TP1a, 15 times | 15 x 8.7 k = 130 k rows | 15 x 17 k = 254 k rows |
| 15-second poll: HO1 + HO2 + TT1, 4 times | 4 x 10 k = 40 k rows | 4 x 12.5 M = **50 M rows** |
| 60-second poll: D1 + D2, once | 258 k rows | 258 k rows |
| Total statements a minute | 15 x 3 + 4 x 3 + 2 = 59 | 59 |

The 15-second poll of a giant token is 99.5 percent of its cost. That is the whole of OD-3.

---

## 4. Statements

Database `bnb` is set on the connection (as `read_v3.rs` does); table names are unqualified. `{token}`, `{quote}`, `{creator}`, `{wallet}` are `unhex('<40 hex>')`; `{pool}` is `unhex('<64 hex>')`; `{tokens}`, `{wallets}`, `{custodians}` are lists of them; `{b}`, `{l}` a block and a log index; `{from}`, `{to}` `toDateTime(<unix seconds>)`; `{p}` a lower-case prefix as `unhex('<hex of the bytes>')` (the code never puts caller text in SQL). No statement uses `FINAL` except B1, K2 (a list read of a small table) and CM1 (a few rows).

### 4.0 Column lists (unchanged from the code)

`STATE_SELECT` = `foldv3/state.rs:680-704` (54 columns: `hex(token) AS j_token, toString(version) AS j_version, ... toString(liquidity_tick) AS j_liquidity_tick`). `META_SELECT` = `foldv3/enrich.rs:1026-1030`. `TRADE_SELECT` = `read_v3.rs:2333-2339`. `TRADER_STATS_SELECT` = `read_v3.rs:849-855`. The statements below name them as `{STATE_SELECT}`, `{META_SELECT}`, `{TRADE_SELECT}`, `{TRADER_STATS_SELECT}`.

### B1. Board: best 100 of each stage

Reads `token_board`. Replaces QUERY audit Q1 (`/pulse`: 7 days of all trades with `FINAL` plus five whole-chain tables). Expected: the whole small table once per 2 seconds for all users.

```sql
SELECT
    multiIf(graduated = 1, 'migrated',
            progress_bps >= 5000 AND progress_bps <= 10000, 'about',
            'new') AS stage,
    {STATE_SELECT}
FROM token_board FINAL
WHERE last_activity_time >= now() - if(stage = 'new', toIntervalDay(1), toIntervalDay(7))
  -- OD-1 default for the new stage (optional): AND (launch_block > 0 AND trades >= 3)
ORDER BY
    multiIf(stage = 'about', toFloat64(progress_bps),
            stage = 'migrated', toFloat64(last_trade_block),
            toFloat64(launch_block)) DESC,
    last_trade_block DESC
LIMIT 100 BY stage
```

### B2. Names, images, decimals for a set of tokens

Reads `token_meta`. One granule per token per part; the API caches complete rows (`META_COMPLETE_TTL` 600 s).

```sql
SELECT {META_SELECT}
FROM token_meta
WHERE token IN ({tokens})
ORDER BY token, ver DESC
LIMIT 1 BY token
```

### T1. Identity

Reads `tokens`. Immutable, cached for the process.

```sql
SELECT hex(token) AS j_token, toString(launch_block) AS j_launch_block,
       toUnixTimestamp(launch_time) AS j_launch_time, hex(creator) AS j_creator, launchpad,
       hex(curve) AS j_curve, hex(quote_token) AS j_quote_token,
       toString(graduation_threshold_raw) AS j_threshold
FROM tokens
WHERE token IN ({tokens})
ORDER BY token, ver DESC
LIMIT 1 BY token
```

### T2. Header state (also P3, the trading path's listing facts)

Reads `token_state`. `ORDER BY version DESC LIMIT 1`, no `FINAL`.

```sql
SELECT {STATE_SELECT}
FROM token_state
WHERE token = {token}
ORDER BY version DESC
LIMIT 1
```

### H2. Windows 1 m, 5 m, 30 m, 1 h, 6 h, 24 h

Reads `candles_1m`. The 24-hour bound prunes to the active quarter (and the previous one in the first day of a quarter). Sums are selected as text so no 256-bit value is a JSON number.

```sql
SELECT
    toString(sumIf(trades, bucket >= now() - INTERVAL 1 MINUTE)) AS trades_1m,
    toString(sumIf(buys, bucket >= now() - INTERVAL 1 MINUTE)) AS buys_1m,
    sumIf(volume_usd, bucket >= now() - INTERVAL 1 MINUTE) AS volume_usd_1m,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 1 MINUTE) AS buy_volume_usd_1m,
    toString(sumIf(volume_quote_raw, bucket >= now() - INTERVAL 1 MINUTE)) AS volume_quote_raw_1m,
    toString(sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 1 MINUTE)) AS buy_volume_quote_raw_1m,
    toString(uniqMergeIf(traders, bucket >= now() - INTERVAL 1 MINUTE)) AS traders_1m,
    argMaxMergeIf(close, bucket < now() - INTERVAL 1 MINUTE) AS ref_price_1m,
    toString(sumIf(trades, bucket >= now() - INTERVAL 5 MINUTE)) AS trades_5m,
    toString(sumIf(buys, bucket >= now() - INTERVAL 5 MINUTE)) AS buys_5m,
    sumIf(volume_usd, bucket >= now() - INTERVAL 5 MINUTE) AS volume_usd_5m,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 5 MINUTE) AS buy_volume_usd_5m,
    toString(sumIf(volume_quote_raw, bucket >= now() - INTERVAL 5 MINUTE)) AS volume_quote_raw_5m,
    toString(sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 5 MINUTE)) AS buy_volume_quote_raw_5m,
    toString(uniqMergeIf(traders, bucket >= now() - INTERVAL 5 MINUTE)) AS traders_5m,
    argMaxMergeIf(close, bucket < now() - INTERVAL 5 MINUTE) AS ref_price_5m,
    toString(sumIf(trades, bucket >= now() - INTERVAL 30 MINUTE)) AS trades_30m,
    toString(sumIf(buys, bucket >= now() - INTERVAL 30 MINUTE)) AS buys_30m,
    sumIf(volume_usd, bucket >= now() - INTERVAL 30 MINUTE) AS volume_usd_30m,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 30 MINUTE) AS buy_volume_usd_30m,
    toString(sumIf(volume_quote_raw, bucket >= now() - INTERVAL 30 MINUTE)) AS volume_quote_raw_30m,
    toString(sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 30 MINUTE)) AS buy_volume_quote_raw_30m,
    toString(uniqMergeIf(traders, bucket >= now() - INTERVAL 30 MINUTE)) AS traders_30m,
    argMaxMergeIf(close, bucket < now() - INTERVAL 30 MINUTE) AS ref_price_30m,
    toString(sumIf(trades, bucket >= now() - INTERVAL 1 HOUR)) AS trades_1h,
    toString(sumIf(buys, bucket >= now() - INTERVAL 1 HOUR)) AS buys_1h,
    sumIf(volume_usd, bucket >= now() - INTERVAL 1 HOUR) AS volume_usd_1h,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 1 HOUR) AS buy_volume_usd_1h,
    toString(sumIf(volume_quote_raw, bucket >= now() - INTERVAL 1 HOUR)) AS volume_quote_raw_1h,
    toString(sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 1 HOUR)) AS buy_volume_quote_raw_1h,
    toString(uniqMergeIf(traders, bucket >= now() - INTERVAL 1 HOUR)) AS traders_1h,
    argMaxMergeIf(close, bucket < now() - INTERVAL 1 HOUR) AS ref_price_1h,
    toString(sumIf(trades, bucket >= now() - INTERVAL 6 HOUR)) AS trades_6h,
    toString(sumIf(buys, bucket >= now() - INTERVAL 6 HOUR)) AS buys_6h,
    sumIf(volume_usd, bucket >= now() - INTERVAL 6 HOUR) AS volume_usd_6h,
    sumIf(buy_volume_usd, bucket >= now() - INTERVAL 6 HOUR) AS buy_volume_usd_6h,
    toString(sumIf(volume_quote_raw, bucket >= now() - INTERVAL 6 HOUR)) AS volume_quote_raw_6h,
    toString(sumIf(buy_volume_quote_raw, bucket >= now() - INTERVAL 6 HOUR)) AS buy_volume_quote_raw_6h,
    toString(uniqMergeIf(traders, bucket >= now() - INTERVAL 6 HOUR)) AS traders_6h,
    argMaxMergeIf(close, bucket < now() - INTERVAL 6 HOUR) AS ref_price_6h,
    toString(sum(trades)) AS trades_24h,
    toString(sum(buys)) AS buys_24h,
    sum(volume_usd) AS volume_usd_24h,
    sum(buy_volume_usd) AS buy_volume_usd_24h,
    toString(sum(volume_quote_raw)) AS volume_quote_raw_24h,
    toString(sum(buy_volume_quote_raw)) AS buy_volume_quote_raw_24h,
    toString(uniqMerge(traders)) AS traders_24h
FROM candles_1m
WHERE token = {token} AND quote_token = {quote}
  AND bucket >= now() - INTERVAL 24 HOUR
```

### F1. Fee percent of the newest buy and the newest sell

Reads `trades`. Two reads from the end of the token's range; the API passes the same window as TP1a (`AND block_time >= now() - INTERVAL 30 DAY`, then unbounded when a side is missing).

```sql
SELECT side, block_number, log_index, block_time, fee_known, quote_amount_raw, fee_raw, tax_raw,
       if(fee_known = 1 AND quote_amount_raw > 0, toFloat64(fee_raw) / toFloat64(quote_amount_raw) * 100, NULL) AS fee_pct,
       if(fee_known = 1 AND quote_amount_raw > 0, toFloat64(tax_raw) / toFloat64(quote_amount_raw) * 100, NULL) AS tax_pct
FROM
(
    SELECT * FROM
    (
        SELECT side, block_number, log_index, block_time, fee_known, quote_amount_raw, fee_raw, tax_raw
        FROM trades WHERE token = {token} AND side = 'buy' AND block_time >= {from}
        ORDER BY block_number DESC, log_index DESC LIMIT 1
    )
    UNION ALL
    SELECT * FROM
    (
        SELECT side, block_number, log_index, block_time, fee_known, quote_amount_raw, fee_raw, tax_raw
        FROM trades WHERE token = {token} AND side = 'sell' AND block_time >= {from}
        ORDER BY block_number DESC, log_index DESC LIMIT 1
    )
)
```

### TP1 and TP2 and TP3. Tape (one text for the three, `read_v3.rs tape_sql`)

Reads `trades`. TP1 newest first; TP2 adds `(block_number, log_index) < cursor`; TP3 adds `trader = {wallet}`. No `FINAL`: `trades` is a plain table the fold writes once per key.

```sql
SELECT {TRADE_SELECT}
FROM trades
WHERE token = {token}
  -- TP3: AND trader = {wallet}
  -- TP2: AND (block_number, log_index) < ({b}, {l})
ORDER BY block_number DESC, log_index DESC
LIMIT 101
```

### TP1a. Tape with a time window (new, D-S30)

Same text with `AND block_time >= {from}` where `{from}` is `now() - INTERVAL 1 DAY`; if fewer than 101 rows come back the API repeats with 30 days, then without the bound. The partition expression is monotonic in `block_time`, so closed quarters are not opened (MEASURED (synthetic), 32 quarters: 33 parts to 2).

```sql
SELECT {TRADE_SELECT}
FROM trades
WHERE token = {token} AND block_time >= {from}
ORDER BY block_number DESC, log_index DESC
LIMIT 101
```

### C1. Bars 1 m to 30 m, C2U. Bars in dollars (`candles_sql`, `res` 60 to 1800 s)

Reads `candles_1m`. `{step}` is the resolution in seconds; the bucket is integer arithmetic on the Unix time, so it does not depend on the server's time zone.

```sql
-- C1 (quote asset)
SELECT intDiv(toUnixTimestamp(bucket), {step}) * {step} AS ts,
       argMinMerge(open) AS o, max(high) AS h, min(low) AS l, argMaxMerge(close) AS c,
       toString(sum(volume_quote_raw)) AS j_volume_quote, toString(sum(volume_token_raw)) AS j_volume_token,
       sum(volume_usd) AS usd, toString(sum(trades)) AS j_trades, toString(sum(buys)) AS j_buys
FROM candles_1m
WHERE token = {token} AND quote_token = {quote}
  AND bucket >= toDateTime({from}) AND bucket < toDateTime({to})
GROUP BY ts ORDER BY ts

-- C2U (dollars, every quote asset of the token merged)
SELECT intDiv(toUnixTimestamp(bucket), {step}) * {step} AS ts,
       argMinMerge(open_usd) AS o, max(high_usd) AS h, min(low_usd) AS l, argMaxMerge(close_usd) AS c,
       toString(sum(volume_token_raw)) AS j_volume_token, sum(volume_usd) AS usd,
       toString(sum(trades)) AS j_trades, toString(sum(buys)) AS j_buys
FROM candles_1m
WHERE token = {token}
  AND bucket >= toDateTime({from}) AND bucket < toDateTime({to})
GROUP BY ts ORDER BY ts
```

### C2. Bars 1 h to 1 d

Same two statements on `candles_1h` (`res` 3600 s and above). Partitioned by year: a 2,000-day range opens 6 partitions.

### C3. Bars 1 s to 30 s

Reads `trades`; the per-granule minmax on `block_time` skips the rest of the token's range.

```sql
SELECT intDiv(toUnixTimestamp(block_time), {step}) * {step} AS ts,
       argMin(price_raw, (block_number, log_index)) AS o, max(price_raw) AS h, min(price_raw) AS l,
       argMax(price_raw, (block_number, log_index)) AS c,
       toString(sum(quote_amount_raw)) AS j_volume_quote, toString(sum(token_amount_raw)) AS j_volume_token,
       sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS usd,
       toString(count()) AS j_trades, toString(countIf(side = 'buy')) AS j_buys
FROM trades
WHERE token = {token} AND quote_token = {quote}
  AND block_time >= toDateTime({from}) AND block_time < toDateTime({to})
GROUP BY ts ORDER BY ts
```

A window of 2,000 bars of 30 seconds on the busiest token reads about 155 k rows (16.7 hours at 2.6 trades a second, ESTIMATE). The API caps sub-minute windows at 1,000 bars so the worst case is about 78 k rows.

### HO1. Top holders

Reads `balances`, `tokens`, `pools_by_token`. `{custodians}` is the chain profile's list, **not** Robinhood's: the Uniswap v4 `PoolManager` (census: `0x28e2ea09...`), the Pancake Infinity `CLPoolManager` (`0xa0ffb9c1...`, label from memory in the census, CEN-12) and the Flap portal (`0xe2ce6ab8...`); `read_v3.rs chain_custodians()` still returns Robinhood's (B06-01).

```sql
SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw
FROM balances
WHERE token = {token}
  AND holder NOT IN ({custodians})
  AND holder NOT IN (SELECT curve FROM tokens WHERE token = {token})
  AND holder NOT IN (SELECT hooks FROM pools_by_token WHERE token = {token})
  AND holder NOT IN
  (
      SELECT toFixedString(substring(pool_id, 13, 20), 20)
      FROM pools_by_token
      WHERE token = {token} AND kind IN ('v2', 'v3')
  )
GROUP BY holder
HAVING sum(delta_raw) > 0
ORDER BY sum(delta_raw) DESC, holder
LIMIT 100
```

Reads every holder row of the token. OD-3 and D-S31: for tokens above a row threshold the API serves a 60-second cached answer; HO1 is benchmarked first on a synthetic 5 M-holder token.

### HO2. Totals of the listed holders (also the top-traders helper)

```sql
SELECT {TRADER_STATS_SELECT}
FROM token_trader_stats
WHERE token = {token} AND quote_token = {quote} AND trader IN ({wallets})
GROUP BY trader
```

### EB1 and EB1a. Early buyers

Reads `trades`. EB1 is Robinhood's statement; EB1a adds `AND block_time >= {launch_time} AND block_time < {launch_time} + INTERVAL 1 DAY` (the launch time is in T1), widened to 30 days then unbounded when fewer than 100 distinct buyers are found. The answer for a token never changes once 100 distinct buyers exist, so the API caches it without expiry (`EARLY_FINAL_TTL` bounds the cache after a reorganisation).

```sql
SELECT hex(trader) AS j_trader, toString(block_number) AS j_block, log_index AS j_log_index,
       toUnixTimestamp(block_time) AS j_time, toString(token_amount_raw) AS j_token_raw,
       toString(quote_amount_raw) AS j_quote_raw, price_raw AS first_price_raw,
       usd_per_quote_raw AS first_usd_per_quote_raw, hex(tx_hash) AS j_tx, hex(quote_token) AS j_quote_token
FROM
(
    SELECT trader, block_number, log_index, block_time, token_amount_raw, quote_amount_raw,
           price_raw, usd_per_quote_raw, tx_hash, quote_token
    FROM trades
    WHERE token = {token} AND side = 'buy'
      -- EB1a: AND block_time >= {from} AND block_time < {to}
    ORDER BY block_number ASC, log_index ASC
    LIMIT 2000
)
ORDER BY block_number ASC, log_index ASC
LIMIT 1 BY trader
LIMIT 100
```

### EB2. Current balance of a set of wallets

```sql
SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw
FROM balances
WHERE token = {token} AND holder IN ({wallets})
GROUP BY holder
```

### TT1. Top traders by realized profit (average-cost formula)

```sql
SELECT {TRADER_STATS_SELECT},
       if(sum(bought_token_raw) > 0,
          toFloat64(sum(received_quote_raw))
            - (toFloat64(sum(spent_quote_raw)) / toFloat64(sum(bought_token_raw)))
              * toFloat64(least(sum(sold_token_raw), sum(bought_token_raw))),
          toFloat64(sum(received_quote_raw))) AS realized_pnl_quote_raw
FROM token_trader_stats
WHERE token = {token} AND quote_token = {quote}
GROUP BY trader
ORDER BY realized_pnl_quote_raw DESC, trader
LIMIT 200
```

Same OD-3 rule as HO1.

### D1. A creator's launches and their count

```sql
SELECT hex(token) AS j_token, toString(launch_block) AS j_launch_block,
       toUnixTimestamp(launch_time) AS j_launch_time
FROM tokens_by_creator
WHERE creator = {creator}
ORDER BY launch_block DESC, token, ver DESC
LIMIT 1 BY token
LIMIT 100;

SELECT toString(uniqExact(token)) AS j_total FROM tokens_by_creator WHERE creator = {creator}
```

A pool token has no creator and no row here: the panel shows "unknown", not the factory.

### D2. State of a set of tokens (dev tokens, watch lists)

```sql
SELECT hex(token) AS j_token, hex(quote_token) AS j_quote_token, graduated, last_price_raw,
       last_usd_per_quote_raw, ath_price_usd_raw, volume_usd,
       toString(volume_quote_raw) AS j_volume_quote_raw, toString(supply_raw) AS j_supply_raw
FROM token_state
WHERE token IN ({tokens})
ORDER BY token, version DESC
LIMIT 1 BY token
```

### S1. Search by symbol or name prefix (new SQL, D-S26, D-S32)

Reads `token_search`; the prefix is a primary-key range (E2: `Condition: (key in ['pe', 'pf'))`). The API refuses prefixes shorter than 3 characters. Names, symbols and images of the hits come from B2, facts from S3. A token matches once through its symbol and once through its name; `GROUP BY token` joins them and needs no `FINAL`.

```sql
SELECT hex(token) AS j_token,
       toString(max(launch_block)) AS j_launch_block,
       max(kind = 'symbol' AND key = {p}) AS exact
FROM token_search
WHERE startsWith(key, {p})
GROUP BY token
ORDER BY exact DESC, max(launch_block) DESC, max(launch_log_index) DESC, token
LIMIT 50
```

### S2. Search by address

```sql
SELECT hex(token) AS j_token, name, symbol, image_uri
FROM token_meta
WHERE token = {token}
ORDER BY ver DESC
LIMIT 1
```

A token with no metadata row yet is found through T1 instead.

### S3. Launch fields and graduation of the hits (one read)

```sql
SELECT hex(t.token) AS j_token, toString(t.launch_block) AS j_launch_block,
       toUnixTimestamp(t.launch_time) AS j_launch_time,
       s.state_known AS j_state_known, s.graduated AS j_graduated
FROM
(
    SELECT token, launch_block, launch_time FROM tokens
    WHERE token IN ({tokens}) ORDER BY token, ver DESC LIMIT 1 BY token
) AS t
LEFT JOIN
(
    SELECT token, graduated, toUInt8(1) AS state_known FROM token_state
    WHERE token IN ({tokens}) ORDER BY token, version DESC LIMIT 1 BY token
) AS s ON s.token = t.token
```

### CM1. Cohort members

```sql
SELECT hex(wallet) AS j_wallet, toString(cohort) AS j_cohort
FROM cohort_members FINAL
WHERE token = {token} AND is_member = 1
```

### M1. Chart marks (creator and cohort wallets, bucketed)

Reads `trades`. `{wallets}` is the creator plus the CM1 members; the `trader` bloom prunes granules.

```sql
SELECT intDiv(toUnixTimestamp(block_time), {bucket_secs}) * {bucket_secs} AS bucket_ts,
       hex(trader) AS j_trader, toString(count()) AS j_cnt, toString(countIf(side = 'buy')) AS j_buys,
       arraySlice(arrayMap(x -> tupleElement(x, 3), arrayReverseSort(groupArray((
           toFloat64(quote_amount_raw) * usd_per_quote_raw, toFloat64(quote_amount_raw),
           concat(toString(toUnixTimestamp(block_time)), '|', toString(side), '|', hex(tx_hash), '|',
                  toString(quote_amount_raw), '|', hex(quote_token), '|', toString(usd_per_quote_raw))
       )))), 1, {top}) AS top
FROM trades
WHERE token = {token} AND trader IN ({wallets})
  AND block_time >= toDateTime({from}) AND block_time < toDateTime({to})
GROUP BY bucket_ts, trader
ORDER BY bucket_ts, trader
LIMIT {limit}
```

### P1, P2. Trading path: pool by id, pools of a token (no cap)

```sql
-- P1
SELECT pool_id, kind, token, quote_token, currency0, currency1, fee, tick_spacing, hooks, venue
FROM pools WHERE pool_id = {pool} ORDER BY ver DESC LIMIT 1

-- P2 (all kinds; the application cap of 8 is removed, REF-07)
SELECT pool_id, kind, currency0, currency1, fee, tick_spacing, hooks, quote_token, venue
FROM pools_by_token
WHERE token = {token}
ORDER BY pool_id, ver DESC
LIMIT 1 BY pool_id
LIMIT 200
```

P2 replaces the old `v2_pairs` and `pools` scans by token (QRY-10, T3 and T5 of the audit, up to 5,000 rows a call).

### QR1. Current dollar rates

```sql
SELECT hex(quote_token) AS j_quote, argMax(usd_per_unit, minute) AS usd_per_unit,
       toUnixTimestamp(max(minute)) AS as_of
FROM quote_prices_1m
WHERE minute >= now() - INTERVAL 15 MINUTE
GROUP BY quote_token
```

### K1. Where did the fold stop

```sql
SELECT toString(block_number) AS j_block, hex(block_hash) AS j_hash, fork_epoch
FROM checkpoints WHERE lane = 'ingest' ORDER BY seq DESC, written_at DESC LIMIT 1
```

### K2 (= B1 columns) and K12 (new). Boot: the active set; lazy token lookup

```sql
-- K2
SELECT {STATE_SELECT} FROM token_board FINAL WHERE last_activity_time >= now() - INTERVAL 7 DAY

-- K12: tokens of a window that are not in the hot set (batched, one read per window)
SELECT hex(token) AS j_token, toString(launch_block) AS j_lb, launch_log_index,
       toUnixTimestamp(launch_time) AS j_lt, hex(curve) AS j_curve, hex(quote_token) AS j_quote,
       launchpad, hex(creator) AS j_creator, toUInt8(asset_kind) AS asset_kind,
       toUInt8(launch_kind) AS launch_kind, toString(graduation_threshold_raw) AS j_thr
FROM tokens
WHERE token IN ({tokens})
ORDER BY token, ver DESC
LIMIT 1 BY token
```

### K3. The holder ledger of one token (first touch)

```sql
SELECT hex(holder) AS j_holder, toString(sum(delta_raw)) AS j_balance_raw
FROM balances WHERE token = {token}
GROUP BY holder HAVING sum(delta_raw) != 0
```

For a token whose ledger exceeds `ST_EVM_FOLD_MAX_LEDGER_ENTRIES` (5 M) the fold must not load it (DES-17).

### K4. Rows written per table in a block range; K10. Did the window in doubt write its balances

```sql
-- K4
SELECT table_name, sum(rows) AS rows FROM ingest_log
WHERE window_start >= {b} AND window_start < {b} + 100000 GROUP BY table_name

-- K10
SELECT toString(window_end) AS j_e FROM ingest_log
WHERE window_start = {b} AND table_name = 'balances' AND fork_epoch = {epoch}
```

### K5. Recount of one token from its trades (sampler, reorganisation repair)

```sql
SELECT count() AS trades, countIf(side = 'buy') AS buys,
       sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
       max(price_raw) AS ath_price_raw,
       argMax(price_raw, (block_number, log_index)) AS last_price_raw
FROM trades WHERE token = {token}
```

### K6. The hash ring

```sql
SELECT toString(number) AS j_n, hex(hash) AS j_h FROM blocks ORDER BY number DESC LIMIT 64
```

### K7 and K8 (changed). Boot: hot-set tokens and pools

Robinhood's K7 and K8 read every row of `tokens FINAL` and `pools FINAL`. BNB loads the board's tokens and their pools; the rest is read lazily by K12 and K11.

```sql
-- K7
SELECT hex(token) AS j_token, toString(launch_block) AS j_lb, launch_log_index,
       toUnixTimestamp(launch_time) AS j_lt, hex(curve) AS j_curve, hex(quote_token) AS j_quote,
       launchpad, hex(creator) AS j_creator, toUInt8(asset_kind) AS asset_kind,
       toUInt8(launch_kind) AS launch_kind, toString(graduation_threshold_raw) AS j_thr
FROM tokens
WHERE token IN (SELECT token FROM token_board FINAL WHERE last_activity_time >= now() - INTERVAL 7 DAY)
ORDER BY token, ver DESC LIMIT 1 BY token

-- K8
SELECT hex(pool_id) AS j_id, toUInt8(kind) AS kind, hex(currency0) AS j_c0, hex(currency1) AS j_c1,
       hex(hooks) AS j_hooks, hex(token) AS j_token, hex(quote_token) AS j_quote, venue,
       toString(init_block) AS j_ib, init_log_index
FROM pools_by_token
WHERE token IN (SELECT token FROM token_board FINAL WHERE last_activity_time >= now() - INTERVAL 7 DAY)
ORDER BY init_block, init_log_index
```

100 k random keys over 58 k to 117 k granules touch about two thirds of the table (ESTIMATE), so IO is similar to a whole-table read (10 to 20 M rows, 2 GB); the gain is memory: the process keeps about 300 k tokens (1 GiB) instead of 15 to 30 M (45 to 90 GiB). Streamed, once per start.

### K9. Boot: the newest rate of every quote asset (bounded)

```sql
SELECT hex(quote_token) AS j_q, toUnixTimestamp(max(minute)) AS j_m, argMax(usd_per_unit, minute) AS usd_per_unit
FROM quote_prices_1m
WHERE source = 'onchain' AND minute >= now() - INTERVAL 7 DAY
GROUP BY quote_token
```

A quote with no rate in 7 days is unpriced (unknown), not read from older history.

### K11. Pool misses of one window (new)

```sql
SELECT hex(pool_id) AS j_id, toUInt8(kind) AS kind, hex(currency0) AS j_c0, hex(currency1) AS j_c1,
       hex(hooks) AS j_hooks, hex(token) AS j_token, hex(quote_token) AS j_quote, venue,
       toString(init_block) AS j_ib, init_log_index
FROM pools
WHERE pool_id IN ({pools})
ORDER BY pool_id, ver DESC
LIMIT 1 BY pool_id
```

Called once per window, only when the window holds a swap-topic log from an address that is not in the hot set and not in the negative cache. A negative answer is cached for 24 h.

---

## 5. Write statements per window

Each carries `insert_deduplication_token`, `deduplicate_blocks_in_dependent_materialized_views = 1`, `async_insert = 0`; empty slices send nothing.

```sql
INSERT INTO blocks (number, block_time, hash, tx_count, log_count, gas_used, base_fee_wei, l1_block_number,
                    gas_limit, total_log_count, total_log_count_known, block_ms, block_ms_known) VALUES ...;
INSERT INTO raw_transactions (...) VALUES ...;     -- relevant transactions only
INSERT INTO raw_logs (...) VALUES ...;             -- selected logs only
INSERT INTO tokens (...) VALUES ...;               -- feeds tokens_by_creator
INSERT INTO pools (...) VALUES ...;                -- feeds pools_by_token
INSERT INTO quote_prices_1m (...) VALUES ...;      -- minutes that closed in the window
INSERT INTO token_events (...) VALUES ...;
INSERT INTO trades (...) VALUES ...;               -- feeds candles_1m, candles_1h, token_trader_stats
INSERT INTO balances (token, holder, delta_raw, last_block, transfers) VALUES ...;
INSERT INTO token_state (...) VALUES ...;          -- feeds token_board
INSERT INTO cohort_members (...) VALUES ...;       -- when a detector decided
INSERT INTO ingest_log (window_start, window_end, fork_epoch, table_name, rows, written_at,
                        selection_version, decoder_version, router_list_version) VALUES ...;
INSERT INTO checkpoints (lane, seq, block_number, block_hash, fork_epoch, written_at) VALUES ('ingest', {end}, {end}, ..., {epoch}, now64(3));
```

`token_meta` (and so `token_search`) is written only by the enrichment worker, with its own tokens (`token_meta:<ver>:<first token>:<row count>`).

---

## 6. Old Robinhood-derived reads dropped

| Dropped | Why |
|---|---|
| `/pulse` and `/board` over trades | B1 on `token_board` |
| `tok_lite`, `mir`, `image_mirror` scans for one token | T1, B2 (image fields are columns of `token_meta`) |
| Holder snapshot tables (`holders`, `token_holders`), `wallet_cohorts` | HO1 on `balances`; CM1 |
| Candle fallback and `trader_daily` fallback over raw trades | C1 and TT1 on views with no TTL |
| `derived_populated` | views exist from day one |
| `v2_pairs`, `pools` scans by token, `trades_secondary` | P2 on `pools_by_token` |
| Boot reads B1..B10 of the audit (19 kinds) | K1, K2, K6, K7, K8, K9, K10 and lazy K11, K12, T2, K3 |

---

## 7. Benchmark plan (L18), for the task that follows B04

1. Data: a bounded real load of whole quarters (disk, DES-02) **plus** a synthetic token of 100 M trades, 10 M traders and 8 M holder rows, and a synthetic 100-token registry slice with 15 M rows in `tokens`.
2. Keys: median, p99, p99.9 and busiest by lifetime trades, picked by rank from the loaded data (Robinhood's first set had a busiest token of 6,333 trades and said nothing about heavy keys).
3. Record per statement: rows read, rows returned, bytes, parts and granules selected, wall, CPU, memory, warm and cold, part count at the time, ClickHouse version, the exact text cut from the Rust source by script. Use an aggregate that must read rows (`count()` alone is answered from the index).
4. Run before and after `OPTIMIZE` of closed quarters, and once with the fold writing at the live rate.
5. Pass criteria: the targets of `REQUIREMENTS.md` 9.1 for every statement except HO1, TT1, K3 on the synthetic token, which decide OD-3.

---

## 8. Mapping to `read_v3.rs` (what changes in the code)

| Statement | Function in `read_v3.rs` (origin/feat/bnb-v3) | Change |
|---|---|---|
| B1 | `board_sql` (648) | none; optional OD-1 clause |
| B2, T1, T2, D2, CM1, QR1, K1 | `meta_sql`, `identity_sql`, `state_sql`, `states_sql`, `cohorts_sql`, `RATES_SQL`, `CHECKPOINT_SQL` | none |
| H2 | `windows_sql` (733) | none |
| TP1..TP3 | `tape_sql` (2345) | add the window clause for TP1a (caller passes `from`) |
| C1, C2, C2U, C3 | `candles_sql` (2656) | none; the table is chosen by `CandleStore::for_resolution` |
| HO1 | `holders_sql` (823), `chain_custodians` (808) | custodians from the chain profile (BNB v4 manager, Infinity managers, Flap portal) |
| HO2, TT1, EB2 | `trader_stats_sql`, `top_traders_sql`, `balances_sql` | none |
| EB1 | `early_buyers_sql` (920) | add the EB1a window |
| D1 | `creator_tokens_sql`, `creator_total_sql` | none |
| S1 | `search_sql` (1013) | **rewritten on `token_search`**; `search_facts_sql` (S3) unchanged |
| M1 | `marks_sql` (2903) | none |
| P1, P2 | trading path `adapters.rs` (`POOL_BY_ID_SQL`, `POOLS_OF_TOKEN_SQL`) | P2 reads `pools_by_token` with no kind or count cap |
| K2..K12 | `foldv3/fold.rs load_boot`, `run.rs`, `commit.rs` | K7, K8 hot set; add K11, K12 |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DES-16 | TP3 (one wallet's tape) on the busiest tokens: the bloom on `trader` kept 10 percent of granules for a light wallet on the synthetic 1.06 M-trade token, so a 60 M-trade token reads up to 6 M rows. No caller exists today (04k P5 kept the capability) | med | section 3 TP3, MEASURED (synthetic) 113,152 rows, 37 ms, 18 parts |
| DES-17 | A token with more holder rows than the fold's ledger cap (5 M entries) cannot be loaded by K3 and its holder count cannot be kept incrementally (a count of positive balances needs the old balance). Its `holders`, `top10_raw` and creator share must be `ledger_ok = 0` (unknown) or refreshed by a low-rate SQL recount | high | section 3 K3; `config.rs` `DEFAULT_MAX_LEDGER_ENTRIES = 5_000_000`; DATA_MODEL 4.4 |
| DES-18 | K7 and K8 still read about two thirds of `tokens` and `pools_by_token` at boot (10 to 20 M rows) because the hot set is a random subset of keys. The saving is memory, not IO; a boot of 3 to 6 s per read is paid at every deploy (about 2 a day) | low | section 4, K7 |
| DES-19 | `read_v3.rs chain_custodians()` returns Robinhood's v4 `PoolManager` and Flap portal; HO1 on BNB would count Pancake Infinity and Uniswap v4 managers as holders | high | `read_v3.rs:808-820`; B06-01 |
| DES-20 | The expected-read numbers for the busiest token assume 34 parts and 8 M holders; both are assumptions until a real load exists (CEN-13) | med | section 2 |
