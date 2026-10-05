#!/bin/bash
# exp.sh <start 'YYYY-MM-DD HH'>  -> hours/<start>.tsv ; exports one hour, verified by sentinel
cd "$(dirname "$0")"
a="$1:00:00"; out="hours/${1// /_}.tsv"
for try in 1 2 3 4; do
kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --max_execution_time 60 --max_bytes_to_read 3000000000 -q "SELECT toUnixTimestamp64Milli(event_time_microseconds) t, normalized_query_hash h, log_comment lc, type, exception_code ec, result_rows rr, read_rows, read_bytes, query_duration_ms d, arrayStringConcat(extractAll(query, '\\'([1-9A-HJ-NP-Za-km-z]{32,44})\\''),',') mints FROM system.query_log PREWHERE event_date IN ('2026-10-04','2026-10-05') AND event_time >= '$a' AND event_time < toDateTime('$a') + INTERVAL 1 HOUR AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' AND log_comment IN ('shape=creates_lookup lane=background','shape=graduations_lookup lane=background','shape=creates_lookup lane=interactive','shape=token_card_lookup lane=background','shape=api_identity_lookup lane=interactive','shape=identity_lookup lane=interactive','shape=wt_token_identity lane=interactive') FORMAT TSV; SELECT 'SENTINEL'" > "$out" 2>/dev/null
tail -1 "$out" | grep -q '^SENTINEL$' && { echo "$1 ok $(wc -l < "$out")"; exit 0; }
done; echo "$1 FAILED"
