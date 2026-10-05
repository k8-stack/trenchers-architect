#!/bin/bash
# usage: prom.sh <evidence-name> '<promql>' [time]
E=$(dirname "$0"); n=$1; q=$2; t=${3:-}
{ echo "### $(date -u +%FT%TZ) time=${t:-now}"; echo "$q"; echo "--- output"; curl -s --get localhost:19103/api/v1/query --data-urlencode "query=$q" ${t:+--data-urlencode "time=$t"} | jq -r '.data.result[] | "\(.metric|to_entries|map("\(.key)=\(.value)")|join(",")) \(.value[1])"' 2>&1; echo; } | tee -a "$E/$n.txt"
