#!/usr/bin/env bash
# usage: PQ_PORT=<port> pq.sh <evidence-file> '<promql>' [unix_time]   (prod Prometheus via port-forward)
out="$1"; q="$2"; t="${3:-$(date +%s)}"; port="${PQ_PORT:?set PQ_PORT}"
echo "-- promql $(date -u +%FT%TZ) at $t: $q" >> "$out"
r=$(curl -s --get "localhost:$port/api/v1/query" --data-urlencode "query=$q" --data-urlencode "time=$t")
echo "$r" | jq -r '.data.result[] | "\(.metric | del(.__name__,.instance,.pod,.job,.endpoint,.service,.container,.namespace) | to_entries | map("\(.key)=\(.value)") | join(",")) \(.value[1])"' 2>/dev/null | sort | tee -a "$out"
echo "$r" | jq -r 'select(.status!="success")' 2>/dev/null | tee -a "$out"
echo >> "$out"
