---

## 4. What was checked, and what was not

All checks ran on the production server (ClickHouse 24.8.14.39) in a read-only session. Nothing was created and no stored data was read.

| Check | Method | Result | Evidence |
|---|---|---|---|
| Every `CREATE TABLE` parses | `EXPLAIN SYNTAX CREATE TABLE ...` (the server's parser; creates nothing) | 23 of 23 pass | `evidence/phase4/validation/ddl_syntax_check.txt` |
| Every view body is valid and returns the columns its target expects | The source table name is replaced by `null('<column list>')`, an empty typed input, and the SELECT is analysed with `DESCRIBE` | 6 of 6 pass; names and types match the target tables | `evidence/phase4/validation/query_typecheck.txt` |
| Every product and operational query is valid against these column types | Same method, 32 queries | 32 of 32 pass | same file |
| Every query runs | Executed on the empty typed inputs | 32 of 32 run | `evidence/phase4/validation/query_execute_empty.txt` |
| The candle arithmetic is right | The 1-minute view body run on 3 hand-made trades given through `values()` | Open, close, high, low, dollar open and close, counts, distinct traders and volumes all match the hand calculation | same file |

**Changed after those checks (roadmap phase 8, task T08, 2026-11-24).** The table above describes the schema and the 32 statements as they were when the server checks ran. Since then `launch_time` was added to `token_state`, `token_board` and `tokens_by_creator` (migration 0007), the `tokens_by_creator_mv` body gained that column, and the query file grew to 39 statements, of which 13 are new or changed. None of that has been through a server. It passed the offline check only, which compares names and not types (`evidence/phase4/validation/check_queries_offline.py`, result in `query_offline_check.txt`): every statement's columns exist in this schema, every view returns its target's columns, and the migration files produce the columns and view bodies printed here. Migration 0007 itself has not been executed anywhere. 04g marks each statement that still needs the server checks.

**Changed after those checks (roadmap phase 6, task T06d, 2026-11-24).** Migration `0008_pool_liquidity.sql` adds `liquidity_active_raw`, `liquidity_sqrt_price_x96` and `liquidity_tick` as the last columns of `token_state` and `token_board` (what the fold tracks of a Uniswap v3 or v4 main market), and the meaning of the two reserve columns and of `liquidity_known` is now stated per market kind. No statement of 04g reads the three new columns. Migration 0008 has not been executed anywhere: the unit tests check its column names and order against the fold's insert list, nothing checks it on a server yet.

**Not checked, and why.**

| Not checked | Why | What it needs |
|---|---|---|
| That the `CREATE TABLE` statements execute (codec and type combinations, settings) | `EXPLAIN SYNTAX` parses only. Creating a table needs a writable server. | A scratch ClickHouse |
| `CREATE MATERIALIZED VIEW` syntax | `EXPLAIN SYNTAX` does not accept this statement. The view bodies were checked instead. | A scratch ClickHouse |
| Any read or merge figure in this design | No Robinhood data is loaded anywhere I can reach. The testing cluster that held the old lane is stopped, and I could not run a local ClickHouse in this session (the binary download was not permitted, and Docker is not running). | A scratch ClickHouse loaded with a few archive folders |
| Insert deduplication through the views, lightweight deletes, TTL on the replacing board table | Behaviour depends on the server version and settings and must be seen, not assumed. | The same scratch server. The exact tests are listed in 04j section 4. |

So every number about this design's own performance in these documents is an ESTIMATE from row counts and from Solana measurements. None is a measurement of this schema.

## 5. What is deliberately not in the schema

| Left out | Reason | Where it is covered |
|---|---|---|
| A `transfers` table | No reader. The balance is the stored fact; transfers stay in the archive. | 04b, 04h (W3) |
| 1-second candles | Served from `trades`, which is sorted by token. | 04h (W4) |
| `trades_secondary` | No reader (audit). Swaps in pools without a verified quote stay in the raw archive. | 04b |
| Holder snapshot tables (`holders`, `token_holders`) | Replaced by `balances` (durable) and `token_state` (figures). | 04h (W3) |
| Wallet-first tables (a wallet's trades, a wallet's balances) | No wallet page exists. Can be built later from stored rows without touching the chain. | 04b, 04j |
| `is_deleted`, `ver`, `writer_epoch` on event rows | Event rows are immutable. | 04c |
| Per-row decimals and `_known` flags on trades | Decimals belong to the token, in `token_meta`. | section 1 |
| Projections | None used. Lightweight deletes (the reorg repair) and projections interact badly, and a replacing table's projection can return replaced rows. | 04c |
