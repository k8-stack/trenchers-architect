# QUERY DESIGN

| Field | Value |
|---|---|
| Purpose | Map every Base product read (Q01 to Q28) to the statement that serves it in `read_v3.rs` (and the trading statements in `st-api`), the table, the key prefix used, the expected rows read at Base volume, the latency need, and whether it meets it. Flag statements that will be slow on Base, with a fix |
| Summary | 17 of 28 reads meet their need as written, on a key prefix, reading about 1 k to 50 k rows (ESTIMATE). 7 meet on time but have a defect (board stage rule, memory of holders and top traders on the busiest token, early-buyer cap, search ranking, checkpoint read, trader tape index size). 4 fail on Base as written: chart marks on the busiest token with a wide window (Q15), dev tokens for a contract creator (Q21), and the two trading reads Q24 and Q25, which read `robinhood.` and only v4 pools. Each has a fix in section 4. No statement needs a new table or a new sort key |
| Status | COMPLETE (design; every row count is an ESTIMATE from layout, scaled from Robinhood FIX9 MEASURED numbers; nothing has run on Base data) |
| Owner session | Phase 4 schema design agent (sub-session of the main orchestrator) |
| Last updated | 2026-11-25 |
| Sources | `crates/st-indexerd-evm/src/read_v3.rs`, `crates/st-evm-core/src/robinhood_sql.rs`, `crates/st-indexerd-evm/src/candles.rs` on `origin/feat/base-v3`; design/REQUIREMENTS.md section 1.2; design/PHYSICAL_SCHEMA_DESIGN.md; Robinhood `review/FIX9-slow-queries.md` and `04g-query-design-and-mapping.md` |
| Open questions | Section 7 |
| Next actions | Statement owners apply section 4; run BM-1, BM-2, BM-7, BM-8 (PHYSICAL_SCHEMA_DESIGN.md section 10) on the first loaded data |

Labels: MEASURED (Robinhood FIX9 or a Base measurement), ESTIMATE (formula given), CODE. Formula (playbook): rows read = (parts holding the key) x (rows per granule) + (the key's own rows).

## 1. The answer

| Verdict | Reads |
|---|---|
| Meets its need as written (17) | Q02, Q03, Q04, Q05, Q06, Q07, Q08, Q09, Q11, Q12, Q13, Q14 (with 0008 for null USD), Q17, Q20, Q22, Q26, Q28 (RPC, no database) |
| Meets on time, with a defect to fix (7) | Q01 (wrong stage rule, R-02), Q10 (index read about 86 MB on a one-year busiest token), Q16 and Q18 (memory on the busiest token), Q19 (cap too low for sniped launches), Q23 (ranking and one-letter prefix), Q27 (K1 needs an EXPLAIN check) |
| Fails on Base as written (4) | Q15 marks on the busiest token with a wide window, Q21 dev tokens for a contract creator, Q24 and Q25 trading reads (database name and v4 only) |

Base is not harder than Robinhood on the main paths: the trade rate is the same (20.5 a second against about 19, section 2), so the part counts and read floors transfer. Base is harder on one axis: the busiest token over a year is about 10 times bigger than Robinhood's busiest (73 M against 7 M trades, ESTIMATE), which hits only the statements that read a token's whole life (TT1, HO1, M1, bloom reads).

## 2. Constants used

| Symbol | Meaning | Median token | Busiest token | Label |
|---|---|---|---|---|
| P_T | Parts of `trades` holding the token | 1 | 15 to 55 in the open month, plus 1 per closed month the token traded in | ESTIMATE (Robinhood MEASURED 13 to 15 after month merge, 51 before; same insert cadence) |
| P_C | Parts of `candles_1m` / `candles_1h` holding the token | 1 | 5 to 30 / 2 to 10 | ESTIMATE |
| P_R | Parts of a small unpartitioned table (`tokens`, `token_state`, `token_meta`, `pools_by_token`) | 5 to 40 | 5 to 40 | ESTIMATE (all tokens are in every part's key range) |
| P_B | Large parts of `balances`, `token_trader_stats` | 2 to 5 | 2 to 5 | ESTIMATE |
| G | Granule: trades 512, candles 1024, balances 1024, trader stats 1024, state and registry 256, board 8192, prices 8192 | | | CODE |
| Trades of busiest token | 53 k to 160 k a day; one year 73 M (benchmark at 200 k a day) | | | MEASURED share (3 to 9 percent of 1.77 M swaps), ESTIMATE rows |
| Traders of busiest token | about 3 M after a year (4 percent of trades, Robinhood ratio 293 k / 7 M) | | | ESTIMATE |
| Holders of busiest token | 0.5 M to 2 M | | | ESTIMATE (S-09 SLOT) |

Latency budget proposed for every user-path statement (decision for the orchestrator, not a measurement): p99 warm under 250 ms and under 100 MB of memory, hard stop 10 s (`READ_MAX_EXECUTION_SECS`, CODE). Robinhood FIX9 measured every user statement between 5 ms and 241 ms warm (S1 42 to 45 ms, D2 30 to 36 ms, TT1 110 ms, M1 229 to 241 ms).

## 3. Read to statement map

"Fresh" is the oldest acceptable answer (REQUIREMENTS section 1.2). All statements are in `read_v3.rs` unless a file is named. Robinhood ids (04g) in brackets.

| # | Read | Statement (function, line) | Table | Key prefix used | Expected rows read at Base volume | Fresh | Meets? |
|---|---|---|---|---|---|---|---|
| Q01 | Board, 3 stages | `board_sql` [B1] 596 | `token_board FINAL` | none: whole table, filter on `last_activity_time` (granule 8192, by design) | live rows 30 k to 120 k (ESTIMATE: 7 days of active pools plus launches) x version duplicates 1 to 3 = 30 k to 360 k. Robinhood MEASURED 40 k to 46 k rows, 42 to 45 ms | 2 to 4 s | Time: yes (under 150 ms, ESTIMATE). Rule: NO. B1 stages are Robinhood's (graduated, about, new) and `new` means "any activity in 1 day", ordered by `launch_block`: on Base that lists the newest of about 3,000 pools a day, most with no trades. Replace by B1-Base (section 4.1) |
| Q02 | Card numbers (trades, volume, price, ATH) | same row, `STATE_SELECT` | `token_board` | none | 0 extra | 2 to 4 s | Yes |
| Q03 | Card 24 h volume | same row, `vol_usd_hourly` and `vol_hour` | `token_board` | none | 0 extra | 2 to 4 s | Yes. Unpriced share needs `unpriced_trades` (0007) |
| Q04 | Holders, top 10, creator share | same row (`holders`, `top10_raw`, `creator_balance_raw`, `ledger_ok`) | `token_board` | none | 0 extra | seconds | Yes. Old tokens need `balances_known` (0007) |
| Q05 | Sniper, bundler, insider shares | same row (`*_known`, `*_raw`) | `token_board` | none | 0 extra | seconds | Yes |
| Q06 | Token header | `state_sql` [T2] 657; `identity_sql` [T1] 642; `meta_sql` [B2] 629; plus Q07 and Q26 | `token_state`, `tokens`, `token_meta` | `token` (full) | 3 point reads x P_R x 256 = 3 x (1.3 k to 10 k) = 4 k to 30 k | 2 to 4 s | Yes (Robinhood MEASURED D2 30 to 36 ms for 100 tokens) |
| Q07 | Windows 1 m to 24 h | `windows_sql` [H2] 681 | `candles_1m` | `(token, quote_token, bucket >= now - 24 h)` | P_C x 1024 + at most 1,440 bars = 6.5 k to 32 k (a read crossing a month end touches two partitions: up to 2x) | up to 1 min | Yes |
| Q08 | Tape, newest 100 | `tape_sql` [TP1] 2293 | `trades` | `token`, read in reverse order | P_T x 512 + 100: median 612; busiest 7.8 k to 28 k. Robinhood MEASURED 13,839 rows 12 ms (13 parts), 37,888 rows 22 ms (48 parts) | 2 to 4 s | Yes |
| Q09 | Tape, older pages | `tape_sql` with `before` [TP2] | `trades` | `token`, then `(block_number, log_index) <` cursor | same as Q08 | n/a | Yes |
| Q10 | Tape of one trader | `tape_sql` with `trader` [TP3] | `trades` | `token`; trader by bloom `bf_trader` | Index read: a one-year busiest token has 143 k granules, about 86 MB of bloom (ESTIMATE). Data: false positives 1 percent x 143 k x 512 = 0.73 M rows, plus the trader's own rows. Robinhood MEASURED 362 k rows, 22 MiB on a 20 M-trade token | n/a (no caller) | Yes for tokens under 5 M trades. Busiest token: about 150 to 400 ms (ESTIMATE), BM-1 |
| Q11 | Bars 1 m to 30 m, quote units | `candles_sql` 2604, store `Minutes` | `candles_1m` | `(token, quote_token, bucket range)` | P_C x 1024 + up to 2,000 x (bar seconds / 60) rows: 30 m bars read at most 60 k one-minute rows. Total up to 105 k | seconds | Yes (ESTIMATE under 80 ms) |
| Q12 | Bars 1 h to 1 d | `candles_sql`, store `Hours` | `candles_1h` | same | P_C x 1024 + 2,000 = up to 22 k | seconds | Yes |
| Q13 | Bars 1 s to 30 s | `candles_sql`, store `Trades` | `trades` | `token`; time range by minmax `mm_time` | Trades in the window: 2,000 bars x 30 s = 16.7 h of the busiest token = 139 k trades at 200 k a day; 1 s bars = 33 min = 4.6 k trades. Plus P_T x 512 | seconds | Yes. Busiest 30 s case about 100 to 200 ms (ESTIMATE) |
| Q14 | Bars in USD, market cap, quote toggle | `candles_sql` quote `None` (USD arms) | `candles_1m`, `candles_1h`, `trades` | as Q11 to Q13 | as Q11 to Q13 | seconds | Yes, with 0008: today an all-unpriced bar returns `open_usd = 0`, a zero price |
| Q15 | Chart marks | `marks_sql` [M1] 2851 + `cohorts_sql` [CM1] 841 | `trades`; `cohort_members FINAL` | M1: `token`, trader bloom, time minmax. CM1: `token` | CM1: P_K x 1024 + members (tens to thousands). M1: Robinhood MEASURED 3.64 M rows, 229 to 241 ms for 21 wallets over 1-day buckets on the busiest token (7 M trades). Base busiest, whole year: about 10x = 36 M rows, 2.4 s (ESTIMATE) | seconds | CM1 yes. M1 NO on the busiest token with a wide window. Fix: S-M1 in section 4.5 |
| Q16 | Holders, top 100 | `holders_sql` [HO1] 771 | `balances`; subqueries on `tokens`, `pools_by_token` | `token` | All holder rows of the token (the order is by the sum): median tens, busiest 0.5 M to 2 M rows x 35 bytes = 18 to 70 MB. Robinhood MEASURED 198 k ledger rows | 15 s, cache 5 s | Time yes (about 100 to 400 ms, ESTIMATE). Memory: hash of every holder, about 0.4 to 1 GB at 2 M (437 bytes a row, Robinhood TT1 ratio). Fix: S-MEM, section 4.6 |
| Q17 | Holder buys, sells, cost | `trader_stats_sql` [HO2] 806 | `token_trader_stats` | `(token, trader IN)`, quote after | up to 100 wallets x P_B x 1024 = 0.2 M to 0.5 M worst; typical 10 k to 100 k (adjacent keys share granules) | 15 s | Yes (ESTIMATE under 60 ms) |
| Q18 | Top traders by realized profit | `top_traders_sql` [TT1] 821 | `token_trader_stats` | `(token, quote_token)` prefix on the token key | All trader rows of the token: median tens, busiest 3 M (ESTIMATE). Robinhood MEASURED 671 k rows, 110 ms, 128 MiB for 293 k traders | 15 s, cache 5 s | Time yes (about 0.5 s). Memory about 1.3 GB at 3 M (ESTIMATE). Fix: S-MEM |
| Q19 | Early buyers, first 100 | `early_buyers_sql` [EB1] 868 | `trades` | `token`, read in order, `side = 'buy'`, LIMIT 2,000 | months_traded x 512 + 2,000 x (1 / buy share 0.5) = 3 k to 8 k | immutable once full | Yes on rows. Defect: 2,000 buys may hold fewer than 100 distinct buyers when bots snipe (5.7 percent of swaps are ERC-4337 and one bot can buy in 10 consecutive blocks). Raise `EARLY_BUYS_READ` to 10,000 (reads at most 20 k rows, about 20 ms) |
| Q20 | Early buyers' balances | `balances_sql` [EB2] 852 | `balances` | `(token, holder IN)` | up to 100 x P_B x 1024 = 0.2 M to 0.5 M worst; typical 10 k to 100 k | 15 s | Yes |
| Q21 | Dev tokens, 30 newest + count | `creator_tokens_sql` [D1] 892; `creator_total_sql` 907 | `tokens_by_creator` | `creator` prefix; `ORDER BY launch_block DESC, token` (mixed direction vs key) | Ordinary creator: P_R x 256 + n = 1.3 k to 10 k + a few hundred. Contract creator (Flaunch zap, a factory, an Airlock; B-P13-03): 100 k to 1 M rows, and the mixed-direction ORDER BY prevents read-in-order, so a full sort: 0.3 to 2 s (ESTIMATE) | 60 s | NO for contract creators. Fix: S-D1, section 4.3, and write zero creator for zap launches (R-15) |
| Q22 | Dev tokens' state, up to 100 | `states_sql` [D2] 941 (narrow `DEV_STATE_SELECT`) | `token_state` | `token IN` | up to 100 x P_R-bounded granules x 256. Robinhood MEASURED 33,217 rows, 30 to 36 ms | seconds | Yes |
| Q23 | Search by prefix or address | `search_sql` [S1] 961 + `search_facts_sql` [S3] 996 | `token_meta`, `tokens`, `token_state` | none (scan of `symbol_lc`, `name_lc`, `token`) | = rows of `token_meta`: 1 M to 3 M. Robinhood MEASURED compute 33 ms at 1 M, 158 to 199 ms at 5 M, disk read not included. So 33 to 100 ms compute | 2 s cache | Time yes (BM-6). Defects: ranking is "exact symbol, then newest launch" so a spam coin launched a minute ago beats the real token (R-24 wants activity); a one-letter prefix returns 10 percent of tokens into a join. Fix: S-S1, section 4.4 |
| Q24 | Trading: listing, graduation | `TOKEN_SQL` [T1], `STATE_SQL` [P3] in `st-evm-core/src/robinhood_sql.rs` (hard-coded `robinhood.`) | `tokens`, `token_state` | `token` | 2 point reads x P_R x 256 | seconds | NO for Base: database name is a literal. A Base copy (or the database as a parameter) is required |
| Q25 | Trading: pools of a token | `POOLS_OF_TOKEN_SQL` [P2] same file | `pools_by_token` | `token` (kind filtered after) | P_R x 256 + pools of the token (at most 65) | seconds | NO as written: `kind = 'v4'` only and `LIMIT 9` with a cap of 8 pools (B-INH-05 refused 48.7 percent of Robinhood trades). Fix: S-P2, section 4.7 |
| Q26 | Dollar rates | `RATES_SQL` [QR1] 718; `QUOTE_ASSETS_SQL` 727 | `quote_prices_1m`; `quote_assets FINAL` | `minute` (second key; about 12 quote values) | P x 8192 = 8 k to 80 k | 1 min | Yes |
| Q27 | Status, lag | `CHECKPOINT_SQL` [K1] 3103 | `checkpoints` | `lane` constant, `ORDER BY seq DESC, written_at DESC` | If read-in-order applies: P x 8192 = 8 k to 80 k. If not: the lane's 15.8 M rows a year (126 MB of `seq`) | 10 s | Unknown until BM-8. Fallback in section 4.8 |
| Q28 | Wallet balance chip | RPC (not a database fact) | none | none | none | 30 s | n/a |

Tabs: the route list in `V3_ROUTE_NAMES` (CODE, 13 names) adds `funding` and `balances`, which read RPC for reserves and wallet balances, not ClickHouse.

### 3.1 Statements per tab (ESTIMATE from poll constants)

The old code made 115 to 125 statements a minute per open tab (QUERY_WORKLOAD_AUDIT section 6). The new map: fast poll 15 a minute x (T2, H2, TP1) = 45; panel poll 4 a minute x (HO1, HO2, TT1) = 12; meta poll 1 a minute x (D1, D2, D1 count) = 3; about 60 a minute per tab. For 100 tabs: 6,000 statements a minute, 100 a second, each under 50 k rows typically, so about 5 M rows a second at peak (ESTIMATE), well inside a 4 vCPU node. The board is one statement per 2 s for all tabs (30 a minute total, coalesced). Replace with the measured tab count when S-13 exists.

## 4. Changed statements

Each shows the problem, the replacement, and the expected read. None is tested on a server; every one needs the type check and run on an empty typed schema first (L34).

### 4.1 S-B1: board with Base stage rules (Q01, R-02)

Problem: B1 ranks `new` by `launch_block` among everything active in the last day. Base has about 3,000 new pools a day (MEASURED) and most of them will never trade, so the New list would be the newest dead pools. R-02 defines New (launched within 24 h), Graduating (a curve or auction progress is known, active within 7 days) and Active (traded within 24 h and above a floor).

Replacement (needs columns from 0007; hour alignment of the arrays as in Robinhood B1, 04g):

```sql
SELECT stage, {STATE_SELECT}
FROM
(
    SELECT
        multiIf(
            graduated = 0 AND progress_bps >= 5000 AND progress_bps <= 10000
                AND last_activity_time >= now() - INTERVAL 7 DAY, 'graduating',
            launch_known = 1 AND launch_time >= now() - INTERVAL 1 DAY, 'new',
            last_trade_time >= now() - INTERVAL 1 DAY
                AND {trades_24h} >= {floor_trades} AND {volume_usd_24h} >= {floor_usd}, 'active',
            '') AS stage,
        *
    FROM token_board FINAL
    WHERE last_activity_time >= now() - INTERVAL 7 DAY
)
WHERE stage != ''
ORDER BY multiIf(stage = 'graduating', toFloat64(progress_bps),
                 stage = 'new', toFloat64(launch_block),
                 {volume_usd_24h}) DESC,
         last_trade_block DESC
LIMIT 100 BY stage
```

`{trades_24h}` and `{volume_usd_24h}` are the sums of `trades_hourly` and `vol_usd_hourly` over the hours still inside 24 h of `now()` (the same expression Robinhood B1 uses for volume; MEASURED compute 10 ms at 20 k rows, 25 to 41 ms at 100 k, 85 to 98 ms at 500 k). Floors `{floor_trades}` and `{floor_usd}` are SLOT S-05 (to be chosen from the measured active-token count, 4,000 to 13,000 a day). The product shows "new" tokens with no trades, labelled; they are never mixed into Active. A pool token (`launch_known = 0`) never appears in New (R-04).

Expected read: the same whole-table read as Robinhood, 30 k to 360 k rows, under 150 ms (ESTIMATE). Gate: BM-2.

### 4.2 S-EB1: early buyers cap (Q19)

Change `EARLY_BUYS_READ` from 2,000 to 10,000. Statement text unchanged. Read: at most 10,000 / 0.5 = 20 k rows in order, about 20 ms.

### 4.3 S-D1: dev tokens (Q21)

```sql
SELECT hex(token) AS j_token, toString(launch_block) AS j_launch_block,
       toUnixTimestamp(launch_time) AS j_launch_time
FROM tokens_by_creator
WHERE creator = unhex('{creator}')
ORDER BY launch_block DESC, token DESC
LIMIT 1 BY token
LIMIT {limit}
```

Both sort columns now run the same direction as one scan of the key `(creator, launch_block, token)` in reverse, so ClickHouse can read in order and stop after 30 distinct tokens. The `ver DESC` tie-break is dropped: rows of one `(creator, launch_block, token)` differ only in `ver` and `launch_time`, and the fold writes the same values. The count (`creator_total_sql`) stays `uniqExact(token)`; for a creator with 1 M rows it reads 20 MB, about 30 to 60 ms (ESTIMATE). Decoder rule: a launch event that names a zap, factory, router or Airlock as creator writes the zero address, so such a "creator" never appears in `tokens_by_creator` (the MV already filters zero).

### 4.4 S-S1: search ranking and bounded candidates (Q23, R-24)

Problem: S1 joins every match, orders by exact symbol then newest launch. Two defects at Base volume: spam (hundreds of coins with one symbol) outranks the real token, and a short prefix makes a join of 10 percent of the registry.

Replacement: two statements, the second bounded by the first.

```sql
-- S1: candidates, at most 200, exact symbol first; the API refuses a prefix under 2 characters
SELECT token, name, symbol, image_uri, symbol_lc
FROM token_meta
WHERE startsWith(symbol_lc, {p}) OR startsWith(name_lc, {p})
ORDER BY symbol_lc = {p} DESC, token, ver DESC
LIMIT 1 BY token
LIMIT 200;

-- S3: rank those by activity, then age (one read of at most 200 keys in each table)
SELECT hex(t.token) AS j_token, toString(t.launch_block) AS j_launch_block,
       toUnixTimestamp(t.launch_time) AS j_launch_time,
       s.state_known AS j_state_known, s.graduated AS j_graduated,
       s.volume_usd AS volume_usd, s.last_trade_time AS last_trade_time
FROM (SELECT token, launch_block, launch_time FROM tokens
      WHERE token IN ({tokens}) ORDER BY token, ver DESC LIMIT 1 BY token) AS t
LEFT JOIN (SELECT token, graduated, volume_usd, last_trade_time, toUInt8(1) AS state_known
           FROM token_state WHERE token IN ({tokens}) ORDER BY token, version DESC LIMIT 1 BY token) AS s
    ON s.token = t.token;
```

The API sorts: exact symbol, then last trade within 24 h, then lifetime `volume_usd`, then launch block, and returns 20. Expected read: S1 scans 2 narrow columns of `token_meta` (33 to 100 ms compute at 1 to 3 M rows, MEASURED scaled); S3 reads at most 200 keys in two tables, 200 x P_R granules x 256 = under 0.3 M rows worst, about 30 to 80 ms (ESTIMATE). Gate: BM-6 at 3 M and 10 M rows.

Note `LIMIT 200` truncates by `token` order after the exact-symbol key; an exact symbol with more than 200 spam copies is cut. The API answer for such a symbol is "ambiguous, search by address" (exact address lookup always works, R-24).

### 4.5 S-M1: chart marks on a wide window (Q15)

Problem: M1 reads every trade of the wallet set across the requested time range; `mm_time` prunes by time but a one-year chart is the whole token. On the busiest token, about 36 M rows (ESTIMATE, 10 times Robinhood's MEASURED 3.64 M).

Fix (a product rule, not a schema change): the marks for creator and cohort wallets are bounded in seconds. Snipers are defined within 10 blocks (2 s) of launch, bundlers in launch blocks, and the creator's trades are few; so marks need only `[launch_time, launch_time + 24 h]` for cohort wallets and the visible chart range capped at 7 days for the creator. Statement text unchanged; the API passes the bounded `from` and `to`. Expected read: 7 days of the busiest token = 1.4 M trades, bloom prunes to the wallets' granules: under 0.3 M rows, 50 to 100 ms (ESTIMATE). Gate: BM-7.

A trader-ordered projection halves M1 on Robinhood at 66 percent more disk (MEASURED, FIX9 S4). Not proposed.

### 4.6 S-MEM: memory of HO1 and TT1 (Q16, Q18)

Both aggregate every row of one token by the sort key `(token, holder)` or `(token, trader, quote_token)`. FIX9 measured `optimize_aggregation_in_order = 1` cut `fetch_ledgers` from 1.01 GiB to 327 MiB. The user path runs under `readonly` limits and the module says a `SETTINGS` clause in the text can fail (B-QRY-11, to verify), so the setting belongs in the reader role's profile, not in the SQL. Expected: memory under 100 MB for 3 M rows (the top-N heap holds 200 rows). Gate: BM-3 and BM-7.

Implemented (task P20): the reader profile cannot be edited from the repo (the reader user is made by hand), so `base-api` sends the settings as URL parameters with every SELECT, as it already sends `max_execution_time`: `ST_EVM_READ_SETTINGS=optimize_aggregation_in_order=1,max_memory_usage=536870912,max_bytes_before_external_group_by=268435456` in `k8s/testing/evm/base-lane.yaml` (allow-listed names, `read_v3::read_settings`). Not measured yet; measure on ft-1 (BM-3, BM-7). If the reader user is `readonly = 1`, URL settings are refused and the same values must go into its settings profile instead.

### 4.9 What task P20 implemented

| Statement | Change | Expected rows read (formula of section 2, ESTIMATE) |
|---|---|---|
| S-B1 (Q01) | `board_base_sql`: stages migrated, about (graduating), new (`launch_known = 1`, 24 h), active (trade in 24 h, at least 10 trades and 500 dollars in 24 h from `trades_hourly` / `vol_usd_hourly`, aligned to `vol_hour`); dollar 24 h is NULL when no trade was priced | whole `token_board FINAL`, live rows 30 k to 120 k x 1 to 3 versions = 30 k to 360 k |
| H2 (Q07) | `usd_trades_{w}` per window; 0 priced = null dollars | P_C x 1024 + 1,440 = 6.5 k to 32 k (unchanged) |
| HO2, TT1 (Q17, Q18) | `usd_trades`, `inexact_trades` (migration 0011, the net received cannot wrap) | HO2 0.2 M to 0.5 M worst; TT1 all trader rows of the token, busiest 3 M (unchanged) |
| D1 (Q21) | `ORDER BY launch_block DESC, token DESC` | read in key order: P_R x 256 + 30 = 1.3 k to 10 k, also for a contract creator |
| EB1 (Q19) | `EARLY_BUYS_READ` = 10,000 | months_traded x 512 + 20 k = up to 26 k |
| S1 (Q23) | current version only, ranked by exact symbol, trade in 24 h, lifetime volume, launch, then one cut; prefix under 2 refused | candidates: 2 columns of `token_meta`, 1 M to 3 M; then 3 keyed reads of the candidate set (n matches x P_R x 256, n up to about 10 k for a 2-letter prefix: up to 2.6 M rows worst, typical under 0.1 M) |
| M1 (Q15) | NULL rate written `nan` in the text (`ifNull` on the text only); window at most 7 days before its end | 7 days of the busiest token: P_T x 512 + 1.4 M before bloom, under 0.3 M after (section 4.5) |
| K7, K8 boot | active set only (R-23); the rest by key per window, also in the restart guard | `tokens` 30 k to 120 k keys; `pools` through `pools_by_token`; per window a keyed read of the window's unknown addresses |

The B1-Base floors (10 trades, 500 dollars) come from `benchmarks/BASE_CHAIN_WORKLOAD.md`: 1.77 M trades a day (MEASURED) over 4,000 to 14,000 tokens with a trade (ESTIMATE, its Q1) is 125 to 440 trades per active token. Re-choose them from the measured active count. Robinhood: D1, EB1, S1, M1 and the minimum prefix changed there too (strictly better: key-order read, more early buyers, activity ranking, no NULL text); B1, H2, HO2, TT1 and the boot are unchanged.

### 4.7 S-P2: pools of a token for trading (Q25, R-30)

```sql
SELECT concat('0x', lower(hex(pool_id))) AS pool_hex, concat('0x', lower(hex(token))) AS token_hex,
       concat('0x', lower(hex(currency0))) AS c0_hex, concat('0x', lower(hex(currency1))) AS c1_hex,
       fee, tick_spacing, concat('0x', lower(hex(hooks))) AS hooks_hex, toString(kind) AS kind,
       venue, concat('0x', lower(hex(factory))) AS factory_hex, stable
FROM base.pools_by_token
WHERE token = unhex({token:String})
ORDER BY pool_id, ver DESC LIMIT 1 BY pool_id
LIMIT 65
FORMAT JSONEachRow
```

All kinds, not only v4. `LIMIT 65` is one more than the read bound 64 (R-30), so more than 64 is an error and a log line, never a silently cut list. The database name is a parameter. `factory` and `stable` need 0006. Expected read: P_R x 256 + at most 65 = 1.3 k to 10 k rows. If R-30's ranking by liquidity is kept, add a keyed read of `pool_state` for those pools (0011, BM-4).

The other trading statements (T1, P3, K1, P1) change only the database name. `POOL_BY_ID_SQL` (P1) reads `pools` with `kind = 'v4'`; drop that filter for Base.

### 4.8 S-K1: checkpoint read (Q27)

`ORDER BY seq DESC, written_at DESC LIMIT 1` has a tie-break that is not in the key. If the server cannot use the key prefix `seq` for read-in-order, it scans the lane. Run `EXPLAIN PLAN actions = 1` on a table of 16 M rows (BM-8). Fallback:

```sql
SELECT toString(argMax(block_number, (seq, written_at))) AS j_block
FROM (SELECT seq, block_number, written_at FROM checkpoints
      WHERE lane = 'ingest' ORDER BY seq DESC LIMIT 2)
```

Two rows can share a `seq` (the replay row and the one `replay_archive.sh` adds, CODE comment on K1), so `LIMIT 2` holds a tie. Read: 1 granule per part.

## 5. Fold-side statements that change at Base volume

These are not product reads but they fail first on Base. Measured on Robinhood in FIX9 unless noted.

| Statement | Robinhood MEASURED | Base problem (ESTIMATE) | Fix |
|---|---|---|---|
| K7 boot: `tokens FINAL` (`fold.rs:944`) | 2.2 M rows, 180 to 194 ms, 60 MiB | 1 to 3 M rows is fine in time, but the registry in RAM needed 6.7 GiB at 2.21 M tokens against a 3 Gi pod (B-INH-03) | R-23: load only active tokens (traded in 7 days: about 30 k to 120 k) and read the rest by key on first touch |
| K8 boot: `pools FINAL ORDER BY init_block` (`fold.rs:958`) | 1.78 M rows, 597 to 654 ms, 434 MiB | 2 to 4 M pools: about 1 s, 0.9 GiB | Same: pools of active tokens only, through `pools_by_token` |
| `fetch_states` for the window's tokens (`fold.rs:1043`) | 1,000 tokens, 94 to 96 ms after FIX9 | 22 to 40 tokens a window: a few ms | None |
| `fetch_ledgers` (`fold.rs:1074`) | 200 tokens, 7.3 M rows, 877 to 926 ms, 327 MiB | A busy Base token has up to 2 M holders; batch by holders, not by 200 tokens (FIX9 S6 left this undone) | Batch sizing by `token_state.holders` (fold change) |
| Enrichment discovery and backlog | 74 to 77 ms, 184 to 191 ms | 2,000 to 3,000 new tokens a day: negligible | None |

## 6. Per-statement checks that must pass before a statement is final (L34)

1. The text parses and type-checks on an empty typed `base` schema (the 04g method: `EXPLAIN SYNTAX`, `null('<columns>')`).
2. It runs on the harness with rows written by the fold itself (`fold_clickhouse.rs`).
3. It is measured on loaded data for the median, 99th and 99.9th percentile token and the busiest token, with rows read, bytes, marks, parts, memory, cold and warm (L18).
4. No alias repeats a filtered column (CODE test in `robinhood_sql.rs`).

## 7. Open questions

| # | Question | Needed for |
|---|---|---|
| 1 | Floors for the Active stage: trades and USD in 24 h. Choose from the measured active-token count (S-05, 4,000 to 13,000 a day) | S-B1 |
| 2 | Cap for dev tokens by contract creators: show nothing, or show the newest 30? Recommendation: write zero creator, show nothing | S-D1, R-15 |
| 3 | Minimum search prefix: 2 characters | S-S1 |
| 4 | Does the reader role already set `optimize_aggregation_in_order`? Which profile does the Base API connect with (QUERY_WORKLOAD_AUDIT section 7)? | S-MEM |
| 5 | Q10 and Q15 have no caller today (Robinhood P5). If none is planned for Base, drop the busiest-token benchmarks for Q10 | BM-1 |
