#!/bin/bash
# Parses every proposed CREATE statement with the production server's parser.
# EXPLAIN SYNTAX creates nothing and reads no data. Read-only session.
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
python3 - "$DIR/../ddl/statements.json" <<'PY' > /tmp/rh_stmts.txt
import json,sys
for s in json.load(open(sys.argv[1])):
    if s.startswith("CREATE TABLE"):  # EXPLAIN SYNTAX does not accept CREATE MATERIALIZED VIEW; view bodies are checked by check_queries.py
        print(s.replace("\n"," "))
PY
n=0; bad=0
while IFS= read -r stmt; do
  n=$((n+1))
  name=$(echo "$stmt" | grep -oE 'robinhood\.[a-z0-9_]+' | head -1)
  out=$(kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "EXPLAIN SYNTAX $stmt" 2>&1)
  if echo "$out" | grep -q "Exception\|Syntax error"; then bad=$((bad+1)); echo "FAIL $name: $(echo "$out" | head -3)"; else echo "OK   $name"; fi
done < /tmp/rh_stmts.txt
echo "statements=$n failed=$bad"
