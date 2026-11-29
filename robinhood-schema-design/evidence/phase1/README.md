# Phase 1 evidence

Pulled from production ClickHouse (`clickhouse-0`, namespace `trenchers`) on 2026-11-23 from 11:44 UTC, with `clickhouse-client --readonly 1`.

| File | Source | What it holds |
|---|---|---|
| `tables.tsv` | `system.tables` | Engine, keys, granularity, TTL, storage policy, rows and bytes per table |
| `ddl.tsv` | `system.tables` | Full `CREATE` statement of every table and view |
| `parts.tsv` | `system.parts` (active) | Parts, partitions, rows, bytes, tiny parts per table |
| `parts_by_disk.tsv` | `system.parts` (active) | The same, split by disk (local or Blob) |
| `columns.tsv` | `system.columns` | Every column: type, codec, compressed and uncompressed bytes, key membership |
| `skip_indices.tsv` | `system.data_skipping_indices` | All skip indexes |
| `projections.tsv` | `system.projection_parts` | All projections |
| `disks.tsv` | `system.disks` | Disks and free space |
| `inserts_6d.tsv` | `system.part_log`, `NewPart` | Rows, bytes and new parts per day per table |
| `merges_6d.tsv` | `system.part_log`, `MergeParts` | Merges per day per table |
| `reads_per_day.tsv` | `system.query_log` | SELECT count, TB read and failures per day |
| `reads_by_table_6d.tsv` | `system.query_log` | Queries, GB, rows read, rows returned and latency per table |
| `top_shapes_7d.tsv` | `ops.ch_query_shapes_hourly` | The heaviest query families, 2026-11-16 to 2026-11-22 |
| `trades_filter_mix.tsv` | `system.query_log`, 2026-11-22 | Reads of `pulse.trades` grouped by the column they filter on |
| `explain_mint.txt` | `EXPLAIN indexes = 1` | Index use for one token on `trades` and on `trades_marks` |
| `inventory_fragment.md` | built | The inventory table used in the audit |
| `build_docs.py` | script | Builds the appendix and the inventory table from the files above |

## Notes on the numbers

- `system.query_log` and `system.part_log` keep 7 days. The per-day figures in the `_6d` files are averages over the 6 full days 2026-11-17 to 2026-11-22.
- A query that touches several tables is counted once per table in `reads_by_table_6d.tsv`.
- The filter grouping in `trades_filter_mix.tsv` is done by matching the query text, in this order: token and trader, token, trader, pool, signature, slot, other.
- The token used in `explain_mint.txt` was the token with the most rows in `pulse.trades_marks` on 2026-11-23.
