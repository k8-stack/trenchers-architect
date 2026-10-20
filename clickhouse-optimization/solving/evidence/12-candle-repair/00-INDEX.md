# Evidence index · Issue 12 (candle repair reads)

Issue file: `../../12-candle-repair-reads.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1`; Prometheus via port-forward (stopped after); public Solana RPC (no Helius).

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-daily-and-hash.txt` | `candle_repair` calls, TB and rows per call per day (10-14 → 10-20); per statement on 10-19 with SQL samples |
| `02-per-job.txt` | 10-19: 4,790 statements, 15-16 batches, 255 big reads = 1.091 TB; the big reads by statement; batches by hour with tokens per batch |
| `03-queue.txt` | `pulse.candle_repair_queue` columns; rows by state, reason and day |
| `04-producers.txt` | Phase 0 (10-20): `pulse.ingest_breaks` `phantom_finalized` rows by day and status (all J7 `open`, 0 T7 `resolved` in 12 days); 20 sampled J7 signatures; public RPC `getSignatureStatuses`: 20 of 20 finalized, no error, in the flagged slot |
| `05-u3-1020.txt` | U3: 10-20 by hour; queue writes since 10-19 (operator 2,166 keys of 20261016 queued 10:16Z); the 10Z batches (256 mints, max 1.32 GiB) |
| `06-last24h.txt` | Last 24 h to 11:47Z 10-20 split by repaired day: J7 0.832 TB (12 batches), operator 0.705 TB (9 batches), bookkeeping 0.013 TB |
| `07-layout.txt` | `pulse.trades` rows and GB per day partition; columns of `trade_key_breaks` and the queue; engines and keys of the queue and both ledgers |
| `08-j7-slots-twins.txt` | The 10-20 05:08Z J7 window: 281 flagged slots = 14,462 rows, 754 mints (= the 754 keys done for 20261019), 66 seconds / 2 minutes, 0 fork twins |
| `09-prom-t7.txt` | 7 d Prometheus: T7 audit 1,811 windows, 2.89 M slots, 1,510 skipped, 0 rows in skipped slots, 0 rows deleted; J7 6,173 "phantom rows"; 5,766 keys queued |
| `10-blocktime-monotone.txt` | 18,291 consecutive slots (66 min): 0 slots with `block_time` earlier than the previous slot, 0 slots spanning two seconds |
