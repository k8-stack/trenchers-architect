#!/bin/bash
export KUBECONFIG=$HOME/.kube/hood-testing; L=$(dirname "$0")
q(){ kubectl -n ft-1 exec -i clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" --multiquery --max_execution_time=0' 2>&1; }
one(){ t=$1 p=$2; echo "INSERT INTO robinhood_raw.${t}_k SELECT * FROM robinhood_raw.$t WHERE _partition_id = '$p' SETTINGS max_threads = 8, max_insert_threads = 4, insert_deduplicate = 0, min_insert_block_size_rows = 2000000" | q | tail -1; echo "$t $p done $(date -u +%T)"; }
export -f one q
echo "rekey start $(date -u +%T)" > $L/rekey.log
{ for p in 0 1 2 3 4 5 6 7 8 9 10 11 12; do echo "logs $p"; echo "transactions $p"; done; echo "blocks 0 1 2 3 4 5 6 7 8 9 10 11 12" | tr ' ' '\n' | tail -n +2 | sed 's/^/blocks /'; } | xargs -P 8 -L 1 bash -c 'one "$0" "$1"' >> $L/rekey.log 2>&1
cat <<'SQL' | q >> $L/rekey.log
SELECT 'check', (SELECT count() FROM robinhood_raw.logs) = (SELECT count() FROM robinhood_raw.logs_k), (SELECT count() FROM robinhood_raw.transactions) = (SELECT count() FROM robinhood_raw.transactions_k), (SELECT count() FROM robinhood_raw.blocks) = (SELECT count() FROM robinhood_raw.blocks_k);
SQL
echo "rekey end $(date -u +%T)" >> $L/rekey.log
