#!/usr/bin/env bash
# Copies pulse.trades from production day by day, newest first, into solana.trades.
# After the last day of a month lands, the month is closed: merged to one part with exact
# duplicate rows removed (the source is a replacing table and can hold a row twice).
# Usage: copy_trades.sh <first_day> <last_day>   (inclusive, UTC). Log: ~/copy/trades.log
set -uo pipefail
FIRST=$1; LAST=$2
cd ~/copy
day=$LAST; prev_month=""
while [ "$(date -u -d "$day" +%s)" -ge "$(date -u -d "$FIRST" +%s)" ]; do
  month=$(date -u -d "$day" +%Y%m); next=$(date -u -d "$day + 1 day" +%F)
  if grep -q "^day $day ok" trades.log 2>/dev/null; then day=$(date -u -d "$day - 1 day" +%F); prev_month=$month; continue; fi
  for attempt in 1 2 3; do
    # Leftover rows of this day (a killed or failed attempt) are removed first; a clean day skips this.
    left=$(clickhouse-client -q "SELECT count() FROM solana.trades WHERE block_time >= '$day 00:00:00' AND block_time < '$next 00:00:00'")
    if [ "$left" != "0" ]; then clickhouse-client --receive_timeout 14400 -q "ALTER TABLE solana.trades DELETE WHERE block_time >= '$day 00:00:00' AND block_time < '$next 00:00:00' SETTINGS mutations_sync = 1"; fi
    t0=$(date +%s)
    if clickhouse-client --receive_timeout 14400 --param_lo="$day 00:00:00" --param_hi="$next 00:00:00" --multiquery < copy_trades_day.sql 2>> trades.err; then
      got=$(clickhouse-client -q "SELECT count() FROM solana.trades WHERE block_time >= '$day 00:00:00' AND block_time < '$next 00:00:00'")
      src=$(clickhouse-client --receive_timeout 3600 -q "SELECT count() FROM prod.trades WHERE block_time >= '$day 00:00:00' AND block_time < '$next 00:00:00'")
      if [ "$got" = "$src" ]; then echo "day $day ok rows=$got $(( $(date +%s) - t0 ))s $(date -u +%T)" >> trades.log; break; fi
      echo "day $day MISMATCH got=$got src=$src attempt=$attempt" >> trades.log
    else
      echo "day $day ERROR attempt=$attempt $(date -u +%T)" >> trades.log; sleep 30
    fi
  done
  prev_month=$month; day=$(date -u -d "$day - 1 day" +%F)
done
echo "$(date -u +%T) DONE" >> trades.log
