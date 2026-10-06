# Issue 2 · Global Fees Paid · evidence index (2026-10-06, read-only)

Deployed sha for every service: `af9b3b44b05186db2997391a9e24e7b6ce1b4baf`. FE: trenchers_fe `origin/main` `ea733b0d5`.
Prod ClickHouse via `clickhouse-client --readonly 1` (helper `ch.sh`); lab ClickHouse `clickhouse-lab-0` user `lab_ro` (helper `lab.sh`, password read from the secret at run time, never printed); Prometheus port-forward :19141 (`pq.sh`); Loki port-forward :19142. Every data-table read was preceded by `EXPLAIN ESTIMATE` and stayed under 20 M rows.

| File | What | Sources |
|---|---|---|
| `01-live-metrics.txt` | A: `exec_fee` 24 h by outcome / hash, daily trend 09-30..10-06; Prometheus exec_fee outcomes (8 days), raced, raised SOL, inflation gauges, evictions, sticky, card writes, re-adoption, router-leg refusals; `exec_fee_inflated` rows/day; `token_card` 0139 column state; lost-total raises vs durable value before each raise | `ops.ch_query_shapes_hourly`, `system.query_log`, `system.part_log`, `pulse.exec_fee_inflated`, `pulse.token_card` (keyed), Prometheus, Loki |
| `01b-loki-exec-fee-raises-24h.raw` | 576 raw "Global Fees Paid re-derived from ClickHouse" lines, last 24 h | Loki |
| `02-code-references.txt` | Every code line cited in the report | git show/grep at the sha; FE git show |
| `10-B3-hourly-leg-samples.txt` | One ~1 h slot window per day on 09-16, 17, 18, 20, 24, 28, 10-02, 10-05: leg share, zero-leg rows by venue, late rows, clamp rows, counted vs gross SOL | `pulse.trades` bounded |
| `11-B3-zero-leg-rows-by-day.txt` | Unstamped (network_fee=0) rows per day 09-16..10-05 (40 half-day reads) | `pulse.trades` bounded, `pulse.mint_daily` slot ranges |
| `12-B4-zero-leg-holes-sole-copies.txt` | 10-05 hourly distribution; the 08:00 deploy-gap hour: 14,609 zero-leg rows, all sole copies, 343 mints, est. missing fee; mints with holes on 09-24 and 10-03 | `pulse.trades` bounded |
| `13-B3-card-increment-vs-stored-legs.txt` | Live card increment (lab frame deltas) vs stored legs under today's rules, three 2-minute windows (09-30, 10-01, 10-05): 36,074 / 36,085 (mint, signature) pairs exact to the lamport; 0 stored rows without a frame (37,491 rows) | lab `pulse.signals_frames`, prod `pulse.trades` via `--external` |
| `20-B2-mint-daily-fold-cost-and-engine.txt` | Column sizes for a one-time fold of days >= 09-18; `mint_daily` columns and partitions; engine test: default AggregateFunction state is neutral, a default `0` in `min_slot` corrupts `min()` | `system.parts_columns`, `system.parts`, constant SELECTs |
| `30-B6-floor-crossing-frames.txt` | 10-04 frames whose own fill crosses a 1.5 / 2 / 2.5 / 4 SOL floor, by bot-enterable class; per-fill fee p50/p99 | lab `pulse.signals_frames` |
| `40-dedup-rules-and-cell-rewrite.txt` | `pulse.trades` engine (ReplacingMergeTree(block_time)); the three different "which duplicate copy counts" rules (exec_fee, rollup_repair, issue 1 part B); the cell rewrite's explicit column list; issue 1 branch state and migration 0141 | `system.tables` (metadata), git show at the sha and at `origin/feat/counters-exact-reconcile` |
| `41-X8-duplicate-copies-and-lost-legs.txt` | X8: writer door code (first copy wins, legs never compared); duplicate-pair and probe metrics; unmerged duplicate keys by leg mix on 10-04..10-06 (0 same-slot, 454 fork twins); zero-leg rows joined to lab live frames (mechanism A); rollup vs raw keys for the 83 affected cells; writer counters in the loss windows; read-budget breach | git show at the sha, Prometheus, prod `pulse.trades`/`pulse.mint_daily` bounded, lab `pulse.signals_frames` with `--external`, `system.query_log` |
| `ch.sh`, `pq.sh`, `lab.sh` | Helpers used | |

External sources:
- ClickHouse AggregatingMergeTree: https://clickhouse.com/docs/engines/table-engines/mergetree-family/aggregatingmergetree ("replaces all rows with the same primary key ... with a single row (within a single data part) that stores a combination of states of aggregate functions")
- ClickHouse SimpleAggregateFunction: https://clickhouse.com/docs/sql-reference/data-types/simpleaggregatefunction (valid for functions with `f(S1 UNION ALL S2) = f(f(S1) UNION ALL f(S2))`)
