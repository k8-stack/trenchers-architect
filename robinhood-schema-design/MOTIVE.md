# Robinhood Chain schema design: motive

Started 2026-11-23.

## Motive

Design the ClickHouse schema for Robinhood Chain (chain id 4663) data.

The full chain history is downloaded and sitting in Azure Blob. Before we load
it, we need to settle how the data is kept in ClickHouse: which tables, which
columns, which keys. This folder is where that design is worked out.

## Why now

- The history is ready to load: blocks 0 to 120,626,215 (up to 2026-11-22),
  with 120.6M blocks, 1.23B transactions and 2.76B logs, as 141.97 GB of
  Parquet in Azure Blob.
- Nothing is loaded into ClickHouse yet.
- A schema is cheap to change before the first load and expensive after it, so
  the design comes first.

## Where things stand today

- The `robinhood` branch of `solana-terminal` already has a `pulse_evm` schema
  written, as migrations `0051` to `0197` in `migrations/clickhouse/`.
- That branch carries two different versions of the schema:
  - **Set 1** (0051 to 0072, plus 0193, 0194, 0196, 0197) is what
    `k8s/testing/evm/migrate.sh` applies. It has `trades`, `trades_secondary`,
    `tokens`, `pools`, `holders`, `token_holders`, `wallet_cohorts`, the candle
    tables and the cursors.
  - **Set 2** (0190 to 0192, "Hood v2") is written but not applied by the
    script. It has `transfers`, `block_ledger`, `protocol_events`, `reorg_log`
    and others, and it expects a different `trades` shape than Set 1.
- The load handoff writes into `transfers` and `block_ledger`, which exist only
  in Set 2. So the two sets have to be reconciled before the load.
- The live Hood ClickHouse has not been checked yet, only the branch.

## What the design has to answer

1. Which schema is the one we keep: Set 1, Set 2, or a merge of the two.
2. Where the raw data lives (the handoff proposes a separate `hood_raw`
   database with `blocks`, `transactions` and `logs`) and whether we keep it
   after decoding.
3. Whether `transfers` holds every token (about 2B rows) or only launchpad
   tokens.
4. Sort keys and partitions for each table, sized for the full history.
5. How backfill rows and live-indexer rows share a table without the backfill
   overwriting live data.
6. Disk: the Hood ClickHouse in testing has 64 GiB, and the decoded data is
   estimated at 350 to 500 GB.

## Inputs

- Load handoff: `/home/anand/Downloads/hood-blob-to-clickhouse-handoff.md`
- Existing schema doc: `docs/architecture/pulse-evm-schema.md` on the
  `robinhood` branch of `solana-terminal`
- Migrations: `migrations/clickhouse/0051…0197_pulse_evm_*.sql` on the same
  branch

## Update 2026-11-23: where the six questions stand after Phase 4

The text above is the starting point as written that morning. Phase 4 (`04-architecture-overview.md`) answers each question. It is a design: nothing is created and nothing is benchmarked.

| # | Question | Answer | Where |
|---|---|---|---|
| 1 | Set 1, Set 2 or a merge? | Neither. Both are set aside and the schema is designed from the requirements: database `robinhood`, 22 tables and 6 views | `04f`, `04j` decision D1 |
| 2 | Where does raw data live, and is it kept? | It stays in the Parquet archive in Azure Blob. ClickHouse keeps only the blocks not yet exported. No `hood_raw` staging copy | `04c` section 9, `04h` W6 |
| 3 | Does `transfers` hold every token? | There is no `transfers` table. Every ERC-20 transfer of every token is folded into `balances` (signed changes per token and holder). Nothing reads single transfers | `04h` W3 |
| 4 | Sort keys and partitions | Large tables sorted by token first, month partitions merged to one part when the month closes | `04f` |
| 5 | Backfill rows and live rows in one table | One process writes both through the same code. History is replayed in block order first, then the same process continues live. No second writer, so nothing to overwrite | `04c` section 8 |
| 6 | Disk | Estimated 60 to 130 GB after the full load, plus 85 to 300 GB a year. The 64 GiB testing disk is too small either way | `04i` section 3 |

Also found since: the testing cluster that held the Hood ClickHouse is stopped, so "the live Hood ClickHouse has not been checked" is still true and could not be done.
