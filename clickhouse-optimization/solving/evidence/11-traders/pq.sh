#!/usr/bin/env bash
# usage: pq.sh <evidence-file> '<promql>' [time]   (prod Prometheus via port-forward localhost:${PQ_PORT:-19171})
out="$1"; q="$2"; t="${3:-}"
{ echo "-- promql $(date -u +%FT%TZ)${t:+ at $t}: $q"; } >> "$out"
if [ -n "$t" ]; then r=$(curl -s --get localhost:${PQ_PORT:-19171}/api/v1/query --data-urlencode "query=$q" --data-urlencode "time=$t"); else r=$(curl -s --get localhost:19171/api/v1/query --data-urlencode "query=$q"); fi
echo "$r" | jq -r '.data.result[] | "\(.metric | del(.__name__,.instance,.pod,.job,.endpoint,.service,.container,.namespace) | to_entries | map("\(.key)=\(.value)") | join(",")) \(.value[1])"' 2>/dev/null | sort | tee -a "$out"
echo "$r" | jq -r 'select(.status!="success")' 2>/dev/null | tee -a "$out"
echo >> "$out"
