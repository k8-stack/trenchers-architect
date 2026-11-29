#!/bin/bash
# bnb_raw loader (runs in a pod next to clickhouse-bnb). One INSERT per (pass, dataset, chunk folder), from the
# state-file part list (zero-row parts already removed). Dedup token per job, ledger row after each job.
set -u
gunzip -c /jobs/${SHARD:-jobs.tsv.gz} > /tmp/jobs.tsv; JOBS=${JOBS_FILE:-/tmp/jobs.tsv}; P=${PARALLEL:-8}
CH="clickhouse-client --host clickhouse-bnb --user $CLICKHOUSE_USER --password $CLICKHOUSE_PASSWORD"
run_one() {
  IFS=$'\t' read -r pass ds folder exp rich files <<< "$1"
  done_rows=$($CH -q "SELECT max(rows) FROM bnb_raw.loaded WHERE pass='$pass' AND dataset='$ds' AND folder='$folder'" 2>/dev/null)
  [ "${done_rows:-0}" = "$exp" ] && { echo "skip $pass $ds $folder"; return 0; }
  n=$(echo "$files" | tr ',' '\n' | wc -l)
  path="bsc/v1/$pass/raw/$ds/$folder/{${files}}"
  [ "$n" = 1 ] && path="bsc/v1/$pass/raw/$ds/$folder/$files"
  src="azureBlobStorage(bnb_blob, blob_path = '$path', format = 'Parquet')"
  case "$ds" in
    logs) sql="INSERT INTO bnb_raw.logs SELECT '$pass', block_number, transaction_index, log_index, transaction_hash, address, topic0, topic1, topic2, topic3, data FROM $src";;
    blocks) sql="INSERT INTO bnb_raw.blocks SELECT '$pass', number, hash, parent_hash, timestamp FROM $src";;
    transactions) if [ "$rich" = 1 ]; then
        sql="INSERT INTO bnb_raw.transactions SELECT '$pass', 1, block_number, transaction_index, hash, \`from\`, \`to\`, nonce, value, effective_gas_price, gas_used, contract_address, type, status, sighash FROM $src"
      else
        sql="INSERT INTO bnb_raw.transactions SELECT '$pass', 0, block_number, transaction_index, hash, \`from\`, \`to\`, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL FROM $src"
      fi;;
  esac
  for attempt in 1 2 3 4 5; do
    qid="raw:$pass:$ds:$folder:$attempt:$(date +%s)"
    if $CH --query_id "$qid" --insert_deduplication_token "$pass:$ds:$folder" --max_insert_threads ${INS_THREADS:-4} --max_threads ${RD_THREADS:-8} -q "$sql" 2>/tmp/err.$$; then
      $CH -q "SYSTEM FLUSH LOGS" >/dev/null 2>&1
      w=$($CH -q "SELECT sum(written_rows) FROM system.query_log WHERE query_id='$qid' AND type='QueryFinish'")
      $CH -q "INSERT INTO bnb_raw.loaded (pass,dataset,folder,rows,expected,files,query_id) VALUES ('$pass','$ds','$folder',$w,$exp,$n,'$qid')"
      echo "ok $pass $ds $folder rows=$w expected=$exp"; return 0
    fi
    echo "retry $attempt $pass $ds $folder: $(head -c 300 /tmp/err.$$ | tr '\n' ' ' | sed 's/sig=[^&]*/sig=REDACTED/g')"; sleep $((attempt*10))
  done
  echo "FAILED $pass $ds $folder"; return 1
}
export -f run_one; export CH
echo "start $(date -u +%FT%TZ) jobs=$(wc -l < $JOBS) parallel=$P"
tr '\n' '\0' < $JOBS | xargs -0 -P "$P" -I{} bash -c 'run_one "$@"' _ {}
echo "end $(date -u +%FT%TZ)"
