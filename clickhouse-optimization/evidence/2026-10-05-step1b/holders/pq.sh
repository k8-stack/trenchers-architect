#!/bin/bash
# usage: pq.sh <name> '<promql>' [time]
E=/home/anand/TrenchersAI/architect/clickhouse-optimization/evidence/2026-10-05-step1b/holders
name=$1; q=$2; t=${3:-2026-10-05T08:00:00Z}
{ echo "## $(date -u +%FT%TZ) time=$t"; echo "$q"; curl -s --get localhost:19105/api/v1/query --data-urlencode "query=$q" --data-urlencode "time=$t" | jq -r '.data.result[] | "\(.metric|del(.__name__,.namespace,.pod,.instance,.job,.container,.endpoint,.service)|tostring)\t\(.value[1])"' | sort -t$'\t' -k2 -gr; echo; } | tee -a $E/$name.txt
