#!/usr/bin/env bash
# Runs after copy_trades.sh: closes any month still in several parts, copies transfers month by
# month, rebuilds the derived tables from the copied trades, runs the read benchmark.
# Log: ~/copy/after.log
set -uo pipefail
cd ~/copy
log() { echo "$(date -u +'%F %T') $*" >> after.log; }
while ! grep -q DONE trades.log; do sleep 60; done
log "trades copy done: $(clickhouse-client -q "SELECT count() FROM solana.trades") rows"
for p in $(clickhouse-client -q "SELECT partition FROM system.parts WHERE database='solana' AND table='trades' AND active GROUP BY partition HAVING count() > 1 ORDER BY partition"); do
  t0=$(date +%s); clickhouse-client --receive_timeout 14400 -q "OPTIMIZE TABLE solana.trades PARTITION $p FINAL DEDUPLICATE BY mint, slot, tx_index, event_index, block_time, signature"; log "trades month-close $p $(( $(date +%s) - t0 ))s"
done
log "trades after close: $(clickhouse-client -q "SELECT count() FROM solana.trades") rows"
clickhouse-client -q "TRUNCATE TABLE solana.transfers"
for m in 2026-12 2026-11 2026-10 2026-09; do
  lo="$m-01 00:00:00"; hi="$(date -u -d "$m-01 + 1 month" +%F) 00:00:00"; t0=$(date +%s)
  clickhouse-client --receive_timeout 14400 --param_lo="$lo" --param_hi="$hi" --multiquery < copy_transfers_month.sql 2>> after.err \
    && log "transfers $m ok $(( $(date +%s) - t0 ))s rows=$(clickhouse-client -q "SELECT count() FROM solana.transfers WHERE block_time >= '$lo' AND block_time < '$hi'")" || log "transfers $m FAILED"
  p=${m/-/}; clickhouse-client --receive_timeout 14400 -q "OPTIMIZE TABLE solana.transfers PARTITION $p FINAL DEDUPLICATE BY mint, slot, tx_index, event_index, block_time, signature" 2>> after.err
done
log "transfers done: $(clickhouse-client -q "SELECT count() FROM solana.transfers") rows"
cd ~/bench
months=$(clickhouse-client -q "SELECT DISTINCT partition FROM system.parts WHERE database='solana' AND table='trades' AND active ORDER BY partition" | tr '\n' ' ')
./build_derived.sh $months >> ~/copy/after.err 2>&1 && log "derived built" || log "derived FAILED"
python3 run_bench.py real > bench-real.out 2> bench-real.err && log "benchmark done" || log "benchmark FAILED"
log FINISHED
