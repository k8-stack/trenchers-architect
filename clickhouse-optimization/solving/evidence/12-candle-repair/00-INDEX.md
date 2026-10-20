# Evidence index · Issue 12 (candle repair reads)

Issue file: `../../12-candle-repair-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-and-hash.txt` | `candle_repair` calls, TB and rows per call per day (10-14 → 10-20); per statement on 10-19 with SQL samples |
| `02-per-job.txt` | 10-19: 4,790 statements, 15-16 batches, 255 big reads = 1.091 TB; the big reads by statement; batches by hour with tokens per batch |
| `03-queue.txt` | `pulse.candle_repair_queue` columns; rows by state, reason and day |
