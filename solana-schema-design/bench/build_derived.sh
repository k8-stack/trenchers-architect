#!/usr/bin/env bash
# Builds every derived table from solana.trades: the months in parallel, each month's coin
# buckets one after another. Log: ~/bench/derived.log
set -euo pipefail
cd ~/bench
for t in candles_1m candles_1h candles_1d positions positions_by_trader coin_state launches token_meta ingest_log; do clickhouse-client -q "TRUNCATE TABLE solana.$t"; done
NB=4
month() {
  local m=$1
  for k in $(seq 0 $((NB-1))); do
    local t0=$(date +%s)
    clickhouse-client --receive_timeout 14400 --max_memory_usage 17000000000 --max_bytes_before_external_group_by 9000000000 --max_threads 3 --param_m=$m --param_k=$k --param_nb=$NB --multiquery < build_derived_month.sql
    echo "$(date -u +%T) month $m bucket $k $(( $(date +%s) - t0 ))s" >> derived.log
  done
  local t0=$(date +%s); clickhouse-client --receive_timeout 14400 -q "OPTIMIZE TABLE solana.candles_1m PARTITION $m FINAL"
  echo "$(date -u +%T) candles_1m month-close $m $(( $(date +%s) - t0 ))s" >> derived.log
}
# Three months at a time.
set -- "$@"
while [ $# -gt 0 ]; do
  pids=()
  for m in "${@:1:3}"; do month $m & pids+=($!); done
  for p in "${pids[@]}"; do wait $p; done
  shift $(( $# < 3 ? $# : 3 ))
done
t0=$(date +%s); clickhouse-client --receive_timeout 14400 --multiquery < build_derived_final.sql
echo "$(date -u +%T) final tables $(( $(date +%s) - t0 ))s" >> derived.log
echo "$(date -u +%T) DONE" >> derived.log
