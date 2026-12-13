#!/usr/bin/env bash
# Loads synthetic trades day by day into solana.trades, then closes each month
# (OPTIMIZE ... FINAL to one part). Log: ~/bench/load.log
set -euo pipefail
START=${1:-2026-09-01}; DAYS=${2:-91}; ROWS=${3:-28300000}; FIRST=${4:-0}
cd ~/bench
prev_month=""
for i in $(seq $FIRST $((DAYS-1))); do
  day=$(date -u -d "$START + $i day" +%F); month=$(date -u -d "$day" +%Y%m)
  if [ -n "$prev_month" ] && [ "$month" != "$prev_month" ]; then
    t0=$(date +%s)
    clickhouse-client --receive_timeout 14400 -q "OPTIMIZE TABLE solana.trades PARTITION $prev_month FINAL"
    echo "$(date -u +%T) month-close $prev_month $(( $(date +%s) - t0 ))s parts=$(clickhouse-client -q "SELECT count() FROM system.parts WHERE database='solana' AND table='trades' AND active AND partition='$prev_month'") size=$(clickhouse-client -q "SELECT formatReadableSize(sum(bytes_on_disk)) FROM system.parts WHERE database='solana' AND table='trades' AND active AND partition='$prev_month'")" >> load.log
  fi
  t0=$(date +%s)
  clickhouse-client --param_db=solana --param_day=$day --param_day_index=$i --param_rows=$ROWS --multiquery < gen_trades_day.sql
  echo "$(date -u +%T) day $day idx $i $(( $(date +%s) - t0 ))s" >> load.log
  prev_month=$month
done
t0=$(date +%s)
clickhouse-client --receive_timeout 14400 -q "OPTIMIZE TABLE solana.trades PARTITION $prev_month FINAL"
echo "$(date -u +%T) month-close $prev_month $(( $(date +%s) - t0 ))s" >> load.log
echo "$(date -u +%T) DONE" >> load.log
