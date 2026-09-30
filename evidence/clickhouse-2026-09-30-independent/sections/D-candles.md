# D. CANDLE pipeline

Scope: read-only trace of solana-terminal at `origin/main` = `99a7270df` (tree extracted to `$SRC`) and the current `trenchers_fe` checkout (HEAD/branch recorded in D.3). Every claim carries a `path:line` citation. Prior evidence docs (`audit-ingestion.md`, `audit-readpath.md`) were used as a map only; each reused claim is marked **verified** or **differs** in D.6.

## D.1 Materialized views and target tables (migrations/clickhouse)

### D.1.1 Migration history of `pulse.candles_1s` / `candles_1s_mv`

| Migration | What it does to the candle chain | Cite |
|---|---|---|
| 0009 | CREATE `pulse.candles_1s` (AggregatingMergeTree) + `candles_1s_mv` FROM `pulse.trades`; price = reserve ratio; gated by `TERMINAL_CANDLE_MV` | `migrations/clickhouse/0009_candles.sql:30-88` |
| 0015 | CREATE `pulse.candles_1m` + `candles_1m_mv` FROM `pulse.candles_1s` (cascade with `-MergeState`) | `migrations/clickhouse/0015_candles_1m.sql:35-82` |
| 0016 | ALTER candles_1s `ttl_only_drop_parts=1`, re-attach `TTL ts + 30 DAY DELETE` metadata-only | `0016_candles_ttl_repair.sql:26-30` |
| 0024 | MODIFY QUERY: `vol_token` scaled by `token_decimals` (0 -> 6) | `0024_candle_mv_token_decimals.sql:47-77` |
| 0030 | MODIFY QUERY: AMM price uses `real_sol_reserves + virtual_sol_reserves` | `0030_candle_mv_pumpswap_price.sql:19-49` |
| 0031 | MODIFY QUERY: venue-aware decimals (boop/moonit/heaven divisor 1.0; 9-dec default for boop/daos_fun/printr/moonit/heaven) | `0031_candle_mv_effective_decimals.sql:21-55` |
| 0039 | MODIFY QUERY: `ord = (slot*2^30 + hash30(signature), event_index)` gated on `block_time >= __CANDLE_ORD_CUTOVER__` | `0039_candle_mv_deterministic_ord.sql:150-187` |
| 0053 | ALTER `candles_1m` TTL 30 -> **365 DAY** DELETE (metadata only) | `0053_candles_1m_year_retention.sql:52-54` |
| 0100 | ADD `seed_version`, `source_watermark` to `pulse.candles_1m_backfill_ledger` (applied by `candle_backfill::run`, not by ensure_schema) | `0100_candles_1m_ledger_seed_version.sql:39-56` |
| 0101 | MODIFY QUERY: 10x exec-price guard substitutes fill price; dust rows excluded from OHLC via `argMinIfState/argMaxIfState`, `high=max(if(is_dust,0,p))`, `low=min(if(is_dust,inf,p))` | `0101_candle_mv_exec_price_guard.sql:146-219` |
| 0104 | CREATE `pulse.candle_day_trust` (ReplacingMergeTree(version), ORDER BY (rung, day), no TTL) | `0104_candle_day_trust.sql:55-87` |
| 0105 | CREATE `pulse.candle_repair_queue` (ReplacingMergeTree(ver) ORDER BY (day, mint), TTL day+400d) + `pulse.candle_repair_owner` | `0105_candle_repair_queue.sql:53-108` |
| 0121 | ADD `pre_price_sol`, `post_price_sol`, `ohlc_side_pool` to `pulse.trades` (+`trades_recent`) | `0121_trades_pool_price.sql:67-75` |
| 0122 | MODIFY QUERY: "true open" = pre-fill price (`open_price`), close = post-fill price; guard becomes quarantine (`ohlc_eligible`) | `0122_candle_mv_true_open.sql:101-169` |
| 0123 | CREATE OR REPLACE VIEW `pulse.trades_ohlc` (audit view, plain VIEW over pulse.trades) | `0123_trades_ohlc_audit_view.sql:39-83` |
| 0124 | ADD `tx_index UInt32 DEFAULT 4294967295` to `pulse.trades` (+`trades_recent`) | `0124_trades_tx_index.sql:59-63` |
| 0125 | MODIFY QUERY: in-slot tie-break by `tx_index` when `slot >= __CANDLE_TX_ORDER_FROM_SLOT__` | `0125_candle_mv_tx_order.sql:69-138` |
| 0126 | ADD `ohlc_main UInt8 DEFAULT 2` to `pulse.trades` (+`trades_recent`) | `0126_trades_ohlc_main.sql:48-52` |
| **0127** | **MODIFY QUERY (LATEST): `ohlc_eligible` gains `AND ohlc_main != 0`** | `0127_candle_mv_main_pool.sql:44-113` |
| 0128 | CREATE OR REPLACE VIEW `pulse.trades_ohlc` with 0127's term + `not_main_pool` reject reason | `0128_trades_ohlc_audit_view_main_pool.sql:24-69` |

Boot application order (all `ALTER ... MODIFY QUERY` are whole-query replacements, so the LAST applied wins): 0009 -> 0024 -> 0030 -> 0031 (`crates/st-indexer/src/persistence/clickhouse.rs:10076-10125`), then 0039 -> 0101 -> 0122 -> 0125 -> 0127 (`clickhouse.rs:10135-10195`), each with `__CANDLE_ORD_CUTOVER__` substituted by `candle_ord_cutover()` (`clickhouse.rs:6376-6399,6432-6434,6461-6467`) and 0125/0127 additionally with `__CANDLE_TX_ORDER_FROM_SLOT__` from the durable pin in `pulse.ingest_pins` (`clickhouse.rs:10170-10195`). The whole block is gated by `candle_mv_enabled()` = `TERMINAL_CANDLE_MV` not in {0,false,no,off}, **default ON** (`clickhouse.rs:8670-8678`). 0123 then 0128 are applied warn-and-continue (`clickhouse.rs:9741-9752`). 0104/0105 are applied in a retried-DDL list (`clickhouse.rs:11201-11202`).

Prod values (`k8s/frankfurt/apps/st-indexerd.yaml`): `CANDLE_ORD_CUTOVER="2026-08-25 00:00:00"` (line 1101-1102); `TERMINAL_CANDLE_MV` is NOT set (defaults ON; comment at line 631); `CANDLE_TX_ORDER_FROM_SLOT` NOT set (line grep: absent), so the pin is auto-proposed: default ON, "pin CANDLE_TX_ORDER_AUTO_MARGIN_SLOTS above the newest stored slot" (`clickhouse.rs:6028-6112`). Effective pin value in prod: **UNKNOWN from code** (lives in `pulse.ingest_pins`).

Formula versioning: `CANDLE_FORMULA_VERSION = 127` (`crates/st-indexer/src/terminal/mod.rs:1449`); `CANDLE_ORD_ONLY_MV_DEFINITIONS = &[125]` (`mod.rs:1462`); `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX = 1_794_096_000` = 2026-11-08 00:00 UTC (`mod.rs:1479`); `CANDLE_FORMULA_SEED_VERSION = 3` (`mod.rs:1498`). Note the effective instant is in the FUTURE relative to 2026-09-30: cascade days between the real 0127 deploy and 2026-11-08 are "only left untrusted (served as today, inside the legacy window)" (`mod.rs:1470-1476`).

### D.1.2 LATEST effective `candles_1s_mv` body (0127), verbatim

`migrations/clickhouse/0127_candle_mv_main_pool.sql:44-113`:

```sql
ALTER TABLE pulse.candles_1s_mv
MODIFY QUERY
SELECT
    mint,
    toStartOfSecond(block_time) AS ts,
    CAST(argMinIfState(open_price, ord, ohlc_eligible) AS AggregateFunction(argMin, Float64,
        Tuple(UInt64, Int32))) AS open,
    max(if(ohlc_eligible, greatest(open_price, price_sol), 0.)) AS high,
    min(if(ohlc_eligible, least(open_price, price_sol), inf)) AS low,
    CAST(argMaxIfState(price_sol, ord, ohlc_eligible) AS AggregateFunction(argMax, Float64,
        Tuple(UInt64, Int32))) AS close,
    sum(vol_sol) AS vol_sol,
    sum(vol_token) AS vol_token,
    count() AS trades,
    countIf(is_buy) AS buys,
    countIf(NOT is_buy) AS sells
FROM
(
    SELECT
        mint,
        block_time,
        (if(block_time >= toDateTime64('__CANDLE_ORD_CUTOVER__', 3, 'UTC'), slot * 1073741824 +
            if(slot >= __CANDLE_TX_ORDER_FROM_SLOT__ AND tx_index < 1073741824, tx_index,
            bitAnd(cityHash64(signature), 1073741823)), slot), event_index) AS ord,
        multiIf(post_price_sol > 0, post_price_sol, ix_name IN ('pumpswap_buy', 'pumpswap_sell') AND
            virtual_token_reserves = 0 AND real_token_reserves > 0 AND if(side = 'buy',
            real_token_reserves > token_amount_raw, real_sol_reserves + virtual_sol_reserves >
            sol_amount_lamports), (real_sol_reserves + virtual_sol_reserves + if(side = 'buy', 1., -1.)
            * sol_amount_lamports) / (real_token_reserves + if(side = 'buy', -1., 1.) *
            token_amount_raw) * pow(10, if(token_decimals = 0, if(venue IN ('boop', 'daos_fun',
            'printr', 'moonit', 'heaven'), 9, 6), token_decimals)) / 1e9, if(virtual_token_reserves > 0,
            virtual_sol_reserves / (virtual_token_reserves * if(venue IN ('boop', 'moonit', 'heaven'),
            1.0, 1000.0)), if(real_token_reserves > 0, (real_sol_reserves + virtual_sol_reserves) /
            real_token_reserves * pow(10, if(token_decimals = 0, if(venue IN ('boop', 'daos_fun',
            'printr', 'moonit', 'heaven'), 9, 6), token_decimals)) / 1e9, 0.0))) AS price_sol,
        multiIf(pre_price_sol > 0, pre_price_sol, venue = 'pump.fun' AND virtual_token_reserves > 0
            AND is_mayhem = 0 AND if(side = 'buy', virtual_sol_reserves > sol_amount_lamports,
            virtual_token_reserves > token_amount_raw), (virtual_sol_reserves + if(side = 'buy', -1.,
            1.) * sol_amount_lamports) / ((virtual_token_reserves + if(side = 'buy', 1., -1.) *
            token_amount_raw) * 1000.0), post_price_sol > 0, post_price_sol, if(virtual_token_reserves >
            0, virtual_sol_reserves / (virtual_token_reserves * if(venue IN ('boop', 'moonit',
            'heaven'), 1.0, 1000.0)), if(real_token_reserves > 0, (real_sol_reserves +
            virtual_sol_reserves) / real_token_reserves * pow(10, if(token_decimals = 0, if(venue IN
            ('boop', 'daos_fun', 'printr', 'moonit', 'heaven'), 9, 6), token_decimals)) / 1e9, 0.0))) AS open_price,
        (ix_name IN ('pumpswap_buy', 'pumpswap_sell', 'cpmm_buy', 'cpmm_sell', 'damm_v2_buy',
            'damm_v2_sell') AND if(side = 'buy', if(virtual_token_reserves = 0, real_sol_reserves +
            virtual_sol_reserves, real_sol_reserves) < sol_amount_lamports + 100000000,
            if(virtual_token_reserves = 0, real_sol_reserves + virtual_sol_reserves, real_sol_reserves)
            < 100000000)) AS is_dust,
        NOT is_dust AND ohlc_side_pool = 0 AND NOT (if(ix_name IN ('pumpswap_buy', 'pumpswap_sell',
            'cpmm_buy', 'cpmm_sell', 'damm_v2_buy', 'damm_v2_sell', 'dbc_buy', 'dbc_sell') AND
            token_decimals > 0 AND token_amount_raw > 0 AND sol_amount_lamports > 0,
            (sol_amount_lamports / 1e9) / (token_amount_raw / pow(10, token_decimals)), 0.0) > 0 AND
            (greatest(open_price, price_sol) > if(ix_name IN ('pumpswap_buy', 'pumpswap_sell',
            'cpmm_buy', 'cpmm_sell', 'damm_v2_buy', 'damm_v2_sell', 'dbc_buy', 'dbc_sell') AND
            token_decimals > 0 AND token_amount_raw > 0 AND sol_amount_lamports > 0,
            (sol_amount_lamports / 1e9) / (token_amount_raw / pow(10, token_decimals)), 0.0) * 10 OR
            least(open_price, price_sol) * 10 < if(ix_name IN ('pumpswap_buy', 'pumpswap_sell',
            'cpmm_buy', 'cpmm_sell', 'damm_v2_buy', 'damm_v2_sell', 'dbc_buy', 'dbc_sell') AND
            token_decimals > 0 AND token_amount_raw > 0 AND sol_amount_lamports > 0,
            (sol_amount_lamports / 1e9) / (token_amount_raw / pow(10, token_decimals)), 0.0))) AND
            isFinite(open_price) AND open_price > 0 AND ohlc_main != 0 AS ohlc_eligible,
        sol_amount_lamports / 1e9 AS vol_sol,
        token_amount_raw / pow(10, if(token_decimals = 0, if(venue IN ('boop', 'daos_fun', 'printr',
            'moonit', 'heaven'), 9, 6), token_decimals)) AS vol_token,
        side = 'buy' AS is_buy
    FROM pulse.trades
)
WHERE isFinite(price_sol) AND price_sol > 0
GROUP BY mint, ts;
```

Summary of the latest body:

- **Source**: `pulse.trades` (raw, NOT `FINAL`; the MV is an insert trigger, so duplicate inserts double-fold sums and counts: `0105_candle_repair_queue.sql:6-13`, `0100_candles_1m_ledger_seed_version.sql:5-17`).
- **Bucket**: `toStartOfSecond(block_time)`; grouped by `(mint, ts)`. Multiple pools of one mint fold into one series (0126/0127 rationale: `0126_trades_ohlc_main.sql:4-11`).
- **Price expression** (`price_sol`, the post-fill price used for close and for the row gate): parser-stated `post_price_sol` when >0; else a PumpSwap pre-reserve rolled forward by the fill's legs; else the reserve ratio (virtual branch divisor 1.0 for boop/moonit/heaven, else 1000.0; real branch scaled by effective decimals /1e9). `open_price` (pre-fill): `pre_price_sol` when >0; else pump.fun curve (non-mayhem) reserves minus own legs; else `post_price_sol`; else the reserve ratio.
- **Decimals handling**: `token_decimals = 0` means unknown; default 9 for venue IN ('boop','daos_fun','printr','moonit','heaven'), else 6 (`0031:4-9`). No lookup against a mint-decimals dimension inside the MV.
- **Eligibility predicate (row gate, WHERE)**: `isFinite(price_sol) AND price_sol > 0` -- rows failing this create no candle at all and lose their volume.
- **OHLC eligibility (`ohlc_eligible`)**: `NOT is_dust AND ohlc_side_pool = 0 AND NOT (10x exec-vs-pool disagreement on pumpswap/cpmm/damm_v2/dbc with token_decimals>0) AND isFinite(open_price) AND open_price > 0 AND ohlc_main != 0`. Ineligible rows keep volume/counts but are excluded from open/high/low/close. A bucket with no eligible fill stores EMPTY open/close state, `high = 0`, `low = +inf` (`0122:55-59`, `0101:98-107`); the reader carries the previous close into it (`candles::carry_unpriced_bars`, `0127:22-24`).
- **Order key**: `ord = (if(block_time >= CUTOVER, slot*2^30 + if(slot >= PIN AND tx_index < 2^30, tx_index, hash30(signature)), slot), event_index)`. Prod CUTOVER = 2026-08-25 00:00:00 (`st-indexerd.yaml:1101-1102`). Pre-cutover rows keep `(slot, event_index)` which collides for 93% of trades (`0039:12-19`).

### D.1.3 Target table DDL: `pulse.candles_1s` (0009 + 0016)

`migrations/clickhouse/0009_candles.sql:30-48`:

```sql
CREATE TABLE IF NOT EXISTS pulse.candles_1s
(
    mint        String,
    ts          DateTime CODEC(DoubleDelta, ZSTD),
    open        AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)),
    high        SimpleAggregateFunction(max, Float64),
    low         SimpleAggregateFunction(min, Float64),
    close       AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
    vol_sol     SimpleAggregateFunction(sum, Float64),
    vol_token   SimpleAggregateFunction(sum, Float64),
    trades      SimpleAggregateFunction(sum, UInt64),
    buys        SimpleAggregateFunction(sum, UInt64),
    sells       SimpleAggregateFunction(sum, UInt64)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMMDD(ts)
ORDER BY (mint, ts)
TTL ts + INTERVAL 30 DAY DELETE
SETTINGS index_granularity = 8192;
```

plus 0016 (`0016_candles_ttl_repair.sql:26-30`): `ALTER TABLE pulse.candles_1s MODIFY SETTING ttl_only_drop_parts = 1;` and `MODIFY TTL ts + INTERVAL 30 DAY DELETE SETTINGS materialize_ttl_after_modify = 0`. The boot path parametrises the TTL days via `candles_1s_ttl_ddl(stmt, ttl_days)` (`clickhouse.rs:8660-8665`); the env knob driving `ttl_days` is checked in D.2 (see `TERMINAL_CANDLE_1S_TTL_DAYS` if present, else UNKNOWN). Codecs: only `ts` has an explicit codec (`DoubleDelta, ZSTD`); `mint` and the aggregate columns use the server default. No `mint`-first ordering issue here: ORDER BY is already `(mint, ts)`.

### D.1.4 `pulse.candles_1m` + `candles_1m_mv` (0015 + 0053), verbatim -- the cascade

`migrations/clickhouse/0015_candles_1m.sql:35-82`:

```sql
CREATE TABLE IF NOT EXISTS pulse.candles_1m
(
    mint        String,
    ts          DateTime CODEC(DoubleDelta, ZSTD),
    open        AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)),
    high        SimpleAggregateFunction(max, Float64),
    low         SimpleAggregateFunction(min, Float64),
    close       AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
    vol_sol     SimpleAggregateFunction(sum, Float64),
    vol_token   SimpleAggregateFunction(sum, Float64),
    trades      SimpleAggregateFunction(sum, UInt64),
    buys        SimpleAggregateFunction(sum, UInt64),
    sells       SimpleAggregateFunction(sum, UInt64)
)
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMMDD(ts)
ORDER BY (mint, ts)
TTL ts + INTERVAL 30 DAY DELETE
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1;

CREATE MATERIALIZED VIEW IF NOT EXISTS pulse.candles_1m_mv
TO pulse.candles_1m
AS
SELECT
    mint,
    bucket AS ts,
    argMinMergeState(open) AS open,
    max(high) AS high,
    min(low) AS low,
    argMaxMergeState(close) AS close,
    sum(vol_sol) AS vol_sol,
    sum(vol_token) AS vol_token,
    sum(trades) AS trades,
    sum(buys) AS buys,
    sum(sells) AS sells
FROM
(
    SELECT
        mint,
        toStartOfInterval(ts, INTERVAL 1 MINUTE) AS bucket,
        open, high, low, close, vol_sol, vol_token, trades, buys, sells
    FROM pulse.candles_1s
)
GROUP BY mint, bucket;
```

0053 then: `ALTER TABLE pulse.candles_1m MODIFY TTL ts + INTERVAL 365 DAY DELETE SETTINGS materialize_ttl_after_modify = 0;` (`0053:52-54`). `candles_1m_mv` has never been modified after 0015 (every later migration says "candles_1m_mv needs no change: it cascades": `0039:146-148`, `0101:140`, `0122:92`, `0125:62-63`, `0127:36-37`). The 1m rung fires on every insert BLOCK into `candles_1s` (the 1s MV's own writes), never on merges (`0015:55-58,20-22`).

### D.1.5 Are there `candles_5m` / `candles_15m` / `candles_1h` tables?

**No.** `grep -rn -E "candles_(5m|15m|1h|4h|1d)" migrations/clickhouse/` returns nothing; the only `pulse.candles_*` identifiers in migrations+crates are `candles_1s`, `candles_1m`, `candles_1s_mv`, `candles_1m_mv`, `candles_1m_backfill_ledger`, `candles_1m_backfill_null`, `candles_1m_backfill_mv` (grep over `$SRC/migrations/clickhouse` and `$SRC/crates`). Coarser resolutions are folded at READ time by `toStartOfInterval` over the chosen rung (0009 header: `0009_candles.sql:6-9`; 0053: "the read path picks the rung", `0053:24-25`). The exact read-time fold is in D.2.

### D.1.6 `pulse.trades_ohlc` audit view (0123 -> 0128)

A **plain VIEW** (stores nothing; reads `pulse.trades` when queried; "No materialized view may read it"; `0123:34-37`). It projects, per trade row: `price_sol`, `open_price`, `is_dust`, `ohlc_eligible` with the SAME expressions as the MV (pinned by a test, `0123:8-9`), plus `reject_reason IN ('', 'unpriced', 'side_pool', 'dust', 'not_main_pool', 'exec_disagree')`, `ohlc_main`, and `price_source IN ('parser','reserves_and_legs','reserves')` (`0128_trades_ohlc_audit_view_main_pool.sql:24-69`, esp. lines 60-69). 0128 replaces 0123 in place (`CREATE OR REPLACE`) and is applied right after it at boot (`clickhouse.rs:9741-9752`). Cost note in the migration: "always bound it by mint and time" (`0123:35`); on a slot-ordered `pulse.trades` such a bound query is still a bloom-filter scan (see section on trades in other sections).

### D.1.7 Related candle-derived tables touched by other migrations (for completeness)

- `pulse.mint_price_summary` (0038) is fed from `candles_1s` days ("Folds every candles_1s day into pulse.mint_price_summary", `st-indexerd.yaml:769`) -- outside this section.
- `pulse.candles_1m_backfill_ledger`, `candles_1m_backfill_null`, `candles_1m_backfill_mv` are created by `candle_backfill.rs` at run time, not by numbered migrations except 0100's ALTER (`0100:39-44`). Covered in D.4.
