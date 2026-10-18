#!/usr/bin/env bash
# Every 10 s: st-indexerd pod, cgroup memory, log dir bytes, and the log's
# Prometheus series, read from inside the pod. Output: CSV on stdout.
K="kubectl --context trenchers-testing -n ft-1"
echo "ts,pod,mem_current,anon,file,active_file,du_bytes,log_bytes,unacked,oldest_s,appended,acked,parked,replayed,replay_filtered,skipped_present,quarantined,refused,ch_up"
while true; do
  ts=$(date -u +%FT%TZ)
  pod=$($K get pods -l app=st-indexerd --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)
  chup=$($K get pods clickhouse-0 -o jsonpath='{.status.containerStatuses[0].ready}' 2>/dev/null || echo false)
  if [ -n "$pod" ]; then
    out=$($K exec "$pod" -c st-indexerd -- bash -c '
      cat /sys/fs/cgroup/memory.current 2>/dev/null || echo 0
      grep -E "^(anon|file|active_file) " /sys/fs/cgroup/memory.stat 2>/dev/null | awk "{print \$2}"
      du -sb /var/lib/st-indexerd/chlog 2>/dev/null | cut -f1
      exec 3<>/dev/tcp/127.0.0.1/8092 && printf "GET /metrics HTTP/1.0\r\n\r\n" >&3 && grep -E "^st_indexer_ch_log_" <&3' 2>/dev/null)
    mem=$(echo "$out" | sed -n 1p); anon=$(echo "$out" | sed -n 2p); file=$(echo "$out" | sed -n 3p); af=$(echo "$out" | sed -n 4p); du=$(echo "$out" | sed -n 5p)
    m() { echo "$out" | grep -E "^$1(\{| )" | awk '{s+=$NF} END {printf "%d", s}'; }
    o() { echo "$out" | grep -E "^st_indexer_ch_log_records_total\{.*outcome=\"$1\"" | awk '{s+=$NF} END {printf "%d", s}'; }
    echo "$ts,$pod,$mem,$anon,$file,$af,$du,$(m st_indexer_ch_log_bytes),$(m st_indexer_ch_log_unacked_records),$(m st_indexer_ch_log_oldest_unacked_seconds),$(o appended),$(o acked),$(o parked),$(o replayed),$(o replay_filtered),$(o replay_skipped_present),$(echo "$out" | grep -E 'outcome="quarantined_' | awk '{s+=$NF} END {printf "%d", s}'),$(echo "$out" | grep -E 'outcome="refused_' | awk '{s+=$NF} END {printf "%d", s}'),$chup"
  else
    echo "$ts,,,,,,,,,,,,,,,,,,$chup"
  fi
  sleep 10
done
