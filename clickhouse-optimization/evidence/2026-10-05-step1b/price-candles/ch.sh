#!/bin/bash
# usage: ch.sh <evidence-name> "<SELECT>"   (read-only; appends SQL + raw output to <name>.txt)
E=$(dirname "$0"); n=$1; q=$2
{ echo "### $(date -u +%FT%TZ)"; echo "$q"; echo "--- output"; kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 --max_execution_time 60 -q "$q FORMAT PrettyCompactMonoBlock" 2>&1; echo; } | tee -a "$E/$n.txt"
