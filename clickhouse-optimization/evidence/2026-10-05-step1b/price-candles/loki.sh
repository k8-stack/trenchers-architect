#!/bin/bash
# usage: loki.sh <evidence-name> '<logql metric query>' [time]   (instant query)
E=$(dirname "$0"); n=$1; q=$2; t=${3:-2026-10-05T08:00:00Z}
{ echo "### $(date -u +%FT%TZ) time=$t"; echo "$q"; echo "--- output"; curl -s --get localhost:19113/loki/api/v1/query --data-urlencode "query=$q" --data-urlencode "time=$t" | jq -r 'if .data then (.data.result[] | "\(.metric|to_entries|map("\(.key)=\(.value)")|join(",")) \(.value[1])") else . end' 2>&1; echo; } | tee -a "$E/$n.txt"
