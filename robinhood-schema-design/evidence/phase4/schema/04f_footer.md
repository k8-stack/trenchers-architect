---

## 3a. The raw archive database `robinhood_raw` (migration 0012)

Owner decisions D9 and D11 (2026-11-25): while the decoders are being proven, ALL raw data stays inside ClickHouse, history and live, in a second database named after the product one (`<db>_raw`, so `robinhood_raw`). The product database can then be rebuilt from it without reading Blob (`HOOD_RAW_SOURCE=clickhouse`). The daily export of finished folders to Blob (decision D1) is cancelled until the owner says the decoding is reliable; the raw data then moves to Blob in one go.

The three tables keep the archive's own shape, the HyperSync Parquet column names and types, every column Nullable, so a rebuild reads history and live rows with one reader. They break the rules of section 1 on purpose (Nullable, hashes as `String`, no codecs): they are a copy of the archive files, not product tables.

| Table | Sort key | Partition | Filled by |
|---|---|---|---|
| `robinhood_raw.blocks` | `number` | `intDiv(ifNull(number, 0), 1000000)` | history: loaded by hand from Blob; live: view `robinhood.raw_blocks_to_archive_mv` on `robinhood.blocks` |
| `robinhood_raw.transactions` | `(block_number, transaction_index)` | `intDiv(ifNull(block_number, 0), 1000000)` | history as above; live: `robinhood.raw_transactions_to_archive_mv` on `robinhood.raw_transactions` |
| `robinhood_raw.logs` | `(block_number, log_index)` | `intDiv(ifNull(block_number, 0), 1000000)` | history as above; live: `robinhood.raw_logs_to_archive_mv` on `robinhood.raw_logs` |

All three carry `allow_nullable_key = 1` and `non_replicated_deduplication_window = 10000`. `transactions` has two columns the Parquet files do not have: `input` (the full calldata) and `input_known`, NULL on every archive row. The column-by-column conversion, the reorganisation repair, the one-time copy and the boot guard that stops a range being stored twice are in `14-raw-live-to-archive.md` of the repository documents. The DDL is the migration's own text, appended to `robinhood_v1.sql` unchanged.

Measured on the testing cluster, 2026-11-25, after the load of blocks 0 to 122,923,203 (`evidence/raw-load-2026-11-25/totals.txt`): 122,923,203 blocks, 1,247,166,691 transactions, 2,783,440,941 logs.

---

## 4. What was checked, and what was not

**Note, 2026-11-28 (task W3).** This section records the FIRST checks, made on 2026-11-24 before anything was created. It is kept as written. Since then: the DDL is executed by the migrations in CI on ClickHouse 25.3 and on the testing cluster (25.3.8); the tests of 04j section 4 were run there (`05-ft1-test-results.md`); every statement was run on loaded data (`review/Q01-statements-on-real-clickhouse.md`); and the database was rebuilt and checked (`evidence/rebuild-tail2-2026-11-25/checks.txt`). So the rows of "Not checked" below are now checked on 25.3. None of it has run on 24.8, the production version: the list of what to re-check there is in `18-rollout-runbook.md`. The table count below (23) is the count at that time; `correction_log` (migration 0006) made it 24.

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
